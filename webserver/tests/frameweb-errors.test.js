const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// Exercise rare transport failures without opening sockets or exiting the test runner.
function harness() {
  const routes = new Map(), commands = new Map(), middleware = [], handlers = {}, signals = {}, errors = [], writes = [];
  const server = { close(cb) { this.callback = cb; }, closeIdleConnections() {},
    closeAllConnections() { this.forced = true; } };
  const app = { disable() {}, set() {}, use(...args) { middleware.push(args); }, get(route, cb) { routes.set(route, cb); },
    all(route, cb) { commands.set(route, cb); }, listen() { return server; } };
  const express = () => app;
  express.static = () => {};
  let timeout, exits = 0;
  const fakeProcess = { stdin: {}, stdout: { write(data, cb) { writes.push(data); cb(new Error('broken pipe')); } },
    on(name, cb) { signals[name] = cb; }, exit(code) { assert.equal(code, 0); exits++; } };
  const filename = path.resolve(__dirname, '../frameweb.js');
  vm.runInNewContext(readFileSync(filename, 'utf8'), {
    __dirname: path.dirname(filename), process: fakeProcess,
    require(name) {
      if (name === 'express') return express;
      if (name === 'readline') return { createInterface: () => ({ on(name, cb) { handlers[name] = cb; } }) };
      if (name === './server-config') return { ...require('../server-config'), readConfig: () => ({ webDir: '/tmp', waitSecs: 60, allowedHosts: [], publicOrigin: '' }) };
      if (name === './rolling-log') return { createLogger: () => ({ clean() {}, info() {}, debug() {}, error(...args) { errors.push(args.join(' ')); } }) };
      return require(name);
    },
    setInterval: () => ({ unref() {} }),
    setTimeout: cb => { timeout = cb; return { unref() {} }; }, clearTimeout() {}
  }, { filename });
  return { routes, commands, middleware, handlers, signals, errors, writes, server, force: () => timeout(), exits: () => exits };
}
function response(error, headersSent = false) {
  return { headersSent, set() { return this; }, sendStatus(code) { this.code = code; return this; }, type() { return this; }, setHeader() {}, end() {},
    status(code) { this.code = code; return this; }, send(body) { this.body = body; },
    sendFile(file, options, cb) { cb(error); }, destroy() { this.destroyed = true; } };
}
test('file delivery handles missing configuration and transport failures', () => {
  const h = harness();
  const missing = response();
  h.routes.get('/log')({}, missing);
  assert.equal(missing.code, 404);
  assert.equal(missing.body, 'Not found');
  const failure = response(new Error('disk error'));
  h.routes.get('/curImage')({}, failure);
  assert.equal(failure.code, 500);
  assert.equal(failure.body, 'File delivery failed');
  const partial = response(new Error('connection lost'), true);
  h.routes.get('/curImage')({}, partial);
  assert.equal(partial.destroyed, true);
  assert.equal(h.errors.length, 2);
});
test('command pipe failures and repeated shutdown are handled', () => {
  const h = harness();
  h.commands.get('/next')({ method: 'POST', url: '/next', get: key => key === 'X-Frame-Command' ? '1' : undefined }, response());
  assert.match(h.errors[0], /pipe write failed: broken pipe/);
  h.signals.SIGTERM();
  const callback = h.server.callback;
  h.handlers.line('shutdown');
  assert.equal(h.server.callback, callback);
  h.force();
  assert.equal(h.server.forced, true);
  callback();
  assert.equal(h.exits(), 1);
});

