#!/usr/bin/env python3
"""Fetch the live files for the globe: fires.json and cyclones.json.

    python3 tools/update_events.py site/data

Needs only Python, no packages and no keys. Each file is written only when its
source answered properly, so a failure leaves the last good file in place, with
its own time on it. The command fails only if nothing at all could be updated.

fires.json      {updated, at, power, before}: one entry for each 0.01 degree
                square with heat in the last 24 hours. at is longitude and
                latitude in 0.01 degree steps, encoded as in the outlines;
                power is megawatts; before is tens of minutes before updated.
cyclones.json   {updated, cyclones: [{id, name, wind, at, track, ahead, source,
                link}]}: wind is in knots, or null. track is where the storm has
                been, oldest first, ending at its position at the time `at`.
                ahead is where it is forecast to go, and may be empty.
"""
import csv
import datetime as dt
import io
import json
import math
import pathlib
import sys
import time
import urllib.request

from polyline import encode

UTC = dt.timezone.utc
FIRMS = 'https://firms.modaps.eosdis.nasa.gov/data/active_fire/'
SATELLITES = ('noaa-20-viirs-c2/csv/J1_VIIRS_C2_Global_24h.csv', 'noaa-21-viirs-c2/csv/J2_VIIRS_C2_Global_24h.csv')
GDACS = 'https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP'
EONET = 'https://eonet.gsfc.nasa.gov/api/v3/events?category=severeStorms&status=open'
CENTRES = {'NOAA_NHC': 'the National Hurricane Center', 'JTWC': 'the Joint Typhoon Warning Center'}


def get(url):
    for wait in (5, 20, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'globe-updater/1'}), timeout=90) as answer:
                return answer.read().decode('utf-8')
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def iso(when):
    return when.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


def moment(text):
    when = dt.datetime.fromisoformat(text.replace('Z', '+00:00'))
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def fires(now):
    """The strongest heat and the latest look at each 0.01 degree square."""
    squares, answered = {}, 0
    for satellite in SATELLITES:
        try:
            rows = list(csv.DictReader(io.StringIO(get(FIRMS + satellite))))
            for row in rows:
                if row['confidence'].lower() in ('l', 'low'):
                    continue
                clock = row['acq_time'].replace(':', '').zfill(4)
                seen = moment(f"{row['acq_date']}T{clock[:2]}:{clock[2:]}:00Z")
                before = max(0, round((now - seen).total_seconds() / 600))
                if before > 144:
                    continue
                square = round(float(row['longitude']) * 100), round(float(row['latitude']) * 100)
                power, latest = squares.get(square, (0, 999))
                squares[square] = max(power, round(float(row['frp']))), min(latest, before)
            answered += len(rows) > 0
        except (OSError, KeyError, ValueError) as error:
            print(f'fires: {satellite}: {error!r}', file=sys.stderr)
    if not answered:
        raise ValueError('no satellite answered')
    order = sorted(squares, key=lambda s: (s[1] // 100, s[0], s[1]))  # neighbours together, for a smaller file
    return {
        'at': encode([(x / 100, y / 100) for x, y in order], 100)[0],
        'power': [squares[s][0] for s in order], 'before': [squares[s][1] for s in order],
    }


def cyclones(now):
    """Storms with a bulletin from the last day. Names, tracks and forecasts are from GDACS, and the
    wind now is from NASA EONET, because GDACS gives only the strongest wind of a storm's life. Either
    can stand in for the other."""
    storms, tracks, answered = [], [], 0
    recent = lambda when: when is not None and now - when < dt.timedelta(hours=24)
    try:
        tracks = [t for t in map(eonet_track, json.loads(get(EONET))['events']) if t and recent(t['time'])]
        answered += 1
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f'cyclones: EONET: {error!r}', file=sys.stderr)
    try:
        listed = [f['properties'] for f in json.loads(get(GDACS))['features'] if f['properties']['eventtype'] == 'TC']
        for event in listed:
            storm = recent(moment(event['todate'])) and gdacs_storm(event)
            if not storm or not recent(moment(storm['at'])):
                continue
            twin = next((t for t in tracks if same(t, storm)), None)
            if twin:
                storm['wind'] = twin['wind']
                tracks.remove(twin)
            storms.append(storm)
        answered += 1
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f'cyclones: GDACS: {error!r}', file=sys.stderr)
    if not answered:
        raise ValueError('no source answered')
    storms += [{k: v for k, v in t.items() if k != 'time'} for t in tracks]
    return {'cyclones': sorted(storms, key=lambda s: -(s['wind'] or 0))}


