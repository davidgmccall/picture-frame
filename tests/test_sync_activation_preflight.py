import json
from pathlib import Path
import sqlite3
from contextlib import closing
import unittest
from unittest.mock import patch
from pictureframe import sync_activation_preflight as a, sync_production_cutover as c, sync_migration as m
from pictureframe import sync_reconcile as r
import test_sync_production_cutover as f

class ActivationPreflightTests(unittest.TestCase):
    def setUp(self):
        self.fixture=f.CutoverTests(); self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        t=self.fixture; t.prepare(); self.committed=t.run_stage('commit')
        self.root=t.root; self.catalog=t.catalog; self.transfer=t.transfer
        for n in ('picture-frame.ini','picturesDB5.ini'): (self.root/n).write_text('[raspad]\nSYNC_ENABLED=False\n')
        self.request=dict(host='raspad',checkout=str(self.root),cutover_dir=str(t.output),committed=self.committed,roster=t.roster,imports={},source_sha256={})
    def check(self): return a.execute(self.request)
    def test_success_unchanged(self):
        before=m.sha(self.catalog); result=self.check()
        self.assertEqual(m.sha(self.catalog),before); self.assertFalse(result['activation_ready']); self.assertFalse(result['production_modified']); self.assertFalse(result['proposal']['SYNC_ENABLED']); self.assertIn('clevo',dict(result['proposal']['SYNC_HOSTS'])); self.assertFalse(Path(result['proposal']['SYNC_TRANSFER_DIR']).exists())
    def test_catalog_changed(self):
        with closing(sqlite3.connect(self.catalog)) as con: con.execute('UPDATE pictures SET lastShownTS=999'); con.commit()
        with self.assertRaisesRegex(ValueError,'checksum changed'):self.check()
    def test_backup_changed(self):
        (self.fixture.output/'recovery.db').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'Recovery checksum'): self.check()
    def test_missing_fence(self):
        (self.fixture.state/'blocked').unlink()
        with self.assertRaisesRegex(RuntimeError,'fence missing'):self.check()
    def test_running_frame(self):
        with patch.object(c,'processes',return_value=[(1,'picture-frame.py','picture-frame.py')]):
            with self.assertRaisesRegex(RuntimeError,'running'):self.check()
    def test_existing_transfer(self):
        (self.transfer/('picture-frame-sync-v2-'+self.committed['plan_sha256'][:16])).mkdir()
        with self.assertRaisesRegex(ValueError,'already exists'):self.check()
    def test_new_legacy_import(self):
        (self.transfer/'new.import.db').write_bytes(b'new')
        with self.assertRaisesRegex(ValueError,'manifest'):self.check()
    def test_wrong_host_record(self):
        self.request['host']='clevo'
        with self.assertRaisesRegex(ValueError,'Wrong host'):self.check()
    def test_gate_open(self):
        with patch.object(a.sync_edits,'_APPLICATION_ACTIVATION_READY',True):
            with self.assertRaisesRegex(ValueError,'gate is open'):self.check()
    def test_bad_commit_record(self):
        (self.fixture.output/'committed.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'commit record'):self.check()
    def test_invalid_registry_even_matching_checksum(self):
        with closing(sqlite3.connect(self.catalog)) as con: con.execute("DELETE FROM sync_host_registry WHERE hostname='clevo'"); con.commit()
        expected=dict(self.committed,catalog_sha256=m.sha(self.catalog))
        with self.assertRaisesRegex(ValueError,'roster mismatch'):a.verify_catalog(self.catalog,expected,self.fixture.roster)
    def coordinator(self):
        requests={h:dict(self.request,host=h,committed=dict(self.committed,host=h,outbox_messages=0,deferred_paths=0)) for h in r.HOSTS}
        def call(req):
            e=req['committed']; return dict(e,pending_by_recipient={},production_modified=False,proposal={'SYNC_ENABLED':False,'SYNC_HOSTS':list(req['roster'].items())})
        return requests,call
    def test_all_hosts_required(self):
        requests,call=self.coordinator(); out=self.root/'review-activation'; a.coordinate(requests,out,call=call)
        self.assertTrue(json.loads((out/'summary.json').read_text())['configuration_prepared'])
    def test_partial_results_not_ready(self):
        requests,call=self.coordinator(); out=self.root/'review-activation'
        def failing(req):
            if req['host']=='raspad5':raise RuntimeError('offline')
            return call(req)
        with self.assertRaises(RuntimeError):a.coordinate(requests,out,call=failing)
        self.assertFalse((out/'summary.json').exists())
    def test_mismatched_incoming_counts(self):
        requests,call=self.coordinator(); out=self.root/'review-activation'; requests['raspad']['committed']['deferred_paths']=1
        with self.assertRaisesRegex(ValueError,'Incoming deferred'):a.coordinate(requests,out,call=call)
        self.assertFalse((out/'summary.json').exists())
