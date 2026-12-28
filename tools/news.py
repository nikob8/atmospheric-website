"""Headlines about unusual weather, fires and bad air from all over the world, for update_unusual.py.

GDELT (https://www.gdeltproject.org) reads the news of the world, and every 15 minutes publishes a list of what it has read,
with the title, the topics and the places of each article. That needs no key. What counts here is the title: it has to name
a kind of weather and say that it is out of the ordinary, in one of six languages. For a fire, bad air or a volcano it is
enough that it does harm, but then the story only counts next to one that was found in another way.
"""
import concurrent.futures
import datetime as dt
import html
import http.client
import io
import re
import time
import unicodedata
import urllib.error
import urllib.request
import zipfile

import numpy as np

from update_weather import UTC

SOURCES = 'https://data.gdeltproject.org/gdeltv2/', 'https://storage.googleapis.com/data.gdeltproject.org/gdeltv2/'  # GDELT will give up the second one
SORTS = {'english': '', 'translated': '.translation'}  # the lists that there are, with a part of their names
EVERY = dt.timedelta(minutes=15)
BACK = dt.timedelta(hours=12)  # do not read lists older than this
TIME = 75  # seconds for all of the lists. What is left waits for the next run
KEEP = dt.timedelta(hours=36)
FRESH = dt.timedelta(hours=24)  # how long after its last story something is still going on
FAR = 450  # km from one report to another of the same event
MANY = 6  # sites that have to report something before it counts as an event by itself

