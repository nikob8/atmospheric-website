// The forecast: which times it has, which one is showing, and the numbers for
// it, from one weather model or from several at once. Each field is fetched when
// it is first needed. Most models have a map for every third hour. What is between
// two of them is made here, for every hour, by moving both along the way the
// weather goes. Weather stations have a table for every hour. weather.js draws all that, and timebar.js is the slider.

import { ClampToEdgeWrapping, DataTexture, HalfFloatType, LinearFilter, RGBAFormat, RGFormat, RedFormat, RepeatWrapping, UnsignedByteType } from 'three';
import { Feed, clock } from './feed.js';
import { memory } from './memory.js';

const HOUR = 3600000, DEGREE = Math.PI / 180;
export const AHEAD = 120 * HOUR; // how far the slider goes
const FADE = .25;  // seconds from one time to the next
const PACE = .15;  // the same while playing
const KEEP = 120;  // megabytes of fields to keep ready, more than one moment of anything needs while playing
const SETTLE = 120; // milliseconds that the slider rests before anything is fetched
const PATIENCE = 400; // milliseconds before the page says that it is loading
const AT_ONCE = 3; // times to fetch side by side, so that the wanted one does not wait behind those the slider has left
const DAMP = 10; // precipitation of 0.1 mm an hour, on the scale of its file
const LIFT = .2; // how much of what is over that is added between two maps that do not agree
export const APART = 30; // how different they are, on the same scale, when all of it is added
export const NONE = 100; // the byte for no precipitation, for drawing. There must be room below, because sharpening makes a dry point next to a cloudburst less than that
const LINES = /^(pressure|height|thickness)/; // calmer without raising their peaks
const TABLES = ['stations', 'sites']; // for weather stations, and not maps
const BEYOND = -99; // degrees, for a model that covers the whole Earth: so far past the south pole that the fading at the end of a model, in weather-draw.js, never shows
const NEXT = [-1, 1, 2, 3, 4, 5, 6, 7]; // the hours around the wanted one to have ready for the stations, whose tables are small. The card shows six of them, also after one step on

// The models. id: the folder of their files, which tools/update_weather.py, update_aigfs.py, update_geos.py, update_ngm.py and update_aviation.py make and describe. kinds: the
// fields that only they have. weather: whether they have the others too, so that the reader can pick one of these models. NGM has only some of them, and only
// north of the equator. good: the hours after their start until a newer one is due.
const MODELS = [
  { id: 'gfs', name: 'GFS', kinds: [], weather: true, good: 14 },
  { id: 'aigfs', name: 'AIGFS', kinds: [], weather: true, good: 14 },
  { id: 'geos-fp', name: 'GEOS-FP', kinds: ['haze'], weather: true, good: 30 },
  { id: 'ngm', name: 'NGM', kinds: [], weather: true, good: 8 },
  { id: 'geos-cf', name: 'GEOS-CF', kinds: ['pm25', 'ozone', 'no2', 'so2', 'co'], good: 38 },
  { id: 'aviation', name: 'GFS', kinds: ['', 10, 18, 24, 30, 34, 39].map(height => `turbulence${height}`).concat(['', 5, 10, 14, 18, 24].map(height => `icing${height}`), 'terrain'), good: 14 },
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

/** The file with how storms move, for a kind of field that moves along with them, or null. The ground and its warmth stay where they are, and the wind at a coast does too. */
const motion = kind => {
  if (kind === 'wind') return 'motion';
  if (['pressure', 'thickness', 'precipitation'].includes(kind)) return 'motion850';
  const [, flying, height] = /^(turbulence|icing)(\d*)$/.exec(kind) ?? [], feet = +height || (flying === 'icing' ? 10 : 18); // in thousands. Without one, that at which most of it is
  if (flying) return `motion${feet > 24 ? 300 : feet > 10 ? 500 : 700}`;
  const [, level] = /^(?:wind|height|vorticity)(\d+)$/.exec(kind) ?? [];
  return level ? `motion${Math.max(300, level)}` : null;
};

/** One kind of weather on one map. */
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

  /** The value at a place, in radians, from the four points around it. */
  at(lon, lat, part = 0) {
    const { width, height, whole } = this;
    const x = (lon / (2 * Math.PI) + 1) * width, y = Math.min(height - 1.001, Math.max(0, (.5 - lat / Math.PI) * (height - 1)));
    const left = Math.floor(x), top = Math.floor(y), fx = x - left, fy = y - top;
    const a = left % width, b = (left + 1) % width, row = part * width * height + top * width;
    const upper = whole[row + a] * (1 - fx) + whole[row + b] * fx, lower = whole[row + width + a] * (1 - fx) + whole[row + width + b] * fx;
    return this.zero + this.step * (upper * (1 - fy) + lower * fy);
  }

  /** How much of the amount at a place is of a kind, 1 to 4. For a field with kinds. */
  of(kind, lon, lat) {
    const { width, height, whole } = this;
    const x = (lon / (2 * Math.PI) + 1) * width, y = Math.min(height - 1.001, Math.max(0, (.5 - lat / Math.PI) * (height - 1)));
    let sum = 0;
    for (const [column, row] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
      const left = Math.floor(x) + column, top = Math.floor(y) + row, i = top * width + left % width;
      if (whole[width * height + i] === kind) sum += whole[i] * (1 - Math.abs(x - left)) * (1 - Math.abs(y - top));
    }
    return sum;
  }
}

