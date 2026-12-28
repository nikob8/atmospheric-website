// Unusual events: places where the weather or the air goes beyond what has been there at this time of year, where satellites see more
// fires than ever around the date, strong earthquakes, and where many news sites, or forecasters, say that something out of the ordinary is going on.
// Those of now have a red circle with rings that spread from it, those that are forecast a hollow one, and those of the last three weeks
// a small pale dot. Each has a card. tools/update_unusual.py finds them, and describes its file.

import { Group } from 'three';
import { Feed, clock } from './feed.js';
import { AHEAD } from './forecast.js';
import { nearby } from './overlay.js';
import { REACH, pulseMaterial, pulseMesh } from './pulses.js';
import { toVector } from './view.js';

const RAD = Math.PI / 180, HOUR = 3600000, DAY = 24 * HOUR;
const KMH = 3.6, MPH = 2.23694, INCH = 25.4;
const ROWS = 6, PAST_ROWS = 8; // in the menu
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
const time = minutes => tidy(minutes < 90 ? `${minutes} minutes` : `${(minutes / 60).toFixed(1).replace('.0', '')} hours`);
// What the United States call the air by its PM2.5 of a day. Under the first, nothing gets a circle.
const verdict = x => x < 55.5 ? 'unhealthy for sensitive people' : x < 125.5 ? 'unhealthy' : x < 225.5 ? 'very unhealthy' : 'hazardous';
const heat = { than: 'More than ever', most: 'most', layer: 'fires', value: (x, normal) => `About ${count(x)} hot spots seen by each satellite all around there. ${count(normal) === '0' ? 'None' : `About ${count(normal)}`} would be normal`, record: count };
const foul = {
  than: 'More than the model ever had', most: 'most', layer: 'air', record: particles,
  value: (x, normal, day, over) => `NASA’s model ${over ? 'had' : 'has'} about ${particles(x)} of fine particles all around there ${day ? `on ${day}, the worst day` : 'for a day'}. That is ${verdict(x)}. Normal is ${particles(normal)}`,
};

// The kinds. name: for what the forecast shows, and short: for the menu, and for what only the news says. than: how it
// compares with all there was, and most: what the record is. rare: for what only forecasters write about, if it is not name. layer: what to switch on to see it. value: what the forecast says, or what was seen.
const KINDS = {
  heat: { name: 'Unusual heat', short: 'Heat', than: 'Hotter than ever', most: 'hottest', layer: 'temperature', value: (x, normal) => `Up to ${degrees(x)}, ${apart(x - normal)} above normal`, record: degrees },
  warmth: { name: 'Unusual warmth', short: 'Warmth', than: 'Warmer than ever', most: 'warmest', layer: 'temperature', value: (x, normal) => `Up to ${degrees(x)}, ${apart(x - normal)} above normal`, record: degrees },
  cold: { name: 'Unusual cold', short: 'Cold', than: 'Colder than ever', most: 'coldest', layer: 'temperature', value: (x, normal) => `Down to ${degrees(x)}, ${apart(normal - x)} below normal`, record: degrees },
  rain: { name: 'Unusually heavy rain', short: 'Heavy rain', rare: 'Unusual rain', than: 'More than ever', most: 'most', layer: 'precipitation', value: x => `About ${water(x)} in a day all around there, and more in places`, record: water },
  snow: { name: 'Unusually heavy snow', short: 'Heavy snow', rare: 'Unusual snow', than: 'More than ever', most: 'most', layer: 'precipitation', value: x => `About ${depth(x)} of fresh snow in a day all around there, and more in places`, record: depth },
  wind: { name: 'Unusually strong wind', short: 'Strong wind', than: 'Stronger than ever', most: 'strongest', layer: 'wind', value: x => `Wind of ${speed(x)}, and more in gusts`, record: speed },
  low: { name: 'Unusually deep low', short: 'Deep low', than: 'Lower than ever', most: 'lowest', layer: 'pressure', value: (x, normal) => `Pressure down to ${round(x)} mb, ${round(normal - x)} mb below normal`, record: x => `${round(x)} mb` },
  high: { name: 'Unusually high pressure', short: 'High pressure', than: 'Higher than ever', most: 'highest', layer: 'pressure', value: (x, normal) => `Pressure up to ${round(x)} mb, ${round(x - normal)} mb above normal`, record: x => `${round(x)} mb` },
  fire: { ...heat, name: 'Unusually many fires', short: 'Fires', action: 'Show the fires' },
  volcano: { ...heat, name: 'Unusually active volcano', short: 'Volcano', action: 'Show its heat' },
  smoke: { ...foul, name: 'Unusually thick smoke', short: 'Smoke' },
  dust: { ...foul, name: 'Unusually thick dust', short: 'Dust', rare: 'Unusual dust' },
  air: { ...foul, name: 'Unusually bad air', short: 'Bad air' },
  storm: { short: 'Storm', rare: 'Unusual storm', layer: 'precipitation' },
  ice: { short: 'Ice storm', rare: 'Unusual ice', layer: 'precipitation' },
  flood: { short: 'Flooding', rare: 'Unusual flooding', layer: 'precipitation' },
  tornado: { short: 'Tornado' },
  drought: { short: 'Drought', rare: 'Unusual dryness' },
  fog: { short: 'Thick fog' },
  slide: { short: 'Landslide' },
  quake: { name: 'Strong earthquake', short: 'Earthquake', value: x => `Magnitude ${x.toFixed(1)}` },
  gas: { short: 'Gas leak or explosion' },
  sinkhole: { short: 'Sinkhole' },
  delay: { name: 'Long flight delays', short: 'Flight delays', layer: 'precipitation' },
  turbulence: { short: 'Plane in turbulence', place: 'The circle is where most articles place it, often where the flight started or was going to, and not where it happened' },
  whales: { short: 'Unusual whale or dolphin event' },
  sharks: { short: 'Unusual shark event' },
  fish: { short: 'Unusual sea life event' },
  jellyfish: { short: 'Unusual jellyfish event' },
  turtles: { short: 'Unusual turtle event' },
  seals: { short: 'Unusual seal or manatee event' },
  birds: { short: 'Unusual bird event' },
  insects: { short: 'Unusual insect event' },
  animals: { short: 'Unusual animal event' },
};
// What the weather did, by the headlines. If that is what most of them are about, it is in the title, with the weather that did it.
const DID = {
  power: { title: 'Power cuts from', about: 'power cuts' },
  travel: { title: 'Travel disrupted by', about: 'flights, trains or roads stopped' },
  crash: { title: 'Accident in', about: 'accidents' },
};
const BY = { heat: 'heat', cold: 'cold', snow: 'snow', rain: 'heavy rain', flood: 'flooding', wind: 'strong wind', storm: 'a storm', tornado: 'a tornado', fog: 'fog' };

