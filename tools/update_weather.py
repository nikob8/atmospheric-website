#!/usr/bin/env python3
"""Fetch the newest GFS forecast for the globe, and shrink it for the page.

    pip install -r tools/requirements.txt
    python3 tools/update_weather.py site/data/gfs

Needs no keys. Does nothing when the folder already has the newest complete run,
which takes a second to find out. A new run is about 190 MB to download and 24 MB
once shrunk. The folder changes only when the whole of a new run is ready, so if
anything goes wrong the last forecast stays, with its own time on it.

index.json      {updated, folder, hours, fields, centres}: updated is when the run
                started, and hours are the forecast times, counted from then.
                fields says how each field was stored: its width and height, the
                size of one step, its zero, and how many parts it has. centres
                lists the highs and lows for each of the hours as
                [longitude, latitude, hPa, 1 for a high or 0 for a low], the most
                pronounced first.
<run>/<field>-<hour>.bin
                One field: temperature in °C 2 m above the ground, wind in m/s
                10 m above the ground (its eastward part, then its northward
                part), or pressure in hPa at sea level, a little smoothed. Rows run from the north
                pole to the south pole, and columns east from 0°. pack() says how
                the numbers are written. The run before is kept too, for pages
                that still have the last index.
"""
import concurrent.futures
import datetime as dt
import http.client
import json
import pathlib
import shutil
import sys
import time
import urllib.error
import urllib.request
import zlib

UTC = dt.timezone.utc
SOURCES = (  # two public copies of NOAA's files, laid out the same way
    'https://noaa-gfs-bdp-pds.s3.amazonaws.com/',
    'https://storage.googleapis.com/global-forecast-system/',
)
FILE = 'gfs.{0:%Y%m%d}/{0:%H}/atmos/gfs.t{0:%H}z.pgrb2.0p25.f{1:03d}'
HOURS = range(3, 133, 3)  # a run is at least 3 hours old when it arrives, and this leaves 5 days after the next is due
WIDTH, HEIGHT = 1440, 721  # a quarter of a degree
MESSAGES = {
    'temperature': ['TMP:2 m above ground'],
    'wind': ['UGRD:10 m above ground', 'VGRD:10 m above ground'],
    'pressure': ['PRMSL:mean sea level'],
}
GROUND = 'HGT:surface'
# every: keep one point in so many. step and zero: how values become whole numbers. low, high: anything beyond is a
# mistake, so well clear of real values. Sea-level pressure under Tibet passes 1110 hPa in some winters.
FIELDS = {
    'temperature': {'every': 1, 'step': .5, 'zero': 0, 'low': -100, 'high': 65},
    'wind': {'every': 2, 'step': .5, 'zero': 0, 'low': -120, 'high': 120},
    'pressure': {'every': 2, 'step': .1, 'zero': 1000, 'low': 850, 'high': 1200},
}


