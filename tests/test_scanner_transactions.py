"""Real SQLite tests of the scanner's no-op and atomic update paths."""
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import call, patch

from test_scanner_connection_reuse import ScannerReuseTests as ReuseFixture
# Avoid exposing the imported TestCase as a discoverable class in this module.
setup_fixture = ReuseFixture.setUp
del ReuseFixture


class ScannerTransactionTests(unittest.TestCase):
    def setUp(self):
        setup_fixture(self)
        self.db = self.cls(self.path, copy=False, import_db=False)
        self.addCleanup(self.db.close)
        self.store = self.ns['_store_scanned_picture']
        self.old = {'doNotShow': {}, 'rotate': {}}
        self.stamp = (2026, 12, 9, '2026-12-09 00:00:00')
        self.trace = []
        self.db.conn.set_trace_callback(self.trace.append)

    def scan(self, names=(), path='photo.jpg'):
        self.store(self.db, path, self.stamp, names, self.old)

    def tags(self):
        return [r[0] for r in self.db.fetchall('SELECT name FROM people JOIN person ON person.id=person_id ORDER BY name')]

    def begins(self):
        return [s for s in self.trace if s.upper().startswith('BEGIN')]

    def writes(self):
        return [s for s in self.trace if s.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','REPLACE'))]

    def test_new_photo_and_people_one_commit(self):
        self.scan(['Alice','Bob','Alice'])
        self.assertEqual(self.tags(), ['Alice','Bob'])
        self.assertEqual(len(self.begins()), 1)
        self.assertEqual(self.trace.count('COMMIT'), 1)
        self.assertEqual(self.db.conn.execute('PRAGMA busy_timeout').fetchone()[0],5000)
        self.assertIn('PRAGMA busy_timeout=250', self.trace)
        self.assertFalse(self.db.conn.in_transaction)

    def test_unchanged_and_empty_tags_no_writes(self):
        self.scan(['Bob','Alice'])
        self.trace.clear()
        for names in (['Alice','Bob'], ['Bob','Alice','Bob'], []):
            self.scan(names)
        self.assertEqual(self.begins(), [])
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.tags(), ['Alice','Bob'])

    def test_many_unchanged_photos_read_only(self):
        for i in range(80):
            self.scan(['Alice'], f'{i}.jpg')
        self.trace.clear()
        for i in range(80):
            self.scan(['Alice'], f'{i}.jpg')
        self.assertEqual(self.begins(), [])
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0],80)

    def test_changed_tags_preserve_sync_metadata_and_input(self):
        self.scan(['Alice','Bob'])
        self.db.execute('UPDATE pictures SET rotation=90,rotation_mirror=1,show=0')
        self.trace.clear()
        names=['Bob','Carol']
        self.scan(names)
        self.assertEqual(names,['Bob','Carol'])
        self.assertEqual(self.tags(),['Bob','Carol'])
        self.assertEqual(tuple(self.db.fetchone('SELECT rotation,rotation_mirror,show FROM pictures')),(90,1,0))
        self.assertEqual(len(self.begins()),1)
        self.assertEqual(self.trace.count('COMMIT'),1)
        self.assertFalse(any(s.lower().startswith('insert or ignore into pictures') for s in self.writes()))

    def test_new_photo_rollback_on_tag_error(self):
        self.db.execute("CREATE TRIGGER reject_people BEFORE INSERT ON people BEGIN SELECT RAISE(ABORT,'tag failure'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError,'tag failure'):
            self.scan(['Alice'])
        for table in ('pictures','person','people'):
            self.assertEqual(self.db.fetchone('SELECT count(*) FROM '+table)[0],0)
        self.assertFalse(self.db.conn.in_transaction)

    def test_existing_photo_rollback_preserves_removed_tag(self):
        self.scan(['Alice'])
        self.db.execute("CREATE TRIGGER reject_people BEFORE INSERT ON people BEGIN SELECT RAISE(ABORT,'tag failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.scan(['Bob'])
        self.assertEqual(self.tags(),['Alice'])
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM person')[0],1)
        self.assertFalse(self.db.conn.in_transaction)

    def test_retry_begin_contention_and_restore_timeout(self):
        self.db.conn.execute('PRAGMA busy_timeout=0')
        with closing(sqlite3.connect(self.path,timeout=0)) as other:
            other.execute('BEGIN IMMEDIATE')
            # Release on the first retry, not on a timing assumption.
            with patch.object(self.ns['time'],'sleep',side_effect=lambda _:other.rollback()) as sleep:
                self.scan(['Alice'])
            self.assertEqual(sleep.call_args_list, [call(0.05), call(0.008)])
        self.assertEqual(self.tags(),['Alice'])
        self.assertEqual(len(self.begins()),2)
        self.assertEqual(self.db.conn.execute('PRAGMA busy_timeout').fetchone()[0],0)
        self.assertFalse(self.db.conn.in_transaction)

    def test_commit_contention_rolls_back_and_retries_whole_photo(self):
        self.db.conn.execute('PRAGMA busy_timeout=0')
        with closing(sqlite3.connect(self.path,timeout=0)) as reader:
            reader.execute('BEGIN')
            reader.execute('SELECT count(*) FROM pictures').fetchone()
            def release(delay):
                self.assertFalse(self.db.conn.in_transaction)
                if delay == 0.05:
                    self.assertEqual(reader.execute('SELECT count(*) FROM pictures').fetchone()[0],0)
                    reader.rollback()
                else:
                    self.assertEqual(reader.execute('SELECT count(*) FROM pictures').fetchone()[0],1)
            with patch.object(self.ns['time'],'sleep',side_effect=release) as sleep:
                self.scan(['Alice'])
            self.assertEqual(sleep.call_args_list, [call(0.05), call(0.008)])
        self.assertEqual(len(self.begins()),2)
        self.assertIn('ROLLBACK',self.trace)
        self.assertEqual(self.tags(),['Alice'])
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0],1)

    def test_persistent_contention_is_bounded(self):
        self.db.conn.execute('PRAGMA busy_timeout=0')
        with closing(sqlite3.connect(self.path,timeout=0)) as other:
            other.execute('BEGIN IMMEDIATE')
            with patch.object(self.ns['time'],'sleep') as sleep:
                with self.assertRaises(sqlite3.OperationalError):
                    self.scan(['Alice'])
            self.assertEqual(sleep.call_count,7)
        self.assertEqual(len(self.begins()),8)
        self.assertFalse(self.db.conn.in_transaction)
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0],0)
        self.ns['log_exception'].assert_called_once()

    def test_scheduled_scanner_recovers_after_old_write_limit(self):
        self.db.conn.execute('PRAGMA busy_timeout=0')
        token = self.db.scanner_reads.set(True)
        self.addCleanup(self.db.scanner_reads.reset, token)
        with closing(sqlite3.connect(self.path, timeout=0)) as other:
            other.execute('BEGIN IMMEDIATE')
            retries = []
            def release(delay):
                self.assertFalse(self.db.conn.in_transaction)
                if delay == 0.05:
                    retries.append(delay)
                    if len(retries) == 9:
                        other.rollback()
            with patch.object(self.ns['time'], 'sleep', side_effect=release):
                self.scan(['Alice'])
        self.assertEqual(len(self.begins()), 10)
        self.assertEqual(self.tags(), ['Alice'])
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0], 1)
        self.assertEqual(self.db.conn.execute('PRAGMA busy_timeout').fetchone()[0], 0)

    def test_scheduled_scanner_write_exhaustion_is_bounded(self):
        self.db.conn.execute('PRAGMA busy_timeout=0')
        token = self.db.scanner_reads.set(True)
        self.addCleanup(self.db.scanner_reads.reset, token)
        with closing(sqlite3.connect(self.path, timeout=0)) as other:
            other.execute('BEGIN IMMEDIATE')
            with patch.object(self.ns['time'], 'sleep') as sleep:
                with self.assertRaises(sqlite3.OperationalError):
                    self.scan(['Alice'])
            self.assertEqual(sleep.call_count, 39)
        self.assertEqual(len(self.begins()), 40)
        self.assertFalse(self.db.conn.in_transaction)
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0], 0)
        self.ns['log_exception'].assert_called_once()

    def test_recheck_after_independent_writer(self):
        self.scan(['Alice'])
        original=self.db.fetchall
        def race(*args):
            result=original(*args)
            with closing(sqlite3.connect(self.path)) as other:
                other.execute('UPDATE pictures SET rotation=180,show=0,rotation_mirror=1')
                other.execute("UPDATE person SET name='Bob'")
                other.commit()
            return result
        self.trace.clear()
        with patch.object(self.db,'fetchall',side_effect=race):
            self.scan(['Bob'])
        self.assertEqual(self.tags(),['Bob'])
        self.assertEqual(tuple(self.db.fetchone('SELECT rotation,show,rotation_mirror FROM pictures')),(180,0,1))
        self.assertEqual(self.writes(),[])

    def test_caller_transaction_never_committed_or_rolled_back(self):
        self.db.conn.execute('BEGIN')
        self.db.conn.execute("INSERT INTO person(name) VALUES ('pending')")
        with self.assertRaisesRegex(RuntimeError,'idle'):
            self.scan(['Alice'])
        self.assertTrue(self.db.conn.in_transaction)
        self.assertEqual(self.db.fetchone('SELECT name FROM person')[0],'pending')
        self.db.conn.rollback()
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM person')[0],0)

    def test_logging_outside_photo_transaction(self):
        original=self.ns['_sync_scan_people']
        def wrapped(*args):
            self.assertTrue(self.db.conn.in_transaction)
            return original(*args)
        def check(*_):
            self.assertFalse(self.db.conn.in_transaction)
        self.ns['logger'].debug.side_effect=check
        with patch.dict(self.ns,{'_sync_scan_people':wrapped}):
            self.scan(['Alice'])
        self.assertFalse(self.db.conn.in_transaction)

    def test_ignored_insert_is_not_treated_as_success(self):
        self.db.execute("CREATE TRIGGER ignore_photo BEFORE INSERT ON pictures BEGIN SELECT RAISE(IGNORE); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'not stored'):
            self.scan(['Alice'])
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0], 0)
        self.assertFalse(self.db.conn.in_transaction)

    def test_failed_transaction_cleanup_never_retries(self):
        # Model a connection whose transaction context cannot roll back.
        from unittest.mock import MagicMock
        real = self.db.conn
        conn = MagicMock()
        conn.in_transaction = False
        conn.total_changes = 0
        error = sqlite3.OperationalError('database is locked')
        def begin(*args):
            conn.in_transaction = True
            raise error
        conn.execute.side_effect = begin
        self.db.conn = conn
        try:
            with patch.object(self.db, 'fetchall', return_value=[]), \
                    patch.object(self.ns['time'], 'sleep') as sleep:
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    self.scan(['Alice'])
                self.assertIs(caught.exception, error)
                sleep.assert_not_called()
                conn.execute.assert_called_once_with('BEGIN IMMEDIATE')
        finally:
            self.db.conn = real

if __name__=='__main__':
    unittest.main(verbosity=2)
