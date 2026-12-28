#!/usr/bin/env python3
"""Fetch what air quality monitors on the ground measure now, and what the model on the globe has there: monitors.json.

    pip install -r tools/requirements.txt
    python3 tools/update_monitors.py site/data

Needs no keys. Run it after update_geos.py, whose files say what GEOS-CF has for the same place and hour. Without them, the
measurements are there alone. When a network is down, what it said last is kept for as long as it is not too old, and after that
this ends with an error, but not before it has written what the others say. When none answers, the last file is left as it is.

monitors.json   {updated, last, sources, monitors, kinds}. last is when the newest hour began
sources         [name, note, link] of each network of monitors: what to know about its numbers, and where to see more, in which {lat} and {lon} stand for the place
monitors        [id, name, place, by, lon, lat, source] of each: the state and the code of the country, who runs it, and which of the sources it is from
kinds           pm25, ozone, no2, so2 and co, each with the monitors that measure it, sorted by when they appear: [monitor, from, back, value, model]
                monitor     which of the monitors
                from        the zoom of web maps at which it appears, as for the weather stations. See appear()
                back        how many minutes before `last` its hour began
                value       the mean of that hour, in micrograms a cubic metre for pm25, and in parts in a billion for the gases
                model       what GEOS-CF forecast for the middle of that hour, in the same unit, or null when the page does not have that hour
"""
import collections
import datetime as dt
import http.client
import json
import math
import pathlib
import re
import sys
import urllib.error

import numpy as np

from update_events import UTC, failed, fetch, iso, moment
from update_unusual import unpack

HOUR = dt.timedelta(hours=1)
AGE = 6  # hours. What began longer ago is left out
MODEL = 'geos-cf'
# How much of each there can be. Anything else is a broken monitor, or a code for one. Instruments go a little below zero in clean air.
LIMITS = {'pm25': (-10, 2000), 'ozone': (-5, 500), 'no2': (-5, 1000), 'so2': (-5, 5000), 'co': (-500, 100000)}
DIGITS = {'pm25': 1, 'ozone': 0, 'no2': 1, 'so2': 1, 'co': 0}
ROOM = 11  # pixels between two monitors, at the least, at the zoom at which the second appears
LAST = 8  # the zoom at which all have appeared

AIRNOW = 'https://files.airnowtech.org/airnow/'
PLACES = AIRNOW + 'today/monitoring_site_locations.dat'
NAMES = {'PM2.5': ('pm25', 'UG/M3', 1), 'OZONE': ('ozone', 'PPB', 1), 'NO2': ('no2', 'PPB', 1), 'SO2': ('so2', 'PPB', 1), 'CO': ('co', 'PPM', 1000)}
ISO = 'US', 'CA', 'MX'  # the source has other codes for others than those of ISO
OTHER = {'MM': 'US', 'N/A': 'US', 'MX': 'MX'}  # what it writes in place of a state for mobile and tribal monitors, and for one in Mexico, and the country
EMBASSY, PROVINCE = re.compile(r'(U\.S\. Department of State) (.+) - .+'), re.compile(r'Canada-(.+?)\d*')

CITIZENS = 'https://data.sensor.community/static/v2/data.1h.json'  # the means of the last hour, made anew every few minutes
COUNTS = 'PPD42NS'  # counts particles and does not weigh them
MOST = 500  # micrograms. Above that nearly all are broken: many say 999.9, the most that they can
FEW = 3  # sensors around one that are enough to check it with
RINGS = (30, 4), (200, 10)  # within how many km those are looked for, first close by and then farther away, and within how many times their median it must be
CLEAN = 2  # micrograms that are added to both for that, because next to nothing can be many times next to nothing
CELL = .25  # degrees, as far apart as the points of the model
NEAR, LOST = 50, 200  # km to the closest town. Farther than the first it is not called near, and farther than the second, a sensor that cannot be checked is probably in the wrong place


def number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return math.nan  # which is within no limits