/** Numbers for the weather stations at one time: tools/station_forecast.py describes them. */
class Table {
  constructor(kind, shape, { whole }) { Object.assign(this, { ...shape, kind, whole, size: whole.byteLength / 1e6 }); }
}

const isHere = file => file instanceof Field || file instanceof Table;

/** One kind of weather at one time: that of a map, or in between two maps, a part of the way from one to the other. */
class Moment {
  /** from, to and motion are Fields. to is null on a map itself, and motion is where nothing moves. */
  constructor(from, to = null, part = 0, motion = null) { Object.assign(this, { from, to, part, motion }); }

  /** The same for what take(field, lon, lat) finds. What passes a place was before it on the one map, and will be beyond it on the other. */
  blend(take, lon, lat) {
    const { from, to, part, motion } = this;
    if (!to) return take(from, lon, lat);
    const east = motion ? motion.at(lon, lat) * DEGREE : 0, north = motion ? motion.at(lon, lat, 1) * DEGREE : 0;
    return take(from, lon - part * east, lat - part * north) * (1 - part) + take(to, lon + (1 - part) * east, lat + (1 - part) * north) * part;
  }

  /**
   * How much stronger precipitation is made in between two maps, where they do not agree on it. Mixing them leaves a shower wide and weak there: only
   * 60% as much of the globe has over 2 mm an hour as on the maps. This makes up for most of that. It is not needed for a mean of some hours, which has no single showers.
   */
  get lift() { return this.to && this.from.kinds && !this.from.over ? LIFT * Math.min(1, 4.5 * this.part * (1 - this.part)) : 0; }

  /** The value at a place, in radians. A field with `log` is on the scale of amount() in tools/update_weather.py. */
  at(lon, lat, i = 0) {
    const found = [], value = this.blend((field, lon, lat) => found[found.push(field.at(lon, lat, i)) - 1], lon, lat), { log, kinds } = this.from;
    if (kinds) return DAMP + (value - DAMP) * (1 + this.lift * Math.min(1, Math.abs(found[0] - found.at(-1)) / APART));
    return log ? log * (2 ** (value / 10) - 1) : value;
  }

  /** What most of the amount at a place is, 1 to 4, or 0 when there is none. For a field with kinds. */
  mostly(lon, lat) {
    const sums = [0, 1, 2, 3, 4].map(kind => kind && this.blend((field, lon, lat) => field.of(kind, lon, lat), lon, lat));
    return sums.indexOf(Math.max(...sums));
  }

