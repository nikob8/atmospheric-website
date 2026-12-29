#!/usr/bin/env python3
"""Fetch what the weather satellites have seen in the last hours, and find the clouds in it.

    pip install -r tools/requirements.txt
    python3 tools/update_clouds.py site/data/clouds

Needs no keys. The satellites take a picture every 10 or 15 minutes, which is
there 10 to 30 minutes later. tools/satellites.py joins them into one of the
whole Earth, which says how warm it looks from space. A high cloud looks much
colder than the ground below it, so this compares the picture with the
temperature of the ground and the sea in the GFS weather model at the same time.
Without that, Siberia in winter would look like one big cloud. Low clouds are
hardly colder than the ground, so those come from the cloud maps that NOAA and
EUMETSAT make from all colours of light that the satellites see. When the sun is
low, those miss some too, most of all over snow. So on land, by night and while
the sun is low, there are also low clouds where the weather model has many.

Only pictures that are not in the folder yet are made, and those in which a
satellite or its cloud map was missing that is there now. The index changes only
once the files that it names are there, so if anything goes wrong the last ones
stay.

index.json      {updated, recipe, made, west, north, south, pictures, late, before}: updated is the
                time of the newest picture, recipe the way in which the pictures were made, and made when the index was written. All of the pictures go once around the Earth,
                eastwards from the longitude west, and their rows are evenly spaced
                on a Mercator map between the latitudes north and south. pictures
                has one for every 10 minutes of the last two hours and one for every
                hour of the three before, oldest first:
                    time        when the satellites looked, within a few minutes
                    picture     the name of its file
                    flow        and of the one that says how its clouds move
                    reach       what that is counted in, as below
                    late        if some satellite's picture was not there yet: which,
                                the time of the last one, whether that is its own or
                                from the mosaic that stands in for it, and whether it
                                has a cloud map. There the clouds are carried on, and
                                it is made again later, as it is if only the map is
                                missing
                late lists the areas where the newest picture goes back to one of
                much earlier, each with the time of that. before has the files that
                were in the index before this one, for pages that still have that.
<time>-<id>.webp
                Black where it is clear and white for the thickest and highest
                clouds. The satellites do not see the poles, so the clouds fade out
                towards the top and the bottom.
<time>-<id>-flow.webp
                How far the clouds go in an hour, as they went in the 20 minutes
                before, so that the page can fill in the time from one picture to
                the next, and carry the clouds on after the newest one. Red less
                128, times reach, is how far they go east, as a share of the width
                of the picture. Green is the same for south, and its height.
"""
import collections
import concurrent.futures
import datetime as dt
import hashlib
import io
import json
import pathlib
import sys
import time

import numpy as np

import satellites
from satellites import HEIGHT, LAT, LON, MINUTE, MOSAIC, SATELLITES, WIDTH
from update_weather import FILE, SOURCES, UTC, blur, messages, newest, read

RECENT, OLDER = 120, 300  # minutes back from the newest picture: with one every 10 minutes, and with one every hour
BEFORE = 20  # minutes, over which the movement is found
BACK = 240  # minutes to look for pictures in, so that there are two of MOSAIC, which come late
LATE = 45  # minutes. From then on the page says that an area is behind
QUALITY = 40
FLOW = WIDTH // 12, HEIGHT // 12  # to write the movement down in
DAY = 20, 30  # degrees above the horizon, where the sun is high enough to believe a cloud map that shows no clouds on land: not yet, and fully
FADE = 62, 70  # degrees from the equator where the clouds start to fade, and where they are gone
GROUND, LAND, ICE, SKY = 'TMP:surface', 'LAND:surface', 'ICEC:surface', 'LCDC:low cloud layer'
LOW, LEAST = .65, .35  # how much cloud a low one is, and one that looks no colder than the ground
RECIPE = 3  # to be raised when clouds are found in another way, so that all pictures are made again and look the same
MARGIN = 12  # points, from the edge of a cloud map to where only that counts
AT_ONCE = 4  # pictures, so that not too much is in memory
ENOUGH_TIME = 150  # seconds, after which no more pictures are begun
MOST_TIME = 220  # and in which the next ones must be done too, if they take as long as the slowest before
ENOUGH = 3  # pictures of a satellite that did not arrive, and none that did, until it is taken to be out of order
HOUR = 60 * MINUTE
EYES = {eye.name: eye for eye in (*SATELLITES, MOSAIC)}


