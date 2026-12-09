"""DB5: integration-style SQLite tests using only disposable local catalogs."""
from contextlib import closing, contextmanager
from pathlib import Path
import selectors
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from test_support import load_database


HOLDER = '''import fcntl, sqlite3, sys
from contextlib import closing
path, mode, action = sys.argv[1:]
with open(path + '.scan.lock', 'a+b') as lock, closing(sqlite3.connect(path, timeout=2)) as db:
    if action == 'scanner':
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    db.execute('BEGIN ' + mode)
    db.execute('INSERT INTO person(name) VALUES (?)', ('child-pending',))
    print('ready', flush=True)
    if sys.stdin.readline().strip() == 'commit':
        db.commit()
    else:
        db.rollback()
'''
STRESS = '''import sqlite3, sys
from contextlib import closing
path, prefix, count = sys.argv[1:]
with closing(sqlite3.connect(path, timeout=5)) as db:
    print('ready', flush=True)
    if sys.stdin.readline().strip() != 'start':
        raise SystemExit(2)
    for i in range(int(count)):
        with db:
            db.execute('INSERT INTO person(name) VALUES (?)', (f'{prefix}-{i}',))
        db.execute('SELECT count(*) FROM person').fetchone()
'''


class CatalogMultiprocessTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        temp = tempfile.TemporaryDirectory(prefix='picture-frame-db5-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = str(self.root / 'catalog.db')
        self.db.IMPORT_DIR = None
        with self.connect() as conn:
            conn.execute('INSERT INTO person(name) VALUES (?)', ('baseline',))
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'delete')

    def connect(self, **kwargs):
        return self.db.Connection(self.path, copy=False, import_db=False, **kwargs)

    @contextmanager
    def child(self, code, *args):
        proc = subprocess.Popen([sys.executable, '-u', '-c', code, self.path, *args],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(10), 'child readiness timed out')
                self.assertEqual(proc.stdout.readline().strip(), 'ready')
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.communicate(timeout=10)

    def command(self, proc, message):
        proc.stdin.write(message + '\n')
        proc.stdin.flush()

    def finish(self, proc, message):
        self.command(proc, message)
        self.assertEqual(proc.wait(timeout=10), 0)

    @contextmanager
    def retry_hook(self, callback):
        # Replace the module reference, not the global time.sleep used by
        # subprocess.wait(timeout=...).
        clock = Mock(wraps=time)
        clock.sleep.side_effect = callback
        with patch.object(self.db, 'time', clock):
            yield clock.sleep

    def names(self, path=None):
        with closing(sqlite3.connect(path or self.path, timeout=2)) as conn:
            return [row[0] for row in conn.execute('SELECT name FROM person ORDER BY name')]

    def integrity(self, path=None):
        with closing(sqlite3.connect(path or self.path, timeout=2)) as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchall(), [('ok',)])

    def test_scanner_lock_and_sqlite_lock_release_after_kill(self):
        alias = self.root / 'alias.db'
        alias.symlink_to(self.path)
        with self.child(HOLDER, 'EXCLUSIVE', 'scanner') as proc:
            with self.db.scanner_process_lock(alias) as acquired:
                self.assertFalse(acquired)
            token = self.db.display_handles_catalog_locks.set(True)
            try:
                start = time.monotonic()
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    self.db.check_catalog_readable(self.path)
                self.assertTrue(self.db.is_catalog_locked(caught.exception))
                self.assertLess(time.monotonic() - start, 2)
                proc.kill()
                proc.wait(timeout=10)
                self.db.check_catalog_readable(self.path)
            finally:
                self.db.display_handles_catalog_locks.reset(token)
        with self.db.scanner_process_lock(alias) as acquired:
            self.assertTrue(acquired)
        self.assertEqual(self.names(), ['baseline'])
        self.integrity()

    def test_reserved_writer_allows_gui_reads_but_not_gui_writes(self):
        with self.child(HOLDER, 'IMMEDIATE', 'writer') as proc:
            token = self.db.display_handles_catalog_locks.set(True)
            try:
                self.assertEqual(self.db._run_locked(self.path, lambda c: c.fetchone('SELECT count(*) FROM person'))[0], 1)
                start = time.monotonic()
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    self.db._run_locked(self.path, lambda c: c.commit('INSERT INTO person(name) VALUES (?)', ('gui',)))
                self.assertTrue(self.db.is_catalog_locked(caught.exception))
                self.assertLess(time.monotonic() - start, 2)
                self.finish(proc, 'commit')
                self.db._run_locked(self.path, lambda c: c.commit('INSERT INTO person(name) VALUES (?)', ('gui',)))
            finally:
                self.db.display_handles_catalog_locks.reset(token)
        self.assertEqual(self.names(), ['baseline', 'child-pending', 'gui'])
        self.integrity()

    def test_read_recovery_after_exclusive_writer_commits(self):
        with self.connect(timeout=0) as conn, self.child(HOLDER, 'EXCLUSIVE', 'writer') as proc:
            with self.retry_hook(lambda _: self.finish(proc, 'commit')) as sleep:
                rows = conn.fetchall('SELECT name FROM person ORDER BY name')
            sleep.assert_called_once_with(0.05)
            self.assertEqual([row[0] for row in rows], ['baseline', 'child-pending'])
            self.assertEqual(conn.conn.execute('PRAGMA busy_timeout').fetchone()[0], 0)
        self.integrity()

    def test_write_retry_rolls_back_entire_failed_batch(self):
        with self.connect(timeout=0) as conn, self.child(HOLDER, 'IMMEDIATE', 'writer') as proc:
            statements = [('INSERT INTO person(name) VALUES (?)', ('batch-a',)),
                          ('INSERT INTO person(name) VALUES (?)', ('batch-b',))]
            def release(delay):
                self.assertEqual(delay, 0.1)
                self.assertFalse(conn.conn.in_transaction)
                self.finish(proc, 'commit')
            with self.retry_hook(release) as sleep:
                conn.commit(tries=2, statements=statements)
            sleep.assert_called_once_with(0.1)
        self.assertEqual(self.names(), ['baseline', 'batch-a', 'batch-b', 'child-pending'])
        self.integrity()

    def test_persistent_exclusive_lock_is_bounded_and_recovers(self):
        with self.connect(timeout=5) as conn, self.child(HOLDER, 'EXCLUSIVE', 'writer') as proc:
            start = time.monotonic()
            with self.assertRaises(sqlite3.OperationalError) as caught:
                conn.fetchone('SELECT count(*) FROM person')
            elapsed = time.monotonic() - start
            self.assertTrue(self.db.is_catalog_locked(caught.exception))
            self.assertLess(elapsed, 4, f'bounded read took {elapsed:.3f}s')
            self.assertEqual(conn.conn.execute('PRAGMA busy_timeout').fetchone()[0], 5000)
            self.finish(proc, 'rollback')
            self.assertEqual(conn.fetchone('SELECT count(*) FROM person')[0], 1)
            print(f'\nDB5 measured bounded-read failure: {elapsed:.3f}s', flush=True)
        self.integrity()

    def test_copy_snapshot_excludes_uncommitted_changes(self):
        dest = self.root / 'snapshot.db'
        with self.child(HOLDER, 'IMMEDIATE', 'writer') as proc:
            self.db.copy(self.path, str(dest))
            self.assertTrue(dest.is_file(), 'copy failed to publish snapshot')
            self.assertEqual(self.names(dest), ['baseline'])
            self.integrity(dest)
            self.finish(proc, 'commit')
        self.db.copy(self.path, str(dest))
        self.assertEqual(self.names(dest), ['baseline', 'child-pending'])
        self.integrity(dest)
        self.integrity()

    def test_connection_backup_excludes_uncommitted_changes(self):
        inbox = self.root / 'inbox'
        inbox.mkdir()
        self.db.IMPORT_DIR = str(inbox)
        dest = inbox / (self.db.HOSTNAME + Path(self.path).name)
        with self.connect() as conn, self.child(HOLDER, 'IMMEDIATE', 'writer') as proc:
            conn.backup()
            self.assertEqual(self.names(dest), ['baseline'])
            self.integrity(dest)
            self.finish(proc, 'commit')
            conn.backup()
        self.assertEqual(self.names(dest), ['baseline', 'child-pending'])
        self.integrity(dest)
        self.integrity()

    def test_import_merge_waits_for_writer_and_preserves_metadata(self):
        inbox = self.root / 'inbox'
        inbox.mkdir()
        self.db.IMPORT_DIR = str(inbox)
        imported = self.root / 'import.db'
        with self.db.Connection(str(imported), copy=False, import_db=False) as source:
            source.execute('INSERT INTO pictures(path, rotation, show) VALUES (?, ?, ?)', ('photo.jpg', 90, 0))
            source.execute('INSERT INTO text_keeps(path) VALUES (?)', ('photo.jpg',))
        with self.connect(timeout=0) as conn, self.child(HOLDER, 'IMMEDIATE', 'writer') as proc:
            def release(delay):
                self.assertEqual(delay, 0.1)
                self.assertFalse(conn.conn.in_transaction)
                self.finish(proc, 'commit')
            with self.retry_hook(release) as sleep:
                self.db.merge_db(conn, str(imported), remove=False)
            sleep.assert_called_once_with(0.1)
            row = conn.fetchone('SELECT path, rotation, show FROM pictures')
            self.assertEqual(tuple(row), ('photo.jpg', 90, 0))
            self.assertEqual(conn.fetchone('SELECT path FROM text_keeps')[0], 'photo.jpg')
        self.assertEqual(self.names(), ['baseline', 'child-pending'])
        self.integrity()
        self.integrity(inbox / (self.db.HOSTNAME + Path(self.path).name))
        self.assertTrue(imported.exists())

    def test_concurrent_read_write_stress_preserves_every_update(self):
        count = 40
        start = time.monotonic()
        with self.child(STRESS, 'a', str(count)) as a, self.child(STRESS, 'b', str(count)) as b:
            self.command(a, 'start')
            self.command(b, 'start')
            with self.connect(timeout=0.1) as conn:
                for i in range(count):
                    conn.commit('INSERT INTO person(name) VALUES (?)', (f'parent-{i}',), tries=20)
                    self.assertGreaterEqual(conn.fetchone('SELECT count(*) FROM person')[0], i + 2)
            self.assertEqual(a.wait(timeout=15), 0)
            self.assertEqual(b.wait(timeout=15), 0)
        expected = {'baseline'} | {f'{prefix}-{i}' for prefix in ('a', 'b', 'parent') for i in range(count)}
        self.assertEqual(set(self.names()), expected)
        self.assertEqual(len(self.names()), 1 + 3 * count)
        self.integrity()
        print(f'\nDB5 measured {3 * count} committed updates: {time.monotonic() - start:.3f}s', flush=True)