  /** Between this one and another one, when both are on the way between the same two maps. Or else null. */
  towards(other, mixed) {
    const [one, two] = this.to ? [this, other] : [other, this];
    if (one.from !== two.from && one.to !== two.from || two.to && (one.from !== two.from || one.to !== two.to)) return null;
    const along = moment => moment.to ? moment.part : moment.from === one.to ? 1 : 0;
    return new Moment(one.from, one.to, along(this) * (1 - mixed) + along(other) * mixed, one.motion);
  }

  uses(field) { return [this.from, this.to, this.motion].includes(field); }

  /** Whether the model has a latitude, in radians. */
  covers(lat) { return lat >= this.from.south; }
}

/**
 * The highs and lows on the way from one list of them to another. Each goes to where it is next, and those that come or go fade. They are
 * [longitude, latitude, hPa, 1 for a high or 0 for a low, and how far it has faded in, if it has not all the way].
 */
export function between(before, after, part) {
  const turn = lon => (lon + 540) % 360 - 180, away = (a, b) => Math.hypot(turn(a[0] - b[0]) * Math.cos(a[1] * Math.PI / 180), a[1] - b[1]);
  const gone = [...before], way = (a, b) => a * (1 - part) + b * part;
  const now = after.map(to => {
    const [lon, lat, pressure, high, fade = 1] = to, from = gone.filter(c => c[3] === high && away(c, to) < 4).sort((a, b) => away(a, to) - away(b, to))[0];
    if (!from) return [lon, lat, pressure, high, fade * part];
    gone.splice(gone.indexOf(from), 1);
    return [lon + turn(from[0] - lon) * (1 - part), way(from[1], lat), way(from[2], pressure), high, way(from[4] ?? 1, fade)];
  });
  return part < 1 ? [...now, ...gone.map(([lon, lat, pressure, high, fade = 1]) => [lon, lat, pressure, high, fade * (1 - part)])] : now;
}

/** The newest forecast of one model. */
class Model {
  index = null;
  hours = new Map(); // by the time of each map, in milliseconds: the hour of the forecast, which is in the names of its files
  own = new Set();   // the times of the maps that the model itself made. AIGFS has some that are made from those: `own` in its index

  constructor(about, taken, changed) {
    Object.assign(this, about);
    this.feed = new Feed(`../data/${this.id}/index.json`, index => {
      const start = Date.parse(index.updated), again = this.index !== null;
      this.index = index;
      this.hours = new Map(index.hours.map(hour => [start + hour * HOUR, hour]));
      this.own = new Set((index.own ?? index.hours).map(hour => start + hour * HOUR));
      taken(this, again);
    }, changed, 10, this.good * 60);
  }

  /** Whether the model itself has a kind of field for a time, and it is not made from those before and after. */
  made(kind, time) { return kind === 'stations' ? !!this.index.stations?.own.includes((time - Date.parse(this.index.updated)) / HOUR) : this.own.has(time); }

  /** Whether some of it is still to come. */
  get usable() { return this.index !== null && [...this.hours.keys()].at(-1) > Date.now() - 1.5 * HOUR; }

  /** The maps around a time: { from, to, part }, with to null when it is that of a map. Or null outside of the forecast. */
  around(time) {
    if (this.hours.has(time)) return { from: time, to: null, part: 0 };
    const maps = [...this.hours.keys()], next = maps.findIndex(map => map > time);
    return next > 0 ? { from: maps[next - 1], to: maps[next], part: (time - maps[next - 1]) / (maps[next] - maps[next - 1]) } : null;
  }

  /** Whether it has weather to show. Its index may be from before it had any. */
  get able() { return this.usable && !!this.index.centres; }
}