// Test production handlers independently of the HTTP transport. Rejected
// commands must never write to the pipe; this harness records each write.
test('command guards reject unsafe methods, origins and selections', () => {
  const h = harness();
  const headers = {'X-Frame-Command': '1'};
  const check = (route, url, status, options = {}) => {
    const res = response();
    const before = h.writes.length;
    h.commands.get(route)({ method: options.method || 'POST', url,
      protocol: 'http', get: key => (options.headers || headers)[key] }, res);
    assert.equal(res.code, status, url);
    assert.equal(h.writes.length, before + (status === undefined ? 1 : 0), url);
  };
  h.handlers.line('a:groupNames=["Family & Friends"]');
  h.handlers.line('a:peopleNames=["Café", "O’Brien", "Bad\\nName"]');
  for (const route of h.commands.keys()) {
    check(route, route, 405, {method: 'GET'});
    check(route, route, 405, {method: 'HEAD'});
    check(route, route, 405, {method: 'OPTIONS'});
    check(route, route, 403, {headers: {}});
  }
  check('/next', '/next', 403, {headers: {...headers, Origin: 'null'}});
  check('/next', '/next', 403, {headers: {...headers, Origin: 'http://evil.test', Host: 'frame.test'}});
  check('/next', '/next', 403, {headers: {...headers, 'Sec-Fetch-Site': 'cross-site'}});
  check('/next', '/next', 403, {headers: {...headers, 'Sec-Fetch-Site': 'same-site'}});
  check('/next', '/next', undefined, {headers: {...headers, Origin: 'http://frame.test', Host: 'frame.test', 'Sec-Fetch-Site': 'same-origin'}});
  check('/next', '/next?unexpected=1', 400);
  check('/next', '/next?' + 'x'.repeat(4096), 400);
  for (const route of ['/reboot', '/shutdown']) {
    check(route, route, 403);
    check(route, route, undefined, {headers: {...headers, 'X-Frame-Power': 'confirmed'}});
  }
  for (const url of ['/selectGroup', '/selectGroup?group=', '/selectGroup?person=Any', '/selectGroup?group=Any&group=Other', '/selectGroup?group=%FF', '/selectGroup?group=%', '/selectGroup?group=unknown', '/selectGroup?group=Any%00']) {
    check('/selectGroup', url, 400);
  }
  for (const url of ['/selectGroup?group=Any', '/selectGroup?group=Other', '/selectGroup?group=Family+%26+Friends']) check('/selectGroup', url, undefined);
  for (const url of ['/selectPerson?person=Caf%C3%A9', '/selectPerson?person=O%E2%80%99Brien']) check('/selectPerson', url, undefined);
  check('/selectPerson', '/selectPerson?person=Bad%0AName', 400);
  check('/selectPerson', '/selectPerson?person=Any', 400);
  for (const route of ['/import', '/export', '/noop']) check(route, route, undefined);
  assert.deepEqual(h.writes.map(line => line.split('\t')[1].trimEnd()), [
    '/next', '/reboot', '/shutdown', '/selectGroup?group=Any', '/selectGroup?group=Other',
    '/selectGroup?group=Family%20%26%20Friends', '/selectPerson?person=Caf%C3%A9',
    '/selectPerson?person=O%E2%80%99Brien', '/importDB', '/exportDB', '/noop'
  ]);
});

test('security headers apply before routes and static assets', () => {
  const h = harness();
  let headers, continued = false;
  h.middleware[0][0]({}, {set(value) { headers = value; }}, () => { continued = true; });
  assert.equal(continued, true);
  const res = response();
  let authorized = false;
  h.middleware[1][0]({method: 'GET', url: '/', get: () => undefined}, res, () => { authorized = true; });
  assert.equal(authorized, true);
  assert.equal(headers['Cache-Control'], 'no-store');
  assert.equal(headers['X-Frame-Options'], 'DENY');
  assert.equal(headers['X-Content-Type-Options'], 'nosniff');
  assert.equal(headers['Referrer-Policy'], 'no-referrer');
  assert.equal(headers['Cross-Origin-Resource-Policy'], 'same-origin');
  assert.match(headers['Content-Security-Policy'], /script-src 'self';/);
  assert.match(headers['Content-Security-Policy'], /frame-ancestors 'none'/);
});
