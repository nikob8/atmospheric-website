#!/usr/bin/env python3
"""Make the files in tools/normals about fires and the air, which say what is normal and what is extreme for every place and time
of year.

    pip install -r tools/requirements.txt
    pip install numcodecs==0.18.0 polars==2.2.0
    python3 tools/build_air_normals.py /tmp/normals

Do this once a year, as with build_normals.py, which has to run first. The folder is for what it downloads, and needs 2.5 GB. All
together it takes about two hours, because the server of NASA is slow. Every step continues where it was stopped, and can be done
alone: python3 tools/build_air_normals.py /tmp/normals fires, then air, records and often.

fires       what the satellite Suomi NPP has seen since 2012, from the yearly files of NASA FIRMS. They have all that is hot, also
            volcanoes and gas flares, so that those are normal where they are.
air         the PM2.5 of GEOS-CF, the model of the page, from its own record of what the air was like. The version that the page
            has goes back to 2023. The years before are from the one before that, which is compared with it on every fourth day that
            both have. In that older one, Africa is about a third too high until 20 April 2020, when it drops within a few days, in every
            season and nowhere else. So what is before that is brought down to what is after it.
records     what is normal, and the most of each cell and time of year
often       how many events there are in a year
"""
import datetime as dt
import functools
import io
import pathlib
import sys
import time
import urllib.request
import zipfile

import cv2
import h5py
import numpy as np

import normals
import unusual
from build_normals import best, everyone, often, sizes
from normals import LAT, MEASURES, WINDOWS, cell, coarse
from update_geos import SOURCE, Remote

FIRMS = 'https://firms.modaps.eosdis.nasa.gov/data/country/zips/viirs-snpp_{}_all_countries.zip'
HOURS = 0, 6, 12, 18
# The two versions of the record: from which day, the name of PM2.5, and the files, one for each hour. The first ends in January 2026.
RECORDS = {
    'first': [(dt.date(2018, 1, 1), 'PM25_RH35_GCC', 'geos-cf/v1/das/Y{0:%Y}/M{0:%m}/D{0:%d}/GEOS-CF.v01.rpl.aqc_tavg_1hr_g1440x721_v1.{0:%Y%m%d}_{1:02d}30z.nc4')],
    'second': [
        (dt.date(2023, 1, 1), 'PM25_RH35', 'geos-cf/v2_hindcast/ana/Y{0:%Y}/M{0:%m}/D{0:%d}/CF2_hindcast.aqc_tavg_1hr_glo_L1440x721_slv.{0:%Y%m%d}_{1:02d}30z.R0.nc4'),
        (dt.date(2025, 8, 4), 'PM25_RH35', 'geos-cf/v2/ana/Y{0:%Y}/M{0:%m}/D{0:%d}/GEOS.cf.ana.aqc_tavg_1hr_glo_L1440x721_slv.{0:%Y%m%d}_{1:02d}30z.R0.nc4'),
    ],
}
SECOND, OVER = RECORDS['second'][0][0], dt.date(2026, 1, 1)
DROP, LOW = dt.date(2020, 4, 20), dt.date(2020, 5, 15)  # when Africa begins to drop in the first version, and when that is surely over
FINE = 4  # steps in one µg/m³, in the file of single days, which then goes up to 8,000
# The first and the last day of each record. Those of FIRMS come out in the course of the next year.
SPANS = {'fires': (dt.date(2012, 1, 1), dt.date(2025, 12, 31)), 'particles': (dt.date(2018, 1, 1), dt.date(2026, 11, 30))}


def table(folder, name, mode='r'):
    """A map for each day of the record."""
    path = folder / f'{name}.npy'
    if not path.exists():
        start, end = SPANS.get(name, SPANS['particles'])
        new = np.lib.format.open_memmap(path, 'w+', dtype=np.int16, shape=((end - start).days + 1, 181, 360))
        new[:] = -1
        del new
    return np.load(path, mmap_mode=mode)


