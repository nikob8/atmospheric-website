"""Finds weather, fires and bad air that are extreme for the place and the time of year. For update_unusual.py and the two
programs that make tools/normals.

A cell of the map counts when its weather goes beyond everything there has been around that date since the records start, and is also
something to notice: a heat record of 12 °C in the Arctic is not heat. Cells that touch make one event. Its size is how
far it goes beyond the record, added up over its area.
"""
import functools

import cv2
import numpy as np

import normals
from normals import LAT, MEASURES

KM = 111.195  # for a degree
AREA = np.repeat(KM ** 2 * np.cos(np.radians(LAT))[:, None], 360, 1)  # of each cell, in km²
AWAY = np.repeat(np.abs(LAT)[:, None], 360, 1)  # degrees from the equator
TROPICS = AWAY < 23.5
# measure: what to look at. area: the least, in km². weight: how much one of these is worth telling, next to the others.
KINDS = {
    'heat': {'measure': 'warmest', 'area': 50e3, 'weight': 1},
    'warmth': {'measure': 'warmest', 'area': 80e3, 'weight': .8},
    'cold': {'measure': 'coldest', 'area': 50e3, 'weight': 1},
    'rain': {'measure': 'rain', 'area': 18e3, 'weight': 1.2},
    'snow': {'measure': 'snow', 'area': 18e3, 'weight': .7},
    'wind': {'measure': 'wind', 'area': 25e3, 'weight': .8},
    'low': {'measure': 'lowest', 'area': 50e3, 'weight': .8},
    'high': {'measure': 'highest', 'area': 150e3, 'weight': .25},
    'fire': {'measure': 'fires', 'area': 0, 'weight': 2},
    'air': {'measure': 'particles', 'area': 30e3, 'weight': 2},
}


@functools.lru_cache(1)
def ground():
    """Land that people live on or near, all that is at most 4 degrees from land, and heights. Neither has Antarctica."""
    here = normals.places()
    land, inhabited = here['land'] >= 50, LAT[:, None] > -60
    wide = np.concatenate([land[:, -8:], land, land[:, :8]], 1).astype(np.uint8)
    return land & inhabited, (cv2.dilate(wide, np.ones((9, 9), np.uint8))[:, 8:-8] > 0) & inhabited, here['height']


def beyond(kind, values, mean, most):
    """Where the values go beyond the record and are worth a word, and how far: 0 is normal, and 1 is the record."""
    measure = KINDS[kind]['measure']
    sign, least = MEASURES[measure]['sign'], MEASURES[measure]['least']
    land, near, height = ground()
    off = values - mean
    if measure in ('rain', 'snow'):
        far = values / np.maximum(most, least)
    else:
        far = sign * off / np.maximum(sign * (most - mean), least)
    hot = (values >= np.where(AWAY >= 50, 28, 32)) & (off >= np.where(TROPICS, 3, 5))
    notable = {
        'heat': lambda: land & hot,
        'warmth': lambda: land & ~hot & (off >= 9),
        'cold': lambda: land & (values <= np.where(AWAY < 30, 5, 0)) & (off <= np.where(AWAY < 30, -5, -7)),
        'rain': lambda: land & (values >= 25),
        'snow': lambda: land & (values >= 8),
        'wind': lambda: near & (height < 1000) & (values >= np.where(land, 13, 18)),
        'low': lambda: near & (height < 800) & (values <= np.where(AWAY >= 45, -28, -10)),
        'high': lambda: near & (height < 800) & (values >= np.where(AWAY >= 45, 45, 35)),
        'fire': lambda: near,
        'air': lambda: land & (values >= 35.5),  # where the United States begin to call the air unhealthy, at first for sensitive people
    }[kind]()
    return notable & (far > 1), far


def fluid(rain, snow):
    """The rain, and nothing where most of it falls as snow, because that is a kind of its own."""
    return np.where(snow > rain / 2, 0, rain)


def touching(mask):
    """The groups of cells that touch, also over the date line, as arrays of rows and columns."""
    count, label = cv2.connectedComponents(np.concatenate([mask, mask[:, :1]], 1).astype(np.uint8), connectivity=8, ltype=cv2.CV_32S)
    same = list(range(count))

    def first(one):
        while same[one] != one:
            one = same[one]
        return one

    for left, right in zip(label[:, 0], label[:, 360]):
        if left and right:
            same[first(left)] = first(right)
    label = np.array([first(one) for one in range(count)])[label[:, :360]]
    rows, columns = np.nonzero(label)
    order = np.argsort(label[rows, columns], kind='stable')
    rows, columns = rows[order], columns[order]
    cuts = np.flatnonzero(np.diff(label[rows, columns])) + 1
    return list(zip(np.split(rows, cuts), np.split(columns, cuts))) if len(rows) else []


def on_day(kind, values, mean, most):
    """The events of one kind on one day: size, area, cells, and the cell in the thick of it."""
    mask, far = beyond(kind, values, mean, most)
    found = []
    excess = np.where(mask, far - 1, 0)
    wide = np.pad(np.pad(excess, ((0, 0), (1, 1)), 'wrap'), ((1, 1), (0, 0)))
    thick = sum(wide[1 + y:182 + y, 1 + x:361 + x] for y in (-1, 0, 1) for x in (-1, 0, 1)) + excess
    for rows, columns in touching(mask):
        area = AREA[rows, columns]
        if area.sum() >= KINDS[kind]['area']:
            most_of_it = thick[rows, columns].argmax()
            found.append({
                'kind': kind, 'size': float((area * excess[rows, columns]).sum()), 'area': float(area.sum()), 'cells': set((rows * 360 + columns).tolist()),
                'row': int(rows[most_of_it]), 'column': int(columns[most_of_it]),
            })
    return found


def over_days(days):
    """Join the events of days that follow each other where they share cells. days: a list for each day. Gives a list of
    (number of the day, event) for each that is left."""
    done, going = [], []
    for number, events in enumerate(days):
        now = []
        for event in events:
            joined = [one for one in going + now if one['cells'] & event['cells']]
            # An event of today may touch two from yesterday, or two of today the same one from yesterday.
            whole = {'last': event['cells'], 'days': [(number, event)]}
            for one in joined:
                whole['days'] = one['days'] + whole['days']
                if one in now:
                    whole['last'] = whole['last'] | one['last']
            now, going = ([one for one in some if not any(one is other for other in joined)] for some in (now, going))
            whole['before'] = set().union(*(one['cells'] for one in joined))
            whole['cells'] = whole['last'] | whole['before']  # so that the next one of today finds it too
            now.append(whole)
        done += going
        for one in now:
            one['cells'] = one['last']
        going = now
    return [sorted(one['days'], key=lambda day: day[0]) for one in done + going]


def rate(kind, size):
    """How many events of that kind there are in a year, all over the world, that are at least this big."""
    often = normals.about()['often'][kind]  # pairs of a size and how many there are a year, the biggest first
    sizes, counts = np.log([s for s, _ in often][::-1]), np.log([c for _, c in often][::-1])
    return float(np.exp(np.interp(np.log(max(size, 1)), sizes, counts)))
