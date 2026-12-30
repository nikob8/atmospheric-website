// Where severe thunderstorms are expected in the United States, today and in the next seven days: the
// outlook that the forecasters of the Storm Prediction Center write several times a day. Each of its days goes from
// 12 UTC to 12 UTC. tools/update_outlook.py makes the file.
//
// An area is a line around it and a veil of the same colour, which lies over the clouds and under the radar.

import { ClampToEdgeWrapping, Group, LinearFilter, LinearMipmapLinearFilter, NoColorSpace, Texture, Vector4 } from 'three';
import { inside } from './alerts.js';
import { Feed, ago, clock } from './feed.js';
import { lineMaterial, lineMesh } from './lines.js';
import { decode, pack } from './outline-build.js';
import { FONT, overlaps, write } from './overlay.js';
import { LOOK } from './picture.js';
import { surface } from './surface.js';
import { choose } from './timebar.js';

const $ = id => document.getElementById(id);
const RAD = Math.PI / 180;
const RISKS = [ // the names of the Storm Prediction Center and, a little lighter for a black globe, its colours
  { name: 'Thunder', color: [.42, .58, .47], veil: .10 }, { name: 'Marginal', color: [.33, .74, .37], veil: .2 }, { name: 'Slight', color: [.95, .80, .30], veil: .2 },
  { name: 'Enhanced', color: [.97, .56, .20], veil: .24 }, { name: 'Moderate', color: [.95, .27, .25], veil: .28 }, { name: 'High', color: [.93, .35, .88], veil: .3 },
];
const HAZARDS = { // each with what it means that it has an intensity level, and how many of those there are
  tornado: ['tornado', 'Tornadoes could be strong', 3], wind: ['damaging wind', 'Wind could be very strong', 3], hail: ['large hail', 'Hail could be very large', 2], any: ['severe weather', 'It could be very severe', 2],
};
const WHY = { 'too uncertain': 'too uncertain to say', 'too low': 'severe storms unlikely', none: 'no area marked' };
const AHEAD = 12 * 3600000; // how long a file may be used
const DAYS = 8;    // today and the next seven. In the morning the file has one more, before today is over
const LONG = .5;   // degrees: a longer line is cut into pieces, so that it follows the Earth as the veil does
const FINE = 2048; // pixels across the veil
const ink = ([r, g, b]) => `rgb(${[r, g, b].map(part => Math.round(part * 255))})`;
const weekday = new Intl.DateTimeFormat('en-GB', { weekday: 'short', timeZone: 'UTC' });
const date = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' });

export const KEY = RISKS.map(({ name, color }) => [name, ink(color)]); // for the menu

export class Outlook {
  group = new Group();
  all = [];
  days = [];     // those that are not over
  layout = '';   // of the panel
  picked = null; // the end of the one on the globe, or null for the first
  mesh = surface({
    order: 1.6,
    uniforms: { map: { value: null }, box: { value: new Vector4(0, 0, 1, 1) } },
    paint: `
      uniform sampler2D map;
      uniform vec4 box; // west, north, width and height, in radians
      ${LOOK}
      vec4 paint(vec3 p, float h, float edge) {
        vec2 at = vec2(atan(p.x, p.z) - box.x, box.y - atan(p.y, length(p.xz))) / box.zw;
        if (at.x < 0. || at.x > 1. || at.y < 0. || at.y > 1.) return vec4(0.);
        return looks(map, at, spread(p) * 6.283185307 / box.z) * edge;
      }`,
  });

  /** moved() is called when its panel appears, goes away or changes size. */
  constructor(changed, moved) {
    this.changed = changed;
    this.moved = moved;
    this.feed = new Feed('../data/storm-outlook.json', data => this.take(data), changed, 10, AHEAD / 60000);
    this.group.visible = this.mesh.visible = false;
    this.materials = RISKS.map(({ color }, risk) => lineMaterial({ color, width: risk ? 1.4 : 1, steady: true, over: true }));
  }

  set on(on) {
    this.group.visible = this.feed.on = on;
    this.picked = this.led = null;
    this.draw();
  }

