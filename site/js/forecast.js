// The forecast: which times it has, which one is showing, and the numbers for
// it, from one weather model or from several at once. Each field is fetched when
// it is first needed. weather.js draws them, and timebar.js is the slider.

import { ClampToEdgeWrapping, DataTexture, HalfFloatType, LinearFilter, RGBAFormat, RGFormat, RedFormat, RepeatWrapping, UnsignedByteType } from 'three';
import { Feed, clock } from './feed.js';
import { memory } from './memory.js';

const HOUR = 3600000, AHEAD = 120 * HOUR;
const FADE = .25;  // seconds from one time to the next
const PACE = .45;  // the same while playing
const KEEP = 120;  // megabytes of fields to keep ready, more than one moment of anything needs while playing
const SETTLE = 120; // milliseconds that the slider rests before anything is fetched
const PATIENCE = 400; // milliseconds before the page says that it is loading
const AT_ONCE = 3; // times to fetch side by side, so that the wanted one does not wait behind those the slider has left
const LINES = /^(pressure|height|thickness)/; // calmer without raising their peaks

// The models. id: the folder of their files, which tools/update_weather.py, update_aigfs.py and update_geos.py make and describe. kinds: the
// fields that only they have. weather: whether they have all the others too, so that the reader can pick one of these models.
// good: the hours after their start until a newer one is due.
const MODELS = [
  { id: 'gfs', name: 'GFS', kinds: [], weather: true, good: 14 },
  { id: 'aigfs', name: 'AIGFS', kinds: [], weather: true, good: 14 },
  { id: 'geos-fp', name: 'GEOS-FP', kinds: ['haze'], weather: true, good: 30 },
  { id: 'geos-cf', name: 'GEOS-CF', kinds: ['pm25', 'ozone', 'no2', 'so2', 'co'], good: 38 },
];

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
    Object.assign(this, { ...shape, kind, whole, size: (whole.byteLength + 2 * texels.byteLength) / 1e6 }); // three.js keeps one copy, and the graphics card another
    const map = this.map = new DataTexture(texels, shape.width, shape.height, ...shape.kinds ? [RGBAFormat, UnsignedByteType] : [shape.parts === 2 ? RGFormat : RedFormat, HalfFloatType]);
    map.wrapS = RepeatWrapping;
    map.wrapT = ClampToEdgeWrapping;
    map.minFilter = map.magFilter = LinearFilter;
    map.unpackAlignment = 2;
    map.needsUpdate = true;
  }

  /** The value at a place, in radians, from the four points around it. A field with `log` is on the scale of amount() in tools/update_weather.py. */
  at(lon, lat, part = 0) {
    const { width, height, whole } = this;
    const x = (lon / (2 * Math.PI) + 1) * width, y = Math.min(height - 1.001, Math.max(0, (.5 - lat / Math.PI) * (height - 1)));
    const left = Math.floor(x), top = Math.floor(y), fx = x - left, fy = y - top;
    const a = left % width, b = (left + 1) % width, row = part * width * height + top * width;
    const upper = whole[row + a] * (1 - fx) + whole[row + b] * fx, lower = whole[row + width + a] * (1 - fx) + whole[row + width + b] * fx;
    const value = this.zero + this.step * (upper * (1 - fy) + lower * fy);
    return this.log ? this.log * (2 ** (value / 10) - 1) : value;
  }

  /** What most of the amount at a place is, 1 to 4, or 0 when there is none. For a field with kinds. */
  mostly(lon, lat) {
    const { width, height, whole } = this, sums = [0, 0, 0, 0, 0];
    const x = (lon / (2 * Math.PI) + 1) * width, y = Math.min(height - 1.001, Math.max(0, (.5 - lat / Math.PI) * (height - 1)));
    for (const [column, row] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
      const left = Math.floor(x) + column, top = Math.floor(y) + row, i = top * width + left % width;
      sums[whole[width * height + i]] += whole[i] * (1 - Math.abs(x - left)) * (1 - Math.abs(y - top));
    }
    sums[0] = 0;
    return sums.indexOf(Math.max(...sums));
  }
}

/** The newest forecast of one model. */
class Model {
  index = null;
  hours = new Map(); // by time, in milliseconds: the hour of the forecast, which is in the names of its files

  constructor(about, taken, changed) {
    Object.assign(this, about);
    this.feed = new Feed(`../data/${this.id}/index.json`, index => {
      const start = Date.parse(index.updated), again = this.index !== null;
      this.index = index;
      this.hours = new Map(index.hours.map(hour => [start + hour * HOUR, hour]));
      taken(this, again);
    }, changed, 10, this.good * 60);
  }

