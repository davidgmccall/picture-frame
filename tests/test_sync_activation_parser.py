"""Exercise activation against the actual application INI parser, not a mock."""
import os
import json
from pathlib import Path
from unittest.mock import patch
import unittest
from pictureframe import sync_activate as x, sync_registry as sr, sync_activation_gate as gate
import test_sync_activation_recovery as recovery
from envconfigparser import EnvConfigParser
from envconfigparser import parser as ep

class ParserActivationTests(unittest.TestCase):
    def setUp(self):
        t=recovery.RecoveredActivationTests(); t.setUp(); self.addCleanup(t.doCleanups); self.t=t
        p=patch.dict(os.environ,{},clear=False); p.start(); self.addCleanup(p.stop)
        p=patch.object(ep,'HOSTNAME','raspad'); p.start(); self.addCleanup(p.stop)
        for name in x.NAMES:
            f=t.t.root/name
            f.write_text('[raspad]\nFRAME_DB = '+str(t.t.catalog)+'\nSYNC_ENABLED = False\nfoo = bar\n')
            (t.folder/name).write_bytes(f.read_bytes()); t.expected['ini_sha256'][name]=x.m.sha(f)
        (t.folder/'result.json').write_text(json.dumps(t.expected))
    def test_real_parser_and_marker(self):
        t=self.t; f=t.t.root/x.NAMES[0]; f.write_bytes(x.render(f.read_bytes(),t.q['proposals']))
        p=EnvConfigParser(); p.read(str(f)); section=p['raspad']
        self.assertTrue(section['SYNC_TRANSFER_DIR'].endswith('/'))
        settings=x.typed(t.t.root,x.NAMES[0],'raspad',t.t.catalog,t.proposal)
        self.assertEqual(settings.transfer_dir,t.proposal['SYNC_TRANSFER_DIR'])
        gate.marker().write_text(json.dumps(dict(version=2,identity=gate.identity(settings,t.t.catalog))))
        gate.marker().chmod(0o600)
        self.assertEqual(gate.require_activation(section,'raspad',t.t.catalog),settings)
        self.assertEqual(gate.require_activation(dict(t.proposal,SYNC_ENABLED=True),'raspad',t.t.catalog),settings)
    def test_wrong_directory_still_rejected(self):
        t=self.t; f=t.t.root/x.NAMES[0]; f.write_bytes(x.render(f.read_bytes(),{'raspad':dict(t.proposal,SYNC_TRANSFER_DIR='/wrong/transport')}))
        with self.assertRaisesRegex(ValueError,'transfer_dir'):x.typed(t.t.root,x.NAMES[0],'raspad',t.t.catalog,t.proposal)
    def test_prepare_preserves_failed_directory(self):
        t=self.t; old=x.c.gate._directory()/('activation-'+t.commit['plan_sha256'][:16]); old.mkdir(); (old/'partial').write_text('preserve')
        result=x.execute(t.q,'prepare')
        self.assertFalse(result['authorized']); self.assertNotEqual(Path(result['backup']),old)
        self.assertEqual((old/'partial').read_text(),'preserve'); self.assertTrue((Path(result['backup'])/'prepared.json').exists())
        for name in x.NAMES:self.assertEqual(x.m.sha(t.t.root/name),t.expected['ini_sha256'][name])
        self.assertFalse(gate.marker().exists()); self.assertFalse(Path(t.proposal['SYNC_TRANSFER_DIR']).exists())
    def test_directory_normalization_is_lexical(self):
        t=self.t; p=dict(t.proposal,SYNC_ENABLED=True); k=dict(hostname='raspad',catalog=t.t.catalog.name)
        a=sr.load_settings(p,**k)
        self.assertEqual(a,sr.load_settings(dict(p,SYNC_TRANSFER_DIR=a.transfer_dir+'//'),**k))
        self.assertNotEqual(a,sr.load_settings(dict(p,SYNC_TRANSFER_DIR=a.transfer_dir+'/other'),**k))
        self.assertEqual(sr.load_settings(dict(p,SYNC_TRANSFER_DIR='/'),**k).transfer_dir,'/')
    def test_all_stages_with_actual_parser(self):
        t=self.t; transport=Path(t.proposal['SYNC_TRANSFER_DIR']); prior=x.m.sync_worker.filesystem_type
        with patch.object(x.m.sync_worker,'filesystem_type',side_effect=lambda p:'fuse.rclone' if Path(p)==transport else prior(p)):
            for stage in ('prepare','create','probe'):
                self.assertFalse(x.execute(t.q,stage)['authorized'])
            for h in x.r.HOSTS:
                if h!='raspad':(transport/('activation-probe-'+h+'.json')).write_bytes(t.q['probe'].encode()+h.encode())
            for stage in ('probe-all','configure','verify','authorize','final'):
                result=x.execute(t.q,stage)
                self.assertEqual(result['authorized'],stage in ('authorize','final'))
            self.assertTrue(gate.marker().exists()); self.assertEqual(x.m.sha(t.t.catalog),t.commit['catalog_sha256'])
            for name in x.NAMES:
                self.assertTrue(x.typed(t.t.root,name,'raspad',t.t.catalog,t.proposal).enabled)

    def test_fresh_preflight_and_unknown_stage(self):
        t = self.t
        t.q.update(recovered=False, cutover_dir=str(t.folder))
        with patch.object(x.a, 'execute', return_value=dict(t.expected, activation_ready=True)):
            with self.assertRaisesRegex(ValueError, 'Fresh activation preflight differs'):
                x.execute(t.q, 'prepare')
        with patch.object(x.a, 'execute', return_value=t.expected) as preflight:
            result = x.execute(t.q, 'prepare')
        self.assertFalse(result['authorized'])
        preflight.assert_called_once()
        with self.assertRaisesRegex(ValueError, 'Unknown activation stage'):
            x.execute(t.q, 'unknown')
        self.assertFalse(gate.marker().exists())
        self.assertEqual(x.m.sha(t.t.catalog), t.commit['catalog_sha256'])