def airnow(now, _):
    """The monitors of the US and Canada, and some of US embassies. Returns those by id, and what they measured: {(id, kind): (start of the hour, value)}."""
    places = {}
    for line in fetch(PLACES).decode('cp850').splitlines():
        row = line.split('|')
        if len(row) < 21 or row[0] in places:
            continue
        lat, lon = number(row[8]), number(row[9])
        if abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon):
            by, country = row[6].strip(), row[12] if row[12] in ISO else ''
            state = row[18].strip() if country == 'US' else ''
            if state in OTHER:
                state, country = '', OTHER[state]
            if embassy := EMBASSY.fullmatch(by):  # the name says which country it is in
                by, where = embassy.groups()
            else:
                if province := PROVINCE.fullmatch(by):
                    by, state = 'the province', province[1]
                where = ', '.join(part for part in (state, country) if part)
            places[row[0]] = {'name': row[3].strip(), 'place': where, 'by': by, 'lon': lon, 'lat': lat}
    found, top = {}, now.replace(minute=0, second=0, microsecond=0)
    for back in range(1, AGE + 1):  # the newest first. An hour is there about half an hour after its end, and late monitors are added to it for days
        hour = top - back * HOUR
        try:
            text = fetch(f'{AIRNOW}{hour:%Y/%Y%m%d}/HourlyData_{hour:%Y%m%d%H}.dat').decode('latin-1')
        except (OSError, http.client.HTTPException) as error:
            if isinstance(error, urllib.error.HTTPError) and error.code < 500:
                continue  # it is not there yet
            failed(f'AirNow: {hour:%H} UTC', error)
            break  # or older hours could take the place of those that the last file has, and waiting for each could take too long
        for line in text.splitlines():
            row = line.split('|')
            if len(row) < 9 or row[5] not in NAMES or row[2] not in places:
                continue
            kind, unit, times = NAMES[row[5]]
            if row[6] != unit or (row[2], kind) in found:
                continue
            found[row[2], kind] = hour, number(row[7]) * times
    return places, found


def citizens(now, folder):
    """
    Particles as volunteers all over the world measure them, with sensors that cost little. One alone can be broken, or stand next to a chimney. So those that are far
    from what others around them say are left out, and the rest are put together: one place for each point of the model, with the median.
    """
    sensors, latest = {}, now - dt.timedelta(days=1)
    for row in json.loads(fetch(CITIZENS)):
        at, values = row['location'], {part['value_type']: part['value'] for part in row['sensordatavalues']}
        if 'P2' not in values or at['indoor'] or row['sensor']['sensor_type']['name'] == COUNTS:
            continue
        fine, all, lon, lat = number(values['P2']), number(values.get('P1', 'inf')), number(at['longitude']), number(at['latitude'])
        if 0 < fine < MOST and fine <= all and abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon):  # all: the particles up to 10 micrometres, the fine ones included
            sensors[row['sensor']['id']] = lon, lat, fine, at['country'] or ''
            latest = max(latest, moment(row['timestamp']))
    if not sensors:
        raise ValueError('no sensors')
    lon, lat, fine = (np.array([sensor[i] for sensor in sensors.values()]) for i in range(3))
    codes, up = [sensor[3] for sensor in sensors.values()], vectors(lon, lat)
    checked, good = np.zeros(len(fine), bool), np.ones(len(fine), bool)
    for i in range(len(fine)):
        far = away(up, up[i])
        far[i] = np.inf
        for reach, times in RINGS:
            near = far < reach
            if near.sum() >= FEW:
                checked[i], good[i] = True, 1 / times <= (fine[i] + CLEAN) / (np.median(fine[near]) + CLEAN) <= times
                break
    cells = collections.defaultdict(list)
    for i in np.flatnonzero(good):
        cells[round(lat[i] / CELL), round(lon[i] / CELL)].append(i)
    towns = [town for file in ('cities', 'towns') for town in json.loads((folder / f'{file}.json').read_text(encoding='utf-8'))]
    ups, places, found = vectors(*(np.array([town[i] for town in towns]) for i in (1, 2))), {}, {}
    for (row, column), these in cells.items():
        x, y, some = float(lon[these].mean()), float(lat[these].mean()), len(these) > 1
        alone, far = not checked[these].any(), away(ups, vectors(x, y))
        if alone and far.min() > LOST:
            continue
        id, town = f'{row * CELL:g} {column * CELL:g}', towns[far.argmin()][0]
        places[id] = {
            'name': f"{len(these)} sensor{'s' if some else ''} {'near' if far.min() < NEAR else f'{far.min():.0f} km from'} {town}", 'place': collections.Counter(codes[i] for i in these).most_common(1)[0][0], 'lon': x, 'lat': y,
            'by': f"volunteers{'. This is the median' if some else ''}{'. There are too few others nearby to check it against' if alone else ''}",
        }
        found[id, 'pm25'] = latest.replace(second=0) - HOUR, float(np.median(fine[these]))
    return places, found


