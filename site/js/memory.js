// Small things to remember in this browser. Storage can be missing or full, and
// the globe works without it.

export const memory = {
  get(store, key) { try { return JSON.parse(window[store].getItem(key)); } catch { return null; } },
  set(store, key, value) { try { window[store].setItem(key, JSON.stringify(value)); } catch { /* fine without */ } },
};
