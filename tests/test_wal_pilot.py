"""Production pilot tooling exercised exclusively against disposable catalogs."""
from contextlib import closing
import configparser
import fcntl
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from pictureframe import wal_pilot as pilot
from test_support import temporary_root, load_database
REAL_RUNNING_APPS = pilot.running_apps


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.root = temporary_root(self)
        self.catalog = self.root / 'frame.db'
        db = load_database()
        with db.Connection(str(self.catalog), copy=False, import_db=False):
            pass
        self.initial = (f'; keep comment\n[DEFAULT]\nFRAME_DB = {self.catalog}\n'
                        'DATABASE_JOURNAL_MODE = DELETE\n[clevo]\nA = 2\n[raspad]\nA = 1\n').encode()
        for name in pilot.INIS:
            (self.root / name).write_bytes(self.initial)
        self.addCleanup(patch.stopall)
        patch.object(pilot, 'running_apps', return_value=[]).start()

    def configs(self):
        return {self.root / name: (self.root / name).read_bytes() for name in pilot.INIS}

    def mode(self):
        with closing(sqlite3.connect(self.catalog)) as conn:
            return pilot.mode(conn)

    def test_round_trip_preserves_live_changes_and_backup(self):
        pilot.convert(self.root, self.catalog, self.configs(), 'WAL')
        self.assertEqual(self.mode(), 'WAL')
        for path, data in self.configs().items():
            self.assertIn(b'; keep comment', data)
            self.assertEqual(pilot.config_values(self.root, data), (self.catalog, 'WAL'))
            parser = configparser.ConfigParser(); parser.read_string(data.decode())
            self.assertEqual(parser['clevo']['DATABASE_JOURNAL_MODE'], 'DELETE')
        with closing(sqlite3.connect(self.catalog)) as conn:
            conn.execute('INSERT INTO person(name) VALUES (?)', ('pilot edit',)); conn.commit()
        pilot.convert(self.root, self.catalog, self.configs(), 'DELETE')
        self.assertEqual(self.mode(), 'DELETE')
        with closing(sqlite3.connect(self.catalog)) as conn:
            self.assertEqual(conn.execute('SELECT name FROM person').fetchall(), [('pilot edit',)])
        backups = list(self.root.glob('.picture-frame-wal-backup-*'))
        self.assertEqual(len(backups), 2)
        for backup in backups:
            self.assertEqual(backup.stat().st_mode & 0o777, 0o700)
            for line in (backup / 'SHA256SUMS').read_text().splitlines():
                expected, name = line.split('  ')
                self.assertEqual(pilot.sha(backup / name), expected)
                self.assertEqual((backup / name).stat().st_mode & 0o777, 0o600)
            with closing(sqlite3.connect(backup / 'catalog.db')) as conn:
                self.assertEqual(pilot.mode(conn), 'DELETE')
                pilot.integrity(conn)
        self.assertFalse(any(Path(str(self.catalog)+s).exists() for s in pilot.SIDECARS))

    def test_existing_reader_blocks_conversion(self):
        with closing(sqlite3.connect(self.catalog)) as reader:
            reader.execute('BEGIN'); reader.execute('SELECT * FROM person').fetchall()
            with self.assertRaises(sqlite3.OperationalError):
                pilot.convert(self.root, self.catalog, self.configs(), 'WAL')
        self.assertEqual(self.mode(), 'DELETE')
        self.assertTrue(all(data == self.initial for data in self.configs().values()))
        self.assertFalse(list(self.root.glob('.picture-frame-wal-backup-*')))

    def test_scanner_lock_blocks_conversion(self):
        with open(str(self.catalog)+'.scan.lock', 'a+b') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                pilot.convert(self.root, self.catalog, self.configs(), 'WAL')
        self.assertEqual(self.mode(), 'DELETE')

    def test_running_display_blocks_conversion(self):
        with patch.object(pilot, 'running_apps', return_value=['123']):
            with self.assertRaisesRegex(RuntimeError, 'Stop slideshow'):
                pilot.convert(self.root, self.catalog, self.configs(), 'WAL')
        self.assertEqual(self.mode(), 'DELETE')

    def test_failed_backup_leaves_database_and_configuration(self):
        with patch.object(pilot, 'make_backup', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                pilot.convert(self.root, self.catalog, self.configs(), 'WAL')
        self.assertEqual(self.mode(), 'DELETE')
        self.assertTrue(all(data == self.initial for data in self.configs().values()))

    def test_mismatched_configs_rejected_before_conversion(self):
        path = self.root / pilot.INIS[0]
        path.write_bytes(self.initial.replace(str(self.catalog).encode(), b'/other.db'))
        with self.assertRaisesRegex(RuntimeError, 'Proposed host override'):
            pilot.convert(self.root, self.catalog, self.configs(), 'WAL')
        self.assertEqual(self.mode(), 'DELETE')

    def test_new_host_section_and_crlf_preserved(self):
        data = b'[DEFAULT]\r\nFRAME_DB = /a.db\r\n[clevo]\r\nA = 1'
        updated = pilot.host_override(data, 'WAL')
        self.assertEqual(updated, data + b'\r\n\r\n[raspad]\r\nDATABASE_JOURNAL_MODE = WAL\r\n')
        self.assertIn(b'DATABASE_JOURNAL_MODE = DELETE\r\n', pilot.host_override(updated, 'DELETE'))

    def test_source_manifest_gate(self):
        path = self.root / 'code.py'; path.write_text('x=1\n')
        manifest = self.root / 'manifest'; manifest.write_text(f'{pilot.sha(path)}  code.py\n')
        self.assertTrue(pilot.source_check(self.root, manifest))
        path.write_text('x=2\n')
        self.assertFalse(pilot.source_check(self.root, manifest))

    def test_catalog_preflight_no_open_and_fs_gate(self):
        old = self.catalog.read_bytes()
        with patch.object(pilot.subprocess, 'check_output', return_value='ext4\n'):
            self.assertEqual(pilot.get_catalog(self.root)[0], self.catalog)
        self.assertEqual(self.catalog.read_bytes(), old)
        with patch.object(pilot.subprocess, 'check_output', return_value='fuse.rclone\n'):
            with self.assertRaisesRegex(RuntimeError, 'ext4'):
                pilot.get_catalog(self.root)

    def test_wrong_host_refuses(self):
        with patch.object(pilot.socket, 'gethostname', return_value='clevo'):
            with self.assertRaisesRegex(RuntimeError, 'raspad only'):
                pilot.main(['preflight', '--repo', str(self.root), '--manifest', 'unused'])

    def test_pinned_wal_reader_blocks_rollback(self):
        pilot.convert(self.root, self.catalog, self.configs(), 'WAL')
        with closing(sqlite3.connect(self.catalog)) as reader:
            reader.execute('BEGIN'); reader.execute('SELECT * FROM person').fetchall()
            with self.assertRaises(sqlite3.OperationalError):
                pilot.convert(self.root, self.catalog, self.configs(), 'DELETE')
        self.assertEqual(self.mode(), 'WAL')
        self.assertTrue(all(b'DATABASE_JOURNAL_MODE = WAL' in data for data in self.configs().values()))
        self.assertEqual(len(list(self.root.glob('.picture-frame-wal-backup-*'))), 1)

    def test_private_configuration_error_does_not_echo_secrets(self):
        with self.assertRaisesRegex(RuntimeError, '^Invalid private INI syntax; inspect locally$'):
            pilot.config_values(self.root, b'[DEFAULT]\npassword private-secret\n')

    def test_incomplete_config_update_is_recoverable_without_data_restore(self):
        replace = pilot.replace_config
        calls = []
        def fail_second(path, original, updated):
            calls.append(path)
            if len(calls) == 2:
                raise OSError('simulated configuration failure')
            replace(path, original, updated)
        with patch.object(pilot, 'replace_config', side_effect=fail_second):
            with self.assertRaisesRegex(OSError, 'simulated'):
                pilot.convert(self.root, self.catalog, self.configs(), 'WAL')
        self.assertEqual(self.mode(), 'WAL')
        self.assertEqual(len(list(self.root.glob('.picture-frame-wal-backup-*'))), 1)
        # Retry from actual persisted mode and current INIs, not from an old snapshot.
        pilot.convert(self.root, self.catalog, self.configs(), 'WAL')
        self.assertTrue(all(pilot.config_values(self.root, data)[1] == 'WAL' for data in self.configs().values()))

    def test_upstream_version_gate(self):
        for v in ((3, 46, 1), (3, 51, 2), (3, 50, 6), (3, 44, 5)):
            self.assertFalse(pilot.fixed_runtime(v))
        for v in ((3, 51, 3), (3, 53, 2), (3, 50, 7), (3, 44, 6)):
            self.assertTrue(pilot.fixed_runtime(v))

    def test_invalid_configuration_and_host_override_boundaries(self):
        for data, message in (
            (b'[DEFAULT]\n', 'Cannot resolve FRAME_DB'),
            (b'[DEFAULT]\nFRAME_DB=/a.db\nDATABASE_JOURNAL_MODE=MEMORY\n', 'Invalid journal'),
            (b'[DEFAULT]\nFRAME_DB=a.db\n', 'absolute expanded path'),
            (b'\xff', 'Invalid private INI syntax'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(RuntimeError, message):
                pilot.config_values(self.root, data)
        with self.assertRaisesRegex(RuntimeError, 'Multiline'):
            pilot.host_override(b'[raspad]\nDATABASE_JOURNAL_MODE=DELETE\n  continuation\n', 'WAL')
        self.assertEqual(pilot.host_override(b'[raspad]', 'WAL'),
                         b'[raspad]\nDATABASE_JOURNAL_MODE = WAL\n')
        self.assertEqual(pilot.host_override(b'', 'DELETE'),
                         b'\n[raspad]\nDATABASE_JOURNAL_MODE = DELETE\n')
        data = f'[DEFAULT]\nFRAME_DB = {self.catalog}\n'.encode()
        path = self.root / pilot.INIS[0]
        result = pilot.staged_configs(self.root, self.catalog, {path: data}, 'WAL')
        self.assertEqual(pilot.config_values(self.root, result[path]), (self.catalog, 'WAL'))
        # Reject changes outside the permitted host override.
        changed = result[path] + b'OTHER = unexpected\n'
        with patch.object(pilot, 'host_override', return_value=changed):
            with self.assertRaisesRegex(RuntimeError, 'Unexpected configuration changes'):
                pilot.staged_configs(self.root, self.catalog, {path: data}, 'WAL')

    def test_replace_config_preserves_group_and_permissions(self):
        from types import SimpleNamespace
        path = self.root / pilot.INIS[0]
        path.chmod(0o640)
        info = path.stat()
        updated = pilot.host_override(self.initial, 'WAL')
        with patch.object(pilot.os, 'fstat', return_value=SimpleNamespace(st_gid=info.st_gid+1)), \
             patch.object(pilot.os, 'fchown') as chown:
            pilot.replace_config(path, self.initial, updated)
        chown.assert_called_once()
        self.assertEqual(chown.call_args.args[1:], (-1, info.st_gid))
        self.assertEqual(path.read_bytes(), updated)
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.assertFalse(list(self.root.glob('.wal-pilot-*')))
        with self.assertRaisesRegex(RuntimeError, 'changed during maintenance'):
            pilot.replace_config(path, self.initial, updated)

    def test_running_apps_ignores_unrelated_and_vanishing_processes(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import os
        # setUp replaces running_apps; use the underlying real function captured below.
        def entry(name, args=b'', uid=None, error=None):
            proc = Mock()
            proc.name = name
            proc.stat.return_value = SimpleNamespace(st_uid=os.geteuid() if uid is None else uid)
            proc.__truediv__ = Mock(return_value=Mock())
            proc.__truediv__.return_value.read_bytes.return_value = args
            if error:
                proc.__truediv__.return_value.read_bytes.side_effect = error
            return proc
        items = [entry('self'), entry(str(os.getpid())), entry('101', uid=os.geteuid()+1),
                 entry('102', b'python3\0/tmp/picture-frame.py\0'),
                 entry('103', b'python3\0/tmp/picturesDB5.py\0'),
                 entry('104', b'python3\0other.py\0'),
                 entry('105', error=FileNotFoundError()),
                 entry('106', error=ProcessLookupError()),
                 entry('107', error=PermissionError())]
        with patch.object(Path, 'iterdir', return_value=items):
            self.assertEqual(REAL_RUNNING_APPS(), ['102', '103'])

    def test_main_maintenance_gates_and_probe(self):
        from contextlib import ExitStack
        manifest = self.root / 'manifest'
        manifest.write_text('not used by mock')
        args = ['--repo', str(self.root), '--manifest', str(manifest)]
        confirm = ['--maintenance-confirmed', '--expected-catalog', str(self.catalog)]
        sidecar = Path(str(self.catalog) + '-wal')
        sidecar.touch()
        with ExitStack() as stack:
            stack.enter_context(patch.object(pilot.socket, 'gethostname', return_value=pilot.HOST))
            stack.enter_context(patch.object(pilot.os, 'geteuid', return_value=1000))
            source = stack.enter_context(patch.object(pilot, 'source_check', return_value=True))
            stack.enter_context(patch.object(pilot, 'get_catalog', return_value=(self.catalog, self.configs())))
            convert = stack.enter_context(patch.object(pilot, 'convert'))
            probe = stack.enter_context(patch.object(pilot.subprocess, 'run'))
            fixed = stack.enter_context(patch.object(pilot, 'fixed_runtime', return_value=False))
            stack.enter_context(patch.object(pilot, 'running_apps', return_value=['123']))
            pilot.main(['preflight', *args])
            convert.assert_not_called(); probe.assert_not_called()
            source.return_value = False
            with self.assertRaisesRegex(RuntimeError, 'Runtime source differs'):
                pilot.main(['preflight', *args])
            source.return_value = True
            with self.assertRaisesRegex(RuntimeError, 'confirm maintenance'):
                pilot.main(['enable', *args])
            with self.assertRaisesRegex(RuntimeError, 'exact confirmed'):
                pilot.main(['enable', *args, '--maintenance-confirmed'])
            with self.assertRaisesRegex(RuntimeError, 'version gate'):
                pilot.main(['enable', *args, *confirm])
            convert.assert_not_called(); probe.assert_not_called()
            fixed.return_value = True
            pilot.main(['enable', *args, *confirm])
            self.assertEqual(probe.call_args.args[0][1:], [str(self.root/'wal-host-probe.py'), str(self.root)])
            self.assertTrue(probe.call_args.kwargs['check'])
            self.assertEqual(convert.call_args.args[-1], 'WAL')
            probe.reset_mock(); convert.reset_mock()
            probe.side_effect = pilot.subprocess.CalledProcessError(1, 'probe')
            with self.assertRaises(pilot.subprocess.CalledProcessError):
                pilot.main(['enable', *args, *confirm])
            convert.assert_not_called()
            probe.reset_mock(); fixed.return_value = False
            pilot.main(['rollback', *args, *confirm])
            self.assertEqual(convert.call_args.args[-1], 'DELETE')
            probe.assert_not_called()

    def test_module_entrypoint_failure_and_success(self):
        import runpy
        from itertools import chain, repeat
        import sys
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        manifest = self.root / 'manifest'
        path = self.root / 'source.py'; path.write_text('x = 1\n')
        manifest.write_text(f'{pilot.sha(path)}  source.py\n')
        args = ['wal_pilot', 'preflight', '--repo', str(self.root), '--manifest', str(manifest)]
        with patch.object(sys, 'argv', args), patch.object(pilot.socket, 'gethostname', return_value='wrong'), redirect_stderr(StringIO()) as err:
            with self.assertRaises(SystemExit) as exc:
                runpy.run_path(pilot.__file__, run_name='__main__')
        self.assertEqual(exc.exception.code, 1)
        self.assertIn('raspad only', err.getvalue())
        self.assertIn('Do not restart', err.getvalue())
        # All I/O is against the temporary catalog; emulate the normal host owner.
        uid = self.catalog.stat().st_uid
        # The CLI refuses root. Mock only the first geteuid call; regular() still sees actual ownership.
        with patch.object(sys, 'argv', args), patch.object(pilot.socket, 'gethostname', return_value=pilot.HOST), \
             patch.object(pilot.os, 'geteuid', side_effect=chain([1000], repeat(uid))), \
             patch.object(pilot.subprocess, 'check_output', return_value='ext4'), \
             patch.object(Path, 'iterdir', return_value=[]), redirect_stdout(StringIO()) as out:
            runpy.run_path(pilot.__file__, run_name='__main__')
        self.assertIn('PASS: read-only pilot preflight', out.getvalue())
