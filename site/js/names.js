// Names of countries, US states and counties, and cities. They appear as you zoom in, the
// most important first, and never overlap each other. tools/build_outlines.py and
// tools/build_cities.py make the files.

import { FONT, overlaps, write } from './overlay.js';
import { toVector } from './view.js';

const RAD = Math.PI / 180;
const INKS = {
  country: { size: 14, color: '#a9b2ba' }, state: { size: 14, color: '#8b949c' }, // the two letters of a state
  city: { size: 13, color: '#c6cdd3' }, county: { size: 11, color: '#7d8790', spacing: '1px' }, // in capitals
};
const LEADING = 15;
const SHIFTS = [0, -17, 17, -34, 34]; // where the name of an area may go, in pixels from its middle, to keep clear of cities
// load: fetch at this zoom. A place appears at its own, from. Both are those of web maps, for a globe a little smaller than theirs.
const FILES = [
  { file: 'places.json', list: 'areas', load: 0 },
  { file: 'cities.json', list: 'cities', load: 2 },
  { file: 'counties.json', list: 'counties', load: 6 },
  { file: 'towns.json', list: 'cities', load: 6.7 },
];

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

function place(row, list) {
  if (list === 'cities') {
    const [name, lon, lat, from] = row;
    return { kind: 'city', lon: lon * RAD, lat: lat * RAD, from, lines: [name] };
  }
  const { n: name, p: postal, lon, lat, z = 6, h, w, s } = row, kind = list === 'counties' ? 'county' : postal ? 'state' : 'country';
  return { kind, lon: lon * RAD, lat: lat * RAD, from: z, tall: h, wide: w, split: !!s, lines: kind === 'county' ? [name.toUpperCase()] : postal ? [postal] : split(name) };
}

export class Names {
  on = true; // of all but the cities, which have a switch of their own
  states = true;
  counties = true;
  cities = true;
  lists = { areas: [], cities: [], counties: [] };
  files = FILES.map(file => ({ ...file, state: 'idle', retry: 0 }));

  constructor(pen, changed) {
    this.pen = pen;
    this.changed = changed;
    this.load(this.files[0]);
    // Letters that few names have are in font files of their own, which come when they are first drawn.
    document.fonts?.load(FONT(14)).catch(() => {});
    document.fonts?.addEventListener('loadingdone', () => { for (const place of Object.values(this.lists).flat()) place.half = 0; changed(); });
  }

  async load(file) {
    file.state = 'loading';
    try {
      const answer = await fetch(new URL(`../data/${file.file}`, import.meta.url));
      if (!answer.ok) throw new Error(`${file.file}: ${answer.status}`);
      const places = (await answer.json()).map(row => place(row, file.list));
      for (const each of places) each.up = toVector(each.lon, each.lat);
      this.lists[file.list] = [...this.lists[file.list], ...places].sort((a, b) => a.from - b.from);
      file.state = 'ready';
      this.changed();
    } catch (error) {
      console.warn(error);
      file.state = 'idle';
      file.retry = performance.now() + 10000;
    }
  }

  /** 0 while the whole globe shows, so that it stays clean, rising to 1 as you zoom in. */
  strength(view) { return Math.min(1, Math.max(0, (view.zoom - 1.3) / .4)); }

  visible(view) { return (this.on || this.cities) && this.strength(view) > 0; }

  /** Set the pen for a place. Returns half the width of its name. */
  ready(place) {
    const { pen } = this, { kind, lines } = place, { size, spacing = '0px' } = INKS[kind];
    pen.font = FONT(size);
    pen.letterSpacing = spacing;
    pen.textAlign = kind === 'city' ? 'left' : 'center';
    return place.half ||= Math.max(...lines.map(l => pen.measureText(l).width)) / 2;
  }

