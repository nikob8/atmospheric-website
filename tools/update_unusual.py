#!/usr/bin/env python3
"""Look for unusual weather, in the forecast and in the news, for the red circles on the globe.

    pip install -r tools/requirements.txt
    python3 tools/update_unusual.py site/data

Needs no keys. The forecast is that of GFS, of the same run as the one the page has, for today and the days after. It is
compared with what the weather has been at each place around that date since 1997: see normals.py and unusual.py. The
other forecasts that the page has are asked whether they agree. The news is from GDELT: see news.py. If one of the two
fails, what was known from it stays while it is still true. If that goes on for a day, this ends with an error, but not
before it has written what there is.

unusual.json    {updated, since, events}, the most unusual first. updated is when the forecast was last looked at. Each
                event has
                id, kind        a kind from unusual.py, or for the news from news.py. The id stays while the event does
                at, where       longitude and latitude, and the place in words
                from, until     when it is. The days are those of UTC
                news            up to three headlines: title, site, url, at
                reports         on how many sites there are such headlines
                and if it is in the forecast, also
                peak            when it is at its most extreme
                value, normal   for one cell of 1 degree at that place: the weather then, and what is normal
                record, year    the most extreme there around that date since 1997, and when that was
                rate            how many events of that kind and at least that size there are in a year
                also            other kinds of unusual weather there at that time: {kind, value} of each
                models, checked which models agree, out of those that could be asked
unusual-work.json
                What this program needs the next time: the events of the forecast, the stories of the last day and a half,
                and what news.py has to remember.
"""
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
from normals import LAT, coarse
from update_weather import FILE, SOURCES, UTC, get, read

VERSION = 1  # of the work file. Another one is not used
DAYS = 6  # to look at, today included
HOURS = 0, 6, 12, 18
SHOWN, ALONE = 14, 6  # how many events of the forecast at most, and of the news alone
COMMON = 100  # an event is left out if there are more than so many of them in a year, after weighing where and when it is
TOGETHER = 500  # km between two kinds of weather that belong to the same event
OLD = dt.timedelta(hours=24)  # a run of GFS that is older is of no use, and nor is this program when it has not worked for so long
NEAR, WIDE = 300, 700  # km from an event to the place of a story about it, and for heat and cold, which cover more than what goes beyond the record
MODELS = {'gfs': 'GFS', 'aigfs': 'AIGFS', 'geos-fp': 'GEOS-FP'}
# Which kinds in the news go with one in the forecast.
TOLD = {
    'heat': {'heat', 'drought'}, 'warmth': {'heat'}, 'cold': {'cold', 'snow'}, 'rain': {'rain', 'storm'}, 'snow': {'snow', 'storm', 'cold'},
    'wind': {'wind', 'storm'}, 'low': {'storm', 'wind', 'rain', 'snow'}, 'high': set(),
}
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


