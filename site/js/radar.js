// Rain and snow as weather radars see them: now, or the past two hours as a film that goes
// round. RainViewer joins the public radars of the world into one picture every ten minutes.
// It comes in tiles: the whole Earth in a few, and from close by finer ones for what the
// window shows. radar-tiles.js fetches them.

import { ClampToEdgeWrapping, DataTexture, LinearFilter, LinearMipmapLinearFilter, RGFormat, RedFormat, RepeatWrapping, UnsignedByteType, Vector2, Vector4 } from 'three';
import { Feed, ago, clock } from './feed.js';
import { Film } from './film.js';
import { DAYLIGHT, shared } from './lines.js';
import { LOOK } from './picture.js';
import { BEFORE, DEEPEST, ECHOES, LATER, NEWEST, REACH, SIZE, STEPS, Tiles } from './radar-tiles.js';
import { Ramp, stack } from './ramp.js';
import { surface } from './surface.js';
import { wrap } from './view.js';

const SOURCE = 'https://api.rainviewer.com/public/weather-maps.json';
const CREDIT = { text: 'Weather data by RainViewer', url: 'https://www.rainviewer.com/' }; // which they ask for
const TAU = 2 * Math.PI, MINUTE = 60000;
const LAST = 90 * MINUTE;   // an older picture is not shown at all
const WORLD = { z: 2, left: 0, top: 0, columns: 4, rows: 4 }; // for the newest picture
const WIDE = { z: 0, left: 0, top: 0, columns: 1, rows: 1 };  // for the ones before it, while the window goes somewhere else
const ROUND = { z: 2, left: 0, top: 0, columns: 4, rows: 3 }; // for them while the whole globe is in the window: all the way round, since it may be turning
const COARSE = 2.2;         // how many of the window's pixels one of the picture's may fill before finer tiles are fetched
const MOST = 20, ACROSS = 8; // tiles for the window, and in a row: some graphics cards take no larger picture
const FEW = 12;             // the same for each picture of the film at first. On a large screen, finer ones follow
const EVERY = 3;            // the film starts when every third picture is here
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

const SOUTH = .75 - 1e-9; // there are no radars beyond, from 66.5° S on

/** The tiles for what the window shows, as fine as it needs them, but no more than `most`, which is at least 12. */
export function box(view, most) {
  const middle = view.lon / TAU + .5;
  let z = Math.min(DEEPEST, Math.max(WORLD.z, Math.ceil(Math.log2(TAU * view.scale * Math.cos(view.lat) / SIZE / COARSE))));
  let west = 0, east = 0, top = 1, bottom = 0;
  for (let i = 0; i < 17 * 17; i++) {
    const at = view.unproject(view.width * (i % 17) / 16, view.height * Math.floor(i / 17) / 16);
    if (!at || at.facing < .15) continue;
    const x = wrap(at.lon - view.lon) / TAU, y = Math.min(SOUTH, Math.max(0, mercator(at.lat)));
    west = Math.min(west, x); east = Math.max(east, x); top = Math.min(top, y); bottom = Math.max(bottom, y);
  }
  for (;; z--) {
    const around = 2 ** z, left = Math.floor((middle + west) * around), first = Math.floor(top * around);
    const columns = Math.min(around, Math.floor((middle + east) * around) - left + 1), rows = Math.floor(bottom * around) - first + 1;
    if (columns * rows <= most && Math.max(columns, rows) <= ACROSS) return z === ROUND.z && view.zoom < 1.1 ? ROUND : { z, left: (left + around) % around, top: first, columns, rows };
  }
}

/** Whether one box covers all of another one, which may be of another zoom level. */
function covers(big, small) {
  const a = 2 ** big.z, b = 2 ** small.z, across = (small.left / b - big.left / a + 1) % 1;
  return (big.columns === a || across + small.columns / b <= big.columns / a) && big.top / a <= small.top / b && (small.top + small.rows) / b <= (big.top + big.rows) / a;
}

/** Whether all tiles of one box are in the other. */
const holds = (big, small) => !big || !small ? !big && !small : big.z === small.z && covers(big, small);

