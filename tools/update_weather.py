#!/usr/bin/env python3
"""Fetch the newest GFS forecast for the globe, and shrink it for the page.

    pip install -r tools/requirements.txt
    python3 tools/update_weather.py site/data/gfs

Needs no keys. Does nothing when the folder already has the newest complete run,
which takes a second to find out. A new run is about 1.8 GB to download and 118 MB
once shrunk. The folder changes only when the whole of a new run is ready, so if
anything goes wrong the last forecast stays, with its own time on it.

index.json      {updated, folder, hours, fields, centres, stations}: updated is when the run
                started, and hours are the forecast times, counted from then.
                fields says how each field was stored: its width and height, the
                size of one step, its zero, and how many parts it has. centres
                lists the highs and lows for each of the hours as
                [longitude, latitude, hPa, 1 for a high or 0 for a low], the most
                pronounced first. stations is for the files that station_forecast.py
                describes, which say for every hour what the model has at airports.
<run>/<field>-<hour>.bin
                One field, with rows from the north pole to the south pole, and
                columns east from 0°. pack() says how the numbers are written. The
                run before is kept too, for pages that still have the last index.
                temperature     °C, 2 m above the ground
                wind            m/s, 10 m above the ground: its eastward part, then
                                its northward part. wind850 is the same where the
                                pressure is 850 hPa, and so on.
                pressure        hPa at sea level, a little smoothed
                height500       metres above the sea where the pressure is 500 hPa,
                                a little smoothed, and so on
                thickness       metres from where the pressure is 1000 hPa up to where it is
                                500 hPa, a little smoothed, and more so over high
                                land. The warmer the air in between, the more.
                vorticity500    how fast the wind there turns, relative to the Earth,
                                in 0.00001 a second, a little smoothed. More than 0
                                is anticlockwise.
                precipitation   how much falls at that moment, as amount() writes it,
                                then what it is: a number from KINDS, or 0 where
                                it is dry. Only next to a wet point does a dry one
                                keep its amount, which is under 0.1 mm an hour
                motion500       how far the storms at that level have moved since the
                                hour before in the list, in degrees to the east and
                                then to the north. With that, the page makes the maps
                                for the hours in between. The first hour has none. motion is for
                the wind near the ground: that at 850 hPa, but only at sea, because
                at a coast that wind stays where it is.
<run>/ground.bin
                The height of the ground in the model, in metres. Where it is above
                the height of a pressure level, that level is under the ground, and
                what the model says there means nothing.
"""
import concurrent.futures
import datetime as dt
import functools
import http.client
import itertools
import json
import pathlib
import shutil
import sys
import time
import urllib.error
import urllib.request
import zlib

import motion
import station_forecast

