"""What the weather satellites over the equator see: how warm the Earth looks from space, by day and by night, and where
there are clouds, on the map that the clouds of the page are drawn on.

A picture here has both for each point: a temperature in kelvin, from the infrared, and the share of it that is under
clouds, 0 to 1, or NaN where that is not known. The second comes from the cloud maps that NOAA and EUMETSAT make. They
compare many colours of light, so they find low clouds too, which look hardly colder than the ground.

Each satellite looks at its own side of the Earth all the time, and takes a picture of all of it every 10 or 15 minutes.
SATELLITES has them, each with the part of the map that it is used for. A picture is there 10 to 30 minutes after the
satellite began with it, and now and then one is missing, so view() also makes one for a time in between, or for a little
after the last one, by moving the clouds along. Where a satellite has nothing for longer, MOSAIC stands in: NOAA's own
picture of the whole Earth, which comes only once an hour, and without a cloud map.

A flow is how far things move in an hour, in columns to the east and rows to the south on the map.
"""
import bz2
import concurrent.futures
import datetime as dt
import io
import re
import struct
import sys
import time
import urllib.error
import urllib.request

import numpy as np

from update_weather import get

MINUTE = dt.timedelta(minutes=1)
WIDTH, HEIGHT = 4096, 2304  # of the map: once around the Earth from 180 degrees west, and on a Mercator map from 70.6 degrees north to south
TOP = np.pi * HEIGHT / WIDTH  # its north edge, on that map
KM = 40075 / WIDTH  # from one point to the next at the equator
FASTEST = 300  # km/h, so that a cloud that comes or goes is not taken for one that moved
SOFT = 3  # degrees over which one satellite passes into the next
EDGE = 6  # degrees more of each picture, for clouds that come in from there
EUMETSAT, PATIENCE = 'https://view.eumetsat.int/geoserver/', 30  # where its pictures are, and seconds to wait for one
COLDEST = 160  # kelvin. Nothing on Earth looks colder, so that is a mistake
STEPS = 0, 0, .8, 1  # what the four steps of NOAA's cloud maps count: clear, probably clear, probably cloudy, cloudy
WAIT = 40  # minutes to wait for the cloud map of a picture, which can come a little later
NEAR = 30  # minutes from a picture to the cloud maps that will do, when its own does not come
ENOUGH = 3  # cloud maps of a satellite that did not arrive one after another, until no more are asked for


def mercator(lat):
    return np.arcsinh(np.tan(np.radians(lat)))


LON = -180 + (np.arange(WIDTH) + .5) * 360 / WIDTH
LAT = np.degrees(np.arctan(np.sinh(TOP * (1 - 2 * (np.arange(HEIGHT) + .5) / HEIGHT))))


# The files. Each reader returns how warm each point of the picture looks, in kelvin, with NaN where nothing was seen, and a
# function that says where in the picture a place on Earth is: its column and its row, or less than 0 if it is out of sight.

def sight(lat, lon, over, far, wide, high):
    """The line from a satellite to places on Earth, in the unit of the last three: towards the middle of the Earth, east and north. And whether
    the place is on this side of the Earth. The satellite is over the longitude `over`, `far` from the middle of the Earth,
    which is `wide` at the equator and `high` at the poles."""
    lat, lon = np.radians(lat, dtype=np.float32), np.radians((lon - over + 180) % 360 - 180, dtype=np.float32)
    flat = (high / wide) ** 2
    down = np.arctan(flat * np.tan(lat))
    out = high / np.sqrt(1 - (1 - flat) * np.cos(down) ** 2)
    x, east, north = out * np.cos(down) * np.cos(lon), out * np.cos(down) * np.sin(lon), out * np.sin(down)
    return far - x, east, north, (far - x) * x > east ** 2 + north ** 2 / flat


