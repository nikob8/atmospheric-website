"""What a weather model has at the airports that report the weather, in the way that they report it (METAR): one small
file for every hour of a forecast. update_weather.py, update_aigfs.py and update_geos.py use it, and the page draws it as it
draws the reports themselves.

A station gets what the four points of the model around it have, by how close they are, as on the maps of the page. The
height of the ground in the model can differ by hundreds of metres from that of an airport in a valley, so the temperature is
brought to the height of the airport. README.md says how well all this agrees with what airports report.

<run>/sites.bin     which stations there are: a row for each letter of their four-letter ids, 1 to 26 for A to Z and 27 to 36
                    for 0 to 9, and one that is 1 where there is also an official forecast for the airport (TAF)
<run>/stations-<hour>.bin
                    a row for each of COLUMNS, in the same order of stations. One without a temperature has nothing at all. Hours that a model does not have are
                    made from those before and after. `stations` in index.json lists its own ones, and says how many stations there are

Both are written by pack() in update_weather.py.
"""
import gzip
import json
import re
import sys

from update_events import fetch
from update_stations import STATIONS

# Each with its step and zero: a value is zero + step * the number in the file, and 0 stands for none.
COLUMNS = {
    'temperature': (1, -120),  # °C, 2 m above the ground
    'dew': (1, -120),          # the dew point there
    'direction': (10, 0),      # where the wind comes from, in degrees. None when there is no wind
    'speed': (1, -1),          # knots, 10 m above the ground
    'gust': (1, 0),            # knots, when that is worth a word
    'pressure': (.5, 800),     # hPa at sea level
    'cover': (1, -1),          # how much of the sky the clouds cover: 0 none, 1 few, 2 scattered, 3 broken, 4 overcast
    'base': (100, 0),          # feet from the ground up to clouds that cover more than half of the sky
    'weather': (1, 0),         # 1 to 3 is light, moderate and heavy rain, 4 to 6 snow, 7 to 9 freezing rain, and 10 to 12 ice pellets
}
SHAPES = {
    'stations': {'parts': len(COLUMNS), 'columns': [[name, *how] for name, how in COLUMNS.items()]},
    'sites': {'parts': 5, 'still': True},  # the same for all hours
}
TAFS = 'https://aviationweather.gov/data/cache/tafs.cache.xml.gz'
LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
IN_FEET = {  # small airports in the US whose height the list has in feet, although it says metres. Once it has another number, that is taken as it is
    'K1O2': 1379, 'K4V9': 1774, 'K8A1': 615, 'K8D4': 775, 'K98D': 1874, 'K9K7': 1615, 'KBFZ': 1032, 'KC24': 8680, 'KEOD': 593, 'KEOP': 660, 'KI93': 735,
    'KK61': 1416, 'KLLR': 572, 'KN24': 7700, 'KN40': 560, 'KN66': 1763, 'KO26': 3680, 'KO61': 1286, 'KU96': 4388, 'KXNI': 6370,
}
LAPSE = .005  # °C that a metre up costs. 5 °C a kilometre fits the airports best, for the dew point too
KNOTS, FEET = 1.94384, 3.28084
GUST = 20, 5  # knots of a gust, and how many more than the wind, from which on it is mentioned
OKTAS = .5 / 8, 2.5 / 8, 4.5 / 8, 7.5 / 8  # of the sky, from which on clouds are few, scattered, broken and overcast
LEAST = .1  # mm an hour: under this nothing falls, as on the maps
THAW = 3, 1  # °C near the ground, from which on snow and freezing rain are taken for rain. In the model it can be colder, where its ground is higher
STRONG = {2: (1, 2.5)}  # mm an hour from which on snow, number 2 in KINDS of update_weather.py, is moderate and heavy
USUAL = 2.5, 7.6  # and anything else
ODD = .01  # of all stations, how many may have numbers that cannot be. Those get none


def pack(rows):
    """The bytes of a file, from whole numbers, with a row for each column."""
    import update_weather as weather
    return weather.pack([row[None] for row in rows], 1, 1, 0, 0, 30000)


def known(lon, lat):
    """Whether that is a place. The list has -99.99 for both where it does not know."""
    return None not in (lon, lat) and abs(lon) <= 180 and abs(lat) <= 90


def metres(name, height):
    """How high a station is, from what the list has, or None. Where it does not know, that is 9999."""
    if (name, height) == ('VYNT', 610):
        return 92  # Naypyitaw
    return None if height is None or height > 9000 else height / FEET if IN_FEET.get(name) == round(height) else height


