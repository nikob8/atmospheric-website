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
        base, top       in feet. A base of 0 is the ground, and one without a top goes up from there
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
KNOT = 1.852  # in km/h
PLACE = r'\b([NS])(\d\d)(\d\d)? ?([EW]?)(\d{3})(\d\d)?\b'  # N4139 W00025
LEVEL = r'(?:FL ?)?(?:SFC|\d{3,5})(?:FT)?'  # FL350, 3000FT, or SFC, the ground


def reports(text, now):
    """The reports about turbulence, each as a row of the file with its time in place of `before`."""
    rows, found = csv.reader(text.splitlines(), quoting=csv.QUOTE_NONE), []
    head = next((row for row in rows if 'raw_text' in row), None)  # there may be some lines before it
    if not head:
        raise ValueError('not a list of reports')
    layers = [i for i, name in enumerate(head) if name == 'turbulence_type']  # up to two, each with intensity, base, top and frequency beside it
    many = 0
    for row in rows:
        if len(row) < len(head):
            continue
        many += 1
        row = [*row[:len(head) - 1], ','.join(row[len(head) - 1:])]  # the last one is the report, with all the commas that the pilot used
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
        if len(said) == 2 and re.search(r'/TB [^/]*\b(?:(?:LGT|LT|LIGHT) MOD|MOD(?:ERATE)? (?:BORDERLINE )?SEV)', raw):
            strength = sum(s[0] for s in said) // 2  # LGT MOD is what others write as LGT-MOD, and not two layers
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


def present(text):
    """The part of a warning that is about now, and whether there was more: some also say where it will be, after a last FCST AT."""
    text = ' '.join(text.split())
    text = text[max(0, text.find(' SEV ')):]
    before, _, after = text.rpartition(' FCST AT ')
    return (before, True) if after and len(re.findall(PLACE, before)) > 1 else (text, False)


def outlines(text):
    """The areas in the text of a warning that has them as a list of places, as the source has them."""
    turn = lambda half, whole, minutes: (-1 if half in ('S', 'W') else 1) * (int(whole) + int(minutes or 0) / 60)
    lists = (re.match(rf'(?:{PLACE}[ -]*)+', part) for part in re.split(r'\bWI (?=[NS]\d)', text)[1:])
    return [[{'lat': turn(*p[:3]), 'lon': turn(*p[3:])} for p in re.findall(PLACE, places[0])] for places in lists if places]


def levels(text):
    """From where and up to where a warning is, in feet, each None where it does not say."""
    def feet(level, unit=''):
        count = int(re.sub(r'\D', '', level) or 0)
        return count if 'FT' in level or 'FL' not in level and (unit or count > 999) else 100 * count  # 180 is FL180 where there is no FT
    text = re.sub(PLACE, '', text)
    if found := re.search(rf'\b(TOP )?({LEVEL})(?:-\d{{3}})?/(?:{LEVEL}-)?({LEVEL})\b', text):  # SFC/FL060-120 goes up to FL120, and with TOP both are for the top
        top, low, high = found.groups()
        return None if top else feet(low, 'FT' in high), feet(high)
    if found := re.search(rf'\bBTN (?:({LEVEL})|\w+) AND ({LEVEL})\b', text):
        return feet(found[1]) if found[1] else None, feet(found[2])
    if found := re.search(rf'\b(TOP |TOPS )?(ABV|BLW|TOP|TOPS) ({LEVEL})\b', text):
        above = found[2] == 'ABV'
        return (None, None) if above and found[1] else (feet(found[3]), None) if above else (None, feet(found[3]))
    found = re.search(r'\bFL ?\d{3}\b', text)
    return (feet(found[0]),) * 2 if found else (None, None)


def end(item, text):
    """When a warning ends: as its text says, because the source has some that go on for hours after that."""
    said, begin = re.search(r'\bVALID (?:\d{6}/|UNTIL )(\d\d)(\d\d)(\d\d)\b', text), dt.datetime.fromtimestamp(item['validTimeFrom'], UTC)
    days = (begin.replace(hour=0, minute=0, second=0) + dt.timedelta(days=days) for days in range(3))
    ends = [day + dt.timedelta(hours=int(said[2]), minutes=int(said[3])) for day in days if said and day.day == int(said[1])]
    return min([item['validTimeTo'], *(int(one.timestamp()) for one in ends if one > begin)])


def name(item):
    """Of an airspace, without the letters for it: LIRR ROMA is Roma."""
    words = (item.get('firName') or '').split()
    return ' '.join(words[1:] if len(words) > 1 and len(words[0]) == 4 else words).title() or None


def area(item):
    """A warning as in the file, or None when it is of something else, or not severe."""
    kind, us = KINDS.get(item['hazard']), 'rawAirSigmet' in item  # the one source has other names for the same than the other
    if not kind or (item['airSigmetType'] != 'SIGMET' if us else item['qualifier'] != 'SEV'):
        return None
    raw = item['rawAirSigmet' if us else 'rawSigmet']
    text, later = present(raw)
    parts = item.get('coords') or []
    if parts and isinstance(parts[0], dict):
        parts = [parts]
    # The source knows the borders of the airspaces, which the text may leave to them. But when that says where it will be too, the source has only that,
    # and an area across 180 degrees is cut in two there.
    rings = [] if later else [outline for outline in map(ring, parts) if outline]
    if not rings or any(abs(point['lon']) == 180 for part in parts[1:] for point in part):
        rings = [outline for outline in map(ring, outlines(text)) if outline] or rings
    if not rings:
        if len(parts) == 1 and len(parts[0]) == 1:  # what one aircraft has met
            return None
        raise ValueError(f'no area: {text}')
    base, top = levels(text)
    if us:
        states = re.search(r'VALID UNTIL \d+\s+([A-Z]{2}(?: [A-Z]{2})*)\b', raw)
        more = {'by': f"the US ({states[1].replace(' ', ', ')})" if states else 'the US'}
        if item.get('movementSpd'):
            more |= {'to': COMPASS[round(item['movementDir'] / 45) % 8], 'speed': item['movementSpd']}
    else:
        moves, change = re.search(r'\bMOV (?:TO )?([NSEW]{1,3})\b(?: (\d+)(?:[-/]\d+)?(KT|KMH))?', text), re.findall(r'\b(INTSF|NC|WKN)\b', text)
        more = {'change': CHANGE[change[-1]] if change else None, 'by': name(item)}
        if moves:
            more |= {'to': moves[1], 'speed': round(int(moves[2]) / (KNOT if moves[3] == 'KMH' else 1)) if moves[2] else None}
        elif re.search(r'\bSTNR\b', text):
            more |= {'speed': 0}
    more = {key: value for key, value in {'base': base, 'top': top, **more}.items() if value is not None}
    return {'kind': kind, 'from': item['validTimeFrom'], 'until': end(item, raw), **more, 'rings': rings}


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
