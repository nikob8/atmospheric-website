#!/usr/bin/env python3
"""Fetch the weather watches of the US National Weather Service: watches.json.

    python3 tools/update_watches.py site/data

Tornado and severe thunderstorm watches are left out, because the page fetches those
itself. When the source is down, the last file is left as it is, with its own time on it.

watches.json    {updated, areas, lines}. Times are in seconds since 1970. Rings are
                longitude and latitude in 0.01 degree steps, encoded as in the outlines.
                areas: [{kind, name, from, until, url, rings}], one for each part of a
                watch that has its own times. A place is in it when it is inside an odd
                number of its rings.
                lines: [{kind, until, rings}], the outline of all the watches of one
                kind together, until the first of them ends. The next line of the same
                kind is the outline from then on, and so on.
"""
import collections
import datetime as dt
import json
import pathlib
import sys
import urllib.parse

from shapely import union_all
from shapely.geometry import shape

from polyline import encode
from update_events import UTC, get, iso, moment

SOURCE = 'https://mesonet.agron.iastate.edu/api/1/vtec/county_zone.geojson'
PAGE = 'https://mesonet.agron.iastate.edu/vtec/?'
AHEAD = dt.timedelta(hours=12)  # how long the page may use a file; the same as in js/watches.js

# By the code of the hazard, see https://www.weather.gov/vtec/. Those not here are 'other': heat, fire weather and so on.
KINDS = {code: kind for kind, codes in {
    'tropical': 'HU HI TR TI TY SS',
    'winter': 'WS BZ LE LB IS HS SN ZR IP EC CW WC FZ HZ',
    'wind': 'HW GL SR HF SE UP',
    'flood': 'FA FF FL CF LS TS',
}.items() for code in codes.split()}
ELSEWHERE = {'TO', 'SV'}


def watches(features):
    """The counties and zones of each watch, by what is the same for all of them."""
    found = collections.defaultdict(list)
    for feature in features:
        p = feature['properties']
        if p['significance'] == 'A' and p['phenomena'] not in ELSEWHERE and feature['geometry']:
            page = {'year': moment(p['utc_product_issue']).year, 'wfo': p['wfo'], 'phenomena': p['phenomena'], 'significance': 'A', 'eventid': p['eventid']}
            key = KINDS.get(p['phenomena'], 'other'), p['event_label'].capitalize(), moment(p['utc_issue']), moment(p['utc_expire']), PAGE + urllib.parse.urlencode(page)
            found[key].append(shape(feature['geometry']))
    return found


def together(shapes):
    """One shape, without the slits that the source leaves between neighbours and along the coast."""
    return union_all([s.buffer(.03) for s in shapes]).buffer(-.03)


def rings(shape, detail):
    """Its outline as text, without the smallest holes and islands."""
    parts = sorted(getattr(shape, 'geoms', [shape]), key=lambda part: -part.area)
    parts = parts[:1] + [part for part in parts[1:] if part.area > .005]
    kept = [ring for part in parts for ring in (part.exterior, *(hole for hole in part.interiors if abs(hole.envelope.area) > .05))]
    return [text for ring in kept if (text := encode(ring.simplify(detail).coords, 100)[0])]


def outlines(areas, now):
    """What to draw for each kind, until its first watch ends, then until the next one does, and so on."""
    for kind in sorted({area[0] for area in areas}):
        start = now
        while start < now + AHEAD:
            left = {area: shape for area, shape in areas.items() if area[0] == kind and area[3] > start}
            if not left:
                break
            end = min(area[3] for area in left)
            yield {'kind': kind, 'until': seconds(end), 'rings': rings(together(left.values()), .01)}
            start = end


def seconds(when):
    return int(when.timestamp())


def main(folder):
    now, features = dt.datetime.now(UTC), json.loads(get(SOURCE))['features']
    if not features:  # somewhere there is always a warning or an advisory
        raise ValueError('an empty file')
    areas = {key: together(shapes) for key, shapes in watches(features).items() if key[3] > now}
    data = {
        'updated': iso(now),
        'areas': [{'kind': kind, 'name': name, 'from': seconds(start), 'until': seconds(end), 'url': url, 'rings': rings(shape, .03)}
                  for (kind, name, start, end, url), shape in areas.items()],
        'lines': list(outlines(areas, now)),
    }
    text = json.dumps(data, separators=(',', ':'))
    (pathlib.Path(folder) / 'watches.json').write_text(text, encoding='utf-8')
    print(f"watches: {len({area[4] for area in areas})}, {len(text) // 1024} kB")


if __name__ == '__main__':
    main(sys.argv[1])
