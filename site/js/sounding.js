// The air above a place, from the ground up to 100 mb, and what follows from it: the way of a parcel of air that rises
// from the ground, and the numbers that forecasters read from a sounding. Only sums, with nothing of the page. skewt.js draws it.

const ZERO = 273.15, GRAVITY = 9.80665, DRY = 287.05, HEAT = 1005.7, LIGHT = .622; // m/s², J/kg/K twice, and the weight of water vapour next to that of dry air
const FINE = 5; // mb from one step of the parcel to the next
const MIXED = 15; // mb above the ground, about 130 m, whose mean the parcel starts with. That gives about the CAPE that GFS itself has. The air at 2 m alone would give nearly half as much again
const DEEP = 6000; // metres above the ground, for the wind shear

/** Vapour pressure in mb at which air of a temperature in °C is full (Bolton 1980), over water also when it freezes, as is usual on these charts. */
const full = celsius => 6.112 * Math.exp(17.67 * celsius / (celsius + 243.5));
/** Kilograms of water vapour with each one of dry air, at a pressure in mb. */
const mixing = (dew, pressure) => { const e = Math.min(full(dew), .5 * pressure); return LIGHT * e / (pressure - e); };
/** The temperature in kelvin at which dry air would be as light. */
const virtual = (celsius, ratio) => (celsius + ZERO) * (1 + ratio / LIGHT) / (1 + ratio);

/** The dew point in °C of air with some water vapour, the other way round from mixing(). */
const dewpoint = (ratio, pressure) => { const l = Math.log(ratio * pressure / (LIGHT + ratio) / 6.112); return 243.5 * l / (17.67 - l); };

/** °C at a pressure on the dry adiabat that goes through a temperature at another pressure. */
export const dry = (celsius, from, to) => (celsius + ZERO) * (to / from) ** (DRY / HEAT) - ZERO;

/** How fast saturated air cools with ln p, when all water that condenses falls out of it. */
function cooling(celsius, pressure) {
  const kelvin = celsius + ZERO, ratio = mixing(celsius, pressure), latent = 2.501e6 - 2370 * celsius;
  return (DRY * kelvin + latent * ratio) / (HEAT + latent * latent * ratio * LIGHT / (DRY * kelvin * kelvin));
}

/** °C at a pressure on the moist adiabat that goes through a temperature at another pressure. */
export function moist(celsius, from, to) {
  const steps = Math.ceil(Math.abs(Math.log(to / from)) / .02), by = Math.log(to / from) / steps;
  let t = celsius;
  for (let i = 0; i < steps; i++) {
    const p = from * Math.exp(i * by), half = t + by / 2 * cooling(t, p);
    t += by * cooling(half, p * Math.exp(by / 2));
  }
  return t;
}

/** How far through the air between two levels a pressure is, 0 to 1, counted as the height is. */
const along = (below, above, pressure) => Math.log(below.p / pressure) / Math.log(below.p / above.p);

/** The air at a pressure between the levels, or null when that is under the ground or above the top. */
export function at(levels, pressure) {
  if (pressure > levels[0].p || pressure < levels.at(-1).p) return null;
  const i = Math.max(1, levels.findIndex(level => level.p <= pressure)), below = levels[i - 1], above = levels[i], part = along(below, above, pressure);
  return Object.fromEntries(Object.keys(below).map(key => [key, key === 'p' ? pressure : below[key] * (1 - part) + above[key] * part]));
}

/** The air of the lowest layer when it is mixed, as it would be at the ground: { p, t, dew }. */
function mixed(levels) {
  const { p } = levels[0], means = [0, 0];
  for (let below = .5; below < MIXED; below++) {
    const { t, dew } = at(levels, p - below);
    means[0] += dry(t, p - below, p) / MIXED;
    means[1] += mixing(dew, p - below) / MIXED;
  }
  return { p, t: means[0], dew: dewpoint(means[1], p) };
}

/**
 * The way of a parcel of the air near the ground that rises. Its path is a list of { p, t }, with where it is cloud from (`base`, in mb).
 * cape: the energy it gains in J/kg while it is lighter than the air around it, in all such layers. first and top: the pressures where the first of them begins
 * and the last one ends. free: where the one begins that gives the most. cin: what it takes to get there, less than 0. All but cape are null when it never rises by itself. area: the same with the temperature around it, [{ p, t, around }], for drawing.
 */
