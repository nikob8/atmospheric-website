// The bar that picks a time of the forecast and says which model it is from, the
// key to the colours, and the picker for a level. They show only while a layer
// needs them.

import { clock } from './feed.js';

const $ = id => document.getElementById(id);
const make = (tag, text = '', props = {}) => Object.assign(document.createElement(tag), { textContent: text }, props);
const day = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' });
const hour = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });

export class Timebar {
  /** moved() is called when one of them appears, goes away or changes size. The radar has a key too. */
  constructor(weather, radar, moved) {
    Object.assign(this, { weather, radar, moved, layout: JSON.stringify([false, null, null, []]) });
    const { forecast } = weather, slider = $('time-slider');
    slider.addEventListener('input', () => forecast.go(+slider.value));
    $('time-play').addEventListener('click', () => forecast.play(!forecast.playing));
    let pointed = false; // after a mouse or a finger has picked a level, the arrow keys are for the time again
    $('levels').addEventListener('pointerdown', () => { pointed = true; });
    $('levels').addEventListener('keydown', () => { pointed = false; });
    $('levels').addEventListener('click', e => { if (pointed && e.target.type === 'radio') $('globe').focus({ preventScroll: true }); });
  }

  refresh() {
    const { forecast } = this.weather, show = this.weather.on && forecast.usable, slider = $('time-slider');
    const key = (show ? this.weather.key : null) ?? this.radar.key, levels = show ? this.weather.levels : null, sources = show ? forecast.sources : [], was = this.layout;
    this.layout = JSON.stringify([show, key, levels, sources]);
    if (this.layout !== was) {
      $('time').hidden = !show;
      this.explain(key);
      this.offer(levels);
      $('time-sources').replaceChildren(...sources.map(({ name, start }) => make('span', `${name} · init ${clock(start)}`)));
      this.moved();
    }
    if (!show) return;
    const { wanted, first, last, times, playing } = forecast, time = times[wanted], hours = Math.round((time - Date.now()) / 3600000);
    slider.min = first;
    slider.max = last;
    slider.value = wanted;
    slider.style.setProperty('--at', `${100 * (wanted - first) / Math.max(1, last - first)}%`);
    const when = `${day.format(time).replace(',', '')}, ${hour.format(time)} UTC`, ahead = wanted === first ? 'Now' : `In ${hours} h`;
    slider.setAttribute('aria-valuetext', `${when}, ${ahead}`);
    $('time-when').textContent = when;
    $('time-ahead').textContent = forecast.failed ? 'Retrying' : forecast.loading ? 'Loading' : ahead;
    $('time').classList.toggle('playing', playing);
    $('card').setAttribute('aria-live', playing ? 'off' : 'polite'); // not read out at every step
    $('time-play').setAttribute('aria-label', playing ? 'Pause' : 'Play the forecast');
  }

  /** The key: weather.js describes it. */
  explain(key) {
    $('key').hidden = !key;
    if (!key) return;
    const marks = make('div', '', { className: 'marks' }), named = key.rows.length > 1;
    marks.append(...key.marks.map(({ at, text }) => {
      const mark = make('span', text);
      mark.style.left = `${100 * at}%`;
      return mark;
    }));
    const rows = key.rows.flatMap(({ css, name }) => {
      const bar = make('div', '', { className: 'bar' });
      bar.style.background = css;
      return [bar, make('span', name ?? key.unit)];
    });
    $('key').replaceChildren(...rows, marks, make('span', named ? key.unit : ''));
    if (key.credit) $('key').append(make('a', key.credit.text, { href: key.credit.url, target: '_blank', rel: 'noopener' }));
  }

  /** The levels to pick from. The buttons stay the same ones while the choice does, to keep keyboard focus. */
  offer(levels) {
    $('levels').hidden = !levels;
    if (!levels) return;
    const offered = JSON.stringify([levels.options, levels.title]);
    if (offered !== this.offered) {
      this.offered = offered;
      $('levels-title').textContent = levels.title;
      $('levels-row').replaceChildren(...levels.options.map(({ id, name }) => {
        const label = make('label'), radio = make('input', '', { type: 'radio', name: 'level', value: id });
        radio.addEventListener('change', () => this.weather.pick(id));
        label.append(radio, make('span', name));
        return label;
      }), ...levels.unit ? [make('span', levels.unit)] : []);
    }
    for (const radio of $('levels-row').querySelectorAll('input')) radio.checked = radio.value === levels.level;
  }
}
