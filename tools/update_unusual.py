#!/usr/bin/env python3
"""Look for unusual weather, fires, bad air and earthquakes, in the forecasts, from space and in the news, for the red circles on the globe.

    pip install -r tools/requirements.txt
    python3 tools/update_unusual.py site/data

Needs no keys. The forecast is that of GFS, of the same run as the one the page has, for today and the days after. It is
compared with what the weather has been at each place around that date since 1997: see normals.py and unusual.py. The
other forecasts that the page has are asked whether they agree. The fires are what the page has of the last 24 hours, and
the air is what GEOS-CF expects of it, the forecast of the page. Those records start in 2012 and in 2018. The news is from
GDELT, but only that of reliable sites: see news.py and outlets.py. The earthquakes are from GDACS. What forecasters write is from the weather services of several countries: see
discussions.py. The delays of flights are from the FAA: see flights.py. If one of these fails, what was known from it stays while it is still true.
If that goes on for a day with the forecast, the fires, the air, the news or the lists of unsafe sites, this ends with an error, but not before it has written
what there is. If the others fail, only the log says so.

Each day that is over is looked at again, with what is known by then: see past.py. That makes the events of the last three weeks.

unusual.json    {updated, since, events, past}, the most unusual first. past has those that are over, but not those that only forecasters wrote about. updated is when the forecasts or the fires were last looked at. since is
                only for pages from before December 2026 that are still open. Each event has
                id, kind        a kind from unusual.py, for the news from news.py, or for what only forecasters write about from discussions.py, or delay. The id stays while the event does. Fires at a
                                volcano that erupts are of the kind volcano. Bad air is of the kind smoke or dust if it is mostly that
                at, where       longitude and latitude, and the place in words
                from, until     when it is. The days are those of UTC
                news            up to three headlines: title, site, url, at. Without url if nobody could say in the last two days whether the site is safe
                reports         on how many sites there are such headlines
                did             what the weather did by those headlines, if it did: power, travel, crash. led is true if most are about the first of these
                said            what a forecaster wrote about it: text, by, at, url, and lang if it is not in English
                offices         how many offices wrote that it is out of the ordinary, if any did
                flights         up to three airports where the weather holds up flights: airport, name, average, longest and maybe least in minutes, why,
                                and way, whether that is for those to or from there. With least, average is only the middle of the two
                and if it is not only in the news, also
                peak            when it is at its most extreme. For fires, the end of the 24 hours that they were counted in
                day             of bad air that lasts for several days, the worst one, which value is for
                value, normal   for one cell of 1 degree at that place: the weather then, and what is normal. For fires, how many
                                detections one satellite had there in 24 hours, and for the air, the PM2.5 of a day
                record, year    the most extreme there around that date since the records start, and when that was
                since           the year when they start
                rate            how many events of that kind and at least that size there are in a year
                also            other kinds of unusual weather there at that time: {kind, value} of each
                models, checked which models agree, out of those that could be asked. Fires have neither, and for what is over both are empty
                name            that of the volcano
                For earthquakes value is the magnitude, and there are only peak, rate and
                depth, link     in km, and the report of GDACS
                alert           orange or red, if GDACS has one
unusual-work.json
                What this program needs the next time: what was found, the stories of the last day and a half, what news.py
                has to remember, what forecasters wrote, the delays of flights of the last three weeks, which news sites were found to be safe, and where the weather is such that the news about snow, heat and cold can be true.
"""
import base64
import concurrent.futures
import csv
import datetime as dt
import functools
import io
import json
import pathlib
import re
import sys
import time
import zlib

import numpy as np

import discussions
import flights
import news
import normals
import outlets
import past
import unusual
import update_geos
from normals import LAT, cell, coarse
from polyline import decode
from update_events import FIRMS, SATELLITES
from update_weather import FILE, SOURCES, UTC, get, read

EONET = 'https://eonet.gsfc.nasa.gov/api/v3/events?category=volcanoes&status=open'
# Every earthquake that GDACS has an alert for, the latest first. Orange and red ones are where people are likely to have been hurt.
QUAKES = 'https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH?eventlist=EQ&fromdate={}&todate={}&alertlevel=green;orange;red&pagesize=100&pagenumber={}'
ALERTS = {'orange': 40, 'red': 5}  # how many of them there are in a year, about
SHAPE = 1  # version of what it keeps of the days that are over, which cannot all be had again
VERSION = 4  # of the work file. Another one is not used
RULES = 3  # for what counts in the news and where it is. With another number the days that are over are read again
DAYS = 6  # to look at, today included
HOURS = 0, 6, 12, 18
SHOWN, ALONE = 20, 10  # how many events at most that were found here, and of the news alone
HARM = 5  # sites that have to report harm from a fire, bad air or a volcano for an event of the news alone
TOLD_OF = 6  # the same for what only forecasters write about
WERE, WERE_ALONE = 40, 30  # the same for those that are over
ENOUGH = 150  # seconds after the start to stop looking at the days that are over, and go on with those the next time
COMMON = 100  # an event is left out if there are more than so many of them in a year, after weighing where and when it is
TOGETHER = 500  # km between two kinds of weather that belong to the same event
FIRES, SMOKE = 200, 300  # km between two fires, and from a fire to the smoke, that are one event
CRATER = 25  # km from a volcano that erupts to the heat that is its own
BACK = dt.timedelta(days=4)  # what comes back at the same place sooner than this is the same event
OLD = dt.timedelta(hours=24)  # a run of GFS that is older is of no use, and nor is this program when it has not worked for so long
HOLD = dt.timedelta(hours=6)  # how long a fire stays when it is no longer found
STALE = dt.timedelta(hours=60)  # the same for GEOS-CF, which starts only once a day, and arrives late
HAZY = .15  # the least optical depth of dust or smoke that makes it the cause of bad air
NEAR, WIDE = 300, 700  # km from an event to the place of a story about it, and for those that cover more than what goes beyond the record
FELT = 1000  # the same for an earthquake, which many stories only place in the country
COVER = {'heat', 'warmth', 'cold', 'smoke', 'dust', 'air'}
MODELS = {'gfs': 'GFS', 'aigfs': 'AIGFS', 'geos-fp': 'GEOS-FP'}
# Which kinds in the news go with one in the forecast.
TOLD = {
    'heat': {'heat', 'drought'}, 'warmth': {'heat'}, 'cold': {'cold'}, 'rain': {'rain', 'flood', 'storm', 'slide'}, 'snow': {'snow', 'storm'},
    'wind': {'wind', 'storm', 'tornado'}, 'low': {'storm', 'wind', 'rain', 'flood', 'snow'}, 'high': set(),
    'fire': {'fire'}, 'volcano': {'volcano'}, 'smoke': {'air', 'fire'}, 'dust': {'air'}, 'air': {'air'}, 'quake': {'quake'},
}
# Which kinds in the news go on in each other from one day to the next.
FAMILIES = {'rain', 'flood', 'storm', 'slide', 'wind', 'tornado'}, {'storm', 'snow', 'cold'}, {'heat', 'warmth', 'drought'}, {'fire', 'air'}, *({kind} for kind in (*news.STRANGE, 'fog', 'volcano'))
# Which kinds can be one event, if their middles are not too far apart. Any two kinds of weather can too.
ONE = {'fire', 'smoke', 'air'}, {'volcano', 'smoke', 'dust', 'air'}, {'dust', 'wind', 'low'}
SORTS = {'smoke': 'air', 'dust': 'air', 'volcano': 'fire'}  # what is the same but for its cause
# What a model can hardly miss, so headlines alone are not enough for it, and within how many km of the stories it has to be.
CHECKED = {'snow': 150, 'heat': 150, 'cold': 150}
SURE = 12  # sites from which on snow counts even if the model has none. One publisher can have the same article in eight papers
WAIT = 3  # how often to try to get the weather of a day that is over before its news is read without
HOT = 27  # degrees, from which on it is called heat and not warmth
FLAKES = 5  # mm of water in a day, about 5 cm of snow, that somewhere there has to get before it is called heavy
FELL, SNOWY = 'APCP:surface', 'CSNOW:surface'
MOMENT = {'kelvin': 'TMP:2 m above ground', 'pressure': 'PRMSL:mean sea level', 'east': 'UGRD:10 m above ground', 'north': 'VGRD:10 m above ground'}