export class Forecast {
  kinds = new Set();   // the kinds of field now wanted
  vital = [];          // those of them without which there is nothing to see. Where the picked model does not have them, another one stands in
  cache = new Map();   // by file name: a Field, or its state while there is none
  times = [];          // every hour that all the models in use have, in milliseconds
  first = 0;           // the time nearest now, and the last to offer
  last = 0;
  wanted = 0;          // the one to show
  asked = null;        // the time that the reader went to, in milliseconds, which one of the models may not have, or null for now
  shown = null;        // { name, time, centres, fields } of the time that is showing, where fields has a Moment for each kind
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

  /** Whether a model has weather to show, and all that is vital now, as far as it is not from a model of its own. */
  fits(model) { return model.able && this.vital.every(kind => model.index.fields[kind] || this.owner(kind, model) !== model); }

  /** The model to take the weather from: the one that was picked, or another one when that has none, or not what is wanted now. One that is still on its way gets its turn. */
  get weather() {
    const { picked, choice } = this, hopeful = model => this.fits(model) || !model.index && !model.feed.failed;
    return hopeful(picked) ? picked : choice.find(hopeful) ?? [picked, ...choice].find(model => model.able && this.vital.some(kind => model.index.fields[kind])) ?? picked;
  }

  /** The model that a kind of field is from, when the weather is from the one that is given. */
  owner(kind, weather = this.weather) { return this.models.find(model => model.kinds.includes(kind)) ?? weather; }

  /** Whether a model has something that is wanted. */
  used(model) { return [...this.kinds].some(kind => this.owner(kind) === model); }

  /** Whether some weather is wanted, and not only what one of the models has. */
  get weathered() { return [...this.kinds].some(kind => !this.models.some(model => model.kinds.includes(kind))); }

  /** Take the weather from another model. What is showing stays until that is here. Without an id, from the next one that has what is wanted now. */
  pick(id) {
    const { choice } = this, at = choice.indexOf(this.weather);
    const next = id ? choice.find(model => model.id === id) : [...choice.slice(at + 1), ...choice.slice(0, at)].find(model => this.fits(model));
    if (!next || !this.fits(next)) return;
    this.picked = next;
    memory.set('localStorage', 'globe.model', next.id);
    this.align();
    this.expect();
    this.changed();
  }

  /**
   * Go to a time of a model, now or when that arrives. When the model is not one of the weather, and the one that the weather is from ends before
   * that time, another one takes over. Neither is remembered for the next visit.
   */
  look(id, time) {
    const model = this.models.find(model => model.id === id);
    const short = one => one.usable && Math.max(...one.hours.keys()) < time;
    if (model.weather) this.picked = model;
    else if (this.weathered && short(this.weather)) this.picked = this.choice.find(one => this.fits(one) && !short(one)) ?? this.picked;
    this.playing = false;
    this.asked = time;
    this.align();
    if (this.times.length && (model.weather ? model.able || this.weather !== model : model.usable)) this.go(this.nearest(time)); // or else align() does, once it is here
  }

  /** A model has its first forecast, or again a newer one. What is showing stays until that can take over. */
  take(model, again) {
    this.forget(name => name.startsWith(`${model.id}/`));
    if (again) this.made++;
    this.align();
  }

