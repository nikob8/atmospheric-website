#!/usr/bin/env python3
"""Fetch the weather warnings and watches of the US National Weather Service:
us-warnings.json and us-watches.json.

    python3 tools/update_alerts.py site/data

When the source is down, the last files are left as they are, with their own time on them.
Warnings with a small area of their own, such as for tornadoes and flash floods, are not
here: the page asks for those itself.

{updated, areas, lines}, times in seconds since 1970. Rings are longitude and latitude
in 0.01 degree steps, encoded as in the outlines.

areas   [{kind, name, from, until, open, url, rings}], one for each part of a warning or
        watch that has its own times. A place is in it when it is inside an odd number of
        its rings. open is there when it is until further notice; until is then only when
        to stop showing it. A flood warning for a river has its own narrow area and also
        river, where that is, and severity: 1 minor, 2 moderate or 3 major flooding. Where
        its own area is not known, it goes by county.
lines   [{kind, url, from, until, rings}], what to draw from one time to another: the
        outline of neighbouring areas of one kind together, which may go on past 180 degrees
        west. Tornado and severe
        thunderstorm watches have an outline each, with the url of the watch. Areas that
        have a river are not in it, and are drawn by themselves.
"""
import collections
import datetime as dt
import json
import pathlib
import sys
import urllib.parse

from shapely import STRtree, union_all
from shapely.affinity import translate
from shapely.geometry import Polygon, shape

from polyline import encode
from update_events import UTC, failed, get, iso, moment

SOURCE = 'https://mesonet.agron.iastate.edu/api/1/vtec/county_zone.geojson'
RIVERS = 'https://mesonet.agron.iastate.edu/api/1/nws/current_flood_warnings.geojson'
POLYGONS = 'https://mesonet.agron.iastate.edu/geojson/sbw.geojson'  # has the times that RIVERS does not
PAGE = 'https://mesonet.agron.iastate.edu/vtec/?'
BOX = 'https://www.spc.noaa.gov/products/watch/ww{:04}.html'
ENDLESS = dt.timedelta(days=21)  # how the source writes 'until further notice': so long after the last word on it
AHEAD = dt.timedelta(hours=12)  # how long the page may use a file; the same as in js/alerts.js

# By the code of the hazard, see https://www.weather.gov/vtec/. A watch for anything else is 'other' too.
KINDS = {code: kind for kind, codes in {
    'tornado': 'TO',
    'storm': 'SV',
    'tropical': 'HU HI TR TI TY SS',
    'winter': 'WS BZ LE LB IS HS SN ZR IP EC CW WC FZ HZ',
    'wind': 'HW GL SR HF SE UP',
    'flood': 'FA FF FL CF LS TS',
    'other': 'FW XH EH',
}.items() for code in codes.split()}
LIVE = {'TO', 'SV', 'FA', 'FF'}  # warnings the page asks for itself
SEA = {'GL', 'SR', 'HF', 'SE', 'UP'}  # for the sea only
OWN = {'HFO', 'GUM', 'PPG', 'AFC', 'AFG', 'AJK', 'JSJ', 'SJU'}  # not served by the Storm Prediction Center, and announce their own

Area = collections.namedtuple('Area', 'kind name start end open url sea river severity')
River = collections.namedtuple('River', 'name severity stretch open')


def alerts(features, rivers, significance, now):
    """The counties and zones, or the stretch of a river, of each part of a warning or watch."""
    watch = significance == 'A'
    numbered = lambda p: watch and p['phenomena'] in ('TO', 'SV') and p['wfo'] not in OWN  # one watch for several offices, with the number of its box
    # Counties may be added to a watch later, even in the next year, but it keeps the year it began in. A river can flood
    # from one year into the next, when the numbers start again.
    of = lambda p: (None if numbered(p) else p['wfo'], p['phenomena'], p['eventid'], p['utc_product_issue'][:4] if p['ph_sig'] == 'FL.W' else None)
    found, begun = collections.defaultdict(list), {}
    chosen = [(f['properties'], f['geometry']) for f in features if f['properties']['significance'] == significance and f['geometry']
              and (watch or f['properties']['phenomena'] in KINDS.keys() - LIVE)]
    for p, _ in chosen:
        begun[of(p)] = min(moment(p['utc_product_issue']), begun.get(of(p), dt.datetime.max.replace(tzinfo=UTC)))
    for p, geometry in chosen:
        code, name, start, end = p['phenomena'], p['event_label'].capitalize(), moment(p['utc_issue']), moment(p['utc_expire'])
        url = PAGE + urllib.parse.urlencode({'year': begun[of(p)].year, 'wfo': p['wfo'], 'phenomena': code, 'significance': significance, 'eventid': p['eventid']})
        if numbered(p):
            name, start, url = f"{name} {p['eventid']}", begun[of(p)], BOX.format(p['eventid'])
        if code == 'SR':
            name = f'Marine {name.lower()}'
        river = rivers.get((p['wfo'], p['eventid'])) if p['ph_sig'] == 'FL.W' else None
        endless = max(end - start, end - moment(p['utc_product_issue'])) >= ENDLESS and end - now > dt.timedelta(days=14)
        if river and river.open is not None:  # the first word on it may be weeks old, so that a known end is as far from it
            endless = river.open
        area = Area(KINDS.get(code, 'other'), name, start, end, endless, url, code in SEA, *(river[:2] if river else (None, None)))
        if not river:
            found[area].append(shape(geometry))
        elif area not in found:  # and not once for each county that it runs through
            found[area] = [river.stretch]
    return found


