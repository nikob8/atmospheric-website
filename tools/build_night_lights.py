#!/usr/bin/env python3
"""Rebuild the city lights, site/data/night-lights-*.webp, from a year of satellite nights.

    pip install -r tools/requirements.txt
    python3 tools/build_night_lights.py site/data

Only needed once a year, when there is a map of a newer year: change MAP then, and
the year in site/js/nightlights.js, site/index.html and the README. It takes about 2 GB
of memory.

The map is the average of 2024 from the VIIRS instrument on the Suomi NPP satellite:
cloud-free nights without moonlight, with fires, aurora and the glow of the background
taken out by the Earth Observation Group at the Colorado School of Mines (annual VNL V2,
Elvidge et al. 2021, doi:10.3390/rs13050922). T. Hengl of OpenGeoHub publishes it on
Zenodo under CC BY 4.0, in tenths of a nanowatt per square centimetre and steradian,
from 87.37 degrees north to 62 degrees south.

The files go once around the Earth from 180 degrees west, from the north pole to the
south pole, black where there is no light. The page takes the small size on phones and
the large one elsewhere.
"""
import io
import pathlib
import sys

import numpy as np
from PIL import Image

from update_weather import get

MAP = ('https://zenodo.org/records/17294744/files/'
       'nightlights.average_viirs.v21_m_500m_s_20240101_20241231_go_epsg4326_v20250904.tif?download=1')
TOP = 87.37

Image.MAX_IMAGE_PIXELS = None
file = Image.open(io.BytesIO(get(MAP)))
file.seek(2)  # the file also holds smaller copies of the map: this one has 60 points to a degree, about 2 km apart
if file.size != (21600, 8962):
    sys.exit(f'not the expected map: {file.size}')
light = np.maximum(np.asarray(file), 0).astype(np.float32) / 10
# From radiance to a grey, much like the one NASA chose for its Black Marble: villages stay faint, and big cities do not all look the same.
light = 1.2 * light ** 1.6
north = round((90 - TOP) * 60)
whole = np.zeros((10800, 21600), np.uint8)
whole[north:north + len(light)] = np.round(255 * light / (1 + light))
whole = Image.fromarray(whole)
for width, quality in ((4096, 70), (8192, 60)):
    out = pathlib.Path(sys.argv[1]) / f'night-lights-{width}.webp'
    whole.resize((width, width // 2), Image.BOX).save(out, 'WEBP', quality=quality, method=6)
    print(f'{out.name}: {out.stat().st_size // 1024} kB')
