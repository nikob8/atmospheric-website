// Live data, fetched when its layer is first switched on and again every few
// minutes for as long as the layer is on and the page is in view.

const stamp = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });

/** 26 Dec, 18:10 UTC */
export const clock = date => `${stamp.format(date)} UTC`;

/** 12 min ago, then hours, then the date: an old file should look old. */
export function ago(date) {
  const minutes = Math.max(0, Math.round((Date.now() - date) / 60000));
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  return minutes < 6 * 60 ? `${Math.round(minutes / 60)} h ago` : clock(date);
}

export class Feed {
  updated = null;
  failed = false;

  /**
   * url: from this folder, or a full address. take(data) receives each new version. made(data) is when that was
   * made: what it says in `updated` or `generated_at`, or else just now, unless told otherwise. changed() is called
   * after every try. It asks again every so many `minutes`, and after `good` minutes without news it stops saying
   * what is and is not happening.
   */
  constructor(url, take, changed, minutes = 10, good = 180, made = data => data.updated ?? data.generated_at ?? new Date().toISOString()) {
    Object.assign(this, { url: new URL(url, import.meta.url), take, changed, made, every: minutes * 60000, good: good * 60000 });
    document.addEventListener('visibilitychange', () => { if (!document.hidden) this.check(); });
  }

  set on(on) {
    clearInterval(this.timer);
    this.wanted = on;
    if (!on) return;
    this.timer = setInterval(() => this.check(), this.every);
    this.check();
  }

  async check() {
    if (!this.wanted || this.busy || document.hidden || Date.now() - (this.last ?? 0) < this.every / 2) return;
    this.busy = true;
    try {
      const data = await this.ask();
      this.last = Date.now();
      this.failed = false;
      const updated = this.made(data), stamp = `${updated} ${data.made} ${Object.keys(data.fields ?? {})} ${data.soundings?.hours ?? ''}`; // a forecast may be made again, with more in it or from newer data
      if (stamp !== this.stamp) {
        await this.take(data);
        this.stamp = stamp;
        this.updated = new Date(updated);
      }
    } catch (error) {
      console.warn(error);
      this.failed = true;
    }
    this.busy = false;
    this.changed();
  }

  /** The data as it is now. Another kind of feed may have more to do for it than to fetch one address. */
  async ask() { return (await this.fetch(this.url)).json(); }

  async fetch(url) {
    const answer = await fetch(url, { cache: 'no-cache', signal: AbortSignal.timeout(30000) });
    if (!answer.ok) throw new Error(`${url}: ${answer.status}`);
    return answer;
  }

  /** Whether the last good answer is new enough to say what is, and is not, happening. */
  get fresh() { return this.wanted && this.updated !== null && Date.now() - this.updated < this.good; }

  /** For the menu. */
  get note() {
    if (!this.wanted) return '';
    if (this.updated) return `${this.fresh ? 'Updated' : 'No current data. Last updated'} ${ago(this.updated)}`;
    return this.failed ? 'Not available right now' : 'Loading';
  }
}
