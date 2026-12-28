"""What forecasters write about weather that is out of the ordinary, for update_unusual.py.

With their forecasts, the 122 local offices of the US National Weather Service publish a discussion several times a day: what they
expect, why, and how it compares with other years. Iowa State University keeps all of them (https://mesonet.agron.iastate.edu),
which needs no key. This looks for the sentences that say that something is rare, or at or near a record, and leaves out those
that say that it is not, or perhaps. What is kept of a sentence is always word for word.
"""
import datetime as dt
import functools
import http.client
import json
import pathlib
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import news
import regions
from update_weather import UTC

ARCHIVE = 'https://mesonet.agron.iastate.edu/'
BACK = dt.timedelta(hours=18)  # do not read anything older. Each office writes at least twice a day
AGAIN = dt.timedelta(hours=1)  # what can come in late
PART = dt.timedelta(hours=6)  # how much to ask for at once
TIME = 45  # seconds for all of it
LONGEST = 330  # characters of a quote
REACH = 350  # km from an office to an event it can have written about
# Those that write about more than their part of the US: the name of the product, and who it is.
CENTRES = {
    'PMDSPD': 'Weather Prediction Center of the US', 'QPFHSD': 'Weather Prediction Center of the US', 'PMDEPD': 'Weather Prediction Center of the US',
    'PMDSA': 'International desk of the US Weather Prediction Center', 'PMDCA': 'International desk of the US Weather Prediction Center',
}
APART = 500  # km between two of the same day and kind that are both kept
DAY = dt.timedelta(days=1)
# What forecasters write about that goes with each kind of event, the best first.
GOES = {
    'heat': ('warmth', 'drought'), 'warmth': ('warmth',), 'cold': ('cold',), 'rain': ('rain', 'flood'), 'snow': ('snow', 'ice'), 'wind': ('wind', 'low'),
    'low': ('low', 'wind'), 'high': ('high',), 'dust': ('dust', 'wind'), 'storm': ('storm', 'low', 'wind', 'rain', 'snow', 'ice'), 'flood': ('flood', 'rain'),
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

MONTHS = 'january february march april may june july august september october november december'.split()
DAYS = 'monday tuesday wednesday thursday friday saturday sunday'.split()
MONTH = '(?:' + '|'.join(MONTHS) + ')'
SPREAD = r'(?:sigma|stdevs?|std\.?(?: devs?)?|sds?|standard dev\w*)'
# What says that something is out of the ordinary, and how much that counts.
SIGNS = [(points, re.compile(rf'\b(?:{words})', re.I)) for points, words in (
    (4, r"unprecedented|all.time (?:\w+ ){0,3}records?|(?:warm|mild|cold|wett|dri|strong|deep|heavi|high|low)est (?:\w+ ){0,4}(?:ever|of all time)\b|never (?:before )?(?:been )?(?:seen|observed|recorded|happened)|"
        r"historic (?:\w+ )?(?:event|flood\w*|rain\w*|snow\w*|storm|blizzard|heat|cold|winds?|crests?|levels?|stretch|wave)"),
    (3, rf"record (?:river )?(?:flood\w*|crests?|stages?)|(?:very|extremely|quite|exceedingly|exceptionally|incredibly) rare|once.in.a.\w+|(?:new |{MONTH} )monthly records?|{MONTH} (?:\w+ )?records?\b|records? (?:\w+ ){{0,2}}for (?:the (?:entire )?month\b|the (?:season|winter|summer)\b|{MONTH}\b(?! \d))|"
        rf"as \w+ as (?:i|we)(?:'ve| have) (?:ever )?seen|(?:50|100|200|500|1000).?(?:year|yr)\b(?! (?:flood ?plain|normal))|(?:\w+est) (?:\w+ ){{0,3}}(?:in|of|during) (?:the )?(?:entire )?(?:month of )?{MONTH}\b(?! \d)|"
        r"(?:warm|cold|wett|dri|snowi|strong|deep|windi|larg|heavi|high|low|mild|hott)est\b[^.;]{0,60}?\b(?:in (?:over |more than |nearly |at least |about )?(?:\d\d+ years|decades|(?:a|several|two|three|four) decades?)|(?:since|back to) (?:\w+ ){0,2}(?:1[89]\d\d|200\d|201\d))"),
    (2, r"(?<!be )(?<!are )(?<!is )(?<!was )(?<!were )rare(?! (?:with|in|and|but|air|earth|to))\b|rare (?:for|event)|on record\b|(?:near.|at.or.near.)?record.(?:break|sett|shatter|challeng|warm|high|low|cold|heat|rain|snow|daily|max|min|pwat|precipit|moist|wind|temp|level|territor|value|pressure|mslp|dry)\w*|"
        rf"(?:break|set|tie|exceed|challeng|approach|near|threaten|rival|shatter|smash|at or above)\w* (?:\w+ ){{0,3}}records?\b|(?:[5-9]|1\d)(?:\.\d+)?\+? ?{SPREAD}\b"),
    (1, rf"4(?:\.\d+)?\+? ?{SPREAD}\b|exceptional\w*|extraordinar\w*|unusual\w*|unseasonabl\w*|(?:highly|extremely|very|incredibly) anomalous|remarkabl[ey]|99(?:\.\d+)?(?:th)? percentile|climatological max\w*|abnormal\w*"),
)]
# What only says that it will be a lot. That is enough for a quote about an event that was found in another way.
MUCH = re.compile(r"\b(?:heavy|heaviest|strong(?:er|est)?|powerful|significant|major|dangerous|widespread|intense|damaging|impactful|deep(?:en\w*)?|well (?:above|below)|much (?:above|below)|bitter\w*|feet of|blizzard|severe|extreme\w*)\b", re.I)
# What it is about. The first of two at the same place counts.
KINDS = {kind: re.compile(rf'\b(?:{words})', re.I) for kind, words in {
    'high': r"high pressure|surface high\b",
    'low': r"record low (?:value|pressure|mslp|height)s?|low pressure|central pressure|mslp|(?:low|cyclone) of this|bomb\w*|surface (?:low|cyclone)\b|cyclogenesis",
    'ice': r"freezing rain|ice storm|ice accum\w*|icing",
    'snow': r"snow\w*|blizzard",
    'flood': r"flood\w*|crests?|river levels?|(?:storm|tidal|coastal) surge|high tides?",
    'rain': r"rain\w*|wett(?:est|er)|precip\w*|pwats?|pws?|moist\w*|qpf|atmospheric river|ivt|downpours?",
    'wind': r"wind(?!.chill)\w*|gust\w*|jet|llj",
    'warmth': r"warm\w*|mild\w*|heat\w*|hott?\w*|record highs?|highs?\b(?= (?:temp|min)|s)|(?:hi|high).?min\w*|balmy|max temp\w*|dew ?points?|temperatures? (?:\w+ ){1,4}(?:[6-9]|1[012])0s",
    'cold': r"cold\w*|frigid|arctic|wind.chills?|record lows?(?! (?:value|pressure|mslp|height))|lows?\b(?= temp|s)|chill\w*|freez\w*|min temp\w*",
    'storm': r"severe|tornad\w*|supercell\w*|hail|thunderstorms?|instability|cape|shear",
    'dust': r"dust\w*|haboobs?",
    'drought': r"dri(?:est|er)|dry\w*|drought|humidit\w*",
}.items()}
# What says that it will not be, or perhaps, or that it was in another year.
NOT = re.compile(
    r"^should\b|\bnear zero|\bdropped to|\bTAFs?\b|\baviation\b|\bwarning in effect|\bnot\b(?! only| just)|n't\b|\bno\b(?! doubt)|\bnor\b|\bneither|\bunlikely|\bshy\b|\bshort of|\bbelow (?:\w+ )?record|\bout of reach|\brather than|\bless than|\bcannot|\blow(?:er)? (?:confidence|chance|probab)|\btoo (?:early|soon)|\bif\b|\bunless|"
    r"\bdegrees (?:off|from|below|shy|lower|away)|\bwithin (?:a |\d|one|two|three)|\bmiss(?:ed|ing)?\b|\bprevious|\bstanding record|\bdoubt|\bthis time in|\bafter record|\bfollowing (?:the )?(?:near.)?record|\bdone with|\bonly a\b|\bwould take|\bhistorically|\bin contrast|\bcompared to",
    re.I)
# Words that only those in the trade know. Another sentence is better.
JARGON = re.compile(
    rf"\b(?:PWATs?|PWs?|IVT|{SPREAD}|EFI|SOTs?|NAEFS|GEFS|ECENS|EPS|ENS|NBM|QPF|MSLP|LLJ|H[2578]5?0?|[2578][05]0 ?(?:mb|hpa)?|WAA|CAA|CWA|FA|mb|kts?|dam|heights?|hghts|climo\w*|anomal\w*|percentile|isentropic|advect\w*|\w*baric|shortwave|troughs?|"
    r"CONUS|LREF|HREF|ARI|warm sector|ensembles?|guidance|synoptic\w*|jet|kinematic\w*|v-component|meridional|fetch|ridg\w*|FROPA|GFS|ECMWF|sounding\w*|progged|upstream|PoPs?)\b")
SKIPPED = re.compile(r'aviation|marine|climate|watches|warnings|advisories|preliminary|temps|beach|tides|equipment|update\b.*z\b|\$\$', re.I)
SOON = re.compile(
    rf"\b(?P<last>last|past|since|yesterday)?\s*(?:(?P<today>today|this (?:morning|afternoon|evening)|tonight|overnight|currently|now)|(?P<tomorrow>tomorrow)|(?P<day>{'|'.join(DAYS)}|mon|tues?|wed|thurs?|fri|sat|sun)(?:day)?s?\b|(?P<weekend>(?:next |this |upcoming )?weekend)|"
    rf"(?P<feast>christmas eve|christmas day|christmas|new year.?s eve|new year.?s day)|(?P<month>{'|'.join(MONTHS)}|{'|'.join(month[:3] for month in MONTHS)})\.? (?P<date>\d\d?)(?:st|nd|rd|th)?\b(?!%|°|\s*(?:degrees|inch|mph))|the (?P<only>\d\d?)(?:st|nd|rd|th)\b(?! (?:percentile|perc|century)))", re.I)
LONG = re.compile(rf"\b(?:winter|summer|spring|autumn|season\b|year.to.date|(?:month|year) so far|{MONTH}s on record|(?:warm|cold|wett|dri|snowi)est {MONTH}|top.(?:\d+|five|ten|three) )", re.I)  # not about some days
PAST = re.compile(r"\b(?:was|were|has been|have been|had|broke|set|tied|reached|saw|fell|exceeded|climbed|observed|recorded)\b", re.I)
COMING = re.compile(r"\b(?:will|would|could|may|might|can|should|expect\w*|forecast\w*|likely|possib\w*|potential\w*|probab\w*|chances?|looks?|continues?|to (?:be|reach|break|set))\b", re.I)
FEASTS = {'christmas eve': (12, 24), 'christmas day': (12, 25), 'christmas': (12, 25), "new year's eve": (12, 31), "new year's day": (1, 1)}

RARE = 3  # points from which on one office is enough for an event of its own
SEVERAL = 4  # how many of them have to write about a record of the day for that
PLAINLY = .7  # how much it counts that a sentence is easy to read
MANY = 5  # how many regions one sentence can be about
PLAIN = 1.5  # the least rank of a sentence that is to say it all
# What an event of its own is called.
ALONE = {'warmth': 'warmth', 'cold': 'cold', 'rain': 'rain', 'snow': 'snow', 'wind': 'wind', 'low': 'low', 'high': 'high', 'storm': 'storm', 'flood': 'flood', 'drought': 'drought', 'ice': 'ice', 'dust': 'dust'}


COMMON = {'Normal', 'Lake', 'Central', 'Midwest', 'Summit', 'Mountain', 'Mountain View', 'Florida', 'Washington', 'California', 'Nevada', 'Kansas', 'Delaware', 'Indiana', 'Wyoming'}  # names of towns that are more often something else


def ask(url):
    for wait in (2, 5, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'globe-updater/1'}), timeout=40) as answer:
                return answer.read().decode('utf-8', 'replace')
        except (OSError, http.client.HTTPException) as error:
            if wait is None or isinstance(error, urllib.error.HTTPError) and error.code < 500:
                raise
            time.sleep(wait)


