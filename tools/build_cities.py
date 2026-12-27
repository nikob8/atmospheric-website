"""Build the names of cities from Natural Earth (public domain) and GeoNames (CC BY 4.0).

    .venv/bin/pip install geonamescache==3.0.2
    .venv/bin/python tools/build_cities.py <folder with ne_10m_populated_places.geojson> site/data

build_outlines.py says where the first comes from. The package holds the cities of
https://download.geonames.org/export/dump/.

Natural Earth has 7,300 places, chosen by hand, and says how far to zoom in for each. Those
are in cities.json. But some of its names are old or misspelled, and it has few of the
smaller towns. So names are checked with GeoNames, and the other places there that have over
15,000 people are in towns.json.

city_lists.json has the numbers in GeoNames of places to leave out, because they are parts of
a city or have the number of people of one beside them, and of those to show although they
are close to a larger city. The first are mostly what GeoNames calls a section of a populated
place (PPLX) in the npm package all-the-cities 3.1.0. The package used here does not say that.

Both files are arrays of [name, longitude, latitude, z], z being the web map zoom at which it
appears, sorted by that and then by population. js/names.js reads them.
"""
import collections
import difflib
import json
import math
import os
import re
import sys
import unicodedata

from geonamescache import GeonamesCache

SRC, OUT = sys.argv[1], sys.argv[2]

# All by the number in GeoNames. Cities that got a new name, and some where neither source has the usual one.
NAMES = {698740: "Odesa", 1526273: "Astana", 1278994: "Prayagraj", 964420: "Gqeberha", 104515: "Mecca", 400666: "Rhodes",
         1816269: "Baise", 2441291: "Maradi", 725993: "Veliko Tarnovo", 1282931: "Lalitpur", 3515011: "Tuxpan",
         1863905: "Funabashi", 3104499: "Vitoria-Gasteiz", 353219: "6th of October City", 3116503: "Arrasate / Mondragón",
         2849156: "Reichenbach", 349076: "Shubra El Kheima", 689378: "Volodymyr", 1519948: "Konaev", 1279228: "Ahilyanagar",
         1269920: "Hubballi", 1263780: "Mangaluru", 1276509: "Ballari", 1269935: "Hosapete",
         2036662: "Huludao", 10942283: "Jinzhong", 1794209: "Pu’er"}
RIGHT = {731233: 725993, 1283190: 1282931, 3516956: 3515011, 1793440: 1816920, 1810295: 1801180, 1794806: 12324556,
         2036434: 2036662, 1785974: 10942283}  # where Natural Earth means a town beside the city
STAY = {292223, 1623834}  # Dubai and Timika, whose place in GeoNames is far out of the city
# Places of Natural Earth that are far from where they should be. It has some of them a second time, in the right place.
WRONG = {("Natal", "BRA"), ("Vila Velha", "BRA"), ("Crato", "BRA"), ("Noginsk", "RUS"), ("Nakhodka", "RUS"), ("Boyarka", "RUS"),
         ("Al Hillah", "SAU"), ("Jianmen", "CHN"), ("Arak", "DZA"), ("Altai", "MNG"), ("Darkhan", "MNG"), ("Bamian", "AFG"),
         ("Mocuba", "MOZ")}
# By NAME or NAME_EN in Natural Earth, where the second is misspelled or of something else.
FIXED = {"Quebec City": "Quebec City", "Pyongsan": "Pyongsan", "Muradabad": "Moradabad", "Manchouli": "Manzhouli", "Tirupathi": "Tirupati",
         "Tiruvannaamalai": "Tiruvannamalai", "Al-Fashir": "El Fasher", "Al-Ubayyid": "El Obeid", "New Rocafuerte": "Nuevo Rocafuerte",
         "Osakarov": "Osakarovka", "San Juan Baptista": "San Juan Bautista", "Huatabampobambo": "Huatabampo",
         "Qiemo Town": "Qiemo", "Hillah": "Al Hillah", "Mocimboa": "Mocímboa da Praia"}
