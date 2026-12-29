#!/usr/bin/env python3
"""Make the files in tools/normals, which say what is normal and what is extreme for every place and time of year. Those about
fires and the air are from build_air_normals.py.

    pip install -r tools/requirements.txt
    pip install numcodecs==0.18.0
    python3 tools/build_normals.py /tmp/normals

Do this once a year, and when NOAA has changed GFS. The folder is for what it downloads, and needs 12 GB. All together it
takes an hour or two with a fast connection. Every step continues where it was stopped, and can be done alone:
python3 tools/build_normals.py /tmp/normals weather, then snow, map, records,
forecasts, corrections and often.

What the weather was comes from ERA5, by the Copernicus Climate Change Service, in two public copies that need no key:
WeatherBench 2, which is already on a grid of 1° but ends in January 2023, and ARCO-ERA5, which goes on until last week.
What GFS usually gets wrong comes from its forecasts of the last two years. The names of places are from Natural Earth.
"""
import concurrent.futures
import datetime as dt
import functools
import json
import pathlib
import re
import sys
import urllib.error

import cv2
import numcodecs
import numpy as np

import normals
import unusual
import update_unusual
from normals import AROUND, FIRST, LAT, MEASURES, WEATHER, WINDOWS
from update_weather import get

BENCH = 'https://storage.googleapis.com/weatherbench2/datasets/era5/1959-2023_01_10-6h-360x181_equiangular_with_poles_conservative.zarr/'
ARCO = 'https://storage.googleapis.com/gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3/'
EARTH = 'https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/'
START, END = dt.date(FIRST, 1, 1), dt.date(2026, 11, 30)  # END: the last day that counts. Not one in the middle of winter or summer
DAYS = (END - START).days + 1
RUNS = [dt.date(2025, 1, 3) + dt.timedelta(days=5 * i) for i in range(138)]  # the old forecasts to learn from, up to END
AHEAD = 5  # days of each
OFTEN = range(2017, 2027)  # the years to count events in
HOURS = 0, 6, 12, 18
FINE = {name: 10 if name in ('rain', 'snow') else 100 for name in WEATHER}  # steps in one unit, in the files of single days
MISSING = -32768
SPLIT = 'United States of America', 'Canada', 'Australia', 'Brazil', 'Russia', 'China', 'India', 'Argentina', 'Mexico'  # say which state


def table(folder, name, mode='r'):
    path = folder / f'{name}.npy'
    if not path.exists():
        new = np.lib.format.open_memmap(path, 'w+', dtype=np.int16, shape=(DAYS, 181, 360))
        new[:] = MISSING
        del new
    return np.load(path, mmap_mode=mode)


def bench(name, day):
    """The four hours of a day, from WeatherBench 2, which has its rows from south to north, and longitudes first."""
    chunk = get(f'{BENCH}{name}/{(day - dt.date(1959, 1, 1)).days}.0.0')
    return np.frombuffer(numcodecs.Blosc().decode(chunk), '<f4').reshape(4, 360, 181).transpose(0, 2, 1)[:, ::-1]


def arco(name, day, hour):
    chunk = get(f'{ARCO}{name}/{(day - dt.date(1900, 1, 1)).days * 24 + hour}.0.0')
    return np.frombuffer(numcodecs.Blosc().decode(chunk), '<f4').reshape(721, 1440)


def weather(day):
    """The measures of one day, but for the snow."""
    if day.year <= 2022:
        kelvin, wind, pressure = (bench(name, day) for name in ('2m_temperature', '10m_wind_speed', 'mean_sea_level_pressure'))
        rain = bench('total_precipitation_24hr', day + dt.timedelta(days=1))[0]  # what fell in the 24 hours before
    else:
        hours = lambda name: np.stack([normals.coarse(arco(name, day, hour)) for hour in HOURS])
        kelvin, pressure = hours('2m_temperature'), hours('mean_sea_level_pressure')
        wind = np.stack([normals.coarse(np.hypot(*(arco(f'10m_{part}_component_of_wind', day, hour) for part in 'uv'))) for hour in HOURS])
        rain = sum(normals.coarse(arco('total_precipitation', day, hour)) for hour in range(1, 25))  # each is for the hour before
    return update_unusual.measures(kelvin, wind, pressure, rain * 1000)