# Each network: a function that returns what airnow() does, its name, what to know about its numbers, a link, and at least how many monitors a good answer has.
NETWORKS = (
    (airnow, 'AirNow', 'Preliminary, not checked yet', 'https://www.airnow.gov/', 1000),
    (citizens, 'Sensor.Community', 'Low-cost sensors, which can read too high in damp air', 'https://maps.sensor.community/#10/{lat}/{lon}', 500),
)


def vectors(lon, lat):
    """Where places are on a globe with a radius of 1."""
    lon, lat = np.radians(lon), np.radians(lat)
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], -1)


def away(places, here):
    """How many km some places are from another one, in a straight line."""
    return 6371 * np.sqrt(((places - here) ** 2).sum(-1))


class Model:
    """What GEOS-CF has near the ground, from the files of the page."""

    def __init__(self, folder):
        self.folder, self.known = folder / MODEL, {}
        try:
            self.index = json.loads((self.folder / 'index.json').read_text(encoding='utf-8'))
            self.run = moment(self.index['updated'])
        except (OSError, ValueError, KeyError) as error:
            failed(MODEL, error)
            self.index = None

    def field(self, kind, hour):
        """A map as it is stored, or None."""
        if (kind, hour) not in self.known:
            try:
                self.known[kind, hour] = unpack((self.folder / self.index['folder'] / f'{kind}-{hour}.bin').read_bytes(), **self.index['fields'][kind])[0]
            except (OSError, ValueError, KeyError) as error:
                failed(f'{MODEL}: {kind} {hour}', error)
                self.known[kind, hour] = None
        return self.known[kind, hour]

    def at(self, kind, when, lon, lat):
        """The amount at some places and one moment, or None. In between the maps and their points it is what the page shows: see Moment in site/js/forecast.js."""
        if not self.index:
            return None
        after, hours = (when - self.run) / HOUR, self.index['hours']
        next = min((hour for hour in hours if hour >= after), default=None)
        last = max((hour for hour in hours if hour <= after), default=None)
        if next is None or last is None:
            return None
        maps = [self.field(kind, last), self.field(kind, next)]
        if any(map is None for map in maps):
            return None
        part = (after - last) / (next - last) if next > last else 0
        height, width = maps[0].shape
        x, y = lon / 360 % 1 * width, np.clip((.5 - lat / 180) * (height - 1), 0, height - 1.001)
        left, top = x.astype(int), y.astype(int)
        across, down, right = x - left, y - top, (left + 1) % width
        one = sum(share * ((map[top, left] * (1 - across) + map[top, right] * across) * (1 - down) + (map[top + 1, left] * (1 - across) + map[top + 1, right] * across) * down)
                  for map, share in zip(maps, (1 - part, part)))
        log = self.index['fields'][kind].get('log')
        return log * (2 ** (one / 10) - 1) if log else one


def appear(lon, lat):
    """From which zoom each of some places shows, so that no two that show are closer than ROOM. Of two that are too close, the first in the list goes first."""
    at = vectors(lon, lat)
    room = ROOM * 2 * math.pi / (256 * 2 ** .8)  # in radians, at zoom 0. .8 is how much smaller the globe is: see level in js/view.js
    found, apart = np.zeros(len(at)), np.zeros(len(at))  # apart: how far each keeps others away when it appears
    for i, here in enumerate(at):
        far = np.sqrt(((at[:i] - here) ** 2).sum(1))
        close = far[far < apart[:i]].min(initial=room)
        found[i] = min(LAST, math.ceil(math.log2(room / max(close, 1e-9)) * 20) / 20)
        apart[i] = room / 2 ** found[i]
    return found