UTC = dt.timezone.utc
SOURCES = (  # two public copies of NOAA's files, laid out the same way
    'https://noaa-gfs-bdp-pds.s3.amazonaws.com/',
    'https://storage.googleapis.com/global-forecast-system/',
)
FILE = 'gfs.{0:%Y%m%d}/{0:%H}/atmos/gfs.t{0:%H}z.pgrb2.0p25.f{1:03d}'
HOURS = range(3, 133, 3)  # a run is at least 3 hours old when it arrives, and this leaves 5 days after the next is due
PATIENCE = 200  # seconds after the start of a run, from which on no more of those hours are fetched. The job has a limit, and can do without them
HOURLY = 120  # up to there GFS has every hour, which the stations show
WIDTH, HEIGHT = 1440, 721  # a quarter of a degree
# Pressures in hPa, which is the same as mb, each with its height in the tropics. That is where counting starts,
# because the heights there change so little that the page needs their fractions to draw a line.
LEVELS = {850: 1500, 700: 3120, 500: 5880, 300: 9600}
JET = 200  # and one more for the wind alone
KINDS = {'CRAIN': 1, 'CSNOW': 2, 'CFRZR': 3, 'CICEP': 4}  # rain, snow, freezing rain, ice pellets
WIND = 'UGRD', 'VGRD'
NEAR = [
    'TMP:2 m above ground', 'PRMSL:mean sea level', 'HGT:surface', *(f'{part}:10 m above ground' for part in WIND),
    'PRATE:surface', *(f'{kind}:surface' for kind in KINDS),
    'DPT:2 m above ground', 'GUST:surface', 'LCDC:low cloud layer', 'MCDC:middle cloud layer', 'HGT:cloud ceiling',  # these for the stations alone
]
MESSAGES = [
    *NEAR, *(f'{part}:{level} mb' for level in LEVELS for part in (*WIND, 'HGT', 'ABSV')), *(f'{part}:{JET} mb' for part in WIND), 'HGT:1000 mb',
]
# every: keep one point in so many. step and zero: how values become whole numbers. low, high: anything beyond is a
# mistake, so well clear of real values. Sea-level pressure under Tibet passes 1110 hPa in some winters.
FIELDS = {
    'temperature': {'every': 1, 'step': .5, 'zero': 0, 'low': -100, 'high': 65},
    'wind': {'every': 2, 'step': .5, 'zero': 0, 'low': -120, 'high': 120},
    'pressure': {'every': 2, 'step': .1, 'zero': 1000, 'low': 850, 'high': 1200},
    'precipitation': {'every': 1, 'step': 1, 'zero': 0, 'low': 0, 'high': 255},
    **{f'wind{level}': {'every': 2, 'step': .5 if level > 500 else 1, 'zero': 0, 'low': -180, 'high': 180} for level in (*LEVELS, JET)},
    **{f'height{level}': {'every': 2, 'step': .25, 'zero': zero, 'low': zero - 2500, 'high': zero + 2500} for level, zero in LEVELS.items()},
    'thickness': {'every': 2, 'step': .5, 'zero': 5760, 'low': 3800, 'high': 6800},  # the zero is in the tropics here too
    **{f'vorticity{level}': {'every': 2, 'step': .5, 'zero': 0, 'low': -1000, 'high': 1000} for level in LEVELS},
    **{f'motion{level}': {'every': motion.APART, 'step': .25 / motion.FINEST, 'zero': 0, 'low': -90, 'high': 90} for level in ('', *LEVELS)},
    'ground': {'every': 2, 'step': 20, 'zero': 0, 'low': -500, 'high': 9000},
}
PARTS = {name: 2 if name.startswith(('wind', 'precipitation', 'motion')) else 1 for name in FIELDS}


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


