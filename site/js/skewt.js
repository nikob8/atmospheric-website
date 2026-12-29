// Draws the air above a place as a skew-T: temperature and dew point against pressure, with lines of equal temperature that lean to the
// right. As little as that takes: no paper of adiabats behind it unless asked for, only the way of a parcel that rises from the ground.
// Pointing at a height tells what is there. sounding.js does the sums.

import { at, dry, from, moist } from './sounding.js';

const TOP = 100, BOTTOM = 1050; // mb
const COLD = -40, WIDE = 86; // °C along the bottom: where it starts, if the air there fits, and how many
const LEAN = 80; // °C that the lines lean to the right from the bottom to the top, so that the drawing looks the same at any height
const LABELS = [1000, 850, 700, 500, 300, 200, 100]; // mb: the levels of the globe, the top, and near the ground
const LEFT = 34, RIGHT = 46, ABOVE = 12, BELOW = 20; // pixels around the lines, for the words and the wind
const APART = 20, STAFF = 18; // pixels from one wind to the next at least, and the length of its staff, which grows with a storm
const KNOTS = 1.94384;
const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];

const minus = text => `${text}`.replaceAll('-', '−');
const round = x => Math.round(x) || 0; // never minus zero
const make = (tag, text = '', name = '') => Object.assign(document.createElement(tag), { textContent: text, className: name });

/** A part of the drawing. */
function shape(tag, about, text) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [name, value] of Object.entries(about)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

const path = points => points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join('');

/** How far to the right of its °C a pressure is drawn, in °C. */
const lean = pressure => LEAN * (1 - Math.log(pressure / TOP) / Math.log(BOTTOM / TOP));

/** The °C at the left end of the bottom. As usual, unless the temperature would leave the drawing: then as many tens colder or warmer as that takes. */
function start(levels) {
  const all = levels.map(({ t, p }) => t + lean(p)), least = Math.min(...all) - 4, most = Math.max(...all) + 2 - WIDE;
  if (least < COLD) return Math.floor(least / 10) * 10;
  return most > COLD ? Math.min(Math.ceil(most / 10) * 10, Math.floor(least / 10) * 10) : COLD;
}

/** The feathers of a wind that comes from straight up, as on the maps of weather services: a pennant for 50 knots, a long one for 10 and a short one for 5. */
function feathers(knots, south) {
  const side = south ? -1 : 1;
  let left = Math.round(knots / 5) * 5;
  const high = left >= 50, long = Math.max(STAFF, high ? 4.5 * Math.floor(left / 50) + 1.5 + 3 * Math.ceil(left % 50 / 10) : 0);
  let y = -long, lines = `M0 0V${-long}`, pennants = '';
  for (; left >= 50; left -= 50, y += 4.5) pennants += `M0 ${y}L${7 * side} ${y + .8}L0 ${y + 3.6}Z`;
  if (high) y += 1.5;
  else if (left === 5) y += 3; // a single short one is not at the end, or it could be a long one
  for (; left >= 10; left -= 10, y += 3) lines += `M0 ${y}l${7 * side} -2.4`;
  if (left) lines += `M0 ${y}l${3.6 * side} -1.2`;
  return { lines, pennants };
}

export class SkewT {
  /**
   * about: what sounding() returns. south: whether the place is there, where the feathers of the wind are on the other side. paper: whether to draw
   * dry and moist adiabats too. filled: whether it is made from the hours before and after. pointed: the pressure to tell about, or null for the ground. node is what to show.
   */
  constructor(about, { south = false, paper = false, filled = false, width = 326, height = 300, pointed = null } = {}) {
    Object.assign(this, { about, south, filled, width, height, cold: start(about.levels) });
    this.node = make('div', '', 'skewt');
    this.said = make('p', '', 'level');
    this.said.setAttribute('aria-live', 'off'); // the slider says it
    this.svg = shape('svg', { viewBox: `0 0 ${width} ${height}`, width, height, tabindex: 0, role: 'slider', 'aria-label': 'Height in the skew-T', 'aria-orientation': 'vertical', 'aria-valuemin': TOP, 'aria-valuemax': BOTTOM });
    this.node.append(this.said, this.svg, this.numbers());
    this.draw(paper);
    this.tell(pointed);
    this.listen();
  }