# In English, Spanish, Portuguese, French, German and Italian.
WEATHER = {
    'heat': r"heat ?waves?|heat|hottest|scorching|sweltering|heat dome|calor|canicule|chaleur|hitze\w*|rekordhitze|caldo|warmest|record warmth",
    'cold': r"cold (?:wave|snap|spell|blast|front)|(?:extreme|record|bitter|severe|intense) cold|coldest|arctic (?:blast|air|outbreak)|polar vortex|deep freeze|frigid|frío|frio|(?:vague de|grand) froid|kälte\w*|gelo|freddo",
    'snow': r"snow\w*|blizzards?|avalanches?|ice storm|nevadas?|nevascas?|avalanchas?|neige|schnee\w*|nevicat[ae]|neve",
    'rain': r"floods?|flooding|flooded|flash floods?|rains?|rainfall|rainstorms?|downpours?|deluge|cloudbursts?|landslides?|mudslides?|inundaci\w+|lluvias?|crecidas?|enchentes?|inundaç\w+|chuvas?|inondations?|pluies?|crues?|hochwasser|überschwemmung\w*|starkregen|alluvion[ei]|piogg[ei]a?|nubifragi\w*",
    'wind': r"(?:high|strong|damaging|fierce|gale.force|hurricane.force|record) winds?|gales?|windstorm|tornado(?:es)?|tornados|vendaval|vientos|ventos|vents? violents?|orkan\w*|sturmböen",
    'storm': r"storms?|nor.?easters?|thunderstorms?|hailstorms?|hail|cyclones?|typhoons?|hurricanes?|(?:extreme|severe|wild) weather|tormentas?|temporal|temporais|tempestades?|ciclón|ciclone|tempête|orages?|unwetter\w*|sturm\w*|maltempo|tempesta",
    'drought': r"droughts?|sequías?|secas?|sécheresse|dürre\w*|siccità",
    'fire': r"(?:wild|bush|forest|brush|grass|scrub)[ -]?fires?(?! (?:risk|danger|season|prevention|warning|conditions?|weather)\b)|incendios? (?:forestal(?:es)?|de vegetación)|inc[êe]ndios? floresta(?:l|is)|queimadas?|(?:feux?|incendies?) de (?:forêts?|brousse|végétation)|waldbr[äa]nde?n?|buschfeuer|buschbr[äa]nde?n?|incendi?o? boschiv[io]",
    'air': r"air quality|air pollution|smog|(?:toxic|hazardous|unhealthy) air|(?:toxic|hazardous|unhealthy|thick) haze|(?:wild|bush|forest)?fire smoke|smoke from|(?:dust|sand) ?storms?|saharan dust|aqi|pm ?2[.,]?5|calima|polvo (?:del sahara|sahariano)|(?:calidad|contaminación) del aire|qualidade do ar|poluição do ar|(?:qualité|pollution) de l.air|pollution atmosphérique|feinstaub\w*|luftqualität|luftverschmutzung|saharastaub|qualità dell.aria|inquinamento (?:dell.aria|atmosferico)|polveri sottili",
    'volcano': r"volcano(?:es)?|volcanic|volcaniques?|volcánic[oa]s?|volcán|volcanes|vulcão|volcans?|vulkan\w*|vulcano|erupt(?:s|ed|ing)?|[eé]ruptions?|erupción|erupção|eruzione",  # only with the topic, because violence erupts too
}
UNUSUAL = (
    r"record(?!ed|ing|er)(?:.breaking|s)?|unprecedented|historic|rare|rarest|unusual(?:ly)?|unseasonal(?:ly)?|unseasonabl[ey]|once.in|worst|heaviest|hottest|coldest|wettest|warmest|strongest|deadliest|deadly|"
    r"in (?:\d+|\w+ty) years|(?:in|for) (?:decades|a decade|a century|centuries)|extreme|exceptional(?:ly)?|freak|abnormal(?:ly)?|never.before|(?:red|highest|top) (?:alert|warning|code)s?|code red|state of emergency|catastrophic|"
    r"récord|históric[oa]s?|sin precedentes|insólit[oa]s?|atípic[oa]s?|inusual(?:es)?|extrem[oa]s?|alerta roja|estado de emergencia|en (?:\d+ años|décadas)|recorde|sem precedentes|incomum|alerta vermelho|em (?:\d+ anos|décadas)|"
    r"historique|exceptionnel(?:le|les|s)?|sans précédent|inédite?s?|extrême|alerte rouge|vigilance rouge|depuis \d+ ans|rekord\w*|historisch\w*|beispiellos\w*|außergewöhnlich\w*|ungewöhnlich\w*|höchste warnstufe|extrem\w*|seit \d+ jahren|"
    r"storic[oa]|eccezional[ei]|senza precedenti|estrem[oa]|allerta rossa|da \d+ anni"
)
# What makes a fire, bad air or a volcano worth a headline here.
HARM = (
    r"evacuat\w*|destroy\w*|kill\w*|dead|deaths?|dies|injur\w*|threat\w*|rag(?:es?|ing)|out of control|flee\w*|burn(?:s|ed|ing)|[eé]rupt\w*|erupci\w+|erupç\w+|eruzion\w*|vulkanausbruch|homes|houses|hectares|acres|smoke|hazardous|toxic|(?:very )?unhealthy|very poor|severe|chok\w+|p[ée]ssim\w+|"
    r"alerts?|schools?|warnings?|evacua\w+|arrasa\w*|consum\w+|hectáreas|muert\w+|viviendas|alerta|emergencia|fumaça|emergência|hectares|mort\w*|casas|évacu\w+|détrui\w+|maisons|fumées?|ravag\w+|"
    r"evakuier\w*|zerstör\w*|tote|hektar|häuser|rauch|evacuat[aei]|distrutt\w+|ettari|fumo|mort[ei]"
)
# Titles about something else, or about another time.
OTHER = (
    r"review|recap|look back|year in|of the year|of 2\d{3}|ago|anniversary|remember\w*|nostradamus|vanga|horoscope|film|movie|album|season tickets|match|cricket|football|nfl|nba|stocks?|shares|markets?|price|prices|recipes?|poll|election|trump|top \d+|"
    r"ice (?:agents?|raids?|detention|custody|deaths?)|museum|book|insurance|study|scientists|researchers|report finds|retrospectiva|resumen del año|balance|rückblick|bilan|rétrospective|estudio|estudo|étude|studie|studio"
)
# Fires, bad air and volcanoes that are over, but still in court. Only for those kinds, and the English words only in English.
PAST = r"arrest(?:ed|s)?|charged|accused|suspects?|arsonist|trial|judge|lawsuits?|sued|pleads?|sentenced|convicted|jailed|years? after"
JUICIO = r"detenid[oa]s?|juicio|condenad[oa]s?"
# What only says that there might be a fire.
MIGHT = re.compile(
    r"(?<!\w)(?:riesgo|peligro|risco|perigo|rischio|pericolo|risques?|danger|risk) (?:(?:muy|molto|très|very|extrem\w+|extrêmes?|estrem\w+|alt[oa]|máxim[oa]|massim[oa]|élevé|elevado|sévère) )*(?:de |di |d.|of )(?:los |the )?"
    r"(?:incendi\w*|inc[êe]ndi\w*|feux?|(?:wild|bush|forest )fires?)(?: (?:forestal(?:es)?|floresta(?:l|is)|boschiv[io]|de forêts?))?", re.I
)
SPAN = r"(?<!\w)(?:{})(?!\w)"
WEATHER = {kind: re.compile(SPAN.format(words), re.I) for kind, words in WEATHER.items()}
UNUSUAL, HARM, OTHER, PAST, JUICIO = (re.compile(SPAN.format(words), re.I) for words in (UNUSUAL, HARM, OTHER, PAST, JUICIO))
FAMILIES = {'fire', 'air'}, {'volcano'}, {'heat', 'drought'}, {'cold', 'snow', 'rain', 'wind', 'storm'}  # what goes together
ERUPTING = re.compile('VOLCAN|ERUPTION')  # in the topics
HARMFUL = {'fire', 'air', 'volcano'}
VAST = {'US', 'CA', 'RS', 'CH', 'BR', 'AS', 'IN', 'AR', 'MX', 'KZ', 'ID', 'CG', 'AG', 'SU'}  # countries, by their FIPS code, that are too big for a name alone to be a place
# The country that a site is from, by the end of its address. Also with FIPS codes.
HOME = dict(pair.split(':') for pair in (
    'ar:AR at:AU au:AS bo:BL br:BR ca:CA ch:SZ cl:CI co:CO cr:CS de:GM do:DR ec:EC es:SP fr:FR gt:GT hn:HO ie:EI in:IN it:IT mx:MX ni:NU nz:NZ pa:PM pe:PE pk:PK pt:PO py:PA sv:ES uk:UK uy:UY ve:VE za:SF'
).split())
# What countries are called in the other five languages, without accents, where that is another name than in English.
CALLED = {
    'AU': 'osterreich|autriche', 'BE': 'belgica|belgique|belgien|belgio', 'BL': 'bolivie|bolivien', 'CO': 'colombie|kolumbien', 'DA': 'dinamarca|danemark|danimarca', 'EC': 'equador|equateur',
    'EI': 'irlanda|irlande|irland', 'FI': 'finlandia|finlande|finnland', 'FR': 'francia|franca|frankreich', 'GM': 'alemania|alemanha|allemagne|deutschland|germania', 'GR': 'grecia|grece|griechenland',
    'HU': 'hungria|hongrie|ungarn|ungheria', 'IC': 'islandia|islande|island|islanda', 'IT': 'italia|italie|italien', 'JA': 'japon|japao|giappone', 'MO': 'marruecos|marrocos|maroc|marokko|marocco',
    'NL': 'holanda|pays-bas|niederlande|paesi bassi', 'NO': 'noruega|norvege|norwegen|norvegia', 'NZ': 'nueva zelanda|nova zelandia|nouvelle-zelande|neuseeland|nuova zelanda', 'PA': 'paraguai', 'PE': 'perou',
    'PL': 'polonia|pologne|polen', 'PO': 'portogallo', 'RO': 'rumania|romenia|roumanie|rumanien', 'RP': 'filipinas|philippinen|filippine', 'SF': 'sudafrica|africa do sul|afrique du sud|sudafrika',
    'SP': 'espana|espanha|espagne|spanien|spagna', 'SW': 'suecia|suede|schweden|svezia', 'SZ': 'suiza|suica|suisse|schweiz|svizzera', 'TH': 'tailandia|thailande', 'TU': 'turquia|turquie|turkei|turchia',
    'UK': 'reino unido|royaume-uni|grossbritannien|regno unito', 'UP': 'ucrania|ucraina',
}
TOPIC = re.compile(r'NATURAL_DISASTER|WEATHER|HEATWAVE|SNOW|FIRE|POLLUTION|SMOG|VOLCANO')