def goes(files):
    """A picture of an American satellite: one file, in which NOAA has already worked out the temperature."""
    import h5py
    with h5py.File(io.BytesIO(files[0])) as file:
        number = lambda name, holder: float(np.ravel(holder.attrs[name])[0])
        eye, seen = file['goes_imager_projection'], file['CMI']
        shade = seen[:]
        warmth = shade.astype(np.float32) * number('scale_factor', seen) + number('add_offset', seen)
        warmth[shade == np.ravel(seen.attrs['_FillValue'])[0]] = np.nan
        wide, high = number('semi_major_axis', eye), number('semi_minor_axis', eye)
        over, far = number('longitude_of_projection_origin', eye), number('perspective_point_height', eye) + wide
        (step_x, first_x), (step_y, first_y) = ([number('scale_factor', file[k]), number('add_offset', file[k])] for k in 'xy')

    def place(lat, lon):
        ahead, east, north, seen = sight(lat, lon, over, far, wide, high)
        column = (np.arcsin(east / np.sqrt(ahead ** 2 + east ** 2 + north ** 2)) - first_x) / step_x
        return np.where(seen, column, -1), np.where(seen, (np.arctan(north / ahead) - first_y) / step_y, -1)
    return warmth, place


def himawari(files):
    """A picture of the Japanese satellite, in ten strips. The Himawari Standard Data User's Guide of the Japan
    Meteorological Agency says where everything is in them."""
    warmth = None
    for data in files:
        data = bz2.decompress(data)
        start, block = 0, {}
        while len(block) < 11:
            number, size = struct.unpack_from('<BH', data, start)
            block[number] = start
            start += size
        ask = lambda kind, number, at: struct.unpack_from('<' + kind, data, block[number] + at)
        columns, rows = ask('HH', 2, 5)
        over, scale_x, scale_y, middle_x, middle_y, far, wide, high = ask('dIIffddd', 3, 3)
        wave, = ask('d', 5, 5)
        wrong, outside = ask('HH', 5, 15)
        gain, least, c0, c1, c2, _, _, _, light, planck, boltzmann = ask('11d', 5, 19)
        first, = ask('H', 7, 5)
        wave *= 1e-6
        glow = np.maximum(np.arange(65536) * gain + least, 1e-3) * 1e6  # what each number stands for, and then the warmth that glows like that
        warm = planck * light / (boltzmann * wave * np.log(2 * planck * light ** 2 / (wave ** 5 * glow) + 1))
        table = (c0 + c1 * warm + c2 * warm ** 2).astype(np.float32)
        table[[wrong, outside]] = np.nan
        if warmth is None:
            warmth = np.full((columns, columns), np.nan, np.float32)
        warmth[first - 1:first - 1 + rows] = table[np.frombuffer(data, '<u2', columns * rows, len(data) - 2 * columns * rows).reshape(rows, columns)]

    def place(lat, lon):
        ahead, east, north, seen = sight(lat, lon, over, far, wide, high)
        column = middle_x - 1 + np.degrees(np.arctan(east / ahead)) * scale_x / 65536
        return np.where(seen, column, -1), np.where(seen, middle_y - 1 - np.degrees(np.arcsin(north / np.sqrt(ahead ** 2 + east ** 2 + north ** 2))) * scale_y / 65536, -1)
    return warmth, place


def gmgsi(files):
    """NOAA's hourly picture of the whole Earth."""
    import h5py
    with h5py.File(io.BytesIO(files[0])) as file:
        shade, flag = file['data'][0], file['dqf'][0]
        lat, lon = file['lat'][:, 0].astype(float), file['lon'][0].astype(float)
    lon[0] -= 360 * (lon[0] > 0)  # the first column is written as 180 degrees east
    rows, around = mercator(lat), 5000  # columns in a full circle, though most files leave out the last one
    if not (around - 1 <= len(lon) <= around and np.allclose(np.diff(lon), 360 / around, atol=.001) and np.allclose(np.diff(rows), np.diff(rows).mean(), rtol=.01) and lat[0] > lat[-1]):
        raise ValueError(f'not the expected grid: {shade.shape}, from {lat[0]}, {lon[0]} to {lat[-1]}, {lon[-1]}')
    warmth = np.where(shade > 176, 418 - shade, 330 - shade / 2).astype(np.float32)  # the usual scale for shades of grey in infrared pictures
    warmth[(flag > 0) | (shade < 0) | (shade >= 255)] = np.nan
    if len(lon) < around:
        warmth = np.hstack([warmth, warmth[:, -1:]])
    side = 8  # columns from the other side, so that the ends meet

    def place(lat, lon):
        return ((lon - first) % 360) / 360 * around + side, (rows[0] - mercator(lat)) / (rows[0] - rows[-1]) * (len(rows) - 1)
    first = lon[0]
    return np.pad(warmth, ((0, 0), (side, side)), 'wrap'), place