def snow(day):
    return {'snow': normals.coarse(sum(arco('snowfall', day, hour) for hour in range(1, 25))) * 1000}


def some_days(folder, make, numbers):
    """Fetch some days that are still missing."""
    names = ['snow'] if make is snow else [name for name in WEATHER if name != 'snow']
    tables = {name: table(folder, name, 'r+') for name in names}
    missing = [n for n in numbers if any(t[n, 90, 180] == MISSING for t in tables.values())]
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        for number, found in zip(missing, pool.map(lambda n: make(START + dt.timedelta(days=n)), missing)):
            for name, values in found.items():
                tables[name][number] = np.rint(np.maximum(values, 0) * FINE[name] if name in ('rain', 'snow') else values * FINE[name])


def fetch(folder, make):
    for name in WEATHER:
        table(folder, name)
    everyone(functools.partial(some_days, folder, make), [range(i, min(DAYS, i + 32)) for i in range(0, DAYS, 32)])


def everyone(do, jobs, workers=None):
    """Share out the work, and say how far it is."""
    found = []
    with concurrent.futures.ProcessPoolExecutor(workers) as pool:
        for result in pool.map(do, jobs):
            found.append(result)
            print(f'\r{len(found)} of {len(jobs)}', end='', flush=True)
    print()
    return found


def best(days, start, sign, window):
    """For one window of a table of days: the mean, then the most extreme value and the year of that day. And then, for often(), the most extreme one of
    all other winters or summers, and which one is left out for that: the year of the middle of the window."""
    years, peaks, dates, total, count = [], [], [], 0, 0
    for year in range(start.year, (start + dt.timedelta(days=len(days))).year + 2):
        number = (normals.middle(year, window) - start).days
        first = max(0, number - AROUND)
        some = np.asarray(days[first:min(len(days), max(0, number + AROUND + 1))]).astype(np.int32)
        if len(some) < AROUND:  # half a window at the start or the end is enough
            continue
        if (some == MISSING).any():
            raise ValueError('days are missing')
        years.append(year)
        peaks.append((some * sign).max(0))
        dates.append(np.array([(start + dt.timedelta(days=first + i)).year for i in range(len(some))])[(some * sign).argmax(0)])
        total, count = total + some.sum(0), count + len(some)
    order = np.argsort(peaks, 0, kind='stable')[-2:]
    second, most = np.take_along_axis(np.array(peaks), order, 0) * sign
    return total / count, most, np.take_along_axis(np.array(dates), order[1:], 0)[0], second, np.array(years)[order[1]]


def where(name):
    """The cells where unusual.py looks at a measure. The others are left out, for smaller files."""
    land, near, _ = unusual.ground()
    return land if name in ('warmest', 'coldest', 'rain', 'snow') else near


def records(folder):
    jobs = [(name, window) for name in WEATHER for window in range(WINDOWS)]
    with concurrent.futures.ThreadPoolExecutor() as pool:
        found = dict(zip(jobs, pool.map(lambda job: best(table(folder, job[0]), START, MEASURES[job[0]]['sign'], job[1]), jobs)))
    second = {}
    for window in range(WINDOWS):
        arrays = {}
        for name in WEATHER:
            step = MEASURES[name]['step'] * FINE[name]
            mean, most, year, other, season = (np.where(where(name), values, 0) for values in found[name, window])
            arrays |= {f'{name}-mean': np.rint(mean / step), f'{name}-most': np.rint(most / step), f'{name}-year': np.maximum(year - FIRST, 0)}
            second |= {f'{name}-{window}': np.rint(other / step), f'{name}-{window}-left': season}
        normals.store(normals.FOLDER / f'{window:02d}.npz', arrays)
    normals.store(folder / 'second.npz', second)
    say(**{'from': str(START), 'to': str(END)})


def forecast(folder, run):
    """An old forecast, of the run at 0 UTC, as measures of its first days."""
    path = folder / 'gfs' / f'{run:%Y%m%d}.npz'
    if path.exists():
        return
    start = dt.datetime.combine(run, dt.time(), dt.timezone.utc)
    try:
        days = [update_unusual.day_of_gfs(start, run + dt.timedelta(days=ahead)) for ahead in range(1, AHEAD + 1)]
    except urllib.error.HTTPError as error:  # some old runs are not there any more
        print(f'\n{run}: {error}')
        return
    np.savez(path, **{name: np.stack([day[name] for day in days]).astype(np.float32) for name in WEATHER})