def get(url, first=None, last=None):
    """A file, or the bytes from first to last of one."""
    headers = {'User-Agent': 'globe-updater/1'}
    if first is not None:
        headers['Range'] = f'bytes={first}-{last}'
    for wait in (3, 10, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as answer:
                if first is not None and answer.status != 206:
                    raise ValueError(f'{url}: asked for a part, got the whole file')
                return answer.read()
        except (OSError, http.client.HTTPException) as error:
            if wait is None or isinstance(error, urllib.error.HTTPError) and error.code < 500:
                raise
            time.sleep(wait)


def newest(source, now):
    """The latest run that is all there."""
    latest = now.replace(hour=now.hour // 6 * 6, minute=0, second=0, microsecond=0)
    for back in range(5):
        run = latest - dt.timedelta(hours=6 * back)
        try:
            get(source + FILE.format(run, HOURS[-1]) + '.idx')
            return run
        except urllib.error.HTTPError as error:
            if error.code not in (403, 404):
                raise
    raise ValueError('no run from the last day')


def messages(url, wanted):
    """The wanted messages of one GRIB file, found with the index beside it."""
    rows = [line.split(':') for line in get(url + '.idx').decode().splitlines()]
    starts, found = [int(row[1]) for row in rows], {}
    for row, start in zip(rows, starts):
        name = ':'.join(row[3:5])
        if name in wanted and name not in found:
            end = min((s for s in starts if s > start), default=None)
            if end is None:
                raise ValueError(f'{url}: {name} is the last message, so its length is unknown')
            found[name] = get(url, start, end - 1)
    if len(found) < len(wanted):
        raise ValueError(f'{url}: no {set(wanted) - set(found)}')
    return found


def read(message, valid):
    """The numbers of one GRIB message, as rows from north to south, after checking that it is what it should be."""
    import eccodes
    handle = eccodes.codes_new_from_message(message)
    try:
        ask = lambda key: eccodes.codes_get(handle, key)
        grid = [ask(k) for k in ('gridType', 'Ni', 'Nj', 'latitudeOfFirstGridPointInDegrees', 'longitudeOfFirstGridPointInDegrees', 'jScansPositively', 'iScansNegatively', 'bitmapPresent')]
        if grid != ['regular_ll', WIDTH, HEIGHT, 90, 0, 0, 0, 0]:
            raise ValueError(f'not the expected grid: {grid}')
        when = f"{ask('validityDate')}{ask('validityTime'):04d}"
        if when != f'{valid:%Y%m%d%H%M}':
            raise ValueError(f'valid at {when} instead of {valid:%Y%m%d%H%M}')
        return eccodes.codes_get_values(handle).reshape(HEIGHT, WIDTH)
    finally:
        eccodes.codes_release(handle)


def pack(parts, every, step, zero, low, high):
    """Whole numbers of steps from zero. Each is written as its difference from a guess made from its
    neighbours to the left, above, and above left (the one JPEG-LS uses), folded so that small
    differences of either sign are small numbers. All the low bytes come first, then all the high
    bytes, compressed with zlib. site/js/field-build.js undoes it."""
    import numpy as np
    folded = []
    for part in parts:
        if not (part.min() >= low and part.max() <= high):  # also catches missing values
            raise ValueError(f'out of range: {part.min()} to {part.max()}')
        whole = np.rint((part[::every, ::every] - zero) / step).astype(np.int32)
        around = np.pad(whole, ((1, 0), (1, 0)))
        left, above, corner = around[1:, :-1], around[:-1, 1:], around[:-1, :-1]
        small, large = np.minimum(left, above), np.maximum(left, above)
        guess = np.where(corner >= large, small, np.where(corner <= small, large, left + above - corner))
        off = whole - guess
        folded.append(np.where(off < 0, -2 * off - 1, 2 * off).astype('<u2'))
    numbers = np.stack(folded)
    return zlib.compress((numbers & 255).astype(np.uint8).tobytes() + (numbers >> 8).astype(np.uint8).tobytes(), 9)


def blur(field, reach):
    """The mean of the square of points up to so many away, across the date line but not the poles."""
    import numpy as np
    size = 2 * reach + 1
    edged = np.pad(np.pad(field, ((0, 0), (reach + 1, reach)), 'wrap'), ((reach + 1, reach), (0, 0)), 'edge')
    total = edged.cumsum(0).cumsum(1)
    return (total[size:, size:] - total[:-size, size:] - total[size:, :-size] + total[:-size, :-size]) / size ** 2


def calm(pressure):
    """Without the ripples of less than about 1 hPa, which would make the lines on the globe tremble.
    Whatever differs more from its surroundings, such as the eye of a cyclone, stays as it is."""
    import numpy as np
    smooth = blur(blur(blur(pressure, 2), 2), 2)
    off = pressure - smooth
    t = np.clip((np.abs(off) - .4) / 1.2, 0, 1)
    return smooth + off * t * t * (3 - 2 * t)


def centres(pressure, ground):
    """Highs and lows: places with the highest or lowest pressure for 8 degrees around, that stand out
    from what surrounds them. Not where the ground is high, because sea-level pressure means little there."""
    import numpy as np
    coarse, land = blur(pressure, 3)[2::4, ::4], ground[2::4, ::4]  # every degree, and never on a pole
    lat, lon = np.meshgrid(np.radians(89.5 - np.arange(coarse.shape[0])), np.radians(np.arange(360)), indexing='ij')
    points = np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], -1)
    found = []
    for high in (1, 0):
        field = coarse if high else -coarse
        around = np.pad(field, ((1, 1), (0, 0)), constant_values=-np.inf)
        around = np.concatenate([around[:, -1:], around, around[:, :1]], 1)
        peaks = np.all([field >= around[1 + y:181 + y, 1 + x:361 + x] for y in (-1, 0, 1) for x in (-1, 0, 1)], 0) & (land < 1500)
        for y, x in np.argwhere(peaks):
            near = points @ points[y, x]
            within = near > np.cos(np.radians(8))
            circle, ring = within & (land < 1500), within & (near < np.cos(np.radians(6)))
            stands = field[y, x] - field[ring].mean()
            if field[y, x] < field[circle].max() or stands < 2.5:
                continue
            rows, columns = np.arange(max(0, 4 * y - 2), min(HEIGHT, 4 * y + 7)), np.arange(4 * x - 4, 4 * x + 5) % WIDTH
            part = pressure[np.ix_(rows, columns)]
            row, column = np.unravel_index(part.argmax() if high else part.argmin(), part.shape)
            if ground[rows[row], columns[column]] > 2000:
                continue
            east = columns[column] / 4
            found.append((-stands, [round(float(east - 360 if east > 180 else east), 2), round(float(90 - rows[row] / 4), 2), round(float(part[row, column])), high]))
    return [centre for _, centre in sorted(found)]


