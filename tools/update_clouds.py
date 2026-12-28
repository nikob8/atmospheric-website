#!/usr/bin/env python3
"""Fetch the newest satellite picture of the Earth's clouds, and those of the hours before:
clouds.json and clouds-past.json.

    pip install -r tools/requirements.txt
    python3 tools/update_clouds.py site/data

Needs no keys. NOAA joins what the weather satellites over the equator see into
one picture an hour, GMGSI, about 40 minutes after the hour. It shows how warm
the Earth looks from space. A cloud looks colder than the ground below it, so
this compares the picture with the temperature of the ground and the sea in the
GFS weather model at the same hour. Without that, Siberia in winter would look
like one big cloud. Low clouds are hardly colder than the ground, so those are
taken for clouds only where the model has some too. When anything goes wrong, the
last files are left as they are.

clouds.json     {updated, west, north, south, picture}: updated is when the
                satellites looked. picture is a WebP image in base64, black
                where it is clear and white for the thickest and highest clouds.
                It goes once around the Earth, eastwards from the longitude
                west, and its rows are evenly spaced on a Mercator map between
                the latitudes north and south. The satellites do not see the
                poles, so the clouds fade out towards the top and the bottom.
clouds-past.json
                {updated, steps: [{time, picture, reach, flow}]}: the same for up
                to five hours before, oldest first, on the same map. updated is
                that of the clouds.json it belongs to. flow is how the clouds move
                from this picture to the next one, or from the last one to that in
                clouds.json, so that the page can fill in the time between, and
                carry the clouds on for the radar, which is newer. It is a
                lossless WebP image, in which red less 128, times reach, is how far
                they go east, as a share of the width of the picture. Green is the
                same for how far they go south, as a share of its height.
"""
import base64
import concurrent.futures
import datetime as dt
import io
import itertools
import json
import pathlib
import re
import sys

from update_weather import FILE, SOURCES, UTC, blur, get, messages, newest, read

BUCKET = 'https://noaa-gmgsi-pds.s3.amazonaws.com/'
PAST = 5  # hours of movement
HOURS = PAST + 3  # to look in, because for much of an hour the newest picture is from two hours before
MOST = PAST + 2  # pictures to fetch, so that one may be missing or damaged
FASTEST = 300  # km/h, so that a cloud that comes or goes is not taken for one that moved
WIDTH, QUALITY = 4096, 55
AROUND = 5000  # columns in a full circle, though most files leave out the last one
SMALL = 2500, 1500  # to find the movement in
FLOW = 625, 375  # to write it down in
FADE = 62, 70  # degrees from the equator where the clouds start to fade, and where they are gone
GROUND, LAND, ICE, SKY = 'TMP:surface', 'LAND:surface', 'ICEC:surface', 'TCDC:entire atmosphere'
LOW = .6  # how much cloud a low one is at most, when it is not colder than that


def pictures(now):
    """The time and address of each picture of the last hours, newest first."""
    for back in range(HOURS):
        when = (now - dt.timedelta(hours=back)).replace(minute=0, second=0, microsecond=0)
        try:
            listing = get(f'{BUCKET}?list-type=2&prefix=GMGSI_LW/{when:%Y/%m/%d/%H}/').decode()
        except Exception as error:  # the other hours may do
            print(f'clouds: {when:%d %b %H:%M} UTC: {error!r}', file=sys.stderr)
            continue
        keys = sorted(re.findall(r'<Key>([^<>&]+\.nc)</Key>', listing))
        if keys:
            yield when, BUCKET + keys[-1]


def look(data):
    """How warm the Earth looks, in kelvin, with NaN where nothing was seen, and the latitudes and longitudes."""
    import h5py
    import numpy as np
    with h5py.File(io.BytesIO(data)) as file:
        shade, flag = file['data'][0], file['dqf'][0]
        lat, lon = file['lat'][:, 0].astype(float), file['lon'][0].astype(float)
    lon[0] -= 360 * (lon[0] > 0)  # the first column is written as 180 degrees east
    rows, step = mercator(lat), 360 / AROUND
    if not (AROUND - 1 <= len(lon) <= AROUND and np.allclose(np.diff(lon), step, atol=.001) and np.allclose(np.diff(rows), np.diff(rows).mean(), rtol=.01) and lat[0] > lat[-1]):
        raise ValueError(f'not the expected grid: {shade.shape}, from {lat[0]}, {lon[0]} to {lat[-1]}, {lon[-1]}')
    warmth = np.where(shade > 176, 418 - shade, 330 - shade / 2)  # the usual scale for shades of grey in infrared pictures
    warmth[(flag > 0) | (shade < 0) | (shade >= 255)] = np.nan
    return warmth, lat, lon