  /** Offer the hours that all the models in use have. Whoever looks at now, or at some time, goes on looking at that. */
  align() {
    const { weather } = this;
    if (this.weathered && this.source !== weather) this.made++;
    this.source = weather;
    const used = this.models.filter(model => this.used(model) && model.usable), key = used.map(({ id, index }) => `${id} ${index.updated} ${index.hours}`).join();
    if (!used.length || key === this.key) return;
    this.key = key;
    const start = Math.max(...used.map(model => Math.min(...model.hours.keys()))), end = Math.min(...used.map(model => Math.max(...model.hours.keys())));
    this.times = Array.from({ length: Math.max(0, (end - start) / HOUR + 1) }, (_, i) => start + i * HOUR);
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

  advance() {
    const { times, first } = this, now = Date.now();
    if (!times.length) return;
    this.first = Math.max(0, times.findLastIndex(t => t - now <= HOUR / 2));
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
    const next = () => [...this.kinds].map(kind => { const { from, to } = this.files(kind, this.times[this.wanted]); return (to ?? from)?.name; }).join(), was = next();
    this.playing = false;
    this.wanted = Math.min(this.last, Math.max(this.first, i));
    this.asked = this.wanted === this.first ? null : this.times[this.wanted];
    if (next() !== was) this.moved = performance.now(); // or else what it needs is already here or on its way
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

  /**
   * The files for a kind at a time: { part, from, to, motion }, each of the last three as { name, kind } or null. from is null while the model
   * does not have that. to and motion are for a time in between, motion from one map to the next.
   */
  files(kind, time) {
    const model = this.owner(kind), { index } = model, around = index && model.usable && model.around(time);
    const file = (kind, map) => { // an index may be from before there was this kind
      const shape = kind && map && index.fields[kind];
      return shape ? { name: `${model.id}/${index.folder}/${kind}${shape.still ? '' : `-${(map - Date.parse(index.updated)) / HOUR}`}`, kind } : null;
    };
    if (!around) return { part: 0, from: null, to: null, motion: null };
    if (kind === 'stations') return { part: 0, from: file(kind, time), to: null, motion: null };
    if (index.fields[kind]?.still) return { part: 0, from: file(kind, around.from), to: null, motion: null };
    return { part: around.part, from: file(kind, around.from), to: file(kind, around.to), motion: file(motion(kind), around.to) };
  }

  /** The Moment of a kind at a time, or undefined while it is not here. It does without the motion when that cannot be had. */
  moment(kind, time) {
    const { part, ...files } = this.files(kind, time), [from, to, motion] = ['from', 'to', 'motion'].map(which => files[which] && this.cache.get(files[which].name));
    const missing = field => field !== null && !isHere(field);
    if (!from || missing(from) || missing(to) || missing(motion) && !motion?.failed) return undefined;
    return new Moment(from, to, part, motion instanceof Field ? motion : null);
  }

  /** Whether a kind cannot be had for now: the last try failed, or its model has no such thing. */
  broken(kind, time) {
    const { index, feed } = this.owner(kind), { from, to } = this.files(kind, time);
    return from ? [from, to].some(file => file && !!this.cache.get(file.name)?.failed) : index !== null || feed.failed;
  }

  /** Whether a model in use has no map of its own for the wanted time, so that it is made from those before and after. */
  get filled() { return [...this.kinds].some(kind => kind !== 'sites' && this.owner(kind).usable && !this.owner(kind).made(kind, this.times[this.wanted])); }

  /**
   * Whether the last try to fetch the wanted time failed. A model without a forecast does not count: the menu says so, and the others go on. Nor
   * does what a model never has and the reader can do without.
   */
  get failed() {
    const spare = kind => !this.vital.includes(kind) && !this.owner(kind).index.fields[kind];
    return this.usable && [...this.kinds].some(kind => this.owner(kind).usable && !spare(kind) && this.broken(kind, this.times[this.wanted]));
  }

  /** How many hours it is from one map to the next, in the model in use that has the most of them. */
  get stride() { return Math.min(...this.models.filter(model => this.used(model) && model.usable).map(({ index: { hours: [first, second] } }) => second - first)); }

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

  /** Fetch and unpack a file, as build() in field-build.js does. */
  unpack(url, shape) { return (this.unpacker ??= new Unpacker()).unpack(url, shape); }

  /** Fetch what is wanted for a time, or only some kinds of it. */
  load(time, kinds = [...this.kinds]) {
    const others = new Set([...this.cache.values()].filter(field => field.busy !== undefined && field.busy !== time).map(field => field.busy));
    if (!this.playing && others.size >= AT_ONCE) return; // the next one to arrive brings us back here
    const files = kinds.flatMap(kind => { const { from, to, motion } = this.files(kind, time), model = this.owner(kind); return [from, to, motion].map(file => file && { ...file, model }); });
    for (const { name, kind, model } of files.filter(Boolean)) {
      const had = this.cache.get(name), now = performance.now();
      if (isHere(had)) had.used = now;
      if (had && !(now > had.retry)) continue;
      const table = TABLES.includes(kind) && { width: model.index.stations.count, height: 1, table: true };
      const shape = { ...model.index.fields[kind], ...table, south: (model.index.south ?? BEYOND) * DEGREE, sharp: !LINES.test(kind) && !['ground', 'terrain'].includes(kind), kinds: kind === 'precipitation' && NONE };
      const loading = { failed: had?.failed, busy: time };
      const here = () => this.cache.get(name) === loading; // still wanted
      this.cache.set(name, loading);
      this.unpack(new URL(`../data/${name}.bin`, import.meta.url).href, shape).then(data => {
        if (here()) this.cache.set(name, Object.assign(new (table ? Table : Field)(kind, shape, data), { model, run: model.index.folder, used: performance.now() }));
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
    const inUse = field => [this.shown, this.before].some(at => at && Object.values(at.fields).some(moment => moment?.uses(field)));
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
    if (this.playing) for (const ahead of [1, 2, 3]) this.load(this.times[Math.min(this.last, this.wanted + ahead * this.stride)]);
    if (this.kinds.has('stations') && (settled >= SETTLE || this.playing)) for (const by of NEXT) this.load(this.times[Math.min(this.last, Math.max(this.first, this.wanted + by))], ['stations']);
    const next = this.mixed < 1 ? this.mixed + dt / (this.playing ? PACE : FADE) : 1;
    this.mixed = Math.min(1, next);
    if (this.mixed === 1 || !this.playing) this.turn(next - this.mixed);
    this.tidy();
    return this.mixed < 1;
  }

  /** Move on to the wanted time once it is here, and while playing, to the next. Whatever failed to load is left out for now. ahead: how far to begin with. */
  turn(ahead) {
    const name = i => `${this.made} ${this.times[i]}`, { shown } = this;
    if (this.playing && shown?.name === name(this.wanted)) {
      if (this.wanted === this.last) { this.playing = false; return; }
      this.wanted++;
      this.asked = this.times[this.wanted];
      this.expect();
    }
    const time = this.times[this.wanted], kinds = [...this.kinds], fields = Object.fromEntries(kinds.map(kind => [kind, this.moment(kind, time)]));
    if (shown?.name === name(this.wanted)) { // a layer that was just switched on joins in
      const more = kinds.filter(kind => !shown.fields[kind] && fields[kind]);
      for (const kind of more) shown.fields[kind] = fields[kind];
      shown.centres ??= this.centres(time);
      if (more.length) this.turned();
      return;
    }
    if (!kinds.some(kind => fields[kind] && !fields[kind].from.still) || !kinds.every(kind => fields[kind] || this.broken(kind, time))) return;
    const from = this.mixed < .5 ? this.before : shown;
    this.before = from;
    this.shown = { name: name(this.wanted), time, centres: this.centres(time), fields };
    this.mixed = !from ? 1 : from === shown ? ahead : this.mixed; // while the slider moves fast, a fade that has begun goes on to the newest time
    this.turned();
  }

  /**
   * What the stations have so many hours after the time that is showing, by the model and in the run that are showing, because its stations may be others in the next:
   * a Table, null while it is not here, or false when it cannot be had for now. undefined is after the end.
   */
  after(hours) {
    const { model, run } = this.shown.fields.stations.from, { index } = model, time = this.shown.time + hours * HOUR;
    if (time > this.times[this.last]) return undefined;
    const table = run === index.folder && this.cache.get(`${model.id}/${run}/stations-${(time - Date.parse(index.updated)) / HOUR}`);
    return table instanceof Table ? table : table?.failed ? false : null;
  }

  /** The highs and lows at a time. */
  centres(time) {
    const { index, hours } = this.weather, around = this.weather.around(time), at = map => index?.centres?.[index.hours.indexOf(hours.get(map))];
    return around?.to ? between(at(around.from) ?? [], at(around.to) ?? [], around.part) : around ? at(around.from) : undefined;
  }

  /** Keep only the files that were used last. */
  tidy() {
    const here = [...this.cache].filter(([, field]) => isHere(field)), names = new Set();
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
  settled(kind) { return !this.shown || this.shown.fields[kind]?.from.model === this.owner(kind) || this.broken(kind, this.times[this.wanted]); }

  /**
   * Of the maps that are showing at a place, but for those of some kinds: { names, filled }, the names of their models, and whether one of them is made from those before
   * and after. After another model was picked, the names take a moment to change.
   */
  origin(without, { lat }) {
    const maps = Object.entries(this.shown?.fields ?? {}).filter(([kind, moment]) => moment?.covers(lat) && !TABLES.includes(kind) && !without.includes(kind)).map(([kind, { from }]) => ({ kind, from }));
    return {
      names: [...new Set(this.models.filter(model => maps.some(({ from }) => from.model === model)).map(({ name }) => name))],
      filled: maps.some(({ kind, from }) => !from.still && !from.model.made(kind, this.shown.time)),
    };
  }

  /**
   * The two Moments to draw for a kind, and how far the first has turned into the second. Or null. While time goes on from one map
   * to the next, it is a single one on its way, so that the weather moves.
   */
  pair(kind) {
    const after = this.shown?.fields[kind], before = this.mixed < 1 && this.before?.fields[kind];
    if (!after) return null;
    const single = before ? before.towards(after, this.mixed) : after;
    return single ? { before: single, after: single, mixed: 1 } : { before, after, mixed: this.mixed };
  }

  /**
   * For the time bar: the models that what is on comes from, each as { name, start, weather }, with when its run started in
   * milliseconds, and whether the weather is from it.
   */
  get sources() {
    return !this.usable ? [] : this.models.filter(model => this.used(model) && model.usable)
      .map(model => ({ name: model.name, start: Date.parse(model.index.updated), weather: this.weathered && model === this.weather }))
      .filter((one, i, all) => one.weather || !all.some((other, k) => other.name === one.name && other.start === one.start && (other.weather || k < i))); // two may be from one run
  }

  /** For the picker: the models to take the weather from, each as { id, name, missing }, where missing says why it cannot be picked now, and which one it is. Or null without weather. */
  get choices() {
    const missing = model => this.fits(model) ? '' : model.able ? `${model.name} does not have this layer` : `${model.name} is not available right now`;
    return this.weathered ? { options: this.choice.map(model => ({ id: model.id, name: model.name, missing: missing(model) })), picked: this.weather.id } : null;
  }

  /** The model that is showing something that it does not have at a place, because it ends before that, or undefined. */
  beyond({ lat }) { return Object.values(this.shown?.fields ?? {}).find(moment => moment && !moment.covers(lat))?.from.model; }

  /** The values of a kind at a place, at the time showing. Or null. */
  at(kind, { lon, lat }) {
    const moment = this.shown?.fields[kind];
    return moment?.covers(lat) ? Array.from({ length: moment.from.parts }, (_, i) => moment.at(lon, lat, i)) : null;
  }

  /** For the menu: how old the forecast with a kind of field is, while that is on. Without a kind, the one of the weather. */
  note(kind) {
    if (kind ? !this.kinds.has(kind) : !this.weathered) return '';
    const { name, index, feed, usable } = kind ? this.owner(kind) : this.weather;
    if (!kind && index && this.weather !== this.picked) return `${this.picked.name} ${this.picked.able ? 'does not have all of this' : 'is not available right now'}. ${name} forecast from ${clock(feed.updated)}`;
    if (!index) return feed.failed ? 'Not available right now' : 'Loading';
    const made = clock(feed.updated);
    return usable ? `${feed.fresh ? '' : 'Older '}${name} forecast from ${made}` : `No current forecast. The last is from ${made}`;
  }
}