def forecasts(folder):
    (folder / 'gfs').mkdir(exist_ok=True)
    everyone(functools.partial(forecast, folder), RUNS)


def differences(folder, name, runs):
    """For each run, the means over its days of how far GFS and the real weather were from normal, and of the squares of that."""
    truth, found = table(folder, name), {}
    for run in runs:
        path = folder / 'gfs' / f'{run:%Y%m%d}.npz'
        days = [run + dt.timedelta(days=ahead) for ahead in range(1, AHEAD + 1)]
        if path.exists() and days[-1] <= END:
            with np.load(path) as file:
                mean = normals.normal(name, days[2])[0]
                said, was = file[name] - mean, np.stack([truth[(day - START).days] for day in days]) / np.float32(FINE[name]) - mean
            found[run] = np.stack([said.mean(0), was.mean(0), (said ** 2).mean(0), (was ** 2).mean(0)])
    return found


def learn(found, month):
    """What correct() in normals.py needs for a month, from the runs of the three months around it."""
    middle = dt.date(2025, month, 15).timetuple().tm_yday
    near = [one for run, one in found.items() if abs((run.timetuple().tm_yday - middle + 182) % 365 - 182) <= 45]
    said, was, said2, was2 = np.mean(near, 0)
    smooth = lambda a: cv2.blur(np.pad(a, ((0, 0), (2, 2)), 'wrap').astype(np.float32), (3, 3), borderType=cv2.BORDER_REPLICATE)[:, 2:-2]
    return said - was, np.clip(np.sqrt(smooth(was2 - was ** 2) / np.maximum(smooth(said2 - said ** 2), .01)), .5, 1.1)


def corrections(folder):
    arrays = {}
    for name in WEATHER:
        if name not in ('rain', 'snow'):  # it does not help there
            found = differences(folder, name, RUNS)
            off, swing = zip(*(learn(found, month) for month in range(1, 13)))
            arrays |= {f'{name}-off': np.rint(np.where(where(name), off, 0) * 10), f'{name}-swing': np.rint(np.where(where(name), swing, 1) * 50)}
    normals.store(normals.FOLDER / 'gfs.npz', arrays)


THE = re.compile(r'Republic|Emirates|Netherlands|Philippines|Bahamas|Maldives|Comoros|Azores|Islands|Territor|Autonomous|Isle of')
WHERE = {  # places with a better name than Natural Earth has, or that more than one country claims
    'eSwatini': 'Eswatini', 'United States of America': 'the US', 'Hong Kong S.A.R.': 'Hong Kong', 'Macao S.A.R': 'Macao', 'West Bank': 'the West Bank',
    'The Bahamas': 'the Bahamas', 'Flemish Region': 'Belgium', 'Walloon Region': 'Belgium', 'Brussels Capital Region': 'Belgium', 'Vojvodina': 'Serbia',
    'Republic Srpska': 'Bosnia and Herzegovina', 'Brcko District': 'Bosnia and Herzegovina', 'Ajaria': 'Georgia',
    'Federal, Brazil': 'Brasília, Brazil', 'Mexico, Mexico': 'Mexico City', 'Jewish, Russia': 'the Jewish Autonomous Oblast, Russia',
    'Autonomous Republic of Crimea, Russia': 'Crimea', 'Sevastopol, Russia': 'Crimea', 'Jammu and Kashmir, India': 'Jammu and Kashmir', 'Ladakh, India': 'Ladakh',
}
OCEANS = {'North Atlantic Ocean', 'South Atlantic Ocean', 'North Pacific Ocean', 'South Pacific Ocean', 'INDIAN OCEAN', 'SOUTHERN OCEAN', 'Arctic Ocean'}


def called(name, country=None):
    """The name of a country, or of a state in one, as it is in a sentence."""
    whole = f'{name}, {country}' if country else name
    if whole in WHERE:
        return WHERE[whole]
    if country and name.endswith(country):  # Western Australia
        return name
    return f"{'the ' if THE.search(name) else ''}{whole}"


def state(properties):
    name, country = properties['name_en'] or properties['name'], {'United States of America': 'US'}.get(properties['admin'], properties['admin'])
    if country == 'Russia' and not re.search('Krai|Republic|Okrug|stan$|Buryatia|Karelia', name) and properties['type_en'] == 'Region':
        return f'the {name} region, Russia'
    return called(name, country)


