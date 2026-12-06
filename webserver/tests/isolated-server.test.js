const { test } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { once } = require('node:events');
const { isolateListener } = require('../test-support/isolated-server.cjs');

test('integration listener redirects only the expected production bind to loopback', { timeout: 10000 }, async () => {
  const calls = [], announcements = [];
  // Use real OS sockets without requiring Express for this harness-level test.
  const application = {
    listen(port, host) {
      calls.push([port, host]);
      return http.createServer((req, res) => res.end('isolated')).listen(port, host);
    }
  };
  isolateListener(application, message => announcements.push(message));
  assert.throws(() => application.listen(8001), /unexpected production listen port/);
  assert.throws(() => application.listen(8000, '0.0.0.0'), /unexpected production listen arguments/);
  assert.deepEqual(calls, []);
  for (let i = 0; i < 2; i++) {
    const server = application.listen(8000, undefined);
    try {
      await once(server, 'listening');
      const address = server.address();
      assert.equal(address.address, '127.0.0.1');
      assert.notEqual(address.port, 8000);
      assert.deepEqual(announcements[i], {
        type: 'frameweb-ready', address: '127.0.0.1', port: address.port
      });
      const response = await fetch(`http://127.0.0.1:${address.port}/`, {
        redirect: 'error', signal: AbortSignal.timeout(3000)
      });
      assert.equal(await response.text(), 'isolated');
    } finally {
      const closed = new Promise(resolve => server.close(resolve));
      server.closeAllConnections();
      await closed;
    }
  }
  assert.deepEqual(calls, [[0, '127.0.0.1'], [0, '127.0.0.1']]);
  assert.equal(announcements.length, 2);
});
