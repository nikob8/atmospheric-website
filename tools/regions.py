"""Where the regions are that a text in English names, such as: northeastern Argentina and the Upper Midwest. For discussions.py.

Countries, and the states of the big ones, are those of the map that normals.py has. The rest is a list of what forecasters say."""
import functools
import re

import numpy as np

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
    Alps +10+46.5 350, Balkans +21+43 500, Scandinavia +15+63 800, Baltic States +25+57 300, Iberia -4+40 500
""")}
FARTHEST = 700  # km, for something as big as Brazil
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
    return re.compile(rf"\b(?:(?P<side>{SIDE})(?P<way>(?:north|south)(?:-?east|-?west)?|east|west|central)?(?:ern)? ?)?(?P<name>{'|'.join(map(re.escape, names))})\b", re.I)


def find(text):
    """The regions that a text names, each as [longitude, latitude] of its middle and how many km it reaches from there."""
    known, found = {name.lower(): name for name in (*cells(), *OTHERS)}, []
    for one in words().finditer(text):
        name = known[one['name'].lower()]
        if one['name'][0].islower():  # as in a cascade of effects
            continue
        way = WAYS.get((one['way'] or '').lower().replace('-', ''))
        if name in OTHERS:
            middle, reach = OTHERS[name]
            if way:
                middle, reach = [middle[0] + way[0] * reach / 180, middle[1] + way[1] * reach / 220], reach * .6
        else:
            spots = cells()[name]
            if way:  # the third of it that is farthest that way
                along = sum((spots[:, i] - spots[:, i].mean()) / max(spots[:, i].std(), .1) * way[i] for i in (0, 1))
                spots = spots[along >= np.quantile(along, .6)]
            middle = [spots[:, 0].mean(), spots[:, 1].mean()]
            reach = 60 + 111 * max(spots[:, 1].std(), spots[:, 0].std() * np.cos(np.radians(middle[1]))) * 1.6
        found.append([*(round(float(x), 1) for x in middle), min(FARTHEST, round(float(reach)))])
    return found
