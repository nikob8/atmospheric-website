// How the weather is drawn: the colours of each field, and lines through equal
// values. weather.js decides what shows, and forecast.js has the numbers.

import { DataTexture, Vector2 } from 'three';
import { APART, NONE } from './forecast.js';
import { DAYLIGHT, shared } from './lines.js';
import { Ramp, stack } from './ramp.js';
import { surface } from './surface.js';

// Near black at freezing: blues below it and reds above it.
export const TEMPERATURE = new Ramp([
  [-50, [122, 158, 190]], [-30, [58, 108, 164]], [-15, [30, 72, 126]], [-5, [18, 42, 76]], [0, [18, 20, 26]],
  [5, [44, 24, 24]], [15, [84, 36, 30]], [25, [122, 60, 34]], [32, [152, 92, 42]], [38, [178, 128, 62]], [45, [200, 176, 116]],
]);
// Metres a second. Light winds leave the globe black, and storms glow.
export const WIND = new Ramp([
  [0, [8, 30, 38], 0], [4, [8, 34, 42], .5], [10, [14, 66, 78]], [17.5, [30, 116, 118]], [25, [104, 166, 122]], [33, [196, 196, 112]], [45, [214, 206, 170]],
]);
// The same from 500 mb up, where the jet streams are.
export const JET = new Ramp([
  [0, [8, 30, 38], 0], [10, [8, 34, 42], .5], [22, [14, 66, 78]], [36, [30, 116, 118]], [50, [104, 166, 122]], [65, [196, 196, 112]], [90, [214, 206, 170]],
]);
// 0.00001 a second. More than 0 turns the way storms do, in either hemisphere.
export const VORTICITY = new Ramp([
  [-24, [62, 104, 150]], [-12, [30, 58, 92], .9], [-3, [16, 26, 40], .4], [0, [20, 16, 16], 0], [3, [44, 22, 14], .4], [10, [112, 46, 20], .95],
  [20, [182, 84, 26]], [32, [222, 146, 54]], [48, [238, 208, 140]],
]);

/** Precipitation in mm an hour on the scale of its file: amount() in tools/update_weather.py. And back. With another least, the same for other things. */
export const amount = (rate, least = .1) => 10 * Math.log2(1 + rate / least);
export const rate = amount => .1 * (2 ** (amount / 10) - 1);
const STEPS = [.1, .25, .5, 1, 2, 5, 10, 20, 50].map(rate => amount(rate)); // in steps, because the eye finds an edge more easily than a gradual change
const falling = (dark, middle, light) => new Ramp([
  [amount(.1), dark, .8], [amount(.25), dark], [amount(2), middle], [amount(12), light], [amount(80), light.map(x => Math.round(x + (255 - x) * .55))],
], STEPS);
// In the order of KINDS there. The middle colours stay apart for people who are colour-blind.
export const KINDS = [
  { name: 'Rain', ramp: falling([18, 54, 26], [74, 138, 58], [146, 204, 104]) },
  { name: 'Snow', ramp: falling([28, 56, 86], [94, 158, 218], [178, 218, 250]) },
  { name: 'Freezing rain', ramp: falling([74, 14, 36], [184, 34, 88], [246, 104, 150]) },
  { name: 'Ice pellets', ramp: falling([48, 28, 92], [126, 86, 208], [186, 156, 248]) },
];
const kinds = stack(KINDS.map(kind => kind.ramp));

// Dust and smoke, by the optical depth of the two together. Sand and violet stay apart for people who are colour-blind.
const HAZY = .05; // the `log` of their field in tools/update_geos.py
export const depth = haze => amount(haze, HAZY);
const veil = (...colours) => new Ramp([.05, .12, .35, 1.1, 4].map((haze, i) => [depth(haze), colours[i], [0, .7][i]]));
export const HAZE = [
  { name: 'Dust', ramp: veil([48, 32, 12], [66, 44, 18], [128, 84, 32], [196, 140, 62], [236, 204, 142]) },
  { name: 'Smoke', ramp: veil([36, 28, 60], [50, 40, 82], [92, 76, 148], [146, 130, 208], [208, 200, 242]) },
];
const veils = stack(HAZE.map(kind => kind.ramp));

