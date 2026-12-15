import json
import os
import shutil
import subprocess
import sys
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import relocation_receipt as receipt, relocation_reconcile as rec, missing_file_cleanup as cleanup

SCHEMA='''CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT NOT NULL UNIQUE,timestamp timestamp,year integer,month integer,day integer,rotation integer NOT NULL,show BOOL NOT NULL,lastShownTS timestamp,width integer,height integer,dimensions_file_stamp text,rotation_mirror integer,text_only integer,text_scan_stamp text,face_scan_key text,face_bounds text);
CREATE TABLE person(id INTEGER PRIMARY KEY,name TEXT);
CREATE TABLE grp_name(id INTEGER PRIMARY KEY,name TEXT);
CREATE TABLE people(id INTEGER PRIMARY KEY,picture_id INTEGER REFERENCES pictures(id),person_id INTEGER REFERENCES person(id));
CREATE TABLE groups(id INTEGER PRIMARY KEY,group_id INTEGER REFERENCES grp_name(id),person_id INTEGER REFERENCES person(id));
CREATE TABLE text_keeps(path TEXT NOT NULL PRIMARY KEY);
INSERT INTO person VALUES(1,'Person'); INSERT INTO grp_name VALUES(1,'Group'); INSERT INTO groups VALUES(1,1,1);'''

