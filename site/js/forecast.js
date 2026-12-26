// The weather forecast: which times it has, which one is showing, and the
// numbers for it. Each field is fetched when it is first needed. weather.js
// draws them, and timebar.js is the slider.

import { ClampToEdgeWrapping, DataTexture, HalfFloatType, LinearFilter, RGFormat, RedFormat, RepeatWrapping } from 'three';
import { Feed, clock } from './feed.js';

const HOUR = 3600000, AHEAD = 120 * HOUR;
const FADE = .25;  // seconds from one time to the next
const PACE = .45;  // the same while playing
const KEEP = 12;   // fields of each kind to keep ready
const SETTLE = 120; // milliseconds that the slider rests before anything is fetched
const PATIENCE = 400; // milliseconds before the page says that it is loading
const AT_ONCE = 3; // times to fetch side by side, so that the wanted one does not wait behind those the slider has left

/** Unpacks files away from the page, so that it stays smooth. */
class Unpacker {
  waiting = new Map();
  count = 0;

  constructor() {
    try {
      this.worker = new Worker(new URL('./field-worker.js', import.meta.url), { type: 'module' });
      this.worker.onmessage = ({ data }) => {
        const { resolve, reject } = this.waiting.get(data.id);
        this.waiting.delete(data.id);
        data.error ? reject(new Error(data.error)) : resolve(data);
      };
      this.worker.onerror = () => { // it never started: do the work here instead
        this.worker = null;
        for (const { url, shape, resolve, reject } of this.waiting.values()) this.here(url, shape).then(resolve, reject);
        this.waiting.clear();
      };
    } catch { this.worker = null; }
  }

  here(url, shape) { return import('./field-build.js').then(m => m.build(url, shape)); }

  unpack(url, shape) {
    if (!this.worker) return this.here(url, shape);
    return new Promise((resolve, reject) => {
      const id = ++this.count;
      this.waiting.set(id, { url, shape, resolve, reject });
      this.worker.postMessage({ id, url, shape });
    });
  }
}

/** One kind of weather at one time. */
class Field {
  constructor(kind, shape, { whole, texels }) {
    Object.assign(this, { ...shape, kind, whole });
    const map = this.map = new DataTexture(texels, shape.width, shape.height, shape.parts === 2 ? RGFormat : RedFormat, HalfFloatType);
    map.wrapS = RepeatWrapping;
    map.wrapT = ClampToEdgeWrapping;
    map.minFilter = map.magFilter = LinearFilter;
    map.unpackAlignment = 2;
    map.needsUpdate = true;
  }

  /** The value at a place, in radians, from the four points around it. */
  at(lon, lat, part = 0) {
    const { width, height, whole } = this;
    const x = (lon / (2 * Math.PI) + 1) * width, y = Math.min(height - 1.001, Math.max(0, (.5 - lat / Math.PI) * (height - 1)));
    const left = Math.floor(x), top = Math.floor(y), fx = x - left, fy = y - top;
    const a = left % width, b = (left + 1) % width, row = part * width * height + top * width;
    const upper = whole[row + a] * (1 - fx) + whole[row + b] * fx, lower = whole[row + width + a] * (1 - fx) + whole[row + width + b] * fx;
    return this.zero + this.step * (upper * (1 - fy) + lower * fy);
  }
}

export class Forecast {
  index = null;
  kinds = new Set();   // the kinds of field now wanted
  cache = new Map();   // by file name: a Field, or its state while there is none
  times = [];          // of the forecast, in milliseconds
  first = 0;           // the time nearest now, and the last to offer
  last = 0;
  wanted = 0;          // the time that was asked for
  shown = null;        // { name, time, fields } of the time that is showing
  before = null;       // the same of the one it is fading in over,
  mixed = 1;           // and how far that is
  playing = false;

  /** changed() asks for a new frame; turned() says that another time is showing. */
  constructor(changed, turned) {
    Object.assign(this, { changed, turned });
    this.feed = new Feed('../data/gfs/index.json', data => this.take(data), changed, 10, 14 * 60);
  }

