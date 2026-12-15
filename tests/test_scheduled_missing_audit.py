import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pictureframe"))
import scheduled_missing_audit as scheduled
import missing_file_audit as audit

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name); self.root=self.base/'Pictures'; self.root.mkdir()
        self.drop=self.base/'Dropbox'; (self.drop/'Pictures/all').mkdir(parents=True); (self.drop/'Camera Uploads').mkdir()
        (self.root/'all').symlink_to(self.drop/'Pictures/all'); (self.root/'CameraUploads').symlink_to(self.drop/'Camera Uploads')
        self.db=self.root/'catalog.db'; self.out=self.base/'output'; self.con=sqlite3.connect(self.db); self.addCleanup(self.con.close)
        self.con.execute('CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT,show INTEGER)'); self.con.execute("INSERT INTO pictures VALUES(1,'all/a.jpg',1)"); self.con.commit()
        (self.root/'all/a.jpg').write_bytes(b'abc')
    def run_audit(self): return scheduled.run(self.root,self.drop,self.db,self.out)
    def inventory(self, ns, path): return {'all/keep.jpg':('all/keep.jpg',3)} if ns==audit.PICTURES else {}
    def test_present_no_network(self):
        before=self.db.read_bytes()
        with patch.object(audit,'fetch_inventory',side_effect=AssertionError('unexpected SSH')): r=self.run_audit()
        self.assertEqual(r['counts'],{'present':1}); self.assertIsNone(r['remote_counts']); self.assertFalse(r['deletion_authorized']); self.assertEqual(before,self.db.read_bytes())
    def test_missing_fetches_both(self):
        (self.root/'all/a.jpg').unlink(); before=self.db.read_bytes()
        with patch.object(audit,'fetch_inventory',side_effect=self.inventory) as f: r=self.run_audit()
        self.assertEqual(f.call_count,2); self.assertEqual(r['counts'],{'remote_absent_candidate':1}); self.assertFalse(r['deletion_authorized']); self.assertEqual(before,self.db.read_bytes()); self.assertEqual(list(self.out.iterdir()),[self.out/'latest.json'])
    def test_remote_present(self):
        (self.root/'all/a.jpg').unlink()
        with patch.object(audit,'fetch_inventory',side_effect=lambda n,p: {'all/a.jpg':('all/a.jpg',3)} if n==audit.PICTURES else {}): r=self.run_audit()
        self.assertEqual(r['counts'],{'remote_present':1})
    def test_camera_move(self):
        self.con.execute("UPDATE pictures SET path='CameraUploads/a.jpg'"); self.con.commit()
        with patch.object(audit,'fetch_inventory',side_effect=lambda n,p: {'all/2026/2026-12/a.jpg':('all/2026/2026-12/a.jpg',3)} if n==audit.PICTURES else {}): r=self.run_audit()
        self.assertEqual(r['counts'],{'possible_move_or_duplicate':1})
    def test_failed_listing_keeps_previous_report(self):
        self.run_audit(); old=(self.out/'latest.json').read_bytes(); (self.root/'all/a.jpg').unlink()
        with patch.object(audit,'fetch_inventory',side_effect=OSError('SSH unavailable')):
            with self.assertRaises(OSError): self.run_audit()
        self.assertEqual(old,(self.out/'latest.json').read_bytes()); self.assertEqual(list(self.out.iterdir()),[self.out/'latest.json'])
    def test_empty_catalog_rejected(self):
        self.con.execute('DELETE FROM pictures'); self.con.commit()
        with self.assertRaises(ValueError): self.run_audit()
        self.assertFalse((self.out/'latest.json').exists())
    def test_link_report_rejected(self):
        self.out.mkdir(mode=0o700); target=self.base/'target'; target.write_text('unchanged'); (self.out/'latest.json').symlink_to(target)
        with self.assertRaises(ValueError): self.run_audit()
        self.assertEqual(target.read_text(),'unchanged')
    def test_reread_after_remote(self):
        (self.root/'all/a.jpg').unlink()
        def changed(ns,p):
            (self.root/'all/a.jpg').write_bytes(b'abc'); return self.inventory(ns,p)
        with patch.object(audit,'fetch_inventory',side_effect=changed): r=self.run_audit()
        self.assertEqual(r['counts'],{'present':1})
    def test_sync_history_retained(self):
        self.con.execute('CREATE TABLE sync_receipts(id INTEGER)'); self.con.commit(); r=self.run_audit(); self.assertTrue(r['sync_history']); self.assertFalse(r['deletion_authorized'])
    def test_repeat_replaces_report(self):
        self.run_audit(); self.run_audit(); self.assertEqual(list(self.out.iterdir()),[self.out/'latest.json'])
    def test_broken_mapping(self):
        (self.root/'all').unlink(); (self.root/'all').symlink_to(self.base/'gone')
        with patch.object(audit,'fetch_inventory',side_effect=self.inventory): r=self.run_audit()
        self.assertEqual(r['counts'],{'unavailable':1})
    def test_missing_root(self):
        with self.assertRaises(OSError): scheduled.run(self.base/'missing',self.drop,self.db,self.out)

if __name__=='__main__': unittest.main()
