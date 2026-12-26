// Tropical cyclones around the world: where each one is now, the way it came,
// and where it is forecast to go.

import { Group } from 'three';
import { Feed, ago } from './feed.js';
import { lineMaterial, lineMesh } from './lines.js';
import { pack } from './outline-build.js';
import { FONT, nearest, overlaps, write } from './overlay.js';

const RAD = Math.PI / 180, KMH = 1.852, MPH = 1.15078;
const ICE = '#8fd8ff';

/** Saffir-Simpson, by wind in knots. */
function strength(knots) {
  if (knots === null) return 'Tropical cyclone';
  if (knots < 34) return 'Tropical depression';
  if (knots < 64) return 'Tropical storm';
  return `Category ${1 + [83, 96, 113, 137].filter(k => knots >= k).length} cyclone`;
}

const recent = c => Date.now() - Date.parse(c.at) < 30 * 3600000; // the updater's day, and some slack for its own delay
const five = x => Math.round(x / 5) * 5;

export class Cyclones {
  group = new Group();
  all = [];
  list = [];

  constructor(changed) {
    this.feed = new Feed('../data/cyclones.json', data => this.take(data), changed);
    this.group.visible = false;
    const line = dashed => lineMaterial({ color: [.36, .60, .74], width: 1.4, steady: true, dashed });
    this.materials = { track: line(false), ahead: line(true) };
  }

  set on(on) { this.group.visible = this.feed.on = on; }

  /** The file is described in tools/update_events.py. */
  take({ cyclones }) {
    this.all = cyclones;
    this.draw();
  }

  /** Storms with a recent position only, because the file may be old. */
  draw() {
    const cyclones = this.all.filter(recent);
    this.list = cyclones.map(c => ({
      ...c, lon: c.track.at(-1)[0] * RAD, lat: c.track.at(-1)[1] * RAD, time: new Date(c.at),
      speed: c.wind === null ? '' : `${five(c.wind * KMH)} km/h`,
    }));
    const lines = cyclones.flatMap(c => [{ kind: 'track', points: c.track.flat() }, { kind: 'ahead', points: [c.track.at(-1), ...c.ahead].flat() }]);
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    for (const { kind, bounds, pieces } of pack(lines.filter(l => l.points.length > 2), 360)) this.group.add(lineMesh(pieces, bounds, this.materials[kind], 21));
  }

  /** Drop the ones that have grown old. Returns whether any did. */
  expire() {
    if (this.list.every(recent)) return false;
    this.draw();
    return true;
  }

  visible() { return this.group.visible && this.list.length > 0; }

  /** The turning symbol of weather maps, with the name and wind beside it. */
  paint(pen, view, taken) {
    for (const c of this.list) {
      const at = view.project(c.lon, c.lat);
      if (at.facing < .05) continue;
      pen.globalAlpha = Math.min(1, at.facing / .3);
      symbol(pen, at.x, at.y, c.lat < 0, c.wind >= 64);
      const lines = c.speed ? [c.name, c.speed] : [c.name];
      pen.font = FONT(15);
      const wide = Math.max(...lines.map(l => pen.measureText(l).width)), left = at.x + 16 + wide > view.width - 8;
      const box = left ? [at.x - 20 - wide, at.y - 18, at.x + 13, at.y + 18] : [at.x - 13, at.y - 18, at.x + 20 + wide, at.y + 18];
      if (overlaps(box, taken)) { taken.push([at.x - 13, at.y - 13, at.x + 13, at.y + 13]); continue; }
      taken.push(box);
      pen.textAlign = left ? 'right' : 'left';
      lines.forEach((line, i) => write(pen, line, at.x + (left ? -16 : 16), at.y + (i - (lines.length - 1) / 2) * 16, i ? '#8aa3b2' : '#dff3ff'));
    }
  }

  /** For the card: a function that describes a storm as it is now, or gives null once it is gone. */
  describer({ id }) {
    return () => {
      const c = this.group.visible && this.list.find(c => c.id === id);
      return c ? this.describe(c) : null;
    };
  }

  describe(c) {
    return {
      title: c.name,
      lines: [
        strength(c.wind),
        ...(c.speed ? [`Wind ${c.speed} (${Math.round(c.wind)} kt, ${five(c.wind * MPH)} mph)`] : []),
        `Position from ${ago(c.time)}`,
      ],
      link: c.link && { text: `More from ${c.source}`, url: c.link },
    };
  }

  /** The describer() of the cyclone at a screen position, or null. reach is in pixels. */
  about(point, view, reach) {
    const c = this.visible() && nearest(this.list, point, view, reach);
    return c ? this.describer(c) : null;
  }
}

/** Two curved arms round a ring, turning the way the wind does; filled from hurricane strength. */
function symbol(pen, x, y, south, strong) {
  pen.save();
  pen.translate(x, y);
  if (!south) pen.scale(-1, 1);
  for (const [color, width] of [['#000', 5], [ICE, 1.8]]) {
    pen.strokeStyle = pen.fillStyle = color;
    pen.lineWidth = width;
    pen.beginPath();
    pen.arc(0, 0, 4.5, 0, 2 * Math.PI);
    if (strong) pen.fill();
    pen.stroke();
    for (const turn of [0, Math.PI]) {
      pen.beginPath();
      pen.ellipse(4.5 * Math.cos(turn) - 7 * Math.cos(turn), 0, 7, 10.5, 0, turn, turn - Math.PI / 2.2, true);
      pen.stroke();
    }
  }
  pen.restore();
}
