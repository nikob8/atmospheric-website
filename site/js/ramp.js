// Colour scales: the same colours for the globe and for the key beside it.

import { ClampToEdgeWrapping, DataTexture, LinearFilter, NearestFilter } from 'three';

const SIZE = 512;

/**
 * stops: [value, [red, green, blue], cover] from low to high, with cover from 0, which lets the black Earth through, to 1.
 * steps: for a scale in steps, the value where each begins, the first of them the lowest stop. A step has one colour, that of its middle, and the last one the highest.
 */
export class Ramp {
  constructor(stops, steps = null) {
    this.stops = stops;
    this.steps = steps;
    this.low = stops[0][0];
    this.high = stops.at(-1)[0];
    const texels = new Uint8Array(SIZE * 4);
    for (let i = 0; i < SIZE; i++) texels.set(this.at(this.low + (this.high - this.low) * i / (SIZE - 1)).map(x => Math.round(x * 255)), 4 * i);
    const map = this.map = new DataTexture(texels, SIZE, 1);
    map.minFilter = map.magFilter = steps ? NearestFilter : LinearFilter; // steps keep their edges
    map.wrapS = map.wrapT = ClampToEdgeWrapping;
    map.needsUpdate = true;
  }

  /** Red, green and blue already multiplied by cover, then cover, all 0 to 1. */
  at(value) {
    const { stops, steps } = this;
    if (steps) {
      const step = Math.max(0, steps.findLastIndex(start => start <= value));
      value = step < steps.length - 1 ? (steps[step] + steps[step + 1]) / 2 : this.high;
    }
    const next = Math.max(1, stops.findIndex(s => s[0] >= value));
    const [a, from, c = 1] = stops[next - 1], [b, to, d = 1] = stops[next];
    const t = Math.min(1, Math.max(0, (value - a) / (b - a))), cover = c + (d - c) * t;
    return [...from.map((x, i) => (x + (to[i] - x) * t) / 255 * cover), cover];
  }

  /** How far along the scale a value is, 0 to 1. */
  along(value) { return Math.min(1, Math.max(0, (value - this.low) / (this.high - this.low))); }

  /** As a CSS background, over black. */
  get css() {
    const { steps, high } = this, shade = (value, place = value) => `rgb(${this.at(value).slice(0, 3).map(x => Math.round(x * 255)).join(' ')}) ${(100 * this.along(place)).toFixed(1)}%`;
    const shades = steps ? steps.flatMap((start, i) => [shade(start), shade(start, steps[i + 1] ?? high)]) : this.stops.map(([value]) => shade(value));
    return `linear-gradient(to right, ${shades.join(', ')})`;
  }
}

/** Several scales as one picture for a shader, a row for each, from the top down. */
export function stack(ramps) {
  const rows = ramps.map(ramp => ramp.map.image), texels = new Uint8Array(rows[0].data.length * rows.length);
  rows.forEach((row, i) => texels.set(row.data, i * row.data.length));
  const map = new DataTexture(texels, SIZE, rows.length);
  map.minFilter = map.magFilter = ramps[0].steps ? NearestFilter : LinearFilter; // steps keep their edges
  map.wrapS = map.wrapT = ClampToEdgeWrapping;
  map.needsUpdate = true;
  return map;
}
