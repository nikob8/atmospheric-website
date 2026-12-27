"""Build the names of cities from Natural Earth (public domain) and GeoNames (CC BY 4.0).

    .venv/bin/pip install geonamescache==3.0.2
    .venv/bin/python tools/build_cities.py <folder with ne_10m_populated_places.geojson> site/data

build_outlines.py says where the first comes from. The package holds the cities of
https://download.geonames.org/export/dump/.

Natural Earth has 7,300 places, chosen by hand, and says how far to zoom in for each. Those
are in cities.json. But some of its names are old or misspelled, and it has few of the
smaller towns. So names are checked with GeoNames, and the other places there that have over
15,000 people are in towns.json.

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

# By the number in GeoNames: cities that got a new name, and some where neither source has the English one.
NAMES = {698740: "Odesa", 1526273: "Astana", 1278994: "Prayagraj", 964420: "Gqeberha", 104515: "Mecca", 400666: "Rhodes",
         1816265: "Baise"}
# Where names are written in other letters. The accents and signs of their transliterations are left out.
OTHER = set("""AE AF AM BD BG BH BT BY CN CY EG ER ET GE GR IL IN IQ IR JO JP KG KH KP KR KW KZ LA LB LK LY MK MM MN
               MR NP OM PK PS QA RU SA SD SY TH TJ TW UA YE""".split())
KIND = re.compile(" (City|Town|Township|County|District|Region|governorate|Municipality|Oasis)$")  # not a part of the name, if the other source has it without
SEAT = re.compile("^(Thị Trấn|Thị Xã|Thành Phố) |( Chengguanzhen| Shahri|-shi|-si|-ŭp)$")  # 'town' and the like, in Vietnam, China, Uzbekistan, Japan and Korea


def fold(text):
    """Without accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def plain(text):
    """To compare names by."""
    return "".join(c for c in fold(text).lower().translate(str.maketrans("ıłøđə", "ilode")) if c.isalnum())


def alike(a, b):
    return difflib.SequenceMatcher(None, plain(a), plain(b)).ratio()


def spell(name, country):
    name = unicodedata.normalize("NFC", re.sub(" +", " ", name))
    if country in OTHER:
        name = fold(name).translate(str.maketrans("ʻʼ‘’`", "'''''"))
        if country != "CN":  # where it is part of a name, as in Xi'an
            name = name.replace("'", "")
    return name.replace("'", "’") if country != "US" else name.replace("Saint ", "St. ").replace("'", "’")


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


def best(one, other, countries):
    """The name to use for a place of Natural Earth, one, that is `other` in GeoNames."""
    here, english, there = one["NAME"], one["NAME_EN"], SEAT.sub("", other["name"]) if other else ""
    if (short := KIND.sub("", english)) in (here, there) and short not in countries:
        english = short
    if not other or plain(english) in (plain(here), plain(there)):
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
    known = [{**c, "lon": c["longitude"], "lat": c["latitude"]} for c in GeonamesCache(min_city_population=500).get_cities().values()]
    by_id, near = {c["geonameid"]: c for c in known}, Near(known)
    with open(os.path.join(OUT, "places.json"), encoding="utf-8") as f:
        countries = {p["n"]: max(p["h"], p["w"]) for p in json.load(f) if "p" not in p}

    cities, used = [], set()
    for p in chosen:
        place = {"lon": p["LONGITUDE"], "lat": p["LATITUDE"]}
        names = {plain(p[key]) for key in ("NAME", "NAME_EN")}
        same = by_id.get(int(p["GEONAMESID"] or 0))
        if not same or away(place, same) > 25:  # the numbers in Natural Earth are not all right
            same = max((c for c in near.to(place, 25) if names & {plain(n) for n in (c["name"], *c["alternatenames"])}), key=lambda c: c["population"], default=None)
        if not same and p["POP_MAX"] > 30000:  # so large and unknown there: the number of people is that of another place, or it is in the wrong place
            print("left out:", p["NAME"], p["ADM0NAME"])
            continue
        people = same["population"] if same else p["POP_MAX"]
        place = {**place, **({"lon": same["lon"], "lat": same["lat"]} if same else {}), "people": max(people, 1), "z": min(p["MIN_ZOOM"], appears(max(people, 15000)))}
        place["name"] = NAMES.get(same and same["geonameid"]) or spell(best(p, same, countries), same["countrycode"] if same else p["ISO_A2"])
        if same:
            if same["geonameid"] in used:
                continue
            used.add(same["geonameid"])
        cities.append(place)

    # Of the rest, leave out the parts of cities: what is closer to a larger one than that is likely to reach.
    towns, larger = [], Near(cities)
    for c in sorted(known, key=lambda c: -c["population"]):
        if c["population"] < 15000 or c["geonameid"] in used:
            continue
        name = spell(SEAT.sub("", c["name"]), c["countrycode"])
        if re.search(r"[\d/(]", name):  # Zürich (Kreis 11)
            continue
        if any(away(c, p) < max(3, .007 * math.sqrt(p["people"])) or plain(p["name"]) == plain(name) for p in larger.to(c, 45) if p["people"] > c["population"] or p["z"] < 7):
            continue
        town = {"name": name, "lon": c["lon"], "lat": c["lat"], "people": c["population"], "z": appears(c["population"])}
        towns.append(town)
        larger.cells[math.floor(town["lat"]), math.floor(town["lon"])].append(town)

    for file, places in (("cities.json", cities), ("towns.json", towns)):
        rows = [[p["name"], round(p["lon"], 3), round(p["lat"], 3), p["z"]] for p in sorted(places, key=lambda p: (p["z"], -p["people"])) if countries.get(p["name"], 1) > .5]  # those are on the map already
        path = os.path.join(OUT, file)
        with open(path, "w", encoding="utf-8") as f:
            f.write("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n]\n")
        print(file, len(rows), "rows", os.path.getsize(path), "bytes")


main()
