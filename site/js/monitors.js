// What monitors on the ground measure of the air quality, to compare with the model: circles in the colours that the
// model has for the same amount. Where a circle does not stand out from what is around it, the two agree. The card has both numbers for the
// same hour. The farther you zoom in, the more monitors show. tools/update_monitors.py makes the file, and says from which zoom each does.

import { Feed } from './feed.js';
import { FONT, around, nearest, overlaps, write } from './overlay.js';
import { MIN_DIST, toVector } from './view.js';
import { AIR } from './weather-draw.js';

const RAD = Math.PI / 180, HOUR = 3600000;
const LAST = 8 * HOUR; // an hour that began longer ago is not shown
const MODEL = 'GEOS-CF';
const RINGS = { 'Sensor.Community': '#5fb4cc' }, OFFICIAL = '#dfe5ea', INK = '#e8ecef';
export const KEY = [['Official monitors', OFFICIAL], ['Citizen sensors', RINGS['Sensor.Community']]]; // for the menu
const hour = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });
const countries = new Intl.DisplayNames('en', { type: 'region', fallback: 'none' });
const recent = m => Date.now() - m.time < LAST;

/** An amount in words, without its unit. */
const much = (x, under) => x < under ? `under ${under}` : x < 9.95 && x % 1 ? x.toFixed(1) : Math.round(x).toLocaleString('en');

export class Monitors {
  hidden = false; // because the air on the globe is that of another time, for the menu
  lists = {}; // for each kind in AIR, sorted by when they appear
  drawn = [];

  /** kind() says which kind in AIR to show. */
  constructor(kind, changed) {
    this.kind = kind;
    this.feed = new Feed('../data/monitors.json', data => this.take(data), changed);
  }

  set on(on) { this.feed.on = on; }

  /** The file is described in tools/update_monitors.py. */
  take({ last, sources, monitors, kinds }) {
    const start = Date.parse(last);
    this.sources = sources.map(([name, note, url]) => ({ name, note, url }));
    const places = monitors.map(([id, name, place, by, lon, lat, source]) => ({ id, name, place, by, lon: lon * RAD, lat: lat * RAD, up: toVector(lon * RAD, lat * RAD), source: this.sources[source], has: {} }));
    this.all = Object.fromEntries(Object.entries(AIR).map(([kind, { along, ramp }]) => [kind, (kinds[kind] ?? []).map(([i, from, back, value, model]) => {
      const place = places[i], color = `rgb(${ramp.at(along(Math.max(0, value))).slice(0, 3).map(x => Math.round(x * 255)).join(' ')})`;
      return place.has[kind] = { ...place, kind, from, time: start - back * 60000, value, model, color };
    })]));
    this.expire();
  }

  /** Drop what has grown old. Returns whether there was any. */
  expire() {
    const count = () => Object.values(this.lists).reduce((sum, list) => sum + list.length, 0), before = count();
    this.lists = Object.fromEntries(Object.entries(this.all ?? {}).map(([kind, list]) => [kind, list.filter(recent)]));
    return count() !== before;
  }

  get list() { return this.lists[this.kind()] ?? []; }

  visible() {
    const shown = this.feed.wanted && !this.hidden && this.list.length > 0;
    if (!shown) this.drawn = [];
    return shown;
  }

