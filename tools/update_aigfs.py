#!/usr/bin/env python3
"""Fetch the newest forecast of AIGFS, the version of GFS that NOAA makes with artificial intelligence, for the globe, and
shrink it for the page.

    pip install -r tools/requirements.txt
    python3 tools/update_aigfs.py site/data/aigfs

Needs no keys. AIGFS starts anew at 00, 06, 12 and 18 UTC and arrives just under four hours later. Does nothing when the
folder already has the newest complete run. A new one is about 1 GB to download from NOAA's server, in some 200
requests, and 0.2 GB of GFS from its public copy, and 46 MB once shrunk.

The folder is like the one that update_weather.py makes, with every sixth hour, which is all that AIGFS has. Its
precipitation is not that of a moment but the mean of the six hours before: `over` in index.json says so. AIGFS does not
say what falls. precipitation_type.py works that out, with a little help from the run of GFS that started at the same time.
The height of the ground is from GFS too.
"""
import concurrent.futures
import datetime as dt
import os
import pathlib
import sys
import threading
import time
import urllib.error

import update_weather as weather
from precipitation_type import kind
from update_geos import spin
from update_weather import JET, KINDS, LEVELS, UTC, WIND, get, held, read, renew

# The only place with the version that forecasters use: what is called aigfs on Amazon's servers is one still in development.
SOURCE = 'https://nomads.ncep.noaa.gov/pub/data/nccf/com/aigfs/prod/'
FILE = 'aigfs.{0:%Y%m%d}/{0:%H}/model/atmos/grib2/aigfs.t{0:%H}z.{2}.f{1:03d}.grib2'
EVERY = 6
HOURS = range(EVERY, 133, EVERY)  # to 5 days after the next run is due, as for GFS
SIGN = HOURS[-1] + 36  # the hour to look for. Files arrive nearly in order, so by then all of the others are there
PAUSE = .75  # seconds from one request to the next. The server blocks whoever asks more than 120 times a minute
UNTIL = 300 if os.environ.get('GITHUB_ACTIONS') else 7200  # seconds after the start to ask for the last thing. On GitHub the job has a limit
GAP = 4 << 20  # bytes that nobody needs to download between two messages, rather than ask twice
LATE = dt.timedelta(hours=18)  # a forecast this old means that something is wrong

LOW = 1000, 925, 850, 700, 600, 500  # the levels that say what falls
BETWEEN = 1000, 975, 950, 925, 900, 850, 800, 750, 700  # and those of GFS that help
PROFILE = [f'{part}:{level} mb' for part in ('TMP', 'SPFH', 'HGT') for level in LOW]
HEAT, PRESSURE, GROUND = 'TMP:2 m above ground', 'PRMSL:mean sea level', 'HGT:surface'
NEAR = [HEAT, PRESSURE, *(f'{part}:10 m above ground' for part in WIND)]
ALOFT = [f'{part}:{level} mb' for part in WIND for level in (*LEVELS, JET)] + [f'HGT:{level} mb' for level in LEVELS if level not in LOW]

turn, asked, began = threading.Lock(), [0.], time.monotonic()


def politely(url, *part):
    """get(), but never too soon after the last time, nor so late that the job is likely to be stopped halfway."""
    with turn:
        time.sleep(max(0, asked[0] + PAUSE - time.monotonic()))
        if time.monotonic() - began > UNTIL:
            raise TimeoutError(f'{SOURCE} is too slow today')
        asked[0] = time.monotonic()
    return get(url, *part)


def fetch(url, wanted, hour, get=get, gap=0):
    """The wanted messages of one GRIB file, by name, found with the index beside it. Those that are close together come in
    one request."""
    wanted = set(wanted)
    rows = [line.split(':') for line in get(url + '.idx').decode().splitlines()]
    starts, times, places = [int(row[1]) for row in rows], ('anl', f'{hour} hour fcst', f'{hour - EVERY}-{hour} hour acc fcst'), []
    for i, row in enumerate(rows[:-1]):  # how long the last one is is not known, and it is never needed
        name = ':'.join(row[3:5])
        if name in wanted and row[5] in times and name not in [place[0] for place in places]:
            places.append((name, starts[i], starts[i + 1]))
    if len(places) < len(wanted):
        raise ValueError(f'{url}: no {wanted - {place[0] for place in places}}')
    groups = []
    for place in places:
        if groups and place[1] - groups[-1][-1][2] <= gap:
            groups[-1].append(place)
        else:
            groups.append([place])
    found = {}
    for group in groups:
        first, data = group[0][1], get(url, group[0][1], group[-1][2] - 1)
        found |= {name: data[start - first:end - first] for name, start, end in group}
    return found


def download(run, hour, helper):
    """The messages for one hour, from AIGFS and from GFS, which has a public copy at helper. For hour 0 only what
    precipitation needs."""
    names = {'pres': PROFILE + (ALOFT if hour else []), 'sfc': [*NEAR, 'APCP:surface'] if hour else [HEAT]}
    found = {}
    for file, wanted in names.items():
        found |= fetch(SOURCE + FILE.format(run, hour, file), wanted, hour, politely, GAP)
    other = fetch(helper + weather.FILE.format(run, hour), [f'TMP:{level} mb' for level in BETWEEN] + [GROUND], hour)
    return found, other


