"""Real SQLite process contention and cursor cleanup regression tests."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from test_support import load_database


WRITER = '''import sqlite3, sys
from contextlib import closing
with closing(sqlite3.connect(sys.argv[1], timeout=0)) as conn:
    conn.execute("BEGIN EXCLUSIVE")
    print("locked", flush=True)
    sys.stdin.readline()
    conn.rollback()
'''


class CatalogReadRetryTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = str(Path(temp.name) / 'catalog.db')
        self.db.IMPORT_DIR = None
        with self.connect() as conn:
            conn.execute("INSERT INTO person(name) VALUES (?)", ('Alice',))

    def connect(self, **kwargs):
        return self.db.Connection(self.path, copy=False, import_db=False, **kwargs)

    @contextmanager
    def writer(self):
        proc = subprocess.Popen([sys.executable, '-u', '-c', WRITER, self.path],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(proc.stdout.readline().strip(), 'locked')
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.communicate(timeout=5)

    def release(self, proc):
        proc.stdin.write('\n')
        proc.stdin.flush()
        self.assertEqual(proc.wait(), 0)

    def test_schema_read_recovers_after_writer(self):
        with self.writer() as proc:
            with patch.object(self.db.time, 'sleep', side_effect=lambda _: self.release(proc)) as sleep:
                with self.connect(timeout=0) as conn:
                    self.assertEqual(conn.fetchone('SELECT name FROM person')[0], 'Alice')
                sleep.assert_called_once_with(0.05)
        self.db.log_exception.assert_not_called()

    def test_fetch_retries_then_returns_rows(self):
        for method in ('fetchone', 'fetchall', 'select'):
            with self.subTest(method=method), self.connect(timeout=0) as conn, self.writer() as proc:
                with patch.object(self.db.time, 'sleep', side_effect=lambda _: self.release(proc)) as sleep:
                    result = getattr(conn, method)('SELECT name FROM person WHERE name=?', ('Alice',))
                    if method == 'select':
                        with result as cursor:
                            self.assertEqual(cursor.fetchone()[0], 'Alice')
                    elif method == 'fetchone':
                        self.assertEqual(result[0], 'Alice')
                    else:
                        self.assertEqual([row[0] for row in result], ['Alice'])
                    sleep.assert_called_once_with(0.05)
                self.assertEqual(conn.conn.execute('PRAGMA busy_timeout').fetchone()[0], 0)
        self.db.log_exception.assert_not_called()

    def test_persistent_lock_is_bounded_and_timeout_restored(self):
        with self.connect(timeout=5) as conn, self.writer() as proc:
            start = time.monotonic()
            with self.assertRaises(sqlite3.OperationalError) as caught:
                conn.fetchall('SELECT name FROM person')
            elapsed = time.monotonic() - start
            self.assertTrue(self.db.is_catalog_locked(caught.exception))
            self.assertLess(elapsed, 4, f'busy read took {elapsed:.3f} seconds')
            self.assertEqual(conn.conn.execute('PRAGMA busy_timeout').fetchone()[0], 5000)
            self.db.log_exception.assert_called_once_with(caught.exception)
            self.release(proc)
            self.assertEqual(conn.fetchone('SELECT name FROM person')[0], 'Alice')

    def test_gui_read_fails_fast(self):
        with self.connect(timeout=5) as conn, self.writer() as proc:
            token = self.db.display_handles_catalog_locks.set(True)
            try:
                start = time.monotonic()
                with patch.object(self.db.time, 'sleep') as sleep, self.assertRaises(sqlite3.OperationalError):
                    conn.fetchone('SELECT name FROM person')
                sleep.assert_not_called()
                self.assertLess(time.monotonic() - start, 1)
                self.assertEqual(conn.conn.execute('PRAGMA busy_timeout').fetchone()[0], 5000)
                self.release(proc)
                self.assertEqual(conn.fetchone('SELECT name FROM person')[0], 'Alice')
            finally:
                self.db.display_handles_catalog_locks.reset(token)

    def test_scanner_recovers_beyond_background_budget(self):
        with self.writer() as proc:
            token = self.db.Connection.scanner_reads.set(True)
            try:
                retries = []
                def release_later(delay):
                    retries.append(delay)
                    if len(retries) == 5:
                        self.release(proc)
                with patch.object(self.db.time, 'sleep', side_effect=release_later):
                    with self.connect(timeout=0) as conn:
                        self.assertEqual(conn.fetchone('SELECT name FROM person')[0], 'Alice')
                self.assertEqual(retries, [0.05] * 5)
            finally:
                self.db.Connection.scanner_reads.reset(token)
        self.db.log_exception.assert_not_called()

    def test_scanner_persistent_lock_is_bounded(self):
        with self.connect(timeout=0) as conn, self.writer():
            token = self.db.Connection.scanner_reads.set(True)
            try:
                with patch.object(self.db.time, 'sleep') as sleep:
                    with self.assertRaises(sqlite3.OperationalError):
                        conn.fetchone('SELECT name FROM person')
                    self.assertEqual(sleep.call_count, 39)
            finally:
                self.db.Connection.scanner_reads.reset(token)
        self.assertFalse(self.db.Connection.scanner_reads.get())

    def test_nonlock_error_is_not_retried(self):
        with self.connect() as conn, patch.object(self.db.time, 'sleep') as sleep:
            with self.assertRaises(sqlite3.OperationalError) as caught:
                conn.fetchall('SELECT * FROM nonexistent_table')
            sleep.assert_not_called()
            self.assertFalse(self.db.is_catalog_locked(caught.exception))
            self.db.log_exception.assert_called_once_with(caught.exception)
            self.assertEqual(conn.conn.execute('PRAGMA busy_timeout').fetchone()[0], 5000)

    def test_cursor_cleanup_on_execute_and_fetch_errors(self):
        error = sqlite3.OperationalError('database is locked')
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        for method, failing in (('fetchone', 'execute'), ('fetchone', 'fetchone'), ('fetchall', 'fetchall')):
            with self.subTest(method=method, failing=failing):
                conn = self.db.Connection.__new__(self.db.Connection)
                conn.conn = Mock(in_transaction=False)
                first, second = Mock(), Mock()
                getattr(first, failing).side_effect = error
                conn.conn.cursor.side_effect = [first, second]
                with patch.object(self.db.time, 'sleep') as sleep:
                    self.assertIs(getattr(conn, method)('SELECT 1'), getattr(second, method).return_value)
                    sleep.assert_called_once_with(0.05)
                first.close.assert_called_once_with()
                second.close.assert_called_once_with()
        self.db.log_exception.assert_not_called()

    def test_active_transaction_does_not_retry(self):
        conn = self.db.Connection.__new__(self.db.Connection)
        conn.conn = Mock(in_transaction=True)
        error = sqlite3.OperationalError('database is locked')
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        conn.conn.cursor.return_value.execute.side_effect = error
        with patch.object(self.db.time, 'sleep') as sleep, self.assertRaises(sqlite3.OperationalError):
            conn.fetchone('SELECT 1')
        sleep.assert_not_called()
        conn.conn.cursor.return_value.close.assert_called_once_with()
        self.db.log_exception.assert_called_once_with(error)

    def test_lower_busy_timeout_is_preserved(self):
        with self.connect(timeout=0.1) as conn:
            self.assertEqual(conn.fetchone('SELECT name FROM person')[0], 'Alice')
            self.assertEqual(conn.conn.execute('PRAGMA busy_timeout').fetchone()[0], 100)


if __name__ == '__main__':
    unittest.main()
