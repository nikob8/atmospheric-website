#!/usr/bin/env python3
"""Fetch what weather stations all over the world report now, most of them at airports: stations.json.

    python3 tools/update_stations.py site/data

Needs only Python, no packages and no keys. When the source is down, the last file is left as
it is, with its own time on it. When only the list with the names is, they are taken from there.

{updated, stations, silent}. `stations` has a row for each station that has reported in the last two hours, sorted
by when it appears: [id, name, state, country, lon, lat, from, before, temperature, dew, direction,
speed, gust, visibility, pressure, cover, base, weather, report]. What a station does not say is null.

from          the zoom of web maps at which it appears, for a globe a little smaller than
              theirs, as for the cities. See appear()
before        when it reported, in minutes before `updated`
temperature   and dew point, in °C. Reports from the US have tenths, for the Fahrenheit that was measured
direction     where the wind comes from, in degrees, or null if that varies. The speeds are in knots
visibility    in miles as the source writes it, where 10+ is ten or more
pressure      at sea level, in mb. Where a station does not say it, its altimeter setting, which is close to it
cover         how much of the sky the clouds cover at the most: 0 none that it reports, 1 few, 2 scattered, 3 broken, 4 overcast,
              5 the sky cannot be seen, for fog or snow
base          how high the lowest clouds are that cover more than half of the sky, or else the
              lowest of all, in feet above the ground
weather       rain, fog and so on, in the letters of METAR
report        the METAR itself

`silent` has the airports in the countries of QUIET that have not reported, in rows of the same kind with null for all from
`before` on. They are on the map for the forecast alone, and make room for those that report.
"""
import csv
import datetime as dt
import gzip
import json
import math
import pathlib
import re
import sys

from update_events import UTC, failed, fetch, iso, moment

REPORTS = 'https://aviationweather.gov/data/cache/metars.cache.csv.gz'
STATIONS = 'https://aviationweather.gov/data/cache/stations.cache.json.gz'
AGE = dt.timedelta(hours=2)
COVER = {'FEW': 1, 'SCT': 2, 'BKN': 3, 'OVC': 4, 'OVX': 5}
CLEAR = re.compile(' (SKC|CLR|NSC|NCD|CAVOK)( |$)')  # the source leaves these out of its columns
INCH = 33.8639  # mb in an inch of mercury
ROOM = 84  # pixels between two stations, at the least, at the zoom at which the second appears
QUIET = set('''AF AI BI BJ BT BW BZ CD CF CG CM CV DJ DM ER ET GA GM GN GQ GW HT KM KN KP KY LA LB LR LS LY MM MS MW NR PG PW RW SB SD SH SJ SL SO SR SS ST SX SZ
TC TD TL UA VC VE VG VU ZM ZW'''.split())  # the countries where there were hours without a report from any airport, from 26 to 29 December 2026. In most of the others some airports always report
TWIN = 8 / 6371  # 8 km, in radians. Of two silent airports that are closer, one is an older entry for the same one or for one that it replaced
OLD = {'FBFT', 'FLND', 'FVBU', 'FVHA', 'HSNL', 'HSSP', 'VLIP', 'VLTK'}  # silent ones to leave out: other ids or places of airports that the list has twice, and Thakhek, which it has in Thailand
ELSEWHERE = {'HAAG': 'ER', 'HAMS': 'ER', 'HATS': 'ER', 'TVSV': 'VC', 'UKII': 'MD'}  # the countries of airports that the list has in another one
UKRAINE = {  # its airports as they are spelled there, the most important first
    'UKBB': 'Kyiv/Boryspil Intl', 'UKHH': 'Kharkiv Intl', 'UKOO': 'Odesa Intl', 'UKDD': 'Dnipro Intl', 'UKLL': 'Lviv Intl', 'UKFF': 'Simferopol Intl', 'UKCC': 'Donetsk Intl',
    'UKDE': 'Zaporizhzhia Intl', 'UKDR': 'Kryvyi Rih Intl', 'UKON': 'Mykolaiv Intl', 'UKCM': 'Mariupol Intl', 'UKCW': 'Luhansk Intl', 'UKWW': 'Vinnytsia Intl', 'UKOH': 'Kherson Intl',
    'UKKE': 'Cherkasy Intl', 'UKLN': 'Chernivtsi Intl', 'UKLR': 'Rivne Intl', 'UKLI': 'Ivano-Frankivsk Intl', 'UKLU': 'Uzhhorod Intl', 'UKKK': 'Kyiv/Zhuliany Intl', 'UKKM': 'Hostomel Arpt',
}
LAST = 8  # the zoom at which all have appeared. Those still too close to another then show where there is room


def number(text, digits=0):
    try:
        value = float(text)
    except ValueError:
        return None
    return (round(value, digits) if digits else round(value)) if math.isfinite(value) else None