// Air pollution near the ground, with the same colours for each kind. `least` is the `log` of its field in tools/update_geos.py, if
// that has one. Black is what is usual far from cities and fires. limit: the US air quality standard. under: the smallest amount to write.
const foul = (least, values) => {
  const along = least ? value => amount(value, least) : value => value;
  const colours = [[[34, 18, 50], 0], [[46, 24, 74], .75], [[94, 34, 104]], [[148, 46, 92]], [[182, 74, 64]], [[204, 126, 68]], [[228, 200, 148]]];
  return { under: least ? .1 : 1, along, ramp: new Ramp(values.map((value, i) => [along(value), ...colours[i]])) };
};
export const AIR = {
  pm25: { name: 'PM2.5', words: 'Fine particles (PM2.5)', unit: 'µg/m³', marks: [10, 35, 100, 300], limit: '35 on average over a day', ...foul(2, [5, 10, 20, 35, 80, 180, 500]) },
  ozone: { name: 'Ozone', words: 'Ozone', unit: 'ppb', marks: [50, 70, 100], limit: '70 on average over 8 hours', ...foul(0, [42, 50, 60, 70, 85, 100, 120]) },
  no2: { name: 'NO₂', words: 'Nitrogen dioxide', unit: 'ppb', marks: [1, 5, 20, 100], limit: '100 on average over an hour', ...foul(.2, [.5, 1.5, 4, 10, 25, 60, 150]) },
  so2: { name: 'SO₂', words: 'Sulfur dioxide', unit: 'ppb', marks: [1, 10, 75, 500], limit: '75 on average over an hour', ...foul(.2, [.5, 1.5, 4, 12, 35, 100, 600]) },
  co: { name: 'CO', words: 'Carbon monoxide', unit: 'ppb', marks: [150, 500, 2000], limit: '9,000 on average over 8 hours', ...foul(50, [110, 160, 260, 450, 900, 2000, 5000]) },
};

/** A scale in steps with a colour for each: [[red, green, blue], cover]. edges: where each begins, and where the last one ends. */
const stepped = (edges, colours) => {
  const middle = i => i < colours.length - 1 ? (edges[i] + edges[i + 1]) / 2 : edges[i + 1];
  return new Ramp([[edges[0], ...colours[0]], ...colours.map((colour, i) => [middle(i), ...colour])], edges.slice(0, -1));
};
// Turbulence, by the energy that passes to ever smaller eddies (EDR, see tools/update_aviation.py), on a scale of its logarithm. After the first
// step, which is hardly felt, they begin where it is light, moderate and severe for a midsize airliner: Sharman and others (2014).
export const eddies = edr => Math.log(Math.max(edr, .001));
export const TURBULENCE = {
  steps: [.15, .22, .34], names: ['Light', 'Moderate', 'Severe'],
  ramp: stepped([.1, .15, .22, .34, .5].map(eddies), [[[14, 40, 44], .7], [[34, 92, 88]], [[186, 130, 50]], [[214, 70, 56]]]),
};
// Icing, by how likely it is, on the scale of icing() there.
export const ICING = { steps: [30, 50, 70], names: ['possible', 'likely', 'very likely'], ramp: stepped([30, 50, 70, 100], [[[24, 36, 76], .85], [[54, 88, 164]], [[150, 188, 246]]]) };

const QUICK = `
  vec4 smoothed(sampler2D map, vec2 at, vec2 size) { // in four looks, each a blend of four points by the graphics card
    at -= .5;
    vec2 f = fract(at), i = at - f, g = 1. - f;
    vec2 w0 = g * g * g / 6., w1 = 2. / 3. - f * f * (1. - f / 2.), w3 = f * f * f / 6., w2 = 1. - w0 - w1 - w3;
    vec2 near = w0 + w1, far = w2 + w3, a = (i - .5 + w1 / near) / size, b = (i + 1.5 + w3 / far) / size;
    return near.y * (near.x * texture2D(map, a) + far.x * texture2D(map, vec2(b.x, a.y)))
      + far.y * (near.x * texture2D(map, vec2(a.x, b.y)) + far.x * texture2D(map, b));
  }`;
