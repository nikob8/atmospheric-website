// Moving streaks that show which way the wind blows and how strongly. Each one
// follows the wind for a few seconds, and then starts again somewhere else.
// They live on the Earth, not on the screen, so they turn and zoom with the globe.

import {
  AddEquation, CustomBlending, DoubleSide, DynamicDrawUsage, Float32BufferAttribute, InstancedBufferGeometry, InstancedInterleavedBuffer,
  InterleavedBufferAttribute, MaxEquation, Mesh, OneFactor, OneMinusSrcAlphaFactor, ShaderMaterial,
} from 'three';
import { shared } from './lines.js';
import { toVector } from './view.js';

const MOST = 2600;   // streaks
const TRAIL = 26;    // pieces in each
const TICK = 1 / 30; // seconds between pieces
const SPEED = 4.2;   // pixels a second for each metre a second of wind
const ROOM = 330;    // square pixels of globe for each streak
const FLOATS = 8;
const LAP = .4;      // pixels that a piece goes on over the next

export class Streaks {
  places = new Float32Array(MOST * 3);
  left = new Float32Array(MOST); // ticks until it starts again
  age = new Float32Array(MOST);
  tick = 0;
  time = 0;
  pace = 1; // slower where winds are stronger, so that streaks stay about as long

  constructor(order) {
    const geometry = new InstancedBufferGeometry();
    geometry.setAttribute('position', new Float32BufferAttribute([-1, 0, 0, 1, 0, 0, -1, 1, 0, 1, 1, 0], 3));
    geometry.setIndex([0, 1, 2, 2, 1, 3]);
    this.pieces = new Float32Array(MOST * TRAIL * FLOATS);
    this.buffer = new InstancedInterleavedBuffer(this.pieces, FLOATS, 1).setUsage(DynamicDrawUsage);
    geometry.setAttribute('a', new InterleavedBufferAttribute(this.buffer, 3, 0));
    geometry.setAttribute('b', new InterleavedBufferAttribute(this.buffer, 3, 3));
    geometry.setAttribute('made', new InterleavedBufferAttribute(this.buffer, 2, 6)); // when, and how bright
    geometry.instanceCount = MOST * TRAIL;
    this.uniforms = { screen: shared.screen, ratio: shared.ratio, tick: { value: 0 }, alpha: { value: 1 }, lap: { value: LAP } };
    this.mesh = new Mesh(geometry, new ShaderMaterial({
      uniforms: this.uniforms,
      vertexShader: `
        attribute vec3 a, b;
        attribute vec2 made;
        uniform vec2 screen;
        uniform float ratio, tick, lap;
        varying float side, ink;
        void main() {
          float old = (tick - made.x) / ${TRAIL}.;
          vec3 away = normalize(cameraPosition - a);
          if (made.y <= 0. || old >= 1. || dot(a, cameraPosition) < 1. || dot(b, cameraPosition) < 1.) { gl_Position = vec4(2., 2., 2., 1.); return; }
          vec4 ca = projectionMatrix * viewMatrix * vec4(a, 1.), cb = projectionMatrix * viewMatrix * vec4(b, 1.);
          vec2 sa = ca.xy / ca.w * screen * .5, sb = cb.xy / cb.w * screen * .5, d = sb - sa;
          float l = length(d), reach = 1.1 * ratio * .5 + 1.;
          d = l > 1e-4 ? d / l : vec2(1., 0.);
          vec2 at = mix(sa, sb, position.y) + vec2(-d.y, d.x) * position.x * reach + d * (position.y * 2. - 1.) * lap;
          gl_Position = vec4(at / screen * 2., 0., 1.);
          side = position.x * reach;
          ink = made.y * (1. - old) * smoothstep(0., .3, dot(a, away));
        }`,
      fragmentShader: `
        uniform float ratio, alpha;
        varying float side, ink;
        void main() {
          gl_FragColor = vec4(.84, .91, .93, 1.) * ink * alpha * clamp(1.1 * ratio * .5 + .5 - abs(side), 0., 1.);
        }`,
      blending: CustomBlending, blendEquation: MaxEquation, blendSrc: OneFactor, blendDst: OneMinusSrcAlphaFactor, // which only `over` uses
      side: DoubleSide, transparent: true, depthTest: false, depthWrite: false,
    }));
    this.mesh.frustumCulled = false;
    this.mesh.renderOrder = order;
  }

