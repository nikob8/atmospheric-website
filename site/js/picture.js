// Pictures of the whole Earth, once around, painted over the globe by a surface().

import { ClampToEdgeWrapping, LinearFilter, LinearMipmapLinearFilter, NoColorSpace, RedFormat, RepeatWrapping, Texture } from 'three';

/**
 * look(map, at, p): the brightness of a picture, 0 to 1. at is the place in the picture, counted from its top left
 * corner, and p is the point of the Earth. From far away it takes a smaller copy of the picture, so that small
 * things do not flicker, and from close by it rounds off the squares.
 */
export const LOOK = `
  float look(sampler2D map, vec2 at, vec3 p) {
    vec2 size = vec2(textureSize(map, 0));
    float around = max(length(dFdx(p)), length(dFdy(p))) / 6.283185307 * size.x; // of its pixels in one of the screen's
    float level = log2(max(around / max(length(p.xz), .1), 1e-6)); // not from at, which jumps where the ends meet
    if (level > 0.) return textureLod(map, at, level).r;
    vec2 q = at * size - .5, f = fract(q), i = q - f, g = 1. - f;
    vec2 w0 = g * g * g / 6., w1 = 2. / 3. - f * f * (1. - f / 2.), w3 = f * f * f / 6., w2 = 1. - w0 - w1 - w3;
    vec2 near = w0 + w1, far = w2 + w3, a = (i - .5 + w1 / near) / size, b = (i + 1.5 + w3 / far) / size;
    float soft = near.y * (near.x * textureLod(map, a, 0.).r + far.x * textureLod(map, vec2(b.x, a.y), 0.).r)
      + far.y * (near.x * textureLod(map, vec2(a.x, b.y), 0.).r + far.x * textureLod(map, b, 0.).r);
    return mix(textureLod(map, at, 0.).r, soft, min(-level, 1.));
  }`;

/** An image file as a texture that holds only its brightness, or in another format, more of its colours. */
export async function picture(blob, format = RedFormat) {
  const image = await createImageBitmap(blob, { colorSpaceConversion: 'none' });
  const map = new Texture(image);
  Object.assign(map, {
    format, colorSpace: NoColorSpace, flipY: false, unpackAlignment: 1,
    wrapS: RepeatWrapping, wrapT: ClampToEdgeWrapping, magFilter: LinearFilter, minFilter: LinearMipmapLinearFilter,
    generateMipmaps: true, needsUpdate: true,
  });
  return map;
}
