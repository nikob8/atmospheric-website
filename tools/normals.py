"""What is normal for a place at a time of year, and what the most extreme was there. For update_unusual.py.

The files in tools/normals come from build_normals.py, and those about fires and the air from build_air_normals.py. They
have one value for each degree of longitude and latitude: rows from the north pole to the south pole, and columns east from
0°. The days are those of UTC, and only the weather and the air at 0, 6, 12 and 18 UTC count. Rain and snow are what fell in
the whole day, and fires are what one satellite saw in it.
"""
import datetime as dt
import functools
import json
import pathlib

import numpy as np

FOLDER = pathlib.Path(__file__).parent / 'normals'
FIRST = 1997  # the year that the records of the weather start
WINDOWS, AROUND = 36, 15  # the year has so many windows, each of so many days before and after its middle
LAT = 90 - np.arange(181)
# What is measured on each day. step: how finely it is kept. sign: -1 where the least is what counts. least: normal
# and record are taken to be at least this far apart, or a small change would seem huge where the weather hardly changes.
MEASURES = {
    'warmest': {'step': .2, 'sign': 1, 'least': 2.5},  # °C, 2 m above the ground
    'coldest': {'step': .2, 'sign': -1, 'least': 2.5},
    'wind': {'step': .2, 'sign': 1, 'least': 3},  # m/s, 10 m above the ground
    'rain': {'step': .5, 'sign': 1, 'least': 10},  # mm of water, snow included
    'snow': {'step': .5, 'sign': 1, 'least': 4},  # mm of water that fell as snow
    'lowest': {'step': .5, 'sign': -1, 'least': 3},  # hPa at sea level, less 1000
    'highest': {'step': .5, 'sign': 1, 'least': 3},
    # And what has records of its own, in a file of its own, from a later year on.
    'fires': {'step': 1, 'sign': 1, 'least': 100, 'first': 2012},  # detections by one satellite in 24 hours. The record is the highest of the cell and those around it
    'particles': {'step': .5, 'sign': 1, 'least': 15, 'first': 2018},  # PM2.5 near the ground, the mean of the four hours, in µg/m³
}
WEATHER = [name for name, about in MEASURES.items() if 'first' not in about]


def weights():
    """How much each row of a 0.25° grid counts in each row of a 1° grid, by area."""
    edges = lambda middle, half: (np.sin(np.radians(np.clip(middle - half, -90, 90))), np.sin(np.radians(np.clip(middle + half, -90, 90))))
    (south, north), (bottom, top) = edges(90 - np.arange(721) / 4, .125), edges(LAT[:, None], .5)
    share = np.maximum(np.minimum(north, top) - np.maximum(south, bottom), 0)
    return (share / share.sum(1, keepdims=True)).astype(np.float32)


ROWS = weights()


def coarse(field):
    """From 0.25° to 1°, as the mean over the area of each cell. The cells have their middles on whole degrees."""
    wide = np.pad(field, ((0, 0), (2, 2)), 'wrap')
    return ROWS @ (wide[:, 0:1440:4] / 2 + wide[:, 1:1441:4] + wide[:, 2:1442:4] + wide[:, 3:1443:4] + wide[:, 4:1444:4] / 2) / 4


def cell(lon, lat):
    """The row and column of the cell that a place is in."""
    return np.rint(90 - np.asarray(lat)).astype(int), np.rint(lon).astype(int) % 360


def middle(year, window):
    """The day in the middle of a window."""
    return dt.date(year, 1, 1) + dt.timedelta(days=round((window + .5) * 365.25 / WINDOWS - .5))


def window(day):
    """The year and the window whose middle is nearest to a day. Early January can belong to the year before."""
    near = [(day.year - 1, WINDOWS - 1), *((day.year, w) for w in range(WINDOWS)), (day.year + 1, 0)]
    return min(near, key=lambda one: abs((middle(*one) - day).days))


def store(path, arrays):
    """Whole numbers, each as its difference from its neighbour, which makes the file small."""
    np.savez_compressed(path, **{name: np.diff(a.astype(np.int16), axis=-1, prepend=np.int16(0)) for name, a in arrays.items()})


def load(path):
    with np.load(path, allow_pickle=False) as file:
        return {name: np.cumsum(file[name], axis=-1, dtype=np.int16) for name in file.files}


@functools.lru_cache(7)
def file(name):
    return load(FOLDER / f'{name}.npz')


def since(measure):
    return MEASURES[measure].get('first', FIRST)


def normal(measure, day):
    """The mean for that time of year, the most extreme value since the records start, and the year of that."""
    number, step = f'{window(day)[1]:02d}', np.float32(MEASURES[measure]['step'])
    got, name = (file(number), measure) if measure in WEATHER else (file(measure), number)
    return got[f'{name}-mean'] * step, got[f'{name}-most'] * step, got[f'{name}-year'] + since(measure)


def correct(measure, day, values):
    """What GFS says, without what it usually gets wrong there at that time of year: by how much it is off on average, and
    how much more or less than the real weather it changes from day to day. Rain and snow stay as they are."""
    got = file('gfs')
    if f'{measure}-off' not in got:
        return values
    mean = normal(measure, day)[0]
    return mean + (values - mean - got[f'{measure}-off'][day.month - 1] * np.float32(.1)) * got[f'{measure}-swing'][day.month - 1] * np.float32(.02)


def places():
    """What the map is made of: land, the share of each cell in %, height in metres, place, a number in the list of names in about(), and
    people, how many thousands live in the cities and towns within 100 km."""
    return file('map')


@functools.lru_cache(1)
def about():
    """names: how to say where a place is. often: how unusual the events of a year are, see rate() in unusual.py. from and to: the
    first and the last day of the records."""
    return json.loads((FOLDER / 'about.json').read_text(encoding='utf-8'))


def where(row, column):
    """A place in words, such as: in northern Algeria."""
    return about()['names'][places()['place'][row, column]]
