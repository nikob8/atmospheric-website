// The weather layers: temperature and wind as colours over the globe, the wind
// also as moving streaks, and pressure as lines with its highs and lows. They all
// show the same moment of the forecast. forecast.js has the numbers.

import { Group, Vector2 } from 'three';
import { clock } from './feed.js';
import { Forecast } from './forecast.js';
import { DAYLIGHT, shared } from './lines.js';
import { FONT, overlaps, write } from './overlay.js';
import { Ramp } from './ramp.js';
import { Streaks } from './streaks.js';
import { surface } from './surface.js';

const RAD = Math.PI / 180;
const KMH = 3.6, KNOTS = 1.94384, MPH = 2.23694;

// Near black at freezing: blues below it and reds above it.
const TEMPERATURE = new Ramp([
  [-50, [122, 158, 190]], [-30, [58, 108, 164]], [-15, [30, 72, 126]], [-5, [18, 42, 76]], [0, [18, 20, 26]],
  [5, [44, 24, 24]], [15, [84, 36, 30]], [25, [122, 60, 34]], [32, [152, 92, 42]], [38, [178, 128, 62]], [45, [200, 176, 116]],
]);
// Metres a second. Light winds leave the globe black, and storms glow.
const WIND = new Ramp([
  [0, [8, 30, 38], 0], [4, [8, 34, 42], .5], [10, [14, 66, 78]], [17.5, [30, 116, 118]], [25, [104, 166, 122]], [33, [196, 196, 112]], [45, [214, 206, 170]],
]);

const QUICK = `
  vec4 smoothed(sampler2D map, vec2 at) { // in four looks, each a blend of four points by the graphics card
    at = at * size - .5;
    vec2 f = fract(at), i = at - f, g = 1. - f;
    vec2 w0 = g * g * g / 6., w1 = 2. / 3. - f * f * (1. - f / 2.), w3 = f * f * f / 6., w2 = 1. - w0 - w1 - w3;
    vec2 near = w0 + w1, far = w2 + w3, a = (i - .5 + w1 / near) / size, b = (i + 1.5 + w3 / far) / size;
    return near.y * (near.x * texture2D(map, a) + far.x * texture2D(map, vec2(b.x, a.y)))
      + far.y * (near.x * texture2D(map, vec2(a.x, b.y)) + far.x * texture2D(map, b));
  }`;
