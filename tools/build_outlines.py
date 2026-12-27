"""Build the globe's outline files from Natural Earth (public domain).

    .venv/bin/python tools/build_outlines.py <folder with Natural Earth .geojson files> site/data

Source files: github.com/nvkelso/natural-earth-vector, tag v5.1.2, folder geojson/.
Writes outlines-0.json (whole globe), outlines-1.json (regional), outlines-2.json
(close up), places.json (names of countries and US states) and counties.json (names of
US counties). build_cities.py makes the names of cities.

Each outlines file is an array of {"k": kind, "p": points}. Kinds: coast, lake,
border, disputed, state, and close up also county. Points are longitude,latitude pairs in
units of 0.001 degree, encoded by polyline.py. js/outlines.js reads them.
"""
import collections
import heapq
import json
import math
import os
import sys

from shapely import STRtree, line_merge, make_valid, union_all
from shapely.geometry import LineString, shape

from polyline import encode

SRC, OUT = sys.argv[1], sys.argv[2]


def load(name):
    with open(os.path.join(SRC, name + ".geojson"), encoding="utf-8") as f:
        return json.load(f)["features"]


def lines_of(geom):
    t, c = geom["type"], geom["coordinates"]
    if t == "LineString":
        return [c]
    if t in ("MultiLineString", "Polygon"):
        return c
    return [ring for poly in c for ring in poly]  # MultiPolygon


def simplify(line, tol):
    """Visvalingam: drop points whose triangle is smaller than tol squared (degrees at local scale)."""
    n = len(line)
    if tol <= 0 or n < 4:
        return line
    closed = line[0][:2] == line[-1][:2]
    prev, nxt = list(range(-1, n - 1)), list(range(1, n + 1))
    alive = [True] * n

    def area(i):
        a, b, c = line[prev[i]], line[i], line[nxt[i]]
        k = max(0.05, math.cos(math.radians(b[1])))
        return abs((b[0] - a[0]) * k * (c[1] - a[1]) - (c[0] - a[0]) * k * (b[1] - a[1])) / 2

    cur = [0.0] * n
    heap = []
    for i in range(1, n - 1):
        cur[i] = area(i)
        heapq.heappush(heap, (cur[i], i))
    left, floor, limit = n, (4 if closed else 2), tol * tol
    while heap and left > floor:
        s, i = heapq.heappop(heap)
        if not alive[i] or s != cur[i]:
            continue
        if s > limit:
            break
        alive[i] = False
        left -= 1
        p, q = prev[i], nxt[i]
        nxt[p], prev[q] = q, p
        for j in (p, q):
            if 0 < j < n - 1:
                cur[j] = max(s, area(j))
                heapq.heappush(heap, (cur[j], j))
    return [pt for pt, a in zip(line, alive) if a]


def densify(line, step):
    """Follow parallels properly: no straight piece longer than step degrees."""
    out = [line[0]]
    for a, b in zip(line, line[1:]):
        k = math.cos(math.radians((a[1] + b[1]) / 2))
        n = math.ceil(max(abs(b[0] - a[0]) * k, abs(b[1] - a[1])) / step)
        for i in range(1, n):
            out.append([a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n])
        out.append(b)
    return out


def size(line):
    """Diagonal of the bounding box, in degrees at local scale."""
    xs, ys = [p[0] for p in line], [p[1] for p in line]
    k = math.cos(math.radians(sum(ys) / len(ys)))
    return math.hypot((max(xs) - min(xs)) * k, max(ys) - min(ys))


# The 50m file is behind the 10m file in places. Without these, a border would change
# between solid and dashed as you zoom in.
DISPUTED = {1746705265, 1746705381, 1746707701, 1746708751, 1746708779}
FROM_10M = {1746709045, 1746708031, 1746709033, 1746709039,  # Egypt and Sudan, whose eastern end is disputed
            1746708793, 1746708815, 1746708821, 1746705333, 1746708789}  # Kenya and South Sudan, missing at 50m


def border_kind(props):
    c = next((v for k, v in props.items() if k.lower() == "featurecla"), "") or ""
    if c.startswith("International"):
        return "border"
    if c.startswith(("Overlay", "Lease")):
        return None  # buffer zones and leased sites are not country borders
    return "disputed"


