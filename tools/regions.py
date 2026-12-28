"""Where the regions are that a text names, such as: northeastern Argentina and the Upper Midwest. For discussions.py.

In English, countries, and the states of the big ones, are those of the map that normals.py has. The rest, and everything in other
languages, is a list of what forecasters say."""
import functools
import json
import pathlib
import re

import numpy as np

import news
import normals

# What has no border: the middle, and how many km it reaches from there.
OTHERS = {name: ([float(east), float(north)], int(reach)) for name, east, north, reach in re.findall(r'([A-Z][\w /&’\'-]+?) ([-+][\d.]+)([-+][\d.]+) (\d+)', """
    New England -71+44 300, Northeast -74+43 450, Mid-Atlantic -77+39 350, Southeast -83+33 500, Deep South -89+32.5 400, Gulf Coast -90+30.5 600, Mid-South -90+35 350,
    Carolinas -80+34.5 300, Appalachians -80+38 500, Ohio Valley -84+39 400, Tennessee Valley -87+35.5 300, Lower Mississippi Valley -91+32.5 350, Mississippi Valley -90.5+38 700,
    Great Lakes -85+44.5 550, Upper Midwest -93+45 450, Midwest -90+42 550, Corn Belt -92+42 450, Ozarks -92.5+36.5 250, Great Plains -99+41 900, Northern Plains -101+46 450, High Plains -103+40 600,
    Central Plains -99+40 350, Southern Plains -99+34.5 400, Northern Rockies -112+46 400, Central Rockies -107+40 350, Southern Rockies -106+36.5 300, Rockies -109+42 800, Great Basin -116+40 400,
    Four Corners -109+37 300, Desert Southwest -112+33 400, Southwest -110+34 500, Pacific Northwest -121+46 450, Interior Northwest -117+46 350, Cascades -121.5+46 350, Olympics -123.5+47.8 100,
    West Coast -122+41 800, Sierra Nevada -119.5+38 300, Sierra -119.5+38 300, Central Valley -120.5+37.5 300, East Coast -76+38 900, Eastern Seaboard -76+38 900, Panhandles -101.5+36 250,
    Prairies -106+52 700, Maritimes -64+46 400, Atlantic Canada -62+47 600, Baffin Island -70+68 700, High Arctic -85+77 700,
    Amazon Basin -64-5 1000, Altiplano -68-18 500, Patagonia -70-45 700, Pampas -62-35 450, Lesser Antilles -61.5+15 400, Greater Antilles -74+19.5 700, Yucatan -89+20 250,
    Gulf of Mexico -90+25.5 700, Gulf of America -90+25.5 700, Gulf of California -111+27 500, Sierra Madre -105+25 600,
    Alps +10+46.5 350, Balkans +21+43 500, Scandinavia +15+63 800, Baltic States +25+57 300, Iberia -4+40 500
""")}
# Parts of countries that are not where the rule in find() puts them.
PARTS = {
    'south Brazil': ([-52, -27.5], 500), 'southeast Brazil': ([-44.5, -21], 500), 'northeast Brazil': ([-40, -8], 600), 'southeast Canada': ([-74, 46], 600), 'east Canada': ([-68, 48], 700),
}
# What the offices of Alaska write about that is far from them, or has the name of a town elsewhere.
ALASKA = {name: [float(east), float(north)] for name, east, north in re.findall(r'([A-Z][\w ]+?) ([-+][\d.]+)([-+][\d.]+)', """
    Atka -174.2+52.2, Adak -176.6+51.9, Unalaska -166.5+53.9, Dutch Harbor -166.5+53.9, Cold Bay -162.7+55.2, Aleutian -172+53, Pribilof -170+57, Bering Sea -174+58, Bristol Bay -159+58, Alaska Peninsula -159+56,
    Kuskokwim Delta -163+60, Nunivak -166+60, Kodiak -153+57.6, Bethel -161.8+60.8, North Slope -154+70, Arctic Coast -154+70.5, Seward Peninsula -164+65""")}
