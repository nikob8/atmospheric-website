// The clouds as the weather satellites see them: the newest picture of the whole Earth, or the
// last five hours as a film that goes round, with a picture every ten minutes for the last two.
// tools/update_clouds.py makes the files, and describes them.

import { RGFormat, Vector3 } from 'three';
import { Feed, ago, clock } from './feed.js';
import { Film } from './film.js';
import { DAYLIGHT, shared } from './lines.js';
import { LOOK, picture } from './picture.js';
import { surface } from './surface.js';

const RAD = Math.PI / 180, MINUTE = 60000, HOUR = 60 * MINUTE;
const FOLDER = '../data/clouds/';
const LAST = 24 * HOUR; // an older picture is not shown at all
const ONWARD = 3 * HOUR; // how long after the newest picture the clouds may be carried on
const AGAIN = 50000; // before another try, when a picture did not arrive
const mercator = lat => Math.asinh(Math.tan(lat * RAD));

export class Clouds extends Film {
  pace = 1.6;
  hidden = false; // by the weather, for the menu
  led = null;     // while the radar is on: the time it shows, which the clouds show too
  paused = false; // by the radar, if that stands still
  waits = true;   // with the film, while nobody would see it
  listed = [];    // what there is, oldest first: { time, name, flow, reach }
  pictures = [];  // those that are here, with their map and way as textures
  mesh = surface({
    order: 1.5,
    uniforms: {
      map: { value: null }, next: { value: null }, flow: { value: null }, reach: { value: 0 }, since: { value: 0 }, until: { value: 0 }, turned: { value: 0 },
      frame: { value: new Vector3() }, shown: { value: 0 }, sun: shared.sun, daylight: shared.daylight, scale: shared.scale,
    },
    paint: `
      uniform sampler2D map, next, flow; // one picture and the next, and how the clouds in the first one move
      uniform vec3 frame, sun; // of the frame: its west, its top, and its height on a Mercator map
      uniform float reach, since, until, turned, shown, daylight, scale; // since: hours since the first one, until: to the next one, and turned: how much of that shows
      ${DAYLIGHT}
      ${LOOK}
      vec2 move(vec2 at) { return (textureLod(flow, at, 0.).rg * 255. - 128.) * reach; }
      vec4 paint(vec3 p, float h, float edge) {
        float up = clamp(p.y, -.99, .99), high = .5 * log((1. + up) / (1. - up));
        vec2 at = vec2((atan(p.x, p.z) - frame.x) / 6.283185307, (frame.y - high) / frame.z);
        vec2 way = vec2(0.);
        if (reach > 0.) for (int i = 0; i < 3; i++) way = move(at - since * way); // every cloud goes the way of the place it comes from
        float cloud = turned < 1. ? look(map, at - since * way, p) : 0.;
        if (turned > 0.) cloud = mix(cloud, look(next, at + until * way, p), turned);
        vec3 c = mix(vec3(.50, .56, .64), vec3(.86, .90, .95), cloud) * mix(1., mix(.38, 1., day(p, sun)), daylight);
        float cover = mix(.54, .42, smoothstep(8.5, 10.5, log2(scale))); // thinner from close by, for the lines of the map
        return vec4(c, 1.) * cloud * cover * edge * shown * mix(1., .55, exp((h - 1.) / .012));
      }`,
  });

  /** few: whether this device should get fewer pictures. upload(map): give a texture to the graphics card. */
  constructor(few, upload, changed) {
    super();
    Object.assign(this, { few, upload, changed });
    this.feed = new Feed(`${FOLDER}index.json`, data => this.take(data), changed);
    this.mesh.visible = false;
    document.addEventListener('visibilitychange', () => this.check());
  }

  set on(on) {
    this.wanted = this.feed.on = on;
    this.check();
  }

  /** Whether to play the hours before. */
  set moving(moving) {
    this.filming = moving;
    this.run = 0;
    this.held = null;
    this.check();
  }

