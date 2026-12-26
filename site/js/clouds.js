// The clouds now, as the weather satellites see them, from NOAA's hourly picture
// of the whole Earth. tools/update_clouds.py makes the file.

import { Vector3 } from 'three';
import { Feed, ago } from './feed.js';
import { DAYLIGHT, shared } from './lines.js';
import { LOOK, picture } from './picture.js';
import { surface } from './surface.js';

const RAD = Math.PI / 180, HOUR = 3600000;
const LAST = 24 * HOUR; // an older picture is not shown at all
const mercator = lat => Math.asinh(Math.tan(lat * RAD));

export class Clouds {
  hidden = false; // by the weather, for the menu
  time = null;
  mesh = surface({
    order: 1.5,
    uniforms: { map: { value: null }, frame: { value: new Vector3() }, shown: { value: 0 }, sun: shared.sun, daylight: shared.daylight, scale: shared.scale },
    paint: `
      uniform sampler2D map;
      uniform vec3 frame, sun; // of the frame: its west, its top, and its height on a Mercator map
      uniform float shown, daylight, scale;
      ${DAYLIGHT}
      ${LOOK}
      vec4 paint(vec3 p, float h, float edge) {
        float up = clamp(p.y, -.99, .99), high = .5 * log((1. + up) / (1. - up));
        float cloud = look(map, vec2((atan(p.x, p.z) - frame.x) / 6.283185307, (frame.y - high) / frame.z), p);
        vec3 c = mix(vec3(.50, .56, .64), vec3(.86, .90, .95), cloud) * mix(1., mix(.38, 1., day(p, sun)), daylight);
        float cover = mix(.54, .42, smoothstep(8.5, 10.5, log2(scale))); // thinner from close by, for the lines of the map
        return vec4(c, 1.) * cloud * cover * edge * shown * mix(1., .55, exp((h - 1.) / .012));
      }`,
  });

  constructor(changed) {
    this.changed = changed;
    this.feed = new Feed('../data/clouds.json', data => this.take(data), changed);
    this.mesh.visible = false;
  }

  set on(on) { this.wanted = this.feed.on = on; }

  async take({ updated, west, north, south, picture: words }) {
    const bytes = Uint8Array.from(atob(words), c => c.charCodeAt(0));
    const map = await picture(new Blob([bytes], { type: 'image/webp' })), { uniforms } = this.mesh.material;
    uniforms.map.value?.dispose();
    uniforms.map.value = map;
    uniforms.frame.value.set(west * RAD, mercator(north), mercator(north) - mercator(south));
    this.time = Date.parse(updated);
  }

  /** hidden: whether something else is over the whole globe now. Returns true while the clouds are fading. */
  update(dt, hidden) {
    this.hidden = hidden;
    const shown = this.mesh.material.uniforms.shown, now = shown.value;
    const goal = this.wanted && !hidden && this.time && Date.now() - this.time < LAST ? 1 : 0;
    shown.value = goal > now ? Math.min(goal, now + dt / .4) : Math.max(goal, now - dt / .4);
    this.mesh.visible = shown.value > 0;
    return shown.value !== goal;
  }

  /** For the menu. */
  get note() {
    if (!this.wanted || !this.time) return this.feed.note;
    if (!this.feed.fresh) return `No current picture. The last is from ${ago(this.time)}`;
    return `Seen by satellites ${ago(this.time)}${this.hidden ? '. Hidden while the weather forecast is showing' : ''}`;
  }
}