def iso(when):
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def moment(when):
    return dt.datetime.fromisoformat(when)


def sentences(text):
    """The sentences of a text whose lines are broken anywhere, each with the others of its paragraph."""
    for paragraph in re.split(r'\n\s*\n|\n(?=\s*(?:[-*•]|\d[.)]) )|&&', text):
        paragraph = re.sub(r'(?<=[a-z])- (?=[a-z])', '-', re.sub(r'\s+', ' ', paragraph)).strip(' -*•')
        paragraph = re.sub(r'^\(?\d[.)] |^(?!\.)[^.]{2,40}\.\.\.(?=[A-Z][a-z])', '', paragraph)
        for sentence in re.split(r'(?<=[a-z0-9)%"”][.!?])\s+(?=[A-Z"“(])', paragraph):
            yield sentence.strip(), paragraph


def signs(sentence):
    return sorted(((points, found.start(), found.end()) for points, words in SIGNS for found in words.finditer(sentence)), key=lambda one: (-one[0], one[1]))


def about(sentence, start, end):
    """The kind of weather that is out of the ordinary: the one named there, or else closest to it. What comes after counts more."""
    best = None
    for kind, words in KINDS.items():
        for found in words.finditer(sentence):
            away = 0 if start <= found.start() < end else 2 + found.start() - end if found.start() >= end else 4 + 2 * max(0, start - found.end())
            if away < 90 and (best is None or away < best[0]):
                best = away, kind
    return best and best[1]