def official():
    """The stations that have an official forecast now, or none when that is not known."""
    try:
        there = set(re.findall(r'<station_id>(\w+)</station_id>', gzip.decompress(fetch(TAFS)).decode('utf-8', 'replace')))
        if len(there) < 1000:  # there are about three thousand
            raise ValueError(f'only {len(there)}')
        return there
    except Exception as error:
        print(f'station forecast: the official forecasts: {error!r}', file=sys.stderr)
        return set()


def prepare(folder):
    """Find the stations, write sites.bin, and leave where they are and how high for sample() in places.npy. Those are all that report now and
    then, and not only now, because some airports are closed at night."""
    import numpy as np
    try:  # what update_stations.py has just made
        last = json.loads((folder.parents[2] / 'stations.json').read_text(encoding='utf-8'))
        silent = {row[0] for row in last.get('silent', [])}
        sites = {row[0]: (row[4], row[5], None, False) for row in last['stations'] + last.get('silent', [])}
    except (OSError, ValueError):
        sites, silent = {}, set()
    try:
        found = json.loads(gzip.decompress(fetch(STATIONS)))
        tafs = official()  # the list still has many as airports with one that have none any more, most of all among the silent ones. Of the others, some have theirs only by day
        sites |= {s['id']: (s['lon'], s['lat'], metres(s['id'], s['elev']), 'TAF' in s['siteType'] and (s['id'] not in silent or s['id'] in tafs))
                  for s in found if ('METAR' in s['siteType'] or s['id'] in sites) and known(s['lon'], s['lat'])}
    except Exception as error:  # then those that report now will do. Their heights are not known
        print(f'station forecast: the list of stations: {error!r}', file=sys.stderr)
    if len(sites) < 1000:
        raise ValueError(f'only {len(sites)} stations')
    sites = {name: site for name, site in sorted(sites.items()) if len(name) == 4 and set(name) <= set(LETTERS) and known(*site[:2])}
    np.save(folder / 'places.npy', np.array([[lon, lat, np.nan if up is None else up] for lon, lat, up, _ in sites.values()], float).T)
    letters = [[LETTERS.index(name[i]) + 1 for name in sites] for i in range(4)]
    (folder / 'sites.bin').write_bytes(pack(np.array([*letters, [taf for *_, taf in sites.values()]], int)))


def dew_point(humidity, pressure):
    """In °C, from the specific humidity and the pressure in hPa."""
    import numpy as np
    vapour = np.log(np.maximum(humidity, 1e-6) * pressure / (.622 + .378 * humidity) / 6.112)
    return 243.5 * vapour / (17.67 - vapour)


def sample(folder, hour, ground, celsius, dew, wind, pressure, rate, kind, clouds=None, ceiling=None, gust=None):
    """Leave what a model has at the stations for finish(). All are fields on the grid of GFS: the ground and the temperatures in m and °C, the wind and its
    gusts in m/s, the pressure in hPa, and the precipitation in mm an hour and as a number from KINDS. clouds is how much of the sky those low
    down and at middle heights cover, from 0 to 1 each, and ceiling the height above the sea of what covers more than half of it, in m, or no number."""
    import numpy as np
    lon, lat, height = np.load(folder / 'places.npy')
    rows, columns = ground.shape
    x, y = lon % 360 * columns / 360, (90 - lat) * (rows - 1) / 180
    left, top = np.floor(x).astype(int), np.minimum(np.floor(y).astype(int), rows - 2)
    x, y = x - left, y - top
    corners = [((top, left % columns), (1 - x) * (1 - y)), ((top, (left + 1) % columns), x * (1 - y)), ((top + 1, left % columns), (1 - x) * y), ((top + 1, (left + 1) % columns), x * y)]
    at = lambda field: sum(field[place] * weight for place, weight in corners)
    none = np.full(lon.shape, np.nan)
    land = at(ground)
    pole = np.where(lat < -89, -1, 1)  # the station there is listed at 180°, and calls the way to Greenwich north
    warmer = np.nan_to_num(land - height) * LAPSE
    found = {'temperature': at(celsius) + warmer, 'dew': none if dew is None else np.minimum(at(dew), at(celsius)) + warmer, 'east': at(wind[0]) * KNOTS * pole, 'north': at(wind[1]) * KNOTS * pole}
    found |= {'gust': none if gust is None else at(gust) * KNOTS, 'pressure': at(pressure), 'cover': none, 'base': none}
    if clouds is not None:  # automatic stations hardly see those at middle heights, and nearly all leave out high ones
        found['cover'] = np.minimum(1, at(clouds[0]) + at(clouds[1]) / 2)
    if ceiling is not None:
        there = np.isfinite(ceiling)
        share = at(there.astype(float))
        found['base'] = np.where(share > .5, (at(np.where(there, ceiling, 0)) / np.maximum(share, .5) - np.fmin(land, height)) * FEET, np.nan)  # an airport in a valley is further from the clouds
    # What most of it falls as, and none is 0.
    much = np.stack([sum(np.where(kind[place] == number, rate[place], 0) * weight for place, weight in corners) for number in range(1, 5)])
    np.save(folder / f'stations-{hour}.npy', np.stack([*found.values(), *much]))


