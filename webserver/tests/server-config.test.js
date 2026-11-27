const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { readConfig } = require('../server-config');

test('configuration defaults and relative paths are independent of cwd', () => {
  const root = path.resolve('/example/server');
  const defaults = readConfig({}, root);
  assert.equal(defaults.webDir, root);
  assert.equal(defaults.webLogFile, path.join(root, 'webserver.log'));
  assert.equal(defaults.logFile, undefined);
  assert.equal(defaults.waitSecs, 0);
  assert.equal(defaults.debug, false);
  const config = readConfig({WEB_DIR:'../images', LOG_FILE:'frame.log', WEBSERVER_LOG_FILE:'logs/web.log', WAIT_SECS:'2.5', DEBUG:'True'}, root);
  assert.equal(config.webDir, path.resolve(root, '../images'));
  assert.equal(config.logFile, path.join(config.webDir, 'frame.log'));
  assert.equal(config.webLogFile, path.join(config.webDir, 'logs/web.log'));
  assert.equal(config.waitSecs, 2.5);
  assert.equal(config.debug, true);
});
test('invalid wait values are rejected', () => {
  for (const value of ['-1', 'NaN', 'Infinity', '5junk'])
    assert.throws(() => readConfig({WAIT_SECS:value}), /WAIT_SECS/);
});
