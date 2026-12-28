#!/usr/bin/env python3
"""Fetch the live files for the globe: fires.json and cyclones.json.

    python3 tools/update_events.py site/data

Needs only Python, no packages and no keys. When a source is down, what the
files in the folder already say from that source is kept while it is still
true, or the whole file is left as it is, with its own time on it. The command
fails only if neither file could be updated.

fires.json      {updated, satellites, at, power, before, detections}: one entry
                for each 0.01 degree square with heat in the last 24 hours. at
                is longitude and latitude in 0.01 degree steps, encoded as in
                the outlines; power is the strongest detection in megawatts;
                before is the latest one, in tens of minutes before updated;
                detections is how many there were. satellites is how many of the
                two satellites are included.
cyclones.json   {updated, cyclones: [{id, name, wind, at, track, ahead, source,
                link}]}: wind is in knots, or null. track is where the storm has
                been, oldest first, ending at its position at the time `at`.
                ahead is where it is forecast to go, and may be empty.
"""
import csv
import datetime as dt
import http.client
import io
import json
import math
import pathlib
import re
import sys
import time
import urllib.request

from polyline import encode

UTC = dt.timezone.utc
FIRMS = 'https://firms.modaps.eosdis.nasa.gov/data/active_fire/'
SATELLITES = ('noaa-20-viirs-c2/csv/J1_VIIRS_C2_Global_24h.csv', 'noaa-21-viirs-c2/csv/J2_VIIRS_C2_Global_24h.csv')
GDACS = 'https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH?eventlist=TC&fromDate={}&toDate={}&alertlevel=Green;Orange;Red'
EONET = 'https://eonet.gsfc.nasa.gov/api/v3/events?category=severeStorms&status=open'
CENTRES = {'NOAA_NHC': 'the National Hurricane Center', 'JTWC': 'the Joint Typhoon Warning Center'}

UNITS = 'one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'
NUMBER = re.compile(rf"(twenty|thirty|forty)?-?({UNITS.replace(' ', '|')})?(-[a-z])?", re.I)  # Three-C, a storm not yet named


def get(url):
    return fetch(url).decode('utf-8')


def fetch(url):
    for wait in (5, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'globe-updater/1'}), timeout=30) as answer:
                return answer.read()
        except (OSError, http.client.HTTPException):  # the second is a download cut short
            if wait is None:
                raise
            time.sleep(wait)


def failed(what, error):
    print(f'{what}: {error!r}', file=sys.stderr)


def iso(when):
    return when.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