  x(celsius, pressure) { return LEFT + (celsius - this.cold + lean(pressure)) * (this.width - LEFT - RIGHT) / WIDE; }
  y(pressure) { return ABOVE + (this.height - ABOVE - BELOW) * Math.log(pressure / TOP) / Math.log(BOTTOM / TOP); }
  pressure(y) { return TOP * (BOTTOM / TOP) ** ((y - ABOVE) / (this.height - ABOVE - BELOW)); }

  draw(paper) {
    const { svg, width, height, about: { levels, rising } } = this, right = width - RIGHT, foot = height - BELOW, ground = levels[0].p;
    const place = (t, p) => [this.x(t, p), this.y(p)], clip = `air-${SkewT.count = (SkewT.count ?? 0) + 1}`;
    const box = shape('clipPath', { id: clip });
    box.append(shape('rect', { x: LEFT, y: ABOVE, width: right - LEFT, height: foot - ABOVE }));
    const air = shape('g', { 'clip-path': `url(#${clip})` });
    svg.append(box);
    let above = -Infinity;
    for (const p of LABELS.toReversed()) {
      if (p > ground + 10 || this.y(p) - above < 11) continue; // under the ground, or no room for the words
      above = this.y(p);
      svg.append(shape('line', { class: 'grid', x1: LEFT, x2: right, y1: this.y(p), y2: this.y(p) }), shape('text', { x: LEFT - 6, y: this.y(p) + 4, 'text-anchor': 'end', 'aria-hidden': true }, p));
    }
    const warm = this.cold + WIDE;
    for (let t = -160; t < warm; t += 20) air.append(shape('path', { class: t ? 'grid' : 'grid zero', d: path([place(t, BOTTOM), place(t, TOP)]) }));
    for (let t = Math.ceil((this.cold + 8) / 20) * 20; t < warm; t += 20) svg.append(shape('text', { x: this.x(t, BOTTOM), y: height - 4, 'text-anchor': 'middle', 'aria-hidden': true }, minus(`${t}°`)));
    if (paper) {
      const heights = Array.from({ length: 39 }, (_, i) => BOTTOM - 25 * i);
      for (let t = -40; t <= 160; t += 20) air.append(shape('path', { class: 'paper', d: path(heights.map(p => place(dry(t, 1000, p), p))) }));
      for (let t = -20; t <= 32; t += 10) air.append(shape('path', { class: 'paper moist', d: path(heights.filter(p => p >= 200).map(p => place(moist(t, 1000, p), p))) }));
    }
    if (ground < BOTTOM - 1) air.append(shape('rect', { class: 'ground', x: LEFT, y: this.y(ground), width: right - LEFT, height: foot - this.y(ground) }));
    if (rising.free) {
      for (const [name, low, high] of [['cin', ground, rising.free], ['cape', rising.first, rising.top]]) {
        const part = rising.path.filter(({ p, t, around }) => p <= low + .01 && p >= high - .01 && (name === 'cape' ? t >= around : t <= around));
        if (part.length > 1) air.append(shape('path', { class: name, d: `${path([...part.map(({ t, p }) => place(t, p)), ...part.toReversed().map(({ around, p }) => place(around, p))])}Z` }));
      }
      air.append(shape('path', { class: 'parcel', d: path(rising.path.filter(({ p }) => p >= rising.top - 25).map(({ t, p }) => place(t, p))) }));
    }
    for (const name of ['dew', 't']) air.append(shape('path', { class: name, d: path(levels.map(level => place(level[name], level.p))) }));
    svg.append(air);
    let last = Infinity;
    for (const level of levels) {
      const y = this.y(level.p), knots = Math.hypot(level.u, level.v) * KNOTS;
      if (last - y < APART) continue;
      last = y;
      const wind = shape('g', { class: 'wind', transform: `translate(${width - RIGHT / 2 + 1} ${y.toFixed(1)}) rotate(${from(level).toFixed(0)})` }), { lines, pennants } = feathers(knots, this.south);
      if (knots < 2.5) wind.append(shape('circle', { r: 2.4 }));
      else wind.append(shape('path', { d: lines }), shape('path', { class: 'pennant', d: pennants }));
      svg.append(wind);
    }
    this.mark = shape('g', { class: 'mark', visibility: 'hidden' });
    this.mark.append(shape('line', { x1: LEFT, x2: right }), shape('circle', { class: 'dew', r: 4 }), shape('circle', { class: 't', r: 4 }));
    svg.append(this.mark);
  }