class Distant(io.RawIOBase):
    """A file on the internet. Only the pieces of it that are read are fetched."""
    PIECE = 1 << 16

    def __init__(self, url):
        self.url, self.at, self.pieces = url, 0, {}
        with urllib.request.urlopen(urllib.request.Request(url, method='HEAD', headers={'User-Agent': 'globe-updater/1'}), timeout=30) as answer:
            self.size = int(answer.headers['Content-Length'])

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, to, whence=io.SEEK_SET):
        self.at = to + {io.SEEK_SET: 0, io.SEEK_CUR: self.at, io.SEEK_END: self.size}[whence]
        return self.at

    def tell(self):
        return self.at

    def bring(self, parts):
        """Fetch what is still missing of some parts, given as pairs of a start and a size."""
        need = sorted({i for start, size in parts for i in range(start // self.PIECE, (start + size - 1) // self.PIECE + 1)} - self.pieces.keys())
        runs = []
        for i in need:
            if runs and i - runs[-1][1] <= 2:
                runs[-1][1] = i
            else:
                runs.append([i, i])
        ask = lambda run: get(self.url, run[0] * self.PIECE, min(self.size, (run[1] + 1) * self.PIECE) - 1)
        with concurrent.futures.ThreadPoolExecutor(16) as pool:
            for (first, _), data in zip(runs, pool.map(ask, runs)):
                self.pieces |= {first + i: data[i * self.PIECE:(i + 1) * self.PIECE] for i in range(-(-len(data) // self.PIECE))}

    def readinto(self, buffer):
        size = max(0, min(len(buffer), self.size - self.at))
        if size:
            self.bring([(self.at, size)])
            first = self.at // self.PIECE
            start = self.at - first * self.PIECE
            buffer[:size] = b''.join(self.pieces[i] for i in range(first, (self.at + size - 1) // self.PIECE + 1))[start:start + size]
            self.at += size
        return size


def noaa_map(field):
    """How to read NOAA's cloud map from a file that has much more: only that field is fetched. It has the points of the
    infrared picture. Returns the share of each that is under clouds."""
    def read(url):
        import h5py
        with Distant(url) as distant, h5py.File(distant) as file:
            parts = []
            file[field].id.chunk_iter(lambda one: parts.append((one.byte_offset, one.size)))
            distant.bring(parts)
            step = file[field][:]
        return np.float32([*STEPS, np.nan])[np.where((step >= 0) & (step < len(STEPS)), step, len(STEPS)).astype(int)]
    return read


# Where the files are. Each finder returns the addresses of the files of each picture between two times, by the time that it is for.
# Those for cloud maps have one address for each.

def listing(bucket, prefix):
    return re.findall('<Key>([^<>&]+)</Key>', get(f'https://{bucket}.s3.amazonaws.com/?list-type=2&prefix={prefix}').decode())


def every(minutes, start, end):
    """The times between two, both included, that are whole so many minutes."""
    first = start.replace(hour=0, minute=0, second=0, microsecond=0)
    count = lambda when: (when - first) / (minutes * MINUTE)
    return [first + i * minutes * MINUTE for i in range(int(np.ceil(count(start))), int(count(end)) + 1)]


def ask_all(ask, times):
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        return [one for some in pool.map(ask, times) for one in some]


def find_goes(number, kind='CMIPF', name='C13'):
    bucket = f'noaa-goes{number}'

    def find(start, end):
        keys = ask_all(lambda hour: listing(bucket, f'ABI-L2-{kind}/{hour:%Y/%j/%H}/OR_ABI-L2-{kind}-M6{name}_G{number}'), every(60, start - 59 * MINUTE, end))
        began = lambda key: dt.datetime.strptime(re.search(r'_s(\d{11})', key)[1], '%Y%j%H%M').replace(tzinfo=dt.timezone.utc)
        return {when - when.minute % 10 * MINUTE: [f'https://{bucket}.s3.amazonaws.com/{key}'] for key, when in ((key, began(key)) for key in keys) if start <= when <= end}
    return find


def find_goes_map(number):
    find = find_goes(number, 'ACMF', '')
    return lambda start, end: {when: address for when, (address,) in find(start, end).items()}


def find_himawari(start, end):
    bucket = 'noaa-himawari9'
    ask = lambda when: [(when, sorted(listing(bucket, f'AHI-L1b-FLDK/{when:%Y/%m/%d/%H%M}/HS_H09_{when:%Y%m%d_%H%M}_B13_FLDK_R20_S')))]
    return {when: [f'https://{bucket}.s3.amazonaws.com/{key}' for key in keys] for when, keys in ask_all(ask, every(10, start, end)) if len(keys) == 10}


def find_himawari_map(start, end):
    bucket = 'noaa-himawari9'
    ask = lambda when: [(when, key) for key in listing(bucket, f'AHI-L2-FLDK-Clouds/{when:%Y/%m/%d/%H%M}/AHI-CMSK')[-1:]]
    return {when: f'https://{bucket}.s3.amazonaws.com/{key}' for when, key in ask_all(ask, every(10, start, end))}


def find_gmgsi(start, end):
    bucket = 'noaa-gmgsi-pds'
    ask = lambda hour: [(hour, key) for key in sorted(listing(bucket, f'GMGSI_LW/{hour:%Y/%m/%d/%H}/'))[-1:]]
    return {hour: [f'https://{bucket}.s3.amazonaws.com/{key}'] for hour, key in ask_all(ask, every(60, start, end))}


class Satellite:
    """name: how it is called in the files. area: what it is used for, in words for the page. west, east: the same as
    longitudes, counted eastwards. pictures, read: how to find and read its pictures, as above, and maps, read_map: its cloud
    maps. gap: minutes between two of its pictures up to which the time in between can be filled in, and ahead: for how many
    minutes after the last one its clouds can be carried on."""
    slow = False  # whether waiting for its pictures takes longer than reading them
    sure = 1  # how far to trust its cloud map where nothing looks colder than the ground, 0 to 1
    apart = 0  # minutes between a picture and its cloud map
    missed = 0  # cloud maps that did not arrive since the last one that did

    def __init__(self, name, area, west, east, pictures, read, maps=None, read_map=None, gap=45, ahead=45):
        self.name, self.area, self.pictures, self.read, self.maps, self.read_map, self.gap, self.ahead = name, area, pictures, read, maps, read_map, gap, ahead
        whole = east - west >= 360
        first, last = (0, WIDTH) if whole else (int(np.floor((degree + 180) / 360 * WIDTH)) for degree in (west - SOFT / 2 - EDGE, east + SOFT / 2 + EDGE))
        self.columns = np.arange(first, last) % WIDTH  # of the map, that its picture has
        along = -180 + (np.arange(first, last) + .5) * 360 / WIDTH
        self.share = np.ones(WIDTH) if whole else np.clip((along - west) / SOFT + .5, 0, 1) * np.clip((east - along) / SOFT + .5, 0, 1)

    def find(self, start, end):
        """The pictures between two times, by time: the addresses of the files of each, and those of the two cloud maps that
        are nearest to it. One that still waits for its own is left out, unless no new ones come."""
        pictures, maps = self.pictures(start, end), {}
        if self.maps and pictures:
            try:
                maps = self.maps(start - NEAR * MINUTE, end)
            except Exception as error:  # the picture is there all the same
                print(f'clouds: cloud maps of {self.name}: {error!r}', file=sys.stderr)
        found, coming = {}, maps and end - max(maps) <= WAIT * MINUTE
        for when, files in pictures.items():
            near = sorted((t for t in maps if abs(t - when) <= NEAR * MINUTE), key=lambda t: (abs(t - when), t))[:2]
            if not coming or end - when > WAIT * MINUTE or near and abs(near[0] - when) <= self.apart * MINUTE:
                found[when] = files, [maps[t] for t in near]
        return found

    def cloudy(self, maps, shape):
        """The first of some cloud maps that can be read, or nothing known."""
        for address in maps:
            if self.missed >= ENOUGH:  # do not wait for each of the others too
                break
            try:
                share = self.read_map(address)
                if share.shape != shape:
                    raise ValueError(f'{share.shape} points, and not {shape}')
                self.missed = 0
                return share
            except Exception as error:  # the next one, or the clouds that look cold
                self.missed += 1
                print(f'clouds: {address}: {error!r}', file=sys.stderr)
        return np.full(shape, np.nan, np.float32)

    def look(self, addresses):
        """One picture, on its part of the map. Each point is the mean of what the satellite sees around it."""
        import cv2
        files, maps = addresses
        with concurrent.futures.ThreadPoolExecutor(5) as pool:
            warmth, place = self.read(list(pool.map(get, files)))
        finer = lambda first, step, count: first + step * (np.arange(2 * count) / 2 + .25)
        lon = finer(-180 + self.columns[0] * 360 / WIDTH, 360 / WIDTH, len(self.columns))
        lat = np.degrees(np.arctan(np.sinh(finer(TOP, -2 * TOP / HEIGHT, HEIGHT))))
        with np.errstate(invalid='ignore', divide='ignore'):
            column, row = (np.float32(one) for one in place(lat[:, None], lon[None]))
        column, row = np.broadcast_to(column, (2 * HEIGHT, len(lon))).copy(), np.broadcast_to(row, (2 * HEIGHT, len(lon))).copy()

        def put(seen, lost):
            seen, whole = cv2.blur(np.where(lost, 0, seen), (3, 3)), cv2.blur(np.float32(~lost), (3, 3)) > .99
            found, good = (halve(cv2.remap(np.float32(one), column, row, cv2.INTER_LINEAR, borderValue=0)) for one in (seen, whole))
            return np.where(good > .99, found, np.nan)
        with np.errstate(invalid='ignore'):
            seen = self.whole(put(warmth, ~(warmth > COLDEST)))
        share = self.cloudy(maps, warmth.shape)
        return both(seen, put(share, np.isnan(share)))

    def whole(self, warmth):
        """The picture, unless some of its own part is missing. Now and then a file has only strips of the Earth."""
        lost = np.isnan(warmth[np.abs(LAT) < 60][:, self.share > .3]).mean()
        if lost > .01:
            raise ValueError(f'{lost:.0%} of the picture is missing')
        return warmth


class Meteosat(Satellite):
    """One of the European satellites. Their owner, EUMETSAT, draws their pictures on any map, in shades of grey, so they come
    ready for this one. layer, map_layer: how they and the cloud maps are called there. over: the longitude it is above. every: minutes between two
    pictures. The cloud maps come every 15 minutes. scan: minutes from the time that a picture has there until the satellite
    looks at Europe and Asia, because it begins in the south. shades: pairs of a shade and the temperature that it stands
    for, found by comparing with MOSAIC."""
    slow = True
    sure = 0  # by airport reports, most of what it calls cloudy without that being any colder than the ground is clear

    def __init__(self, name, area, west, east, layer, map_layer, over, every, scan, shades):
        super().__init__(name, area, west, east, lambda *span: {when: [self.address(layer, t, 'jpeg')] for when, t in self.times(layer, every, *span)}, None,
                         lambda *span: {when: self.address(map_layer, t, 'gif', 2) for when, t in self.times(map_layer, 15, *span)}, self.read_colours)
        self.over, self.scan, self.shades, self.apart = over, scan * MINUTE, shades, 0 if every == 15 else 10

    def times(self, layer, minutes, start, end):
        """When it looked at Europe and Asia, and the time that the picture has."""
        about = fetch(f'{EUMETSAT}{layer.replace(":", "/")}/wms?service=WMS&version=1.3.0&request=GetCapabilities', 'text/xml', PATIENCE).decode()
        newest = dt.datetime.fromisoformat(re.search(r'<Dimension name="time"[^>]*>[^<]*/([\dT:-]+)[.\d]*Z/PT', about)[1]).replace(tzinfo=dt.timezone.utc)
        return [(when + self.scan, when) for when in every(minutes, start - self.scan, min(end, newest))]

    def address(self, layer, when, kind, finer=1):
        half = 20037508.342789244  # metres around half of the equator on that kind of map
        west, top = half * (self.columns[0] / WIDTH * 2 - 1), half * HEIGHT / WIDTH
        box = f'{west},{-top},{west + 2 * half * len(self.columns) / WIDTH},{top}'
        return f'{EUMETSAT}ows?service=WMS&version=1.3.0&request=GetMap&layers={layer}&styles=&crs=EPSG:3857&bbox={box}&width={len(self.columns) * finer}&height={HEIGHT * finer}&format=image/{kind}&time={when:%Y-%m-%dT%H:%M}:00.000Z'

    def read_colours(self, address):
        """A cloud map, which has blue for clear sky over water, green for that over land, and white for clouds, and for what the satellite does not see."""
        from PIL import Image
        colours = np.asarray(Image.open(io.BytesIO(fetch(address, 'image/gif', PATIENCE * 2 / 3))).convert('RGB'))
        white, clear = (colours > 200).all(2), (colours.max(2) > 100) & (colours.min(2) < 60)
        if (lost := 1 - (white | clear).mean()) > .01 or white.all():
            raise ValueError(f'not the colours that were expected: {lost:.0%} are others')
        return halve(np.float32(white))

    def look(self, addresses):
        import cv2
        from PIL import Image
        (picture,), maps = addresses
        shade = np.asarray(Image.open(io.BytesIO(fetch(picture, 'image/jpeg', PATIENCE))).convert('L'))
        if shade.shape != (HEIGHT, len(self.columns)):
            raise ValueError(f'not the size that was asked for: {shade.shape}')
        warmth = np.interp(np.arange(256), *zip(*self.shades))[shade].astype(np.float16)
        far = np.cos(np.radians(LAT))[:, None] * np.cos(np.radians(LON[self.columns] - self.over)) < .4  # over 66 degrees from the place below the satellite
        white = shade > 249
        if (lost := white[~far].mean()) > .02:  # clouds are hardly ever that cold
            raise ValueError(f'{lost:.0%} of the picture is blank')
        warmth[cv2.dilate(np.uint8(far & white), np.ones((9, 9))) > 0] = np.nan  # the satellite does not see that far
        return both(self.whole(warmth), np.where(far, np.nan, self.cloudy(maps, warmth.shape)))  # the cloud maps end a little further out


def halve(seen):
    """A picture with half as many points each way."""
    return seen.reshape(seen.shape[0] // 2, 2, -1, 2).mean((1, 3))


def both(warmth, share):
    """A picture, with soft edges for the clouds of the cloud map: those would take a lot of room in a file."""
    import cv2
    known = np.isfinite(share)
    return np.dstack([warmth, np.where(known, cv2.GaussianBlur(np.where(known, share, 0), (0, 0), .6), np.nan)]).astype(np.float16)


def fetch(address, kind, patience):
    """A file of that kind from EUMETSAT, if it is there and arrives within so many seconds. When many are asked for, it can be slow, or too busy."""
    end = time.monotonic() + patience
    while True:
        try:
            return arrive(address, kind, end)
        except urllib.error.HTTPError as error:
            if error.code < 500 or time.monotonic() > end - 5:
                raise
            time.sleep(3)


def arrive(address, kind, end):
    left = lambda: end - time.monotonic()
    with urllib.request.urlopen(urllib.request.Request(address, headers={'User-Agent': 'globe-updater/1'}), timeout=max(1, left())) as answer:
        if answer.headers.get_content_type() != kind or answer.headers['Warning']:  # what is wrong, or a picture of another time
            raise ValueError(f'{answer.headers["Warning"] or answer.read(600).decode(errors="replace")}')
        data = b''
        while part := answer.read1(1 << 16):
            data += part
            if left() < 0:
                raise TimeoutError(f'only {len(data) // 1024} kB in time')
    return data


SATELLITES = [
    # Anything warmer than 302 kelvin has one of the darkest shades there, so those stand for a hot desert without clouds.
    Meteosat('meteosat', 'Europe and Africa', -37.6, 22.75, 'mtg_fd:ir105_hrfi', 'msg_fes:clm', 0, 10, 10,
             [(0, 335), (5, 302), (10, 299.5), (20, 294.8), (40, 286.2), (100, 260.5), (160, 235), (190, 221.4), (255, 195)]),
    Meteosat('meteosat-indian', 'the Middle East and India', 22.75, 93, 'msg_iodc:ir108', 'msg_iodc:clm', 45.5, 15, 10,
             [(0, 335), (3, 302), (10, 297.5), (20, 294.5), (40, 286.5), (80, 275.5), (110, 264.2), (150, 250.1), (180, 240.8), (210, 228.6), (240, 213.1), (255, 204)]),
    Satellite('himawari', 'East Asia and Australia', 93, 181.5, find_himawari, himawari, find_himawari_map, noaa_map('CloudMask')),
    Satellite('goes-west', 'the Pacific and the west of North America', -178.5, -106, find_goes(18), goes, find_goes_map(18), noaa_map('ACM')),
    Satellite('goes-east', 'the Americas', -106, -37.6, find_goes(19), goes, find_goes_map(19), noaa_map('ACM')),
]
MOSAIC = Satellite('mosaic', '', -180, 180, find_gmgsi, gmgsi, gap=130, ahead=200)


# From one picture to another

def grey(warmth):
    """A picture to follow the clouds in: black for warm, and white for the coldest clouds."""
    return np.uint8(np.rint(np.clip((290 - np.nan_to_num(warmth.astype(np.float32), nan=290)) / 80, 0, 1) * 255))


def follow(before, after, hours):
    """The flow from one grey picture to the next, some hours later. It is followed both ways and averaged."""
    import cv2
    find, size = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM), before.shape[::-1]
    if far := hours > .75:  # so long that fast clouds are missed on the whole picture
        before, after = (cv2.resize(image, None, fx=.6, fy=.6, interpolation=cv2.INTER_AREA) for image in (before, after))
        find.setPatchSize(16)
    flow = (find.calc(before, after, None) - find.calc(after, before, None)) / 2 / hours
    if far:
        flow = cv2.resize(flow, size, interpolation=cv2.INTER_LINEAR) / np.float32([before.shape[1] / size[0], before.shape[0] / size[1]])
    most = FASTEST / (KM * np.cos(np.radians(LAT)))
    return flow / np.maximum(1, np.hypot(flow[..., 0], flow[..., 1]) / most[:, None])[..., None].astype(np.float32)


def move(field, flow, hours):
    """A field after it has moved for some hours, or for less than 0, before."""
    import cv2
    rows, columns = np.mgrid[0:field.shape[0], 0:field.shape[1]].astype(np.float32)
    take = lambda one, way: cv2.remap(one, columns - way[..., 0], rows - way[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    way = flow * np.float32(hours)
    return take(np.float32(field), np.dstack([take(way[..., 0], way), take(way[..., 1], way)]))  # each point goes the way of the place it comes from


def sources(times, when, gap, ahead):
    """The times of the pictures from which to make one for that time: itself, the two around it, or an earlier one and the
    last one. Nothing if they are too far away."""
    if when in times:
        return [when]
    before, after = (sorted(t for t in times if (t < when) == early) for early in (True, False))
    if before and after and after[0] - before[-1] <= gap * MINUTE:
        return [before[-1], after[0]]
    if before and when - before[-1] <= ahead * MINUTE:
        earlier = [t for t in before if 15 * MINUTE <= before[-1] - t <= max(45, gap) * MINUTE]
        return [earlier[-1], before[-1]] if earlier else []
    return []


def view(pictures, times, when):
    """The picture for that time, from those of the times that sources() gave. What only one of them knows comes from that."""
    if len(times) == 1:
        return pictures[times[0]].astype(np.float32)
    one, other = (pictures[t] for t in times)
    hours = lambda span: span / (60 * MINUTE)
    flow = follow(grey(one[..., 0]), grey(other[..., 0]), hours(times[1] - times[0]))
    part = min(1, (when - times[0]) / (times[1] - times[0]))
    one, other = move(one, flow, hours(when - times[0])), move(other, flow, hours(when - times[1]))
    return np.where(np.isnan(one), other, np.where(np.isnan(other), one, np.nan_to_num(one) * (1 - part) + np.nan_to_num(other) * part))


def join(parts):
    """One field of the whole Earth, from the part of each satellite: pairs of a satellite and its field."""
    total, weight = np.zeros((HEIGHT, WIDTH), np.float32), np.zeros((HEIGHT, WIDTH), np.float32)
    for satellite, seen in parts:
        here = np.isfinite(seen) * satellite.share.astype(np.float32)
        total[:, satellite.columns] += np.nan_to_num(seen, nan=0) * here
        weight[:, satellite.columns] += here
    return np.where(weight > .3, total / np.maximum(weight, .3), np.nan)