def judge(sentence):
    """How far out of the ordinary something is by a sentence, 0 if it is only a lot, and what kind of weather it is. Or None."""
    if len(sentence) < 25 or sentence.endswith(':') or not re.search('[a-z]', sentence) or NOT.search(sentence):
        return None
    found = signs(sentence) or [(0, *one.span()) for one in MUCH.finditer(sentence)]
    if not found:
        return None
    (points, start, end), others = found[0], [one for one in found if one[1] >= found[0][2] or one[2] <= found[0][1]]
    kind = about(sentence, start, end)
    return kind and (points + (points >= RARE and any(one[0] > 1 for one in others)), kind)


def plainness(sentence):
    """How well a sentence reads, the more the better."""
    return -min(4, len(JARGON.findall(sentence))) - max(0, len(sentence) - 200) / 60 - (len(sentence) < 45)


def short(sentence):
    """At most LONGEST characters of it."""
    return sentence if len(sentence) <= LONGEST else sentence[:LONGEST].rsplit(' ', 1)[0].rstrip(',;:-') + ' …'


def when(text, issued, east):
    """The first and the last day that a text names, as the moments when the first begins and the last ends. Or None. What has
    happened may go on, so that lasts until a day after it was written."""
    local, happened = issued + dt.timedelta(hours=east / 15), PAST.search(text) and not COMING.search(text)
    today, days = local.date(), []
    for found in SOON.finditer(text):
        if found['last']:
            continue
        if found['today']:
            days.append(today)
        elif found['tomorrow']:
            days.append(today + dt.timedelta(days=1))
        elif found['weekend']:
            first = today + dt.timedelta(days=(5 - today.weekday()) % 7 if today.weekday() < 6 else 6 if 'next' in found['weekend'].lower() else 0)
            days += [first, first + dt.timedelta(days=first.weekday() == 5)]
        elif found['only']:
            days += [day for day in (today + dt.timedelta(days=ahead) for ahead in range(15)) if day.day == int(found['only'])]
        elif found['day']:
            day = next(i for i, day in enumerate(DAYS) if day.startswith(found['day'].lower()[:3]))
            days.append(today - dt.timedelta(days=(today.weekday() - day) % 7) if happened else today + dt.timedelta(days=(day - today.weekday()) % 7))
        else:
            month, day = FEASTS[found['feast'].lower().replace('’', "'")] if found['feast'] and found['feast'].lower().replace('’', "'") in FEASTS else (1, 1) if found['feast'] else (next(i for i, name in enumerate(MONTHS, 1) if name.startswith(found['month'].lower()[:3])), int(found['date']))
            for year in (today.year, today.year + 1):
                try:
                    if dt.timedelta(0) <= dt.date(year, month, day) - today < dt.timedelta(days=15):
                        days.append(dt.date(year, month, day))
                except ValueError:
                    pass
    if not days:
        return None
    start = lambda day: dt.datetime.combine(day, dt.time(), UTC) - dt.timedelta(hours=round(east / 15))
    return start(min(days)), issued + DAY if happened else start(max(days) + dt.timedelta(days=1))


