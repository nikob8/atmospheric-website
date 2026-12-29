// The air above any place in the model that is showing, for the skew-T on the card. The files are for squares of the Earth, each with
// all levels and hours, so that one is fetched with the first click there, and the time can then move on without waiting.
//
// `soundings` in the index of a model says what is in them: apart and size, the degrees from one point to the next and from one side of a square to the
// other, hours, levels, in mb, and steps, the size of one step of each kind of number. A square is called after its row from the north pole and its
// column from 0° east. It has, one map after the other, the height of the ground, then for every hour the pressure there, and the
// temperature, how far the dew point is under it, and the wind to the east and to the north, each of them near the ground and then at the levels.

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

  /** The part of the forecast that a time is in: the places of two hours in the list, and how far it is from one to the other. */
  between(time) {
    const hour = (time - Date.parse(this.forecast.weather.index.updated)) / HOUR, { hours } = this.shape, next = hours.findIndex(one => one >= hour);
    if (next < 0 || hour < hours[0]) return null;
    return hours[next] === hour ? { before: next, after: next, part: 0 } : { before: next - 1, after: next, part: (hour - hours[next - 1]) / (hours[next] - hours[next - 1]) };
  }

  /**
   * What sounding() makes of the air at the point of the model that is closest to a place, for the time that is showing: { about, name, filled }, where filled
   * is whether it is made from the hours before and after. Or { coming } or { failed } while it is not here, or null where there is none.
   */
  at({ lon, lat }) {
    const { shape, forecast, time, when } = this;
    if (!when) return null;
    const { apart, size, levels, steps } = shape, side = size / apart;
    const y = Math.round((90 - lat / DEGREE) / apart), x = Math.round((lon / DEGREE + 360) / apart) % (360 / apart), row = Math.min(Math.floor(y / side), 180 / size - 1), column = Math.floor(x / side);
    const width = side, height = side + (row === 180 / size - 1), deep = levels.length + 1; // the last row has the south pole too
    const square = this.square(`${forecast.weather.id}/${forecast.weather.index.folder}/air-${row}-${column}`, { width, height, parts: 1 + shape.hours.length * (1 + 4 * deep) });
    if (!square.whole) return square.failed ? { failed: true } : { coming: true };
    const map = part => square.whole[(part * height + y - row * side) * width + x - column * side];
    const value = (hour, i) => map(1 + hour * (1 + 4 * deep) + i), mixed = i => value(when.before, i) * (1 - when.part) + value(when.after, i) * when.part;
    const pressure = mixed(0) * steps.pressure, all = [pressure, ...levels].map((p, i) => {
      const [t, under, u, v] = [0, 1, 2, 3].map(kind => mixed(1 + kind * deep + i) * steps[['t', 'dew', 'wind', 'wind'][kind]]);
      return { p, t, dew: t - under, u, v };
    });
    return { about: sounding({ ground: map(0), levels: all }), name: `${row}-${column}-${y}-${x} ${forecast.weather.index.folder} ${time}`, filled: when.part > 0 };
  }

  /** The numbers of a square, or their state while they are not here. */
  square(name, shape) {
    const { squares } = this, had = squares.get(name);
    if (had && !(performance.now() > had.retry)) return had;
    const loading = { failed: had?.failed }; // so that the card stays as it is while it tries again
    squares.set(name, loading);
    for (const old of [...squares.keys()].slice(0, -KEEP)) squares.delete(old);
    this.forecast.unpack(new URL(`../data/${name}.bin`, import.meta.url).href, { ...shape, table: true }).then(({ whole }) => squares.set(name, { whole })).catch(error => {
      console.warn(error);
      squares.set(name, { failed: true, retry: performance.now() + AGAIN });
      setTimeout(this.changed, AGAIN + 100);
    }).finally(this.changed);
    return loading;
  }
}
