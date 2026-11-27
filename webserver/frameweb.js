const readline = require('readline');
const express = require('express')
const app = express()
const port = 8000

const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { readConfig } = require('./server-config');
const { debug: DEBUG, logFile: LOG_FILE, webLogFile: WEBSERVER_LOG_FILE,
  webDir: WEB_DIR, waitSecs: WAIT_SECS } = readConfig();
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
app.use('/icons', express.static(path.join(__dirname, 'icons')));
app.use('/favicon', express.static(path.join(__dirname, 'favicon')));
for (const asset of ['frame.html', 'frame.css', 'frame.js']) {
  app.get('/' + asset, (req, res) => res.sendFile(asset, { root: __dirname }));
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

function putQueueRoute(req, res) {
  // HEAD requests must never execute a command.
  if (req.method !== 'GET') return res.sendStatus(405);
  const command = ({ '/import': '/importDB', '/export': '/exportDB' })[req.path] || req.url;
  forwardCommand(command);
  curHashRoute(req,res);
}

app.get('/curImage', curImageRoute);
app.get('/log', logRoute);
app.get('/curHash', curHashRoute);
const commandRoutes = [
  '/stop', '/start', '/doNotShow', '/show', '/first',
  '/previous', '/next', '/last', '/r90', '/rm90',
  '/r180', '/import', '/export', '/review', '/restart',
  '/selectGroup', '/selectPerson', '/noop',
];
for (const route of commandRoutes) app.get(route, putQueueRoute);

// Power controls are deliberately separate from the legacy GET commands.
for (const route of ['/reboot', '/shutdown']) {
  app.post(route, (req, res) => {
    if (req.get('X-Frame-Power') !== 'confirmed' ||
        (req.get('Origin') && req.get('Origin') !== `${req.protocol}://${req.get('Host')}`)) {
      return res.sendStatus(403);
    }
    forwardCommand(route);
    curHashRoute(req, res);
  });
}

app.get('/', function(req, res){
    res.sendFile('frame.html', { root: __dirname });
});

let server = null;
let stopping = false;
function start() {
  server = app.listen(port);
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