@functools.lru_cache(1)
def towns():
    """The names of cities, towns and US counties, and where each is."""
    known, folder = {}, pathlib.Path(__file__).parent.parent / 'site/data'
    for name, file in (('counties', 'counties.json'), ('towns', 'towns.json'), ('cities', 'cities.json')):
        for one in json.loads((folder / file).read_text(encoding='utf-8')):
            title, east, north = (one['n'], one['lon'], one['lat']) if name == 'counties' else one[:3]
            if len(title) > 3 and title not in COMMON:
                known.setdefault(title + ' County' * (name == 'counties'), []).append([east, north])
    return known


def place(sentence, at, reach=REACH):
    """Where the first town or county is that a sentence names, if that is not too far from an office. Otherwise the office."""
    words = list(re.finditer(r"[^\W\d_][\w'’.-]*[^\W_]", sentence))
    for first, word in enumerate(words):
        if word[0][0].isupper():
            for last in range(min(first + 3, len(words)) - 1, first - 1, -1):
                spots = towns().get(sentence[word.start():words[last].end()])
                if spots and (first or last):
                    away = news.apart(at, spots)
                    if away.min() < reach:
                        return [round(x, 1) for x in spots[int(away.argmin())]]
    return at


def there(event, places):
    """Whether an event is at one of some places, which are [longitude, latitude, how many km around that]."""
    return any(news.apart(place[:2], [event['at'], *event.get('spots', ())]).min() < place[2] for place in places)


