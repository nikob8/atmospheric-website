// Lines of latitude and longitude, closer together the further you zoom in.

import { Group } from 'three';
import { lineMaterial, lineMesh } from './lines.js';
import { pack } from './outline-build.js';

const STEPS = [{ step: 15, from: 0 }, { step: 5, from: 26 }, { step: 1, from: 130 }]; // from: pixels per degree

function draw(step) {
  const lines = [];
  const line = at => { const points = []; at(points); lines.push({ kind: 'grid', points }); };
  for (let lon = -180; lon < 180; lon += step) {
    const end = lon % 90 ? 90 - Math.max(step, 5) : 90; // only four meridians meet at the poles
    line(p => { for (let lat = -end; lat <= end; lat++) p.push(lon, lat); });
  }
  for (let lat = -90 + step; lat < 90; lat += step) line(p => { for (let lon = -180; lon <= 180; lon++) p.push(lon, lat); });
  return lines;
}

export class Grid {
  group = new Group();
  on = false;
  material = lineMaterial({ color: [.17, .19, .21], width: 1 });

  update(view) {
    this.group.visible = this.on;
    if (!this.on) return;
    const perDegree = view.scale * Math.PI / 180, best = STEPS.findLast(s => perDegree >= s.from);
    if (!best.group) {
      best.group = new Group();
      for (const { bounds, pieces } of pack(draw(best.step), best.step === 1 ? 20 : 90)) best.group.add(lineMesh(pieces, bounds, this.material, 5));
      this.group.add(best.group);
    }
    for (const s of STEPS) if (s.group) s.group.visible = s === best;
  }
}
