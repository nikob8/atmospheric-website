// The weather layers, which all show the same moment of the forecast: temperature,
// precipitation, wind and vorticity as colours over the globe, the wind also as moving
// streaks, and pressure, thickness and height as lines. Wind, vorticity and height are for a level
// that the reader picks, and one layer has height and wind at 500 mb over the temperature near the ground.
// Dust and smoke, what pollutes the air near the ground, and turbulence and icing for aircraft are here too,
// as colours. forecast.js has the numbers, and weather-draw.js draws them.

import { Group } from 'three';
import { clock } from './feed.js';
import { Forecast, between } from './forecast.js';
import { shared } from './lines.js';
import { memory } from './memory.js';
import { FONT, overlaps, write } from './overlay.js';
import { Streaks } from './streaks.js';
import { wrap } from './view.js';
import { AIR, HAZE, ICING, JET, KINDS, NUDGE, TEMPERATURE, TURBULENCE, VORTICITY, WIND, amount, contours, depth, draw, eddies, hazes, mixture, rate, scale, shade, steps } from './weather-draw.js';

const RAD = Math.PI / 180;
const KMH = 3.6, KNOTS = 1.94384, MPH = 2.23694, INCH = 25.4, FOOT = .3048;
const DRY = amount(.1); // under this, nothing falls
const CLEAR = .05; // optical depth under which dust and smoke are not worth a word
const LINES = '#d9c8ff', COLD = '#8fc0ff', WARM = '#ff9d8a'; // the numbers on the lines
export const FLUFF = 10; // how many times as deep as its water fresh snow is taken to be. README.md says when it is more or less
const FREEZING = 5400; // metres of thickness: about where rain turns into snow, near sea level. The last blue line
const EQUATOR = .06; // the sine of the latitude up to which turning one way or the other is not called cyclonic

// The levels to pick from. '' is the wind near the ground. The others are pressures in mb, with how high that is in the
// standard atmosphere, in metres, the colours for the wind there, the pace of its streaks, how far apart the height
// lines are, and the last blue one. Every second line is stronger and has its height on it. The last blue one is the
// numbered line closest to where the level is when the thickness is 5400 m and the pressure at sea level is normal, so
// blue and red mean about the same at every level.
const LEVELS = {
  '': { name: '10 m', words: '10 m above the ground', wind: WIND, pace: 1 },
  850: { height: 1457, wind: WIND, pace: .9, apart: 30, cold: 1440 },
  700: { height: 3012, wind: WIND, pace: .8, apart: 30, cold: 2940 },
  500: { height: 5574, wind: JET, pace: .6, apart: 60, cold: 5520 },
  300: { height: 9164, wind: JET, pace: .45, apart: 120, cold: 9120 },
  200: { height: 11784, wind: JET, pace: .45 },
};
/** The name of a kind of field at a level. The temperature is that near the ground, also below the lines of a level. */
const named = (kind, level) => kind === 'temperature' ? kind : kind + level;
const about = level => LEVELS[level].words ?? `${level} mb, about ${(LEVELS[level].height / 1000).toFixed(1)} km up`;

// Turbulence and icing are for heights in thousands of feet, as pilots count them. '' is the most at any of the heights that tools/update_aviation.py looks at.
export const feet = height => `${height.toLocaleString('en')} ft (${(height * FOOT / 1000).toFixed(1)} km)`;
const FLYING = {
  turbulence: { heights: ['', '10', '18', '24', '30', '34', '39'], first: '34', all: 'from 10,000 to 39,000 ft (3 to 12 km)' },
  icing: { heights: ['', '5', '10', '14', '18', '24'], first: '', all: 'up to 27,000 ft (8 km)' },
};

const COMPASS = ['north', 'northeast', 'east', 'southeast', 'south', 'southwest', 'west', 'northwest'];
const round = x => Math.round(x) || 0; // never minus zero
const minus = text => text.replaceAll('-', '−');
const digits = x => x < 9.95 ? x.toFixed(1) : `${round(x)}`;
const inches = (mm, places) => { const x = mm / INCH, least = 10 ** -places; return `${x < least / 2 ? `under ${least}` : x.toFixed(places)} in`; };
/** For which time a forecast is. filled: whether that is made from the maps before and after. */
export const until = (time, filled) => `forecast for ${clock(time)}${filled ? ', interpolated' : ''}`;
const parts = (x, under) => x < under ? `under ${under}` : x < 9.95 ? x.toFixed(1) : round(x).toLocaleString('en');

