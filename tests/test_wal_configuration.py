"""Exercise optional host policy against real SQLite catalog files."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import unittest
from unittest.mock import patch

from pictureframe import catalog_journal, sync_worker
from pictureframe.configuration import ConfigurationError, database_journal_mode, load_config
from test_support import load_database, temporary_root


class WalConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.root = temporary_root(self)
        self.db = load_database()
        self.path = self.root / 'frame.db'

    def configure(self, mode, path=None):
        self.db.Connection.configure_journal({'DATABASE_JOURNAL_MODE': mode}, path or self.path)

    def open_mode(self, path=None):
        with self.db.Connection(path or self.path, copy=False, import_db=False) as conn:
            return conn.fetchone('PRAGMA journal_mode')[0]

    def test_host_sections_and_defaults(self):
        from unittest.mock import patch
        from envconfigparser import EnvConfigParser
        for name in ('picture-frame', 'picturesDB5'):
            script = self.root / (name + '.py')
            script.with_suffix('.ini').write_text('[DEFAULT]\nA=1\n[raspad]\nDATABASE_JOURNAL_MODE=wAl\n[clevo]\nDATABASE_JOURNAL_MODE=delete\n')
            with patch.dict(os.environ):
                for host, mode in [('raspad', 'WAL'), ('clevo', 'DELETE'), ('raspad5', 'DELETE')]:
                    cfg = load_config(script, host, ('A',), EnvConfigParser)
                    self.assertEqual(database_journal_mode(cfg[host]), mode)

    def test_invalid_values_rejected(self):
        for value in ('', 'memory', 'truncate', 'WAL;DROP', None, True, 1, []):
            with self.subTest(value=value), self.assertRaisesRegex(ConfigurationError, 'DATABASE_JOURNAL_MODE'):
                database_journal_mode({'DATABASE_JOURNAL_MODE': value})
        script = self.root / 'frame.py'
        script.with_suffix('.ini').write_text('[host]\nA=1\nDATABASE_JOURNAL_MODE=off\n')
        import configparser
        with self.assertRaisesRegex(ConfigurationError, r'\[host\].*DATABASE_JOURNAL_MODE'):
            load_config(script, 'host', ('A',), configparser.ConfigParser)

    def test_default_and_existing_delete(self):
        self.assertEqual(database_journal_mode({}), 'DELETE')
        self.assertEqual(self.open_mode(), 'delete')
        self.configure('wal')
        self.assertEqual(self.open_mode(), 'delete')
        self.assertEqual(self.path.read_bytes()[18:20], b'\x01\x01')

    def test_new_wal_persists_across_connections_and_delete_setting(self):
        self.configure(' WAL ')
        self.assertEqual(self.open_mode(), 'wal')
        self.assertEqual(self.path.read_bytes()[18:20], b'\x02\x02')
        with closing(sqlite3.connect(self.path)) as sync:
            self.assertEqual(sync.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
            self.assertEqual(sync.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(sync.execute('PRAGMA wal_autocheckpoint').fetchone()[0], 1000)
        self.configure('delete')
        self.assertEqual(self.open_mode(), 'wal')

    def test_existing_empty_file_not_converted(self):
        self.path.touch()
        self.configure('wal')
        self.assertEqual(self.open_mode(), 'delete')

    def test_unrelated_paths_remain_delete(self):
        self.configure('wal')
        self.assertEqual(self.open_mode(self.root / 'snapshot.db'), 'delete')
        self.assertFalse(self.path.exists())
        self.assertEqual(self.open_mode(), 'wal')

    def test_network_and_orphan_sidecars_fail_closed(self):
        self.configure('wal')
        with patch.object(sync_worker, 'filesystem_type', return_value='fuse.rclone'):
            with self.assertRaisesRegex(ValueError, 'local filesystem'):
                self.open_mode()
        self.assertFalse(self.path.exists())
        sidecar = Path(str(self.path) + '-wal')
        sidecar.write_bytes(b'unchanged')
        with self.assertRaisesRegex(sqlite3.DatabaseError, 'Orphan SQLite sidecar'):
            self.open_mode()
        self.assertFalse(self.path.exists())
        self.assertEqual(sidecar.read_bytes(), b'unchanged')

    def test_racing_creator_never_overwritten(self):
        self.configure('wal')
        link = os.link
        def race(source, target):
            with closing(sqlite3.connect(target)) as conn:
                conn.execute('CREATE TABLE marker (value TEXT)')
                conn.execute("INSERT INTO marker VALUES ('winner')")
                conn.commit()
            link(source, target)
        with patch.object(catalog_journal.os, 'link', side_effect=race):
            self.assertEqual(self.open_mode(), 'delete')
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute('SELECT value FROM marker').fetchone()[0], 'winner')
        self.assertEqual(list(self.root.glob('.picture-wal-*')), [])

    def test_existing_symlink_untouched(self):
        actual = self.root / 'actual.db'
        self.assertEqual(self.open_mode(actual), 'delete')
        self.path.symlink_to(actual)
        self.configure('wal')
        self.assertEqual(self.open_mode(), 'delete')
        self.assertTrue(self.path.is_symlink())

    def test_scanner_startup_wires_config(self):
        settings = {'FRAME_DB': str(self.path), 'DATABASE_JOURNAL_MODE': 'wal'}
        def scan(*_):
            self.assertEqual(self.open_mode(), 'wal')
            return 0
        with patch.object(self.db, 'load_config', return_value={self.db.HOSTNAME: settings}), \
             patch.object(self.db, '_person_name_rules', return_value=()), \
             patch.object(self.db, '_scan_catalog', side_effect=scan):
            self.assertEqual(self.db.main(), 0)

    def test_snapshot_from_configured_wal_is_delete(self):
        self.configure('wal')
        self.assertEqual(self.open_mode(), 'wal')
        export = self.root / 'export.db'
        from pictureframe import sync_interlock
        with patch.object(sync_interlock, '_state_dir', return_value=self.root / 'fence'):
            self.db.copy(self.path, export)
        with closing(sqlite3.connect(export)) as snapshot:
            self.assertEqual(snapshot.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
        self.assertEqual(self.open_mode(), 'wal')

    def test_frame_startup_wires_config_before_gui(self):
        from test_support import load_display
        display = load_display(settings={'FRAME_DB': str(self.path), 'DATABASE_JOURNAL_MODE': 'wal'})
        def before_gui(*_):
            with display.picturesDB5.Connection(self.path, copy=False, import_db=False) as conn:
                self.assertEqual(conn.fetchone('PRAGMA journal_mode')[0], 'wal')
            raise RuntimeError('stop before GUI')
        with patch.object(display, 'UnbufferedLogger'), \
             patch.object(display, '_log_frame_startup', side_effect=before_gui) as startup, \
             patch.object(display, 'Tk') as tk, \
             self.assertRaises(SystemExit):
            display.frameMain(['picture-frame.py', '--nopushover'])
        startup.assert_called_once()
        tk.assert_not_called()
        self.assertTrue(self.path.is_file())

    def test_journal_policy_parser_error(self):
        section = unittest.mock.Mock()
        section.get.side_effect = ValueError('bad interpolation')
        with self.assertRaisesRegex(ConfigurationError, 'DATABASE_JOURNAL_MODE'):
            database_journal_mode(section)

    def test_failed_wal_pragma_does_not_publish(self):
        conn = unittest.mock.Mock()
        conn.execute.return_value.fetchone.return_value = ('delete',)
        with patch.object(catalog_journal.sqlite3, 'connect', return_value=conn), \
             self.assertRaisesRegex(sqlite3.OperationalError, 'Unable to create WAL'):
            catalog_journal.prepare_wal_catalog(self.path)
        conn.close.assert_called_once()
        self.assertFalse(self.path.exists())
        self.assertEqual(list(self.root.glob('.picture-wal-*')), [])

    def test_staged_sidecar_prevents_publication(self):
        # Inject the sidecar after SQLite closes, since SQLite may clean it on open.
        from contextlib import contextmanager
        @contextmanager
        def close_with_sidecar(conn):
            path = conn.execute('PRAGMA database_list').fetchone()[2]
            try:
                yield conn
            finally:
                conn.close()
                Path(path + '-journal').touch()
        with patch.object(catalog_journal, 'closing', close_with_sidecar), \
             self.assertRaisesRegex(sqlite3.DatabaseError, 'unexpected sidecars'):
            catalog_journal.prepare_wal_catalog(self.path)
        self.assertFalse(self.path.exists())
        self.assertEqual(list(self.root.glob('.picture-wal-*')), [])
