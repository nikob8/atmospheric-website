// The lights of cities, where it is night now. The map is a year of satellite nights
// put together; tools/build_night_lights.py makes it.

import { shared } from './lines.js';
import { LOOK, picture } from './picture.js';
import { surface } from './surface.js';

export class NightLights {
  state = '';
  hidden = false; // by the weather or the radar, for the menu
  mesh = surface({
    order: .5, uniforms: { map: { value: null }, shown: { value: 0 }, sun: shared.sun, scale: shared.scale },
    paint: `
      uniform sampler2D map;
      uniform vec3 sun;
      uniform float shown, scale;
      ${LOOK}
      vec4 paint(vec3 p, float h, float edge) {
        float night = 1. - smoothstep(-.21, -.02, dot(p, sun)); // from sunset until the sky is dark
        if (night <= 0.) return vec4(0.);
        float light = look(map, vec2(atan(p.x, p.z) / 6.283185307 + .5, .5 - atan(p.y, length(p.xz)) / 3.141592654), p);
        float close = smoothstep(9., 13., log2(scale)); // from far away cities are specks, and from close by they fill the screen
        light = (1. - exp(-mix(3.2, 1.3, close) * light)) * mix(1., .75, close);
        return vec4(mix(vec3(.95, .62, .34), vec3(1., .88, .70), light) * light * night * edge * shown, 0.);
      }`,
  });

  /** small: whether this device should get the smaller map. */
  constructor(small, changed) {
    Object.assign(this, { small, changed });
    this.mesh.visible = false;
  }

  get on() { return this.wanted; }

  set on(on) {
    this.wanted = on;
    this.check();
  }

  /** Fetch the map, or try again if that failed. */
  check() { if (this.wanted && !this.state) this.load(); }

  async load() {
    this.state = 'Loading';
    try {
      const answer = await fetch(new URL(`../data/night-lights-${this.small ? 4096 : 8192}.webp`, import.meta.url), { signal: AbortSignal.timeout(60000) });
      if (!answer.ok) throw new Error(`night lights: ${answer.status}`);
      this.mesh.material.uniforms.map.value = await picture(await answer.blob());
      this.failed = false;
      this.state = 'Cities where it is night now, from a satellite map of 2024';
    } catch (error) {
      console.warn(error);
      this.state = ''; // so that check() tries again
      this.failed = true;
    }
    this.changed();
  }

  get note() {
    if (this.wanted && this.hidden) return 'Hidden under the forecast and the radar, whose colours they look like';
    return this.failed ? 'Not available right now' : this.state || 'Cities where it is night now';
  }

  /** hidden: whether the weather or the radar is over them, whose colours they would mix with. Returns true while they are fading. */
  update(dt, hidden) {
    this.hidden = hidden;
    const { shown, map } = this.mesh.material.uniforms, now = shown.value, goal = this.wanted && !hidden && map.value ? 1 : 0;
    shown.value = goal > now ? Math.min(goal, now + dt / .4) : Math.max(goal, now - dt / .4);
    this.mesh.visible = shown.value > 0;
    return shown.value !== goal;
  }
}