def fires_of(folder, year):
    """How many detections there were in each cell on each day of a year, without those of low confidence, as on the page."""
    import polars as pl
    days, start = table(folder, 'fires', 'r+'), SPANS['fires'][0]
    first, count = (dt.date(year, 1, 1) - start).days, (dt.date(year + 1, 1, 1) - dt.date(year, 1, 1)).days
    if days[first, 0, 0] >= 0:
        return
    path = folder / f'fires-{year}.zip'
    urllib.request.urlretrieve(FIRMS.format(year), path)
    found = np.zeros((count, 181, 360), np.int32)
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():  # one for each country
            if name.endswith('.csv'):
                rows = pl.read_csv(io.BytesIO(archive.read(name)), columns=['latitude', 'longitude', 'acq_date', 'confidence'], schema_overrides={'confidence': pl.String})
                rows = rows.filter(~pl.col('confidence').str.to_lowercase().is_in(['l', 'low']))
                day = (rows['acq_date'].str.to_date().to_numpy() - np.datetime64(f'{year}-01-01')).astype(int)
                np.add.at(found, (day, *cell(rows['longitude'].to_numpy(), rows['latitude'].to_numpy())), 1)
    days[first:first + count] = np.minimum(found, 32000)
    path.unlink()


def fires(folder):
    table(folder, 'fires')
    everyone(functools.partial(fires_of, folder), range(SPANS['fires'][0].year, SPANS['fires'][1].year + 1))


def day_of_air(folder, job):
    """The PM2.5 of one day, as the mean of the four hours, from one of the two versions of the record."""
    version, day = job
    days, number = table(folder, version, 'r+'), (day - SPANS['particles'][0]).days
    if days[number, 0, 0] >= 0:
        return
    name, path = next((name, path) for first, name, path in reversed(RECORDS[version]) if day >= first)
    got = []
    for hour in HOURS:
        for attempt in range(4):
            try:
                with h5py.File(Remote(SOURCE + path.format(day, hour))) as file:
                    values = file[name][()].reshape(721, 1440)[::-1]  # from south to north, and from 180° W
                if values.max() < 1e9:  # and not empty
                    got.append(np.roll(values, 720, 1).astype(float))
                break
            except Exception as error:
                if 'no such file' in str(error):  # some hours are missing on the server
                    break
                if attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
    if len(got) >= 3:
        days[number] = np.minimum(np.rint(coarse(np.mean(got, 0)) * FINE), 32000)


def africa():
    """The cells with that drop, which ends at the Red Sea."""
    lat, lon = LAT[:, None], (np.arange(360) + 180) % 360 - 180
    return (lat >= -36) & (lat <= 38) & (lon >= -19) & (lon <= 52) & ~((lat > 36) & (lon > 12)) & ~((lat > 12.5) & (lon > 43)) & ~((lat > 30) & (lon > 35))


def nearby(days):
    """For each month, which of the days are at most 45 days from its middle, in any year."""
    when = np.array([day.timetuple().tm_yday for day in days])
    return [np.abs((when - (number + .5) * 30.44 + 182.6) % 365.25 - 182.6) <= 45 for number in range(12)]


