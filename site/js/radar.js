// Rain and snow as weather radars see them now. RainViewer joins the public radars of the
// world into one picture every ten minutes. It comes in tiles: the whole Earth in a few, and
// from close by finer ones for what the window shows. radar-tiles.js fetches them.

import { ClampToEdgeWrapping, DataTexture, LinearFilter, LinearMipmapLinearFilter, RGFormat, RedFormat, RepeatWrapping, UnsignedByteType, Vector2, Vector4 } from 'three';
import { Feed, ago, clock } from './feed.js';
import { DAYLIGHT, shared } from './lines.js';
import { LOOK } from './picture.js';
import { DEEPEST, ECHOES, REACH, SIZE, STEPS, Tiles } from './radar-tiles.js';
import { Ramp, stack } from './ramp.js';
import { surface } from './surface.js';
import { wrap } from './view.js';

const SOURCE = 'https://api.rainviewer.com/public/weather-maps.json';
const CREDIT = { text: 'Weather data by RainViewer', url: 'https://www.rainviewer.com/' }; // which they ask for
const TAU = 2 * Math.PI, MINUTE = 60000;
const LAST = 90 * MINUTE;   // an older picture is not shown at all
const WORLD = { z: 2, left: 0, top: 0, columns: 4, rows: 4 };
const COARSE = 2.2;         // how many of the window's pixels one of the picture's may fill before finer tiles are fetched
const MOST = 20, ACROSS = 8; // tiles for the window, and in a row: some graphics cards take no larger picture
const REST = 250, LONG = 1500; // milliseconds that the view rests before its tiles are fetched, or that it has gone on moving
const AGAIN = 25000;        // before another try, when something did not arrive

// dBZ, in the colours that radar pictures usually have, on black.
const RAIN = new Ramp([
  [5, [16, 52, 26], 0], [12, [18, 60, 30], .75], [20, [30, 100, 46]], [30, [88, 160, 60]], [38, [214, 198, 76]], [46, [224, 130, 46]], [54, [208, 54, 46]], [62, [192, 62, 152]], [70, [240, 214, 240]],
]);
const SNOW = new Ramp([
  [5, [26, 52, 84], 0], [12, [32, 62, 100], .75], [20, [58, 104, 162]], [30, [110, 168, 226]], [42, [186, 220, 250]], [70, [238, 247, 255]],
]);

const mercator = lat => .5 - Math.asinh(Math.tan(lat)) / TAU; // 0 at the top of the map, which is 85° N, and 1 at the bottom

/** The tiles for what the window shows, or null when the picture of the whole Earth is fine enough. */
export function box(view) {
  const middle = view.lon / TAU + .5;
  let z = Math.min(DEEPEST, Math.ceil(Math.log2(TAU * view.scale * Math.cos(view.lat) / SIZE / COARSE)));
  let west = 0, east = 0, top = 1, bottom = 0;
  for (let i = 0; i < 17 * 17; i++) {
    const at = view.unproject(view.width * (i % 17) / 16, view.height * Math.floor(i / 17) / 16);
    if (!at || at.facing < .15) continue;
    const x = wrap(at.lon - view.lon) / TAU, y = Math.min(1 - 1e-9, Math.max(0, mercator(at.lat)));
    west = Math.min(west, x); east = Math.max(east, x); top = Math.min(top, y); bottom = Math.max(bottom, y);
  }
  for (; z > WORLD.z; z--) {
    const around = 2 ** z, left = Math.floor((middle + west) * around), first = Math.floor(top * around);
    const columns = Math.min(around, Math.floor((middle + east) * around) - left + 1), rows = Math.floor(bottom * around) - first + 1;
    if (columns * rows <= MOST && Math.max(columns, rows) <= ACROSS) return { z, left: (left + around) % around, top: first, columns, rows };
  }
  return null;
}