def between(before, after, part):
    """The same for a time a part of the way from one to the other."""
    import numpy as np
    mixed = before * (1 - part) + after * part
    return np.where(np.isfinite(mixed), mixed, before if part < .5 else after)  # there may be a ceiling only at one of the two


def report(values):
    """The rows of COLUMNS as whole numbers, from what sample() left."""
    import numpy as np
    temperature, dew, east, north, gust, pressure, cover, base, *much = values
    much, warm = np.stack(much), np.rint(temperature)
    for cold, limit in (1, THAW[0]), (2, THAW[1]):
        much[0] += np.where(warm >= limit, much[cold], 0)
        much[cold] = np.where(warm >= limit, 0, much[cold])
    speed, kind, rate = np.rint(np.hypot(east, north)), much.argmax(0) + 1, much.sum(0)
    limits = np.array([STRONG.get(number, USUAL) for number in range(1, 5)])[kind - 1]
    sky = np.where(np.isfinite(cover), np.digitize(cover, OKTAS), np.nan)
    step = np.where(base < 5000, 100, np.where(base < 10000, 500, 1000))  # as airports round it
    rows = {
        'temperature': temperature, 'dew': np.minimum(dew, temperature),
        'direction': np.where(speed > 0, (np.rint(np.degrees(np.arctan2(-east, -north)) / 10) - 1) % 36 * 10 + 10, np.nan),  # from 10 to 360
        'speed': speed, 'gust': np.where((gust >= GUST[0]) & (gust >= speed + GUST[1]), gust, np.nan), 'pressure': pressure, 'cover': sky,
        'base': np.where(sky > 2, np.maximum(np.rint(base / step) * step, 100), np.nan),
        'weather': np.where(rate >= LEAST, 3 * kind - 2 + (rate >= limits[:, 0]) + (rate >= limits[:, 1]), np.nan),
    }
    numbers = np.stack([np.rint((rows[name] - zero) / step) for name, (step, zero) in COLUMNS.items()])
    odd = (numbers < 1).any(0) | (numbers > 5000).any(0) | ~np.isfinite(numbers[[0, 3, 5]]).all(0)  # what always has to be there: the temperature, the wind and the pressure
    if odd.mean() > ODD:
        raise ValueError(f'out of range at {odd.sum()} stations: {np.nanmin(numbers, 1)} to {np.nanmax(numbers, 1)}')
    return np.where(odd, 0, np.nan_to_num(numbers)).astype(int)


def span(hours):
    """Every hour from the first to the last."""
    return range(hours[0], hours[-1] + 1)


def finish(folder, hours, own=None):
    """Write the file of every hour, from what sample() left for some of them, and return what the index says about the stations. own: the hours
    that the model has itself, when it is not all of those."""
    import numpy as np
    have = [hour for hour in span(hours) if (folder / f'stations-{hour}.npy').exists()]
    found = {hour: np.load(folder / f'stations-{hour}.npy') for hour in have}
    for hour in span(hours):
        if hour not in found:
            before, after = max(h for h in have if h < hour), min(h for h in have if h > hour)
            values = between(found[before], found[after], (hour - before) / (after - before))
        else:
            values = found[hour]
        (folder / f'stations-{hour}.bin').write_bytes(pack(report(values)))
    return {'count': found[have[0]].shape[1], 'own': [hour for hour in have if own is None or hour in own]}


def files(hours):
    return {'sites.bin'} | {f'stations-{hour}.bin' for hour in span(hours)}
