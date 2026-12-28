// Turns a weather file back into numbers. Runs in a worker, so it uses nothing
// from the page and no three.js.

const WIDEST = 14; // points on either side that matter when sharpening

/** Numbers as the 16-bit floats that graphics cards can blend, every so many places. Under 0.0001 counts as 0. */
function halves(numbers, out, start, every) {
  const bits = new Uint32Array(numbers.buffer);
  for (let i = 0; i < bits.length; i++) {
    const size = bits[i] & 0x7fffffff;
    out[start + i * every] = size < 0x38800000 ? 0 : bits[i] >>> 16 & 0x8000 | (size + 0x1000 >>> 13) - 0x1c000;
  }
}

/**
 * Drawing smooths a field between its points with a cubic B-spline, which also flattens its peaks. This raises
 * them by as much beforehand, so that the drawn field passes through its points again. It is the usual filter
 * for that, run forwards and back along each row, which goes round the Earth, and then along all columns at once,
 * which end at the poles. Column by column would be slower, because it jumps through the memory.
 */
function sharpen(numbers, width, height) {
  const pole = Math.sqrt(3) - 2, size = width * height, end = size - width;
  for (let y = 0; y < height; y++) {
    const row = numbers.subarray(y * width, (y + 1) * width);
    if (!row.some(Boolean)) continue;
    let first = 0, last = 0;
    for (let i = WIDEST; i >= 0; i--) first = first * pole + row[(width - i) % width];
    row[0] = first;
    for (let x = 1; x < width; x++) row[x] += pole * row[x - 1];
    for (let i = WIDEST; i >= 0; i--) last = last * pole + row[(width - 1 + i) % width];
    row[width - 1] = -pole * last;
    for (let x = width - 2; x >= 0; x--) row[x] = pole * (row[x + 1] - row[x]);
  }
  for (let x = 0; x < width; x++) {
    let first = 0;
    for (let y = WIDEST; y >= 0; y--) first = first * pole + numbers[y * width + x];
    numbers[x] = first;
  }
  for (let k = width; k < size; k++) numbers[k] += pole * numbers[k - width];
  for (let k = end; k < size; k++) numbers[k] = pole / (pole * pole - 1) * (numbers[k] + pole * numbers[k - width]);
  for (let k = end - 1; k >= 0; k--) numbers[k] = pole * (numbers[k + width] - numbers[k]);
  for (let k = 0; k < size; k++) numbers[k] *= 36;
}

/** Towards the poles the points of a row come ever closer together, and edges would look frayed. There this takes the mean over about as far as it is to the next row. */
function comb(numbers, width, height) {
  for (let y = 0; y < height; y++) {
    const reach = Math.min(width / 4, Math.floor(.4 / Math.sin(Math.PI * y / (height - 1)))), row = numbers.subarray(y * width, (y + 1) * width);
    if (!reach || !row.some(Boolean)) continue;
    const was = row.slice();
    let sum = 0;
    for (let x = -reach; x <= reach; x++) sum += was[(x + width) % width];
    for (let x = 0; x < width; x++) {
      row[x] = sum / (2 * reach + 1);
      sum += was[(x + reach + 1) % width] - was[(x - reach + width) % width];
    }
  }
}

/**
 * Precipitation for drawing: four bytes for each point, one for the amount of each kind, counted from none. A dry point
 * next to a wet one may have an amount too small to have a kind. It goes with the wettest point around it, so that the edge between the two is in the right place.
 */
function apart(whole, width, height, none) {
  const size = width * height, texels = new Uint8ClampedArray(4 * size).fill(none), numbers = new Float32Array(size), kinds = whole.slice(size);
  for (let k = 0; k < size; k++) {
    if (!whole[k] || kinds[k]) continue;
    const x = k % width, y = (k - x) / width;
    for (let row = Math.max(0, y - 1), most = 0; row <= Math.min(height - 1, y + 1); row++) {
      for (let by = -1; by <= 1; by++) {
        const near = row * width + (x + by + width) % width;
        if (whole[size + near] && whole[near] > most) { most = whole[near]; kinds[k] = whole[size + near]; }
      }
    }
  }
  for (let kind = 1; kind <= 4; kind++) {
    let some = false;
    for (let k = 0; k < size; k++) {
      const here = kinds[k] === kind;
      numbers[k] = here ? whole[k] : 0;
      some ||= here;
    }
    if (!some) continue;
    comb(numbers, width, height);
    sharpen(numbers, width, height);
    for (let k = 0; k < size; k++) texels[4 * k + kind - 1] = numbers[k] + none;
  }
  return new Uint8Array(texels.buffer);
}

/**
 * Undoes pack() in tools/update_weather.py. Returns whole, the numbers as whole steps from the field's zero,
 * one part after the other, and texels, the same for drawing: 16-bit floats in the field's own unit, still
 * counted from its zero, with the parts of each point side by side. sharp: whether peaks keep their height.
 * kinds: the first part is an amount up to 255 and the second says what of, 1 to 4 or 0. texels then is from apart(), and kinds is the byte for none.
 * It is true from a page that was open before there was such a byte, and that one counts from 0. table: nothing is drawn from it, so there are no texels.
 */
export async function build(url, { width, height, step, parts, sharp, kinds, table }) {
  const answer = await fetch(url, { signal: AbortSignal.timeout(60000) });
  if (!answer.ok) throw new Error(`${url}: ${answer.status}`);
  const bytes = new Uint8Array(await new Response(answer.body.pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());
  const size = width * height, n = size * parts;
  if (bytes.length !== 2 * n) throw new Error(`${url}: ${bytes.length} bytes`);
  const whole = new Int16Array(n);
  for (let part = 0, i = 0; part < parts; part++) {
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++, i++) {
        const left = x ? whole[i - 1] : 0, above = y ? whole[i - width] : 0, corner = x && y ? whole[i - width - 1] : 0;
        const small = left < above ? left : above, large = left < above ? above : left;
        const guess = corner >= large ? small : corner <= small ? large : left + above - corner;
        const folded = bytes[i] + 256 * bytes[n + i];
        whole[i] = guess + (folded & 1 ? -(folded + 1) / 2 : folded / 2);
      }
    }
  }
  if (table) return { whole, texels: new Uint16Array(0) };
  if (kinds) return { whole: Uint8Array.from(whole), texels: apart(whole, width, height, kinds === true ? 0 : kinds) };
  const texels = new Uint16Array(n), numbers = new Float32Array(size);
  for (let part = 0; part < parts; part++) {
    for (let k = 0; k < size; k++) numbers[k] = whole[part * size + k] * step;
    if (sharp) sharpen(numbers, width, height);
    halves(numbers, texels, part, parts);
  }
  return { whole, texels };
}
