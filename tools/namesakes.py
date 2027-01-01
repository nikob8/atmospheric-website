"""Where an article is, if several places have the same name, for news.py.

GDELT knows a place by its name alone, and often takes a village for a city that is called the same: Santarém in Brazil, with 190,000
people, is 860 km from where it puts it. Of Puerto Montt it only knows a hamlet called Montt. So a place that is not in namesakes.txt
is taken for the one there with the same name in the same country, unless other places in the article are closer to the village. And one
abroad is taken for the one of that name in the country of the newspaper, if the article names nothing else in that other country. Some
cities it does not know at all, so one that the title names is looked up in that list.
"""
import collections
import functools
import math
import pathlib
import re
import unicodedata

import outlets

LIST = pathlib.Path(__file__).with_name('namesakes.txt')
NEAR = 100  # km between where two lists have the same place
AROUND = 250  # km to other places in an article that speak for one of them
OFTEN = 3  # times that an article has to name a place that nothing else speaks for
LESSER = .1  # how large a city in the country of the newspaper has to be, next to one abroad, to be the one that is meant
LARGE = 50  # thousands of people in a city that is looked up although GDELT does not have it
# What has the name of a town, but is something else, if this is in the title: two motorways in São Paulo and the island of Hawaii. Always the race in São Paulo
# on New Year's Eve, a news agency and an institute.
NEVER = {('BR', 'tiete'): 'marginal tiete', ('BR', 'pinheiros'): 'marginal pinheiros', ('BR', 'sao silvestre'): '', ('US', 'big island'): 'hawaii', ('ID', 'antara'): '', ('IT', 'ispra'): ''}
# The same for the cities that are looked up, as patterns: an island, regions, waters, a park.
OTHER = {'palma': 'la palma', 'leon': 'castilla y leon', 'serra': 'serra (?:gaucha|catarinense)', 'bristol': 'bristol channel', 'parana': '(?:del|rio) parana', 'paine': 'torres del paine'}
# And what is nearly always something else in a title: Christmas and Thailand in Portuguese, sharks, ducks, meals, names of people.
WORDS = set('''natal tailandia tubarao patos lagarto formiga contagem registro mineiros americana barra breves centro consolacao cristalina escada estancia extrema frutal gama granja
    horizonte lapa leme liberdade limao passos patrocinio perus picos piedade queimados republica salto sorriso trindade videira vigia colombo cruzeiro palmares navegantes
    garcia guadalupe paraiso frontera azul campana mercedes pilar kennedy fundacion coronel milagro ventas massa pianura gare
    essen halle siegen peine sale rugby barking barry washington mango delta confederation'''.split())
# Another word with a capital letter right before or after it, so it is only a part of a name: Porto Rico, Carolina del Norte, La Nouvelle-Orléans, Potenza Picena, León XIV.
# Only for countries where not every word or noun in a title has one.
BEFORE = re.compile(r"\b(?!Gran(?:de)?\b)[A-ZÀ-Ý]\w{3,}[ -]$")
AFTER = re.compile(r"[ -](?!Metropolitan)(?:(?:d[aeo]s?|del|sur|la|las|los)[ -])*(?:d['’])?[A-ZÀ-Ý]")
SENTENCE = set('AR BL BR CI CO CS CU DR EC ES FR GT HO IT MX NU PA PE PM PO RQ SP UY VE'.split())
# What newspapers call the cities that the list has in English.
LOCAL = dict(pair.split(':') for pair in (
    'roma:rome;milano:milan;napoli:naples;torino:turin;genova:genoa;firenze:florence;padova:padua;venezia:venice;munchen:munich;nurnberg:nuremberg;wien:vienna;geneve:geneva;genf:geneva;'
    'lisboa:lisbon;ciudad de mexico:mexico city;cdmx:mexico city;la habana:havana;bruxelles:brussels;brussel:brussels;antwerpen:antwerp;den haag:the hague;kobenhavn:copenhagen;goteborg:gothenburg;'
    'praha:prague;warszawa:warsaw;bucuresti:bucharest'
).split(';'))
# In the title: the largest island of Hawaii, and not the kinds of weather that are named after a part of it.
ISLAND = re.compile(' (?:big island|hawaii county|county of hawaii|kilauea|kona(?! (?:low|storm|wind)s?)) ')
ISLE, AT_SEA = (-155.5, 19.6), (-157.53, 21.11)  # where that is, and where GDELT has the middle of the state

