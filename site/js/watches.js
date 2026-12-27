// Weather watches in the United States: dangerous weather is possible there, hours or
// days from now.
//
// Which tornado and severe thunderstorm watches there are the page asks itself, as it does
// for the warnings. That answer has only the box that was announced with each. Counties
// are added and cancelled later, and the counties of all watches are in a file made by
// tools/update_alerts.py. So a new watch is a box until that file has it.

import { Alerts, current, urgency } from './alerts.js';
import { ago } from './feed.js';

const BOX = 'https://www.spc.noaa.gov/products/watch/ww';
const storms = area => area.kind === 'tornado' || area.kind === 'storm';
const rank = area => (storms(area) ? 10 : 30) + urgency.indexOf(area.kind);

export class Watches extends Alerts {
  constructor(changed) {
    super(changed, { url: 'https://mesonet.agron.iastate.edu/api/1/spc_watch_outline.geojson', read: boxes, file: 'us-watches', rank, dashed: true });
  }

  /**
   * The box of a watch gives way to its counties, and those go when the box does.
   * Counties end some minutes before their box, which does not come back for that.
   */
  now(what) {
    const known = Date.now() - (this.asked ?? 0) < 10 * 60000, live = this.heard.filter(current), all = this.file[what];
    const counties = all.filter(item => current(item) && (!known || !item.url.startsWith(BOX) || live.some(box => box.url === item.url)));
    return [...counties, ...live.filter(box => !all.some(item => item.url === box.url && (current(item) || item.gone > box.gone - 30 * 60000)))];
  }

  at(place) {
    return super.at(place).map(area => ({ ...area, source: area.alone ? 'This is the box as announced. The watch goes by county.' : storms(area) && `Counties checked ${ago(area.made)}.` }));
  }

  get note() {
    return this.group.visible ? `${this.part('Tornado and thunderstorm', this.live, storms)}. ${this.part('Others', this.rest, area => !storms(area))}` : '';
  }
}

function boxes({ features }) {
  return features.filter(({ properties: p, geometry }) => ['TOR', 'SVR'].includes(p.type) && geometry).map(({ properties: p, geometry }) => {
    const tornado = p.type === 'TOR', kind = tornado ? 'tornado' : 'storm', until = Date.parse(p.utc_expired);
    return {
      kind, rank: rank({ kind }), name: `${tornado ? 'Tornado' : 'Severe thunderstorm'} watch ${p.num}`, url: `${BOX}${String(p.num).padStart(4, '0')}.html`,
      from: 0, begin: 0, until, gone: until, rings: geometry.coordinates.flat(), alone: true,
    };
  });
}
