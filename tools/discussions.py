"""What forecasters write about weather that is out of the ordinary, for update_unusual.py.

With their forecasts, the local offices of the US National Weather Service, over 120 of them, publish a discussion several times a day: what they
expect, why, and how it compares with other years. Iowa State University keeps all of them (https://mesonet.agron.iastate.edu),
which needs no key. This looks for the sentences that say that something is rare, or at or near a record, and leaves out those
that say that it will not be, that it is unlikely, or only if something else happens. What may or could be is kept, because the quote
says so itself. What is kept of a sentence is always word for word. The national centers and those for tropical
cyclones are read in the same way, and so are the weather services of some other countries: see abroad.py, and tongues.py for the words.
"""
import datetime as dt
import http.client
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import abroad
import news
import regions
from tongues import ENGLISH
from update_weather import UTC

ARCHIVE = 'https://mesonet.agron.iastate.edu/'
BACK = dt.timedelta(hours=18)  # do not read anything older. Each office writes at least twice a day
AGAIN = dt.timedelta(hours=1)  # what can come in late
PART = dt.timedelta(hours=6)  # how much to ask for at once
EACH = dt.timedelta(minutes=80)  # how often to ask those outside of the US, who write once or twice a day
KEEP = dt.timedelta(days=22)  # what they said is kept for the events that are over
MOST = 150  # and so many of those
TIME = 45  # seconds for all of it, and at most half of that for those outside of the US
QUICK = 8  # seconds that one of those has to answer
FEW = 20  # with fewer discussions than this in some hours, something is wrong with the archive
LONGEST = 330  # characters of a quote
PLAIN_LETTERS = str.maketrans('áéíóú', 'aeiou')
REACH = 350  # km from an office to an event it can have written about
ACROSS = 200  # km from where another state begins, if it writes only about that
# Those that write about more than their part of the US: the name of the product, and who it is.
CENTRES = {
    'PMDSPD': 'Weather Prediction Center of the US', 'QPFHSD': 'Weather Prediction Center of the US', 'PMDEPD': 'Weather Prediction Center of the US',
    **{f'TCD{ocean}{number}': 'US National Hurricane Center' for ocean in ('AT', 'EP') for number in range(1, 6)},
    **{f'TCDCP{number}': 'Central Pacific Hurricane Center of the US' for number in range(1, 6)},
    'PMDSA': 'International desk of the US Weather Prediction Center', 'PMDCA': 'International desk of the US Weather Prediction Center',
}
APART = 500  # km between two of the same day and kind that are both kept
DAY = dt.timedelta(days=1)
CLEAR = 2 * DAY  # what a paragraph is about can be longer, but then it does not say when one of its sentences is
# What forecasters write about that goes with each kind of event, the best first.
GOES = {
    'heat': ('warmth', 'drought'), 'warmth': ('warmth',), 'cold': ('cold',), 'rain': ('rain', 'flood', 'cyclone'), 'snow': ('snow', 'ice'), 'wind': ('wind', 'low', 'cyclone'),
    'low': ('low', 'wind', 'cyclone'), 'high': ('high',), 'dust': ('dust', 'wind'), 'storm': ('storm', 'cyclone', 'low', 'wind', 'rain', 'snow', 'ice'), 'flood': ('flood', 'rain', 'cyclone'),
    'tornado': ('storm',), 'drought': ('drought',),
}

