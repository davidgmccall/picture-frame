const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createLogger, localDate } = require('../rolling-log');

test('daily logging, debug filtering and safe retention', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'frame-log-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const pattern = path.join(dir, 'frame.<DATE>.log');
  const logger = createLogger(pattern);
  for (let day = 1; day <= 4; day++) fs.writeFileSync(path.join(dir, `frame.2000-01-0${day}.log`), 'old');
  fs.writeFileSync(path.join(dir, 'frame.other.log'), 'keep');
  logger.info('hello');
  logger.debug('hidden');
  createLogger(pattern, true).debug('visible');
  logger.clean();
  const content = fs.readFileSync(pattern.replace('<DATE>', localDate(new Date())), 'utf8');
  assert.match(content, /INFO hello/);
  assert.match(content, /DEBUG visible/);
  assert.doesNotMatch(content, /hidden/);
  assert.equal(fs.existsSync(path.join(dir, 'frame.2000-01-01.log')), false);
  assert.equal(fs.existsSync(path.join(dir, 'frame.other.log')), true);
  assert.equal(fs.readdirSync(dir).length, 4);
});

test('plain log files and filesystem failures', t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'frame-log-errors-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  assert.throws(() => createLogger(''), /required/);
  const logger = createLogger(path.join(dir, 'plain.log'));
  logger.error('example', 42);
  logger.clean();
  assert.match(fs.readFileSync(path.join(dir, 'plain.log'), 'utf8'), /ERROR example 42/);
  const errors = [];
  t.mock.method(console, 'error', (...args) => errors.push(args));
  const broken = createLogger(path.join(dir, 'missing', '<DATE>.log'));
  broken.info('unwritable');
  broken.clean();
  assert.equal(errors.length, 2);
  assert.equal(errors[0][0], 'Web log:');
  assert.equal(errors[1][0], 'Web log cleanup:');
});
