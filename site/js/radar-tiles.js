// Fetches RainViewer's radar pictures, which come as square tiles of a Mercator map, and
// turns their colours back into numbers. radar.js draws them.

export const SIZE = 512;     // pixels along a side of a tile
export const DEEPEST = 7;    // the closest zoom level that RainViewer gives away
export const STEPS = 3;      // the numbers here are the strength of the echo in dBZ times this, and 0 is no echo
// Tiles to ask for in a minute, of which RainViewer allows 100: up to the first number for the newest picture, to the
// second for the film of the ones before it, and to the third for what the window does not show yet, or what can wait.
export const NEWEST = 95, BEFORE = 80, LATER = 50;
const AT_ONCE = 6;
const KEEP = 48;             // megabytes of tiles to keep ready
const TIMEOUT = 20000;

// RainViewer paints only in the colours it calls Universal Blue. These are the stops: from dBZ to dBZ, and the red, green,
// blue and cover there. https://www.rainviewer.com/api/color-schemes.html has the whole table, but for the pinks. Those lie
// between rain and snow in the pictures, so they are taken for a mixture. Their stops fit all that were seen, up to 35 dBZ.
const RAIN = [
  [-10, 5, [99, 97, 89, 20], [146, 136, 113, 100]], [5, 10, [146, 136, 113, 100], [206, 192, 135, 150]], [10, 14, [206, 192, 135, 150], [222, 208, 151, 190]],
  [15, 20, [136, 221, 238, 255], [0, 163, 224, 255]], [20, 25, [0, 163, 224, 255], [0, 119, 170, 255]], [25, 30, [0, 119, 170, 255], [0, 85, 136, 255]],
  [30, 34, [0, 85, 136, 255], [0, 71, 104, 255]], [35, 40, [255, 238, 0, 255], [255, 170, 0, 255]], [40, 44, [255, 170, 0, 255], [255, 129, 0, 255]],
  [45, 50, [255, 68, 0, 255], [193, 0, 0, 255]], [50, 54, [193, 0, 0, 255], [93, 0, 0, 255]], [55, 64, [255, 170, 255, 255], [255, 78, 255, 255]],
  [65, 65, [255, 255, 255, 255], [255, 255, 255, 255]], [75, 75, [0, 255, 0, 255], [0, 255, 0, 255]],
];
const SNOW = [
  [-10, 10, [207, 255, 255, 0], [191, 255, 255, 255]], [10, 25, [191, 255, 255, 255], [95, 159, 255, 255]], [25, 55, [95, 159, 255, 255], [0, 63, 255, 255]],
  [55, 75, [0, 63, 255, 255], [0, 0, 255, 255]],
];
const MIXED = [[-10, 10, [255, 255, 255, 0], [255, 182, 204, 255]], [10, 55, [255, 182, 204, 255], [255, 15, 88, 255]]];

/** All colours of a tile: [red, green, blue, cover, dBZ, kind], with 0 for rain, 1 for snow and 2 for both. */
export const COLOURS = [RAIN, SNOW, MIXED].flatMap((stops, kind) => stops.flatMap(([low, high, from, to]) =>
  Array.from({ length: high - low + 1 }, (_, i) => [...from.map((x, k) => x + (to[k] - x) * i / Math.max(1, high - low)), low + i, kind])));

const known = new Map(); // what colours mean, so that each is looked up once
/** A colour as a code: its dBZ, plus 75 for snow and 150 for both. By the nearest one, because browsers round a little. */
function meaning(r, g, b, a) {
  let best = 0, least = 30 ** 2; // further off than this it is no colour of theirs
  for (const [red, green, blue, cover, dbz, kind] of COLOURS) {
    const off = ((r * a - red * cover) / 255) ** 2 + ((g * a - green * cover) / 255) ** 2 + ((b * a - blue * cover) / 255) ** 2 + (a - cover) ** 2;
    if (off < least) { least = off; best = dbz > 0 ? dbz + 75 * kind : 0; }
  }
  return best;
}

// The codes as two numbers: how strong it is, and how much of that is snow: nothing, all or half.
const STRONG = new Uint8Array(256), SNOWY = new Uint8Array(256);
for (let code = 1; code <= 225; code++) {
  STRONG[code] = ((code - 1) % 75 + 1) * STEPS;
  SNOWY[code] = STRONG[code] * [0, 1, .5][Math.floor((code - 1) / 75)];
}