/** A block of numbers for the graphics card. */
class Sheet {
  constructor(box, data, parts) {
    Object.assign(this, { box, data, parts, width: box.columns * SIZE, height: box.rows * SIZE });
    const map = this.map = new DataTexture(data, this.width, this.height, parts === 2 ? RGFormat : RedFormat, UnsignedByteType);
    map.wrapS = box.columns === 2 ** box.z ? RepeatWrapping : ClampToEdgeWrapping;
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

/** The pictures before the newest one, all in the same tiles. */
class Reel {
  sheets = new Map(); // by path: a Sheet, or null if RainViewer does not have it
  constructor(box) { this.box = box; }

  /** What to fetch next of the pictures in a list, which are from the oldest to the newest. First the one at which the film is stopped, and then every third one. */
  missing(past, held) {
    const not = ({ path }) => !this.sheets.has(path);
    return past.find(picture => picture.time === held && not(picture)) ?? past.find((picture, i) => i % EVERY === 0 && not(picture)) ?? past.find(not);
  }

  /** Whether there is enough to play. */
  enough(past, held) {
    const here = past.filter(({ path }) => this.sheets.has(path));
    return here.length >= past.length / EVERY && this.some(past) && !past.some(picture => picture.time === held && !here.includes(picture));
  }

  some(past) { return past.some(({ path }) => this.sheets.get(path)); }

  /** Let go of all but the ones in a list. */
  keep(past) {
    for (const [path, sheet] of this.sheets) {
      if (past.some(picture => picture.path === path)) continue;
      sheet?.dispose();
      this.sheets.delete(path);
    }
  }
}

export class Radar extends Film {
  pace = 2.4;
  hidden = false; // by the weather, for the menu
  latest = null;  // the newest picture there is: { time, path, reach, past }, with those before it in past, from the oldest on
  fresh = true;   // whether the film has just been switched on, and has not begun
  picture = null; // the one on the globe: { time, path, world, near }, with near the finer tiles for the window, or null
  reach = null;   // where there are radars,
  lost = null;    // and the picture with which RainViewer did not have it
  box = null;     // the tiles that the window needs of the newest picture,
  strips = [];    // and of the ones before it: first a few, and then finer ones if the window could show those
  wide = new Reel(WIDE);
  close = null;   // the finer reel for the window
  coming = null;  // the one that will take its place
  frames = [];    // of the film, but for the newest: like picture, but world or near may be missing
  shown = null;   // the picture that is on the globe, or the clearer one of two
  tiles = new Tiles();
  mesh = surface({
    order: 1.7,
    uniforms: {
      world: { value: null }, near: { value: null }, box: { value: new Vector4() }, reach: { value: null }, ramp: { value: stack([RAIN, SNOW]) },
      world2: { value: null }, near2: { value: null }, box2: { value: new Vector4() }, part: { value: 0 }, range: { value: new Vector2(RAIN.low, RAIN.high) }, shown: { value: 0 }, reached: { value: 0 },
      sun: shared.sun, daylight: shared.daylight, scale: shared.scale,
    },
    paint: `
      uniform sampler2D world, near, world2, near2, reach, ramp; // part of the way from one picture to the next
      uniform vec4 box, box2; // of the finer tiles: their west and top, and their width and height, as shares of the whole map
      uniform vec2 range;
      uniform vec3 sun;
      uniform float part, shown, reached, daylight, scale;
      ${DAYLIGHT}
      ${LOOK}
      vec4 colour(sampler2D world, sampler2D near, vec4 box, vec2 at, float wide) {
        vec2 in_box = box.z > 0. ? vec2(fract(at.x - box.x), at.y - box.y) / box.zw : vec2(-1.);
        bool close = in_box.x > 0. && in_box.x < 1. && in_box.y > 0. && in_box.y < 1.;
        vec2 echo = close ? looks(near, in_box, wide / box.z).rg : looks(world, at, wide).rg;
        float dbz = echo.r * ${(255 / STEPS).toFixed(1)}, along = clamp((dbz - range.x) / (range.y - range.x), 0., 1.);
        return mix(textureLod(ramp, vec2(along, .25), 0.), textureLod(ramp, vec2(along, .75), 0.), echo.r > 0. ? min(echo.g / echo.r, 1.) : 0.);
      }
      vec4 paint(vec3 p, float h, float edge) {
        float up = clamp(p.y, -.9999, .9999), wide = spread(p);
        vec2 at = vec2(atan(p.x, p.z), -.5 * log((1. + up) / (1. - up))) / 6.283185307 + .5;
        if (at.y < 0. || at.y > 1.) return vec4(0.);
        vec4 c = colour(world, near, box, at, wide);
        if (part > 0.) c = mix(c, colour(world2, near2, box2, at, wide), part);
        if (reached > 0.) c.rgb += vec3(.060, .071, .084) * looks(reach, at, wide).r * (1. - c.a);
        c.rgb *= mix(1., mix(.38, 1., day(p, sun)), daylight) * mix(1., .78, smoothstep(9., 11., log2(scale))); // darker from close by, for the lines of the map
        return c * edge * shown * mix(1., .55, exp((h - 1.) / .012));
      }`,
  });

  constructor(changed) {
    super();
    this.changed = changed;
    this.feed = new Feed(SOURCE, data => this.take(data), changed, 3, 40, data => data.radar.past.at(-1).time * 1000);
    this.mesh.visible = false;
    document.addEventListener('visibilitychange', () => this.work());
  }

  set on(on) {
    this.wanted = this.feed.on = on;
    this.fresh = true;
    this.held = null;
    this.tried = 0;
    if (on) this.cut(); // it may still be fading out
    this.work();
  }

  /** Whether to play the hours before. */
  set moving(moving) {
    this.filming = moving;
    this.fresh = true;
    this.held = null;
    this.tried = 0;
    this.cut();
    this.work();
  }

  take({ host, radar }) {
    const all = radar.past.map(({ time, path }) => ({ time: time * 1000, path: host + path })), latest = all.at(-1);
    this.latest = { ...latest, past: all.filter(({ time }) => time < latest.time), reach: `${host}/v2/coverage/0` };
    for (const reel of [this.wide, this.close, this.coming]) for (const [path, sheet] of reel?.sheets ?? []) if (!sheet) reel.sheets.delete(path); // to ask again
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
      const fine = box(view, MOST), next = fine.z > WORLD.z ? fine : null, few = box(view, FEW), strips = few.z < fine.z ? [few, fine] : [few];
      const film = !strips.every((strip, i) => holds(this.strips[i], strip)), still = !holds(this.box, next);
      if (film) this.strips = strips;
      if (still) this.box = next;
      if (film || still) { this.tried = 0; this.cut(); this.work(); }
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
      const data = await this.tiles.block(kind, path, box, wanted, NEWEST, (z, x, y) => y > SOUTH * 2 ** z);
      return data && new Sheet(box, data, kind.parts);
    };
    if (this.picture?.path !== latest.path) { // a new one takes the place of the old one when all of it is here
      const world = await sheet(ECHOES, latest.path, WORLD), near = world && box && await sheet(ECHOES, latest.path, box);
      if (!world || box && !near) { world?.dispose(); return this.awake; }
      const old = this.picture;
      this.cut({ time: latest.time, path: latest.path, world, near });
      old?.world.dispose();
      old?.near?.dispose();
    } else if ((this.picture.near?.box ?? null) !== box) {
      const near = box && await sheet(ECHOES, latest.path, box), old = this.picture.near;
      if (box && !near) return this.awake;
      this.cut({ ...this.picture, near });
      old?.dispose();
    } else if (!this.reach && this.lost !== latest) {
      this.reach = await sheet(REACH, latest.reach, WORLD).catch(error => {
        if (!error.status || error.status === 429) throw error;
        this.lost = latest; // the film can do without, until there is a newer picture
      });
      if (!this.reach) return this.awake;
      this.mesh.material.uniforms.reach.value = this.reach.map;
    } else return this.further();
    this.changed();
    return true;
  }

  // The film

  /** Fetch one more picture of the film. Returns whether there may be more, like next(), which comes first whenever there is something newer. */
  async further() {
    const { latest, box, strips } = this, { past } = latest;
    if (!this.filming || !strips.length) return false;
    const at = strips.indexOf(this.close?.box), next = strips[at + 1], due = at >= 0 && this.close.missing(past);
    if (!due && this.coming?.box !== next) {
      this.coming?.keep([]);
      this.coming = next ? new Reel(next) : null;
    }
    const { wide, held } = this, near = due ? this.close : this.coming, start = near && !near.enough(past, held) && near.box !== strips[1];
    const reel = (start ? [near] : [wide, near]).find(reel => reel?.missing(past)); // first what makes the film start
    if (!reel) return false;
    const later = reel.box === strips[1] && !due || strips[0] === ROUND && !start; // on the whole globe, leave some for whoever zooms in next
    const { path } = reel.missing(past, held), wanted = () => this.awake && this.filming && latest === this.latest && box === this.box && strips === this.strips;
    try {
      const data = await this.tiles.block(ECHOES, path, reel.box, wanted, later ? LATER : BEFORE, this.bare);
      if (!data) return this.awake;
      reel.sheets.set(path, new Sheet(reel.box, data, ECHOES.parts));
    } catch (error) {
      if (error.status && error.status !== 429) reel.sheets.set(path, null); // the film goes on without it
      if (error.status !== 404 && error.status !== 410) throw error; // which is not only about this one
    } finally { this.cut(); }
    this.changed();
    return this.awake; // or it would fetch and drop the same one for ever
  }

  /** Whether a tile has nothing to show: there are no radars in it, and the newest picture is empty there too, because the map of the radars may be old. */
  bare = (z, x, y) => {
    if (z < WORLD.z || !this.reach) return false;
    const { world } = this.picture, size = SIZE / 2 ** (z - WORLD.z), line = WORLD.columns * SIZE;
    for (let row = y * size; row < (y + 1) * size; row++) {
      for (let i = row * line + x * size; i < row * line + (x + 1) * size; i++) if (this.reach.data[i] || world.data[2 * i]) return false;
    }
    return true;
  };

  /** Make the film of what is here now, with another newest picture or the same. Or let go of it, when nobody wants it. */
  cut(picture = this.picture) {
    if (!picture) return;
    const past = this.filming && (this.wanted || this.mesh.visible) ? this.latest.past.filter(({ time }) => time < picture.time) : [];
    this.recut(() => {
      this.picture = picture;
      const { wide, close, coming, held, strips } = this;
      for (const reel of [wide, close, coming]) reel?.keep(past);
      const covered = close && covers(close.box, strips[0]);
      if (coming && strips.includes(coming.box) && (!coming.missing(past) || coming.enough(past, held) && (!covered || coming.sheets.size >= this.frames.length))) { // when the film loses nothing by it
        close?.keep([]);
        this.close = coming;
        this.coming = null;
      }
      const reels = [this.close && covers(this.close.box, strips[0]) && this.close, wide].filter(Boolean); // one that leaves nothing out
      const reel = reels.find(reel => reel.enough(past, this.held)) ?? (this.frames.length ? reels.find(reel => reel.some(past)) : null);
      this.frames = !reel ? [] : past.filter(({ path }) => reel.sheets.get(path)).map(({ time, path }) => ({ time, path, world: wide.sheets.get(path), near: this.close?.sheets.get(path) }));
    });
    if (!this.frames.length) return;
    if (this.fresh && this.still.matches) this.held = picture.time; // for whom nothing should move by itself
    this.fresh = false;
    if (this.held !== null) this.held = this.nearest(this.held); // that picture may be missing now
  }

  get there() { return this.mesh.visible && this.filming && this.frames.length > 0; }
  get times() { return [...this.frames.map(({ time }) => time), this.picture?.time]; }

  get here() { return this.there ? this.shown.time : this.picture?.time; } // one of the pictures, and not half of two

  /** The time it shows. While the newest picture fades into the oldest, that runs back, for the clouds. */
  get moment() {
    const { moment, back } = this.now;
    return back ? moment - back * (moment - this.times[0]) : moment;
  }

  /** Set the pictures for a moment of the film: each one for a while, and then the next one fades in. */
  show() {
    const { uniforms: u } = this.mesh.material, { moment, back } = this.now, pictures = [...this.there ? this.frames : [], this.picture];
    const i = back ? pictures.length - 1 : pictures.findLastIndex(({ time }) => time <= moment), one = pictures[i], other = pictures[back ? 0 : i + 1];
    const along = back || (other ? (moment - one.time) / (other.time - one.time) : 0), part = Math.max(0, 2 * along - 1);
    for (const [end, picture] of [['', one], ['2', part && other]]) {
      const near = picture?.near;
      u[`world${end}`].value = picture?.world?.map ?? null;
      u[`near${end}`].value = near?.map ?? null;
      if (near) u[`box${end}`].value.set(near.box.left, near.box.top, near.box.columns, near.box.rows).divideScalar(2 ** near.box.z);
      else u[`box${end}`].value.set(0, 0, 0, 0);
    }
    u.part.value = part * part * (3 - 2 * part);
    this.shown = part > .5 ? other : one;
  }

  // What is on the globe

  /** When it was, or now if there is nothing current: an old picture must not keep the next one from being fetched. */
  get time() { return this.current ? this.picture.time : Date.now(); }
  get current() { return !!this.picture && Date.now() - this.picture.time < LAST; }

  /** Whether the first picture is on its way. */
  get awaited() { return this.wanted && !this.picture && !this.feed.failed && !this.tried; }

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
    if (!this.mesh.visible && !this.wanted && [this.wide, this.close, this.coming].some(reel => reel?.sheets.size)) this.cut();
    this.pass(dt);
    if (this.picture) this.show();
    return fading;
  }

