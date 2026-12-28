// Warnings of severe turbulence and icing for aircraft (SIGMET), from the weather offices that watch over
// the airspaces of the world. tools/update_pilots.py makes the file.

import { Group } from 'three';
import { current, inside } from './alerts.js';
import { Feed } from './feed.js';
import { bumps, ice } from './flight-draw.js';
import { lineMaterial, lineMesh } from './lines.js';
import { decode, pack } from './outline-build.js';
import { nearest, overlaps } from './overlay.js';
import { wrap } from './view.js';

const RAD = Math.PI / 180, KMH = 1.852, SEVERE = 5;
const NAMES = { turbulence: 'Severe turbulence warning', waves: 'Severe turbulence warning', icing: 'Severe icing warning' };
const COLORS = { turbulence: [1, .42, .35], waves: [1, .42, .35], icing: [.66, .79, 1] };
const COMPASS = { N: 'north', E: 'east', S: 'south', W: 'west' };
const CHANGE = { 1: 'getting stronger', '-1': 'getting weaker' };
const TURN = 360;
const NEXT = 4.5; // the rank after the urgent warnings, and before all others
const same = (a, b) => !!b && ['kind', 'begin', 'lon', 'lat'].every(part => a[part] === b[part]); // also when the file has come again since
const word = way => way.length < 3 ? [...way].map(letter => COMPASS[letter]).join('') : `${COMPASS[way[0]]}-${word(way.slice(1))}`; // north-northeast
const capital = text => text && text[0].toUpperCase() + text.slice(1);

export class FlightWarnings {
  group = new Group();
  all = [];
  list = [];
  drawn = []; // those with a sign on the globe

  constructor(changed) {
    this.feed = new Feed('../data/flight-warnings.json', data => this.take(data), changed);
    this.group.visible = false;
    this.materials = Object.fromEntries(Object.entries(COLORS).map(([kind, color]) => [kind, lineMaterial({ color, width: 1.4, steady: true, over: true })]));
  }

  set on(on) { this.group.visible = this.feed.on = on; }

  /** The file is described in tools/update_pilots.py. */
  take({ areas }) {
    this.all = areas.map(area => {
      const rings = area.rings.map(pairs);
      return { ...area, rings, ...heart(rings), begin: area.from * 1000, from: area.from * 1000, until: area.until * 1000, gone: area.until * 1000 };
    });
    this.draw();
  }

  draw() {
    this.list = this.all.filter(current);
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    const rings = this.list.flatMap(({ kind, rings }) => rings.map(ring => ({ kind, points: ring.flat() })));
    for (const { kind, bounds, pieces } of pack(rings, 720)) this.group.add(lineMesh(pieces, bounds, this.materials[kind], 20.4));
  }

  /** Drop the ones that have run out, and take in those that have begun. Returns whether there were any. */
  expire() {
    const now = this.all.filter(current);
    if (now.length === this.list.length && now.every((area, i) => area === this.list[i])) return false;
    this.draw();
    return true;
  }

  visible() { return this.group.visible && this.list.length > 0; }

  /** A sign in the middle of each. */
  paint(pen, view, taken) {
    this.drawn = [];
    for (const area of this.list) {
      const { kind, lon, lat } = area, { x, y, facing } = view.project(lon, lat), box = [x - 10, y - 10, x + 10, y + 10];
      if (facing < .15 || overlaps(box, taken)) continue;
      taken.push(box);
      this.drawn.push(area);
      pen.globalAlpha = Math.min(1, (facing - .15) / .25);
      kind === 'icing' ? ice(pen, x, y) : bumps(pen, x, y, SEVERE);
    }
  }

  /** The one whose sign is drawn nearest to a screen position: { item, away }, or undefined. The place of the item is that of its sign. */
  signed(point, view, reach) { return this.visible() ? nearest(this.drawn, point, view, reach) : undefined; }

  /** Those at a place, as describe() in alerts.js takes them. first: the one to begin with, if its sign was tapped. */
  at({ lon, lat }, first) {
    if (!this.group.visible) return [];
    return this.list.filter(({ rings }) => [0, TURN, -TURN].some(turn => inside(lon / RAD + turn, lat / RAD, rings))).map(area => {
      const high = heights(area);
      return {
        name: NAMES[area.kind], rank: same(area, first) ? NEXT : area.kind === 'icing' ? 41 : 40, begin: area.begin, until: area.until, also: high.toLowerCase(), url: 'https://aviationweather.gov/gfa/#sigmet',
        notes: [high, area.kind === 'waves' && 'From waves in the air over mountains', movement(area)].filter(Boolean), source: `SIGMET${area.by ? ` for ${area.by}` : ''}`,
      };
    });
  }

  get note() {
    return `Severe turbulence and severe icing, all over the world (SIGMET). ${this.feed.fresh ? `${this.list.length || 'None'} now. ` : ''}${this.feed.note}`;
  }
}

function heights({ base, top }) {
  const km = feet => (feet * .0003048).toFixed(1), ft = feet => feet.toLocaleString('en');
  if (top === undefined) return base ? `From ${ft(base)} ft (${km(base)} km) up` : '';
  if (top === base) return `At ${ft(top)} ft (${km(top)} km)`;
  return base ? `From ${ft(base)} to ${ft(top)} ft (${km(base)} to ${km(top)} km)` : `Up to ${ft(top)} ft (${km(top)} km)`;
}

function movement({ to, speed, change }) {
  const way = to ? `moving ${word(to)}${speed ? ` at ${Math.round(speed * KMH / 5) * 5} km/h (${speed} kt)` : ''}` : speed === 0 ? 'not moving' : '';
  return capital([way, CHANGE[change]].filter(Boolean).join(', '));
}

/** A place well inside the largest of some rings, in radians: the middle of the longest stretch that is in it at the latitude of its middle. */
function heart(rings) {
  const sums = rings.map(ring => {
    let area = 0, middle = 0;
    for (let i = 1; i < ring.length; i++) {
      const [ax, ay] = ring[i - 1], [bx, by] = ring[i], piece = ax * by - bx * ay;
      area += piece;
      middle += (ay + by) * piece;
    }
    return { ring, area, middle };
  });
  const { ring, area, middle } = sums.sort((a, b) => Math.abs(b.area) - Math.abs(a.area))[0];
  const all = ring.map(([, lat]) => lat), low = Math.min(...all), high = Math.max(...all), lat = Math.abs(area) > 1e-6 ? Math.min(high, Math.max(low, middle / (3 * area))) : (low + high) / 2;
  const cuts = ring.slice(1).flatMap(([bx, by], i) => { const [ax, ay] = ring[i]; return ay > lat !== by > lat ? [ax + (bx - ax) * (lat - ay) / (by - ay)] : []; }).sort((a, b) => a - b);
  let best = [ring[0][0], ring[0][0]];
  for (let i = 1; i < cuts.length; i += 2) if (cuts[i] - cuts[i - 1] > best[1] - best[0]) best = [cuts[i - 1], cuts[i]];
  return { lon: wrap((best[0] + best[1]) / 2 * RAD), lat: lat * RAD };
}

function pairs(text) {
  const flat = decode(text, 100);
  return Array.from({ length: flat.length / 2 }, (_, i) => [flat[2 * i], flat[2 * i + 1]]);
}