SHORT = dict(pair.split(':') for pair in (
    'AC:Acre;AL:Alagoas;AM:Amazonas;AP:Amapá;BA:Bahia;CE:Ceará;DF:Distrito Federal;ES:Espírito Santo;GO:Goiás;MA:Maranhão;MG:Minas Gerais;MS:Mato Grosso do Sul;MT:Mato Grosso;PA:Pará;PB:Paraíba;'
    'PE:Pernambuco;PI:Piauí;PR:Paraná;RJ:Rio de Janeiro;RN:Rio Grande do Norte;RO:Rondônia;RR:Roraima;RS:Rio Grande do Sul;SC:Santa Catarina;SE:Sergipe;SP:São Paulo;TO:Tocantins;BH:Belo Horizonte;Rio:Rio de Janeiro'
).split(';'))
CITIES = {'BH', 'Rio'}
# But not the name of a road, such as PR-468, and not Rio de Janeiro, Rio do Sul, Rio Negro or Rio-Santos.
BRIEFLY = re.compile(rf"(?:(?<=\b[Ee]m )|(?<=\b[NnDd][oae] )|(?<=\())({'|'.join(SHORT)})\b(?![- ]?\d\d\d\b| [A-ZÀ-Ý]|(?<=Rio)(?:-| d[aeo]s? )[A-ZÀ-Ý])")


def plain(text):
    """In small letters and without accents."""
    return ''.join(c for c in unicodedata.normalize('NFKD', text.lower()) if not unicodedata.combining(c))


def words(text):
    """A name to compare by: Vitoria-Gasteiz is vitoria gasteiz."""
    return ' '.join(re.findall(r'\w+', plain(text)))


@functools.lru_cache(1)
def known():
    """By country the cities and the regions of each name, the largest first, as name, code of the region, east, north and thousands
    of people. Then what the regions are called by their code, and the letters that GDELT has for a country by the usual ones."""
    cities, regions, called, codes = {}, {}, {}, {}
    for line in LIST.read_text(encoding='utf-8').splitlines():
        if line.startswith('* '):
            _, country, code = line.split()
            codes[code] = country
        elif not line.startswith('#'):
            name, region, east, north, *people = line.split('\t')
            one = name, country + region, float(east), float(north), int(people[0]) if people else 0
            (cities if people else regions).setdefault(country, {}).setdefault(words(name), []).append(one)
            if not people:
                called.setdefault(country + region, name)
    return cities, regions, called, codes


@functools.lru_cache(1)
def homes():
    """The country that each news site is from, by the headings of outlets.txt."""
    found, country, codes = {}, None, known()[3]
    for line in outlets.LIST.read_text(encoding='utf-8').splitlines():
        if re.fullmatch('# [A-Z]{2}', line):
            country = codes.get(line[2:])
        elif country and line and line[0] not in '#-':
            found[line.strip()] = country
    return found


def km(east, north, other_east, other_north):
    return 111 * math.hypot(((east - other_east + 180) % 360 - 180) * math.cos(math.radians((north + other_north) / 2)), north - other_north)


def spans(title, names):
    """The names that a title has, of these."""
    parts = title.split()
    return {name for i in range(len(parts)) for size in range(1, 6) if (name := ' '.join(parts[i:i + size])) in names}


def right(places, title, site):
    """The places of an article, each as level, name, country, region, north and east, with the right one of those that share a name.
    Without the cities that only the text names, hardly ever, and that nothing else speaks for. Those are mostly streets and parts of a city."""
    cities, regions, called, _ = known()
    title, home = f' {words(title)} ', homes().get(site)
    if ISLAND.search(title):
        places = [(*one[:4], *ISLE[::-1]) if one[3] == 'USHI' and (one[0] == '2' or words(one[1]).startswith('hawaiian islands')) else one for one in places]
    if ' piau ' not in title:  # what GDELT has for Piauí
        places = [(one[0], 'Piauí' + one[1][4:], *one[2:]) if one[2] == 'BR' and one[1].startswith('Piau,') else one for one in places]
    often = collections.Counter(places)
    first, instead, gone = {one: words(one[1].split(',')[0]) for one in often}, {}, set()
    for place in often:
        level, full, country, region, north, east = place
        if level not in '34':
            continue
        name, around = first[place], [words(one) for one in full.split(',')[1:-1]]
        if NEVER.get((country, name), '-') in title:
            instead[place] = None
            continue
        others = [(*one[2:], often[one]) for one in often if first[one] != name]
        speaks = lambda code, east, north: sum(one[4] for one in others if one[1] == code or len(one[1]) > 2 and km(east, north, one[3], one[2]) < AROUND)
        beside = lambda east, north: sum(one[4] for one in others if len(one[1]) > 2 and km(east, north, one[3], one[2]) < NEAR)
        same, every = cities.get(country, {}).get(name, []), {**regions.get(country, {}), **cities.get(country, {})}
        listed = [one for one in same if km(east, north, *one[2:4]) < NEAR]
        longer = [one for one in spans(title, every) if one != name and f' {name} ' in f' {one} ' and f' {name} ' not in title.replace(f' {one} ', '  ')]
        better = None
        if longer:
            better = every[max(longer, key=len)][0]
        elif home and home != country and not any(one[0] == country for one in others) and not speaks(region, east, north) and not any(len(one) > 3 and one != name and f' {one} ' in title for one in around + [words(full.split(',')[-1])]):
            there = max((one for one in spans(title, cities.get(home, {})) if f' {name} ' in f' {one} '), key=len, default=name)  # St. Petersburg, for Petersburg
            better = next((one for one in cities.get(home, {}).get(there, [])[:1] if one[4] > LESSER * max((one[4] for one in listed), default=0)), None)
        if not better and not listed:
            better = next(iter(same or regions.get(country, {}).get(name, [])), None)
            if better:
                here, there = speaks(region, east, north), speaks(*better[1:4])
                if better[1] != region or not better[4]:  # the title says which region, or the rest of the article does
                    stays = around and around[-1] and f' {around[-1]} ' in title or here > there and better[1] != region
                else:
                    stays = beside(east, north) > 1 and not beside(*better[2:4])
                if stays:
                    better = None
                elif better[4] and not there and often[place] < OFTEN and not any(f' {one} ' in title for one in (name, words(called.get(better[1], name)))):
                    instead[place] = None
                    gone.add(country)
        if better and place not in instead and km(east, north, *better[2:4]) >= NEAR:
            instead[place] = moved(better)
    # What is left when one is gone does not count if it is abroad and hardly named either.
    return [one for place in places if (one := instead.get(place, place)) and (not gone or one[2] in {*gone, home} or often[place] >= OFTEN or f" {words(one[1].split(',')[0])} " in title)]


