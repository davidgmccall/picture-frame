"""Verify restoration into disposable WAL catalogs."""
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import patch

from test_catalog_restore import CatalogRestoreTests
from test_sync_restore import RestoreTests
from pictureframe import sync_restore as rs
from pictureframe import sync_consumer as sc


class WalLegacyRestoreTests(CatalogRestoreTests):
    def setUp(self):
        super().setUp()
        with closing(sqlite3.connect(self.dest)) as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')

    def assert_catalog(self, names):
        self.assertEqual(self.dest.stat().st_ino, self.inode)
        with closing(sqlite3.connect(self.dest)) as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual([r[0] for r in conn.execute('SELECT name FROM person ORDER BY name')], names)
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'wal')

    def test_reader_contention_preserves_catalog_and_recovers(self):
        with closing(sqlite3.connect(self.dest)) as reader:
            reader.execute('BEGIN')
            self.assertEqual(reader.execute('SELECT name FROM person').fetchall(), [('original',)])
            self.restore()
            self.assert_catalog(['incoming'])
            self.assertEqual(reader.execute('SELECT name FROM person').fetchall(), [('original',)])
            reader.rollback()
            self.assertEqual(reader.execute('SELECT name FROM person').fetchall(), [('incoming',)])


class WalHistoryRestoreTests(RestoreTests):
    def setUp(self):
        super().setUp()
        with self.conn() as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')

    def restore(self):
        super().restore()
        with self.conn() as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_preserves_all_history_and_winning_metadata(self):
        msg = self.setup_history()
        before = self.state()
        inode = self.dest.stat().st_ino
        with self.conn(self.src) as source:
            source.execute("UPDATE person SET name='restored'")
            source.execute("UPDATE pictures SET lastShownTS='restored'")
            source.commit()
        self.restore()
        after = self.state()
        self.assertEqual({k:v for k,v in before.items() if k.startswith('sync_')},
                         {k:v for k,v in after.items() if k.startswith('sync_')})
        self.assertEqual(after['pictures'][0][2:5], (90, 1, 0))
        self.assertEqual(after['pictures'][0][-1], 'restored')
        self.assertEqual(after['text_keeps'], [('all/a.jpg',)])
        self.assertEqual(after['person'], [(1, 'restored')])
        self.assertEqual(self.dest.stat().st_ino, inode)
        with self.conn() as conn:
            self.assertEqual(sc.consume_message(conn, msg, recipient='a', catalog='frame.db'), sc.DUPLICATE)

    def test_reader_contention_rolls_back_then_recovers(self):
        self.setup_history()
        with self.conn(self.src) as source:
            source.execute("UPDATE person SET name='restored'")
            source.commit()
        with self.conn() as reader:
            reader.execute('BEGIN')
            self.assertEqual(reader.execute('SELECT name FROM person').fetchall(), [('old',)])
            self.restore()
            self.assertEqual(reader.execute('SELECT name FROM person').fetchall(), [('old',)])
            self.assertEqual(self.state()['person'], [(1, 'restored')])
            reader.rollback()
            self.assertEqual(reader.execute('SELECT name FROM person').fetchall(), [('restored',)])

# Avoid collecting imported base classes a second time.
del CatalogRestoreTests, RestoreTests
