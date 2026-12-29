#!/usr/bin/env python3
"""Take the newest forecast of the NGM, the Nested Grid Model that comes back to life at https://github.com/nikob8/NGM_Rebirth,
for the globe.

    pip install -r tools/requirements.txt
    python3 tools/update_ngm.py site/data/ngm

Needs no keys, but the forecast of GFS that update_weather.py keeps in the folder beside it, for the height of the ground.
The NGM runs in its own repository every three hours, by whatever its program is by then, and puts a chart for every hour of
two days on its page. So a new version of it shows here from its next run on, by itself. Its grids and hours are read from what
comes with each run, and may change. Does nothing when the folder already has the newest run. A new one is 87 MB to download,
in 116 files, and 55 MB once shrunk.

The folder is like the one that update_weather.py makes, and its maps are on the same grid and treated in the same way, so that
the two can be compared. But:

- The model ends at the equator: `south` in index.json is that latitude, and the page shows nothing beyond it. In the files the
  last row goes on to the south pole.
- There is no motion, because no map has to be made from those before and after.
- The wind, and height and vorticity at most levels, are in files of their own, which only the newest run has: it has `winds` in the list of
  runs. A run can come without them, or without some of the fields in them, and then those are left out here too. sources() is where to look.
- So are the layers of the model, for the soundings: `soundings` in that list has the hours. They come without the finest grid, because the next one lies
  under all of it and has a point about every degree. The humidity near the ground is that of its lowest layer, about 30 m up. The model has no other.
- `temperature` and `wind` were the mean of the lowest layer of the model until the end of December 2026, and not those 2 and 10 m above the
  ground. They still are for a run without the latter, and `layer` in their fields says so.
- `precipitation` is the mean of the hour before and the one after, because the model has only totals. `over` says of how many
  hours, and `typed` that the model itself tells what falls.
- `made` in index.json is when the run was made, and the name of its folder has that too. One from 00 or 12 UTC can come twice, the
  second time from newer data.
"""
import base64
import concurrent.futures
import datetime as dt
import functools
import gzip
import http.client
import json
import pathlib
import sys
import time
import urllib.request

import soundings
import update_weather as weather
from update_events import moment
from update_unusual import unpack
from update_weather import HEIGHT, KINDS, UTC, WIDTH, calm, held, pack, renew

SOURCE = 'https://nikob8.github.io/NGM_Rebirth/live/'
FORMAT = 'ngm-frame-d8'  # how its page packs a chart: pack_fields() in tools/pack_web.py there
ALWAYS = 'temperature', 'pressure', 'precipitation', 'height500', 'thickness', 'vorticity500', 'ground'  # the fields that every run has here, as in update_weather.py
NEEDED = 'mslp', 'thick', 'precip', 'snow', 'sleet', 'frzrain'  # and what the NGM calls those that some of them are made from. sources() has the others
LOWEST = 'tsfc', 'usfc', 'vsfc'  # those that are the mean of its lowest layer
NORTH = HEIGHT // 2 + 1  # rows of the grid of GFS from the pole to the equator, where the model has a wall
EDGE, BLEND = 3, 4  # rows at the edge of an inner grid to leave out, as the page of the NGM does, and over how many more it takes over
CALM = 12  # degrees north, up to where the model damps its weather to keep the wall quiet. No highs and lows are marked there
AT_ONCE = 8  # files to download side by side
LATE = dt.timedelta(hours=12)  # a forecast this old is worth a warning


def ask(name):
    """A file of its page. They are text, and a third of the size when packed for the way."""
    request = urllib.request.Request(SOURCE + name, headers={'User-Agent': 'globe-updater/1', 'Accept-Encoding': 'gzip'})
    for wait in (3, 10, None):
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                data = answer.read()
                return gzip.decompress(data) if answer.headers['Content-Encoding'] == 'gzip' else data
        except (OSError, EOFError, http.client.HTTPException) as error:
            if wait is None or getattr(error, 'code', 500) < 500:
                raise
            time.sleep(wait)