const EXACT = `
  vec4 smoothed(sampler2D map, vec2 at, vec2 size) { // point by point: the card's own blending is too coarse for lines seen from close by
    at -= .5;
    vec2 f = fract(at), g = 1. - f;
    ivec2 i = ivec2(at - f), wide = ivec2(size);
    vec4 x = vec4(g.x * g.x * g.x, 4. - f.x * f.x * (6. - 3. * f.x), 4. - g.x * g.x * (6. - 3. * g.x), f.x * f.x * f.x) / 6.;
    vec4 y = vec4(g.y * g.y * g.y, 4. - f.y * f.y * (6. - 3. * f.y), 4. - g.y * g.y * (6. - 3. * g.y), f.y * f.y * f.y) / 6.;
    vec4 sum = vec4(0.);
    for (int row = 0; row < 4; row++) for (int column = 0; column < 4; column++) {
      ivec2 point = ivec2((i.x + column - 1 + wide.x) % wide.x, clamp(i.y + row - 1, 0, wide.y - 1));
      sum += x[column] * y[row] * texelFetch(map, point, 0);
    }
    return sum;
  }`;

/**
 * Two moments of a field, blended, and smoothed between its points with a cubic B-spline, so that zooming in shows
 * no squares. Each moment is a part of the way from one map to another, and what is on them moves along: Moment in
 * forecast.js does the same. Places are longitudes and latitudes in radians. open() is 0 where the ground is higher
 * than `level` metres, unless level is 0, and beyond the latitude where a model ends, up to which it fades out. It is 1 elsewhere.
 */
const blend = smoothed => `
  uniform sampler2D before[3], after[3], ground; // the maps from and to, and how things move from the one to the other
  uniform vec2 parts, lifts, ends; // of the way, before and after, how much stronger that makes precipitation, and the latitudes where the models end
  uniform float mixed, shown, level;
  float raised; // how much stronger it is at the place that field() looked at
  ${smoothed}
  vec2 place(vec3 p) { return vec2(atan(p.x, p.z), atan(p.y, length(p.xz))); }
  vec2 point(vec2 at, vec2 size) { return vec2(at.x / 6.283185307 * size.x + .5, (.5 - at.y / 3.141592654) * (size.y - 1.) + .5); }
  vec4 look(sampler2D map, vec2 at) {
    vec2 size = vec2(textureSize(map, 0));
    return smoothed(map, point(at, size), size);
  }
  vec4 moment(sampler2D from, sampler2D to, sampler2D motion, float part, float lift, vec2 at) {
    raised = 0.;
    if (part == 0.) return look(from, at);
    vec2 way = radians(look(motion, at).rg);
    vec4 one = look(from, at - part * way), two = look(to, at + (1. - part) * way);
    raised = lift * min(1., abs(dot(two - one, vec4(255. / ${APART}.))));
    return mix(one, two, part);
  }
  vec4 field(vec2 at) {
    vec4 now = moment(after[0], after[1], after[2], parts.y, lifts.y, at);
    if (mixed == 1.) return now;
    float raisedNow = raised;
    now = mix(moment(before[0], before[1], before[2], parts.x, lifts.x, at), now, mixed);
    raised = mix(raised, raisedNow, mixed);
    return now;
  }
  float open(vec2 at) {
    vec2 inside = smoothstep(ends, ends + .05, at.yy);
    float whole = mix(inside.x, inside.y, mixed);
    if (level <= 0.) return whole;
    vec2 size = vec2(textureSize(ground, 0));
    return whole - whole * smoothstep(level - 90., level + 90., texture2D(ground, point(at, size) / size).r);
  }`;

const NOTHING = new DataTexture(new Uint8Array(4), 1, 1); // for maps that are not needed, and where nothing moves
NOTHING.needsUpdate = true;
const uniforms = more => ({
  before: { value: [NOTHING, NOTHING, NOTHING] }, after: { value: [NOTHING, NOTHING, NOTHING] }, parts: { value: new Vector2() }, lifts: { value: new Vector2() }, ends: { value: new Vector2() }, mixed: { value: 1 }, shown: { value: 0 },
  ground: { value: NOTHING }, level: { value: 0 }, ...more,
});

