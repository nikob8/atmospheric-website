// The outside timer. It runs in Google Apps Script, https://script.google.com, not on GitHub, and starts
// .github/workflows/site.yml every 30 minutes, because GitHub's own schedule comes only every few hours.
//
// To set it up, paste this there, keep a GitHub token in the project's script properties as GITHUB_TOKEN, and run
// setUp once. Never write the token in here: this file is public.

const START = 'https://api.github.com/repos/nikob8/atmospheric-website/actions/workflows/site.yml/dispatches';

function setUp() {
  startWebsite(); // first, so that a wrong token shows at once and no timer is made
  ScriptApp.getProjectTriggers().forEach(timer => ScriptApp.deleteTrigger(timer));
  ScriptApp.newTrigger('startWebsite').timeBased().everyMinutes(30).create();
  console.log('Done. The timer will do this every 30 minutes from now on.');
}

function startWebsite() {
  const token = (PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN') || '').trim();
  if (!token) throw new Error('There is no GITHUB_TOKEN in Project Settings, under Script Properties.');
  let problem;
  for (let turn = 0; turn < 3; turn++) {
    if (turn) Utilities.sleep(20000);
    try {
      const answer = UrlFetchApp.fetch(START, {
        method: 'post',
        contentType: 'application/json',
        headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' },
        payload: JSON.stringify({ ref: 'main' }),
        muteHttpExceptions: true,
      });
      const code = answer.getResponseCode();
      if (code < 300) {
        console.log('GitHub is updating the website.');
        return;
      }
      problem = 'GitHub answered ' + code + ': ' + answer.getContentText().slice(0, 200);
      if (code === 401) problem = 'GitHub does not accept the token. It may have expired: make a new one and put it in GITHUB_TOKEN.';
      if (code === 403 || code === 404) problem += ' The token needs Actions, read and write, for this repository.';
      if (code < 500 && code !== 429) break; // trying again would not help
    } catch (error) {
      problem = String(error); // no answer at all
    }
  }
  throw new Error(problem); // Google then writes an email about it
}