# Where the offices are: longitude and latitude in whole degrees.
OFFICES = {name: [int(east), int(north)] for name, east, north in re.findall(r'(\w{4})([-+]\d+)([-+]\d+)', """
    KABQ-107+35 KABR-98+45 KAKQ-77+37 KALY-74+43 KAMA-102+35 KAPX-85+45 KARX-91+44 KBGM-76+42 KBIS-101+47 KBMX-87+33 KBOI-116+44
    KBOU-105+40 KBOX-71+42 KBRO-97+26 KBTV-73+44 KBUF-79+43 KBYZ-109+46 KCAE-81+34 KCAR-69+46 KCHS-80+33 KCLE-82+41 KCRP-98+28
    KCTP-78+41 KCYS-105+41 KDDC-100+38 KDLH-92+47 KDMX-94+42 KDTX-83+43 KDVN-91+42 KEAX-94+39 KEKA-124+41 KEPZ-107+32 KEWX-98+30
    KFFC-85+33 KFGF-97+48 KFGZ-112+35 KFSD-97+44 KFWD-97+33 KGGW-107+48 KGID-98+41 KGJT-109+39 KGLD-102+39 KGRB-88+44 KGRR-86+43
    KGSP-82+35 KGYX-70+44 KHGX-95+29 KHNX-120+36 KHUN-87+35 KICT-97+38 KILM-78+34 KILN-84+39 KILX-89+40 KIND-86+40 KIWX-86+41
    KJAN-90+32 KJAX-82+30 KJKL-83+38 KKEY-82+25 KLBF-101+41 KLCH-93+30 KLIX-90+30 KLKN-116+41 KLMK-86+38 KLOT-88+42 KLOX-119+34
    KLSX-91+39 KLUB-102+34 KLWX-77+39 KLZK-92+35 KMAF-102+32 KMEG-90+35 KMFL-80+26 KMFR-123+42 KMHX-77+35 KMKX-89+43 KMLB-81+28
    KMOB-88+31 KMPX-94+45 KMQT-88+47 KMRX-83+36 KMSO-114+47 KMTR-122+37 KOAX-96+41 KOHX-87+36 KOKX-73+41 KOTX-118+48 KOUN-97+35
    PAFC-150+61 PAFG-148+65 KPAH-89+37 PAJK-135+58 KPBZ-80+41 KPDT-119+46 PGUM+145+13 PHFO-158+21 KPHI-75+40 KPIH-113+43 KPQR-123+46
    KPSR-112+33 KPUB-105+38 KRAH-79+36 KREV-120+40 KRIW-108+43 KRLX-82+38 KRNK-80+37 KSEW-122+48 KSGF-93+37 KSGX-117+33 KSHV-94+32
    KSJT-100+31 KSLC-112+41 KSTO-121+39 KTAE-84+30 KTBW-82+28 KTFX-111+47 TJSJ-66+18 KTOP-96+39 KTSA-96+36 KTWC-111+32 KUNR-103+44
    KVEF-115+36 NSTU-171-14""")}

SKIPPED = re.compile(r'aviation|marine|climate|watches|warnings|advisories|preliminary|temps|beach|tides|equipment|update\b.*z\b|\$\$', re.I)

RARE = 3  # points from which on one office is enough for an event of its own
SEVERAL = 4  # how many of them have to write about a record of the day for that
PLAINLY = .7  # how much it counts that a sentence is easy to read
MANY = 5  # how many regions one sentence can be about
PLAIN = 1.5  # the least rank of a sentence that is to say it all
UNREADABLE = -5  # the rank of those with two or more words that only forecasters know
CLOCK = re.compile(r'\b(\d{1,2}[0-5]\d [AP]M) \w{3,4} \w{3} (\w{3} \d{1,2} 20\d\d)\b', re.I)  # as in: 638 AM EST Mon Dec 28 2026
HEAD = re.compile(rf'(?:issued|updated)(?: at)? {CLOCK.pattern}', re.I)
AS_OF = re.compile(r'\s*As of (\d{1,2}):?([0-5]\d)? ?([AP]M)(?: \w{3,4})?,? ((?:mon|tues|wednes|thurs|fri|satur|sun)day)\b[.,]*', re.I)
VAGUE = re.compile('currently|now|overnight|aktuell|derzeit|momentan|momenteel|actueel|actualmente', re.I)  # today, unless there is a day that is later
GOING = re.compile(r'(?<!to )(?<!will )\bcontinu(?:es|ing)\b(?! to\b)|\bongoing\b|\bunderway\b', re.I)  # now, and nobody says until when
THROUGH = re.compile(r'(?:\b(?:through|thru|into|to|by|until|till|and|or|bis|und|tot|en|t/m|hasta|al?|y)|[-/–])\s*(?:\w+ )?$', re.I)  # what comes before the last day of several
# What an event of its own is called.
ALONE = {'warmth': 'warmth', 'cold': 'cold', 'rain': 'rain', 'snow': 'snow', 'wind': 'wind', 'low': 'low', 'high': 'high', 'storm': 'storm', 'flood': 'flood', 'drought': 'drought', 'ice': 'ice', 'dust': 'dust', 'cyclone': 'storm'}