/** Say what to draw: a pair of moments from forecast.js, and the ground as another moment, or null where it does not matter. */
export function draw({ material: { uniforms: u } }, { before, after, mixed }, ground, level) {
  for (const [name, { from, to, motion }] of [['before', before], ['after', after]]) u[name].value = [from, to, motion].map(field => field?.map ?? NOTHING);
  u.parts.value.set(before.part, after.part);
  u.mixed.value = mixed;
  u.lifts.value.set(before.lift, after.lift);
  u.ends.value.set(before.from.south, after.from.south);
  u.ground.value = ground?.from.map ?? NOTHING;
  u.level.value = ground ? level : 0;
}

/** A field as colours, darker at night while the daylight layer is on. colour: the body of vec4 colour(vec4 f, vec3 p). */
const colours = (colour, more, helpers = '') => surface({
  order: 2, uniforms: uniforms({ sun: shared.sun, daylight: shared.daylight, ...more }),
  paint: `
    uniform vec3 sun;
    uniform float daylight;
    ${helpers}
    ${DAYLIGHT}
    ${blend(QUICK)}
    float grain(vec2 q) { return fract(sin(dot(q, vec2(61.917, 24.713))) * 43758.5453) - .5; }
    vec4 colour(vec4 f, vec3 p) { ${colour} }
    vec4 paint(vec3 p, float h, float edge) {
      vec2 at = place(p);
      vec4 c = colour(field(at), p);
      c.rgb *= mix(1., mix(.38, 1., day(p, sun)), daylight); // as much as the outlines, so that they still show
      c.rgb = max(c.rgb + grain(gl_FragCoord.xy) / 255., 0.);
      return c * edge * shown * open(at) * mix(1., .55, exp((h - 1.) / .012));
    }`,
});

/** value: GLSL that turns the field f at the point p into a number on the scale. */
export const shade = (ramp, value) => colours(`
  float along = (${value} - range.x) / (range.y - range.x);
  return texture2D(ramp, vec2(clamp(along, 0., 1.), .5));`,
{ ramp: { value: ramp.map }, range: { value: new Vector2(ramp.low, ramp.high) } }, 'uniform sampler2D ramp; uniform vec2 range;');

/** The same for a scale in steps, with their edges as sharp as the screen can show. Below the first step nothing is drawn. */
export const steps = (ramp, value) => colours(`
  float here = ${value}, across = fwidth(here);
  vec4 c = vec4(0.);
  for (float part = -.375; part < .5; part += .25) {
    float along = (here + part * across - range.x) / (range.y - range.x);
    if (along >= 0.) c += texture2D(ramp, vec2(min(along, 1.), .5));
  }
  return c / 4.;`,
{ ramp: { value: ramp.map }, range: { value: new Vector2(ramp.low, ramp.high) } }, 'uniform sampler2D ramp; uniform vec2 range;');

/** Give shade() another scale. */
export function scale({ material: { uniforms: u } }, ramp) {
  u.ramp.value = ramp.map;
  u.range.value.set(ramp.low, ramp.high);
}

/**
 * Precipitation: f holds how much there is of each kind, counted from NONE. The colours are those of the kind that there is most of. The edges, of
 * the steps, of the kinds, and to where it is dry, are as sharp as the screen can show: a pixel on one gets a part of the colour on either side.
 */
