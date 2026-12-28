#!/usr/bin/env python3
"""Fetch what pilots report about turbulence, and the warnings for aircraft: pilot-reports.json and flight-warnings.json.

    python3 tools/update_pilots.py site/data

Needs only Python, no packages and no keys. Both are from the Aviation Weather Center of the US National Weather Service.
When the source of one is down, its last file is left as it is, with its own time on it.

pilot-reports.json
        {updated, reports}, with a row for each report of the last three hours that says how rough or smooth it was, the
        newest first: [lon, lat, before, height, base, top, strength, often, type, aircraft, report]. What a report does not say is null.
        The source has those of the last hour and a half, and mostly from the US and the North Atlantic. Older ones are from the file before.
        before          minutes before `updated`
        height          of the aircraft, in feet
        base, top       of the turbulence, in feet, where the pilot says so
        strength        0 smooth, 1 light, 2 light to moderate, 3 moderate, 4 moderate to severe, 5 severe, 6 extreme
        often           occasional, intermittent or continuous
        type            CHOP, small and quick bumps, CAT, in clear air, or LLWS, a change of wind near the ground
        aircraft        its type, such as B738. The same air is rougher for a small one
        report          as it was sent
flight-warnings.json
        {updated, areas}, with the warnings (SIGMET) of severe turbulence and icing from weather offices all over the world:
        {kind, from, until, base, top, to, speed, change, by, rings}. Rings are longitude and latitude in 0.01 degree steps, encoded
        as in the outlines, and may go on past 180 degrees. What a warning does not say is left out.
        kind            turbulence, waves, which is turbulence over mountains, or icing
        from, until     in seconds since 1970
        base, top       in feet. A base of 0 is the ground
        to, speed       where it goes, such as NE, and how fast, in knots. A speed of 0 without `to` is that it stays
        change          1 it is getting stronger, 0 not, -1 weaker
        by              the airspace that it is for
"""
import csv
import datetime as dt
import gzip
import json
import pathlib
import re
import sys

from polyline import encode
from update_events import UTC, failed, fetch, get, iso, moment
from update_stations import number

REPORTS = 'https://aviationweather.gov/data/cache/aircraftreports.cache.csv.gz'
WORLD = 'https://aviationweather.gov/api/data/isigmet?format=json'  # all but those for the contiguous US and its coasts,
US = 'https://aviationweather.gov/api/data/airsigmet?format=json'  # which are here
AGE = dt.timedelta(hours=3)
STRENGTH = {'NEG': 0, 'SMTH-LGT': 1, 'LGT': 1, 'LGT-MOD': 2, 'MOD': 3, 'MOD-SEV': 4, 'SEV': 5, 'SEV-EXTM': 6, 'EXTM': 6, 'EXTRM': 6}
OFTEN = {'OCNL': 'occasional', 'INT': 'intermittent', 'CONT': 'continuous'}
KINDS = {'TURB': 'turbulence', 'MTW': 'waves', 'ICE': 'icing', 'ICING': 'icing'}
COMPASS = 'N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'
CHANGE = {'INTSF': 1, 'NC': 0, 'WKN': -1}


def reports(text, now):
    """The reports about turbulence, each as a row of the file with its time in place of `before`."""
    rows, found = csv.reader(text.splitlines()), []
    head = next((row for row in rows if 'raw_text' in row), None)  # there may be some lines before it
    if not head:
        raise ValueError('not a list of reports')
    layers = [i for i, name in enumerate(head) if name == 'turbulence_type']  # up to two, each with intensity, base, top and frequency beside it
    many = 0
    for row in rows:
        if len(row) != len(head):
            continue
        many += 1
        r = dict(zip(head, row))
        said = [(STRENGTH[row[i + 1]], row[i], *(number(row[i + k]) for k in (2, 3)), OFTEN.get(row[i + 4])) for i in layers if row[i + 1] in STRENGTH]
        lon, lat, height = number(r['longitude'], 2), number(r['latitude'], 2), number(r['altitude_ft_msl'])
        try:
            when = moment(r['observation_time'])
        except ValueError:
            continue
        if not said or r['bad_location'] or lon is None or lat is None or abs(lat) > 90 or abs(lon) > 180 or not dt.timedelta(minutes=-20) < now - when < AGE:
            continue
        strength, kind, base, top, often = max(said, key=lambda s: s[0])
        raw = r['raw_text']
        aircraft = re.search(r'/TP ([A-Z0-9]{2,4})\b', raw)
        found.append([lon, lat, when, height or None, base, top, strength, often, kind or None, aircraft and aircraft[1], raw])
    if many < 20:  # there are about a thousand, most of them automatic, from over the oceans, and without a word on turbulence
        raise ValueError(f'only {many} reports')
    return found


def together(found, last, now):
    """The reports with those of the last file that are still recent, each once, the newest first."""
    made = moment(last['updated']) if last else None
    before = [[*row[:2], made - dt.timedelta(minutes=row[2]), *row[3:]] for row in (last or {}).get('reports', [])]
    rows = {row[-1]: row for row in [*before, *found] if now - row[2] < AGE}  # the same words are the same report
    ordered = sorted(rows.values(), key=lambda row: row[2], reverse=True)
    return [[*row[:2], max(0, round((now - row[2]).total_seconds() / 60)), *row[3:]] for row in ordered]