def wanted(events, issued, places):
    """The kinds of weather of the events that somebody may be writing about who writes about these places."""
    return {kind for event in events if event['kind'] in GOES and moment(event['until']) > issued and there(event, places) for kind in GOES[event['kind']]}


def weigh(sentence, contexts, issued, east, near):
    """What is kept of a sentence, but for who wrote it and where that is, or None. contexts: other texts that may say when it is. near: from wanted()."""
    points, kind = judge(sentence) or (0, None)
    days = None if LONG.search(sentence) else next(filter(None, (when(text, issued, east) for text in (sentence, *contexts))), None)
    if not kind or not points and (kind not in near or not days):
        return None
    return {'kind': kind, 'points': points, 'text': short(sentence), 'from': days and iso(days[0]), 'until': days and iso(days[1]), 'rank': round(points + plainness(sentence) * PLAINLY + (days is not None) * .2, 2)}


def says(text, issued, at, events):
    """What a discussion says is out of the ordinary: for each kind of weather the sentence that says it best. If nothing does, one
    that says it will be a lot, but only if it can be about one of the events. at: where the office is."""
    best, near = {}, wanted(events, issued, [[*at, REACH]])
    for part in re.split(r'^\.(?=[A-Z])', text, flags=re.M)[1:]:
        title, _, body = part.partition('...') if '...' in part.partition('\n')[0] else part.partition('\n')
        if SKIPPED.search(title):
            continue
        for sentence, paragraph in sentences(body):
            one = weigh(sentence, (paragraph, title), issued, at[0], near)
            if one:
                before = best.get(one['kind'], one)
                best[one['kind']] = (before if before['rank'] > one['rank'] else one | {'places': [[*place(sentence, at), REACH]]}) | {'points': max(before['points'], one['points'])}
    return list(best.values())