  /** Whether some of it is still to come. */
  get usable() { return this.index !== null && [...this.hours.keys()].at(-1) > Date.now() - 1.5 * HOUR; }

  /** Whether it has weather to show. Its index may be from before it had any. */
  get able() { return this.usable && !!this.index.centres; }
}

export class Forecast {
  kinds = new Set();   // the kinds of field now wanted
  cache = new Map();   // by file name: a Field, or its state while there is none
  times = [];          // that all the models in use have, in milliseconds
  first = 0;           // the time nearest now, and the last to offer
  last = 0;
  wanted = 0;          // the one to show
  asked = null;        // the time that the reader went to, in milliseconds, which one of the models may not have, or null for now
  shown = null;        // { name, time, half, centres, fields } of the time that is showing
  before = null;       // the same of the one it is fading in over,
  mixed = 1;           // and how far that is
  playing = false;
  made = 0;            // how often another forecast, a newer one or that of another model, has taken over from one

  /** changed() asks for a new frame; turned() says that another time is showing. */
  constructor(changed, turned) {
    Object.assign(this, { changed, turned });
    this.models = MODELS.map(about => new Model(about, (model, again) => this.take(model, again), () => { this.align(); changed(); }));
    this.choice = this.models.filter(model => model.weather);
    this.picked = this.choice.find(model => model.id === memory.get('localStorage', 'globe.model')) ?? this.choice[0];
    this.source = this.weather;
  }

  /** The model to take the weather from: the one that was picked, or another one when that has none. */
  get weather() {
    const { picked } = this;
    return picked.able || !picked.index && !picked.feed.failed ? picked : this.choice.find(model => model.able) ?? picked;
  }

  /** The model that a kind of field is from. */
  owner(kind) { return this.models.find(model => model.kinds.includes(kind)) ?? this.weather; }

  /** Whether a model has something that is wanted. */
  used(model) { return [...this.kinds].some(kind => this.owner(kind) === model); }

  /** Whether some weather is wanted, and not only what one of the models has. */
  get weathered() { return [...this.kinds].some(kind => !this.models.some(model => model.kinds.includes(kind))); }

  /** Take the weather from another model. What is showing stays until that is here. Without an id, from the next one that has any. */
  pick(id) {
    const { choice } = this, at = choice.indexOf(this.weather);
    const next = id ? choice.find(model => model.id === id) : [...choice.slice(at + 1), ...choice.slice(0, at)].find(model => model.able);
    if (!next?.able) return;
    this.picked = next;
    memory.set('localStorage', 'globe.model', next.id);
    this.align();
    this.expect();
    this.changed();
  }

  /** A model has its first forecast, or again a newer one. What is showing stays until that can take over. */
  take(model, again) {
    this.forget(name => name.startsWith(`${model.id}/`));
    if (again) this.made++;
    this.align();
  }

  /** Offer the times that all the models in use have. Whoever looks at now, or at some time, goes on looking at that. */
  align() {
    const { weather } = this;
    if (this.weathered && this.source !== weather) this.made++;
    this.source = weather;
    const used = this.models.filter(model => this.used(model) && model.usable), key = used.map(({ id, index }) => `${id} ${index.updated} ${index.hours}`).join();
    if (!used.length || key === this.key) return;
    this.key = key;
    this.times = [...used[0].hours.keys()].filter(time => used.every(model => model.hours.has(time)));
    this.first = this.wanted = 0;
    this.advance();
    if (this.asked !== null) this.wanted = this.nearest(this.asked);
  }

  /** Of the times on offer. */
  nearest(time) {
    let best = this.first;
    for (let i = this.first; i <= this.last; i++) if (Math.abs(this.times[i] - time) < Math.abs(this.times[best] - time)) best = i;
    return best;
  }

  /** Keep up with the time of day: what is on offer starts now, and goes five days ahead. */
  clock() {
    this.align(); // one of the models may have come to its end
    this.advance();
  }

  /** Half of the time from one map to the next, in milliseconds. */
  get half() { return this.times.length > 1 ? (this.times[1] - this.times[0]) / 2 : 1.5 * HOUR; }

  advance() {
    const { times, first } = this, now = Date.now();
    if (!times.length) return;
    this.first = Math.max(0, times.findLastIndex(t => t - now <= this.half));
    this.last = times.findLastIndex(t => t - times[this.first] <= AHEAD);
    if (this.wanted === first || this.wanted < this.first) this.wanted = this.first; // whoever looks at now keeps looking at now
    if (this.first !== first) this.changed();
  }

  /** Whether there is anything left to show. */
  get usable() { return this.models.some(model => this.used(model) && model.usable) && this.times.at(-1) > Date.now() - 1.5 * HOUR; }

