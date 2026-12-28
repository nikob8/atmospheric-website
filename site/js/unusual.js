// Unusual events: places where the forecast of the weather or the air goes beyond what has been there at this time of year, where
// satellites see more fires than ever around the date, and where many news sites say that something out of the ordinary is
// going on. Each has a red circle with rings that spread from it, and a card. tools/update_unusual.py finds them, and
// describes its file.

import { Group } from 'three';
import { Feed, clock } from './feed.js';
import { AHEAD } from './forecast.js';
import { nearest } from './overlay.js';
import { REACH, pulseMaterial, pulseMesh } from './pulses.js';
import { toVector } from './view.js';

const RAD = Math.PI / 180, HOUR = 3600000, DAY = 24 * HOUR;
const KMH = 3.6, MPH = 2.23694, INCH = 25.4;
const ROWS = 6; // in the menu
const SOON = 1.5 * DAY; // what begins later than this stands out less

const tidy = text => text.replaceAll('-', '−').replaceAll(' ', '\u00a0'); // a number stays on one line with its unit
const round = x => Math.round(x) || 0; // never minus zero
const degrees = x => tidy(`${round(x)} °C (${round(x * 1.8 + 32)} °F)`);
const apart = x => tidy(`${round(x)} °C (${round(x * 1.8)} °F)`);
const water = x => tidy(`${round(x)} mm (${(x / INCH).toFixed(1)} in)`);
const depth = x => tidy(`${round(x)} cm (${round(x / INCH * 10)} in)`); // of snow, from mm of water
const speed = x => tidy(`${round(x * KMH)} km/h (${round(x * MPH)} mph)`);
const count = x => (x < 100 ? round(x) : round(x / 10) * 10).toLocaleString('en');
const particles = x => tidy(`${round(x).toLocaleString('en')} µg/m³`);
// What the United States call the air by its PM2.5 of a day. Under the first, nothing gets a circle.
const verdict = x => x < 55.5 ? 'unhealthy for sensitive people' : x < 125.5 ? 'unhealthy' : x < 225.5 ? 'very unhealthy' : 'hazardous';
const heat = { than: 'More than ever', most: 'most', layer: 'fires', value: (x, normal) => `About ${count(x)} hot spots seen by each satellite all around there. ${count(normal) === '0' ? 'None' : `About ${count(normal)}`} would be normal`, record: count };
const foul = {
  than: 'More than the model ever had', most: 'most', layer: 'air', record: particles,
  value: (x, normal, day) => `${day ? `Worst on ${day}: about` : 'About'} ${particles(x)} of fine particles all around there, and more in places, by a model of NASA. As the mean of a day that is ${verdict(x)}. Normal is ${particles(normal)}`,
};

// The kinds. name: for what the forecast shows, and short: for the menu, and for what only the news says. than: how it
// compares with all there was, and most: what the record is. layer: what to switch on to see it. value: what the forecast says, or what was seen.
const KINDS = {
  heat: { name: 'Unusual heat', short: 'Heat', than: 'Hotter than ever', most: 'hottest', layer: 'temperature', value: (x, normal) => `Up to ${degrees(x)}, ${apart(x - normal)} above normal`, record: degrees },
  warmth: { name: 'Unusual warmth', short: 'Warmth', than: 'Warmer than ever', most: 'warmest', layer: 'temperature', value: (x, normal) => `Up to ${degrees(x)}, ${apart(x - normal)} above normal`, record: degrees },
  cold: { name: 'Unusual cold', short: 'Cold', than: 'Colder than ever', most: 'coldest', layer: 'temperature', value: (x, normal) => `Down to ${degrees(x)}, ${apart(normal - x)} below normal`, record: degrees },
  rain: { name: 'Unusually heavy rain', short: 'Heavy rain', than: 'More than ever', most: 'most', layer: 'precipitation', value: x => `About ${water(x)} in a day all around there, and more in places`, record: water },
  snow: { name: 'Unusually heavy snow', short: 'Heavy snow', than: 'More than ever', most: 'most', layer: 'precipitation', value: x => `About ${depth(x)} of fresh snow in a day all around there, and more in places`, record: depth },
  wind: { name: 'Unusually strong wind', short: 'Strong wind', than: 'Stronger than ever', most: 'strongest', layer: 'wind', value: x => `Wind of ${speed(x)}, and more in gusts`, record: speed },
  low: { name: 'Unusually deep low', short: 'Deep low', than: 'Lower than ever', most: 'lowest', layer: 'pressure', value: (x, normal) => `Pressure down to ${round(x)} mb, ${round(normal - x)} mb below normal`, record: x => `${round(x)} mb` },
  high: { name: 'Unusually high pressure', short: 'High pressure', than: 'Higher than ever', most: 'highest', layer: 'pressure', value: (x, normal) => `Pressure up to ${round(x)} mb, ${round(x - normal)} mb above normal`, record: x => `${round(x)} mb` },
  fire: { ...heat, name: 'Unusually many fires', short: 'Fires', action: 'Show the fires' },
  volcano: { ...heat, name: 'Unusually active volcano', short: 'Volcano', action: 'Show its heat' },
  smoke: { ...foul, name: 'Unusually thick smoke', short: 'Smoke' },
  dust: { ...foul, name: 'Unusually thick dust', short: 'Dust' },
  air: { ...foul, name: 'Unusually bad air', short: 'Bad air' },
  storm: { short: 'Storm' },
  flood: { short: 'Flooding' },
  drought: { short: 'Drought' },
};

