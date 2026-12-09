import json
import os
from pathlib import Path
import shutil
import sqlite3
from contextlib import closing
import unittest
from unittest.mock import patch
from pictureframe import sync_activate as x, sync_production_cutover as c, sync_migration as m, sync_activation_gate as gate
import test_sync_production_cutover as fixtures


class RecoveredActivationTests(unittest.TestCase):
    def setUp(self):
        t=fixtures.CutoverTests(); t.setUp(); self.addCleanup(t.doCleanups); self.t=t
        mask=os.umask(0o077); self.addCleanup(os.umask,mask)
        t.prepare(); self.commit=t.run_stage('commit'); self.commit['changed_paths']=0
        t.patch(Path,'home',return_value=t.root)
        self.folder=t.root/'.local/state/picture-frame/migration/recovery-DB7c.1e.6b-test-raspad'; self.folder.mkdir(mode=0o700,parents=True)
        self.proposal=x.a.proposed_settings('raspad',t.catalog,t.roster,t.transfer,self.commit['plan_sha256'])
        self.imports={}
        # A real DELETE snapshot and a legacy import, kept separate from the live catalog.
        legacy=t.transfer/'clevo.frame.import.db'
        with closing(sqlite3.connect(legacy)) as conn:
            conn.execute('CREATE TABLE sample (v INTEGER)'); conn.commit()
        self.imports[legacy.name]={'sha256':m.sha(legacy)}
        for src,dst in ((t.catalog,'committed-catalog.db'),(t.output/'recovery.db','recovery.db'),(legacy,'pending-'+legacy.name)):
            shutil.copyfile(src,self.folder/dst)
        ini={}
        for name in x.NAMES:
            f=t.root/name; f.write_text('[raspad]\nfoo=bar\nSYNC_ENABLED=False\n'); shutil.copyfile(f,self.folder/name); ini[name]=m.sha(f)
        self.expected=dict(host='raspad',plan_sha256=self.commit['plan_sha256'],catalog_sha256=self.commit['catalog_sha256'],field_versions=self.commit['field_versions'],logical_clock=self.commit['logical_clock'],catalog_path=str(t.catalog),committed_catalog_preserved=True,activation_ready=False,production_modified=False,legacy_fence_active=True,private_directory=str(self.folder),original_backup_found=True,original_backup_sha256=self.commit['backup_sha256'],pending_by_recipient=x.a.verify_catalog(t.catalog,self.commit,t.roster),proposal=self.proposal,ini_sha256=ini)
        c.durable_json(self.folder/'verified-original-commit.json',self.commit)
        c.durable_json(self.folder/'result.json',self.expected)
        self.q=dict(host='raspad',checkout=str(t.root),committed=self.commit,preflight=self.expected,roster=t.roster,imports=self.imports,proposals={'raspad':self.proposal},source_sha256={},recovered=True,accept_missing_original=False,probe='token')
    def verify(self):return x.verify_recovered(self.q,self.t.root)
    def missing(self):
        (self.folder/'recovery.db').unlink(); self.expected.update(original_backup_found=False,original_backup_sha256=None)
        (self.folder/'result.json').write_text(json.dumps(self.expected))
    def test_original_present(self):
        self.assertEqual(self.verify(),(self.t.catalog,self.t.transfer,self.t.photos)); self.assertEqual(m.sha(self.t.catalog),self.commit['catalog_sha256']); self.assertFalse(gate.marker().exists())
    def test_missing_original_requires_acceptance(self):
        self.missing()
        with self.assertRaisesRegex(ValueError,'not accepted'):self.verify()
        self.q['accept_missing_original']=True; self.verify(); self.assertFalse((self.folder/'recovery.db').exists())
    def test_original_corruption(self):
        (self.folder/'recovery.db').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'Original recovery backup changed'):self.verify()
    def test_committed_copy_corruption(self):
        (self.folder/'committed-catalog.db').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'Preserved committed backup changed'):self.verify()
    def test_live_catalog_drift(self):
        with closing(sqlite3.connect(self.t.catalog)) as conn:conn.execute('UPDATE pictures SET lastShownTS=888'); conn.commit()
        with self.assertRaisesRegex(ValueError,'Committed catalog checksum changed'):self.verify()
    def test_preserved_ini_drift(self):
        (self.folder/x.NAMES[0]).write_text('bad')
        with self.assertRaisesRegex(ValueError,'INI changed'):self.verify()
    def test_live_ini_drift(self):
        (self.t.root/x.NAMES[0]).write_text('bad')
        with self.assertRaisesRegex(ValueError,'INI changed'):self.verify()
    def test_import_copy_drift(self):
        (self.folder/'pending-clevo.frame.import.db').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'Preserved import changed'):self.verify()
    def test_record_tamper(self):
        (self.folder/'result.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'Saved host recovery record changed'):self.verify()
    def test_prepare_without_downloads(self):
        self.missing(); self.q['accept_missing_original']=True
        with patch.object(x,'typed'):
            result=x.execute(self.q,'prepare')
        self.assertFalse(result['authorized']); self.assertFalse(gate.marker().exists()); self.assertTrue((Path(result['backup'])/'prepared.json').exists()); self.assertFalse((self.t.root/'Downloads').exists()); self.assertEqual(m.sha(self.t.catalog),self.commit['catalog_sha256'])
