// What the weather warnings and the weather watches of the United States have in common.
// A warning is for dangerous weather that is there or on its way, and a watch is for what
// is possible hours or days from now. Warnings are solid lines and watches dashed ones, in
// the same colours.
//
// Both come in two parts. For what lasts only some hours the page asks itself, every few
// minutes. The rest is in a file that tools/update_alerts.py makes, which joins the
// hundreds of counties of a winter storm into a few outlines.

import { Group } from 'three';
import { Feed, clock } from './feed.js';
import { lineMaterial, lineMesh } from './lines.js';
import { decode, pack } from './outline-build.js';

const RAD = Math.PI / 180;
const AHEAD = 12 * 3600000; // how long a file may be used; the same as in tools/update_alerts.py
export const COLORS = { // the most urgent first
  tornado: [1, .32, .34], storm: [1, .82, .30], tropical: [.72, .48, 1],
  winter: [.42, .74, 1], wind: [1, .56, .22], flood: [.28, .76, .46], other: [1, .46, .76],
};
export const NAMES = { tornado: 'Tornado', storm: 'Thunderstorm', tropical: 'Hurricane', winter: 'Snow, ice, cold', wind: 'Wind', flood: 'Flood', other: 'Heat, fire weather' };
export const urgency = Object.keys(COLORS);
export const ink = kind => `rgb(${COLORS[kind].map(part => Math.round(part * 255))})`;
const SEVERITY = [, 'minor', 'moderate', 'major'];

/**
 * Each area has a kind, a name, a rank by which the lowest comes first on the card, its rings, the time it begins
 * and that until which it is in force. from and gone are when to show it. An area that is `alone` is also a line to
 * draw. It may have notes, and `also`, which is what to say about it when it is not the first on the card.
 */
export class Alerts {
  group = new Group();
  heard = []; // what the page asked for itself, each of them alone
  file = { areas: [], lines: [] };
  drawn = [];

  /** url and read(data), which returns areas, are for the part that the page asks for itself. rank(area) is for those in the file. */
  constructor(changed, { url, read, file, rank, dashed = false }) {
    this.order = dashed ? 20.5 : 20.6;
    this.live = new Feed(url, data => { this.heard = read(data); this.asked = Date.now(); this.draw(); }, changed, 3, 10);
    this.rest = new Feed(`../data/${file}.json`, data => { this.file = unpack(data, rank); this.draw(); }, changed, 10, AHEAD / 60000);
    this.group.visible = false;
    this.materials = Object.fromEntries(urgency.map(kind => [kind, lineMaterial({ color: COLORS[kind], width: 1.4, steady: true, over: true, dashed })]));
  }

  set on(on) { this.group.visible = this.live.on = this.rest.on = on; }

  /** The areas or the lines of now. */
  now(what) { return [...this.file[what], ...this.heard].filter(current); }

  draw() {
    this.drawn = this.now('lines');
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    const rings = this.drawn.flatMap(({ kind, rings }) => rings.map(ring => ({ kind, points: ring.flat() })));
    for (const { kind, bounds, pieces } of pack(rings, 360)) this.group.add(lineMesh(pieces, bounds, this.materials[kind], this.order - urgency.indexOf(kind) / 100)); // the most urgent on top
  }

  /** Drop the ones that have run out. Returns whether any did. */
  expire() {
    const now = this.now('lines');
    if (now.length === this.drawn.length && now.every((line, i) => line === this.drawn[i])) return false;
    this.draw();
    return true;
  }

  /** For the menu: how many there are of a part, and how old that is. */
  part(name, feed, is) {
    const count = new Set(this.now('areas').filter(is).map(area => area.url)).size || 'none';
    return `${name}: ${feed.fresh ? `${count}, ` : ''}${feed.note[0].toLowerCase()}${feed.note.slice(1)}`;
  }

  /** Those at a place, and the one that was tapped, if it is not there but beside it. */
  at({ lon, lat }, tapped) {
    if (!this.group.visible) return [];
    return this.now('areas').map(area => ({ ...area, beside: !inside(lon / RAD, lat / RAD, area.rings) })).filter(area => !area.beside || area.url === tapped)
      .map(area => area.beside && !area.urgent ? { ...area, rank: area.rank + 100 } : area); // after all that is at the place itself
  }
}

export const current = ({ from, gone }) => from <= Date.now() && Date.now() < gone;

/** What the card says about warnings and watches, the most urgent first, or null. */
export function describe(all) {
  all.sort((a, b) => a.rank - b.rank || a.until - b.until);
  const [first, ...others] = all.filter((area, i) => all.findIndex(a => a.name === area.name && a.also === area.also && when(a) === when(area)) === i);
  const place = area => area.beside ? 'Nearby' : first.beside ? 'At this place:' : 'Also';
  const more = others.map(area => `${place(area)} ${area.name[0].toLowerCase()}${area.name.slice(1)}${area.also ? `, ${area.also}` : ''}. ${when(area)}`);
  return first ? {
    urgent: first.urgent, beside: first.beside, also: first.also, when: when(first), title: first.beside ? `${first.name} nearby` : first.name,
    lines: [...first.notes ?? [], when(first), first.source, ...more].filter(Boolean), others: more,
    link: { text: `Read the ${/watch/.test(first.name) ? 'watch' : 'warning'}`, url: first.url },
  } : null;
}

function when({ begin, until, open }) {
  const later = begin > Date.now(), soon = !later && until - Date.now() < 12 * 3600000;
  const end = open ? 'until further notice' : `${later ? 'to' : 'until'} ${soon ? clock(until).split(', ')[1] : clock(until)}`;
  return later ? `From ${clock(begin).slice(0, open ? undefined : -4)} ${end}` : `In force ${end}`;
}

/** The file is described in tools/update_alerts.py. */
function unpack({ updated, areas, lines }, rank) {
  const made = Date.parse(updated), read = item => ({ ...item, from: 0, until: item.until * 1000, gone: Math.min(item.until * 1000, made + AHEAD), rings: item.rings.map(pairs) });
  const all = areas.map(item => ({
    ...read(item), begin: item.from * 1000, rank: rank(item), made, alone: !!item.river, also: item.river,
    ...(item.river && { notes: [item.severity ? `${item.river}: ${SEVERITY[item.severity]} flooding` : item.river] }),
  }));
  return { areas: all, lines: [...lines.map(item => ({ ...read(item), from: item.from * 1000 > made ? item.from * 1000 : 0 })), // 0, because the reader's clock may be slow
    ...all.filter(area => area.alone)] };
}

function pairs(text) {
  const flat = decode(text, 100);
  return Array.from({ length: flat.length / 2 }, (_, i) => [flat[2 * i], flat[2 * i + 1]]);
}

/** Whether a point is inside an odd number of rings of points. */
export function inside(x, y, rings) {
  let within = false;
  for (const ring of rings) {
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [ax, ay] = ring[i], [bx, by] = ring[j];
      if (ay > y !== by > y && x < (bx - ax) * (y - ay) / (by - ay) + ax) within = !within;
    }
  }
  return within;
}
