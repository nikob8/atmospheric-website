#!/usr/bin/env python3
"""Fetch the newest satellite picture of the Earth's clouds: clouds.json.

    pip install -r tools/requirements.txt
    python3 tools/update_clouds.py site/data

Needs no keys. NOAA joins what the weather satellites over the equator see into
one picture an hour, GMGSI, about 40 minutes after the hour. It shows how warm
the Earth looks from space. A cloud looks colder than the ground below it, so
this compares the picture with the temperature of the ground and the sea in the
GFS weather model at the same hour. Without that, Siberia in winter would look
like one big cloud. When anything goes wrong, the last file is left as it is.

clouds.json     {updated, west, north, south, picture}: updated is when the
                satellites looked. picture is a WebP image in base64, black
                where it is clear and white for the thickest and highest clouds.
                It goes once around the Earth, eastwards from the longitude
                west, and its rows are evenly spaced on a Mercator map between
                the latitudes north and south. The satellites do not see the
                poles, so the clouds fade out towards the top and the bottom.
"""
import base64
import datetime as dt
import io
import json
import pathlib
import re
import sys

from update_weather import FILE, SOURCES, UTC, get, messages, newest, read

BUCKET = 'https://noaa-gmgsi-pds.s3.amazonaws.com/'
HOURS = 6  # to look back for a good picture
WIDTH, QUALITY = 4096, 55
AROUND = 5000  # columns in a full circle, though most files leave out the last one
FADE = 62, 70  # degrees from the equator where the clouds start to fade, and where they are gone
GROUND, LAND, ICE = 'TMP:surface', 'LAND:surface', 'ICEC:surface'


def pictures(now):
    """The time and address of each picture of the last hours, newest first."""
    for back in range(HOURS):
        when = (now - dt.timedelta(hours=back)).replace(minute=0, second=0, microsecond=0)
        listing = get(f'{BUCKET}?list-type=2&prefix=GMGSI_LW/{when:%Y/%m/%d/%H}/').decode()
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
    """The temperature of the ground and the sea at that hour, and how much of each place is land or ice."""
    for source in SOURCES:
        try:
            run = newest(source, when)
            found = messages(source + FILE.format(run, round((when - run).total_seconds() / 3600)), [GROUND, LAND, ICE])
            fields = {name: read(message, when) for name, message in found.items()}
            return fields[GROUND], fields[LAND] + fields[ICE]
        except Exception as error:  # whatever went wrong, there is another copy
            print(f'clouds: {source}: {error!r}', file=sys.stderr)
    raise ValueError('no ground temperature')


def cover(warmth, lat, lon, temperature, solid):
    """How much cloud, 0 to 1. Even a clear sky looks a few degrees colder than the ground, because of the
    moisture in the air, and more so over land, where the model knows the temperature less well, most of
    all where the sun bakes it."""
    import numpy as np
    below, land = at(temperature, lat, lon), np.clip(at(solid, lat, lon), 0, 1)
    colder = below - warmth - 6 - land * (3 + .4 * np.clip(below - 300, 0, None))
    colder = np.clip(np.nan_to_num(colder, nan=0), 0, None)
    amount = 1 - np.exp(-colder ** 2 / (28 * (colder + 6)))
    t = np.clip((np.abs(lat) - FADE[0]) / (FADE[1] - FADE[0]), 0, 1)
    return amount * (1 - t * t * (3 - 2 * t))[:, None]


def picture(amount):
    """As a WebP image with the whole circle in it."""
    import numpy as np
    from PIL import Image
    grey = np.rint(amount * 255).astype(np.uint8)
    if grey.shape[1] < AROUND:
        grey = np.hstack([grey, grey[:, -1:]])
    edge = 8  # columns from the other side, so that the ends meet
    image = Image.fromarray(np.pad(grey, ((0, 0), (edge, edge)), 'wrap'))
    image = image.resize((WIDTH, round(WIDTH * grey.shape[0] / AROUND)), Image.LANCZOS, (edge, 0, edge + AROUND, grey.shape[0]))
    out = io.BytesIO()
    image.save(out, 'WEBP', quality=QUALITY, method=5)
    return out.getvalue()


def make(when, url):
    import numpy as np
    warmth, lat, lon = look(get(url))
    lost = np.isnan(warmth[np.abs(lat) < 60]).mean()
    if lost > .02:
        raise ValueError(f'{lost:.0%} of the picture is missing')
    image = picture(cover(warmth, lat, lon, *ground(when)))
    half = (mercator(lat[0]) - mercator(lat[-1])) / (len(lat) - 1) / 2  # from the middle of the first row to its edge
    edge = lambda y: round(float(np.degrees(np.arctan(np.sinh(y)))), 4)
    return {
        'updated': f'{when:%Y-%m-%dT%H:%M:%SZ}', 'west': round(float(lon[0] - 180 / AROUND), 4),
        'north': edge(mercator(lat[0]) + half), 'south': edge(mercator(lat[-1]) - half),
        'picture': base64.b64encode(image).decode(),
    }


def main(folder):
    file, now = pathlib.Path(folder) / 'clouds.json', dt.datetime.now(UTC)
    try:
        have = dt.datetime.fromisoformat(json.loads(file.read_text(encoding='utf-8'))['updated'].replace('Z', '+00:00'))
    except (OSError, ValueError, KeyError):
        have = None
    try:
        for when, url in pictures(now):
            if have and when <= have:
                print(f'clouds: already has the newest picture, {have:%d %b %H:%M} UTC')
                return
            try:
                text = json.dumps(make(when, url), separators=(',', ':'))
            except Exception as error:  # an hour earlier may be whole
                print(f'clouds: {when:%d %b %H:%M} UTC: {error!r}', file=sys.stderr)
                continue
            file.write_text(text, encoding='utf-8')
            print(f'clouds: {when:%d %b %H:%M} UTC, {len(text) // 1024} kB')
            return
    except Exception as error:
        print(f'clouds: {error!r}', file=sys.stderr)
    if have and now - have < dt.timedelta(hours=6):  # the next try is soon enough
        print(f'::warning::Kept the clouds of {have:%d %b %H:%M} UTC, because a newer picture did not arrive.')
        return
    sys.exit('clouds: could not get a new picture')


if __name__ == '__main__':
    main(sys.argv[1])