# What is short for a state or province. The first can only be that. The others are also words, an atmospheric river (AR), miles or Los Angeles,
# and count only after a direction, as in: eastern PA.
SHORT = {short: name for short, name in re.findall(r'([A-Z]+) ([^,]+),', 'AB Alberta, SK Saskatchewan, NWT Northwest Territories, BC British Columbia,'
    'AZ Arizona, CA California, FL Florida, GA Georgia, IA Iowa, IL Illinois, KS Kansas, KY Kentucky, MD Maryland, MN Minnesota, MO Missouri, NC North Carolina, ND North Dakota, NH New Hampshire, NJ New Jersey, NV Nevada, NY New York,'
    'OH Ohio, RI Rhode Island, SC South Carolina, TN Tennessee, TX Texas, UT Utah, VA Virginia, VT Vermont, WA Washington, WI Wisconsin, WY Wyoming,')}
AFTER = {short: name for short, name in re.findall(r'([A-Z]+) ([^,]+),', 'AL Alabama, AR Arkansas, CO Colorado, CT Connecticut, DE Delaware, ID Idaho, IN Indiana, LA Louisiana, MA Massachusetts, ME Maine, MI Michigan, MS Mississippi,'
    'MT Montana, NE Nebraska, NM New Mexico, OK Oklahoma, OR Oregon, PA Pennsylvania, SD South Dakota, WV West Virginia,')}
