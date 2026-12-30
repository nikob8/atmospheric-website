// How dangerous each storm over the United States is right now: the chance that it brings severe weather within the
// next hour. ProbSevere works that out every two minutes from radars, satellites, lightning and a weather model.
// It was made by NOAA and the University of Wisconsin, and runs at the US weather service.
//
// The page asks for it itself, from NOAA's public files at Amazon. Their names have the time in them, so it first asks which
// one is the newest.

import { inside } from './alerts.js';
import { Feed, clock } from './feed.js';
import { FONT, overlaps, write } from './overlay.js';

const SOURCE = 'https://noaa-mrms-pds.s3.amazonaws.com/', FOLDER = 'ProbSevere/';
const NAME = /<Key>(ProbSevere\/\d{8}\/MRMS_PROBSEVERE_\d{8}_\d{6}\.json)<\/Key>/g; // nothing else is ever fetched
const RAD = Math.PI / 180, MINUTE = 60000;
const LAST = 20 * MINUTE; // storms from longer ago are not shown: by then they have moved on
const SHOWN = 10;  // %: a storm with less is a thin grey line, and only from close by
const LISTED = 30; // from which it is in the menu,
const MOST = 5;    // up to so many
const TORNADO = 10; // from which that chance is written beside the storm
const DOT = 5;     // pixels: a smaller storm is a dot
const NEAR = 4;    // the zoom from which the chances are written, and
const CLOSE = 5;   // the one from which that of every storm is
const INCH = 2.54;
const RAMP = [[10, [122, 88, 150]], [30, [178, 88, 212]], [50, [240, 84, 228]], [70, [255, 134, 238]], [90, [255, 214, 250]]];
const QUIET = '#a9b1b9', RED = '#ff6a5f';
const WAYS = ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'];

/** The colour of a chance in %. */
function tone(chance) {
  const i = Math.max(1, RAMP.findIndex(([at]) => at >= chance)), [[low, from], [high, to]] = chance >= RAMP.at(-1)[0] ? RAMP.slice(-2) : RAMP.slice(i - 1, i + 1);
  const along = Math.min(1, Math.max(0, (chance - low) / (high - low)));
  return `rgb(${from.map((part, k) => Math.round(part + along * (to[k] - part)))})`;
}

export const KEY = RAMP.map(([chance]) => [`${chance}%`, tone(chance)]); // for the menu

/** 20261229_234633 UTC, in the name of a file and in what it says */
const moment = text => { const [, ...at] = /(\d{4})(\d\d)(\d\d)_(\d\d)(\d\d)(\d\d)/.exec(text); return Date.UTC(at[0], at[1] - 1, ...at.slice(2)); };
const named = time => { const text = new Date(time).toISOString().replace(/\D/g, ''); return `${FOLDER}${text.slice(0, 8)}/MRMS_PROBSEVERE_${text.slice(0, 8)}_${text.slice(8, 14)}.json`; };

/** The newest of the files, which come every two minutes. */
class Newest extends Feed {
  name = null; // of the last one

  async ask() {
    const after = this.name && Date.now() - moment(this.name) < 60 * MINUTE ? this.name : named(Date.now() - 60 * MINUTE); // the names are in the order of time
    const list = await (await this.fetch(`${SOURCE}?list-type=2&prefix=${FOLDER}2&start-after=${after}`)).text();
    const name = [...list.matchAll(NAME)].at(-1)?.[1];
    if (!name && !this.data) throw new Error('No storms of the last hour');
    if (name) {
      this.data = await (await this.fetch(SOURCE + name)).json();
      this.name = name;
    }
    return this.data;
  }
}

export class Storms {
  hidden = false; // because the weather on the globe is that of another time, for the menu
  all = [];   // the most dangerous last
  drawn = []; // those on the globe
  numbers = { visible: view => this.visible() && view.level >= NEAR, paint: (pen, view, taken) => this.chances(pen, view, taken) };

  /** town(place) is the nearest one, with its name in lines, null if there is none, or undefined while that is not known. */
  constructor(changed, town) {
    this.town = town;
    this.feed = new Newest(SOURCE, data => this.take(data), changed, navigator.connection?.saveData ? 9 : 3, LAST / MINUTE, data => new Date(moment(data.validTime)).toISOString());
  }

  set on(on) { this.feed.on = on; }

