"""Controlled journal-mode exercises on private, real application catalogs."""
from contextlib import closing
import datetime
import sqlite3
from unittest.mock import Mock, patch

import unittest
from test_support import load_database, temporary_root
import wal_host_probe


class WalControlledTests(unittest.TestCase):
    def setUp(self):
        self.root = temporary_root(self)

    def test_disposable_host_probe(self):
        wal_host_probe.probe(self.root)
        assert list(self.root.iterdir()) == []

    def test_probe_rejects_unsuitable_filesystem_0(self):
        with patch.object(wal_host_probe, "filesystem", return_value='cifs'):
            with self.assertRaisesRegex(RuntimeError, "Unsupported"):
                wal_host_probe.probe(self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_probe_rejects_unsuitable_filesystem_1(self):
        with patch.object(wal_host_probe, "filesystem", return_value='nfs'):
            with self.assertRaisesRegex(RuntimeError, "Unsupported"):
                wal_host_probe.probe(self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_probe_rejects_unsuitable_filesystem_2(self):
        with patch.object(wal_host_probe, "filesystem", return_value='fuse.rclone'):
            with self.assertRaisesRegex(RuntimeError, "Unsupported"):
                wal_host_probe.probe(self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_probe_rejects_unsuitable_filesystem_3(self):
        with patch.object(wal_host_probe, "filesystem", return_value='ext4\noverlay'):
            with self.assertRaisesRegex(RuntimeError, "Unsupported"):
                wal_host_probe.probe(self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_probe_refuses_file(self):
        target = self.root / 'existing.db'
        target.write_bytes(b'leave unchanged')
        with self.assertRaisesRegex(RuntimeError, 'directory'):
            wal_host_probe.probe(target)
        assert target.read_bytes() == b'leave unchanged'

    def test_existing_catalog_explicit_round_trip(self):
        db = load_database()
        path = self.root / 'frame.db'
        with db.Connection(path, copy=False, import_db=False) as conn:
            conn.execute('INSERT INTO pictures(path,rotation,show) VALUES (?,?,?)', ('existing.jpg', 90, 1))
            original = tuple(conn.fetchone('SELECT * FROM pictures'))
            assert conn.fetchone('PRAGMA journal_mode')[0] == 'delete'
        db.Connection.configure_journal({'DATABASE_JOURNAL_MODE': 'WAL'}, path)
        with db.Connection(path, copy=False, import_db=False) as conn:
            assert conn.fetchone('PRAGMA journal_mode')[0] == 'delete'
        for requested in ('wal', 'delete'):
            with closing(sqlite3.connect(path)) as offline:
                assert offline.execute('PRAGMA journal_mode=' + requested).fetchone()[0] == requested
            with db.Connection(path, copy=False, import_db=False) as conn:
                assert conn.fetchone('PRAGMA journal_mode')[0] == requested
                assert tuple(conn.fetchone('SELECT * FROM pictures')) == original
                assert conn.fetchone('PRAGMA integrity_check')[0] == 'ok'

    def test_scanner_and_gui_with_pinned_wal_reader(self):
        db = load_database()
        db.logger = Mock()
        db.IMPORT_DIR = None
        path = self.root / 'frame.db'
        db.Connection.configure_journal({'DATABASE_JOURNAL_MODE': 'WAL'}, path)
        with db.Connection(path, copy=False, import_db=False) as conn:
            conn.execute('INSERT INTO pictures(path,rotation,show) VALUES (?,?,?)', ('existing.jpg', 0, 1))
        with closing(sqlite3.connect(path, timeout=0)) as snapshot:
            snapshot.execute('BEGIN')
            assert snapshot.execute('SELECT count(*) FROM pictures').fetchone() == (1,)
            with db._scanner_connections(path) as get:
                with get() as scanner:
                    assert scanner.fetchone('PRAGMA journal_mode')[0] == 'wal'
                    for n in range(20):
                        original_sync = db._sync_scan_people
                        def during_write(conn, rowid, names):
                            assert conn.conn.in_transaction
                            token = db.display_handles_catalog_locks.set(True)
                            try:
                                # Actual slideshow read while scanner owns its write transaction.
                                assert db.fetchone(path, 'SELECT count(*) FROM pictures')[0] == n + 1
                            finally:
                                db.display_handles_catalog_locks.reset(token)
                            return original_sync(conn, rowid, names)
                        with patch.object(db, '_sync_scan_people', side_effect=during_write) as hook:
                            db._store_scanned_picture(scanner, f'new-{n}.jpg',
                                (2020, 1, 1, datetime.datetime(2020, 1, 1)), ('Test Person',),
                                {'doNotShow': [], 'rotate': {}}, write_pause=0)
                        hook.assert_called_once()
                        # GUI fast path uses its own connection and no import/backup.
                        token = db.display_handles_catalog_locks.set(True)
                        try:
                            with db._catalog_access(), db._catalog_connection(path) as gui:
                                assert gui.fetchone('SELECT count(*) FROM pictures')[0] == n + 2
                                assert gui.fetchone('PRAGMA busy_timeout')[0] == 0
                        finally:
                            db.display_handles_catalog_locks.reset(token)
                    assert not scanner.conn.in_transaction
                    assert snapshot.execute('SELECT count(*) FROM pictures').fetchone() == (1,)
                    assert scanner.fetchone('PRAGMA wal_checkpoint(TRUNCATE)')[0] == 1
                    snapshot.rollback()
                    assert scanner.fetchone('PRAGMA wal_checkpoint(TRUNCATE)')[:] == (0, 0, 0)
                    assert scanner.fetchone('SELECT count(*) FROM people')[0] == 20
                    assert scanner.fetchone('PRAGMA integrity_check')[0] == 'ok'
        with db.Connection(path, copy=False, import_db=False) as conn:
            assert conn.fetchone('SELECT count(*) FROM pictures')[0] == 21
