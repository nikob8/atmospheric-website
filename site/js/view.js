// Where the camera is, and the maths between the screen and the Earth.
//
// The Earth is a unit sphere. North is +y, 0°N 0°E is +z and 0°N 90°E is +x.
// The camera always looks at the centre of the Earth with north up, so three
// numbers describe it: lon and lat (radians) of the point in the middle of the
// screen, and dist, its distance from the centre of the Earth in Earth radii.

const FOV = 30 * Math.PI / 180;
export const MIN_DIST = 1.06;

export const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
export const wrap = a => a - 2 * Math.PI * Math.round(a / (2 * Math.PI)); // to -π..π

export function toVector(lon, lat) {
  const c = Math.cos(lat);
  return [c * Math.sin(lon), Math.sin(lat), c * Math.cos(lon)];
}

export class View {
  lon = 0;
  lat = 0;
  dist = 5;
  width = 1;
  height = 1;

  get focal() { return this.height / 2 / Math.tan(FOV / 2); } // in CSS pixels
  get fov() { return FOV * 180 / Math.PI; }

  /** The distance at which the whole globe fits the window. */
  get fitDist() {
    const radius = Math.min(this.width * .455, this.height * .42);
    return Math.hypot(1, this.focal / radius);
  }

  get maxDist() { return this.fitDist * 1.6; }

  /** CSS pixels per radian of the Earth's surface in the middle of the screen. */
  get scale() { return this.focal / (this.dist - 1); }

  /** How far in we are: 1 when the globe fits the window, 2 at twice that scale. */
  get zoom() { return (this.fitDist - 1) / (this.dist - 1); }

  /** The zoom of web maps at which the Earth has about this scale, less a little. Names and weather stations go by it. */
  get level() { return Math.log2(this.scale * 2 * Math.PI / 256) - .8; }

  resize(width, height) {
    const zoom = this.zoom, fresh = this.width === 1;
    this.width = Math.max(1, width);
    this.height = Math.max(1, height);
    this.dist = fresh ? this.fitDist : clamp(1 + (this.fitDist - 1) / zoom, MIN_DIST, this.maxDist);
  }

  set(lon, lat, dist = this.dist) {
    this.lon = wrap(lon);
    this.lat = clamp(lat, -Math.PI / 2, Math.PI / 2);
    this.dist = clamp(dist, MIN_DIST, this.maxDist);
  }

  /** Earth vector to camera axes: x right, y up, z towards the camera. */
  toCamera([x, y, z]) {
    const sl = Math.sin(this.lon), cl = Math.cos(this.lon), sp = Math.sin(this.lat), cp = Math.cos(this.lat);
    const depth = x * sl + z * cl;
    return [x * cl - z * sl, y * cp - depth * sp, y * sp + depth * cp];
  }

  /** Screen position of a place. facing is 1 in the middle of the globe, 0 at its edge, negative behind it. */
  project(lon, lat) {
    const [x, y, z] = this.toCamera(toVector(lon, lat));
    const depth = this.dist - z;
    return {
      x: this.width / 2 + this.focal * x / depth,
      y: this.height / 2 - this.focal * y / depth,
      facing: (this.dist * z - 1) / Math.hypot(x, y, depth),
    };
  }

  /** The point of the globe under a screen position, in camera axes, or null off the globe. */
  hit(px, py, dist = this.dist) {
    const x = (px - this.width / 2) / this.focal, y = (this.height / 2 - py) / this.focal;
    const a = x * x + y * y + 1, c = dist * dist - 1, disc = dist * dist - a * c;
    if (disc < 0) return null;
    const t = c / (dist + Math.sqrt(disc));
    const z = dist - t;
    const v = [x * t, y * t, z];
    v.facing = (dist * z - 1) / Math.hypot(v[0], v[1], t);
    return v;
  }

  /** The place under a screen position, or null off the globe. */
  unproject(px, py) {
    const v = this.hit(px, py);
    if (!v) return null;
    const sp = Math.sin(this.lat), cp = Math.cos(this.lat);
    const y = v[1] * cp + v[2] * sp, depth = v[2] * cp - v[1] * sp;
    return { lon: wrap(this.lon + Math.atan2(v[0], depth)), lat: Math.asin(clamp(y, -1, 1)), facing: v.facing };
  }

  /**
   * Turn the globe so that a place sits under a screen position, north still up.
   * Returns false, changing nothing, when that position is off the globe.
   */
  pin(place, px, py, dist = this.dist) {
    dist = clamp(dist, MIN_DIST, this.maxDist);
    const v = this.hit(px, py, dist);
    if (!v) return false;
    const c = Math.cos(place.lat);
    const s = clamp(v[0] / Math.max(c, 1e-9), -1, 1);
    // Two turns bring the place to the right x: near side of the pole, or beyond it. Keep to ours.
    const near = Math.asin(s), far = wrap(Math.PI - near), now = wrap(place.lon - this.lon);
    const turn = Math.abs(wrap(now - near)) <= Math.abs(wrap(now - far)) ? near : far;
    const tilt = Math.atan2(Math.sin(place.lat), c * Math.cos(turn)) - Math.atan2(v[1], v[2]);
    this.set(place.lon - turn, wrap(tilt), dist);
    return true;
  }
}