def at(field):
    """A field of the weather model at the points of the picture."""
    y, x = (90 - LAT) * 4, LON % 360 * 4
    top, left = np.floor(y).astype(int), np.floor(x).astype(int)
    down, right = np.float32(y - top)[:, None], np.float32(x - left)
    row = lambda r: np.float32(field[r][:, left % 1440]) * (1 - right) + np.float32(field[r][:, (left + 1) % 1440]) * right
    return row(top) * (1 - down) + row(top + 1) * down


def ground(when):
    """The temperature of the ground and the sea at that hour, how much of each place is land or ice, and how
    much of the sky around it is under low clouds, 0 to 1, by the model."""
    for source in SOURCES:
        try:
            run = newest(source, when)
            found = messages(source + FILE.format(run, round((when - run) / HOUR)), [GROUND, LAND, ICE, SKY])
            fields = {name: read(message, when) for name, message in found.items()}
            return fields[GROUND], fields[LAND] + fields[ICE], blur(fields[SKY] / 100, 3)  # smooth, since the model has them a little beside
        except Exception as error:  # whatever went wrong, there is another copy
            print(f'clouds: {source}: {error!r}', file=sys.stderr)
    raise ValueError('no ground temperature')


def sun(when):
    """How many degrees above the horizon the sun is at the points of the picture, to within a few."""
    tilt, lat = np.radians(-23.44 * np.cos(2 * np.pi * (when.timetuple().tm_yday + 10) / 365.25)), np.radians(LAT)[:, None]
    around = np.radians(LON + 15 * (when.hour + when.minute / 60 - 12))
    return np.degrees(np.arcsin(np.sin(lat) * np.sin(tilt) + np.cos(lat) * np.cos(tilt) * np.cos(around)))


def cover(seen, below, land, likely, unsure, sure):
    """How much cloud, 0 to 1, in the picture of one satellite, or NaN where it saw nothing. Even a clear sky looks a few
    degrees colder than the ground, because of the moisture in the air, and more so over land, where the
    model knows the temperature less well, most of all where the sun bakes it. What is colder than that is
    a high cloud. A low one is where the cloud map has it, and the colder, the more. Without a map, or as
    far as it is unsure that there are none, a low one is also where the model has many: on more than 60%
    of the sky, or 35% if it looks 10 degrees colder than the ground. That comes from airport reports."""
    import cv2
    warmth, share = seen[..., 0], seen[..., 1]
    doubt, mapped = 6 + land * (3 + .4 * np.clip(below - 300, 0, None)), np.isfinite(share)
    beyond = lambda doubt: np.clip(below - warmth - doubt, 0, None)
    much = lambda colder, soft: 1 - np.exp(-colder ** 2 / (soft * (colder + 6)))
    least = LEAST * sure
    known = np.nan_to_num(share, nan=0) * (least + (LOW - least) * np.minimum(beyond(0) / doubt, 1))
    trust = np.clip(2 * cv2.GaussianBlur(np.float32(mapped), (0, 0), MARGIN / 2) - 1, 0, 1) * mapped
    guessed = LOW * np.clip(5 * likely + np.clip(below - warmth, -10, 10) / 8 - 3, 0, 1)
    return 1 - (1 - much(beyond(doubt), 28)) * (1 - np.maximum(known * trust, guessed * (1 - trust * (1 - unsure))))


def webp(image, **how):
    from PIL import Image
    out = io.BytesIO()
    Image.fromarray(image).save(out, 'WEBP', **how)
    return out.getvalue()


def plan(when, times):
    """What to make a picture from: for each satellite, whether NOAA's mosaic stands in for it, and the times of the pictures
    to take, as satellites.sources() says. times has those that are there, by satellite."""
    parts = {}
    for one in SATELLITES:
        for eye in (one, MOSAIC):
            if from_ := satellites.sources(times[eye.name], when, eye.gap, eye.ahead):
                parts[one.name] = eye.name, from_
                break
        else:
            raise ValueError(f'nothing from {one.name}')
    return parts


