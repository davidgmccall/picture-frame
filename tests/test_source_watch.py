"""Exercise the real monitor with deterministic clocks and isolated files."""
from importlib import metadata
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import TclError
import unittest
from unittest.mock import Mock, patch

from pictureframe.source_watch import SourceWatch, ROOT_FILES, PACKAGES, WEB_FILES, editable_root


class SourceWatchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name) / 'project'
        self.project.mkdir()
        self.web = self.project / 'webserver'
        self.web.mkdir()
        self.deployed = self.project.parent / 'deployment'
        self.deployed.mkdir()
        self.root = Mock()
        self.root.after.return_value = 'job'
        self.logger = Mock()
        self.now = 0
        discovery = patch('pictureframe.source_watch.editable_root', return_value=None)
        self.discovery = discovery.start()
        self.addCleanup(discovery.stop)

    def write(self, name, value='original', root=None, *, raw=False):
        path = (self.project if root is None else root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not raw and path.suffix in ('.py', '.js'):
            value = ('# ' if path.suffix == '.py' else '// ') + value
        path.write_text(value)
        return path

    def watch(self, web_dir=None, **kwargs):
        return SourceWatch(self.root, self.project, self.logger,
                           web_dir=web_dir, clock=lambda: self.now, **kwargs)

    def tick(self, watch, seconds=5):
        self.now += seconds
        watch.poll()

    def test_real_scope_and_settled_batch(self):
        names = list(ROOT_FILES) + [f'{package}/nested/runtime.py' for package in PACKAGES]
        for name in names:
            self.write(name)
        for name in WEB_FILES:
            self.write(name, root=self.web)
        ignored = ['check_dependencies.py', 'picturesDB5.ini', 'private.py',
                   'picture-frame.ini.bak', 'photos/picture.py', 'tests/test_frame.py',
                   'pictureframe/__pycache__/runtime.py', 'pictureframe/tests/test.py',
                   'pictureframe/.hidden.py', 'pictureframe/runtime.db',
                   'pictureframe/pushover_secrets.py',
                   'webserver/node_modules/package.json', 'webserver/cur.png',
                   'webserver/other.js', 'webserver/tests/test.js', 'webserver/webserver.log']
        for name in ignored:
            self.write(name)
        (self.project / 'pictureframe' / 'link.py').symlink_to(self.project / 'private.py')
        with self.watch(self.web) as watch:
            self.assertEqual(len(watch.monitors), 2)
            self.root.after.assert_called_once_with(5000, watch.poll)
            for name in ignored:
                self.write(name, 'updated ignored content')
            self.tick(watch)
            for name in names:
                self.write(name, 'updated source content')
            for name in WEB_FILES:
                self.write(name, 'updated web content', self.web)
            self.tick(watch)
            self.tick(watch)
            self.logger.warning.assert_not_called()
            self.tick(watch)
            expected = sorted(names + [f'webserver/{name}' for name in WEB_FILES])
            self.logger.warning.assert_called_once_with(
                'Settled source changes (observation only): %s', ', '.join(expected))
            self.tick(watch)
            self.assertEqual(self.logger.warning.call_count, 1)
        self.root.after_cancel.assert_called_once_with('job')
        count = self.root.after.call_count
        watch.poll()
        self.assertEqual(self.root.after.call_count, count)

    def test_cross_root_settle_and_deployed_scope(self):
        self.write('picture-frame.py')
        self.write('frameweb.js', root=self.deployed)
        self.write('unrelated.js', root=self.deployed)
        with self.watch(self.deployed) as watch:
            self.assertEqual(len(watch.monitors), 3)
            self.write('picture-frame.py', 'first changed content')
            self.tick(watch)
            self.write('frameweb.js', 'second changed content', self.deployed)
            self.write('unrelated.js', 'ignored changed content', self.deployed)
            self.tick(watch)
            self.tick(watch)
            self.logger.warning.assert_not_called()
            self.tick(watch)
            self.logger.warning.assert_called_once_with(
                'Settled source changes (observation only): %s',
                'deployed webserver/frameweb.js, picture-frame.py')

    def test_add_remove_and_observed_transient_change(self):
        path = self.write('pictureframe/old.py')
        with self.watch() as watch:
            path.unlink()
            transient = self.write('pictureframe/new.py')
            self.tick(watch)
            transient.unlink()
            self.tick(watch)
            self.tick(watch)
            self.logger.warning.assert_not_called()
            self.tick(watch)
            self.logger.warning.assert_called_once_with(
                'Settled source changes (observation only): %s',
                'pictureframe/new.py, pictureframe/old.py')

    def test_scan_failure_retains_pending_until_recovery(self):
        self.write('picture-frame.py')
        with self.watch(self.deployed) as watch:
            self.write('picture-frame.py', 'updated content')
            self.tick(watch)
            with patch.object(watch.monitors[-1][1], 'poll', side_effect=OSError('private data')):
                self.tick(watch)
                self.tick(watch)
            self.assertEqual(self.logger.warning.call_count, 2)
            self.logger.warning.assert_called_with('Source monitor scan failed (%s); will retry', 'OSError')
            self.tick(watch)
            self.tick(watch)
            self.assertEqual(self.logger.warning.call_count, 2)
            self.tick(watch)
            self.logger.warning.assert_called_with('Settled source changes (observation only): %s', 'picture-frame.py')

    def test_restart_once_after_settled_changes(self):
        self.write('picture-frame.py')
        self.write('frameweb.js', root=self.deployed)
        restart = Mock()
        with self.watch(self.deployed, on_change=restart) as watch:
            self.write('picture-frame.py', 'first changed content')
            self.tick(watch)
            self.write('frameweb.js', 'second changed content', self.deployed)
            self.tick(watch)
            self.tick(watch)
            restart.assert_not_called()
            count = self.root.after.call_count
            self.tick(watch)
            restart.assert_called_once_with()
            self.logger.warning.assert_called_once_with(
                'Settled source changes; restarting: %s',
                'deployed webserver/frameweb.js, picture-frame.py')
            self.assertFalse(watch.active)
            self.assertIsNone(watch.job)
            self.assertFalse(watch.pending)
            self.tick(watch)
            restart.assert_called_once_with()
            self.assertEqual(self.root.after.call_count, count)
        self.root.after_cancel.assert_not_called()

    def test_restart_callback_error_does_not_retry(self):
        self.write('picture-frame.py')
        restart = Mock(side_effect=RuntimeError('restart failed'))
        with self.watch(on_change=restart) as watch:
            self.write('picture-frame.py', 'changed content')
            self.tick(watch)
            self.tick(watch)
            with self.assertRaises(RuntimeError):
                self.tick(watch)
            self.tick(watch)
            restart.assert_called_once_with()
            self.assertFalse(watch.active)
            self.assertIsNone(watch.job)

    def test_no_web_root_and_cancel_failure(self):
        self.web.rmdir()
        self.root.after_cancel.side_effect = TclError('already destroyed')
        with self.assertRaises(RuntimeError):
            with SourceWatch(self.root, self.project, self.logger) as watch:
                self.assertEqual(len(watch.monitors), 1)
                raise RuntimeError('mainloop failure')
        self.logger.warning.assert_called_once_with('Unable to cancel source monitor callback')
        self.assertFalse(watch.active)
        self.assertIsNone(watch.job)

    def configure_editable(self):
        roots = {'dgm-pushover': self.project.parent / 'pushover checkout',
                 'dgm-source-monitor': self.project.parent / 'monitor checkout'}
        for root in roots.values():
            root.mkdir()
        self.discovery.side_effect = roots.get
        return roots

    def test_editable_dependencies_settle_with_application_and_web(self):
        roots = self.configure_editable()
        push = roots['dgm-pushover']
        monitor = roots['dgm-source-monitor']
        self.write('pushover.py', root=push)
        self.write('source_monitor/monitor.py', root=monitor)
        self.write('picture-frame.py')
        self.write('frameweb.js', root=self.deployed)
        restart = Mock()
        with self.watch(self.deployed, on_change=restart) as watch:
            self.assertEqual(len(watch.monitors), 5)
            self.write('picture-frame.py', 'changed application')
            self.tick(watch)
            self.write('frameweb.js', 'changed deployed web', self.deployed)
            self.tick(watch)
            self.write('pushover.py', 'changed dependency', push)
            self.tick(watch)
            self.write('source_monitor/monitor.py', 'changed monitor', monitor)
            self.tick(watch)
            for name, root in [('pushover_secrets.py', push), ('unrelated.py', push),
                               ('outside.py', monitor), ('source_monitor/pushover_secrets.py', monitor),
                               ('source_monitor/tests/test.py', monitor),
                               ('source_monitor/__pycache__/ignored.py', monitor)]:
                self.write(name, 'ignored contents', root)
            self.tick(watch)
            restart.assert_not_called()
            self.tick(watch)
            restart.assert_called_once_with()
            self.logger.warning.assert_called_once_with(
                'Settled source changes; restarting: %s',
                'deployed webserver/frameweb.js, dgm-pushover/pushover.py, '
                'dgm-source-monitor/source_monitor/monitor.py, picture-frame.py')
            self.tick(watch)
            restart.assert_called_once_with()

    def test_editable_scan_failure_defers_restart(self):
        roots = self.configure_editable()
        self.write('pushover.py', root=roots['dgm-pushover'])
        self.write('picture-frame.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            self.write('picture-frame.py', 'changed contents')
            self.tick(watch)
            with patch.object(watch.monitors[-1][1], 'poll', side_effect=OSError('private details')):
                self.tick(watch)
                self.tick(watch)
            restart.assert_not_called()
            self.tick(watch)
            self.tick(watch)
            restart.assert_not_called()
            self.tick(watch)
            restart.assert_called_once_with()
            self.logger.warning.assert_called_with(
                'Settled source changes; restarting: %s', 'picture-frame.py')

    def test_invalid_python_retains_batch_until_corrected(self):
        roots = self.configure_editable()
        push = roots['dgm-pushover']
        self.write('pushover.py', root=push)
        self.write('picture-frame.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            self.write('picture-frame.py', 'changed application')
            self.write('pushover.py', 'def broken(', push, raw=True)
            self.tick(watch, 5)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.assertEqual(len(watch.pending), 2)
            self.logger.warning.assert_called_with('Source restart deferred: %s (%s)', 'pushover.py', 'SyntaxError')
            self.write('pushover.py', 'corrected dependency content', push)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()
            self.assertFalse(watch.pending)

    def test_invalid_configuration_retains_batch_and_environment(self):
        example = (Path(__file__).resolve().parents[1] / 'picture-frame.ini.example').read_text()
        self.write('picture-frame.ini', example, raw=True)
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            self.write('picture-frame.ini', example.replace('NEW_IMAGE_STEPS = 200', 'NEW_IMAGE_STEPS = -1'), raw=True)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_called_with('Source restart deferred: %s (%s)', 'picture-frame.ini', 'ConfigurationError')
            before = dict(os.environ)
            self.write('picture-frame.ini', example + '\nSOURCE_WATCH_TEST = 12345\n', raw=True)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()
            self.assertEqual(dict(os.environ), before)

    def test_web_validation_retains_invalid_batch(self):
        self.write('frameweb.js', root=self.web)
        self.write('package.json', '{}', self.web)
        self.write('frame.css', 'body {}', self.web)
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            self.write('frameweb.js', 'const broken = ;', self.web, raw=True)
            self.write('frame.css', 'body { color: red; }', self.web)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.write('frameweb.js', 'valid script replacement', self.web)
            self.write('package.json', '[]', self.web)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_called_with('Source restart deferred: %s (%s)', 'package.json', 'ValueError')
            self.write('package.json', '{"name":"frame"}', self.web)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_unavailable_node_and_read_errors_defer_restart(self):
        self.write('frameweb.js', root=self.web)
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            self.write('frameweb.js', 'changed script', self.web)
            self.tick(watch)
            with patch('pictureframe.source_watch.shutil.which', return_value=None):
                self.tick(watch, 10)
            restart.assert_not_called()
            with patch('pictureframe.source_watch.subprocess.run', side_effect=subprocess.TimeoutExpired('node', 2)):
                self.tick(watch, 10)
            restart.assert_not_called()
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_required_file_missing_symlink_and_fifo(self):
        entry = self.write('picture-frame.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            entry.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            target = self.write('unrelated.py', 'valid but outside scope')
            entry.symlink_to(target)
            self.tick(watch, 10)
            restart.assert_not_called()
            entry.unlink()
            os.mkfifo(entry)
            self.tick(watch, 10)
            restart.assert_not_called()
            entry.unlink()
            self.write('picture-frame.py', 'restored source')
            self.tick(watch)
            with patch.object(Path, 'read_bytes', side_effect=OSError('private error contents')):
                self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_called_with('Source restart deferred: %s (%s)', 'picture-frame.py', 'OSError')
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_optional_nested_python_removal_allowed(self):
        path = self.write('pictureframe/obsolete.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            path.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_required_package_initializer_removal_blocks_restart(self):
        path = self.write('pictureframe/__init__.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            path.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.write('pictureframe/__init__.py', 'restored initializer')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_exit_without_pending_job(self):
        watch = self.watch()
        watch.__exit__(None, None, None)
        self.root.after_cancel.assert_not_called()


class LiveRestartTests(unittest.TestCase):
    def test_real_exec_replaces_process_after_cleanup(self):
        """Use the production restart path in a disposable headless child."""
        project = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            marker = root / 'worker-stopped'
            replacement = root / 'replacement.py'
            replacement.write_text(
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "try:\n"
                "    os.waitpid(int(Path(sys.argv[1] + '-server').read_text()), os.WNOHANG)\n"
                "except ChildProcessError:\n"
                "    pass\n"
                "else:\n"
                "    raise RuntimeError('server not reaped')\n"
                "print(json.dumps([os.getpid(), sys.argv[1:], "
                "Path(sys.argv[1]).read_text()]))\n")
            code = """
import sys, threading, subprocess
from pathlib import Path
from unittest.mock import Mock
from test_support import make_display
m, d = make_display()
marker, replacement = map(Path, sys.argv[1:])
d.threadQuit = False
d.workerStopEvent = threading.Event()
d.imageThreadEvent = threading.Event()
d.root, d.job = Mock(), None
m.START_WEBSERVER = False
m.push_notifications.push_message = Mock()
m.picturesDB5.join_import_workers = Mock(return_value=True)
m.__file__ = str(replacement)
def work():
    d.workerStopEvent.wait(5)
    marker.write_text('cleaned')
d.imageThread = m.application_lifecycle.start_worker('restart-test', work)
d.webServerProcess = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
Path(str(marker) + '-server').write_text(str(d.webServerProcess.pid))
sys.argv = ['picture-frame.py', str(marker), '--nopushover', '--no-auto-restart']
try:
    d.restart()
finally:
    m.application_lifecycle.terminate_server(d.webServerProcess)
raise SystemExit('exec did not replace process')
"""
            env = dict(os.environ)
            env['PYTHONPATH'] = os.pathsep.join([str(project), str(project / 'tests'),
                                                 env.get('PYTHONPATH', '')])
            with subprocess.Popen([sys.executable, '-c', code, str(marker), str(replacement)],
                                  cwd=root, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) as child:
                try:
                    stdout, stderr = child.communicate(timeout=15)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.communicate()
                self.assertEqual(child.returncode, 0, stderr)
                self.assertEqual(json.loads(stdout), [child.pid,
                    [str(marker), '--nopushover', '--no-auto-restart'], 'cleaned'])


class EditableRootTests(unittest.TestCase):
    def test_local_editable_checkout(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'with spaces'
            root.mkdir()
            for url in (root.as_uri(), 'file://localhost' + root.as_uri()[7:]):
                with self.subTest(url=url), patch('pictureframe.source_watch.metadata.distribution') as dist:
                    dist.return_value.read_text.return_value = json.dumps({
                        'url': url, 'dir_info': {'editable': True}})
                    self.assertEqual(editable_root('dgm-pushover'), root.resolve())
                    dist.assert_called_once_with('dgm-pushover')
                    dist.return_value.read_text.assert_called_once_with('direct_url.json')

    def test_missing_and_noneditable_metadata(self):
        with patch('pictureframe.source_watch.metadata.distribution', side_effect=metadata.PackageNotFoundError):
            self.assertIsNone(editable_root('dgm-pushover'))
        for raw in (None, '{}', '{"url": "file:///tmp/test", "dir_info": {"editable": false}}',
                    '{"url": "https://example.invalid/package.whl", "archive_info": {}}'):
            with self.subTest(raw=raw), patch('pictureframe.source_watch.metadata.distribution') as dist:
                dist.return_value.read_text.return_value = raw
                self.assertIsNone(editable_root('dgm-pushover'))

    def test_malformed_metadata_does_not_monitor_arbitrary_paths(self):
        bad = ['[]', '{"dir_info": []}', 'invalid json', '{"dir_info": {"editable": true}}']
        for url in ('https://example.invalid/checkout', 'file://remote/tmp/checkout',
                    'file:relative', 'file:///tmp/checkout?query', 'file:///tmp/checkout#fragment',
                    'file:///tmp/%00', 'file:///tmp/%FF', 123):
            bad.append(json.dumps({'dir_info': {'editable': True}, 'url': url}))
        for raw in bad:
            with self.subTest(raw=raw), patch('pictureframe.source_watch.metadata.distribution') as dist:
                dist.return_value.read_text.return_value = raw
                with self.assertLogs(level='WARNING'):
                    self.assertIsNone(editable_root('dgm-source-monitor'))
        with patch('pictureframe.source_watch.metadata.distribution', side_effect=OSError('unreadable')):
            with self.assertLogs(level='WARNING'):
                self.assertIsNone(editable_root('dgm-source-monitor'))
