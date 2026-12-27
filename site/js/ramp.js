// Colour scales: the same colours for the globe and for the key beside it.

import { ClampToEdgeWrapping, DataTexture, LinearFilter } from 'three';

const SIZE = 512;

/** stops: [value, [red, green, blue], cover] from low to high, with cover from 0, which lets the black Earth through, to 1. */
export class Ramp {
  constructor(stops) {
    this.stops = stops;
    this.low = stops[0][0];
    this.high = stops.at(-1)[0];
    const texels = new Uint8Array(SIZE * 4);
    for (let i = 0; i < SIZE; i++) texels.set(this.at(this.low + (this.high - this.low) * i / (SIZE - 1)).map(x => Math.round(x * 255)), 4 * i);
    const map = this.map = new DataTexture(texels, SIZE, 1);
    map.minFilter = map.magFilter = LinearFilter;
    map.wrapS = map.wrapT = ClampToEdgeWrapping;
    map.needsUpdate = true;
  }

  /** Red, green and blue already multiplied by cover, then cover, all 0 to 1. */
  at(value) {
    const { stops } = this, next = Math.max(1, stops.findIndex(s => s[0] >= value));
    const [a, from, c = 1] = stops[next - 1], [b, to, d = 1] = stops[next];
    const t = Math.min(1, Math.max(0, (value - a) / (b - a))), cover = c + (d - c) * t;
    return [...from.map((x, i) => (x + (to[i] - x) * t) / 255 * cover), cover];
  }

  /** How far along the scale a value is, 0 to 1. */
  along(value) { return Math.min(1, Math.max(0, (value - this.low) / (this.high - this.low))); }

  /** As a CSS background, over black. */
  get css() {
    const shades = this.stops.map(([value]) => `rgb(${this.at(value).slice(0, 3).map(x => Math.round(x * 255)).join(' ')}) ${(100 * this.along(value)).toFixed(1)}%`);
    return `linear-gradient(to right, ${shades.join(', ')})`;
  }
}

/** Several scales as one picture for a shader, a row for each, from the top down. */
export function stack(ramps) {
  const rows = ramps.map(ramp => ramp.map.image), texels = new Uint8Array(rows[0].data.length * rows.length);
  rows.forEach((row, i) => texels.set(row.data, i * row.data.length));
  const map = new DataTexture(texels, SIZE, rows.length);
  map.minFilter = map.magFilter = LinearFilter;
  map.wrapS = map.wrapT = ClampToEdgeWrapping;
  map.needsUpdate = true;
  return map;
}