  /** Switch a kind of field on or off. Nothing is fetched while there are none. */
  want(kind, on) {
    this.kinds[on ? 'add' : 'delete'](kind);
    if (!on) {
      for (const at of [this.shown, this.before]) delete at?.fields[kind];
      this.forget(name => name.split('/')[2].split('-')[0] === kind);
    }
    if (!this.kinds.size) { this.playing = false; this.shown = this.before = null; }
    for (const model of this.models) { // the weather of each model to pick from, so that it is known whether there is any
      const wanted = this.used(model) || !!model.weather && this.weathered;
      if (!!model.feed.wanted !== wanted) model.feed.on = wanted;
    }
    this.align();
    if (on) this.expect();
  }

  go(i) {
    this.playing = false;
    this.wanted = Math.min(this.last, Math.max(this.first, i));
    this.asked = this.wanted === this.first ? null : this.times[this.wanted];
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
    if (on && this.wanted === this.last) {
      this.wanted = this.first;
      this.asked = null;
    }
    this.changed();
  }

  /** The file with a kind at a time, or null while its model does not have that. */
  name(kind, time) {
    const model = this.owner(kind), { index, hours } = model, shape = index?.fields[kind]; // an index may be from before there was this kind
    return shape && model.usable && hours.has(time) ? `${model.id}/${index.folder}/${kind}${shape.still ? '' : `-${hours.get(time)}`}` : null;
  }

  /** The Field of a kind at a time, or undefined while it is not here. */
  field(kind, time) {
    const field = this.cache.get(this.name(kind, time));
    return field instanceof Field ? field : undefined;
  }

  /** Whether a kind cannot be had for now: the last try failed, or its model has no such thing. */
  broken(kind, time) {
    const { index, feed } = this.owner(kind), name = this.name(kind, time);
    return name ? !!this.cache.get(name)?.failed : index !== null || feed.failed;
  }

  /** Whether the last try to fetch the wanted time failed. A model without a forecast does not count: the menu says so, and the others go on. */
  get failed() { return this.usable && [...this.kinds].some(kind => this.owner(kind).usable && this.broken(kind, this.times[this.wanted])); }

  /** Whether nothing shows yet, and something may still arrive. */
  get coming() {
    const used = this.models.filter(model => this.used(model));
    return !this.shown && !this.failed && used.some(({ index, feed, usable }) => index ? usable : !feed.failed);
  }

  /** Whether what is showing is not yet what was asked for, and has not been for a moment. */
  get loading() {
    return this.usable && performance.now() - this.since > PATIENCE
      && (this.shown?.time !== this.times[this.wanted] || [...this.kinds].some(kind => !this.settled(kind)));
  }