  /** The file is described in tools/update_outlook.py. start is when a day begins, while from is later once today's outlook was issued again, and in the night already on the next date. */
  take({ updated, days }) {
    const read = ({ rings, ...area }) => ({ ...area, rings: rings.map(pairs) });
    this.good = Date.parse(updated) + AHEAD;
    this.all = days.map(day => ({
      ...day, from: day.from * 1000, until: day.until * 1000, start: (day.until - 86400) * 1000, issued: day.issued * 1000, areas: day.areas.map(read),
      chances: Object.entries(day.chances).map(([hazard, parts]) => ({ hazard, parts: parts.map(read) })),
    }));
    this.draw();
  }

  current() { return this.group.visible ? this.all.filter(({ until }) => until > Date.now() && this.good > Date.now()).slice(0, DAYS) : []; }

  /** Drop the days that are over. Returns whether there were any. */
  expire() {
    const now = this.current();
    if (now.length === this.days.length && now[0]?.until === this.days[0]?.until) return false;
    this.draw();
    return true;
  }

  /** The day on the globe, or undefined. */
  get day() { return this.days.find(({ until }) => until === this.picked) ?? this.days[0]; }

  pick(until) {
    this.picked = until;
    this.draw();
    this.changed();
  }

  /** Go to the day that a time of the forecast is in, when that is another day than before. So one that was picked by hand stays while the time goes on. */
  follow(time) {
    const day = this.days.find(({ until }) => time < until);
    if (!day || day.until === this.led) return;
    const over = this.led && this.led <= Date.now(); // the last one ended by itself, and nobody moved the time
    this.led = day.until;
    if (day !== this.day && !over) this.pick(day.until);
  }

  draw() {
    this.days = this.current();
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    const areas = this.day?.areas ?? [];
    this.mesh.visible = areas.length > 0;
    if (!areas.length) return;
    const rings = areas.flatMap(({ risk, rings }) => rings.map(ring => ({ kind: risk, points: bent(ring).flat() })));
    for (const { kind, bounds, pieces } of pack(rings, 360)) this.group.add(lineMesh(pieces, bounds, this.materials[kind], 20.3 + kind / 100)); // the highest risk on top
    this.veil(areas);
  }

  /** The areas as a picture, each over the one that it is in. */
  veil(areas) {
    const all = areas.flatMap(({ rings }) => rings.flat()), [west, south] = [0, 1].map(k => Math.min(...all.map(at => at[k])) - 1), [east, north] = [0, 1].map(k => Math.max(...all.map(at => at[k])) + 1);
    const canvas = document.createElement('canvas'), pen = canvas.getContext('2d'), scale = FINE / Math.max(east - west, north - south);
    canvas.width = Math.ceil((east - west) * scale);
    canvas.height = Math.ceil((north - south) * scale);
    for (const { risk, rings } of areas) {
      pen.beginPath();
      for (const ring of rings) {
        ring.forEach(([lon, lat], i) => pen[i ? 'lineTo' : 'moveTo']((lon - west) * scale, (north - lat) * scale));
        pen.closePath();
      }
      pen.globalCompositeOperation = 'destination-out'; // or the veils would add up
      pen.fillStyle = '#000';
      pen.fill('evenodd');
      pen.globalCompositeOperation = 'lighter';
      pen.fillStyle = `rgb(${RISKS[risk].color.map(part => Math.round(part * 255)).join(' ')} / ${RISKS[risk].veil})`;
      pen.fill('evenodd');
    }
    const { map, box } = this.mesh.material.uniforms;
    map.value?.dispose();
    map.value = Object.assign(new Texture(canvas), {
      colorSpace: NoColorSpace, flipY: false, premultiplyAlpha: true, wrapS: ClampToEdgeWrapping, wrapT: ClampToEdgeWrapping, magFilter: LinearFilter, minFilter: LinearMipmapLinearFilter, generateMipmaps: true, needsUpdate: true,
    });
    box.value.set(west * RAD, north * RAD, canvas.width / scale * RAD, canvas.height / scale * RAD);
  }

  // Words

  visible() { return this.group.visible && !!this.day?.areas.length; }

  /** The name of each risk, or its chance, in the middle of its area, once there is room. */
  paint(pen, view, taken) {
    pen.font = FONT(13);
    pen.textAlign = 'center';
    for (const { risk, percent, names } of this.day.areas.toReversed()) {
      const text = percent ? `${percent}%` : RISKS[risk].name, half = pen.measureText(text).width / 2;
      for (const [lon, lat, radius] of names) {
        const { x, y, facing } = view.project(lon * RAD, lat * RAD), box = [x - half - 4, y - 9, x + half + 4, y + 9];
        if (facing < .2 || radius * RAD * view.scale < half * .8 + 4 || overlaps(box, taken)) continue;
        taken.push(box);
        pen.globalAlpha = Math.min(1, (facing - .2) / .3);
        write(pen, text, x, y, ink(RISKS[risk].color));
      }
    }
  }

