#!/usr/bin/env python3
"""The air above every place, from the ground up to 100 mb, for the skew-Ts of the globe.

    pip install -r tools/requirements.txt
    python3 tools/soundings.py site/data/gfs

This adds it to the forecast of GFS that update_weather.py keeps in the folder, unless that has it. It takes 180 MB to download, and 69 MB
once shrunk. If something goes wrong, the maps are not touched, and the next try is with the next run of the job. The updaters of the other models call
keep() and finish() for theirs.

Only the newest run of a model has soundings, because the site has little room: renew() in update_weather.py clears away those of the one
before. For the same reason there is one point for every degree. The page goes by the four around a place, which is closer to the full
grid than the nearest one: half of the CAPE values over 700 J/kg are less than 95 off, instead of 135.

soundings in index.json
                {apart, size, hours, levels, low, steps}: the degrees from one point to the next and from one side of a square to the
                other, the hours of the forecast that have them, the levels in mb, and how large one step of each kind of number is. t and dew
                have two: up to the level low, which decides about CAPE, and above it.
<run>/air-<row>-<column>.bin
                A square of the Earth with all levels and hours, so that the page needs one file for a place. The rows count from the
                north pole and the columns from 0° east. Each has the first points of the next ones too, so that there are four
                around every place. pack() in update_weather.py writes it, and its parts are maps, in this order: the height of the ground in metres, and then for each
                hour the pressure there, the temperatures, how far the dew points are below them, the wind to the east and that
                to the north. Each of the last four is near the ground first and then at the levels. For the dew points, the number of steps is
                squared: where the air is nearly full of vapour, tenths of a degree matter, and where it is dry, whole ones do not.
"""
import concurrent.futures
import contextlib
import datetime as dt
import functools
import json
import pathlib
import sys
import time

import update_weather as weather
from station_forecast import dew_point
from update_weather import UTC, WIND

FILE = 'gfs.{0:%Y%m%d}/{0:%H}/atmos/gfs.t{0:%H}z.pgrb2.1p00.f{1:03d}'
APART, SIZE = 1, 20  # degrees
WIDTH, HEIGHT = 360 // APART, 180 // APART + 1
LEVELS = 1000, 975, 950, 925, 900, 850, 800, 750, 700, 650, 600, 500, 400, 300, 250, 200, 150, 100  # mb. Close together where the inversions are
LOW = 850
STEPS = {'t': [.1, .2], 'dew': [.005, .03], 'wind': 1, 'pressure': .1}
CLOSE, APART_LATER = 48, 6  # every hour of the maps up to there, or an afternoon would be the mean of noon and evening. Then only every so many
KINDS = {'TMP': 'TMP:2 m above ground', 'SPFH': 'SPFH:2 m above ground', **{part: f'{part}:10 m above ground' for part in WIND}}  # and what each is called near the ground


def chosen(hours):
    """Of the hours that have maps, those that get soundings. The last one always does."""
    return [hour for hour in hours if hour <= CLOSE or hour % APART_LATER == 0 or hour == hours[-1]]


def keep(folder, hour, ground, pressure, celsius, dew, east, north, levels=LEVELS):
    """Leave the soundings of an hour in a folder for finish(), as whole steps. All are maps with a point for every degree, from the north pole and 0° east:
    the height of the ground in metres and the pressure there in mb, and lists of the others, first near the ground and then at each of the levels, in °C and m/s."""
    import numpy as np
    celsius, dew = np.stack(celsius), np.stack(dew)
    t, squared = (np.array([STEPS[kind][level < LOW] for level in (LOW, *levels)])[:, None, None] for kind in ('t', 'dew'))
    under = np.sqrt(np.maximum(celsius - dew, 0) / squared)  # the air near the ground can be a little more than full
    parts = np.concatenate([ground[None], pressure[None] / STEPS['pressure'], celsius / t, under, np.stack(east) / STEPS['wind'], np.stack(north) / STEPS['wind']])
    if parts.shape != (2 + 4 * (1 + len(levels)), HEIGHT, WIDTH) or not np.isfinite(parts).all():
        raise ValueError(f'soundings: {parts.shape}, {np.isfinite(parts).mean():.4f} of them are numbers')
    if not (400 < pressure.min() and pressure.max() < 1100 and -110 < celsius.min() and celsius.max() < 65 and -130 < dew.min()):
        raise ValueError(f'soundings out of range: {pressure.min()} to {pressure.max()} mb, {celsius.min()} to {celsius.max()} °C, dew points from {dew.min()}')
    np.save(folder / f'air-{hour}.npy', np.rint(parts).astype(np.int16))


