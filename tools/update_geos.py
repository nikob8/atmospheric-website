#!/usr/bin/env python3
"""Fetch NASA's newest forecasts of dust, smoke, air pollution and weather for the globe, and shrink them for the page.

    pip install -r tools/requirements.txt
    python3 tools/update_geos.py site/data

Needs no keys. The two models are GEOS-FP, which starts anew at 00 and 12 UTC and arrives 9 to 15 hours later, and
GEOS-CF, which starts at 09 UTC and arrives 11 hours later. Each has its own folder, geos-fp and geos-cf, which stays
as it is until the whole of a new run is ready. Looking for one takes a second or two. A run is 2.1 or 2.6 GB to
download for GEOS-FP, 0.5 or 0.6 of them only for the soundings, and 230 MB for GEOS-CF, of files that are a hundred times as large: only the fields below are read.

<model>/index.json
                As the one that update_weather.py makes, but GEOS-CF has no centres, no stations and no soundings. A field may also have `log`. Its
                numbers are then on the scale of amount() there, and log is the amount that is 10 on it.
<model>/<run>/<field>-<hour>.bin
                One field, written by pack() in update_weather.py, with rows from the north pole to the south pole, and
                columns east from 0°.
                haze            the dust and then the smoke in all of the air above a place, as optical depth: 1 takes
                                63% out of the light that comes straight down. Smoke is what NASA calls brown carbon,
                                which is from fires, and not the soot of cities.
                pm25            particles under 2.5 micrometres in the lowest 130 metres, in micrograms a cubic metre
                temperature, wind and so on
                                the weather by GEOS-FP, in the same files as the weather by GFS
                ozone, no2, so2, co
                                gases there, as parts in a billion of the air: ozone, nitrogen dioxide, sulfur dioxide
                                and carbon monoxide
"""
import contextlib
import datetime as dt
import functools
import io
import itertools
import multiprocessing
import os
import pathlib
import sys
import time
import urllib.request

import precipitation_type
import soundings
import station_forecast
import update_weather as weather
from update_weather import KINDS, UTC, amount, held, pack, renew

SOURCE = 'https://portal.nccs.nasa.gov/datashare/gmao/'
HEIGHT = 721  # points from pole to pole, a quarter of a degree apart
AT_ONCE = 8  # files to read side by side
# By how many seconds after the start each model must be ready, in the order they get their turn. On GitHub the job has a
# limit. The small one goes first and mostly has nothing new, so the large one can have nearly all of the time.
UNTIL = {'geos-cf': 100, 'geos-fp': 400} if os.environ.get('GITHUB_ACTIONS') else {'geos-cf': 3600, 'geos-fp': 7200}
LATE = dt.timedelta(days=3)  # a forecast this old means more than a bad day at NASA
# file: with when the run started and when the numbers are for. Runs of GEOS-FP at 06 and 18 are too short to use, and the
# one at 00 is long enough to last until the next. hours: of a run, from the first that is not over when it arrives.
MODELS = {
    'geos-fp': {
        'file': 'geos-fp/forecast/Y{0:%Y}/M{0:%m}/D{0:%d}/H{0:%H}/GEOS.fp.fcst.{2}.{0:%Y%m%d_%H}%2B{1:%Y%m%d_%H%M}.V01.nc4',
        'collection': 'inst1_2d_hwl_Nx', 'weather': True, 'hours': {0: range(6, 145, 3), 12: range(6, 118, 3)}, 'width': 1152,
        'fields': {'haze': {'from': ['DUEXTTAU', 'BREXTTAU'], 'unit': '1', 'log': .05}},
    },
    'geos-cf': {
        'file': 'geos-cf/v2/fcst/Y{0:%Y}/M{0:%m}/D{0:%d}/GEOS.cf.fcst.{2}.{0:%Y%m%d_%H}z%2B{1:%Y%m%d_%H%M}z.R0.nc4',
        'collection': 'htf_inst_15mn_glo_L1440x721_slv', 'hours': {9: range(9, 121, 3)}, 'width': 1440,
        'fields': {
            'pm25': {'from': ['PM25_RH35'], 'unit': 'ug m-3', 'log': 2},
            'ozone': {'from': ['O3'], 'unit': 'mol mol-1', 'times': 1e9},
            'no2': {'from': ['NO2'], 'unit': 'mol mol-1', 'times': 1e9, 'log': .2},
            'so2': {'from': ['SO2'], 'unit': 'mol mol-1', 'times': 1e9, 'log': .2},
            'co': {'from': ['CO'], 'unit': 'mol mol-1', 'times': 1e9, 'log': 50},
        },
    },
}
# The weather of GEOS-FP, which is in other files: at the levels, near the ground, and what falls. The wind near the ground and
# the height of 1000 hPa are only there as the means of an hour. The mean of the hours before and after is used for those.
ALOFT, HEAT, RAIN, MEANS = 'inst3_3d_asm_Cp', 'inst3_2d_smp_Nx', 'inst3_2d_met_Nx', 'tavg1_2d_slv_Nx'
AIR = {'T': 'K', 'QV': 'kg kg-1', 'U': 'm s-1', 'V': 'm s-1'}  # what the soundings have of each level
MELTING = [level for level in soundings.LEVELS if level >= 500]  # where snow may melt on its way down. T and QV are enough for that
WEATHER = {ALOFT: (0,), HEAT: (0,), RAIN: (0,), MEANS: (-.5, .5)}  # with how many hours from the moment they are for
SPARE = 150  # seconds before the time is up, from when on an hour gets no soundings any more
MOST = 250  # on either scale: a million times what is 10 on amount()'s, or 250 parts of ozone in a billion. More is a mistake


