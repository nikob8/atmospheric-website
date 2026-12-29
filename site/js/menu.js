// The Layers menu, and the card that opens when something on the globe is tapped.
// Everything shown here is set as text, never as markup, because part of it
// comes from other people's feeds.

import { ago } from './feed.js';

const $ = id => document.getElementById(id);
const make = (tag, text = '', props = {}) => Object.assign(document.createElement(tag), { textContent: text }, props);

const BUTTONS = ['action', 'air']; // of the card
const USUAL = 300, LEAST = 130; // pixels: how high a drawing on the card is, and has to be at least

/** Scroll the menu so that a group that was just opened shows from its name on, and to its end if there is room, and the name of one that was closed. */
function reach(fold) {
  const panel = $('menu-panel');
  if (!fold.open && panel.querySelector('[open]')) return; // another was opened
  const { top, bottom } = panel.getBoundingClientRect(), box = fold.getBoundingClientRect();
  if (box.top < top || box.height > bottom - top) panel.scrollTop += box.top - top;
  else if (box.bottom > bottom) panel.scrollTop += box.bottom - bottom;
}

export class Menu {
  /**
   * groups: { name, note, layers }, where note is a function and may be left out. One group is open at a time, and the others say which
   * of their layers are on. A layer has an id, a name, whether it starts on, and set(on). It may have a short name for that line; of, the id of the
   * layer that it is a part of, without which it is not shown; hidden(), whether something else keeps it from the globe while it is on; a note, or a function that returns one, to show while it is on; not, the ids of
   * layers it cannot be on together with, which one of the two may say for both; with, the ids of layers that come on when it does; key, a list of [name, colour]; and list(), which returns
   * { name, detail, at, go } rows to pick from, `at` being the age of what go() uses. Nothing is remembered: every visit starts the same way, and
   * autocomplete="off" in index.html keeps browsers from setting the switches back by themselves when somebody returns to the page.
   */
  constructor(groups, changed) {
    this.groups = groups;
    this.layers = groups.flatMap(g => g.layers);
    const brought = {}; // which layers came on with another. They go off with it too
    const turn = (layer, on, along = false) => {
      layer.set(on);
      layer.box.checked = on;
      brought[layer.id] = along;
      if (on) return;
      for (const other of this.layers) {
        if (other.box.checked && brought[other.id] && !this.layers.some(l => l.box.checked && l.with?.includes(other.id))) turn(other, false);
      }
    };
    for (const group of groups) {
      const fold = make('details', '', { name: 'group' }), head = make('summary', group.name), set = make('div'); // the name in common closes the others
      head.append(group.sum = make('small'));
      fold.append(head, set);
      for (const layer of group.layers) {
        const row = layer.row = make('label'), text = make('span', layer.name), box = layer.box = make('input', '', { type: 'checkbox', id: `layer-${layer.id}` });
        box.setAttribute('role', 'switch');
        if (layer.note) text.append(layer.small = make('small'));
        if (layer.key) {
          const key = make('small', '', { className: 'colors' });
          key.append(...layer.key.map(([name, color]) => { const word = make('span', name); word.style.setProperty('--color', color); return word; }));
          text.append(key);
        }
        row.append(text, box);
        set.append(row);
        if (layer.list) set.append(layer.rows = make('ul'));
        box.checked = layer.on;
        layer.set(box.checked);
        box.addEventListener('change', () => {
          const on = box.checked, { top } = box.getBoundingClientRect();
          turn(layer, on); // first, so that a forecast that is playing goes on
          for (const other of this.layers) {
            if (on && other.box.checked && (layer.not?.includes(other.id) || other.not?.includes(layer.id))) turn(other, false);
            if (on && !other.box.checked && layer.with?.includes(other.id)) turn(other, true, true);
          }
          this.refresh();
          this.close();
          if (fold.open) { // notes above it came or went, but it stays under the pointer, so that a second click takes the first one back
            const panel = $('menu-panel'), slip = () => top - box.getBoundingClientRect().top;
            panel.scrollTop -= slip();
            if (slip() > 1) row.style.marginTop = `${slip()}px`;
          }
          changed();
        });
      }
      if (group.note) set.append(group.small = make('p')); // last, so that no switch moves when it comes
      $('menu-rows').append(fold);
    }
    $('menu-button').addEventListener('click', () => this.show($('menu-panel').hidden));
    let folded = 0;
    $('menu-panel').addEventListener('toggle', e => { this.close(); reach(e.target); }, true); // it does not bubble
    $('menu-panel').addEventListener('click', e => { // the second half of a double click on a group is not for the switch that is there by then
      if (e.detail > 1 && performance.now() - folded < 500) { e.preventDefault(); e.stopPropagation(); }
      else if (e.target.closest('summary')) folded = performance.now();
    }, true);
    $('menu-panel').addEventListener('submit', e => e.preventDefault());
    addEventListener('keydown', e => {
      if (e.key !== 'Escape' || $('menu-panel').hidden) return;
      this.show(false);
      $('menu-button').focus();
    });
  }

