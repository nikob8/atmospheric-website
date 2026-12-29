#!/usr/bin/env python3
"""Fetch the newest forecast of AIGFS, the version of GFS that NOAA makes with artificial intelligence, for the globe, and
shrink it for the page.

    pip install -r tools/requirements.txt
    python3 tools/update_aigfs.py site/data/aigfs

Needs no keys. AIGFS starts anew at 00, 06, 12 and 18 UTC and arrives just under four hours later. Does nothing when the
folder already has the newest complete run. A new one is about 1.9 GB to download from NOAA's server, in some 100
requests, and 0.5 GB of GFS from its public copy, and 125 MB once shrunk. 0.7 GB of that is only for the soundings. But without them
it takes twice as many requests, and it is those that take the time.

The folder is like the one that update_weather.py makes, with the same hours, but AIGFS has only every sixth. The maps in
between are made here, from those before and after: `own` in index.json lists the hours that are its own. motion.py says
how storms are moved along. What has a daily rhythm, such as temperature, needs more than that, and gets it from the run of
GFS that started at the same time: see rhythm().

Its precipitation is not that of a moment but the mean of six hours: `over` in index.json says so. On the map it is in
the middle of them. So here it is the other way round: the hours in between have its own numbers, and those for the others
are made from two of them. AIGFS does not say what falls. precipitation_type.py works that out, with a little help from GFS.
The height of the ground is from GFS too. For the stations there is no dew point either, so it is worked out from the humidity at the
levels closest to the ground. Clouds and gusts are left out.

The soundings are only for its own hours. See soundings.py, and air() for what it lacks near the ground.
"""
import concurrent.futures
import datetime as dt
import functools
import itertools
import os
import pathlib
import sys
import threading
import time
import urllib.error

import motion
import soundings
import station_forecast
import update_weather as weather
from precipitation_type import at_ground, kind, saturated
from update_geos import spin
from update_weather import HOURS, JET, KINDS, LEVELS, UTC, WIND, get, held, read, renew

# The only place with the version that forecasters use: what is called aigfs on Amazon's servers is one still in development.
SOURCE = 'https://nomads.ncep.noaa.gov/pub/data/nccf/com/aigfs/prod/'
FILE = 'aigfs.{0:%Y%m%d}/{0:%H}/model/atmos/grib2/aigfs.t{0:%H}z.{2}.f{1:03d}.grib2'
EVERY = 6
OWN = range(0, HOURS[-1] + EVERY + 1, EVERY)  # the hours to download: one more than there are maps for, to come from both sides
SIGN = OWN[-1] + 30  # the hour to look for. Files arrive nearly in order, so by then all of the others are there
PAUSE = .75  # seconds from one request to the next. The server blocks whoever asks more than 120 times a minute
UNTIL = 300 if os.environ.get('GITHUB_ACTIONS') else 7200  # seconds after the start to ask for the last thing. On GitHub the job has a limit
SPARE = 150  # and to ask for the soundings too. After that there is only time for what the maps need
HELPERS = 4  # each needs up to 2 GB, and more of them would only wait for the downloads
GAP = 4 << 20  # bytes that nobody needs to download between two messages, rather than ask twice
LATE = dt.timedelta(hours=18)  # a forecast this old means that something is wrong

LOW = 1000, 925, 850, 700, 600, 500  # the levels that say what falls
BETWEEN = 1000, 975, 950, 925, 900, 850, 800, 750, 700  # and those of GFS that help
PROFILE = [f'{part}:{level} mb' for part in ('TMP', 'SPFH', 'HGT') for level in LOW]
HEAT, PRESSURE, GROUND = 'TMP:2 m above ground', 'PRMSL:mean sea level', 'HGT:surface'
NEAR = [HEAT, PRESSURE, *(f'{part}:10 m above ground' for part in WIND)]
ALOFT = [f'{part}:{level} mb' for part in WIND for level in (*LEVELS, JET)] + [f'HGT:{level} mb' for level in LEVELS if level not in LOW]
RAIN = 'APCP:surface'
MASS = [f'HGT:{level} mb' for level in (1000, *LEVELS)]
RHYTHM = {HEAT: 12, PRESSURE: 36, **{name: 36 for name in MASS}}  # what has one, and over how many points of the grid it is about the same
AIR = 1000, 925, 850, 700, 600, 500, 400, 300, 250, 200, 150, 100  # all levels that it has up to there, for the soundings
FEET = AIR[:7]  # those that the ground can be between. The highest point of their grid is at about 480 mb
MORE = [f'{part}:{level} mb' for part in ('TMP', 'SPFH', *WIND) for level in AIR] + [f'HGT:{level} mb' for level in FEET]
DAMP = [GROUND, 'SPFH:2 m above ground', *(f'{part}:{level} mb' for part in ('HGT', 'SPFH') for level in FEET)]  # of GFS, on the grid of the soundings
MAPS = {*PROFILE, *ALOFT, *NEAR, RAIN}  # and what the maps need
STEER = [f'{part}:850 mb' for part in WIND]  # for the motion of rain
WETNESS = 0, 6  # of amount() / 10, black and white in the pictures of rain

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
    starts, times, places = [*(int(row[1]) for row in rows), None], ('anl', f'{hour} hour fcst', f'{hour - EVERY}-{hour} hour acc fcst'), []
    for i, row in enumerate(rows):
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
        first, end = group[0][1], group[-1][2]
        data = get(url, first, '' if end is None else end - 1)  # how long the last one of a file is is not known
        found |= {name: data[start - first:end and end - first] for name, start, end in group}
    return found


