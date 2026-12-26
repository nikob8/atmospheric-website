// Names of countries and US states. They appear once you zoom in, the largest
// first, and never overlap each other.

import { FONT, overlaps, write } from './overlay.js';

const RAD = Math.PI / 180, SIZE = 14, LEADING = 15;

/** One line, or two of similar length for a long name. */
function split(name) {
  if (name.length < 14 || !name.includes(' ')) return [name];
  const words = name.split(' ');
  let best = [name], least = Infinity;
  for (let i = 1; i < words.length; i++) {
    const pair = [words.slice(0, i).join(' '), words.slice(i).join(' ')], longest = Math.max(pair[0].length, pair[1].length);
    if (longest < least) { least = longest; best = pair; }
  }
  return best;
}

export class Names {
  on = true;
  states = true;
  places = [];

  constructor(pen, changed) {
    Promise.all([
      fetch(new URL('../data/places.json', import.meta.url)).then(r => { if (!r.ok) throw new Error(`places.json: ${r.status}`); return r.json(); }),
      document.fonts?.load(FONT(SIZE)).catch(() => {}),
    ]).then(([rows]) => {
      pen.font = FONT(SIZE);
      const half = lines => Math.max(...lines.map(l => pen.measureText(l).width)) / 2;
      this.places = rows.map(r => {
        const lines = split(r.n), code = r.p && [r.p];
        return { lon: r.lon * RAD, lat: r.lat * RAD, from: r.z, tall: r.h, wide: r.w, lines, half: half(lines), code, codeHalf: code && half(code) };
      });
      changed();
    }).catch(console.warn);
  }

  /** 0 while the whole globe shows, so that it stays clean, rising to 1 as you zoom in. */
  strength(view) { return Math.min(1, Math.max(0, (view.zoom - 1.3) / .4)); }

  visible(view) { return this.on && this.strength(view) > 0; }

  paint(pen, view, taken) {
    pen.font = FONT(SIZE);
    pen.textAlign = 'center';
    const shown = this.strength(view), perDegree = view.scale * RAD, level = Math.log2(perDegree * 360 / 256) - .8;
    for (const place of this.places) {
      if (place.from > level) break; // sorted by when they appear
      if (place.code && !this.states) continue;
      const at = view.project(place.lon, place.lat);
      if (at.facing < .2) continue;
      // On the country, or beneath it when the country is a speck compared with its name.
      // A name wider than its country waits until closer in. A state shows its postal code meanwhile.
      let { lines, half } = place;
      const size = place.tall * perDegree, room = place.wide * perDegree * .95;
      const fits = () => half * 2 < room && lines.length * LEADING < size * .7;
      if (place.code && !fits()) { lines = place.code; half = place.codeHalf; }
      if (!fits() && (place.code || place.from + 1 > level)) continue;
      const tall = lines.length * LEADING;
      const y = fits() || size > tall * 2.5 ? at.y : at.y + size / 2 + tall / 2 + 2;
      const box = [at.x - half - 5, y - tall / 2 - 3, at.x + half + 5, y + tall / 2 + 3];
      if (box[2] < 0 || box[0] > view.width || box[3] < 0 || box[1] > view.height || overlaps(box, taken)) continue;
      taken.push(box);
      pen.globalAlpha = shown * Math.min(1, (at.facing - .2) / .3);
      lines.forEach((line, i) => write(pen, line, at.x, y + (i - (lines.length - 1) / 2) * LEADING, place.code ? '#7d868e' : '#a9b2ba'));
    }
  }
}
