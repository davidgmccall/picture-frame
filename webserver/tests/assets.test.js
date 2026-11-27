'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
function checkAsset(ref, base) {
  const url = new URL(ref, base);
  assert.equal(url.origin, 'http://frame.test');
  assert.ok(fs.statSync(path.join(root, url.pathname)).isFile(), ref);
}
test('HTML static assets and manifest icons resolve locally', () => {
  const html = fs.readFileSync(path.join(root, 'frame.html'), 'utf8');
  for (const [, ref] of html.matchAll(/\b(?:src|href)="([^"]+)"/g)) {
    if (ref === 'curImage') continue; // dynamic endpoint
    checkAsset(ref, 'http://frame.test/frame.html');
  }
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'favicon/manifest.json'), 'utf8'));
  for (const icon of manifest.icons) checkAsset(icon.src, 'http://frame.test/favicon/manifest.json');
  const xml = fs.readFileSync(path.join(root, 'favicon/browserconfig.xml'), 'utf8');
  for (const [, ref] of xml.matchAll(/\bsrc="([^"]+)"/g)) checkAsset(ref, 'http://frame.test/favicon/browserconfig.xml');
});
test('npm manifest and lockfile agree on direct dependencies', () => {
  const pkg = require('../package.json');
  const lock = require('../package-lock.json');
  assert.deepEqual(pkg.dependencies, lock.packages[''].dependencies);
  assert.deepEqual(Object.keys(pkg.dependencies), ['express']);
});
