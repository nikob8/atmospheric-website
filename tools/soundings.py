#!/usr/bin/env python3
"""Fetch the air above every place from a run of GFS, from the ground up to 100 mb, for the skew-Ts of the globe.

    pip install -r tools/requirements.txt
    python3 tools/soundings.py site/data/gfs 6 9 12 15 18 21 24 30 36

The numbers are hours of the forecast: every three for the first day, or the afternoon would be the mean of noon and evening. It adds them to the run that update_weather.py has put in the folder, and says so in index.json there, in
`soundings`. Not a part of the job that refreshes the site yet. An hour is about 11 MB to download, and 9 MB once shrunk.

<run>/air-<row>-<column>.bin
                A square of the Earth, SIZE degrees wide, with all levels and hours, so that the page needs one file for a
                place. The last row has the south pole too. pack() in update_weather.py writes it, and its parts are maps, in this order: the
                height of the ground in metres, and then for each hour the pressure there, the temperatures, how far the dew
                points are below them, the wind to the east and that to the north. Each of the last four is near the ground
                first and then at LEVELS. STEPS says how large one step of each is.
"""
import concurrent.futures
import datetime as dt
import functools
import json
import pathlib
import sys

from update_weather import SOURCES, UTC, messages, pack, read

FILE = 'gfs.{0:%Y%m%d}/{0:%H}/atmos/gfs.t{0:%H}z.pgrb2.0p50.f{1:03d}'
APART, SIZE = .5, 20  # degrees from one point to the next, and from one side of a square to the other
WIDTH, HEIGHT = 720, 361
LEVELS = 1000, 975, 950, 925, 900, 850, 800, 750, 700, 650, 600, 550, 500, 450, 400, 350, 300, 250, 200, 150, 100  # mb
STEPS = {'t': .1, 'dew': .2, 'wind': 1, 'pressure': .1}
KINDS = {'TMP': 'TMP:2 m above ground', 'SPFH': 'SPFH:2 m above ground', 'UGRD': 'UGRD:10 m above ground', 'VGRD': 'VGRD:10 m above ground'}  # and what each is called near the ground


def dew_point(humidity, pressure):
    """In °C, from the kilograms of water vapour in one of air and the pressure in mb. It is that over water, also when it freezes."""
    import numpy as np
    vapour = np.maximum(humidity, 1e-7) * pressure / (.622 + .378 * humidity)
    log = np.log(vapour / 6.112)
    return 243.5 * log / (17.67 - log)


def fetch(source, run, hour):
    """The maps of an hour, in whole steps: the ground, the pressure there, and then those of each kind."""
    import numpy as np
    names = ['HGT:surface', 'PRES:surface', *(name for part, near in KINDS.items() for name in (near, *(f'{part}:{level} mb' for level in LEVELS)))]
    valid, found = run + dt.timedelta(hours=hour), messages(source + FILE.format(run, hour), names)
    values = {name: read(message, valid, WIDTH, HEIGHT) for name, message in found.items()}
    ground, pressure = values['HGT:surface'], values['PRES:surface'] / 100
    kelvin, humid, east, north = (np.stack([values[near], *(values[f'{part}:{level} mb'] for level in LEVELS)]) for part, near in KINDS.items())
    at = np.stack([pressure, *(np.full_like(pressure, level) for level in LEVELS)])
    celsius = kelvin - 273.15
    under = np.maximum(celsius - dew_point(humid, at), 0)  # the air near the ground can be a little more than full
    whole = [ground[None], pressure[None] / STEPS['pressure'], celsius / STEPS['t'], under / STEPS['dew'], east / STEPS['wind'], north / STEPS['wind']]
    return np.rint(np.concatenate(whole)).astype(np.int16)


def write(folder, hours):
    """Cut the maps of all hours into squares, and write those. Returns the bytes of it."""
    import numpy as np
    side, size = int(SIZE / APART), 0
    maps = np.concatenate([hours[0][:1], *(hour[1:] for hour in hours)])
    for row in range(180 // SIZE):
        for column in range(360 // SIZE):
            south = HEIGHT if row == 180 // SIZE - 1 else (row + 1) * side
            square = maps[:, row * side:south, column * side:(column + 1) * side]
            data = pack(square, every=1, step=1, zero=0, low=-20000, high=20000)
            (folder / f'air-{row}-{column}.bin').write_bytes(data)
            size += len(data)
    return size


def main(path, *hours):
    path, hours = pathlib.Path(path), sorted(map(int, hours))
    index = json.loads((path / 'index.json').read_text(encoding='utf-8'))
    run = dt.datetime.fromisoformat(index['updated'].replace('Z', '+00:00')).astimezone(UTC)
    with concurrent.futures.ProcessPoolExecutor() as pool:
        maps = list(pool.map(functools.partial(fetch, SOURCES[0], run), hours))
    size = write(path / index['folder'], maps)
    index['soundings'] = {'apart': APART, 'size': SIZE, 'hours': hours, 'levels': LEVELS, 'steps': STEPS}
    (path / 'index.json').write_text(json.dumps(index, separators=(',', ':')), encoding='utf-8')
    print(f'soundings: {len(hours)} times, {size / 1e6:.0f} MB')


if __name__ == '__main__':
    main(*sys.argv[1:])
