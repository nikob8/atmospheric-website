#!/usr/bin/env python3
"""Fetch the weather watches of the US National Weather Service: watches.json.

    python3 tools/update_watches.py site/data

When the source is down, the last file is left as it is, with its own time on it.

watches.json    {updated, areas, lines}. Times are in seconds since 1970. Rings are
                longitude and latitude in 0.01 degree steps, encoded as in the outlines.
                areas: [{kind, name, from, until, open, url, rings}], one for each part
                of a watch that has its own times. A place is in it when it is inside an
                odd number of its rings. open is there when the watch is until further
                notice; until is then only when to stop showing it.
                lines: [{kind, url, until, rings}], the outline of all the watches of
                one kind together, until the first of them ends. The next line of the
                same kind is the outline from then on, and so on. Tornado and severe
                thunderstorm watches have an outline each, with the url of the watch.
"""
import collections
import datetime as dt
import json
import pathlib
import sys
import urllib.parse

from shapely import union_all
from shapely.geometry import Polygon, shape

from polyline import encode
from update_events import UTC, get, iso, moment

SOURCE = 'https://mesonet.agron.iastate.edu/api/1/vtec/county_zone.geojson'
PAGE = 'https://mesonet.agron.iastate.edu/vtec/?'
BOX = 'https://www.spc.noaa.gov/products/watch/ww{:04}.html'
AHEAD = dt.timedelta(hours=12)  # how long the page may use a file; the same as in js/watches.js

# By the code of the hazard, see https://www.weather.gov/vtec/. Those not here are 'other': heat, fire weather and so on.
KINDS = {code: kind for kind, codes in {
    'tornado': 'TO',
    'storm': 'SV',
    'tropical': 'HU HI TR TI TY SS',
    'winter': 'WS BZ LE LB IS HS SN ZR IP EC CW WC FZ HZ',
    'wind': 'HW GL SR HF SE UP',
    'flood': 'FA FF FL CF LS TS',
}.items() for code in codes.split()}
SEA = {'GL', 'SR', 'HF', 'SE'}  # for the sea only
OWN = {'HFO', 'GUM', 'PPG', 'AFC', 'AFG', 'AJK', 'JSJ', 'SJU'}  # not served by the Storm Prediction Center, and announce their own

Area = collections.namedtuple('Area', 'kind name start end open url sea')


def watches(features):
    """The counties and zones of each part of a watch."""
    numbered = lambda p: p['phenomena'] in ('TO', 'SV') and p['wfo'] not in OWN  # one watch for several offices, with the number of its box
    of = lambda p: (None if numbered(p) else p['wfo'], p['phenomena'], p['eventid'])
    found, begun = collections.defaultdict(list), {}
    chosen = [(f['properties'], f['geometry']) for f in features if f['properties']['significance'] == 'A' and f['geometry']]
    for p, _ in chosen:  # counties may be added later, even in the next year, but the watch keeps the year it began in
        begun[of(p)] = min(moment(p['utc_product_issue']), begun.get(of(p), dt.datetime.max.replace(tzinfo=UTC)))
    for p, geometry in chosen:
        code, name, start, end = p['phenomena'], p['event_label'].capitalize(), moment(p['utc_issue']), moment(p['utc_expire'])
        url = PAGE + urllib.parse.urlencode({'year': begun[of(p)].year, 'wfo': p['wfo'], 'phenomena': code, 'significance': 'A', 'eventid': p['eventid']})
        if numbered(p):
            name, start, url = f"{name} {p['eventid']}", begun[of(p)], BOX.format(p['eventid'])
        if code == 'SR':
            name = f'Marine {name.lower()}'
        # The source writes 'until further notice' as 21 days after the last word on it.
        endless = end - start >= dt.timedelta(days=21) or end - moment(p['utc_product_issue']) >= dt.timedelta(days=21)
        found[Area(KINDS.get(code, 'other'), name, start, end, endless, url, code in SEA)].append(shape(geometry))
    return found


def together(shapes, gap, wider=0):
    """One shape, without the slits up to twice the gap wide that the source leaves between neighbours."""
    return union_all([s.buffer(gap) for s in shapes]).buffer(wider - gap)


def rings(shape):
    """Its outline as text, without specks and pinholes of about a kilometre."""
    parts = sorted(getattr(shape, 'geoms', [shape]), key=lambda part: -part.area)
    found = [ring for i, part in enumerate(parts) if not i or part.area > .0005 for ring in (part.exterior, *(hole for hole in part.interiors if Polygon(hole).area > .0005))]
    return [text for ring in found if (text := encode(ring.simplify(.01).coords, 100)[0])]


def outlines(areas, now):
    """What to draw for each kind, until its first watch ends, then until the next one does, and so on."""
    drawn = lambda area: (area.kind, area.url if area.kind in ('tornado', 'storm') else '')
    for kind, url in sorted({drawn(area) for area in areas}):
        start = now
        while start < now + AHEAD:
            left = {area: shapes for area, shapes in areas.items() if drawn(area) == (kind, url) and area.end > start}
            if not left:
                break
            start = min(area.end for area in left)
            yield {'kind': kind, 'url': url, 'until': seconds(start), 'rings': rings(together([s for shapes in left.values() for s in shapes], .03))}


def seconds(when):
    return int(when.timestamp())


def main(folder):
    now, features = dt.datetime.now(UTC), json.loads(get(SOURCE))['features']
    if not features:  # somewhere there is always a warning or an advisory
        raise ValueError('an empty file')
    areas = {area: shapes for area, shapes in watches(features).items() if area.end > now}
    data = {
        'updated': iso(now),
        'areas': [{
            'kind': area.kind, 'name': area.name, 'from': seconds(area.start), 'until': seconds(area.end), **({'open': True} if area.open else {}), 'url': area.url,
            # Those on land reach a little over the coast, so that no town on it falls outside. Those at sea keep off the islands.
            'rings': rings(together(shapes, .01) if area.sea else together(shapes, .03, .01)),
        } for area, shapes in areas.items()],
        'lines': list(outlines(areas, now)),
    }
    text = json.dumps(data, separators=(',', ':'))
    (pathlib.Path(folder) / 'watches.json').write_text(text, encoding='utf-8')
    print(f"watches: {len({area.url for area in areas})}, {len(text) // 1024} kB")


if __name__ == '__main__':
    main(sys.argv[1])
