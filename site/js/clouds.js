// The clouds as the weather satellites see them, from NOAA's hourly pictures of the
// whole Earth: the newest one, or the last five hours as a film that goes round.
// tools/update_clouds.py makes the files, and describes them.

import { RGFormat, Vector3 } from 'three';
import { Feed, ago, clock } from './feed.js';
import { Film } from './film.js';
import { DAYLIGHT, shared } from './lines.js';
import { LOOK, picture } from './picture.js';
import { surface } from './surface.js';

const RAD = Math.PI / 180, HOUR = 3600000;
const LAST = 24 * HOUR; // an older picture is not shown at all
const ONWARD = 3 * HOUR; // how long after the newest picture the clouds may be carried on
const AGAIN = 50000; // before another try, when the hours before did not arrive
const mercator = lat => Math.asinh(Math.tan(lat * RAD));
const image = (words, format) => picture(new Blob([Uint8Array.from(atob(words), c => c.charCodeAt(0))], { type: 'image/webp' }), format);

export class Clouds extends Film {
  pace = 1.6;
  hidden = false; // by the weather, for the menu
  led = null;     // while the radar is on: the time it shows, which the clouds show too
  paused = false; // by the radar, if that stands still
  waits = true;   // with the film, while nobody would see it
  time = null;    // of the newest picture
  later = null;   // a newer one, which waits for the hours before it while a film is on the globe
  steps = [];     // the pictures before it, oldest first: { time, map, flow, reach }
  mesh = surface({
    order: 1.5,
    uniforms: {
      map: { value: null }, next: { value: null }, flow: { value: null }, reach: { value: 0 }, part: { value: 0 },
      frame: { value: new Vector3() }, shown: { value: 0 }, sun: shared.sun, daylight: shared.daylight, scale: shared.scale,
    },
    paint: `
      uniform sampler2D map, next, flow; // part of the way from one picture to the next, along the flow, and beyond that if part is more than 1
      uniform vec3 frame, sun; // of the frame: its west, its top, and its height on a Mercator map
      uniform float reach, part, shown, daylight, scale;
      ${DAYLIGHT}
      ${LOOK}
      vec2 move(vec2 at) { return (textureLod(flow, at, 0.).rg * 255. - 128.) * reach; }
      vec4 paint(vec3 p, float h, float edge) {
        float up = clamp(p.y, -.99, .99), high = .5 * log((1. + up) / (1. - up));
        vec2 at = vec2((atan(p.x, p.z) - frame.x) / 6.283185307, (frame.y - high) / frame.z);
        vec2 way = part > 0. && reach > 0. ? move(at) : vec2(0.);
        if (part > 1.) for (int i = 0; i < 2; i++) way = move(at - (part - 1.) * way); // the movement is carried on too
        float cloud = look(map, at - part * way, p);
        if (part > 0.) cloud = mix(cloud, look(next, at + (1. - part) * way, p), smoothstep(.15, .85, part));
        vec3 c = mix(vec3(.50, .56, .64), vec3(.86, .90, .95), cloud) * mix(1., mix(.38, 1., day(p, sun)), daylight);
        float cover = mix(.54, .42, smoothstep(8.5, 10.5, log2(scale))); // thinner from close by, for the lines of the map
        return vec4(c, 1.) * cloud * cover * edge * shown * mix(1., .55, exp((h - 1.) / .012));
      }`,
  });

