const readline = require('readline');
const express = require('express')
const app = express()
const port = 8000

const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { readConfig, accessGuard, commandOrigin } = require('./server-config');
const config = readConfig();
const { debug: DEBUG, logFile: LOG_FILE, webLogFile: WEBSERVER_LOG_FILE,
  webDir: WEB_DIR, waitSecs: WAIT_SECS } = config;
const { createLogger } = require('./rolling-log');
const log = createLogger(WEBSERVER_LOG_FILE, DEBUG);
log.clean();
setInterval(log.clean, 60 * 60 * 1000).unref();

log.info("____________starting___________");

let state = {
  running       : true,
  showState     : true,
  index         : 0,
  length        : 0,
  start         : 0,
  imageHash     : "",
  imageWidth    : 0,
  imageHeight   : 0,
  imageFileSize : "0B",
  groupNames    : [],
  peopleNames   : [],
  selectedGroup : 'Any',
  selectedPeople: [],
};


const START_DATE_TS  = new Date();
const START_DATE_STR = "Started on " + START_DATE_TS.toISOString().replace(/[A-Z]/g, " ").replace(/:\d+\.\d+/,'');
app.disable('x-powered-by');
app.set('query parser', false);
app.use((req, res, next) => {
  res.set({
    'Cache-Control': 'no-store',
    'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
    'X-Frame-Options': 'DENY',
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'no-referrer',
    'Cross-Origin-Resource-Policy': 'same-origin',
  });
  next();
});
app.use((req, res, next) => accessGuard(config, req, res, next));
app.use('/icons', express.static(path.join(__dirname, 'icons'), { cacheControl: false }));
app.use('/favicon', express.static(path.join(__dirname, 'favicon'), { cacheControl: false }));
for (const asset of ['frame.html', 'frame.css', 'frame.js']) {
  app.get('/' + asset, (req, res) => res.sendFile(asset, { root: __dirname, cacheControl: false }));
}

function remainingSecs() {
  const secs = WAIT_SECS - (Date.now()/1000 - state.start);
  return secs | 0;
}

function uptime() {
  const diff = new Date(new Date().getTime() - START_DATE_TS.getTime());
  const hms  = diff.toISOString().replace(/^.*T/i,"").replace(/[A-Z]+/i,"").replace(/\.\d+/,'');
  const days = Math.floor(diff.getTime() / 86400000);
  return START_DATE_STR+" up for "+days+"-"+hms;
}

function sendLocalFile(res, filename, contentType) {
  res.set('Cache-Control', 'no-store');
  if (!filename) return res.status(404).send('Not found');
  res.type(contentType);
  res.sendFile(filename, { cacheControl: false }, err => {
    if (!err) return;
    log.error('File delivery failed:', err.message);
    if (res.headersSent) return res.destroy();
    res.status(err.status === 404 ? 404 : 500).type('text/plain')
      .send(err.status === 404 ? 'Not found' : 'File delivery failed');
  });
}

function curImageRoute(req, res) {
  sendLocalFile(res, path.join(WEB_DIR, 'cur.png'), 'image/png');
}

function logRoute(req, res) {
  sendLocalFile(res, LOG_FILE, 'text/plain');
}

function curHashRoute(req, res) {
  res.set('Cache-Control', 'no-store');
  res.setHeader('Content-Type', 'application/json');
  res.end(JSON.stringify(
    { "running":       state.running,
      "show":          state.showState,
      "index":         state.index,
      "length":        state.length,
      "remainingSecs": remainingSecs(),
      "imageHash":     state.imageHash,
      "imageWidth":    state.imageWidth,
      "imageHeight":   state.imageHeight,
      "imageFileSize": state.imageFileSize,
      "groups":        state.groupNames,
      "people":        state.peopleNames,
      "selectedGroup": state.selectedGroup,
      "selectedPeople":state.selectedPeople,
      "upTime":        uptime(),
    }));
}

function forwardCommand(command) {
  const id = randomUUID();
  log.info(`Web command ${id} received ${command.split('?')[0]}`);
  process.stdout.write(`${id}\t${command}\n`, err => {
    if (err) log.error(`Web command ${id} pipe write failed: ${err.message}`);
    else log.info(`Web command ${id} pipe write completed`);
  });
}