const TONGUES = { de: 'German', nl: 'Dutch', es: 'Spanish' }; // of what forecasters write, if it is not English

const date = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const list = words => words.length < 2 ? words.join() : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`;

/** Of a moment: how many days it is from today, by the calendar of UTC, or of a place where midnight is shift milliseconds before that of UTC. */
const ahead = (when, shift = 0) => Math.floor((when + shift) / DAY) - Math.floor((Date.now() + shift) / DAY);
const from = days => days < 1 ? 'later today' : days < 2 ? 'tomorrow' : `in ${days} days`;
const since = days => days < 1 ? 'today' : days < 2 ? 'yesterday' : days < 14 ? `${days} days ago` : `${Math.round(days / 7)} weeks ago`;

const NOW = 0, COMING = 1, OVER = 2;
// Where it was, for a title. The articles hardly ever say where a plane was when it shook.
const place = event => event.kind === KINDS.turbulence ? '' : ` ${event.where}`;
const stage = event => event.until <= Date.now() ? OVER : event.from > Date.now() ? COMING : NOW;

/** The last moment of an event. The day of an earthquake is only that of the quake itself, and not of the 24 hours that it stays new, and nobody may have said how long something lasts. */
const end = event => event.kind === KINDS.quake || open(event) ? event.from : event.until - 1;

/** When an event is, in words: { stage, name, text }. The days are those of UTC, or of the place for flights and what only forecasters write about, and until is when the last one ends. */
function timing(event) {
  const off = shift(event), first = date.format(event.from + off), last = date.format(end(event) + off), days = first === last ? first : `${first.slice(-3) === last.slice(-3) ? parseInt(first) : first} to ${last}`, now = stage(event);
  if (now === OVER) return { stage: 'over', name: 'Past', text: `${since(-ahead(end(event), off))}, ${days}` };
  if (now === COMING) return { stage: 'coming', name: 'Forecast', text: `${from(ahead(event.from, off))}, ${days}` };
  const peak = Date.parse(event.peak), counted = event.kind.layer === 'fires' && peak < Date.now() - 3 * HOUR; // it was not counted again since
  return { stage: 'now', name: 'Now', text: event.value === undefined && !foretold(event) && event.kind !== KINDS.delay ? 'in the news' : counted ? `in the 24 hours up to ${clock(peak)}` : event.kind === KINDS.quake || event.kind.layer === 'fires' ? 'in the last 24 hours' : open(event) ? `as of ${first}` : ahead(end(event), off) < 1 ? 'today' : `until ${last}` };
}

/** Whether only forecasters write about it. */
const foretold = ({ kind, value, reports, said }) => value === undefined && !reports && !!said && kind !== KINDS.delay;

/** Whether nobody says how long it lasts: for what has happened, the file has the day after that was written. */
const open = event => foretold(event) && event.until === Date.parse(event.said.at) + DAY;

/** How far the calendar of the place is ahead of that of UTC, for events that are not of whole days of UTC. The days that forecasters name end at midnight there. */
const shift = event => open(event) || event.kind === KINDS.delay ? Math.round(event.at[0] / 15) * HOUR : foretold(event) ? Math.round(event.until / DAY) * DAY - event.until : 0;

/** What the menu calls it. */
const brief = event => foretold(event) ? event.kind.rare ?? event.kind.name : event.kind.short;

/** What the weather was that cut the power and so on, if that is what most headlines are about. */
const cause = ({ kind, led, did = [] }) => led && DID[did[0]] && BY[Object.keys(BY).find(name => KINDS[name] === kind)];

export class Unusual {
  group = new Group();
  all = [];
  list = []; // those of now and the next days
  past = [];
  old = true; // whether to show those too

  constructor(changed) {
    this.calm = matchMedia('(prefers-reduced-motion: reduce)');
    this.feed = new Feed('../data/unusual.json', data => this.take(data), changed);
    this.group.visible = false;
    this.material = pulseMaterial(this.calm.matches);
  }

  set on(on) { this.group.visible = this.feed.on = on; }

  set over(on) { this.old = on; this.draw(); }

  take({ events, past = [], since }) { // an older file has since only once, for all events, and nothing that is over
    this.all = [...events, ...past].map(event => ({ since, ...event, lon: event.at[0] * RAD, lat: event.at[1] * RAD, from: Date.parse(event.from), until: Date.parse(event.until), kind: KINDS[event.kind] })).filter(({ kind }) => kind);
    this.draw();
  }

  /** By the clock, because the file may be old. */
  draw() {
    this.drawn = this.all.map(stage).join('');
    this.list = this.all.filter(event => stage(event) !== OVER);
    this.past = this.old ? this.all.filter(event => stage(event) === OVER).sort((a, b) => end(b) - end(a)) : [];
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    const places = [...this.past, ...this.list].map(event => ({ up: toVector(event.lon, event.lat), force: event.from - Date.now() < SOON ? 1 : .35, stage: stage(event) }));
    if (places.length) this.group.add(pulseMesh(places, this.material, 22));
  }

  /** Draw again when one has begun or is over. Returns whether any has. */
  expire() {
    if (this.all.map(stage).join('') === this.drawn) return false;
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

  title(event) {
    const { kind, value, did } = event, by = cause(event);
    return `${by ? `${DID[did[0]].title} ${by}` : foretold(event) ? kind.rare ?? kind.name : value === undefined && kind !== KINDS.delay ? kind.short : kind.name}${place(event)}`;
  }

  /** For the menu: the most unusual ones, in few words. */
  get rows() { return this.list.slice(0, ROWS).map(event => ({ event, name: `${brief(event)}${place(event)}`, detail: stage(event) === COMING ? from(ahead(event.from, shift(event))) : 'now' })); }

  /** The same for those that are over, the latest first. */
  get pastRows() { return this.past.slice(0, PAST_ROWS).map(event => ({ event, name: `${brief(event)}${place(event)}`, detail: since(-ahead(end(event), shift(event))) })); }

  /** The one after the event that was opened last, in the order of the menu, and after the last one the first. What is past is left out. Or null. */
  get next() {
    const { list } = this;
    return this.group.visible && list[(list.findIndex(({ id }) => id === this.opened) + 1) % list.length] || null;
  }

  /**
   * The event at a screen position: { item, away, over }, or null. reach and away are in pixels, and over says whether it is past. Those of now and the next days
   * go first if they are as close. Where several are at the same place, each tap opens the next one. */
  at(point, view, reach) {
    if (!this.group.visible) return null;
    const past = new Set(this.past), found = nearby([...this.list, ...this.past], point, view, reach).map(one => ({ ...one, over: past.has(one.item) }));
    const rank = ({ away, over }) => away + (over ? 4 : 0), first = found.sort((a, b) => rank(a) - rank(b))[0], same = found.filter(({ away }) => away < first.away + 1);
    return same[(same.findIndex(({ item }) => item.id === this.opened) + 1) % same.length] ?? null;
  }

  /** For the card: a function that describes an event as it is now, or gives null once it is gone. show(event) turns the globe and its layers to it. */
  describer({ id }, show) {
    this.opened = id;
    return () => {
      const event = this.group.visible && [...this.list, ...this.past].find(event => event.id === id);
      return event ? this.describe(event, show) : null;
    };
  }

  describe(event, show) {
    const { kind, name, day, value, normal, record, year, since, rate, depth, alert, link, did = [], also = [], models = [], checked = [], reports, news = [], said, offices, flights = [] } = event, over = stage(event) === OVER, lines = [];
    const quake = kind === KINDS.quake, often = rate < 1.5 ? 'one' : (rate < 20 ? round(rate) : rate < 200 ? round(rate / 10) * 10 : round(rate / 100) * 100).toLocaleString('en');
    if (kind === KINDS.delay) { // the airports below say it all
    } else if (foretold(event)) lines.push(over ? 'Only forecasters wrote about it' : 'Only forecasters write about it so far');
    else if (value === undefined) {
      lines.push(`${reports} news sites ${over ? 'reported' : 'report'} it`);
      if (kind.place) lines.push(kind.place);
    } else if (quake) {
      lines.push(`${kind.value(value)}${depth === undefined ? '' : `, ${tidy(`${depth} km`)} deep`}, ${clock(Date.parse(event.peak))}`);
      if (alert) lines.push(`${alert === 'red' ? 'Red' : 'Orange'} alert from GDACS: ${alert === 'red' ? 'very ' : ''}many people live where it shook hard`);
      lines.push(`Worldwide, about ${often} a year ${often === 'one' ? 'is' : 'are'} at least this strong`);
    } else {
      const others = checked.filter(model => !models.includes(model)), more = also.filter(({ kind }) => KINDS[kind]).map(({ kind, value }) => `${KINDS[kind].short.toLowerCase()}${KINDS[kind].layer === 'air' ? `, with about ${particles(value)} of fine particles (${verdict(value)})` : ''}`);
      if (name) lines.push(`This is the heat of ${name}`);
      lines.push(kind.value(value, normal, day && date.format(Date.parse(day)), over), `${kind.than} around this date since ${since}. The ${kind.most} ${over ? 'before' : 'so far'}: ${kind.record(record)}, in ${year}`);
      if (more.length) lines.push(`Also unusual there: ${list(more)}`);
      lines.push(`Worldwide, about ${often} a year ${often === 'one' ? 'is' : 'are'} this extreme${kind.layer === 'fires' ? '' : over ? `. From ${kind.layer === 'air' ? 'GEOS-CF' : 'GFS'} for that day` : `. Forecast by ${list(models)}${others.length ? `, not by ${list(others)}` : ''}`}`);
    }
    const effects = did.filter((what, i) => DID[what] && !(cause(event) && i === 0)).map(what => DID[what].about);
    if (effects.length) lines.push(`In the news there: ${list(effects)}`);
    for (const { name, average, least, longest, why, way } of flights) lines.push(`Flights ${way} ${name} ${over ? 'waited' : 'wait'} ${least === undefined ? `${time(average)} on average and up to` : `${longest < 90 ? least : time(least)} to`} ${time(longest)}, because of ${why}`);
    if (offices > 1) lines.push(`${offices} forecast offices ${over ? 'called' : 'call'} the weather there out of the ordinary`);
    // What peaks before the time bar begins or after it ends can still be seen there, at the first or the last hour that it has.
    const action = show && kind.layer && !over;
    if (action && (Date.parse(event.peak) || event.from) - Date.now() > AHEAD) lines.push('The time bar does not reach the peak yet, only the hours before it');
    return {
      title: this.title(event), timing: timing(event), lines,
      quote: said && { text: said.text, by: said.by, at: new Date(said.at), url: said.url, ...said.lang && { lang: said.lang, tongue: TONGUES[said.lang] } },
      links: news.map(({ title, site, url, at }) => ({ text: title, by: site, at: new Date(at), url })),
      link: link ? { text: 'Report of GDACS', url: link } : flights.length && !over ? { text: 'Airport delays of the FAA', url: 'https://nasstatus.faa.gov/' } : null,
      action: action ? { text: kind.action ?? (value === undefined ? 'Show the forecast there' : 'Show it in the forecast'), go: () => show(event) } : null,
    };
  }
}