  take({ west, north, south, pictures, late }) {
    this.listed = pictures.map(({ time, picture: name, flow, reach }) => ({ time: Date.parse(time), name, flow, reach }))
      .filter(({ time }, i) => !this.few || time % (20 * MINUTE) === 0 || i === pictures.length - 1);
    this.late = late;
    this.frame = [west * RAD, mercator(north), mercator(north) - mercator(south)];
    this.tried = 0;
    this.check();
  }

  /** The next picture to fetch: the newest, then one for every hour, and then those in between. */
  get missing() {
    const { listed } = this, newest = listed.at(-1), here = new Set(this.pictures.map(({ name }) => name));
    if (newest && !here.has(newest.name)) return newest;
    if (!this.filming || this.waits) return null;
    const left = listed.filter(({ name }) => !here.has(name));
    return left.findLast(({ time }) => time % HOUR === 0) ?? left.findLast(({ time }) => time % (HOUR / 2) === 0) ?? left.at(-1) ?? null;
  }

  /** Whether the whole of the film is here, if not yet with all of its pictures. */
  get complete() { return this.pictures.length > 1 && this.listed.every(({ time }) => time % HOUR || this.pictures.some(one => one.time === time)); }

  /** Fetch what is wanted and not here yet, one after another. */
  async check() {
    if (this.busy || Date.now() - (this.tried ?? 0) < AGAIN) return;
    this.busy = true;
    for (let one; this.wanted && !document.hidden && (one = this.missing);) {
      try {
        const [map, way] = await Promise.all([this.fetch(one.name), this.fetch(one.flow, RGFormat)]);
        this.tried = 0;
        if (!this.listed.some(({ name }) => name === one.name)) continue; // the list is a newer one by now
        for (const texture of [map, way]) this.upload(texture);
        this.put({ ...one, map, way });
      } catch (error) {
        console.warn(error);
        this.tried = Date.now();
        this.feed.last = 0; // there may be newer ones in place of these
        this.feed.check();
        break;
      }
      this.changed();
    }
    this.busy = false;
    this.changed();
  }

  async fetch(name, format) {
    const answer = await fetch(new URL(FOLDER + name, import.meta.url), { signal: AbortSignal.timeout(120000) });
    if (!answer.ok) throw new Error(`${name}: ${answer.status}`);
    const map = await picture(await answer.blob(), format);
    map.onUpdate = () => { map.image.close(); map.onUpdate = null; }; // the graphics card has it then, and it would take four times as much room here
    return map;
  }

  /** Put a picture in the film, and take out those that are no longer in the list, once the newest is here. */
  put(one) {
    const { listed } = this, times = new Set(listed.map(({ time }) => time)), before = this.pictures;
    const renewed = one.time === listed.at(-1)?.time || before.some(({ name }) => name === listed.at(-1)?.name);
    this.recut(() => {
      this.pictures = [...before.filter(({ time }) => time !== one.time && (!renewed || times.has(time))), one].sort((a, b) => a.time - b.time);
    });
    this.mesh.material.uniforms.frame.value.set(...this.frame);
    this.show(); // so that the globe lets go of the old ones
    this.drop(before.filter(old => !this.pictures.includes(old)));
  }

  drop(pictures) {
    for (const { map, way } of pictures) { map.dispose(); way.dispose(); }
  }

  /** Start over, after the graphics card has lost everything. */
  again() {
    this.drop(this.pictures);
    this.pictures = [];
    this.run = this.tried = 0;
    this.begun = false;
    this.show();
    this.check();
  }

  get newest() { return this.pictures.at(-1); }
  get time() { return this.newest?.time ?? null; }
  get there() { return this.mesh.visible && this.filming && !this.paused && (this.complete || this.begun); }
  get ready() { return this.there && this.led === null; }
  get times() { return this.pictures.map(({ time }) => time); }

  /** How far the radar is past the newest picture, which comes some time later. The clouds are carried on until there, the way they were going. */
  get beyond() { return this.filming && this.led !== null && this.time ? Math.min(ONWARD, Math.max(0, this.led - this.time)) : 0; }