def kinds(title, english, topics):
    """The kinds of weather that a title calls unusual, and the fires, bad air and volcanoes that it says are unusual or do harm."""
    if english:
        title = re.sub(r'\bnevadas?\b', '', title, flags=re.I)  # which is snow in Spanish, and here the state
    title = MIGHT.sub(' ', title)
    unusual, over = UNUSUAL.search(title), (PAST if english else JUICIO).search(title)
    if not (unusual or HARM.search(title)) or OTHER.search(title):
        return []
    found = [kind for kind, words in WEATHER.items() if (not over if kind in HARMFUL else unusual) and words.search(title)]
    return [kind for kind in found if kind != 'volcano' or ERUPTING.search(topics)]


def plain(text):
    """In small letters and without accents."""
    return ''.join(c for c in unicodedata.normalize('NFKD', text.lower()) if not unicodedata.combining(c))


def place(places, title, english, site=''):
    """Where an article is mostly about: latitude and longitude, or None. A place in the title counts most, and after
    that the one the text names most often. When that is only a country, and not the one that the site is from, it has to
    be in the title, because small places are easily taken for another country."""
    spots, title = {}, plain(title)
    for number, one in enumerate(places.split(';')):
        part = one.split('#')
        if len(part) < 9 or not part[5] or not part[6]:
            continue
        level, name, country, region = part[0], plain(part[1].split(',')[0]), part[2], part[3]
        if region == 'USNV' and not english and re.search(r'\bnevad', title):  # which is snow in Spanish
            continue
        home = HOME.get(site.rsplit('.', 1)[-1], country if english else None)
        spot = spots.setdefault(region if level != '1' else country, {'count': 0, 'names': {}, 'vague': True})
        named = name in title or re.search(rf"\b(?:{CALLED.get(country, name)})\b", title)
        spot['vague'] = spot['vague'] and level == '1' and (country in VAST or country != home and not named)
        weight = 1 + 8 * (len(name) > 3 and name in title) + .5 * (number == 0)
        spot['count'] += weight * (.6 if level == '1' else 1)
        at = float(part[5]), float(part[6])
        spot['names'][at] = spot['names'].get(at, 0) + weight
    if not spots:
        return None
    best, total = max(spots.values(), key=lambda s: s['count']), sum(s['count'] for s in spots.values())
    return max(best['names'], key=best['names'].get) if best['count'] >= .3 * total and not best['vague'] else None


