'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../frame.js'), 'utf8');

// Minimal DOM contract harness: execute the actual browser script without a GUI.
function harness() {
  const nodes = new Map(), calls = [], errors = [], timers = new Map();
  let timerId = 0, fail = false, location, gate, confirmed = false;
  const requests = [];
  function element() {
    return {style: {}, children: [], events: {},
      addEventListener(name, fn) { this.events[name] = fn; },
      append(...children) { this.children.push(...children); },
      replaceChildren(...children) { this.children = children; }};
  }
  function node(id) { if (!nodes.has(id)) nodes.set(id, element()); return nodes.get(id); }
  const state = {groups: ['A B', 'AB', '<b>Group</b>'], people: ["O'Brien", 'A, B & Café'], selectedGroup: 'AB', selectedPeople: ["O'Brien"], running: false, show: true, remainingSecs: 5, upTime: 'test', index: 2, length: 5, imageWidth: 100, imageHeight: 200, imageFileSize: '1 KB', imageHash: "(2020, 1, 1, 2, 90, '<b>photo</b>')"};
  let imageWrites = 0;
  Object.defineProperty(node("image"), "src", {set(value) { imageWrites++; this._src = value; }, get() { return this._src; }});
  const document = {getElementById: node, querySelector: node, createElement: element, body: element(), querySelectorAll(selector) { return node(selector.includes('=group') ? 'groups' : 'people').children.map(row => row.children[0]); }};
  vm.runInNewContext(source, {document, window: {confirm() { return confirmed; }, location: {assign(url) { location = url; }}}, console: {error(e) { errors.push(e); }}, setTimeout(fn, ms) { timers.set(++timerId, {fn, ms}); return timerId; }, clearTimeout(id) { timers.delete(id); }, async fetch(url, options) {
    calls.push(url); requests.push({url, options});
    if (gate) { const wait = gate; gate = null; await wait; }
    assert.equal(options.cache, 'no-store');
    if (url === '/curHash') {
      assert.equal(options.method, 'GET');
      assert.equal(options.headers, undefined);
    } else {
      assert.equal(options.method, 'POST');
      assert.equal(options.headers['X-Frame-Command'], '1');
    }
    if (fail) { fail = false; return {ok: false, status: 503}; }
    if (url === '/start') state.running = true;
    if (url === '/stop') state.running = false;
    if (url === '/doNotShow') state.show = false;
    if (url === '/show') state.show = true;
    if (url === '/next') state.index++;
    if (url.startsWith('/selectGroup?')) state.selectedGroup = new URL(url, 'http://localhost').searchParams.get('group');
    return {ok: true, json: async () => structuredClone(state)};
  }} , {filename: path.join(__dirname, '../frame.js')});
  const settle = () => new Promise(resolve => setImmediate(resolve));
  return {node, calls, requests, confirm(value) { confirmed = value; }, errors, timers, state, document, settle, get imageWrites() { return imageWrites; }, failNext() { fail = true; }, holdNext() { let release; gate = new Promise(resolve => { release = resolve; }); return release; }, get location() { return location; }, async click(id) { node(id).events.click(); await settle(); }, async poll() { const entry = [...timers].find(([, t]) => t.ms === 2000); timers.delete(entry[0]); await entry[1].fn(); await settle(); }};
}

