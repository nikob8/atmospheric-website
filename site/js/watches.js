// Weather watches in the United States: dangerous weather is possible there, hours or
// days from now. They are dashed, and the warnings, for what is happening, are solid.
//
// The page asks for tornado and severe thunderstorm watches itself, as it does for the
// warnings. They are drawn as the box that the Storm Prediction Center announces. The
// others go by county and are slower, so those are in a file made by tools/update_watches.py.

import { Group } from 'three';
import { Feed, clock } from './feed.js';
import { lineMaterial, lineMesh } from './lines.js';
import { decode, pack } from './outline-build.js';
import { inside } from './warnings.js';

const RAD = Math.PI / 180;
const AHEAD = 12 * 3600000; // how long a file may be used; the same as in tools/update_watches.py
const COLORS = { // the most urgent first
  tornado: [1, .36, .42], storm: [1, .82, .30], tropical: [.90, .42, .86],
  winter: [.50, .60, 1], wind: [1, .56, .22], flood: [.28, .76, .52], other: [.72, .68, .62],
};
const urgency = Object.keys(COLORS);

export class Watches {
  group = new Group();
  areas = []; // to tap on
  lines = []; // to draw
  shown = []; // those of the lines that are drawn now

  /** read(data) makes the areas and lines from what is at the url. They are shown until `gone`. */
  constructor(url, read, changed, minutes, good) {
    this.feed = new Feed(url, data => { Object.assign(this, read(data)); this.draw(); }, changed, minutes, good);
    this.group.visible = false;
    this.materials = Object.fromEntries(urgency.map(kind => [kind, lineMaterial({ color: COLORS[kind], width: 1.4, steady: true, dashed: true })]));
  }

  set on(on) { this.group.visible = this.feed.on = on; }

  get now() { const now = Date.now(); return this.lines.filter(line => line.from <= now && now < line.gone); }

  /** How many there are. One watch may have several areas, each with its own times. */
  get count() { return new Set(this.areas.filter(area => Date.now() < area.gone).map(area => area.url)).size; }

  draw() {
    this.shown = this.now;
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    const rings = this.shown.flatMap(({ kind, rings }) => rings.map(ring => ({ kind, points: ring.flat() })));
    for (const { kind, bounds, pieces } of pack(rings, 360)) this.group.add(lineMesh(pieces, bounds, this.materials[kind], 21));
  }

  /** Drop the ones that have run out. Returns whether any did. */
  expire() {
    const { now, shown } = this;
    if (now.length === shown.length && now.every((line, i) => line === shown[i])) return false;
    this.draw();
    return true;
  }

  /** The areas that a place is in. */
  at({ lon, lat }) {
    if (!this.group.visible) return [];
    return this.areas.filter(area => Date.now() < area.gone && area.rings.filter(ring => inside(lon / RAD, lat / RAD, ring)).length % 2);
  }
}

export const stormWatches = changed => new Watches('https://mesonet.agron.iastate.edu/api/1/spc_watch_outline.geojson', boxes, changed, 3, 10);
export const otherWatches = changed => new Watches('../data/watches.json', file, changed, 10, AHEAD / 60000);

function boxes({ features }) {
  const areas = features.filter(({ properties: p, geometry }) => ['TOR', 'SVR'].includes(p.type) && geometry).map(({ properties: p, geometry }) => {
    const tornado = p.type === 'TOR', until = Date.parse(p.utc_expired);
    return {
      kind: tornado ? 'tornado' : 'storm', name: `${tornado ? 'Tornado' : 'Severe thunderstorm'} watch ${p.num}`,
      from: 0, until, gone: until, url: `https://www.spc.noaa.gov/products/watch/ww${String(p.num).padStart(4, '0')}.html`, rings: geometry.coordinates.flat(),
    };
  });
  return { areas, lines: areas };
}

/** The file is described in tools/update_watches.py. */
function file({ updated, areas, lines }) {
  const read = ({ kind, until, rings }) => ({ kind, until: until * 1000, gone: Math.min(until * 1000, Date.parse(updated) + AHEAD), rings: rings.map(pairs) });
  return {
    areas: areas.map(area => ({ ...read(area), name: area.name, from: area.from * 1000, url: area.url })),
    lines: lines.map((line, i) => ({ ...read(line), from: lines[i - 1]?.kind === line.kind ? lines[i - 1].until * 1000 : 0 })),
  };
}

function pairs(text) {
  const flat = decode(text, 100);
  return Array.from({ length: flat.length / 2 }, (_, i) => [flat[2 * i], flat[2 * i + 1]]);
}

/** What to say about the watches at a place, from one or more Watches, or null. */
export function about(place, ...from) {
  const here = from.flatMap(watches => watches.at(place)).sort((a, b) => urgency.indexOf(a.kind) - urgency.indexOf(b.kind) || a.until - b.until);
  const [first, ...others] = here.filter((area, i) => here.findIndex(a => a.name === area.name) === i);
  return first ? {
    title: first.name,
    lines: [when(first), ...others.map(area => `Also ${area.name[0].toLowerCase()}${area.name.slice(1)}. ${when(area)}`)],
    link: { text: 'Read the watch', url: first.url },
  } : null;
}

const when = ({ from, until }) => from > Date.now() ? `From ${clock(from).slice(0, -4)} to ${clock(until)}` : `In force until ${clock(until)}`;