  paint(pen, view, taken) {
    const level = view.dist < MIN_DIST * 1.001 ? Infinity : view.level, others = [...taken], { under } = AIR[this.kind()]; // as close as it gets, all show
    const size = 3.3 + 1.7 * Math.min(1, Math.max(0, (level - 1.5) / 3));
    this.drawn = [];
    for (const [m, { x, y, facing }] of around(this.list, view, level)) {
      if (x < -5 || x > view.width + 5 || y < -5 || y > view.height + 5) continue;
      const box = [x - size - 1, y - size - 1, x + size + 1, y + size + 1];
      if (overlaps(box, others)) continue;
      taken.push(box);
      this.drawn.push(m);
      pen.globalAlpha = Math.min(1, (facing - .2) / .3);
      pen.beginPath();
      pen.arc(x, y, size, 0, 7);
      pen.lineWidth = 3.4;
      pen.strokeStyle = '#000';
      pen.stroke();
      pen.fillStyle = m.color;
      pen.fill();
      pen.lineWidth = 1.1;
      pen.strokeStyle = RINGS[m.source.name] ?? OFFICIAL;
      pen.stroke();
      m.at = [x, y];
    }
    pen.font = FONT(12);
    pen.textAlign = 'left';
    for (const m of this.drawn) { // the numbers, where there is room, once all the circles have theirs
      const [x, y] = m.at, text = m.value < under ? '0' : much(m.value, under), box = [x + size + 1, y - 7, x + size + 6 + (m.wide ??= pen.measureText(text).width), y + 7];
      if (overlaps(box, taken)) continue;
      taken.push(box);
      pen.globalAlpha = Math.min(1, (view.project(m.lon, m.lat).facing - .2) / .3);
      write(pen, text, x + size + 4, y, INK);
    }
  }

  /** The monitor drawn nearest to a screen position: { item, away }, or null. reach and away are in pixels. */
  at(point, view, reach) { return this.visible() && nearest(this.drawn, point, view, reach) || null; }

  /** What one measured and what the model has, for the line under the pointer. */
  read({ name, kind, value, model }) {
    const { name: what, unit, under } = AIR[kind];
    return `${name}: ${what} ${much(value, under)} ${unit} measured${model === null ? '' : `, ${much(model, under)} by ${MODEL}`}`;
  }

  /** For the card: all that a monitor measures, or null when it no longer does. */
  about({ id, source }) {
    const all = this.visible() ? Object.keys(AIR).map(kind => this.lists[kind].find(m => m.id === id && m.source.name === source.name)).filter(Boolean) : [], picked = this.kind();
    if (!all.length) return null;
    const { name, place, by } = all[0], times = [...new Set(all.map(({ time }) => time))].sort((a, b) => b - a);
    const span = time => `${hour.format(time)} to ${hour.format(time + HOUR)} UTC`;
    return {
      title: name,
      lines: [
        place.replace(/\b[A-Z]{2}$/, code => countries.of(code) ?? code),
        ...all.sort((a, b) => (b.kind === picked) - (a.kind === picked)).map(({ kind, value, model, time }) => {
          const { words, unit, under } = AIR[kind];
          return `${words}: ${much(value, under)} ${unit} measured${model === null ? '' : `, ${much(model, under)} by ${MODEL}`}${times.length > 1 ? `, ${span(time)}` : ''}`;
        }),
        `Mean of ${times.length > 1 ? 'an hour' : span(times[0])}. ${source.note}`,
        by && `Measured by ${by}`,
      ].filter(Boolean),
      link: { text: `From ${source.name}`, url: source.url.replace('{lat}', (all[0].lat / RAD).toFixed(3)).replace('{lon}', (all[0].lon / RAD).toFixed(3)) },
    };
  }

  /** For the menu: how the two compare, on average for each network. */
  get note() {
    const { feed, list } = this, { name, unit, under } = AIR[this.kind()], said = [];
    for (const source of feed.fresh ? this.sources : []) {
      const pairs = list.filter(m => m.source === source && m.model !== null), mean = which => much(pairs.reduce((sum, m) => sum + m[which], 0) / pairs.length, under);
      if (pairs.length > 20) said.push(`${source.name}: ${mean('value')} ${unit} on average at ${pairs.length.toLocaleString('en')} places, where ${MODEL} has ${mean('model')}. `);
    }
    return `Circles: ${name} as measured on the ground, in the same colours. ${said.join('')}${feed.note}${feed.wanted && this.hidden ? '. Hidden while the forecast shows another time' : ''}`;
  }
}
