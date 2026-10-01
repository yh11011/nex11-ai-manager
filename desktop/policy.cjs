const ORIGIN = 'https://nex11.me';
const APP_URL = ORIGIN + '/ai/';
const DOCS = new Set([
  'https://git-scm.com/downloads/win',
  'https://cli.github.com/',
  'https://developers.openai.com/codex/cli/',
  'https://developer.android.com/studio',
  'https://adoptium.net/temurin/releases/'
]);
function allowedNavigation(raw) {
  try { const url = new URL(raw); return url.origin === ORIGIN && url.pathname.startsWith('/ai/'); }
  catch { return false; }
}
function allowedExternal(raw) {
  try { const u = new URL(raw); return u.protocol === 'https:' && (u.hostname === 'github.com' || DOCS.has(raw)); }
  catch { return false; }
}
module.exports = { ORIGIN, APP_URL, DOCS, allowedNavigation, allowedExternal };