const EXACT = `
  vec4 smoothed(sampler2D map, vec2 at) { // point by point: the card's own blending is too coarse for lines seen from close by
    at = at * size - .5;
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

/** Two moments of a field, blended, and smoothed between its points with a cubic B-spline, so that zooming in shows no squares. */
const blend = smoothed => `
  uniform sampler2D before, after;
  uniform vec2 size;
  uniform float mixed, shown;
  ${smoothed}
  vec4 field(vec3 p) {
    float lon = atan(p.x, p.z), lat = atan(p.y, length(p.xz));
    vec2 at = vec2(lon / 6.283185307 + .5 / size.x, ((.5 - lat / 3.141592654) * (size.y - 1.) + .5) / size.y);
    vec4 now = smoothed(after, at);
    return mixed < 1. ? mix(smoothed(before, at), now, mixed) : now;
  }`;

const uniforms = more => ({
  before: { value: null }, after: { value: null }, size: { value: new Vector2(1, 1) }, mixed: { value: 1 }, shown: { value: 0 }, ...more,
});

/** A field as colours, darker at night while the daylight layer is on. value: GLSL that turns the field f into a number on the scale. */
const shade = (ramp, value) => surface({
  order: 2, uniforms: uniforms({ ramp: { value: ramp.map }, sun: shared.sun, daylight: shared.daylight }),
  paint: `
    uniform sampler2D ramp;
    uniform vec3 sun;
    uniform float daylight;
    ${DAYLIGHT}
    ${blend(QUICK)}
    float grain(vec2 q) { return fract(sin(dot(q, vec2(61.917, 24.713))) * 43758.5453) - .5; }
    vec4 paint(vec3 p, float h, float edge) {
      vec4 f = field(p);
      float along = (${value} - ${ramp.low.toFixed(1)}) / ${(ramp.high - ramp.low).toFixed(1)};
      vec4 c = texture2D(ramp, vec2(clamp(along, 0., 1.), .5));
      c.rgb *= mix(1., mix(.38, 1., day(p, sun)), daylight); // as much as the outlines, so that they still show
      c.rgb = max(c.rgb + grain(gl_FragCoord.xy) / 255., 0.);
      return c * edge * shown * mix(1., .55, exp((h - 1.) / .012));
    }`,
});

/** Pressure as lines every 4 hPa, with every fifth one stronger. The field is counted from 1000 hPa. */
const isobars = () => surface({
  order: 3, uniforms: uniforms({ ratio: shared.ratio }),
  paint: `
    uniform float ratio;
    ${blend(EXACT)}
    vec4 paint(vec3 p, float h, float edge) {
      float v = field(p).r / 4., n = floor(v + .5), steep = length(vec2(dFdx(v), dFdy(v)));
      float strong = mod(n, 5.) == 0. ? 1. : 0., width = mix(1.1, 1.7, strong) * ratio;
      float ink = clamp(width * .5 + .5 - abs(v - n) / max(steep, 1e-5), 0., 1.);
      ink *= smoothstep(.45, .35, steep * ratio) * smoothstep(1., .97, h) * edge; // not where they would run together
      ink *= mix(.55, .95, strong) * shown;
      return vec4(vec3(.72, .62, .92) * ink, ink);
    }`,
});

const COMPASS = ['north', 'northeast', 'east', 'southeast', 'south', 'southwest', 'west', 'northwest'];
const round = x => Math.round(x) || 0; // never minus zero

export class Weather {
  group = new Group();

  /** changed() asks for a new frame; turned() says that the weather at a place may be another now. */
  constructor(changed, turned) {
    this.forecast = new Forecast(changed, turned);
    this.streaks = new Streaks(4);
    this.calm = matchMedia('(prefers-reduced-motion: reduce)');
    this.layers = {
      temperature: { on: false, meshes: [shade(TEMPERATURE, 'f.r')] },
      wind: { on: false, meshes: [shade(WIND, 'length(f.rg)')] },
      pressure: { on: false, meshes: [isobars()] },
    };
    for (const layer of Object.values(this.layers)) for (const mesh of layer.meshes) { mesh.visible = false; this.group.add(mesh); }
    this.streaks.mesh.visible = false;
    this.group.add(this.streaks.mesh);
  }

  set(kind, on) {
    this.layers[kind].on = on;
    this.forecast.want(kind, on);
  }

  get on() { return Object.values(this.layers).some(l => l.on); }

  /** Whether something moves by itself, so that frames are needed even when nothing else changes. */
  get blowing() { return this.streaks.mesh.visible && !this.calm.matches; }

  /** Called before each frame. moving: whether the view is. Returns true while something is fading. */
  update(view, dt, now, moving) {
    let fading = this.forecast.update(dt);
    for (const [kind, layer] of Object.entries(this.layers)) {
      const pair = layer.on ? this.forecast.pair(kind) : null;
      for (const { uniforms: u } of layer.meshes.map(m => m.material)) {
        const goal = pair ? 1 : 0;
        u.shown.value = pair ? Math.min(1, u.shown.value + dt / .3) : 0;
        if (u.shown.value !== goal) fading = true;
        if (!pair) continue;
        u.before.value = pair.before.map;
        u.after.value = pair.after.map;
        u.size.value.set(pair.after.width, pair.after.height);
        u.mixed.value = pair.mixed;
      }
      for (const mesh of layer.meshes) mesh.visible = !!pair;
    }
    const wind = this.layers.wind.on ? this.forecast.pair('wind') : null, { mesh, uniforms: u } = this.streaks;
    mesh.visible = !!wind;
    if (wind) {
      u.alpha.value = this.layers.wind.meshes[0].material.uniforms.shown.value;
      const speeds = [0, 0], { before, after, mixed } = wind;
      const at = (lon, lat) => {
        for (const part of [0, 1]) speeds[part] = mixed === 1 ? after.at(lon, lat, part) : before.at(lon, lat, part) * (1 - mixed) + after.at(lon, lat, part) * mixed;
        return speeds;
      };
      if (!this.calm.matches) { if (this.streaks.due(now)) this.streaks.step(view, at, now); }
      else if (!moving && !fading) {
        const key = JSON.stringify([view.lon, view.lat, view.dist, view.width, view.height, this.forecast.shown.name]);
        if (key !== this.still) this.streaks.still(view, at, now);
        this.still = key;
      }
    } else this.still = null;
    return fading;
  }

  // Words

  /** What the colours mean, for the key: { css, unit, marks: [{ at, text }], value(place) }. Or null. */
  get key() {
    const marks = (ramp, values, k = 1) => values.map(v => ({ at: ramp.along(v / k), text: `${v}`.replace('-', '−') }));
    if (this.layers.temperature.on) return { css: TEMPERATURE.css, unit: '°C', marks: marks(TEMPERATURE, [-40, -20, 0, 20, 40]) };
    if (this.layers.wind.on) return { css: WIND.css, unit: 'km/h', marks: marks(WIND, [0, 40, 80, 120, 160], KMH) };
    return null;
  }

  /** The values of the layers that are on, at a place, for the line under the pointer. */
  read(place) {
    const { layers, forecast } = this, words = [];
    const t = layers.temperature.on && forecast.at('temperature', place), w = layers.wind.on && forecast.at('wind', place), p = layers.pressure.on && forecast.at('pressure', place);
    if (t) words.push(`${round(t[0])} °C`.replace('-', '−'));
    if (w) words.push(`${round(Math.hypot(...w) * KMH)} km/h`);
    if (p) words.push(`${round(p[0])} hPa`);
    return words.join(', ');
  }

  /** The same with more to say, for the card: pairs of the main words and the rest. */
  words(place) {
    const { layers, forecast } = this, words = [];
    const t = layers.temperature.on && forecast.at('temperature', place), w = layers.wind.on && forecast.at('wind', place), p = layers.pressure.on && forecast.at('pressure', place);
    if (t) words.push([`${round(t[0])} °C (${round(t[0] * 1.8 + 32)} °F)`.replaceAll('-', '−'), '']);
    if (w) {
      const speed = Math.hypot(...w), from = COMPASS[round(Math.atan2(-w[0], -w[1]) / RAD / 45 + 8) % 8];
      words.push(speed < .5 ? ['No wind', ''] : [`Wind ${round(speed * KMH)} km/h`, `from the ${from} (${round(speed * KNOTS)} kt, ${round(speed * MPH)} mph)`]);
    }
    if (p) words.push([`${round(p[0])} hPa at sea level`, '']);
    return words;
  }

  /** The weather at a place as lines, to add to a card about something else there. */
  lines(place) {
    const words = this.words(place).map(([main, rest]) => `${main} ${rest}`.trim());
    return words.length ? [...words, this.when] : [];
  }

  /** The card about the weather at a place, or null when there is none. name: how to call the place. */
  about(place, name) {
    const [first, ...others] = this.words(place);
    if (!first) return null;
    const [title, rest] = first;
    return { title, lines: [rest.replace(/^f/, 'F'), ...others.map(pair => pair.join(' ').trim()), name, this.when].filter(Boolean) };
  }

  get when() { return `Forecast for ${clock(this.forecast.shown.time)}`; }

  // Highs and lows, on the flat canvas

  visible() { return this.layers.pressure.on && !!this.forecast.pair('pressure') && this.forecast.shown.centres.length > 0; }

  /** While one time turns into another, a high or low moves to where it goes next. Those that come or go fade. */
  centres() {
    const { before, shown, mixed } = this.forecast, gone = mixed < 1 && before?.centres ? [...before.centres] : [];
    const turn = lon => (lon + 540) % 360 - 180, away = (a, b) => Math.hypot(turn(a[0] - b[0]) * Math.cos(a[1] * RAD), a[1] - b[1]);
    const now = shown.centres.map(to => {
      const [lon, lat, pressure, high] = to;
      const from = gone.filter(c => c[3] === high && away(c, to) < 4).sort((a, b) => away(a, to) - away(b, to))[0];
      if (!from) return { lon, lat, pressure, high, fade: mixed };
      gone.splice(gone.indexOf(from), 1);
      const left = 1 - mixed;
      return { lon: lon + turn(from[0] - lon) * left, lat: lat + (from[1] - lat) * left, pressure: Math.round(pressure + (from[2] - pressure) * left), high, fade: 1 };
    });
    return [...now, ...gone.map(([lon, lat, pressure, high]) => ({ lon, lat, pressure, high, fade: 1 - mixed }))];
  }

  paint(pen, view, taken) {
    pen.textAlign = 'center';
    for (const { lon, lat, pressure, high, fade } of this.centres()) {
      const at = view.project(lon * RAD, lat * RAD);
      if (at.facing < .15) continue;
      const box = [at.x - 17, at.y - 15, at.x + 17, at.y + 21];
      if (box[2] < 0 || box[0] > view.width || box[3] < 0 || box[1] > view.height || overlaps(box, taken)) continue;
      taken.push(box);
      pen.globalAlpha = Math.min(1, (at.facing - .15) / .25) * fade;
      pen.font = FONT(20);
      write(pen, high ? 'H' : 'L', at.x, at.y - 4, '#d9c8ff');
      pen.font = FONT(13);
      write(pen, `${pressure}`, at.x, at.y + 13, '#a99bc9');
    }
  }
}
