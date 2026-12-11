"""Exercise actual backup and export paths with disposable SQLite catalogs."""
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from pictureframe import sync_interlock
from test_support import load_database, temporary_root


class WalBackupExportTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        self.root = temporary_root(self)
        self.source = self.root / 'active.db'
        self.transfer = self.root / 'transfer'
        self.transfer.mkdir()
        self.db.HOSTNAME = 'testhost'
        self.db.IMPORT_DIR = str(self.transfer)
        fence = patch.object(sync_interlock, '_state_dir', return_value=self.root / 'fence')
        fence.start()
        self.addCleanup(fence.stop)
        with self.db.Connection(str(self.source), copy=False, import_db=False):
            pass

    def assert_snapshot(self, path):
        self.assertEqual(path.read_bytes()[18:20], b'\x01\x01')
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as snapshot:
            self.assertEqual(snapshot.execute('pragma journal_mode').fetchone()[0], 'delete')
            self.assertEqual(snapshot.execute('pragma integrity_check').fetchall(), [('ok',)])
            self.assertEqual(snapshot.execute('select path, rotation, show from pictures').fetchall(),
                             [('committed', 90, 1)])
        self.assertEqual(list(self.transfer.iterdir()), [path])

    def exercise(self, operation, mode, remote):
        with closing(sqlite3.connect(self.source)) as writer:
            self.assertEqual(writer.execute('pragma journal_mode=' + mode).fetchone()[0], mode)
            writer.execute('pragma wal_autocheckpoint=0')
            writer.execute("insert into pictures(path, rotation, show) values ('committed', 90, 1)")
            writer.commit()
            if mode == 'wal':
                self.assertGreater(Path(str(self.source) + '-wal').stat().st_size, 32)
                writer.execute("insert into pictures(path, rotation, show) values ('pending', 0, 1)")
            destination = self.transfer / ('testhostactive.db' if operation == 'backup' else 'export.db')
            # Simulate mount classification only; exercise real staging and publication.
            with patch.object(self.db, '_is_rclone_transfer', side_effect=lambda p: remote and Path(p).parent == self.transfer):
                if operation == 'backup':
                    with self.db.Connection(str(self.source), copy=False, import_db=False) as reader:
                        reader.backup()
                else:
                    self.db.copy(self.source, destination)
            self.assert_snapshot(destination)
            self.assertEqual(writer.execute('pragma journal_mode').fetchone()[0], mode)
            if mode == 'wal':
                self.assertTrue(writer.in_transaction)
                writer.rollback()
            self.assertEqual(writer.execute('select path from pictures').fetchall(), [('committed',)])
        self.db.log_exception.assert_not_called()

    def test_wal_backup_local(self):
        self.exercise('backup', 'wal', False)

    def test_wal_backup_transfer(self):
        self.exercise('backup', 'wal', True)

    def test_wal_export_local(self):
        self.exercise('export', 'wal', False)

    def test_wal_export_transfer(self):
        self.exercise('export', 'wal', True)

    def test_delete_backup(self):
        self.exercise('backup', 'delete', False)

    def test_delete_export(self):
        self.exercise('export', 'delete', True)