def ask(url, patience=20, waits=(2, None)):
    """What is at an address, as bytes. patience: seconds to wait for an answer. waits: seconds between one try and the next."""
    for wait in waits:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'globe-updater/1'}), timeout=patience) as answer:
                return answer.read()
        except (OSError, http.client.HTTPException) as error:
            if wait is None or isinstance(error, urllib.error.HTTPError) and error.code < 500:
                raise
            time.sleep(wait)


def iso(when):
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def moment(when):
    return dt.datetime.fromisoformat(when)


def sentences(text, tongue=ENGLISH):
    """The sentences of a text whose lines are broken anywhere, each with its whole paragraph. A heading at the beginning of that is not part of a sentence."""
    for paragraph in re.split(r'\n\s*\n|\n(?=\s*(?:[-*•]|\d[.)]) )|&&', text):
        paragraph = re.sub(r'(?<=[a-zß-ÿ])- (?!(?:to|and|or|through|und|oder|bis|en|of|tot)\b(?!-))(?=[a-zß-ÿ])', '-', re.sub(r'\s+', ' ', paragraph)).strip()
        paragraph = re.sub(r'^\(?\d[.)] ', '', re.sub(r'^(?:[ *•]|-(?!\d))+|[ *•-]+$', '', paragraph))
        body, whole = re.sub(r'^(?!\.)[^.]{2,40}\.\.\.\s*(?=[A-Z][a-z])', '', paragraph), ''
        for sentence in re.split(r'(?<=[a-zß-ÿ0-9)%"”][.!?])\s+(?=[A-ZÀ-Þ"“(])', body):
            whole = f'{whole} {sentence}'.strip()
            if not (tongue.short and re.search(tongue.short + r'\.$', whole)):  # that was not the end of it
                yield whole, paragraph
                whole = ''
        if whole:
            yield whole, paragraph


def signs(sentence, tongue):
    return sorted(((points, found.start(), found.end()) for points, words in tongue.signs for found in words.finditer(sentence)), key=lambda one: (-one[0], one[1]))


def about(sentence, start, end, tongue):
    """The kind of weather that is out of the ordinary: the one named there, or else closest to it. What comes after counts more."""
    best = None
    for kind, words in tongue.kinds.items():
        for found in words.finditer(sentence):
            away = 0 if start <= found.start() < end else 2 + found.start() - end if found.start() >= end else 4 + 2 * max(0, start - found.end())
            if away < 90 and (best is None or away < best[0]):
                best = away, kind
    return best and best[1]


def judge(sentence, tongue=ENGLISH, known=None):
    """How far out of the ordinary something is by a sentence, 0 if it is only a lot, and what kind of weather it is. Or None. known: the latter, if it is known without it."""
    if len(sentence) < 25 or sentence.endswith(':') or not re.search('[a-z]', sentence) or tongue.no.search(sentence):
        return None
    found = signs(sentence, tongue) or [(0, *one.span()) for one in tongue.much.finditer(sentence)]
    if not found:
        return None
    (points, start, end), others = found[0], [one for one in found if one[1] >= found[0][2] or one[2] <= found[0][1]]
    kind = known or about(sentence, start, end, tongue)
    return kind and (points + (points >= RARE and any(one[0] > 1 for one in others)), kind)


def plainness(sentence, tongue=ENGLISH):
    """How well a sentence reads, the more the better."""
    hard = len(tongue.jargon.findall(sentence))
    return -min(4, hard) - 20 * (hard > 1) - max(0, len(sentence) - 200) / 60 - (len(sentence) < 45)


def short(sentence):
    """At most LONGEST characters of it."""
    sentence = re.sub(r'^\.{2,}\s*|\.\.(?=\.*$)', '', sentence).strip()
    return sentence if len(sentence) <= LONGEST else sentence[:LONGEST].rsplit(' ', 1)[0].rstrip(',;:-') + ' …'


