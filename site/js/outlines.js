// Coastlines, lakes and borders at three levels of detail. Finer files load
// only when someone zooms in far enough to need them.

import { Group } from 'three';
import { lineMaterial, lineMesh } from './lines.js';

const INKS = {
  coast: { color: [.80, .85, .89], width: 1.25, order: 13 },
  lake: { color: [.37, .43, .48], width: 1, order: 12 },
  border: { color: [.52, .58, .63], width: 1, order: 11 },
  state: { color: [.39, .43, .46], width: 1, order: 10, over: true },
  county: { color: [.24, .265, .285], width: 1, order: 9, over: true }, // of the United States, in the last file only
  disputed: { color: [.52, .58, .63], width: 1, order: 10, dashed: true },
};

// from: show at this many pixels per degree. load: fetch a little earlier.
const LEVELS = [
  { file: 'outlines-0.json', cell: 360, from: 0, load: 0 },
  { file: 'outlines-1.json', cell: 30, from: 14, load: 11 },
  { file: 'outlines-2.json', cell: 10, from: 70, load: 45 },
];
const OVER = { state: [.50, .55, .59], county: [.36, .39, .42] }; // close up, over clouds or the colours of the weather
const FADE = .25; // seconds

function read(url, cell) {
  return new Promise((resolve, reject) => {
    const inline = () => import('./outline-build.js').then(m => m.build(url, cell)).then(resolve, reject);
    let worker;
    try { worker = new Worker(new URL('./outline-worker.js', import.meta.url), { type: 'module' }); } catch { return inline(); }
    worker.onmessage = ({ data }) => { worker.terminate(); data.error ? reject(new Error(data.error)) : resolve(data.cells); };
    worker.onerror = () => { worker.terminate(); inline(); };
    worker.postMessage({ url, cell });
  });
}

export class Outlines {
  group = new Group();
  hidden = new Set(); // kinds switched off in the menu

  constructor(changed) {
    this.changed = changed;
    this.levels = LEVELS.map(level => ({ ...level, state: 'idle', alpha: 0, retry: 0, group: new Group(), materials: {} }));
    this.group.add(...this.levels.map(l => l.group));
  }

  get ready() { return this.levels.some(l => l.state === 'ready'); }

  async load(level) {
    level.state = 'loading';
    try {
      const cells = await read(new URL(`../data/${level.file}`, import.meta.url).href, level.cell);
      for (const { kind, bounds, pieces } of cells) {
        const ink = INKS[kind];
        const material = level.materials[kind] ??= lineMaterial(ink);
        const mesh = lineMesh(pieces, bounds, material, ink.order);
        mesh.userData = { kind, ...bounds };
        level.group.add(mesh);
      }
      level.state = 'ready';
    } catch (error) {
      level.state = 'idle';
      level.retry = performance.now() + 10000;
      throw error;
    } finally {
      this.changed();
    }
  }

  /** Called before each frame. covered: something is drawn beneath the lines. Returns true while one level is fading into another. */
  update(view, camera, dt, covered) {
    const perDegree = view.scale * Math.PI / 180;
    for (const level of this.levels) {
      if (level.state === 'idle' && perDegree >= level.load && performance.now() > level.retry) this.load(level).catch(console.warn);
    }
    const best = this.levels.findLast(l => l.state === 'ready' && perDegree >= l.from) ?? this.levels[0];
    // Bring the new level in fully before the old one goes, or every line would blink.
    const arriving = best.alpha < 1;
    let fading = false;
    for (const level of this.levels) {
      const goal = level === best ? 1 : arriving ? level.alpha : 0;
      level.alpha = goal > level.alpha ? Math.min(goal, level.alpha + dt / FADE) : Math.max(goal, level.alpha - dt / FADE);
      if (level.alpha !== (level === best ? 1 : 0)) fading = true;
      level.group.visible = level.alpha > 0;
      if (!level.group.visible) continue;
      for (const m of Object.values(level.materials)) m.uniforms.alpha.value = level.alpha;
      const { state, county } = level.materials, counties = !!county && !this.hidden.has('county');
      if (county) {
        // Some borders of counties are those of a state. They stay, as faint as the others, when the states are switched off.
        for (const [material, kind] of [[county, 'county'], [state, counties && this.hidden.has('state') ? 'county' : 'state']]) {
          material.uniforms.color.value.set(...(covered ? OVER[kind] : INKS[kind].color));
        }
      }
      for (const mesh of level.group.children) {
        const { kind, center: c, radius } = mesh.userData, { x, y, z } = camera.position;
        const above = c[0] * x + c[1] * y + c[2] * z + radius * view.dist > 1; // some of the cell is this side of the horizon
        mesh.visible = above && (!this.hidden.has(kind) || counties && kind === 'state');
      }
    }
    return fading;
  }
}
