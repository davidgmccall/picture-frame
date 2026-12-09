"""Verify transfer snapshot journal mode and failure preservation on temporary DBs."""
from contextlib import closing, contextmanager
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch
from test_support import load_database


class CatalogSnapshotDeleteTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        directory = tempfile.TemporaryDirectory(prefix='db7a-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / 'source.db'
        self.inbox = self.root / 'inbox'
        self.inbox.mkdir()
        self.dest = self.inbox / (self.db.HOSTNAME + self.source.name)
        self.db.IMPORT_DIR = str(self.inbox)
        with self.db.Connection(str(self.source), copy=False, import_db=False) as conn:
            conn.execute('INSERT INTO person(name) VALUES (?)', ('baseline',))

    @contextmanager
    def wal_source(self):
        with closing(sqlite3.connect(self.source)) as writer:
            self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute("INSERT INTO person(name) VALUES ('committed')")
            writer.commit()
            self.assertGreater(Path(str(self.source) + '-wal').stat().st_size, 0)
            writer.execute("INSERT INTO person(name) VALUES ('pending')")
            yield writer
            writer.rollback()

    def assert_snapshot(self, expected):
        self.assertTrue(self.dest.is_file())
        for suffix in ('-wal', '-shm', '-journal'):
            self.assertFalse(Path(str(self.dest) + suffix).exists())
        isolated = self.root / 'isolated.db'
        shutil.copyfile(self.dest, isolated)
        with closing(sqlite3.connect(isolated)) as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual([r[0] for r in conn.execute('SELECT name FROM person ORDER BY name')], expected)

    def publish(self, method):
        if method == 'backup':
            with self.db.Connection(str(self.source), copy=False, import_db=False) as conn:
                conn.backup()
        else:
            self.db.copy(str(self.source), str(self.dest))

    def test_backup_wal_to_delete(self):
        with self.wal_source() as writer:
            self.publish('backup')
            self.assert_snapshot(['baseline', 'committed'])
            self.assertEqual(writer.execute('PRAGMA journal_mode').fetchone()[0], 'wal')

    def test_copy_wal_to_delete(self):
        with self.wal_source() as writer:
            self.publish('copy')
            self.assert_snapshot(['baseline', 'committed'])
            self.assertEqual(writer.execute('PRAGMA journal_mode').fetchone()[0], 'wal')

    def test_delete_sources_remain_delete(self):
        for method in ('backup', 'copy'):
            with self.subTest(method=method):
                self.publish(method)
                self.assert_snapshot(['baseline'])
                with closing(sqlite3.connect(self.source)) as conn:
                    self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'delete')

    def test_backup_failure_preserves_published_snapshot(self):
        self.publish('backup')
        before = self.dest.read_bytes()
        with patch.object(self.db, '_normalize_transfer_snapshot', side_effect=sqlite3.DatabaseError('normalization failed')):
            with self.assertRaisesRegex(sqlite3.DatabaseError, 'normalization failed'):
                self.publish('backup')
        self.assertEqual(self.dest.read_bytes(), before)
        self.assertEqual(list(self.inbox.iterdir()), [self.dest])

    def test_copy_failure_preserves_published_snapshot(self):
        self.publish('copy')
        before = self.dest.read_bytes()
        self.db.log_exception.reset_mock()
        with patch.object(self.db, '_normalize_transfer_snapshot', side_effect=sqlite3.DatabaseError('normalization failed')):
            self.publish('copy')
        self.db.log_exception.assert_called_once()
        self.assertEqual(self.dest.read_bytes(), before)
        self.assertEqual(list(self.inbox.iterdir()), [self.dest])

    def test_normalizer_rejects_unexpected_mode(self):
        for result in (None, ('wal',)):
            with self.subTest(result=result):
                conn = Mock()
                conn.execute.return_value.fetchone.return_value = result
                with patch.object(self.db, '_verify_integrity') as integrity:
                    with self.assertRaisesRegex(sqlite3.DatabaseError, 'normalize'):
                        self.db._normalize_transfer_snapshot(conn)
                    integrity.assert_not_called()

    def test_integrity_failure_propagates(self):
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = ('delete',)
        with patch.object(self.db, '_verify_integrity', side_effect=sqlite3.DatabaseError('integrity')):
            with self.assertRaisesRegex(sqlite3.DatabaseError, 'integrity'):
                self.db._normalize_transfer_snapshot(conn)