def stories(data):
    """The articles of one list that are about unusual weather."""
    archive = zipfile.ZipFile(io.BytesIO(data))
    found = []
    for line in archive.read(archive.namelist()[0]).decode('utf-8', 'replace').split('\n'):
        row = line.split('\t')
        if len(row) < 27 or not TOPIC.search(row[7]):
            continue
        title = re.search(r'<PAGE_TITLE>(.*?)</PAGE_TITLE>', row[26])
        one = story(html.unescape(title[1]) if title else '', row[1], row[3], row[4], row[7], row[10], not row[25])
        if one:
            found.append(one)
    return found


def story(title, when, site, url, topics, places, english):
    title = re.sub(r'\s+', ' ', title).strip()
    title = re.sub(r'\s+[|–—-]\s+[^|–—-]{2,40}$', '', title)  # the name of the site
    what = kinds(title, english, topics)
    at = what and 20 <= len(title) <= 220 and re.match(r'https?://', url) and place(places, title, english, site)
    if not at:
        return None
    return {'at': f'{when[:4]}-{when[4:6]}-{when[6:8]}T{when[8:10]}:{when[10:12]}:00Z', 'site': site, 'url': url, 'title': title, 'english': english, 'kinds': what, 'unusual': bool(UNUSUAL.search(title)), 'place': [round(at[1], 2), round(at[0], 2)]}


