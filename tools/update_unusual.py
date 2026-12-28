#!/usr/bin/env python3
"""Look for unusual weather, fires and bad air, in the forecasts, from space and in the news, for the red circles on the globe.

    pip install -r tools/requirements.txt
    python3 tools/update_unusual.py site/data

Needs no keys. The forecast is that of GFS, of the same run as the one the page has, for today and the days after. It is
compared with what the weather has been at each place around that date since 1997: see normals.py and unusual.py. The
other forecasts that the page has are asked whether they agree. The fires are what the page has of the last 24 hours, and
the air is what GEOS-CF expects of it, the forecast of the page. Those records start in 2012 and in 2018. The news is from
GDELT: see news.py. If one of these fails, what was known from it stays while it is still true. If that goes on for a day,
this ends with an error, but not before it has written what there is.

unusual.json    {updated, since, events}, the most unusual first. updated is when the forecasts or the fires were last looked at. since is
                only for pages from before December 2026 that are still open. Each event has
                id, kind        a kind from unusual.py, or for the news from news.py. The id stays while the event does. Fires at a
                                volcano that erupts are of the kind volcano. Bad air is of the kind smoke or dust if it is mostly that
                at, where       longitude and latitude, and the place in words
                from, until     when it is. The days are those of UTC
                news            up to three headlines: title, site, url, at
                reports         on how many sites there are such headlines
                and if it is not only in the news, also
                peak            when it is at its most extreme. For fires, the end of the 24 hours that they were counted in
                day             of bad air that lasts for several days, the worst one, which value is for
                value, normal   for one cell of 1 degree at that place: the weather then, and what is normal. For fires, how many
                                detections one satellite had there in 24 hours, and for the air, the PM2.5 of a day
                record, year    the most extreme there around that date since the records start, and when that was
                since           the year when they start
                rate            how many events of that kind and at least that size there are in a year
                also            other kinds of unusual weather there at that time: {kind, value} of each
                models, checked which models agree, out of those that could be asked. Fires have neither
                name            that of the volcano
unusual-work.json
                What this program needs the next time: what was found, the stories of the last day and a half, what news.py
                has to remember, and where the weather is such that the news about snow, heat and cold can be true.
"""
import base64
import concurrent.futures
import datetime as dt
import json
import pathlib
import sys
import zlib

import numpy as np

import news
import normals
import unusual
from normals import LAT, cell, coarse
from polyline import decode
from update_weather import FILE, SOURCES, UTC, get, read

