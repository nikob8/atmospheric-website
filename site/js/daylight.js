// The sunlit side of the Earth right now, fading out through twilight.

import { DAYLIGHT, shared } from './lines.js';
import { surface } from './surface.js';
import { toVector, wrap } from './view.js';

const RAD = Math.PI / 180;

/** Where the sun is overhead, in radians, good to about a hundredth of a degree (Astronomical Almanac, low precision). */
export function overhead(date) {
  const n = date.getTime() / 86400000 + 2440587.5 - 2451545; // days since J2000
  const mean = (280.46 + .9856474 * n) * RAD, g = (357.528 + .9856003 * n) * RAD;
  const along = mean + (1.915 * Math.sin(g) + .02 * Math.sin(2 * g)) * RAD, tilt = (23.439 - 4e-7 * n) * RAD;
  const ascension = Math.atan2(Math.cos(tilt) * Math.sin(along), Math.cos(along));
  return {
    lon: wrap(ascension - ((280.46061837 + 360.98564736629 * n) % 360) * RAD),
    lat: Math.asin(Math.sin(tilt) * Math.sin(along)),
  };
}

export class Daylight {
  on = false;
  mesh = surface({
    order: 1, uniforms: { sun: shared.sun, daylight: shared.daylight },
    paint: `
      uniform vec3 sun;
      uniform float daylight;
      ${DAYLIGHT}
      float grain(vec2 q) { return fract(sin(dot(q, vec2(39.346, 11.135))) * 43758.5453) - .5; }
      vec4 paint(vec3 p, float h, float edge) {
        vec3 c = vec3(.080, .094, .112) * day(p, sun) * mix(.75, 1., max(dot(p, sun), 0.)) + grain(gl_FragCoord.xy) / 255.;
        return vec4(max(c, 0.) * edge * daylight, 0.);
      }`,
  });

  update(dt) {
    const goal = this.on ? 1 : 0, now = shared.daylight.value;
    shared.daylight.value = goal > now ? Math.min(goal, now + dt / .4) : Math.max(goal, now - dt / .4);
    this.mesh.visible = shared.daylight.value > 0;
    if (this.mesh.visible) {
      const { lon, lat } = overhead(new Date());
      shared.sun.value.set(...toVector(lon, lat));
    }
    return shared.daylight.value !== goal;
  }
}