def spelled(title, site):
    """A title of a newspaper in Brazil with the names of the states in full, for which it mostly has two letters, and these places."""
    found = {}
    if homes().get(site) == 'BR':
        def full(one):
            found[one[1]] = None
            return SHORT[one[1]]
        title = BRIEFLY.sub(full, title)
    cities, regions, *_ = known()
    return title, [moved((cities if short in CITIES else regions)['BR'][words(SHORT[short])][0]) for short in found]


def missed(title, places, site):
    """The city that a title names in the country of the newspaper, if it names no place that GDELT has. As a list, which is mostly empty.
    Not in the US, where GDELT has all of them, and many are called like something else. And not if the article is about another country."""
    home, whole, parts = homes().get(site), f' {words(title)} ', list(re.finditer(r'\w+', title))
    often = collections.Counter(one[2] for one in places if one[0] != '1')  # not the countries, because GDELT takes Suede for Sweden
    if not home or home == 'US' or home not in often and max(often.values(), default=0) >= OFTEN or any(one[0] != '1' and f" {words(one[1].split(',')[0])} " in whole for one in places):
        return []
    cities, regions, called, _ = known()
    cities, regions = cities.get(home, {}), regions.get(home, {})
    abroad = {words(one[1].split(',')[0]) for one in places if one[2] != home}
    for start in range(len(parts)):
        for size in range(min(5, len(parts) - start), 0, -1):
            begin, end = parts[start].start(), parts[start + size - 1].end()
            text, last = title[begin:end], parts[start + size - 1][0]
            name = LOCAL.get(words(text), words(text))
            if len(name) < 4 or not text[0].isupper() or not last[0].isupper():
                continue
            if size > 1 and name in regions and name not in cities:  # such as Rio Grande do Sul, if GDELT has no city there
                return [] if any(one[3] == regions[name][0][1] for one in places) else [moved(regions[name][0])]
            if name not in cities:
                continue
            if home in SENTENCE and (BEFORE.search(title[:begin]) or AFTER.match(title[end:])):
                break
            # The one in the region that the title names too, or else the largest.
            region = next((one for one in cities[name] if (around := words(called.get(one[1], ''))) != name and len(around) > 3 and f' {around} ' in whole), None)
            one = region or cities[name][0]
            if (not region and one[4] < LARGE or name in WORDS or name in OTHER and re.search(rf' {OTHER[name]} ', whole)
                    or any(sign in text.lower() and sign not in one[0].lower() for sign in 'çñ')  # França is not Franca
                    or any(other != name and other[:5] == name[:5] and ' ' not in other + name for other in abroad)):  # nor is Valence, if the article has Valencia
                continue
            return [moved(one)]
    return []


def moved(one):
    """A city or a region as GDELT would have it."""
    name, region, east, north, people = one
    around = known()[2].get(region, '') if people else ''
    return ('3' if region[:2] == 'US' else '4') if people else '5', f'{name}, {around}, {region[:2]}', region[:2], region, north, east
