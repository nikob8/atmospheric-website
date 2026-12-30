#!/usr/bin/env python3
"""Fetch where forecasters expect severe thunderstorms in the US today and in the next seven days: storm-outlook.json.

    python3 tools/update_outlook.py site/data

It is the outlook of the Storm Prediction Center of the US National Weather Service. Each of its days goes from 12 UTC
to 12 UTC. What is missing in an answer is taken from the last file while it holds, such as the rest of the night when
the outlook for the coming day is already there. The command fails if nothing could be updated, and then leaves the
file as it is, with its own time on it.

{updated, days: [{from, until, issued, url, why, areas, chances}]}, from the first day on, times in seconds since 1970.
Rings are longitude and latitude in 0.01 degree steps, encoded as in the outlines.

why      only if there are no areas: what the forecasters say instead, 'too uncertain' or 'too low', or 'none' if they say
         neither of it, from the fourth day on. Nothing for the first three days, when it means no thunderstorms.
areas    [{risk, percent, rings, names}], from the lowest risk to the highest, each also around the ones after it. risk: 0
         thunderstorms that are hardly ever severe, 1 marginal, 2 slight, 3 enhanced, 4 moderate, 5 high. From the fourth
         day on there are only chances, and percent has them. By the center's own words 15% is as much as a slight risk,
         and 30% as an enhanced one. names: [longitude, latitude, radius] in degrees, for each part where no higher risk
         is, the middle of the largest circle in it, to write on.
chances  {tornado, wind, hail} for the first two days and {any} for the third: [{percent, rings}] from the lowest on, for
         severe weather within 25 miles of a place, and [{level, rings}], how strong it could then be, from 1 to 3.
"""
import datetime as dt
import json
import pathlib
import re
import sys

from shapely import make_valid, maximum_inscribed_circle, union_all
from shapely.geometry import shape

from polyline import encode
from update_events import UTC, failed, get, iso

FOLDER = 'https://www.spc.noaa.gov/products/outlook/'
RISKS = {'TSTM': 0, 'MRGL': 1, 'SLGT': 2, 'ENH': 3, 'MDT': 4, 'HIGH': 5}
HAZARDS = {1: {'tornado': 'torn', 'wind': 'wind', 'hail': 'hail'}, 2: {'tornado': 'torn', 'wind': 'wind', 'hail': 'hail'}, 3: {'any': 'prob'}}
DAYS = range(1, 9)
WHY = {'predictability': 'too uncertain', 'potential': 'too low'}
ROOM = .15  # degrees: a part with less room than this has no name


def layers(day, what):
    """One of the center's files: when it is from and for, and [(label, shape)]."""
    features = json.loads(get(f'{FOLDER}day{day}otlk_{what}.lyr.geojson'))['features']
    times = {tuple(clock(f['properties'][name]) for name in ('VALID', 'EXPIRE', 'ISSUE')) for f in features}
    if len(times) != 1:
        raise ValueError(f'day {day}, {what}: {len(times)} times in one file')
    return times.pop(), [(f['properties']['LABEL'], shape(f['geometry'])) for f in features]


def clock(text):
    return int(dt.datetime.strptime(text, '%Y%m%d%H%M').replace(tzinfo=UTC).timestamp())


def outlook(day):
    """One day, as it is in the file."""
    times, found = layers(day, 'cat' if day <= 3 else 'prob')
    areas = []
    for label, around in found:
        if around.is_empty:
            continue
        if day <= 3:
            areas.append(({'risk': RISKS[label]}, around))
        else:
            percent = percentage(label)
            areas.append(({'risk': 2 if percent < 30 else 3, 'percent': percent}, around))
    areas.sort(key=lambda area: (area[0]['risk'], area[0].get('percent', 0)))
    chances = {}
    for name, what in HAZARDS.get(day, {}).items():
        when, parts = layers(day, what)
        if when != times:  # one of the files is newer than another, so they do not belong together
            raise ValueError(f'day {day}: {what} is not from the same time')
        parts = [(label, around) for label, around in parts if not around.is_empty]
        percents = sorted(((percentage(label), around) for label, around in parts if not label.startswith('CIG')), key=lambda one: one[0])
        levels = sorted(((int(label[3:]), around) for label, around in parts if label.startswith('CIG')), key=lambda one: one[0])
        chances[name] = [{'percent': percent, 'rings': rings(around)} for percent, around in percents] + [{'level': level, 'rings': rings(around)} for level, around in levels]
    begin, end, issued = times
    said = {'from': begin, 'until': end, 'issued': issued, 'url': f"{FOLDER}day{day if day <= 3 else '48'}otlk.html"}
    if not areas:
        said['why'] = next((why for word, why in WHY.items() if word in found[0][0].lower()), '' if day <= 3 else 'none') if found else ''
    return {**said, 'areas': [{**area, 'rings': rings(around), 'names': names(around, [more for _, more in areas[i + 1:]])} for i, (area, around) in enumerate(areas)], 'chances': chances}


def percentage(label):
    if not re.fullmatch(r'0\.\d\d?', label):
        raise ValueError(f'not a chance: {label!r}')
    return round(float(label) * 100)


def pieces(around):
    return [part for part in getattr(around, 'geoms', [around]) if part.geom_type == 'Polygon']


def rings(around):
    return [text for part in pieces(around) for ring in (part.exterior, *part.interiors) if (text := encode(ring.simplify(.01).coords, 100)[0])]


def names(around, higher):
    """Where there is room to write in each part of an area that has no higher risk."""
    left = make_valid(around)
    if higher:
        left = left.difference(union_all([make_valid(more) for more in higher]))
    found = []
    for part in pieces(left):
        circle = maximum_inscribed_circle(part, tolerance=.02)
        if circle.length >= ROOM:
            found.append([*(round(x, 2) for x in circle.coords[0]), round(circle.length, 2)])
    return sorted(found, key=lambda name: -name[2])


def main(folder):
    file, now = pathlib.Path(folder) / 'storm-outlook.json', dt.datetime.now(UTC)
    try:
        last = json.loads(file.read_text(encoding='utf-8'))['days']
    except (OSError, ValueError, KeyError):
        last = []
    days, answered = {}, 0
    for day in DAYS:
        try:
            found = outlook(day)
        except Exception as error:  # whatever went wrong, this day is missing
            failed(f'storm-outlook: day {day}', error)
            continue
        answered += 1
        last.append(found)
    if not answered:
        raise ValueError('no day answered')
    for day in last:  # of two for the same day, the one that was issued last. The first day is issued again in the course of it, and then begins later
        if day['until'] > now.timestamp() and day['issued'] >= days.get(day['until'], day)['issued']:
            days[day['until']] = day
    page, kept = f'{FOLDER}day1otlk.html', [days[until] for until in sorted(days)]
    if len(kept) > 1 and kept[0]['url'] == kept[1]['url'] == page:  # it is about the coming day already, and that of the rest of the night has moved
        kept[0]['url'] = f"{FOLDER}archive/{dt.datetime.fromtimestamp(kept[0]['from'], UTC):%Y/day1otlk_%Y%m%d_%H%M}.html"
    data = {'updated': iso(now), 'days': kept}
    text = json.dumps(data, separators=(',', ':'))
    file.write_text(text, encoding='utf-8')
    print(f"storm-outlook: {answered} of {len(DAYS)} days, highest risks {[max((area['risk'] for area in day['areas']), default=None) for day in data['days']]}, {len(text) / 1024:.1f} kB")


if __name__ == '__main__':
    main(sys.argv[1])