def moment(text):
    when = dt.datetime.fromisoformat(text.replace('Z', '+00:00'))
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def fires(now, last):
    """The strongest heat, the latest look and the number of detections in each 0.01 degree square."""
    squares, satellites = {}, 0
    for satellite in SATELLITES:
        try:
            found = detections(get(FIRMS + satellite), now)
        except Exception as error:  # whatever went wrong, this satellite is missing
            failed(f'fires: {satellite}', error)
            continue
        satellites += 1
        for square, power, before in found:
            strongest, latest, count = squares.get(square, (0, before, 0))
            squares[square] = max(strongest, power), min(latest, before), count + 1
    if not satellites:
        raise ValueError('no satellite answered')
    if last and last.get('satellites', 0) > satellites and now - moment(last['updated']) < dt.timedelta(hours=6):
        raise ValueError('a satellite is missing, and the last file has both')
    order = sorted(squares, key=lambda s: (s[1] // 100, s[0], s[1]))  # neighbours together, for a smaller file
    power, before, count = ([squares[s][k] for s in order] for k in range(3))
    at = encode([(x / 100, y / 100) for x, y in order], 100)[0]
    return {'satellites': satellites, 'at': at, 'power': power, 'before': before, 'detections': count}


def detections(text, now):
    """Square, megawatts and tens of minutes before now, for each detection of the last 24 hours."""
    found, rows = [], 0
    for row in csv.DictReader(io.StringIO(text)):
        rows += 1
        clock = row['acq_time'].replace(':', '').zfill(4)
        before = max(0, round((now - moment(f"{row['acq_date']}T{clock[:2]}:{clock[2:]}:00Z")).total_seconds() / 600))
        if before <= 144 and row['confidence'].lower() not in ('l', 'low'):
            square = round(float(row['longitude']) * 100), round(float(row['latitude']) * 100)
            found.append((square, round(float(row['frp'])), before))
    if not rows:
        raise ValueError('an empty file')
    return found


def cyclones(now, last):
    """Storms with a bulletin from the last day. Names, tracks and forecasts are from GDACS, and the
    wind now is from NASA EONET, because GDACS gives only the strongest wind of a storm's life. EONET
    also fills in storms that GDACS does not have."""
    recent = lambda storm: storm is not None and now - moment(storm['at']) < dt.timedelta(hours=24)
    old = {s['id']: s for s in (last or {}).get('cyclones', [])}
    storms, tracks, answered = [], [], 0
    try:
        events = gdacs_list(now)
        answered += 1
    except Exception as error:
        failed('cyclones: GDACS', error)
        storms = [s for i, s in old.items() if i.startswith('gdacs-')]
    else:
        for event in events:
            try:
                storms.append(gdacs_storm(event))
            except Exception as error:
                failed(f"cyclones: GDACS {event.get('eventid')}", error)
                storms.append(old.get(f"gdacs-{event.get('eventid')}"))
    try:
        for event in json.loads(get(EONET))['events']:
            try:
                tracks.append(eonet_storm(event))
            except Exception as error:
                failed(f"cyclones: EONET {event.get('id')}", error)
        answered += 1
    except Exception as error:
        failed('cyclones: EONET', error)
        tracks = [s for i, s in old.items() if not i.startswith('gdacs-')]
    if not answered:
        raise ValueError('no source answered')

    storms, tracks = list(filter(recent, storms)), list(filter(recent, tracks))
    for storm, track in pairs(storms, tracks):
        storm['wind'] = track['wind']
        if storm['name'][0].isdigit() or NUMBER.fullmatch(storm['name']) and not NUMBER.fullmatch(track['name']) and track['name'].isalpha():
            storm['name'] = track['name']
        tracks.remove(track)
    for storm in storms:
        before = old.get(storm['id'])
        if storm['wind'] is None and before and before['at'] == storm['at']:
            storm['wind'] = before['wind']
        if storm['name'][0].isdigit():  # a file number
            storm['name'] = 'Unnamed cyclone'
    return {'cyclones': sorted(storms + tracks, key=lambda s: -(s['wind'] or 0))}


def pairs(storms, tracks):
    """The same storm in both sources: by name first, then the nearest ones, each used once."""
    near = []
    for storm in storms:
        for track in tracks:
            (ax, ay), (bx, by) = storm['track'][-1], track['track'][-1]
            apart = math.hypot((ax - bx + 180) % 360 - 180, ay - by)
            named = storm['name'].lower() == track['name'].lower()
            if apart < (20 if named else 5) and abs(moment(storm['at']) - moment(track['at'])) <= dt.timedelta(hours=18):
                near.append((not named, apart, storm['id'], track['id'], storm, track))
    used, found = set(), []
    for _, _, one, other, storm, track in sorted(near, key=lambda n: n[:4]):
        if one not in used and other not in used:
            used |= {one, other}
            found.append((storm, track))
    return found


def eonet_storm(event):
    """One EONET event as a storm, or None if it is over or not a cyclone."""
    points = sorted((g for g in event['geometry'] if g['type'] == 'Point'), key=lambda g: moment(g['date']))
    if not points or event.get('closed') or points[-1].get('magnitudeUnit') != 'kts':
        return None
    sources = {s['id']: s['url'] for s in event.get('sources', [])}
    source = next((s for s in CENTRES if sources.get(s, '').startswith('https://')), None)
    name = event['title'].split()[-1]  # Hurricane Simon is Simon, but Tropical Cyclone 08P keeps its title
    return {
        'id': event['id'], 'name': name if name.replace('-', '').isalpha() else event['title'],
        'wind': points[-1]['magnitudeValue'], 'at': iso(moment(points[-1]['date'])),
        'track': [[round(c, 2) for c in g['coordinates'][:2]] for g in points], 'ahead': [],
        'source': CENTRES.get(source, 'NASA EONET'), 'link': sources.get(source, 'https://eonet.gsfc.nasa.gov/'),
    }


def gdacs_list(now):
    """GDACS's cyclones of the last days. Its answer is empty when there are none."""
    day = lambda days: (now + dt.timedelta(days=days)).strftime('%Y-%m-%d')
    text = get(GDACS.format(day(-2), day(1)))
    return [f['properties'] for f in json.loads(text)['features'] if f['properties']['eventtype'] == 'TC'] if text.strip() else []


def gdacs_storm(event):
    """One GDACS event as a storm. Its map holds a small circle for each position, labelled with the
    month, day and time, and the time of the bulletin: later positions are the forecast."""
    points, bulletin = {}, None
    for feature in json.loads(get(event['url']['geometry']))['features']:
        p = feature['properties']
        if not p['Class'].startswith('Point_Polygon'):
            continue
        bulletin = moment(p['polygondate'])
        year = bulletin.year + {(12, 1): 1, (1, 12): -1}.get((bulletin.month, int(p['key'].zfill(8)[:2])), 0)  # around New Year
        when = dt.datetime.strptime(f"{year}{p['key'].zfill(8)}", '%Y%m%d%H%M').replace(tzinfo=UTC)
        ring = feature['geometry']['coordinates'][0]
        points[when] = [round((min(c) + max(c)) / 2, 2) for c in list(zip(*ring))[:2]]
    past = [t for t in sorted(points) if t <= bulletin]
    if not past:
        raise ValueError('no positions')
    return {
        'id': f"gdacs-{event['eventid']}", 'name': (event['eventname'] or '').rsplit('-', 1)[0].title() or 'Unnamed cyclone', 'wind': None, 'at': iso(past[-1]),
        'track': [points[t] for t in past], 'ahead': [points[t] for t in sorted(points) if t > bulletin],
        'source': 'GDACS', 'link': event['url']['report'],
    }


def main(folder):
    now, done = dt.datetime.now(UTC), 0
    for name, make in (('fires', fires), ('cyclones', cyclones)):
        file = pathlib.Path(folder) / f'{name}.json'
        try:
            last = json.loads(file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            last = None
        try:
            data = {'updated': iso(now), **make(now, last)}
        except Exception as error:
            failed(f'{name}: kept the last file', error)
            continue
        text = json.dumps(data, separators=(',', ':'), ensure_ascii=False)
        file.write_text(text, encoding='utf-8')
        print(f"{name}: {len(data.get('power', data.get('cyclones', [])))}, {len(text) // 1024} kB")
        done += 1
    sys.exit(0 if done else 1)


if __name__ == '__main__':
    main(sys.argv[1])
