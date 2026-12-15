'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// Execute the real browser script using a deterministic DOM and HTTP state.
test('orientation-only change reloads the image and preserves labels', async () => {
  const elements = new Map();
  const listeners = new Map();
  const requests = [];
  const reloads = [];
  const timers = [];
  function el(id) {
    if (!elements.has(id)) elements.set(id, {
      style: {}, replaceChildren() {}, append() {},
      addEventListener(event, fn) { listeners.set(`${id}:${event}`, fn); },
      set src(value) { reloads.push(value); }
    });
    return elements.get(id);
  }
  const legacy = "(2026, 1, 1, 7, 0, 'a, b\'s.png')";
  let state = {groups: [], people: [], selectedPeople: [], running: false, show: true,
    remainingSecs: 10, upTime: 'now', index: 1, length: 1, imageWidth: 20,
    imageHeight: 40, imageFileSize: '1KB', imageHash: legacy};
  let tick = 100;
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '..', 'frame.js'), 'utf8'), {
    document: {getElementById: el, querySelector: el, querySelectorAll: () => [], body: {style: {}}},
    window: {}, console, clearTimeout() {},
    setTimeout(fn, ms) { if (ms === 2000) timers.push(fn); return 1; },
    Date: {now: () => ++tick},
    fetch: async (url, options) => { requests.push([url, options]); return {ok: true, json: async () => ({...state})}; }
  });
  const settle = () => new Promise(resolve => setImmediate(resolve));
  await settle();
  assert.equal(reloads.length, 1);
  assert.equal(el('.top-left').textContent, '0°');
  assert.equal(el('.top-right').textContent, "a, b's.png");
  listeners.get('image:load')();
  // Command response may precede completion on the Python display thread.
  listeners.get('rm90:click')();
  await settle();
  assert.equal(requests.at(-1)[0], '/rm90');
  assert.equal(reloads.length, 1);
  state = {...state, imageHash: legacy + ';manual=0'};
  await timers.shift()();
  assert.equal(reloads.length, 2);
  assert.equal(el('.top-left').textContent, '0°');
  assert.equal(el('.top-right').textContent, "a, b's.png");
  state = {...state, imageHash: legacy + ';manual=1'};
  await timers.shift()();
  assert.equal(reloads.length, 3);
  await timers.shift()();
  assert.equal(reloads.length, 3);
  state = {...state, imageHash: legacy.replace(', 0,', ', 90,') + ';manual=1'};
  await timers.shift()();
  assert.equal(reloads.length, 4);
  assert.equal(el('.top-left').textContent, '90°');
  assert.equal(el('.top-right').textContent, "a, b's.png");
});
