// Many small glowing dots on the globe, such as fires. Dots add up where they
// crowd together, so dense areas glow brighter.

import { BufferAttribute, BufferGeometry, CustomBlending, OneFactor, Points, ShaderMaterial } from 'three';
import { shared } from './lines.js';

/** size in CSS pixels and glow from 0 to 1 are uniforms, so that a layer can change them with the zoom. */
export function dotMaterial() {
  return new ShaderMaterial({
    uniforms: { ratio: shared.ratio, size: { value: 2 }, glow: { value: 1 } },
    vertexShader: `
      attribute float heat, age;
      uniform float size, ratio;
      varying float ink, warm;
      void main() {
        if (dot(position, cameraPosition) < 1.) { gl_Position = vec4(2., 2., 2., 1.); gl_PointSize = 1.; return; } // over the horizon
        gl_Position = projectionMatrix * viewMatrix * vec4(position, 1.);
        gl_PointSize = size * ratio * (.8 + heat);
        ink = mix(.3, 1., smoothstep(0., .4, dot(position, normalize(cameraPosition - position)))) * mix(1., .5, age);
        warm = heat;
      }`,
    fragmentShader: `
      uniform float glow;
      varying float ink, warm;
      void main() {
        float d = length(gl_PointCoord - .5) * 2.;
        vec3 color = mix(vec3(1., .30, .05), vec3(1., .62, .20), warm);
        gl_FragColor = vec4(color * ink * glow * smoothstep(1., .35, d), 1.);
      }`,
    blending: CustomBlending, blendSrc: OneFactor, blendDst: OneFactor,
    transparent: true, depthTest: false, depthWrite: false,
  });
}

/** places: x, y, z for each dot, on the unit sphere. heat and age: 0 to 1 for each. */
export function dotMesh(places, heat, age, material, order) {
  const geometry = new BufferGeometry();
  geometry.setAttribute('position', new BufferAttribute(places, 3));
  geometry.setAttribute('heat', new BufferAttribute(heat, 1));
  geometry.setAttribute('age', new BufferAttribute(age, 1));
  const mesh = new Points(geometry, material);
  mesh.frustumCulled = false;
  mesh.renderOrder = order;
  return mesh;
}