def when(text, issued, east, tongue=ENGLISH):
    """The first and the last day that a text names, as the moments when the first begins and the last ends. Or None. What has
    happened may go on, so that lasts until a day after it was written."""
    local, happened = issued + dt.timedelta(hours=east / 15), tongue.past.search(text) and not tongue.coming.search(text)
    today, days, vague, done = local.date(), [], False, 0
    for found in tongue.soon.finditer(text):
        gap, done = found.start() - done, found.end()
        if found['last']:
            continue
        if found['today'] and VAGUE.fullmatch(found['today']):
            vague = True
        elif found['today']:
            days.append(today)
        elif found['tomorrow']:
            days.append(today + dt.timedelta(days=1))
        elif found['weekend']:
            ahead = 5 - today.weekday()
            if happened:
                ahead = -(-ahead % 7)
            elif ahead < 3 and 'next' in found['weekend'].lower():
                ahead += 7
            elif ahead < 0:
                ahead = 0
            first = today + dt.timedelta(days=ahead)
            days += [first, first + dt.timedelta(days=first.weekday() == 5)]
        elif found['only']:
            date = int(re.search(r'\d+', found['only'])[0])
            days += [day for day in (today + dt.timedelta(days=ahead) for ahead in range(15)) if day.day == date]
        elif found['day']:
            day = tongue.days.index(found['day'].lower().replace('sonna', 'sam').translate(PLAIN_LETTERS)[:3])
            ahead, before = (day - today.weekday()) % 7, text[:found.start('day')]
            if happened:
                ahead = -(-ahead % 7)
            elif (
                ahead < 3 and re.search(r'\bnext $', before, re.I)
                or days and (gap < 25 or not ahead) and days[-1] > today + dt.timedelta(days=ahead) and THROUGH.search(before)
                or not ahead and local.hour >= 20 and not re.match(' night', text[found.end('day'):], re.I)
            ):
                ahead += 7
            days.append(today + dt.timedelta(days=ahead))
        else:
            if found['feast']:
                month, day = next(day for name, day in tongue.feasts.items() if re.fullmatch(name, found['feast'], re.I))
            else:
                name, day = found['month'].lower(), int(found['date'])
                month = int(name) if name.isdigit() else next(i for i, one in enumerate(tongue.months, 1) if one.startswith(name[:3]))
            for year in (today.year - 1, today.year, today.year + 1):
                try:
                    if dt.timedelta(0) <= (dt.date(year, month, day) - today) * (-1 if happened else 1) < dt.timedelta(days=15):
                        days.append(dt.date(year, month, day))
                except ValueError:
                    pass
    if vague and (not days or min(days) <= today + DAY):
        days.append(today)
    if happened:
        days = [day for day in days if day <= today]
    if not days:
        return None
    start = lambda day: dt.datetime.combine(day, dt.time(), UTC) - dt.timedelta(hours=round(east / 15))
    return start(min(days)), issued + DAY if happened else start(max(days) + dt.timedelta(days=1))


def places(sentence, at):
    """Where what an office writes about is, each as [longitude, latitude, how many km around that]: the first town or county that a sentence names, if that
    is not too far from the office, or else other states, if it is only about those. Otherwise it is around the office."""
    if at[0] < -130 and at[1] > 55:  # Alaska, which is much larger than that
        for name, spot in regions.ALASKA.items():
            if name in sentence:
                return [[*spot, REACH]]
    words = list(re.finditer(r"[^\W\d_][\w'’.-]*[^\W_]", sentence))
    for first, word in enumerate(words):
        if word[0][0].isupper():
            for last in range(min(first + 3, len(words)) - 1, first - 1, -1):
                spots = regions.towns().get(sentence[word.start():words[last].end()])
                if spots and (first or last):
                    away = news.apart(at, spots)
                    if away.min() < REACH:
                        return [[*(round(x, 1) for x in spots[int(away.argmin())]), REACH]]
    return [[*spot, ACROSS] for spot in regions.across(sentence, at)[:MANY]] or [[*at, REACH]]


