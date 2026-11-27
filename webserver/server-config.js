const path = require('node:path');

function readConfig(env = process.env, root = __dirname) {
  const webDir = path.resolve(root, env.WEB_DIR || '.');
  const waitSecs = Number(env.WAIT_SECS || 0);
  if (!Number.isFinite(waitSecs) || waitSecs < 0)
    throw new Error('WAIT_SECS must be a finite nonnegative number');
  return {
    webDir, waitSecs,
    debug: /^[ty1]/i.test(env.DEBUG || ''),
    logFile: env.LOG_FILE ? path.resolve(webDir, env.LOG_FILE) : undefined,
    webLogFile: path.resolve(webDir, env.WEBSERVER_LOG_FILE || 'webserver.log'),
  };
}
module.exports = { readConfig };
