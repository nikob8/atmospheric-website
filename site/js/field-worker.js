import { build } from './field-build.js';

onmessage = async ({ data: { id, url, shape } }) => {
  try {
    const { whole, texels } = await build(url, shape);
    postMessage({ id, whole, texels }, [whole.buffer, texels.buffer]);
  } catch (error) {
    postMessage({ id, error: String(error) });
  }
};
