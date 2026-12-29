// What weather stations report, most of them at airports, from the reports that pilots use (METAR).
// They are drawn as on the maps of weather services, by station-draw.js: the temperature with the dew
// point under it, the sky, the wind and the weather, and from close by the pressure. The farther
// you zoom in, the more stations show. tools/update_stations.py makes the file, and says from which zoom each does.
// station-forecast.js draws and describes what a model has at the same stations in the same way.

import { Feed, ago } from './feed.js';
import { FONT, around, nearest, overlaps, write } from './overlay.js';
import { INK, barb, mark, sign, sky, words } from './station-draw.js';
import { MIN_DIST, toVector } from './view.js';

const RAD = Math.PI / 180, KMH = 1.852, MPH = 1.15078, KM = 1.609344, FOOT = .3048;
const LAST = 3 * 3600000; // an older report is not shown
const CLOSE = 5; // the zoom from which the pressure shows too
const WARM = '#ffab99', DEW = '#93d3a0', QUIET = '#a9b2ba';
export const KEY = [['Temperature, °C', WARM], ['Dew point, °C', DEW]]; // for the menu
const COMPASS = ['north', 'northeast', 'east', 'southeast', 'south', 'southwest', 'west', 'northwest'];
const COVER = ['No clouds reported', 'Few clouds', 'Scattered clouds', 'Broken clouds', 'Overcast', 'Sky not visible'];
const countries = new Intl.DisplayNames('en', { type: 'region', fallback: 'none' });
const minus = text => `${text}`.replaceAll('-', '−');
const SHORT = { Arpt: 'Airport', Intl: 'International', Muni: 'Municipal', Cnty: 'County', Rgnl: 'Regional', Fld: 'Field', Mem: 'Memorial', Isl: 'Island', Exec: 'Executive', Ft: 'Fort', Univ: 'University', Blk: 'Block' };
const round = x => Math.round(x) || 0; // never minus zero
const recent = s => Date.now() - s.time < LAST;

/** What an airport is called, without the shorthand of the list of stations. */
export const called = ({ name }) => name.replaceAll('/', ', ').replace(/\w+/g, word => SHORT[word] ?? word);

/** Its id, state and country. */
export const where = ({ id, state, country }) => [id, state, country && countries.of(country)].filter(Boolean).join(', ');

/** What it is like at a station, in words: the temperature, the wind, the weather, the sky and the pressure, as lines, of which those that are not known are missing. clear: what to say of a sky without clouds. */
export function lines(s, clear = COVER[0]) {
  return [
    s.temperature !== null && minus(`${round(s.temperature)} °C (${round(s.temperature * 1.8 + 32)} °F)${s.dew === null ? '' : `, dew point ${round(s.dew)} °C`}`),
    wind(s),
    words(s.weather),
    s.cover !== null && (s.cover ? COVER[s.cover] : clear) + (s.base === null || !s.cover ? '' : `${['', ', lowest at', ', lowest at', ', ceiling at', ', ceiling at', ' above'][s.cover]} ${(Math.round(s.base * FOOT / 10) * 10).toLocaleString('en')} m (${s.base.toLocaleString('en')} ft)`),
    sight(s),
    s.pressure !== null && `${Math.round(s.pressure)} mb at sea level`,
  ].filter(Boolean);
}

export function wind({ speed, direction, gust }) {
  if (speed === null) return '';
  if (!speed) return 'No wind';
  const from = direction === null ? 'from varying directions' : `from the ${COMPASS[Math.round(direction / 45) % 8]}`;
  return `Wind ${Math.round(speed * KMH)} km/h ${from} (${speed} kt, ${Math.round(speed * MPH)} mph)${gust ? `, gusts of ${Math.round(gust * KMH)} km/h` : ''}`;
}

function sight({ visibility = null }) {
  if (visibility === null) return '';
  const miles = parseFloat(visibility), km = miles * KM, more = `${visibility}`.endsWith('+') ? ' or more' : '';
  const near = km < .025 ? 'under 50 m' : km < .975 ? `${Math.round(km * 20) * 50} m` : `${km < 5 ? km.toFixed(1) : Math.round(km)} km`; // fog is reported in steps of 50 m
  return `Visibility ${near}${more} (${miles < 3 ? Math.round(miles * 100) / 100 : Math.round(miles)} mi)`;
}

/** Draws stations, wherever their numbers are from. Those have a list, sorted by when they appear, and visible(). */
export class StationMap {
  list = [];
  drawn = [];
  ink = INK; // of the circle and the staff

  /** The numbers to draw at a station of the list, or null for none. */
  look(station) { return station; }

