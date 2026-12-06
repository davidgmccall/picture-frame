const { test } = require('node:test');
const assert = require('node:assert/strict');
const { fork } = require('node:child_process');
const { mkdtempSync, rmSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');

// The port comes exclusively from this child's private IPC channel, never
// from probing the production port. A restart announces a new listener.
test('navigation routes forward every request without caching', { timeout: 90000 }, async t => {
  const directory = mkdtempSync(path.join(tmpdir(), 'frame-navigation-'));
  let child, exited, output = '', errors = '', childError;
  const messages = [];
  try {
    child = fork(path.resolve(__dirname, '..', 'test-support', 'isolated-server.cjs'), [], {
      cwd: directory,
      execArgv: [],
      stdio: ['pipe', 'pipe', 'pipe', 'ipc'],
      env: { ...process.env, WEB_AUTH_ENABLED: 'false', WEB_AUTH_USERNAME: '', WEB_AUTH_PASSWORD_FILE: '', WEB_ALLOWED_HOSTS: '', WEB_BIND_ADDRESS: '', WEB_PUBLIC_ORIGIN: '', DEBUG: 'false', WEB_DIR: directory,
        WEBSERVER_LOG_FILE: path.join(directory, 'web.log'), WAIT_SECS: '60',
        LOG_FILE: path.join(directory, 'app.log') }
    });
    exited = new Promise(resolve => child.once('close', (code, signal) => resolve([code, signal])));
    child.on('error', error => { childError = error; });
    child.on('message', message => messages.push(message));
    child.stdin.on('error', error => { childError = error; });
    child.stdout.on('data', chunk => { output += chunk; });
    child.stderr.on('data', chunk => { errors += chunk; });
    async function readyBase() {
      const deadline = Date.now() + 15000;
      while (Date.now() < deadline) {
        if (childError) throw childError;
        assert.equal(child.exitCode, null, `test child exited: ${errors}`);
        assert.equal(child.signalCode, null, 'test child was terminated');
        if (messages.length) {
          const message = messages.shift();
          assert.equal(message.type, 'frameweb-ready');
          assert.equal(message.address, '127.0.0.1');
          assert.ok(Number.isInteger(message.port) && message.port > 0 && message.port <= 65535);
          assert.notEqual(message.port, 8000, 'refusing to contact the production port');
          t.diagnostic(`private test listener pid=${child.pid} port=${message.port}`);
          return `http://127.0.0.1:${message.port}`;
        }
        await delay(25);
      }
      assert.fail(`test child did not announce readiness: ${errors}`);
    }
    let base = await readyBase();
    // Never follow redirects to another listener. Bound individual requests.
    const request = (route, options = {}) => fetch(base + route, {
      ...options, redirect: 'error', signal: AbortSignal.timeout(5000)
    });
    async function status(route, expected, options) {
      const response = await request(route, options);
      assert.equal(response.status, expected, `${options?.method || 'GET'} ${route}`);
      await response.arrayBuffer();
    }
    await status('/', 200);
    await status('/frame.css', 200);
    await status('/frame.js', 200);
    for (const route of ['/kitchen', '/view.html', '/frameweb.js', '/package.json', '/package-lock.json', '/server-config.js', '/tests/navigation.test.js', '/test-support/isolated-server.cjs', '/node_modules/express/package.json']) {
      await status(route, 404);
    }
    const command = {method: 'POST', headers: {'X-Frame-Command': '1'}};
    const page = await request('/');
    assert.equal(page.headers.get('cache-control'), 'no-store');
    assert.equal(page.headers.get('x-powered-by'), null);
    assert.equal(page.headers.get('x-frame-options'), 'DENY');
    assert.equal(page.headers.get('x-content-type-options'), 'nosniff');
    assert.equal(page.headers.get('referrer-policy'), 'no-referrer');
    assert.equal(page.headers.get('cross-origin-resource-policy'), 'same-origin');
    assert.match(page.headers.get('content-security-policy'), /frame-ancestors 'none'/);
    await page.arrayBuffer();
    for (const asset of ['/frame.css', '/frame.js', '/icons/reboot.png', '/favicon/manifest.json']) {
      const response = await request(asset);
      assert.equal(response.status, 200);
      assert.equal(response.headers.get('cache-control'), 'no-store');
      await response.arrayBuffer();
    }
    for (const method of ['GET', 'HEAD', 'OPTIONS']) {
      const response = await request('/next', {method});
      assert.equal(response.status, 405);
      assert.equal(response.headers.get('allow'), 'POST');
      assert.equal(response.headers.get('access-control-allow-origin'), null);
      await response.arrayBuffer();
    }
    await status('/next', 403, {method: 'POST'});
    await status('/next', 403, {method: 'POST', headers: {...command.headers, Origin: 'http://other.example'}});
    await status('/next', 403, {method: 'POST', headers: {...command.headers, 'Sec-Fetch-Site': 'cross-site'}});
    await status('/next?ignored=1', 400, command);
    for (const route of ['/curImage', '/log']) {
      const response = await request(route);
      assert.equal(response.status, 404, route);
      assert.equal(await response.text(), 'Not found');
    }
    writeFileSync(path.join(directory, 'cur.png'), 'test image');
    writeFileSync(path.join(directory, 'app.log'), 'test log');
    for (const [route, expected] of [['/curImage', 'test image'], ['/log', 'test log']]) {
      const response = await request(route);
      assert.equal(response.status, 200, route);
      assert.equal(response.headers.get('cache-control'), 'no-store');
      assert.equal(await response.text(), expected);
    }
    child.stdin.write('i:index=3\ni:length=10\na:groupNames=["Family & Friends"]\n');
    const names = ["O'Brien", 'A, B', 'Café & Co', '[Family]'];
    child.stdin.write('a:peopleNames=' + JSON.stringify(names) + '\na:selectedPeople=[]\nb:running=False\ni:index=bad\ns:length=bad\na:peopleNames=[1]\na:peopleNames=invalid\ns:unknown=bad\nb:showState=maybe\ni:index=999999999999999999999\n');
    let snapshot;
    for (let i = 0; i < 50; i++) {
      snapshot = await (await request('/curHash')).json();
      if (snapshot.running === false) break;
      await delay(20);
    }
    assert.deepEqual(snapshot.people, names);
    assert.deepEqual(snapshot.selectedPeople, []);
    assert.equal(snapshot.running, false);
    assert.equal(snapshot.show, true);
    assert.equal(snapshot.length, 10);
    const routes = ['/first', '/previous', '/next', '/last', '/next',
      '/stop', '/start', '/doNotShow', '/show', '/r90', '/rm90', '/r180',
      '/import', '/export', '/noop', '/review', '/restart', '/selectGroup?group=Any',
      '/selectPerson?person=Caf%C3%A9%20%26%20Co', '/selectGroup?group=Family%20%26%20Friends'];
    for (const route of ['/selectGroup?group=unknown', '/selectPerson?person=Any', '/selectGroup?group=Any&group=Other', '/selectPerson?person=%FF', '/selectPerson?person=Caf%C3%A9%0A']) await status(route, 400, command);
    for (const route of routes) {
      const response = await request(route, {...command, headers: {...command.headers, Origin: base}});
      assert.equal(response.status, 200, route);
      assert.equal(response.headers.get('cache-control'), 'no-store');
      assert.equal((await response.json()).index, 3);
    }
    for (let i = 0; i < 50 && output.trim().split('\n').length < routes.length; i++) await delay(20);
    assert.deepEqual(output.trim().split('\n').map(line => line.split('\t')[1]), routes.map(route => ({ '/import': '/importDB', '/export': '/exportDB' })[route] || route));
    for (const route of ['/reboot', '/shutdown']) {
      await status(route, 405);
      await status(route, 403, command);
      await status(route, 403, {method: 'POST', headers: {'X-Frame-Power': 'confirmed'}});
      await status(route, 403, {method: 'POST', headers: {...command.headers, 'X-Frame-Power': 'confirmed', Origin: 'http://other.example'}});
      await status(route, 200, {method: 'POST', headers: {...command.headers, 'X-Frame-Power': 'confirmed', Origin: base}});
      routes.push(route);
    }
    for (let i = 0; i < 50 && output.trim().split('\n').length < routes.length; i++) await delay(20);
    assert.deepEqual(output.trim().split('\n').map(line => line.split('\t')[1]), routes.map(route => ({ '/import': '/importDB', '/export': '/exportDB' })[route] || route));
    const ids = output.trim().split('\n').map(line => line.split('\t')[0]);
    assert.equal(new Set(ids).size, routes.length);
    for (const id of ids) assert.match(id, /^[0-9a-f-]{36}$/);
    const commandLog = require('node:fs').readFileSync(path.join(directory, 'web.log'), 'utf8');
    for (const id of ids) assert.ok(commandLog.includes(`Web command ${id} received`));
    child.stdin.write('s:imageHash=example\ns:selectedGroup=Family\na:selectedPeople={}\nb:running=1\ni:imageWidth=640\nrestart\n');
    base = await readyBase();
    let restarted = false;
    for (let i = 0; i < 100; i++) {
      try {
        const state = await (await request('/curHash')).json();
        const log = require('node:fs').readFileSync(path.join(directory, 'web.log'), 'utf8');
        if (state.imageHash === 'example' && log.includes('Restarting')) {
          assert.equal(state.running, true);
          assert.equal(state.selectedGroup, 'Family');
          assert.equal(state.imageWidth, 640);
          assert.deepEqual(state.selectedPeople, []);
          restarted = true;
          break;
        }
      } catch (err) { if (err instanceof assert.AssertionError) throw err; }
      await delay(30);
    }
    assert.ok(restarted, 'server did not recover after restart');
    child.stdin.write('shutdown\n');
    assert.deepEqual(await exited, [0, null]);
    assert.equal(childError, undefined);
  } catch (error) {
    if (errors) error.message += `\nTest child stderr: ${errors}`;
    throw error;
  } finally {
    try {
      if (child && child.exitCode === null && child.signalCode === null) {
        child.kill('SIGTERM');
        const force = setTimeout(() => child.kill('SIGKILL'), 6000);
        try { await exited; } finally { clearTimeout(force); }
      } else if (exited) await exited;
    } finally {
      rmSync(directory, { recursive: true, force: true });
    }
  }
});

test('authentication and allowed Hosts protect real HTTP routes', {timeout: 30000}, async t => {
  const http = require('node:http');
  const directory = mkdtempSync(path.join(tmpdir(), 'frame-auth-http-'));
  const webDir = path.join(directory, 'web');
  require('node:fs').mkdirSync(webDir);
  const filename = path.join(directory, 'credential');
  const password = 'fixture-only-password-12345';
  writeFileSync(filename, password + '\n', {mode: 0o600});
  writeFileSync(path.join(webDir, 'cur.png'), 'test image');
  writeFileSync(path.join(webDir, 'app.log'), 'test log');
  const child = fork(path.resolve(__dirname, '..', 'test-support', 'isolated-server.cjs'), [], {
    cwd: webDir, execArgv: [], stdio: ['pipe', 'pipe', 'pipe', 'ipc'],
    env: {...process.env, DEBUG: 'false', WEB_DIR: webDir,
      WEB_AUTH_ENABLED: 'true', WEB_AUTH_USERNAME: 'viewer', WEB_AUTH_PASSWORD_FILE: filename,
      WEB_BIND_ADDRESS: '127.0.0.1', WEB_ALLOWED_HOSTS: 'frame.test:8000,frame.example',
      WEB_PUBLIC_ORIGIN: 'https://frame.example', LOG_FILE: 'app.log', WEBSERVER_LOG_FILE: 'web.log', WAIT_SECS: '60'}
  });
  let output = '', errors = '';
  child.stdout.on('data', chunk => {output += chunk;});
  child.stderr.on('data', chunk => {errors += chunk;});
  const exited = new Promise(resolve => child.once('close', (code, signal) => resolve([code, signal])));
  try {
    const message = await Promise.race([
      require('node:events').once(child, 'message').then(([value]) => value),
      exited.then(() => {throw new Error('test listener exited: ' + errors);}),
      delay(10000, null, {ref: false}).then(() => {throw new Error('test listener not ready');})
    ]);
    assert.equal(message.type, 'frameweb-ready');
    assert.equal(message.address, '127.0.0.1');
    assert.ok(Number.isInteger(message.port) && message.port > 0 && message.port <= 65535 && message.port !== 8000);
    const authorization = 'Basic ' + Buffer.from('viewer:' + password).toString('base64');
    function request(route, headers = {}, method = 'GET') {
      return new Promise((resolve, reject) => {
        const req = http.request({hostname: '127.0.0.1', port: message.port, path: route, method,
          headers: {Host: 'frame.test:8000', ...headers}}, res => {
          let body = '';
          res.on('data', chunk => {body += chunk;});
          res.on('error', reject);
          res.on('end', () => resolve({status: res.statusCode, headers: res.headers, body}));
        });
        req.on('error', reject);
        req.setTimeout(5000, () => req.destroy(new Error('HTTP request timed out')));
        req.end();
      });
    }
    for (const route of ['/', '/frame.js', '/frame.css', '/icons/reboot.png', '/favicon/manifest.json', '/curHash', '/curImage', '/log']) {
      const denied = await request(route);
      assert.equal(denied.status, 401, route);
      assert.match(denied.headers['www-authenticate'], /^Basic /);
      assert.equal(denied.headers['cache-control'], 'no-store');
      assert.equal((await request(route, {Authorization: authorization})).status, 200, route);
    }
    assert.equal((await request('/log', {Authorization: authorization})).body, 'test log');
    assert.equal((await request('/health', {Host: '127.0.0.1:8000'})).body, 'picture-frame healthy');
    assert.equal((await request('/health', {Host: 'foreign.example'})).status, 403);
    assert.equal((await request('/curHash', {Host: 'foreign.example', Authorization: authorization})).status, 403);
    assert.equal((await request('/curHash', {Authorization: 'Basic ' + Buffer.from('viewer:wrong').toString('base64')})).status, 401);
    assert.equal((await request('/next', {'X-Frame-Command': '1'}, 'POST')).status, 401);
    assert.equal((await request('/next', {Authorization: authorization}, 'POST')).status, 403);
    assert.equal(output, '');
    assert.equal((await request('/next', {Host: 'frame.example', Authorization: authorization, 'X-Frame-Command': '1', Origin: 'https://frame.example'}, 'POST')).status, 200);
    assert.equal((await request('/next', {Host: 'frame.example', Authorization: authorization, 'X-Frame-Command': '1', Origin: 'https://foreign.example'}, 'POST')).status, 403);
    for (let i = 0; i < 50 && !output.includes('/next\n'); i++) await delay(20);
    assert.equal(output.trim().split('\n').length, 1);
    assert.equal(output.trim().split('\t')[1], '/next');
    assert.ok(!require('node:fs').readFileSync(path.join(webDir, 'web.log'), 'utf8').includes(password));
    child.stdin.write('shutdown\n');
    assert.deepEqual(await exited, [0, null]);
  } finally {
    if (child.exitCode === null && child.signalCode === null) {
      child.kill('SIGTERM');
      const force = setTimeout(() => child.kill('SIGKILL'), 6000);
      try { await exited; } finally {clearTimeout(force);}
    }
    rmSync(directory, {recursive: true, force: true});
  }
});