TOWARDS = {'N': 'north', 'S': 'south', 'E': 'east', 'W': 'west', 'C': 'central', 'NE': 'northeast', 'NW': 'northwest', 'SE': 'southeast', 'SW': 'southwest'}
BRIEFLY = re.compile(rf"\b(?:(?P<way>{'|'.join(sorted(TOWARDS, key=len, reverse=True))}|(?i:(?:north|south)(?:-?east|-?west)?|east|west|central)(?:ern)?) (?P<any>{'|'.join([*AFTER, *SHORT, *AFTER.values(), *SHORT.values()])})|(?P<sure>{'|'.join(SHORT)}))\b(?!/?\d)")
# The same in other languages, where the capitals have to be the same. A ~ is any ending. What comes after the : is only a part of the country
# of who writes, and does not count if there is something else in the sentence, as in: the north of Italy.
ELSEWHERE = {
    'de': """
        Deutschland~ +10.4+51.1 450, Norddeutschland~ +10+53.5 250, Süddeutschland~ +10.5+48.7 250, Ostdeutschland~ +13+52 220, Westdeutschland~ +7+51 200, Nordwestdeutschland~ +8+53 200, Nordostdeutschland~ +13+53.5 200,
        Südwestdeutschland~ +8.6+48.6 200, Südostdeutschland~ +12.3+48.6 200, Schleswig-Holstein~ +9.8+54.2 150, Vorpommern~ +13+54 150, Mecklenburg-Vorpommern~ +12.5+53.8 170, Niedersachsen~ +9.2+52.8 200, Emsland~ +7.4+52.8 120,
        Brandenburg~ +13.4+52.3 160, Berlin~ +13.4+52.5 100, Sachsen-Anhalt~ +11.7+52 150, Sachsen~ +13.3+51 150, Thüringen~ +11+50.9 140, Hessen~ +9+50.6 150, Nordrhein-Westfalen~ +7.5+51.5 170, NRW +7.5+51.5 170,
        Rheinland-Pfalz +7.4+49.9 140, Saarland~ +7+49.4 100, Baden-Württemberg~ +9+48.5 170, Bayern~ +11.5+48.9 230, Harz~ +10.6+51.8 100, Brocken~ +10.6+51.8 100, Schwarzwald~ +8.2+48 120, Erzgebirge~ +13+50.6 120, Allgäu~ +10.3+47.6 120,
        Alpen~ +10.5+47 350, Nordseeküste~ +8+53.9 200, Nordseeumfeld~ +7.5+54 220, Deutsche~ Bucht +7.8+54.2 150, Nordsee +3.5+56 400, Ostseeküste~ +12+54.2 220, Ostsee +18+57 500,
        Mitteleuropa~ +11+50 650, Westeuropa~ +1+48 700, Nordeuropa~ +17+62 800, Südeuropa~ +14+41 900, Osteuropa~ +28+52 800, Südwesteuropa~ -2+42 700, Nordwesteuropa~ -2+54 700, Skandinavien~ +15+63 700,
        Südskandinavien~ +13+58 400, Finnland~ +26+64 500, Norwegen~ +10+62 500, Schweden~ +16+61 600, Dänemark~ +10+56 220, Island~ -19+65 350, Großbritannien~ -2+54 450, Britische~ Inseln -4+54 550, England~ -1.5+52.5 300,
        Schottland~ -4+57 300, Shetland~ -1.3+60.4 200, Irland~ -8+53.3 300, Norditalien~ +10+45 300, Italien~ +12.5+43 500, Golf~ von Genua +9+44 250, Mittelmeer~ +10+41 900, Adria +15+43.5 350, Frankreich~ +2.5+46.5 500,
        Südfrankreich~ +4+44 350, Westfrankreich~ -1+47 300, Nordfrankreich~ +2.5+49.5 250, Iberische~ Halbinsel -4+40 550, Spanien~ -4+40 500, Portugal~ -8+39.5 300, Biskaya -4+45.5 300, Benelux~ +5+51.5 200, Niederlande~ +5.3+52.2 180,
        Belgien~ +4.6+50.6 150, Polen~ +19+52 350, Tschechien~ +15.4+49.8 220, Österreich~ +13.5+47.5 280, Schweiz +8.2+46.8 180, Ungarn~ +19.5+47.2 250, Balkan~ +21+43 500, Rumänien~ +25+46 300, Griechenland~ +22+39 350, Türkei +35+39 700,
        Ukraine +31+49 550, Westrussland~ +38+56 800, Baltikum~ +25+57 300, norddeutsch~ +10+53.5 250, süddeutsch~ +10.5+48.7 250, ostdeutsch~ +13+52 220, westdeutsch~ +7+51 200, nordwestdeutsch~ +8+53 200, nordostdeutsch~ +13+53.5 200, südwestdeutsch~ +8.6+48.6 200, südostdeutsch~ +12.3+48.6 200:
        Nordwesten +8+53.3 220, Nordosten +13+53.7 200, Südosten +12.3+48.6 200, Südwesten +8.6+48.6 200, Norden +10+53.8 230, Osten +13.3+52 220, Süden +10.5+48.5 250, Westen +7+51 200, Küsten~ +10+54.2 280, Bayerische~ Wald~ +13.2+48.9 100""",
    'nl': """
        Nederland~ +5.3+52.2 220, Noordzee~ +3.5+55 400, Wadden~ +5.5+53.3 120, Limburg~ +6+51.2 90, Zeeland~ +3.8+51.5 90, IJsland~ -19+65 350, Scandinavië~ +15+63 700, Zuid-Scandinavië~ +13+58 400, Schotland~ -4+57 300, Ierland~ -8+53.3 300,
        Engeland~ -1.5+52.5 300, Britse Eilanden -4+54 550, Groot-Brittannië~ -2+54 450, Verenigd Koninkrijk -2+54 450, Duitsland~ +10.4+51.1 450, België~ +4.6+50.6 150, Frankrijk~ +2.5+46.5 500, Alpen~ +10.5+47 350, Denemarken~ +10+56 220,
        Noorwegen~ +10+62 500, Zweden~ +16+61 600, Oostzee~ +18+57 500, Middellandse Zee~ +10+41 900, Azoren~ -27+38 500, Golf van Biskaje -4+45.5 300, Noordwest-Europa~ -2+54 700, West-Europa~ +1+48 700, Midden-Europa~ +11+50 650, Spanje~ -4+40 500:""",
    'es': """
        España -3.7+40.3 650, Península -3.7+40.3 550, Portugal -8+39.5 300, Canarias -15.8+28.3 300, Baleares +2.9+39.6 170, Mallorca +2.9+39.6 100, Menorca +4.1+40 80, Ibiza +1.4+39 80, Galicia -8+42.8 170, Cantábrico -5+43.4 300, Asturias -6+43.3 130,
        Cantabria -4+43.2 100, País Vasco -2.6+43 110, Navarra -1.6+42.7 120, La Rioja -2.5+42.3 90, Aragón -0.7+41.5 180, Cataluña +1.7+41.8 180, Ampurdán +3+42.2 80, Pirineos +0.8+42.6 220, Ebro -0.5+41.6 250, Castilla y León -4.8+41.7 230,
        Castilla-La Mancha -3+39.5 230, Madrid -3.7+40.4 110, Extremadura -6.2+39.2 180, Andalucía -4.6+37.5 300, Valencia -0.6+39.4 180, Murcia -1.5+38 120, Alborán -3.5+36 200, Estrecho -5.6+36 120, Cádiz -6+36.5 120, Melilla -2.9+35.3 80,
        Ceuta -5.3+35.9 80, Sistema Central -4.8+40.6 200, Sistema Ibérico -2+41 200, Mediterráneo +1+39.5 450, Guadalquivir -5.2+37.6 200, Golfo de León +4+42.8 200, galleg~ -8+42.8 170, cantábric~ -5+43.4 300, canari~ -15.8+28.3 300, balear~ +2.9+39.6 170, catalan~ +1.7+41.8 180, andaluz~ -4.6+37.5 300, valencian~ -0.6+39.4 180, aragon~ -0.7+41.5 180, pirenaic~ +0.8+42.6 220:
        Mediterránea +0+39.5 400, Levante -0.5+39 200""",
}
FARTHEST = 700  # km, for something as big as Brazil
HERE = 80  # km from a place to a state that it is in, or as good as
OWN = 200  # km from an office to the part of another state that it writes about
STATES = {*news.STATES.values()}
# What stands before a state that the weather is not in.
ONLY = re.compile(r"\b(?:lake|gulf of|(?:from|off|out of|towards?|leaving|exits|exiting)(?: the)?|(?:lows?|highs?|fronts?|troughs?|ridges?|systems?|cyclones?|jet|shortwaves?|energy|moisture|pressure)\b(?: [\w-]+){0,6} (?:in|into|over|across|through|near)(?: the)?) $", re.I)
SIDE = r'(?:(?:far|extreme|interior|coastal|south-?central|north-?central|east-?central|west-?central) )*'
WAYS = {'north': (0, 1), 'south': (0, -1), 'east': (1, 0), 'west': (-1, 0), 'northeast': (1, 1), 'northwest': (-1, 1), 'southeast': (1, -1), 'southwest': (-1, -1)}


