#!/usr/bin/env python3
"""Work out where aircraft may meet turbulence and icing, from the newest GFS forecast, for the page.

    pip install -r tools/requirements.txt
    python3 tools/update_aviation.py site/data/aviation

Needs no keys. The worldwide maps that airlines use are for airlines and weather services only, so this makes its own, in a
way that is much like how NOAA makes those: see turbulence() and icing(). README.md says how well that agrees with what
pilots report. Does nothing when the folder already has the newest complete run. A new one is about 870 MB to download, and
23 MB once shrunk.

index.json      as the one that update_weather.py makes, without centres
<run>/<field>-<hour>.bin
                One field, written by pack() in update_weather.py, with rows from the north pole to the south pole, and
                columns east from 0°, every half degree. The number behind a name is the height in thousands of feet.
                Without one, it is the most at any of the heights looked at.
                turbulence34    how fast the energy of the air's motion passes to ever smaller eddies there, as a cube root
                                (EDR, in m^(2/3)/s). It is what aircraft measure. At least 0.06, because less is all smooth.
                icing10         how likely it is that ice forms on an aircraft there, in % on a scale of its own. It does
                                not say how much ice. At least 10.
                motion700, motion500, motion300
                                how far the weather has moved since the map before, as in update_weather.py
<run>/terrain.bin
                The height of the ground in the model, in metres. Where it is above one of the heights, that is under the ground, and
                the number there is that of the closest place where it is not, so that the page can blend what is beside it.
"""
import concurrent.futures
import datetime as dt
import functools
import itertools
import pathlib
import sys
import time
import urllib.error

import motion
import update_weather as weather
from update_geos import spin
from update_weather import HOURS, SOURCES, UTC, held, messages, pack, read, renew

FILE = 'gfs.{0:%Y%m%d}/{0:%H}/atmos/gfs.t{0:%H}z.pgrb2.0p50.f{1:03d}'  # every half degree. More detail does not help: see README.md
WIDTH, HEIGHT = 720, 361
LATE = dt.timedelta(hours=18)  # a forecast this old means that something is wrong
# The heights to pick from, in thousands of feet, with the pressure there in the standard atmosphere, in hPa.
ROUGH = {10: 700, 18: 500, 24: 400, 30: 300, 34: 250, 39: 200}
ICY = {5: 850, 10: 700, 14: 600, 18: 500, 24: 400}
# The levels to look at: turbulence needs the one above and the one below each.
ALOFT = 750, 700, 650, 600, 550, 500, 450, 400, 350, 300, 250, 200, 150
CLOUDY = 900, 850, 800, 750, 700, 650, 600, 550, 500, 450, 400, 350
STEER = 700, 500, 300  # the levels whose storms everything moves along with: motion() in site/js/forecast.js says what with which
MESSAGES = ['HGT:surface', *(f'{part}:{level} mb' for part in ('UGRD', 'VGRD', 'HGT') for level in ALOFT),
            *(f'TMP:{level} mb' for level in sorted({*ALOFT, *CLOUDY})), *(f'{part}:{level} mb' for part in ('RH', 'VVEL') for level in CLOUDY)]
RADIUS, GRAVITY, TURN = 6371000, 9.80665, 7.292115e-5
APART = RADIUS * 3.141592654 / (HEIGHT - 1)  # metres from one row to the next