export class Weather {
  group = new Group();
  measured = false; // whether the monitors of the air show, which need the key and the picker of the air layer

  /** changed() asks for a new frame; turned() says that the weather at a place may be another now. */
  figures = { visible: () => this.visible(), paint: (...all) => this.count(...all) };

  constructor(changed, turned) {
    Object.assign(this, { changed, turned });
    this.forecast = new Forecast(changed, turned);
    this.streaks = new Streaks(4);
    this.calm = matchMedia('(prefers-reduced-motion: reduce)');
    // Each layer: the kinds of field it needs, some with a mesh to draw them. If it has levels, one is wanted, and
    // another may still be showing until that is here. The levels of `air` are not heights but the kinds in AIR. ground: the
    // field with how high the land is, for levels that can be under it. This page then hides them there.
    const layer = (meshes, levels = [], level = '', ground = null) => ({ on: false, meshes, levels, level, showing: level, ground });
    this.layers = {
      temperature: layer({ temperature: shade(TEMPERATURE, 'f.r') }),
      precipitation: layer({ precipitation: mixture() }),
      wind: layer({ wind: shade(WIND, 'length(f.rg)') }, ['', '850', '700', '500', '300', '200'], '', 'ground'),
      // Turning like a storm does is anticlockwise in the north and clockwise in the south, and has no meaning on the equator.
      upper: layer({ vorticity: shade(VORTICITY, `f.r * clamp(p.y / ${EQUATOR}, -1., 1.)`), height: contours(60, 2, { split: true, rim: true }), wind: null }, ['850', '700', '500', '300'], '500', 'ground'),
      // Not blue and red lines here, because the colours below them are those of the temperature.
      combined: layer({ height: contours(60, 2, { rim: true }), temperature: shade(TEMPERATURE, 'f.r'), wind: null }, ['500'], '500', 'ground'),
      pressure: layer({ pressure: contours(4, 5) }),
      thickness: layer({ thickness: contours(60, 2, { split: true, dashed: true }) }),
      metar: layer({ stations: null, sites: null }), // what the model has at the weather stations, which station-forecast.js draws
      haze: layer({ haze: hazes() }),
      air: layer({ '': shade(AIR.pm25.ramp, 'f.r') }, Object.keys(AIR), 'pm25'),
      turbulence: layer({ turbulence: steps(TURBULENCE.ramp, 'log(max(f.r, .001))') }, FLYING.turbulence.heights, FLYING.turbulence.first, 'terrain'),
      icing: layer({ icing: steps(ICING.ramp, 'f.r') }, FLYING.icing.heights, FLYING.icing.first, 'terrain'),
    };
    this.saved = Object(memory.get('localStorage', 'globe.levels'));
    for (const [id, layer] of Object.entries(this.layers)) {
      if (layer.levels.includes(this.saved[id])) layer.level = layer.showing = this.saved[id];
      for (const mesh of Object.values(layer.meshes)) if (mesh) { mesh.visible = false; this.group.add(mesh); }
    }
    this.streaks.mesh.visible = false;
    this.group.add(this.streaks.mesh);
  }

  set(id, on) {
    const layer = this.layers[id];
    layer.on = on;
    if (!on) layer.showing = layer.level;
    this.need();
  }

  /** The kinds of field a layer needs for a level. */
  kinds(layer, level) { return [...Object.keys(layer.meshes).map(kind => named(kind, level)), ...level && layer.ground ? [layer.ground] : []]; }

  /** Tell the forecast what the layers need now. */
  need() {
    const { forecast } = this, on = Object.values(this.layers).filter(l => l.on), needed = new Set(on.flatMap(l => [...this.kinds(l, l.level), ...this.kinds(l, l.showing)]));
    forecast.vital = on.map(l => this.first(l));
    for (const kind of needed) if (!forecast.kinds.has(kind)) forecast.want(kind, true);
    for (const kind of [...forecast.kinds]) if (!needed.has(kind)) forecast.want(kind, false);
  }

  get on() { return Object.values(this.layers).some(l => l.on); }

  /** The kind of field that a layer is not worth showing without, at the level that was picked. */
  first({ meshes, level }) { return named(Object.keys(meshes)[0], level); }

