const { test } = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { mkdtempSync, rmSync, writeFileSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { once } = require('node:events');
const { setTimeout: delay } = require('node:timers/promises');

test('navigation routes forward every request without caching', { timeout: 15000 }, async () => {
  const directory = mkdtempSync(path.join(tmpdir(), 'frame-navigation-'));
  const child = spawn(process.execPath, [path.resolve(__dirname, '..', 'frameweb.js')], {
    cwd: directory,
    env: { ...process.env, WEB_DIR: directory, WEBSERVER_LOG_FILE: path.join(directory, 'web.log'), WAIT_SECS: '60', LOG_FILE: path.join(directory, 'app.log') }
  });
  const exited = once(child, 'exit');
  let output = '', errors = '';
  child.stdout.on('data', chunk => { output += chunk; });
  child.stderr.on('data', chunk => { errors += chunk; });
  try {
    let ready = false;
    for (let i = 0; i < 50; i++) {
      if (child.exitCode !== null) assert.fail(errors);
      try { ready = (await fetch('http://127.0.0.1:8000/curHash')).ok; } catch {}
      if (ready) break;
      await delay(100);
    }
    assert.ok(ready, errors);
    assert.equal((await fetch('http://127.0.0.1:8000/')).status, 200);
    assert.equal((await fetch("http://127.0.0.1:8000/frame.css")).status, 200);
    assert.equal((await fetch("http://127.0.0.1:8000/frame.js")).status, 200);
    for (const route of ['/kitchen', '/view.html', '/frameweb.js', '/package.json', '/package-lock.json', '/server-config.js', '/tests/navigation.test.js', '/node_modules/express/package.json']) {
      assert.equal((await fetch('http://127.0.0.1:8000' + route)).status, 404);
    }
    const base = 'http://127.0.0.1:8000';
    assert.equal((await fetch(base + '/next', { method: 'HEAD' })).status, 405);
    for (const route of ['/curImage', '/log']) {
      const response = await fetch(base + route);
      assert.equal(response.status, 404);
      assert.equal(await response.text(), 'Not found');
    }
    writeFileSync(path.join(directory, 'cur.png'), 'test image');
    writeFileSync(path.join(directory, 'app.log'), 'test log');
    for (const [route, expected] of [['/curImage', 'test image'], ['/log', 'test log']]) {
      const response = await fetch(base + route);
      assert.equal(response.status, 200);
      assert.equal(response.headers.get('cache-control'), 'no-store');
      assert.equal(await response.text(), expected);
    }
    child.stdin.write('i:index=3\ni:length=10\n');
    const names = ["O'Brien", 'A, B', 'Café & Co', '[Family]'];
    child.stdin.write('a:peopleNames=' + JSON.stringify(names) + '\na:selectedPeople=[]\nb:running=False\ni:index=bad\ns:length=bad\na:peopleNames=[1]\na:peopleNames=invalid\ns:unknown=bad\nb:showState=maybe\ni:index=999999999999999999999\n');
    let snapshot;
    for (let i = 0; i < 50; i++) {
      snapshot = await (await fetch(base + '/curHash')).json();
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
      '/selectPerson?person=Example'];
    for (const route of routes) {
      const response = await fetch('http://127.0.0.1:8000' + route);
      assert.equal(response.status, 200);
      assert.equal(response.headers.get('cache-control'), 'no-store');
      assert.equal((await response.json()).index, 3);
    }
    for (let i = 0; i < 50 && output.trim().split('\n').length < routes.length; i++) await delay(20);
    assert.deepEqual(output.trim().split('\n').map(line => line.split('\t')[1]), routes.map(route => ({ '/import': '/importDB', '/export': '/exportDB' })[route] || route));
    for (const route of ['/reboot', '/shutdown']) {
      assert.equal((await fetch(base + route)).status, 404);
      assert.equal((await fetch(base + route, {method: 'POST'})).status, 403);
      assert.equal((await fetch(base + route, {method: 'POST', headers: {'X-Frame-Power': 'confirmed', Origin: 'http://other.example'}})).status, 403);
      assert.equal((await fetch(base + route, {method: 'POST', headers: {'X-Frame-Power': 'confirmed', Origin: base}})).status, 200);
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
    let restarted = false;
    for (let i = 0; i < 100; i++) {
      try {
        const state = await (await fetch(base + '/curHash')).json();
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
  } finally {
    if (child.exitCode === null) child.kill('SIGTERM');
    await exited;
    rmSync(directory, { recursive: true, force: true });
  }
});