def newest(now):
    """The latest run that is all there."""
    latest = now.replace(hour=now.hour // 6 * 6, minute=0, second=0, microsecond=0)
    for back in range(5):
        run = latest - dt.timedelta(hours=6 * back)
        try:
            politely(SOURCE + FILE.format(run, SIGN, 'sfc') + '.idx')
            return run
        except urllib.error.HTTPError as error:
            if error.code not in (403, 404):
                raise
    raise ValueError('no run from the last day')


def companion(run):
    """The public copy that has all of the run of GFS that started at the same time."""
    for source in weather.SOURCES:
        try:
            with concurrent.futures.ThreadPoolExecutor(8) as pool:
                list(pool.map(lambda hour: get(source + weather.FILE.format(run, hour) + '.idx'), (0, *HOURS)))
            return source
        except Exception as error:  # whatever went wrong, there is another copy
            print(f'aigfs: {source}: {error!r}', file=sys.stderr)
    raise ValueError(f'the GFS run of {run:%d %b %H:%M} UTC is not there')


def moment(messages, others, valid):
    """The temperatures, humidities and heights of one moment, as precipitation_type.py wants them, and the ground."""
    take = lambda part, change=0: {level: read(messages[f'{part}:{level} mb'], valid) + change for level in LOW}
    model = {'celsius': take('TMP', -273.15), 'humidity': take('SPFH'), 'heights': take('HGT'), 'near_ground': read(messages[HEAT], valid) - 273.15}
    return (model, {level: read(others[f'TMP:{level} mb'], valid) - 273.15 for level in BETWEEN}), read(others[GROUND], valid)


def make(run, hour, folder, before, now):
    """Write the files of one hour from what download() found for it and for six hours before, and return its highs and lows."""
    import numpy as np
    valid = run + dt.timedelta(hours=hour)
    start, _ = moment(*before, valid - dt.timedelta(hours=EVERY))
    end, ground = moment(*now, valid)
    model, field = end[0], lambda name: read(now[0][name], valid)
    soft = lambda field: weather.blur(weather.blur(field, 1), 1)  # single points aloft can be 200 m, or 40 m/s, off
    near, winds = [field(f'{part}:10 m above ground') for part in WIND], {level: [field(f'{part}:{level} mb') for part in WIND] for level in (*LEVELS, JET)}
    heights = {level: model['heights'][level] if level in LOW else field(f'HGT:{level} mb') for level in (1000, *LEVELS)}
    rate = field('APCP:surface') / EVERY
    if not (rate.min() >= -.01 and rate.max() < 200):  # amount() would hide a mistake
        raise ValueError(f'precipitation out of range: {rate.min()} to {rate.max()}')
    return weather.write(
        folder, hour, hour == HOURS[0], model['near_ground'], field(PRESSURE) / 100, ground,
        winds={'': near} | {level: [soft(part) for part in wind] for level, wind in winds.items()},
        heights={level: soft(height) for level, height in heights.items()}, spins={level: soft(spin(*winds[level])) for level in LEVELS},
        rate=rate, kind=kind(start, end, ground, rate >= .1, KINDS),
    )


def shapes():
    """What the page has to know to read each field."""
    fields = weather.shapes()
    return fields | {'precipitation': fields['precipitation'] | {'over': EVERY}}


def build(run, helper, folder):
    """Make every file of a run in a folder, and return its index."""
    with concurrent.futures.ProcessPoolExecutor() as pool, concurrent.futures.ThreadPoolExecutor(6) as fetchers:
        parts = {hour: fetchers.submit(download, run, hour, helper) for hour in (0, *HOURS)}
        try:
            jobs = []
            for hour in HOURS:
                for job in jobs:  # when one went wrong, the rest need not be downloaded
                    if job.done():
                        job.result()
                jobs.append(pool.submit(make, run, hour, folder, parts[hour - EVERY].result(), parts[hour].result()))
                del parts[hour - EVERY]
            found = [job.result() for job in jobs]
        except Exception:
            fetchers.shutdown(cancel_futures=True)
            pool.shutdown(cancel_futures=True)
            raise
    return {'updated': f'{run:%Y-%m-%dT%H:%M:%SZ}', 'folder': folder.name, 'hours': list(HOURS), 'fields': shapes(), 'centres': found}


def main(path):
    path, now = pathlib.Path(path), dt.datetime.now(UTC)
    path.mkdir(parents=True, exist_ok=True)
    last, have = held(path, lambda last, run: last['hours'] == list(HOURS) and last['fields'] == shapes() and weather.files(HOURS))
    try:
        run = newest(now)
        if have and run <= have:
            print(f'aigfs: already has the newest run, {have:%d %b %H:%M} UTC')
            return
        helper = companion(run)
        size = renew(path, run, last, lambda folder: build(run, helper, folder))
        print(f'aigfs: run of {run:%d %b %H:%M} UTC, {len(HOURS)} times, {size / 1e6:.0f} MB, in {time.monotonic() - began:.0f} s')
    except Exception as error:
        print(f'aigfs: {error!r}', file=sys.stderr)
        if not have or now - have > LATE:
            sys.exit('aigfs: could not get a new forecast')
        print(f'::warning::Kept the AIGFS forecast of {have:%d %b %H:%M} UTC, because a newer one did not arrive whole.')


if __name__ == '__main__':
    main(sys.argv[1])
