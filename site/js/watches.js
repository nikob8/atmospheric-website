// Weather watches in the United States: dangerous weather is possible there, hours or
// days from now. They are dashed, and the warnings, for what is happening, are solid.
//
// Which tornado and severe thunderstorm watches there are the page asks itself, as it does
// for the warnings. That answer has only the box that was announced with each. Counties
// are added and cancelled later, and the counties of all watches are in a file made by
// tools/update_watches.py. So a new watch is a box until that file has it.

import { Group } from 'three';
import { Feed, ago, clock } from './feed.js';
import { lineMaterial, lineMesh } from './lines.js';
import { decode, pack } from './outline-build.js';
import { inside } from './warnings.js';

const RAD = Math.PI / 180;
const AHEAD = 12 * 3600000; // how long a file may be used; the same as in tools/update_watches.py
const BOX = 'https://www.spc.noaa.gov/products/watch/ww';
const COLORS = { // the most urgent first
  tornado: [1, .36, .42], storm: [1, .82, .30], tropical: [.90, .42, .86],
  winter: [.50, .60, 1], wind: [1, .56, .22], flood: [.28, .76, .52], other: [.72, .68, .62],
};
const urgency = Object.keys(COLORS);
const storms = area => area.kind === 'tornado' || area.kind === 'storm';

export class Watches {
  group = new Group();
  boxes = []; // each is both an area, to tap on, and a line, to draw
  file = { areas: [], lines: [] };
  drawn = [];
  heard = 0; // when it was last said which boxes there are

  constructor(changed) {
    this.live = new Feed('https://mesonet.agron.iastate.edu/api/1/spc_watch_outline.geojson', data => { this.boxes = boxes(data); this.heard = Date.now(); this.draw(); }, changed, 3, 10);
    this.rest = new Feed('../data/watches.json', data => { this.file = file(data); this.draw(); }, changed, 10, AHEAD / 60000);
    this.group.visible = false;
    this.materials = Object.fromEntries(urgency.map(kind => [kind, lineMaterial({ color: COLORS[kind], width: 1.4, steady: true, dashed: true })]));
  }

  set on(on) { this.group.visible = this.live.on = this.rest.on = on; }

  /**
   * The areas or the lines of now. The box of a watch gives way to its counties, and those go when the box does.
   * Counties end some minutes before their box, which does not come back for that.
   */
  now(what) {
    const now = Date.now(), current = item => item.from <= now && now < item.gone, known = now - this.heard < 10 * 60000;
    const live = this.boxes.filter(current), all = this.file[what];
    const counties = all.filter(item => current(item) && (!known || !item.url.startsWith(BOX) || live.some(box => box.url === item.url)));
    return [...counties, ...live.filter(box => !all.some(item => item.url === box.url && (current(item) || item.gone > box.gone - 30 * 60000)))];
  }

  draw() {
    this.drawn = this.now('lines');
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    const rings = this.drawn.flatMap(({ kind, rings }) => rings.map(ring => ({ kind, points: ring.flat() })));
    for (const { kind, bounds, pieces } of pack(rings, 360)) this.group.add(lineMesh(pieces, bounds, this.materials[kind], 21));
  }

  /** Drop the ones that have run out. Returns whether any did. */
  expire() {
    const now = this.now('lines');
    if (now.length === this.drawn.length && now.every((line, i) => line === this.drawn[i])) return false;
    this.draw();
    return true;
  }

  /** For the menu: how many there are, and how old each part of that is. */
  get note() {
    if (!this.group.visible) return '';
    const count = is => new Set(this.now('areas').filter(is).map(area => area.url)).size || 'none';
    const part = (name, feed, is) => `${name}: ${feed.fresh ? `${count(is)}, ` : ''}${feed.note[0].toLowerCase()}${feed.note.slice(1)}`;
    return `${part('Tornado and thunderstorm', this.live, storms)}. ${part('Flood, winter, wind and others', this.rest, area => !storms(area))}`;
  }

  /** What to say about the watches at a place, or null. */
  about({ lon, lat }) {
    if (!this.group.visible) return null;
    const here = this.now('areas').filter(area => area.rings.filter(ring => inside(lon / RAD, lat / RAD, ring)).length % 2)
      .sort((a, b) => urgency.indexOf(a.kind) - urgency.indexOf(b.kind) || a.until - b.until);
    const [first, ...others] = here.filter((area, i) => here.findIndex(a => a.name === area.name && when(a) === when(area)) === i);
    if (!first) return null;
    return {
      title: first.name,
      lines: [when(first), first.as, ...others.map(area => `Also ${area.name[0].toLowerCase()}${area.name.slice(1)}. ${when(area)}`)].filter(Boolean),
      link: { text: 'Read the watch', url: first.url },
    };
  }
}

function when({ begin, until, open }) {
  const later = begin > Date.now(), end = open ? 'until further notice' : `${later ? 'to' : 'until'} ${clock(until)}`;
  return later ? `From ${clock(begin).slice(0, open ? undefined : -4)} ${end}` : `In force ${end}`;
}

function boxes({ features }) {
  return features.filter(({ properties: p, geometry }) => ['TOR', 'SVR'].includes(p.type) && geometry).map(({ properties: p, geometry }) => {
    const tornado = p.type === 'TOR', until = Date.parse(p.utc_expired);
    return {
      kind: tornado ? 'tornado' : 'storm', name: `${tornado ? 'Tornado' : 'Severe thunderstorm'} watch ${p.num}`, url: `${BOX}${String(p.num).padStart(4, '0')}.html`,
      from: 0, begin: 0, until, gone: until, rings: geometry.coordinates.flat(), as: 'This is the box as announced. The watch goes by county.',
    };
  });
}

/** The file is described in tools/update_watches.py. */
function file({ updated, areas, lines }) {
  const made = Date.parse(updated), read = item => ({ ...item, from: 0, until: item.until * 1000, gone: Math.min(item.until * 1000, made + AHEAD), rings: item.rings.map(pairs) });
  return {
    areas: areas.map(read).map((area, i) => ({ ...area, begin: areas[i].from * 1000, get as() { return storms(area) && `Counties checked ${ago(made)}.`; } })),
    lines: lines.map(read).map((line, i, all) => ({ ...line, from: all[i - 1]?.kind === line.kind && all[i - 1].url === line.url ? all[i - 1].until : 0 })),
  };
}

function pairs(text) {
  const flat = decode(text, 100);
  return Array.from({ length: flat.length / 2 }, (_, i) => [flat[2 * i], flat[2 * i + 1]]);
}
