"""Exercise the standalone deployer in disposable directories, including failures."""
import contextlib
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

from pictureframe import deployment_filesystem as filesystem
from pictureframe import deployment_dependencies as dependencies
from pictureframe import deployment_backups as backups_module

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'deploy-webserver.py'
SPEC = importlib.util.spec_from_file_location('deployment_helper', SCRIPT)
d = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(d)


class DeploymentHelperTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'source'
        self.dest = self.root / 'destination'
        self.home = self.root / 'home'
        for path in (self.source, self.dest, self.home):
            path.mkdir()
        env = patch.dict(os.environ, {'HOME': str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        output = contextlib.redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        for name in d.FILES:
            if name != 'index.html':
                (self.source / name).write_text('fixture ' + name)
        for name in (*d.ASSETS, 'node_modules'):
            (self.source / name).mkdir()
        (self.source / 'icons' / 'a.svg').write_text('asset')
        self.state = self.home / '.local/state/picture-frame'
        key = hashlib.sha256(os.fsencode(self.dest)).hexdigest()
        self.manifest = self.state / f'web-manifest-{key}.json'
        self.pending = self.state / f'web-pending-{key}.json'
        self.blobs = self.root / 'blobs'
        self.blobs.mkdir()
        self.stage = self.root / 'stage'
        self.stage.mkdir()

    @staticmethod
    def fake_install(source, staging, key):
        root = staging / 'node_modules'
        root.mkdir()
        (root / 'fixture.js').write_text('dependency')
        d.write_json(root / dependencies.DEPENDENCY_MARKER, key)
        return root

    def invoke(self, mode='--apply', argument=None):
        # The shell integration suite independently runs the real Node preflight.
        with patch.object(d, 'validate_source', return_value='fixture node'), \
                patch.object(d, 'install_dependencies', side_effect=self.fake_install), \
                patch.object(d, 'validate_dependencies'):
            d.main(mode, self.dest, str(argument or self.source))

    def backup(self):
        return next(self.state.glob('web-files.*'))

    def error(self, message, func, *args):
        with self.assertRaisesRegex(d.DeploymentError, message):
            func(*args)

    def test_apply_update_rollback_and_adopt(self):
        self.invoke('--dry-run')
        self.assertFalse(self.state.exists())
        self.invoke()
        first = self.backup()
        self.assertEqual({k: v for k, v in d.snapshot(self.dest).items() if k != 'node_modules'}, d.desired(self.source)[0])
        self.invoke()
        self.assertEqual(list(self.state.glob('web-files.*')), [first])
        previous = d.read_json(self.manifest)
        self.manifest.unlink()
        self.error('Refusing to overwrite unmanaged', self.invoke)
        d.write_json(self.manifest, previous)
        self.assertEqual(d.read_json(self.manifest), d.snapshot(self.dest))
        (self.source / 'frame.js').write_text('changed')
        self.invoke()
        second = next(p for p in self.state.glob('web-files.*') if p != first)
        self.error('Manifest changed', self.invoke, '--rollback', first)
        self.invoke('--rollback', second)
        self.assertEqual((self.dest / 'frame.js').read_text(), 'fixture frame.js')
        self.invoke('--rollback', first)
        self.assertEqual(d.snapshot(self.dest), {})

    def test_source_and_destination_inventory(self):
        (self.source / 'icons/.hidden').write_text('hidden')
        (self.source / 'icons/design.xcf').write_text('artwork')
        (self.source / 'icons/empty').mkdir()
        (self.source / 'icons/tests').mkdir()
        (self.source / 'icons/nested').mkdir()
        (self.source / 'icons/nested/b.png').write_bytes(b'png')
        with patch.object(filesystem, 'file_fingerprint', wraps=filesystem.file_fingerprint) as fingerprint:
            target, origins = d.desired(self.source)
        self.assertEqual(target['frame.html'], target['index.html'])
        self.assertEqual(origins['frame.html'], origins['index.html'])
        self.assertEqual([call.args[0] for call in fingerprint.call_args_list].count(self.source / 'frame.html'), 1)
        self.assertIn('icons/nested/b.png', origins)
        self.assertNotIn('icons/empty', target)
        (self.source / 'icons/foreign.svg').symlink_to('a.svg')
        self.error('Unsafe asset source', d.desired, self.source)
        (self.source / 'icons/foreign.svg').unlink()
        (self.source / 'frame.js').unlink()
        self.error('Expected regular source', d.desired, self.source)
        (self.source / 'frame.js').write_text('js')
        (self.source / 'favicon').rmdir()
        self.error('Expected real asset', d.desired, self.source)
        path = self.dest / 'frame.js'
        os.mkfifo(path)
        self.error('Unexpected special file', d.entry, path)
        self.error('Not a regular file', filesystem.digest, path)
        self.error('Not a regular file', d.save_blob, path, ['file', 'a'*64], self.blobs)
        path.unlink()
        path.write_text('x')
        self.assertIsNone(d.entry(path / 'nested'))
        self.assertIsNone(d.entry(self.dest / 'missing'))
        (self.dest / 'node_modules').mkdir()
        (self.dest / 'node_modules/unmanaged').write_text('keep')
        self.assertNotIn('node_modules/unmanaged', d.snapshot(self.dest))

    def test_validate_maps(self):
        digest = 'a' * 64
        good = {'icons': ['dir'], 'icons/a.svg': ['file', digest], 'frame.js': ['link', 'x']}
        self.assertEqual(d.validate_map(good), good)
        for invalid in (None, []):
            self.error('Invalid snapshot', d.validate_map, invalid)
        for name in ('/frame.js', 'icons//x', 'icons/../x', '.', 'unknown', 'frame.js/x'):
            self.error('Invalid managed path', d.validate_map, {name: ['dir']})
        for state in ('dir', [], ['bad', 'x'], ['link', 1]):
            self.error('Invalid state', d.validate_map, {'frame.js': state})
        for value in ('short', 'g'*64):
            self.error('Invalid file digest', d.validate_map, {'frame.js': ['file', value]})
        self.error('Invalid parent', d.validate_map, {'icons/a.svg': ['file', digest]})

    def test_metadata_and_backup_validation(self):
        self.error('Invalid metadata', d.read_json, self.manifest)
        self.error('Invalid backup directory', d.load_backup, self.root / 'missing', self.dest)
        self.error('Not a copy-deployment', d.load_backup, self.root, self.dest)
        self.invoke()
        backup = self.backup()
        self.error('Backup belongs', d.load_backup, backup, self.source)
        meta = d.load_backup(backup, self.dest)
        value = meta['after']['frame.js']
        (backup / 'blobs' / value[1]).write_text('damaged')
        self.error('Missing or damaged', d.load_backup, backup, self.dest)
        path = self.source / 'frame.js'
        self.error('File changed', d.save_blob, path, ['file', 'b'*64], self.blobs)
        alias = self.root / 'alias'
        alias.symlink_to(self.manifest)
        self.error('Invalid metadata', d.read_json, alias)

    def test_private_state_and_backup_boundaries(self):
        self.state.mkdir(parents=True, mode=0o700)
        for path in (self.manifest, self.pending):
            path.symlink_to(self.root / 'missing')
            for mode in ('--dry-run', '--apply', '--list-backups'):
                self.error('Invalid metadata', self.invoke, mode)
            self.assertTrue(path.is_symlink())
            path.unlink()
        self.state.chmod(0o755)
        self.error('Unsafe deployment state directory', self.invoke)
        self.state.chmod(0o700)
        self.state.rmdir()
        self.state.symlink_to(self.source)
        self.error('Unsafe deployment state directory', self.invoke, '--dry-run')
        self.state.unlink()
        self.invoke()
        backup = self.backup()
        blobs = backup / 'blobs'
        relocated = self.root / 'relocated-blobs'
        blobs.rename(relocated)
        blobs.symlink_to(relocated)
        self.error('Invalid backup blobs directory', self.invoke, '--rollback', backup)
        self.assertFalse(self.pending.exists())
        blobs.unlink()
        relocated.rename(blobs)
        self.invoke('--rollback', backup)

    def test_pending_recovery_and_staging(self):
        with patch.object(d, 'finish', side_effect=OSError('interrupted')):
            with self.assertRaisesRegex(OSError, 'interrupted'):
                self.invoke()
        backup = self.backup()
        self.error('Interrupted transaction pending', self.invoke, '--dry-run')
        self.error('Finish or roll back', self.invoke, '--rollback', self.source)
        d.write_json(self.pending, {'backup': str(backup), 'direction': 'invalid'})
        self.error('Invalid pending operation', self.invoke)
        d.write_json(self.pending, {'backup': str(backup), 'direction': 'apply'})
        stage = self.dest / ('.picture-frame-stage-' + backup.name)
        stage.symlink_to(self.source)
        self.error('Unsafe staging directory', self.invoke)
        stage.unlink()
        stage.mkdir()
        (stage / 'unknown').write_text('preserve')
        self.error('Unexpected staging contents', self.invoke)
        (stage / 'unknown').unlink()
        (stage / 'entry').symlink_to('old')
        self.invoke()
        self.assertFalse(stage.exists())
        self.assertFalse(self.pending.exists())
        self.invoke('--rollback', backup)
        self.assertFalse(self.pending.exists())

    def test_transition_guards(self):
        value = ['file', 'a'*64]
        self.error('Unexpected change', d.compatible, {'frame.js': value}, {}, {})
        d.compatible({}, {'icons': ['dir']}, {'icons': ['link', 'x']})
        self.error('Unsafe destination parent', d.replace_entry, self.dest, 'icons/a.svg', value, None, self.blobs, self.stage)
        path = self.dest / 'frame.js'
        path.write_text('late')
        self.error('Destination changed', d.replace_entry, self.dest, 'frame.js', ['link', 'x'], None, self.blobs, self.stage)
        before = d.entry(path)
        with patch.object(filesystem, 'entry', side_effect=[before, None]):
            self.error('Destination changed', d.replace_entry, self.dest, 'frame.js', ['link', 'x'], before, self.blobs, self.stage)
        path.unlink()
        with patch.object(d, 'snapshot', side_effect=[{}, {'frame.js': value}]):
            self.error('Deployment verification failed', d.transition, self.dest, {}, {}, {}, self.blobs, self.stage)

    def test_snapshot_races(self):
        desired = d.desired(self.source)
        changed = ({}, {})
        with patch.object(d, 'desired', side_effect=[desired, changed]):
            self.error('Source changed during validation', self.invoke)
        with patch.object(d, 'desired', side_effect=[desired, desired, changed]):
            self.error('Source changed during snapshot', self.invoke)
        with patch.object(d, 'snapshot', side_effect=[{}, {'frame.js': ['dir']}]):
            self.error('Destination changed during snapshot', self.invoke)

    def test_node_validation(self):
        with patch.object(dependencies.shutil, 'which', return_value=None):
            self.error('Node.js is not available', d.validate_source, self.source, self.dest)
            self.error('Node.js is not available', d.validate_dependencies, self.source, self.dest)
            self.error('npm is not available', d.install_dependencies, self.source, self.stage, {})
        with patch.object(dependencies.shutil, 'which', return_value='/usr/bin/node'), patch.object(dependencies.subprocess, 'run') as run, patch.dict(os.environ, {'NODE_OPTIONS': '--inspect', 'NODE_PATH': '/untrusted', 'npm_config_offline': 'true'}):
            run.return_value.stdout = 'fixture node\nVerified WEB_DIR\n'
            self.assertEqual(d.validate_source(self.source, self.dest), 'fixture node')
            self.assertEqual(run.call_count, 5)
            self.assertEqual([c.args[0][1] for c in run.call_args_list], ['--check'] * 4 + ['-'])
            d.validate_dependencies(self.source, self.dest)
            for call in run.call_args_list:
                self.assertNotIn('NODE_OPTIONS', call.kwargs['env'])
                self.assertNotIn('NODE_PATH', call.kwargs['env'])
                self.assertEqual(call.kwargs['env']['npm_config_offline'], 'true')
                self.assertTrue(call.kwargs['check'])

    def test_dependency_tree_and_installation(self):
        root = self.stage / 'node_modules'
        root.mkdir()
        (root / 'package').mkdir()
        (root / 'package/index.js').write_text('module')
        alias = root / 'alias'
        alias.symlink_to('package/index.js')
        (root / 'package/index.js').chmod(0o755)
        state = d.tree_state(root)
        import json
        legacy_records = {'package': ['dir'], 'package/index.js': ['file', filesystem.digest(root / 'package/index.js'), 0o755],
                          'alias': ['link', 'package/index.js']}
        self.assertEqual(state, ['tree', hashlib.sha256(json.dumps(legacy_records, sort_keys=True).encode()).hexdigest()])
        (root / 'package/index.js').chmod(0o644)
        self.assertNotEqual(d.tree_state(root), state)
        alias.unlink()
        alias.symlink_to(self.source)
        self.error('Unsafe dependency link', d.tree_state, root)
        alias.unlink()
        alias.symlink_to('../../outside')
        self.error('Unsafe dependency link', d.tree_state, root)
        alias.unlink()
        with patch.object(backups_module.os, 'walk', side_effect=lambda *a, **kw: kw['onerror'](OSError('scan failed'))):
            with self.assertRaisesRegex(OSError, 'scan failed'):
                d.tree_state(root)
        key = d.dependency_key(self.source, 'fixture node')
        self.assertEqual(key, d.dependency_key(self.source, 'fixture node', d.desired(self.source)[0]))
        with patch.object(dependencies.shutil, 'which', return_value='/usr/bin/npm'), \
                patch.object(dependencies.subprocess, 'run') as run, patch.object(dependencies, 'validate_dependencies') as validate:
            self.error('Dependency inputs changed', d.install_dependencies, self.source, self.stage, {**key, 'lock': 'bad'})
            self.assertEqual(d.install_dependencies(self.source, self.stage, key), root)
            self.assertIn('--ignore-scripts', run.call_args.args[0])
            self.assertEqual(d.read_json(root / dependencies.DEPENDENCY_MARKER), key)
            validate.assert_called_once_with(self.stage, self.stage)
            import shutil
            shutil.rmtree(root)
            self.error('npm did not create', d.install_dependencies, self.source, self.stage, key)

    def test_dependency_validation_failure_does_not_publish_marker(self):
        key = d.dependency_key(self.source, 'fixture node')
        original = {name: (self.source / name).read_bytes()
                    for name in ('package.json', 'package-lock.json')}
        root = self.stage / 'node_modules'
        root.mkdir()
        marker = root / dependencies.DEPENDENCY_MARKER
        with patch.object(dependencies.shutil, 'which', return_value='/usr/bin/npm'), \
                patch.object(dependencies.subprocess, 'run') as run, \
                patch.object(dependencies, 'validate_dependencies',
                             side_effect=d.DeploymentError('Invalid Express')) as validate, \
                patch.dict(os.environ, {'NODE_OPTIONS': '--inspect', 'NODE_PATH': '/untrusted',
                                        'npm_config_offline': 'true'}):
            self.error('Invalid Express', d.install_dependencies, self.source, self.stage, key)
            validate.assert_called_once_with(self.stage, self.stage)
            self.assertFalse(marker.exists())
            args, kwargs = run.call_args
            self.assertEqual(args[0], ['/usr/bin/npm', 'ci', '--omit=dev', '--ignore-scripts',
                                       '--no-audit', '--no-fund'])
            self.assertEqual(kwargs['cwd'], self.stage)
            self.assertTrue(kwargs['check'])
            self.assertNotIn('NODE_OPTIONS', kwargs['env'])
            self.assertNotIn('NODE_PATH', kwargs['env'])
            self.assertEqual(kwargs['env']['npm_config_offline'], 'true')
        for name, content in original.items():
            self.assertEqual((self.source / name).read_bytes(), content)
            self.assertEqual((self.stage / name).read_bytes(), content)
        self.assertFalse(d.dependencies_current(self.stage, {'node_modules': ['tree', 'fixture']}, key))

    def test_legacy_link_and_dependency_recovery(self):
        link = self.dest / 'node_modules'
        link.symlink_to(self.source / 'node_modules')
        self.invoke()
        first = self.backup()
        self.assertFalse(link.is_symlink())
        self.invoke('--rollback', first)
        self.assertTrue(link.is_symlink())
        self.invoke()
        previous = d.read_json(self.manifest)
        del previous['frame.js']
        d.write_json(self.manifest, previous)
        self.invoke()
        self.assertEqual(d.read_json(self.manifest), d.snapshot(self.dest))
        old = d.snapshot(self.dest)
        manifest_before = self.manifest.read_bytes()
        backups_before = set(self.state.glob('web-files.*'))
        (self.source / 'package-lock.json').write_text('new lock')
        with patch.object(d, 'validate_source', return_value='fixture node'), \
                patch.object(d, 'install_dependencies', side_effect=OSError('npm failed')):
            with self.assertRaisesRegex(OSError, 'npm failed'):
                d.main('--apply', self.dest, str(self.source))
        self.assertEqual(d.snapshot(self.dest), old)
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.manifest.read_bytes(), manifest_before)
        self.assertEqual(set(self.state.glob('web-files.*')), backups_before)
        self.assertFalse(list(self.state.glob('web-npm.*')))
        self.invoke()
        self.assertNotEqual(d.snapshot(self.dest)['node_modules'], old['node_modules'])
        backup = next(p for p in self.state.glob('web-files.*') if d.read_json(p / 'transaction.json')['before'] == old)
        self.invoke('--rollback', backup)
        self.assertEqual(d.snapshot(self.dest), old)
        metadata = d.read_json(backup / 'transaction.json')
        tree = backup / 'blobs' / (metadata['after']['node_modules'][1] + '.tree')
        (tree / 'fixture.js').write_text('damaged')
        self.error('Missing or damaged dependency backup', d.load_backup, backup, self.dest)

    def test_asset_only_backup_and_legacy_rollback(self):
        self.invoke()
        first = self.backup()
        # v1 migration backups contain complete trees and remain readable.
        meta = d.read_json(first / 'transaction.json')
        meta['version'] = 1
        d.write_json(first / 'transaction.json', meta)
        self.assertEqual(d.load_backup(first, self.dest), meta)
        before = d.snapshot(self.dest)
        (self.source / 'frame.js').write_text('asset update')
        with patch.object(d, 'save_tree', side_effect=AssertionError('unexpected dependency copy')):
            self.invoke()
        second = next(p for p in self.state.glob('web-files.*') if p != first)
        self.assertFalse(list((second / 'blobs').glob('*.tree')))
        self.assertEqual(d.load_backup(second, self.dest)['version'], 2)
        dep = self.dest / 'node_modules/fixture.js'
        dep.write_text('external change')
        self.error('Unexpected change', self.invoke, '--rollback', second)
        dep.write_text('dependency')
        tree = self.dest / 'node_modules'
        hidden = self.root / 'saved-dependencies'
        tree.rename(hidden)
        self.error('Unexpected change', self.invoke, '--rollback', second)
        hidden.rename(tree)
        self.invoke('--rollback', second)
        self.assertEqual(d.snapshot(self.dest), before)
        self.invoke('--rollback', first)
        self.assertEqual(d.snapshot(self.dest), {})

    def test_retention_and_inventory(self):
        self.invoke('--list-backups')
        self.assertFalse(self.state.exists())
        self.invoke()
        first = self.backup()
        # An interrupted apply must prevent pruning, even with a small keep count.
        d.write_json(self.pending, {'backup': str(first), 'direction': 'apply'})
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.invoke('--list-backups')
        self.assertIn('[pending]', output.getvalue())
        self.error('Interrupted transaction pending', self.invoke, '--prune', '1')
        self.pending.unlink()
        self.error('Keep count', self.invoke, '--prune', '0')
        # Only recognized snapshots for this destination count toward retention.
        incomplete = self.state / 'web-files.incomplete'
        incomplete.mkdir()
        malformed = self.state / 'web-files.malformed'
        malformed.mkdir()
        d.write_json(malformed / 'transaction.json', [])
        foreign = self.state / 'web-files.foreign'
        foreign.mkdir()
        meta = d.read_json(first / 'transaction.json')
        d.write_json(foreign / 'transaction.json', {**meta, 'destination': str(self.source)})
        alias = self.state / 'web-files.alias'
        alias.symlink_to(first)
        for n in range(6):
            (self.source / 'frame.js').write_text(f'update {n}')
            self.invoke()
        backups = backups_module.backup_inventory(self.state, self.dest)
        self.assertEqual(len(backups), 5)
        self.assertFalse(first.exists())
        self.assertTrue(incomplete.is_dir() and malformed.is_dir() and foreign.is_dir() and alias.is_symlink())
        self.assertFalse(list((backups[0] / 'blobs').glob('*.tree')))
        # Orphan staging, damaged blobs, and unexpected user data are preserved.
        staged = self.dest / ('.picture-frame-stage-' + backups[-1].name)
        staged.mkdir()
        broken = backups[-2]
        value = d.read_json(broken / 'transaction.json')['after']['frame.js']
        (broken / 'blobs' / value[1]).write_text('corrupt')
        extra = backups[-3] / 'private.txt'
        extra.write_text('keep')
        extra_blob = backups[-4] / 'blobs/private.txt'
        extra_blob.write_text('keep')
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.invoke('--prune', '1')
        self.assertIn('Preserving invalid backup', errors.getvalue())
        self.assertEqual(backups_module.backup_inventory(self.state, self.dest), backups)
        extra.unlink()
        extra_blob.unlink()
        staged.rmdir()
        with contextlib.redirect_stderr(io.StringIO()):
            self.invoke('--prune', '1')
        self.assertEqual(backups_module.backup_inventory(self.state, self.dest), [backups[0], broken])
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.invoke('--list-backups')
        self.assertIn(str(backups[0]), output.getvalue())
        self.assertNotIn(str(foreign), output.getvalue())
        link = backups[0] / 'size-test-link'
        size = backups_module.backup_size(backups[0])
        link.symlink_to(self.source / 'frame.js')
        self.assertEqual(backups_module.backup_size(backups[0]), size)
        link.unlink()
        self.invoke('--rollback', backups[0])
        self.assertEqual((self.dest / 'frame.js').read_text(), 'update 4')
        (self.source / 'frame.js').write_text('new update')
        with patch.object(d, 'prune_backups', side_effect=OSError('prune failed')), \
                contextlib.redirect_stderr(io.StringIO()) as errors:
            self.invoke()
        self.assertIn('WARNING: Backup pruning failed', errors.getvalue())
        self.assertEqual((self.dest / 'frame.js').read_text(), 'new update')

    def test_prune_keeps_valid_snapshots_and_current_transaction(self):
        for n in range(4):
            (self.source / 'frame.js').write_text(f'update {n}')
            self.invoke()
        backups = backups_module.backup_inventory(self.state, self.dest)
        newest, *older = backups
        # A damaged newest backup must not consume the quota for usable backups.
        value = d.read_json(newest / 'transaction.json')['after']['frame.js']
        (newest / 'blobs' / value[1]).write_text('corrupt')
        with contextlib.redirect_stderr(io.StringIO()):
            self.invoke('--prune', '2')
        self.assertEqual(backups_module.backup_inventory(self.state, self.dest), [newest, *older[:2]])
        # A backwards wall clock must not immediately prune the just-committed backup.
        with contextlib.redirect_stderr(io.StringIO()):
            d.prune_backups(self.state, self.dest, self.pending, 1, newest=older[1])
        self.assertEqual(backups_module.backup_inventory(self.state, self.dest), [newest, older[1]])

    def test_late_file_creation_is_not_overwritten(self):
        path = self.dest / 'frame.js'
        data = self.source / 'frame.js'
        value = d.entry(data)
        d.save_blob(data, value, self.blobs)
        original_link = os.link

        def competing_link(src, dst):
            Path(dst).write_text('concurrent user data')
            return original_link(src, dst)

        with patch.object(d.os, 'link', side_effect=competing_link):
            with self.assertRaises(FileExistsError):
                d.replace_entry(self.dest, 'frame.js', value, None, self.blobs, self.stage)
        self.assertEqual(path.read_text(), 'concurrent user data')

    def test_backup_written_before_pending_and_recovery(self):
        self.invoke()
        before = d.snapshot(self.dest)
        previous = d.read_json(self.manifest)
        (self.source / 'frame.js').write_text('updated')
        original_write = d.write_json

        def interrupt_pending(path, data):
            if path == self.pending:
                backup = Path(data['backup'])
                metadata = d.load_backup(backup, self.dest)
                self.assertEqual(metadata['before'], before)
                self.assertEqual(metadata['manifest_before'], previous)
                self.assertEqual(d.snapshot(self.dest), before)
                raise OSError('journal write interrupted')
            original_write(path, data)

        with patch.object(d, 'write_json', side_effect=interrupt_pending):
            with self.assertRaisesRegex(OSError, 'journal write interrupted'):
                self.invoke()
        self.assertFalse(self.pending.exists())
        self.assertEqual(d.read_json(self.manifest), previous)
        self.assertEqual(d.snapshot(self.dest), before)
        self.invoke()
        self.assertEqual((self.dest / 'frame.js').read_text(), 'updated')
        self.assertFalse(self.pending.exists())

    def test_filesystem_error_identity_and_failed_json_publication(self):
        self.assertIs(d.DeploymentError, filesystem.DeploymentError)
        # A separate entry-point load must catch the same filesystem exception.
        other = importlib.util.module_from_spec(SPEC)
        SPEC.loader.exec_module(other)
        self.assertIs(other.DeploymentError, d.DeploymentError)
        path = self.root / 'metadata.json'
        d.write_json(path, {'old': True})
        original = path.read_bytes()
        with patch.object(os, 'replace', side_effect=OSError('publish interrupted')):
            with self.assertRaisesRegex(OSError, 'publish interrupted'):
                d.write_json(path, {'new': True})
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(self.root.glob('.json-*')), [])
        alias = self.root / 'alias.json'
        alias.symlink_to(path)
        self.error('Invalid metadata', d.read_json, alias)
        with self.assertRaises(OSError):
            filesystem.digest(alias)
        self.assertEqual(path.read_bytes(), original)

    def test_invalid_backup_maps_cannot_start_rollback(self):
        self.invoke()
        backup = self.backup()
        metadata = d.read_json(backup / 'transaction.json')
        before = d.snapshot(self.dest)
        manifest = self.manifest.read_bytes()
        self.assertIs(backups_module.DeploymentError, d.DeploymentError)
        for name in ('before', 'after', 'manifest_before', 'manifest_after'):
            with self.subTest(name=name):
                invalid = {**metadata, name: {'../unmanaged': ['dir']}}
                d.write_json(backup / 'transaction.json', invalid)
                self.error('Invalid managed path', self.invoke, '--rollback', backup)
                self.assertFalse(self.pending.exists())
                self.assertEqual(d.snapshot(self.dest), before)
                self.assertEqual(self.manifest.read_bytes(), manifest)
        d.write_json(backup / 'transaction.json', metadata)
        self.invoke('--rollback', backup)
        self.assertEqual(d.snapshot(self.dest), {})

    def test_cli_error(self):
        with patch.object(sys, 'argv', [str(SCRIPT), '--rollback', str(self.dest), str(self.source)]), contextlib.redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPT), run_name='__main__')
        self.assertEqual(caught.exception.code, 1)
        self.assertIn('Not a copy-deployment', errors.getvalue())


if __name__ == '__main__':
    unittest.main()
