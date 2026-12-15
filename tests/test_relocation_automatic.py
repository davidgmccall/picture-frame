"""Real organizer and transaction coordination with isolated catalogs."""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from pictureframe import relocation_automatic as auto, relocation_receipt as receipt, missing_file_cleanup as cleanup
from test_relocation_reconcile import SCHEMA

PAYLOAD=Path(__file__).resolve().parents[1]

class AutomaticTests(unittest.TestCase):
    def setUp(self):
        old_umask=os.umask(0o077); self.addCleanup(os.umask,old_umask)
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.home=Path(temp.name); self.root=self.home/'Pictures'; self.root.mkdir()
        self.dropbox=self.home/'Dropbox'; self.camera=self.dropbox/'Camera Uploads'; self.camera.mkdir(parents=True)
        for alias in ('CameraUploads','Camera Uploads'): (self.root/alias).symlink_to(self.camera)
        self.state=self.home/'state/picture-frame/relocation-receipts'; self.state.mkdir(parents=True,mode=0o700)
        self.runtime=self.state.parent/'detection-runtime'; self.runtime.mkdir()
        self.db=self.root/'.frame.dropbox.db'; self.src='CameraUploads/2001-02-03 04.05.06.png'; self.dest='CameraUploads/2001/2001-02/'+Path(self.src).name
        (self.root/self.src).write_bytes(b'image content')
        self.edit_script(SCHEMA+"INSERT INTO pictures(id,path,rotation,show,lastShownTS) VALUES(42,'"+self.src+"',90,0,'history'); INSERT INTO people VALUES(7,42,1);")
        self.body=PAYLOAD/'pictureframe/organizer_body.bash'
    def edit_script(self,sql):
        with closing(sqlite3.connect(self.db)) as con,con: con.executescript(sql)
    def query(self,sql):
        with closing(sqlite3.connect(self.db)) as con: return con.execute(sql).fetchall()
    def run_auto(self,execute=lambda:0):
        return auto.run(self.root,self.dropbox,self.db,self.runtime,self.state,self.body,execute=execute)
    def prepare_move(self):
        r=receipt.prepare(self.root,self.dropbox,self.db,self.src,self.dest)
        folder=self.state/'run-fixture'; folder.mkdir(mode=0o700)
        path=folder/'receipt-1.json'; receipt.write_receipt(path,r)
        (self.root/self.dest).parent.mkdir(parents=True,exist_ok=True); (self.root/self.src).rename(self.root/self.dest)
        return path
    def latest(self):
        return [json.loads(p.read_text()) for p in self.state.glob('reconciliation-v1/*/latest.json')]
    def test_auto_reconcile_and_repeat(self):
        self.prepare_move(); self.assertEqual(self.run_auto(),0)
        self.assertEqual(self.query('SELECT id,path,rotation,show,lastShownTS FROM pictures'),[(42,self.dest,90,0,'history')]); self.assertEqual(self.query('SELECT * FROM people'),[(7,42,1)])
        self.assertEqual(self.latest()[0]['classification'],'reconciled')
        before=self.db.read_bytes(); self.run_auto(); self.assertEqual(before,self.db.read_bytes()); self.assertEqual(len(list(self.state.rglob('before-relocation.db'))),1)
    def test_conflict_preserves_both(self):
        self.prepare_move(); self.edit_script("INSERT INTO pictures(id,path,rotation,show,lastShownTS) VALUES(43,'"+self.dest+"',180,1,'new history'); INSERT INTO people VALUES(8,43,1);")
        before=self.db.read_bytes(); self.run_auto(); self.assertEqual(before,self.db.read_bytes()); self.assertEqual(self.latest()[0]['classification'],'destination_already_indexed')
    def test_lock_contention_defers_entire_body(self):
        for path in (self.state/'organizer.lock',self.runtime/'operation.lock',Path(str(self.db)+'.scan.lock'),Path(str(self.db)+'.sync-restore.lock')):
            with self.subTest(path=path),cleanup.lock(path):
                with self.assertRaises(BlockingIOError): self.run_auto(lambda:self.fail('body must not run'))
        self.assertTrue((self.root/self.src).is_file())
    def test_locks_held_while_body_runs(self):
        def body():
            for path in (self.state/'organizer.lock',self.runtime/'operation.lock',Path(str(self.db)+'.scan.lock'),Path(str(self.db)+'.sync-restore.lock')):
                with self.assertRaises(BlockingIOError),cleanup.lock(path): pass
            self.prepare_move(); return 0
        self.run_auto(body); self.assertEqual(self.latest()[0]['classification'],'reconciled')
    def test_body_failure_still_processes_completed_moves(self):
        self.prepare_move(); self.assertEqual(self.run_auto(lambda:1),1); self.assertEqual(self.latest()[0]['classification'],'reconciled')
    def test_sync_catalog_blocks_before_move(self):
        self.edit_script('CREATE TABLE sync_receipts(id integer);')
        with self.assertRaises(ValueError): self.run_auto(lambda:self.fail('body must not run'))
    def test_source_returns(self):
        self.prepare_move(); (self.root/self.src).write_bytes(b'image content'); before=self.db.read_bytes(); self.run_auto(); self.assertEqual(self.latest()[0]['classification'],'deferred'); self.assertEqual(before,self.db.read_bytes())
    def test_changed_destination(self):
        self.prepare_move(); (self.root/self.dest).write_bytes(b'changed'); before=self.db.read_bytes(); self.run_auto(); self.assertEqual(self.latest()[0]['classification'],'deferred'); self.assertEqual(before,self.db.read_bytes())
    def test_interrupted_after_commit(self):
        self.prepare_move(); original=cleanup.write_report
        def interrupted(path,report):
            if path.name=='result.json': raise OSError('simulated crash after commit')
            original(path,report)
        with patch.object(cleanup,'write_report',interrupted): self.run_auto()
        self.assertEqual(self.latest()[0]['classification'],'deferred'); self.assertEqual(self.query('SELECT path FROM pictures'),[(self.dest,)])
        before=self.db.read_bytes(); self.run_auto(); self.assertEqual(self.latest()[0]['classification'],'already_committed'); self.assertEqual(before,self.db.read_bytes())
    def test_unproven_destination_row_is_not_completed(self):
        self.prepare_move(); self.edit_script("UPDATE pictures SET path='"+self.dest+"' WHERE id=42;")
        self.run_auto(); self.assertEqual(self.latest()[0]['classification'],'deferred')
    def test_real_wrapper(self):
        repo=self.home/'bin/all/picture-frame'; repo.mkdir(parents=True)
        shutil.copytree(PAYLOAD/'pictureframe',repo/'pictureframe',ignore=shutil.ignore_patterns('__pycache__'))
        py=self.home/'.local/python3/bin/python3'; py.parent.mkdir(parents=True); py.symlink_to(sys.executable)
        fake=self.home/'fakebin'; fake.mkdir(); host=fake/'hostname'; host.write_text('#!/bin/sh\necho clevo\n'); host.chmod(0o755)
        env=dict(os.environ,HOME=str(self.home),XDG_STATE_HOME=str(self.home/'state'),PATH=str(fake)+':'+os.environ['PATH'],TZ='UTC',LC_ALL='C'); env.pop('PYTHONPATH',None)
        wrapper=self.home/'wrapper.bash'; wrapper.write_text('source "$1"\n')
        p=subprocess.run(['bash',str(wrapper),str(PAYLOAD/'tests/fixtures/organizer-v4.bash')],env=env,capture_output=True,text=True,timeout=20)
        self.assertEqual(p.returncode,0,p.stdout+p.stderr); self.assertFalse((self.root/self.src).exists()); self.assertTrue((self.root/self.dest).is_file()); self.assertEqual(self.query('SELECT id,path FROM pictures'),[(42,self.dest)])
        self.assertEqual(self.latest()[0]['classification'],'reconciled')

if __name__=='__main__': unittest.main()
