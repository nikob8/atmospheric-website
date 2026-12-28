// The signs that pilots know from their weather maps: turbulence as one peak or, when it is severe, two, and
// severe icing as a bowl with three lines through it.

import { twice } from './station-draw.js';

export const INK = { smooth: '#a4aeb6', light: '#86d6c8', moderate: '#ffc66e', severe: '#ff7461', icing: '#b9d2ff' };
// By the strength in tools/update_pilots.py: the colour, the peaks, and the feet beside them. One foot is for what is between two.
const PEAKS = [null, ['light', 1, 0], ['moderate', 1, 1], ['moderate', 1, 2], ['severe', 2, 1], ['severe', 2, 2], ['severe', 2, 2]];

/** How rough it is, around a place on the screen and up to 8 pixels from it. */
export function bumps(pen, x, y, strength) {
  if (!strength) {
    twice(pen, INK.smooth, 1.3, () => { pen.beginPath(); pen.arc(x, y, 2.6, 0, 7); pen.stroke(); });
    return;
  }
  const [color, peaks, feet] = PEAKS[strength], low = y + (peaks > 1 ? 5 : 3.5);
  twice(pen, INK[color], 1.5, () => {
    pen.beginPath();
    if (feet) { pen.moveTo(x - 7.5, low); pen.lineTo(x - 4, low); } else pen.moveTo(x - 4, low);
    pen.lineTo(x, low - 7);
    pen.lineTo(x + 4, low);
    if (feet > 1) pen.lineTo(x + 7.5, low);
    if (peaks > 1) { pen.moveTo(x - 3.4, low - 5.4); pen.lineTo(x, low - 11.4); pen.lineTo(x + 3.4, low - 5.4); }
    pen.stroke();
  });
}

/** Severe icing. */
export function ice(pen, x, y) {
  twice(pen, INK.icing, 1.4, () => {
    pen.beginPath();
    pen.arc(x, y - 2, 6, 0, Math.PI);
    for (const by of [-2.8, 0, 2.8]) { pen.moveTo(x + by, y - 3.5); pen.lineTo(x + by, y + 7); }
    pen.stroke();
  });
}
