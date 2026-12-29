#!/usr/bin/env python3
"""Take the newest forecast of the NGM, the Nested Grid Model that comes back to life at https://github.com/nikob8/NGM_Rebirth,
for the globe.

    pip install -r tools/requirements.txt
    python3 tools/update_ngm.py site/data/ngm

Needs no keys, but the forecast of GFS that update_weather.py keeps in the folder beside it, for the height of the ground.
The NGM runs in its own repository every three hours, by whatever its program is by then, and puts a chart for every hour of
two days on its page. So a new version of it shows here from its next run on, by itself. Its grids and hours are read from what
comes with each run, and may change. Does nothing when the folder already has the newest run. A new one is 37 MB to download,
in 99 files, and 29 MB once shrunk.

The folder is like the one that update_weather.py makes, and its maps are on the same grid and treated in the same way, so that
the two can be compared. But:

- The model ends at the equator: `south` in index.json is that latitude, and the page shows nothing beyond it. In the files the
  last row goes on to the south pole.
- There are only some of the fields: height and vorticity only at 500 hPa. The charts also have the height at 700 hPa, but no vorticity
  there. There is no motion either, because no map has to be made from those before and after.
- `temperature` and `wind` are the mean of the lowest layer of the model, and not those 2 and 10 m above the ground. `layer` in their fields says so.
- The wind higher up is in files of its own, which only the newest run has: `winds` in the list of runs says at which pressures. A run can
  come without it, or without the wind near the ground, and then it is left out here too.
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

import update_weather as weather
from update_events import moment
from update_unusual import unpack
from update_weather import HEIGHT, KINDS, UTC, WIDTH, calm, held, pack, renew

SOURCE = 'https://nikob8.github.io/NGM_Rebirth/live/'
FORMAT = 'ngm-frame-d8'  # how its page packs a chart: pack_fields() in tools/pack_web.py there
ALOFT = *weather.LEVELS, weather.JET  # hPa at which the page shows the wind, when a run has it there
FIELDS = 'temperature', 'wind', *(f'wind{level}' for level in ALOFT), 'pressure', 'precipitation', 'height500', 'thickness', 'vorticity500', 'ground'  # as in update_weather.py
NEEDED = 'tsfc', 'mslp', 'z500', 'thick', 'avor500', 'precip', 'snow', 'sleet', 'frzrain'  # and what the NGM calls those that they are made from
WIND = 'usfc', 'vsfc'  # the same for the wind near the ground, eastward and northward, when a run has it. At 850 hPa it is u850 and v850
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
def places(meta):
    """For each grid of the model, which comes as text: the points of the globe that need it, how much it counts there, and where they are
    on it: the number of the first of the 16 points around, when there is one row more on all sides, and how far they are from the second to the third."""
    import numpy as np
    meta = json.loads(meta)
    lat, lon = np.radians(90 - np.arange(NORTH) / 4)[:, None], np.radians(np.arange(WIDTH) / 4 - meta['lonc'] - 90)
    away = meta['re'] * np.cos(lat) / (1 + np.sin(lat))  # from the pole, on a polar stereographic map
    left, found = np.ones((NORTH, WIDTH)), []  # how much is left for the coarser ones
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


def regrid(values, meta, curve=cubic):
    """A field on the grid of GFS, from its numbers on each grid of the model: from the finest one there is, which takes over from the next little by little.
    South of the equator the last row goes on."""
    import numpy as np
    out = np.zeros((NORTH, WIDTH))
    for numbers, (here, share, first, x, y) in zip(values, places(json.dumps(meta))):
        wide, across, down = np.pad(numbers, (1, 2), 'edge'), curve(x), curve(y)
        rows = (weight * sum(part * wide.ravel()[first + i * wide.shape[1] + j] for j, part in enumerate(across) if part is not None) for i, weight in enumerate(down) if weight is not None)
        out[here] += share * sum(rows)
    return np.concatenate([out, np.repeat(out[-1:], HEIGHT - NORTH, 0)])


def turn(meta, east, north):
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
    across, up = regrid(across, meta), regrid(up, meta)
    way = np.radians(np.arange(WIDTH) / 4 - meta['lonc'] - 90)
    return [up * np.cos(way) - across * np.sin(way), -across * np.cos(way) - up * np.sin(way)]


def make(meta, ground, folder, hours, charts, blowing, aloft):
    """Write the files of one hour, and return its highs and lows. charts: that of the hour, and the ones before and after, which are at hours.
    blowing: what winds() gives. aloft: the chart with those higher up, if there is one."""
    import numpy as np
    now, before, after = (read(chart, meta) for chart in charts)
    lat = np.radians(90 - np.arange(HEIGHT) / 4)[:, None]
    fields = {name: regrid(now[name], meta) for name in ('tsfc', 'mslp', 'z500', 'thick', 'avor500')}
    # How much fell in between as each kind. Rain is what is left of the total.
    fell = {name: regrid([b - a for a, b in zip(before[name], after[name])], meta, straight) for name in ('precip', 'snow', 'sleet', 'frzrain')}
    kinds = {'CSNOW': fell['snow'], 'CICEP': fell['sleet'], 'CFRZR': fell['frzrain']}
    kinds['CRAIN'] = fell['precip'] - sum(kinds.values())
    rate, names = np.maximum(fell['precip'], 0) / (hours[1] - hours[0]), sorted(KINDS, key=KINDS.get)
    rate[NORTH:] = 0
    earth = 2 * 7.292115e-5 * np.sin(np.maximum(lat, 0))
    parts = {
        'temperature': [fields['tsfc']], 'pressure': [calm(fields['mslp'], 1)], 'height500': [calm(fields['z500'], 8)],
        'thickness': [weather.layer(0, fields['thick'], ground)], 'vorticity500': [fields['avor500'] - earth * 1e5],
        'precipitation': weather.falling(rate, np.stack([kinds[name] for name in names]).argmax(0) + 1),
    }
    if aloft:
        now |= read(aloft, meta)
    for name, wind in blowing.items():
        parts[name] = turn(meta, *(now[part] for part in wind))
    for name, part in parts.items():
        (folder / f'{name}-{hours[2]}.bin').write_bytes(pack(part, **weather.FIELDS[name]))
    found = weather.centres(fields['mslp'], np.where(lat > 0, ground, 9999))  # which looks for none where the land is high
    return [centre for centre in found if centre[1] > CALM]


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


def winds(names):
    """The winds that can be made of the fields with these names, and of which two of them each."""
    found = {'wind': WIND} | {f'wind{level}': (f'u{level}', f'v{level}') for level in ALOFT}
    return {name: parts for name, parts in found.items() if set(parts) <= set(names)}


def shapes(over, blowing):
    """What the page has to know to read each field. blowing: the winds that there are, by name."""
    more = {'temperature': {'layer': True}, 'wind': {'layer': True}, 'precipitation': {'over': over, 'typed': True}}
    return {name: about | more.get(name, {}) for name, about in weather.shapes().items() if name in FIELDS and (name in blowing or not name.startswith('wind'))}


def files(hours, fields):
    return {'ground.bin'} | {f'{name}-{hour}.bin' for name in fields if name != 'ground' for hour in hours}


def whole(last, run):
    """The files of a run, as held() in update_weather.py asks for them."""
    fields = last['fields']
    return fields == shapes(fields['precipitation']['over'], fields) and files(last['hours'], fields)


def build(run, path, folder):
    """Make every file of a run in a folder, and return its index."""
    hours, ground = run['frames'], land(path.parent / 'gfs')
    # The address with when it was made, because a run can be made again, and the servers on the way keep files for ten minutes.
    name = lambda file: f"runs/{run['id']}/{file}.json?{run['made']}"
    meta = json.loads(ask(name('meta')))
    missing = set(NEEDED) - set(meta['fields'])
    if missing or meta['start'] != run['start']:
        raise ValueError(f"no {missing}" if missing else f"started at {meta['start']} instead of {run['start']}")
    blowing = winds([*meta['fields'], *(f'{part}{level}' for level in run.get('winds', []) for part in 'uv')])
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        wanted = [(kind, hour) for kind in ('f', 'w') for hour in hours if kind == 'f' or run.get('winds')]
        charts = dict(zip(wanted, pool.map(lambda chart: ask(name('{}_{:03d}'.format(*chart))), wanted)))
    if newest() != run:
        raise ValueError('a newer run came in the meantime')
    with concurrent.futures.ProcessPoolExecutor() as pool:
        jobs = []
        for i, hour in enumerate(hours):
            before, after = hours[max(0, i - 1)], hours[min(len(hours) - 1, i + 1)]
            jobs.append(pool.submit(make, meta, ground, folder, (before, after, hour), [charts['f', at] for at in (hour, before, after)], blowing, charts.get(('w', hour))))
        try:
            found = [job.result() for job in jobs]
        except Exception:
            pool.shutdown(cancel_futures=True)
            raise
    (folder / 'ground.bin').write_bytes(pack([ground], **weather.FIELDS['ground']))
    return {'updated': run['start'], 'made': run['made'], 'folder': folder.name, 'south': 0, 'hours': hours, 'fields': shapes(2 * run['every'], blowing), 'centres': found}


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
