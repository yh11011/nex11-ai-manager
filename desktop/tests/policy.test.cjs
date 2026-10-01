const {test} = require('node:test');
const assert = require('node:assert/strict');
const {allowedNavigation, allowedExternal} = require('../policy.cjs');
test('only management origin and path can remain in privileged application view', () => {
  assert.ok(allowedNavigation('https://nex11.me/ai/'));
  assert.ok(allowedNavigation('https://nex11.me/ai/api/desktop/artifacts/123'));
  for (const url of ['https://evil.test/ai/', 'https://nex11.me/other/', 'file:///C:/Windows', 'javascript:alert(1)', 'https://nex11.me.evil.test/ai/', 'http://nex11.me/ai/']) assert.equal(allowedNavigation(url), false);
});
test('external links cannot launch arbitrary apps or disguised GitHub domains', () => {
  assert.ok(allowedExternal('https://github.com/example/project'));
  for (const url of ['file:///tmp/test', 'ms-settings:privacy', 'https://github.com.evil.test/', 'https://untrusted.test']) assert.equal(allowedExternal(url), false);
});