function parcel(levels) {
  const ground = mixed(levels), kelvin = ground.dew + ZERO, ratio = mixing(ground.dew, ground.p);
  const cloud = 1 / (1 / (kelvin - 56) + Math.log(Math.max(1, (ground.t + ZERO) / kelvin)) / 800) + 56 - ZERO; // °C at its base (Bolton 1980)
  const base = Math.min(ground.p, ground.p * ((cloud + ZERO) / (ground.t + ZERO)) ** (HEAT / DRY)), end = levels.at(-1).p;
  const stops = [ground.p, base];
  for (let p = Math.ceil(ground.p / FINE - 1) * FINE; p >= end; p -= FINE) stops.push(p);
  stops.sort((a, b) => b - a);
  const path = [];
  for (const p of stops) {
    if (p < end || p === path.at(-1)?.p) continue;
    const before = path.at(-1), t = p >= base ? dry(ground.t, ground.p, p) : moist(before.p > base ? cloud : before.t, Math.min(before.p, base), p);
    const around = at(levels, p), wet = p >= base ? ratio : mixing(t, p);
    path.push({ p, t, around: around.t, lift: virtual(t, wet) - virtual(around.t, mixing(around.dew, p)) });
  }
  // Every layer in which it is lighter than the air around it, from the bottom up, with where exactly that begins and ends.
  const layers = [];
  let sum = 0, start = null, against = 0;
  for (let i = 1; i < path.length; i++) {
    const a = path[i - 1], b = path[i], deep = Math.log(a.p / b.p), energy = (one, two, part) => DRY * (one + two) / 2 * deep * part;
    const crossed = a.lift > 0 !== b.lift > 0, part = crossed ? a.lift / (a.lift - b.lift) : 1, where = a.p * (b.p / a.p) ** part;
    if (a.lift > 0) { start ??= { p: a.p, against }; sum += energy(a.lift, crossed ? 0 : b.lift, part); }
    else against += energy(a.lift, crossed ? 0 : b.lift, part);
    if (!crossed) continue;
    if (a.lift > 0) { layers.push({ free: start.p, top: where, energy: sum, against: start.against }); start = null; sum = 0; against += energy(0, b.lift, 1 - part); }
    else { start = { p: where, against }; sum = energy(0, b.lift, 1 - part); }
  }
  if (start) layers.push({ free: start.p, top: end, energy: sum, against: start.against });
  const real = layers.filter(layer => layer.top < base && layer.energy > 1), last = real.at(-1); // what is lighter only below the cloud is no more than warm ground
  const main = real.reduce((most, layer) => layer.energy > (most?.energy ?? 0) ? layer : most, null); // a thin one on the way does not end what it takes
  return {
    path, base, cape: real.reduce((sum, layer) => sum + layer.energy, 0), cin: main && Math.min(0, main.against), free: main?.free ?? null, first: real[0]?.free ?? null, top: last?.top ?? null,
  };
}

/** Degrees, clockwise from north, from which a wind comes. */
export const from = ({ u, v }) => (Math.atan2(-u, -v) * 180 / Math.PI + 360) % 360;

/**
 * raw: { ground, pressure, levels } with the height of the ground in metres and the pressure there in mb, and levels a list of { p, t, dew, u, v } from the
 * ground up, in mb, °C and m/s. The first of them is the air at the ground. Those that are under it are left out. Returns that with the height z of each
 * level, and rising, which is parcel(), water, the millimetres of rain if all vapour above fell, freezing, the heights in metres above the sea at which the air goes from above 0 °C to
 * below on the way up, and shear, how different the wind is 6 km above the ground, in m/s.
 */
export function sounding({ ground, levels: all }) {
  const levels = [{ ...all[0], z: ground }];
  let water = 0;
  const freezing = [];
  for (const next of all.slice(1)) {
    const last = levels.at(-1);
    if (next.p > levels[0].p - 2) continue;
    const [low, high] = [last, next].map(({ p, t, dew }) => virtual(t, mixing(dew, p))), [wet, less] = [last, next].map(({ p, dew }) => { const w = mixing(dew, p); return w / (1 + w); });
    const z = last.z + DRY * (low + high) / 2 / GRAVITY * Math.log(last.p / next.p);
    water += (wet + less) / 2 * (last.p - next.p) * 100 / GRAVITY;
    if (last.t > 0 && next.t <= 0) freezing.push(last.z + (z - last.z) * last.t / (last.t - next.t));
    levels.push({ ...next, z });
  }
  const high = levels.findIndex(({ z }) => z >= ground + DEEP), above = levels[high], below = levels[high - 1], part = high > 0 ? (ground + DEEP - below.z) / (above.z - below.z) : 0;
  const shear = high > 0 ? Math.hypot(...['u', 'v'].map(way => below[way] * (1 - part) + above[way] * part - levels[0][way])) : null;
  return { ground, levels, rising: parcel(levels), water, freezing, shear };
}
