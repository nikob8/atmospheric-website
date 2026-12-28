// What pilots report about turbulence: how rough or smooth it was, where, and how high. Such reports are
// mostly from the United States and from flights over the North Atlantic. tools/update_pilots.py makes the file.

import { Feed, ago } from './feed.js';
import { INK, bumps } from './flight-draw.js';
import { FONT, around, nearest, overlaps, write } from './overlay.js';
import { toVector } from './view.js';
import { feet } from './weather.js';

const RAD = Math.PI / 180;
const LAST = 3.5 * 3600000; // an older report is not shown. The file has those of three hours
const NEAR = 4000; // feet from the height of the map on the globe. Reports from further away are fainter
const CLOSE = 3.5; // the zoom from which the heights show too
const NAMES = ['No turbulence', 'Light turbulence', 'Light to moderate turbulence', 'Moderate turbulence', 'Moderate to severe turbulence', 'Severe turbulence', 'Extreme turbulence'];
const TYPES = { CHOP: 'chop: small, quick bumps', CAT: 'turbulence in clear air', LLWS: 'change of the wind near the ground' };
export const KEY = [['Light', INK.light], ['Moderate', INK.moderate], ['Severe', INK.severe], ['Smooth', INK.smooth]]; // for the menu
const recent = r => Date.now() - r.time < LAST;

export class Reports {
  hidden = false; // because the weather on the globe is that of another time, for the menu
  all = [];
  list = [];
  drawn = [];

  /** height() is that of the map on the globe, in feet, or null when it has none. */
  constructor(changed, height) {
    this.height = height;
    this.feed = new Feed('../data/pilot-reports.json', data => this.take(data), changed, 10, 120);
  }

  set on(on) { this.feed.on = on; }

  /** The file is described in tools/update_pilots.py. The roughest come first, to have the room. */
  take({ updated, reports }) {
    const made = Date.parse(updated);
    this.all = reports.map(([lon, lat, before, height, base, top, strength, often, type, aircraft, report]) => ({
      lon: lon * RAD, lat: lat * RAD, up: toVector(lon * RAD, lat * RAD), from: 0, time: made - before * 60000, height, base, top, strength, often, type, aircraft, report,
    })).sort((a, b) => b.strength - a.strength || b.time - a.time);
    this.list = this.all.filter(recent);
  }

  /** Drop the reports that have grown old. Returns whether there were any. */
  expire() {
    const before = this.list.length;
    this.list = this.list.filter(recent);
    return this.list.length < before;
  }

  visible() {
    const shown = this.feed.wanted && !this.hidden && this.list.length > 0;
    if (!shown) this.drawn = [];
    return shown;
  }

  /** Whether a report is from about the height of the map on the globe. */
  beside({ height, base, top }) {
    const map = this.height();
    return map === null || height === null || map > Math.min(height, base ?? height) - NEAR && map < Math.max(height, top ?? height) + NEAR;
  }

  paint(pen, view, taken) {
    this.drawn = [];
    pen.font = FONT(12);
    pen.textAlign = 'left';
    const shown = [...around(this.list, view, 0)].map(([r, at]) => ({ r, ...at, near: this.beside(r) })).sort((a, b) => b.near - a.near); // stable, so still the roughest first
    for (const { r, x, y, facing, near } of shown) {
      if (x < -20 || x > view.width + 20 || y < -20 || y > view.height + 20) continue;
      const height = view.level > CLOSE && r.height ? `${Math.round(r.height / 1000)}` : '', box = [x - 8, y - 8, x + (height ? 26 : 8), y + 8];
      if (overlaps(box, taken)) continue;
      taken.push(box);
      this.drawn.push(r);
      pen.globalAlpha = Math.min(1, (facing - .2) / .3) * (near ? 1 : .4);
      bumps(pen, x, y, r.strength);
      if (height) write(pen, height, x + 11, y, INK.smooth);
    }
  }

  /** The report drawn nearest to a screen position: { item, away }, or null. reach and away are in pixels. */
  at(point, view, reach) { return this.visible() && nearest(this.drawn, point, view, reach) || null; }

  /** For the card: a report in words, or null when it is no longer shown. */
  about({ report }) {
    const r = this.visible() && this.list.find(r => r.report === report);
    if (!r) return null;
    const how = r.strength ? [r.often, TYPES[r.type]].filter(Boolean).join(' ') : '', up = r.height ? ` at ${feet(r.height)}` : '';
    return {
      title: NAMES[r.strength],
      lines: [
        `Reported by a pilot ${ago(new Date(r.time))}${up}`,
        r.base && r.top && r.base < r.top && `It was from ${r.base.toLocaleString('en')} to ${r.top.toLocaleString('en')} ft`,
        how && `${how[0].toUpperCase()}${how.slice(1)}`,
        r.aircraft && `Aircraft type ${r.aircraft}`,
        r.report.replaceAll('-', '-\u2060'), // no new line after a minus
      ].filter(Boolean),
      link: { text: 'More from the Aviation Weather Center', url: 'https://aviationweather.gov/data/pirep/' },
    };
  }

  get note() {
    return `By pilots in the last 3 hours, mostly over the US and the North Atlantic. Those from about the height of the map stand out. ${this.feed.note}${this.feed.wanted && this.hidden ? '. Hidden while the forecast shows another time' : ''}`;
  }
}