def download(run, hour, helper):
    """The messages for one hour, from AIGFS and from GFS, which has a public copy at helper. Of an hour in between only GFS has any.
    The last ones are those of GFS that only the soundings need, or None when there will be none."""
    found, other, damp = {}, [*RHYTHM], None
    if hour in OWN:
        if hour <= HOURS[-1] and time.monotonic() - began < SPARE:
            with soundings.spare(f'AIGFS for hour {hour}'):
                damp = weather.messages(helper + soundings.FILE.format(run, hour), DAMP)
        for file, wanted in {'pres': PROFILE + ALOFT + (MORE if damp else []), 'sfc': [*NEAR, RAIN] if hour else NEAR}.items():
            found |= fetch(SOURCE + FILE.format(run, hour, file), wanted, hour, politely, GAP)
        other += [f'TMP:{level} mb' for level in BETWEEN] + [GROUND]
    return found, fetch(helper + weather.FILE.format(run, hour), other, hour), damp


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
                list(pool.map(lambda hour: get(source + weather.FILE.format(run, hour) + '.idx'), range(0, OWN[-1] + 1, 3)))
            return source
        except Exception as error:  # whatever went wrong, there is another copy
            print(f'aigfs: {source}: {error!r}', file=sys.stderr)
    raise ValueError(f'the GFS run of {run:%d %b %H:%M} UTC is not there')


def once(method):
    """A method that keeps what it returns for as long as its object lives."""
    def kept(self, *names):
        key = method, *names
        if key not in self.kept:
            self.kept[key] = method(self, *names)
        return self.kept[key]
    return kept


class Hour:
    """What download() found for one hour, as numbers."""

    def __init__(self, run, hour, found, other):
        self.valid, self.found, self.other, self.kept = run + dt.timedelta(hours=hour), found, other, {}

    @once
    def __call__(self, name):
        return read(self.found[name], self.valid)

    def gfs(self, name):
        return read(self.other[name], self.valid)

    @once
    def soft(self, name):
        """Without the finest grain: single points aloft can be 200 m, or 40 m/s, off."""
        return weather.blur(weather.blur(self(name), 1), 1)

    @once
    def spin(self, level):
        return weather.blur(weather.blur(spin(*(self(f'{part}:{level} mb') for part in WIND)), 1), 1)

    def picture(self, level):
        return motion.turning(self.spin(level), level)

    @property
    def rate(self):
        """The precipitation of the six hours before, in mm an hour."""
        rate = self(RAIN) / EVERY
        if not (rate.min() >= -.01 and rate.max() < 200):  # amount() would hide a mistake
            raise ValueError(f'precipitation out of range: {rate.min()} to {rate.max()}')
        return rate

    @once
    def damp(self):
        """The specific humidity near the ground, and the pressure there."""
        import numpy as np
        pressure, humidity = at_ground(LOW, *(np.stack([self(f'{part}:{level} mb') for level in LOW]) for part in ('HGT', 'SPFH')), self.gfs(GROUND))
        return humidity, pressure

    @property
    def air(self):
        """The temperatures, humidities and heights, as precipitation_type.py wants them."""
        take = lambda part, change=0: {level: self(f'{part}:{level} mb') + change for level in LOW}
        return ({'celsius': take('TMP', -273.15), 'humidity': take('SPFH'), 'heights': take('HGT'), 'near_ground': self(HEAT) - 273.15},
                {level: self.gfs(f'TMP:{level} mb') - 273.15 for level in BETWEEN})