# Where names are written in other letters. The accents and signs of their transliterations are left out.
OTHER = set("""AE AF AM BD BG BH BT BY CN CY EG ER ET GE GR IL IN IQ IR JO JP KG KH KP KR KW KZ LA LB LK LY MK MM MN
               MR NP OM PK PS QA RU SA SD SY TH TJ TW UA YE""".split())
KIND = re.compile("( |-)(City|Town|Township|County|District|Region|governorate|Municipality|Oasis)$")  # not a part of the name, if the other source has it without
SEAT = re.compile("^(Thị Trấn|Thị Xã|Thành Phố) |( Chengguanzhen| Shahri|-shi|-si|-ŭp)$", re.I)  # 'town' and the like, in Vietnam, China, Uzbekistan, Japan and Korea


def fold(text):
    """Without accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def plain(text):
    """To compare names by."""
    return "".join(c for c in fold(text).lower().translate(str.maketrans("ıłøđə", "ilode")) if c.isalnum())


def alike(a, b):
    return difflib.SequenceMatcher(None, plain(a), plain(b)).ratio()


def spell(name, country):
    name = "".join(c for c in unicodedata.normalize("NFC", re.sub(" +", " ", name)) if unicodedata.category(c)[0] != "S" or c in "`ˈ").strip()
    if country in OTHER:
        name = fold(name).translate(str.maketrans("ʻʼ‘’`", "'''''"))
        if country != "CN":  # where it is part of a name, as in Xi'an
            name = name.replace("'", "")
    if country in ("US", "GB"):
        name = re.sub("^Saint ", "St. " if country == "US" else "St ", name)
    return name.replace("'", "’")


def ukrainian(name):
    """The spelling that Ukraine uses now, from an older one: Slovyansk is Sloviansk, and Avdiyivka is Avdiivka."""
    return re.sub("(?<=[aeiou])y|(?<=[^aeiouy ’-])y(?=[aeu])|(?<=y)y$", "i", name)


def away(a, b):
    """Kilometres between two places."""
    return 111.2 * math.hypot((a["lon"] - b["lon"]) * math.cos(math.radians(a["lat"])), a["lat"] - b["lat"])


class Near:
    """Finds the places around a place."""

    def __init__(self, places):
        self.cells = collections.defaultdict(list)
        for place in places:
            self.cells[math.floor(place["lat"]), math.floor(place["lon"])].append(place)

    def to(self, place, reach):
        south, west = math.floor(place["lat"]), math.floor(place["lon"])
        wide = math.ceil(reach / 111 / max(.1, math.cos(math.radians(place["lat"]))))
        return [p for y in (-1, 0, 1) for x in range(-wide, wide + 1) for p in self.cells.get((south + y, west + x), ()) if away(place, p) < reach]


def accents(name):
    return len(unicodedata.normalize("NFD", name)) - len(name)


def best(one, other, countries):
    """The name to use for a place of Natural Earth, one, that is `other` in GeoNames."""
    here, english, there = one["NAME"], one["NAME_EN"], SEAT.sub("", other["name"]) if other else ""
    if fixed := FIXED.get(here) or FIXED.get(english):
        return fixed
    if plain(short := KIND.sub("", english)) in (plain(here), plain(there)) and short not in countries:
        english = short
    if plain(english) == plain(there):
        return there if accents(there) > accents(english) and english != "Montreal" else english
    if not other or plain(english) == plain(here):
        return english
    if plain(here) == plain(there):  # NAME_EN is of something else in places
        return english if alike(english, there) > .7 else here
    return english if alike(english, there) > .6 or alike(here, there) <= .6 else there


def appears(people):
    """The zoom for a place that nobody chose one for: 7 with 200,000 people, 8.1 with 15,000."""
    return round(max(7, 7 + math.log10(200000 / people)), 1)


def main():
    with open(os.path.join(SRC, "ne_10m_populated_places.geojson"), encoding="utf-8") as f:
        chosen = [f["properties"] for f in json.load(f)["features"]]
    with open(os.path.join(os.path.dirname(__file__), "city_lists.json")) as f:
        parts, own = (set(numbers) for numbers in json.load(f).values())
    known = [{**c, "lon": c["longitude"], "lat": c["latitude"]} for c in GeonamesCache(min_city_population=500).get_cities().values()]
    by_id, near = {c["geonameid"]: c for c in known}, Near(known)
    with open(os.path.join(OUT, "places.json"), encoding="utf-8") as f:
        countries = {p["n"]: max(p["h"], p["w"]) for p in json.load(f) if "p" not in p}

    cities, used = [], set()
    for p in chosen:
        place = {"lon": p["LONGITUDE"], "lat": p["LATITUDE"]}
        names = {plain(p[key]) for key in ("NAME", "NAME_EN")}

        def largest(reach, called):
            return max((c for c in near.to(place, reach) if names & {plain(n) for n in called(c)}), key=lambda c: c["population"], default=None)

        # The numbers in Natural Earth are not all right. Some are those of a smaller town beside the place.
        number = int(p["GEONAMESID"] or 0)
        same = by_id.get(number)
        if not same or away(place, same) > 30:
            same = largest(25, lambda c: (c["name"], *c["alternatenames"]))
        elif plain(same["name"]) not in names:
            other = largest(30, lambda c: (c["name"], SEAT.sub("", KIND.sub("", c["name"]))))
            if other and other["population"] > same["population"]:
                same = other
        same = same and by_id[RIGHT.get(same["geonameid"], same["geonameid"])]
        if not same and (p["NAME"], p["ADM0_A3"]) in WRONG:
            continue
        people = same["population"] if same else p["POP_MAX"]
        if same and same["geonameid"] not in STAY:
            place = {"lon": same["lon"], "lat": same["lat"]}
        place |= {"people": max(people, 1), "z": min(p["MIN_ZOOM"], appears(max(people, 15000)))}
        place["name"] = NAMES.get(same and same["geonameid"]) or spell(best(p, same, countries), same["countrycode"] if same else p["ISO_A2"])
        if same:
            if same["geonameid"] in used:
                continue
            used.add(same["geonameid"])
        cities.append(place)

    # Of the rest, leave out the parts of cities: what is closer to a larger one than that is likely to reach.
    towns, larger = [], Near(cities)
    for c in sorted(known, key=lambda c: -c["population"]):
        number, country = c["geonameid"], c["countrycode"]
        if number in used or number in parts or c["population"] < 15000 and number not in own:
            continue
        name = re.sub(r" \([^)\d]*\)$", "", SEAT.sub("", c["name"].split(",")[0]))  # Halle (Saale)
        if country == "PH" and name != "Quezon City":
            name = name.removesuffix(" City")
        name = NAMES.get(number) or spell(ukrainian(name) if country == "UA" else name, country)
        if number not in NAMES and re.search(r"[\d/(]", name):  # Zürich (Kreis 11)
            continue

        def covers(p):
            return away(c, p) < (1 if number in own else max(3, .007 * math.sqrt(p["people"]))) or number not in own and plain(p["name"]) == plain(name)
        if any(covers(p) for p in larger.to(c, 45) if p["people"] > c["population"] or p["z"] < 7):
            continue
        town = {"name": name, "lon": c["lon"], "lat": c["lat"], "people": max(c["population"], 1), "z": appears(c["population"])}
        towns.append(town)
        larger.cells[math.floor(town["lat"]), math.floor(town["lon"])].append(town)
        used.add(number)
    if unused := NAMES.keys() - used:
        raise SystemExit(f"names of no place: {unused}")

    for file, places in (("cities.json", cities), ("towns.json", towns)):
        rows = [[p["name"], round(p["lon"], 3), round(p["lat"], 3), p["z"]] for p in sorted(places, key=lambda p: (p["z"], -p["people"])) if countries.get(p["name"], 1) > .5]  # those are on the map already
        path = os.path.join(OUT, file)
        with open(path, "w", encoding="utf-8") as f:
            f.write("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n]\n")
        print(file, len(rows), "rows", os.path.getsize(path), "bytes")


main()