test('browser state, controls, encoding and recovery', async () => {
  const h = harness(); await h.settle();
  assert.equal(h.node('#index').textContent, 2);
  assert.equal(h.node('.top-right').textContent, '<b>photo</b>');
  assert.equal(h.node('.top-left').textContent, '90°');
  const rows = h.node('groups').children;
  assert.notEqual(rows[0].children[0].id, rows[1].children[0].id);
  assert.equal(rows[2].children[1].textContent, '<b>Group</b>');
  assert.equal(rows[1].children[0].checked, true);
  assert.equal(h.node('people').children[0].children[0].checked, true);
  assert.equal(h.node('loading').style.display, 'block');
  h.node('image').events.load(); assert.equal(h.node('loading').style.display, 'none');
  await h.click('play'); assert.equal(h.node('r90').disabled, true);
  await h.click('play'); assert.equal(h.node('r90').disabled, false);
  await h.click('show'); await h.click('show');
  for (const id of ['first','previous','next','last','r90','rm90','r180','review','restart','remainingSecs']) await h.click(id);
  assert.equal(h.node('#index').textContent, 3);
  h.node('names').events.change({target: {name: 'group', value: '<b>Group</b>'}});
  h.node('names').events.change({target: {name: 'people', value: 'A, B & Café'}});
  await h.settle();
  assert.ok(h.calls.includes('/selectGroup?group=%3Cb%3EGroup%3C%2Fb%3E'));
  assert.ok(h.calls.includes('/selectPerson?person=A%2C%20B%20%26%20Caf%C3%A9'));
  h.failNext(); await h.click('next'); assert.equal(h.errors.length, 1);
  assert.equal(h.node('loading').style.display, 'none');
  await h.click('next'); assert.equal(h.node('#index').textContent, 4);
  h.state.groups = []; h.state.people = []; h.state.imageHash = 'invalid'; h.state.remainingSecs = -1;
  await h.poll(); assert.equal(h.node('groups').children.length, 0);
  assert.equal(h.node('.top-right').textContent, ''); assert.equal(h.node('r90').disabled, true);
  h.node('image').events.error(); assert.equal(h.node('loading').style.display, 'none');
  await h.click('log'); assert.equal(h.location, '/log');
});