def own(hours, hour):
    """The fields for an hour that AIGFS has, but for the precipitation, which is the mean of the three hours before and the
    three after: the amounts for the six hours before and after, each moved along by half."""
    last, now, next = (hours[hour + off] for off in (-EVERY, 0, EVERY))
    steering = [motion.follow(a.picture(850), b.picture(850), EVERY, motion.FASTEST[850]) for a, b in ((last, now), (now, next))]
    rain = [motion.picture(weather.amount(part.rate) / 10, *WETNESS) for part in (now, next)]
    flow = (motion.follow(*rain, EVERY, motion.FASTEST[850]) + (steering[0] + steering[1]) / 2) / 2
    rate = (motion.move(now.rate, flow, .5) + motion.move(next.rate, flow, -.5)) / 2
    ground = now.gfs(GROUND)
    return {
        'celsius': now(HEAT) - 273.15, 'pressure': now(PRESSURE) / 100, 'ground': ground,
        'winds': {'': [now(f'{part}:10 m above ground') for part in WIND]} | {level: [now.soft(f'{part}:{level} mb') for part in WIND] for level in (*LEVELS, JET)},
        'heights': {level: now.soft(f'HGT:{level} mb') for level in (1000, *LEVELS)}, 'spins': {level: now.spin(level) for level in LEVELS},
        'rate': rate, 'kind': kind([last.air, now.air, next.air], (2 / 3, 1, 4 / 3), ground, rate >= .1, KINDS), 'dew': station_forecast.dew_point(*now.damp()),
    }


def rhythm(name, hours, hour, parts):
    """What the day does to a field between the hours that AIGFS has: the sun warms the ground, and the tides of the air raise
    and lower the pressure twice a day, everywhere at its own hour. In GFS, which has the hour itself, this is what is
    left when the same is done there as here. Only what is about the same far around is taken, so no weather comes with it."""
    left = hours[hour].gfs(name) - sum(part * hours[time].gfs(name) for time, part in parts.items())
    return motion.soften(left, RHYTHM[name])