  /** The numbers under the drawing. */
  numbers() {
    const { rising, water, freezing, shear, levels } = this.about, list = make('dl');
    const cold = freezing.length ? `${(freezing.at(-1) / 1000).toFixed(1)} km` : levels[0].t <= 0 ? 'Ground' : '–';
    for (const [name, value, unit, title] of [
      ['CAPE', round(rising.cape).toLocaleString('en'), 'J/kg', 'The energy that air from near the ground gains while it rises by itself'],
      ['CIN', rising.cin === null ? '–' : round(rising.cin), 'J/kg', 'What it takes to lift it to there'],
      ['0 °C at', cold, '', 'Height above the sea up to which it is warmer'],
      ['PWAT', round(water), 'mm', 'Precipitable water: all the vapour above, as rain'],
      ['6 km shear', shear === null ? '–' : round(shear * KNOTS), 'kt', 'Between the wind at the ground and that 6 km above it'],
    ]) {
      const one = make('div');
      one.title = title;
      const number = make('dd', minus(value));
      if (unit && value !== '–') number.append(make('small', ` ${unit}`, unit === 'J/kg' ? 'energy' : ''));
      one.append(make('dt', name), number);
      list.append(one);
    }
    return list;
  }

  /** Say what is at a pressure, or with null at the ground, and mark it. */
  tell(pressure) {
    const { levels } = this.about, level = pressure === null ? levels[0] : at(levels, Math.min(levels[0].p, Math.max(levels.at(-1).p, pressure))), { p, t, dew, z } = level;
    const speed = Math.hypot(level.u, level.v), wind = speed < .5 ? 'no wind' : `${COMPASS[round(from(level) / 45) % 8]} ${round(speed * KNOTS)} kt`;
    const where = make('span', `${p === levels[0].p ? 'Ground' : `${round(p)} mb`}, ${round(z).toLocaleString('en')} m, ${wind}`, 'where');
    this.said.replaceChildren(where, make('span', minus(`${round(t)} °C`), 't'), make('span', minus(`dew point ${round(dew)} °C`), 'dew'));
    this.svg.setAttribute('aria-valuenow', round(p));
    this.svg.setAttribute('aria-valuetext', [...this.said.children].map(part => part.textContent).join(', '));
    if (this.filled) where.append(make('span', 'interpolated'));
    this.told = p;
    this.pointed = pressure;
    this.mark.setAttribute('visibility', pressure === null ? 'hidden' : 'visible');
    const y = this.y(p), [line, ...dots] = this.mark.children;
    line.setAttribute('y1', y);
    line.setAttribute('y2', y);
    for (const [i, celsius] of [dew, t].entries()) {
      const x = this.x(celsius, p);
      dots[i].setAttribute('cx', x);
      dots[i].setAttribute('cy', y);
      dots[i].setAttribute('visibility', x < LEFT || x > this.width - RIGHT ? 'hidden' : 'inherit');
    }
  }

  focus() { this.svg.focus({ preventScroll: true }); }

  listen() {
    const { svg } = this, point = e => this.tell(this.pressure((e.clientY - svg.getBoundingClientRect().top) * this.height / svg.getBoundingClientRect().height));
    svg.addEventListener('pointermove', point);
    svg.addEventListener('pointerdown', point);
    svg.addEventListener('pointerleave', e => { if (e.pointerType === 'mouse') this.tell(null); }); // what a finger chose stays
    svg.addEventListener('blur', () => this.tell(null));
    svg.addEventListener('keydown', e => {
      const to = { ArrowUp: this.told - 25, ArrowDown: this.told + 25, End: TOP, Home: BOTTOM }[e.key];
      if (!to) return;
      this.tell(Math.round(to / 25) * 25);
      e.preventDefault();
      e.stopPropagation();
    });
  }
}
