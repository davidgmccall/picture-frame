import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import Mock, patch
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

    def test_import_validation_and_copy(self):
        import shutil
        src = self.transfer/'legacy.import.db'
        shutil.copyfile(self.catalog, src)
        item = {'sha256': m.sha(src), 'rows': m.metadata(self.catalog)}
        expected = {src.name: item}
        self.output.mkdir()
        c.imports(self.transfer, expected)
        c.imports(self.transfer, expected, self.output)
        self.assertEqual(m.sha(self.output/'import-000000.db'), item['sha256'])
        with patch.object(m.sync_worker, 'filesystem_type', return_value='ext4'):
            with self.assertRaisesRegex(ValueError, 'mount changed'):
                c.imports(self.transfer, expected)
        for bad in (dict(item, sha256='bad'), dict(item, rows={})):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'content changed'):
                c.imports(self.transfer, {src.name: bad}, self.output)
        with self.assertRaisesRegex(ValueError, 'content changed'):
            c.imports(self.transfer, {src.name: dict(item, sha256='bad')})
        src.unlink()
        src.mkdir()
        with self.assertRaisesRegex(ValueError, 'content changed'):
            c.imports(self.transfer, expected)
        src.rmdir()
        shutil.copyfile(self.catalog, src)
        with patch.object(m, 'import_names', side_effect=[[src.name], []]):
            with self.assertRaisesRegex(ValueError, 'manifest changed'):
                c.imports(self.transfer, expected)

    def test_identity_and_stage_rejections(self):
        marker = self.root/'source.py'
        marker.write_text('sample')
        q = dict(self.request, source_sha256={marker.name: m.sha(marker)})
        self.assertEqual(c.identity(q)[1], self.catalog)
        with self.assertRaisesRegex(ValueError, 'Installed source mismatch'):
            c.identity(dict(q, source_sha256={marker.name: 'bad'}))
        for changed in (dict(q, roster={'raspad': 'wrong'}),
                        dict(q, evidence=dict(q['evidence'], host='raspad5'))):
            with self.assertRaisesRegex(ValueError, 'Route mismatch'):
                c.identity(changed)
        self.output.mkdir()
        with self.assertRaisesRegex(RuntimeError, 'Existing cutover state'):
            self.run_stage('check')
        self.output.rmdir()
        self.run_stage('stop')
        with self.assertRaisesRegex(ValueError, 'Stage identity mismatch'):
            c.matching(self.output/'stopped.json', q, 'stop')
        with self.assertRaisesRegex(ValueError, 'Stage identity mismatch'):
            c.matching(self.output/'stopped.json', self.request, 'prepare')
        with self.assertRaisesRegex(ValueError, 'Unknown stage'):
            self.run_stage('unexpected')
        saved = self.root/'saved'
        self.output.rename(saved)
        self.output.symlink_to(saved, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'Unsafe output'):
            self.run_stage('prepare')
        self.output.unlink()
        saved.rename(self.output)
        self.run_stage('prepare')
        with self.assertRaisesRegex(ValueError, 'Already prepared'):
            self.run_stage('prepare')

    def test_backup_failure_and_lock_cleanup(self):
        self.run_stage('stop')
        before = m.sha(self.catalog)
        expected = self.reports['raspad']['local_rows']
        with self.assertRaisesRegex(ValueError, 'Backup or metadata'):
            c.backup_locked(self.catalog, self.output, {})
        self.assertEqual(m.sha(self.catalog), before)
        (self.output/'recovery.db').unlink()
        self.assertEqual(c.backup_locked(self.catalog, self.output, expected), before)
        with c.scanner_guard(self.catalog):
            with self.assertRaises(BlockingIOError), c.scanner_guard(self.catalog):
                self.fail('second scanner acquired lock')
        with patch.object(c.os, 'fstat', return_value=Mock(st_mode=0)):
            with self.assertRaisesRegex(ValueError, 'Invalid scanner lock'), c.scanner_guard(self.catalog):
                self.fail('invalid lock accepted')
        with c.scanner_guard(self.catalog):
            pass
        with patch.object(c, 'processes', return_value=[(1, 'picture-frame.py', 'frame')]):
            with self.assertRaisesRegex(RuntimeError, 'process is running'):
                c.quiet()
        (self.state/'blocked').unlink()
        with self.assertRaisesRegex(RuntimeError, 'fence missing'):
            c.fence_required()

    def test_prepare_refuses_changed_catalog(self):
        self.run_stage('stop')
        def changed(*args):
            with closing(sqlite3.connect(self.catalog)) as conn:
                conn.execute('UPDATE pictures SET lastShownTS=100')
                conn.commit()
        with patch.object(c, 'verify_photos', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'changed after recovery backup'):
                self.run_stage('prepare')
        self.assertFalse((self.output/'prepared.json').exists())
        self.assertTrue((self.output/'recovery.db').exists())

    def test_wal_mode_rejected(self):
        with closing(sqlite3.connect(self.catalog)) as conn:
            self.assertEqual(conn.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, 'Not DELETE mode'):
            c.backup_locked(self.catalog, self.output, self.reports['raspad']['local_rows'])
        self.output.rmdir()
        with self.assertRaisesRegex(ValueError, 'Not DELETE mode'):
            self.run_stage('check')

    def test_post_commit_checks(self):
        # Use separate disposable catalogs for every failed post-commit check.
        for column, message in [('integrity', 'integrity failed'), ('foreign', 'integrity failed'),
                                ('identity', 'identity mismatch'), ('field', 'count mismatch'),
                                ('outbox', 'count mismatch')]:
            with self.subTest(column=column):
                self.catalog.write_bytes(self.fixture.sources['raspad'].read_bytes())
                self.output = self.root/column
                self.request['output'] = str(self.output)
                (self.state/'blocked').unlink(missing_ok=True)
                self.prepare()
                original = m.open_read
                fake = Mock()
                def query(sql):
                    cursor = Mock()
                    cursor.fetchall.return_value = ([('bad',)] if column == 'integrity' else [('ok',)]) if 'integrity_check' in sql else ([('wrong', 'wrong')] if column == 'identity' else [('raspad', self.catalog.name)])
                    cursor.fetchone.return_value = (1,) if 'foreign_key_check' in sql and column == 'foreign' else None
                    if 'sync_field_versions' in sql:
                        cursor.fetchone.return_value = (-1,) if column == 'field' else (2,)
                    if 'sync_message_outbox' in sql:
                        cursor.fetchone.return_value = (-1,) if column == 'outbox' else (0,)
                    return cursor
                fake.execute.side_effect = query
                # _apply uses real SQLite, but the final read-only verification gets a fake.
                real_apply = c.b._apply
                with patch.object(c.b, '_apply', wraps=real_apply) as applied:
                    def open_read(path):
                        return fake if applied.called else original(path)
                    with patch.object(m, 'open_read', side_effect=open_read):
                        with self.assertRaisesRegex(ValueError, message):
                            self.run_stage('commit')
                fake.close.assert_called_once()
                self.assertTrue((self.output/'commit-intent.json').exists())
                self.assertFalse((self.output/'committed.json').exists())
                self.assertTrue((self.state/'blocked').exists())

    def test_rpc_boundaries(self):
        with self.assertRaisesRegex(ValueError, 'Unexpected host'):
            c.rpc(dict(self.request, host='bad'), 'check')
        with patch.object(c, 'execute', return_value={'local': True}) as execute:
            self.assertEqual(c.rpc(self.request, 'check'), {'local': True})
            execute.assert_called_once_with(self.request, 'check')
        q = dict(self.request, host='raspad5')
        raw = json.dumps({'stage': 'check'}).encode()
        with patch.object(c.subprocess, 'run') as run:
            for output in (b'bad', b'wrong\n'+raw):
                run.return_value.stdout = output
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    c.rpc(q, 'check')
            run.return_value.stdout = r.digest(raw).encode()+b'\n'+raw
            self.assertEqual(c.rpc(q, 'check'), {'stage': 'check'})
            self.assertIn('dgmpi@raspad5', run.call_args.args[0])
            self.assertTrue(run.call_args.kwargs['check'])
            self.assertEqual(run.call_args.kwargs['timeout'], 1800)

    def test_coordinator_roster_fence_and_counts(self):
        req, _, call = self.coordinate()
        with self.assertRaisesRegex(ValueError, 'roster'):
            c.coordinate({}, self.output, call=call)
        def missing_fence(q, stage):
            value = call(q, stage)
            if stage == 'stop':
                value.pop('legacy_fence_active')
            return value
        with self.assertRaisesRegex(ValueError, 'confirm fence'):
            c.coordinate(req, self.output, call=missing_fence)
        self.assertFalse((self.output/'summary.json').exists())
        other = self.root/'bad-count'
        def wrong_count(q, stage):
            return dict(call(q, stage), outbox_messages=999)
        with self.assertRaisesRegex(ValueError, 'fan-out count'):
            c.coordinate(req, other, call=wrong_count)
        self.assertFalse((other/'summary.json').exists())