  /** A storm that was there before stays the same object, with where and how it is now, so that its card and its row in the menu go along with it. */
  take({ validTime, features }) {
    const time = moment(validTime), before = new Map(this.all.map(storm => [storm.id, storm]));
    const all = features.map(read).filter(Boolean).sort((a, b) => a.severe - b.severe || a.tornado - b.tornado);
    this.all = all.map(storm => { const same = before.get(storm.id) ?? {}; before.delete(storm.id); return Object.assign(same, storm); });
    this.time = time; // last, because old storms must not get a new time when the file is not as it should be
  }

  /** Drop them all once they are old. Returns whether there were any. */
  expire() {
    if (!this.all.length || Date.now() - this.time < LAST) return false;
    this.all = [];
    return true;
  }

  visible() {
    const shown = this.feed.wanted && !this.hidden && this.all.length > 0 && Date.now() - this.time < LAST;
    if (!shown) this.drawn = [];
    return shown;
  }

  /** The outline of each storm, or a dot while that is too small to see. The numbers beside them come later. */
  paint(pen, view, taken) {
    this.drawn = [];
    this.kept = [...taken]; // what no number may be on: the controls and the names of cyclones
    for (const storm of this.all) {
      const { x, y, facing } = view.project(storm.lon, storm.lat), size = storm.radius * view.scale, weak = storm.severe < SHOWN;
      if (facing < .05 || x < -size || x > view.width + size || y < -size || y > view.height + size || weak && size < DOT * 1.6) continue;
      this.drawn.push(storm);
      const color = weak ? QUIET : tone(storm.severe);
      pen.globalAlpha = Math.min(1, facing / .3);
      pen.beginPath();
      if (size < DOT) pen.arc(x, y, 2 + storm.severe / 40, 0, 7);
      else for (const [x, y] of shape(storm, view)) pen.lineTo(x, y);
      pen.closePath();
      pen.lineWidth = size < DOT ? 2 : weak ? 3.2 : 4.4; // black around it, to see it over the colours of the radar
      pen.strokeStyle = '#000';
      pen.stroke();
      pen.lineWidth = weak ? 1.2 : 1.8;
      pen.strokeStyle = pen.fillStyle = color;
      if (size < DOT) pen.fill();
      else pen.stroke();
    }
  }

  /** The chances. After the signs of the warnings, which would hide them. */
  chances(pen, view, taken) {
    const { kept } = this;
    pen.font = FONT(13);
    pen.textAlign = 'left';
    for (const storm of this.drawn.toReversed()) { // the most dangerous have the room
      if (storm.severe < (view.level < CLOSE ? LISTED : SHOWN)) break;
      const { x, y, facing } = view.project(storm.lon, storm.lat), around = shape(storm, view), [left, top] = [0, 1].map(k => Math.min(...around.map(at => at[k])) - 6), [right, bottom] = [0, 1].map(k => Math.max(...around.map(at => at[k])) + 6), words = [`${storm.severe}%`, ...storm.tornado >= TORNADO ? [`tornado ${storm.tornado}%`] : []];
      const wide = Math.max(...words.map(word => pen.measureText(word).width)), high = words.length * 8 + 1;
      const boxes = [[right, y], [left - wide, y], [x - wide / 2, top - high], [x - wide / 2, bottom + high], [right, top], [right, bottom], [left - wide, top], [left - wide, bottom]]
        .map(([from, middle]) => [from, middle - high, from + wide, middle + high]).filter(box => box[0] > 4 && box[2] < view.width - 4 && !overlaps(box, kept));
      const box = boxes.find(box => !overlaps(box, taken)) ?? boxes[0]; // on a small warning rather than nowhere
      if (!box) continue;
      kept.push(box);
      taken.push(box);
      pen.globalAlpha = Math.min(1, facing / .3);
      words.forEach((word, i) => write(pen, word, box[0], box[1] + 9 + 16 * i, i ? RED : tone(Math.max(storm.severe, 50))));
    }
  }

  /** The storm at a screen position: { item, away, within, weak }, or null. Those within reach pixels of their middle count while they are small. within: in the outline of a larger one. The most dangerous goes first. */
  at([x, y], view, reach) {
    if (!this.visible()) return null;
    for (const storm of this.drawn.toReversed()) {
      const at = view.project(storm.lon, storm.lat), away = Math.hypot(at.x - x, at.y - y), size = storm.radius * view.scale;
      const within = size >= reach;
      if (within ? away <= size && inside(x, y, [shape(storm, view)]) : away < reach) return { item: storm, away, within, weak: storm.severe < SHOWN };
    }
    return null;
  }

