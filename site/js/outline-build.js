// Reads an outlines file and packs it for lineMesh. Runs in a worker, because
// the close-up file holds half a million points.

const RAD = Math.PI / 180;

/** unit: how many steps the numbers count in one degree. */
export function decode(text, unit = 1000) {
  const out = [];
  let i = 0, x = 0, y = 0;
  const next = () => {
    let shift = 0, v = 0, c;
    do { c = text.charCodeAt(i++) - 63; v |= (c & 31) << shift; shift += 5; } while (c >= 32);
    return v & 1 ? ~(v >> 1) : v >> 1;
  };
  while (i < text.length) { x += next(); y += next(); out.push(x / unit, y / unit); }
  return out;
}

/** Lists of lon,lat,lon,lat… by kind, cut into cells of the given size in degrees so that far ones can be skipped. */
export function pack(lines, cell) {
  const cells = new Map();
  for (const { kind, points } of lines) {
    let lon = points[0], lat = points[1], along = 0;
    let c = Math.cos(lat * RAD), ax = c * Math.sin(lon * RAD), ay = Math.sin(lat * RAD), az = c * Math.cos(lon * RAD);
    for (let i = 2; i < points.length; i += 2) {
      const key = `${kind} ${Math.floor((lon + points[i] + 360) / 2 / cell)} ${Math.floor((lat + points[i + 1] + 180) / 2 / cell)}`;
      lon = points[i];
      lat = points[i + 1];
      c = Math.cos(lat * RAD);
      const bx = c * Math.sin(lon * RAD), by = Math.sin(lat * RAD), bz = c * Math.cos(lon * RAD);
      const end = along + Math.hypot(bx - ax, by - ay, bz - az);
      let list = cells.get(key);
      if (!list) cells.set(key, list = { kind, pieces: [] });
      list.pieces.push(ax, ay, az, bx, by, bz, along, end);
      ax = bx; ay = by; az = bz; along = end;
    }
  }
  return [...cells.values()].map(({ kind, pieces }) => {
    let x = 0, y = 0, z = 0, r = 0;
    const n = pieces.length / 8;
    for (let i = 0; i < pieces.length; i += 8) { x += pieces[i]; y += pieces[i + 1]; z += pieces[i + 2]; }
    x /= n; y /= n; z /= n;
    for (let i = 0; i < pieces.length; i += 8) {
      r = Math.max(r, Math.hypot(pieces[i] - x, pieces[i + 1] - y, pieces[i + 2] - z), Math.hypot(pieces[i + 3] - x, pieces[i + 4] - y, pieces[i + 5] - z));
    }
    return { kind, bounds: { center: [x, y, z], radius: r }, pieces: new Float32Array(pieces) };
  });
}

export async function build(url, cell) {
  const answer = await fetch(url);
  if (!answer.ok) throw new Error(`${url}: ${answer.status}`);
  return pack((await answer.json()).map(row => ({ kind: row.k, points: decode(row.p) })), cell);
}