def still(found):
    """What was kept earlier, by the words and the names of places that are known by now."""
    for one in found:
        text, office = one['text'], OFFICES.get(one.get('office'))
        if 'lang' in one or text.endswith('…') or judge(text, known=one['kind'] if one['kind'] == 'cyclone' else None):
            yield one | {'places': places(text, office)} if office else one


def there(event, places):
    """Whether an event is at one of some places, which are [longitude, latitude, how many km around that]."""
    return any(news.apart(place[:2], [event['at'], *event.get('spots', ())]).min() < place[2] for place in places)


def wanted(events, issued, places):
    """The kinds of weather of the events that somebody may be writing about who writes about these places."""
    return {kind for event in events if event['kind'] in GOES and moment(event['until']) > issued and there(event, places) for kind in GOES[event['kind']]}


def weigh(sentence, contexts, issued, east, near, tongue=ENGLISH, known=None):
    """What is kept of a sentence, but for who wrote it and where that is, or None. contexts: other texts that may say when it is. near: from
    wanted(). known: the kind of weather, if it is known without the sentence."""
    points, kind = judge(sentence, tongue, known) or (0, None)
    if not kind or not points and kind not in near:
        return None
    own, long = when(sentence, issued, east, tongue), tongue.long.search(sentence)
    if points and not own and not long and GOING.search(sentence):
        own = when('today', issued, east)[0], issued + DAY
    days = own or (None if long else next(filter(None, (when(text, issued, east, tongue) for text in contexts)), None))
    if days and not own and days[0] > issued and tongue.past.search(sentence) and not tongue.coming.search(sentence):
        days = None  # it has happened, and the paragraph is about what comes
    if not points and not (days and (own or days[1] - days[0] <= CLEAR)):
        return None
    return {'kind': kind, 'points': points, 'text': short(sentence), 'from': days and iso(days[0]), 'until': days and iso(days[1]), 'rank': round(points + plainness(sentence, tongue) * PLAINLY + (days is not None) * .2, 2)}


def clock(text):
    """When something was written by the clock there, if it says so at the top."""
    found = CLOCK.search(text[:300])
    try:
        return found and dt.datetime.strptime(f'{found[1].zfill(7)} {found[2]}', '%I%M %p %b %d %Y').replace(tzinfo=UTC)
    except ValueError:
        return None


def says(text, issued, at, events):
    """What a discussion says is out of the ordinary: for each kind of weather the sentence that says it best. If nothing does, one
    that says it will be a lot, but only if it can be about one of the events. at: where the office is."""
    best, near, head = {}, wanted(events, issued, [[*at, REACH]]), clock(text)
    hours = round((head - issued) / dt.timedelta(hours=1)) if head else 24
    if abs(hours - at[0] / 15) > 3:
        hours = at[0] / 15
    for part in re.split(r'^\.(?=[A-Z])', text, flags=re.M)[1:]:
        title, _, body = part.partition('...') if '...' in part.partition('\n')[0] else part.partition('\n')
        if SKIPPED.search(title):
            continue
        own, brief = clock(body), AS_OF.match(body)  # some parts are only repeated from the discussion before
        if brief and not own:
            local = issued + dt.timedelta(hours=hours)
            day = local - dt.timedelta(days=(local.weekday() - ENGLISH.days.index(brief[4][:3].lower())) % 7)
            own, body = day.replace(hour=int(brief[1]) % 12 + 12 * (brief[3].upper() == 'PM'), minute=int(brief[2] or 0)), body[brief.end():]
        written = own - dt.timedelta(hours=hours) if own else issued
        if not dt.timedelta(0) <= issued - written < CLEAR:
            written = issued
        for sentence, paragraph in sentences(HEAD.sub('\n\n', body)):
            one = weigh(sentence, (paragraph, title), written, hours * 15, near)
            if one:
                sort(best, one | {'places': places(sentence, at), 'issued': iso(written)}, events)
    return list(best.values())


