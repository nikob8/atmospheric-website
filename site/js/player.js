// The player of the radar: when the picture on the globe was made, a bar to drag through the past
// two hours, and buttons to play and stop, and to go one picture back or on. It looks like the time
// bar of the forecast, which is under it while there are pressure lines too.

import { clock } from './feed.js';

const $ = id => document.getElementById(id);

export class Player {
  constructor(radar) {
    this.radar = radar;
    const slider = $('past-slider'), at = () => radar.held ?? radar.shown.time, stop = () => radar.go(at());
    let pointed = false;
    slider.addEventListener('pointerdown', () => { pointed = true; stop(); }); // also when it is not moved
    for (const type of ['pointerup', 'pointercancel']) addEventListener(type, () => { pointed = false; });
    slider.addEventListener('keydown', e => { if (/^(Home|End|Page.*|Arrow.*)$/.test(e.key)) stop(); });
    slider.addEventListener('input', () => {
      const { listed, times } = radar, was = at(), wanted = listed[slider.value];
      radar.go(wanted);
      if (!pointed && radar.held === was) radar.go(times[times.indexOf(was) + Math.sign(wanted - was)] ?? was); // over a picture that is not here
    });
    $('past-play').addEventListener('click', () => radar.play(!radar.running));
    $('past-back').addEventListener('click', () => radar.ready && radar.step(-1));
    $('past-next').addEventListener('click', () => radar.ready && radar.step(1));
  }

  /** Called with every frame. Returns whether it came or went. */
  refresh() {
    const { radar } = this, past = $('past'), slider = $('past-slider'), show = radar.playable, turned = past.hidden === show;
    if (!show && past.contains(document.activeElement)) $('globe').focus({ preventScroll: true });
    past.hidden = !show;
    if (!show) return turned;
    const { there, listed, shown: { time }, running } = radar, at = listed.indexOf(time), last = listed.length - 1;
    const minutes = Math.max(0, Math.round((Date.now() - time) / 60000));
    const ago = !there ? 'Loading' : `${minutes < 60 ? minutes : `${Math.floor(minutes / 60)} h ${`${minutes % 60}`.padStart(2, '0')}`} min ago`;
    const now = [at, last, time, ago, running].join();
    if (now === this.now && +slider.value === at) return turned;
    this.now = now;
    const when = clock(time);
    slider.max = last;
    slider.value = at;
    slider.style.setProperty('--at', `${100 * at / Math.max(1, last)}%`);
    slider.setAttribute('aria-valuetext', running ? 'Playing' : `${when}, ${ago}`); // not read out at every step
    $('past-when').textContent = when;
    $('past-ago').textContent = ago;
    past.classList.toggle('playing', running);
    for (const one of past.querySelectorAll('button, input')) one.setAttribute('aria-disabled', !there);
    $('past-play').setAttribute('aria-label', running ? 'Pause' : 'Play the radar');
    return turned;
  }
}