def mercator(lat):
    import numpy as np
    return np.arcsinh(np.tan(np.radians(lat)))


def at(field, lat, lon):
    """A field of the weather model at the points of the picture."""
    import numpy as np
    y, x = (90 - lat) * 4, lon % 360 * 4
    top, left = np.floor(y).astype(int), np.floor(x).astype(int)
    down, right = (y - top)[:, None], x - left
    row = lambda r: field[r][:, left % 1440] * (1 - right) + field[r][:, (left + 1) % 1440] * right
    return row(top) * (1 - down) + row(top + 1) * down


def ground(when):
    """The temperature of the ground and the sea at that hour, how much of each place is land or ice, and how
    likely clouds are there, 0 to 1, by the model."""
    for source in SOURCES:
        try:
            run = newest(source, when)
            found = messages(source + FILE.format(run, round((when - run).total_seconds() / 3600)), [GROUND, LAND, ICE, SKY])
            fields = {name: read(message, when) for name, message in found.items()}
            return fields[GROUND], fields[LAND] + fields[ICE], blur(fields[SKY] / 100, 3) ** 2  # smooth, since the model has them a little beside
        except Exception as error:  # whatever went wrong, there is another copy
            print(f'clouds: {source}: {error!r}', file=sys.stderr)
    raise ValueError('no ground temperature')


def cover(warmth, lat, lon, temperature, solid, likely):
    """How much cloud, 0 to 1. Even a clear sky looks a few degrees colder than the ground, because of the
    moisture in the air, and more so over land, where the model knows the temperature less well, most of
    all where the sun bakes it. Where clouds are likely, half of that is enough for a low one."""
    import numpy as np
    below, land = at(temperature, lat, lon), np.clip(at(solid, lat, lon), 0, 1)
    doubt, chance = 6 + land * (3 + .4 * np.clip(below - 300, 0, None)), np.clip(at(likely, lat, lon), 0, 1)
    beyond = lambda doubt: np.clip(np.nan_to_num(below - warmth - doubt, nan=0), 0, None)
    much = lambda colder, soft: 1 - np.exp(-colder ** 2 / (soft * (colder + 6)))
    amount = 1 - (1 - much(beyond(doubt), 28)) * (1 - LOW * chance * much(beyond(doubt * (1 - chance / 2)), 6))
    t = np.clip((np.abs(lat) - FADE[0]) / (FADE[1] - FADE[0]), 0, 1)
    return amount * (1 - t * t * (3 - 2 * t))[:, None]


def picture(amount):
    """As an image with the whole circle in it."""
    import numpy as np
    from PIL import Image
    grey = np.rint(amount * 255).astype(np.uint8)
    if grey.shape[1] < AROUND:
        grey = np.hstack([grey, grey[:, -1:]])
    edge = 8  # columns from the other side, so that the ends meet
    image = Image.fromarray(np.pad(grey, ((0, 0), (edge, edge)), 'wrap'))
    return image.resize((WIDTH, round(WIDTH * grey.shape[0] / AROUND)), Image.LANCZOS, (edge, 0, edge + AROUND, grey.shape[0]))


def webp(image, **how):
    out = io.BytesIO()
    image.save(out, 'WEBP', **how)
    return base64.b64encode(out.getvalue()).decode()


def movement(before, after, hours, lat):
    """How the clouds move from one small picture to the next: the reach and the flow of clouds-past.json. The
    movement is followed both ways and averaged, so that it suits the moments in between. hours is the time
    between them, and lat has the latitudes of the rows of the pictures."""
    import cv2
    import numpy as np
    from PIL import Image
    edge = 200  # columns from the other side, for clouds that cross it
    a, b = (np.pad(np.asarray(image), ((0, 0), (edge, edge)), 'wrap') for image in (before, after))
    follow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    follow.setPatchSize(16)  # with the usual 8, fast clouds are missed
    flow = (follow.calc(a, b, None) - follow.calc(b, a, None))[:, edge:-edge] / 2 / SMALL[0]  # in widths of the picture
    most = FASTEST * hours / (40075 * np.cos(np.radians(lat)))
    flow /= np.maximum(1, np.hypot(flow[..., 0], flow[..., 1]) / most[:, None])[..., None]
    flow[..., 1] *= SMALL[0] / SMALL[1]
    flow = cv2.resize(flow, FLOW, interpolation=cv2.INTER_AREA)
    reach = max(float(np.abs(flow).max()) / 127, 1e-6)
    steps = np.rint(flow / reach + 128).astype(np.uint8)
    return {'reach': round(reach, 8), 'flow': webp(Image.fromarray(np.dstack([steps, steps[..., :1] * 0])), lossless=True, quality=60)}