  // Words

  get note() {
    if (!this.wanted) return 'Rain and snow right now, where there are radars';
    if (this.hidden) return 'Hidden while the forecast is for another time';
    if (!this.picture) return this.awaited ? 'Loading' : 'Not available right now';
    if (!this.current) return `No current picture. The last is from ${ago(this.picture.time)}`;
    return `Rain and snow ${ago(this.picture.time)}. Not every place has radars: tap one to see`;
  }

  /** What the colours mean, as weather.js describes it, or null. */
  get key() {
    if (!this.visible) return null;
    return { rows: [{ name: 'Rain', css: RAIN.css }, { name: 'Snow', css: SNOW.css }], unit: 'dBZ', marks: [10, 20, 30, 40, 50, 60].map(dbz => ({ at: RAIN.along(dbz), text: `${dbz}` })), credit: CREDIT };
  }

  /** For the menu, about the film. */
  get filmNote() {
    if (!this.filming) return 'The past 2 hours';
    if (!this.wanted) return 'Switch on Radar to see it';
    if (!this.current || this.hidden) return ''; // the note of the radar says why
    const { frames, latest: { past } } = this;
    if (!frames.length) return this.starting ? 'Loading' : 'Not available right now';
    if (frames.length < past.length && (this.coming ?? this.close)?.missing(past)) return 'Loading the pictures in between';
    if (this.coming) return 'Loading finer pictures';
    const hours = Math.round((this.picture.time - frames[0].time) / (60 * MINUTE));
    return hours > 1 ? `The past ${hours} hours` : 'The past hour';
  }