def eonet_track(event):
    """One EONET event as a storm, or None if it is over or not a cyclone."""
    points = sorted((g for g in event['geometry'] if g['type'] == 'Point'), key=lambda g: moment(g['date']))
    if not points or event.get('closed') or points[-1].get('magnitudeUnit') != 'kts':
        return None
    sources = {s['id']: s['url'] for s in event.get('sources', [])}
    source = next((s for s in CENTRES if sources.get(s, '').startswith('https://')), None)
    name = event['title'].split()[-1]  # Hurricane Simon is Simon, but Tropical Cyclone 08P keeps its title
    return {
        'id': event['id'], 'name': name if name.replace('-', '').isalpha() else event['title'], 'wind': points[-1]['magnitudeValue'],
        'at': iso(moment(points[-1]['date'])), 'time': moment(points[-1]['date']),
        'track': [[round(c, 2) for c in g['coordinates'][:2]] for g in points], 'ahead': [],
        'source': CENTRES.get(source, 'NASA EONET'), 'link': sources.get(source, 'https://eonet.gsfc.nasa.gov/'),
    }


def gdacs_storm(event):
    """One GDACS event as a storm. Its map holds a small circle for each position, labelled with the
    month, day and time, and the time of the bulletin: later positions are the forecast."""
    points = {}
    for feature in json.loads(get(event['url']['geometry']))['features']:
        p = feature['properties']
        if not p['Class'].startswith('Point_Polygon'):
            continue
        bulletin = moment(p['polygondate'])
        when = dt.datetime.strptime(f"{bulletin.year}{p['key'].zfill(8)}", '%Y%m%d%H%M').replace(tzinfo=UTC)
        for year in (-1, 1):  # around New Year
            if abs(when - bulletin) > dt.timedelta(days=180):
                when = when.replace(year=bulletin.year + year)
        ring = feature['geometry']['coordinates'][0]
        points[when] = [round((min(c) + max(c)) / 2, 2) for c in list(zip(*ring))[:2]]
    past = sorted(t for t in points if t <= bulletin) if points else []
    if not past:
        return None
    name = event['eventname'].rsplit('-', 1)[0]
    return {
        'id': f"gdacs-{event['eventid']}", 'name': name.title(), 'wind': None, 'at': iso(past[-1]),
        'track': [points[t] for t in past], 'ahead': [points[t] for t in sorted(points) if t > bulletin],
        'source': 'GDACS', 'link': event['url']['report'],
    }


def same(track, storm):
    """Whether two sources put a storm in the same place at about the same time."""
    (ax, ay), (bx, by) = track['track'][-1], storm['track'][-1]
    return abs(track['time'] - moment(storm['at'])) <= dt.timedelta(hours=18) and math.hypot((ax - bx + 180) % 360 - 180, ay - by) < 5


def main(folder):
    now, done = dt.datetime.now(UTC), 0
    for name, make in (('fires', fires), ('cyclones', cyclones)):
        try:
            data = {'updated': iso(now), **make(now)}
        except (OSError, KeyError, TypeError, ValueError) as error:
            print(f'{name}: kept the last file: {error!r}', file=sys.stderr)
            continue
        text = json.dumps(data, separators=(',', ':'), ensure_ascii=False)
        (pathlib.Path(folder) / f'{name}.json').write_text(text, encoding='utf-8')
        print(f"{name}: {len(data.get('power', data.get('cyclones', [])))}, {len(text) // 1024} kB")
        done += 1
    sys.exit(0 if done else 1)


if __name__ == '__main__':
    main(sys.argv[1])