def side(rows, columns, row, column, least):
    """Where a cell is in a country: northern, southwestern and so on, or nothing in the middle and in small countries."""
    turned = (columns - column + 180) % 360  # so that the country is not cut in two
    across = np.cos(np.radians(LAT[row]))
    words = ''
    for place, low, high, size, names in ((row, rows.min(), rows.max(), 1, ('north', 'south')), (180, turned.min(), turned.max(), across, ('west', 'east'))):
        part = (place - low) / max(high - low, 1)
        if (high - low) * size >= least:
            words += names[0] if part < 1 / 3 else names[1] if part > 2 / 3 else ''
    return words


def paint(features):
    """Which of the features covers most of each cell, with 1 for the first one and 0 for none, and the share of the cell in any of them."""
    import shapely
    import shapely.geometry
    inside = (np.arange(5) - 2) / 5  # 5 by 5 points in each cell
    lat = np.clip((LAT[:, None] + inside).ravel(), -89.99, 89.99)
    lon = ((np.arange(360)[:, None] + inside).ravel() + 180) % 360 - 180
    points = np.zeros((len(lat), len(lon)), np.int32)
    for number, feature in enumerate(features, 1):
        shape = shapely.geometry.shape(feature['geometry'])
        west, south, east, north = shape.bounds
        rows, columns = np.flatnonzero((lat >= south) & (lat <= north)), np.flatnonzero((lon >= west) & (lon <= east))
        if len(rows) and len(columns):
            part = np.ix_(rows, columns)
            shapely.prepare(shape)
            points[part] = np.where((points[part] == 0) & shapely.contains_xy(shape, *np.meshgrid(lon[columns], lat[rows])), number, points[part])
    cells = points.reshape(181, 5, 360, 5).swapaxes(1, 2).reshape(181, 360, 25)
    most = np.array([[np.bincount(cell[cell > 0]).argmax() if cell.any() else 0 for cell in row] for row in cells])
    return most, (cells > 0).mean(2)


def map_(folder):
    """The land, its height, and how to say where each cell is."""
    del folder
    height = bench_still('geopotential_at_surface') / 9.80665
    natural = lambda name: json.loads(get(f'{EARTH}ne_10m_{name}.geojson'))['features']
    countries = natural('admin_0_map_units')
    states = [f for f in natural('admin_1_states_provinces') if f['properties']['admin'] in SPLIT and (f['properties']['name_en'] or f['properties']['name'])]
    seas = [f for f in natural('geography_marine_polys') if f['properties']['name']]
    size = {id(f): shape_area(f) for f in seas}
    seas = sorted((f for f in seas if size[id(f)] > 12), key=lambda f: size[id(f)])  # square degrees. The small ones first, because they are also in the big ones
    (country, land), (part, _), (sea, _) = paint(countries), paint(states), paint(seas)

    groups = np.where(part > 0, part + 1000, country)  # what to name each cell of land by
    names, place = [], np.zeros((181, 360), int)

    def put(rows, columns, text):
        if text not in names:
            names.append(text)
        place[rows, columns] = names.index(text)

    for number in np.unique(groups[groups > 0]):
        is_state = number > 1000
        name = state(states[number - 1001]['properties']) if is_state else called(countries[number - 1]['properties']['GEOUNIT'])
        for rows, columns in unusual.touching(groups == number):
            for row, column in zip(rows, columns):
                where = side(rows, columns, row, column, 9 if is_state else 6)
                plain = not is_state and not re.match('the |North|South|East|West|Central', name)
                if name == 'Spain' and LAT[row] < 30:
                    put(row, column, 'in the Canary Islands')
                    continue
                put(row, column, f'in {name}' if not where else f'in {where}ern {name}' if plain else f'in the {where} of {name}')
    on_land = np.argwhere(groups > 0)
    aim = lambda lat, lon: np.stack([np.cos(np.radians(lat)) * np.cos(np.radians(lon)), np.cos(np.radians(lat)) * np.sin(np.radians(lon)), np.sin(np.radians(lat))], -1)
    points = lambda rows, columns: aim(LAT[rows], columns)
    solid = points(*on_land.T)
    for row, column in np.argwhere(groups == 0):
        name = seas[sea[row, column] - 1]['properties'] if sea[row, column] else None
        if name is None or name['name'] in OCEANS:
            near = tuple(on_land[(solid @ points(row, column)).argmax()])
            text = re.sub('^in (the (north|south|east|west)+ of |(north|south|east|west)+ern )?', 'off ', names[place[near]])
        else:
            name = name['name_en'] or name['name']
            text = f"over {'' if re.search(' (Bay|Sound|Inlet)$', name) else 'the '}{name}"
        put(row, column, text)
    towns = np.array([(*f['geometry']['coordinates'], f['properties']['pop_max']) for f in natural('populated_places_simple')])
    towns = towns[towns[:, 2] > 0]
    there = points(*np.indices((181, 360)).reshape(2, -1)) @ aim(towns[:, 1], towns[:, 0]).T > np.cos(100 / 6371)
    people = (there @ towns[:, 2]).reshape(181, 360) / 1000
    arrays = {'land': np.rint(land * 100), 'height': np.rint(height), 'place': place, 'people': np.minimum(np.ceil(people), 32000)}
    normals.store(normals.FOLDER / 'map.npz', arrays)
    return names