  /** Whether there is a film for the player, or there will be soon. */
  get playable() { return this.visible && this.filming && !!this.shown && (this.there || this.starting); }

  /** Whether the first pictures of the film are on their way. */
  get starting() { return !this.tried && this.latest.past.length > 1 && !!this.wide.missing(this.latest.past); }

  /** The times on the bar of the player: also of the pictures that are not here yet. */
  get listed() {
    const { time } = this.picture, times = [...this.latest.past.map(picture => picture.time).filter(one => one < time), ...this.times];
    return [...new Set(times)].sort((a, b) => a - b);
  }

  /** The picture that the card is about: the newest one while the film runs, or the one at which it is stopped. */
  get stopped() { return this.held !== null && this.there && this.frames.find(({ time }) => time === this.held) || this.picture; }

  /**
   * What the radars saw at a place in a picture: { dbz, kind }, with 0 for nothing, or null where there are none. unsure:
   * whether there are is not known. absent: that part of the picture is not here yet.
   */
  at(place, { near, world }) {
    const echo = near?.at(place) ?? world?.at(place);
    if (!echo && !world) return { dbz: 0, unsure: true, absent: true };
    if (!echo || !echo[0] && this.reach && !(this.reach.at(place)?.[0] > 127)) return null;
    const kind = !echo[1] ? 'Rain' : echo[1] === echo[0] ? 'Snow' : 'Rain and snow';
    return { dbz: Math.round(echo[0] / STEPS), kind, unsure: !echo[0] && !this.reach };
  }

