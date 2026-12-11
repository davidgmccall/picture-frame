import json
from pathlib import Path
import sqlite3
from contextlib import closing
import unittest
from unittest.mock import Mock, patch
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

    def test_source_manifest_accepts_exact_bytes_and_rejects_drift(self):
        source = self.root/'source.py'
        source.write_text('# test source\n')
        self.request['source_sha256'] = {source.name: m.sha(source)}
        self.assertFalse(self.check()['activation_ready'])
        source.write_text('# changed source\n')
        with self.assertRaisesRegex(ValueError, 'Installed source mismatch'):
            self.check()

    def test_deferred_messages_from_real_baseline(self):
        catalog, result = self.fixture.fixture.stage('framepi5')
        expected = dict(result, host='framepi5', catalog_sha256=m.sha(catalog))
        before = m.sha(catalog)
        self.assertEqual(a.verify_catalog(catalog, expected, self.fixture.roster), {'raspad': 1})
        self.assertEqual(m.sha(catalog), before)
        with closing(sqlite3.connect(catalog)) as conn:
            conn.execute('UPDATE sync_message_outbox SET attempts=1')
            conn.commit()
        expected['catalog_sha256'] = m.sha(catalog)
        with self.assertRaisesRegex(ValueError, 'Invalid baseline outbox'):
            a.verify_catalog(catalog, expected, self.fixture.roster)

    def test_catalog_change_during_verification(self):
        before = m.sha(self.catalog)
        with patch.object(m, 'sha', side_effect=[before, 'changed']):
            with self.assertRaisesRegex(ValueError, 'Catalog changed during verification'):
                a.verify_catalog(self.catalog, self.committed, self.fixture.roster)

    def test_rpc_local_dispatch_and_unknown_host(self):
        with patch.object(a, 'execute', return_value={'local': True}) as execute, \
                patch.object(a.subprocess, 'run') as run:
            self.assertEqual(a.rpc(self.request), {'local': True})
            execute.assert_called_once_with(self.request)
            with self.assertRaisesRegex(ValueError, 'Unexpected host'):
                a.rpc(dict(self.request, host='unknown'))
            run.assert_not_called()

    def test_rpc_remote_checksum_and_transport_failure(self):
        import subprocess
        request = dict(self.request, host='raspad5')
        raw = json.dumps({'host': 'raspad5', 'activation_ready': False}).encode()
        response = r.digest(raw).encode() + b'\n' + raw
        with patch.object(a.subprocess, 'run', return_value=Mock(stdout=response)) as run:
            self.assertEqual(a.rpc(request), json.loads(raw))
            args, kwargs = run.call_args
            self.assertEqual(args[0][-2:], ['dgmpi@raspad5', 'python3 -B -'])
            self.assertTrue(kwargs['check'])
            self.assertEqual(kwargs['timeout'], 600)
            compile(kwargs['input'], '<remote-preflight>', 'exec')
            for bad in (raw, b'bad\n'+raw):
                with self.subTest(response=bad):
                    run.return_value = Mock(stdout=bad)
                    with self.assertRaisesRegex(ValueError, 'Remote result checksum'):
                        a.rpc(request)
            run.side_effect = subprocess.TimeoutExpired('ssh', 600)
            with self.assertRaises(subprocess.TimeoutExpired):
                a.rpc(request)

    def test_coordinator_counts_and_invalid_routes(self):
        requests, call = self.coordinator()
        requests['raspad']['committed']['outbox_messages'] = 2
        requests['raspad5']['committed']['deferred_paths'] = 2
        def with_route(req, route='raspad5', count=2):
            value = call(req)
            if req['host'] == 'raspad':
                value['pending_by_recipient'] = {route: count}
            return value
        out = self.root/'valid-routes'
        a.coordinate(requests, out, call=with_route)
        summary = json.loads((out/'summary.json').read_text())
        self.assertEqual(summary['received'], {'raspad': 0, 'raspad5': 2, 'framepi5': 0})
        self.assertFalse(summary['activation_ready'])
        for i, (recipient, count, error) in enumerate((
            ('raspad', 2, 'Unexpected deferred route'),
            ('unknown', 2, 'Unexpected deferred route'),
            ('raspad5', True, 'Unexpected deferred route'),
            ('raspad5', 0, 'Unexpected deferred route'),
            ('raspad5', 1, 'Deferred count mismatch'),
        )):
            with self.subTest(recipient=recipient, count=count):
                out = self.root/f'invalid-route-{i}'
                with self.assertRaisesRegex(ValueError, error):
                    a.coordinate(requests, out, call=lambda req: with_route(req, recipient, count))
                self.assertFalse((out/'summary.json').exists())

    def test_coordinator_rejects_unsafe_or_mismatched_response(self):
        requests, call = self.coordinator()
        cases = (
            ('host', 'wrong', 'Host result identity'),
            ('activation_ready', True, 'Unsafe host result'),
            ('production_modified', True, 'Unsafe host result'),
            ('legacy_fence_active', False, 'Unsafe host result'),
            ('proposal', {'SYNC_ENABLED': True}, 'Unsafe host result'),
            ('proposal', {'SYNC_ENABLED': False, 'SYNC_HOSTS': []}, 'Proposed roster mismatch'),
        )
        for i, (key, value, error) in enumerate(cases):
            with self.subTest(key=key, value=value):
                out = self.root/f'bad-response-{i}'
                with self.assertRaisesRegex(ValueError, error):
                    a.coordinate(requests, out, call=lambda req: dict(call(req), **{key: value}))
                self.assertFalse((out/'summary.json').exists())
        with self.assertRaisesRegex(ValueError, 'Unexpected online roster'):
            a.coordinate({'raspad': requests['raspad']}, self.root/'partial-roster', call=call)
