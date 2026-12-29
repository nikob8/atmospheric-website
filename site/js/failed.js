// Says so if the program cannot be had, or cannot run. The page loads this first, because only what is there by then can hear of it.
{
  const say = text => { document.getElementById('message').textContent = text; };
  if (HTMLScriptElement.supports && !HTMLScriptElement.supports('importmap')) say('This browser is too old for the globe. Update it, which also keeps it safe.');
  addEventListener('error', event => { if (event.target instanceof HTMLScriptElement) say('The globe did not load. Reload the page to try again.'); }, true);
}