  /** Set the pictures for a moment of the film. */
  show() {
    const { uniforms: u } = this.mesh.material, { pictures, newest } = this;
    for (const name of ['map', 'next', 'flow']) u[name].value = null;
    for (const name of ['reach', 'since', 'until', 'turned']) u[name].value = 0;
    if (!newest) return;
    const { back } = this.now, moment = this.now.moment + this.beyond, one = this.there && !back ? pictures.findLast(({ time }) => time <= moment) ?? pictures[0] : newest;
    this.moment = moment;
    u.map.value = one.map;
    if (back) {
      u.next.value = pictures[0].map;
      u.turned.value = back;
      return;
    }
    if (moment === one.time) return;
    const next = pictures[pictures.indexOf(one) + 1], since = (moment - one.time) / HOUR;
    u.flow.value = one.way;
    u.reach.value = one.reach;
    u.since.value = since;
    if (!next) return;
    const gap = (next.time - one.time) / HOUR, part = Math.min(1, Math.max(0, (since / gap - .15) / .7));
    u.next.value = next.map;
    u.until.value = gap - since;
    u.turned.value = part * part * (3 - 2 * part);
  }

  /** hidden: whether something else is over the whole globe now, and coming: whether it may soon be. Returns true while the clouds are fading. */
  update(dt, hidden, coming) {
    const waited = this.waits;
    this.hidden = hidden;
    this.waits = hidden || coming || this.paused;
    if (waited && !this.waits) this.check();
    const shown = this.mesh.material.uniforms.shown, now = shown.value;
    const goal = this.wanted && !hidden && this.time && Date.now() - this.time < LAST ? 1 : 0;
    shown.value = goal > now ? Math.min(goal, now + dt / .4) : Math.max(goal, now - dt / .4);
    this.mesh.visible = shown.value > 0;
    this.begun = this.there; // and it goes on while a newer picture for an hour is on its way
    if (this.there && this.led !== null) this.run = this.place(Math.min(this.time, Math.max(this.led, this.times[0])));
    else this.pass(dt);
    if (this.mesh.visible) this.show();
    return shown.value !== goal;
  }

  /** How old the clouds on the globe are, for the line under it while the film runs. */
  get words() {
    if (!this.ready || this.hidden) return '';
    const minutes = Math.round((Date.now() - this.moment) / 600000) * 10;
    return `Clouds ${minutes < 60 ? '' : `${Math.floor(minutes / 60)} h `}${`${minutes % 60}`.padStart(2, '0')} min ago`;
  }

  /** For the menu. */
  get filmNote() {
    if (!this.filming || !this.wanted) return '';
    if (!this.time || this.hidden || Date.now() - this.time > LAST) return ''; // the note of the clouds says why
    const beyond = this.led !== null ? ` Estimated after ${clock(this.time)}` : '';
    if (this.paused) return `Stands still, like the radar.${beyond}`;
    if (!this.complete && !this.begun) return this.state;
    if (beyond) return `In step with the radar.${beyond}`;
    const hours = Math.round((this.time - this.times[0]) / HOUR), span = hours > 1 ? `${hours} hours` : 'hour';
    return this.feed.fresh ? `The past ${span} in a loop` : `The ${span} up to ${clock(this.time)}, in a loop`;
  }

  /** Why something is not here. */
  get state() { return this.busy || !this.tried ? 'Loading' : 'Not available right now'; }

  get note() {
    if (!this.wanted || !this.time) return this.wanted && this.listed.length ? this.state : this.feed.note;
    if (!this.feed.fresh) return `No current picture. The last is from ${ago(this.time)}`;
    const late = (this.late ?? []).map(([area, time]) => `. ${area}: last seen ${ago(Date.parse(time))}, and estimated since`).join('');
    return `Seen by satellites ${ago(this.time)}${this.hidden ? '. Hidden while the weather forecast is showing' : late}`;
  }
}