# For the air below and above 20,000 ft: the usual logarithm of each sign of turbulence and how much it varies, over the whole globe, from
# six days of 2026, a day every second month. Then the same for their mean, after each was counted from its usual value in
# units of how much it varies. And for EDR, from what aircraft have measured: Sharman and Pearson (2017), table 1.
USUAL = {
    'low': {'change': (-2.692, .592), 'sheared': (-3.743, 1.008), 'spreading': (-13.873, 1.977), 'unbalanced': (-22.425, 1.945), 'mean': .859, 'edr': (-2.578, .557)},
    'high': {'change': (-2.331, .528), 'sheared': (-3.112, .931), 'spreading': (-13.007, 1.918), 'unbalanced': (-21.617, 1.860), 'mean': .831, 'edr': (-2.953, .602)},
}
SMOOTH, LEAST = .06, 10  # the lowest numbers to write: no turbulence, and no icing
ROUGHNESS = {'every': 1, 'step': .01, 'zero': 0, 'low': 0, 'high': 3}
CHANCE = {'every': 1, 'step': 2, 'zero': 0, 'low': 0, 'high': 100}
FIELDS = {**{f'turbulence{height}': ROUGHNESS for height in ('', *ROUGH)}, **{f'icing{height}': CHANCE for height in ('', *ICY)},
          **{f'motion{level}': weather.FIELDS[f'motion{level}'] for level in STEER}, 'terrain': {**weather.FIELDS['ground'], 'every': 1}}


def latitudes():
    import numpy as np
    return np.radians(np.linspace(90, -90, HEIGHT))[:, None]


def slopes(field):
    """How much a field changes to the east and to the north, per metre. Not at the poles, where east is no direction."""
    import numpy as np
    east = (np.roll(field, -1, -1) - np.roll(field, 1, -1)) / (2 * APART * np.maximum(np.cos(latitudes()), .02))
    north = np.zeros_like(field)
    north[..., 1:-1, :] = (field[..., :-2, :] - field[..., 2:, :]) / (2 * APART)
    return east, north


def soften(field, there=None):
    """A field without its finest grain, which means nothing. there: 1 where it counts, and 0 under the ground."""
    import cv2
    import numpy as np
    spread = lambda values: cv2.GaussianBlur(np.pad(values.astype(np.float32), ((0, 0), (8, 8)), 'wrap'), (0, 0), 1, borderType=cv2.BORDER_REPLICATE)[:, 8:-8]
    if there is None:
        return spread(field)
    return spread(field * there) / np.maximum(spread(there), 1e-3)