def sort(best, one, events):
    """Put a sentence with the best ones, if it is better than what there is of its kind about the same event and part of the world."""
    fit = next((i for i, event in enumerate(events) if fits(event, one)), None)
    if fit is None and not one['points']:
        return
    key = one['kind'], fit, *(int(x // 15) for x in one['places'][0][:2])
    before = best.get(key, one)
    best[key] = (before if before['rank'] >= one['rank'] else one) | {'points': max(before['points'], one['points'])}


def tells(parts, issued, events, tongue=ENGLISH, home=None, kind=None):
    """The same for those who write about a whole country or continent: for each kind of weather the best sentence about each part of it.
    parts: titles, which may name days and regions, each with the text below it. home: what it is about if it names no place, as
    [longitude, latitude, how many km around that]. kind: see weigh()."""
    best = {}
    for title, body in parts:
        named, places = regions.find(title, tongue.code), []
        for sentence, paragraph in sentences(body, tongue):
            head = re.match(r'\.\.\.(.{4,150}?)\.\.\.', paragraph)
            if head:
                places = regions.find(head[1], tongue.code)
            around = [home] if kind else regions.find(sentence, tongue.code) or named or ([home] if home else regions.find(paragraph, tongue.code) or places)
            if not around:
                continue
            one = weigh(re.sub(r'^\.\.\..{4,150}?\.\.\.\s*', '', sentence), (paragraph, title), issued, (home or around[0])[0], wanted(events, issued, around), tongue, kind)
            if one:
                sort(best, one | {'places': around[:MANY], 'issued': iso(issued)}, events)
    return list(best.values())


def products(text, until):
    """The discussions in what the archive sends. until: the latest that they can be from."""
    for one in text.split('\x01'):
        head = re.search(r'^(FX\w\w\d\d) (\w{4}) (\d\d)(\d\d)(\d\d)(?: (\w{3}))?\s*\n(AFD\w{3})\s*\n', one, re.M)
        if not head or head[2] not in OFFICES:
            continue
        code, office, day, hour, minute, more, name = head.groups()
        issued = issue(day, hour, minute, until)
        if issued:
            city = re.search(r'^National Weather Service +(\S[^\n]*?)\s*$', one, re.M)
            yield office, issued, f"{ARCHIVE}p.php?pid={issued:%Y%m%d%H%M}-{office}-{code}-{name}{f'-{more}' if more else ''}", re.sub(' +', ' ', city[1]) if city else '', one[head.end():]


def central(start, end, events):
    """What the centres wrote between two moments: as local()."""
    for code, office, day, hour, minute, product, body in re.findall(r'^((?:F[XO]|WT)\w\w\d\d) (K\w{3}|PHFO) (\d\d)(\d\d)(\d\d)[^\n]*\n(\w{5,6}) *\n([^\x01]*)', fetch(CENTRES, start, end), re.M):
        issued = issue(day, hour, minute, end)
        if issued and product in CENTRES:
            at = product.startswith('TCD') and abroad.spot(body, r'\bINIT\s+\d\d/\d{4}Z')
            told = cyclone(at, [('', body.partition('Key Messages:')[0])], issued, events) if at else [] if product.startswith('TCD') else tells([('', body)], issued, events)
            valid = product == 'PMDEPD' and re.search(r'^Valid \d\dZ \w{3} (\w{3} \d\d \d{4})', body, re.M)  # what it says about earlier days is about somebody else's forecast
            if valid:
                first = iso(dt.datetime.strptime(valid[1], '%b %d %Y'))
                told = [one | {'from': one['from'] and max(one['from'], first)} for one in told if not one['until'] or one['until'] > first]
            url = f'{ARCHIVE}p.php?pid={issued:%Y%m%d%H%M}-{office}-{code}-{product}'
            yield product, issued, [one | {'by': CENTRES[product], 'office': product, 'url': url} for one in told]


def cyclone(at, parts, issued, events):
    """What is written about one tropical cyclone, as tells()."""
    return tells(parts, issued, events, home=[*at, REACH], kind='cyclone')


def typhoons(now, events):
    """What the Joint Typhoon Warning Center wrote about each cyclone that there is, by the name of the file."""
    for url, put in abroad.typhoons(ask(f'{abroad.RELAY}wd/', QUICK, (None,)).decode('utf-8', 'replace')):
        if now - put < abroad.LASTS:
            when, at, parts = abroad.typhoon(ask(url, QUICK, (None,)).decode('ascii', 'replace')) or (None, None, None)
            issued = when and issue(*when, now)
            if issued:
                yield url.rpartition('/')[2], [one | {'by': 'Joint Typhoon Warning Center', 'url': url} for one in cyclone(at, parts, issued, events)]


def service(name, now, events):
    """What the weather service of another country writes."""
    who, found = abroad.SERVICES[name], []
    for url, page in who.pages.items():
        issued, parts = who.read(ask(url, QUICK, (None,)))
        if issued and now - issued < abroad.LASTS:
            issued = min(issued, now)  # some give the time that it is for
            told = tells(parts, issued, events, who.tongue, who.home)
            found += [one | {'by': who.by, 'url': page or url} | ({'lang': who.tongue.code} if who.tongue is not ENGLISH else {}) for one in told]
    return found


def issue(day, hour, minute, until):
    """When something was written, by the day of the month and the time. until: the latest that it can be. Or None, if that is days ago."""
    for back in range(4):
        moment = (until - dt.timedelta(days=back)).replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
        if moment.day == int(day) and moment <= until + dt.timedelta(minutes=30):
            return moment
    return None


def fetch(products, start, end):
    """All of these products from between two moments, with a \\x01 before each."""
    query = [*(('pil', product) for product in products), ('sdate', f'{start:%Y-%m-%dT%H:%M}Z'), ('edate', f'{end:%Y-%m-%dT%H:%M}Z'), ('limit', 9999), ('fmt', 'text')]
    return ask(f'{ARCHIVE}cgi-bin/afos/retrieve.py?{urllib.parse.urlencode(query)}').decode('utf-8', 'replace')


def local(start, end, events):
    """What the local offices of the US wrote between two moments. events: those that are known, see says()."""
    found = list(products(fetch(['AFD'], start, end), end))
    if end - start >= PART / 2 and len(found) < FEW:
        raise OSError(f'only {len(found)} discussions from {start} to {end}')
    for office, issued, url, city, body in found:
        yield office, issued, [
            one | {'by': f'National Weather Service, {city}'.rstrip(', '), 'office': office, 'url': url} for one in says(body, issued, OFFICES[office], events)
        ]


def latest(found):
    """When the newest of some sentences was written."""
    return moment(max(one['issued'] for one in found))


def newest(kept, found):
    """Add what offices wrote to what is known of each: only its last discussion with anything in it counts, for as long as it is new."""
    for office, issued, some in sorted(found, key=lambda one: one[1]):  # the archive has the last one first
        if office in kept and issued < latest(kept[office]):
            continue
        if some or office in kept and issued - latest(kept[office]) > BACK / 2:
            kept[office] = some
        if office in kept and not kept[office]:
            del kept[office]


def read(now, kept, events):
    """What forecasters wrote lately, about the events or out of the ordinary. kept: what this has to remember until the next time, which is changed: until, up to when all has
    been read, offices, what each says, asked, when those outside of the US were asked, and old, what they said before, because nobody has an archive of that."""
    stop, offices, asked = time.monotonic() + TIME, kept.setdefault('offices', {}), kept.setdefault('asked', {})
    before = {office: found for office, found in offices.items() if office not in OFFICES and office not in CENTRES}
    for name in [*abroad.SERVICES, 'JTWC']:
        if time.monotonic() > stop - TIME / 2 or name in asked and now - moment(asked[name]) < EACH:
            continue
        try:
            for office, found in typhoons(now, events) if name == 'JTWC' else [(name, service(name, now, events))]:
                offices[office] = [one | {'office': office} for one in found]
            asked[name] = iso(now)
        except Exception as error:  # they may change what it looks like at any time
            print(f'what {name} writes: {error!r}', file=sys.stderr)
    start = max(now - BACK, moment(kept['until']) - AGAIN) if 'until' in kept else now - BACK
    try:
        newest(offices, central(start, now, events))
        while start < now and time.monotonic() < stop:
            end = min(now, start + PART)
            newest(offices, local(start, end, events))
            kept['until'], start = iso(end), end
        failed = None
    except (OSError, http.client.HTTPException) as error:
        failed = error
    for office in [office for office, found in offices.items() if not found or now - latest(found) > (BACK if office in OFFICES else abroad.LASTS)]:
        del offices[office]
    here = {one['text'] for found in offices.values() for one in found}
    old = {one['text']: one for one in [*kept.get('old', []), *(one for found in before.values() for one in found if one['points'] != 1 and one['until'])]}
    kept['old'] = [one for one in old.values() if one['text'] not in here and now - moment(one['issued']) < KEEP][-MOST:]
    if failed:
        raise failed


def of_day(day, events):
    """What stood out of all that was written on a day that is over: of each kind of weather the best sentence in each part of the
    country. events: what there was on that day."""
    start, offices, chosen = dt.datetime.combine(day, dt.time(), UTC), {}, []
    newest(offices, central(start, start + DAY, events))
    for part in range(4):
        newest(offices, local(start + part * PART, start + (part + 1) * PART, events))
    for one in sorted((one for found in offices.values() for one in found if one['points'] != 1), key=lambda one: -one['rank']):
        if not any(one['kind'] == other['kind'] and news.apart(one['places'][0][:2], [other['places'][0][:2]])[0] < APART for other in chosen):
            chosen.append(one)
    return chosen


def family(one):
    return {'flood': 'rain', 'ice': 'snow', 'low': 'wind', 'cyclone': 'wind'}.get(one['kind'], one['kind'])


def fits(event, one):
    """Whether what a forecaster wrote is about an event."""
    if one['kind'] not in GOES.get(event['kind'], ()) or not there(event, one['places']):
        return False
    start, end, issued = (moment(when) for when in (event['from'], event['until'], one['issued']))
    if one['from']:
        return moment(one['from']) < end and moment(one['until']) > start and issued < end
    return start - DAY < issued < end


def said(one):
    """What a card shows of it."""
    return {'text': one['text'], 'by': one['by'], 'at': one['issued'], 'url': one['url']} | ({'lang': one['lang']} if 'lang' in one else {})


def quote(event, found):
    """The best of what forecasters wrote about an event, and how many offices wrote that it is out of the ordinary. Or None."""
    near = [one for one in found if fits(event, one)]
    clear = [one for one in near if one['rank'] > UNREADABLE]
    if not clear:
        return None
    best = max(clear, key=lambda one: one['rank'] - news.apart(event['at'], [place[:2] for place in one['places']]).min() / 500 - (event['kind'] != 'storm' and GOES[event['kind']].index(one['kind'])))
    return said(best), len({one['office'] for one in near if one['points'] >= 2})


def alone(found, events, now):
    """Events that only forecasters write about: where one says that something is truly rare, or several offices next to each other
    that it is at or near a record. What names no days is about a whole season, or about what has been. events: those that there are already."""
    left = [one for one in found if one['points'] >= 2 and one['kind'] in ALONE and one['until'] and moment(one['until']) > now and not any(fits(event, one | {'places': [[*place[:2], place[2] * 2] for place in one['places']]}) for event in events)]
    groups = []
    for one in sorted(left, key=lambda one: -one['rank']):
        for group in groups:
            if family(one) == family(group[0]) and news.apart(one['places'][0][:2], [other['places'][0][:2] for other in group]).min() < APART:
                group.append(one)
                break
        else:
            groups.append([one])
    made = []
    for group in groups:
        offices = len({one['office'] for one in group})
        sure = max(one['points'] for one in group) >= RARE and group[0]['rank'] >= PLAIN
        if not sure and offices < SEVERAL:
            continue
        best = max(group, key=lambda one: (one['rank'] > UNREADABLE, one['points'] >= RARE, one['rank']))
        if best['rank'] <= UNREADABLE:
            continue
        made.append({
            'kind': ALONE[best['kind']], 'at': best['places'][0][:2], 'spots': [list(at) for at in {tuple(one['places'][0][:2]) for one in group}],
            'from': max(best['from'], best['issued']), 'until': best['until'],
            'said': said(best), 'offices': offices, 'news': [], 'reports': 0, 'did': [],
        })
    return made
