"""Failure-path and CLI integration tests for read-only audit and reviewed cleanup."""
from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from pictureframe import missing_file_audit as audit
from pictureframe import missing_file_cleanup as cleanup
from pictureframe import scheduled_missing_audit as scheduled

SCHEMA = '''CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT UNIQUE NOT NULL,show INTEGER NOT NULL);
CREATE TABLE person(id INTEGER PRIMARY KEY,name TEXT);
CREATE TABLE grp_name(id INTEGER PRIMARY KEY,name TEXT);
CREATE TABLE people(id INTEGER PRIMARY KEY,picture_id INTEGER REFERENCES pictures(id),person_id INTEGER REFERENCES person(id));
CREATE TABLE groups(id INTEGER PRIMARY KEY,group_id INTEGER REFERENCES grp_name(id),person_id INTEGER REFERENCES person(id));
CREATE TABLE text_keeps(path TEXT PRIMARY KEY);
INSERT INTO pictures VALUES(1,'all/gone.jpg',1),(2,'all/keep.jpg',1);
INSERT INTO person VALUES(1,'Person'); INSERT INTO people VALUES(1,1,1);'''


class AuditFailurePaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name); self.root = self.home/'Pictures'; self.root.mkdir()
        self.dropbox = self.home/'Dropbox'; (self.dropbox/'Pictures/all').mkdir(parents=True)
        (self.dropbox/'Camera Uploads').mkdir()
        (self.root/'all').symlink_to(self.dropbox/'Pictures/all')
        (self.root/'all/keep.jpg').write_bytes(b'keep')
        self.db = self.root/'.frame.dropbox.db'
        with closing(sqlite3.connect(self.db)) as c, c: c.executescript(SCHEMA)
        self.state = self.home/'state'; self.runtime = self.state/'picture-frame/detection-runtime'
        self.runtime.mkdir(parents=True); (self.runtime/'cron').mkdir()
        self.inv = {'Pictures': {'all/keep.jpg': ('all/keep.jpg', 4)}, 'Camera Uploads': {}}
        self.approved = [{'id': 1, 'path': 'all/gone.jpg', 'show': 1}]
        self.prior = dict(version=1, catalog=str(self.db), sync_history=False, deletion_authorized=False,
                          exceptions=[dict(self.approved[0], classification='remote_absent_candidate', local_state='missing')])
        self.out = self.home/'out'

    def edit(self, sql):
        with closing(sqlite3.connect(self.db)) as c, c: c.executescript(sql)

    def ids(self):
        with closing(sqlite3.connect(self.db)) as c: return c.execute('SELECT id FROM pictures ORDER BY id').fetchall()

    def inventory(self, ns, path):
        return self.inv[ns]

    def cleanup(self, **kwargs):
        with patch.object(audit, 'fetch_inventory', side_effect=self.inventory), redirect_stdout(io.StringIO()):
            return cleanup.cleanup(self.root,self.dropbox,self.db,self.runtime,self.prior,self.approved,self.out,apply=True,**kwargs)

    def fake_ssh(self, args, **kwargs):
        self.assertEqual(args[:5], ['ssh','-o','BatchMode=yes','-o','ConnectTimeout=15'])
        self.assertEqual(args[5], 'dgmpi@framepi5')
        self.assertTrue(kwargs['check']); self.assertEqual(kwargs['timeout'],180)
        ns = 'Camera Uploads' if 'Camera Uploads' in args[6] else 'Pictures'
        self.assertEqual(args[6], f'rclone lsjson "Dropbox:{ns}" --recursive --files-only')
        return subprocess.CompletedProcess(args,0,json.dumps([dict(Path=p,Size=s,IsDir=False) for p,s in self.inv[ns].values()]).encode())

    def script(self, module, *args):
        # Execute actual __main__ entry point, not a mocked implementation. Keep
        # user state and process umask isolated even on exceptions.
        old = os.umask(0o077)
        try:
            with patch.object(sys,'path',[str(Path(module.__file__).parent),*sys.path]), patch.object(Path,'home',return_value=self.home), patch.dict(os.environ,{'XDG_STATE_HOME':str(self.state)}), patch.object(sys,'argv',[module.__file__,*map(str,args)]), patch.object(subprocess,'run',side_effect=self.fake_ssh), redirect_stdout(io.StringIO()):
                runpy.run_path(module.__file__,run_name='__main__')
        finally:
            os.umask(old)

    def test_non_directory_root(self):
        with self.assertRaisesRegex(ValueError,'Not a directory'):
            audit.directory_identity(self.root/'all/keep.jpg')

    def test_non_directory_parent(self):
        self.assertEqual(audit.probe(self.root,'all/keep.jpg/child.jpg'),'unavailable')

    def test_probe_internal_contract_violation(self):
        # A parser regression returning no path components must fail closed.
        with patch.object(audit,'parts',return_value=[]):
            with self.assertRaisesRegex(AssertionError,'unreachable'):
                audit.probe(self.root,'all/gone.jpg')

    def test_audit_integrity_failure(self):
        conn=Mock(); conn.execute.return_value.fetchall.return_value=[('corrupt page',)]
        with patch.object(audit.sqlite3,'connect',return_value=conn):
            with self.assertRaisesRegex(ValueError,'integrity'):
                audit.catalog_snapshot(self.db)
        conn.close.assert_called_once(); conn.rollback.assert_not_called()

    def test_audit_cli(self):
        before=self.db.read_bytes(); self.script(audit,self.out)
        report=json.loads((self.out/'report.json').read_text())
        self.assertEqual(report['counts'],{'present':1,'remote_absent_candidate':1})
        self.assertFalse(report['deletion_authorized']); self.assertEqual(before,self.db.read_bytes())
        self.assertEqual(json.loads((self.out/'pictures.json').read_text()),[dict(Path='all/keep.jpg',Size=4,IsDir=False)])

    def test_scheduled_cli(self):
        before=self.db.read_bytes(); self.script(scheduled)
        report=json.loads((self.runtime/'cron/missing-audit-v1/latest.json').read_text())
        self.assertEqual(report['counts'],{'present':1,'remote_absent_candidate':1})
        self.assertFalse(report['deletion_authorized']); self.assertEqual(before,self.db.read_bytes())

    def test_scheduled_unsafe_folder(self):
        self.out.mkdir(mode=0o755); self.out.chmod(0o755)
        with self.assertRaisesRegex(ValueError,'Unsafe audit directory'):
            scheduled.run(self.root,self.dropbox,self.db,self.out)
        self.assertFalse((self.out/'latest.json').exists())

    def test_scheduled_catalog_empty_after_fetch(self):
        def emptied(ns,path):
            self.edit('DELETE FROM people; DELETE FROM pictures;')
            return self.inv[ns]
        with patch.object(audit,'fetch_inventory',side_effect=emptied):
            with self.assertRaisesRegex(ValueError,'Empty catalog after inventory'):
                scheduled.run(self.root,self.dropbox,self.db,self.out)
        self.assertEqual(list(self.out.iterdir()),[])

    def test_scheduled_storage_change(self):
        def move_root(inv):
            self.root.rename(self.home/'old-root'); self.root.mkdir()
        with patch.object(audit,'fetch_inventory',side_effect=self.inventory):
            with self.assertRaisesRegex(ValueError,'Storage root changed'):
                scheduled.run(self.root,self.dropbox,self.db,self.out,inventory_observer=move_root)
        self.assertEqual(list(self.out.iterdir()),[])

    def test_cleanup_cli(self):
        prior=self.home/'prior.json'; prior.write_text(json.dumps(self.prior))
        approved=self.home/'approved.json'; approved.write_text(json.dumps(self.approved))
        self.script(cleanup,prior,approved,self.out,'--apply')
        self.assertEqual(self.ids(),[(2,)])
        report=json.loads((self.out/'result.json').read_text()); self.assertEqual(report['deleted'],1)
        self.assertEqual(cleanup.sha256(Path(report['backup']['path'])),report['backup']['sha256'])

    def test_nonregular_lock(self):
        lock=self.runtime/'fifo'; os.mkfifo(lock)
        with self.assertRaisesRegex(ValueError,'Unsafe lock'):
            with cleanup.lock(lock): self.fail('acquired nonregular lock')

    def test_cleanup_integrity_failure(self):
        conn=Mock(); conn.execute.return_value.fetchall.return_value=[('corrupt',)]
        with self.assertRaisesRegex(ValueError,'integrity'): cleanup.check(conn)
        conn.execute.assert_called_once_with('PRAGMA quick_check')

    def test_cleanup_foreign_key_failure(self):
        self.edit('INSERT INTO people VALUES(2,999,1);')
        before=self.db.read_bytes()
        with self.assertRaisesRegex(ValueError,'foreign key'): self.cleanup()
        self.assertEqual(before,self.db.read_bytes())

    def test_approval_invalid_prior(self):
        for changes in (dict(version=2),dict(sync_history=True),dict(deletion_authorized=True),dict(catalog=str(self.home/'other.db'))):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError,'Prior audit'):
                cleanup.approval(dict(self.prior,**changes),self.approved,self.db)

    def test_approval_invalid_size(self):
        for rows in ({},[],self.approved*21):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError,'approval size'):
                cleanup.approval(self.prior,rows,self.db)

    def test_approval_invalid_row(self):
        for row in ({},dict(self.approved[0],id=True),dict(self.approved[0],id=0),dict(self.approved[0],show=2)):
            with self.subTest(row=row), self.assertRaisesRegex(ValueError,'Invalid approved row'):
                cleanup.approval(self.prior,[row],self.db)

    def test_approval_duplicate_id_or_path(self):
        for rows in (self.approved*2,self.approved+[dict(self.approved[0],path='all/other.jpg')],self.approved+[dict(self.approved[0],id=2)]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError,'Duplicate approvals'):
                cleanup.approval(self.prior,rows,self.db)

    def test_missing_runtime(self):
        self.runtime.rename(self.home/'moved-runtime')
        with self.assertRaisesRegex(ValueError,'runtime unavailable'): self.cleanup()
        self.assertEqual(self.ids(),[(1,),(2,)])

    def test_backup_mismatch(self):
        real=cleanup.snapshot; calls=0
        def wrong_backup(conn):
            nonlocal calls
            calls+=1; snap=real(conn)
            if calls==2: snap['people']=[]
            return snap
        with patch.object(cleanup,'snapshot',side_effect=wrong_backup):
            with self.assertRaisesRegex(ValueError,'Backup does not match'): self.cleanup()
        self.assertEqual(self.ids(),[(1,),(2,)])
        self.assertFalse((self.out/'intent.json').exists())

    def test_local_return_after_backup(self):
        real=cleanup.write_report
        def write(path,report):
            real(path,report)
            if path.name=='intent.json': (self.root/'all/gone.jpg').write_bytes(b'returned')
        with patch.object(cleanup,'write_report',side_effect=write):
            with self.assertRaisesRegex(ValueError,'Local evidence changed'): self.cleanup()
        self.assertEqual(self.ids(),[(1,),(2,)])
        self.assertTrue((self.out/'before-cleanup.db').exists())

    def test_guard_rechecked_with_external_locks(self):
        with cleanup.lock(self.runtime/'operation.lock'), cleanup.lock(Path(str(self.db)+'.scan.lock')), cleanup.lock(Path(str(self.db)+'.sync-restore.lock')):
            guard=Mock(); result=self.cleanup(_locks_held=True,_guard=guard)
        self.assertEqual(guard.call_count,2); self.assertEqual(result['deleted'],1)
        self.assertEqual(self.ids(),[(2,)])

    def test_unexpected_delete_rowcount_rolls_back(self):
        real=sqlite3.connect
        class Proxy:
            def __init__(self,conn): self.conn=conn
            def __getattr__(self,name): return getattr(self.conn,name)
            def execute(self,sql,*args):
                cur=self.conn.execute(sql,*args)
                if sql.startswith('DELETE FROM pictures'): return Mock(rowcount=0)
                return cur
        def connect(*args,**kwargs):
            c=real(*args,**kwargs)
            return Proxy(c) if '?mode=rw' in str(args[0]) else c
        with patch.object(cleanup.sqlite3,'connect',side_effect=connect):
            with self.assertRaisesRegex(ValueError,'Unexpected row count'): self.cleanup()
        self.assertEqual(self.ids(),[(1,),(2,)])
        with closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(c.execute('SELECT picture_id FROM people').fetchall(),[(1,)])

    def test_committed_result_write_failure_retains_intent(self):
        real=cleanup.write_report
        def write(path,report):
            if path.name=='result.json': raise OSError('disk full')
            real(path,report)
        with patch.object(cleanup,'write_report',side_effect=write):
            with self.assertRaisesRegex(OSError,'disk full'): self.cleanup()
        self.assertEqual(self.ids(),[(2,)])
        intent=json.loads((self.out/'intent.json').read_text())
        self.assertEqual(intent['deleted'],0)
        self.assertEqual(cleanup.sha256(Path(intent['backup']['path'])),intent['backup']['sha256'])
        self.assertFalse((self.out/'result.json').exists())

if __name__=='__main__': unittest.main()