  load(time) {
    const others = new Set([...this.cache.values()].filter(field => field.busy !== undefined && field.busy !== time).map(field => field.busy));
    if (!this.playing && others.size >= AT_ONCE) return; // the next one to arrive brings us back here
    for (const kind of this.kinds) {
      const name = this.name(kind, time), had = this.cache.get(name), now = performance.now(), model = this.owner(kind);
      if (!name) continue;
      if (had instanceof Field) had.used = now;
      if (had && !(now > had.retry)) continue;
      const shape = { ...model.index.fields[kind], sharp: !LINES.test(kind) && kind !== 'ground', kinds: kind === 'precipitation' };
      const loading = { failed: had?.failed, busy: time };
      const here = () => this.cache.get(name) === loading; // still wanted
      this.cache.set(name, loading);
      this.unpacker ??= new Unpacker();
      this.unpacker.unpack(new URL(`../data/${name}.bin`, import.meta.url).href, shape).then(data => {
        if (here()) this.cache.set(name, Object.assign(new Field(kind, shape, data), { model, used: performance.now() }));
      }).catch(error => {
        console.warn(error);
        if (!here()) return;
        this.cache.set(name, { failed: true, retry: performance.now() + 15000 });
        setTimeout(this.changed, 15100);
        model.feed.last = 0; // perhaps there is a newer forecast, and this one is gone
        model.feed.check();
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
    if (!this.usable) this.align(); // the first of the models in use may just have come to its end
    if (!this.usable) { this.shown = this.before = null; return false; }
    if (!this.kinds.size) return false;
    const settled = performance.now() - (this.moved ?? -1e9);
    if (settled >= SETTLE || this.playing) this.load(this.times[this.wanted]);
    else setTimeout(this.changed, SETTLE - settled + 1); // do not fetch every time the slider passes
    if (this.playing) for (let i = this.wanted + 1; i <= Math.min(this.last, this.wanted + 3); i++) this.load(this.times[i]);
    if (this.mixed < 1) this.mixed = Math.min(1, this.mixed + dt / (this.playing ? PACE : FADE));
    if (this.mixed === 1 || !this.playing) this.turn();
    this.tidy();
    return this.mixed < 1;
  }

  /** Move on to the wanted time once it is here, and while playing, to the next. Whatever failed to load is left out for now. */
  turn() {
    const name = i => `${this.made} ${this.times[i]}`, { shown } = this;
    if (this.playing && shown?.name === name(this.wanted)) {
      if (this.wanted === this.last) { this.playing = false; return; }
      this.wanted++;
      this.asked = this.times[this.wanted];
      this.expect();
    }
    const time = this.times[this.wanted], kinds = [...this.kinds], fields = Object.fromEntries(kinds.map(kind => [kind, this.field(kind, time)]));
    if (shown?.name === name(this.wanted)) { // a layer that was just switched on joins in
      const more = kinds.filter(kind => !shown.fields[kind] && fields[kind]);
      for (const kind of more) shown.fields[kind] = fields[kind];
      shown.centres ??= this.centres(time);
      shown.half = this.half; // another model may have joined in, or left
      if (more.length) this.turned();
      return;
    }
    if (!kinds.some(kind => fields[kind] && !fields[kind].still) || !kinds.every(kind => fields[kind] || this.broken(kind, time))) return;
    const from = this.mixed < .5 ? this.before : shown;
    this.before = from;
    this.shown = { name: name(this.wanted), time, half: this.half, centres: this.centres(time), fields };
    this.mixed = from ? 0 : 1;
    this.turned();
  }

  /** The highs and lows at a time. */
  centres(time) {
    const { index, hours } = this.weather;
    return index?.centres?.[index.hours.indexOf(hours.get(time))];
  }

  /** Keep only the files that were used last. */
  tidy() {
    const here = [...this.cache].filter(([, field]) => field instanceof Field), names = new Set();
    let size = here.reduce((sum, [, field]) => sum + field.size, 0);
    if (size <= KEEP) return;
    for (const [name, field] of here.sort((a, b) => a[1].used - b[1].used)) {
      if (size <= KEEP) break;
      size -= field.size;
      names.add(name);
    }
    this.forget(name => names.has(name));
  }

  /** Whether a kind is showing, from the right model, or cannot be for now. */
  settled(kind) { return !this.shown || this.shown.fields[kind]?.model === this.owner(kind) || this.broken(kind, this.times[this.wanted]); }

  /** The names of the models that what is showing is from. After another one was picked, that takes a moment to change. */
  get names() { return this.models.filter(model => Object.values(this.shown?.fields ?? {}).some(field => field?.model === model)).map(({ name }) => name); }

  /** The two fields to draw for a kind, and how far the first has turned into the second. Or null. */
  pair(kind) {
    const after = this.shown?.fields[kind], before = this.before?.fields[kind];
    return after ? { before: before ?? after, after, mixed: before ? this.mixed : 1 } : null;
  }

  /**
   * For the time bar: the models that what is on comes from, each as { name, start, weather }, with when its run started in
   * milliseconds, and whether the weather is from it.
   */
  get sources() {
    return !this.usable ? [] : this.models.filter(model => this.used(model) && model.usable)
      .map(model => ({ name: model.name, start: Date.parse(model.index.updated), weather: this.weathered && model === this.weather }));
  }

  /** For the picker: the models to take the weather from, each as { id, name, able }, and which one it is. Or null without weather. */
  get choices() { return this.weathered ? { options: this.choice.map(({ id, name, able }) => ({ id, name, able })), picked: this.weather.id } : null; }

  /** The values of a kind at a place, at the time showing. Or null. */
  at(kind, { lon, lat }) {
    const field = this.shown?.fields[kind];
    return field ? Array.from({ length: field.parts }, (_, part) => field.at(lon, lat, part)) : null;
  }

  /** For the menu: how old the forecast with a kind of field is, while that is on. Without a kind, the one of the weather. */
  note(kind) {
    if (kind ? !this.kinds.has(kind) : !this.weathered) return '';
    const { name, index, feed, usable } = kind ? this.owner(kind) : this.weather;
    if (!kind && this.weather !== this.picked) return `${this.picked.name} is not available right now. ${name} forecast from ${clock(feed.updated)}`;
    if (!index) return feed.failed ? 'Not available right now' : 'Loading';
    const made = clock(feed.updated);
    return usable ? `${feed.fresh ? '' : 'Older '}${name} forecast from ${made}` : `No current forecast. The last is from ${made}`;
  }
}