export const mixture = () => colours(`
  f = f * 255. - ${NONE}.;
  float sum = f.r + f.g + f.b + f.a, lead = range.x + (sum - range.x) * (1. + raised), across = fwidth(lead);
  vec4 most = f - max(max(f.gbar, f.barg), f.argb), kind = clamp(most / max(fwidth(most), 1e-3) + .5, 0., 1.) * step(.5, f), c = vec4(0.);
  for (float part = -.375; part < .5; part += .25) {
    float along = (lead + part * across - range.x) / (range.y - range.x);
    if (along < 0.) continue;
    along = min(along, 1.);
    c += texture2D(ramp, vec2(along, .125)) * kind.r + texture2D(ramp, vec2(along, .375)) * kind.g
      + texture2D(ramp, vec2(along, .625)) * kind.b + texture2D(ramp, vec2(along, .875)) * kind.a;
  }
  return c / (4. * max(dot(kind, vec4(1.)), 1e-3));`,
{ ramp: { value: kinds }, range: { value: new Vector2(KINDS[0].ramp.low, KINDS[0].ramp.high) } }, 'uniform sampler2D ramp; uniform vec2 range;');

/** Dust and smoke: f holds how much there is of each, on the scale of depth(). Coloured by their sum, and mixed by their shares. */
export const hazes = () => colours(`
  vec2 haze = ${HAZY} * (exp2(max(f.rg, 0.) / 10.) - 1.);
  float sum = haze.r + haze.g, along = clamp((10. * log2(1. + sum / ${HAZY}) - range.x) / (range.y - range.x), 0., 1.);
  if (along <= 0.) return vec4(0.);
  return (texture2D(ramp, vec2(along, .25)) * haze.r + texture2D(ramp, vec2(along, .75)) * haze.g) / sum;`,
{ ramp: { value: veils }, range: { value: new Vector2(HAZE[0].ramp.low, HAZE[0].ramp.high) } }, 'uniform sampler2D ramp; uniform vec2 range;');

/** Lines are drawn this little beside their value, or they would fill the flat tropics, where many points hold exactly that. */
export const NUDGE = .05;

/**
 * Lines through equal values, counted from the field's zero. apart: how far from line to line. strong: one in so many
 * stands out. split: whether they are blue up to line number `cold`, and red above it. dashed: whether they are. rim:
 * whether they get a dark edge, to stand out from colours below them. It is thin, and fades where lines are close
 * together, or it would hide those colours.
 */
export const contours = (apart, strong, { split = false, dashed = false, rim = false } = {}) => surface({
  order: 3, uniforms: uniforms({ ratio: shared.ratio, scale: shared.scale, apart: { value: apart }, strong: { value: strong }, cold: { value: 0 } }),
  paint: `
    uniform float ratio, scale, apart, strong, cold;
    // 1 on a dash and 0 between two. The line is cut where one of the coordinates of p passes a round number: the one that
    // changes the most along it. So dashes stay in their place on the Earth, about 11 to 27 pixels from one to the next.
    float dash(vec3 p, float v) {
      vec3 along = abs(dFdx(p) * dFdy(v) - dFdy(p) * dFdx(v));
      float cuts = exp2(floor(2. * log2(scale / 11.)) / 2.);
      float at = fract(cuts * (along.x > max(along.y, along.z) ? p.x : along.y > along.z ? p.y : p.z));
      return clamp((.32 - abs(at - .5)) * scale * ratio / cuts + .5, 0., 1.);
    }
    ${blend(EXACT)}
    vec4 paint(vec3 p, float h, float edge) {
      vec2 at = place(p);
      float v = (field(at).r + ${NUDGE}) / apart, n = floor(v + .5), steep = length(vec2(dFdx(v), dFdy(v)));
      float bold = mod(n, strong) == 0. ? 1. : 0., width = mix(1.1, 1.7, bold) * ratio;
      float away = abs(v - n) / max(steep, 1e-5), ink = clamp(width * .5 + .5 - away, 0., 1.);
      float whole = smoothstep(.45, .35, steep * ratio) * smoothstep(1., .97, h) * edge * open(at); // not where they would run together
      whole *= mix(.55, .95, bold) * shown${dashed ? ' * dash(p, v)' : ''};
      vec3 colour = ${split ? 'mix(vec3(.45, .68, 1.), vec3(1., .5, .42), step(cold + .5, n))' : 'vec3(.72, .62, .92)'};
      return vec4(colour * ink, ${rim ? 'max(ink, .7 * clamp(width * .5 + 1.2 * ratio - away, 0., 1.) * smoothstep(.3, .15, steep * ratio))' : 'ink'}) * whole;
    }`,
});