def newest():
    """What the page says about its latest run."""
    return max(json.loads(ask('index.json'))['runs'], key=lambda run: run['id'])


def read(chart, meta):
    """The fields of a chart by name, each as a list with its numbers on every grid of the model."""
    import numpy as np
    chart = json.loads(chart)
    names, slabs, grids = chart['fields'], chart['slabs'], meta['grids']
    if chart['format'] != FORMAT or [slab[:2] for slab in slabs] != [[grid['nx'], grid['ny']] for grid in grids for _ in names]:
        raise ValueError(f"a chart of another make: {chart['format']}, {len(slabs)} fields on {len(grids)} grids")
    data, size = base64.b64decode(chart['data']), sum(nx * ny for nx, ny, _ in slabs)
    off = np.frombuffer(data, np.int8, size).astype(np.int64)
    off[off == -128] = np.frombuffer(data, '<i4', offset=size)  # those that did not fit into a byte
    found, start = {name: [] for name in names}, 0
    for name, (nx, ny, step) in zip(names * len(grids), slabs):
        found[name].append(off[start:start + nx * ny].reshape(ny, nx).cumsum(0).cumsum(1) * step)
        start += nx * ny
    return found


def cubic(x):
    """How much each of the four points around counts, for a smooth curve through them (Catmull and Rom)."""
    return ((2 - x) * x - 1) * x / 2, ((3 * x - 5) * x * x + 2) / 2, ((4 - 3 * x) * x + 1) * x / 2, (x - 1) * x * x / 2


def straight(x):
    """The same for straight lines, which never go beyond the points."""
    return None, 1 - x, x, None


@functools.lru_cache(1)
def places(meta, every):
    """For each grid of the model, which comes as text: the points of every so many of those of the grid of GFS that need it, how much it counts there, and where they are
    on it: the number of the first of the 16 points around, when there is one row more on all sides, and how far they are from the second to the third."""
    import numpy as np
    meta = json.loads(meta)
    lat, lon = np.radians(90 - np.arange(0, NORTH, every) / 4)[:, None], np.radians(np.arange(0, WIDTH, every) / 4 - meta['lonc'] - 90)
    away = meta['re'] * np.cos(lat) / (1 + np.sin(lat))  # from the pole, on a polar stereographic map
    left, found = np.ones((len(lat), len(lon))), []  # how much is left for the coarser ones
    for grid in reversed(meta['grids']):  # the finest first
        x, y = ((away * part - grid[start]) / grid['dx'] for part, start in ((np.cos(lon), 'x0'), (np.sin(lon), 'y0')))
        inside = np.minimum(np.minimum(x, grid['nx'] - 1 - x), np.minimum(y, grid['ny'] - 1 - y))
        if grid['parent'] < 0 and inside.min() < 0:
            raise ValueError('the outer grid does not reach the equator')
        share = left * (1 if grid['parent'] < 0 else np.interp(inside, (EDGE, EDGE + BLEND), (0, 1)))
        left, here = left - share, share > 0
        x, y, column, row = x[here], y[here], x[here].astype(int), y[here].astype(int)
        found.append((here, share[here], row * (grid['nx'] + 3) + column, x - column, y - row))
    if left.any():
        raise ValueError('no grid for a part of the hemisphere')
    return found[::-1]