EONET = 'https://eonet.gsfc.nasa.gov/api/v3/events?category=volcanoes&status=open'
VERSION = 3  # of the work file. Another one is not used
DAYS = 6  # to look at, today included
HOURS = 0, 6, 12, 18
SHOWN, ALONE = 18, 6  # how many events at most that were found here, and of the news alone
COMMON = 100  # an event is left out if there are more than so many of them in a year, after weighing where and when it is
TOGETHER = 500  # km between two kinds of weather that belong to the same event
FIRES, SMOKE = 200, 300  # km between two fires, and from a fire to the smoke, that are one event
CRATER = 25  # km from a volcano that erupts to the heat that is its own
OLD = dt.timedelta(hours=24)  # a run of GFS that is older is of no use, and nor is this program when it has not worked for so long
HOLD = dt.timedelta(hours=6)  # how long a fire stays when it is no longer found
STALE = dt.timedelta(hours=60)  # the same for GEOS-CF, which starts only once a day, and arrives late
HAZY = .15  # the least optical depth of dust or smoke that makes it the cause of bad air
NEAR, WIDE = 300, 700  # km from an event to the place of a story about it, and for those that cover more than what goes beyond the record
COVER = {'heat', 'warmth', 'cold', 'smoke', 'dust', 'air'}
MODELS = {'gfs': 'GFS', 'aigfs': 'AIGFS', 'geos-fp': 'GEOS-FP'}
# Which kinds in the news go with one in the forecast.
TOLD = {
    'heat': {'heat', 'drought'}, 'warmth': {'heat'}, 'cold': {'cold', 'snow'}, 'rain': {'rain', 'storm'}, 'snow': {'snow', 'storm', 'cold'},
    'wind': {'wind', 'storm'}, 'low': {'storm', 'wind', 'rain', 'snow'}, 'high': set(),
    'fire': {'fire'}, 'volcano': {'volcano'}, 'smoke': {'air', 'fire'}, 'dust': {'air'}, 'air': {'air'},
}
# Which kinds can be one event, if their middles are not too far apart. Any two kinds of weather can too.
ONE = {'fire', 'smoke', 'air'}, {'volcano', 'smoke', 'dust', 'air'}, {'dust', 'wind', 'low'}
SORTS = {'smoke': 'air', 'dust': 'air', 'volcano': 'fire'}  # what is the same but for its cause
# What a model can hardly miss, so headlines alone are not enough for it, and within how many km of the stories it has to be.
CHECKED = {'snow': 150, 'heat': 300, 'cold': 300}
FLAKES = 5  # mm of water in a day, about 5 cm of snow, that somewhere there has to get before it is called heavy
NAMES = {'rain': 'flood'}  # what a kind in the news is called here
FELL, SNOWY = 'APCP:surface', 'CSNOW:surface'
MOMENT = {'kelvin': 'TMP:2 m above ground', 'pressure': 'PRMSL:mean sea level', 'east': 'UGRD:10 m above ground', 'north': 'VGRD:10 m above ground'}


def failed(what, error):
    print(f'{what}: {error!r}', file=sys.stderr)


def iso(when):
    return f'{when:%Y-%m-%dT%H:%M:%SZ}'


def moment(text):
    return dt.datetime.fromisoformat(text.replace('Z', '+00:00'))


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
            rows, columns = cell(np.arange(1152) * 360 / 1152, 90 - np.arange(721)[:, None] / 4)
            places = (rows * 360 + columns).ravel()
            return [(np.bincount(places, part.ravel()) / np.bincount(places)).reshape(181, 360) for part in parts]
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
    """For each kind in CHECKED, the cells where the weather is like that on any of the days, packed into a text."""
    fields = {kind: np.zeros((181, 360), bool) for kind in CHECKED}
    for day, values in zip(days, weather):
        fields['snow'] |= values['snow'] >= FLAKES
        fields['heat'] |= normals.correct('warmest', day, values['warmest']) > normals.normal('warmest', day)[0]
        fields['cold'] |= normals.correct('coldest', day, values['coldest']) < normals.normal('coldest', day)[0]
    return {kind: base64.b64encode(zlib.compress(np.packbits(field).tobytes())).decode() for kind, field in fields.items()}


def kind_of(stories, seen):
    """What to call what some stories are about: what most of them name, if the weather there is like that. None if it is nothing then.
    seen: from possible(), or empty if there is nothing to compare with yet."""
    kinds = [kind for story in stories for kind in story['kinds']]
    cells = np.stack(np.meshgrid(np.arange(360), 90 - np.arange(181)), -1).reshape(-1, 2)
    away = np.min([news.apart(spot, cells) for spot in {tuple(story['place']) for story in stories}], 0)
    for kind in sorted(set(kinds), key=lambda one: (kinds.count(one), one), reverse=True):
        if kind not in CHECKED or kind not in seen:
            return kind
        if np.unpackbits(np.frombuffer(zlib.decompress(base64.b64decode(seen[kind])), np.uint8))[:len(cells)][away < CHECKED[kind]].any():
            return kind
    return 'storm' if 'snow' in kinds else None  # so it is not snow, but something is going on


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