// The header is a browser request-forgery barrier, not a credential.
function putQueueRoute(route, req, res) {
  if (req.method !== 'POST') return res.set('Allow', 'POST').sendStatus(405);
  const origin = req.get('Origin');
  const site = req.get('Sec-Fetch-Site');
  if (req.get('X-Frame-Command') !== '1' ||
      (origin !== undefined && origin !== commandOrigin(config, req)) ||
      (site !== undefined && site !== 'same-origin')) {
    return res.sendStatus(403);
  }
  if (['/reboot', '/shutdown'].includes(route) && req.get('X-Frame-Power') !== 'confirmed') {
    return res.sendStatus(403);
  }
  if (req.url.length > 4096) return res.sendStatus(400);
  let command = ({ '/import': '/importDB', '/export': '/exportDB' })[route] || route;
  if (route === '/selectGroup' || route === '/selectPerson') {
    const group = route === '/selectGroup';
    const key = group ? 'group' : 'person';
    const match = new RegExp(`^${route}\\?${key}=([^&]+)$`).exec(req.url);
    if (!match) return res.sendStatus(400);
    let value;
    try { value = decodeURIComponent(match[1].replace(/\+/g, ' ')); }
    catch { return res.sendStatus(400); }
    const choices = group ? ['Any', 'Other', ...state.groupNames] : state.peopleNames;
    if (/[\x00-\x1f\x7f]/.test(value) || !choices.includes(value)) return res.sendStatus(400);
    command = `${route}?${key}=${encodeURIComponent(value)}`;
  } else if (req.url !== route) {
    return res.sendStatus(400);
  }
  forwardCommand(command);
  curHashRoute(req, res);
}

app.get('/curImage', curImageRoute);
app.get('/log', logRoute);
app.get('/curHash', curHashRoute);
const commandRoutes = [
  '/stop', '/start', '/doNotShow', '/show', '/first',
  '/previous', '/next', '/last', '/r90', '/rm90',
  '/r180', '/import', '/export', '/review', '/restart',
  '/selectGroup', '/selectPerson', '/noop', '/reboot', '/shutdown',
];
for (const route of commandRoutes) {
  app.all(route, (req, res) => putQueueRoute(route, req, res));
}

app.get('/', function(req, res){
    res.sendFile('frame.html', { root: __dirname, cacheControl: false });
});

let server = null;
let stopping = false;
function start() {
  server = app.listen(port, config.bindAddress);
  stopping = false;
}
start()

const rl = readline.createInterface({
  input: process.stdin,
  output: process.stdout,
  terminal: false
});

rl.on('line', function(line){
  log.debug("Processing ",line);
  const matched = line.match(/^\s*([^:]*):([^=]*)=(.*)$/);
  if (matched) {
    const type  = matched[1];
    const key   = matched[2];
    let   value = matched[3];
    if (!Object.hasOwn(state, key)) return;
    const expected = state[key];
    if (type === 'b' && typeof expected === 'boolean') {
      if (!/^(true|false|0|1)$/i.test(value)) return;
      value = /^(true|1)$/i.test(value);
    } else if (type === 'i' && typeof expected === 'number') {
      if (!/^-?\d+$/.test(value)) return;
      value = Number(value);
      if (!Number.isSafeInteger(value)) return;
    } else if (type === 'a' && Array.isArray(expected)) {
      try { value = JSON.parse(value); } catch { return; }
      if (!Array.isArray(value) || !value.every(item => typeof item === 'string')) return;
    } else if (type !== 's' || typeof expected !== 'string') {
      return;
    }
    state[key]=value;
  } else if (line == "restart") {
    log.info("Restarting");
    stop(true);
  } else if (line == "shutdown") {
    log.info("Shutting Down");
    stop(false);
  }
})

function stop(restart) {
  if (stopping) return;
  stopping = true;
  const timer = setTimeout(() => server.closeAllConnections(), 5000);
  timer.unref();
  server.close(() => {
    clearTimeout(timer);
    if (restart) start();
    else {
      log.info("Terminating");
      process.exit(0);
    }
  });
  server.closeIdleConnections();
}

process.on('SIGTERM', () => stop(false));
