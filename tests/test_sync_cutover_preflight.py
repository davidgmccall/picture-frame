import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from pictureframe import sync_cutover_preflight as p, sync_migration as m, sync_reconcile as r


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); self.catalog=self.root/'.frame.dropbox.db'
        self.transfer=self.root/'transfer'; self.transfer.mkdir()
        self.photos=self.root/'photos'; self.photos.mkdir()
        self.output=self.root/'output'; self.state=self.root/'state'
        self.source=self.root/'source.py'; self.source.write_text('x=1\n')
        self.path='a.jpg'
        with closing(sqlite3.connect(self.catalog)) as c:
            c.execute('CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER,lastShownTS INTEGER)')
            c.execute('CREATE TABLE text_keeps(path TEXT PRIMARY KEY)')
            c.execute('INSERT INTO pictures VALUES(?,0,NULL,1,10)',(self.path,)); c.commit()
        self.old={'host':'raspad','catalog':self.catalog.name,'local_rows':m.metadata(self.catalog),'imports':{}}
        self.image={'status':'ok','sha256':'a'*64,'tag_state':'valid','exif':1,'size':[5,5]}
        self.request={'host':'raspad','checkout':str(self.root),'output':str(self.output),'report':self.old,
                      'evidence':{'host':'raspad','photos':{self.path:self.image}},'plan_sha256':'b'*64,
                      'source_sha256':{'source.py':m.sha(self.source)}}
        original=m.sync_worker.filesystem_type
        self.start_patch(patch.object(m.sync_worker,'filesystem_type',side_effect=lambda path:'fuse.rclone' if Path(path)==self.transfer else original(path)))
        self.start_patch(patch.object(p.socket,'gethostname',return_value='raspad'))
        self.start_patch(patch.object(p.gate,'_state_dir',return_value=self.state))
        self.photo=self.start_patch(patch.object(p.a,'photo',return_value=self.image))
        self.start_patch(patch.object(p,'process_counts',return_value={'picture-frame.py':1}))
    def start_patch(self,patcher):
        self.addCleanup(patcher.stop); return patcher.start()
    def run_host(self):
        return p.validate_host(self.request,resolve_config=lambda *_:(self.catalog,self.transfer,self.photos))
    def update(self,sql):
        with closing(sqlite3.connect(self.catalog)) as c:
            c.execute(sql); c.commit()
    def test_match_and_no_live_write(self):
        before=m.sha(self.catalog); result=self.run_host()
        self.assertTrue(result['preflight_matches']); self.assertFalse(result['activation_ready'])
        self.assertEqual(m.sha(self.catalog),before); self.assertFalse(self.state.exists())
        self.assertEqual(m.sha(self.output/'capture/local.db'),result['fresh_backup_sha256'])
        self.assertEqual(result['process_counts'],{'picture-frame.py':1})
    def test_timestamp_change_allowed(self):
        self.update('UPDATE pictures SET lastShownTS=50'); self.assertTrue(self.run_host()['preflight_matches'])
    def test_metadata_change_stops(self):
        self.update('UPDATE pictures SET show=0'); result=self.run_host()
        self.assertFalse(result['preflight_matches']); self.assertEqual(result['metadata_delta']['changed'],1)
    def test_new_photo_stops(self):
        self.update("INSERT INTO pictures VALUES('b.jpg',0,NULL,1,0)")
        self.assertEqual(self.run_host()['metadata_delta']['added'],1)
    def test_image_change_stops(self):
        self.photo.return_value=dict(self.image,sha256='c'*64)
        self.assertFalse(self.run_host()['preflight_matches'])
    def test_change_during_audit_stops(self):
        def change(*args):
            self.update('UPDATE pictures SET rotation=90'); return self.image
        self.photo.side_effect=change
        self.assertEqual(self.run_host()['during_preflight_delta']['changed'],1)
    def test_new_import_stops(self):
        (self.transfer/'clevo.frame.import.db').write_bytes(self.catalog.read_bytes())
        result=self.run_host(); self.assertFalse(result['preflight_matches']); self.assertEqual(result['import_delta']['added'],1)
    def test_existing_marker_stops(self):
        self.state.mkdir(); (self.state/'blocked').write_text('')
        with self.assertRaisesRegex(ValueError,'fence already active'):self.run_host()
        self.assertFalse(self.output.exists())
    def test_wal_stops(self):
        self.update('PRAGMA journal_mode=WAL')
        with self.assertRaisesRegex(ValueError,'DELETE mode'):self.run_host()
    def test_source_mismatch_stops(self):
        self.source.write_text('x=2\n')
        with self.assertRaisesRegex(ValueError,'source mismatch'):self.run_host()
        self.assertFalse(self.output.exists())
    def test_repeat_refuses(self):
        self.run_host()
        with self.assertRaises(FileExistsError):self.run_host()
    def test_ssh_route_and_checksum(self):
        request=dict(self.request,host='raspad5')
        result={'host':'raspad5','plan_sha256':request['plan_sha256'],'source_sha256':request['source_sha256']}
        raw=json.dumps(result).encode()
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,hashlib.sha256(raw).hexdigest().encode()+b'\n'+raw)) as proc:
            self.assertEqual(p.fetch(request),result)
            self.assertIn('dgmpi@raspad5',proc.call_args.args[0]); self.assertNotIn(str(self.catalog),str(proc.call_args.args[0]))
        with patch.object(p.subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'bad\n'+raw)):
            with self.assertRaisesRegex(ValueError,'checksum'):p.fetch(request)
        with self.assertRaisesRegex(ValueError,'Unexpected host'):p.fetch(dict(request,host='clevo'))
