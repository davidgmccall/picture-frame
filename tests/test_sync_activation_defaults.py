"""Regression for configurations using DEFAULT instead of a hostname section."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from envconfigparser import EnvConfigParser
from envconfigparser import parser as ep
from pictureframe import sync_activate as x, sync_activation_gate as gate
import test_sync_activation_parser as fixtures

class DefaultActivationTests(unittest.TestCase):
    def setUp(self):
        f=fixtures.ParserActivationTests(); f.setUp(); self.addCleanup(f.doCleanups); self.t=f.t
        self.proposals={h:dict(self.t.proposal) for h in x.r.HOSTS}
        self.original=('[DEFAULT]\nFRAME_DB = '+str(self.t.t.catalog)+'\nSYNC_ENABLED = False\nfoo = bar\n# preserve me\n').encode()
    def test_default_only_all_online(self):
        new=x.render(self.original,self.proposals); p=x.parse(new)
        self.assertEqual(p.sections(),sorted(x.r.HOSTS)); self.assertEqual(p.defaults(),x.parse(self.original).defaults())
        for h in x.r.HOSTS:
            self.assertTrue(p[h].getboolean('SYNC_ENABLED')); self.assertEqual(p[h]['foo'],'bar')
        self.assertIn(b'# preserve me',new); self.assertEqual(x.render(new,self.proposals),new)
    def test_mixed_sections_preserve_offline(self):
        old=self.original+b'[raspad]\nfoo = special\n[clevo]\nfoo = offline\n[other]\nfoo = unrelated\n'
        before=x.parse(old); new=x.render(old,self.proposals); after=x.parse(new)
        self.assertEqual(dict(before['clevo']),dict(after['clevo'])); self.assertEqual(dict(before['other']),dict(after['other']))
        self.assertEqual(after['raspad']['foo'],'special'); self.assertEqual(after['raspad5']['foo'],'bar'); self.assertEqual(x.render(new,self.proposals),new)
    def test_default_fallback_offline_actual_parser(self):
        p=EnvConfigParser(); p.read_string(x.render(self.original,self.proposals).decode())
        self.assertFalse(p['clevo']['SYNC_ENABLED']); self.assertEqual(p['clevo']['foo'],'bar')
        for h in x.r.HOSTS:self.assertTrue(p[h]['SYNC_ENABLED'])
    def test_default_not_target(self):
        with self.assertRaisesRegex(ValueError,'Cannot activate DEFAULT'):x.render(self.original,{'DEFAULT':self.t.proposal})
    def test_default_without_final_newline_crlf(self):
        old=b'[DEFAULT]\r\nfoo = x'; new=x.render(old,self.proposals)
        self.assertEqual(x.parse(new)['raspad5']['foo'],'x'); self.assertNotIn(b'\n',new.replace(b'\r\n',b''))
    def test_full_activation_with_default_and_mixed_ini(self):
        t=self.t; t.q['proposals']=self.proposals
        for i,name in enumerate(x.NAMES):
            data=self.original+(b'[raspad5]\nfoo = alternate\n' if i else b'')
            f=t.t.root/name; f.write_bytes(data); (t.folder/name).write_bytes(data); t.expected['ini_sha256'][name]=x.m.sha(f)
        (t.folder/'result.json').write_text(__import__('json').dumps(t.expected))
        transport=Path(t.proposal['SYNC_TRANSFER_DIR']); prior=x.m.sync_worker.filesystem_type
        with patch.object(x.m.sync_worker,'filesystem_type',side_effect=lambda p:'fuse.rclone' if Path(p)==transport else prior(p)):
            for stage in ('prepare','create','probe'):x.execute(t.q,stage)
            for h in x.r.HOSTS:
                if h!='raspad':(transport/('activation-probe-'+h+'.json')).write_bytes(t.q['probe'].encode()+h.encode())
            for stage in ('probe-all','configure','verify','authorize','final'):x.execute(t.q,stage)
        self.assertTrue(gate.marker().exists()); self.assertEqual(x.m.sha(t.t.catalog),t.commit['catalog_sha256'])
        for name in x.NAMES:
            p=EnvConfigParser(); p.read(str(t.t.root/name)); self.assertTrue(p['raspad']['SYNC_ENABLED']); self.assertFalse(p['clevo']['SYNC_ENABLED'])
