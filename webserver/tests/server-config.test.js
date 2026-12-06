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

const fs = require('node:fs');
const { tmpdir } = require('node:os');
const { execFileSync } = require('node:child_process');
const { accessGuard, commandOrigin, healthHost } = require('../server-config');

function fixture(t) {
  const directory = fs.mkdtempSync(path.join(tmpdir(), 'frame-access-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const root = path.join(directory, 'source'), webDir = path.join(directory, 'web');
  fs.mkdirSync(root); fs.mkdirSync(webDir);
  const filename = path.join(directory, 'credential');
  const password = 'fixture-only-password-12345';
  fs.writeFileSync(filename, password + '\n', { mode: 0o600 });
  const env = { WEB_DIR: webDir, WEB_AUTH_ENABLED: 'true', WEB_AUTH_USERNAME: 'viewer', WEB_AUTH_PASSWORD_FILE: filename };
  return { directory, root, webDir, filename, password, env };
}

test('access settings validate strictly and reject unsafe credential files', t => {
  const {directory, root, webDir, filename, password, env} = fixture(t);
  const valid = readConfig({...env, WEB_BIND_ADDRESS: '::1', WEB_ALLOWED_HOSTS: 'Frame.Local:8000, [::1]:8000', WEB_PUBLIC_ORIGIN: 'https://frame.local'}, root);
  assert.equal(valid.bindAddress, '::1');
  assert.deepEqual(valid.allowedHosts, ['frame.local:8000', '[::1]:8000']);
  assert.equal(valid.publicOrigin, 'https://frame.local');
  assert.equal(valid.authDigest.length, 32);
  assert.equal(readConfig({...env, WEB_AUTH_ENABLED: 'False', WEB_AUTH_PASSWORD_FILE: '/missing'}, root).authDigest, null);
  for (const value of ['yes', '1', 'typo']) assert.throws(() => readConfig({...env, WEB_AUTH_ENABLED: value}, root), /WEB_AUTH_ENABLED/);
  for (const value of ['localhost', '0.0.0.0:8000', 'fe80::1%eth0']) assert.throws(() => readConfig({...env, WEB_BIND_ADDRESS: value}, root), /WEB_BIND_ADDRESS/);
  for (const value of ['', 'bad:user', 'two words', 'a\n']) assert.throws(() => readConfig({...env, WEB_AUTH_USERNAME: value}, root), /WEB_AUTH_USERNAME/);
  for (const value of ['*,frame.local', 'frame.local,', 'http://frame.local']) assert.throws(() => readConfig({...env, WEB_ALLOWED_HOSTS: value}, root), /WEB_ALLOWED_HOSTS/);
  for (const value of ['not a URL', 'http://frame.local', 'https://frame.local/path']) assert.throws(() => readConfig({...env, WEB_PUBLIC_ORIGIN: value}, root), /WEB_PUBLIC_ORIGIN/);
  const rejected = value => assert.throws(() => readConfig({...env, WEB_AUTH_PASSWORD_FILE: value}, root), /Invalid WEB_AUTH_PASSWORD_FILE/);
  rejected(''); rejected('relative'); rejected(path.join(directory, 'missing'));
  for (const inside of [root, webDir]) {
    const secret = path.join(inside, 'credential');
    fs.writeFileSync(secret, password, {mode: 0o600});
    rejected(secret); rejected(inside);
  }
  const alias = path.join(directory, 'alias');
  fs.symlinkSync(filename, alias); rejected(alias); fs.unlinkSync(alias);
  fs.linkSync(filename, alias); rejected(filename); fs.unlinkSync(alias);
  fs.chmodSync(filename, 0o644); rejected(filename); fs.chmodSync(filename, 0o600);
  // Reject a directory and a FIFO without blocking on either one.
  const otherDir = path.join(directory, 'other'); fs.mkdirSync(otherDir); rejected(otherDir);
  const fifo = path.join(directory, 'fifo'); execFileSync('mkfifo', [fifo]); rejected(fifo);
  const getuid = t.mock.method(process, 'getuid', () => -1);
  rejected(filename); getuid.mock.restore();
  for (const value of ['short', 'x'.repeat(300), password + '\n\n', 'é'.repeat(16)]) {
    fs.writeFileSync(filename, value); rejected(filename);
  }
  fs.writeFileSync(filename, password + '\r\n');
  assert.equal(readConfig(env, root).authDigest.length, 32);
  // A parent directory credential is outside both web roots, even when
  // path.relative returns exactly '..'.
  const nested = path.join(filename + '-parent', 'nested');
  fs.mkdirSync(nested, {recursive: true});
  assert.throws(() => readConfig({...env, WEB_AUTH_PASSWORD_FILE: path.dirname(nested)}, nested), /WEB_AUTH_PASSWORD_FILE/);
});

test('access middleware protects every route except the constant health response', t => {
  const { root, env, password } = fixture(t);
  const config = readConfig({...env, WEB_ALLOWED_HOSTS: 'frame.local:8000,frame.example', WEB_PUBLIC_ORIGIN: 'https://frame.example'}, root);
  const good = 'Basic ' + Buffer.from('viewer:' + password).toString('base64');
  const bad = 'Basic ' + Buffer.from('viewer:wrong').toString('base64');
  function check(options, expected, cfg = config) {
    const res = { set(key, value) { this[key] = value; return this; }, type(value) { this.contentType = value; return this; }, send(value) { this.body = value; }, sendStatus(code) { this.code = code; } };
    let passed = false;
    accessGuard(cfg, {method: options.method || 'GET', url: options.url || '/', get: key => options[key]}, res, () => { passed = true; });
    assert.equal(res.code, expected);
    if (expected === 401) assert.match(res['WWW-Authenticate'], /^Basic /);
    return {res, passed};
  }
  for (const url of ['/', '/frame.js', '/curImage', '/curHash', '/log', '/next', '/icons/reboot.png']) {
    assert.equal(check({Host: 'frame.local:8000', url}, 401).passed, false);
    check({Host: 'frame.local:8000', url, Authorization: bad}, 401);
    assert.equal(check({Host: 'FRAME.LOCAL:8000', url, Authorization: good}, undefined).passed, true);
  }
  check({Host: 'evil.example', Authorization: good}, 403);
  check({Authorization: good}, 403);
  check({Host: 'frame.local:8000', Authorization: 'Bearer abc'}, 401);
  assert.equal(check({Host: '127.0.0.1:8000', url: '/health'}, undefined).res.body, 'picture-frame healthy');
  check({Host: 'evil.example', url: '/health'}, 403);
  check({Host: '127.0.0.1:8000', url: '/'}, 403);
  check({Host: 'frame.local:8000', url: '/health?extra=1'}, 401);
  check({Host: 'frame.local:8000', url: '/health', method: 'POST'}, 401);
  assert.equal(check({Host: 'arbitrary'}, undefined, readConfig({}, root)).passed, true);
  const local = {...config, bindAddress: '::'};
  assert.equal(check({Host: '[::1]:8000', url: '/health'}, undefined, local).res.body, 'picture-frame healthy');
  assert.equal(healthHost(undefined), '127.0.0.1:8000');
  assert.equal(healthHost('0.0.0.0'), '127.0.0.1:8000');
  assert.equal(healthHost('::'), '[::1]:8000');
  assert.equal(healthHost('0:0:0:0:0:0:0:1'), '[::1]:8000');
  assert.equal(healthHost('192.0.2.1'), '192.0.2.1:8000');
  const request = host => ({protocol: 'http', get: () => host});
  assert.equal(commandOrigin(config, request('frame.example')), 'https://frame.example');
  assert.equal(commandOrigin(config, request('frame.local:8000')), 'http://frame.local:8000');
  assert.equal(commandOrigin(readConfig({}, root), request('frame.local:8000')), 'http://frame.local:8000');
});
