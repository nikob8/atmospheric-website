// The weather layers: temperature and wind as colours over the globe, the wind
// also as moving streaks, and pressure as lines with its highs and lows. They all
// show the same moment of the forecast. forecast.js has the numbers.

import { Group, Vector2 } from 'three';
import { clock } from './feed.js';
import { Forecast } from './forecast.js';
import { shared } from './lines.js';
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

/** Two moments of a field, blended. Its value is smoothed between the points, so that zooming in shows no squares. */
const BLEND = `
  uniform sampler2D before, after;
  uniform vec2 size;
  uniform float mixed, shown;
  vec4 smoothed(sampler2D map, vec2 at) { // a cubic B-spline in four looks
    at = at * size - .5;
    vec2 f = fract(at), i = at - f, g = 1. - f;
    vec2 w0 = g * g * g / 6., w1 = 2. / 3. - f * f * (1. - f / 2.), w3 = f * f * f / 6., w2 = 1. - w0 - w1 - w3;
    vec2 near = w0 + w1, far = w2 + w3, a = (i - .5 + w1 / near) / size, b = (i + 1.5 + w3 / far) / size;
    return near.y * (near.x * texture2D(map, a) + far.x * texture2D(map, vec2(b.x, a.y)))
      + far.y * (near.x * texture2D(map, vec2(a.x, b.y)) + far.x * texture2D(map, b));
  }
  vec4 field(vec3 p) {
    float lon = atan(p.x, p.z), lat = atan(p.y, length(p.xz));
    vec2 at = vec2(lon / 6.283185307 + .5 / size.x, ((.5 - lat / 3.141592654) * (size.y - 1.) + .5) / size.y);
    return mix(smoothed(before, at), smoothed(after, at), mixed);
  }`;

const uniforms = more => ({
  before: { value: null }, after: { value: null }, size: { value: new Vector2(1, 1) }, mixed: { value: 1 }, shown: { value: 0 }, ...more,
});

/** A field as colours. value: GLSL that turns the field f into a number on the scale. */
const shade = (ramp, value) => surface({
  order: 2, uniforms: uniforms({ ramp: { value: ramp.map } }),
  paint: `
    uniform sampler2D ramp;
    ${BLEND}
    float grain(vec2 q) { return fract(sin(dot(q, vec2(61.917, 24.713))) * 43758.5453) - .5; }
    vec4 paint(vec3 p, float h, float edge) {
      vec4 f = field(p);
      float along = (${value} - ${ramp.low.toFixed(1)}) / ${(ramp.high - ramp.low).toFixed(1)};
      vec4 c = texture2D(ramp, vec2(clamp(along, 0., 1.), .5));
      c.rgb = max(c.rgb + grain(gl_FragCoord.xy) / 255., 0.);
      return c * edge * shown * mix(1., .55, exp((h - 1.) / .012));
    }`,
});

/** Pressure as lines every 4 hPa, with every fifth one stronger. The field is counted from 1000 hPa. */
const isobars = () => surface({
  order: 3, uniforms: uniforms({ ratio: shared.ratio }),
  paint: `
    uniform float ratio;
    ${BLEND}
    vec4 paint(vec3 p, float h, float edge) {
      float v = field(p).r / 4., n = floor(v + .5), steep = length(vec2(dFdx(v), dFdy(v)));
      float strong = mod(n, 5.) == 0. ? 1. : 0., width = mix(1.1, 1.7, strong) * ratio;
      float ink = clamp(width * .5 + .5 - abs(v - n) / max(steep, 1e-5), 0., 1.);
      ink *= smoothstep(.45, .15, steep * ratio) * smoothstep(1., .97, h) * edge; // not where they would run together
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

  /** The same with more to say, as lines for the card. */
  lines(place) {
    const { layers, forecast } = this, lines = [];
    const t = layers.temperature.on && forecast.at('temperature', place), w = layers.wind.on && forecast.at('wind', place), p = layers.pressure.on && forecast.at('pressure', place);
    if (t) lines.push(`${round(t[0])} °C (${round(t[0] * 1.8 + 32)} °F)`.replaceAll('-', '−'));
    if (w) {
      const speed = Math.hypot(...w), from = COMPASS[round(Math.atan2(-w[0], -w[1]) / RAD / 45 + 8) % 8];
      lines.push(speed < .5 ? 'No wind' : `Wind ${round(speed * KMH)} km/h (${round(speed * KNOTS)} kt, ${round(speed * MPH)} mph) from the ${from}`);
    }
    if (p) lines.push(`${round(p[0])} hPa at sea level`);
    return lines;
  }

  /** For the card: a function that describes the weather at a place, or null when no layer is on. */
  about(place, name) {
    if (!this.on || !this.lines(place).length) return null;
    return () => {
      const [title, ...lines] = this.lines(place);
      return title ? { title, lines: [...lines, name, `Forecast for ${clock(this.forecast.shown.time)}`] } : null;
    };
  }

  // Highs and lows, on the flat canvas

  visible() { return this.layers.pressure.on && !!this.forecast.pair('pressure') && this.forecast.shown.centres.length > 0; }

  paint(pen, view, taken) {
    pen.textAlign = 'center';
    const fade = this.forecast.mixed;
    for (const [lon, lat, pressure, high] of this.forecast.shown.centres) {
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