test('page loads only local styles and scripts', () => {
  const html = fs.readFileSync(path.join(__dirname, '../frame.html'), 'utf8');
  const css = fs.readFileSync(path.join(__dirname, '../frame.css'), 'utf8');
  const stylesheets = [...html.matchAll(/<link\b[^>]*\brel="stylesheet"[^>]*\bhref="([^"]+)"[^>]*>/gi)].map(match => match[1]);
  assert.deepEqual(stylesheets, ['frame.css']);
  assert.doesNotMatch(html, /(?:href|src)="(?:https?:)?\/\//i);
  assert.doesNotMatch(css, /@import\b|url\(\s*['"]?(?:https?:)?\/\//i);
  for (const selector of ['.btn-primary', '.btn-primary:disabled', '.btn-group', '.container']) {
    assert.ok(css.includes(selector), `Missing local style: ${selector}`);
  }
  for (const width of [768, 992, 1200]) assert.ok(css.includes(`min-width: ${width}px`));
});

test('image container overrides generic div margins for centering', () => {
  const css = fs.readFileSync(path.join(__dirname, '../frame.css'), 'utf8');
  assert.match(css, /\.container\s*\{[^}]*margin-left:\s*auto;[^}]*margin-right:\s*auto;/);
});

test('overlay styles share common declarations and retain corner offsets', () => {
  const css = fs.readFileSync(path.join(__dirname, '../frame.css'), 'utf8');
  assert.match(css, /\.top-right, \.top-left, \.bottom-right, \.bottom-left\s*\{[^}]*position:\s*absolute;[^}]*border:\s*3px solid #286090;/);
  assert.match(css, /\.top-right, \.top-left\s*\{\s*top:\s*0;/);
  assert.match(css, /\.bottom-right, \.bottom-left\s*\{\s*bottom:\s*0;/);
  assert.match(css, /\.top-right, \.bottom-right\s*\{\s*right:\s*16px;/);
  assert.doesNotMatch(css, /\bleftt\s*:/);
});

test('page controls have accessible names and valid filter containers', () => {
  const html = fs.readFileSync(path.join(__dirname, '../frame.html'), 'utf8');
  const css = fs.readFileSync(path.join(__dirname, '../frame.css'), 'utf8');
  for (const button of html.matchAll(/<button\b[^>]*>/g)) {
    if (!/\bdisabled\b/.test(button[0])) assert.match(button[0], /aria-label="[^"]+"/);
  }
  for (const img of html.matchAll(/<img\b[^>]*>/g)) assert.match(img[0], /\balt="[^"]*"/);
  for (const id of ['names', 'groups', 'people']) assert.match(html, new RegExp(`<div id="${id}" role="group" aria-label="[^"]+"`));
  assert.match(css, /#names, #groups, #people\s*\{\s*display: inline; margin: 0;/);
  assert.match(html, /<\/body>\s*<\/html>/);
  assert.doesNotMatch(html, /disabled="true"/);
});

test('unchanged filter choices retain DOM nodes while selections refresh', async () => {
  const h = harness(); await h.settle();
  const groups = h.node('groups').children;
  const people = h.node('people').children;
  h.state.selectedGroup = 'A B';
  h.state.selectedPeople = ['A, B & Café'];
  await h.poll();
  assert.equal(h.node('groups').children, groups);
  assert.equal(h.node('people').children, people);
  assert.equal(groups[0].children[0].checked, true);
  assert.equal(groups[1].children[0].checked, false);
  assert.equal(people[0].children[0].checked, false);
  assert.equal(people[1].children[0].checked, true);
  h.state.groups = ['New group'];
  await h.poll();
  assert.notEqual(h.node('groups').children, groups);
  assert.equal(h.node('people').children, people);
  assert.equal(h.node('groups').children[0].children[0].value, 'New group');
});


test('poll and navigation commands serialize while a request is pending', async () => {
  const h = harness(); await h.settle();
  const release = h.holdNext();
  const poll = h.poll(); await h.settle();
  const next = h.click('next'); const last = h.click('last');
  await h.settle();
  assert.deepEqual(h.calls, ['/curHash', '/curHash']);
  release(); await Promise.all([poll, next, last]);
  assert.deepEqual(h.calls, ['/curHash', '/curHash', '/next', '/last']);
  assert.equal(h.node('#index').textContent, 3);
  assert.equal([...h.timers.values()].filter(t => t.ms === 2000).length, 1);
});

test('failed poll schedules recovery and applies subsequent state', async () => {
  const h = harness(); await h.settle();
  h.failNext(); await h.poll();
  assert.equal(h.errors.length, 1);
  assert.equal(h.node('loading').style.display, 'none');
  h.state.index = 4; await h.poll();
  assert.equal(h.node('#index').textContent, 4);
  assert.equal([...h.timers.values()].filter(t => t.ms === 2000).length, 1);
});

test('image refresh occurs only when hash changes', async () => {
  const h = harness(); await h.settle();
  assert.equal(h.imageWrites, 1);
  h.node('image').events.load();
  await h.poll(); assert.equal(h.imageWrites, 1);
  h.state.imageHash = "(2020, 1, 1, 3, 180, 'new photo')";
  await h.poll(); assert.equal(h.imageWrites, 2);
  assert.equal(h.node('.top-left').textContent, '180°');
  assert.equal(h.node('.top-right').textContent, 'new photo');
  assert.equal(h.node('loading').style.display, 'block');
  h.node('image').events.error();
  assert.equal(h.node('loading').style.display, 'none');
  assert.equal([...h.timers.values()].filter(t => t.ms === 10000).length, 0);
});

test('loading timeout is replaced and eventually hides spinner', async () => {
  const h = harness(); await h.settle();
  const first = [...h.timers].find(([, t]) => t.ms === 10000)[0];
  await h.click('next');
  assert.equal(h.timers.has(first), false);
  const entries = [...h.timers].filter(([, t]) => t.ms === 10000);
  assert.equal(entries.length, 1);
  entries[0][1].fn();
  assert.equal(h.node('loading').style.display, 'none');
  assert.equal(h.timers.has(entries[0][0]), false);
});

test('control state follows running, visibility and remaining time', async () => {
  const h = harness(); await h.settle();
  assert.equal(h.node('#remainingSecs').textContent, '5s');
  assert.equal(h.node('remainingSecs').disabled, false);
  await h.click('show'); assert.equal(h.node('#show span').textContent, '👁');
  await h.click('play');
  assert.equal(h.node('#play span').textContent, '⏸');
  assert.equal(h.node('remainingSecs').disabled, true);
  assert.equal(h.document.body.style.backgroundColor, '#cce6ff');
  await h.click('play');
  h.state.remainingSecs = -1; await h.poll();
  assert.equal(h.node('show').disabled, true);
  h.state.remainingSecs = 0; await h.poll();
  assert.equal(h.node('show').disabled, false);
  assert.equal(h.node('#remainingSecs').textContent, '0s');
  assert.equal(h.document.body.style.backgroundColor, '#e6ffe6');
});

 test('power controls require confirmation and send POST requests', async () => {
  const h = harness(); await h.settle();
  for (const id of ['reboot', 'shutdown']) {
    h.confirm(false); await h.click(id);
    assert.ok(!h.calls.includes('/' + id));
    h.confirm(true); await h.click(id);
    const request = h.requests.at(-1);
    assert.equal(request.url, '/' + id);
    assert.equal(request.options.method, 'POST');
    assert.equal(request.options.headers['X-Frame-Power'], 'confirmed');
    assert.equal(request.options.headers['X-Frame-Command'], '1');
  }
});
