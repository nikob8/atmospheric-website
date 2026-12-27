#!/usr/bin/env python3
"""Fetch NASA's newest forecasts of dust, smoke and air pollution for the globe, and shrink them for the page.

    pip install -r tools/requirements.txt
    python3 tools/update_geos.py site/data

Needs no keys. The two models are GEOS-FP, which starts anew at 00 and 12 UTC and arrives 9 to 15 hours later, and
GEOS-CF, which starts at 09 UTC and arrives 11 hours later. Each has its own folder, geos-fp and geos-cf, which stays
as it is until the whole of a new run is ready. Looking for one takes a second or two. A run is about 330 MB to
download for GEOS-FP and 230 MB for GEOS-CF, of files that are a hundred times as large: only the fields below are read.

<model>/index.json
                As the one that update_weather.py makes, but without centres. A field may also have `log`. Its numbers
                are then on the scale of amount() there, and log is the amount that is 10 on it.
<model>/<run>/<field>-<hour>.bin
                One field, written by pack() in update_weather.py, with rows from the north pole to the south pole, and
                columns east from 0°.
                haze            the dust and then the smoke in all of the air above a place, as optical depth: 1 takes
                                63% out of the light that comes straight down. Smoke is what NASA calls brown carbon,
                                which is from fires, and not the soot of cities.
                pm25            particles under 2.5 micrometres in the lowest 130 metres, in micrograms a cubic metre
                ozone, no2, so2, co
                                gases there, as parts in a billion of the air: ozone, nitrogen dioxide, sulfur dioxide
                                and carbon monoxide
"""
import concurrent.futures
import datetime as dt
import io
import pathlib
import sys
import time
import urllib.error

from update_weather import UTC, amount, ask, held, pack, renew

SOURCE = 'https://portal.nccs.nasa.gov/datashare/gmao/'
HEIGHT = 721  # points from pole to pole, a quarter of a degree apart
AT_ONCE = 8  # files to read side by side
WAITS, PATIENCE = (1, 2, 4, 8, 15), 12  # seconds. The server drops one connection in twenty, and at once takes the next
# file: with when the run started and when the numbers are for. Runs of GEOS-FP at 06 and 18 are too short to use, and the
# one at 00 is long enough to last until the next. hours: of a run, from the first that is not over when it arrives.
# late: hours after which a forecast should have been replaced.
MODELS = {
    'geos-fp': {
        'file': 'geos-fp/forecast/Y{0:%Y}/M{0:%m}/D{0:%d}/H{0:%H}/GEOS.fp.fcst.inst1_2d_hwl_Nx.{0:%Y%m%d_%H}%2B{1:%Y%m%d_%H%M}.V01.nc4',
        'hours': {0: range(6, 145, 3), 12: range(6, 121, 3)}, 'width': 1152, 'late': 40,
        'fields': {'haze': {'from': ['DUEXTTAU', 'BREXTTAU'], 'unit': '1', 'log': .02}},
    },
    'geos-cf': {
        'file': 'geos-cf/v2/fcst/Y{0:%Y}/M{0:%m}/D{0:%d}/GEOS.cf.fcst.htf_inst_15mn_glo_L1440x721_slv.{0:%Y%m%d_%H}z%2B{1:%Y%m%d_%H%M}z.R0.nc4',
        'hours': {9: range(9, 121, 3)}, 'width': 1440, 'late': 60,
        'fields': {
            'pm25': {'from': ['PM25_RH35'], 'unit': 'ug m-3', 'log': 2},
            'ozone': {'from': ['O3'], 'unit': 'mol mol-1', 'times': 1e9},
            'no2': {'from': ['NO2'], 'unit': 'mol mol-1', 'times': 1e9, 'log': .2},
            'so2': {'from': ['SO2'], 'unit': 'mol mol-1', 'times': 1e9, 'log': .2},
            'co': {'from': ['CO'], 'unit': 'mol mol-1', 'times': 1e9, 'log': 50},
        },
    },
}
MOST = 250  # on either scale: a million times what is 10 on amount()'s, or 250 parts of ozone in a billion. More is a mistake


