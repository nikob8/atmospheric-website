// What a weather model has at the weather stations, for the hour of the forecast that is showing: a METAR of the
// future. It is drawn as the reports of the stations are, by stations.js, but with circles and staffs in lilac. The card also has
// the hours that follow. tools/station_forecast.py makes the files, and says how, and forecast.js fetches them.

import { ago } from './feed.js';
import { sign, words } from './station-draw.js';
import { KEY as REPORTED, StationMap, called, lines, where } from './stations.js';
import { until } from './weather.js';

const HOUR = 3600000, NEAR = .75 * HOUR; // how far a report may be from an hour of the forecast to compare the two
const AHEAD = 6; // how many of the next hours the card has
const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
const FALLS = ['RA', 'SN', 'FZRA', 'PL'], STRONG = ['-', '', '+'];
const CLEAR = 'No clouds, or only high ones', SKY = ['Clear', 'Few clouds', 'Scattered', 'Broken', 'Overcast'];
const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
const INK = '#cdb8ff';
export const KEY = [...REPORTED, ['Sky and wind', INK]]; // for the menu
const two = x => `${x}`.padStart(2, '0');

/** The place of each station in the tables of a run, by its id. */
const index = sites => sites.places ??= new Map(Array.from({ length: sites.width }, (_, i) => [[0, 1, 2, 3].map(part => LETTERS[sites.whole[part * sites.width + i] - 1]).join(''), i]));

/** The numbers of a table for the station at a place in it, as in a report. */
function read({ columns, whole, width }, i) {
  const s = Object.fromEntries(columns.map(([name, step, zero], part) => [name, whole[part * width + i] ? zero + step * whole[part * width + i] : null])), falls = s.weather;
  s.weather = falls && STRONG[(falls - 1) % 3] + FALLS[Math.floor((falls - 1) / 3)];
  return s;
}

/** The same in the letters of a METAR. How far one can see is not in it, nor the setting of the altimeter. */
function metar(id, time, { direction, speed, gust, weather, cover, base, temperature, dew, pressure }) {
  const date = new Date(time), celsius = x => `${x < 0 ? 'M' : ''}${two(Math.abs(x))}`, high = base === null ? '///' : `${base / 100}`.padStart(3, '0');
  return [
    id, `${two(date.getUTCDate())}${two(date.getUTCHours())}00Z`, speed ? `${`${direction}`.padStart(3, '0')}${two(speed)}${gust ? `G${gust}` : ''}KT` : '00000KT', weather,
    cover === null ? '' : cover ? `${['', 'FEW', 'SCT', 'BKN', 'OVC'][cover]}${high}` : 'SKC', `${celsius(temperature)}/${dew === null ? '//' : celsius(dew)}`,
    `RMK SLP${`${Math.round(pressure * 10) % 1000}`.padStart(3, '0')}`,
  ].filter(Boolean).join(' ');
}

export class StationForecast extends StationMap {
  hidden = false; // while the stations show what they report, for the menu
  ink = INK;

  /** stations: the Stations, which know where each is and how early it shows. weather has the forecast. */
  constructor(stations, weather) { super(); Object.assign(this, { stations, weather }); }

  /** Whether the numbers are here, for some time. */
  get ready() { return this.weather.layers.metar.on && !!this.now && this.stations.all.length > 0; }

  /** The tables for the time that is showing: { table, sites }, or null. */
  get now() {
    const { stations, sites } = this.weather.forecast.shown?.fields ?? {};
    return stations && sites ? { table: stations.from, sites: sites.from } : null;
  }

  visible() {
    const shown = this.ready && !this.hidden;
    if (!shown) this.drawn = [];
    else this.list = this.stations.all;
    return shown;
  }

  /** From which model that is, and for when. */
  get when() {
    const { time } = this.weather.forecast.shown, { model } = this.now.table;
    return `${model.name} ${until(time, !model.made('stations', time))}`;
  }

  /** What the model has at a station, or null when it has nothing there. table: another than that for now. */
  look({ id, name, state, country, lon, lat }, table = this.now.table) {
    const i = index(this.now.sites).get(id);
    if (i === undefined) return null;
    const s = read(table, i);
    return s.temperature === null ? null : { id, name, state, country, lon, lat, ...s, sign: sign(s.weather) };
  }

  /** For the card of what a station reports: the same by the model, for the time that is showing. */
  lines(station) {
    const s = this.ready && this.look(station);
    return s ? lines(s, CLEAR) : [];
  }

  /** For the card, or null when there is none. */
  about({ id }) {
    const station = this.visible() && this.stations.all.find(s => s.id === id), s = station && this.look(station);
    if (!s) return null;
    const { time } = this.weather.forecast.shown, { sites } = this.now, { rows, coming } = this.hours(station, time);
    const official = sites.whole[4 * sites.width + index(sites).get(id)] === 1, text = metar(id, time, s);
    return {
      title: called(s),
      lines: [`${where(s)}. ${this.when}`, ...lines(s, CLEAR)],
      hours: rows, coming,
      rest: [`As a METAR: ${text}`, ...this.reported(station, time)],
      link: !station.time ? null : official ? { text: 'Official airport forecast (TAF)', url: `https://aviationweather.gov/data/taf/?ids=${id}` } : { text: 'Reports of this station', url: `https://aviationweather.gov/data/metar/?ids=${id}&hours=24&decoded=1` },
    };
  }

  /** The hours after that: { rows, coming }. Each row is words: the hour, the temperature, the wind, and the weather or else the sky. Those that have yet to arrive have their place already. */
  hours(station, time) {
    const tables = Array.from({ length: AHEAD }, (_, i) => this.weather.forecast.after(i + 1)).filter(table => table !== undefined);
    const rows = tables.map((table, i) => {
      const hour = `${two(new Date(time + (i + 1) * HOUR).getUTCHours())}:00`, s = table && this.look(station, table);
      if (!s) return [hour, '…', '', ''];
      const { temperature, speed, direction, gust, weather, cover } = s;
      return [
        hour, `${temperature} °C`.replace('-', '−'),
        speed ? `${COMPASS[Math.round(direction / 45) % 8]} ${speed}${gust ? `, gusts ${gust}` : ''} kt` : 'No wind', words(weather) || (SKY[cover] ?? 'Dry'), // without clouds in the model
      ];
    });
    return { rows, coming: tables.includes(null) };
  }

  /** What the station itself reported around that time, in a line to compare, if it is not longer ago, or that it does not report. */
  reported(s, time) {
    if (!s.time) return ['The airport sends no weather reports now'];
    if (Math.abs(s.time - time) > NEAR || s.temperature === null) return [];
    const said = [`${Math.round(s.temperature) || 0} °C`.replace('-', '−'), s.speed === null ? '' : s.speed ? `wind ${s.speed} kt` : 'no wind', words(s.weather).toLowerCase()];
    return [`The station reported ${ago(new Date(s.time))}: ${said.filter(Boolean).join(', ')}`];
  }

  get note() {
    const { layers: { metar }, forecast } = this.weather;
    if (!metar.on) return '';
    const missing = forecast.weather.index && !forecast.weather.index.fields.stations || this.stations.feed.failed && !this.stations.all.length;
    return `What the model has at the weather stations, in lilac, hour by hour, and at more of them as you zoom in. Tap one for the hours that follow. Fog and thunderstorms are not in it. ${missing ? 'Not available right now' : this.hidden ? 'Hidden for now, while Weather stations shows the reports' : ''}`;
  }
}
