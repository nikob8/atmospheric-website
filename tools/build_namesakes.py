"""Build the list of cities and regions by which namesakes.py tells places with the same name apart, from GeoNames (CC BY 4.0) and
Natural Earth (public domain).

    .venv/bin/pip install geonamescache==3.0.2
    .venv/bin/python tools/build_namesakes.py <folder with ne_10m_admin_1_states_provinces.geojson> tools/namesakes.txt

build_outlines.py says where the second comes from. From GeoNames these are all places with over 15,000 people, without the parts of
cities that city_lists.json leaves out, unless a city in the same country is called the same: Hollywood in Los Angeles stands after the one in Florida. From Natural Earth it is the first level below a country, such as states and provinces.
"""
import json
import pathlib
import sys
import unicodedata

from geonamescache import GeonamesCache

SRC, OUT = map(pathlib.Path, sys.argv[1:3])
OTHER = {'MA', 'PH', 'VN'}  # where the regions have other codes in GeoNames than in the other two, so those of its cities get a - in front to not be mistaken
RIGHT = {'Maluku': (129.0, -3.5), 'North Maluku': (127.8, 1.0)}  # whose points in Natural Earth are far out at sea
# Where names are written in other letters. The signs of their transliterations are left out: Asansol, and not Āsansol.
FOREIGN = set("""AE AF AM BD BG BH BT BY CN CY EG ER ET GE GR IL IN IQ IR JO JP KG KH KP KR KW KZ LA LB LK LY MK MM MN
                 MR NP OM PK PS QA RU SA SD SY TH TJ TW UA YE""".split())
HEAD = """# Cities with over 15,000 people and regions, for namesakes.py. Made by build_namesakes.py from GeoNames (CC BY 4.0) and Natural Earth.
# After a * the two letters of a country as GDELT has them (FIPS 10-4), and the usual ones (ISO 3166). Then its cities, with the code of
# the region, the longitude, the latitude and the thousands of people, and its regions, without people.
"""


def spell(name, code):
    return ''.join(c for c in unicodedata.normalize('NFKD', name) if not unicodedata.combining(c)) if code in FOREIGN else name


def main():
    names = GeonamesCache(min_city_population=15000)
    apart = set(json.loads(pathlib.Path(__file__).with_name('city_lists.json').read_text(encoding='utf-8'))['parts'])
    fips = {code: country['fips'] for code, country in names.get_countries().items() if country['fips']}
    lines = {code: [] for code in fips}
    cities = names.get_cities().values()
    whole = {(city['countrycode'], city['name']) for city in cities if city['geonameid'] not in apart}
    for city in sorted(cities, key=lambda city: (city['geonameid'] in apart, -city['population'], city['geonameid'])):
        if city['countrycode'] in lines and (city['geonameid'] not in apart or (city['countrycode'], city['name']) in whole):
            lines[city['countrycode']].append((spell(city['name'], city['countrycode']), '-' * (city['countrycode'] in OTHER) + city['admin1code'], f"{city['longitude']:.2f}", f"{city['latitude']:.2f}", str(max(1, round(city['population'] / 1000)))))
    known = {code: country for country, code in fips.items()}
    regions = [one['properties'] for one in json.loads((SRC / 'ne_10m_admin_1_states_provinces.geojson').read_text(encoding='utf-8'))['features']]
    for one in sorted(regions, key=lambda one: (one['fips'] or '', one['name'] or '')):
        country, code = known.get((one['fips'] or '')[:2]), one['postal'] if one['iso_a2'] == 'US' else (one['fips'] or '')[2:]  # both lists have letters for the US
        if not country and one['iso_a2'] in lines:  # without a code there, but GeoNames has one
            country, code = one['iso_a2'], (one['gn_a1_code'] or '').partition('.')[2] or one['iso_3166_2']
        if not country:
            print('left out:', one['name'], one['iso_a2'])
            continue
        for name in dict.fromkeys((one['name'], one['name_en'])):
            if name:
                east, north = RIGHT.get(one['name_en'], (one['longitude'], one['latitude']))
                lines[country].append((spell(name, country), code, f'{east:.2f}', f'{north:.2f}'))
    OUT.write_text(HEAD + ''.join(f'* {fips[code]} {code}\n' + ''.join('\t'.join(line) + '\n' for line in some) for code, some in sorted(lines.items()) if some), encoding='utf-8')


main()
