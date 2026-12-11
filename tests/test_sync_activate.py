import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import sync_activate as x, sync_activation_gate as gate, sync_edits, sync_registry as sr
from pictureframe import sync_reconcile as r, sync_production_cutover as c

class ActivationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); self.root=Path(temp.name)
        self.catalog=self.root/'frame.db'; self.catalog.touch(); self.state=self.root/'gate'; self.state.mkdir(mode=0o700); (self.state/'blocked').touch()
        for obj,key,value in ((gate.fence,'_state_dir',self.state),(gate.socket,'gethostname','raspad')):
            p=patch.object(obj,key,return_value=value); p.start(); self.addCleanup(p.stop)
        self.proposal=dict(SYNC_ENABLED=False,SYNC_HOSTS=[['raspad','frame.db'],['clevo','frame.db']],SYNC_TRANSFER_DIR='/remote/transport',SYNC_RETRY_SECONDS=30,SYNC_BATCH_SIZE=32)
        self.enabled=dict(self.proposal,SYNC_ENABLED=True)
        self.settings=sr.load_settings(self.enabled,hostname='raspad',catalog='frame.db')
    def permission(self):
        gate.marker().write_text(json.dumps(dict(version=2,identity=gate.identity(self.settings,self.catalog)))); gate.marker().chmod(0o600)
    def test_missing_marker(self):
        with self.assertRaisesRegex(ValueError,'migration'):sync_edits.application_settings(self.enabled,'raspad',self.catalog)
    def test_valid_marker(self):
        self.permission(); self.assertEqual(sync_edits.application_settings(self.enabled,'raspad',self.catalog),self.settings)
    def test_missing_fence(self):
        self.permission(); (self.state/'blocked').unlink()
        with self.assertRaises(ValueError):gate.require_activation(self.enabled,'raspad',self.catalog)
    def test_changed_settings(self):
        self.permission()
        with self.assertRaises(ValueError):gate.require_activation(dict(self.enabled,SYNC_BATCH_SIZE=99),'raspad',self.catalog)
    def test_insecure_marker(self):
        self.permission(); gate.marker().chmod(0o644)
        with self.assertRaises(ValueError):gate.require_activation(self.enabled,'raspad',self.catalog)
    def test_render_preserves_clevo_and_defaults(self):
        old=b'[DEFAULT]\nX = 1\n[raspad]\n# comment\nSYNC_ENABLED=False\nfoo=abc\n[clevo]\nfoo=xyz\nSYNC_ENABLED=False\n'
        new=x.render(old,{'raspad':self.proposal}); p=x.parse(new)
        self.assertEqual(p['raspad']['foo'],'abc'); self.assertTrue(p['raspad'].getboolean('SYNC_ENABLED')); self.assertTrue(p['raspad'].getboolean('SYNC_TEXT_KEEPS')); self.assertFalse(p['clevo'].getboolean('SYNC_ENABLED')); self.assertIn(b'# comment',new); self.assertEqual(x.render(new,{'raspad':self.proposal}),new)
    def test_shared_ini_all_online_sections(self):
        old=b'[raspad]\nfoo=a\n[raspad5]\nfoo=b\n[clevo]\nfoo=c\n'
        new=x.render(old,{'raspad':self.proposal,'raspad5':self.proposal}); self.assertTrue(x.parse(new)['raspad5'].getboolean('SYNC_ENABLED')); self.assertNotIn('SYNC_ENABLED',x.parse(new)['clevo'])
    def test_multiline_refused(self):
        with self.assertRaises(ValueError):x.render(b'[raspad]\nSYNC_HOSTS = [\n  something\n',{'raspad':self.proposal})
    def test_atomic_idempotent_and_stale(self):
        f=self.root/'file'; f.write_bytes(b'a'); f.chmod(0o640); x.atomic_ini(f,b'a',b'b'); x.atomic_ini(f,b'a',b'b'); self.assertEqual(f.stat().st_mode&0o777,0o640)
        with self.assertRaises(ValueError):x.atomic_ini(f,b'a',b'c')
        self.assertEqual(f.read_bytes(),b'b')
    def coordinator(self,fail=None):
        requests={h:dict(host=h,committed={'plan_sha256':'a'*64}) for h in r.HOSTS}; calls=[]
        def call(q,stage):
            h=q['host']; calls.append((stage,h))
            if (stage,h)==fail:raise RuntimeError('failure')
            return dict(host=h,stage=stage,plan_sha256='a'*64,authorized=stage in ('authorize','final'),catalog_unchanged=True)
        return requests,calls,call
    def test_prepare_all_before_create(self):
        req,calls,call=self.coordinator(); out=self.root/'output'; x.coordinate(req,out,call=call); self.assertEqual(calls[:3],[('prepare',h) for h in r.HOSTS]); self.assertEqual(calls[3],('create','raspad')); self.assertTrue((out/'summary.json').exists())
    def test_probe_failure_no_configure(self):
        req,calls,call=self.coordinator(('probe','framepi5')); out=self.root/'output'
        with self.assertRaises(RuntimeError):x.coordinate(req,out,call=call)
        self.assertNotIn('configure',[s for s,h in calls]); self.assertFalse((out/'summary.json').exists())
    def test_verify_failure_no_authorization(self):
        req,calls,call=self.coordinator(('verify','framepi5')); out=self.root/'output'
        with self.assertRaises(RuntimeError):x.coordinate(req,out,call=call)
        self.assertNotIn('authorize',[s for s,h in calls]); self.assertFalse((out/'summary.json').exists())

    def test_transport_all_hosts_and_wrong_probe(self):
        transport=self.root/'transport'; transport.mkdir(); token=b'challenge'
        (transport/'activation-probe.json').write_bytes(token)
        with patch.object(x.m.sync_worker,'filesystem_type',return_value='fuse.rclone'):
            x.check_transport(transport,token,wait=0,all_hosts=False)
            with self.assertRaises(ValueError):x.check_transport(transport,token,wait=0)
            for h in r.HOSTS:(transport/('activation-probe-'+h+'.json')).write_bytes(token+h.encode())
            x.check_transport(transport,token,wait=0)
            (transport/'activation-probe-raspad.json').write_bytes(b'wrong')
            with self.assertRaises(ValueError):x.check_transport(transport,token,wait=0)

    def test_transport_wait_retries_until_probe_arrives(self):
        transport = self.root / 'transport'
        transport.mkdir()
        def publish_probe(delay):
            self.assertEqual(delay, 1)
            (transport / 'activation-probe.json').write_bytes(b'token')
        with patch.object(x.m.sync_worker, 'filesystem_type', return_value='fuse.rclone'), patch.object(x.time, 'sleep', side_effect=publish_probe) as sleep:
            x.check_transport(transport, b'token', all_hosts=False)
        sleep.assert_called_once_with(1)

    def test_rpc_local_and_remote_response_integrity(self):
        import hashlib
        import subprocess
        from types import SimpleNamespace
        with patch.object(x, 'execute', return_value={'local': True}) as execute:
            self.assertEqual(x.rpc({'host': 'raspad'}, 'prepare'), {'local': True})
            execute.assert_called_once_with({'host': 'raspad'}, 'prepare')
        q = {'host': 'raspad5', 'checkout': str(self.root), 'source_sha256': {}}
        raw = b'{"host":"raspad5"}'
        good = hashlib.sha256(raw).hexdigest().encode() + b'\n' + raw
        with patch.object(x.subprocess, 'run', return_value=SimpleNamespace(stdout=good)) as run:
            self.assertEqual(x.rpc(q, 'prepare'), {'host': 'raspad5'})
            self.assertEqual(run.call_args.args[0][-2:], ['dgmpi@raspad5', 'python3 -B -'])
            self.assertEqual(run.call_args.kwargs['timeout'], 600)
        for bad in (b'no separator', b'bad\n' + raw):
            with patch.object(x.subprocess, 'run', return_value=SimpleNamespace(stdout=bad)), self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                x.rpc(q, 'prepare')
        with patch.object(x.subprocess, 'run', side_effect=subprocess.TimeoutExpired('ssh', 600)), self.assertRaises(subprocess.TimeoutExpired):
            x.rpc(q, 'prepare')
