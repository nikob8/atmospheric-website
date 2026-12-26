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
 * for that, run forwards and back along a line of n numbers, which goes round the Earth or ends at the poles.
 */
function sharpen(line, n, round) {
  const pole = Math.sqrt(3) - 2, back = i => round ? (n - i) % n : i;
  let first = 0, last = 0;
  for (let i = WIDEST; i >= 0; i--) first = first * pole + line[back(i)];
  line[0] = first;
  for (let i = 1; i < n; i++) line[i] += pole * line[i - 1];
  if (round) for (let i = WIDEST; i >= 0; i--) last = last * pole + line[(n - 1 + i) % n];
  line[n - 1] = round ? -pole * last : pole / (pole * pole - 1) * (line[n - 1] + pole * line[n - 2]);
  for (let i = n - 2; i >= 0; i--) line[i] = pole * (line[i + 1] - line[i]);
  for (let i = 0; i < n; i++) line[i] *= 6;
}

/**
 * Undoes pack() in tools/update_weather.py. Returns whole, the numbers as whole steps from the field's zero,
 * one part after the other, and texels, the same for drawing: 16-bit floats in the field's own unit, still
 * counted from its zero, with the parts of each point side by side. sharp: whether peaks keep their height.
 * kinds: the first part is an amount up to 255 and the second says what of, 1 to 4 or 0. texels then holds
 * four bytes for each point, with the amount in the one of its kind, so that kinds blend where they meet.
 */
export async function build(url, { width, height, step, parts, sharp, kinds }) {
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
  if (kinds) {
    // Drawing flattens peaks here too. sharpen() would put rain where it is dry, so this only adds what one round of smoothing takes away.
    const texels = new Uint8Array(4 * size), across = i => (whole[i - (i % width ? 1 : 1 - width)] + 4 * whole[i] + whole[i + (i % width < width - 1 ? 1 : 1 - width)]) / 6;
    for (let k = 0; k < size; k++) {
      if (!whole[size + k]) continue;
      const smooth = (across(k < width ? k : k - width) + 4 * across(k) + across(k < size - width ? k + width : k)) / 6;
      texels[4 * k + whole[size + k] - 1] = Math.max(0, Math.min(255, Math.round(2 * whole[k] - smooth)));
    }
    return { whole, texels };
  }
  const texels = new Uint16Array(n), numbers = new Float32Array(size), column = new Float32Array(height);
  for (let part = 0; part < parts; part++) {
    for (let k = 0; k < size; k++) numbers[k] = whole[part * size + k] * step;
    if (sharp) {
      for (let y = 0; y < height; y++) sharpen(numbers.subarray(y * width, (y + 1) * width), width, true);
      for (let x = 0; x < width; x++) {
        for (let y = 0; y < height; y++) column[y] = numbers[y * width + x];
        sharpen(column, height, false);
        for (let y = 0; y < height; y++) numbers[y * width + x] = column[y];
      }
    }
    halves(numbers, texels, part, parts);
  }
  return { whole, texels };
}