  /**
   * Whether they mix with the colours below them, which can be bright where the wind is light, as those of the temperature are. Or else the brighter of the
   * two shows, which is calmer where streaks cross, but hides faint ones there. Pieces that mix must not lie over each other, or the streaks would look like beads.
   */
  set over(on) {
    this.mesh.material.blendEquation = on ? AddEquation : MaxEquation;
    this.uniforms.lap.value = on ? 0 : LAP;
  }

  /** Whether enough time has passed to move them on. */
  due(now) { return now - this.time >= TICK * 900; }

  /** Move on by a piece. wind(lon, lat) gives the speeds eastward and northward in metres a second, null where there is none to show, or undefined
   *  where nobody knows. */
  step(view, wind, now) {
    const { places, left, age, pieces, buffer } = this;
    this.time = now;
    this.tick++;
    const radius = view.focal / Math.sqrt(view.dist ** 2 - 1);
    const across = Math.min(view.width / 2, radius), down = Math.min(view.height / 2, radius);
    const count = Math.min(MOST, Math.round(4 * across * down * .8 / ROOM)), reach = this.pace * SPEED * TICK / view.scale;
    const start = this.tick % TRAIL * MOST * FLOATS;
    const stay = Math.min(1, view.scale / (this.scale ?? view.scale)) ** 2; // zooming out crowds them, so some start again elsewhere
    this.scale = view.scale;
    pieces.fill(0, start, start + MOST * FLOATS);
    for (let i = 0; i < count; i++) {
      const p = 3 * i, x = places[p], y = places[p + 1], z = places[p + 2];
      if (left[i]-- <= 0 || !(x || y || z) || stay < 1 && Math.random() > stay || (this.tick + i) % 8 === 0 && this.lost(view, x, y, z)) { this.start(view, i, across, down); continue; }
      const lon = Math.atan2(x, z), blowing = wind(lon, Math.asin(y));
      if (blowing === undefined) continue; // it waits there for its time to end, unseen, so that the others do not get crowded
      if (!blowing) { this.start(view, i, across, down); continue; }
      const [u, v] = blowing, level = Math.max(1e-6, Math.hypot(x, z)), sl = x / level, cl = z / level;
      let nx = x + (u * cl - v * y * sl) * reach, ny = y + v * level * reach, nz = z + (-u * sl - v * y * cl) * reach;
      const size = Math.hypot(nx, ny, nz);
      nx /= size; ny /= size; nz /= size;
      const at = start + i * FLOATS, speed = Math.hypot(u, v) * this.pace;
      pieces[at] = x; pieces[at + 1] = y; pieces[at + 2] = z;
      pieces[at + 3] = nx; pieces[at + 4] = ny; pieces[at + 5] = nz;
      pieces[at + 6] = this.tick;
      pieces[at + 7] = Math.min(1, ++age[i] / 10) * Math.min(1, .28 + speed / 22);
      places[p] = nx; places[p + 1] = ny; places[p + 2] = nz;
    }
    buffer.addUpdateRange(start, MOST * FLOATS);
    buffer.needsUpdate = true;
    this.uniforms.tick.value = this.tick;
  }

  /** Off the screen, or behind the Earth. */
  lost(view, x, y, z) {
    const [cx, cy, cz] = view.toCamera([x, y, z]), depth = view.dist - cz, k = view.focal / depth;
    return view.dist * cz < 1 || Math.abs(cx * k) > view.width / 2 + 30 || Math.abs(cy * k) > view.height / 2 + 30;
  }

  /** Somewhere on the part of the globe that shows, spread evenly over the screen. */
  start(view, i, across, down) {
    for (let tries = 0; tries < 6; tries++) {
      const place = view.unproject(view.width / 2 + (2 * Math.random() - 1) * across, view.height / 2 + (2 * Math.random() - 1) * down);
      if (!place) continue;
      this.places.set(toVector(place.lon, place.lat), 3 * i);
      this.left[i] = 30 + 90 * Math.random();
      this.age[i] = 0;
      return;
    }
    this.left[i] = 10 * Math.random();
    this.places.set([0, 0, 0], 3 * i);
  }

  /** Whole streaks at once, for a still picture. */
  still(view, wind, now) {
    this.left.fill(0);
    this.pieces.fill(0);
    for (let i = 0; i <= TRAIL; i++) this.step(view, wind, now);
    this.buffer.clearUpdateRanges();
    this.buffer.needsUpdate = true;
  }
}
