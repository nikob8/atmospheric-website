// The clouds as the weather satellites see them, from NOAA's hourly pictures of the
// whole Earth: the newest one, or the last three hours as a film that goes round.
// tools/update_clouds.py makes the files, and describes them.

import { RGFormat, Vector3 } from 'three';
import { Feed, ago, clock } from './feed.js';
import { DAYLIGHT, shared } from './lines.js';
import { LOOK, picture } from './picture.js';
import { surface } from './surface.js';

const RAD = Math.PI / 180, HOUR = 3600000;
const LAST = 24 * HOUR; // an older picture is not shown at all
const PACE = 1.6, REST = 2.2, BACK = .8, START = REST + BACK; // seconds for an hour of the film, at its end, to fade back to its start, and both
const STEP = 5; // times as fast from one picture to another by hand
const AGAIN = 50000; // before another try, when the hours before did not arrive
const mercator = lat => Math.asinh(Math.tan(lat * RAD));
const image = (words, format) => picture(new Blob([Uint8Array.from(atob(words), c => c.charCodeAt(0))], { type: 'image/webp' }), format);

export class Clouds {
  hidden = false; // by the weather, for the menu
  paused = false; // by the radar, which shows how it is now: only the newest picture, and no film
  waits = true;   // with the film, while nobody would see it
  time = null;    // of the newest picture
  later = null;   // a newer one, which waits for the hours before it while a film is on the globe
  steps = [];     // the pictures before it, oldest first: { time, map, flow, reach }
  film = 0;       // seconds since it started
  held = null;    // the time at which it is stopped by hand
  mesh = surface({
    order: 1.5,
    uniforms: {
      map: { value: null }, next: { value: null }, flow: { value: null }, reach: { value: 0 }, part: { value: 0 },
      frame: { value: new Vector3() }, shown: { value: 0 }, sun: shared.sun, daylight: shared.daylight, scale: shared.scale,
    },
    paint: `
      uniform sampler2D map, next, flow; // part of the way from one picture to the next, along the flow
      uniform vec3 frame, sun; // of the frame: its west, its top, and its height on a Mercator map
      uniform float reach, part, shown, daylight, scale;
      ${DAYLIGHT}
      ${LOOK}
      vec4 paint(vec3 p, float h, float edge) {
        float up = clamp(p.y, -.99, .99), high = .5 * log((1. + up) / (1. - up));
        vec2 at = vec2((atan(p.x, p.z) - frame.x) / 6.283185307, (frame.y - high) / frame.z);
        vec2 way = part > 0. && reach > 0. ? (textureLod(flow, at, 0.).rg * 255. - 128.) * reach : vec2(0.);
        float cloud = look(map, at - part * way, p);
        if (part > 0.) cloud = mix(cloud, look(next, at + (1. - part) * way, p), smoothstep(.15, .85, part));
        vec3 c = mix(vec3(.50, .56, .64), vec3(.86, .90, .95), cloud) * mix(1., mix(.38, 1., day(p, sun)), daylight);
        float cover = mix(.54, .42, smoothstep(8.5, 10.5, log2(scale))); // thinner from close by, for the lines of the map
        return vec4(c, 1.) * cloud * cover * edge * shown * mix(1., .55, exp((h - 1.) / .012));
      }`,
  });

  constructor(changed) {
    this.changed = changed;
    this.feed = new Feed('../data/clouds.json', data => this.take(data), changed);
    this.mesh.visible = false;
    this.still = matchMedia('(prefers-reduced-motion: reduce)');
  }

  set on(on) {
    this.wanted = this.feed.on = on;
    this.check();
  }

  /** Whether to play the hours before. */
  set moving(moving) {
    this.filming = moving;
    this.film = 0;
    this.held = null;
    this.check();
  }

  async take({ updated, west, north, south, picture: words }) {
    const map = await image(words);
    this.later?.map.dispose();
    this.later = { time: Date.parse(updated), map, frame: [west * RAD, mercator(north), mercator(north) - mercator(south)] };
    if (!this.ready) this.turn();
    this.tried = 0;
    this.check();
  }

  /** Go over to the newer picture, with the hours before it if they are here. */
  turn(steps = []) {
    const { time, map, frame } = this.later, gone = [this.newest, ...this.steps.flatMap(step => [step.map, step.flow])];
    if (this.held === this.time) this.held &&= time; // whoever looks at the newest keeps looking at it
    Object.assign(this, { time, newest: map, steps, film: 0, later: null });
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
    else if (right && all) Object.assign(this, { steps, film: 0 });
    if (!right || !all) for (const { map, flow } of steps) { map?.dispose(); flow?.dispose(); }
    this.changed();
    this.check(); // a newer picture may have come meanwhile
  }