  /** The file is described in tools/update_weather.py. What is showing stays until the new forecast can take over. */
  take(index) {
    const time = this.times[this.wanted], now = this.wanted === this.first, start = Date.parse(index.updated);
    this.index = index;
    this.times = index.hours.map(hour => start + hour * HOUR);
    this.forget(() => true);
    this.first = this.wanted = 0;
    this.clock();
    if (!now) this.wanted = this.nearest(time);
  }

  /** Of the times on offer. */
  nearest(time) {
    let best = this.first;
    for (let i = this.first; i <= this.last; i++) if (Math.abs(this.times[i] - time) < Math.abs(this.times[best] - time)) best = i;
    return best;
  }

  /** Keep up with the time of day: what is on offer starts now, and goes five days ahead. */
  clock() {
    const { times, first } = this, now = Date.now();
    if (!times.length) return;
    this.first = Math.max(0, times.findLastIndex(t => t - now <= 1.5 * HOUR));
    this.last = times.findLastIndex(t => t - times[this.first] <= AHEAD);
    if (this.wanted === first || this.wanted < this.first) this.wanted = this.first; // whoever looks at now keeps looking at now
    if (this.first !== first) this.changed();
  }

  /** Whether there is anything left to show. */
  get usable() { return this.index !== null && this.times.at(-1) > Date.now() - 1.5 * HOUR; }

  /** Switch a kind of field on or off. Nothing is fetched while there are none. */
  want(kind, on) {
    this.kinds[on ? 'add' : 'delete'](kind);
    if (!on) {
      for (const at of [this.shown, this.before]) delete at?.fields[kind];
      this.forget(name => name.includes(`/${kind}-`));
    }
    const any = this.kinds.size > 0;
    if (!any) { this.playing = false; this.shown = this.before = null; }
    if (!!this.feed.wanted !== any) this.feed.on = any;
    if (on) this.expect();
  }

  go(i) {
    this.playing = false;
    this.wanted = Math.min(this.last, Math.max(this.first, i));
    this.moved = performance.now();
    this.expect();
    this.changed();
  }

  /** From now on, wait for something. */
  expect() {
    this.since = performance.now();
    setTimeout(this.changed, PATIENCE + 10);
  }

  play(on) {
    this.playing = on;
    if (on && this.wanted === this.last) this.wanted = this.first;
    this.changed();
  }

  name(kind, i) { return `${this.index.folder}/${kind}-${this.index.hours[i]}`; }

  /** The Field of a kind at a time, or undefined while it is not here. */
  field(kind, i) {
    const field = this.cache.get(this.name(kind, i));
    return field instanceof Field ? field : undefined;
  }

  /** Whether the last try to fetch the wanted time failed. */
  get failed() { return this.usable && [...this.kinds].some(kind => this.cache.get(this.name(kind, this.wanted))?.failed); }

  /** Whether what is showing is not yet what was asked for, and has not been for a moment. */
  get loading() {
    return this.usable && performance.now() - this.since > PATIENCE
      && (this.shown?.time !== this.times[this.wanted] || [...this.kinds].some(kind => !this.shown.fields[kind]));
  }

  load(i) {
    const others = new Set([...this.cache.values()].filter(field => field.busy !== undefined && field.busy !== i).map(field => field.busy));
    if (!this.playing && others.size >= AT_ONCE) return; // the next one to arrive brings us back here
    for (const kind of this.kinds) {
      const name = this.name(kind, i), had = this.cache.get(name), now = performance.now();
      if (had instanceof Field) had.used = now;
      if (had && !(now > had.retry)) continue;
      const shape = { ...this.index.fields[kind], sharp: kind !== 'pressure' }; // its lines are calmer without
      const loading = { failed: had?.failed, busy: i };
      const here = () => this.cache.get(name) === loading; // still wanted
      this.cache.set(name, loading);
      this.unpacker ??= new Unpacker();
      this.unpacker.unpack(new URL(`../data/gfs/${name}.bin`, import.meta.url).href, shape).then(data => {
        if (here()) this.cache.set(name, Object.assign(new Field(kind, shape, data), { used: performance.now() }));
      }).catch(error => {
        console.warn(error);
        if (!here()) return;
        this.cache.set(name, { failed: true, retry: performance.now() + 15000 });
        setTimeout(this.changed, 15100);
        this.feed.last = 0; // perhaps there is a newer forecast, and this one is gone
        this.feed.check();
      }).finally(this.changed);
    }
  }

