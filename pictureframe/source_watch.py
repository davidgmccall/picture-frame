"""Detect settled changes independently of picture playback and workers."""
from configparser import ConfigParser, Error as ParserError
from importlib import metadata
import json
import logging
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess  # nosec B404
import time
from tkinter import TclError
from urllib.parse import unquote, urlsplit

from source_monitor import SourceMonitor
from envconfigparser import EnvConfigParser
from .configuration import ConfigurationError, FRAME_REQUIRED, load_config, messaging_recipients


from .web_assets import ASSET_DIRECTORIES, ASSET_SUFFIXES


ROOT_FILES = ('picture-frame.py', 'picturesDB5.py', 'picture-frame.ini', 'VERSION')
REQUIRED_APP_MODULES = ('pictureframe/display_presentation.py', 'pictureframe/photo_metadata.py',
                        'pictureframe/photo_queries.py', 'pictureframe/photo_scanner.py',
                        'pictureframe/deployment_filesystem.py', 'pictureframe/deployment_dependencies.py',
                        'pictureframe/deployment_backups.py')
PACKAGES = ('pictureframe', 'envconfigparser', 'openweather', 'tkdialogs', 'unbuflogger')
WEB_FILES = ('frame.js', 'frameweb.js', 'rolling-log.js', 'server-config.js',
             'frame.html', 'frame.css', 'package.json', 'package-lock.json')
INTERVAL_SECONDS = 5
SETTLE_SECONDS = 10
WARNING_INTERVAL_SECONDS = 60


def _local_editable_path(url_value):
    """Resolve only absolute, local file URLs from editable metadata."""
    url = urlsplit(url_value)
    if (url.scheme != 'file' or url.netloc not in ('', 'localhost')
            or not url.path.startswith('/') or url.query or url.fragment):
        raise ValueError('expected local editable file URL')
    path = unquote(url.path, errors='strict')
    if '\x00' in path:
        raise ValueError('invalid editable path')
    return Path(path).resolve()


def _editable_metadata_root(raw):
    if raw is None:
        return None
    info = json.loads(raw)
    if not isinstance(info, dict):
        raise ValueError('invalid direct URL metadata')
    directory = info.get('dir_info', {})
    if not isinstance(directory, dict):
        raise ValueError('invalid directory metadata')
    if directory.get('editable') is not True:
        return None
    return _local_editable_path(info['url'])


def editable_root(distribution):
    """Return a local PEP 610 editable checkout, never a wheel's install tree."""
    try:
        raw = metadata.distribution(distribution).read_text('direct_url.json')
        return _editable_metadata_root(raw)
    except metadata.PackageNotFoundError:
        return None
    except (OSError, RuntimeError, KeyError, TypeError, ValueError, AttributeError):
        logging.warning('Unable to read editable source metadata for %s', distribution)
        return None


class _ReadOnlyConfigParser(EnvConfigParser):
    # Validate using the existing typed interpolation without exporting settings.
    read = ConfigParser.read


def _validate_config(path):
    hostname = socket.gethostname()
    config = load_config(path.with_suffix('.py'), hostname, FRAME_REQUIRED,
                         parser_factory=_ReadOnlyConfigParser)
    section = config[hostname]
    messaging_recipients(section)
    # Startup reads even optional settings while exporting the environment.
    for key in section:
        section[key]


