"""Exercise the real monitor with deterministic clocks and isolated files."""
from importlib import metadata
import json
import os
import shutil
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

    def rewrite_same_size(self, path, content):
        # A simulated poll clock does not advance filesystem timestamps. Make
        # same-size fixture edits observable even on coarse timestamp filesystems.
        before = path.stat()
        self.assertEqual(len(content), before.st_size)
        path.write_bytes(content)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 2_000_000_000))
        self.assertGreater(path.stat().st_mtime_ns, before.st_mtime_ns)

    def watch(self, web_dir=None, **kwargs):
        return SourceWatch(self.root, self.project, self.logger,
                           web_dir=web_dir, clock=lambda: self.now, **kwargs)

    def tick(self, watch, seconds=5):
        self.now += seconds
        watch.poll()

    @patch('pictureframe.source_watch.shutil.which', return_value=None)
    @patch('pictureframe.source_watch.subprocess.run')
    def test_display_only_restart_ignores_web_changes(self, node_check, find_node):
        self.write('picture-frame.py')
        script = self.write('frame.js', root=self.web)
        manifest = self.write('package.json', '{}', self.web)
        asset = self.write('icons/icon.svg', root=self.web)
        for web_dir in (None, ''):
            with self.subTest(web_dir=web_dir):
                restart = Mock()
                with self.watch(web_dir, on_change=restart) as watch:
                    self.assertEqual([label for label, _ in watch.monitors], [''])
                    script.write_text('const broken = ;')
                    manifest.write_text('invalid JSON')
                    asset.write_text('changed asset')
                    self.tick(watch)
                    self.tick(watch, 10)
                    restart.assert_not_called()
                    self.assertFalse(watch.pending)
                    self.write('picture-frame.py', 'def broken(', raw=True)
                    self.tick(watch)
                    self.tick(watch, 10)
                    restart.assert_not_called()
                    self.write('picture-frame.py', 'valid Python update')
                    self.tick(watch)
                    self.tick(watch, 10)
                    restart.assert_called_once_with()
                    self.assertFalse(watch.pending)
                script.write_text('// restored')
                manifest.write_text('{}')
                asset.write_text('restored asset')
        find_node.assert_not_called()
        node_check.assert_not_called()

    def test_missing_javascript_is_distinct_from_missing_node(self):
        script = self.write('frame.js', root=self.web)
        restart = Mock()
        with self.watch(self.web, on_change=restart) as watch:
            script.unlink()
            self.tick(watch)
            with patch('pictureframe.source_watch.shutil.which', return_value=None) as find_node:
                self.tick(watch, 10)
                find_node.assert_not_called()
            restart.assert_not_called()
            self.logger.warning.assert_called_once_with(
                'Source restart deferred: %s (%s)', str(script), 'FileNotFoundError')

    def test_enabled_external_web_directory_without_bundled_tree(self):
        self.web.rmdir()
        with self.watch(self.deployed) as watch:
            self.assertEqual([label for label, _ in watch.monitors],
                             ['', 'deployed webserver'])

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

    def test_runtime_assets_only_restart_after_settle(self):
        image = self.write('icons/nested/icon.png', root=self.web)
        image.write_bytes(b'\x89PNG\xff')
        ignored = ['favicon/favicon.xcf', 'icons/artwork/icon.psd',
                   'icons/.hidden/icon.png', 'icons/tests/icon.svg']
        for name in ignored:
            self.write(name, root=self.web)
        restart = Mock()
        with self.watch(self.deployed, on_change=restart) as watch:
            for name in ignored:
                self.write(name, 'changed artwork', self.web)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_not_called()
            self.rewrite_same_size(image, b'\x89PNG\xfe')
            self.tick(watch)
            self.write('favicon/manifest.json', '{"name":"frame"}', self.web, raw=True)
            self.tick(watch)
            self.tick(watch, 5)
            restart.assert_not_called()
            self.tick(watch, 5)
            restart.assert_called_once_with()
            self.logger.warning.assert_called_once_with(
                'Settled source changes; restarting: %s',
                'webserver/favicon/manifest.json, webserver/icons/nested/icon.png')

    def test_runtime_asset_removal_and_missing_root(self):
        image = self.write('icons/nested/icon.svg', root=self.web)
        restart = Mock()
        with self.watch(self.web, on_change=restart) as watch:
            image.unlink()
            image.parent.rmdir()
            (self.web / 'icons').rmdir()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_called_with(
                'Source restart deferred: %s (%s)', str(self.web / 'icons/nested/icon.svg'), 'FileNotFoundError')
            (self.web / 'icons').symlink_to(self.project, target_is_directory=True)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_called_with(
                'Source restart deferred: %s (%s)', str(self.web / 'icons/nested/icon.svg'), 'ValueError')
            (self.web / 'icons').unlink()
            (self.web / 'icons').mkdir()
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_invalid_asset_manifest_defers_restart(self):
        path = self.write('favicon/manifest.json', '{}', self.web, raw=True)
        restart = Mock()
        with self.watch(self.web, on_change=restart) as watch:
            self.rewrite_same_size(path, b'[]')
            self.tick(watch)
            self.assertEqual(watch.pending, {('webserver', 'favicon/manifest.json')})
            self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_called_with(
                'Source restart deferred: %s (%s)', str(self.web / 'favicon/manifest.json'), 'ValueError')
            path.write_text('{"name":"frame"}')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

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

    def test_scan_failure_and_validation_retry_keep_complete_batch(self):
        self.write('picture-frame.py')
        self.write('frame.css', 'body {}', self.deployed)
        restart = Mock()
        with self.watch(self.deployed, on_change=restart) as watch:
            self.write('picture-frame.py', 'changed application')
            self.write('frame.css', 'body {color: red}', self.deployed)
            with patch.object(watch.monitors[0][1], 'poll', side_effect=OSError('private data')):
                self.tick(watch)
            self.assertEqual(watch.pending, {('deployed webserver', 'frame.css')})
            self.assertIsNone(watch.last_change)
            self.tick(watch)
            pending = {('', 'picture-frame.py'), ('deployed webserver', 'frame.css')}
            self.assertEqual(watch.pending, pending)
            self.assertEqual(watch.last_change, self.now)
            with patch.object(watch, '_validate_changes', side_effect=[False, True]) as validate:
                self.tick(watch, 9)
                validate.assert_not_called()
                count = self.root.after.call_count
                self.tick(watch, 1)
                validate.assert_called_once_with()
                self.assertEqual(watch.pending, pending)
                self.assertEqual(watch.last_change, self.now)
                self.assertEqual(watch.job, 'job')
                self.assertEqual(self.root.after.call_count, count + 1)
                self.tick(watch, 9)
                validate.assert_called_once_with()
                restart.assert_not_called()
                count = self.root.after.call_count
                self.tick(watch, 1)
                self.assertEqual(validate.call_count, 2)
                restart.assert_called_once_with()
                self.assertFalse(watch.pending)
                self.assertFalse(watch.active)
                self.assertIsNone(watch.job)
                self.assertEqual(self.root.after.call_count, count)
            self.logger.warning.assert_called_with(
                'Settled source changes; restarting: %s',
                'deployed webserver/frame.css, picture-frame.py')

    @patch('pictureframe.source_watch.shutil.which', return_value='/test/node')
    @patch('pictureframe.source_watch.subprocess.run')
    def test_restart_once_after_settled_changes(self, node_check, find_node):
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
        find_node.assert_called_once_with('node')
        node_check.assert_called_once_with(
            ['/test/node', '--check', str(self.deployed / 'frameweb.js')],
            cwd=self.deployed, env={k: v for k, v in os.environ.items() if k != 'NODE_OPTIONS'},
            check=True, timeout=2, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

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

    @patch('pictureframe.source_watch.shutil.which', return_value='/test/node')
    @patch('pictureframe.source_watch.subprocess.run')
    def test_editable_dependencies_settle_with_application_and_web(self, node_check, find_node):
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
        find_node.assert_called_once_with('node')
        node_check.assert_called_once_with(
            ['/test/node', '--check', str(self.deployed / 'frameweb.js')],
            cwd=self.deployed, env={k: v for k, v in os.environ.items() if k != 'NODE_OPTIONS'},
            check=True, timeout=2, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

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
            self.logger.warning.assert_called_with('Source restart deferred: %s (%s)', str(push / 'pushover.py'), 'SyntaxError')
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
            self.logger.warning.assert_called_with('Source restart deferred: %s (%s)', str(self.project / 'picture-frame.ini'), 'ConfigurationError')
            before = dict(os.environ)
            self.write('picture-frame.ini', example + '\nSOURCE_WATCH_TEST = 12345\n', raw=True)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()
            self.assertEqual(dict(os.environ), before)

    @patch('pictureframe.source_watch.shutil.which', return_value='/test/node')
    @patch('pictureframe.source_watch.subprocess.run')
    def test_web_validation_retains_invalid_batch(self, node_check, find_node):
        self.write('frameweb.js', root=self.web)
        self.write('package.json', '{}', self.web)
        self.write('frame.css', 'body {}', self.web)
        restart = Mock()
        with self.watch(self.web, on_change=restart) as watch:
            self.write('frameweb.js', 'const broken = ;', self.web, raw=True)
            node_check.side_effect = subprocess.CalledProcessError(1, 'node')
            self.write('frame.css', 'body { color: red; }', self.web)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_called_with(
                'Source restart deferred: %s (%s)', str(self.web / 'frameweb.js'), 'CalledProcessError')
            node_check.assert_called_once()
            node_check.side_effect = None
            self.write('frameweb.js', 'valid script replacement', self.web)
            self.rewrite_same_size(self.web / 'package.json', b'[]')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_called_with('Source restart deferred: %s (%s)', str(self.web / 'package.json'), 'ValueError')
            self.write('package.json', '{"name":"frame"}', self.web)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()
        self.assertEqual(find_node.call_count, node_check.call_count)
        self.assertGreaterEqual(node_check.call_count, 2)

    @patch('pictureframe.source_watch.shutil.which', return_value='/test/node')
    @patch('pictureframe.source_watch.subprocess.run')
    def test_text_validation_precedes_node_and_preserves_pending(self, node_check, find_node):
        script = self.write('frame.js', root=self.web)
        css = self.write('frame.css', 'body {}', self.web)
        restart = Mock()
        with self.watch(self.web, on_change=restart) as watch:
            script.write_text('const valid = 1;')
            css.write_bytes(b'\xff')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            find_node.assert_not_called()
            node_check.assert_not_called()
            self.assertEqual(watch.pending, {('webserver', 'frame.js'),
                                             ('webserver', 'frame.css')})
            self.logger.warning.assert_called_once_with(
                'Source restart deferred: %s (%s)', str(css), 'UnicodeDecodeError')
            css.write_text('body { color: red; }')
            self.tick(watch)
            with patch.dict(os.environ, {'NODE_OPTIONS': '--require private-hook'}):
                self.tick(watch, 10)
                self.assertEqual(os.environ['NODE_OPTIONS'], '--require private-hook')
                expected_env = {k: v for k, v in os.environ.items() if k != 'NODE_OPTIONS'}
                node_check.assert_called_once_with(
                    ['/test/node', '--check', str(script)], cwd=self.web,
                    env=expected_env, check=True, timeout=2,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            find_node.assert_called_once_with('node')
            restart.assert_called_once_with()
            self.assertFalse(watch.pending)

    def test_optional_removals_do_not_bypass_required_file_validation(self):
        module = self.write('pictureframe/obsolete.py')
        asset = self.write('icons/obsolete.svg', root=self.web)
        required = self.write('picturesDB5.py')
        restart = Mock()
        with self.watch(self.web, on_change=restart) as watch:
            module.unlink()
            asset.unlink()
            required.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.assertEqual(watch.pending, {('', 'pictureframe/obsolete.py'),
                                             ('', 'picturesDB5.py'),
                                             ('webserver', 'icons/obsolete.svg')})
            self.logger.warning.assert_called_once_with(
                'Source restart deferred: %s (%s)', str(required), 'FileNotFoundError')
            self.write('picturesDB5.py', 'restored database entry point')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()
            self.assertFalse(watch.pending)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is not installed')
    def test_real_node_syntax_validation(self):
        # Retain genuine Node syntax validation separately from portable unit tests.
        self.write('frameweb.js', root=self.web)
        restart = Mock()
        with self.watch(self.web, on_change=restart) as watch:
            self.write('frameweb.js', 'const broken = ;', self.web, raw=True)
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.logger.warning.assert_called_with(
                'Source restart deferred: %s (%s)', str(self.web / 'frameweb.js'), 'CalledProcessError')
            self.rewrite_same_size(self.web / 'frameweb.js', b'const valid = 1;')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    @patch('pictureframe.source_watch.shutil.which', return_value='/test/node')
    @patch('pictureframe.source_watch.subprocess.run')
    def test_unavailable_node_and_read_errors_defer_restart(self, node_check, find_node):
        self.write('frameweb.js', root=self.web)
        restart = Mock()
        with self.watch(self.web, on_change=restart) as watch:
            self.write('frameweb.js', 'changed script', self.web)
            self.tick(watch)
            find_node.return_value = None
            self.tick(watch, 10)
            restart.assert_not_called()
            node_check.assert_not_called()
            self.logger.warning.assert_called_with(
                'Source restart deferred: %s (%s)', str(self.web / 'frameweb.js'), 'Node executable not found on PATH')
            self.tick(watch, 10)
            self.logger.warning.assert_called_once()
            self.tick(watch, 50)
            self.assertEqual(self.logger.warning.call_count, 2)
            find_node.return_value = '/test/node'
            node_check.side_effect = subprocess.TimeoutExpired('node', 2)
            self.tick(watch, 10)
            restart.assert_not_called()
            node_check.assert_called_once()
            self.logger.warning.assert_called_with(
                'Source restart deferred: %s (%s)', str(self.web / 'frameweb.js'), 'TimeoutExpired')
            node_check.side_effect = None
            self.tick(watch, 10)
            restart.assert_called_once_with()
            self.assertEqual(node_check.call_count, 2)
            self.assertEqual(find_node.call_count, 5)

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
            self.logger.warning.assert_called_with('Source restart deferred: %s (%s)', str(self.project / 'picture-frame.py'), 'OSError')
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

    def test_required_presentation_module_removal_blocks_restart(self):
        path = self.write('pictureframe/display_presentation.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            path.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.write('pictureframe/display_presentation.py', 'restored module')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_required_metadata_module_removal_blocks_restart(self):
        path = self.write('pictureframe/photo_metadata.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            path.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.write('pictureframe/photo_metadata.py', 'restored module')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_required_query_module_removal_blocks_restart(self):
        path = self.write('pictureframe/photo_queries.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            path.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.write('pictureframe/photo_queries.py', 'restored module')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_required_scanner_module_removal_blocks_restart(self):
        path = self.write('pictureframe/photo_scanner.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            path.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.write('pictureframe/photo_scanner.py', 'restored module')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_required_deployment_filesystem_module_removal_blocks_restart(self):
        path = self.write('pictureframe/deployment_filesystem.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            path.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.write('pictureframe/deployment_filesystem.py', 'restored module')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_required_deployment_dependencies_module_removal_blocks_restart(self):
        path = self.write('pictureframe/deployment_dependencies.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            path.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.write('pictureframe/deployment_dependencies.py', 'restored module')
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_called_once_with()

    def test_required_deployment_backups_module_removal_blocks_restart(self):
        path = self.write('pictureframe/deployment_backups.py')
        restart = Mock()
        with self.watch(on_change=restart) as watch:
            path.unlink()
            self.tick(watch)
            self.tick(watch, 10)
            restart.assert_not_called()
            self.write('pictureframe/deployment_backups.py', 'restored module')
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

    def test_editable_flag_and_resolution_failure_boundaries(self):
        with patch('pictureframe.source_watch.metadata.distribution') as dist:
            for flag in (1, 'true', None, [], {}):
                with self.subTest(flag=flag), patch('pictureframe.source_watch.logging.warning') as warning:
                    # Non-Boolean truthy flags must not trigger URL parsing or warnings.
                    dist.return_value.read_text.return_value = json.dumps({
                        'dir_info': {'editable': flag}})
                    self.assertIsNone(editable_root('dgm-pushover'))
                    warning.assert_not_called()
            dist.return_value.read_text.return_value = json.dumps({
                'url': 'file:///tmp/private-checkout', 'dir_info': {'editable': True}})
            with patch('pictureframe.source_watch.Path.resolve', side_effect=RuntimeError('private path')):
                with self.assertLogs(level='WARNING') as logs:
                    self.assertIsNone(editable_root('dgm-pushover'))
                self.assertEqual(logs.output, [
                    'WARNING:root:Unable to read editable source metadata for dgm-pushover'])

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