/** Whether all tiles of one box are in the other. */
function holds(big, small) {
  if (!big || !small) return big === small;
  const across = (small.left - big.left + 2 ** big.z) % 2 ** big.z;
  return big.z === small.z && across + small.columns <= big.columns && big.top <= small.top && small.top + small.rows <= big.top + big.rows;
}

/** A block of numbers for the graphics card. */
class Sheet {
  constructor(box, data, parts) {
    Object.assign(this, { box, data, parts, width: box.columns * SIZE, height: box.rows * SIZE });
    const map = this.map = new DataTexture(data, this.width, this.height, parts === 2 ? RGFormat : RedFormat, UnsignedByteType);
    map.wrapS = box === WORLD ? RepeatWrapping : ClampToEdgeWrapping;
    map.wrapT = ClampToEdgeWrapping;
    map.minFilter = LinearMipmapLinearFilter;
    map.magFilter = LinearFilter;
    map.generateMipmaps = map.needsUpdate = true;
    map.unpackAlignment = 1;
  }

  /** The numbers at a place, or null when it is not on this one. */
  at({ lon, lat }) {
    const { box: { z, left, top }, data, parts, width, height } = this, around = SIZE * 2 ** z;
    const x = ((Math.floor((lon / TAU + .5) * around) - left * SIZE) % around + around) % around, y = Math.floor(mercator(lat) * around) - top * SIZE;
    return x < width && y >= 0 && y < height ? data.subarray((y * width + x) * parts, (y * width + x + 1) * parts) : null;
  }

  dispose() { this.map.dispose(); }
}

export class Radar {
  hidden = false; // by the weather, for the menu
  latest = null;  // the newest picture there is: { time, path }
  picture = null; // the one on the globe: { time, path, world, near }, with near the finer tiles for the window, or null
  reach = null;   // where there are radars
  box = null;     // the tiles that the window needs
  tiles = new Tiles();
  mesh = surface({
    order: 1.7,
    uniforms: {
      world: { value: null }, near: { value: null }, reach: { value: null }, ramp: { value: stack([RAIN, SNOW]) },
      box: { value: new Vector4() }, range: { value: new Vector2(RAIN.low, RAIN.high) }, shown: { value: 0 }, reached: { value: 0 },
      sun: shared.sun, daylight: shared.daylight, scale: shared.scale,
    },
    paint: `
      uniform sampler2D world, near, reach, ramp;
      uniform vec4 box; // of the finer tiles: their west and top, and their width and height, as shares of the whole map
      uniform vec2 range;
      uniform vec3 sun;
      uniform float shown, reached, daylight, scale;
      ${DAYLIGHT}
      ${LOOK}
      vec4 paint(vec3 p, float h, float edge) {
        float up = clamp(p.y, -.9999, .9999), wide = spread(p);
        vec2 at = vec2(atan(p.x, p.z), -.5 * log((1. + up) / (1. - up))) / 6.283185307 + .5;
        if (at.y < 0. || at.y > 1.) return vec4(0.);
        vec2 in_box = box.z > 0. ? vec2(fract(at.x - box.x), at.y - box.y) / box.zw : vec2(-1.);
        bool close = in_box.x > 0. && in_box.x < 1. && in_box.y > 0. && in_box.y < 1.;
        vec2 echo = close ? looks(near, in_box, wide / box.z).rg : looks(world, at, wide).rg;
        float dbz = echo.r * ${(255 / STEPS).toFixed(1)}, along = clamp((dbz - range.x) / (range.y - range.x), 0., 1.);
        vec4 c = mix(texture2D(ramp, vec2(along, .25)), texture2D(ramp, vec2(along, .75)), echo.r > 0. ? min(echo.g / echo.r, 1.) : 0.);
        if (reached > 0.) c.rgb += vec3(.060, .071, .084) * looks(reach, at, wide).r * (1. - c.a);
        c.rgb *= mix(1., mix(.38, 1., day(p, sun)), daylight) * mix(1., .78, smoothstep(9., 11., log2(scale))); // darker from close by, for the lines of the map
        return c * edge * shown * mix(1., .55, exp((h - 1.) / .012));
      }`,
  });

