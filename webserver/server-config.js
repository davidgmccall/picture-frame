const path = require('node:path');
const fs = require('node:fs');
const { isIP } = require('node:net');
const { createHash, timingSafeEqual } = require('node:crypto');

function digest(value) {
  return createHash('sha256').update(value).digest();
}

function readCredential(filename, webDir, root) {
  // Reject unsafe files before reading; a bounded read also prevents blocking
  // on special files or consuming arbitrary amounts of memory.
  try {
    if (!path.isAbsolute(filename)) throw new Error();
    const real = fs.realpathSync(filename);
    for (const directory of [fs.realpathSync(webDir), fs.realpathSync(root)]) {
      const relative = path.relative(directory, real);
      if (relative !== '..' && !relative.startsWith('..' + path.sep)) throw new Error();
    }
    const fd = fs.openSync(filename, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
    try {
      const stat = fs.fstatSync(fd);
      if (!stat.isFile() || stat.uid !== process.getuid() || (stat.mode & 0o077) || stat.nlink !== 1) throw new Error();
      const bytes = Buffer.alloc(259);
      const count = fs.readSync(fd, bytes, 0, bytes.length, null);
      if (count !== stat.size) throw new Error();
      const password = bytes.subarray(0, count).toString('utf8').replace(/\r?\n$/, '');
      if (!/^[\x20-\x7e]{16,256}$/.test(password)) throw new Error();
      return password;
    } finally { fs.closeSync(fd); }
  } catch {
    throw new Error('Invalid WEB_AUTH_PASSWORD_FILE: require an absolute, private, owned regular file outside the web directories with a 16-256 character printable ASCII password');
  }
}

function readConfig(env = process.env, root = __dirname) {
  const webDir = path.resolve(root, env.WEB_DIR || '.');
  const waitSecs = Number(env.WAIT_SECS || 0);
  if (!Number.isFinite(waitSecs) || waitSecs < 0)
    throw new Error('WAIT_SECS must be a finite nonnegative number');
  const bindAddress = env.WEB_BIND_ADDRESS || undefined;
  if (bindAddress !== undefined && (!isIP(bindAddress) || bindAddress.includes('%'))) throw new Error('WEB_BIND_ADDRESS must be an IP address');
  const enabled = (env.WEB_AUTH_ENABLED || 'false').toLowerCase();
  if (!/^(true|false)$/.test(enabled)) throw new Error('WEB_AUTH_ENABLED must be true or false');
  let authDigest = null;
  if (enabled === 'true') {
    const username = env.WEB_AUTH_USERNAME || '';
    if (!/^[!-9;-~]{1,128}$/.test(username)) throw new Error('Invalid WEB_AUTH_USERNAME');
    authDigest = digest(`${username}:${readCredential(env.WEB_AUTH_PASSWORD_FILE || '', webDir, root)}`);
  }
  // Explicit authorities, including the port when non-default. Do not trust
  // forwarded Host/Proto headers from arbitrary clients.
  const hosts = (env.WEB_ALLOWED_HOSTS || '').trim();
  const allowedHosts = hosts ? hosts.split(',').map(value => value.trim().toLowerCase()) : [];
  for (const host of allowedHosts) {
    if (!/^(?:[a-z0-9.-]+|\[[a-f0-9:.]+\])(?::[0-9]{1,5})?$/.test(host)) throw new Error('Invalid WEB_ALLOWED_HOSTS');
  }
  const publicOrigin = env.WEB_PUBLIC_ORIGIN || '';
  if (publicOrigin) {
    let parsed;
    try { parsed = new URL(publicOrigin); } catch { throw new Error('Invalid WEB_PUBLIC_ORIGIN'); }
    if (parsed.protocol !== 'https:' || parsed.origin !== publicOrigin) throw new Error('WEB_PUBLIC_ORIGIN must be an exact HTTPS origin');
  }
  return {
    webDir, waitSecs, bindAddress, authDigest, allowedHosts, publicOrigin,
    debug: /^[ty1]/i.test(env.DEBUG || ''),
    logFile: env.LOG_FILE ? path.resolve(webDir, env.LOG_FILE) : undefined,
    webLogFile: path.resolve(webDir, env.WEBSERVER_LOG_FILE || 'webserver.log'),
  };
}

function healthHost(bindAddress) {
  let host = bindAddress || '127.0.0.1';
  if (host === '0.0.0.0') host = '127.0.0.1';
  if (host === '::') host = '::1';
  if (isIP(host) === 6) host = new URL(`http://[${host}]/`).hostname;
  return `${host}:8000`;
}

function accessGuard(config, req, res, next) {
  const host = (req.get('Host') || '').toLowerCase();
  const health = req.method === 'GET' && req.url === '/health';
  if (config.allowedHosts.length && !config.allowedHosts.includes(host) && !(health && host === healthHost(config.bindAddress))) return res.sendStatus(403);
  // Expose only a constant liveness response, never state or credentials.
  if (health) return res.type('text/plain').send('picture-frame healthy');
  if (config.authDigest) {
    const header = req.get('Authorization') || '';
    const match = /^Basic ([A-Za-z0-9+/]+={0,2})$/i.exec(header);
    if (!match || !timingSafeEqual(config.authDigest, digest(Buffer.from(match[1], 'base64')))) {
      return res.set('WWW-Authenticate', 'Basic realm="picture-frame", charset="UTF-8"').sendStatus(401);
    }
  }
  next();
}

function commandOrigin(config, req) {
  const host = req.get('Host');
  const origin = `${req.protocol}://${host}`;
  return config.publicOrigin && config.publicOrigin === `https://${host}` ? config.publicOrigin : origin;
}

module.exports = { readConfig, accessGuard, commandOrigin, healthHost };