def failed(what, error):
    print(f'{what}: {error!r}', file=sys.stderr)


def iso(when):
    return f'{when:%Y-%m-%dT%H:%M:%SZ}'


def moment(text):
    return dt.datetime.fromisoformat(text.replace('Z', '+00:00'))


def midnight(day):
    return dt.datetime.combine(day, dt.time(), UTC)


def measures(kelvin, wind, pressure, rain):
    """What normals.py calls MEASURES, from the four hours of a day and what fell in it."""
    return {
        'warmest': kelvin.max(0) - 273.15, 'coldest': kelvin.min(0) - 273.15, 'wind': wind.max(0),
        'lowest': pressure.min(0) / 100 - 1000, 'highest': pressure.max(0) / 100 - 1000, 'rain': rain,
    }


def gfs(run, hour, wanted):
    """Some fields of one file of GFS, on the grid of 1 degree. wanted: a name, and over which hours or None, for each."""
    for source in SOURCES:
        url = source + FILE.format(run, hour)
        try:
            rows = [line.split(':') for line in get(url + '.idx').decode().splitlines()]
            starts = sorted({int(row[1]) for row in rows})
            found = []
            for name, hours in wanted:
                fits = lambda when: when.startswith(f'{hours} hour ') if hours else 'ave' not in when and 'acc' not in when
                start = next(int(row[1]) for row in rows if ':'.join(row[3:5]) == name and fits(row[5]))
                end = next(place for place in starts if place > start) - 1
                found.append(read(get(url, start, end), run + dt.timedelta(hours=hour)))
            return found
        except Exception as error:
            if source == SOURCES[-1]:
                raise
            failed(f'{url}, so trying the other copy', error)