  /** Whether a layer is on and its model has a forecast. */
  live(layer) { return layer.on && this.forecast.owner(this.first(layer)).usable; }

  /** Whether some is switched on that has not been shown yet, and may still arrive. */
  get coming() { return this.on && this.forecast.coming; }

  /** The layer that is on and shows the wind at a level, if there is one. There is never more than one, because each has its own colours. */
  get levelled() { return Object.values(this.layers).find(l => l.on && l.ground === 'ground'); }

  /** The same if it has height lines too. */
  get lined() { return this.levelled?.meshes.height && this.levelled; }

  /** Of turbulence and icing, the one that is on, or undefined. */
  get flying() { return Object.keys(FLYING).find(id => this.layers[id].on); }

  /** The height in feet that the one of them that is on shows, or null when that is any height, or there is none. */
  get flight() {
    const layer = this.layers[this.flying];
    return layer?.showing && this.live(layer) ? layer.showing * 1000 : null;
  }

  /** For the picker: what there is to choose from, called what and in which unit, and what was picked. Or null, also when there is only one. */
  get levels() {
    const { layers: { air }, flying } = this, layer = this.layers[flying] ?? this.levelled ?? (air.on || this.measured ? air : null);
    if (!layer || layer.levels.length < 2 || !this.live(layer) && !(layer === air && this.measured)) return null;
    if (flying) return { options: layer.levels.map(id => ({ id, name: id || 'Any' })), level: layer.level, title: 'Height in thousands of feet', unit: 'kft' };
    return { options: layer.levels.map(id => ({ id, name: !id && this.lowest('wind') ? 'Low' : (AIR[id] ?? LEVELS[id]).name ?? id })), level: layer.level, ...layer === air ? { title: 'What is in the air', unit: '' } : { title: 'Level of the wind and heights', unit: 'mb' } };
  }

  pick(level) {
    const [id, layer] = Object.entries(this.layers).find(([, l]) => l.on && l.levels.length) ?? ['air', this.layers.air]; // which the monitors use too
    layer.level = this.saved[id] = level;
    if (!layer.on) layer.showing = level;
    memory.set('localStorage', 'globe.levels', this.saved);
    this.need();
    this.changed();
  }

  /** Go to a level of a layer, if it is at another one. That is not remembered for the next visit. */
  land(id, level) {
    const layer = this.layers[id];
    layer.level = level;
    if (!layer.on) layer.showing = level;
    this.need();
  }

  /** What a layer says in the menu about its level. */
  where(id) { return FLYING[id] ? `At ${this.layers[id].level ? feet(this.layers[id].level * 1000) : `any height ${FLYING[id].all}`}` : about(this.layers[id].level); }

  /** The field with what falls that is showing, or what is known about it. over: the hours that it is the mean of, for a model that does not have it for one moment. */
  get falling() { return this.forecast.shown?.fields.precipitation?.from ?? this.forecast.weather.index?.fields.precipitation ?? {}; }

  /** Whether a model with such a mean does not say what falls either, unless it is `typed`. tools/precipitation_type.py then works that out. */
  guessed(precipitation) { return !!precipitation?.over && !precipitation.typed; }

  /** What the menu says about that, for the model that was picked, which may still be loading. */
  get estimate() {
    const { weather: { name, index }, weathered } = this.forecast;
    return weathered && this.guessed(index?.fields.precipitation) ? `${name} does not say which, so that is worked out here from its temperature and humidity, with a little help from GFS. ` : '';
  }

  /** Whether the model has a kind of field only as the mean of its lowest layer of air, and not at the height that weather stations measure at. */
  lowest(kind) { return this.forecast.weathered && !!this.forecast.weather.index?.fields[kind]?.layer; }

  /** Where the temperature is from, for the menu. */
  get warmth() { return this.lowest('temperature') ? `Of the lowest layer of air in ${this.forecast.weather.name}, and not that at 2 m` : '2 m above the ground'; }

  /** The same for the wind. */
  get breeze() { return this.lowest(`wind${this.layers.wind.level}`) ? `Of the lowest layer of air in ${this.forecast.weather.name}, and not that at 10 m` : this.where('wind'); }