  constructor(changed) {
    this.changed = changed;
    this.feed = new Feed(SOURCE, data => this.take(data), changed, 3, 40, data => data.radar.past.at(-1).time * 1000);
    this.mesh.visible = false;
    document.addEventListener('visibilitychange', () => this.work());
  }

  set on(on) {
    this.wanted = this.feed.on = on;
    this.tried = 0;
    this.work();
  }

  take({ host, radar }) {
    const { time, path } = radar.past.at(-1);
    this.latest = { time: time * 1000, path: host + path, reach: `${host}/v2/coverage/0` };
    this.tried = 0;
    this.work();
  }

  /** Called with every frame: when the view has moved, fetch the tiles for it as soon as it rests. */
  look(view) {
    const now = performance.now(), key = [view.lon, view.lat, view.dist, view.width, view.height].join();
    if (!this.wanted || key === this.seen) return;
    this.seen = key;
    this.aimed ??= now;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      this.aimed = performance.now();
      const next = box(view);
      if (!holds(this.box, next)) { this.box = next; this.tried = 0; this.work(); }
    }, Math.max(0, Math.min(REST, this.aimed + LONG - now)));
  }

  /** Whether anybody would see it. */
  get awake() { return this.wanted && !this.hidden && !document.hidden; }

  /** Fetch what is missing, one thing after another. */
  async work() {
    if (this.busy || !this.awake || !this.latest || Date.now() - (this.tried ?? 0) < AGAIN) return;
    this.busy = true;
    try {
      while (await this.next());
      this.tried = 0;
    } catch (error) {
      console.warn(error);
      this.tried = Date.now();
    }
    this.busy = false;
    this.changed();
  }

  /**
   * Fetch the first thing that is missing. Returns whether there may be more: also after nobody wanted it for a
   * moment, which is when a sheet is null, if somebody does again.
   */
  async next() {
    const { latest, box } = this, wanted = () => this.awake;
    const sheet = async (kind, path, box) => {
      const data = await this.tiles.block(kind, path, box, wanted);
      return data && new Sheet(box, data, kind.parts);
    };
    if (this.picture?.path !== latest.path) { // a new one takes the place of the old one when all of it is here
      const world = await sheet(ECHOES, latest.path, WORLD), near = world && box && await sheet(ECHOES, latest.path, box);
      if (!world || box && !near) { world?.dispose(); return this.awake; }
      const old = this.picture;
      this.show({ ...latest, world, near });
      old?.world.dispose();
      old?.near?.dispose();
    } else if ((this.picture.near?.box ?? null) !== box) {
      const near = box && await sheet(ECHOES, latest.path, box), old = this.picture.near;
      if (box && !near) return this.awake;
      this.show({ ...this.picture, near });
      old?.dispose();
    } else if (!this.reach) {
      this.reach = await sheet(REACH, latest.reach, WORLD);
      if (!this.reach) return this.awake;
      this.mesh.material.uniforms.reach.value = this.reach.map;
    } else return false;
    this.changed();
    return true;
  }

  show(picture) {
    const { uniforms: u } = this.mesh.material, { near } = this.picture = picture, around = 2 ** (near?.box.z ?? 0);
    u.world.value = picture.world.map;
    u.near.value = near?.map ?? null;
    if (near) u.box.value.set(near.box.left, near.box.top, near.box.columns, near.box.rows).divideScalar(around);
    else u.box.value.set(0, 0, 0, 0);
  }

  /** When it was, or now if there is nothing current: an old picture must not keep the next one from being fetched. */
  get time() { return this.current ? this.picture.time : Date.now(); }
  get current() { return !!this.picture && Date.now() - this.picture.time < LAST; }

  /** Whether it is on the globe, or about to be. */
  get visible() { return this.wanted && !this.hidden && this.current; }

  /** hidden: whether the weather of another time, or its colours, are over it. Returns true while it is fading. */
  update(dt, hidden) {
    const woken = this.hidden && !hidden, { shown, reached } = this.mesh.material.uniforms;
    this.hidden = hidden;
    if (woken) this.work();
    let fading = false;
    for (const [value, goal] of [[shown, this.visible ? 1 : 0], [reached, this.reach ? 1 : 0]]) {
      value.value = goal > value.value ? Math.min(goal, value.value + dt / .4) : Math.max(goal, value.value - dt / .4);
      fading ||= value.value !== goal;
    }
    this.mesh.visible = shown.value > 0;
    return fading;
  }

  // Words

  get note() {
    if (!this.wanted) return 'Rain and snow right now, where there are radars';
    if (this.hidden) return 'Hidden while the forecast is for another time';
    if (!this.picture) return this.feed.failed || this.tried ? 'Not available right now' : 'Loading';
    if (!this.current) return `No current picture. The last is from ${ago(this.picture.time)}`;
    return `Rain and snow ${ago(this.picture.time)}. Not every place has radars: tap one to see`;
  }

  /** What the colours mean, as weather.js describes it, or null. */
  get key() {
    if (!this.visible) return null;
    return { rows: [{ name: 'Rain', css: RAIN.css }, { name: 'Snow', css: SNOW.css }], unit: 'dBZ', marks: [10, 20, 30, 40, 50, 60].map(dbz => ({ at: RAIN.along(dbz), text: `${dbz}` })), credit: CREDIT };
  }

  /** What the radars see at a place: { dbz, kind }, with 0 for nothing, or null where there are none. unsure: whether there are is not known yet. */
  at(place) {
    const { near, world } = this.picture, echo = near?.at(place) ?? world.at(place);
    if (!echo || !echo[0] && this.reach && !(this.reach.at(place)?.[0] > 127)) return null;
    const kind = !echo[1] ? 'Rain' : echo[1] === echo[0] ? 'Snow' : 'Rain and snow';
    return { dbz: Math.round(echo[0] / STEPS), kind, unsure: !echo[0] && !this.reach };
  }

  /** For the line under the pointer. */
  read(place) {
    if (!this.visible) return '';
    const seen = this.at(place);
    if (!seen) return 'No radar here';
    return seen.dbz > RAIN.low ? `${seen.kind} ${seen.dbz} dBZ` : seen.unsure ? '' : 'No rain or snow on radar';
  }

  /** The card about a place, or null. name: how to call the place, and more: other lines to add. */
  about(place, name, more = []) {
    if (!this.visible) return null;
    const seen = this.at(place), link = CREDIT;
    const when = `Radar picture of ${clock(this.picture.time)}`;
    if (!seen) return { title: 'No radar here', lines: ['Rain or snow here would not show.', name, ...more], link };
    const { dbz, kind, unsure } = seen;
    if (unsure) return { title: 'Nothing on radar', lines: ['There may be no radar here.', name, when, ...more], link };
    if (dbz <= RAIN.low) return { title: 'No rain or snow on radar', lines: [name, when, ...more], link };
    const how = ['Very light', 'Light', 'Moderate', 'Heavy', 'Very heavy'][[20, 30, 40, 50].filter(from => dbz >= from).length];
    const rate = (10 ** (dbz / 10) / 200) ** (1 / 1.6); // mm an hour of ordinary rain: Marshall and Palmer
    const amount = kind !== 'Rain' ? '' : dbz >= 53 ? ', which may be hail' : `, about ${rate < 9.5 ? rate.toFixed(1) : Math.round(rate)} mm an hour`;
    return { title: `${how} ${kind.toLowerCase()}`, lines: [`${dbz} dBZ${amount}`, name, when, ...more], link };
  }
}
