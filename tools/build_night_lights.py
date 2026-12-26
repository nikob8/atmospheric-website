#!/usr/bin/env python3
"""Rebuild the city lights, site/data/night-lights-*.webp, from NASA's map of the Earth at night.

    pip install -r tools/requirements.txt
    python3 tools/build_night_lights.py site/data

Only needed when NASA makes a new map. This one is Black Marble 2016 in grey: a
year of clear, moonless nights seen by the Suomi NPP satellite, black where there
is no light, with a point every 3 km. It goes once around the Earth from 180
degrees west, from the north pole to the south pole. The page takes the small
size on phones and the large one elsewhere.
"""
import io
import pathlib
import sys

from PIL import Image

from update_weather import get

MAP = 'https://assets.science.nasa.gov/content/dam/science/esd/eo/images/imagerecords/144000/144897/BlackMarble_2016_3km_gray_geo.tif'

Image.MAX_IMAGE_PIXELS = 13500 * 6750
whole = Image.open(io.BytesIO(get(MAP))).convert('L')
if whole.size != (13500, 6750):
    sys.exit(f'not the expected map: {whole.size}')
for width, quality in ((4096, 70), (8192, 60)):
    file = pathlib.Path(sys.argv[1]) / f'night-lights-{width}.webp'
    whole.resize((width, width // 2), Image.BOX).save(file, 'WEBP', quality=quality, method=6)
    print(f'{file.name}: {file.stat().st_size // 1024} kB')