def under(near, pressure, levels=LEVELS):
    """How much warmer than near the ground it would be at each of the levels, if the ground were not in the way: 6.5 °C for every kilometre down, and nothing above it.
    GFS has such numbers of its own. The page needs them, because it goes by the four points around a place, and not all of those may be as high as the place. near: in °C."""
    import numpy as np
    return np.stack([(near + 273.15) * (np.maximum(level / pressure, 1) ** .1903 - 1) for level in levels])


@contextlib.contextmanager
def spare(what):
    """For work on the soundings amid that on the maps, which are worth more: go on when it fails."""
    try:
        yield
    except Exception as error:
        print(f'::warning::No soundings of {what}: {error!r}', flush=True)


def cut(folder, row):
    """Write the squares of one row, from the maps of finish()."""
    import numpy as np
    maps, side = np.load(folder / 'air.npy', mmap_mode='r')[:, row * SIZE // APART:(row + 1) * SIZE // APART + 1], SIZE // APART
    for column in range(360 // SIZE):
        square = maps[:, :, column * side:(column + 1) * side + 1]
        (folder / f'air-{row}-{column}.bin').write_bytes(weather.pack(square, every=1, step=1, zero=0, low=-20000, high=20000))


def finish(folder, each=map, levels=LEVELS, south=-90):
    """Cut what keep() left in a folder into squares, and return what the index says of them. Or None when there is not enough. each: map(), or that of a pool.
    south: the latitude where the model ends."""
    import numpy as np
    files = {int(file.stem.split('-')[1]): file for file in folder.glob('air-*.npy')}
    if len(files) < 2:
        return None
    maps = [np.load(files[hour]) for hour in sorted(files)]
    maps = np.concatenate([maps[0][:1], *(hour[1:] for hour in maps)])
    np.save(folder / 'air.npy', np.concatenate([maps, maps[:, :, :1]], 2))  # once around
    list(each(functools.partial(cut, folder), [row for row in range(180 // SIZE) if 90 - row * SIZE > south]))
    for file in (folder / 'air.npy', *files.values()):
        file.unlink()
    print(f'soundings: {len(files)} times, from {min(files)} to {max(files)} h', flush=True)  # fewer than usual when there was no time for more
    return {'apart': APART, 'size': SIZE, 'hours': sorted(files), 'levels': list(levels), 'low': LOW, 'steps': STEPS}


def fetch(source, run, folder, hour):
    """Get the soundings of an hour from GFS."""
    import numpy as np
    names = ['HGT:surface', 'PRES:surface', *(name for part, near in KINDS.items() for name in (near, *(f'{part}:{level} mb' for level in LEVELS)))]
    url, valid = source + FILE.format(run, hour), run + dt.timedelta(hours=hour)
    try:
        values = {name: weather.read(message, valid, WIDTH, HEIGHT) for name, message in weather.messages(url, names).items()}
    except OSError as error:  # some of which cannot travel from one process to another
        raise ValueError(f'{url}: {error}') from None
    kelvin, humidity, east, north = (np.stack([values[near], *(values[f'{part}:{level} mb'] for level in LEVELS)]) for part, near in KINDS.items())
    pressure = values['PRES:surface'] / 100
    dew = dew_point(humidity, np.stack([pressure, *(np.full_like(pressure, level) for level in LEVELS)]))
    keep(folder, hour, values['HGT:surface'], pressure, kelvin - 273.15, dew, east, north)


def held(path, index):
    """Whether the run that an index is of has its soundings."""
    has = index.get('soundings')
    return bool(has) and len(list((path / index['folder']).glob('air-*.bin'))) == (180 // SIZE) * (360 // SIZE)


def main(path):
    path, began = pathlib.Path(path), time.monotonic()
    index = json.loads((path / 'index.json').read_text(encoding='utf-8'))
    if held(path, index):
        print('soundings: already has them')
        return
    run, folder = dt.datetime.fromisoformat(index['updated'].replace('Z', '+00:00')).astimezone(UTC), path / index['folder']
    for source in weather.SOURCES:
        try:
            with concurrent.futures.ProcessPoolExecutor() as pool:
                list(pool.map(functools.partial(fetch, source, run, folder), chosen(index['hours'])))
                index['soundings'] = finish(folder, pool.map)
            break
        except Exception as error:  # whatever went wrong, there is another copy
            print(f'soundings: {source}: {error!r}', file=sys.stderr)
            weather.tidy(folder)
    else:
        print('::warning::Could not get the soundings of GFS: see the step for why.')
        return
    (path / 'index.json').write_text(json.dumps(index, separators=(',', ':')), encoding='utf-8')
    size = sum(file.stat().st_size for file in folder.glob('air-*.bin'))
    print(f'soundings: {size / 1e6:.0f} MB, in {time.monotonic() - began:.0f} s')


if __name__ == '__main__':
    main(sys.argv[1])