const date = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const list = words => words.length < 2 ? words.join() : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`;

/** Today, 29 Dec, or 29 Dec to 1 Jan. The days are those of UTC, and until is when the last one ends. */
function days({ from, until }) {
  const first = date.format(from), last = date.format(until - 1);
  return from <= Date.now() ? date.format(Date.now()) === last ? 'Today' : `Now, until ${last}` : first === last ? first : `${first} to ${last}`;
}

export class Unusual {
  group = new Group();
  all = [];
  list = [];

  constructor(changed) {
    this.calm = matchMedia('(prefers-reduced-motion: reduce)');
    this.feed = new Feed('../data/unusual.json', data => this.take(data), changed);
    this.group.visible = false;
    this.material = pulseMaterial(this.calm.matches);
  }

  set on(on) { this.group.visible = this.feed.on = on; }

  take({ events, since }) { // an older file has since only once, for all events
    this.all = events.map(event => ({ since, ...event, lon: event.at[0] * RAD, lat: event.at[1] * RAD, from: Date.parse(event.from), until: Date.parse(event.until), kind: KINDS[event.kind] })).filter(({ kind }) => kind);
    this.draw();
  }

  /** Only those that are not over, because the file may be old. */
  draw() {
    this.list = this.all.filter(({ until }) => until > Date.now());
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    if (this.list.length) this.group.add(pulseMesh(this.list.map(({ lon, lat, from }) => ({ up: toVector(lon, lat), force: from - Date.now() < SOON ? 1 : .35 })), this.material, 22));
  }

  /** Drop those that are over. Returns whether any was. */
  expire() {
    if (this.list.every(({ until }) => until > Date.now())) return false;
    this.draw();
    return true;
  }

  /** Called before each frame. now: in milliseconds. */
  update(view, now) {
    this.material.uniforms.time.value = now / 1000 % 3600;
    // Whether rings are spreading where they can be seen, so that frames are needed even when nothing else changes.
    this.alive = this.group.visible && !this.calm.matches && this.list.some(({ lon, lat }) => {
      const { x, y, facing } = view.project(lon, lat);
      return facing > 0 && x > -REACH && y > -REACH && x < view.width + REACH && y < view.height + REACH;
    });
  }

  title({ kind, where, value }) { return `${value === undefined ? kind.short : kind.name} ${where}`; }

  /** For the menu: the most unusual ones, in few words. */
  get rows() {
    return this.list.slice(0, ROWS).map(event => ({
      event, name: `${event.kind.short} ${event.where}`, detail: event.from <= Date.now() ? 'now' : date.format(event.from),
    }));
  }

  /** The event at a screen position: { item, away }, or null. reach and away are in pixels. */
  at(point, view, reach) { return this.group.visible && nearest(this.list, point, view, reach) || null; }

  /** For the card: a function that describes an event as it is now, or gives null once it is gone. show(event) turns the globe and its layers to it. */
  describer({ id }, show) {
    return () => {
      const event = this.group.visible && this.list.find(event => event.id === id);
      return event ? this.describe(event, show) : null;
    };
  }

  describe(event, show) {
    const { kind, name, day, value, normal, record, year, since, rate, also = [], models = [], checked = [], reports, news = [] } = event, live = kind.layer === 'fires', lines = [], peak = Date.parse(event.peak) - Date.now();
    if (value === undefined) lines.push('In the news now', `${reports} news sites call it out of the ordinary`);
    else {
      const others = checked.filter(model => !models.includes(model)), more = also.filter(({ kind }) => KINDS[kind]).map(({ kind, value }) => `${KINDS[kind].short.toLowerCase()}${KINDS[kind].layer === 'air' ? `, with about ${particles(value)} of fine particles (${verdict(value)})` : ''}`);
      lines.push(live ? `${name ? `The heat of ${name}, in` : 'In'} the ${peak > -3 * HOUR ? 'last 24 hours' : `24 hours up to ${clock(Date.parse(event.peak))}`}` : days(event), kind.value(value, normal, day && date.format(Date.parse(day))), `${kind.than} around this date since ${since}. The ${kind.most} so far: ${kind.record(record)}, in ${year}`);
      if (more.length) lines.push(`Also unusual there: ${list(more)}`);
      const often = rate < 1.5 ? 'one' : rate < 20 ? round(rate) : round(rate / 10) * 10;
      lines.push(`Worldwide, about ${often} a year ${often === 'one' ? 'is' : 'are'} this extreme${live ? '' : `. Forecast by ${list(models)}${others.length ? `, not by ${list(others)}` : ''}`}`);
    }
    // Bad air is that of a whole day, so it is still worth a look after its worst hour.
    return {
      title: this.title(event), lines,
      links: news.map(({ title, site, url, at }) => ({ text: title, by: site, at: new Date(at), url })),
      action: show && kind.layer && (live || peak > (kind.layer === 'air' ? -DAY : -HOUR) && peak < AHEAD) ? { text: kind.action ?? 'Show it in the forecast', go: () => show(event) } : null,
    };
  }
}
