"""Run the real upgraded shell organizer in a disposable fake home."""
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

PAYLOAD = Path(__file__).resolve().parents[1]

class OrganizerTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name); self.camera=self.home/'Dropbox/Camera Uploads'; self.camera.mkdir(parents=True)
        self.root=self.home/'Pictures'; self.root.mkdir()
        for alias in ('CameraUploads','Camera Uploads'):
            (self.root/alias).symlink_to(self.camera)
        self.repo=self.home/'bin/all/picture-frame'; self.repo.mkdir(parents=True)
        shutil.copytree(PAYLOAD/'pictureframe', self.repo/'pictureframe', ignore=shutil.ignore_patterns('__pycache__'))
        self.python=self.home/'.local/python3/bin/python3'; self.python.parent.mkdir(parents=True); self.python.symlink_to(sys.executable)
        self.db=self.root/'.frame.dropbox.db'
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute('CREATE TABLE pictures (id INTEGER PRIMARY KEY, path TEXT UNIQUE, show INT)')
        self.fakebin=self.home/'fakebin';self.fakebin.mkdir()
        f=self.fakebin/'hostname';f.write_text('#!/bin/sh\necho clevo\n');f.chmod(0o755)
        self.state=self.home/'state'; self.state.mkdir()
        self.env=dict(os.environ, HOME=str(self.home), XDG_STATE_HOME=str(self.state), PATH=str(self.fakebin)+':'+os.environ['PATH'], TZ='UTC', LC_ALL='C')
        self.env.pop('PYTHONPATH',None)
        self.name='2026-12-10 10.24.50.png'

    def add(self,name=None,indexed=True):
        name=name or self.name
        path=self.camera/name;path.write_bytes(b'original bytes')
        if indexed:
            with closing(sqlite3.connect(self.db)) as con, con:
                con.execute('INSERT INTO pictures(path,show) VALUES(?,1)',('CameraUploads/'+name,))
        return path

    def run_organizer(self):
        wrapper=self.home/'test-wrapper.bash'; wrapper.write_text('source "$1"\n')
        return subprocess.run(['bash',str(wrapper),str(PAYLOAD/'tests/fixtures/organizer-v3.bash')],env=self.env,capture_output=True,text=True,timeout=20)

    def receipts(self):
        return list(self.state.rglob('receipt-*.json'))

    def test_real_move(self):
        src=self.add(); before=self.db.read_bytes(); result=self.run_organizer()
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertFalse(src.exists()); dest=self.camera/'2026/2026-12'/self.name
        self.assertEqual(dest.read_bytes(),b'original bytes'); self.assertEqual(self.db.read_bytes(),before)
        receipts=self.receipts();self.assertEqual(len(receipts),1)
        receipt=json.loads(receipts[0].read_text()); self.assertEqual(receipt['destination'],'CameraUploads/2026/2026-12/'+self.name)
        self.assertIn('content_match',result.stdout)
        self.assertEqual(dest.stat().st_mtime,1796898290) # corrected below from UTC calculation

    def test_unindexed_move(self):
        src=self.add(indexed=False);result=self.run_organizer()
        self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertFalse(src.exists());self.assertEqual(self.receipts(),[])
        self.assertIn('not_indexed',result.stdout)

    def test_existing_file_never_overwritten(self):
        src=self.add();dst=self.camera/'2026/2026-12'/self.name;dst.parent.mkdir(parents=True);dst.write_bytes(b'other')
        result=self.run_organizer();self.assertNotEqual(result.returncode,0);self.assertEqual(src.read_bytes(),b'original bytes');self.assertEqual(dst.read_bytes(),b'other')

    def test_missing_catalog_defers(self):
        src=self.add();self.db.unlink();result=self.run_organizer()
        self.assertNotEqual(result.returncode,0);self.assertTrue(src.exists());self.assertEqual(self.receipts(),[])

    def test_bad_mapping_defers(self):
        src=self.add();(self.root/'CameraUploads').unlink();(self.root/'CameraUploads').symlink_to(self.home)
        result=self.run_organizer();self.assertNotEqual(result.returncode,0);self.assertTrue(src.exists())

    def test_nested_symlink_defers(self):
        src=self.add();outside=self.home/'outside';outside.mkdir();(self.camera/'2026').symlink_to(outside)
        result=self.run_organizer();self.assertNotEqual(result.returncode,0);self.assertTrue(src.exists());self.assertEqual(list(outside.iterdir()),[])

    def test_filename_with_spaces_and_newline(self):
        name='a file\nwith space.jpg';src=self.add(name);os.utime(src,(1796898290,1796898290));result=self.run_organizer()
        self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertFalse(src.exists());self.assertTrue((self.camera/'2026/2026-12'/name).is_file())

    def test_repeat(self):
        self.add();first=self.run_organizer();self.assertEqual(first.returncode,0,first.stderr)
        second=self.run_organizer();self.assertEqual(second.returncode,0,second.stderr);self.assertEqual(len(self.receipts()),1)

if __name__=='__main__':unittest.main()