def regrid(values, meta, curve=cubic, every=1):
    """A field on the grid of GFS, or every so many of its points, from its numbers on each grid of the model: from the finest one there is, which takes over from the
    next little by little. South of the equator the last row goes on."""
    import numpy as np
    out = np.zeros(((NORTH - 1) // every + 1, WIDTH // every))
    for numbers, (here, share, first, x, y) in zip(values, places(json.dumps(meta), every)):
        wide, across, down = np.pad(numbers, (1, 2), 'edge'), curve(x), curve(y)
        rows = (weight * sum(part * wide.ravel()[first + i * wide.shape[1] + j] for j, part in enumerate(across) if part is not None) for i, weight in enumerate(down) if weight is not None)
        out[here] += share * sum(rows)
    return np.concatenate([out, np.repeat(out[-1:], (HEIGHT - NORTH) // every, 0)])


def turn(meta, east, north, curve=cubic, every=1):
    """The wind on the grid of GFS, as its parts eastward and northward. Which way is east changes from one point of the model to the next, and all the way round
    at the pole. So for regrid() it is turned to the two directions of the map of the model, along which nothing jumps."""
    import numpy as np
    across, up = [], []
    for grid, u, v in zip(meta['grids'], east, north):
        y, x = np.meshgrid(*(grid[start] + np.arange(grid[many]) * grid['dx'] for start, many in (('y0', 'ny'), ('x0', 'nx'))), indexing='ij')
        way = np.arctan2(y, x)
        across.append(-u * np.sin(way) - v * np.cos(way))
        up.append(u * np.cos(way) - v * np.sin(way))
        for row, column in np.argwhere(np.hypot(x, y)[1:-1, 1:-1] < grid['dx'] / 100) + 1:  # on the pole itself no way is east, so it gets the mean of the four points around
            for part in across[-1], up[-1]:
                part[row, column] = (part[row - 1, column] + part[row + 1, column] + part[row, column - 1] + part[row, column + 1]) / 4
    across, up = regrid(across, meta, curve, every), regrid(up, meta, curve, every)
    way = np.radians(np.arange(0, WIDTH, every) / 4 - meta['lonc'] - 90)
    return [up * np.cos(way) - across * np.sin(way), -across * np.cos(way) - up * np.sin(way)]


def make(meta, ground, folder, hours, charts, found, more):
    """Write the files of one hour, and return its highs and lows. charts: that of the hour, and the ones before and after, which are at hours.
    found: what sources() gives. more: the other chart of the hour, if there is one."""
    import numpy as np
    now, before, after = (read(chart, meta) for chart in charts)
    if more:
        now |= read(more, meta)
    lat = np.radians(90 - np.arange(HEIGHT) / 4)[:, None]
    pressure = regrid(now['mslp'], meta)
    # How much fell in between as each kind. Rain is what is left of the total.
    fell = {name: regrid([b - a for a, b in zip(before[name], after[name])], meta, straight) for name in ('precip', 'snow', 'sleet', 'frzrain')}
    kinds = {'CSNOW': fell['snow'], 'CICEP': fell['sleet'], 'CFRZR': fell['frzrain']}
    kinds['CRAIN'] = fell['precip'] - sum(kinds.values())
    rate, names = np.maximum(fell['precip'], 0) / (hours[1] - hours[0]), sorted(KINDS, key=KINDS.get)
    rate[NORTH:] = 0
    earth = 2 * 7.292115e-5 * np.sin(np.maximum(lat, 0))
    parts = {
        'pressure': [calm(pressure, 1)], 'thickness': [weather.layer(0, regrid(now['thick'], meta), ground)],
        'precipitation': weather.falling(rate, np.stack([kinds[name] for name in names]).argmax(0) + 1),
    }
    for name, source in found.items():
        if name.startswith('wind'):
            parts[name] = turn(meta, *(now[part] for part in source))
        else:
            field = regrid(now[source[0]], meta)
            parts[name] = [calm(field, 8) if name.startswith('height') else field - earth * 1e5 if name.startswith('vorticity') else field]
    for name, part in parts.items():
        (folder / f'{name}-{hours[2]}.bin').write_bytes(pack(part, **weather.FIELDS[name]))
    centres = weather.centres(pressure, np.where(lat > 0, ground, 9999))  # which looks for none where the land is high
    return [centre for centre in centres if centre[1] > CALM]


def at(level, sigma, pressure, layers):
    """Maps on the layers of the model, which are at so much of the pressure at the ground, from the ground up, read off at a level. Under the ground it is as near it."""
    import numpy as np
    depth, want = np.log(sigma), np.log(level / pressure)
    above = np.clip((depth[:, None, None] > want).sum(0), 1, len(sigma) - 1)
    part = np.clip((want - depth[above - 1]) / (depth[above] - depth[above - 1]), 0, 1)
    low, high = (np.take_along_axis(layers, i[None], 0)[0] for i in (above - 1, above))
    return low + (high - low) * part


def air(meta, folder, hour, chart):
    """Leave the soundings of an hour for soundings.finish(). The chart has the pressure and the height of the ground, and what is near it and then on each layer: the
    temperature, how far the dew point is below it, and the wind."""
    import numpy as np
    about, every, sigma = json.loads(chart), soundings.APART * 4, meta['sigma']
    meta = meta | {'grids': meta['grids'][:len(about['slabs']) // len(about['fields'])]}
    now, deep = read(chart, meta), range(len(sigma))
    put = lambda name: regrid(now[name], meta, straight, every)
    ground, pressure = put('zs'), put('psfc')
    celsius, below = (np.stack([put(f'{part}@{i}') for i in deep]) for part in ('t', 'dew'))
    winds = np.stack([turn(meta, now[f'u@{i}'], now[f'v@{i}'], straight, every) for i in deep], 1)
    warmer = np.stack([np.zeros_like(pressure), *soundings.under(celsius[0], pressure)])
    celsius, dew, east, north = (np.stack([part[0], *(at(level, sigma, pressure, part) for level in soundings.LEVELS)]) for part in (celsius, celsius - below, *winds))
    soundings.keep(folder, hour, ground, pressure, celsius + warmer, dew + warmer, east, north)


def land(path):
    """The height of the ground in GFS, which the page has already, on its whole grid."""
    import numpy as np
    index = json.loads((path / 'index.json').read_text(encoding='utf-8'))
    ground = unpack((path / index['folder'] / 'ground.bin').read_bytes(), **index['fields']['ground'])[0]
    wide = np.concatenate([ground, ground[:, :1]], 1)  # every second point: those between are halfway
    out = np.empty((HEIGHT, WIDTH))
    out[::2, ::2], out[::2, 1::2] = ground, (wide[:, 1:] + wide[:, :-1]) / 2
    out[1::2] = (out[:-1:2] + out[2::2]) / 2
    return out


def sources(names):
    """Which numbers of the NGM each field is made from that needs no others: one, or two for a wind, eastward and northward. Only those that can be made
    when it has the numbers with these names, and height only where there is vorticity too, because the page shows neither without the other."""
    both = [level for level in weather.LEVELS if {f'z{level}', f'avor{level}'} <= set(names)]
    found = [
        ('temperature', ['tsfc']), ('temperature', ['t2m']), ('wind', ['usfc', 'vsfc']), ('wind', ['u10', 'v10']),  # the later one counts when it has both
        *((f'wind{level}', [f'u{level}', f'v{level}']) for level in (*weather.LEVELS, weather.JET)),
        *((f'height{level}', [f'z{level}']) for level in both), *((f'vorticity{level}', [f'avor{level}']) for level in both),
    ]
    return {name: source for name, source in found if set(source) <= set(names)}


def shapes(over, names, low):
    """What the page has to know to read the fields with these names. low: which of them are of the lowest layer."""
    more = {'precipitation': {'over': over, 'typed': True}} | {name: {'layer': True} for name in low}
    return {name: about | more.get(name, {}) for name, about in weather.shapes().items() if name in names}


def files(hours, fields):
    return {'ground.bin'} | {f'{name}-{hour}.bin' for name in fields if name != 'ground' for hour in hours}


def whole(last, run):
    """The files of a run, as held() in update_weather.py asks for them."""
    fields = last['fields']
    known = set(ALWAYS) <= set(fields) and shapes(fields['precipitation']['over'], fields, [name for name in fields if fields[name].get('layer')])
    return fields == known and files(last['hours'], fields)


def build(run, path, folder):
    """Make every file of a run in a folder, and return its index."""
    hours, ground = run['frames'], land(path.parent / 'gfs')
    # The address with when it was made, because a run can be made again, and the servers on the way keep files for ten minutes.
    name = lambda file: f"runs/{run['id']}/{file}.json?{run['made']}"
    meta = json.loads(ask(name('meta')))
    if meta['start'] != run['start']:
        raise ValueError(f"started at {meta['start']} instead of {run['start']}")
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        wanted = [(kind, hour) for kind in ('f', 'w') for hour in hours if kind == 'f' or run.get('winds')]
        charts = dict(zip(wanted, pool.map(lambda chart: ask(name('{}_{:03d}'.format(*chart))), wanted)))
    there = {field for (_, hour), chart in charts.items() if hour == hours[0] for field in json.loads(chart)['fields']}
    found = sources(there)
    names = {'pressure', 'precipitation', 'thickness', 'ground', *found}
    missing = set(NEEDED) - there | set(ALWAYS) - names
    if missing:
        raise ValueError(f'nothing for {missing}')
    if newest() != run:
        raise ValueError('a newer run came in the meantime')
    with concurrent.futures.ProcessPoolExecutor() as pool:
        jobs = []
        for i, hour in enumerate(hours):
            before, after = hours[max(0, i - 1)], hours[min(len(hours) - 1, i + 1)]
            jobs.append(pool.submit(make, meta, ground, folder, (before, after, hour), [charts['f', at] for at in (hour, before, after)], found, charts.get(('w', hour))))
        try:
            centres = [job.result() for job in jobs]
        except Exception:
            pool.shutdown(cancel_futures=True)
            raise
        above, times = None, run.get('soundings', [])
        with soundings.spare('the NGM'):
            with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as fetchers:
                layers = list(fetchers.map(lambda hour: ask(name(f's_{hour:03d}')).decode(), times))
            list(pool.map(functools.partial(air, meta, folder), times, layers))
            above = soundings.finish(folder, pool.map, south=0)
    weather.tidy(folder)
    (folder / 'ground.bin').write_bytes(pack([ground], **weather.FIELDS['ground']))
    fields = shapes(2 * run['every'], names, [name for name in found if set(found[name]) & set(LOWEST)])
    return {'updated': run['start'], 'made': run['made'], 'folder': folder.name, 'south': 0, 'hours': hours, 'soundings': above, 'fields': fields, 'centres': centres}


def main(path):
    path, now, began = pathlib.Path(path), dt.datetime.now(UTC), time.monotonic()
    path.mkdir(parents=True, exist_ok=True)
    last, have = held(path, whole)
    try:
        run = newest()
        start = moment(run['start'])
        if have and (start, run['made']) <= (have, last['made']):
            print(f'ngm: already has the newest run, {have:%d %b %H:%M} UTC')
        else:
            size = renew(path, start, last, lambda folder: build(run, path, folder), f"-{moment(run['made']):%H%M}")
            print(f"ngm: run of {start:%d %b %H:%M} UTC, {len(run['frames'])} times, {size / 1e6:.0f} MB, in {time.monotonic() - began:.0f} s")
            have = start
    except Exception as error:  # the model is worked on, so now and then this is to be expected, and no reason for the job to fail
        print(f'ngm: {error!r}', file=sys.stderr)
        print('::warning::Could not get the newest forecast of the NGM: see the step for why.')
    if have and now - have > LATE:
        print(f'::warning::The newest forecast of the NGM is from {have:%d %b %H:%M} UTC.')


if __name__ == '__main__':
    main(sys.argv[1])