def kept(last, name, now):
    """What a network said last, in the form in which it says it, from the file."""
    which = next((i for i, source in enumerate((last or {}).get('sources', [])) if source[0] == name), None)
    if which is None:
        return {}, {}
    start, rows = moment(last['last']), last['monitors']
    places = {row[0]: dict(zip(('name', 'place', 'by', 'lon', 'lat'), row[1:6])) for row in rows if row[6] == which}
    return places, {(rows[i][0], kind): (start - dt.timedelta(minutes=back), value) for kind, measured in last['kinds'].items() for i, _, back, value, _ in measured if rows[i][6] == which}


def main(folder):
    folder, now = pathlib.Path(folder), dt.datetime.now(UTC)
    file = folder / 'monitors.json'
    try:
        last = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        last = None
    sources, monitors, all, down, gone = [], [], {kind: [] for kind in LIMITS}, 0, []  # all: (which monitor, start of the hour, value) for each kind
    for network, name, note, link, least in NETWORKS:
        try:
            places, found = network(now, folder)
            if len({id for id, _ in found}) < least:
                raise ValueError(f'only {len({id for id, _ in found})} monitors')
        except Exception as error:  # whatever went wrong, this network is missing
            failed(name, error)
            down += 1
            places, found = kept(last, name, now)
        found = {key: (hour, value) for key, (hour, value) in found.items() if now - hour < (AGE + 1) * HOUR and LIMITS[key[1]][0] <= value <= LIMITS[key[1]][1]}
        ids = sorted({id for id, _ in found}, key=lambda id: (-sum((id, kind) in found for kind in LIMITS), id))  # those that measure the most go first
        if not ids:
            gone.append(name)
            continue
        numbers = {id: len(monitors) + n for n, id in enumerate(ids)}
        monitors += [[id, places[id]['name'] or id, places[id]['place'], places[id]['by'], round(places[id]['lon'], 4), round(places[id]['lat'], 4), len(sources)] for id in ids]
        sources.append([name, note, link])
        for (id, kind), (hour, value) in found.items():
            all[kind].append((numbers[id], hour, value))
    if down == len(NETWORKS):
        sys.exit('no network answered')
    if not monitors:
        sys.exit(f"nothing recent from {' and '.join(gone)}")
    start = max(hour for rows in all.values() for _, hour, _ in rows)
    model, kinds = Model(folder), {}
    for kind, rows in all.items():
        rows.sort()
        which, digits = [row[0] for row in rows], DIGITS[kind]
        lon, lat = (np.array([monitors[i][axis] for i in which], float) for axis in (4, 5))
        has = [None] * len(rows)
        for hour in {hour for _, hour, _ in rows}:
            these = np.array([row[1] == hour for row in rows])
            amounts = model.at(kind, hour + HOUR / 2, lon[these], lat[these])
            if amounts is not None:
                for i, amount in zip(np.flatnonzero(these), amounts):
                    has[i] = round(float(amount), digits)
        short = lambda x: x if x is None or x % 1 else int(x)  # 12 and not 12.0
        kinds[kind] = sorted(([i, short(float(zoom)), (start - hour) // dt.timedelta(minutes=1), short(round(value, digits)), short(mine)]
                              for (i, hour, value), zoom, mine in zip(rows, appear(lon, lat), has)), key=lambda row: (row[1], row[0]))
    text = json.dumps({'updated': iso(now), 'last': iso(start), 'sources': sources, 'monitors': monitors, 'kinds': kinds}, separators=(',', ':'), ensure_ascii=False)
    file.write_text(text, encoding='utf-8')
    print(f"monitors: {len(monitors)}, {', '.join(f'{kind} {len(rows)}' for kind, rows in kinds.items())}, up to {start + HOUR:%H:%M} UTC, {len(text) // 1024} kB")
    if gone:
        sys.exit(f"nothing recent from {' and '.join(gone)}")


if __name__ == '__main__':
    main(sys.argv[1])