  /** What the menu says when the model has heights at a level but no wind. */
  get windless() {
    const { weather: { name, index }, weathered } = this.forecast, { lined } = this;
    return weathered && lined && index && !index.fields[`wind${lined.level}`] ? `No wind at this level by ${name}. ` : '';
  }

  /** What the menu says about the layer with the temperature near the ground and what is far above it. */
  get stacked() {
    const warmth = this.lowest('temperature') ? `of the lowest layer of air in ${this.forecast.weather.name}` : '2 m above the ground';
    return `Lines, in dam, are the height of ${about(this.layers.combined.level)}, and streaks the wind there. ${this.windless}Colours are the temperature ${warmth}`;
  }

  /** What the air layer shows, in words. */
  get air() { return AIR[this.layers.air.level].words; }

  /** The last blue height line at the level that was picked, in metres. */
  get cold() { return LEVELS[this.layers.upper.level].cold; }

  /** The kind of field with the wind to show as streaks, or null. */
  get windy() { return this.levelled ? `wind${this.levelled.showing}` : null; }

  /** Whether something moves by itself, so that frames are needed even when nothing else changes. */
  get blowing() { return this.streaks.mesh.visible && !this.calm.matches; }

  /** Called before each frame. moving: whether the view is. Returns true while something is fading. */
  update(view, dt, now, moving) {
    const { forecast, streaks } = this;
    let fading = forecast.update(dt);
    for (const layer of Object.values(this.layers)) {
      if (layer.on && layer.showing !== layer.level && this.kinds(layer, layer.level).every(kind => forecast.settled(kind))
        && (!forecast.shown || layer === this.layers.air && this.measured || Object.keys(layer.meshes).some(kind => forecast.pair(named(kind, layer.level))))) { // all of it is here, or as much as there is
        layer.showing = layer.level;
        this.need();
        this.turned();
      }
      const level = LEVELS[layer.showing], ground = layer.showing && layer.ground && layer.on ? forecast.pair(layer.ground) : null;
      for (const [kind, mesh] of Object.entries(layer.meshes)) {
        if (!mesh) continue;
        const pair = layer.on ? forecast.pair(named(kind, layer.showing)) : null, u = mesh.material.uniforms, goal = pair ? 1 : 0;
        u.shown.value = pair ? Math.min(1, u.shown.value + dt / .3) : 0;
        if (u.shown.value !== goal) fading = true;
        mesh.visible = !!pair;
        if (!pair) continue;
        draw(mesh, pair, kind === 'temperature' ? null : ground?.after, level?.height ?? layer.showing * 1000 * FOOT);
        if (kind === 'wind') scale(mesh, level.wind);
        if (layer === this.layers.air) {
          scale(mesh, AIR[layer.showing].ramp);
          u.daylight = this.measured ? { value: 0 } : shared.daylight; // not darker at night, or the circles would not have the same colours
        }
        if (kind === 'height') u.apart.value = level.apart;
        if (kind === 'height' || kind === 'thickness') u.cold.value = ((level.cold ?? FREEZING) - pair.after.from.zero) / u.apart.value; // counted from the field's zero
      }
    }
    const kind = this.windy, wind = kind && forecast.pair(kind), { mesh, uniforms: u } = streaks;
    mesh.visible = !!wind;
    if (wind) {
      const speeds = [0, 0], { before, after, mixed } = wind, { height, pace } = LEVELS[this.levelled.showing], ground = this.levelled.showing && forecast.pair('ground')?.after;
      const at = (lon, lat) => {
        if (!before.covers(lat) || !after.covers(lat)) return undefined;
        if (ground && ground.at(lon, lat) > height) return null;
        for (const part of [0, 1]) speeds[part] = mixed === 1 ? after.at(lon, lat, part) : before.at(lon, lat, part) * (1 - mixed) + after.at(lon, lat, part) * mixed;
        return speeds;
      };
      u.alpha.value = this.calm.matches ? 1 : Math.min(1, u.alpha.value + dt / .3);
      streaks.pace = pace;
      streaks.over = this.layers.combined.on;
      if (!this.calm.matches) { if (streaks.due(now)) streaks.step(view, at, now); }
      else if (!moving && !fading) {
        const key = JSON.stringify([view.lon, view.lat, view.dist, view.width, view.height, forecast.shown.name, kind, !!ground]);
        if (key !== this.still) streaks.still(view, at, now);
        this.still = key;
      }
    } else { this.still = null; u.alpha.value = 0; }
    return fading;
  }