def make(source, run, hour, folder):
    """Write the files of one hour, and return its highs and lows."""
    url, valid = source + FILE.format(run, hour), run + dt.timedelta(hours=hour)
    files = messages(url, [GROUND, *(name for names in MESSAGES.values() for name in names)])
    values = {name: read(message, valid) for name, message in files.items()}
    values['TMP:2 m above ground'] -= 273.15
    values['PRMSL:mean sea level'] /= 100
    found = centres(values['PRMSL:mean sea level'], values[GROUND])
    values['PRMSL:mean sea level'] = calm(values['PRMSL:mean sea level'])
    for name, field in FIELDS.items():
        (folder / f'{name}-{hour}.bin').write_bytes(pack([values[m] for m in MESSAGES[name]], **field))
    return found


def build(source, run, folder):
    """Make every file of a run in a folder, and return its index."""
    fields = {
        name: {'width': len(range(0, WIDTH, f['every'])), 'height': len(range(0, HEIGHT, f['every'])), 'step': f['step'], 'zero': f['zero'], 'parts': len(MESSAGES[name])}
        for name, f in FIELDS.items()
    }
    with concurrent.futures.ProcessPoolExecutor() as pool:
        jobs = [pool.submit(make, source, run, hour, folder) for hour in HOURS]
        try:
            found = [job.result() for job in jobs]
        except Exception:
            pool.shutdown(cancel_futures=True)
            raise
    return {'updated': f'{run:%Y-%m-%dT%H:%M:%SZ}', 'folder': folder.name, 'hours': list(HOURS), 'fields': fields, 'centres': found}


def held(path):
    """The index in the folder and when its run started, or two Nones when it is missing or of another make."""
    try:
        last = json.loads((path / 'index.json').read_text(encoding='utf-8'))
        have = dt.datetime.fromisoformat(last['updated'].replace('Z', '+00:00'))
        files = {f'{name}-{hour}.bin' for name in FIELDS for hour in HOURS}
        if last['hours'] == list(HOURS) and files <= {f.name for f in (path / last['folder']).iterdir()}:
            return last, have
    except (OSError, ValueError, KeyError):
        pass
    return None, None


def main(path):
    path, now = pathlib.Path(path), dt.datetime.now(UTC)
    path.mkdir(parents=True, exist_ok=True)
    last, have = held(path)
    runs = []
    for source in SOURCES:
        try:
            runs.append((newest(source, now), source))
        except Exception as error:  # whatever went wrong, there is another copy
            print(f'weather: {source}: {error!r}', file=sys.stderr)
    runs.sort(key=lambda r: r[0], reverse=True)
    if have and runs and runs[0][0] <= have:
        print(f'weather: already has the newest run, {have:%d %b %H:%M} UTC')
        return
    for run, source in runs:
        if have and run <= have:
            break
        making, began = path / 'making', time.monotonic()
        try:
            shutil.rmtree(making, ignore_errors=True)
            folder = making / f'{run:%Y%m%d%H}'
            folder.mkdir(parents=True)
            index = build(source, run, folder)
        except Exception as error:
            print(f'weather: {source}: {error!r}', file=sys.stderr)
            shutil.rmtree(making, ignore_errors=True)
            continue
        shutil.rmtree(path / folder.name, ignore_errors=True)
        folder.rename(path / folder.name)
        making.rmdir()
        (path / 'index.json').write_text(json.dumps(index, separators=(',', ':')), encoding='utf-8')
        for old in path.iterdir():
            if old.is_dir() and old.name not in (folder.name, last and last['folder']):
                shutil.rmtree(old)
        size = sum(f.stat().st_size for f in (path / folder.name).iterdir())
        print(f'weather: run of {run:%d %b %H:%M} UTC, {len(HOURS)} times, {size / 1e6:.0f} MB, in {time.monotonic() - began:.0f} s')
        return
    if have and now - have < dt.timedelta(hours=12):  # the next try is soon enough
        print(f'::warning::Kept the weather forecast of {have:%d %b %H:%M} UTC, because a newer one did not arrive whole.')
        return
    sys.exit('weather: could not get a new forecast')


if __name__ == '__main__':
    main(sys.argv[1])
