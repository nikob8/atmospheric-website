// Anything painted over the whole globe: the black body itself, daylight, and
// later weather fields. The globe is worked out per pixel instead of from a mesh,
// so its edge stays round at every zoom and data on a latitude and longitude grid
// lands exactly where it belongs, poles included.
//
// A surface's shader is a function vec4 paint(vec3 p, float h, float edge):
//   p     the point of the Earth under this pixel (unit vector, north is +y)
//   h     how close the line of sight passes to the Earth's centre; the limb is 1
//   edge  how much of this pixel the globe covers, 0 to 1
// It returns colour already multiplied by alpha. Longitude is atan(p.x, p.z) and
// latitude is atan(p.y, length(p.xz)). order says what it is drawn over: the README lists it.

import { BufferAttribute, BufferGeometry, CustomBlending, Mesh, OneFactor, OneMinusSrcAlphaFactor, ShaderMaterial } from 'three';

const triangle = new BufferGeometry().setAttribute('position', new BufferAttribute(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0]), 3));

export function surface({ paint, uniforms = {}, order = 2 }) {
  const material = new ShaderMaterial({
    uniforms,
    vertexShader: `
      varying vec3 ray;
      void main() {
        vec3 r = vec3(position.x / projectionMatrix[0][0], position.y / projectionMatrix[1][1], -1.);
        ray = transpose(mat3(viewMatrix)) * r;
        gl_Position = vec4(position.xy, 0., 1.);
      }`,
    fragmentShader: `
      varying vec3 ray;
      ${paint}
      void main() {
        vec3 r = normalize(ray);
        float b = -dot(cameraPosition, r), far2 = dot(cameraPosition, cameraPosition);
        float h = length(cameraPosition + b * r);
        float edge = clamp((1. - h) / max(fwidth(h), 1e-7) + .5, 0., 1.);
        float t = (far2 - 1.) / (b + sqrt(max(b * b - far2 + 1., 0.)));
        gl_FragColor = paint(normalize(cameraPosition + t * r), h, edge);
      }`,
    blending: CustomBlending, blendSrc: OneFactor, blendDst: OneMinusSrcAlphaFactor,
    transparent: true, depthTest: false, depthWrite: false,
  });
  const mesh = new Mesh(triangle, material);
  mesh.frustumCulled = false;
  mesh.renderOrder = order;
  return mesh;
}

/** The black Earth and the thin line of air around it. */
export const body = () => surface({
  order: 0, uniforms: {},
  paint: `
    float grain(vec2 q) { return fract(sin(dot(q, vec2(12.9898, 78.233))) * 43758.5453) - .5; }
    vec4 paint(vec3 p, float h, float edge) {
      float air = .30 * exp((1. - h) / .011) + .055 * exp((1. - h) / .05);
      float rim = .16 * exp((h - 1.) / .010);
      vec3 c = vec3(.62, .76, .92) * mix(air, rim, edge) + grain(gl_FragCoord.xy) / 255.;
      return vec4(max(c, 0.), 1.);
    }`,
});
