// The bar that picks a time of the forecast, and the key to the colours. Both
// show only while a weather layer is on.

const $ = id => document.getElementById(id);
const make = (tag, text) => Object.assign(document.createElement(tag), { textContent: text });
const day = new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' });
const hour = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });

export class Timebar {
  /** moved() is called when either appears, goes away or changes size. */
  constructor(weather, moved) {
    Object.assign(this, { weather, moved, layout: 'false undefined' });
    const { forecast } = weather, slider = $('time-slider');
    slider.addEventListener('input', () => forecast.go(+slider.value));
    $('time-play').addEventListener('click', () => forecast.play(!forecast.playing));
  }

  refresh() {
    const { forecast } = this.weather, show = this.weather.on && forecast.usable, slider = $('time-slider');
    const key = show ? this.weather.key : null, was = this.layout;
    this.layout = `${show} ${key?.unit}`;
    if (this.layout !== was) {
      $('time').hidden = !show;
      $('key').hidden = !key;
      if (key) {
        $('key-bar').style.background = key.css;
        $('key-unit').textContent = key.unit;
        $('key-marks').replaceChildren(...key.marks.map(({ at, text }) => {
          const mark = make('span', text);
          mark.style.left = `${100 * at}%`;
          return mark;
        }));
      }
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
}