def fires(folder, volcanoes, before):
    """Where far more burns than ever around this date, in the fires that the page has. before: the events of the last time."""
    seen = load(folder / 'fires.json')
    updated, (lon, lat), count = moment(seen['updated']), decode(seen['at'], 100), np.array(seen['detections']) / seen['satellites']
    day = (updated - OLD / 2).date()
    rows, columns = cell(lon, lat)
    values = np.bincount(rows * 360 + columns, count, 181 * 360).reshape(181, 360)
    fields, found = [(values, *normals.normal('fires', day))], []
    for event in unusual.on_day('fire', *fields[0][:3]):
        told = tell('fire', [(0, event)], [day], fields)[0]
        here = (rows == event['row']) & (columns == event['column'])
        near, which = np.unique(np.rint(np.stack([lon[here], lat[here]]) * 10), axis=1, return_inverse=True)
        thick = which.ravel() == np.bincount(which.ravel(), count[here]).argmax()  # the 0.1° with the most of it
        at = [round(float(some[here][thick].mean()), 2) for some in (lon, lat)]
        told |= {'at': at, 'from': iso(updated - OLD), 'peak': iso(updated), 'until': iso(updated + OLD)}
        away = news.apart(at, [volcano['at'] for volcano in volcanoes])
        found.append(told | ({'kind': 'volcano', 'name': volcanoes[away.argmin()]['name']} if len(away) and away.min() < CRATER else {}))
    # What a satellite sees arrives hours later. So once a day, for some hours, the last pass over a place in the daytime is too old to
    # be counted, and the next one is not there yet. Until then, what was found before is the better count.
    for old in before:
        if updated - moment(old['peak']) < HOLD:
            same = [new for new in found if news.apart(old['at'], [new['at'], *new['spots']]).min() < FIRES]
            if all(old['rank'] < new['rank'] for new in same):
                found = [new for new in found if new not in same] + [old]
    return found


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
    days, hours, fields = [], [], []
    for day in (first + dt.timedelta(days=ahead) for ahead in range(DAYS)):
        times = [dt.datetime.combine(day, dt.time(hour), UTC) for hour in HOURS]
        start = model.run + dt.timedelta(hours=model.index['hours'][0])
        times = [when if when >= start else when + dt.timedelta(days=1) for when in times]  # on the day it starts, take the first hours from the next day
        if max(times) > model.run + dt.timedelta(hours=model.index['hours'][-1]):
            break
        four = np.stack([model.field('pm25', when) for when in times])
        days.append(day)
        hours.append((times, four.argmax(0)))
        fields.append((four.mean(0), *normals.normal('particles', day)))
    try:
        sky = Shown(folder, 'geos-fp')
    except (OSError, ValueError, KeyError) as error:
        failed('no dust and smoke to compare with', error)
        sky = None
    found = []
    for event in unusual.over_days([unusual.on_day('air', *some[:3]) for some in fields]):
        told, number, cells = tell('air', event, days, fields)
        times, worst = hours[number]
        found.append(
            told | {'kind': cause(sky, cells, times), 'peak': iso(times[worst[cell(*told['at'])]]), 'models': ['GEOS-CF'], 'checked': ['GEOS-CF']}
            | ({'day': str(days[number])} if len({one[0] for one in event}) > 1 else {})
        )
    return found


def one_event(event, other):
    """Whether two events are to be told as one."""
    kinds = {event['kind'], other['kind']}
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
                if sort(event) == sort(other):  # it comes back, or goes on beside it, so tell of the worst only
                    break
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


def headlines(stories):
    """The three to show: in English if there are any, each different from the others, and the latest first."""
    chosen, seen, sites = [], set(), set()
    for story in sorted(sorted(stories, key=lambda s: s['at'], reverse=True), key=lambda s: not s['english']):
        if news.same(story['title']) not in seen and story['site'] not in sites and len(chosen) < 3:
            seen.add(news.same(story['title']))
            sites.add(story['site'])
            chosen.append({key: story[key] for key in ('title', 'site', 'url', 'at')})
    return chosen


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


