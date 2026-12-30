// Names of countries, US states and counties, and cities. They appear as you zoom in, the
// most important first, and never overlap each other. tools/build_outlines.py and
// tools/build_cities.py make the files.

import { FONT, around, overlaps, write } from './overlay.js';
import { toVector } from './view.js';

const RAD = Math.PI / 180;
const INKS = {
  country: { size: 14, color: '#a9b2ba' }, state: { size: 14, color: '#8b949c' }, // the two letters of a state
  city: { size: 13, color: '#c6cdd3' }, county: { size: 11, color: '#7d8790', spacing: '1px' }, // in capitals
};
const LEADING = 15;
// Where the name of an area may go, in pixels from its middle, to keep clear of cities.
const SHIFTS = [[0, 0], [0, -17], [0, 17], [0, -34], [0, 34], [-30, 0], [30, 0], [-30, -17], [30, -17], [-30, 17], [30, 17], [-60, 0], [60, 0]];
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

  /** The name of the closest city to a place, up to about 160 km away, or null. Not those that show only from close by, whose file comes later. Undefined while the first file is not here. */
  town({ lon, lat }) {
    const file = this.files.find(({ list }) => list === 'cities'), [x, y, z] = toVector(lon, lat);
    if (file.state === 'idle' && performance.now() > file.retry) this.load(file);
    if (file.state !== 'ready') return undefined;
    let best = null, most = Math.cos(.025);
    for (const { up, from, lines } of this.lists.cities) {
      const near = up[0] * x + up[1] * y + up[2] * z;
      if (from < 7 && near > most) { best = lines[0]; most = near; }
    }
    return best;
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
    const shown = this.strength(view), perDegree = view.scale * RAD, { level } = view, near = places => around(places, view, level);
    const wanted = { areas: this.on, cities: this.cities, counties: this.on && this.counties };
    for (const file of this.files) {
      if (file.state === 'idle' && wanted[file.list] && level >= file.load && performance.now() > file.retry) this.load(file);
    }

    // A name goes where it covers the fewest dots of cities, rather those of small ones, and none that appeared before it.
    // It stays where it was if that is as good, or names would jump about as the globe turns.
    const cities = wanted.cities ? [...near(this.lists.cities)] : [], dots = cities.map(([{ from }, { x, y }], n) => ({ x, y, from, n }));
    const rows = {}; // of 32 pixels, to find those close to one quickly
    for (const dot of dots) (rows[dot.y >> 5] ??= []).push(dot);
    const pick = (place, spots, close = []) => { // close: the dots that it might cover
      let best, least = Infinity;
      for (const [n, spot] of spots.entries()) {
        let cost = n * .01 - (place.spot === n ? .5 : 0);
        if (cost >= least || overlaps(spot, taken)) continue;
        for (const { x, y, from } of close) {
          if (y > spot[1] - 5 && y < spot[3] + 5 && x > spot[0] - 5 && x < spot[2] + 5) cost += from < place.from ? Infinity : level - from + 1;
        }
        if (cost < least) { least = cost; best = n; }
      }
      place.spot = best;
      const box = spots[best];
      if (!box || box[2] < 0 || box[0] > view.width || box[3] < 0 || box[1] > view.height) return null;
      taken.push(box);
      return box;
    };
    const draw = (place, x, y, facing) => {
      this.ready(place);
      pen.globalAlpha = shown * Math.min(1, (facing - .2) / .3);
      place.lines.forEach((line, n) => write(pen, line, x, y + (n - (place.lines.length - 1) / 2) * LEADING, INKS[place.kind].color));
    };

    const states = this.states && this.lists.areas.some(p => p.kind === 'state' && p.from <= level);
    const areas = places => {
      for (const [place, at] of places) {
        if (place.kind === 'state' ? !this.states : place.split && states) continue; // the states take over from their country's name
        const high = place.tall * perDegree, room = place.wide * perDegree * .95;
        const { lines, kind } = place, half = this.ready(place), tall = lines.length * LEADING, fits = half * 2 < room && tall < high * .7;
        if (!fits && (kind !== 'country' || place.from + 1 > level)) continue; // a name wider than its country waits until closer in
        // On the country, or beside it when it is small, and always when it is a speck compared with its name.
        const shifts = fits || high > tall * 2.5 ? SHIFTS.filter(([x, y]) => (!x || Math.abs(x) + half < room * .4) && (!y || Math.abs(y) + tall / 2 < high * .4)) : [];
        const beneath = high / 2 + tall / 2 + 2, aside = room / 2 + half + 4;
        if (kind === 'country' && high < 150) shifts.push([0, beneath], [0, -beneath], [aside, 0], [-aside, 0]);
        const box = pick(place, shifts.map(([x, y]) => [at.x + x - half - 5, at.y + y - tall / 2 - 3, at.x + x + half + 5, at.y + y + tall / 2 + 3]), kind === 'county' ? [] : dots);
        if (box) draw(place, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, at.facing);
      }
    };
    if (wanted.areas) areas(near(this.lists.areas));

    for (const [n, [place, at]] of cities.entries()) {
      const { x, y } = at;
      const over = taken.filter(box => overlaps([x - 5, y - 5, x + 5, y + 5], [box])), under = over[0]?.station;
      if (over.some(box => !box.station)) continue; // another name is on its dot
      const half = this.ready(place), long = 12 + half * 2;
      if (under) { // the weather station of the city: the name goes around it, without the dot
        const [left, top, right, bottom] = under, wide = half * 2 + 10, spots = [];
        for (const from of [(left + right - wide) / 2, x - 8, x + 8 - wide]) { // beneath it and above it
          spots.push([from, bottom, from + wide, bottom + 17, from + 5, bottom + 8], [from, top - 17, from + wide, top, from + 5, top - 8]);
        }
        const box = pick(place, [...spots, [right, y - 9, right + wide, y + 9, right + 5, y], [left - wide, y - 9, left, y + 9, left + 5 - wide, y]]);
        if (box) draw(place, box[4], box[5], at.facing);
        continue;
      }
      // The box around the dot and the name, and where the name starts: to the right of the dot, to the left, beneath, above, and at the corners.
      const spots = [
        [x - 5, y - 9, x + long, y + 9, x + 7, y], [x - long, y - 9, x + 5, y + 9, x + 5 - long, y],
        [x - half - 5, y - 5, x + half + 5, y + 22, x - half, y + 13], [x - half - 5, y - 22, x + half + 5, y + 5, x - half, y - 13],
      ];
      if (place.from < level - 1) spots.push( // for those that others came after
        [x - 5, y - 19, x + long, y + 5, x + 5, y - 10], [x - 5, y - 5, x + long, y + 19, x + 5, y + 10],
        [x - long, y - 19, x + 5, y + 5, x + 7 - long, y - 10], [x - long, y - 5, x + 5, y + 19, x + 7 - long, y + 10],
      );
      const later = [-1, 0, 1].flatMap(row => rows[(y >> 5) + row] ?? []).filter(dot => dot.n > n && Math.abs(dot.x - x) < long + 5);
      const box = pick(place, spots, later);
      if (!box) continue;
      draw(place, box[4], box[5], at.facing);
      pen.lineWidth = 2;
      pen.beginPath();
      pen.arc(x, y, 2, 0, 7);
      pen.stroke();
      pen.fill();
    }

    if (wanted.counties) areas(near(this.lists.counties));
    pen.letterSpacing = '0px';
  }
}
