"""Points as short text: differences, zigzag encoded, in 5-bit groups as printable
characters (the same scheme as Google's encoded polylines, but longitude first).
decode() here and in js/outline-build.js reads it back."""


def encode(points, unit=1000):
    """points: longitude and latitude in degrees, kept to 1/unit of a degree. Repeated points are dropped.
    Returns the text and the number of points, or None and the number if fewer than two are left."""
    out, px, py, count = [], 0, 0, 0
    for p in points:
        x, y = round(p[0] * unit), round(p[1] * unit)
        if count and x == px and y == py:
            continue
        for d in (x - px, y - py):
            v = ~(d << 1) if d < 0 else d << 1
            while v >= 32:
                out.append(chr((32 | (v & 31)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        px, py, count = x, y, count + 1
    return ("".join(out) if count > 1 else None), count


def decode(text, unit=1000):
    """All the longitudes, and all the latitudes, in degrees."""
    import numpy as np  # which update_events.py has to do without
    groups = np.frombuffer(text.encode(), np.uint8).astype(np.int64) - 63
    last = groups < 32  # of each number
    starts = np.flatnonzero(np.concatenate([[True], last[:-1]]))
    place = np.arange(len(groups)) - np.repeat(starts, np.diff(np.append(starts, len(groups))))
    folded = np.add.reduceat((groups & 31) << (5 * place), starts)
    steps = np.where(folded & 1, ~(folded >> 1), folded >> 1).reshape(-1, 2)
    return (steps.cumsum(0) / unit).T
