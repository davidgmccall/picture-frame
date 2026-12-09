import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from pictureframe import sync_production_cutover as c, sync_migration as m, sync_reconcile as r
import test_sync_baseline as fixtures


class CutoverTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.BaselineTests(); self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        self.root=self.fixture.root; self.plan,self.reports,self.roster=self.fixture.load()
        self.catalog=self.fixture.copy(); self.transfer=self.root/'transfer'; self.transfer.mkdir()
        self.photos=self.root/'photos'; self.photos.mkdir(); self.state=self.root/'gate'; self.output=self.root/'cutover'
        self.request=dict(host='raspad',checkout=str(self.root),output=str(self.output),plan=self.plan,reports=self.reports,roster=self.roster,plan_sha256=self.fixture.digest,source_sha256={},evidence={'host':'raspad','photos':{'a.jpg':{'status':'missing'}}})
        original=m.sync_worker.filesystem_type
        self.patch(m.sync_worker,'filesystem_type',side_effect=lambda p:'fuse.rclone' if Path(p)==self.transfer else original(p))
        self.patch(c.socket,'gethostname',return_value='raspad'); self.patch(c.p,'config',return_value=(self.catalog,self.transfer,self.photos)); self.patch(c.gate,'_state_dir',return_value=self.state)
        self.patch(c,'processes',return_value=[]); self.patch(c,'stop_frame'); self.photo=self.patch(c.a,'photo',return_value={'status':'missing'})
    def patch(self,obj,name,**kw):
        p=patch.object(obj,name,**kw); self.addCleanup(p.stop); return p.start()
    def run_stage(self,stage): return c.execute(self.request,stage)
    def prepare(self):
        self.run_stage('check'); self.run_stage('stop'); return self.run_stage('prepare')
    def test_real_commit_and_recovery(self):
        before=m.sha(self.catalog); prepared=self.prepare(); self.assertEqual(m.sha(self.catalog),before)
        self.assertEqual(prepared['backup_sha256'],before); self.assertEqual(m.sha(self.output/'recovery.db'),before)
        result=self.run_stage('commit'); self.assertTrue(result['production_modified']); self.assertFalse(result['activation_ready'])
        self.assertEqual(m.sha(self.output/'recovery.db'),before); self.assertTrue((self.state/'blocked').exists())
        self.assertEqual(c.read_json(self.output/'committed.json'),result)
        with closing(sqlite3.connect(self.catalog)) as conn:
            self.assertEqual(conn.execute('SELECT counter FROM sync_logical_clock').fetchone(),(1,))
    def test_repeat_refused(self):
        self.prepare(); self.run_stage('commit')
        with self.assertRaises(RuntimeError):self.run_stage('commit')
    def test_stale_catalog_after_prepare(self):
        self.prepare()
        with closing(sqlite3.connect(self.catalog)) as conn: conn.execute('UPDATE pictures SET lastShownTS=100'); conn.commit()
        with self.assertRaisesRegex(ValueError,'changed since'): self.run_stage('commit')
        self.assertTrue((self.output/'commit-intent.json').exists()); self.assertFalse((self.output/'committed.json').exists())
    def test_changed_photo_stops(self):
        self.prepare(); self.photo.return_value={'status':'ok'}
        with self.assertRaisesRegex(ValueError,'Photo evidence'):self.run_stage('commit')
        self.assertFalse((self.output/'commit-intent.json').exists())
    def test_changed_import_stops(self):
        self.prepare(); (self.transfer/'new.import.db').write_bytes(b'new')
        with self.assertRaisesRegex(ValueError,'manifest'):self.run_stage('commit')
    def test_backup_tamper_stops(self):
        self.prepare(); (self.output/'recovery.db').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'Recovery backup'): self.run_stage('commit')
    def test_existing_fence_stops_check(self):
        c.gate.block_legacy()
        with self.assertRaises(RuntimeError): self.run_stage('check')
    def test_no_commit_without_prepare(self):
        self.run_stage('stop')
        with self.assertRaises(FileNotFoundError):self.run_stage('commit')
    def test_wrong_host_stops(self):
        with self.assertRaisesRegex(ValueError,'Wrong host'):c.execute(dict(self.request,host='clevo'),'check')
    def test_running_scanner_stops_check(self):
        with patch.object(c,'processes',return_value=[(1,'picturesDB5.py','picturesDB5.py')]):
            with self.assertRaisesRegex(RuntimeError,'Scanner'):self.run_stage('check')
    def coordinate(self,fail=None):
        requests={h:dict(self.request,host=h) for h in r.HOSTS}; calls=[]
        def call(q,stage):
            h=q['host']; calls.append((stage,h))
            if fail==(stage,h):raise RuntimeError('injected')
            return c.result(q,stage,legacy_fence_active=True,outbox_messages=sum(len(v) for v in self.plan['deferred'].values()) if h==r.HOSTS[0] else 0)
        return requests,calls,call
    def test_all_prepare_before_commit(self):
        req,calls,call=self.coordinate(); c.coordinate(req,self.output,call=call)
        self.assertEqual(calls,[(s,h) for s in ('check','stop','prepare','commit') for h in r.HOSTS]); self.assertTrue((self.output/'summary.json').exists())
    def test_prepare_failure_no_commit(self):
        req,calls,call=self.coordinate(('prepare',r.HOSTS[-1]))
        with self.assertRaises(RuntimeError):c.coordinate(req,self.output,call=call)
        self.assertNotIn('commit',[s for s,h in calls]); self.assertFalse((self.output/'summary.json').exists())
    def test_partial_commit_records(self):
        req,calls,call=self.coordinate(('commit',r.HOSTS[1]))
        with self.assertRaises(RuntimeError):c.coordinate(req,self.output,call=call)
        self.assertTrue((self.output/f'commit-{r.HOSTS[0]}.json').exists()); self.assertTrue((self.output/f'commit-{r.HOSTS[1]}-intent.json').exists()); self.assertFalse((self.output/'summary.json').exists())
    def test_wrong_result_stops(self):
        req,calls,call=self.coordinate()
        with self.assertRaisesRegex(ValueError,'Response identity'):c.coordinate(req,self.output,call=lambda q,s:c.result(dict(q,host='clevo'),s))