def forecast(run, folder, now):
    """The events in a run of GFS, the most unusual first."""
    first = now.date()
    days = [first + dt.timedelta(days=ahead) for ahead in range(DAYS)]
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        weather = list(pool.map(lambda day: day_of_gfs(run, day), days))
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
        amount = lambda values: unusual.fluid(values['rain'], values['snow']) if kind == 'rain' else values[measure]
        fields = [(normals.correct(measure, day, amount(values)), *normals.normal(measure, day)) for day, values in zip(days, weather)]
        for event in unusual.over_days([unusual.on_day(kind, value, mean, most) for value, mean, most, _ in fields]):
            number, worst = max(event, key=lambda one: one[1]['size'])
            row, column, (value, mean, most, year) = worst['row'], worst['column'], fields[number]
            rate = unusual.rate(kind, worst['size'])
            cells = np.array(sorted(worst['cells']))
            rows, columns = np.divmod(cells, 360)
            agree, asked = ['GFS'], ['GFS']
            for model in others:
                theirs = model.measure(measure, days[number])
                if theirs is not None:
                    asked.append(MODELS[model.name])
                    if unusual.beyond(kind, theirs, mean, most)[1][rows, columns].max() >= .9:  # nearly as far as the record is enough
                        agree.append(MODELS[model.name])
            start = dt.datetime.combine(days[event[0][0]], dt.time(), UTC)
            offset = 1000 if measure in ('lowest', 'highest') else 0
            spots = cells[np.linspace(0, len(cells) - 1, min(len(cells), 60)).astype(int)]
            found.append({
                'kind': kind, 'at': [int((column + 180) % 360 - 180), int(LAT[row])], 'where': normals.where(row, column),
                'from': iso(start), 'until': iso(dt.datetime.combine(days[event[-1][0]] + dt.timedelta(days=1), dt.time(), UTC)),
                'peak': iso(dt.datetime.combine(days[number], dt.time(), UTC) + dt.timedelta(hours=int(weather[number]['peaks'][measure][row, column]))),
                'value': round(float(value[row, column]) + offset, 1), 'normal': round(float(mean[row, column]) + offset, 1), 'record': round(float(most[row, column]) + offset, 1),
                'year': int(year[row, column]), 'rate': float(f'{rate:.2g}'), 'models': agree, 'checked': asked,
                'rank': rate / about['weight'] * (1 if normals.places()['land'][row, column] >= 50 else 1.5) * (1 if abs(LAT[row]) < 66 else 2.5) * (1 + .15 * number) * (1.4 if len(agree) == 1 < len(asked) else 1),
                'spots': [[int((c % 360 + 180) % 360 - 180), int(LAT[c // 360])] for c in spots],
            })
    return together(sorted(found, key=lambda event: event['rank']))


def together(events):
    """One event where there are several kinds of unusual weather at the same place and time: the most unusual, which then
    also has the others."""
    chosen = []
    for event in events:
        for number, other in enumerate(chosen):
            if news.apart(event['at'], [other['at'], *other['spots']]).min() < TOGETHER:
                if event['kind'] == other['kind']:  # it comes back, so tell of the worst only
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
    for event in events:
        same = [
            old for old in left if old['kind'] == event['kind'] and ('value' in old) == ('value' in event) and old['from'] < event['until'] and event['from'] < old['until']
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


def join(events, stories, now):
    """Give the events of the forecast their headlines, and make events of what else is in the news a lot."""
    left, whole = list(stories), []
    for event in events:
        near = [s for s in left if TOLD[event['kind']] & set(s['kinds']) and news.apart(s['place'], [event['at'], *event['spots']]).min() < (WIDE if event['kind'] in ('heat', 'warmth', 'cold') else NEAR)]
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
        spots = [tuple(s['place']) for s in group]
        east, north = max(set(spots), key=spots.count)
        kinds = [kind for s in group for kind in s['kinds']]
        kind = max(set(kinds), key=lambda one: (kinds.count(one), one))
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
        work = {'version': VERSION, 'events': [], 'stories': [], 'news': {}}

    def write(name, what):
        (folder / name).write_text(json.dumps(what, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')

    def save():
        work['events'] = [event for event in work['events'] if moment(event['until']) > now]
        shown = identify(join(work['events'], work['stories'], now), before)
        if 'forecast' in work:
            write('unusual.json', {'updated': work['forecast'], 'since': normals.FIRST, 'events': shown})
        write('unusual-work.json', work)
        return shown

    # The news first, because that has a limit to how long it takes. If the forecast then takes too long, at least that is there.
    work['stories'] = [s for s in work['stories'] if now - moment(s['at']) < news.KEEP]
    try:
        new = news.read(now, work['news'])
        if new is not None:
            work['told'] = iso(now)
            known = {s['url'] for s in work['stories']}
            for one in new:
                if one['url'] not in known:
                    known.add(one['url'])
                    work['stories'].append(one)
    except Exception as error:  # whatever went wrong, the rest is still worth something
        failed('the news', error)
    save()
    try:
        runs = {model: load(folder / model / 'index.json').get('updated') for model in MODELS}
        if not runs['gfs'] or now - moment(runs['gfs']) > OLD:
            raise ValueError(f"the forecast in the folder is from {runs['gfs']}")
        basis = runs | {'day': str(now.date())}
        if work.get('basis') != basis:
            work['events'], work['basis'] = forecast(moment(runs['gfs']), folder, now), basis
        work['forecast'] = iso(now)
    except Exception as error:
        failed('the forecast', error)
    shown = save()
    print(f"{len(shown)} events, {len(work['stories'])} stories, {len(work['news'].get('missed', []))} lists still to read, from {work.get('basis')}")
    late = [what for what, key in (('forecast', 'forecast'), ('news', 'told')) if key not in work or now - moment(work[key]) > OLD]
    if late:
        sys.exit(f"nothing from the {' and the '.join(late)} for a day or more")


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