def shape_area(feature):
    import shapely.geometry
    return shapely.geometry.shape(feature['geometry']).area


def bench_still(name):
    """What does not change, from WeatherBench 2."""
    return np.frombuffer(numcodecs.Blosc().decode(get(f'{BENCH}{name}/0.0')), '<f4').reshape(360, 181).T[::-1]


def without(second, name, day):
    """What is normal, as normals.normal() has it, but with the record of all years other than that of the day."""
    mean, most, _ = normals.normal(name, day)
    season, window = normals.window(day)
    return mean, np.where(second[f'{name}-{window}-left'] == season, second[f'{name}-{window}'] * np.float32(MEASURES[name]['step']), most)


def sizes(kind, year, end, second, values):
    """The size of each event of one kind in one year. values: what gives the measure of a day."""
    found, day = [], dt.date(year, 1, 1)
    while day.year == year and day <= end:
        found.append(unusual.on_day(kind, values(day), *without(second, unusual.KINDS[kind]['measure'], day)))
        day += dt.timedelta(days=1)
    return [max(event['size'] for _, event in one) for one in unusual.over_days(found)]


def sizes_of(folder, job):
    kind, year = job
    name = unusual.KINDS[kind]['measure']
    days, snows = table(folder, name), table(folder, 'snow')

    def values(day):
        found = days[(day - START).days] / np.float32(FINE[name])
        return unusual.fluid(found, snows[(day - START).days] / np.float32(FINE['snow'])) if kind == 'rain' else found

    return sizes(kind, year, END, normals.load(folder / 'second.npz'), values)


def often(find, kinds, years):
    """How many events of each size there are in a year. find: what gives the sizes for a kind and a year."""
    jobs = [(kind, year) for kind in kinds for year in years]
    found, table = everyone(find, jobs), normals.about().get('often', {})
    for kind in kinds:
        all_ = sorted((size for job, some in zip(jobs, found) if job[0] == kind for size in some), reverse=True)
        ranks = [rank for rank in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000) if rank < len(all_)] + [len(all_)]
        table[kind] = [[round(all_[rank - 1]), rank / len(years)] for rank in ranks]
        print(kind, table[kind])
    say(often=table)


def say(**new):
    """Change some of about.json."""
    path = normals.FOLDER / 'about.json'
    about = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    path.write_text(json.dumps(about | new, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')


STEPS = {
    'weather': lambda folder: fetch(folder, weather), 'snow': lambda folder: fetch(folder, snow), 'map': lambda folder: say(names=map_(folder)), 'records': records,
    'forecasts': forecasts, 'corrections': corrections, 'often': lambda folder: often(functools.partial(sizes_of, folder), [kind for kind, about in unusual.KINDS.items() if about['measure'] in WEATHER], OFTEN),
}


if __name__ == '__main__':
    if len(sys.argv) < 2 or not set(sys.argv[2:]) <= set(STEPS):
        sys.exit(__doc__)
    work = pathlib.Path(sys.argv[1])
    work.mkdir(parents=True, exist_ok=True)
    normals.FOLDER.mkdir(exist_ok=True)
    for step in sys.argv[2:] or STEPS:
        print(step)
        STEPS[step](work)