def make(when, url):
    """One picture: what clouds.json says about it, and a small one of how cold it looks, to find the movement in."""
    import numpy as np
    from PIL import Image
    warmth, lat, lon = look(get(url))
    lost = np.isnan(warmth[np.abs(lat) < 60]).mean()
    if lost > .02:
        raise ValueError(f'{lost:.0%} of the picture is missing')
    image = picture(cover(warmth, lat, lon, *ground(when)))
    cold = picture(np.clip((290 - np.nan_to_num(warmth, nan=290)) / 80, 0, 1))  # whatever the model says of the ground
    half = (mercator(lat[0]) - mercator(lat[-1])) / (len(lat) - 1) / 2  # from the middle of the first row to its edge
    edge = lambda y: round(float(np.degrees(np.arctan(np.sinh(y)))), 4)
    return {
        'updated': f'{when:%Y-%m-%dT%H:%M:%SZ}', 'west': round(float(lon[0] - 180 / AROUND), 4),
        'north': edge(mercator(lat[0]) + half), 'south': edge(mercator(lat[-1]) - half),
        'picture': webp(image, quality=QUALITY, method=5),
    }, cold.resize(SMALL, Image.BOX)


def past(made):
    """The steps of clouds-past.json from pictures in order of time, the last of which is the newest."""
    import numpy as np
    place = lambda data: [data[k] for k in ('west', 'north', 'south')]
    newest = made[-1][0]
    made = [m for m in made if place(m[0]) == place(newest)]
    hours = lambda one, other: (moment(other) - moment(one)).total_seconds() / 3600
    top, bottom = mercator(newest['north']), mercator(newest['south'])
    lat = np.degrees(np.arctan(np.sinh(top + (bottom - top) * (np.arange(SMALL[1]) + .5) / SMALL[1])))
    return {'updated': newest['updated'], 'steps': [
        {'time': data['updated'], 'picture': data['picture'], **movement(small, after, hours(data, later), lat)}
        for (data, small), (later, after) in zip(made, made[1:])
    ]}


def moment(data):
    return dt.datetime.fromisoformat(data['updated'].replace('Z', '+00:00'))


def held(file):
    """When the satellites looked, for a file we have, or None."""
    try:
        return moment(json.loads(file.read_text(encoding='utf-8')))
    except (OSError, ValueError, KeyError):
        return None


def steps(file, when):
    """The hours in the clouds-past.json we have, if it belongs to the picture of that time."""
    if held(file) != when:
        return set()
    return {moment({'updated': step['time']}) for step in json.loads(file.read_text(encoding='utf-8')).get('steps', [])}


def main(folder):
    now, newest, before = dt.datetime.now(UTC), pathlib.Path(folder) / 'clouds.json', pathlib.Path(folder) / 'clouds-past.json'
    have, made, last = held(newest), {}, None
    write = lambda file, data: file.write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')
    there = list(itertools.islice(pictures(now), MOST))
    if have and there and there[0][0] <= have and steps(before, have) >= {when for when, _ in there if dt.timedelta() < have - when <= dt.timedelta(hours=PAST)}:
        print(f'clouds: already has the newest picture, {have:%d %b %H:%M} UTC')
        return
    with concurrent.futures.ProcessPoolExecutor(MOST) as pool:  # side by side, because most of the time goes into waiting when something is wrong
        for when, job in [(when, pool.submit(make, when, url)) for when, url in there]:  # newest first
            try:
                made[when] = job.result()
            except Exception as error:
                print(f'clouds: {when:%d %b %H:%M} UTC: {error!r}', file=sys.stderr)
                continue
            if not last and (not have or when >= have):  # at once, in case the older ones take too long
                last = when
                print(f'clouds: {when:%d %b %H:%M} UTC, {write(newest, made[when][0]) // 1024} kB')
    if last:
        try:
            size = write(before, past([made[when] for when in sorted(made) if last - when <= dt.timedelta(hours=PAST)]))
            print(f'clouds: the hours before, {size // 1024} kB')
        except Exception as error:  # the page can do without
            print(f'clouds: no movement: {error!r}', file=sys.stderr)
        return
    if have and now - have < dt.timedelta(hours=6):  # the next try is soon enough
        print(f'::warning::Kept the clouds of {have:%d %b %H:%M} UTC, because a newer picture did not arrive.')
        return
    sys.exit('clouds: could not get a new picture')


if __name__ == '__main__':
    main(sys.argv[1])