  // Words

  /** What the colours mean, for the key: { rows: [{ css, name }], unit, marks: [{ at, text }] }. A single row has no name. wordy: the marks are words, which need room. Or null. The radar's has a credit too: { text, url }. */
  get key() {
    const { layers } = this, key = (ramp, values, unit, to = v => v) => ({ rows: [{ css: ramp.css }], unit, marks: values.map(v => ({ at: ramp.along(to(v)), text: minus(`${v}`) })) });
    if (this.live(layers.temperature) || this.live(layers.combined)) return key(TEMPERATURE, [-40, -20, 0, 20, 40], '°C');
    if (this.live(layers.precipitation)) return { ...key(KINDS[0].ramp, [.1, .5, 2, 10, 50], `mm/h of water${this.falling.over ? `, ${this.falling.over}\u00a0h\u00a0mean` : ''}`, amount), rows: KINDS.map(({ name, ramp }) => ({ name, css: ramp.css })) };
    if (this.live(layers.wind)) return LEVELS[layers.wind.showing].wind === JET ? key(JET, [0, 100, 200, 300], 'km/h', v => v / KMH) : key(WIND, [0, 40, 80, 120, 160], 'km/h', v => v / KMH);
    if (this.live(layers.upper)) return key(VORTICITY, [-20, 0, 20, 40], '10⁻⁵/s');
    if (this.live(layers.haze)) return { ...key(HAZE[0].ramp, [.1, .3, 1, 3], 'optical depth', depth), rows: HAZE.map(({ name, ramp }) => ({ name, css: ramp.css })) };
    for (const [id, { ramp, steps, names }] of [['turbulence', TURBULENCE], ['icing', ICING]]) {
      const along = steps.map(id === 'turbulence' ? eddies : x => x), ends = [...along.slice(1), ramp.high];
      if (this.live(layers[id])) return { rows: [{ css: ramp.css }], unit: '', wordy: true, marks: names.map((name, i) => ({ at: ramp.along((along[i] + ends[i]) / 2), text: name.toLowerCase() })) };
    }
    if (this.live(layers.air) || this.measured) { const { ramp, marks, unit, along } = AIR[layers.air.showing]; return key(ramp, marks, unit, along); }
    return null;
  }

  /** The values of the layers that are on, at a place: only those that are here. */
  values(place) {
    const { layers, forecast, flight, lined } = this, found = {}, level = this.levelled?.showing;
    const read = (id, kind) => layers[id].on && forecast.at(kind, place);
    if (level && forecast.at('ground', place)?.[0] > LEVELS[level].height) found.buried = `${level} mb`;
    if (flight && forecast.at('terrain', place)?.[0] > flight * FOOT) found.buried = feet(flight);
    if (!found.buried && level !== undefined) found.wind = forecast.at(this.windy, place);
    if (!found.buried) [found.height] = lined && forecast.at(`height${level}`, place) || [];
    if (!found.buried) [found.vorticity] = read('upper', `vorticity${level}`) || [];
    [found.temperature] = read('temperature', 'temperature') || read('combined', 'temperature') || [];
    [found.pressure] = read('pressure', 'pressure') || [];
    [found.thickness] = read('thickness', 'thickness') || [];
    const falls = read('precipitation', 'precipitation');
    found.haze = read('haze', 'haze') || undefined;
    [found.air] = read('air', layers.air.showing) || [];
    if (!found.buried) for (const id of Object.keys(FLYING)) [found[id]] = read(id, `${id}${layers[id].showing}`) || [];
    if (falls) found.falls = { rate: falls[0] < DRY ? 0 : rate(falls[0]), kind: KINDS[forecast.shown.fields.precipitation.mostly(place.lon, place.lat) - 1]?.name };
    return found;
  }

