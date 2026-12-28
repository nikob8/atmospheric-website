// Words and symbols, drawn flat over the globe on their own canvas. Painters
// take turns, the most important first, and leave a box around whatever they
// draw so that nothing later lands on it.

import { toVector } from './view.js';

export const FONT = size => `400 ${size}px Barlow, "Helvetica Neue", Arial, sans-serif`;

export const overlaps = (box, taken) => taken.some(t => box[0] < t[2] && box[2] > t[0] && box[1] < t[3] && box[3] > t[1]);

export class Overlay {
  blank = true;

  constructor(canvas) {
    this.canvas = canvas;
    this.pen = canvas.getContext('2d');
  }

  /** painters: objects with visible(view) and paint(pen, view, taken). keepOut: boxes that belong to the controls. */
  draw(view, ratio, keepOut, painters) {
    const { canvas, pen } = this, wanted = painters.filter(p => p.visible(view));
    if (!wanted.length && this.blank) return;
    const w = Math.round(view.width * ratio), h = Math.round(view.height * ratio);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    pen.setTransform(ratio, 0, 0, ratio, 0, 0);
    pen.clearRect(0, 0, view.width, view.height);
    pen.textBaseline = 'middle';
    pen.lineJoin = 'round';
    const taken = [...keepOut];
    for (const painter of wanted) {
      painter.paint(pen, view, taken);
      pen.globalAlpha = 1;
    }
    this.blank = !wanted.length;
  }
}

/** The places that show at a zoom level, each with where it is on the screen. places: sorted by `from`, the level at which each appears. up is its vector. */
export function* around(places, view, level) {
  // Most of them are far away, and a look at the angle to them is enough to skip them.
  const [x, y, z] = toVector(view.lon, view.lat), edge = view.hit(-100, -50)?.[2] ?? 1 / view.dist;
  for (const place of places) {
    if (place.from > level) break;
    if (place.up[0] * x + place.up[1] * y + place.up[2] * z < edge) continue;
    const at = view.project(place.lon, place.lat);
    if (at.facing > .2) yield [place, at];
  }
}

/** The item drawn nearest to a screen position, within reach pixels of it: { item, away }, or undefined. Items have a lon and lat. */
export const nearest = (...of) => nearby(...of)[0];

/** All that are in reach, the nearest first. */
export const nearby = (items, [x, y], view, reach) => items
  .map(item => ({ item, at: view.project(item.lon, item.lat) })).filter(({ at }) => at.facing > .05)
  .map(({ item, at }) => ({ item, away: Math.hypot(at.x - x, at.y - y) })).filter(o => o.away < reach + 6)
  .sort((a, b) => a.away - b.away);

/** Text with a black edge, so that lines beneath it do not run through the letters. */
export function write(pen, text, x, y, color) {
  pen.lineWidth = 3;
  pen.strokeStyle = '#000';
  pen.fillStyle = color;
  pen.strokeText(text, x, y);
  pen.fillText(text, x, y);
}