  /** Whether there is a film on the globe, running or stopped. */
  get ready() { return this.mesh.visible && this.filming && !this.paused && this.steps.length > 0; }

  /** Whether it moves, so that frames are needed even when nothing else changes. */
  get playing() { return this.ready && (this.held === null || this.film !== this.place(this.held)); }

  /** Whether nobody has stopped it. */
  get running() { return this.ready && this.held === null; }

  /** Whether it shows a time before the newest picture. */
  get behind() { return this.ready && (this.held ?? this.moment) < this.time; }

  /** Where in the film a time is, in seconds. */
  place(time) { return START + (time - this.steps[0].time) / HOUR * PACE; }

  /** Stop the film, or let it go on. */
  play(on) {
    if (!this.ready) return;
    this.film = on && this.moment === this.time ? REST : this.place(this.moment); // from the newest picture back to the start without a rest
    this.held = on ? null : this.moment;
    this.changed();
  }

  /** Stop at the next picture from the satellites, or with -1 at the one before. */
  step(by) {
    const times = [...this.steps.map(s => s.time), this.time], now = this.held ?? this.moment, near = 60000;
    const next = by > 0 ? times.find(time => time > now + near) : times.findLast(time => time < now - near);
    if (this.held === null) this.film = this.place(this.moment);
    this.held = next ?? times.at(by > 0 ? -1 : 0);
    this.changed();
  }

  /** Stop at the newest picture. */
  rest() {
    if (!this.ready) return;
    this.held = this.time;
    this.film = this.place(this.time);
    this.changed();
  }

  /** Set the pictures for a moment of the film: first it rests on the newest one, then fades back, and then plays. */
  show() {
    const { uniforms: u } = this.mesh.material, steps = this.ready ? this.steps : [], times = [...steps.map(s => s.time), this.time];
    const now = steps.length ? this.film % this.place(this.time) : 0;
    u.map.value = this.newest;
    u.next.value = u.flow.value = null;
    u.part.value = u.reach.value = 0;
    this.moment = this.time;
    if (!steps.length || now < REST) return;
    u.next.value = steps[0].map;
    u.flow.value = steps[0].flow;
    u.part.value = Math.min(1, (now - REST) / BACK);
    if (now < START) return;
    this.moment = times[0] + (now - START) / PACE * HOUR;
    const i = Math.max(0, times.findLastIndex(time => time <= this.moment)), step = steps[Math.min(i, steps.length - 1)];
    u.map.value = step.map;
    u.next.value = steps[steps.indexOf(step) + 1]?.map ?? this.newest;
    u.flow.value = step.flow;
    u.reach.value = step.reach;
    u.part.value = Math.min(1, (this.moment - step.time) / (times[steps.indexOf(step) + 1] - step.time));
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
    if (this.later && !this.ready) this.turn(); // nothing to wait for any more
    if (!this.ready) this.film = 0;
    else if (this.held === null) this.film += dt;
    else {
      this.held = Math.max(this.held, this.steps[0].time); // after a while in which a newer picture came
      const goal = this.place(this.held), left = goal - this.film, far = STEP * dt;
      this.film = !this.film || this.still.matches || Math.abs(left) <= far ? goal : this.film + Math.sign(left) * far;
    }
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
    if (!this.filming) return 'The past 3 hours in a loop';
    if (!this.wanted) return 'Switch on Clouds to see them';
    if (this.paused) return 'Waits while Radar is on, which shows only how it is now';
    if (!this.time || this.hidden || Date.now() - this.time > LAST) return ''; // the note of the clouds says why
    if (!this.steps.length) return this.busy || !this.tried ? 'Loading' : 'Not available right now';
    const hours = Math.round((this.time - this.steps[0].time) / HOUR), span = hours > 1 ? `${hours} hours` : 'hour';
    return this.feed.fresh ? `The past ${span} in a loop` : `The ${span} up to ${clock(this.time)}, in a loop`;
  }

  get note() {
    if (!this.wanted || !this.time) return this.feed.note;
    if (!this.feed.fresh) return `No current picture. The last is from ${ago(this.time)}`;
    return `Seen by satellites ${ago(this.time)}${this.hidden ? '. Hidden while the weather forecast is showing' : ''}`;
  }
}