def ring(points):
    """The outline of an area, closed, and going on past 180 degrees rather than round the other way."""
    out = []
    for point in points:
        lon, lat = float(point['lon']), float(point['lat'])
        if abs(lat) > 90 or abs(lon) > 360:
            raise ValueError(f'no such place: {point}')
        if out:
            lon += 360 * round((out[-1][0] - lon) / 360)
        out.append((lon, lat))
    if out[0] != out[-1]:
        out.append(out[0])
    text, count = encode(out, 100)
    return text if count > 3 else None


def height(text):
    """In feet: SFC is the ground, FL350 is 35,000 ft, and 2000 is that."""
    return 0 if text == 'SFC' else int(text[2:]) * 100 if text.startswith('FL') else int(text)


def current(item):
    """The same warning for where it is now. When its text also says where it will be, the source has only that."""
    text = ' '.join(item.get('rawSigmet', '').split())
    if ' FCST AT ' not in text or ' WI ' not in text:
        return item
    text = text.split(' FCST AT ')[0].split(' WI ', 1)[-1]
    place = lambda half, sign, whole, minutes: (1 if half == sign else -1) * (int(whole) + int(minutes or 0) / 60)
    points = [{'lat': place(p[0], 'N', p[1], p[2]), 'lon': place(p[3], 'E', p[4], p[5])} for p in re.findall(r'\b([NS])(\d\d)(\d\d)? ([EW])(\d{3})(\d\d)?\b', text)]
    levels = re.search(r'\b(SFC|FL\d{3}|\d{4,5})/(FL)?(\d{3,5})', text)
    if len(points) < 3 or not levels:
        return item
    base, _, top = levels.groups()
    return {**item, 'coords': points, 'base': height(base), 'top': height(f'FL{top}' if len(top) == 3 else top)}


def name(item):
    """Of an airspace, without the letters for it: LIRR ROMA is Roma."""
    words = (item.get('firName') or '').split()
    return ' '.join(words[1:] if len(words) > 1 and len(words[0]) == 4 else words).title() or None


def area(item):
    """A warning as in the file, or None when it is of something else, or without an area."""
    kind, item = KINDS.get(item['hazard']), current(item)
    if not kind or item.get('airSigmetType', 'SIGMET') != 'SIGMET' or not item.get('coords'):
        return None
    outline = ring(item['coords'])
    if not outline:
        return None
    if 'rawAirSigmet' in item:  # the one source has other names for the same than the other
        states = re.search(r'VALID UNTIL \d+\s+([A-Z]{2}(?: [A-Z]{2})*)\b', item['rawAirSigmet'])
        low, high = ([item[f'{end}{i}'] for i in (1, 2) if item[f'{end}{i}'] is not None] for end in ('altitudeLow', 'altitudeHi'))
        more = {'base': min(low, default=None), 'top': max(high, default=None), 'by': f"the US ({states[1].replace(' ', ', ')})" if states else 'the US'}
        if item.get('movementSpd'):
            more |= {'to': COMPASS[round(item['movementDir'] / 45) % 8], 'speed': item['movementSpd']}
    else:
        way, speed = item.get('dir'), number(item.get('spd') or 0)
        more = {'base': item['base'], 'top': item['top'], 'change': CHANGE.get(item.get('chng')), 'by': name(item)}
        more |= {'speed': 0} if way == '-' else {'to': way, 'speed': speed or None}
    return {'kind': kind, 'from': item['validTimeFrom'], 'until': item['validTimeTo'], **{key: value for key, value in more.items() if value is not None}, 'rings': [outline]}


def warnings(world, us, now):
    found = []
    for item in [*world, *us]:
        try:
            one = area(item)
        except (KeyError, TypeError, ValueError, IndexError) as error:
            failed(f"flight warnings: {item.get('icaoId')} {item.get('seriesId')}", error)
            continue
        if one and one['until'] > now.timestamp() and one not in found:
            found.append(one)
    if not world:  # there are always some, of thunderstorms at least
        raise ValueError('no warnings at all')
    return sorted(found, key=lambda one: (one['kind'], one['from'], one.get('by', '')))


def main(folder):
    now, folder, good = dt.datetime.now(UTC), pathlib.Path(folder), 0

    def reported():
        try:
            last = json.loads((folder / 'pilot-reports.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            last = None
        return {'reports': together(reports(gzip.decompress(fetch(REPORTS)).decode('utf-8', 'replace'), now), last, now)}

    def warned():
        return {'areas': warnings(json.loads(get(WORLD)), json.loads(get(US)), now)}

    for file, make in ('pilot-reports', reported), ('flight-warnings', warned):
        try:
            data = make()
        except Exception as error:  # whatever went wrong, the last file is still there
            failed(file, error)
            continue
        text = json.dumps({'updated': iso(now), **data}, separators=(',', ':'), ensure_ascii=False)
        (folder / f'{file}.json').write_text(text, encoding='utf-8')
        print(f"{file}: {len(next(iter(data.values())))}, {len(text) // 1024} kB")
        good += 1
    if not good:
        sys.exit(1)


if __name__ == '__main__':
    main(sys.argv[1])
