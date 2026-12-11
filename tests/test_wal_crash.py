"""Abrupt process death with disposable catalogs, never production files."""
from contextlib import closing
from pathlib import Path
import os
import select
import signal
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch

from test_support import load_database, temporary_root
import test_sync_restore
from pictureframe import sync_restore, sync_interlock

ROOT = Path(__file__).resolve().parents[1]


def kill_at_ready(test, code, *args, while_alive=None):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, (ROOT, ROOT/'tests'))))
    with subprocess.Popen([sys.executable, '-c', code, *map(str, args)],
                          env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            test.assertTrue(select.select([child.stdout], [], [], 15)[0], 'child readiness timeout')
            test.assertEqual(child.stdout.readline().strip(), b'ready')
            if while_alive:
                while_alive()
        finally:
            child.kill()
            _, errors = child.communicate(timeout=5)
        test.assertEqual(child.returncode, -signal.SIGKILL, errors.decode(errors='replace'))


class CrashTests(unittest.TestCase):
    def test_transaction_recovery_and_export(self):
        db = load_database()
        root = temporary_root(self)
        for mode in ('delete', 'wal'):
            with self.subTest(mode=mode):
                path = root / (mode + '.db')
                with db.Connection(str(path), copy=False, import_db=False):
                    pass
                with closing(sqlite3.connect(path)) as c:
                    self.assertEqual(c.execute('PRAGMA journal_mode='+mode).fetchone()[0], mode)
                kill_at_ready(self, '''import sqlite3,sys,time
c=sqlite3.connect(sys.argv[1]); c.execute('PRAGMA synchronous=FULL')
c.execute('PRAGMA wal_autocheckpoint=0')
c.execute("INSERT INTO pictures(path,rotation,show) VALUES ('committed',90,1)"); c.commit()
c.execute("INSERT INTO pictures(path,rotation,show) VALUES ('pending',0,1)")
print('ready',flush=True); time.sleep(60)
''', path)
                if mode == 'wal':
                    self.assertGreater(Path(str(path)+'-wal').stat().st_size,32)
                with closing(sqlite3.connect(path)) as c:
                    self.assertEqual(c.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                    self.assertEqual(c.execute('PRAGMA journal_mode').fetchone()[0], mode)
                    self.assertEqual(c.execute('SELECT path,rotation,show FROM pictures').fetchall(), [('committed',90,1)])
                export = root / (mode+'-export.db')
                with patch.object(sync_interlock,'_state_dir',return_value=root/'fence'), patch.object(db,'_is_rclone_transfer',return_value=False):
                    db.copy(path,export)
                self.assertEqual(export.read_bytes()[18:20], b'\x01\x01')
                with closing(sqlite3.connect(export)) as c:
                    self.assertEqual(c.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                    self.assertEqual(c.execute('SELECT path FROM pictures').fetchall(), [('committed',)])
                db.log_exception.assert_not_called()

    def test_scanner_and_restore_locks_released(self):
        db=load_database(); path=temporary_root(self)/'frame.db'; path.touch()
        def blocked():
            with db.scanner_process_lock(path) as acquired:
                self.assertFalse(acquired)
            with self.assertRaises(sqlite3.OperationalError):
                with sync_restore.restore_guard(path): pass
        kill_at_ready(self, '''from test_support import load_database
from pictureframe.sync_restore import restore_guard
import sys,time
with load_database().scanner_process_lock(sys.argv[1]) as acquired, restore_guard(sys.argv[1]):
 assert acquired
 print('ready',flush=True); time.sleep(60)
''',path,while_alive=blocked)
        with db.scanner_process_lock(path) as acquired, sync_restore.restore_guard(path):
            self.assertTrue(acquired)

    def test_history_after_abrupt_death(self):
        fixture=test_sync_restore.RestoreTests(); fixture.setUp(); self.addCleanup(fixture.doCleanups)
        with fixture.conn() as c:
            c.execute('PRAGMA journal_mode=WAL')
        msg=fixture.setup_history(); before=fixture.state()
        kill_at_ready(self, '''import sqlite3,sys,time
c=sqlite3.connect(sys.argv[1]); c.execute('PRAGMA wal_autocheckpoint=0')
c.execute('UPDATE person SET name="committed"'); c.commit()
c.execute('UPDATE sync_logical_clock SET counter=999999')
c.execute('DELETE FROM sync_message_receipts'); c.execute('DELETE FROM sync_message_outbox')
print('ready',flush=True); time.sleep(60)
''',fixture.dest)
        after=fixture.state()
        self.assertEqual(after['person'],[(1,'committed')])
        self.assertEqual({k:v for k,v in before.items() if k.startswith('sync_')}, {k:v for k,v in after.items() if k.startswith('sync_')})
        with fixture.conn() as c:
            self.assertEqual(c.execute('PRAGMA integrity_check').fetchone(),('ok',))
            from pictureframe import sync_consumer as sc
            self.assertEqual(sc.consume_message(c,msg,recipient='a',catalog='frame.db'),sc.DUPLICATE)

# Do not collect imported fixture as a second test class.