def beside(field, there):
    """A field with the number of the closest place that is not under the ground wherever one is."""
    import cv2
    import numpy as np
    if there.all():
        return field
    field, there = (np.pad(values, ((0, 0), (WIDTH // 8, WIDTH // 8)), 'wrap') for values in (field, there))
    _, closest = cv2.distanceTransformWithLabels((~there).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    numbers = np.zeros(closest.max() + 1, field.dtype)
    numbers[closest[there]] = field[there]
    return numbers[closest][:, WIDTH // 8:-WIDTH // 8]


def signs(levels, east, north, kelvin, heights, ground):
    """Four signs of turbulence that a forecast on a coarse grid can show, for each level but the first and the last. All count
    the more, the closer the air is to tumbling over: that is what its Richardson number says, which is low where the wind
    changes quickly with height and the air above is not much warmer than usual."""
    import numpy as np
    warmth = kelvin * (1000 / np.array(levels, 'f4')[:, None, None]) ** .2857  # potential temperature
    thick = np.maximum(heights[1:] - heights[:-1], 50)
    shear = ((east[1:] - east[:-1]) ** 2 + (north[1:] - north[:-1]) ** 2) / thick ** 2
    stable = 2 * GRAVITY / (warmth[1:] + warmth[:-1]) * (warmth[1:] - warmth[:-1]) / thick
    richardson = np.clip(np.maximum(stable, 1e-6) / np.maximum(shear, 1e-8), .1, 100)
    richardson = np.where(heights[:-1] < ground, 100, richardson)  # not from what the model makes up under the ground
    richardson = np.minimum(richardson[1:], richardson[:-1])  # the lower one of the layers above and below
    east, north, heights, lat = east[1:-1], north[1:-1], heights[1:-1], latitudes()
    round = np.tan(np.clip(lat, -1.536, 1.536)) / RADIUS
    (east_x, east_y), (north_x, north_y), (up_x, up_y) = slopes(east), slopes(north), slopes(heights)
    spreading = np.abs(east_x + north_y - north * round)
    turning = north_x - east_y + east * round
    # What is left of the balance between the pressure and the turning of the wind and the Earth, which turbulence follows.
    bend = slopes(up_x)[0] + slopes(up_y)[1]
    unbalanced = np.abs(-GRAVITY * bend + 2 * (east_x * north_y - north_x * east_y) + 2 * TURN * np.sin(lat) * turning - 2 * TURN * np.cos(lat) / RADIUS * east)

    def change(wind, by=2):
        """How much the wind differs from that two points away, the way it does with distance in eddies: as its cube root."""
        across = ((np.roll(wind, -by, -1) - wind) ** 2 + (np.roll(wind, by, -1) - wind) ** 2) / 2
        along = np.zeros_like(wind)
        along[:, by:-by] = ((wind[:, 2 * by:] - wind[:, by:-by]) ** 2 + (wind[:, :-2 * by] - wind[:, by:-by]) ** 2) / 2
        return across / (by * APART * np.maximum(np.cos(lat), .1)) ** (2 / 3) + along / (by * APART) ** (2 / 3)

    change = np.sqrt(change(east) + change(north))
    return {'change': change, 'sheared': change / np.sqrt(richardson), 'spreading': spreading / richardson, 'unbalanced': unbalanced / richardson}


def turbulence(levels, *fields):
    """EDR at each level but the first and the last. It means nothing under the ground. This is how NOAA's Graphical Turbulence Guidance
    works: count each sign from its usual value in units of how much it varies, take the mean, and give that the spread
    of what aircraft measure. fields: as signs() takes them."""
    import numpy as np
    found, (*_, heights, ground), rough = signs(levels, *fields), fields, []
    for i, level in enumerate(levels[1:-1]):
        usual, there = USUAL['low' if level >= 500 else 'high'], (heights[i + 1] > ground).astype('f4')
        mean = sum((np.log(np.maximum(values[i], 1e-14)) - usual[name][0]) / usual[name][1] for name, values in found.items()) / len(found)
        middle, spread = usual['edr']
        rough.append(np.exp(middle + spread * soften(mean, there) / usual['mean']))
    return np.stack(rough)


def icing(celsius, humidity, sinking):
    """How likely ice is, in %, from what clouds of supercooled drops need: air between about 0 and -25 °C, close to
    saturated, and best rising. sinking: in Pa a second."""
    import numpy as np
    cold = np.interp(celsius, [-40, -30, -25, -20, -16, -6, -3, -1.5, 0, 1.5], [0, .12, .3, .6, .9, 1, .8, .55, .3, 0])
    rising = np.clip(.5 - np.stack([soften(level) for level in sinking]), 0, 1.5) / 1.5
    chance = 100 * cold * np.clip((humidity - 40) / 60, 0, 1) * (.5 + .5 * rising)
    return np.stack([soften(level) for level in chance])


def make(source, run, hour, folder):
    """Read one hour and write its files. Leaves what moves() needs."""
    import numpy as np
    url, valid = source + FILE.format(run, hour), run + dt.timedelta(hours=hour)
    try:
        values = {name: read(message, valid, WIDTH, HEIGHT).astype('f4') for name, message in messages(url, MESSAGES).items()}
    except urllib.error.HTTPError as error:  # which cannot travel from one process to another
        raise ValueError(f'{url}: {error}') from None
    stack = lambda part, levels: np.stack([values[f'{part}:{level} mb'] for level in levels])
    ground, (east, north) = values['HGT:surface'], [stack(part, ALOFT) for part in weather.WIND]
    rough = turbulence(ALOFT, east, north, stack('TMP', ALOFT), stack('HGT', ALOFT), ground)
    icy = icing(stack('TMP', CLOUDY) - 273.15, stack('RH', CLOUDY), stack('VVEL', CLOUDY))
    for name, found, least, heights, levels in ('turbulence', rough, SMOOTH, ROUGH, ALOFT[1:-1]), ('icing', icy, LEAST, ICY, CLOUDY):
        high = 44331 * (1 - (np.array(levels, 'f4') / 1013.25) ** .1903)  # in the standard atmosphere, as the page has it
        there = high[:, None, None] > ground
        if name == 'turbulence':
            there &= stack('HGT', levels) > ground  # in cold air a level is lower than that
        maps = {'': np.where(there, found, 0).max(0), **{height: beside(found[levels.index(level)], there[levels.index(level)]) for height, level in heights.items()}}
        for height, values in maps.items():
            (folder / f'{name}{height}-{hour}.bin').write_bytes(pack([np.maximum(values, least)], **FIELDS[f'{name}{height}']))
    if hour == HOURS[0]:
        (folder / 'terrain.bin').write_bytes(pack([ground], **FIELDS['terrain']))
    np.save(folder / f'{hour}.npy', np.stack([motion.turning(spin(east[ALOFT.index(level)], north[ALOFT.index(level)]), level) for level in STEER]))


def moves(folder, hours):
    """Write how the weather moves from one hour to another, from what make() has left there for both."""
    import numpy as np
    before, after = (np.load(folder / f'{hour}.npy') for hour in hours)
    for i, level in enumerate(STEER):
        flow = motion.for_page(motion.follow(before[i], after[i], hours[1] - hours[0], motion.FASTEST[level]))
        (folder / f'motion{level}-{hours[1]}.bin').write_bytes(pack(flow, **FIELDS[f'motion{level}']))


def shapes():
    """What the page has to know to read each field."""
    steer, still = weather.shapes(), {'still': True}
    return {name: steer[name] if name.startswith('motion') else {'width': WIDTH, 'height': HEIGHT, 'step': f['step'], 'zero': 0, 'parts': 1} | (still if name == 'terrain' else {})
            for name, f in FIELDS.items()}


def files():
    """The names of all files of a run."""
    return {'terrain.bin'} | {f'{name}-{hour}.bin' for name in FIELDS if name != 'terrain' for hour in (HOURS[1:] if name.startswith('motion') else HOURS)}


def build(source, run, folder):
    """Make every file of a run in a folder, and return its index."""
    with concurrent.futures.ProcessPoolExecutor() as pool:
        try:
            for work, items in (functools.partial(make, source, run, folder=folder), HOURS), (functools.partial(moves, folder), itertools.pairwise(HOURS)):
                list(pool.map(work, items))
        except Exception:
            pool.shutdown(cancel_futures=True)
            raise
    weather.tidy(folder)
    return {'updated': f'{run:%Y-%m-%dT%H:%M:%SZ}', 'folder': folder.name, 'hours': list(HOURS), 'fields': shapes()}


def main(path):
    path, now = pathlib.Path(path), dt.datetime.now(UTC)
    path.mkdir(parents=True, exist_ok=True)
    last, have = held(path, lambda last, run: last['hours'] == list(HOURS) and last['fields'] == shapes() and files())
    runs = []
    for source in SOURCES:
        try:
            runs.append((weather.newest(source, now, FILE, HOURS), source))
        except Exception as error:  # whatever went wrong, there is another copy
            print(f'aviation: {source}: {error!r}', file=sys.stderr)
    runs = sorted(runs, key=lambda found: found[0], reverse=True)
    late = not have or now - have > LATE
    if have and runs and runs[0][0] <= have and not late:
        print(f'aviation: already has the newest run, {have:%d %b %H:%M} UTC')
        return
    for run, source in runs:
        if have and run <= have:
            break
        began = time.monotonic()
        try:
            size = renew(path, run, last, functools.partial(build, source, run))
            print(f'aviation: run of {run:%d %b %H:%M} UTC, {len(HOURS)} times, {size / 1e6:.0f} MB, in {time.monotonic() - began:.0f} s')
            return
        except Exception as error:
            print(f'aviation: {source}: {error!r}', file=sys.stderr)
    if late:
        sys.exit('aviation: could not get a new forecast')
    print(f'::warning::Kept the turbulence and icing of {have:%d %b %H:%M} UTC, because newer ones did not arrive whole.')


if __name__ == '__main__':
    main(sys.argv[1])