def newest(source, now, name=FILE, hours=HOURS):
    """The latest run that is all there. name: how its files are called."""
    latest = now.replace(hour=now.hour // 6 * 6, minute=0, second=0, microsecond=0)
    for back in range(5):
        run = latest - dt.timedelta(hours=6 * back)
        try:
            with concurrent.futures.ThreadPoolExecutor(8) as pool:  # they do not arrive in order
                list(pool.map(lambda hour: get(source + name.format(run, hour) + '.idx'), hours))
            return run
        except urllib.error.HTTPError as error:
            if error.code not in (403, 404):
                raise
    raise ValueError('no run from the last day')


def messages(url, wanted):
    """The wanted messages of one GRIB file, found with the index beside it."""
    rows = [line.split(':') for line in get(url + '.idx').decode().splitlines()]
    starts, places = [int(row[1]) for row in rows], {}
    for row, start in zip(rows, starts):
        name, when = ':'.join(row[3:5]), row[5]
        if name in wanted and name not in places and 'ave' not in when and 'acc' not in when:  # at that moment, not over some hours
            end = min((s for s in starts if s > start), default=None)
            if end is None:
                raise ValueError(f'{url}: {name} is the last message, so its length is unknown')
            places[name] = start, end - 1
    if len(places) < len(wanted):
        raise ValueError(f'{url}: no {set(wanted) - set(places)}')
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        return dict(zip(places, pool.map(lambda place: get(url, *place), places.values())))


def read(message, valid, width=WIDTH, height=HEIGHT):
    """The numbers of one GRIB message, as rows from north to south, after checking that it is what it should be."""
    import eccodes
    handle = eccodes.codes_new_from_message(message)
    try:
        ask = lambda key: eccodes.codes_get(handle, key)
        grid = [ask(k) for k in ('gridType', 'Ni', 'Nj', 'latitudeOfFirstGridPointInDegrees', 'longitudeOfFirstGridPointInDegrees', 'jScansPositively', 'iScansNegatively', 'bitmapPresent')]
        if grid != ['regular_ll', width, height, 90, 0, 0, 0, 0]:
            raise ValueError(f'not the expected grid: {grid}')
        when = f"{ask('validityDate')}{ask('validityTime'):04d}"
        if when != f'{valid:%Y%m%d%H%M}':
            raise ValueError(f'valid at {when} instead of {valid:%Y%m%d%H%M}')
        return eccodes.codes_get_values(handle).reshape(height, width)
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
    zip = zlib.compressobj(6, strategy=zlib.Z_FILTERED)  # as small as the slowest setting without it, in a seventh of the time
    return zip.compress((numbers & 255).astype(np.uint8).tobytes() + (numbers >> 8).astype(np.uint8).tobytes()) + zip.flush()


def blur(field, reach):
    """The mean of the square of points up to so many away, across the date line but not the poles."""
    import numpy as np
    size = 2 * reach + 1
    edged = np.pad(np.pad(field, ((0, 0), (reach + 1, reach)), 'wrap'), ((reach + 1, reach), (0, 0)), 'edge')
    total = edged.cumsum(0).cumsum(1)
    return (total[size:, size:] - total[:-size, size:] - total[size:, :-size] + total[:-size, :-size]) / size ** 2


def calm(field, ripple):
    """Without the ripples of less than about that much, which would make the lines on the globe tremble.
    Whatever differs more from its surroundings, such as the eye of a cyclone, stays as it is."""
    import numpy as np
    smooth = blur(blur(blur(field, 2), 2), 2)
    off = field - smooth
    t = np.clip((np.abs(off) / ripple - .4) / 1.2, 0, 1)
    return smooth + off * t * t * (3 - 2 * t)


def broad(field, reach):
    """The mean of the points up to so many rows away, and as far to the east and west. Near the poles that is many
    more points than rows, and at a pole the whole circle, so that it has one value there."""
    import numpy as np
    (rows, columns), size = field.shape, 2 * reach + 1
    half = columns // 2
    down = np.pad(field, ((reach + 1, reach), (0, 0)), 'edge').cumsum(0)
    down = (down[size:] - down[:-size]) / size  # first, or the pole would not come out even
    circle = np.sin(np.linspace(0, np.pi, rows))  # how long each row is, next to the equator
    across = np.minimum(np.rint(reach / np.maximum(circle, 1e-9)), half - 1).astype(int)[:, None]
    total = np.pad(down, ((0, 0), (half, half)), 'wrap').cumsum(1)
    down, right = np.arange(rows)[:, None], np.arange(columns) + half
    return (total[down, right + across] - total[down, right - across - 1]) / (2 * across + 1)


def layer(bottom, top, ground):
    """How thick the air between two pressure levels is, in metres. Where the land is high, the lower level is far
    under the ground. The model then makes up the air down there, differently for each mountain and valley. Only what
    is about the same for a few hundred kilometres is kept there."""
    import numpy as np
    thickness = top - bottom
    smooth = broad(broad(broad(thickness, 6), 6), 6)
    high = np.clip((blur(blur(ground, 3), 3) - 700) / 1000, 0, 1)
    return calm(thickness, 8) * (1 - high) + smooth * high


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


def amount(rate, least=.1):
    """Precipitation in mm an hour, on a scale with room for drizzle and for cloudbursts: every 10 steps are
    about twice as much. 0.1 mm an hour is 10, 1 is 35, 10 is 67 and 100 is 100.
    With another least, the same for other things that come in very different amounts."""
    import numpy as np
    return np.minimum(10 * np.log2(1 + np.maximum(rate, 0) / least), 255)


def kinds(flags, celsius):
    """What falls at each point, as a number from KINDS. The model does not say so for some showers, mostly in
    the tropics. Those are rain, or snow when it is cold."""
    import numpy as np
    kind = np.where(celsius > 1.5, KINDS['CRAIN'], KINDS['CSNOW'])
    for name, number in KINDS.items():  # should there ever be two at once, the more dangerous one, which comes later
        kind = np.where(flags[name] > .5, number, kind)
    return kind


def falling(rate, kind):
    """The two parts of `precipitation`, from how much falls in mm an hour and a number from KINDS."""
    import numpy as np
    wet = rate >= .1  # less than that counts as dry
    beside = blur(wet.astype(float), 1) > 1e-6  # but next to a wet point it is kept, so that the page finds the edge in between
    return [amount(np.where(beside, rate, 0)), kind * wet]


def spin(absolute):
    """Vorticity relative to the Earth, in 0.00001 a second, from the absolute one, which includes the Earth's own
    turning. Without the finest grain, which hides the storms and fronts."""
    import numpy as np
    earth = 2 * 7.292115e-5 * np.sin(np.radians(90 - np.arange(HEIGHT) / 4))
    return blur(blur((absolute - earth[:, None]) * 1e5, 1), 1)


def open_sea(ground):
    """1 from 4 degrees off the land, and 0 up to 2 degrees from it and on it. ground: its height in metres."""
    import numpy as np
    return broad((broad((np.abs(ground) > 1).astype(float), 12) < 1e-6).astype(float), 4)


def write(folder, hour, first, celsius, pressure, ground, winds, heights, spins, rate, kind, **more):
    """Write the files of one hour, from fields on the grid and in the units above, and return its highs and lows. winds,
    heights and spins, the vorticity, are by level. winds has '' too, near the ground, and heights 1000. Leaves what
    moves() and the stations need. more: what only those have, as station_forecast.sample() takes it."""
    import numpy as np
    station_forecast.sample(folder, hour, ground, celsius, more.pop('dew'), winds[''], pressure, rate, kind, **more)
    fields = {'temperature': [celsius], 'pressure': [calm(pressure, 1)], 'precipitation': falling(rate, kind)}
    for level, wind in winds.items():
        fields[f'wind{level}'] = wind
    for level in LEVELS:
        fields[f'height{level}'] = [calm(heights[level], 8)]  # 8 m are about 1 hPa
        fields[f'vorticity{level}'] = [spins[level]]
    fields['thickness'] = [layer(heights[1000], heights[500], ground)]
    for name, parts in fields.items():
        (folder / f'{name}-{hour}.bin').write_bytes(pack(parts, **FIELDS[name]))
    if first:
        (folder / 'ground.bin').write_bytes(pack([ground], **FIELDS['ground']))
        np.save(folder / 'sea.npy', open_sea(ground))
    np.save(folder / f'{hour}.npy', np.stack([motion.turning(spins[level], level) for level in LEVELS]))
    return centres(pressure, ground)


def moves(folder, hours):
    """Write how the weather moves from one hour to another, from what write() has left there for both."""
    import numpy as np
    before, after, sea = (np.load(folder / f'{name}.npy') for name in (*hours, 'sea'))
    flows = {level: motion.for_page(motion.follow(before[i], after[i], hours[1] - hours[0], motion.FASTEST[level])) for i, level in enumerate(LEVELS)}
    flows[''] = [part * sea for part in flows[850]]
    for level, flow in flows.items():
        (folder / f'motion{level}-{hours[1]}.bin').write_bytes(pack(flow, **FIELDS[f'motion{level}']))


def tidy(folder):
    """Clear away what write() left for moves() and the stations."""
    for file in folder.glob('*.npy'):
        file.unlink()


def load(source, run, hour, wanted):
    """The wanted messages of one hour, as numbers."""
    url, valid = source + FILE.format(run, hour), run + dt.timedelta(hours=hour)
    try:
        return {name: read(message, valid) for name, message in messages(url, wanted).items()}
    except urllib.error.HTTPError as error:  # which cannot travel from one process to another
        raise ValueError(f'{url}: {error}') from None


def near(values):
    """What there is near the ground, in the units that write() and station_forecast.sample() take."""
    import numpy as np
    celsius, ceiling = values['TMP:2 m above ground'] - 273.15, values['HGT:cloud ceiling']
    return {
        'ground': values['HGT:surface'], 'celsius': celsius, 'pressure': values['PRMSL:mean sea level'] / 100,
        'rate': values['PRATE:surface'] * 3600, 'kind': kinds({name: values[f'{name}:surface'] for name in KINDS}, celsius),
        'dew': values['DPT:2 m above ground'] - 273.15, 'gust': values['GUST:surface'], 'clouds': [values[name] / 100 for name in ('LCDC:low cloud layer', 'MCDC:middle cloud layer')],
        'ceiling': np.where(ceiling < 10000, ceiling, np.nan),  # 20 km stands for none, and high clouds are not reported
    }


def make(source, run, hour, folder):
    """Read one hour, write its files, and return its highs and lows."""
    values = load(source, run, hour, MESSAGES)
    return write(
        folder, hour, hour == HOURS[0], **near(values),
        winds={level: [values[f'{part}:{where}'] for part in WIND] for level, where in {'': '10 m above ground', **{level: f'{level} mb' for level in (*LEVELS, JET)}}.items()},
        heights={level: values[f'HGT:{level} mb'] for level in (1000, *LEVELS)}, spins={level: spin(values[f'ABSV:{level} mb']) for level in LEVELS},
    )


def make_stations(source, run, folder, until, hour):
    """The same for an hour that has no maps, but only the stations. until: when to begin no more, on the clock of time.monotonic()."""
    if time.monotonic() > until:
        return
    try:
        values = load(source, run, hour, NEAR)
    except (OSError, ValueError, http.client.HTTPException) as error:  # it will be made from the hours before and after
        print(f'weather: stations: {error!r}', file=sys.stderr)
        return
    station_forecast.sample(folder, hour, wind=[values[f'{part}:10 m above ground'] for part in WIND], **near(values))


def shapes():
    """What the page has to know to read each field. still: there is one file for all hours."""
    size = lambda points, field: len(range(0, points, field['every']))
    return {
        name: {'width': size(WIDTH, f), 'height': size(HEIGHT, f), 'step': f['step'], 'zero': f['zero'], 'parts': PARTS[name]} | ({'still': True} if name == 'ground' else {})
        for name, f in FIELDS.items()
    } | station_forecast.SHAPES


def files(hours=HOURS):
    """The names of all files of a run."""
    return {'ground.bin'} | {f'{name}-{hour}.bin' for name in FIELDS if name != 'ground' for hour in (hours[1:] if name.startswith('motion') else hours)} | station_forecast.files(hours)


def build(source, run, folder):
    """Make every file of a run in a folder, and return its index."""
    until = time.monotonic() + PATIENCE
    station_forecast.prepare(folder)
    with concurrent.futures.ProcessPoolExecutor() as pool:
        jobs = [pool.submit(make, source, run, hour, folder) for hour in HOURS]
        try:
            found = [job.result() for job in jobs]
            more = [hour for hour in station_forecast.span(HOURS) if hour < HOURLY and hour not in HOURS]
            for work, items in (functools.partial(moves, folder), itertools.pairwise(HOURS)), (functools.partial(make_stations, source, run, folder, until), more):
                list(pool.map(work, items))
        except Exception:
            pool.shutdown(cancel_futures=True)
            raise
    stations = station_forecast.finish(folder, HOURS)
    tidy(folder)
    return {'updated': f'{run:%Y-%m-%dT%H:%M:%SZ}', 'folder': folder.name, 'hours': list(HOURS), 'fields': shapes(), 'centres': found, 'stations': stations}


def held(path, fits=lambda last, run: last['hours'] == list(HOURS) and last['fields'] == shapes() and files()):
    """The index in the folder and when its run started, or two Nones when it is missing or of another make.
    fits() returns the names of the files that should be there, or something false."""
    try:
        last = json.loads((path / 'index.json').read_text(encoding='utf-8'))
        have = dt.datetime.fromisoformat(last['updated'].replace('Z', '+00:00'))
        names = fits(last, have)
        if names and names <= {f.name for f in (path / last['folder']).iterdir()}:
            return last, have
    except (OSError, ValueError, KeyError):
        pass
    return None, None


def renew(path, run, last, build, mark=''):
    """Make a run and let it take over. build() fills the folder it is given and returns the index. The run before,
    which last is the index of, stays too, but for its soundings: see soundings.py. mark: what to add to the name of the folder, for a run that can be made again, because
    browsers keep files for a while. Returns the size in bytes."""
    making = path / 'making'
    try:
        shutil.rmtree(making, ignore_errors=True)
        folder = making / f'{run:%Y%m%d%H}{mark}'
        folder.mkdir(parents=True)
        index = build(folder)
    except Exception:
        shutil.rmtree(making, ignore_errors=True)
        raise
    shutil.rmtree(path / folder.name, ignore_errors=True)
    folder.rename(path / folder.name)
    making.rmdir()
    (path / 'index.json').write_text(json.dumps(index, separators=(',', ':')), encoding='utf-8')
    for old in path.iterdir():
        if old.is_dir() and old.name not in (folder.name, last and last['folder']):
            shutil.rmtree(old)
        elif old.is_dir() and old.name != folder.name:
            for file in old.glob('air-*.bin'):
                file.unlink()
    return sum(f.stat().st_size for f in (path / folder.name).iterdir())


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
        began = time.monotonic()
        try:
            size = renew(path, run, last, lambda folder: build(source, run, folder))
        except Exception as error:
            print(f'weather: {source}: {error!r}', file=sys.stderr)
            continue
        print(f'weather: run of {run:%d %b %H:%M} UTC, {len(HOURS)} times, {size / 1e6:.0f} MB, in {time.monotonic() - began:.0f} s')
        return
    if have and now - have < dt.timedelta(hours=12):  # the next try is soon enough
        print(f'::warning::Kept the weather forecast of {have:%d %b %H:%M} UTC, because a newer one did not arrive whole.')
        return
    sys.exit('weather: could not get a new forecast')


if __name__ == '__main__':
    main(sys.argv[1])
