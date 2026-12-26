// Turns a weather file back into numbers. Runs in a worker, so it uses nothing
// from the page and no three.js.

/** A number as the 16-bit float that graphics cards can blend. For 0 and sizes from 0.0001 to 65000. */
function half(x) {
  if (!x) return 0;
  const size = Math.abs(x), power = Math.floor(Math.log2(size));
  return (x < 0 ? 0x8000 : 0) + (power + 15) * 1024 + Math.round((size / 2 ** power - 1) * 1024);
}

/**
 * Undoes pack() in tools/update_weather.py. Returns whole, the numbers as whole steps from the field's zero,
 * one part after the other, and texels, the same as 16-bit floats in the field's own unit, still
 * counted from its zero, with the parts of each point side by side.
 */
export async function build(url, { width, height, step, parts }) {
  const answer = await fetch(url, { signal: AbortSignal.timeout(60000) });
  if (!answer.ok) throw new Error(`${url}: ${answer.status}`);
  const bytes = new Uint8Array(await new Response(answer.body.pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());
  const size = width * height, n = size * parts;
  if (bytes.length !== 2 * n) throw new Error(`${url}: ${bytes.length} bytes`);
  const whole = new Int16Array(n), texels = new Uint16Array(n), halves = new Map();
  for (let part = 0, i = 0; part < parts; part++) {
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++, i++) {
        const left = x ? whole[i - 1] : 0, above = y ? whole[i - width] : 0, corner = x && y ? whole[i - width - 1] : 0;
        const small = left < above ? left : above, large = left < above ? above : left;
        const guess = corner >= large ? small : corner <= small ? large : left + above - corner;
        const folded = bytes[i] + 256 * bytes[n + i];
        const value = whole[i] = guess + (folded & 1 ? -(folded + 1) / 2 : folded / 2);
        let texel = halves.get(value);
        if (texel === undefined) halves.set(value, texel = half(value * step));
        texels[(i - part * size) * parts + part] = texel;
      }
    }
  }
  return { whole, texels };
}
