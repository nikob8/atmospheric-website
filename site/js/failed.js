// Says so if the program cannot be had. The page loads this first, because only what is there by then can hear of it.
addEventListener('error', event => {
  if (event.target instanceof HTMLScriptElement) document.getElementById('message').textContent = 'The globe did not load. Reload the page to try again.';
}, true);
