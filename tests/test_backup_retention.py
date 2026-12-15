import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import backup_retention as r

class RetentionTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.state=Path(t.name); self.runtime=self.state/'detection-runtime'; self.runtime.mkdir(mode=0o700)
        self.cron=self.runtime/'cron'; self.cron.mkdir(mode=0o700)
        self.folder=self.cron/'retention-v1'; self.folder.mkdir(mode=0o700)
        self.auto=self.cron/'automatic-cleanup-v1'; self.auto.mkdir(mode=0o700)
        self.reloc=self.state/'relocation-receipts'; self.reloc.mkdir(mode=0o700)
        self.attempts=self.reloc/'reconciliation-v1'; self.attempts.mkdir(mode=0o700)
        self.runs=self.runtime/'runs'; self.runs.mkdir(mode=0o700)
        self.db=self.state/'catalog.db'; self.db.touch(); self.now=200*r.DAY
        self.n=0
    def put(self,p,data): p.write_bytes(data); p.chmod(0o600)
    def js(self,p,obj): self.put(p,json.dumps(obj).encode())
    def backup(self,kind='cleanup',age=40,complete=True):
        self.n+=1; name=f'{self.n:024x}'
        if kind=='cleanup': d=self.auto/('cleanup-'+name)
        else:
            parent=self.attempts/f'{self.n:064x}'; parent.mkdir(mode=0o700); d=parent/('attempt-'+name)
        d.mkdir(mode=0o700); p=d/('before-'+kind+'.db'); self.put(p,b'fixture '+name.encode()); b=dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        intent=dict(version=1,apply_requested=True,backup=b)
        if kind=='cleanup': intent.update(deleted=0,before_count=10,after_count=10,selected=[[1,'all/x.jpg',1]],approved=[[1,'all/x.jpg',1]]) ; result=dict(intent,deleted=1,after_count=9)
        else: intent.update(applied=False,classification='verified',id=1,source='CameraUploads/x',destination='CameraUploads/2026/2026-12/x'); result=dict(intent,applied=True,classification='reconciled'); self.js(d.parent/'latest.json',result)
        self.js(d/'intent.json',intent)
        if complete: self.js(d/'result.json',result)
        for f in d.iterdir(): os.utime(f,(self.now-age*r.DAY,)*2)
        return p
    def seed(self,kind='cleanup',n=12): return [self.backup(kind,age=40-i) for i in range(n)]
    def go(self,apply=False,**kwargs): return r.run(self.state,self.db,self.folder,apply=apply,now=self.now,**kwargs)
    def workspace(self,i,marked=True,age=15):
        d=self.runs/f'run-{i:04d}'; d.mkdir(mode=0o700); self.put(d/'catchup.log',b'log')
        if marked: r.mark(self.runtime,dict(complete=True,inventory_scope='full',run=str(d)),self.now-age*r.DAY)
        return d
    def test_preview_no_writes(self):
        b=self.seed(); result=self.go(); self.assertEqual(result['cleanup']['eligible'],2); self.assertTrue(all(p.exists() for p in b)); self.assertFalse((self.folder/'latest.json').exists())
    def test_apply_keep_newest(self):
        b=self.seed(); result=self.go(True); self.assertEqual(result['cleanup']['removed'],2); self.assertFalse(b[0].exists()); self.assertTrue(all(p.exists() for p in b[2:])); self.assertEqual(r.read(b[0].parent/'retention-pruned.json')['status'],'pruned'); self.assertTrue((b[0].parent/'intent.json').exists())
    def test_relocation(self):
        b=self.seed('relocation'); self.assertEqual(self.go(True)['relocation']['removed'],2); self.assertTrue(b[-1].exists())
    def test_age(self):
        for i in range(12): self.backup(age=1)
        self.assertEqual(self.go()['cleanup']['eligible'],0)
    def test_interrupted(self):
        self.seed(); p=self.backup(complete=False,age=70); self.assertEqual(self.go(True)['cleanup']['protected'],1); self.assertTrue(p.exists())
    def test_corrupt_newer(self):
        b=self.seed(n=11); self.put(b[-1],b'corrupt'); self.assertEqual(self.go(True)['cleanup']['removed'],0); self.assertTrue(b[0].exists())
    def test_corrupt_old(self):
        b=self.seed(); self.put(b[0],b'corrupt'); self.assertEqual(self.go(True)['cleanup']['removed'],1); self.assertTrue(b[0].exists())
    def test_sidecar_protected(self):
        b=self.seed(); self.put(Path(str(b[0])+'-wal'),b'wal'); self.assertEqual(self.go(True)['cleanup']['removed'],1); self.assertTrue(b[0].exists())
    def test_symlink_refused(self):
        b=self.seed(); b[0].unlink(); b[0].symlink_to(b[1]); self.assertRaises(ValueError,self.go,True); self.assertTrue(b[1].exists())
    def test_hardlink_refused(self):
        b=self.seed(); os.link(b[0],self.state/'other'); self.assertRaises(ValueError,self.go,True)
    def test_limit(self):
        for i in range(30): self.backup(age=50)
        self.assertEqual(self.go(True)['cleanup']['removed'],5)
    def test_daily(self):
        self.seed(); self.go(True); self.assertEqual(self.go(True)['status'],'daily_interval')
    def test_clock_rollback(self):
        self.go(True); self.now-=1; self.assertRaises(ValueError,self.go,True)
    def test_busy(self):
        with r.lock(self.runtime/'operation.lock'): self.assertRaises(BlockingIOError,self.go,True)
    def test_workspace_prune(self):
        ds=[self.workspace(i) for i in range(22)]; self.assertEqual(self.go(True)['workspaces']['removed'],2); self.assertFalse(ds[0].exists())
    def test_workspace_unknown_protected(self):
        ds=[self.workspace(i) for i in range(22)]; self.put(ds[0]/'before.db',b'db'); self.assertEqual(self.go(True)['workspaces']['removed'],1); self.assertTrue(ds[0].exists())
    def test_workspace_unmarked(self):
        d=self.workspace(1,False); self.assertEqual(self.go(True)['workspaces']['protected'],1); self.assertTrue(d.exists())
    def test_workspace_current(self):
        ds=[self.workspace(i) for i in range(22)]; s=self.state/'detection-recovery'; s.mkdir(mode=0o700); q=s/('a'*24); q.mkdir(mode=0o700); self.js(q/'state.json',dict(version=1,last_run=dict(run=str(ds[0])))); self.assertEqual(self.go(True)['workspaces']['removed'],1); self.assertTrue(ds[0].exists())
    def test_workspace_mark_pending(self):
        d=self.workspace(1,False); self.go(True,report=dict(complete=False,inventory_scope='full',run=str(d))); self.assertFalse((d/'retention-complete.json').exists())
    def test_workspace_mark_complete(self):
        d=self.workspace(1,False); self.go(True,report=dict(complete=True,inventory_scope='targeted',run=str(d))); self.assertTrue((d/'retention-complete.json').exists())
    def test_baseline_preserved(self):
        d=self.runtime/'baselines'; d.mkdir(mode=0o700); self.put(d/'checkpoint.db',b'baseline'); self.go(True); self.assertEqual((d/'checkpoint.db').read_bytes(),b'baseline')
    def test_conflicted_relocation(self):
        b=self.seed('relocation'); self.js(b[0].parent.parent/'latest.json',dict(classification='destination_already_indexed')); self.assertEqual(self.go(True)['relocation']['removed'],1); self.assertTrue(b[0].exists())

if __name__=='__main__': unittest.main()