  get open() { return !$('menu-panel').hidden; }

  show(open) {
    $('menu-panel').hidden = !open;
    $('menu-button').setAttribute('aria-expanded', open);
    this.close();
    this.refresh();
  }

  /** Close the gap that was left above a switch to keep it in its place. */
  close() { for (const { row } of this.layers) row.style.marginTop = ''; }

  /** Bring notes and lists up to date. */
  refresh() {
    if (!this.open) return;
    const on = id => $(`layer-${id}`).checked;
    for (const group of this.groups) {
      if (group.note) group.small.textContent = group.note();
      const names = group.layers.filter(({ id, of }) => on(id) && !of).map(({ name, short = name, hidden }) => `${short.replace(/^[A-Z](?=[a-z])/, first => first.toLowerCase())}${hidden?.() ? '\u00a0(hidden)' : ''}`);
      group.sum.textContent = names.length ? `On: ${names.join(', ')}` : '';
    }
    for (const layer of this.layers) {
      layer.row.hidden = !!layer.of && !on(layer.of);
      if (layer.note) layer.small.textContent = typeof layer.note === 'function' ? layer.note() : layer.note;
      if (!layer.list) continue;
      const rows = on(layer.id) && !layer.row.hidden ? layer.list() : [], key = JSON.stringify(rows);
      if (key === layer.shown) continue; // keep keyboard focus where it is
      layer.shown = key;
      layer.rows.replaceChildren(...rows.map(({ name, detail, go }) => {
        const item = make('li'), button = make('button', name, { type: 'button' });
        button.append(make('span', detail));
        button.addEventListener('click', go);
        item.append(button);
        return item;
      }));
    }
  }
}

/** One card at the bottom left: a title, a few lines, and a link to the source. */
export class Card {
  constructor(changed) {
    this.changed = changed;
    $('card-close').addEventListener('click', () => { this.show(null); $('globe').focus({ preventScroll: true }); });
    addEventListener('keydown', e => {
      if (e.key !== 'Escape') return;
      const inside = $('card').contains(document.activeElement);
      this.show(null);
      if (inside) $('globe').focus({ preventScroll: true });
    });
  }

  /**
   * ask: a function that returns { title, lines, link }, or null when there is nothing (more) to say. Or null, to close. It may
   * also have timing, { stage, name, text }, to say first whether it is now, coming or over, links, a list of { text, by, at, url } to
   * read more, quote, one of these with what somebody wrote, and lang and tongue, the code and the name of the language if that is not English, hours, a list of rows
   * of words that go in columns, with rest, the lines after those, and coming, whether some of them have yet to arrive, action and air, each { text, go }, for buttons,
   * and plot, { name, draw }, where draw(room, last, height) returns the drawing to show under the lines, which stays until its name is another one. room is how wide it can be, last is the drawing that it takes the place of,
   * and height is how high, which is less than usual when that does not fit on the card.
   */
  show(ask) {
    this.ask = ask;
    this.shown = null;
    this.refresh();
    $('card-lines').scrollTop = 0;
  }

