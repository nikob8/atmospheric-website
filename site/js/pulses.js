// Red circles that spread from places on the globe, like rings on water, to say: look here. What is still to come is hollow in the middle,
// and what is over is only a small pale dot.

import { BufferAttribute, BufferGeometry, NormalBlending, Points, ShaderMaterial } from 'three';
import { shared } from './lines.js';

export const REACH = 28; // pixels: how far the rings spread
const EVERY = 3;         // seconds for a ring to spread. The next one starts when it is halfway

/** time, in seconds, is a uniform. Without still people see the rings move, and with it two that stay where they are. */
export function pulseMaterial(still) {
  return new ShaderMaterial({
    uniforms: { ratio: shared.ratio, time: { value: 0 } },
    defines: { ...(still && { STILL: 1 }) },
    vertexShader: `
      attribute float begin, force, stage;
      uniform float ratio;
      varying vec3 tilt;
      varying float ink, start, strong, hollow, over;
      void main() {
        if (dot(position, cameraPosition) < 1.) { gl_Position = vec4(2., 2., 2., 1.); gl_PointSize = 1.; return; } // over the horizon
        vec4 at = viewMatrix * vec4(position, 1.);
        vec3 up = mat3(viewMatrix) * position, to = normalize(-at.xyz);
        float facing = dot(up, to);
        vec2 aside = up.xy - to.xy * facing;
        tilt = vec3(length(aside) > 1e-4 ? normalize(aside) : vec2(1., 0.), max(.3, facing)); // the rings lie on the Earth, so near its edge they look narrow
        gl_Position = projectionMatrix * at;
        gl_PointSize = ${(2 * REACH + 2).toFixed(1)} * ratio;
        ink = smoothstep(0., .12, facing);
        start = begin;
        strong = force;
        hollow = float(stage == 1.);
        over = float(stage == 2.);
      }`,
    fragmentShader: `
      uniform float time, ratio;
      varying vec3 tilt;
      varying float ink, start, strong, hollow, over;
      const vec3 RED = vec3(1., .20, .16), PALE = vec3(.78, .55, .53);
      void main() {
        vec2 p = (gl_PointCoord - .5) * vec2(1., -1.) * ${(2 * REACH + 2).toFixed(1)}; // CSS pixels from the middle
        float along = dot(p, tilt.xy), onEarth = length(vec2(along / tilt.z, dot(p, vec2(-tilt.y, tilt.x)))), onScreen = length(p), soft = .75 / ratio + .25;
        float rings = 0.;
        for (int i = 0; i < 2; i++) {
          #ifdef STILL
            float t = .3 + .35 * float(i);
          #else
            float t = fract(time / ${EVERY.toFixed(1)} + start + .5 * float(i));
          #endif
          float r = mix(4., ${REACH.toFixed(1)}, t);
          rings = max(rings, (1. - smoothstep(1., 1. + soft, abs(onEarth - r))) * (1. - t * t) * smoothstep(0., .12, t));
        }
        float size = mix(mix(3.2, 4.2, hollow), 2.4, over);
        float glow = .28 * exp(-onEarth * onEarth / 60.), middle = 1. - smoothstep(size, size + soft, onScreen), edge = 1. - smoothstep(size + 1.4, size + 1.4 + soft, onScreen);
        middle *= 1. - hollow * (1. - smoothstep(2.4, 2.4 + soft, onScreen));
        float bright = max(rings * mix(.55, 1., strong), glow * strong) * (1. - over);
        // A black edge round the dot, to see it over the colours of the weather.
        float cover = max(max(bright, middle), edge * .8) * ink;
        if (cover < .004) discard;
        gl_FragColor = vec4(mix(RED, PALE, over) * max(middle, bright * (1. - edge)) / max(max(max(bright, middle), edge * .8), 1e-3), cover);
      }`,
    blending: NormalBlending, transparent: true, depthTest: false, depthWrite: false,
  });
}

/** places: { up, force, stage } for each, with up its vector on the unit sphere, force 1, or less for one that should stand out less, and stage 0 for now, 1 for what is to come and 2 for what is over. */
export function pulseMesh(places, material, order) {
  const geometry = new BufferGeometry(), put = (name, size, values) => geometry.setAttribute(name, new BufferAttribute(new Float32Array(values), size));
  put('position', 3, places.flatMap(({ up }) => up));
  put('begin', 1, places.map((_, i) => i * .382 % 1)); // not all in step
  put('force', 1, places.map(({ force }) => force));
  put('stage', 1, places.map(({ stage }) => stage));
  const mesh = new Points(geometry, material);
  mesh.frustumCulled = false;
  mesh.renderOrder = order;
  return mesh;
}