@functools.lru_cache(1)
def cells():
    """For each country and state its cells of one degree on land, as longitudes and latitudes."""
    names, place, found, owner = normals.about()['names'], normals.places()['place'], {}, {}
    rows, columns = np.indices(place.shape)
    east, north = (columns + 180) % 360 - 180, 90 - rows
    for number, name in enumerate(names):
        if not name.startswith('in '):  # off or over
            continue
        name = name[3:] if name in WHOLE else re.sub(r'^in (?:the )?(?:(?:north|south|east|west)\w* (?:of (?:the )?)?)?', '', name)
        there = place == number
        spots = np.stack([east[there], north[there]], -1).astype(float)
        state, _, country = name.partition(', ')
        for one in {state, country} - {''}:
            found.setdefault(one, []).append(spots)
            owner.setdefault(one, {}).setdefault(country, []).append(spots)
    for name, countries in owner.items():
        if len(countries) > 1:  # Georgia is the state, and what else has the same name in two countries is not used
            found[name] = countries.get('US', [])
    return {name: np.concatenate(spots) for name, spots in found.items() if len(name) > 3 and sum(map(len, spots))}


# Where the first word is part of the name.
WHOLE = {f'in {name}' for name in ('North Dakota, US', 'South Dakota, US', 'North Carolina, US', 'South Carolina, US', 'West Virginia, US', 'South Africa', 'South Sudan', 'South Korea', 'North Korea', 'West Bengal, India', 'Western Australia', 'South Australia', 'North Macedonia', 'Northern Ireland', 'Northern Cyprus', 'Western Sahara', 'East Timor', 'Northern Territory, Australia', 'Northwest Territories, Canada', 'South Georgia and the Islands', 'North Rhine-Westphalia, Germany')}


@functools.lru_cache(1)
def words():
    names = sorted({*cells(), *OTHERS}, key=len, reverse=True)
    whole = '|'.join(name for name in names if re.match(r'(?:North|South|East|West)\w* \w', name))  # West Virginia is not the west of Virginia
    return re.compile(rf"\b(?P<side>{SIDE})(?:(?!(?-i:{whole})\b)(?P<way>(?:north|south)(?:-?east|-?west)?|east|west|central)(?:ern)? )?(?P<name>{'|'.join(map(re.escape, names))})\b(?!,? D\.? ?C\b)(?! (?:winds?|flow|swells?|gales?|rivers?)\b)", re.I)


