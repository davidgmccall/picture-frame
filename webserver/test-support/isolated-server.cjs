'use strict';
const assert = require('node:assert/strict');

// This interception exists only in the disposable test child. Express still
// creates the real HTTP server and uses the production routes and lifecycle.
function isolateListener(application, announce, expectedBind) {
  const listen = application.listen;
  application.listen = function (port, ...args) {
    assert.equal(port, 8000, 'unexpected production listen port');
    assert.deepEqual(args, [expectedBind], 'unexpected production listen arguments');
    const server = listen.call(this, 0, '127.0.0.1');
    server.once('listening', () => {
      const address = server.address();
      assert.equal(address.address, '127.0.0.1');
      assert.ok(Number.isInteger(address.port) && address.port > 0);
      assert.notEqual(address.port, 8000, 'refusing the production port');
      announce({ type: 'frameweb-ready', address: address.address, port: address.port });
    });
    return server;
  };
}

if (require.main === module) {
  assert.equal(typeof process.send, 'function', 'private test IPC required');
  // If the parent vanishes, do not leave an orphaned test listener.
  process.on('disconnect', () => process.exit(1));
  isolateListener(require('express').application, message => process.send(message), process.env.WEB_BIND_ADDRESS || undefined);
  require('../frameweb.js');
}
module.exports = { isolateListener };