class ProcessSafetyTests(unittest.TestCase):
    def test_proc_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, data in [('not-pid', None), (str(os.getpid()), None),
                               ('123', b'python\0/path/picture-frame.py\0'),
                               ('124', b'bash\0-c\0echo picturesDB5.py --fake\0'),
                               ('125', None), ('126', b'python\0picturesDB5.py\0')]:
                folder = root/name
                folder.mkdir()
                if data is not None:
                    (folder/'cmdline').write_bytes(data)
            with patch.object(c, 'Path', side_effect=lambda x: root if x == '/proc' else Path(x)):
                self.assertEqual(sorted(c.processes()), [(123, 'picture-frame.py', '/path/picture-frame.py'), (126, 'picturesDB5.py', 'picturesDB5.py')])

    def test_pidfd_cleanup(self):
        with patch.object(c.os, 'pidfd_open', return_value=123) as opened, patch.object(c.os, 'close') as closed:
            with self.assertRaisesRegex(RuntimeError, 'injected'):
                with c.closing_pidfd(42) as fd:
                    self.assertEqual(fd, 123)
                    raise RuntimeError('injected')
            opened.assert_called_once_with(42)
            closed.assert_called_once_with(123)

    def test_stop_frame_guards_and_signal(self):
        frame = (123, 'picture-frame.py', 'picture-frame.py')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = root/'123'
            proc.mkdir()
            (proc/'cwd').symlink_to(root)
            (root/'picture-frame.py').touch()
            (root/'python-test').touch()
            (proc/'exe').symlink_to(root/'python-test')
            with patch.object(c, 'Path', side_effect=lambda x: root if x == '/proc' else Path(x)), \
                    patch.object(c.os, 'pidfd_open', return_value=123), patch.object(c.os, 'close'), \
                    patch.object(c.signal, 'pidfd_send_signal') as send, patch.object(c.time, 'sleep') as sleep:
                for found, msg in [([(1,'picturesDB5.py','scanner')], 'Scanner'), ([frame, frame], 'Multiple')]:
                    with patch.object(c, 'processes', return_value=found), self.assertRaisesRegex(RuntimeError, msg):
                        c.stop_frame(root)
                with patch.object(c, 'processes', return_value=[frame]), patch.object(c.os, 'geteuid', return_value=proc.stat().st_uid+1):
                    with self.assertRaisesRegex(RuntimeError, 'another user'):
                        c.stop_frame(root)
                with patch.object(c, 'processes', side_effect=[[frame], [(456,frame[1],frame[2])]]):
                    with self.assertRaisesRegex(RuntimeError, 'identity changed'):
                        c.stop_frame(root)
                other = root/'other'
                other.mkdir()
                (other/'picture-frame.py').touch()
                with patch.object(c, 'processes', return_value=[frame]):
                    with self.assertRaisesRegex(RuntimeError, 'different checkout'):
                        c.stop_frame(other)
                    (proc/'exe').unlink()
                    (proc/'exe').symlink_to(root/'picture-frame.py')
                    with self.assertRaisesRegex(RuntimeError, 'Not a Python'):
                        c.stop_frame(root)
                send.assert_not_called()
                (proc/'exe').unlink()
                (proc/'exe').symlink_to(root/'python-test')
                # Identity survives; process remains briefly then stops.
                with patch.object(c, 'processes', side_effect=[[frame], [frame], [frame], [], []]), patch.object(c.time, 'monotonic', side_effect=[0, 1]):
                    c.stop_frame(root)
                send.assert_called_once_with(123, c.signal.SIGTERM)
                self.assertIn(unittest.mock.call(.25), sleep.call_args_list)
                with patch.object(c, 'processes', return_value=[frame]), patch.object(c.time, 'monotonic', side_effect=[0, 30]):
                    with self.assertRaisesRegex(RuntimeError, 'did not stop'):
                        c.stop_frame(root)
