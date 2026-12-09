"""Restoration checks using real SQLite files and existing protocol helpers."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import subprocess
import sys
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from pictureframe import sync_restore as rs, sync_registry as sr, sync_edits as se
from pictureframe import sync_consumer as sc, sync_messages as sm, sync_worker as sw


SCHEMA = '''CREATE TABLE pictures(id INTEGER PRIMARY KEY, path TEXT UNIQUE, rotation INTEGER,
    rotation_mirror INTEGER, show INTEGER, text_only INTEGER, text_scan_stamp TEXT, lastShownTS TEXT);
    CREATE TABLE person(id INTEGER PRIMARY KEY, name TEXT UNIQUE);
    CREATE TABLE grp_name(id INTEGER PRIMARY KEY, name TEXT UNIQUE);
    CREATE TABLE people(id INTEGER PRIMARY KEY, person_id INTEGER REFERENCES person(id), picture_id INTEGER REFERENCES pictures(id));
    CREATE TABLE groups(id INTEGER PRIMARY KEY, group_id INTEGER REFERENCES grp_name(id), person_id INTEGER REFERENCES person(id));
    CREATE TABLE text_keeps(path TEXT PRIMARY KEY);'''


class RestoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root/'frame.db'
        self.src = self.root/'old.db'
        for path in (self.dest,self.src):
            with closing(sqlite3.connect(path)) as c:
                c.executescript(SCHEMA + "INSERT INTO pictures VALUES(1,'all/a.jpg',0,NULL,1,1,'stamp','old');"
                    "INSERT INTO person VALUES(1,'old'); INSERT INTO people VALUES(1,1,1);")
        self.settings = sr.load_settings(dict(SYNC_ENABLED=True,SYNC_HOSTS=[('a','frame.db'),('b','frame.db'),('offline','frame.db')],SYNC_TRANSFER_DIR=str(self.root/'not-mounted')),hostname='a',catalog='frame.db')

    @contextmanager
    def conn(self,path=None):
        with closing(sqlite3.connect(path or self.dest, timeout=0)) as c:
            yield c

    def state(self):
        with self.conn() as c:
            return {n: c.execute(f'SELECT * FROM "{n}" ORDER BY rowid').fetchall()
                for n, in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")}

    def setup_history(self):
        with self.conn() as c:
            sr.reconcile(c,self.settings)
            c.row_factory=sqlite3.Row
            se.edit_picture(c,self.settings,1,'manual_rotation',90,True)
            se.edit_picture(c,self.settings,1,'keep_text')
            msg=sm.new_message(sender='b',recipient='a',catalog='frame.db',path='all/a.jpg',changes={'show':False},logical_clock=15)
            sc.consume_message(c,msg,recipient='a',catalog='frame.db')
            c.execute('UPDATE sync_message_outbox SET acknowledged=1 WHERE rowid=(SELECT min(rowid) FROM sync_message_outbox)')
            c.commit()
            return msg

    def restore(self):
        with self.conn(self.src) as source,self.conn() as target,rs.restore_guard(self.dest):
            target.execute('PRAGMA foreign_keys=ON')
            rs.restore_snapshot(source,target,progress=lambda *args:None)

    def test_preserves_all_history_and_winning_metadata(self):
        msg=self.setup_history()
        old=self.state(); inode=self.dest.stat().st_ino
        with self.conn(self.src) as c:
            c.execute("UPDATE person SET name='restored'")
            c.execute("UPDATE pictures SET lastShownTS='restored'")
            c.commit()
        self.restore()
        now=self.state()
        self.assertEqual({k:v for k,v in old.items() if k.startswith('sync_')},{k:v for k,v in now.items() if k.startswith('sync_')})
        self.assertEqual(now['pictures'][0][2:5],(90,1,0))
        self.assertEqual(now['pictures'][0][-1],'restored')
        self.assertEqual(now['text_keeps'],[('all/a.jpg',)])
        self.assertEqual(now['person'],[(1,'restored')])
        self.assertEqual(self.dest.stat().st_ino,inode)
        with self.conn() as c:
            self.assertEqual(sc.consume_message(c,msg,recipient='a',catalog='frame.db'),sc.DUPLICATE)
            self.assertEqual(c.execute('PRAGMA journal_mode').fetchone()[0],'delete')
            c.row_factory=sqlite3.Row
            se.edit_picture(c,self.settings,1,'show',True)
            self.assertGreater(c.execute('SELECT counter FROM sync_logical_clock').fetchone()[0],15)

    def test_legacy_restore_unchanged(self):
        with self.conn(self.src) as c:
            c.execute('UPDATE pictures SET rotation=180');c.commit()
        self.restore()
        self.assertEqual(self.state()['pictures'][0][2],180)
        self.assertFalse(any(n.startswith('sync_') for n in self.state()))

    def test_old_same_identity_snapshot_does_not_rewind_history(self):
        self.setup_history()
        with self.conn() as c, self.conn(self.src) as source:
            c.backup(source)
        with self.conn() as c:
            c.row_factory=sqlite3.Row
            se.edit_picture(c,self.settings,1,'manual_rotation',180,False)
        before=self.state()
        self.restore()
        self.assertEqual(before,self.state())

    def test_foreign_identity_rejected(self):
        self.setup_history()
        with self.conn() as c, self.conn(self.src) as source:
            c.backup(source)
            source.execute("UPDATE sync_registry_identity SET hostname='b'");source.commit()
        before=self.state()
        with self.assertRaisesRegex(ValueError,'identity'):
            self.restore()
        self.assertEqual(before,self.state())

    def test_cannot_adopt_foreign_history_into_legacy_catalog(self):
        with self.conn(self.src) as c:
            c.execute('CREATE TABLE sync_message_receipts(id TEXT)');c.commit()
        before=self.state()
        with self.assertRaisesRegex(ValueError,'adopt'):
            self.restore()
        self.assertEqual(before,self.state())

    def test_missing_path_rejected_atomically(self):
        self.setup_history(); before=self.state()
        with self.conn(self.src) as c:
            c.execute("UPDATE pictures SET path='all/b.jpg'");c.commit()
        with self.assertRaisesRegex(ValueError,'photo path'):
            self.restore()
        self.assertEqual(before,self.state())

    def test_schema_mismatch_rejected(self):
        self.setup_history(); before=self.state()
        with self.conn(self.src) as c:
            c.execute('ALTER TABLE pictures ADD COLUMN extra TEXT');c.commit()
        with self.assertRaisesRegex(ValueError,'schema'):
            self.restore()
        self.assertEqual(before,self.state())

    def test_late_reconciliation_error_rolls_back_ordinary_data(self):
        self.setup_history()
        with self.conn() as c:
            c.execute("UPDATE sync_field_versions SET value='{}' WHERE field='rotation'");c.commit()
        before=self.state()
        with self.conn(self.src) as c:
            c.execute("UPDATE person SET name='restored'");c.commit()
        with self.assertRaises(ValueError): self.restore()
        self.assertEqual(before,self.state())

    def test_unversioned_metadata_preserved(self):
        with self.conn() as c:
            sr.reconcile(c,self.settings)
            c.execute('UPDATE pictures SET rotation=180,show=0');c.execute("INSERT INTO text_keeps VALUES('all/a.jpg')");c.commit()
        before=self.state(); self.restore(); self.assertEqual(before,self.state())

    def test_writer_contention_and_recovery(self):
        self.setup_history(); before=self.state()
        with self.conn() as writer:
            writer.execute('BEGIN IMMEDIATE')
            with self.assertRaises(sqlite3.OperationalError): self.restore()
            writer.rollback()
        self.assertEqual(before,self.state()); self.restore(); self.assertEqual(before,self.state())

    def test_guard_excludes_edit_and_worker(self):
        self.setup_history(); before=self.state()
        with rs.restore_guard(self.dest):
            with self.conn() as c:
                c.row_factory=sqlite3.Row
                with self.assertRaises(sqlite3.OperationalError): se.edit_picture(c,self.settings,1,'show',True)
            with patch.object(sw,'filesystem_type',return_value='ext4'):
                worker=sw.SyncWorker(self.dest,self.settings,Mock())
                with self.assertRaises(sqlite3.OperationalError): worker.cycle()
        self.assertEqual(before,self.state())
        with rs.restore_guard(self.dest,exclusive=False):
            with self.assertRaises(sqlite3.OperationalError): self.restore()
        self.restore()

    def test_reader_contention_rolls_back_then_recovers(self):
        self.setup_history(); before=self.state()
        with self.conn() as reader:
            reader.execute('BEGIN')
            reader.execute('SELECT * FROM pictures').fetchall()
            with self.assertRaises(sqlite3.OperationalError): self.restore()
            reader.rollback()
        self.assertEqual(before,self.state()); self.restore(); self.assertEqual(before,self.state())

    def test_process_death_during_reconciliation(self):
        self.setup_history(); before=self.state()
        with self.conn(self.src) as c:
            c.execute("UPDATE person SET name='restored'");c.commit()
        child = """import os,sqlite3,sys
from pictureframe import sync_restore as rs
source,target=map(sqlite3.connect,sys.argv[1:])
rs._reapply_versions=lambda *args: os._exit(29)
with rs.restore_guard(sys.argv[2]):
    rs.restore_snapshot(source,target,progress=lambda *args:None)
"""
        env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        result=subprocess.run([sys.executable,'-c',child,str(self.src),str(self.dest)],env=env,timeout=10)
        self.assertEqual(result.returncode,29)
        self.assertEqual(before,self.state())
        self.restore()
        self.assertEqual(self.state()['person'],[(1,'restored')])

    def test_actual_restore_source_hook(self):
        import ast
        root=Path(__file__).resolve().parents[1]
        tree=ast.parse((root/'picturesDB5.py').read_text())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='restore_catalog')
        self.assertTrue(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='restore_snapshot' for n in ast.walk(node)))
        self.assertTrue(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='restore_guard' for n in ast.walk(node)))
