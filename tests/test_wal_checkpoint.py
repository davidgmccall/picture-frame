"""Checkpoint behavior with disposable catalogs and independent connections."""
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from test_support import load_database, temporary_root


class WalCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        self.root = temporary_root(self)
        self.path = self.root / 'active.db'
        with self.db.Connection(str(self.path), copy=False, import_db=False):
            pass
        self.writer = sqlite3.connect(self.path, timeout=0)
        self.addCleanup(self.writer.close)
        self.assertEqual(self.writer.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
        self.writer.execute('CREATE TABLE checkpoint_probe (id INTEGER PRIMARY KEY, payload BLOB)')
        self.writer.execute('INSERT INTO checkpoint_probe VALUES (1, zeroblob(4096))')
        self.writer.commit()
        self.wal = Path(str(self.path) + '-wal')
        self.checkpoint('TRUNCATE')

    def checkpoint(self, mode='PASSIVE'):
        with closing(sqlite3.connect(self.path, timeout=0)) as conn:
            return conn.execute('PRAGMA wal_checkpoint(' + mode + ')').fetchone()

    def write(self, count):
        for _ in range(count):
            self.writer.execute('UPDATE checkpoint_probe SET payload=randomblob(4096)')
            self.writer.commit()

    def test_default_autocheckpoint_and_reuse(self):
        self.assertEqual(self.writer.execute('PRAGMA wal_autocheckpoint').fetchone()[0], 1000)
        self.write(1500)
        page = self.writer.execute('PRAGMA page_size').fetchone()[0]
        self.assertLessEqual(self.wal.stat().st_size, 32 + 1010 * (page + 24))
        self.assertEqual(self.checkpoint('TRUNCATE'), (0, 0, 0))
        self.assertEqual(self.wal.stat().st_size, 0)

    def test_pinned_reader_growth_and_recovery(self):
        self.writer.execute('PRAGMA wal_autocheckpoint=8')
        with closing(sqlite3.connect(self.path, timeout=0)) as reader:
            reader.execute('BEGIN')
            original = reader.execute('SELECT payload FROM checkpoint_probe').fetchone()
            self.write(40)
            busy, frames, done = self.checkpoint()
            self.assertEqual(busy, 0)
            self.assertGreater(frames, 8)
            self.assertLess(done, frames)
            self.assertEqual(reader.execute('SELECT payload FROM checkpoint_probe').fetchone(), original)
            self.assertEqual(self.checkpoint('TRUNCATE')[0], 1)
            reader.rollback()
            self.assertNotEqual(reader.execute('SELECT payload FROM checkpoint_probe').fetchone(), original)
        busy, frames, done = self.checkpoint()
        self.assertEqual((busy, frames), (0, done))
        size = self.wal.stat().st_size
        self.write(40)
        self.assertLessEqual(self.wal.stat().st_size, size)
        self.assertEqual(self.checkpoint('TRUNCATE'), (0, 0, 0))
        self.assertEqual(self.wal.stat().st_size, 0)
        self.assertEqual(self.writer.execute('PRAGMA integrity_check').fetchone(), ('ok',))

    def test_application_materialized_reads_release_snapshot(self):
        with self.db.Connection(str(self.path), copy=False, import_db=False) as reader:
            reader.fetchall('SELECT payload FROM checkpoint_probe')
            self.write(20)
            busy, frames, done = self.checkpoint()
            self.assertEqual((busy, frames), (0, done))
            reader.fetchone('SELECT payload FROM checkpoint_probe')
            self.write(20)
            self.assertEqual(self.checkpoint('TRUNCATE'), (0, 0, 0))

    def test_passive_checkpoint_during_writer_transaction(self):
        self.write(10)
        self.writer.execute('BEGIN IMMEDIATE')
        self.writer.execute('UPDATE checkpoint_probe SET payload=randomblob(4096)')
        self.assertEqual(self.checkpoint()[0], 0)
        self.assertTrue(self.writer.in_transaction)
        self.writer.rollback()
        self.assertEqual(self.checkpoint('TRUNCATE'), (0, 0, 0))
