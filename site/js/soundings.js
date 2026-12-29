// The air above any place in the model that is showing, for the skew-T on the card. The files are for squares of the Earth, each with
// all levels and hours, so that one is fetched with the first click there, and the time can then move on without waiting.
//
// `soundings` in the index of a model says what is in them: apart and size, the degrees from one point to the next and from one side of a square to the
// other, hours, levels, in mb, and steps, the size of one step of each kind of number. tools/soundings.py makes the files and describes them.

import { sounding } from './sounding.js';

const DEGREE = Math.PI / 180, HOUR = 3600000, KEEP = 12; // squares
const AGAIN = 15000; // milliseconds after which to try again

export class Soundings {
  squares = new Map(); // by address: { whole }, or { failed, retry } while there is none

  /** changed() is called when something has arrived. */
  constructor(forecast, changed) { Object.assign(this, { forecast, changed }); }

  /** What the index of the model that is showing says about them, or null when it has none. */
  get shape() { return this.forecast.weather.index?.soundings ?? null; }

  /** The time that is showing. */
  get time() { return this.forecast.shown?.time ?? this.forecast.times[this.forecast.wanted]; }

  /** What between() says about that, or null when there is nothing for it. */
  get when() { return this.shape && this.time ? this.between(this.time) : null; }

  /** Whether there is something for it at a place. A model may end at the equator. */
  over({ lat }) { return !!this.when && lat >= (this.forecast.weather.index.south ?? -90) * DEGREE; }

  /** The part of the forecast that a time is in: the places of two hours in the list, and how far it is from one to the other. */
  between(time) {
    const hour = (time - Date.parse(this.forecast.weather.index.updated)) / HOUR, { hours } = this.shape, next = hours.findIndex(one => one >= hour);
    if (next < 0 || hour < hours[0]) return null;
    return hours[next] === hour ? { before: next, after: next, part: 0 } : { before: next - 1, after: next, part: (hour - hours[next - 1]) / (hours[next] - hours[next - 1]) };
  }

  /**
   * What sounding() makes of the air at a place, from the four points of the model around it, for the time that is showing: { about, name, filled }, where filled
   * is whether it is made from the hours before and after. Or { coming } or { failed } while it is not here, or null where there is none.
   */
  at({ lon, lat }) {
    if (!this.over({ lat })) return null;
    const { shape, forecast, time, when } = this;
    const { apart, size, levels, low, steps } = shape, side = size / apart, points = side + 1; // the first ones of the next square are in it too
    const y = (90 - lat / DEGREE) / apart, x = (lon / DEGREE + 360) % 360 / apart, row = Math.min(Math.floor(y / side), 180 / size - 1), column = Math.floor(x / side);
    const deep = levels.length + 1, each = 1 + 4 * deep; // maps of an hour
    const square = this.square(`${forecast.weather.id}/${forecast.weather.index.folder}/air-${row}-${column}`, { width: points, height: points, parts: 1 + shape.hours.length * each });
    if (!square.whole) return square.failed ? { failed: true } : { coming: true };
    const top = Math.min(Math.floor(y - row * side), side - 1), left = Math.floor(x - column * side), down = y - row * side - top, across = x - column * side - left;
    const corners = [[0, (1 - down) * (1 - across)], [1, (1 - down) * across], [points, down * (1 - across)], [points + 1, down * across]];
    const map = (part, change = number => number) => corners.reduce((sum, [off, share]) => sum + change(square.whole[(part * points + top) * points + left + off]) * share, 0);
    const value = (i, change) => map(1 + when.before * each + i, change) * (1 - when.part) + map(1 + when.after * each + i, change) * when.part;
    const pressure = value(0) * steps.pressure, all = [pressure, ...levels].map((p, i) => {
      const fine = i && p < low ? 1 : 0, t = value(1 + i) * steps.t[fine], under = value(1 + deep + i, number => number * number) * steps.dew[fine], [u, v] = [2, 3].map(kind => value(1 + kind * deep + i) * steps.wind);
      return { p, t, dew: t - under, u, v };
    });
    return { about: sounding({ ground: map(0), levels: all }), name: `${forecast.weather.id} ${forecast.weather.index.folder} ${lon} ${lat} ${time}`, filled: when.part > 0 };
  }

  /** The numbers of a square, or their state while they are not here. */
  square(name, shape) {
    const { squares } = this, had = squares.get(name);
    if (had && !(performance.now() > had.retry)) return had;
    const loading = { failed: had?.failed }; // so that the card stays as it is while it tries again
    squares.set(name, loading);
    for (const old of [...squares.keys()].slice(0, -KEEP)) squares.delete(old);
    const { feed } = this.forecast.weather;
    this.forecast.unpack(new URL(`../data/${name}.bin`, import.meta.url).href, { ...shape, table: true }).then(({ whole }) => squares.set(name, { whole })).catch(error => {
      console.warn(error);
      squares.set(name, { failed: true, retry: performance.now() + AGAIN });
      feed.last = 0; // only the newest run has them, and that may be another one by now
      feed.check();
      setTimeout(this.changed, AGAIN + 100);
    }).finally(this.changed);
    return loading;
  }
}
