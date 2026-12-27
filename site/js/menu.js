// The Layers menu, and the card that opens when something on the globe is tapped.
// Everything shown here is set as text, never as markup, because part of it
// comes from other people's feeds.

import { memory } from './memory.js';

const SAVED = 'globe.layers.2'; // a new name when what starts on changes, so that everyone gets to see it
const $ = id => document.getElementById(id);
const make = (tag, text = '', props = {}) => Object.assign(document.createElement(tag), { textContent: text }, props);

export class Menu {
  /**
   * groups: { name, note, layers }, where note is a function and may be left out. A layer has an id, a name,
   * whether it starts on, and set(on). It may have a note, or a function that returns one; not, the ids of
   * layers it cannot be on together with, which one of the two may say for both; with, the ids of layers that come on when it does; key, a list of [name, colour]; list(), which returns
   * { name, detail, at, go } rows to pick from, `at` being the age of what go() uses; and forget, for a switch that starts the same way on every visit.
   */
  constructor(groups, changed) {
    this.groups = groups;
    this.layers = groups.flatMap(g => g.layers);
    const saved = Object(memory.get('localStorage', SAVED));
    const first = !saved.brought, brought = saved.brought = Object(saved.brought); // which layers came on with another. They go off with it too
    if (first) for (const { id, with: along = [] } of this.layers) if (saved[id]) for (const other of along) if (!saved[other]) saved[other] = brought[other] = true; // saved before layers did
    const turn = (layer, on, along = false) => {
      layer.set(on);
      layer.box.checked = on;
      if (!layer.forget) saved[layer.id] = on;
      brought[layer.id] = along;
      if (on) return;
      for (const other of this.layers) {
        if (other.box.checked && brought[other.id] && !this.layers.some(l => l.box.checked && l.with?.includes(other.id))) turn(other, false);
      }
    };
    for (const group of groups) {
      const set = make('fieldset');
      set.append(make('legend', group.name));
      if (group.note) set.append(group.small = make('p'));
      for (const layer of group.layers) {
        const row = make('label'), text = make('span', layer.name), box = layer.box = make('input', '', { type: 'checkbox', id: `layer-${layer.id}` });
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
        box.checked = !layer.forget && typeof saved[layer.id] === 'boolean' ? saved[layer.id] : layer.on;
        layer.set(box.checked);
        box.addEventListener('change', () => {
          const on = box.checked;
          turn(layer, on); // first, so that a forecast that is playing goes on
          for (const other of this.layers) {
            if (on && other.box.checked && (layer.not?.includes(other.id) || other.not?.includes(layer.id))) turn(other, false);
            if (on && !other.box.checked && layer.with?.includes(other.id)) turn(other, true, true);
          }
          memory.set('localStorage', SAVED, saved);
          this.refresh();
          changed();
        });
      }
      $('menu-rows').append(set);
    }
    $('menu-button').addEventListener('click', () => this.show($('menu-panel').hidden));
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
    this.refresh();
  }

  /** Bring notes and lists up to date. */
  refresh() {
    if (!this.open) return;
    for (const group of this.groups) if (group.note) group.small.textContent = group.note();
    for (const layer of this.layers) {
      if (layer.note) layer.small.textContent = typeof layer.note === 'function' ? layer.note() : layer.note;
      if (!layer.list) continue;
      const rows = $(`layer-${layer.id}`).checked ? layer.list() : [], key = JSON.stringify(rows);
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

  /** ask: a function that returns { title, lines, link }, or null when there is nothing (more) to say. Or null, to close. */
  show(ask) {
    this.ask = ask;
    this.shown = null;
    this.refresh();
  }

  /** Ask again, so that an open card never shows something that is over. */
  refresh() {
    const about = this.ask?.(), key = JSON.stringify(about ?? null);
    if (key === this.shown || !about && $('card').hidden) return;
    this.shown = key;
    $('card').hidden = !about;
    if (about) {
      $('card-title').textContent = about.title;
      $('card-lines').replaceChildren(...about.lines.map(line => make('p', line)));
      const safe = about.link?.url.startsWith('https://');
      $('card-link').hidden = !safe;
      if (safe) { $('card-link').textContent = about.link.text; $('card-link').href = about.link.url; }
    }
    this.changed();
  }
}