/** The echoes: a code for each pixel of a tile, which takes half as much room as the two numbers in a block. */
export const ECHOES = {
  parts: 2,
  address: (path, z, x, y) => `${path}/${SIZE}/${z}/${x}/${y}/2/0_1.png`, // the colours, not smoothed, and snow in its own
  read({ data }) {
    const colours = new Uint32Array(data.buffer), found = new Uint8Array(colours.length);
    let last = 0, code = 0, some = false;
    for (let i = 0; i < colours.length; i++) {
      const colour = colours[i];
      if (colour !== last) {
        last = colour;
        code = known.get(colour);
        if (code === undefined) known.set(colour, code = data[4 * i + 3] ? meaning(data[4 * i], data[4 * i + 1], data[4 * i + 2], data[4 * i + 3]) : 0);
      }
      if (!code) continue;
      some = true;
      found[i] = code;
    }
    return some ? found : NOTHING;
  },
  /** Write a row of a tile into a block, from some place on. */
  write(row, block, at) {
    for (let i = 0; i < SIZE; i++) {
      const code = row[i];
      if (!code) continue;
      block[at + 2 * i] = STRONG[code];
      block[at + 2 * i + 1] = SNOWY[code];
    }
  },
};

/** Where there are radars: 255, and 0 where there are none, which these tiles paint black. */
export const REACH = {
  parts: 1,
  address: (path, z, x, y) => `${path}/${SIZE}/${z}/${x}/${y}/0/0_0.png`,
  read({ data }) {
    const found = new Uint8Array(data.length / 4);
    for (let i = 0; i < found.length; i++) found[i] = 255 - data[4 * i + 3];
    return found;
  },
  write: (row, block, at) => block.set(row, at),
};

const NOTHING = new Uint8Array(0); // a tile without any echo

export class Tiles {
  kept = new Map(); // the ones used last are at the end
  asked = [];       // when, in the last minute
  until = 0;        // when to ask again, after RainViewer has said that it was too much

  /** Wait until fewer than `most` tiles were asked for in the last minute. Returns false when nobody wants the answer any more. */
  async turn(wanted, most) {
    while (wanted()) {
      const now = Date.now();
      this.asked = this.asked.filter(time => time > now - 60000);
      if (this.asked.length < most && now >= this.until) return !!this.asked.push(now);
      await new Promise(done => setTimeout(done, 1000));
    }
    return false;
  }

  async tile(kind, address, wanted, most) {
    let tile = this.kept.get(address);
    if (!tile) {
      if (!await this.turn(wanted, most)) return null;
      const answer = await fetch(address, { signal: AbortSignal.timeout(TIMEOUT) });
      if (answer.status === 429) this.until = Date.now() + 60000;
      if (!answer.ok) throw Object.assign(new Error(`${address}: ${answer.status}`), { status: answer.status });
      tile = kind.read(await pixels(await answer.blob()));
    }
    this.kept.delete(address);
    this.kept.set(address, tile);
    let size = 0;
    for (const { byteLength } of this.kept.values()) size += byteLength;
    for (const [old, { byteLength }] of this.kept) {
      if (size <= KEEP * 1e6) break;
      this.kept.delete(old);
      size -= byteLength;
    }
    return tile;
  }

  /**
   * Some tiles beside each other as one block of numbers, or null when they are not wanted any more. box: { z, left, top,
   * columns, rows }, counted in tiles of the zoom level z. It may go over the edge of the map in the Pacific. most: see
   * NEWEST. bare(z, x, y): whether a tile need not be fetched, because it has nothing to show.
   */
  async block(kind, path, box, wanted, most = NEWEST, bare = () => false) {
    const { z, left, top, columns, rows } = box, around = 2 ** z, { parts } = kind, line = columns * SIZE * parts;
    const block = new Uint8Array(line * rows * SIZE), middle = [(columns - 1) / 2, (rows - 1) / 2];
    const waiting = Array.from({ length: columns * rows }, (_, i) => [i % columns, Math.floor(i / columns)]);
    waiting.sort((a, b) => Math.hypot(a[0] - middle[0], a[1] - middle[1]) - Math.hypot(b[0] - middle[0], b[1] - middle[1]));
    let whole = true;
    const work = async () => {
      while (waiting.length) {
        const [column, row] = waiting.shift();
        try {
          const x = (left + column) % around, y = top + row;
          if (bare(z, x, y)) continue;
          const tile = await this.tile(kind, kind.address(path, z, x, y), wanted, most);
          if (!tile) whole = false;
          else if (tile.length) for (let i = 0; i < SIZE; i++) kind.write(tile.subarray(i * SIZE, (i + 1) * SIZE), block, (row * SIZE + i) * line + column * SIZE * parts);
        } catch (error) {
          waiting.length = 0; // without one, the others are no use
          throw error;
        }
      }
    };
    await Promise.all(Array.from({ length: AT_ONCE }, work));
    return whole ? block : null;
  }
}

let pen = null;
/** The colours of an image file. */
async function pixels(blob) {
  const image = await createImageBitmap(blob, { colorSpaceConversion: 'none', premultiplyAlpha: 'none' });
  if (image.width !== SIZE || image.height !== SIZE) throw new Error(`a tile of ${image.width} by ${image.height}`);
  pen ??= Object.assign(document.createElement('canvas'), { width: SIZE, height: SIZE }).getContext('2d', { willReadFrequently: true });
  pen.clearRect(0, 0, SIZE, SIZE);
  pen.drawImage(image, 0, 0);
  image.close();
  return pen.getImageData(0, 0, SIZE, SIZE);
}