def late(when, parts, mapped):
    """The satellites that have no picture of their own for that time or later in that, or no cloud map for it: the time of the last
    one that it is made from, of what that is, and whether there is a map for any. mapped says so for a satellite and a time."""
    behind = {name: [f'{from_[-1]:%Y-%m-%dT%H:%MZ}', eye, any(mapped(eye, t) for t in from_)] for name, (eye, from_) in parts.items()}
    return {name: one for name, one in behind.items() if parts[name][1][-1] < when or one[1:] != [name, True]}


def better(one, other):
    """Whether a picture gains from being made again, by its late from now and the one from before. Not if any satellite has less than it had, which is out of order for now."""
    rank = lambda late, name: (late[name][1] == name, late[name][2], late[name][0]) if name in late else (True, True, 'whole')
    gains = [(rank(one, name), rank(other, name)) for name in one.keys() | other.keys()]
    return any(new > old for new, old in gains) and all(new >= old for new, old in gains)


def make(when, parts, views, grounds):
    """How much cloud there is at that time, in grey."""
    hour = when.replace(minute=0)
    part = (when - hour) / HOUR
    fields = grounds[hour] if not part else [a * (1 - part) + b * part for a, b in zip(grounds[hour], grounds[hour + HOUR])]
    below, land, likely = at(fields[0]), np.clip(at(fields[1]), 0, 1), at(fields[2])
    unsure = np.float32(land * np.clip((DAY[1] - sun(when)) / (DAY[1] - DAY[0]), 0, 1))
    seen = []
    for one in SATELLITES:
        eye, from_ = parts[one.name]
        pictures = {t: views[eye, t] if eye == one.name else views[eye, t][:, one.columns] for t in from_}
        seen.append((one, cover(satellites.view(pictures, from_, when), *(field[:, one.columns] for field in (below, land, likely, unsure)), one.sure)))
    whole = satellites.join(seen)
    lost = np.isnan(whole[np.abs(LAT) < 60]).mean()
    if lost > .02:
        raise ValueError(f'{lost:.0%} of the picture is missing')
    t = np.clip((np.abs(LAT) - FADE[0]) / (FADE[1] - FADE[0]), 0, 1)
    return np.uint8(np.rint(np.nan_to_num(whole, nan=0) * (1 - t * t * (3 - 2 * t))[:, None] * 255))


def write(when, amount, earlier, folder):
    """The files of one picture, and what the index says about them. earlier is the one from some minutes before."""
    import cv2
    flow = cv2.resize(satellites.follow(earlier, amount, BEFORE / 60), FLOW, interpolation=cv2.INTER_AREA) / np.float32([WIDTH, HEIGHT])
    reach = max(float(np.abs(flow).max()) / 127, 1e-6)
    steps = np.uint8(np.rint(flow / reach + 128))
    image, way = webp(amount, quality=QUALITY, method=5), webp(np.dstack([steps, steps[..., :1] * 0]), lossless=True, quality=60)
    name = f'{when:%d%H%M}-{hashlib.sha256(image + way).hexdigest()[:8]}'
    names = {'picture': f'{name}.webp', 'flow': f'{name}-flow.webp'}
    for file, data in zip(names.values(), (image, way)):
        (folder / file).write_bytes(data)
    return {'time': f'{when:%Y-%m-%dT%H:%M:%SZ}', **names, 'reach': round(reach, 8)}


def held(folder):
    """What the index that is there says about each picture, without those of which a file is missing, or that were made in another way. And the names of the files of all of them."""
    try:
        index = json.loads((folder / 'index.json').read_text(encoding='utf-8'))
        pictures = [one for one in index['pictures'] if all((folder / one[k]).is_file() for k in ('picture', 'flow'))]
        return {moment(one['time']): one for one in pictures if index.get('recipe') == RECIPE}, {one[k] for one in pictures for k in ('picture', 'flow')}
    except (OSError, ValueError, KeyError, TypeError):
        return {}, set()


def moment(text):
    return dt.datetime.fromisoformat(text.replace('Z', '+00:00'))


