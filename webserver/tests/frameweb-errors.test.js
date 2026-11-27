const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// Exercise rare transport failures without opening sockets or exiting the test runner.
function harness() {
  const routes = new Map(), handlers = {}, signals = {}, errors = [];
  const server = { close(cb) { this.callback = cb; }, closeIdleConnections() {},
    closeAllConnections() { this.forced = true; } };
  const app = { disable() {}, use() {}, get(route, cb) { routes.set(route, cb); },
    post() {}, listen() { return server; } };
  const express = () => app;
  express.static = () => {};
  let timeout, exits = 0;
  const fakeProcess = { stdin: {}, stdout: { write(data, cb) { cb(new Error('broken pipe')); } },
    on(name, cb) { signals[name] = cb; }, exit(code) { assert.equal(code, 0); exits++; } };
  const filename = path.resolve(__dirname, '../frameweb.js');
  vm.runInNewContext(readFileSync(filename, 'utf8'), {
    __dirname: path.dirname(filename), process: fakeProcess,
    require(name) {
      if (name === 'express') return express;
      if (name === 'readline') return { createInterface: () => ({ on(name, cb) { handlers[name] = cb; } }) };
      if (name === './server-config') return { readConfig: () => ({ webDir: '/tmp', waitSecs: 60 }) };
      if (name === './rolling-log') return { createLogger: () => ({ clean() {}, info() {}, debug() {}, error(...args) { errors.push(args.join(' ')); } }) };
      return require(name);
    },
    setInterval: () => ({ unref() {} }),
    setTimeout: cb => { timeout = cb; return { unref() {} }; }, clearTimeout() {}
  }, { filename });
  return { routes, handlers, signals, errors, server, force: () => timeout(), exits: () => exits };
}
function response(error, headersSent = false) {
  return { headersSent, set() {}, type() { return this; }, setHeader() {}, end() {},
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
  h.routes.get('/next')({ method: 'GET', path: '/next', url: '/next' }, response());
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