  /** For the line under the pointer. */
  read(place) {
    const { temperature, falls, wind, height, vorticity, pressure, thickness, buried, haze, air, turbulence, icing } = this.values(place), words = [];
    if (haze) words.push(this.hazy(haze).map(({ name, much }) => `${name} ${much}`).join(', ') || 'Little dust or smoke');
    if (air !== undefined) { const { name, unit, under } = AIR[this.layers.air.showing]; words.push(`${name} ${parts(air, under)} ${unit}`); }
    if (turbulence !== undefined) words.push(this.bumpy(turbulence));
    if (icing !== undefined) words.push(this.icy(icing));
    if (temperature !== undefined) words.push(minus(`${round(temperature)} °C`));
    if (falls) {
      const { rate: fell, kind } = falls;
      words.push(!fell || !kind ? 'Dry' : kind === 'Snow' ? `Snow ~${digits(fell * FLUFF / 10)} cm/h (${digits(fell)} mm water)` : `${kind} ${digits(fell)} mm/h`);
    }
    if (buried) words.push(words.length ? `${buried} under the ground` : 'Under the ground');
    const far = temperature !== undefined && this.levelled ? `${this.levelled.showing} mb` : ''; // to say once, so that nobody takes the wind for that near the ground
    if (height !== undefined) words.push(`${far && `${far} at `}${round(height)} m`);
    if (vorticity !== undefined) words.push(minus(`vorticity ${round(this.cyclonic(vorticity, place))}`));
    if (wind) words.push(`${round(Math.hypot(...wind) * KMH)} km/h${far && height === undefined ? ` at ${far}` : ''}`);
    if (pressure !== undefined) words.push(`${round(pressure)} mb`);
    if (thickness !== undefined) words.push(`${round(thickness / 10)} dam`);
    if (!words.length) words.push(...this.beyond(place));
    return words.join(', ').replace(/(\d) /g, '$1\u00a0'); // a number stays on one line with its unit
  }

  /** What to say where a model has nothing because it ends before that, or an empty list. */
  beyond(place) {
    const model = this.forecast.beyond(place);
    return model ? [`${model.name} has no forecast south of ${model.index.south ? `${model.index.south}°` : 'the equator'}`] : [];
  }

  /** What there is of dust and smoke, the most first: { name, much, taken }, with taken the part of the light from straight above that it stops. */
  hazy(haze) {
    return haze.map((much, i) => ({ name: HAZE[i].name, much })).filter(({ much }) => much >= CLEAR).sort((a, b) => b.much - a.much)
      .map(({ name, much }) => ({ name, much: much.toFixed(much < .995 ? 2 : 1), taken: `${round(100 * (1 - Math.exp(-much)))}%` }));
  }

  bumpy(edr) { return `${TURBULENCE.names[TURBULENCE.steps.findLastIndex(step => edr >= step)] ?? 'Little'} turbulence`; }

  icy(chance) { return `Icing ${ICING.names[ICING.steps.findLastIndex(step => chance >= step)] ?? 'unlikely'}`; }

  /** Vorticity counted so that more than 0 turns the way storms do there. */
  cyclonic(vorticity, { lat }) { return lat < 0 ? -vorticity : vorticity; }