def join(events, stories, now, seen):
    """Give the events their headlines, and make events of what else is in the news a lot. seen: from possible()."""
    left, whole = list(stories), []
    for event in events:
        near = [s for s in left if TOLD[event['kind']] & set(s['kinds']) and news.apart(s['place'], [event['at'], *event['spots']]).min() < (WIDE if event['kind'] in COVER else NEAR)]
        if moment(event['from']) - now > dt.timedelta(days=2):
            near = []  # what is in the news now is something else
        left = [s for s in left if not any(s is one for one in near)]
        reports = news.spread(near) if near else 0
        if event['rank'] <= COMMON * (1 + reports):  # what is in the news is worth more
            whole.append(event | {'news': headlines(near), 'reports': reports})
    whole.sort(key=lambda event: event['rank'] / (1 + event['reports']))
    alone = []
    for group in news.groups(left):
        if news.spread(group) < news.MANY:
            break
        latest = max(moment(s['at']) for s in group)
        if now - latest > news.FRESH:
            continue
        kind = kind_of(group, seen)
        if not kind:
            continue
        spots = [tuple(s['place']) for s in group]
        east, north = max(set(spots), key=spots.count)
        row, column = round(90 - north), round(east) % 360
        alone.append({
            'kind': NAMES.get(kind, kind), 'at': [east, north], 'where': normals.where(row, column),
            'from': min(s['at'] for s in group), 'until': iso(latest + news.FRESH), 'news': headlines(group), 'reports': news.spread(group),
        })
    return [{k: v for k, v in event.items() if k not in ('rank', 'spots')} for event in whole[:SHOWN] + alone[:ALONE]]


def load(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def main(folder):
    folder, now = pathlib.Path(folder), dt.datetime.now(UTC)
    work, before = load(folder / 'unusual-work.json'), load(folder / 'unusual.json').get('events', [])
    if work.get('version') != VERSION:
        work = {'version': VERSION, 'found': {}, 'basis': {}, 'done': {}, 'volcanoes': [], 'stories': [], 'news': {}}

    def write(name, what):
        (folder / name).write_text(json.dumps(what, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')

    def save():
        shown = identify(join(together(event for some in work['found'].values() for event in some if moment(event['until']) > now), work['stories'], now, work.get('possible', {})), before)
        looked = [work['done'][what] for what in ('forecast', 'fires', 'air') if what in work['done']]
        if looked:
            write('unusual.json', {'updated': max(looked), 'since': normals.FIRST, 'events': shown})
        write('unusual-work.json', work)
        return shown

    def look(what, updated, old, basis, find):
        """Find events again if there is something new to look at, but not in something old. If that goes wrong, those of before stay."""
        try:
            if not updated or now - moment(updated) > old:
                raise ValueError(f'what there is to look at is from {updated}')
            if work['basis'].get(what) != basis:
                work['found'][what], work['basis'][what] = find(), basis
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
    runs = {model: load(folder / model / 'index.json').get('updated') for model in (*MODELS, 'geos-cf')}
    today, burning = str(now.date()), load(folder / 'fires.json').get('updated')
    look('fires', burning, OLD, burning, lambda: fires(folder, work['volcanoes'], work['found'].get('fires', [])))
    look('air', runs['geos-cf'], STALE, [today, runs['geos-cf'], runs['geos-fp']], lambda: air(folder, now))
    save()
    look('forecast', runs['gfs'], OLD, [today, *(runs[model] for model in MODELS)], lambda: forecast(moment(runs['gfs']), folder, now, work))
    shown = save()
    print(f"{len(shown)} events, {len(work['stories'])} stories, {len(work['news'].get('missed', []))} lists still to read, from {work['basis']}")
    late = [what for what in ('forecast', 'fires', 'air', 'news') if what not in work['done'] or now - moment(work['done'][what]) > OLD]
    if late:
        sys.exit(f"nothing from the {' and the '.join(late)} for a day or more")


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