def spelled(text):
    """A text with the names of states and provinces in full: southeast Georgia, and not: SE GA."""
    return BRIEFLY.sub(lambda one: SHORT[one['sure']] if one['sure'] else f"{TOWARDS.get(one['way'], one['way'])} {SHORT.get(one['any']) or AFTER.get(one['any'], one['any'])}", text)


def part(name, side):
    """The cells of a country or state, or the two fifths of them that are farthest to one side."""
    spots, way = cells()[name], WAYS.get(side)
    if way:
        along = sum((spots[:, i] - spots[:, i].mean()) / max(spots[:, i].std(), .1) * way[i] for i in (0, 1))
        spots = spots[along >= np.quantile(along, .6)]
    return spots


def named(text):
    """The names of regions in a text, the side of each that it is about, and what stands before it."""
    known = {name.lower(): name for name in (*cells(), *OTHERS)}
    for one in words().finditer(text):
        if not one['name'][0].islower():  # as in a cascade of effects
            yield known[one['name'].lower()], (one['way'] or '').lower().replace('-', ''), text[:one.start()]


def find(text, code='en'):
    """The regions that a text names, each as [longitude, latitude] of its middle and how many km it reaches from there. code: that of the language."""
    if code != 'en':
        return abroad(text, code)
    found = []
    for name, side, _ in named(re.sub(r'\b(?:AB|SK|NWT|BC)\b', lambda one: SHORT[one[0]], text)):
        way = WAYS.get(side)
        if f'{side} {name}' in PARTS:
            middle, reach = PARTS[f'{side} {name}']
        elif name in OTHERS:
            middle, reach = OTHERS[name]
            if way:
                middle, reach = [middle[0] + way[0] * reach / 180, middle[1] + way[1] * reach / 220], reach * .6
        else:
            spots = part(name, side)
            middle = [spots[:, 0].mean(), spots[:, 1].mean()]
            reach = 60 + 111 * max(spots[:, 1].std(), spots[:, 0].std() * np.cos(np.radians(middle[1]))) * 1.6
        found.append([*(round(float(x), 1) for x in middle), min(FARTHEST, round(float(reach)))])
    return found


def across(text, at):
    """Where a text is about if somebody at a place writes only about other states than the one that is there: for each, where it is closest, as
    [longitude, latitude]. A state where the weather only comes from, or where a low or a front is, does not count."""
    found = []
    for name, side, before in named(spelled(text)):
        if name in STATES:
            if news.apart(at, cells()[name]).min() < HERE:
                return []
            spots = part(name, side)
            away = news.apart(at, spots)
            if away.min() < OWN and not ONLY.search(before):
                found.append([float(x) for x in spots[int(away.argmin())]])
    return found


@functools.lru_cache
def names(code):
    """The words for the regions in another language than English, the longest first, and for each where it is and whether it is only a part of the country."""
    known = {}
    for own, part in enumerate(ELSEWHERE[code].split(':')):
        for name, east, north, reach in re.findall(r"([^\W\d_][\w ~-]*?) ([-+][\d.]+)([-+][\d.]+) (\d+)", part):
            known[name] = [float(east), float(north), int(reach)], bool(own)
    return [(re.compile(rf'\b{re.escape(name).replace(re.escape("~"), chr(92) + "w*")}\b'), *known[name]) for name in sorted(known, key=len, reverse=True)]


def abroad(text, code):
    """As find(), for a text in another language."""
    found, taken = [], []
    for name, place, own in names(code):
        for one in name.finditer(text):
            if not any(one.start() < end and start < one.end() for start, end in taken):
                taken.append(one.span())
                found.append((one.start(), place, own))
    found.sort(key=lambda one: one[0])
    return [place for _, place, own in found if not own] or [place for _, place, own in found]


COMMON = {'Normal', 'Lake', 'Central', 'Midwest', 'Summit', 'Mountain', 'Mountain View', 'Florida', 'Washington', 'California', 'Nevada', 'Kansas', 'Delaware', 'Indiana', 'Wyoming'}  # names of towns that are more often something else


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