class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.base=Path(tmp.name)
        self.root=self.base/'Pictures'; self.root.mkdir(); self.dropbox=self.base/'Dropbox'; self.runtime=self.base/'runtime'; self.runtime.mkdir()
        (self.dropbox/'Camera Uploads/2026/2026-12').mkdir(parents=True)
        for name in ('CameraUploads','Camera Uploads'): (self.root/name).symlink_to(self.dropbox/'Camera Uploads')
        self.src='CameraUploads/a.jpg'; self.dst='CameraUploads/2026/2026-12/a.jpg'; self.db=self.root/'catalog.db'
        (self.root/self.src).write_bytes(b'image bytes'); self.old=rec.file_stamp(receipt.stamp((self.root/self.src).stat()))
        self.model='a'*64
        with closing(sqlite3.connect(self.db)) as con,con:
            con.executescript(SCHEMA)
            key=con.execute('SELECT json_array(?,?,?,?)',(self.old,90,1,self.model)).fetchone()[0]
            con.execute('INSERT INTO pictures VALUES(42,?,\'original\',2026,12,1,90,0,\'history\',640,480,?,1,1,?,?,?)',(self.src,self.old,self.old,key,'[0.1,0.2,0.4,0.5]'))
            con.execute("INSERT INTO pictures(id,path,rotation,show,lastShownTS) VALUES(11,'other.jpg',0,1,'other history')")
            con.execute('INSERT INTO people VALUES(7,42,1)'); con.execute('INSERT INTO text_keeps VALUES(?)',(self.src,))
        self.record=receipt.prepare(self.root,self.dropbox,self.db,self.src,self.dst)
        (self.root/self.src).rename(self.root/self.dst); self.n=0
    def run_rec(self,apply=True):
        self.n+=1; return rec.reconcile(self.root,self.dropbox,self.db,self.runtime,self.record,self.base/f'out{self.n}',apply=apply)
    def edit(self,sql,args=()):
        with closing(sqlite3.connect(self.db)) as con,con: con.execute(sql,args)
    def query(self,sql):
        with closing(sqlite3.connect(self.db)) as con: return con.execute(sql).fetchall()
    def test_apply(self):
        report=self.run_rec(); self.assertTrue(report['applied']); self.assertEqual(report['classification'],'reconciled'); self.assertEqual(len(report['cache_rebound']),3)
        new=rec.file_stamp(receipt.stamp((self.root/self.dst).stat()))
        self.assertEqual(self.query('SELECT id,path,rotation,rotation_mirror,show,lastShownTS FROM pictures ORDER BY id'),[(11,'other.jpg',0,None,1,'other history'),(42,self.dst,90,1,0,'history')])
        self.assertEqual(self.query('SELECT dimensions_file_stamp,text_scan_stamp,face_scan_key,face_bounds FROM pictures WHERE id=42'),[(new,new,json.dumps([new,90,1,self.model],separators=(',',':')),'[0.1,0.2,0.4,0.5]')])
        self.assertEqual(self.query('SELECT * FROM people'),[(7,42,1)]); self.assertEqual(self.query('SELECT path FROM text_keeps'),[(self.dst,)])
        p=Path(report['backup']['path']); self.assertEqual(cleanup.sha256(p),report['backup']['sha256'])
        with closing(sqlite3.connect(p)) as c: self.assertEqual(c.execute('SELECT path FROM pictures WHERE id=42').fetchone(),(self.src,))
    def test_real_organizer_then_reconcile(self):
        # Restore source file and use a filename which exercises timestamp normalization.
        (self.root/self.dst).rename(self.root/self.src)
        name='2026-12-10 10.24.50.png'
        new_source='CameraUploads/'+name
        (self.root/self.src).rename(self.root/new_source)
        old=rec.file_stamp(receipt.stamp((self.root/new_source).stat()))
        self.edit('UPDATE pictures SET path=?,dimensions_file_stamp=?,text_scan_stamp=?,face_scan_key=json_array(?,?,?,?) WHERE id=42',(new_source,old,old,old,90,1,self.model))
        self.edit('UPDATE text_keeps SET path=?',(new_source,))
        self.db.rename(self.root/'.frame.dropbox.db'); self.db=self.root/'.frame.dropbox.db'
        payload=Path(__file__).resolve().parents[1]
        repo=self.base/'bin/all/picture-frame'; repo.mkdir(parents=True)
        shutil.copytree(payload/'pictureframe',repo/'pictureframe',ignore=shutil.ignore_patterns('__pycache__'))
        py=self.base/'.local/python3/bin/python3'; py.parent.mkdir(parents=True); py.symlink_to(sys.executable)
        fake=self.base/'fakebin'; fake.mkdir(); host=fake/'hostname'; host.write_text('#!/bin/sh\necho clevo\n'); host.chmod(0o755)
        env=dict(os.environ,HOME=str(self.base),XDG_STATE_HOME=str(self.base/'state'),PATH=str(fake)+':'+os.environ['PATH'],TZ='UTC',LC_ALL='C'); env.pop('PYTHONPATH',None)
        wrapper=self.base/'test-wrapper.bash'; wrapper.write_text('source "$1"\n')
        result=subprocess.run(['bash',str(wrapper),str(payload/'tests/fixtures/organizer-v3.bash')],env=env,capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        files=list((self.base/'state/picture-frame/relocation-receipts').glob('run-*/receipt-*.json')); self.assertEqual(len(files),1)
        self.record=receipt.read_receipt(files[0]); self.assertEqual(self.record['source'],new_source)
        self.assertEqual(len(self.run_rec()['cache_rebound']),3)
        self.assertEqual(self.query('SELECT path FROM pictures WHERE id=42'),[('CameraUploads/2026/2026-12/'+name,)])

    def test_preview(self):
        old=self.db.read_bytes(); report=self.run_rec(False); self.assertFalse(report['applied']); self.assertIsNone(report['backup']); self.assertEqual(self.db.read_bytes(),old)
    def test_destination_already_indexed(self):
        self.edit('INSERT INTO pictures(id,path,rotation,show) VALUES(43,?,0,1)',(self.dst,)); old=self.db.read_bytes(); report=self.run_rec(); self.assertEqual(report['classification'],'destination_already_indexed'); self.assertEqual(self.db.read_bytes(),old)
    def test_destination_alias(self):
        self.edit('INSERT INTO pictures(id,path,rotation,show) VALUES(43,?,0,1)',(self.dst.replace('CameraUploads','Camera Uploads'),)); self.assertEqual(self.run_rec()['classification'],'destination_already_indexed')
    def test_text_keep_conflict(self):
        self.edit('INSERT INTO text_keeps VALUES(?)',(self.dst,)); self.assertEqual(self.run_rec()['classification'],'text_keep_conflict')
    def test_stale_cache(self):
        self.edit("UPDATE pictures SET dimensions_file_stamp='stale',text_scan_stamp='stale' WHERE id=42"); self.assertEqual(self.run_rec()['cache_rebound'],[]); self.assertEqual(self.query('SELECT dimensions_file_stamp,text_scan_stamp,face_scan_key FROM pictures WHERE id=42'),[(None,None,None)])
    def test_bad_bounds(self):
        self.edit("UPDATE pictures SET face_bounds='[0,0,2,2]' WHERE id=42"); self.assertNotIn('face_scan_key',self.run_rec()['cache_rebound'])
    def test_orientation_changed(self):
        self.edit('UPDATE pictures SET rotation=180 WHERE id=42'); self.assertNotIn('face_scan_key',self.run_rec()['cache_rebound'])
    def test_no_face(self):
        self.edit('UPDATE pictures SET face_bounds=NULL WHERE id=42'); self.assertIn('face_scan_key',self.run_rec()['cache_rebound'])
    def test_source_returns(self):
        (self.root/self.src).write_bytes(b'image bytes'); self.assertRaises(ValueError,self.run_rec)
    def test_changed_content(self):
        (self.root/self.dst).write_bytes(b'changed'); self.assertRaises(ValueError,self.run_rec)
    def test_sync(self):
        self.edit('CREATE TABLE sync_receipts(id integer)'); self.assertRaises(ValueError,self.run_rec)
    def test_unknown_trigger(self):
        self.edit('CREATE TRIGGER tr AFTER UPDATE ON pictures BEGIN DELETE FROM people; END'); self.assertRaises(ValueError,self.run_rec)
    def test_lock(self):
        with cleanup.lock(self.runtime/'operation.lock'): self.assertRaises(BlockingIOError,self.run_rec)
    def test_wal(self):
        self.edit('PRAGMA journal_mode=WAL'); self.assertTrue(self.run_rec()['applied'])
    def test_repeat_safe(self):
        self.run_rec(); old=self.db.read_bytes(); self.assertRaises(ValueError,self.run_rec); self.assertEqual(old,self.db.read_bytes())
    def test_rollback(self):
        original=cleanup.snapshot; calls=0
        def bad(con):
            nonlocal calls; calls+=1; data=original(con)
            if calls==3: data['people']=[]
            return data
        with patch.object(cleanup,'snapshot',bad): self.assertRaises(ValueError,self.run_rec)
        self.assertEqual(self.query('SELECT path FROM pictures WHERE id=42'),[(self.src,)])
    def test_changed_after_backup(self):
        original=cleanup.write_report
        def modify(path,report):
            original(path,report)
            if path.name=='intent.json': (self.root/self.dst).write_bytes(b'different')
        with patch.object(cleanup,'write_report',modify): self.assertRaises(ValueError,self.run_rec)
        self.assertEqual(self.query('SELECT path FROM pictures WHERE id=42'),[(self.src,)])

if __name__=='__main__': unittest.main()
