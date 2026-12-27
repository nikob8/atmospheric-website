// Tornado and severe thunderstorm warnings in force in the United States. They
// last less than an hour, so the page asks for them itself, every few minutes,
// from Iowa State University's live copy of the National Weather Service feed.

import { Group } from 'three';
import { Feed } from './feed.js';
import { lineMaterial, lineMesh } from './lines.js';
import { pack } from './outline-build.js';
import { nearest } from './overlay.js';

const RAD = Math.PI / 180;
const KINDS = {
  TO: { title: 'Tornado warning', ink: '#ff5d6c', color: [1, .36, .42] },
  SV: { title: 'Severe thunderstorm warning', ink: '#ffd24d', color: [1, .82, .30] },
};
const time = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });

export class Warnings {
  group = new Group();
  all = [];
  list = []; // those still in force

  constructor(changed) {
    this.feed = new Feed('https://mesonet.agron.iastate.edu/geojson/sbw.geojson', data => this.take(data), changed, 3, 10);
    this.group.visible = false;
    this.materials = Object.fromEntries(Object.entries(KINDS).map(([kind, { color }]) => [kind, lineMaterial({ color, width: 1.4, steady: true })]));
  }

  set on(on) { this.group.visible = this.feed.on = on; }

  take({ features }) {
    this.all = features.filter(({ properties: p, geometry }) => KINDS[p.phenomena] && p.significance === 'W' && geometry)
      .flatMap(({ properties: p, geometry }) => geometry.coordinates.map(([ring]) => {
        const middle = k => (Math.min(...ring.map(at => at[k])) + Math.max(...ring.map(at => at[k]))) / 2;
        const lon = middle(0) * RAD, lat = middle(1) * RAD;
        return {
          kind: p.phenomena, ring, lon, lat, end: new Date(p.expire_utc), url: p.href,
          radius: Math.max(...ring.map(at => Math.hypot((at[0] * RAD - lon) * Math.cos(lat), at[1] * RAD - lat))),
          notes: [
            p.is_emergency && 'Tornado emergency',
            p.phenomena === 'TO' && p.tornadotag === 'OBSERVED' && 'Tornado observed',
            p.phenomena === 'SV' && p.tornadotag === 'POSSIBLE' && 'Tornado possible',
            p.windtag && `Wind up to ${Math.round(p.windtag)} mph (${Math.round(p.windtag * 1.609 / 5) * 5} km/h)`,
            p.hailtag && `Hail up to ${p.hailtag} in (${(p.hailtag * 2.54).toFixed(1)} cm)`,
          ].filter(Boolean),
        };
      }));
    this.draw();
  }

  /** Outlines of the warnings still in force. */
  draw() {
    this.list = this.all.filter(w => w.end > Date.now()).sort((a, b) => (a.kind === 'TO') - (b.kind === 'TO')); // tornadoes on top
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    for (const { kind, bounds, pieces } of pack(this.list.map(w => ({ kind: w.kind, points: w.ring.flat() })), 360)) this.group.add(lineMesh(pieces, bounds, this.materials[kind], 21));
  }

  /** Drop the ones that have run out. Returns whether any did. */
  expire() {
    if (this.list.every(w => w.end > Date.now())) return false;
    this.draw();
    return true;
  }

  visible() { return this.group.visible && this.list.length > 0; }

  /** Small diamonds, until the outlines are large enough to see. */
  paint(pen, view, taken) {
    for (const w of this.list) {
      const at = view.project(w.lon, w.lat), size = w.radius * view.scale, half = Math.max(6, size);
      if (at.facing < .05) continue;
      if (size < 40) taken.push([at.x - half, at.y - half, at.x + half, at.y + half]); // no names on top
      if (size > 9) continue;
      pen.fillStyle = KINDS[w.kind].ink;
      pen.beginPath();
      for (const [x, y] of [[0, -4], [4, 0], [0, 4], [-4, 0]]) pen.lineTo(at.x + x, at.y + y);
      pen.fill();
    }
  }

  /** For the card: a function that describes the warning at a screen position, or null. reach is in pixels. */
  about(point, view, reach) {
    if (!this.visible()) return null;
    const place = view.unproject(...point), covers = place && this.list.filter(w => inside(place.lon / RAD, place.lat / RAD, w.ring));
    const w = covers?.find(w => w.kind === 'TO') ?? covers?.[0] ?? nearest(this.list, point, view, reach);
    return w ? () => this.describe(this.list.find(now => now.url === w.url)) : null;
  }

  describe(w) {
    return w && this.group.visible ? { title: KINDS[w.kind].title, lines: [...w.notes, `In force until ${time.format(w.end)} UTC`], link: { text: 'Read the warning', url: w.url } } : null;
  }
}

/** Whether a point is within a ring of points. */
export function inside(x, y, ring) {
  let within = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [ax, ay] = ring[i], [bx, by] = ring[j];
    if (ay > y !== by > y && x < (bx - ax) * (y - ay) / (by - ay) + ax) within = !within;
  }
  return within;
}
