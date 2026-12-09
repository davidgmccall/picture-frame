"""Restore an active catalog through SQLite, never a file replacement."""
from contextlib import closing, contextmanager
from pathlib import Path
import os
import select
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from test_support import load_database


CHILD = '''import sqlite3, sys
from contextlib import closing
path, mode = sys.argv[1:]
with closing(sqlite3.connect(path, timeout=0)) as conn:
    if mode == 'reader':
        conn.execute('BEGIN')
        conn.execute('SELECT name FROM person').fetchall()
    elif mode == 'writer':
        conn.execute('BEGIN IMMEDIATE')
        conn.execute("INSERT INTO person(name) VALUES ('pending')")
    elif mode == 'exclusive':
        conn.execute('BEGIN EXCLUSIVE')
    print('ready', flush=True)
    sys.stdin.readline()
    if mode == 'idle':
        print(','.join(r[0] for r in conn.execute('SELECT name FROM person ORDER BY name')), flush=True)
        conn.execute("INSERT INTO person(name) VALUES ('child-after')")
        conn.commit()
    else:
        conn.rollback()
'''


class CatalogRestoreTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        tmp = tempfile.TemporaryDirectory(prefix='db7b-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'source.db'
        self.dest = self.root / 'active.db'
        for path, name in ((self.source, 'incoming'), (self.dest, 'original')):
            with self.db.Connection(str(path), copy=False, import_db=False) as conn:
                conn.execute('INSERT INTO person(name) VALUES (?)', (name,))
        self.inode = self.dest.stat().st_ino

    def restore(self):
        self.db.restore_catalog(self.source, self.dest)

    def assert_catalog(self, names):
        self.assertEqual(self.dest.stat().st_ino, self.inode)
        with closing(sqlite3.connect(self.dest)) as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual([r[0] for r in conn.execute('SELECT name FROM person ORDER BY name')], names)
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'delete')

    @contextmanager
    def child(self, path, mode):
        proc = subprocess.Popen([sys.executable, '-u', '-c', CHILD, str(path), mode],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 10)[0], 'child did not signal readiness')
            self.assertEqual(proc.stdout.readline().strip(), 'ready')
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.communicate(timeout=10)

    def release(self, proc):
        output, error = proc.communicate('\n', timeout=10)
        self.assertEqual(proc.returncode, 0, error)
        return output.strip()

    def assert_busy(self):
        start = time.monotonic()
        with self.assertRaises(sqlite3.OperationalError) as caught:
            self.restore()
        self.assertTrue(self.db.is_catalog_locked(caught.exception))
        self.assertLess(time.monotonic() - start, 3.0)
        self.assertFalse(self.db.display_handles_catalog_locks.get())

    def test_idle_connection_sees_restored_data_and_can_write(self):
        with self.child(self.dest, 'idle') as proc:
            self.restore()
            self.assert_catalog(['incoming'])
            self.assertEqual(self.release(proc), 'incoming')
        self.assert_catalog(['child-after', 'incoming'])

    def test_writer_contention_preserves_catalog_and_recovers(self):
        with self.child(self.dest, 'writer') as proc:
            self.assert_busy()
            self.assert_catalog(['original'])
            self.release(proc)
        self.restore()
        self.assert_catalog(['incoming'])

    def test_reader_contention_preserves_catalog_and_recovers(self):
        with self.child(self.dest, 'reader') as proc:
            self.assert_busy()
            self.assert_catalog(['original'])
            self.release(proc)
        self.restore()
        self.assert_catalog(['incoming'])

    def test_source_contention_preserves_catalog_and_recovers(self):
        with self.child(self.source, 'exclusive') as proc:
            self.assert_busy()
            self.assert_catalog(['original'])
            self.release(proc)
        self.restore()
        self.assert_catalog(['incoming'])

    def test_scanner_lock_prevents_restore_and_is_released(self):
        script = 'import fcntl, sys; f=open(sys.argv[1], "a+b"); fcntl.flock(f, fcntl.LOCK_EX); print("ready", flush=True); sys.stdin.readline()'
        proc = subprocess.Popen([sys.executable, '-u', '-c', script, str(self.dest.resolve()) + '.scan.lock'],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(select.select([proc.stdout], [], [], 10)[0])
            self.assertEqual(proc.stdout.readline().strip(), 'ready')
            self.assert_busy()
            self.assert_catalog(['original'])
        finally:
            proc.kill()
            proc.communicate(timeout=10)
        self.restore()
        self.assert_catalog(['incoming'])

    def test_local_worker_mutex_is_nonblocking(self):
        ready, release = threading.Event(), threading.Event()
        def worker():
            with self.db._database_lock:
                ready.set()
                release.wait(10)
        thread = threading.Thread(target=worker)
        thread.start()
        try:
            self.assertTrue(ready.wait(10))
            self.assert_busy()
            self.assert_catalog(['original'])
        finally:
            release.set()
            thread.join(10)
        self.assertFalse(thread.is_alive())
        self.restore()
        self.assert_catalog(['incoming'])

    def test_invalid_snapshot_does_not_modify_catalog(self):
        with closing(sqlite3.connect(self.source)) as conn, conn:
            conn.execute('DROP TABLE groups')
        with self.assertRaises(sqlite3.DatabaseError):
            self.restore()
        self.assert_catalog(['original'])

    def test_same_file_alias_and_missing_target_rejected(self):
        alias = self.root / 'alias.db'
        os.link(self.dest, alias)
        with self.assertRaises(ValueError):
            self.db.restore_catalog(alias, self.dest)
        missing = self.root / 'missing.db'
        with self.assertRaises(FileNotFoundError):
            self.db.restore_catalog(self.source, missing)
        self.assertFalse(missing.exists())
        self.assert_catalog(['original'])

    def test_wal_source_includes_only_committed_transactions(self):
        with closing(sqlite3.connect(self.source)) as writer:
            self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute("INSERT INTO person(name) VALUES ('committed')")
            writer.commit()
            writer.execute("INSERT INTO person(name) VALUES ('pending')")
            self.restore()
            self.assert_catalog(['committed', 'incoming'])
            self.assertEqual(writer.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
            writer.rollback()
