import { build } from './outline-build.js';

addEventListener('message', async ({ data: { url, cell } }) => {
  try {
    const cells = await build(url, cell);
    postMessage({ cells }, cells.map(c => c.pieces.buffer));
  } catch (error) {
    postMessage({ error: String(error) });
  }
});