def between(hours, hour):
    """The fields for an hour halfway between two that AIGFS has, but for the precipitation, which is its own."""
    import numpy as np
    before, after = hours[hour - EVERY // 2], hours[hour + EVERY // 2]
    times = [time for time in OWN if abs(time - hour) < 2 * EVERY]
    if len(times) == 3 and hour > EVERY:
        raise ValueError(f'hour {hour} needs one more after it')
    # The curve through the hours around, which is of the third degree when there are four of them.
    parts = {time: functools.reduce(lambda x, other: x * (hour - other) / (time - other), [other for other in times if other != time], 1) for time in times}
    flows = {level: motion.follow(before.picture(level), after.picture(level), EVERY, motion.FASTEST[level]) for level in LEVELS}
    ground = after.gfs(GROUND)
    flows |= {'': flows[850] * np.float32(weather.open_sea(ground))[..., None], 1000: flows[850], JET: flows[300]}
    halfway = lambda a, b, level: (motion.move(a, flows[level], .5) + motion.move(b, flows[level], -.5)) / 2
    along = lambda take, name, level: sum(part * motion.move(take(hours[time], name), flows[level], (hour - time) / EVERY) for time, part in parts.items()) + rhythm(name, hours, hour, parts)
    rate = after.rate
    winds = {'': [halfway(before(name), after(name), '') for name in (f'{part}:10 m above ground' for part in WIND)]}
    for level in (*LEVELS, JET):
        winds[level] = [halfway(before.soft(name), after.soft(name), level) for name in (f'{part}:{level} mb' for part in WIND)]
    return {
        'celsius': sum(part * hours[time](HEAT) for time, part in parts.items()) + rhythm(HEAT, hours, hour, parts) - 273.15,  # the ground stays where it is
        'pressure': along(Hour.__call__, PRESSURE, 850) / 100, 'ground': ground, 'winds': winds,
        'heights': {level: along(Hour.soft, f'HGT:{level} mb', level) for level in (1000, *LEVELS)},
        'spins': {level: halfway(before.spin(level), after.spin(level), level) for level in LEVELS},
        'rate': rate, 'kind': kind([before.air, after.air], (1 / 6, 1 / 2, 5 / 6), ground, rate >= .1, KINDS),
        'dew': station_forecast.dew_point(*((a + b) / 2 for a, b in zip(before.damp(), after.damp()))),
    }


def needs(hour):
    """The hours that a map is made from."""
    return [hour - EVERY, hour, hour + EVERY] if hour in OWN else sorted([hour, *(time for time in OWN if abs(time - hour) < 2 * EVERY)])


def some(hour, time, found, other, _):
    """Of what download() found for a time, only what the map for an hour needs, because it has to go to another process."""
    if hour in OWN and time != hour:
        names = [*PROFILE, *STEER, HEAT, RAIN]
    elif abs(time - hour) > EVERY:
        names = [*RHYTHM]
    else:
        names = MAPS
    return {name: message for name, message in found.items() if name in names}, other


def make(run, hour, folder, parts):
    """Write the files of one hour from what download() found for the hours around, and return its highs and lows."""
    hours = {time: Hour(run, time, *part) for time, part in parts.items()}
    return weather.write(folder, hour, hour == HOURS[0], **(own if hour in OWN else between)(hours, hour))


def air(run, hour, folder, found, other, damp):
    """Leave the soundings of an hour for soundings.finish(). AIGFS has no humidity at 2 m, and a line through its levels is too dry there, mostly at sea, by about as
    much as the same line is in GFS. So it is made damper by that. Without it, a fifth of the CAPE would be missing."""
    import numpy as np
    valid, every = run + dt.timedelta(hours=hour), soundings.APART * 4
    own = lambda name, messages=found: read(messages[name], valid)[::every, ::every]
    gfs = lambda name: read(damp[name], valid, soundings.WIDTH, soundings.HEIGHT)
    line = lambda take, ground: at_ground(FEET, *(np.stack([take(f'{part}:{level} mb') for level in FEET]) for part in ('HGT', 'SPFH')), ground)
    ground = own(GROUND, other)
    pressure, humidity = line(own, ground)
    humidity = humidity * np.clip(gfs('SPFH:2 m above ground') / np.maximum(line(gfs, gfs(GROUND))[1], 1e-6), .5, 2)
    celsius, dew = [own(name) - 273.15 for name in (HEAT, *(f'TMP:{level} mb' for level in AIR))], []
    for level, warm in zip((None, *AIR), celsius):
        at, humid = (level, own(f'SPFH:{level} mb')) if level else (pressure, humidity)
        if not level or level >= 250:  # some of its dry air has no humidity at all, which would be a spike. GFS seldom has less than 1% there
            humid = np.maximum(humid, saturated(warm, at)[0] / 100)
        dew.append(np.minimum(station_forecast.dew_point(humid, at), warm))
    soundings.keep(folder, hour, ground, pressure, celsius, dew, *([own(f'{part}:{where}') for where in ('10 m above ground', *(f'{level} mb' for level in AIR))] for part in WIND), AIR)


def squares(folder, each, jobs):
    """What the index says of the soundings, once their files are made, or None."""
    for job in jobs:
        with soundings.spare('AIGFS for an hour'):
            job.result()
    with soundings.spare('AIGFS'):
        return soundings.finish(folder, each, AIR)


def shapes():
    """What the page has to know to read each field."""
    fields = weather.shapes()
    return fields | {'precipitation': fields['precipitation'] | {'over': EVERY}}


def build(run, helper, folder):
    """Make every file of a run in a folder, and return its index."""
    station_forecast.prepare(folder)
    with concurrent.futures.ProcessPoolExecutor(min(HELPERS, os.cpu_count() or 1)) as pool, concurrent.futures.ThreadPoolExecutor(6) as fetchers:
        parts = {hour: fetchers.submit(download, run, hour, helper) for hour in range(0, OWN[-1] + 1, HOURS.step)}
        try:
            jobs, airs = [], []
            for hour in HOURS:
                for job in jobs:  # when one went wrong, the rest need not be downloaded
                    if job.done():
                        job.result()
                jobs.append(pool.submit(make, run, hour, folder, {time: some(hour, time, *parts[time].result()) for time in needs(hour)}))
                for time in (0, hour) if hour == HOURS[0] else (hour,):  # the first map is halfway between two hours, so it needs the one before
                    if time in OWN and parts[time].result()[2]:
                        airs.append(pool.submit(air, run, time, folder, *parts[time].result()))
                parts.pop(hour - 2 * EVERY, None)
            found = [job.result() for job in jobs]
            above = squares(folder, pool.map, airs)
            list(pool.map(functools.partial(weather.moves, folder), itertools.pairwise(HOURS)))
        except Exception:
            fetchers.shutdown(cancel_futures=True)
            pool.shutdown(cancel_futures=True)
            raise
    index = {'updated': f'{run:%Y-%m-%dT%H:%M:%SZ}', 'folder': folder.name, 'hours': list(HOURS), 'own': [hour for hour in OWN if hour in HOURS]}
    index['stations'] = station_forecast.finish(folder, HOURS, OWN)
    weather.tidy(folder)
    return index | {'soundings': above, 'fields': shapes(), 'centres': found}


def main(path):
    path, now = pathlib.Path(path), dt.datetime.now(UTC)
    path.mkdir(parents=True, exist_ok=True)
    last, have = held(path, lambda last, run: last['hours'] == list(HOURS) and last['fields'] == shapes() and 'soundings' in last and weather.files())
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