  /** The same with more to say, for the card: pairs of the main words and the rest. said: the names of the values that the card has already, where wind is that near the ground. */
  words(place, said = []) {
    const values = this.values(place), words = [], level = this.levelled?.showing;
    for (const name of said) if (name !== 'wind' || !level) delete values[name];
    const { temperature, falls, wind, height, vorticity, pressure, thickness, buried, haze, air, turbulence, icing } = values;
    if (haze) {
      const there = this.hazy(haze);
      words.push(...there.length ? there.map(({ name, much, taken }) => [`${name} with an optical depth of ${much}`, `taking ${taken} out of the direct light of a high sun`]) : [['Little dust or smoke', '']]);
    }
    if (air !== undefined) {
      const { words: name, unit, limit, under } = AIR[this.layers.air.showing];
      words.push([`${name} ${parts(air, under)} ${unit}`, `against a US limit of ${limit}`]);
    }
    const { flight } = this, up = (id, some) => flight ? `at ${feet(flight)}` : `at ${some ? 'some' : 'any'} height ${FLYING[id].all}`;
    if (turbulence !== undefined) {
      const felt = turbulence >= TURBULENCE.steps[0];
      words.push([this.bumpy(turbulence), `${up('turbulence', felt)}${felt ? ' for a midsize airliner' : ''}, EDR ${turbulence.toFixed(2)}`]);
    }
    if (icing !== undefined) words.push([this.icy(icing), up('icing', icing >= ICING.steps[0])]);
    if (temperature !== undefined) words.push([minus(`${round(temperature)} °C (${round(temperature * 1.8 + 32)} °F)`), this.forecast.shown.fields.temperature.from.layer ? 'in the lowest layer of air in the model' : level ? 'near the ground' : '']);
    if (falls) {
      const { rate: fell, kind } = falls, water = inches(fell, 2), deep = fell * FLUFF; // in mm
      const much = kind === 'Snow' ? `about ${digits(deep / 10)} cm an hour (${inches(deep, 1)}), from ${digits(fell)} mm of water (${water})` : `${digits(fell)} mm an hour (${water})`;
      const mean = this.falling.over ? `, about the mean of the ${this.falling.over} hours around that time${this.guessed(this.falling) ? '. Its type is an estimate' : ''}` : '';
      words.push(fell && kind ? [kind, much + mean] : ['No rain or snow', '']);
    }
    if (buried) words.push([`Under the ground at ${buried}`, 'The land here is higher than this level.']);
    if (height !== undefined) words.push([`${level} mb at ${round(height).toLocaleString('en')} m`, '']);
    if (vorticity !== undefined) {
      const turning = round(this.cyclonic(vorticity, place)), which = !turning || Math.abs(Math.sin(place.lat)) < EQUATOR ? '' : turning > 0 ? ', cyclonic' : ', anticyclonic';
      words.push([`Relative vorticity ${Math.abs(turning)} × 10⁻⁵/s${which}`, '']);
    }
    if (wind) {
      const speed = Math.hypot(...wind), from = COMPASS[round(Math.atan2(-wind[0], -wind[1]) / RAD / 45 + 8) % 8], where = level && (height === undefined || this.layers.combined.on) ? ` at ${level} mb` : '';
      const low = this.forecast.shown.fields[this.windy].from.layer ? ', in the lowest layer of air in the model' : '';
      words.push(speed < .5 ? [`No wind${where}`, ''] : [`Wind ${round(speed * KMH)} km/h${where}`, `from the ${from} (${round(speed * KNOTS)} kt, ${round(speed * MPH)} mph)${low}`]);
    }
    if (pressure !== undefined) words.push([`${round(pressure)} mb at sea level`, '']);
    if (thickness !== undefined) words.push([`Thickness ${round(thickness / 10)} dam`, `from 1000 to 500 mb (${round(thickness).toLocaleString('en')} m)`]);
    return words;
  }

  /** The weather at a place as lines, to add to a card about something else there. */
  lines(place, said) {
    const words = this.words(place, said).map(([main, rest]) => `${main} ${rest}`.trim());
    return words.length ? [...words, ...this.beyond(place), this.when(place, said)] : [];
  }

  /** The card about the weather at a place, or null when there is none. name: how to call the place. */
  about(place, name) {
    const [first, ...others] = this.words(place), [beyond] = this.beyond(place);
    if (!first) return beyond ? { title: 'No forecast here', lines: [beyond, name] } : null;
    const [title, rest] = first;
    return { title, lines: [rest && rest[0].toUpperCase() + rest.slice(1), ...others.map(pair => pair.join(' ').trim()), beyond, name, this.when(place)].filter(Boolean) };
  }

  /** From which models the words about a place are, and for when. said: as words() takes it. */
  when(place, said = []) {
    const { names, filled } = this.forecast.origin(said.map(name => ({ falls: 'precipitation', air: this.layers.air.showing })[name] ?? name), place);
    return `${names.join(' and ')} ${until(this.forecast.shown.time, filled)}`;
  }

  // Highs and lows, and the numbers on the height and thickness lines, on the flat canvas

  /** The fields that are here with something to write on the globe. Height is never together with the other two. */
  get written() {
    const { pressure, thickness } = this.layers, { forecast, lined } = this;
    return {
      pressure: pressure.on && forecast.pair('pressure'), thickness: thickness.on && forecast.pair('thickness'),
      height: lined && forecast.pair(`height${lined.showing}`),
    };
  }

  visible() { return Object.values(this.written).some(Boolean); }