@functools.cache
def server(process):
    """The way to the server, for one process. It keeps its connection open from one request to the next, because the
    server drops one new connection in twenty, some of them only after many seconds."""
    import urllib3
    proxy = urllib.request.getproxies().get('https')
    how = {'timeout': 12, 'retries': urllib3.Retry(4, backoff_factor=1, status_forcelist=(500, 502, 503, 504)), 'headers': {'User-Agent': 'globe-updater/1'}}
    return urllib3.ProxyManager(proxy, **how) if proxy else urllib3.PoolManager(**how)


def part(url, first, last):
    """The bytes from first to last of a file, and how long all of it is. Or two Nones when there is no such file."""
    way = server(os.getpid())
    answer = way.request('GET', url, headers={**way.headers, 'Range': f'bytes={first}-{last}'})
    if answer.status == 404:
        return None, None
    if answer.status != 206:
        raise ValueError(f'{url}: asked for a part, got status {answer.status}')
    return answer.data, int(answer.headers['Content-Range'].split('/')[1])


class Remote(io.RawIOBase):
    """A file on the server, for h5py, which first looks up in small steps where the fields are, and then reads each in
    one go. The small steps are served from blocks that are kept."""
    BLOCK = 1 << 19

    def __init__(self, url):
        self.url, self.place, self.blocks, self.ready = url, 0, {}, []
        self.blocks[0], self.size = part(url, 0, self.BLOCK - 1)
        if self.size is None:
            raise ValueError('no such file')

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.place

    def seek(self, offset, whence=io.SEEK_SET):
        self.place = offset + {io.SEEK_SET: 0, io.SEEK_CUR: self.place, io.SEEK_END: self.size}[whence]
        return self.place

    def block(self, number):
        if number not in self.blocks:
            start = number * self.BLOCK
            self.blocks[number], _ = part(self.url, start, min(self.size, start + self.BLOCK) - 1)
        return self.blocks[number]

    def ahead(self, places):
        """Get what is about to be read, from each first to last byte, and in one go where that is close together."""
        spans = []
        for first, last in sorted(places):
            if spans and first - spans[-1][1] < self.BLOCK * 2:
                spans[-1][1] = max(last, spans[-1][1])
            else:
                spans.append([first, last])
        self.ready += [(first, part(self.url, first, last)[0]) for first, last in spans]

    def readinto(self, room):
        first, last = self.place, min(self.size, self.place + len(room))
        if last <= first:
            return 0
        ready = next((data[first - start:last - start] for start, data in self.ready if start <= first and last <= start + len(data)), None)
        if ready is not None:
            found = ready
        elif last - first > self.BLOCK // 4:
            found, _ = part(self.url, first, last - 1)
        else:
            numbers = range(first // self.BLOCK, (last - 1) // self.BLOCK + 1)
            start = first - numbers[0] * self.BLOCK
            found = b''.join(self.block(number) for number in numbers)[start:start + last - first]
        room[:len(found)] = found
        self.place += len(found)
        return len(found)


def address(model, run, hour, collection=None):
    return SOURCE + model['file'].format(run, run + dt.timedelta(hours=hour), collection or model['collection'])


def newest(model, now):
    """The latest run that is all there. Its files arrive in order, so the last ones are what to look for."""
    hour = now.replace(minute=0, second=0, microsecond=0)
    collections = (model['collection'], *(WEATHER if model.get('weather') else ()))
    for run in (hour - dt.timedelta(hours=back) for back in range(LATE // dt.timedelta(hours=1))):
        if run.hour in model['hours'] and all(
            part(address(model, run, model['hours'][run.hour][-1] + WEATHER.get(collection, (0,))[-1], collection), 0, 0)[0] for collection in collections
        ):
            return run
    raise ValueError('no run from the last three days')


@contextlib.contextmanager
def opened(model, run, hour, width, height=HEIGHT, collection=None):
    """A file on the server, after checking that it is for that time, and has the grid it should."""
    import h5py
    import numpy as np
    url, valid = address(model, run, hour, collection), run + dt.timedelta(hours=hour)
    try:
        remote = Remote(url)
        with h5py.File(remote) as file:
            file.ahead = remote.ahead
            when, unit = file['time'][0], file['time'].attrs['units'].decode()
            if when != 0 or unit != f'minutes since {valid:%Y-%m-%d %H:%M:%S}':
                raise ValueError(f'for {when} {unit} instead of {valid:%Y-%m-%d %H:%M:%S}')
            for name, points in ('lat', np.linspace(-90, 90, height)), ('lon', np.arange(width) * 360 / width - 180):
                if not np.array_equal(file[name][:], points):
                    raise ValueError(f'not the expected {name}')
            yield file
    except Exception as error:  # with the address, and as one that can surely travel from one process to another
        raise ValueError(f'{url}: {error!r}') from None


def numbers(file, name, unit, level=None):
    """A field, or one of its levels, as rows from north to south, which start at 180° W. What is missing is not a number."""
    import numpy as np
    data = file[name]
    if data.attrs['units'].decode() != unit:
        raise ValueError(f"{name} is in {data.attrs['units'].decode()} instead of {unit}")
    values = data[()] if level is None else data[0, file['lev'][:].tolist().index(level)]
    values = values.reshape(data.shape[-2:])[::-1].astype(float)  # GEOS-CF has a level of its own, the lowest
    return np.where(values > 1e14, np.nan, values)


def levels(file, names=tuple(AIR), wanted=soundings.LEVELS):
    """Some fields of AIR, each at some levels. They lie side by side in the file, so they come in a few requests, and not one for each."""
    import numpy as np
    order, places = file['lev'][:].tolist(), []
    for name in names:
        for level in wanted:
            chunk = file[name].id.get_chunk_info_by_coord((0, order.index(level), 0, 0))
            places.append((chunk.byte_offset, chunk.byte_offset + chunk.size - 1))
    file.ahead(places)
    return [np.stack([numbers(file, name, AIR[name], level) for level in wanted]) for name in names]


def degrees(values):
    """Maps on the grid of the levels, with a point every .5 degrees from pole to pole and every .625 from 180° W, on that of the soundings."""
    import numpy as np
    x = (np.arange(soundings.WIDTH) / soundings.WIDTH + .5) % 1 * values.shape[-1]
    left, down = np.floor(x + 1e-9).astype(int), (values.shape[-2] - 1) // (soundings.HEIGHT - 1)
    return values[..., ::down, left] * (1 - x + left) + values[..., ::down, (left + 1) % values.shape[-1]] * (x - left)


def down(pressure, low, high, order):
    """A field at some levels without gaps, from the lowest up. The model has nothing at a level that is under the ground, nor up to 7.5 mb above it. Above the
    ground, that is read off on the line to the next level, and under it, it is the same as near the ground. pressure: at the ground, in mb. low: the field near the ground."""
    import numpy as np
    high = high.copy()
    high[-1] = np.where(np.isnan(high[-1]), low, high[-1])  # where the ground is above all of them, as in the Himalayas when that is 500 mb
    for i in range(len(order) - 2, -1, -1):
        part = np.clip(np.log(pressure / order[i]) / np.maximum(np.log(pressure / order[i + 1]), 1e-6), 0, 1)
        high[i] = np.where(np.isnan(high[i]), low + (high[i + 1] - low) * part, high[i])
    return high


def air(folder, hour, ground, pressure, near, aloft):
    """Leave the soundings of an hour for soundings.finish(). ground and pressure: in m and mb, on the grid of the levels. near and aloft: the fields of AIR near the
    ground and at the levels."""
    import numpy as np
    full = [np.stack([low, *down(pressure, low, high, soundings.LEVELS)]) for low, high in zip(near, aloft)]
    celsius, humidity, east, north = full[0] - 273.15, *full[1:]
    dew = station_forecast.dew_point(humidity, np.stack([pressure, *(np.minimum(pressure, level) for level in soundings.LEVELS)]))
    warmer = np.stack([np.zeros_like(pressure), *soundings.under(celsius[0], pressure)])
    soundings.keep(folder, hour, *(degrees(part) for part in (ground, pressure, celsius + warmer, dew + warmer, east, north)))


def make(name, run, folder, until, hour):
    """Write the files of one hour, and return its highs and lows, if the model has weather. until: when to begin with an hour that gets soundings."""
    import numpy as np
    model = MODELS[name]
    with opened(model, run, hour, model['width']) as file:
        for kind, field in model['fields'].items():
            parts = [np.roll(numbers(file, part, field['unit']), model['width'] // 2, 1) * field.get('times', 1) for part in field['from']]
            # Mind that amount() has a floor and a ceiling, which would hide a mistake.
            if not all(values.min() >= -1e-3 and values.max() < 1e9 for values in parts):
                raise ValueError(f'{kind} out of range: {[(values.min(), values.max()) for values in parts]}')
            (folder / f'{kind}-{hour}.bin').write_bytes(pack([amount(values, field['log']) for values in parts] if 'log' in field else parts, 1, 1, 0, 0, MOST))
    return sky(model, run, folder, until, hour) if model.get('weather') else None


def sky(model, run, folder, until, hour):
    """Write the weather of one hour on the grid of GFS, treated in the same way, so that the two can be compared. Returns
    its highs and lows."""
    import numpy as np
    look = lambda collection, off=0, grid=(model['width'],): opened(model, run, hour + off, *grid, collection=collection)
    winds, heights, spins, aloft = {}, {}, {}, None
    with look(ALOFT, grid=(576, 361)) as file:
        if hour in soundings.chosen(model['hours'][run.hour]) and time.monotonic() < until:
            with soundings.spare(f'GEOS-FP for hour {hour}'):
                aloft = levels(file)  # first, because the maps need some of the same
        melting = [part[:len(MELTING)] for part in aloft[:2]] if aloft else levels(file, ('T', 'QV'), MELTING)
        height = numbers(file, 'PHIS', 'm+2 s-2') / 9.80665
        pressure, ground = regrid(numbers(file, 'SLP', 'Pa') / 100), regrid(height)
        for level in (*weather.LEVELS, weather.JET):
            wind = [numbers(file, part, 'm s-1', level) for part in 'UV']
            winds[level] = [regrid(fill(part, weather.blur)) for part in wind]  # not around a pole, where east is another way for each point
            if level != weather.JET:
                heights[level], spins[level] = regrid(fill(numbers(file, 'H', 'm', level))), regrid(fill(spin(*wind)))
    hours = []
    for off in WEATHER[MEANS]:
        with look(MEANS, off) as file:
            hours.append([numbers(file, 'U10M', 'm s-1'), numbers(file, 'V10M', 'm s-1'), numbers(file, 'H1000', 'm')])
    *breeze, low = ((before + after) / 2 for before, after in zip(*hours))
    winds[''], heights[1000] = [regrid(part) for part in breeze], regrid(low)
    with look(HEAT) as file:
        kelvin, humidity, surface = numbers(file, 'T2M', 'K'), numbers(file, 'QV2M', 'kg kg-1'), numbers(file, 'PS', 'Pa') / 100
        celsius, dew = regrid(kelvin - 273.15), regrid(station_forecast.dew_point(humidity, surface))
    near, pressures = [part[::2, ::2] for part in (kelvin, humidity, *breeze)], surface[::2, ::2]  # every other point near the ground is one of the grid that the levels are on
    if aloft:
        with soundings.spare(f'GEOS-FP for hour {hour}'):
            air(folder, hour, height, pressures, near, aloft)
    with look(RAIN) as file:
        clouds = [regrid(numbers(file, name, '1')) for name in ('CLDLOW', 'CLDMID')]
        rate, snow = (regrid(numbers(file, name, 'kg m-2 s-1') * 3600) for name in ('PRECTOT', 'PRECSNO'))
    # The model has only rain and snow, and its snow includes what melted higher up and then fell into freezing air. So only its rain above 0 °C is taken as it is.
    kind = np.where(snow > rate / 2, KINDS['CSNOW'], KINDS['CRAIN'])
    ask = (rate >= .1) & ((snow > rate / 2) | (celsius < 0))
    warmth, damp = ([regrid(part)[ask] for part in down(pressures, low, high, MELTING)] for low, high in zip(near, melting))
    kind[ask] = precipitation_type.falls(MELTING, [part - 273.15 for part in warmth], damp, regrid(surface)[ask], celsius[ask], regrid(humidity)[ask], KINDS)
    return weather.write(folder, hour, hour == model['hours'][run.hour][0], celsius, pressure, ground, winds, heights, spins, rate, kind, dew=dew, clouds=clouds)


def regrid(values):
    """The same on the grid of GFS, which starts at 0° and has a point every quarter of a degree, by straight lines between
    the points around."""
    import numpy as np
    rows, columns = values.shape
    y, x = np.arange(weather.HEIGHT) * (rows - 1) / (weather.HEIGHT - 1), (np.arange(weather.WIDTH) / weather.WIDTH + .5) % 1 * columns
    top, left = np.minimum(y.astype(int), rows - 2), x.astype(int)
    y, x = (y - top)[:, None], x - left
    across = values[:, left] * (1 - x) + values[:, (left + 1) % columns] * x
    return across[top] * (1 - y) + across[top + 1] * y


def fill(values, mean=weather.broad):
    """Without gaps, which are where a level is under the ground: there, the mean of the closest points that have a value."""
    import numpy as np
    gaps = np.isnan(values)
    for reach in (1, 2, 4, 8, 16, 32, 64):
        if not gaps.any():
            break
        there = mean((~gaps).astype(float), reach)
        near = mean(np.where(gaps, 0, values), reach) / np.maximum(there, 1e-9)
        values = np.where(gaps & (there > 1e-6), near, values)
        gaps = np.isnan(values)
    return values


def spin(east, north):
    """How fast the wind turns, relative to the Earth, in 0.00001 a second: more than 0 is anticlockwise. On this grid, with a
    point every half degree, it is about as smooth as what spin() in update_weather.py makes for GFS."""
    import numpy as np
    rows, columns = east.shape
    lat = np.linspace(np.pi / 2, -np.pi / 2, rows)[1:-1, None]
    sideways = (np.roll(north, -1, 1) - np.roll(north, 1, 1))[1:-1] / (4 * np.pi / columns)
    around = east * np.cos(np.linspace(np.pi / 2, -np.pi / 2, rows))[:, None]
    down = (around[:-2] - around[2:]) / (2 * np.pi / (rows - 1))
    turning = (sideways - down) / (6371000 * np.cos(lat)) * 1e5
    return np.concatenate([np.full((1, columns), turning[0].mean()), turning, np.full((1, columns), turning[-1].mean())])


def shapes(model):
    """What the page has to know to read each field."""
    return {
        kind: {'width': model['width'], 'height': HEIGHT, 'step': 1, 'zero': 0, 'parts': len(field['from'])} | ({'log': field['log']} if 'log' in field else {})
        for kind, field in model['fields'].items()
    } | (weather.shapes() if model.get('weather') else {})


def files(model, hours):
    return {f'{kind}-{hour}.bin' for kind in model['fields'] for hour in hours} | (weather.files(hours) if model.get('weather') else set())


def build(name, run, end, folder):
    """Make every file of a run in a folder until some moment, and return its index."""
    model = MODELS[name]
    hours = model['hours'][run.hour]
    if model.get('weather'):
        station_forecast.prepare(folder)
    above = None
    with multiprocessing.Pool(AT_ONCE) as pool:  # which stops its helpers at once when one of them fails, or at the end
        made, centres = pool.imap(functools.partial(make, name, run, folder, end - SPARE), hours), []
        for _ in hours:
            try:
                centres.append(made.next(max(0, end - time.monotonic())))
            except multiprocessing.TimeoutError:
                raise ValueError(f'only {len(centres)} of {len(hours)} times before the time was up') from None
        if model.get('weather'):
            pool.map(functools.partial(weather.moves, folder), itertools.pairwise(hours))
            with soundings.spare('GEOS-FP'):
                above = soundings.finish(folder, pool.map)
    index = {'updated': f'{run:%Y-%m-%dT%H:%M:%SZ}', 'folder': folder.name, 'hours': list(hours), 'fields': shapes(model)}
    if model.get('weather'):
        index |= {'centres': centres, 'stations': station_forecast.finish(folder, hours), 'soundings': above}
        weather.tidy(folder)
    return index


def update(name, path, now, end):
    """Bring one model up to date. Returns whether what the folder has now will do, so that one missed run is no alarm."""
    model = MODELS[name]
    path.mkdir(parents=True, exist_ok=True)
    fits = lambda last, run: last['hours'] == list(model['hours'][run.hour]) and last['fields'] == shapes(model) and ('soundings' in last or not model.get('weather')) and files(model, last['hours'])
    last, have = held(path, fits)
    began = time.monotonic()
    try:
        run = newest(model, now)
        if have and run <= have:
            print(f'{name}: already has the newest run, {have:%d %b %H:%M} UTC')
        else:
            size = renew(path, run, last, functools.partial(build, name, run, end))
            print(f"{name}: run of {run:%d %b %H:%M} UTC, {len(model['hours'][run.hour])} times, {size / 1e6:.0f} MB, in {time.monotonic() - began:.0f} s")
            have = run
    except Exception as error:
        print(f'{name}: {error!r}', file=sys.stderr)
        if have:
            print(f'::warning::Kept the {name} forecast of {have:%d %b %H:%M} UTC, because a newer one did not arrive whole.')
    return have is not None and now - have < LATE


def main(folder):
    now, began = dt.datetime.now(UTC), time.monotonic()
    # one after the other, to go easy on the server
    old = [name for name, seconds in UNTIL.items() if not update(name, pathlib.Path(folder) / name, now, began + seconds)]
    if old:
        sys.exit(f"no recent forecast from {' and '.join(old)}")


if __name__ == '__main__':
    main(sys.argv[1])