class Remote(io.RawIOBase):
    """A file on the server, for h5py, which first looks up in small steps where the fields are, and then reads each in
    one go. The small steps are served from blocks that are kept."""
    BLOCK = 1 << 19

    def __init__(self, url):
        self.url, self.place, self.blocks = url, 0, {}
        self.blocks[0], headers = self.ask(0, self.BLOCK - 1)
        self.size = int(headers['Content-Range'].split('/')[1])

    def ask(self, first, last):
        return ask(self.url, first, last, WAITS, PATIENCE)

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
            self.blocks[number], _ = self.ask(start, min(self.size, start + self.BLOCK) - 1)
        return self.blocks[number]

    def readinto(self, room):
        first, last = self.place, min(self.size, self.place + len(room))
        if last <= first:
            return 0
        if last - first > self.BLOCK // 4:
            found = self.ask(first, last - 1)[0]
        else:
            numbers = range(first // self.BLOCK, (last - 1) // self.BLOCK + 1)
            start = first - numbers[0] * self.BLOCK
            found = b''.join(self.block(number) for number in numbers)[start:start + last - first]
        room[:len(found)] = found
        self.place += len(found)
        return len(found)


def address(model, run, hour):
    return SOURCE + model['file'].format(run, run + dt.timedelta(hours=hour))


def newest(model, now):
    """The latest run that is all there. Its files arrive in order, so the last one is what to look for."""
    now = now.replace(minute=0, second=0, microsecond=0)
    for run in (now - dt.timedelta(hours=back) for back in range(72)):
        if run.hour in model['hours']:
            try:
                ask(address(model, run, model['hours'][run.hour][-1]), 0, 0, WAITS, PATIENCE)
                return run
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
    raise ValueError('no run from the last three days')


def check(file, width, valid):
    """That a file is for that time, and has the grid it should."""
    import numpy as np
    when, unit = file['time'][0], file['time'].attrs['units'].decode()
    if when != 0 or unit != f'minutes since {valid:%Y-%m-%d %H:%M:%S}':
        raise ValueError(f'for {when} {unit} instead of {valid:%Y-%m-%d %H:%M:%S}')
    for name, points in ('lat', np.linspace(-90, 90, HEIGHT)), ('lon', np.arange(width) * 360 / width - 180):
        if not np.array_equal(file[name][:], points):
            raise ValueError(f'not the expected {name}')


def numbers(file, name, width, field):
    """A field in the unit and on the scale of the page, from north to south and east from 0°."""
    import numpy as np
    data = file[name]
    if data.attrs['units'].decode() != field['unit']:
        raise ValueError(f"{name} is in {data.attrs['units'].decode()} instead of {field['unit']}")
    values = np.roll(data[()].reshape(HEIGHT, width)[::-1], width // 2, 1).astype(float) * field.get('times', 1)
    # Mind that amount() has a ceiling: what is missing is a huge number in these files, and must not pass for a real one.
    if not (values.min() >= -1e-3 and values.max() < 1e9):
        raise ValueError(f'{name} out of range: {values.min()} to {values.max()}')
    return amount(values, field['log']) if 'log' in field else values


def make(name, run, hour, folder):
    """Write the files of one hour."""
    import h5py
    model, valid = MODELS[name], run + dt.timedelta(hours=hour)
    url, width = address(model, run, hour), model['width']
    try:
        with h5py.File(Remote(url)) as file:
            check(file, width, valid)
            for kind, field in model['fields'].items():
                parts = [numbers(file, part, width, field) for part in field['from']]
                (folder / f'{kind}-{hour}.bin').write_bytes(pack(parts, 1, 1, 0, 0, MOST))
    except Exception as error:  # with the address, and as one that can travel from one process to another
        raise ValueError(f'{url}: {error!r}') from None


def shapes(model):
    """What the page has to know to read each field."""
    return {
        kind: {'width': model['width'], 'height': HEIGHT, 'step': 1, 'zero': 0, 'parts': len(field['from'])} | ({'log': field['log']} if 'log' in field else {})
        for kind, field in model['fields'].items()
    }


def files(model, hours):
    return {f'{kind}-{hour}.bin' for kind in model['fields'] for hour in hours}


def build(name, run, folder):
    """Make every file of a run in a folder, and return its index."""
    model = MODELS[name]
    hours = model['hours'][run.hour]
    with concurrent.futures.ProcessPoolExecutor(AT_ONCE) as pool:
        jobs = [pool.submit(make, name, run, hour, folder) for hour in hours]
        try:
            for job in concurrent.futures.as_completed(jobs):
                job.result()
        except Exception:
            pool.shutdown(cancel_futures=True)
            raise
    return {'updated': f'{run:%Y-%m-%dT%H:%M:%SZ}', 'folder': folder.name, 'hours': list(hours), 'fields': shapes(model)}


def update(name, path, now):
    """Bring one model up to date. Returns whether what the folder has now is recent enough."""
    model = MODELS[name]
    path.mkdir(parents=True, exist_ok=True)
    fits = lambda last, run: last['hours'] == list(model['hours'][run.hour]) and last['fields'] == shapes(model) and files(model, last['hours'])
    last, have = held(path, fits)
    began = time.monotonic()
    try:
        run = newest(model, now)
        if have and run <= have:
            print(f'{name}: already has the newest run, {have:%d %b %H:%M} UTC')
        else:
            size = renew(path, run, last, lambda folder: build(name, run, folder))
            print(f"{name}: run of {run:%d %b %H:%M} UTC, {len(model['hours'][run.hour])} times, {size / 1e6:.0f} MB, in {time.monotonic() - began:.0f} s")
            have = run
    except Exception as error:
        print(f'{name}: {error!r}', file=sys.stderr)
        if have:
            print(f'::warning::Kept the {name} forecast of {have:%d %b %H:%M} UTC, because a newer one did not arrive whole.')
    return have is not None and now - have < dt.timedelta(hours=model['late'])


def main(folder):
    now = dt.datetime.now(UTC)
    old = [name for name in MODELS if not update(name, pathlib.Path(folder) / name, now)]  # one after the other, to go easy on the server
    if old:
        sys.exit(f"no recent forecast from {' and '.join(old)}")


if __name__ == '__main__':
    main(sys.argv[1])
