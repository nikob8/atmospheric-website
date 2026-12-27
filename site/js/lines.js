// Thin, smooth lines on the globe. Every piece of line is a small rectangle a
// little over a pixel wide, so lines keep one weight at every zoom and screen.

import {
  AddEquation, CustomBlending, DoubleSide, Float32BufferAttribute, InstancedBufferGeometry, InstancedInterleavedBuffer,
  InterleavedBufferAttribute, MaxEquation, Mesh, OneFactor, OneMinusSrcAlphaFactor, ShaderMaterial, Sphere, Vector2, Vector3,
} from 'three';

/** Values every line shares. sun is where it is overhead; daylight is 1 while that layer is on. */
export const shared = {
  screen: { value: new Vector2(1, 1) }, ratio: { value: 1 }, scale: { value: 1 },
  sun: { value: new Vector3(0, 0, 1) }, daylight: { value: 0 },
};

/** Sun height to daylight: full from sunrise, gone at the end of twilight, 18 degrees below the horizon. */
export const DAYLIGHT = 'float day(vec3 p, vec3 sun) { return smoothstep(-.309, .03, dot(p, sun)); }';

/**
 * steady lines keep their brightness at night while the daylight layer is on. over lines hide the ones beneath them.
 * Where others cross or run together, the brighter of each part of the colours stays, so orange along blue is pink.
 */
export function lineMaterial({ color, width, dashed = false, steady = false, over = false }) {
  return new ShaderMaterial({
    uniforms: { ...shared, color: { value: new Vector3(...color) }, width: { value: width }, alpha: { value: 1 } },
    defines: { ...(dashed && { DASHED: 1 }), ...(steady && { STEADY: 1 }) },
    vertexShader: `
      attribute vec3 a, b;
      attribute vec2 along;
      uniform vec2 screen;
      uniform float width, ratio;
      varying vec3 place;
      varying float side, above, run;
      void main() {
        float ha = dot(a, cameraPosition) - 1., hb = dot(b, cameraPosition) - 1.;
        if (ha < 0. && hb < 0.) { gl_Position = vec4(2., 2., 2., 1.); return; } // over the horizon
        vec4 ca = projectionMatrix * viewMatrix * vec4(a, 1.), cb = projectionMatrix * viewMatrix * vec4(b, 1.);
        vec2 sa = ca.xy / ca.w * screen * .5, sb = cb.xy / cb.w * screen * .5, d = sb - sa;
        float l = length(d), reach = width * ratio * .5 + 1.;
        d = l > 1e-4 ? d / l : vec2(1., 0.);
        vec2 at = mix(sa, sb, position.y) + vec2(-d.y, d.x) * position.x * reach + d * (position.y * 2. - 1.) * width * ratio * .4;
        gl_Position = vec4(at / screen * 2., 0., 1.);
        place = mix(a, b, position.y);
        side = position.x * reach;
        above = mix(ha, hb, position.y);
        run = mix(along.x, along.y, position.y);
      }`,
    fragmentShader: `
      uniform vec3 color, sun;
      uniform float width, ratio, alpha, daylight, scale;
      varying vec3 place;
      varying float side, above, run;
      ${DAYLIGHT}
      void main() {
        if (above < 0.) discard;
        vec3 p = normalize(place);
        float cover = clamp(width * ratio * .5 + .5 - abs(side), 0., 1.) * alpha;
        #ifdef DASHED
          float size = 9. / exp2(floor(log2(scale))); // steady while zooming, 9 to 18 pixels
          cover *= step(fract(run / size), .5);
        #endif
        float ink = mix(.25, 1., smoothstep(0., .5, dot(p, normalize(cameraPosition - place)))); // quieter towards the edge
        #ifndef STEADY
          ink *= mix(1., mix(.38, 1., day(p, sun)), daylight);
        #endif
        gl_FragColor = vec4(color * ink * cover, cover);
      }`,
    // Keep the brighter of what is there and what is drawn: overlapping ends leave no dots.
    blending: CustomBlending, blendEquation: over ? AddEquation : MaxEquation, blendSrc: OneFactor, blendDst: over ? OneMinusSrcAlphaFactor : OneFactor,
    side: DoubleSide, transparent: true, depthTest: false, depthWrite: false,
  });
}

/** One mesh from packed pieces: [ax ay az bx by bz startAlong endAlong] each. */
export function lineMesh(pieces, bounds, material, order) {
  const geometry = new InstancedBufferGeometry();
  geometry.setAttribute('position', new Float32BufferAttribute([-1, 0, 0, 1, 0, 0, -1, 1, 0, 1, 1, 0], 3));
  geometry.setIndex([0, 1, 2, 2, 1, 3]);
  const buffer = new InstancedInterleavedBuffer(pieces, 8, 1);
  geometry.setAttribute('a', new InterleavedBufferAttribute(buffer, 3, 0));
  geometry.setAttribute('b', new InterleavedBufferAttribute(buffer, 3, 3));
  geometry.setAttribute('along', new InterleavedBufferAttribute(buffer, 2, 6));
  geometry.instanceCount = pieces.length / 8;
  geometry.boundingSphere = new Sphere(new Vector3(...bounds.center), bounds.radius);
  const mesh = new Mesh(geometry, material);
  mesh.renderOrder = order;
  return mesh;
}