  /** Rows of words in columns. */
  table(rows) {
    if (!rows?.length) return [];
    const table = make('table'), body = make('tbody');
    body.append(...rows.map(([head, ...words]) => {
      const row = make('tr');
      row.append(make('th', head, { scope: 'row' }), ...words.map(word => make('td', word)));
      return row;
    }));
    table.append(make('caption', 'The next hours, UTC'), body);
    return [table];
  }

  /** Ask again, so that an open card never shows something that is over. */
  refresh() {
    const about = this.ask?.(), key = JSON.stringify(about ?? null), read = [about?.quote, ...about?.links ?? []].filter(one => one && (!one.url || one.url.startsWith('https://'))); // no address if nobody could say whether the site is safe
    for (const button of BUTTONS) if (about?.[button]) $(`card-${button}`).onclick = about[button].go;
    if (key === this.shown) { // keep keyboard focus where it is
      if (about) $('card-lines').querySelectorAll('time').forEach((age, i) => { age.textContent = ago(read[i].at); });
      return;
    }
    if (!about && $('card').hidden) return;
    this.shown = key;
    $('card').hidden = !about;
    $('card').setAttribute('aria-busy', !!about?.coming); // or it would be read aloud again with each hour that arrives
    if (about) {
      $('card-title').textContent = about.title;
      const safe = about.link?.url.startsWith('https://');
      const last = this.plot, held = last?.node.contains(document.activeElement), pointed = last?.pointed; // it forgets that when it goes
      const time = about.timing && make('p', '', { className: `timing ${about.timing.stage}` });
      time?.append(make('b', about.timing.name), ` ${about.timing.text}`);
      $('card-lines').replaceChildren(...time ? [time] : [], ...about.lines.map(line => make('p', line)), ...this.table(about.hours), ...(about.rest ?? []).map(line => make('p', line)), ...read.map(one => {
        const { text, by, at, url } = one, own = one === about.quote; // the link of a quote is who wrote it
        const item = make('p', '', { className: own ? 'quote' : 'news' }), from = make('small', ''), age = make('time', ago(at)), link = make(url ? 'a' : 'span', own ? by : text, url && { href: url, target: '_blank', rel: 'noopener noreferrer' });
        age.setAttribute('aria-live', 'off'); // it changes every minute
        from.append(own ? link : by, one.lang ? `, in ${one.tongue}, ` : ', ', age);
        if (one.lang) from.append(' · ', make('a', 'Translate', { href: `https://translate.google.com/?sl=${one.lang}&tl=en&op=translate&text=${encodeURIComponent(text)}`, target: '_blank', rel: 'noopener noreferrer' }));
        item.append(own ? make('q', text, { lang: one.lang ?? 'en' }) : link, from);
        return item;
      }));
      $('card-lines').classList.toggle('report', !!about.links);
      if (last) last.pointed = pointed;
      for (const button of BUTTONS) {
        $(`card-${button}`).hidden = !about[button];
        if (about[button]) $(`card-${button}`).textContent = about[button].text;
      }
      $('card-link').hidden = !safe;
      if (safe) { $('card-link').textContent = about.link.text; $('card-link').href = about.link.url; }
      this.plot = null;
      if (about.plot) {
        const room = make('div', '', { className: 'plot' }), draw = height => { this.plot = about.plot.draw(room.clientWidth, last, height); room.replaceChildren(this.plot.node); };
        $('card-lines').append(room);
        draw(USUAL);
        const over = Math.max(...['card', 'card-lines'].map(id => $(id).scrollHeight - $(id).clientHeight));
        if (over > 0) draw(Math.max(LEAST, USUAL - over));
        if (held) this.plot.focus();
      }
    }
    this.changed();
  }
}
