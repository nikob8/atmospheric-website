// A film of the past hours that goes round: it rests on the newest picture, fades back to the
// oldest one, and plays. This is its clock, and how to stop it by hand. The clouds and the
// radar are films. Each says for itself:
//   there       whether there is a film on the globe
//   times       of its pictures, from the oldest to the newest
//   pace        seconds for an hour of it
//   changed()   what to call when it was stopped or goes on

const HOUR = 3600000;
const REST = 2.2, BACK = .8, START = REST + BACK; // seconds at its end, to fade back to its start, and both
const STEP = 5; // times as fast from one picture to another by hand

export class Film {
  run = 0;     // seconds since it started
  held = null; // the time at which it is stopped by hand
  still = matchMedia('(prefers-reduced-motion: reduce)');

  /** Whether it can be played and stopped. */
  get ready() { return this.there; }

  /** Whether it moves, so that frames are needed even when nothing else changes. */
  get playing() { return this.ready && (this.held === null || this.run !== this.place(this.held)); }

  /** Whether nobody has stopped it. */
  get running() { return this.ready && this.held === null; }

  /** Whether it shows a time before the newest picture. */
  get behind() { return this.ready && (this.held ?? this.here) < this.times.at(-1); }

  /** Where in the film a time is, in seconds. */
  place(time) { return START + (time - this.times[0]) / HOUR * this.pace; }

  /** What it shows: the moment, and how far the newest picture has faded into the oldest one, 0 to 1. */
  get now() {
    const { times } = this, newest = times.at(-1), at = this.there ? this.run % this.place(newest) : 0;
    if (at < START) return { moment: newest, back: Math.max(0, at - REST) / BACK };
    return { moment: times[0] + (at - START) / this.pace * HOUR, back: 0 };
  }

  /** The time at which it would stop now. */
  get here() { return this.now.moment; }

  /** Stop it, or let it go on. */
  play(on) {
    if (!this.ready) return;
    const { here } = this;
    this.run = on && here === this.times.at(-1) ? REST : this.place(here); // from the newest picture back to the start without a rest
    this.held = on ? null : here;
    this.changed();
  }

  /** Stop at the next picture, or with -1 at the one before. */
  step(by) {
    const { times, here } = this, now = this.held ?? here, near = 60000;
    const next = by > 0 ? times.find(time => time > now + near) : times.findLast(time => time < now - near);
    if (this.held === null) this.run = this.place(here);
    this.held = next ?? times.at(by > 0 ? -1 : 0);
    this.changed();
  }

  /** Stop at the picture nearest to a time, and at once. */
  go(time) {
    if (this.ready) this.run = this.place(this.held = this.nearest(time));
    this.changed();
  }

  nearest(time) { return this.times.reduce((best, one) => Math.abs(one - time) < Math.abs(best - time) ? one : best); }

  /** Stop at the newest picture. */
  rest() {
    if (!this.ready) return;
    this.held = this.times.at(-1);
    this.run = this.place(this.held);
    this.changed();
  }

  /** Let some seconds pass. */
  pass(dt) {
    if (!this.there) this.run = 0;
    else if (this.held === null) this.run = (this.run + dt) % this.place(this.times.at(-1));
    else {
      this.held = Math.max(this.held, this.times[0]); // after a while in which a newer picture came
      const goal = this.place(this.held), left = goal - this.run, far = STEP * dt;
      this.run = !this.run || this.still.matches || Math.abs(left) <= far ? goal : this.run + Math.sign(left) * far;
    }
  }

  /** Go over to other pictures, which change() puts in place, and stay at the same moment. */
  recut(change) {
    const { there, times } = this, moment = there ? this.now.moment : null, newest = times.at(-1);
    change();
    if (this.held !== null) {
      if (this.held === newest) this.held = this.times.at(-1); // whoever looks at the newest keeps looking at it
      this.run = 0;
    } else if (there && this.there && moment < newest) this.run = this.place(Math.max(moment, this.times[0]));
  }
}