  /** The highest risk at a place, or undefined. */
  at({ lon, lat }) { return this.visible() ? this.day.areas.findLast(({ rings }) => inside(lon / RAD, lat / RAD, rings)) : undefined; }

  /** For the line under the pointer, and for a card about something else at a place. */
  read(place) {
    const area = this.at(place);
    return !area ? '' : area.percent ? `${area.percent}% severe storms` : area.risk ? `${RISKS[area.risk].name} risk` : 'Thunderstorms possible';
  }

  line(place) {
    const said = this.read(place);
    return said && `Storm outlook for ${date.format(this.day.start).replace(',', '')}: ${said[0].toLowerCase()}${said.slice(1)}`;
  }

  /** The card about a place, or null. name: how to call the place. */
  about(place, name) {
    const area = this.at(place), { day } = this;
    if (!area) return null;
    const { risk, percent } = area, found = day.chances.map(({ hazard, parts }) => {
      const here = parts.filter(({ rings }) => inside(place.lon / RAD, place.lat / RAD, rings));
      return { hazard, percent: here.findLast(part => part.percent)?.percent, level: here.findLast(part => part.level)?.level };
    }).filter(({ percent }) => percent);
    return {
      title: percent ? 'Severe storms possible' : risk ? `${RISKS[risk].name} risk of severe storms` : 'Thunderstorms possible',
      lines: [
        percent ? `${percent}% chance within 25 miles (40 km)` : risk ? `Level ${risk} of 5` : 'Severe ones are unlikely',
        found.length && `Within 25 miles (40 km): ${found.map(({ hazard, percent }) => `${HAZARDS[hazard][0]} ${percent}%`).join(', ')}`,
        ...found.filter(({ level }) => level).map(({ hazard, level }) => `${HAZARDS[hazard][1]} (intensity level ${level} of ${HAZARDS[hazard][2]})`),
        name,
        `Outlook from ${clock(day.from).slice(0, -4)} to ${clock(day.until)}, issued ${ago(day.issued)}`,
      ].filter(Boolean),
      link: { text: 'Read the outlook', url: day.url },
    };
  }

  /** The worst of a day in a few words. */
  worst({ areas, why }) {
    const { risk, percent } = areas.at(-1) ?? {};
    if (percent) return `severe storms possible, ${percent}%`;
    return risk ? `up to ${RISKS[risk].name.toLowerCase()} risk` : risk === 0 ? 'severe storms unlikely' : WHY[why] ?? 'no thunderstorms expected';
  }

  get note() {
    return `Where forecasters expect severe thunderstorms, for today and the next 7 days, each from 12:00 to 12:00 UTC. ${this.feed.note}`;
  }

  /** The panel to pick a day from, and what is expected then. */
  refresh() {
    const { days, day } = this, was = this.layout;
    $('outlook').hidden = !day;
    if (day) {
      $('outlook-words').textContent = `Outlook, ${date.format(day.start).replace(',', '')}: ${this.worst(day)}`;
      choose($('outlook-row'), days.map(({ start, until }) => ({ id: `${until}`, name: start <= Date.now() ? 'Now' : weekday.format(start) })), `${day.until}`, until => this.pick(+until));
    }
    this.layout = day ? `${days.length} ${$('outlook-words').textContent}` : '';
    if (this.layout !== was) this.moved();
  }
}

function pairs(text) {
  const flat = decode(text, 100);
  return Array.from({ length: flat.length / 2 }, (_, i) => [flat[2 * i], flat[2 * i + 1]]);
}

/** A ring with points in between where they are far apart. */
function bent(ring) {
  return ring.flatMap(([lon, lat], i) => {
    if (!i) return [[lon, lat]];
    const [x, y] = ring[i - 1], n = Math.ceil(Math.max(Math.abs(lon - x), Math.abs(lat - y)) / LONG);
    return Array.from({ length: n }, (_, k) => [x + (lon - x) * (k + 1) / n, y + (lat - y) * (k + 1) / n]);
  });
}