  constructor(changed) {
    super();
    this.changed = changed;
    this.feed = new Feed('../data/clouds.json', data => this.take(data), changed);
    this.mesh.visible = false;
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

  async take({ updated, west, north, south, picture: words }) {
    const map = await image(words);
    this.later?.map.dispose();
    this.later = { time: Date.parse(updated), map, frame: [west * RAD, mercator(north), mercator(north) - mercator(south)] };
    if (!this.there) this.turn();
    this.tried = 0;
    this.check();
  }

  /** Go over to the newer picture, with the hours before it if they are here. */
  turn(steps = []) {
    const { time, map, frame } = this.later, gone = [this.newest, ...this.steps.flatMap(step => [step.map, step.flow])];
    if (this.held === this.time) this.held &&= time; // whoever looks at the newest keeps looking at it
    Object.assign(this, { time, newest: map, steps, run: 0, later: null });
    this.mesh.material.uniforms.frame.value.set(...frame);
    this.show(); // so that the globe lets go of the old ones
    for (const texture of gone) texture?.dispose();
  }

  /** Fetch the hours before the newest picture, if they are wanted and not there yet. */
  async check() {
    if (!this.wanted || !this.filming || !this.time || this.steps.length && !this.later || this.busy || this.waits || document.hidden || Date.now() - (this.tried ?? 0) < AGAIN) return;
    this.busy = true;
    const { time } = this.later ?? this, steps = [];
    let all = false;
    try {
      const answer = await fetch(new URL('../data/clouds-past.json', import.meta.url), { cache: 'no-cache', signal: AbortSignal.timeout(300000) });
      if (!answer.ok) throw new Error(`clouds before: ${answer.status}`);
      const data = await answer.json();
      if (Date.parse(data.updated) !== time) throw new Error('clouds before: not of this picture');
      for (const { time, reach, picture: words, flow } of data.steps) {
        const step = { time: Date.parse(time), reach };
        steps.push(step);
        step.map = await image(words);
        step.flow = await image(flow, RGFormat);
      }
      all = steps.length > 0;
    } catch (error) {
      console.warn(error);
    }
    this.busy = false;
    const right = (this.later ?? this).time === time;
    if (right) this.tried = Date.now();
    if (right && this.later) this.turn(all ? steps : []);
    else if (right && all) Object.assign(this, { steps, run: 0 });
    if (!right || !all) for (const { map, flow } of steps) { map?.dispose(); flow?.dispose(); }
    this.changed();
    this.check(); // a newer picture may have come meanwhile
  }

  get there() { return this.mesh.visible && this.filming && !this.paused && this.steps.length > 0; }
  get ready() { return this.there && this.led === null; }
  get times() { return [...this.steps.map(step => step.time), this.time]; }

  /** How far the radar is past the newest picture, which comes an hour or two late. The clouds are carried on until there, the way they went in the hour before it. */
  get beyond() { return this.there && this.led !== null ? Math.min(ONWARD, Math.max(0, this.led - this.time)) : 0; }

  /** Set the pictures for a moment of the film. */
  show() {
    const { uniforms: u } = this.mesh.material, steps = this.there ? this.steps : [], { back } = this.now, moment = this.now.moment + this.beyond;
    this.moment = moment;
    u.map.value = this.newest;
    u.next.value = u.flow.value = null;
    u.part.value = u.reach.value = 0;
    if (moment === this.time && !back) return;
    const i = back ? 0 : Math.max(0, steps.findLastIndex(step => step.time <= moment)), step = steps[i], after = steps[i + 1];
    u.flow.value = step.flow;
    u.next.value = back ? step.map : after?.map ?? this.newest;
    u.part.value = back || (moment - step.time) / ((after?.time ?? this.time) - step.time); // more than 1 beyond the newest
    if (back) return;
    u.map.value = step.map;
    u.reach.value = step.reach;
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
    if (this.later && !this.there) this.turn(); // nothing to wait for any more
    if (this.there && this.led !== null) this.run = this.place(Math.min(this.time, Math.max(this.led, this.steps[0].time)));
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
    if (this.paused) return 'Stands still, like the radar';
    if (!this.time || this.hidden || Date.now() - this.time > LAST) return ''; // the note of the clouds says why
    if (!this.steps.length) return this.busy || !this.tried ? 'Loading' : 'Not available right now';
    if (this.led !== null) return `In step with the radar. Estimated after ${clock(this.time)}`;
    const hours = Math.round((this.time - this.steps[0].time) / HOUR), span = hours > 1 ? `${hours} hours` : 'hour';
    return this.feed.fresh ? `The past ${span} in a loop` : `The ${span} up to ${clock(this.time)}, in a loop`;
  }

  get note() {
    if (!this.wanted || !this.time) return this.feed.note;
    if (!this.feed.fresh) return `No current picture. The last is from ${ago(this.time)}`;
    return `Seen by satellites ${ago(this.time)}${this.hidden ? '. Hidden while the weather forecast is showing' : ''}`;
  }
}