def wanted(last):
    """The times to have pictures of, newest first."""
    first = last.replace(minute=0)
    return [last - i * MINUTE for i in range(0, RECENT + 1, 10)] + [t for t in (first - i * HOUR for i in range(OLDER // 60 + 1)) if RECENT < (last - t) / MINUTE <= OLDER]


def find(start, end, names=EYES):
    """The addresses of all pictures of those satellites between two times, by satellite and time."""
    found = {}
    with concurrent.futures.ThreadPoolExecutor(len(EYES)) as pool:
        for eye, job in [(EYES[name], pool.submit(EYES[name].find, start, end)) for name in names]:
            try:
                found[eye.name] = job.result()
            except Exception as error:  # the others may do
                print(f'clouds: {eye.name}: {error!r}', file=sys.stderr)
                found[eye.name] = {}
    return found


def look(name, addresses):
    return EYES[name].look(addresses)


def grey(file):
    from PIL import Image
    return np.asarray(Image.open(file).convert('L'))


class Work:
    """Makes the pictures. It keeps what is needed again."""

    def __init__(self, folder, there, pool, waiting):
        self.folder, self.there, self.pool, self.waiting, self.views, self.mapped, self.grounds, self.amounts, self.plans = folder, there, pool, waiting, {}, {}, {}, {}, {}
        self.failed = collections.Counter()

    def each(self, jobs):
        """The results of jobs that run side by side, by their key. One that fails is left out, and said."""
        for key, job in jobs.items():
            try:
                yield key, job.result()
            except Exception as error:
                print(f'clouds: {" ".join(f"{part:%d %b %H:%M}" if isinstance(part, dt.datetime) else part for part in (key if isinstance(key, tuple) else (key,)))}: {error!r}', file=sys.stderr)

    def gather(self, times):
        """Fetch all that pictures of those times are made from. Returns for each time from what."""
        while True:  # until what is planned is there, because a file may be damaged
            plans = {}
            for when in times:
                try:
                    plans[when] = plan(when, self.there)
                except ValueError as error:
                    print(f'clouds: {when:%d %b %H:%M}: {error}', file=sys.stderr)
            need = {(eye, t) for parts in plans.values() for eye, from_ in parts.values() for t in from_} - self.views.keys()
            if not need:
                break
            pool = lambda name: self.waiting if EYES[name].slow else self.pool
            got = dict(self.each({(name, t): pool(name).submit(look, name, self.there[name][t]) for name, t in sorted(need)}))
            self.views |= got
            self.mapped |= {(eye, t): bool(np.isfinite(view[::9, ::9, 1]).any()) for (eye, t), view in got.items()}
            for eye, t in need - got.keys():
                del self.there[eye][t]
                self.failed[eye] += 1
            for eye in {eye for eye, _ in need} - {eye for eye, _ in got}:
                if self.failed[eye] >= ENOUGH:  # do not wait for each of its other pictures too
                    print(f'clouds: {eye}: given up', file=sys.stderr)
                    self.there[eye] = {t: addresses for t, addresses in self.there[eye].items() if (eye, t) in self.views}
        hours = {hour for when in plans for hour in (when.replace(minute=0), (when + 59 * MINUTE).replace(minute=0))} - self.grounds.keys()
        self.grounds |= self.each({hour: self.pool.submit(ground, hour) for hour in hours})
        return plans

    def picture(self, times):
        """Find out how much cloud there is at those times."""
        plans = self.gather([when for when in times if when not in self.amounts])
        jobs = {}
        for when, parts in plans.items():
            views = {(eye, t): self.views[eye, t] for eye, from_ in parts.values() for t in from_}
            jobs[when] = self.pool.submit(make, when, parts, views, self.grounds)
        self.amounts |= self.each(jobs)
        self.plans |= plans

    def run(self, times):
        """Make and write the pictures of some times. Returns what the index says about each."""
        self.picture([when - back * MINUTE for back in (0, BEFORE) for when in times])
        pairs = {when: [self.amounts.get(when - back * MINUTE) for back in (0, BEFORE)] for when in times}
        jobs = {when: self.pool.submit(write, when, *pair, self.folder) for when, pair in pairs.items() if all(one is not None for one in pair)}
        done = {}
        for when, entry in self.each(jobs):
            behind = late(when, self.plans[when], lambda *view: self.mapped[view])
            done[when] = entry | ({'late': behind} if behind else {})
        return done


def main(folder):
    began, folder = time.monotonic(), pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    now, (have, files) = dt.datetime.now(UTC), held(folder)
    there = find(now - BACK * MINUTE, now)
    last = max((t - t.minute % 10 * MINUTE for one in SATELLITES for t in there[one.name]), default=None)
    if last is None or have and last < max(have):
        return keep(have, now)
    todo = []
    for when in wanted(last):
        one = have.get(when)
        if one and 'late' in one:  # it can be made better once there is more
            try:
                one = None if better(late(when, plan(when, there), lambda eye, t: bool(there[eye][t][1])), one['late']) else one
            except ValueError:
                pass
        if not one:
            todo.append(when)
    if not todo:
        print(f'clouds: already has all pictures up to {last:%d %b %H:%M} UTC')
        return
    earliest = min(todo) - (BEFORE + MOSAIC.gap) * MINUTE
    if earliest < now - BACK * MINUTE:
        there |= find(earliest, now, [name for name, times in there.items() if times])  # one that does not answer would not now either
    with concurrent.futures.ProcessPoolExecutor() as pool, concurrent.futures.ThreadPoolExecutor(8) as waiting:  # eight is what EUMETSAT allows
        begun = []  # when each step was begun, in seconds
        for i in range(0, len(todo), AT_ONCE):  # the newest first, and the index after each step
            begun.append(time.monotonic() - began)
            slowest = max((b - a for a, b in zip(begun, begun[1:])), default=0)
            if i and (begun[-1] > ENOUGH_TIME or begun[-1] + slowest > MOST_TIME):
                print(f'clouds: no time for {len(todo) - i} more pictures, which are left for the next run')
                break
            work = work if i else Work(folder, there, pool, waiting)
            for when, one in have.items():
                if when + BEFORE * MINUTE in todo and when not in todo and when not in work.amounts:
                    work.amounts[when] = grey(folder / one['picture'])
            done = work.run(todo[i:i + AT_ONCE])
            done = {when: one for when, one in done.items() if when not in have or better(one.get('late', {}), have[when]['late'])}  # not if a file did not arrive after all
            have |= done
            if done:
                save(folder, have, files)
            print(f'clouds: {len(done)} pictures up to {max(done, default=last):%d %b %H:%M} UTC, {sum((folder / one["picture"]).stat().st_size for one in done.values()) // 1024} kB', flush=True)
            still = {t for when in todo[i + AT_ONCE:] for t in (when, when - BEFORE * MINUTE)}
            work.views = {key: view for key, view in work.views.items() if still and key[1] <= max(still) + 130 * MINUTE}
    if last not in have:
        keep(have, now)


def keep(have, now):
    """Say that there is no newer picture. That is an error only once the last one is old, because the next try is soon."""
    if not have or now - max(have) > 3 * HOUR:
        sys.exit('clouds: could not get a new picture')
    print(f'::warning::Kept the clouds of {max(have):%d %b %H:%M} UTC, because a newer picture could not be made.')


def save(folder, have, files):
    """Write the index, and remove the files that neither it nor the one before has."""
    if not have:
        return
    pictures = [have[when] for when in sorted(wanted(max(have))) if when in have]
    newest, areas = pictures[-1], {one.name: one.area for one in SATELLITES}
    behind = [[areas[name], time] for name, (time, *_) in newest.get('late', {}).items() if moment(newest['time']) - moment(time) >= LATE * MINUTE]
    named = {one[k] for one in pictures for k in ('picture', 'flow')}
    top = round(float(LAT_TOP), 4)
    index = {'updated': newest['time'], 'recipe': RECIPE, 'made': f'{dt.datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}', 'west': -180, 'north': top, 'south': -top, 'pictures': pictures, 'late': behind, 'before': sorted(files - named)}
    making = folder / 'index.making'
    making.write_text(json.dumps(index, separators=(',', ':')), encoding='utf-8')
    making.replace(folder / 'index.json')
    for file in folder.glob('*.webp'):
        if file.name not in named | files:
            file.unlink()


LAT_TOP = np.degrees(np.arctan(np.sinh(satellites.TOP)))

if __name__ == '__main__':
    main(sys.argv[1])
