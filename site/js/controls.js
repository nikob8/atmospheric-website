// Mouse, touch and keyboard. Dragging and zooming hold on to the place under
// the pointer; letting go of a drag lets the globe glide to a stop.

import { MIN_DIST, View, clamp, wrap } from './view.js';

const GRIP = .3;         // nearer the edge than this, hold on by distance moved, not by place
const GLIDE = .42;       // seconds for a glide to lose most of its speed
const EASE = .085;       // the same for zooming
const SPIN = 2.5 * Math.PI / 180; // radians a second
const WAYS = { w: [0, 1], a: [-1, 0], s: [0, -1], d: [1, 0] }; // the keys that turn the globe: to the east, and to the north

/** The letter of a key. On a Cyrillic or Greek keyboard, the Latin one of the same key. */
export const letterOf = ({ key = '', code = '' }) => (/^(?!\p{Script=Latin})\p{L}$/u.test(key) ? code.replace('Key', '') : key).toLowerCase();

export class Controls {
  spinning = false;

  /**
   * changed() asks for a new frame; touched() says the person has taken over; pointed() reports the
   * pointer; tapped() reports a click or tap that did not move the globe.
   */
  constructor(element, view, { changed, touched, pointed, tapped }) {
    Object.assign(this, { element, view, changed, touched, pointed, tapped });
    this.still = matchMedia('(prefers-reduced-motion: reduce)');
    this.pointers = new Map();
    this.track = [];
    this.keys = new Map(); // those of WAYS that are down
    this.glide = this.zooming = this.flight = null;

    const on = (type, fn, options) => element.addEventListener(type, fn, options);
    on('pointerdown', e => this.down(e));
    on('pointermove', e => this.move(e));
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) on(type, e => this.up(e));
    on('pointerleave', e => { if (!this.pointers.size && e.pointerType === 'mouse') pointed(null); });
    on('wheel', e => this.wheel(e), { passive: false });
    on('dblclick', e => this.zoomBy(2.4, ...this.at(e)));
    addEventListener('keydown', e => this.key(e)); // from anywhere on the page
    addEventListener('keyup', e => this.keys.delete(e.code));
    addEventListener('blur', () => this.keys.clear()); // another window gets to know when they go up
    on('contextmenu', e => e.preventDefault());
    let pinched = 1; // Safari on a Mac reports a trackpad pinch this way
    on('gesturestart', e => { e.preventDefault(); pinched = 1; });
    on('gesturechange', e => {
      e.preventDefault();
      if (!this.pointers.size) this.zoomBy(e.scale / pinched, ...this.at(e));
      pinched = e.scale;
    });
  }

  at(e) {
    const box = this.element.getBoundingClientRect();
    return [e.clientX - box.left, e.clientY - box.top];
  }

  take() {
    this.glide = this.zooming = this.flight = null;
    this.spinning = false;
    this.touched();
  }

  // Dragging and pinching

  down(e) {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    if (this.pointers.size === 2) return;
    this.element.setPointerCapture(e.pointerId);
    this.pointers.set(e.pointerId, this.at(e));
    this.tap = this.pointers.size === 1 && { at: this.at(e), time: e.timeStamp };
    this.take();
    this.grab();
    this.element.classList.add('dragging');
    this.pointed(this.at(e));
  }

  /** Remember what the fingers are holding. */
  grab() {
    const [a, b] = [...this.pointers.values()];
    this.track = [];
    if (!a) { this.hold = null; return; }
    const x = b ? (a[0] + b[0]) / 2 : a[0], y = b ? (a[1] + b[1]) / 2 : a[1];
    const place = this.view.unproject(x, y);
    this.hold = {
      x, y, place: place && place.facing > GRIP ? place : null,
      way: place && Math.cos(place.lon - this.view.lon) < 0 ? -1 : 1, // beyond the pole, right turns the globe the other way
      spread: b ? Math.max(20, Math.hypot(a[0] - b[0], a[1] - b[1])) : 0, height: this.view.dist - 1,
    };
  }

  /**
   * Whether a place can stay under the pointer, at v, without the globe whipping round. Let go sooner
   * when backing away, and when only a big turn would bring a place so near a pole that far across.
   */
  holds(place, v, away) {
    return place && v && v.facing > (away > 0 ? .8 : GRIP) && (away < 0 || Math.abs(v[0]) < .8 * Math.cos(place.lat));
  }

  move(e) {
    const p = this.at(e);
    if (!this.pointers.has(e.pointerId)) {
      if (e.pointerType === 'mouse') this.pointed(p);
      return;
    }
    this.pointers.set(e.pointerId, p);
    const [a, b] = [...this.pointers.values()], { view, hold } = this;
    const x = b ? (a[0] + b[0]) / 2 : a[0], y = b ? (a[1] + b[1]) / 2 : a[1];
    const dist = b ? 1 + hold.height * hold.spread / Math.max(20, Math.hypot(a[0] - b[0], a[1] - b[1])) : view.dist;

    const under = view.hit(x, y, clamp(dist, MIN_DIST, view.maxDist));
    if (this.holds(hold.place, under, dist - view.dist)) {
      view.pin(hold.place, x, y, dist);
    } else {
      // Off the globe or at its edge: turn by the distance moved.
      const k = 1 / view.scale;
      view.set(view.lon - hold.way * (x - hold.x) * k / Math.max(.25, Math.cos(view.lat)), view.lat + (y - hold.y) * k, dist);
      const place = view.unproject(x, y);
      hold.place = place && place.facing > GRIP ? place : null;
    }
    hold.x = x;
    hold.y = y;
    if (!b) this.track.push([e.timeStamp, view.lon, view.lat, x, y]);
    this.pointed(b ? null : p);
    this.changed();
  }

  up(e) {
    if (!this.pointers.delete(e.pointerId)) return;
    if (this.pointers.size) { this.grab(); return; } // one finger of two is still down
    this.element.classList.remove('dragging');
    this.hold = null;
    const p = this.at(e), { tap } = this;
    if (e.type === 'pointerup' && tap && e.timeStamp - tap.time < 500 && Math.hypot(p[0] - tap.at[0], p[1] - tap.at[1]) < 6) this.tapped(p);
    const recent = this.track.filter(t => e.timeStamp - t[0] < 120), first = recent[0], last = recent.at(-1);
    this.track = [];
    if (e.type !== 'pointerup' || !first || last[0] - first[0] < 12 || this.still.matches) return;
    const { view } = this, s = (e.timeStamp - first[0]) / 1000;
    // Near a pole a place turns much faster than the pointer moves, so glide no faster than the pointer did.
    const limit = Math.min(1.5 * view.width, Math.hypot(last[3] - first[3], last[4] - first[4]) / s) / view.scale;
    const across = limit / Math.max(.25, Math.cos(view.lat));
    this.glide = {
      lon: clamp(wrap(last[1] - first[1]) / s, -across, across),
      lat: clamp((last[2] - first[2]) / s, -limit, limit),
    };
    this.changed();
  }

  // Zooming

  wheel(e) {
    e.preventDefault();
    const unit = e.deltaMode === 1 ? 32 : e.deltaMode === 2 ? 400 : 1;
    const delta = clamp(e.deltaY * unit, -240, 240) * (e.ctrlKey ? .01 : .0022); // ctrlKey: a trackpad pinch
    if (delta) this.zoomBy(Math.exp(-delta), ...this.at(e));
  }

  /** Zoom by a factor around a screen position, or around the middle. */
  zoomBy(factor, x, y) {
    const { view } = this;
    const from = this.zooming?.height ?? view.dist - 1, over = factor > 1 && this.zooming?.over;
    this.take();
    const place = x === undefined ? null : view.unproject(x, y);
    this.zooming = {
      height: clamp(from / factor, MIN_DIST - 1, view.maxDist - 1),
      place: place && place.facing > GRIP ? place : null, x, y, over,
    };
    if (this.still.matches) this.step(10);
    this.changed();
  }

  /** Travel to a place over about a second, or longer to the other side of the Earth, so that the eye can follow. */
  flyTo(lon, lat, dist) {
    const { view } = this, turn = wrap(lon - view.lon), far = Math.hypot(turn * Math.cos((lat + view.lat) / 2), lat - view.lat);
    this.take();
    if (this.still.matches) view.set(lon, lat, dist);
    else this.flight = { t: 0, time: Math.max(dist === view.dist ? .35 : .9, .5 * far), from: { ...view }, turn, lat, dist };
    this.changed();
  }

  /** Travel until a place is at a point of the screen. */
  bring(place, x, y, dist = this.view.dist) {
    const to = Object.assign(new View(), this.view);
    to.set(place.lon, place.lat, dist);
    to.pin(place, x, y);
    this.flyTo(to.lon, to.lat, to.dist);
  }

  // Keys

  /** How far a tap on a key turns the globe, in radians: less from close by. */
  get stride() {
    const { view } = this, lat = Math.min(.35, .18 * Math.min(view.width, view.height) / view.scale);
    return { lon: lat / Math.max(.25, Math.cos(view.lat)), lat };
  }

  /** How fast the keys that are down turn it, in radians a second. */
  get pull() {
    const { lon, lat } = this.stride, ways = this.pointers.size || this.flight ? [] : [...this.keys.values()];
    return { lon: ways.reduce((sum, [x]) => sum + x, 0) * lon / GLIDE, lat: ways.reduce((sum, [, y]) => sum + y, 0) * lat / GLIDE };
  }

  /** A key of WAYS goes down, or again because it is held. Browsers do not say that for every letter, so step() goes on turning until it goes up. */
  push(code, [x, y], again) {
    const { view, glide, zooming, stride } = this;
    if (this.still.matches) {
      const k = again ? .1 : 1;
      this.take();
      view.set(view.lon + x * stride.lon * k, view.lat + y * stride.lat * k);
    } else {
      if (again) return;
      this.take();
      this.keys.set(code, [x, y]);
      this.glide = { lon: (glide?.lon ?? 0) + x * stride.lon / GLIDE, lat: (glide?.lat ?? 0) + y * stride.lat / GLIDE }; // quick taps add up
      this.zooming = zooming && { ...zooming, place: null, over: null };
    }
    this.changed();
  }

  key(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) { this.keys.clear(); return; } // a Mac does not say that a letter goes up while Cmd is down
    const way = !e.shiftKey && WAYS[letterOf(e)];
    if (way) { this.push(e.code, way, e.repeat); return; }
    const { view } = this, action = {
      '+': () => this.zoomBy(1.7), '=': () => this.zoomBy(1.7), '-': () => this.zoomBy(1 / 1.7), _: () => this.zoomBy(1 / 1.7),
      0: () => this.home(),
      Enter: () => this.tapped([view.width / 2, view.height / 2]),
    }[e.key];
    if (!action || e.key === 'Enter' && e.target !== this.element && e.target !== document.body) return; // it presses buttons and opens links
    e.preventDefault();
    action();
  }

  /** The whole globe again, at the same longitude. */
  home() { this.flyTo(this.view.lon, 20 * Math.PI / 180, this.view.fitDist); }

  // One frame of whatever is moving. Returns true while something still is.

  step(dt) {
    const { view } = this;
    if (this.zooming) {
      const z = this.zooming, now = view.dist - 1;
      let height = now * (z.height / now) ** (1 - Math.exp(-dt / EASE));
      if (Math.abs(Math.log(height / z.height)) < .002) { height = z.height; if (!z.over) this.zooming = null; }
      if (z.over) {
        const k = 1 - Math.exp(-dt / .25), left = wrap(z.over.lon - view.lon);
        view.set(view.lon + left * k, view.lat + (z.over.lat - view.lat) * k, 1 + height);
        if (Math.hypot(left, z.over.lat - view.lat) * view.scale < 1) this.zooming = height === z.height ? null : { ...z, over: null, place: null };
        return !!this.zooming;
      }
      const under = z.place && view.hit(z.x, z.y, 1 + height);
      if (this.holds(z.place, under, height - now)) {
        view.pin(z.place, z.x, z.y, 1 + height);
        // North is always up, so a place beyond the pole cannot stay under the pointer for ever: turn round to it.
        if (height < now && Math.abs(view.lat) === Math.PI / 2) this.zooming = { ...z, over: z.place };
      }
      else { z.place = null; view.set(view.lon, view.lat, 1 + height); }
    }
    if (this.keys.size) this.glide ??= { lon: 0, lat: 0 };
    if (this.glide) { // it loses its speed, or comes to that of the keys
      const g = this.glide, { lon, lat } = this.pull, fade = Math.exp(-dt / GLIDE), travel = GLIDE * (1 - fade);
      view.set(view.lon + lon * dt + (g.lon - lon) * travel, view.lat + lat * dt + (g.lat - lat) * travel);
      g.lon = lon + (g.lon - lon) * fade;
      g.lat = lat + (g.lat - lat) * fade;
      if (!this.keys.size && Math.hypot(g.lon, g.lat) * view.scale < 4) this.glide = null; // under 4 pixels a second
    }
    if (this.flight) {
      const f = this.flight;
      f.t = Math.min(1, f.t + dt / f.time);
      const s = f.t * f.t * (3 - 2 * f.t);
      const dist = 1 + (f.from.dist - 1) * ((f.dist - 1) / (f.from.dist - 1)) ** s;
      const m = Math.abs(f.dist - f.from.dist) < 1e-6 ? s : (dist - f.from.dist) / (f.dist - f.from.dist); // turn as fast as we rise
      view.set(f.from.lon + f.turn * m, f.from.lat + (f.lat - f.from.lat) * m, dist);
      if (f.t === 1) this.flight = null;
    }
    if (this.spinning) view.set(view.lon - SPIN * dt, view.lat);
    return !!(this.zooming || this.glide || this.flight || this.spinning);
  }
}
