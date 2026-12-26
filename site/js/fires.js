// Fires seen by satellite in the last 24 hours, from NASA FIRMS. Each dot is a
// square about a kilometre across, in which there may be many detections. Most are
// fires; some are volcanoes, gas flares or other hot places.

import { Group } from 'three';
import { dotMaterial, dotMesh } from './dots.js';
import { Feed, ago } from './feed.js';
import { decode } from './outline-build.js';
import { toVector } from './view.js';

const RAD = Math.PI / 180;

export class Fires {
  group = new Group();
  material = dotMaterial();
  count = 0;

  constructor(changed) {
    this.feed = new Feed('../data/fires.json', data => this.take(data), changed);
    this.group.visible = false;
  }

  set on(on) { this.group.visible = this.feed.on = on; }

  /** The file is described in tools/update_events.py. */
  take({ updated, at, power, before, detections }) {
    const degrees = decode(at, 100), n = power.length;
    const places = new Float32Array(n * 3), heat = new Float32Array(n), age = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      places.set(toVector(degrees[2 * i] * RAD, degrees[2 * i + 1] * RAD), 3 * i);
      heat[i] = Math.min(1, Math.log10(1 + power[i]) / 2.7); // 500 MW and up is hottest
      age[i] = Math.min(1, before[i] / 144);
    }
    for (const old of this.group.children) old.geometry.dispose();
    this.group.clear();
    this.group.add(dotMesh(places, heat, age, this.material, 20));
    Object.assign(this, { count: n, places, power, before, detections, time: Date.parse(updated) });
  }

  update(view) {
    const near = Math.min(1, Math.max(0, Math.log2(view.zoom) / 4)); // 0 for the whole globe, 1 from 16 times closer
    this.material.uniforms.size.value = 2 + 5 * near;
    this.material.uniforms.glow.value = .45 + .55 * near;
  }

  /** What there is to say about the fires within reach of a place, or null. reach is in radians. */
  about(place, reach) {
    if (!this.group.visible || !this.count) return null;
    const [x, y, z] = toVector(place.lon, place.lat), limit = Math.cos(reach), p = this.places;
    let count = 0, strongest = 0, latest = Infinity;
    for (let i = 0; i < this.count; i++) {
      if (p[3 * i] * x + p[3 * i + 1] * y + p[3 * i + 2] * z < limit) continue;
      count += this.detections[i];
      strongest = Math.max(strongest, this.power[i]);
      latest = Math.min(latest, this.before[i]);
    }
    if (!count) return null;
    const lon = (place.lon / RAD).toFixed(2), lat = (place.lat / RAD).toFixed(2);
    return {
      title: count === 1 ? 'Fire detection' : `${count.toLocaleString('en')} fire detections`,
      lines: [
        `${count === 1 ? 'Heat' : 'Strongest'}: ${strongest < 1 ? 'under 1' : strongest.toLocaleString('en')} MW`,
        `Last seen ${ago(new Date(this.time - latest * 600000))}`,
      ],
      link: { text: 'See it on NASA FIRMS', url: `https://firms.modaps.eosdis.nasa.gov/map/#d:24hrs;@${lon},${lat},10.0z` },
    };
  }
}