  /** Let go of some files. Whatever is on the globe stays. */
  forget(which) {
    const inUse = field => [this.shown, this.before].some(at => at?.fields[field.kind] === field);
    for (const [name, field] of this.cache) {
      if (!which(name)) continue;
      if (field.map && !inUse(field)) field.map.dispose();
      this.cache.delete(name);
    }
  }

  /** Called before each frame. Returns true while one time is turning into another. */
  update(dt) {
    if (!this.usable) { this.shown = this.before = null; return false; }
    if (!this.kinds.size) return false;
    const settled = performance.now() - (this.moved ?? -1e9);
    if (settled >= SETTLE || this.playing) this.load(this.wanted);
    else setTimeout(this.changed, SETTLE - settled + 1); // do not fetch every time the slider passes
    if (this.playing) for (let i = this.wanted + 1; i <= Math.min(this.last, this.wanted + 3); i++) this.load(i);
    if (this.mixed < 1) this.mixed = Math.min(1, this.mixed + dt / (this.playing ? PACE : FADE));
    if (this.mixed === 1 || !this.playing) this.turn();
    this.tidy();
    return this.mixed < 1;
  }

  /** Move on to the wanted time once it is here, and while playing, to the next. Whatever failed to load is left out for now. */
  turn() {
    const name = i => `${this.index.folder} ${i}`, { shown } = this;
    if (this.playing && shown?.name === name(this.wanted)) {
      if (this.wanted === this.last) { this.playing = false; return; }
      this.wanted++;
      this.expect();
    }
    const kinds = [...this.kinds], fields = Object.fromEntries(kinds.map(kind => [kind, this.field(kind, this.wanted)]));
    if (shown?.name === name(this.wanted)) { // a layer that was just switched on joins in
      const more = kinds.filter(kind => !shown.fields[kind] && fields[kind]);
      for (const kind of more) shown.fields[kind] = fields[kind];
      if (more.length) this.turned();
      return;
    }
    if (!kinds.some(kind => fields[kind]) || !kinds.every(kind => fields[kind] || this.cache.get(this.name(kind, this.wanted))?.failed)) return;
    const from = this.mixed < .5 ? this.before : shown;
    this.before = from;
    this.shown = { name: name(this.wanted), time: this.times[this.wanted], centres: this.index.centres[this.wanted], fields };
    this.mixed = from ? 0 : 1;
    this.turned();
  }

  /** Keep only the files that were used last. */
  tidy() {
    const here = [...this.cache].filter(([, field]) => field instanceof Field), over = here.length - KEEP * this.kinds.size;
    if (over <= 0) return;
    const old = here.sort((a, b) => a[1].used - b[1].used).slice(0, over);
    const names = new Set(old.map(([name]) => name));
    this.forget(name => names.has(name));
  }

  /** The two fields to draw for a kind, and how far the first has turned into the second. Or null. */
  pair(kind) {
    const after = this.shown?.fields[kind], before = this.before?.fields[kind];
    return after ? { before: before ?? after, after, mixed: before ? this.mixed : 1 } : null;
  }

  /** The values of a kind at a place, at the time showing. Or null. */
  at(kind, { lon, lat }) {
    const field = this.shown?.fields[kind];
    return field ? Array.from({ length: field.parts }, (_, part) => field.at(lon, lat, part)) : null;
  }

  /** For the menu. */
  get note() {
    if (!this.kinds.size) return '';
    if (!this.index) return this.feed.failed ? 'Not available right now' : 'Loading';
    const made = clock(this.feed.updated);
    return this.usable ? `${this.feed.fresh ? 'GFS forecast' : 'Older GFS forecast'} from ${made}` : `No current forecast. The last is from ${made}`;
  }
}