  /** For the line under the pointer. */
  read(place) {
    if (!this.visible) return '';
    const seen = this.at(place, this.shown);
    if (!seen) return 'No radar here';
    return seen.dbz > RAIN.low ? `${seen.kind} ${seen.dbz} dBZ` : seen.unsure ? '' : 'No rain or snow on radar';
  }

  /** The card about a place, or null. name: how to call the place, and more: other lines to add. */
  about(place, name, more = []) {
    if (!this.visible) return null;
    const picture = this.stopped, seen = this.at(place, picture), link = CREDIT;
    const when = `Radar picture of ${clock(picture.time)}`;
    if (!seen) return { title: 'No radar here', lines: ['Rain or snow here would not show.', name, ...more], link };
    const { dbz, kind, unsure, absent } = seen;
    if (absent) return { title: 'The radar picture is loading', lines: [name, when, ...more], link };
    if (unsure) return { title: 'Nothing on radar', lines: ['There may be no radar here.', name, when, ...more], link };
    if (dbz <= RAIN.low) return { title: 'No rain or snow on radar', lines: [name, when, ...more], link };
    const how = ['Very light', 'Light', 'Moderate', 'Heavy', 'Very heavy'][[20, 30, 40, 50].filter(from => dbz >= from).length];
    const rate = (10 ** (dbz / 10) / 200) ** (1 / 1.6); // mm an hour of ordinary rain: Marshall and Palmer
    const amount = kind !== 'Rain' ? '' : dbz >= 53 ? ', which may be hail' : `, about ${rate < 9.5 ? rate.toFixed(1) : Math.round(rate)} mm an hour`;
    return { title: `${how} ${kind.toLowerCase()}`, lines: [`${dbz} dBZ${amount}`, name, when, ...more], link };
  }
}