  /** Whether a place is in the outline of a storm, as that is now. */
  over({ ring }, { lon, lat }) { return inside(lon, lat, [ring]); }

  /** Its middle and some places on its edge, to ask for the warnings that it is in: a line of storms can be over 100 km long. */
  places({ lon, lat, ring }) {
    const step = Math.ceil(ring.length / 24);
    return [{ lon, lat }, ...ring.filter((_, i) => i % step === 0).map(([lon, lat]) => ({ lon, lat }))];
  }

  /** For the line under the pointer. */
  read(storm) { return `Storm: ${storm.severe}% severe${storm.tornado >= TORNADO ? `, tornado ${storm.tornado}%` : ''}`; }

  /** For the card: a storm as it is now, or null when it is over. It is the same one for as long as it keeps its number. */
  about(s) {
    if (!this.visible() || !this.all.includes(s)) return null;
    const town = this.town(s);
    return {
      title: town ? `Storm near ${town.lines[0]}` : 'Storm',
      lines: [
        `${s.severe}% chance of severe weather within the hour`,
        `Hail ${s.hail}%, damaging wind ${s.wind}%, tornado ${s.tornado}%`,
        s.size >= .5 && `By radar, hail of up to ${s.size.toFixed(1)} in (${(s.size * INCH).toFixed(1)} cm)`,
        s.flashes >= 1 && `${Math.round(s.flashes)} ${s.flashes < 1.5 ? 'flash' : 'flashes'} of lightning a minute`,
        s.way && `Moving ${s.way}`,
        `As of ${clock(this.time).split(', ')[1]}. Worked out by a computer, and not a warning`,
      ].filter(Boolean),
      link: { text: 'About ProbSevere', url: 'https://cimss.ssec.wisc.edu/probsevere/ps' },
    };
  }

  /** The most dangerous ones, for the menu, one near each city. */
  get rows() {
    if (!this.visible()) return [];
    const named = this.all.filter(({ severe }) => severe >= LISTED).toReversed().map(storm => ({ storm, town: this.town(storm) }));
    return named.filter(({ town }, i) => !town || named.findIndex(other => other.town === town) === i).slice(0, MOST)
      .map(({ storm, town }) => ({ storm, name: town ? `Near ${town.lines[0]}` : town === null ? 'Far from any city' : 'Storm', detail: `${storm.severe}%` }));
  }

  get note() {
    const count = this.all.filter(({ severe }) => severe >= SHOWN).length, others = this.all.length - count;
    const now = this.feed.fresh ? `${count || 'None'} with ${SHOWN}% or more now${others ? `, and ${others} with less, in grey from close by` : ''}. ` : '';
    return `The chance that a storm brings large hail, damaging wind or a tornado within the hour. ${now}${this.feed.note}${this.feed.wanted && this.hidden ? '. Hidden while the forecast shows another time' : ''}`;
  }
}

/** The outline of a storm on the screen. */
const shape = ({ ring }, view) => ring.map(([lon, lat]) => { const { x, y } = view.project(lon, lat); return [x, y]; });

/** One storm of the file, or null if it is not as it should be. */
function read({ geometry, models, properties }) {
  const p = properties ?? {};
  const ring = geometry?.type === 'Polygon' && geometry.coordinates?.[0]?.map(([lon, lat]) => [lon * RAD, lat * RAD]);
  const [severe, hail, wind, tornado] = ['probsevere', 'probhail', 'probwind', 'probtor'].map(model => Math.round(models?.[model]?.PROB));
  if (!ring || ring.length < 4 || ![...ring.flat(), severe, hail, wind, tornado].every(Number.isFinite)) return null;
  const middle = k => (Math.min(...ring.map(at => at[k])) + Math.max(...ring.map(at => at[k]))) / 2, lon = middle(0), lat = middle(1);
  const number = name => Number.parseFloat(p[name]) || 0, east = number('MOTION_EAST'), south = number('MOTION_SOUTH');
  return {
    id: p.ID, severe, hail, wind, tornado, ring, lon, lat, radius: Math.max(...ring.map(at => Math.hypot((at[0] - lon) * Math.cos(lat), at[1] - lat))),
    size: number('MESH'), flashes: number('FLASH_RATE'),
    // Only where to, and not for weak ones: its speed is mostly too low, by about a third. South is positive, against what the description of the files says.
    way: severe >= SHOWN && Math.hypot(east, south) >= 3 ? WAYS[(Math.round(Math.atan2(east, -south) / RAD / 45) + 8) % 8] : '',
  };
}