def great_lakes():
    """Those that counties meet in. Their borders and names stay on land."""
    return union_all([make_valid(shape(f["geometry"])) for f in load("ne_10m_lakes") if size(lines_of(f["geometry"])[0]) > .5])


def county_lines(others):
    """The borders between counties of one state. Those along a state line are in the lines of the states, among the others."""
    states, slit, edge = collections.defaultdict(list), .002, .0003  # slit: neighbours are up to twice this apart in places
    for f in load("ne_10m_admin_2_counties"):
        states[f["properties"]["REGION"]].append(make_valid(shape(f["geometry"])))
    lakes, lines = great_lakes(), []
    for counties in states.values():
        inside = union_all([c.buffer(slit) for c in counties]).buffer(-slit - edge)
        borders = line_merge(union_all([c.boundary for c in counties]).intersection(inside).difference(lakes))
        lines += [line for line in getattr(borders, "geoms", [borders]) if line.length]
    near = STRtree([LineString(line) for line in others] + lines)
    return [[*line.coords] for line in lines if line.length > .01 or len(near.query(line, "dwithin", .004)) > 1]  # no specks by themselves


def build(level, scale, tol, step, min_coast, min_lake, reservoirs, counties=False):
    rows, total, drawn = [], {}, []

    def add(kind, line):
        drawn.append(line)
        text, n = encode(densify(simplify(line, tol), step))
        if text:
            rows.append({"k": kind, "p": text})
            total[kind] = total.get(kind, 0) + n

    for f in load(f"ne_{scale}_coastline"):
        for line in lines_of(f["geometry"]):
            if size(line) >= min_coast:
                add("coast", line)
    for f in load(f"ne_{scale}_lakes"):
        if not reservoirs and f["properties"]["featurecla"] == "Reservoir":
            continue
        for ring in lines_of(f["geometry"]):
            if size(ring) >= min_lake:
                add("lake", ring)
    borders = load(f"ne_{scale}_admin_0_boundary_lines_land")
    if scale == "50m":
        borders = [f for f in borders if f["properties"]["NE_ID"] not in FROM_10M]
        borders += [f for f in load("ne_10m_admin_0_boundary_lines_land") if f["properties"]["ne_id"] in FROM_10M]
    for f in borders:
        kind = "disputed" if f["properties"].get("NE_ID") in DISPUTED else border_kind(f["properties"])
        if kind:
            for line in lines_of(f["geometry"]):
                add(kind, line)
    for f in load(f"ne_{scale}_admin_1_states_provinces_lines"):
        if {k.upper(): v for k, v in f["properties"].items()}["ADM0_A3"] == "USA" and f["geometry"]:
            for line in lines_of(f["geometry"]):
                add("state", line)
    if counties:  # the counties of Natural Earth fit its 10m lines only
        for line in county_lines([*drawn]):
            add("county", line)
    write(f"outlines-{level}.json", rows)
    print(level, total)


def write(name, rows):
    path = os.path.join(OUT, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n]\n")
    print(name, len(rows), "rows", os.path.getsize(path), "bytes")


SHORT = {"People's Republic of China": "China", "United States of America": "United States",
         "Democratic Republic of the Congo": "DR Congo", "Republic of the Congo": "Congo",
         "Czech Republic": "Czechia", "East Timor": "Timor-Leste", "Cape Verde": "Cabo Verde",
         "French Southern and Antarctic Lands": "French Southern Lands",
         "South Georgia and the South Sandwich Islands": "South Georgia"}


