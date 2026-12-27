"""How the weather moves from one map to the next, so that there can be a map for any time in between.

Mixing two maps shows a storm twice, half as strong, at the place it left and at the one it goes to. Moving each map along
first, by its part of the way, keeps the storm in one piece. The way is found by comparing pictures of the vorticity, in
which storms and fronts stand out, with the method that also follows the clouds in update_clouds.py. Every level has its own.

A flow is how far things move, in columns to the east and rows to the south on the grid of GFS.
"""
import numpy as np

SEEN = {850: (-5, 20), 700: (-6, 20), 500: (-10, 25), 300: (-12, 30)}  # the vorticity that is black and white in the pictures, by level
FASTEST = {850: 40, 700: 40, 500: 60, 300: 60}  # m/s, for storms and not for the wind itself. More than that is a mistake
KM = 27.8  # from one row to the next
EDGE = 96  # columns from the other side, for what crosses it
SMOOTH = 8  # points over which a flow is about the same
APART = 12  # points from one number to the next in the files for the page, which is 3 degrees
FINEST = 4  # steps to a quarter of a degree there


def picture(field, low, high):
    """A field in grey, with every second point."""
    import cv2
    small = cv2.resize(field.astype(np.float32), (720, 361), interpolation=cv2.INTER_AREA)
    return np.uint8(np.clip((small - low) / (high - low), 0, 1) * 255)


def turning(spin, level):
    """The picture of the vorticity at a level. What turns the way storms do is bright in both hemispheres."""
    north = np.linspace(1, -1, len(spin))[:, None]
    return picture(spin * np.sign(north), *SEEN[level])


def follow(before, after, hours, fastest):
    """The flow from one picture to the next. It is followed both ways and averaged, so that it suits the moments in between.
    Around the poles, where east is another way for each point, there is none."""
    import cv2
    a, b = (np.pad(image, ((0, 0), (EDGE, EDGE)), 'wrap') for image in (before, after))
    find = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow = cv2.GaussianBlur((find.calc(a, b, None) - find.calc(b, a, None)) / 2, (0, 0), SMOOTH / 2)[:, EDGE:-EDGE] * 2
    flow = cv2.resize(flow, (1440, 721), interpolation=cv2.INTER_LINEAR)
    lat = np.linspace(90, -90, 721)[:, None]
    most = fastest * 3.6 * hours / KM  # rows, and more columns the closer to a pole
    flow /= np.maximum(1, np.hypot(flow[..., 0] * np.maximum(np.cos(np.radians(lat)), .05), flow[..., 1]) / most)[..., None]
    return flow * np.clip((85 - np.abs(lat)) / 10, 0, 1)[..., None].astype(np.float32)


def move(field, flow, part):
    """A field after it has moved by a part of a flow, or for less than 0, before."""
    import cv2
    reach = int(np.ceil(np.abs(part * flow[..., 0]).max())) + 2
    rows, columns = np.mgrid[0:721, 0:1440].astype(np.float32)
    wide = np.pad(field.astype(np.float32), ((0, 0), (reach, reach)), 'wrap')
    return cv2.remap(wide, columns + reach - np.float32(part) * flow[..., 0], np.clip(rows - np.float32(part) * flow[..., 1], 0, 720), cv2.INTER_LINEAR).astype(float)  # blur() needs all the digits


def soften(field, reach):
    """A field without what is smaller than about so many points."""
    import cv2
    wide = np.pad(field.astype(np.float32), ((0, 0), (360, 360)), 'wrap')
    if reach > 8:  # as good, and much faster, on fewer points
        small = cv2.GaussianBlur(cv2.resize(wide, (540, 181), interpolation=cv2.INTER_AREA), (0, 0), reach / 4, borderType=cv2.BORDER_REPLICATE)
        wide = cv2.resize(small, (2160, 721), interpolation=cv2.INTER_LINEAR)
    else:
        wide = cv2.GaussianBlur(wide, (0, 0), reach, borderType=cv2.BORDER_REPLICATE)
    return wide[:, 360:-360].astype(float)


def for_page(flow):
    """A flow as degrees to the east and to the north, without what is too small for the few points of its file."""
    return [soften(flow[..., 0], APART / 2) / 4, -soften(flow[..., 1], APART / 2) / 4]
