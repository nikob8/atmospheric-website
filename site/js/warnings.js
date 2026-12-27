// Weather warnings in the United States: dangerous weather is there, or on its way.
//
// Those for tornadoes, thunderstorms, floods and snow squalls are each for a small area of
// their own, and change by the minute. The page asks for them itself, every few minutes, from
// Iowa State University's live copy of the National Weather Service feed. The others go by
// county or river, and are in a file made by tools/update_alerts.py.

import { Alerts, ink, inside, urgency } from './alerts.js';

const RAD = Math.PI / 180;
const DIAMOND = 9; // pixels: a smaller one is a diamond too
const URGENT = ['TO', 'EW', 'SV', 'FF', 'SQ']; // the most urgent first
const KINDS = { TO: 'tornado', EW: 'wind', SV: 'storm', FF: 'flood', SQ: 'winter', FA: 'flood' };
const rank = area => (area.kind === 'tropical' ? 5 : 20) + urgency.indexOf(area.kind); // a hurricane warning goes before a tornado watch, which has 10

export class Warnings extends Alerts {
  constructor(changed) {
    super(changed, { url: 'https://mesonet.agron.iastate.edu/geojson/sbw.geojson', read: polygons, file: 'us-warnings', rank });
  }

  get note() {
    return this.group.visible ? `${this.part('Local storms and floods', this.live, area => area.live)}. ${this.part('Rivers and larger areas', this.rest, area => !area.live)}` : '';
  }

  /** Small diamonds for the urgent ones, until the outlines are large enough to see. */
  visible() { return this.group.visible && this.heard.some(area => area.urgent && area.gone > Date.now()); }

  paint(pen, view, taken) {
    for (const area of this.now('areas').filter(area => area.urgent).sort((a, b) => b.rank - a.rank)) { // the most urgent on top
      const at = view.project(area.lon, area.lat), size = area.radius * view.scale, half = Math.max(6, size);
      if (at.facing < .05) continue;
      if (size < 40) taken.push([at.x - half, at.y - half, at.x + half, at.y + half]); // no names on top
      if (size > DIAMOND) continue;
      pen.fillStyle = ink(area.kind);
      pen.beginPath();
      for (const [x, y] of [[0, -4], [4, 0], [0, 4], [-4, 0]]) pen.lineTo(at.x + x, at.y + y);
      pen.fill();
    }
  }

  /**
   * The address of the small warning at a screen position, or of the nearest one within reach. An urgent one goes
   * first. While it is only a diamond it catches from further away, and the others from 25 km at most.
   */
  tapped([x, y], view, reach) {
    if (!this.group.visible) return null;
    const limit = area => area.urgent && area.radius * view.scale <= DIAMOND ? reach : Math.min(reach / 2, .004 * view.scale);
    const near = this.now('areas').filter(area => area.alone).map(area => ({ area, away: distance(x, y, area.rings, view) })).filter(({ area, away }) => away < limit(area));
    return near.sort((a, b) => !!b.area.urgent - !!a.area.urgent || a.away - b.away || a.area.rank - b.area.rank)[0]?.area.url ?? null;
  }
}

/** Pixels from a screen position to the edge of an area, and 0 inside it. */
function distance(x, y, rings, view) {
  let least = Infinity;
  const shown = rings.map(ring => ring.map(([lon, lat]) => view.project(lon * RAD, lat * RAD)));
  if (shown.flat().some(at => at.facing < .05)) return least; // behind the Earth, or on its edge
  if (inside(x, y, shown.map(ring => ring.map(at => [at.x, at.y])))) return 0;
  for (const ring of shown) {
    for (let i = 1; i < ring.length; i++) {
      const a = ring[i - 1], dx = ring[i].x - a.x, dy = ring[i].y - a.y, along = Math.min(1, Math.max(0, ((x - a.x) * dx + (y - a.y) * dy) / (dx * dx + dy * dy || 1)));
      least = Math.min(least, Math.hypot(a.x + along * dx - x, a.y + along * dy - y));
    }
  }
  return least;
}

function polygons({ features }) {
  return features.filter(({ properties: p, geometry }) => KINDS[p.phenomena] && p.significance === 'W' && geometry).map(({ properties: p, geometry }) => {
    const rings = geometry.coordinates.flat(), all = rings.flat(), urgent = URGENT.includes(p.phenomena), until = Date.parse(p.expire_utc);
    const middle = k => (Math.min(...all.map(at => at[k])) + Math.max(...all.map(at => at[k]))) / 2, lon = middle(0) * RAD, lat = middle(1) * RAD;
    const notes = [
      p.is_emergency && `${p.phenomena === 'TO' ? 'Tornado' : 'Flash flood'} emergency`,
      p.phenomena === 'TO' && p.tornadotag === 'OBSERVED' && 'Tornado observed',
      p.phenomena === 'SV' && p.tornadotag === 'POSSIBLE' && 'Tornado possible',
      p.windtag && `Wind up to ${Math.round(p.windtag)} mph (${Math.round(p.windtag * 1.609 / 5) * 5} km/h)`,
      p.hailtag && `Hail up to ${p.hailtag} in (${(p.hailtag * 2.54).toFixed(1)} cm)`,
      p.phenomena === 'FF' && p.floodtag_damage && `Damage threat: ${p.floodtag_damage.toLowerCase()}`,
      p.phenomena === 'SQ' && p.squalltag && `Impact: ${p.squalltag.toLowerCase()}`,
    ].filter(Boolean);
    return {
      kind: KINDS[p.phenomena], rank: urgent ? URGENT.indexOf(p.phenomena) - (p.is_emergency ? 10 : 0) : rank({ kind: KINDS[p.phenomena] }), name: p.ps[0] + p.ps.slice(1).toLowerCase(), url: p.href,
      from: 0, begin: Date.parse(p.issue), until, gone: Math.min(until, Date.now() + 3600000), // it may be cancelled, and each answer renews this
      open: until - Date.parse(p.polygon_begin) >= 21 * 86400000, // that is how the source writes 'until further notice'
      rings, alone: true, live: true, urgent, lon, lat, radius: Math.max(...all.map(at => Math.hypot((at[0] * RAD - lon) * Math.cos(lat), at[1] * RAD - lat))),
      notes, also: notes.map(note => note[0].toLowerCase() + note.slice(1)).join(', '),
    };
  });
}