def places():
    """n name, lon and lat of its label, z web map zoom at which it appears, h and w extent in degrees.

    US states also have p, the postal code, for when the name does not fit. s marks the country they are in.
    """
    def extent(geometry, lat):
        polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        main = max((g[0] for g in polygons), key=size)
        xs, ys = [q[0] for q in main], [q[1] for q in main]
        return {"h": round(max(ys) - min(ys), 2), "w": round((max(xs) - min(xs)) * math.cos(math.radians(lat)), 2)}

    rows = []
    for f in load("ne_50m_admin_0_countries"):
        p = f["properties"]
        if p["ISO_A2_EH"] == "-99":  # only places with an ISO country code get a name
            continue
        if p["NAME"] in ("Indian Ocean Ter.", "Ashmore and Cartier Is."):
            continue
        name = SHORT.get(p["NAME_EN"], p["NAME_EN"])
        rows.append({"n": name, "lon": round(p["LABEL_X"], 2), "lat": round(p["LABEL_Y"], 2), "z": p["MIN_LABEL"],
                     **extent(f["geometry"], p["LABEL_Y"]), **({"s": 1} if p["ADM0_A3"] == "USA" else {})})
    for f in load("ne_50m_admin_1_states_provinces"):
        p = f["properties"]
        if p["adm0_a3"] == "USA":
            rows.append({"n": p["name"], "p": p["postal"], "lon": round(p["longitude"], 2), "lat": round(p["latitude"], 2),
                         "z": 6 if p["postal"] == "DC" else 2.7, **extent(f["geometry"], p["latitude"])})
    rows.sort(key=lambda r: (r["z"], r["n"]))
    write("places.json", rows)


# Where Wikipedia's name for the area is not that of the county.
COUNTIES = {"The Bronx": "Bronx", "Brooklyn": "Kings", "Staten Island": "Richmond", "Coös": "Coos"}


def room(polygon, lon, lat, ratio):
    """The middle of the widest free row near a point in a polygon, and how wide and high it is there, in degrees.

    ratio: how high the text is for its width.
    """
    rings = [ring.coords for ring in (polygon.exterior, *polygon.interiors)]

    def free(at, axis):  # from edge to edge through a point, along a row or a column
        cuts = sorted(a[axis] + (at[1 - axis] - a[1 - axis]) * (b[axis] - a[axis]) / (b[1 - axis] - a[1 - axis])
                      for ring in rings for a, b in zip(ring, ring[1:]) if (a[1 - axis] > at[1 - axis]) != (b[1 - axis] > at[1 - axis]))
        return min(zip(cuts[::2], cuts[1::2]), key=lambda cut: max(cut[0] - at[axis], at[axis] - cut[1], 0), default=(at[axis], at[axis]))

    def row(x, y):  # free also at the top and at the bottom of the text
        west, east = free((x, y), 0)
        half, middle = min((east - west) * squeeze * ratio / 2, .07), (west + east) / 2  # .07: half the height at 80 pixels per degree
        rows = [(west, east), free((middle, y - half), 0), free((middle, y + half), 0)]
        return max(r[0] for r in rows), min(r[1] for r in rows), y

    west, south, east, north = polygon.bounds
    if not (west < lon < east and south < lat < north):  # on another island
        lon, lat = (west + east) / 2, (south + north) / 2
    squeeze = math.cos(math.radians(lat))
    south, north = free((lon, lat), 1)
    west, east, y = max((row(lon, lat + (north - south) * part) for part in (0, -.06, .06, -.12, .12, -.2, .2)), key=lambda r: round(r[1] - r[0], 2))
    x = (west + east) / 2
    south, north = free((x, y), 1)
    return {"lon": round(x, 3), "lat": round(y, 3), "h": round(north - south, 2), "w": round(max(east - west, 0) * squeeze, 2)}


def counties():
    """n name, lon and lat of its label, and the room for it, h and w, in degrees."""
    rows, lakes = [], great_lakes()
    for f in load("ne_10m_admin_2_counties"):
        p, area = f["properties"], make_valid(shape(f["geometry"])).difference(lakes)
        if p["TYPE_EN"] in ("City", "District of Columbia"):  # independent cities, which are among the cities
            continue
        name = p["NAME_EN"].removesuffix(" Parish").replace("Saint ", "St. ").replace("–", "-")
        name = COUNTIES.get(name, name)
        main = max((g for g in getattr(area, "geoms", [area]) if g.geom_type == "Polygon"), key=lambda polygon: polygon.area)
        rows.append({"n": name, **room(main, p["longitude"], p["latitude"], 1.6 / len(name))})
    rows.sort(key=lambda r: (-r["w"], r["n"]))
    write("counties.json", rows)


os.makedirs(OUT, exist_ok=True)
build(0, "50m", 0.11, 1.0, 0.55, 1.6, False)
build(1, "50m", 0.0, 1.0, 0.0, 0.7, False)
build(2, "10m", 0.0035, 0.5, 0.0, 0.12, True, counties=True)
places()
counties()