  paint(pen, view, taken) {
    const shown = this.strength(view), perDegree = view.scale * RAD, level = Math.log2(perDegree * 360 / 256) - .8;
    const wanted = { areas: this.on, cities: this.cities, counties: this.on && this.counties };
    for (const file of this.files) {
      if (file.state === 'idle' && wanted[file.list] && level >= file.load && performance.now() > file.retry) this.load(file);
    }

    // Most places are far away, and a look at the angle to them is enough to skip them.
    const [x, y, z] = toVector(view.lon, view.lat), edge = view.hit(-100, -50)?.[2] ?? 1 / view.dist;
    const near = function* (places) {
      for (const place of places) {
        if (place.from > level) break; // sorted by when they appear
        if (place.up[0] * x + place.up[1] * y + place.up[2] * z < edge) continue;
        const at = view.project(place.lon, place.lat);
        if (at.facing > .2) yield [place, at];
      }
    };
    const outside = box => box[2] < 0 || box[0] > view.width || box[3] < 0 || box[1] > view.height;
    const draw = (place, x, y, facing) => {
      this.ready(place);
      pen.globalAlpha = shown * Math.min(1, (facing - .2) / .3);
      place.lines.forEach((line, n) => write(pen, line, x, y + (n - (place.lines.length - 1) / 2) * LEADING, INKS[place.kind].color));
    };

    // Cities find their places among each other first, so that the names of areas can keep clear of them.
    // The name of a city goes to the right of its dot, or else to the left.
    const cities = [], dots = [];
    for (const [place, at] of wanted.cities ? near(this.lists.cities) : []) {
      const long = 12 + this.ready(place) * 2, sides = [[at.x - 5, at.y - 9, at.x + long, at.y + 9], [at.x - long, at.y - 9, at.x + 5, at.y + 9]];
      const box = sides.find(box => !overlaps(box, taken) && !overlaps(box, dots));
      if (!box || outside(box)) continue;
      dots.push(box);
      cities.push({ place, at, sides: [box, ...sides] });
    }

    const states = this.states && this.lists.areas.some(p => p.kind === 'state' && p.from <= level);
    const areas = (places, others) => {
      for (const [place, at] of places) {
        if (place.kind === 'state' ? !this.states : place.split && states) continue; // the states take over from their country's name
        const size = place.tall * perDegree, room = place.wide * perDegree * .95;
        const { lines, kind } = place, half = this.ready(place), tall = lines.length * LEADING, fits = half * 2 < room && tall < size * .7;
        if (!fits && (kind !== 'country' || place.from + 1 > level)) continue; // a name wider than its country waits until closer in
        // On the country, or beneath it when the country is a speck compared with its name.
        const middle = fits || size > tall * 2.5 ? at.y : at.y + size / 2 + tall / 2 + 2;
        const spots = SHIFTS.filter(by => !by || fits && Math.abs(by) + tall / 2 < size * .4).map(by => [at.x - half - 5, middle + by - tall / 2 - 3, at.x + half + 5, middle + by + tall / 2 + 3])
          .filter(box => !overlaps(box, taken));
        const box = spots.find(box => !overlaps(box, others)) ?? (kind === 'country' ? spots[0] : null); // the name of a country goes before those of its cities
        if (!box || outside(box)) continue;
        taken.push(box);
        draw(place, at.x, (box[1] + box[3]) / 2, at.facing);
      }
    };
    if (wanted.areas) areas(near(this.lists.areas), dots);

    for (const { place, at, sides } of cities) {
      const box = sides.find(box => !overlaps(box, taken));
      if (!box) continue;
      taken.push(box);
      draw(place, box[0] + (box[2] - at.x > 5 ? 12 : 5), at.y, at.facing);
      pen.lineWidth = 2;
      pen.beginPath();
      pen.arc(at.x, at.y, 2, 0, 7);
      pen.stroke();
      pen.fill();
    }

    if (wanted.counties) areas(near(this.lists.counties), []);
    pen.letterSpacing = '0px';
  }
}
