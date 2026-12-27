#!/usr/bin/env python3
"""Rebuild the city lights, site/data/night-lights-*.webp, from a year of satellite nights.

    pip install -r tools/requirements.txt
    EARTHDATA_TOKEN=... python3 tools/build_night_lights.py site/data

Only needed once a year, when NASA has a newer year: change YEAR then, and the year in
site/js/nightlights.js, site/index.html and the README. The token is free, from
https://urs.earthdata.nasa.gov, where the account also has to say yes once to LAADS, by
signing in at https://ladsweb.modaps.eosdis.nasa.gov. Keep the token out of the repository.
It fetches about 50 GB, one file of the world after another, and keeps none of it: that
takes from ten minutes to some hours, and 2 GB of memory.

The map is NASA's Black Marble for a year, VJ146A4 (doi:10.5067/VIIRS/VJ146A4.002), from
the VIIRS instrument on the NOAA-20 satellite: cloud-free nights without snow, with the
light of the moon and the effects of the air taken out, in nanowatts per square centimetre
and steradian. A file is a square of 10 degrees, and those with nothing but sea are left out.

The files made here go once around the Earth from 180 degrees west, from the north pole to
the south pole, black where there is no light. The page takes the small size on phones and
the large one elsewhere.
"""
import concurrent.futures
import json
import os
import pathlib
import shutil
import sys
import tempfile
import time
import urllib.request

import h5py
import numpy as np
from PIL import Image

YEAR = 2025
FILES = f'https://ladsweb.modaps.eosdis.nasa.gov/archive/allData/5200/VJ146A4/{YEAR}/001'
LIGHT = 'HDFEOS/GRIDS/VIIRS_Grid_DNB_2d/Data Fields/AllAngle_Composite_Snow_Free'
SIDE = 600  # points of the map made here along a side of a file, which has 2400


def ask(url):
    token = os.environ.get('EARTHDATA_TOKEN')
    return urllib.request.urlopen(urllib.request.Request(url, headers={'Authorization': f'Bearer {token}'} if token else {}), timeout=120)


def place(name):
    """The column and the row of a file: h21v03 is 30 to 40 degrees east, and 60 to 50 north."""
    tile = name.split('.')[2]
    return int(tile[1:3]), int(tile[4:6])


def square(name, size):
    """The light in a file, as a part of the map made here."""
    for wait in (5, 20, 60, None):
        try:
            with tempfile.TemporaryFile() as file:
                with ask(f'{FILES}/{name}') as answer:
                    shutil.copyfileobj(answer, file, 1 << 20)
                if file.tell() != size:
                    raise OSError(f'{name}: {file.tell()} bytes, not {size}. Without a good token NASA sends a page to sign in')
                with h5py.File(file) as data:
                    light = data[LIGHT][()]
            break
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)
    # Towards the poles nearly all light under 1 is aurora, and not towns. What is missing is below 0.
    latitude = 90 - 10 * place(name)[1] - (np.arange(2400) + .5) / 240
    light[light < np.clip((np.abs(latitude) - 47) / 3, 0, 1)[:, None]] = 0
    light = light.reshape(SIDE, 4, SIDE, 4).mean((1, 3))
    # From light to a grey much like the one that NASA chose for its picture of 2016: villages stay faint, and big cities do not all look the same.
    light = 1.2 * (light / 10) ** 1.6
    return np.round(255 * light / (1 + light)).astype(np.uint8)


def main(folder):
    with ask(f'{FILES}.json') as answer:
        files = {file['name']: int(file['size']) for file in json.load(answer)['content']}
    whole = np.zeros((18 * SIDE, 36 * SIDE), np.uint8)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        for name, grey in zip(files, pool.map(square, files, files.values())):
            across, down = place(name)
            whole[down * SIDE:(down + 1) * SIDE, across * SIDE:(across + 1) * SIDE] = grey
    whole = Image.fromarray(whole)
    for width, quality in ((4096, 70), (8192, 60)):
        out = folder / f'night-lights-{width}.webp'
        whole.resize((width, width // 2), Image.BOX).save(out, 'WEBP', quality=quality, method=6)
        print(f'{out.name}: {out.stat().st_size // 1024} kB')


if __name__ == '__main__':
    main(pathlib.Path(sys.argv[1]))