def along(features, polygons):
    """Where each river is that has a flood warning, how bad it will be, the area it is for, and whether that is until further notice."""
    of, found = lambda p: (p['wfo'], p['eventid'], p['phenomena'], p['significance']), {}
    endless = {of(p): moment(p['expire_utc']) - moment(p['polygon_begin']) == ENDLESS for p in (f['properties'] for f in polygons)}
    for p, geometry in ((f['properties'], f['geometry']) for f in features):
        if p['phenomena'] == 'FL' and p['significance'] == 'W' and geometry and p['river_name']:
            river, place = (text.replace("'S ", "'s ") for text in (p['river_name'], p['name'] or p['river_name']))
            severity = int(p['severity']) if p['severity'] in ('1', '2', '3') else None
            key = p['wfo'], p['eventid']  # there are two when one is from last year, and nothing tells which is which
            found[key] = None if key in found else River(river if place == river else f'{river} at {place}', severity, shape(geometry), endless.get(of(p)))
    return found


def pieces(shape):
    return getattr(shape, 'geoms', [shape])


def together(shapes, gap, wider=0):
    """One shape, without the slits up to twice the gap wide that the source leaves between neighbours."""
    return union_all([s.buffer(gap) for s in shapes]).buffer(wider - gap)


def rings(shape, exact=False):
    """Its outline as text, without specks and pinholes of about a kilometre unless it is to be exact."""
    parts = sorted(pieces(shape), key=lambda part: -part.area)
    found = [ring for i, part in enumerate(parts) if exact or not i or part.area > .0005
             for ring in (part.exterior, *(hole for hole in part.interiors if exact or Polygon(hole).area > .0005))]
    return [text for ring in found if (text := encode((ring if exact else ring.simplify(.01)).coords, 100)[0])]


def outlines(areas, now):
    """What to draw for each kind: every patch of neighbouring areas, until the first of them ends, then until the next one does, and so on."""
    drawn = lambda area: (area.kind, area.url if area.kind in ('tornado', 'storm') else '')
    for kind, url in sorted({drawn(area) for area in areas if not area.river}):
        # The source cuts its zones at 180 degrees. All of them go to the west of 0, so that no line is left there.
        ends, parts = zip(*((area.end, (translate(piece, -360) if piece.bounds[0] > 0 else piece).buffer(.03)) for area, shapes in areas.items() if drawn(area) == (kind, url) and not area.river for s in shapes for piece in pieces(s)))
        inside = STRtree([part.representative_point() for part in parts])
        for patch in pieces(union_all(parts)):
            left, start = inside.query(patch, predicate='intersects'), now
            while start < now + AHEAD and len(left):
                end = min(ends[i] for i in left)
                if around := rings(union_all([parts[i] for i in left]).buffer(-.03)):
                    yield {'kind': kind, 'url': url, 'from': seconds(start), 'until': seconds(end), 'rings': around}
                left, start = [i for i in left if ends[i] > end], end


def seconds(when):
    return int(when.timestamp())


def described(area, shapes):
    """An area as it is in the file."""
    if area.river:
        around = rings(shapes[0], exact=True)
    else:  # those on land reach a little over the coast, so that no town on it falls outside. Those at sea keep off the islands
        around = rings(together(shapes, .01) if area.sea else together(shapes, .03, .01))
    more = {'open': area.open, 'river': area.river, 'severity': area.severity}
    return {
        'kind': area.kind, 'name': area.name, 'from': seconds(area.start), 'until': seconds(area.end),
        **{key: value for key, value in more.items() if value}, 'url': area.url, 'rings': around,
    }


def extra(url):
    """What a source says that can be done without."""
    try:
        return json.loads(get(url))['features']
    except Exception as error:
        failed(f'us-warnings: {url}', error)
        return []


def main(folder):
    now, features, rivers = dt.datetime.now(UTC), json.loads(get(SOURCE))['features'], along(extra(RIVERS), extra(POLYGONS))
    if not features:  # somewhere there is always a warning or an advisory
        raise ValueError('an empty file')
    for significance, file in (('W', 'us-warnings'), ('A', 'us-watches')):
        areas = {area: shapes for area, shapes in alerts(features, rivers, significance, now).items() if area.end > now}
        data = {'updated': iso(now), 'areas': [described(area, shapes) for area, shapes in areas.items()], 'lines': list(outlines(areas, now))}
        text = json.dumps(data, separators=(',', ':'))
        (pathlib.Path(folder) / f'{file}.json').write_text(text, encoding='utf-8')
        print(f"{file}: {len({area.url for area in areas})}, {len(text) // 1024} kB")


if __name__ == '__main__':
    main(sys.argv[1])
