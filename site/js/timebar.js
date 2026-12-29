// The bar that picks a time of the forecast and the model of the weather, and says
// when each model started, the key to the colours, and the picker for a level. They
// show only while a layer needs them.

import { clock } from './feed.js';

const $ = id => document.getElementById(id);
const make = (tag, text = '', props = {}) => Object.assign(document.createElement(tag), { textContent: text }, props);
const day = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' });
const hour = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });

export class Timebar {
  /** moved() is called when one of them appears, goes away or changes size. The radar has a key too. */
  constructor(weather, radar, moved) {
    Object.assign(this, { weather, radar, moved, layout: JSON.stringify([false, null, null, [], null]) });
    const { forecast } = weather, slider = $('time-slider');
    slider.addEventListener('input', () => forecast.go(+slider.value));
    $('time-play').addEventListener('click', () => forecast.play(!forecast.playing));
    for (const picker of [$('levels'), $('models')]) {
      let pointed = false; // after a mouse or a finger has picked something, the arrow keys are for the time again
      picker.addEventListener('pointerdown', () => { pointed = true; });
      picker.addEventListener('keydown', () => { pointed = false; });
      picker.addEventListener('click', e => { if (pointed && e.target.type === 'radio') $('globe').focus({ preventScroll: true }); });
    }
  }

  refresh() {
    const { forecast } = this.weather, show = this.weather.on && forecast.usable, slider = $('time-slider');
    const said = show || this.weather.measured; // the monitors of the air have a key and a picker without a forecast too
    const key = (said ? this.weather.key : null) ?? this.radar.key, levels = said ? this.weather.levels : null, sources = show ? forecast.sources : [], models = show ? forecast.choices : null, was = this.layout;
    this.layout = JSON.stringify([show, key, levels, sources, models]);
    if (this.layout !== was) {
      $('time').hidden = !show;
      this.explain(key);
      this.offer(levels);
      this.compare(models);
      $('time-sources').replaceChildren(...sources.sort((a, b) => b.weather - a.weather).map(({ name, start, weather }) => make('span', `${weather ? '' : `${name} · `}init ${clock(start)}`)), make('span', 'interpolated', { id: 'time-filled' }));
      this.moved();
    }
    if (!show) return;
    const { wanted, first, last, times, playing, filled } = forecast, time = times[wanted], hours = Math.round((time - Date.now()) / 3600000);
    slider.min = first;
    slider.max = last;
    slider.value = wanted;
    slider.style.setProperty('--at', `${100 * (wanted - first) / Math.max(1, last - first)}%`);
    const when = `${day.format(time).replace(',', '')}, ${hour.format(time)} UTC`, ahead = wanted === first ? 'Now' : `In ${hours} h`;
    slider.setAttribute('aria-valuetext', `${when}, ${ahead}${filled ? ', interpolated' : ''}`);
    $('time-filled').style.visibility = filled ? '' : 'hidden'; // it keeps its place, so that nothing jumps while playing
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
    $('key').classList.toggle('wordy', !!key.wordy);
    $('key').replaceChildren(...rows, marks, make('span', named ? key.unit : ''));
    if (key.credit) $('key').append(make('a', key.credit.text, { href: key.credit.url, target: '_blank', rel: 'noopener noreferrer' }));
  }

  /** The levels to pick from. */
  offer(levels) {
    $('levels').hidden = !levels;
    if (!levels) return;
    $('levels-title').textContent = levels.title;
    this.choose($('levels-row'), levels.options, levels.level, id => this.weather.pick(id), levels.unit);
  }

  /** The models to take the weather from. */
  compare(models) {
    $('models').hidden = !models;
    if (models) this.choose($('models-row'), models.options, models.picked, id => this.weather.forecast.pick(id));
  }

  /** Fill a picker. Its buttons stay the same ones while the choice does, and new ones take over the keyboard focus. */
  choose(row, options, picked, pick, unit) {
    const offered = JSON.stringify([options, unit]), held = row.contains(document.activeElement);
    if (offered !== row.offered) {
      row.offered = offered;
      row.replaceChildren(...options.map(({ id, name, missing = '' }) => {
        const label = make('label', '', { title: missing }), radio = make('input', '', { type: 'radio', name: row.id, value: id, disabled: !!missing });
        radio.addEventListener('change', () => pick(id));
        label.append(radio, make('span', name));
        return label;
      }), ...unit ? [make('span', unit)] : []);
    }
    for (const radio of row.querySelectorAll('input')) radio.checked = radio.value === picked;
    if (held && !row.contains(document.activeElement)) row.querySelector(':checked')?.focus();
  }
}
