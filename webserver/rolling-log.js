const fs = require('node:fs');
const path = require('node:path');
const { format } = require('node:util');

function localDate(now) {
  return [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0')].join('-');
}

function createLogger(pattern, debug = false) {
  if (!pattern) throw new Error('WEBSERVER_LOG_FILE is required');
  const directory = path.dirname(pattern);
  const filename = path.basename(pattern);
  const escape = value => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const parts = filename.split(/<DATE>/i);
  const matcher = parts.length === 2 ? new RegExp('^' + escape(parts[0]) +
    '\\d{4}-\\d{2}-\\d{2}' + escape(parts[1]) + '$') : null;
  function write(level, args) {
    const now = new Date();
    const target = pattern.replace(/<DATE>/i, localDate(now));
    try {
      fs.appendFileSync(target, `${now.toISOString()} ${level} ${format(...args)}\n`);
    } catch (err) {
      // stdout is reserved for the Python command protocol.
      console.error('Web log:', err.message);
    }
  }
  return {
    info: (...args) => write('INFO', args),
    error: (...args) => write('ERROR', args),
    debug: (...args) => { if (debug) write('DEBUG', args); },
    clean: () => {
      if (!matcher) return;
      try {
        const files = fs.readdirSync(directory, { withFileTypes: true })
          .filter(entry => entry.isFile() && matcher.test(entry.name))
          .map(entry => entry.name).sort();
        for (const file of files.slice(0, -3)) fs.unlinkSync(path.join(directory, file));
      } catch (err) { console.error('Web log cleanup:', err.message); }
    }
  };
}
module.exports = { createLogger, localDate };