def air(folder):
    """The whole record of PM2.5. What is only in the first version is made to look like the second: in each cell and time of year
    with the same mean, and with changes from day to day that are as large, both in the logarithm."""
    start, end = SPANS['particles']
    every = [start + dt.timedelta(days=number) for number in range((end - start).days + 1)]
    old, new, whole = table(folder, 'first', 'r+'), table(folder, 'second', 'r+'), table(folder, 'particles', 'r+')
    get = lambda version, days: everyone(functools.partial(day_of_air, folder), [(version, day) for day in days], 8)  # not more, to go easy on the server
    get('second', [day for day in every if day >= SECOND])
    missing = {day for day in every if new[(day - start).days, 0, 0] < 0}
    get('first', [day for day in every if day in missing or SECOND <= day < OVER and (day - SECOND).days % 4 == 1])

    log = lambda days, some: np.log1p(days[some] / np.float32(FINE))
    before, after = ([number for number, day in enumerate(every) if fits(day) and old[number, 0, 0] >= 0] for fits in (lambda day: day < DROP, lambda day: LOW <= day < SECOND))
    high, low = (np.stack([log(old, np.array(some)[near]).mean(0) for near in nearby([every[number] for number in some])]) for some in (before, after))
    drop = np.where(africa(), np.minimum(low - high, 0), 0)  # for each month

    here = [number for number in range(len(every)) if old[number, 0, 0] >= 0 and new[number, 0, 0] >= 0]
    month = np.array([every[number].month - 1 for number in here])
    both = [log(days, here) for days in (old, new)]
    means = [np.stack([some[near].mean(0) for near in nearby([every[number] for number in here])]) for some in both]
    swings = [np.sqrt(np.mean((some - mean[month]) ** 2, 0)) for some, mean in zip(both, means)]
    swing = np.clip(swings[1] / swings[0], .4, 1.5)
    for number, day in enumerate(every):
        if day not in missing:
            whole[number] = new[number]
        elif old[number, 0, 0] >= 0:
            value = log(old, number) + (drop[day.month - 1] if day < DROP else 0)
            value = means[1][day.month - 1] + (value - means[0][day.month - 1]) * swing
            whole[number] = np.clip(np.rint(np.expm1(value) * FINE), 0, 32000)
        else:
            print(f'nothing for {day}, so it is taken to be as the day before')
            whole[number] = whole[number - 1]


def around(values):
    """The most in each cell and the eight around it."""
    wide = np.concatenate([values[:, -1:], values, values[:, :1]], 1)
    return cv2.dilate(wide, np.ones((3, 3), np.uint8))[:, 1:-1]


def records(folder):
    second = {}
    for name, (start, _) in SPANS.items():
        days, arrays, step = table(folder, name), {}, MEASURES[name]['step'] * (FINE if name == 'particles' else 1)
        if (days[:, 0, 0] < 0).any():
            raise ValueError(f'{name}: days are missing')
        wide = np.stack([around(day) for day in days]) if name == 'fires' else days  # a fire next to one of before is nothing new
        for window in range(WINDOWS):
            _, most, year, other, season = best(wide, start, 1, window)
            mean = best(days, start, 1, window)[0]
            arrays |= {f'{window:02d}-mean': np.rint(mean / step), f'{window:02d}-most': np.rint(most / step), f'{window:02d}-year': np.maximum(year - start.year, 0)}
            second |= {f'{name}-{window}': np.rint(other / step), f'{name}-{window}-left': season}
        normals.store(normals.FOLDER / f'{name}.npz', arrays)
    normals.store(folder / 'second-air.npz', second)


def sizes_of(folder, job):
    kind, year = job
    name = unusual.KINDS[kind]['measure']
    days, (start, end) = table(folder, name), SPANS[name]
    return sizes(kind, year, end, normals.load(folder / 'second-air.npz'), lambda day: days[(day - start).days] / np.float32(FINE if name == 'particles' else 1))


def rates(folder):
    for kind, about in unusual.KINDS.items():
        if about['measure'] in SPANS:
            start, end = SPANS[about['measure']]
            often(functools.partial(sizes_of, folder), [kind], range(start.year, end.year + 1))


STEPS = {'fires': fires, 'air': air, 'records': records, 'often': rates}


if __name__ == '__main__':
    if len(sys.argv) < 2 or not set(sys.argv[2:]) <= set(STEPS):
        sys.exit(__doc__)
    work = pathlib.Path(sys.argv[1])
    work.mkdir(parents=True, exist_ok=True)
    for step in sys.argv[2:] or STEPS:
        print(step)
        STEPS[step](work)