def day_of_gfs(run, day):
    """The measures of one day in a run of GFS, and in earlier runs what was before it started. Also which of the four hours
    was the most extreme."""
    start = dt.datetime.combine(day, dt.time(), UTC)

    def at(hour):
        when = start + dt.timedelta(hours=hour)
        base = min(run, when)
        kelvin, pressure, east, north = gfs(base, (when - base) // dt.timedelta(hours=1), [(name, None) for name in MOMENT.values()])
        return coarse(kelvin), coarse(np.hypot(east, north)), coarse(pressure)

    def until(hour):
        when = start + dt.timedelta(hours=hour)
        base = min(run, when - dt.timedelta(hours=6))
        ahead = (when - base) // dt.timedelta(hours=1)
        fell, snowy = gfs(base, ahead, [(name, f'{ahead - 6}-{ahead}') for name in (FELL, SNOWY)])
        return coarse(fell), coarse(fell * snowy)

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        moments, falls = pool.map(at, HOURS), pool.map(until, [hour + 6 for hour in HOURS])
        kelvin, wind, pressure = (np.stack(some) for some in zip(*moments))
        rain, snow = (np.stack(some) for some in zip(*falls))
    found = measures(kelvin, wind, pressure, rain.sum(0)) | {'snow': snow.sum(0)}
    peaks = {
        'warmest': kelvin.argmax(0) * 6, 'coldest': kelvin.argmin(0) * 6, 'wind': wind.argmax(0) * 6, 'lowest': pressure.argmin(0) * 6,
        'highest': pressure.argmax(0) * 6, 'rain': rain.argmax(0) * 6 + 3, 'snow': snow.argmax(0) * 6 + 3,
    }
    return found | {'peaks': peaks}


def unpack(data, width, height, step, zero, parts, **_):
    """The numbers that pack() in update_weather.py has written."""
    flat = np.frombuffer(zlib.decompress(data), np.uint8).reshape(2, parts, height, width).astype(np.int32)
    folded = flat[0] + (flat[1] << 8)
    off = np.where(folded & 1, -(folded + 1) // 2, folded // 2)
    whole = np.zeros((parts, height + 1, width + 1), np.int32)
    for line in range(height + width - 1):  # each point needs those to its left and above it, so go from corner to corner
        rows = np.arange(max(0, line - width + 1), min(height, line + 1))
        columns = line - rows
        left, above, corner = whole[:, rows + 1, columns], whole[:, rows, columns + 1], whole[:, rows, columns]
        small, large = np.minimum(left, above), np.maximum(left, above)
        whole[:, rows + 1, columns + 1] = off[:, rows, columns] + np.where(corner >= large, small, np.where(corner <= small, large, left + above - corner))
    return whole[:, 1:, 1:] * step + zero


def degree(parts):
    """The mean for each cell of the grid of 1 degree, of fields from GEOS-FP."""
    rows, columns = cell(np.arange(1152) * 360 / 1152, 90 - np.arange(721)[:, None] / 4)
    places = (rows * 360 + columns).ravel()
    return [(np.bincount(places, part.ravel()) / np.bincount(places)).reshape(181, 360) for part in parts]


class Shown:
    """A forecast that the page has, to ask whether it agrees."""

    def __init__(self, folder, name):
        self.folder, self.name = folder / name, name
        self.index = json.loads((self.folder / 'index.json').read_text(encoding='utf-8'))
        self.run = moment(self.index['updated'])
        self.known = {}

    def field(self, name, when):
        """One field at one moment, on the grid of 1 degree. Raises an error if the page does not have it."""
        hour = (when - self.run) // dt.timedelta(hours=1)
        about = self.index['fields'][name]
        parts = unpack((self.folder / self.index['folder'] / f'{name}-{hour}.bin').read_bytes(), **about)
        if name == 'precipitation':
            rate = (2 ** (parts[0] / 10) - 1) / 10
            return coarse(rate), coarse(rate * (parts[1] == 2))
        if 'log' in about:  # the scale of amount() in update_weather.py
            parts = (2 ** (parts / 10) - 1) * about['log']
        if name == 'haze':
            return degree(parts)
        one = np.hypot(*parts) if name == 'wind' else parts[0]
        if one.shape[1] == 720:  # half a degree
            around = np.pad(np.pad(one, ((0, 0), (1, 1)), 'wrap'), ((1, 1), (0, 0)), 'edge')
            return sum(weight * around[1 + y:362 + y, 1 + x:721 + x] for y, x, weight in ((0, 0, .25), (0, 1, .125), (0, -1, .125), (1, 0, .125), (-1, 0, .125), (1, 1, .0625), (1, -1, .0625), (-1, 1, .0625), (-1, -1, .0625)))[::2, ::2]
        return coarse(one)

    def measure(self, measure, day):
        """One measure of one day, or None if the forecast does not have all of it."""
        if (measure, day) not in self.known:
            start = dt.datetime.combine(day, dt.time(), UTC)
            at = lambda name, hours: np.stack([self.field(name, start + dt.timedelta(hours=hour)) for hour in hours])
            try:
                if measure in ('rain', 'snow'):
                    value = at('precipitation', range(3, 25, 3)).sum(0)[1 if measure == 'snow' else 0] * 3
                elif measure == 'wind':
                    value = at('wind', HOURS).max(0)
                elif measure in ('warmest', 'coldest'):
                    value = at('temperature', HOURS)
                    value = value.max(0) if measure == 'warmest' else value.min(0)
                else:
                    value = at('pressure', HOURS) - 1000
                    value = value.max(0) if measure == 'highest' else value.min(0)
                if self.name == 'aigfs':  # it has learned from what GFS starts with
                    value = normals.correct(measure, day, value)
            except (OSError, KeyError):
                value = None
            self.known[measure, day] = value
        return self.known[measure, day]


def tell(kind, event, days, fields):
    """What there is to say about an event from over_days(), the number of its worst day, and its cells on that day. fields: the values, what
    is normal, the records and their years, for each day."""
    about = unusual.KINDS[kind]
    number, worst = max(event, key=lambda one: one[1]['size'])
    row, column, (value, mean, most, year) = worst['row'], worst['column'], fields[number]
    rate, here = unusual.rate(kind, worst['size']), normals.places()
    cells = np.array(sorted(worst['cells']))
    offset = 1000 if about['measure'] in ('lowest', 'highest') else 0
    alone = 1 + 3 * np.exp(-here['people'][row, column] / 50) if about['measure'] not in normals.WEATHER else 1 if here['land'][row, column] >= 50 else 1.5
    return {
        'kind': kind, 'at': [int((column + 180) % 360 - 180), int(LAT[row])], 'where': normals.where(row, column),
        'from': iso(dt.datetime.combine(days[event[0][0]], dt.time(), UTC)), 'until': iso(dt.datetime.combine(days[event[-1][0]] + dt.timedelta(days=1), dt.time(), UTC)),
        'value': round(float(value[row, column]) + offset, 1), 'normal': round(float(mean[row, column]) + offset, 1), 'record': round(float(most[row, column]) + offset, 1),
        'year': int(year[row, column]), 'since': normals.since(about['measure']), 'rate': float(f'{rate:.2g}'),
        'rank': float(rate / about['weight'] * alone * (1 if abs(LAT[row]) < 66 else 2.5) * (1 + .15 * number)),
        'spots': [[int((c % 360 + 180) % 360 - 180), int(LAT[c // 360])] for c in cells[np.linspace(0, len(cells) - 1, min(len(cells), 60)).astype(int)]],
    }, number, np.divmod(cells, 360)


def possible(days, weather):
    """For each kind in CHECKED, the cells where the weather is like that on any of the days, packed into a text: enough snow, or at least
    half of the way from normal to the record. And those that are hot."""
    fields = {kind: np.zeros((181, 360), bool) for kind in (*CHECKED, 'hot')}
    for day, values in zip(days, weather):
        fields['snow'] |= values['snow'] >= FLAKES
        for kind, measure, sign in (('heat', 'warmest', 1), ('cold', 'coldest', -1)):
            value, (mean, most, _) = normals.correct(measure, day, values[measure]), normals.normal(measure, day)
            fields[kind] |= sign * value >= sign * (mean + most) / 2
        fields['hot'] |= normals.correct('warmest', day, values['warmest']) >= HOT
    return {kind: base64.b64encode(zlib.compress(np.packbits(field).tobytes())).decode() for kind, field in fields.items()}


def there(what, spots, seen, far):
    """Whether a field from possible() has something within so many km of some places."""
    cells = np.stack(np.meshgrid(np.arange(360), 90 - np.arange(181)), -1).reshape(-1, 2)
    field = np.unpackbits(np.frombuffer(zlib.decompress(base64.b64decode(seen[what])), np.uint8))[:len(cells)]
    return field[np.min([news.apart(spot, cells) for spot in spots], 0) < far].any()


def true(stories, seen):
    """Those of some stories near each other that count, and as what, after a look at what the weather there was like. Snow, heat and cold that
    the model does not have do not count, only what else a story is about. Something is going on, though, where the snow did something, or where very
    many sites have it, because models miss some of it in the mountains. That is a storm
    then, with the mark instead.
    seen: from possible(), or empty if there is nothing to compare with yet."""
    spots = {tuple(story['place']) for story in stories}
    missing = {kind for kind in CHECKED if kind in seen and any(kind in story['kinds'] for story in stories) and not there(kind, spots, seen, CHECKED[kind])}
    many = len({story['site'] for story in stories if 'snow' in story['kinds']}) >= SURE
    found = []
    for story in stories:
        kinds = [kind for kind in story['kinds'] if kind not in missing]
        if kinds:
            found.append(story | {'kinds': kinds})
        elif 'snow' in story['kinds'] and (many or story.get('did')):
            found.append(story | {'kinds': ['storm'], 'instead': True})
    return found


def forecast(run, folder, now, work):
    """The unusual weather in a run of GFS."""
    first = now.date()
    days = [first + dt.timedelta(days=ahead) for ahead in range(-1, DAYS)]
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        weather = list(pool.map(lambda day: day_of_gfs(run, day), days))
    work['possible'] = possible(days[:3], weather[:3])  # from yesterday to tomorrow, like the news
    days, weather = days[1:], weather[1:]
    others = []
    for name in MODELS:
        if name != 'gfs':
            try:
                others.append(Shown(folder, name))
            except (OSError, ValueError, KeyError) as error:
                failed(f'no {name} to compare with', error)
    return weather_events(days, weather, others)


def weather_events(days, weather, others=()):
    """The unusual weather of some days that follow each other, from day_of_gfs() for each. others: models to ask whether they agree."""
    found = []
    for kind, about in unusual.KINDS.items():
        measure = about['measure']
        if measure not in normals.WEATHER:
            continue
        amount = lambda values: unusual.fluid(values['rain'], values['snow']) if kind == 'rain' else values[measure]
        fields = [(normals.correct(measure, day, amount(values)), *normals.normal(measure, day)) for day, values in zip(days, weather)]
        for event in unusual.over_days([unusual.on_day(kind, value, mean, most) for value, mean, most, _ in fields]):
            told, number, cells = tell(kind, event, days, fields)
            agree, asked = ['GFS'], ['GFS']
            for model in others:
                theirs = model.measure(measure, days[number])
                if theirs is not None:
                    asked.append(MODELS[model.name])
                    if unusual.beyond(kind, theirs, *fields[number][1:3])[1][cells].max() >= .9:  # nearly as far as the record is enough
                        agree.append(MODELS[model.name])
            peak = weather[number]['peaks'][measure][cell(*told['at'])]
            found.append(told | {
                'peak': iso(dt.datetime.combine(days[number], dt.time(), UTC) + dt.timedelta(hours=int(peak))), 'models': agree, 'checked': asked,
                'rank': told['rank'] * (1.4 if len(agree) == 1 < len(asked) else 1),
            })
    return found


def fire_events(lon, lat, count, start, volcanoes):
    """Where far more burnt than ever around the date, in the 24 hours from start. count: how many detections one satellite had at each place."""
    day = (start + OLD / 2).date()
    rows, columns = cell(lon, lat)
    values = np.bincount(rows * 360 + columns, count, 181 * 360).reshape(181, 360)
    fields, found = [(values, *normals.normal('fires', day))], []
    for event in unusual.on_day('fire', *fields[0][:3]):
        told = tell('fire', [(0, event)], [day], fields)[0]
        here = (rows == event['row']) & (columns == event['column'])
        near, which = np.unique(np.rint(np.stack([lon[here], lat[here]]) * 10), axis=1, return_inverse=True)
        thick = which.ravel() == np.bincount(which.ravel(), count[here]).argmax()  # the 0.1° with the most of it
        at = [round(float(some[here][thick].mean()), 2) for some in (lon, lat)]
        told |= {'at': at, 'from': iso(start), 'peak': iso(start + OLD), 'until': iso(start + OLD)}
        away = news.apart(at, [volcano['at'] for volcano in volcanoes])
        found.append(told | ({'kind': 'volcano', 'name': volcanoes[away.argmin()]['name']} if len(away) and away.min() < CRATER else {}))
    return found


def fires(folder, volcanoes, before):
    """The unusual fires among those that the page has. before: the events of the last time."""
    seen = load(folder / 'fires.json')
    updated, (lon, lat), count = moment(seen['updated']), decode(seen['at'], 100), np.array(seen['detections']) / seen['satellites']
    found = [event | {'until': iso(updated + OLD)} for event in fire_events(lon, lat, count, updated - OLD, volcanoes)]
    # What a satellite sees arrives hours later. So once a day, for some hours, the last pass over a place in the daytime is too old to
    # be counted, and the next one is not there yet. Until then, what was found before is the better count.
    for old in before:
        if updated - moment(old['peak']) < HOLD:
            same = [new for new in found if news.apart(old['at'], [new['at'], *new['spots']]).min() < FIRES]
            if all(old['rank'] < new['rank'] for new in same):
                found = [new for new in found if new not in same] + [old]
    return found


def fires_of_week(volcanoes):
    """A function that finds the unusual fires of one of the last days. NASA FIRMS only gives those of a week without a key."""
    @functools.cache
    def week():
        found = {}
        for satellite in SATELLITES:
            for row in csv.DictReader(io.StringIO(get(FIRMS + satellite.replace('24h', '7d')).decode())):
                if row['confidence'].lower() not in ('l', 'low'):
                    found.setdefault(row['acq_date'], []).append((float(row['longitude']), float(row['latitude'])))
        return found

    def find(day):
        first = min(week())
        if str(day) <= first:  # nothing can be said about it, now or later, and of the first day only a part is there
            return []
        lon, lat = np.array(week()[str(day)]).T
        return fire_events(lon, lat, np.full(len(lon), 1 / len(SATELLITES)), midnight(day), volcanoes)
    return find


def erupting():
    """The volcanoes that NASA EONET has as active now, from the weekly reports of the Smithsonian Institution."""
    return [{'name': ' '.join(event['title'].split()), 'at': event['geometry'][-1]['coordinates'][:2]} for event in json.loads(news.ask(EONET))['events'] if event['geometry'][-1]['type'] == 'Point']


def cause(sky, cells, times):
    """The kind of an event of bad air, by what GEOS-FP has in the sky there at those times, as far as it has them."""
    found = []
    for when in times if sky else ():
        try:
            found.append([part[cells].mean() for part in sky.field('haze', when)])
        except (OSError, KeyError):  # it starts later, or does not go on for as long
            pass
    dust, smoke = np.mean(found, 0) if found else (0, 0)
    return 'air' if max(dust, smoke) < HAZY else 'dust' if dust > smoke else 'smoke'


def air(folder, now):
    """Where the air will be worse than ever around the date, in the run of GEOS-CF that the page has."""
    model, first = Shown(folder, 'geos-cf'), now.date()
    days, moments = [], []
    for day in (first + dt.timedelta(days=ahead) for ahead in range(DAYS)):
        times = [midnight(day) + dt.timedelta(hours=hour) for hour in HOURS]
        start = model.run + dt.timedelta(hours=model.index['hours'][0])
        times = [when if when >= start else when + dt.timedelta(days=1) for when in times]  # on the day it starts, take the first hours from the next day
        if max(times) > model.run + dt.timedelta(hours=model.index['hours'][-1]):
            break
        days.append(day)
        moments.append((times, np.stack([model.field('pm25', when) for when in times])))
    try:
        sky = Shown(folder, 'geos-fp')
    except (OSError, ValueError, KeyError) as error:
        failed('no dust and smoke to compare with', error)
        sky = None
    return air_events(days, moments, sky)


def air_events(days, moments, sky):
    """The unusually bad air of some days that follow each other. moments: four times of each day, and the PM2.5 at those. sky: where to ask for dust and smoke."""
    fields, found = [(four.mean(0), *normals.normal('particles', day)) for day, (_, four) in zip(days, moments)], []
    for event in unusual.over_days([unusual.on_day('air', *some[:3]) for some in fields]):
        told, number, cells = tell('air', event, days, fields)
        times, four = moments[number]
        found.append(
            told | {'kind': cause(sky, cells, times), 'peak': iso(times[four.argmax(0)[cell(*told['at'])]]), 'models': ['GEOS-CF'], 'checked': ['GEOS-CF']}
            | ({'day': str(days[number])} if len({one[0] for one in event}) > 1 else {})
        )
    return found


class Server:
    """A run of one of NASA's models on its server, for a day that the page has no more."""

    def __init__(self, name, run):
        self.model, self.run = update_geos.MODELS[name], run

    def field(self, name, when):
        """The same as in Shown."""
        about = self.model['fields'][name]
        with update_geos.opened(self.model, self.run, (when - self.run) // dt.timedelta(hours=1), self.model['width']) as file:
            parts = [np.roll(update_geos.numbers(file, part, about['unit']), self.model['width'] // 2, 1) for part in about['from']]
        return degree(parts) if name == 'haze' else coarse(parts[0])


def air_of(day):
    """The unusually bad air of a day that is over, in the run of GEOS-CF that started on the day before."""
    start = midnight(day)
    model, times = Server('geos-cf', start - dt.timedelta(hours=15)), [start + dt.timedelta(hours=hour) for hour in HOURS]
    return air_events([day], [(times, np.stack([model.field('pm25', when) for when in times]))], Server('geos-fp', start - dt.timedelta(hours=12)))


def weather_of(day, there):
    """The unusual weather of a day that is over, as GFS had it at the time: from what it started with, and what fell in its first six hours.
    there: what is kept of that day, which also gets what the news can be compared with."""
    before = day - dt.timedelta(days=1)  # which the news of the day is about too
    weather = [day_of_gfs(midnight(one) + OLD, one) for one in (before, day)]
    there['possible'] = possible([before, day], weather)
    return [event | {'models': [], 'checked': []} for event in weather_events([day], weather[1:])]


def quakes(now, known):
    """The earthquakes of the last three weeks, from GDACS. known: those of before, by their number, or nothing at the first time. The
    weaker ones only get a circle if they are in the news a lot."""
    first = now - dt.timedelta(days=past.DAYS)
    found = {number: event for number, event in known.items() if moment(event['peak']) > first}
    for page in range(1, 9):
        text = get(QUAKES.format(first.date(), now.date() + dt.timedelta(days=1), page))
        rows = json.loads(text)['features'] if text else []
        for row in rows:
            about, (lon, lat) = row['properties'], row['geometry']['coordinates']
            magnitude, when, alert = about['severitydata']['severity'], moment(about['fromdate'] + 'Z'), about['alertlevel'].lower()
            found.pop(str(about['eventid']), None)  # it may have got another strength
            if alert == 'green' and magnitude < 5 or when <= first:
                continue
            rate, (row, column) = 10 ** (8 - .975 * magnitude), cell(lon, lat)
            people = normals.places()['people'][row, column]
            depth = re.search(r'Depth: ?([\d.]+)', about['severitydata']['severitytext'])
            found[str(about['eventid'])] = {
                'kind': 'quake', 'at': [round(lon, 2), round(lat, 2)], 'where': normals.where(row, column), 'from': iso(when), 'peak': iso(when), 'until': iso(when + OLD),
                'value': round(magnitude, 1), 'rate': float(f'{rate:.2g}'), 'link': about['url']['report'], 'spots': [],
                'rank': float(min(rate, ALERTS[alert])) if alert in ALERTS else float(rate * (1 + 3 * np.exp(-people / 50))),
            } | ({'depth': round(float(depth[1]))} if depth else {}) | ({'alert': alert} if alert in ALERTS else {})
        if not rows or min(moment(row['properties']['fromdate'] + 'Z') for row in rows) < (now - OLD * 3 if known else first):
            break
    return found


def one_event(event, other):
    """Whether two events are to be told as one."""
    kinds = {event['kind'], other['kind']}
    if 'quake' in kinds:  # the weaker ones that follow
        return len(kinds) == 1 and news.apart(event['at'], [other['at']])[0] < FIRES
    if kinds <= {'fire', 'volcano'}:
        return len(kinds) == 1 and news.apart(event['at'], [other['at'], *other['spots']]).min() < FIRES
    if kinds <= set(unusual.KINDS) - {'fire', 'air'} or kinds <= {'air', 'smoke', 'dust'}:
        return news.apart(event['at'], [other['at'], *other['spots']]).min() < TOGETHER
    return any(kinds <= some for some in ONE) and news.apart(event['at'], [other['at']])[0] < SMOKE


def sort(event):
    return SORTS.get(event['kind'], event['kind'])


def together(events):
    """One event where there are several kinds of unusual weather at the same place and time: the most unusual, which then
    also has the others."""
    chosen = []
    for event in sorted(events, key=lambda event: event['rank']):
        for number, other in enumerate(chosen):
            if one_event(event, other):
                if sort(event) == sort(other):  # it comes back, or goes on beside it, so tell of the worst only, if it is not much later
                    if max(event['from'], other['from']) < iso(min(moment(event['until']), moment(other['until'])) + (OLD * 21 if event['kind'] == 'quake' else BACK)):
                        break
                    continue
                if abs(moment(event['peak']) - moment(other['peak'])) <= dt.timedelta(hours=36):
                    if {event['kind'], other['kind']} == {'heat', 'warmth'}:  # one warm spell, and where it is hot counts
                        if event['kind'] == 'heat':
                            chosen[number] = event | {'also': other['also'], 'rank': other['rank']}
                    elif event['kind'] not in [one['kind'] for one in other['also']]:
                        other['also'].append({'kind': event['kind'], 'value': event['value']})
                    break
        else:
            chosen.append(event | {'also': []})
    return chosen


def headlines(stories, kind=None):
    """The three to show: in English if there are any, each different from the others, those about a kind before the rest, and the latest first."""
    chosen, seen, sites = [], set(), set()
    for story in sorted(sorted(stories, key=lambda s: s['at'], reverse=True), key=lambda s: (not s['english'], kind not in s['kinds'])):
        if news.same(story['title']) not in seen and story['site'] not in sites and len(chosen) < 3:
            seen.add(news.same(story['title']))
            sites.add(story['site'])
            chosen.append({key: story[key] for key in ('title', 'site', 'url', 'at', 'english', 'kinds')})
    return chosen


def did(stories):
    """What the weather did, by at least a quarter of the headlines, what most have first: power, travel or crash."""
    count = {effect: sum(effect in story.get('did', ()) for story in stories) for effect in ('power', 'travel', 'crash')}
    return [effect for effect in sorted(count, key=count.get, reverse=True) if count[effect] >= max(2, len(stories) / 4)]


def summary(group, seen):
    """What to keep of the stories that belong together, or None if none of them counts. seen: see true().
    kind: what to call the event, which is what most are about. sites: on how many sites something out of the ordinary is in the title."""
    middle = news.middle(group)
    near = true([story for story in group if news.apart(story['place'], [middle])[0] < news.FAR], seen)  # a group can reach further than that
    if not near:
        return None
    east, north = news.middle(near)
    kinds, effects, odd, spots = news.common(near), did(near), [story for story in near if story['unusual']], sorted({tuple(story['place']) for story in near})
    plain = [story for story in near if 'instead' not in story]
    if plain and kinds[0] == 'storm':  # which the snow alone does not make of a flood that is in as many headlines
        first = news.common(plain)[0]
        if sum(first in story['kinds'] for story in plain) >= len(near) - len(plain):
            kinds = [first, *(kind for kind in kinds if kind != first)]
    return {
        'kind': 'warmth' if kinds[0] == 'heat' and 'hot' in seen and not there('hot', spots, seen, CHECKED['heat']) else kinds[0], 'kinds': kinds, 'did': effects,
        'led': bool(effects) and sum(effects[0] in story.get('did', ()) for story in near) >= len(near) / 2,  # that is what it is mostly about
        'at': [east, north], 'where': next((story['where'] for story in near if story['place'] == [east, north] and story['where']), None) or normals.where(round(90 - north), round(east) % 360),
        'spots': [list(spot) for spot in spots[:20]], 'from': min(story['at'] for story in near), 'until': max(story['at'] for story in near),
        'news': headlines(near, kinds[0]), 'reports': news.spread(near), 'sites': news.spread(odd) if odd else 0,
    }


def in_news(there):
    """The groups of stories of a day that is over, or those from before the rules changed, until it has been read again. there: what is kept of that day."""
    return next((there[source] for source in ('news', 'before') if isinstance(there.get(source), list)), [])


def news_of(day, there):
    """The groups of stories of a day that is over. there: what is kept of that day, which has the weather already, unless that cannot be had."""
    if 'possible' not in there and there.get('forecast', 0) < WAIT:
        raise ValueError('the weather of that day comes first')
    seen = there.get('possible') or possible([], [])  # which is no snow, heat or cold anywhere
    groups = filter(None, (summary(group, seen) for group in news.groups(news.of_day(day))))
    there.pop('before', None)
    return [group | {'rank': 1 / group['reports']} for group in groups if group['reports'] >= min(3, news.FEW.get(group['kind'], 3))]


def identify(events, before):
    """Give each event its id: that of the same one in the last file, so that whoever is reading about it can go on, or a new one."""
    left = list(before)
    has = lambda event: {sort(one) for one in event.get('also', ())}
    alike = lambda event, old: sort(old) == sort(event)
    turned = lambda event, old: sort(old) in has(event) or sort(event) in has(old)  # another of its kinds is now the most unusual
    for fits in (alike, turned):
        for event in (event for event in events if 'id' not in event):
            same = [
                old for old in left if fits(event, old) and ('value' in old) == ('value' in event) and old['from'] < event['until'] and event['from'] < old['until']
                and news.apart(event['at'], [old['at']])[0] < TOGETHER
            ]
            if same:
                closest = min(same, key=lambda old: news.apart(event['at'], [old['at']])[0])
                left.remove(closest)
                event['id'] = closest['id']
    for event in events:
        if 'id' not in event:
            taken = {one['id'] for one in [*events, *before] if 'id' in one}
            plain = f"{event['kind']}{event['at'][0]:+.0f}{event['at'][1]:+.0f}"
            event['id'] = next(one for one in (plain, *(f'{plain}-{number}' for number in range(2, 99))) if one not in taken)
    return events


def enough(group):
    """Whether enough sites have something to make it an event by itself. For a fire, bad air or a volcano it may also be that it does harm, but on more sites.
    An earthquake that GDACS does not have near there is an old one."""
    return group['kind'] != 'quake' and (group['sites'] >= news.FEW.get(group['kind'], news.MANY) or group['kind'] in news.HARMFUL and group['reports'] >= HARM)


def weight(group):
    """In how many times as many sites something is as it takes. Storms are on more sites than whales, but that does not make them more unusual."""
    return group['reports'] / news.FEW.get(group['kind'], news.MANY)


def within(event):
    """How far from an event a story about it can be."""
    return FELT if event['kind'] == 'quake' else WIDE if event['kind'] in COVER else NEAR


def known_on(there):
    """The events of a day that is over, as far as they have been found, for the forecasters' words about them. there: what is kept of that day."""
    return (there['forecast'] if isinstance(there.get('forecast'), list) else []) + in_news(there)


def spoken(work):
    """What forecasters wrote lately."""
    return list(discussions.still(one for found in work.get('said', {}).get('offices', {}).values() for one in found))


def quoted(event, written):
    """An event with the best that a forecaster wrote about it, if there is anything, and on how many offices wrote that it is out of the ordinary."""
    said, offices = discussions.quote(event, written) or (None, 0)
    return event | {'said': said, 'offices': offices}


def join(events, stories, now, seen, written):
    """Give the events their headlines and what forecasters wrote, and make events of what else is in the news a lot, or what only
    forecasters write about. seen: from possible(). written: from discussions.py."""
    left, whole = list(stories), []
    for event in events:
        near = [s for s in left if TOLD[event['kind']] & set(s['kinds']) and news.apart(s['place'], [event['at'], *event['spots']]).min() < within(event)]
        if moment(event['from']) - now > dt.timedelta(days=2):
            near = []  # what is in the news now is something else
        left = [s for s in left if not any(s is one for one in near)]
        reports, event = news.spread(near) if near else 0, quoted(event, written)
        if event['rank'] <= COMMON * (1 + reports + event['offices']):  # what is in the news, or what forecasters call rare, is worth more
            whole.append(event | {'news': headlines(near), 'reports': reports, 'did': did(near)})
    whole.sort(key=lambda event: event['rank'] / (1 + event['reports'] + event['offices']))
    alone = filter(None, (summary(group, seen) for group in news.groups(left)))
    alone = [group | {'until': iso(moment(group['until']) + news.FRESH)} for group in alone if now - moment(group['until']) < news.FRESH]
    alone = [quoted(group, written) for group in sorted(filter(enough, alone), key=weight, reverse=True)[:ALONE]]
    whole = whole[:SHOWN] + alone
    return whole + placed(discussions.alone(written, whole, now)[:TOLD_OF])


def placed(events):
    """The events, with where they are in words also for those that have only a position."""
    return [event if 'where' in event else event | {'where': normals.where(*cell(*event['at']))} for event in events]


def bygone(work, now, current):
    """The events of the last three weeks that are over, the most unusual first. Those that still go on are left out, and the ones in current then say since when."""
    alike = lambda event, other: sort(event) == sort(other)
    family = lambda group, other: any({group['kind'], other['kind']} <= some for some in FAMILIES) and (
        group['kind'] not in news.STRANGE or news.apart(group['at'], [other['at']])[0] < past.NEAR  # or two mines in the same part of a country would be one
    )
    known = lambda source, day: isinstance(work['past'].get(str(day.date()), {}).get(source), list)
    found = [event for source in ('forecast', 'air', 'fires') for event in past.follow(work['past'], source, alike)]
    # What ended only now, until the day has been looked at again.
    ended = [(source, event) for some in (work['found'], work['ended']) for source, events in some.items() for event in events if moment(event['until']) <= now]
    found += [event for source, event in ended if not known(source, moment(event['until']) - dt.timedelta(seconds=1))]
    events = together([event for event in [*found, *work['quakes'].values()] if moment(event['until']) <= now])
    groups, whole = [], []
    for there in work['past'].values():
        groups += in_news(there)
    for event in events:
        start, end, about = event['from'], iso(moment(event['until']) + dt.timedelta(days=1)), TOLD[event['kind']]
        near = [group for group in groups if about & {group['kind'], group['kinds'][0]} and group['until'] >= start and group['from'] <= end and past.near(group, event, within(event))]
        reports = max((group['reports'] for group in near), default=0)
        if event['rank'] <= COMMON * (1 + reports):
            groups = [group for group in groups if not any(group is one for one in near)]
            told = [effect for group in near for effect in group['did']]
            whole.append(event | {'news': headlines([story for group in near for story in group['news'] if about & set(story['kinds'])]), 'reports': reports, 'did': sorted(set(told), key=told.index)})
    whole.sort(key=lambda event: ('alert' not in event, event['rank'] / (1 + event['reports'])))  # the quakes that did harm are never left out
    days = {}
    for group in groups:
        days.setdefault(group['from'][:10], {}).setdefault('news', []).append(group)
    alone = sorted((group for group in past.follow(days, 'news', family, news.FAR, 2) if enough(group)), key=weight, reverse=True)

    def goes_on(event):
        """Whether an event is the beginning of one in current, which then starts with it."""
        for one in current:
            if (
                alike(event, one) and event['kind'] != 'quake' and moment(one['from']) <= now and ('value' in event) == ('value' in one) and event['until'] >= iso(moment(one['from']) - HOLD)
                and past.near(one, event, TOGETHER) and ('value' in event or event['reports'] <= 2 * one['reports'])  # or else the bigger news would be gone
            ):
                one['from'] = min(one['from'], event['from'])
                return True
        return False

    written = spoken(work) + work.get('said', {}).get('old', []) + list(discussions.still(one for there in work['past'].values() if isinstance(there.get('said'), list) for one in there['said']))
    over = [quoted(event, written) for event in [event for event in whole if not goes_on(event)][:WERE] + [event for event in alone if not goes_on(event)][:WERE_ALONE]]
    return placed(flights.add(over, work.get('flights', []), lambda one: moment(one['until']) <= now and not any(flights.blamed(event, one) for event in current)))


def readable(what):
    """The same with all texts in it as outlets.clean() leaves them."""
    if isinstance(what, dict):
        return {key: readable(value) for key, value in what.items()}
    return [readable(value) for value in what] if isinstance(what, list) else outlets.clean(what) if isinstance(what, str) else what


def reliable(stories):
    """Those of some stories that are on a site of outlets.txt, by what it says now."""
    return [story | {'url': url, 'site': site} for story in stories for url, site in [outlets.article(story['url'])] if site]


def shown(event, checks):
    """An event without what only this program needs. A headline from a site that is not safe any more is left out, and one from a site
    that nobody could say this about in the last two days has no link."""
    event = {key: value for key, value in event.items() if key not in ('rank', 'spots', 'kinds', 'sites') and (value or key not in ('did', 'led', 'also', 'said', 'offices'))}
    event['news'] = [
        {key: value for key, value in story.items() if key not in ('english', 'kinds') and (key != 'url' or checks.fine(value))} for story in event['news'] if not checks.bad(story['url'])
    ]
    return readable(event)


def likely(events):
    """Those that may be worth a circle, if there is enough in the news about them."""
    return [event | {'spots': event['spots'][::5]} for event in events if event['rank'] <= COMMON * 10]


def load(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def main(folder):
    folder, now = pathlib.Path(folder), dt.datetime.now(UTC)
    began, work, before = time.monotonic(), load(folder / 'unusual-work.json'), load(folder / 'unusual.json')
    before = before.get('events', []) + before.get('past', [])
    if work.get('version') != VERSION:
        work = {'version': VERSION, 'found': {}, 'basis': {}, 'done': {}, 'volcanoes': [], 'ended': {}, 'quakes': {}, 'stories': [], 'news': {}, 'past': work.get('past', {}) if work.get('shape') == SHAPE else {}, 'shape': SHAPE}

    if work.get('outlets') != f'{outlets.EDITION}-{RULES}':  # another list of news sites, or other rules, so the days that are over have to be read again
        same, work['outlets'] = str(work.get('outlets')).startswith(f'{outlets.EDITION}-'), f'{outlets.EDITION}-{RULES}'
        for there in work['past'].values():
            old = in_news(there)
            there.pop('news', None)
            there.pop('before', None)
            if same and old:  # which stay until then, but not if a site may be the reason
                there['before'] = old
    # The work file comes from the public site, so what is in it has to pass again each time.
    work['stories'] = reliable(work['stories'])
    for there in work['past'].values():
        for group in in_news(there):
            group['news'] = reliable(group['news'])
    checks = outlets.Checks(work.setdefault('checks', {}), now)

    def write(name, what):
        (folder / name).write_bytes(json.dumps(what, ensure_ascii=False, separators=(',', ':')).encode('utf-8', 'replace'))

    def save():
        now_or_soon = join(together(event for event in [*(event for some in work['found'].values() for event in some), *work['quakes'].values()] if moment(event['until']) > now), work['stories'], now, work.get('possible', {}), spoken(work))
        now_or_soon = placed(flights.add(now_or_soon, work.get('flights', []), lambda one: moment(one['until']) > now))
        over = bygone(work, now, now_or_soon)
        checks.look(story['url'] for event in now_or_soon + over for story in event['news'])
        events = [shown(event, checks) for event in now_or_soon + over]
        identify(events, before)
        looked = [work['done'][what] for what in ('forecast', 'fires', 'air') if what in work['done']]
        if looked:
            write('unusual.json', {'updated': max(looked), 'since': normals.FIRST, 'events': events[:len(now_or_soon)], 'past': events[len(now_or_soon):]})
        write('unusual-work.json', work)
        return events

    def look(what, updated, old, basis, find):
        """Find events again if there is something new to look at, but not in something old. If that goes wrong, those of before stay."""
        try:
            if not updated or now - moment(updated) > old:
                raise ValueError(f'what there is to look at is from {updated}')
            if work['basis'].get(what) != basis:
                found, ended = find(), work['ended'].get(what, []) + work['found'].get(what, [])
                work['ended'][what] = [event for event in ended if now - 2 * OLD < moment(event['until']) <= now]
                work['found'][what], work['basis'][what] = found, basis
            work['done'][what] = iso(now)
        except Exception as error:
            failed(what, error)

    # The news first, because that has a limit to how long it takes. If the forecast then takes too long, at least that is there.
    work['stories'] = [s for s in work['stories'] if now - moment(s['at']) < news.KEEP]
    try:
        new = news.read(now, work['news'])
        if new is not None:
            work['done']['news'] = iso(now)
            known = {s['url'] for s in work['stories']}
            for one in new:
                if one['url'] not in known:
                    known.add(one['url'])
                    work['stories'].append(one)
    except Exception as error:  # whatever went wrong, the rest is still worth something
        failed('the news', error)
    save()
    try:
        work['volcanoes'] = erupting()
    except Exception as error:
        failed('the volcanoes', error)
    try:
        work['quakes'] = quakes(now, work['quakes'])
    except Exception as error:
        failed('the earthquakes', error)
    try:
        work['flights'] = flights.read(now, work.get('flights', []))
    except Exception as error:  # not worth an alarm: they may not want to be asked by GitHub
        print(f'the delays of flights: {error!r}', file=sys.stderr)
    runs = {model: load(folder / model / 'index.json').get('updated') for model in (*MODELS, 'geos-cf')}
    today, burning = str(now.date()), load(folder / 'fires.json').get('updated')
    look('fires', burning, OLD, burning, lambda: fires(folder, work['volcanoes'], work['found'].get('fires', [])))
    look('air', runs['geos-cf'], STALE, [today, runs['geos-cf'], runs['geos-fp']], lambda: air(folder, now))
    save()
    look('forecast', runs['gfs'], OLD, [today, *(runs[model] for model in MODELS)], lambda: forecast(moment(runs['gfs']), folder, now, work))
    save()
    try:
        told = [event for event in load(folder / 'unusual.json').get('events', []) if 'value' not in event and event['reports']]  # those of the news, as they were just saved
        discussions.read(now, work.setdefault('said', {}), [event for some in work['found'].values() for event in some] + told)
    except Exception as error:
        failed('what forecasters write', error)
    save()
    fires_of = fires_of_week(work['volcanoes'])
    past.fill(work['past'], now, {  # what the first two need is there before the day is over
        'forecast': (0, lambda day: likely(weather_of(day, work['past'][str(day)]))), 'air': (0, lambda day: likely(air_of(day))),
        'fires': (6, lambda day: likely(fires_of(day))), 'news': (1, lambda day: news_of(day, work['past'][str(day)])), 'said': (1, lambda day: discussions.of_day(day, known_on(work['past'][str(day)]))),
    }, began + ENOUGH, lambda: write('unusual-work.json', work))
    events = save()
    print(f"{len(events)} events, {len(work['stories'])} stories, {len(work['news'].get('missed', []))} lists still to read, from {work['basis']}")
    late = [what for what in ('forecast', 'fires', 'air', 'news') if what not in work['done'] or now - moment(work['done'][what]) > OLD]
    if checks.late():
        late.append('lists of unsafe sites')
    if late:
        sys.exit(f"nothing from the {' and the '.join(late)} for a day or more")


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
