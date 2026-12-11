"""Kill a blocked checkpoint and a real synchronization lock owner."""
from contextlib import closing
from pathlib import Path
import fcntl
import logging
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from pictureframe.sync_worker import SyncWorker
from test_support import temporary_root
from test_wal_crash import kill_at_ready


class AdditionalCrashTests(unittest.TestCase):
    def test_checkpoint_interruption(self):
        path = temporary_root(self) / 'checkpoint.db'
        with closing(sqlite3.connect(path)) as writer, closing(sqlite3.connect(path)) as reader:
            self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute('CREATE TABLE data(value INTEGER)')
            writer.execute('INSERT INTO data VALUES(1)'); writer.commit()
            reader.execute('BEGIN')
            self.assertEqual(reader.execute('SELECT * FROM data').fetchall(), [(1,)])
            writer.execute('INSERT INTO data VALUES(2)'); writer.commit()
            def blocked():
                # FULL checkpoint owns the checkpoint lock while waiting for reader.
                # Probe until PASSIVE reports that lock busy, rather than relying on sleep.
                import time
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    result = writer.execute('PRAGMA wal_checkpoint(PASSIVE)').fetchone()
                    if result[0] == 1:
                        return
                    time.sleep(.01)
                self.fail('child did not acquire checkpoint lock')
            kill_at_ready(self, '''import sqlite3,sys
c=sqlite3.connect(sys.argv[1],timeout=30)
c.execute("SELECT * FROM data").fetchall()
print('ready',flush=True)
c.execute('PRAGMA wal_checkpoint(FULL)').fetchall()
''', path, while_alive=blocked)
            self.assertEqual(reader.execute('SELECT * FROM data').fetchall(), [(1,)])
            reader.rollback()
            self.assertEqual(writer.execute('SELECT * FROM data ORDER BY value').fetchall(), [(1,), (2,)])
            self.assertEqual(writer.execute('PRAGMA integrity_check').fetchone(), ('ok',))
            self.assertEqual(writer.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone(), (0,0,0))
            self.assertEqual(Path(str(path)+'-wal').stat().st_size, 0)
        with closing(sqlite3.connect(path)) as reopened:
            self.assertEqual(reopened.execute('SELECT * FROM data ORDER BY value').fetchall(), [(1,), (2,)])

    def test_worker_lock_recovery(self):
        path = temporary_root(self) / 'frame.db'
        with closing(sqlite3.connect(path)) as c:
            c.execute('CREATE TABLE data(value INTEGER)')
        lock = Path(str(path)+'.sync-worker.lock')
        inode = []
        def blocked():
            inode.append(lock.stat().st_ino)
            self.assertEqual(lock.stat().st_size, 0)
            with lock.open('a+b') as stream, self.assertRaises(BlockingIOError):
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        kill_at_ready(self, '''from pictureframe.sync_worker import SyncWorker
from types import SimpleNamespace
import logging,sys,time
w=SyncWorker(sys.argv[1],SimpleNamespace(catalog='frame.db',retry_seconds=.01),logging.getLogger())
def cycle():
 print('ready',flush=True); time.sleep(60)
w.cycle=cycle
w._run()
''', path, while_alive=blocked)
        self.assertEqual(lock.stat().st_ino, inode[0])
        worker = SyncWorker(path, SimpleNamespace(catalog='frame.db', retry_seconds=.01), Mock(spec=logging.Logger))
        def cycle():
            worker.stop_event.set()
            return {'errors': 0}
        worker.cycle = Mock(side_effect=cycle)
        # Bound the retry loop even if lock acquisition regresses.
        import threading
        timer = threading.Timer(2, worker.stop_event.set)
        timer.start()
        try:
            worker._run()
        finally:
            timer.cancel(); timer.join()
        worker.cycle.assert_called_once_with()
        self.assertEqual(lock.stat().st_ino, inode[0])
        self.assertEqual(lock.stat().st_size, 0)