  paint(pen, view, taken) {
    const level = view.dist < MIN_DIST * 1.001 ? Infinity : view.level; // as close as it gets, all may show that have room
    this.drawn = [];
    for (const [station, { x, y, facing }] of around(this.list, view, level)) {
      if (x < -40 || x > view.width + 40 || y < -40 || y > view.height + 40) continue;
      const s = this.look(station);
      if (!s) continue;
      pen.font = FONT(13);
      const texts = [s.temperature, s.dew].map(value => value === null ? '' : minus(round(value))), wide = Math.max(...texts.map(text => pen.measureText(text).width));
      const pressure = level > CLOSE && s.pressure !== null ? `${round(s.pressure)}` : '', staff = this.staff(s, view, x, y);
      // The sign and the pressure make room for the feathers.
      const right = s.sign && staff && staff.x < x - 18 && Math.abs(staff.y - y) < 16, low = pressure && staff && staff.x > x + 8 && staff.y < y + 3;
      const left = x - 8 - wide - (s.sign && !right ? 20 : 0), box = [left - 3, y - 17, x + (pressure ? 40 : right ? 29 : 10), y + 17];
      if (overlaps(box, taken)) continue;
      box.station = box; // so that the names of cities know what covers them
      taken.push(box);
      if (staff) taken.push(Object.assign([staff.x - 5, staff.y - 5, staff.x + 5, staff.y + 5], { station: box }));
      this.drawn.push(s);
      s.box = box;
      pen.globalAlpha = Math.min(1, (facing - .2) / .3);
      if (staff) barb(pen, x, y, s.speed, staff.angle, s.lat < 0, this.ink);
      sky(pen, x, y, s.cover, s.speed === 0, this.ink);
      if (s.sign) mark(pen, right ? x + 19 : left + 9, right && pressure ? y + 9 : y, s.sign);
      pen.textAlign = 'right';
      write(pen, texts[0], x - 8, y - 8, WARM);
      write(pen, texts[1], x - 8, y + 9, DEW);
      pen.textAlign = 'left';
      pen.font = FONT(12);
      if (pressure) write(pen, pressure, x + 9, low ? y + 9 : y - 8, QUIET);
    }
  }

  /** The angle of the staff on the screen, clockwise from up, and the middle of its feathers, or null when it has none. It points along the ground, so it leans with the globe. */
  staff({ lon, lat, speed, direction }, view, x, y) {
    if (!speed || direction === null) return null;
    const a = direction * RAD, to = view.project(lon + .001 * Math.sin(a) / Math.max(.02, Math.cos(lat)), lat + .001 * Math.cos(a)), angle = Math.atan2(to.x - x, y - to.y);
    const s = Math.sin(angle), c = Math.cos(angle), side = lat < 0 ? -5 : 5;
    return { angle, x: x + 27 * s + side * c, y: y - 27 * c + side * s };
  }

  /**
   * The station drawn at a screen position: { item, away }, or null. That with its circle within reach, or else its numbers
   * there. reach and away are in pixels, and a tap on the numbers counts as one close to the circle.
   */
  at(point, view, reach) {
    if (!this.visible()) return null;
    const [x, y] = point, item = this.drawn.find(({ box }) => x > box[0] && x < box[2] && y > box[1] && y < box[3]);
    return nearest(this.drawn, point, view, reach) ?? (item ? { item, away: 8 } : null);
  }
}

export class Stations extends StationMap {
  hidden = false; // because the weather on the globe is that of another time, for the menu
  all = []; // also those whose reports have grown old, because where the stations are is still true, and those that do not report, which have the time 0
  shown = false;
  lent = false;

  constructor(changed) {
    super();
    this.feed = new Feed('../data/stations.json', data => this.take(data), changed, 10, LAST / 60000);
  }

  set on(on) { this.shown = on; this.feed.on = on || this.lent; }

  /** Fetch the stations for their forecast, whether what they report shows or not. */
  lend(on) { this.lent = on; this.feed.on = on || this.shown; }

  /** The file is described in tools/update_stations.py. */
  take({ updated, stations, silent = [] }) {
    const made = Date.parse(updated);
    this.all = [...stations, ...silent].map(([id, name, state, country, lon, lat, from, before, temperature, dew, direction, speed, gust, visibility, pressure, cover, base, weather, report]) => ({
      id, name, state, country, lon: lon * RAD, lat: lat * RAD, up: toVector(lon * RAD, lat * RAD), from, time: before === null ? 0 : made - before * 60000,
      temperature, dew, direction, speed, gust, visibility, pressure, cover, base, weather, report, sign: sign(weather),
    })).sort((a, b) => a.from - b.from);
    this.list = this.all.filter(recent);
  }

  /** Drop the reports that have grown old. Returns whether there were any. */
  expire() {
    const before = this.list.length;
    this.list = this.list.filter(recent);
    return this.list.length < before;
  }

  visible() {
    const shown = this.shown && !this.hidden && this.list.length > 0;
    if (!shown) this.drawn = [];
    return shown;
  }

  /** For the card: what a station reports now, or null when it no longer does. */
  about({ id }) {
    const s = this.visible() && this.list.find(s => s.id === id);
    if (!s) return null;
    return {
      title: called(s),
      lines: [`${where(s)}. Reported ${ago(new Date(s.time))}`, ...lines(s), s.report.replaceAll('-', '-\u2060')], // no new line after a minus
      link: { text: 'More from the Aviation Weather Center', url: `https://aviationweather.gov/data/metar/?ids=${encodeURIComponent(s.id)}&hours=24&decoded=1` },
    };
  }

  get note() {
    return `Airport reports (METAR), more as you zoom in. Tap one to have it in words. ${this.feed.note}${this.feed.wanted && this.hidden ? '. Hidden while the forecast shows another time' : ''}`;
  }
}