def ask(url):
    """A file from GDELT. Sooner tired of waiting than get() in update_weather.py, because there is always a next time."""
    for last in (False, True):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'globe-updater/1'}), timeout=15) as answer:
                return answer.read()
        except (OSError, http.client.HTTPException) as error:  # the second is a download cut short
            if last or isinstance(error, urllib.error.HTTPError) and error.code == 404:
                raise
            time.sleep(1)


def newest(kind):
    """When the newest list of a kind is from, and where to get it."""
    for source in SOURCES:
        try:
            text = ask(f"{source}lastupdate{'-translation' if kind else ''}.txt").decode()
            return dt.datetime.strptime(re.search(r'/(\d{14})\.', text)[1], '%Y%m%d%H%M%S').replace(tzinfo=UTC), source
        except (OSError, http.client.HTTPException, TypeError, ValueError) as error:
            print(f'news: {source}: {error!r}')
    return None, None


def read(now, work):
    """The stories in the lists that have come out since the last time. work: what this has to remember until the next time, which is
    changed: the time of the newest list of each sort, and the names of those that could not be read. Returns None if there is
    nothing new to be had."""
    until, names, sources = time.monotonic() + TIME, list(work.get('missed', [])), {}
    for sort, kind in SORTS.items():  # the translated ones come later
        latest, sources[kind] = newest(kind)
        if latest is None or now - latest > dt.timedelta(hours=3):
            print(f'news: the newest {sort} list is from {latest}')
            continue
        last = max(now - BACK, dt.datetime.fromisoformat(work[sort]) if sort in work else now - BACK)
        names += [f'{latest - EVERY * back:%Y%m%d%H%M%S}{kind}' for back in range(max(0, -((last - latest) // EVERY)))]
        work[sort] = latest.isoformat()
        sources['found'] = True

    def one(name):
        source = sources[SORTS['translated'] if name.endswith(SORTS['translated']) else SORTS['english']]
        if source is None or time.monotonic() > until:
            return None
        try:
            return stories(ask(f'{source}{name}.gkg.csv.zip'))
        except urllib.error.HTTPError as error:
            return [] if error.code == 404 else None  # now and then there is none
        except zipfile.BadZipFile:
            return []
        except (OSError, http.client.HTTPException) as error:
            print(f'news: {name}: {error!r}')
            return None

    names = [name for name in dict.fromkeys(names) if now - dt.datetime.strptime(name[:14], '%Y%m%d%H%M%S').replace(tzinfo=UTC) <= BACK]
    names.sort(reverse=True)  # the latest first, should the time not be enough for all
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        found = dict(zip(names, pool.map(one, names)))
    work['missed'] = [name for name, some in found.items() if some is None]
    return [story for some in found.values() for story in some or []] if 'found' in sources else None


def apart(one, others):
    """Kilometres from a longitude and latitude to others."""
    (x, y), (east, north) = np.radians(one), np.radians(np.array(others, dtype=float).reshape(-1, 2)).T
    return 6371 * np.arccos(np.clip(np.sin(y) * np.sin(north) + np.cos(y) * np.cos(north) * np.cos(east - x), -1, 1))


def same(title):
    """What two copies of an article have in common."""
    return ' '.join(re.findall(r'\w+', title.lower())[:7])


def spread(some):
    """On how many sites something is, where many copies of the same text count for little."""
    copies = {}
    for one in some:
        copies.setdefault(same(one['title']), set()).add(one['site'])
    return min(len({one['site'] for one in some}), 2 * len(copies))


def groups(some):
    """The stories that belong together, because they are about the same sort of thing at places near each other. The biggest first."""
    left, found = [one for one in some if one['unusual']], []
    while left:
        spots = [one['place'] for one in left]
        fits = np.array([[bool(family & set(one['kinds'])) for one in left] for family in FAMILIES])  # one story can fit several
        near = [np.flatnonzero((apart(one['place'], spots) < FAR) & fit) for i, one in enumerate(left) for fit in fits if fit[i]]
        most = max(near, key=lambda members: spread([left[i] for i in members]))
        members = [left[i] for i in most]
        found.append(members)
        left = [one for i, one in enumerate(left) if i not in set(most.tolist())]
    return sorted(found, key=spread, reverse=True)