def tells(text, issued, events):
    """The same for a centre that writes about a whole continent: for each kind of weather the best sentence about each part of it."""
    best, places = {}, []
    for sentence, paragraph in sentences(text):
        title = re.match(r'\.\.\.(.{4,150}?)\.\.\.', paragraph)
        if title:
            places = regions.find(title[1])
        around = regions.find(sentence) or places or regions.find(paragraph)
        if not around:
            continue
        one = weigh(re.sub(r'^\.\.\..{4,150}?\.\.\.\s*', '', sentence), (paragraph,), issued, around[0][0], wanted(events, issued, around))
        key = one and (one['kind'], *(int(x // 15) for x in around[0][:2]))
        if one and (key not in best or one['rank'] > best[key]['rank']):
            best[key] = one | {'places': around[:MANY]}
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
    for code, office, day, hour, minute, product, body in re.findall(r'^(F[XO]\w\w\d\d) (KW\w\w) (\d\d)(\d\d)(\d\d)[^\n]*\n(\w{5,6}) *\n([^\x01]*)', fetch(CENTRES, start, end), re.M):
        issued = issue(day, hour, minute, end)
        if issued and product in CENTRES:
            url = f'{ARCHIVE}p.php?pid={issued:%Y%m%d%H%M}-{office}-{code}-{product}'
            yield product, issued, [one | {'by': CENTRES[product], 'office': product, 'issued': iso(issued), 'url': url} for one in tells(body, issued, events)]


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
    return ask(f'{ARCHIVE}cgi-bin/afos/retrieve.py?{urllib.parse.urlencode(query)}')


def local(start, end, events):
    """What the local offices of the US wrote between two moments. events: those that are known, see says()."""
    for office, issued, url, city, body in products(fetch(['AFD'], start, end), end):
        yield office, issued, [
            one | {'by': f'National Weather Service, {city}'.rstrip(', '), 'office': office, 'issued': iso(issued), 'url': url} for one in says(body, issued, OFFICES[office], events)
        ]


def newest(kept, found):
    """Add what offices wrote to what is known of each: only its last discussion with anything in it counts, for as long as it is new."""
    for office, issued, some in found:
        if some or office in kept and issued - moment(kept[office][0]['issued']) > BACK / 2:
            kept[office] = some
        if office in kept and not kept[office]:
            del kept[office]


def read(now, kept, events):
    """What forecasters wrote lately, about the events or out of the ordinary. kept: what this has to remember until the next time, which is changed: until, up to when all has
    been read, and offices, what each says."""
    stop, offices = time.monotonic() + TIME, kept.setdefault('offices', {})
    start = max(now - BACK, moment(kept['until']) - AGAIN) if 'until' in kept else now - BACK
    newest(offices, central(start, now, events))
    while start < now and time.monotonic() < stop:
        end = min(now, start + PART)
        newest(offices, local(start, end, events))
        kept['until'], start = iso(end), end
    for office in [office for office, found in offices.items() if now - moment(found[0]['issued']) > BACK]:
        del offices[office]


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
    return {'flood': 'rain', 'ice': 'snow', 'low': 'wind'}.get(one['kind'], one['kind'])


def fits(event, one):
    """Whether what a forecaster wrote is about an event."""
    if one['kind'] not in GOES.get(event['kind'], ()) or not there(event, one['places']):
        return False
    start, end, issued = (moment(when) for when in (event['from'], event['until'], one['issued']))
    if one['from']:
        return moment(one['from']) < end and moment(one['until']) > start and issued < end
    return start - DAY < issued < end


def quote(event, found):
    """The best of what forecasters wrote about an event, and how many offices wrote that it is out of the ordinary. Or None."""
    near = [one for one in found if fits(event, one)]
    if not near:
        return None
    best = max(near, key=lambda one: one['rank'] - news.apart(event['at'], [place[:2] for place in one['places']]).min() / 500 - 2 * (one['kind'] != GOES[event['kind']][0]))
    return {'text': best['text'], 'by': best['by'], 'at': best['issued'], 'url': best['url']}, len({one['office'] for one in near if one['points'] >= 2})


def alone(found, events, now):
    """Events that only forecasters write about: where one says that something is truly rare, or several offices next to each other
    that it is at or near a record. events: those that there are already."""
    left = [one for one in found if one['points'] >= 2 and one['kind'] in ALONE and (one['until'] is None or moment(one['until']) > now) and not any(fits(event, one | {'places': [[*place[:2], place[2] * 2] for place in one['places']]}) for event in events)]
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
        best = max(group, key=lambda one: (one['points'] >= RARE, one['rank']))
        made.append({
            'kind': ALONE[best['kind']], 'at': best['places'][0][:2], 'spots': [list(at) for at in {tuple(one['places'][0][:2]) for one in group}],
            'from': max(best['from'] or best['issued'], best['issued']), 'until': best['until'] or iso(moment(best['issued']) + DAY),
            'said': {'text': best['text'], 'by': best['by'], 'at': best['issued'], 'url': best['url']}, 'offices': offices, 'news': [], 'reports': 0, 'did': [],
        })
    return made