def reports(text, now):
    """What each station said last, by its id."""
    rows, found = csv.reader(text.splitlines()), {}
    head = next((row for row in rows if 'raw_text' in row), None)  # there may be some lines before it
    if not head:
        raise ValueError('not a list of reports')
    layers = [(i, i + 1) for i, name in enumerate(head) if name == 'sky_cover']  # up to four, each with its base beside it
    for row in rows:
        if len(row) != len(head):
            continue
        r = dict(zip(head, row))
        lon, lat, report = number(r['longitude'], 3), number(r['latitude'], 3), r['raw_text']
        try:
            when = moment(r['observation_time'])
        except ValueError:
            continue
        if not dt.timedelta(minutes=-20) < now - when < AGE or lon is None or lat is None or abs(lat) > 90 or abs(lon) > 180:  # -99.99 is a place that is not known
            continue
        if r['station_id'] in found and found[r['station_id']]['when'] > when:
            continue
        clouds = [(COVER[row[i]], number(row[base])) for i, base in layers if row[i] in COVER]
        cover = max((c for c, _ in clouds), default=0 if CLEAR.search(report.split(' RMK')[0]) else None)
        bases = [base for c, base in clouds if base is not None and (c > 2 or cover < 3)]
        pressure, altimeter = number(r['sea_level_pressure_mb'], 1), number(r['altim_in_hg'], 3)
        speed, up = number(r['wind_speed_kt']), re.search(r' VV(\d{3})', report)  # how far one can see up, in hundreds of feet
        direction = number(r['wind_dir_degrees']) if speed else None
        found[r['station_id']] = {
            'lon': lon, 'lat': lat, 'when': when, 'temperature': number(r['temp_c'], 1), 'dew': number(r['dewpoint_c'], 1),
            'direction': direction or None,  # 0 is how a wind that varies was written, and one from the north is 360
            'speed': speed, 'gust': number(r['wind_gust_kt']), 'visibility': r['visibility_statute_mi'] or None,
            'pressure': pressure or altimeter and round(altimeter * INCH, 1), 'cover': cover,
            'base': up and int(up[1]) * 100 if cover == 5 else min(bases, default=None), 'weather': r['wx_string'] or None, 'report': report,
        }
    return found


def appear(stations):
    """
    Say from which zoom each station shows: `from`. No two that show are closer than ROOM, so there are more the farther you zoom in.
    Of two that are too close, the more important goes first, by the priority that the source gives them for its own map.
    Those that do not report are left out where they are a TWIN of another.
    """
    stations.sort(key=lambda s: ((s['temperature'] is None) + (s['speed'] is None), s['priority'], s['id']))
    room = ROOM * 2 * math.pi / (256 * 2 ** .8)  # in radians, at zoom 0. .8 is how much smaller the globe is: see level in js/view.js
    before, kept = [], []  # where each is, and how far it keeps others away when it appears
    for s in stations:
        lon, lat = math.radians(s['lon']), math.radians(s['lat'])
        here = math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)
        if s['before'] is None and any(math.dist(at, here) < TWIN for at, _ in before):
            continue
        close = min((away for at, apart in before if (away := math.dist(at, here)) < apart), default=room)
        s['from'] = min(LAST, math.ceil(math.log2(room / max(close, 1e-9)) * 20) / 20)
        before.append((here, room / 2 ** s['from']))
        kept.append(s)
    return sorted(kept, key=lambda s: s['from'])


def known(last):
    """What the list has about each station, by its id."""
    try:
        names = {s['id']: {
            'name': UKRAINE.get(s['id'], s['site']) or s['id'], 'state': s['state'] if s['country'] in ('US', 'CA') else None, 'country': ELSEWHERE.get(s['id'], s['country']),
            'priority': 9 if s['priority'] is None else s['priority'], 'lon': s['lon'], 'lat': s['lat'], 'airport': bool({'METAR', 'TAF'} & {*s['siteType']}),
        } for s in json.loads(gzip.decompress(fetch(STATIONS)))}
        if len(names) < 1000:
            raise ValueError(f'only {len(names)}')
        return names
    except Exception as error:
        failed('stations: names', error)
        return {row[0]: {**dict(zip(('name', 'state', 'country', 'lon', 'lat', 'priority'), row[1:7])), 'airport': True}  # those that appeared first were the most important
                for key in ('stations', 'silent') for row in (last or {}).get(key, [])}


def main(folder):
    now, file = dt.datetime.now(UTC), pathlib.Path(folder) / 'stations.json'
    try:
        last = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        last = None
    found = reports(gzip.decompress(fetch(REPORTS)).decode('utf-8', 'replace'), now)
    if len(found) < 1000:  # there are about five thousand
        raise ValueError(f'only {len(found)} stations')
    names, nameless = known(last), {'state': None, 'country': None, 'priority': 9}
    stations = [{'id': station, 'name': station, **names.get(station, nameless), 'before': max(0, round((now - report['when']).total_seconds() / 60)), **report} for station, report in found.items()]
    order = 'id name state country lon lat from before temperature dew direction speed gust visibility pressure cover base weather report'.split()
    first = {station: i / len(UKRAINE) - 1 for i, station in enumerate(UKRAINE)}  # before 0, the most important of the others
    for station, about in names.items():
        lon, lat = about['lon'], about['lat']
        if station in found or station in OLD or not about['airport'] or about['country'] not in QUIET or None in (lon, lat) or abs(lat) > 90 or abs(lon) > 180:  # -99.99 again
            continue
        stations.append({**dict.fromkeys(order), 'id': station, **about, 'priority': 20 + first.get(station, about['priority'])})  # after all that report
    rows, silent = [], []
    for s in appear(stations):
        (silent if s['before'] is None else rows).append([s[key] for key in order])
    text = json.dumps({'updated': iso(now), 'stations': rows, 'silent': silent}, separators=(',', ':'), ensure_ascii=False)
    file.write_text(text, encoding='utf-8')
    print(f'stations: {len(rows)}, and {len(silent)} for the forecast alone, {len(text) // 1024} kB')


if __name__ == '__main__':
    main(sys.argv[1])