class SourceWatch:
    """Coordinate application, enabled web and editable dependency snapshots.

    A falsey web_dir means the host is display-only.
    """

    def __init__(self, root, project_root, logger, *, web_dir=None, clock=None, on_change=None):
        self.root = root
        self.logger = logger
        self.on_change = on_change
        self.clock = time.monotonic if clock is None else clock
        project = Path(project_root).resolve()
        options = dict(root_suffixes=(), exclude_names=('pushover_secrets.py',),
                       check_interval=INTERVAL_SECONDS,
                       settle_time=0, clock=self.clock)
        self.monitors = [('', SourceMonitor(project, extra_files=ROOT_FILES,
                          directories=dict.fromkeys(PACKAGES, '.py'), **options))]
        bundled = project / 'webserver'
        if web_dir and bundled.is_dir():
            self.monitors.append(('webserver', SourceMonitor(bundled.resolve(),
                                  extra_files=WEB_FILES,
                                  directories=dict.fromkeys(ASSET_DIRECTORIES, ASSET_SUFFIXES),
                                  **options)))
        if web_dir:
            deployed = Path(web_dir).resolve()
            if deployed != bundled.resolve():
                self.monitors.append(('deployed webserver', SourceMonitor(
                    deployed, extra_files=WEB_FILES, **options)))
        for name, files, directories in (
            ('dgm-pushover', ('pushover.py',), {}),
            ('dgm-source-monitor', (), {'source_monitor': '.py'}),
        ):
            checkout = editable_root(name)
            if checkout is not None:
                self.monitors.append((name, SourceMonitor(
                    checkout, extra_files=files, directories=directories, **options)))
        self.pending = set()
        self.last_change = None
        self.last_validation_warning = None
        self.job = None
        self.active = False

    def __enter__(self):
        self.active = True
        self.poll()
        return self

    def _scan_monitors(self):
        failed = False
        changed = []
        for label, monitor in self.monitors:
            try:
                result = monitor.poll()
            except OSError as exc:
                # Do not disclose configuration contents or exception details.
                self.logger.warning('Source monitor scan failed (%s); will retry',
                                    type(exc).__name__)
                failed = True
            else:
                changed.extend((label, name) for name in result)
        return failed, changed

    def _finish_settled_batch(self, now):
        """Return True when restart makes the watcher terminal."""
        names = ', '.join(sorted(f'{label}/{name}' if label else name
                                 for label, name in self.pending))
        if self.on_change is not None and not self._validate_changes():
            self.last_change = now
            return False
        self.pending.clear()
        if self.on_change is not None:
            # A restart is terminal for this watcher, even if exec fails.
            self.active = False
            self.logger.warning('Settled source changes; restarting: %s', names)
            self.on_change()
            return True
        self.logger.warning('Settled source changes (observation only): %s', names)
        return False

    def poll(self):
        self.job = None
        if not self.active:
            return
        failed, changed = self._scan_monitors()
        self.pending.update(changed)
        now = self.clock()
        if failed:
            self.last_change = None
        elif changed or self.last_change is None:
            self.last_change = now
        elif self.pending and now - self.last_change >= SETTLE_SECONDS:
            if self._finish_settled_batch(now):
                return
        self.job = self.root.after(INTERVAL_SECONDS * 1000, self.poll)

    def _warn_validation_failure(self, path, reason):
        """Log safe context immediately, then at most once per minute per repeated failure."""
        now = self.clock()
        previous = self.last_validation_warning
        if (previous is None or previous[:2] != (path, reason)
                or now - previous[2] >= WARNING_INTERVAL_SECONDS):
            self.logger.warning('Source restart deferred: %s (%s)', str(path), reason)
            self.last_validation_warning = (path, reason, now)

    @staticmethod
    def _optional_python_removal(path, name):
        return (path.suffix == '.py' and '/' in name and path.name != '__init__.py'
                and name not in REQUIRED_APP_MODULES)

    @staticmethod
    def _source_present(path, name, asset_root):
        """Validate source type and distinguish permitted removals from failures."""
        if asset_root is not None and not stat.S_ISDIR(asset_root.lstat().st_mode):
            raise ValueError('not a real asset directory')
        if path.resolve() != path:
            raise ValueError('symlink source')
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            # Individual assets and nested Python modules may be removed;
            # entry points, package initializers and top-level web files are required.
            if asset_root is not None:
                return False
            if not SourceWatch._optional_python_removal(path, name):
                raise
            return False
        if not stat.S_ISREG(mode):
            raise ValueError('not a regular file')
        return True

    def _validate_javascript(self, path):
        node = shutil.which('node')
        if node is None:
            self._warn_validation_failure(path, 'Node executable not found on PATH')
            return False
        # Syntax only, no shell, preload hooks or source output.
        env = dict(os.environ)
        env.pop('NODE_OPTIONS', None)
        subprocess.run([os.path.abspath(node), '--check', str(path)],  # nosec B603
                       cwd=path.parent, env=env, check=True, timeout=2,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True

    def _validate_source_content(self, path, asset):
        if path.suffix == '.py':
            compile(path.read_bytes(), str(path), 'exec', dont_inherit=True)
        elif path.suffix == '.ini':
            _validate_config(path)
        elif path.suffix == '.json':
            if not isinstance(json.loads(path.read_bytes()), dict):
                raise ValueError('expected JSON object')
        elif path.suffix == '.js':
            return self._validate_javascript(path)
        elif asset:
            # Binary assets need not decode as UTF-8. JSON is validated above.
            path.read_bytes()
        else:
            path.read_bytes().decode('utf-8')
        return True

    def _validate_changes(self):
        roots = {label: monitor.root for label, monitor in self.monitors}
        for label, name in sorted(self.pending, key=lambda item: (item[1].endswith('.js'), item)):
            path = roots[label] / name
            asset = label == 'webserver' and name.split('/')[0] in ASSET_DIRECTORIES
            try:
                asset_root = roots[label] / name.split('/')[0] if asset else None
                if not self._source_present(path, name, asset_root):
                    continue
                if not self._validate_source_content(path, asset):
                    return False
            except (OSError, ValueError, SyntaxError, RuntimeError, TypeError,
                    NameError, ArithmeticError, ConfigurationError, ParserError, subprocess.SubprocessError) as exc:
                # Configuration and parser errors can contain private values.
                self._warn_validation_failure(path, type(exc).__name__)
                return False
        return True

    def __exit__(self, exc_type, exc_value, traceback):
        self.active = False
        if self.job is not None:
            job, self.job = self.job, None
            try:
                self.root.after_cancel(job)
            except TclError:
                self.logger.warning('Unable to cancel source monitor callback')