  /**
   * Where lines of a field cross some meridians, which are closer together the closer the view is. A number stays on
   * its meridian and moves along it with its line. every: how far from one line with a number to the next. level: how
   * high the ground may be there, if that matters.
   */
  numbers(view, { before, after, mixed }, every, level) {
    const step = 30 / 2 ** Math.max(-1, Math.min(6, Math.round(Math.log2(30 * RAD * view.scale / 200)))), along = Math.min(1, step / 8);
    const ground = level && this.forecast.pair('ground')?.after, { zero } = after.from, found = [];
    // Only what the window shows: how far that is from its middle, and how far east and west.
    const reach = Math.acos(view.hit(0, 0)?.[2] ?? 1 / view.dist), wide = Math.abs(view.lat) + reach < Math.PI / 2 ? Math.asin(Math.sin(reach) / Math.cos(view.lat)) : Math.PI;
    const most = Math.max(view.lat - reach, before.from.south, after.from.south); // to the south
    const south = -86 + along * Math.max(0, Math.floor((most / RAD + 86) / along)), end = Math.min(86, (view.lat + reach) / RAD + along);
    for (let east = -172.5; east < 187.5; east += step) { // half of the meridians at one step are also there at the next
      const lon = east * RAD;
      if (Math.abs(wrap(lon - view.lon)) > wide) continue;
      let last = null;
      for (let north = south; north <= end; north += along) {
        const lat = north * RAD, value = after.at(lon, lat), now = (mixed < 1 ? before.at(lon, lat) * (1 - mixed) + value * mixed : value) - zero + NUDGE;
        const line = Math.max(Math.floor(now / every), Math.floor(last / every));
        if (last !== null && Math.floor(now / every) !== Math.floor(last / every)) {
          const back = (line * every - now) / (last - now), at = { lon, lat: (north - along * back) * RAD };
          if (!(ground && ground.at(at.lon, at.lat) > level)) found.push({ ...at, value: line * every + zero });
        }
        last = now;
      }
    }
    return found;
  }

  /** The highs and lows. They matter most, so they are painted before the weather stations. */
  paint(pen, view, taken) {
    pen.textAlign = 'center';
    if (this.written.pressure) this.mark(pen, view, taken);
  }

  /** The numbers on the lines, for which there is another place on the line. They are painted after the stations. */
  count(pen, view, taken) {
    const { thickness, height } = this.written;
    pen.textAlign = 'center';
    pen.font = FONT(13);
    if (thickness) this.number(pen, view, taken, this.numbers(view, thickness, 120), FREEZING);
    if (height) {
      const { lined } = this, { apart, height: level, cold } = LEVELS[lined.showing];
      this.number(pen, view, taken, this.numbers(view, height, 2 * apart, level), lined === this.layers.upper ? cold : null);
    }
  }

  /** Write numbers on their lines, in tens of metres. cold: the last blue one, in metres, or null when the lines have one colour. */
  number(pen, view, taken, numbers, cold) {
    for (const { lon, lat, value } of numbers) {
      const at = view.project(lon, lat);
      if (at.facing < .25 || at.x < 0 || at.x > view.width || at.y < 0 || at.y > view.height) continue;
      const box = [at.x - 15, at.y - 8, at.x + 15, at.y + 8];
      if (overlaps(box, taken)) continue;
      taken.push(box);
      pen.globalAlpha = Math.min(1, (at.facing - .25) / .2);
      write(pen, `${value / 10}`, at.x, at.y, cold === null ? LINES : value > cold ? WARM : COLD);
    }
  }

  /** Write the highs and lows. They move too while one time turns into another. */
  mark(pen, view, taken) {
    const { before, shown, mixed } = this.forecast;
    const centres = mixed < 1 ? between(before?.centres ?? [], shown.centres, mixed) : [...shown.centres];
    for (const [lon, lat, pressure, high, fade = 1] of centres.sort((a, b) => (b[4] ?? 1) - (a[4] ?? 1))) { // the clearest first, to have the room
      const at = view.project(lon * RAD, lat * RAD);
      if (at.facing < .15) continue;
      const box = [at.x - 17, at.y - 15, at.x + 17, at.y + 21];
      if (box[2] < 0 || box[0] > view.width || box[3] < 0 || box[1] > view.height || overlaps(box, taken)) continue;
      taken.push(box);
      pen.globalAlpha = Math.min(1, (at.facing - .15) / .25) * fade;
      pen.font = FONT(20);
      write(pen, high ? 'H' : 'L', at.x, at.y - 4, LINES);
      pen.font = FONT(13);
      write(pen, `${Math.round(pressure)}`, at.x, at.y + 13, '#a99bc9');
    }
  }
}
