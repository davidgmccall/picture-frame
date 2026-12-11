import fcntl, json, os, sqlite3, tempfile, unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from pictureframe import sync_startup_check as s

class StartupCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name)
    def test_worker_lock_is_actual_flock_not_file_existence(self):
        catalog=self.root/'catalog.db'; lock=Path(str(catalog)+'.sync-worker.lock')
        self.assertFalse(s.owns_worker_lock(os.getpid(),catalog))
        with lock.open('a+b') as fd:
            self.assertFalse(s.owns_worker_lock(os.getpid(),catalog)); fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertTrue(s.owns_worker_lock(os.getpid(),catalog)); fcntl.flock(fd,fcntl.LOCK_UN)
            self.assertFalse(s.owns_worker_lock(os.getpid(),catalog))
    def test_shared_lock_does_not_qualify(self):
        catalog=self.root/'catalog.db'
        with Path(str(catalog)+'.sync-worker.lock').open('a+b') as fd:
            fcntl.flock(fd,fcntl.LOCK_SH); self.assertFalse(s.owns_worker_lock(os.getpid(),catalog))
    def test_rejects_symlink_lock(self):
        catalog=self.root/'catalog.db'; target=self.root/'other'; target.touch(); Path(str(catalog)+'.sync-worker.lock').symlink_to(target)
        with self.assertRaises(ValueError):s.owns_worker_lock(os.getpid(),catalog)
    def test_log_append_ignores_old_errors(self):
        log=self.root/'frame.log'; log.write_text('database is locked\n'); baseline=s.log_checkpoint(log)
        with log.open('a') as f:f.write('frame started\nSynchronization deferred: OSError\n')
        result=s.log_delta(baseline); self.assertEqual(result['database_lock'],0); self.assertEqual(result['sync_deferred'],1); self.assertEqual(result['status'],'observed')
    def test_log_truncate_and_regrow(self):
        log=self.root/'frame.log'; log.write_text('old\n'); baseline=s.log_checkpoint(log)
        log.write_text('Traceback (most recent call last):\n'); self.assertEqual(s.log_delta(baseline)['traceback'],1)
    def test_log_missing_then_created(self):
        log=self.root/'frame.log'; baseline=s.log_checkpoint(log); self.assertEqual(baseline['status'],'missing'); log.write_text('TclError: startup\n'); self.assertEqual(s.log_delta(baseline)['startup_failure'],1)
    def test_log_bounded(self):
        log=self.root/'frame.log'; baseline=s.log_checkpoint(log); log.write_bytes(b'x'*(1024*1024+1)); self.assertEqual(s.log_delta(baseline)['status'],'partial')
    def test_unavailable_log(self):self.assertEqual(s.log_delta(s.log_checkpoint(None)),{'status':'unavailable'})
    def test_coordinator_prepares_exact_online_roster(self):
        calls=[]; q={h:{'host':h} for h in s.HOSTS}
        def call(req,stage):calls.append((req['host'],stage)); return dict(host=req['host'],stage=stage,ready=True,stopped=True)
        with patch.object(s.a,'private_state',return_value=self.root):out=s.coordinate(q,self.root/'output','prepare',call=call)
        self.assertEqual(calls,[(h,'prepare') for h in s.HOSTS]); self.assertEqual(json.loads((self.root/'output/summary.json').read_text()),out)
    def test_partial_preflight_has_no_summary(self):
        q={h:{'host':h} for h in s.HOSTS}
        def call(req,stage):return dict(host=req['host'],stage=stage,ready=req['host']=='raspad')
        with patch.object(s.a,'private_state',return_value=self.root),self.assertRaises(ValueError):s.coordinate(q,self.root/'output','prepare',call=call)
        self.assertFalse((self.root/'output/summary.json').exists())
    def test_reject_duplicate_frames(self):
        with patch.object(s.c,'processes',return_value=[(1,'picture-frame.py','picture-frame.py'),(2,'picture-frame.py','picture-frame.py')]),self.assertRaises(ValueError):s.frame_process(self.root)
    def test_source_change_rejected(self):
        f=self.root/'source'; f.write_text('original'); import hashlib
        hashes={'source':hashlib.sha256(f.read_bytes()).hexdigest()}; s.check_sources(self.root,hashes); f.write_text('changed')
        with self.assertRaises(ValueError):s.check_sources(self.root,hashes)

class StartupIntegrationTests(unittest.TestCase):
    def setUp(self):
        import test_sync_activation_parser as fixtures
        from pictureframe import sync_activate as x
        f=fixtures.ParserActivationTests(); f.setUp(); self.addCleanup(f.doCleanups); self.t=f.t
        t=self.t; transport=Path(t.proposal['SYNC_TRANSFER_DIR']); prior=x.m.sync_worker.filesystem_type
        pm=patch.object(x.m.sync_worker,'filesystem_type',side_effect=lambda p:'fuse.rclone' if Path(p)==transport else prior(p)); pm.start(); self.addCleanup(pm.stop)
        t.q['probe']=json.dumps({'plan_sha256':t.commit['plan_sha256'],'version':2,'nonce':'fixture'})+'\n'
        for stage in ('prepare','create','probe'):x.execute(t.q,stage)
        for h in x.r.HOSTS:
            if h!='raspad':(transport/('activation-probe-'+h+'.json')).write_bytes(t.q['probe'].encode()+h.encode())
        for stage in ('probe-all','configure','verify','authorize','final'):final=x.execute(t.q,stage)
        self.q=dict(host='raspad',checkout=str(t.t.root),activation=final,recovery=t.expected,committed=t.commit,source_sha256={},imports=t.imports)
    def test_prepare_and_verify_read_only(self):
        t=self.t; before=s.m.sha(t.t.catalog); prepared=s.execute(self.q,'prepare'); self.assertTrue(prepared['ready']); self.q['prepared']=prepared
        with patch.object(s,'frame_process',return_value=(123,'456')),patch.object(s,'owns_worker_lock',return_value=True),patch.object(s.time,'sleep'):
            result=s.execute(self.q,'verify')
        self.assertTrue(result['worker_lock_owned']);self.assertEqual(result['catalog']['quick_check'],'ok');self.assertEqual(s.m.sha(t.t.catalog),before)
    def test_ini_drift_blocks_start(self):
        with (self.t.t.root/'picture-frame.ini').open('a') as f:f.write('# changed\n')
        with self.assertRaisesRegex(ValueError,'Active INI differs'):s.execute(self.q,'prepare')
    def test_marker_drift_blocks_start(self):
        marker=s.gate.marker(); data=json.loads(marker.read_text()); data['plan_sha256']='wrong';marker.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,'Activation marker mismatch'):s.execute(self.q,'prepare')
    def test_running_catalog_snapshot_does_not_require_original_hash(self):
        catalog,settings=s.configuration(self.q,self.t.t.root)
        with closing(sqlite3.connect(catalog)) as conn:
            conn.execute('UPDATE pictures SET lastShownTS=888')
            conn.commit()
        self.assertNotEqual(s.m.sha(catalog),self.t.commit['catalog_sha256'])
        result=s.catalog_status(catalog,settings,self.t.commit); self.assertEqual(result['quick_check'],'ok')
    def test_missing_outbox_blocks_health(self):
        catalog,settings=s.configuration(self.q,self.t.t.root)
        # Simulate deletion after migration; expected count must not shrink.
        with closing(sqlite3.connect(catalog)) as conn:
            conn.execute('DELETE FROM sync_message_outbox')
            conn.commit()
        expected=dict(self.t.commit,outbox_messages=1)
        with self.assertRaisesRegex(ValueError,'Original outbox messages missing'):s.catalog_status(catalog,settings,expected)

    def test_wal_running_catalog_reads_uncheckpointed_commit(self):
        catalog,settings=s.configuration(self.q,self.t.t.root)
        with closing(sqlite3.connect(catalog)) as writer:
            self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone()[0],'wal')
            writer.execute('PRAGMA wal_autocheckpoint=0')
            writer.execute('UPDATE sync_logical_clock SET counter=counter+1')
            writer.commit()
            self.assertGreater(Path(str(catalog)+'-wal').stat().st_size,0)
            result=s.catalog_status(catalog,settings,self.t.commit)
            self.assertEqual(result['journal_mode'],'wal')
            self.assertEqual(result['logical_clock'],self.t.commit['logical_clock']+1)
            self.assertEqual(result['quick_check'],'ok')
            self.assertEqual(writer.execute('PRAGMA journal_mode').fetchone()[0],'wal')

    def test_delete_running_catalog_reports_actual_mode(self):
        catalog,settings=s.configuration(self.q,self.t.t.root)
        self.assertEqual(s.catalog_status(catalog,settings,self.t.commit)['journal_mode'],'delete')

    def test_configuration_without_original_backup(self):
        old=self.q['recovery']; old['original_backup_found']=False
        saved=Path(old['private_directory'])
        (saved/'result.json').write_text(json.dumps(old))
        (saved/'recovery.db').unlink()
        self.assertEqual(s.configuration(self.q,self.t.t.root)[0],self.t.t.catalog)

    def test_valid_and_invalid_outbox_routes(self):
        catalog,settings=s.configuration(self.q,self.t.t.root)
        recipient='raspad5'; data=s.sm.new_message(sender='raspad',recipient=recipient,catalog=dict(settings.hosts)[recipient],path='photo.jpg',changes={'show':True})
        mid=s.sm.decode_message(data)['id']
        with closing(sqlite3.connect(catalog)) as conn:
            conn.execute('INSERT INTO sync_message_outbox VALUES (?,?,?,?,?)',(mid,'raspad',data,2,1)); conn.commit()
            route=s.catalog_status(catalog,settings,self.t.commit)['routes'][recipient]
            self.assertGreaterEqual(route['acknowledged'],1); self.assertGreaterEqual(route['attempts'],2)
            conn.execute('UPDATE sync_message_outbox SET attempts=-1 WHERE message_id=?',(mid,)); conn.commit()
            with self.assertRaisesRegex(ValueError,'Invalid outbox'): s.catalog_status(catalog,settings,self.t.commit)

    def test_startup_retry_and_deadline(self):
        self.q['prepared']=s.execute(self.q,'prepare')
        with patch.object(s,'frame_process',side_effect=[ValueError('starting'),(123,'456'),(123,'456')]),patch.object(s,'owns_worker_lock',return_value=True),patch.object(s.time,'monotonic',side_effect=[0,1]),patch.object(s.time,'sleep') as sleep:
            self.assertTrue(s.execute(self.q,'verify')['worker_lock_owned'])
            self.assertEqual([c.args[0] for c in sleep.call_args_list],[2,3])
        with patch.object(s,'frame_process',side_effect=ValueError('still starting')),patch.object(s.time,'monotonic',side_effect=[0,91]),patch.object(s.time,'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError,'still starting'):s.execute(self.q,'verify')
            sleep.assert_not_called()


class StartupAdditionalTests(unittest.TestCase):
    def test_process_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); file=root/'picture-frame.py'; file.touch()
            with patch.object(s.c,'processes',return_value=[(os.getpid(),'picture-frame.py',str(file))]):
                pid,started=s.frame_process(root)
                self.assertEqual(pid,os.getpid()); self.assertTrue(started.isdigit())
                with patch.object(s.os,'geteuid',return_value=os.geteuid()+1),self.assertRaisesRegex(ValueError,'another user'):s.frame_process(root)

    def test_log_paths_and_unreadable_log(self):
        from envconfigparser import parser as ep
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); log=root/'frame.log'; log.touch()
            with patch.object(ep,'HOSTNAME','raspad'):
                (root/'picture-frame.ini').write_text('[raspad]\nLOG_FILE = '+str(log)+'\n')
                self.assertEqual(s.log_path(root,'raspad'),log)
            checkpoint=s.log_checkpoint(log); log.unlink()
            self.assertEqual(s.log_delta(checkpoint),{'status':'unavailable'})
            with patch.object(s.os,'open',side_effect=PermissionError):
                self.assertEqual(s.log_checkpoint(log)['status'],'unavailable')

    def test_rpc_local_remote_and_checksum(self):
        import hashlib, subprocess
        q={'host':'raspad','checkout':'/fixture','source_sha256':{}}
        with patch.object(s.socket,'gethostname',return_value='raspad'),patch.object(s,'execute',return_value={'ready':True}) as execute:
            self.assertEqual(s.rpc(q,'prepare'),{'ready':True}); execute.assert_called_once_with(q,'prepare')
        raw=b'{"ready":true}'
        with patch.object(s.socket,'gethostname',return_value='clevo'),patch.object(s.subprocess,'run',return_value=subprocess.CompletedProcess([],0,hashlib.sha256(raw).hexdigest().encode()+b'\n'+raw)) as run:
            self.assertEqual(s.rpc(q,'prepare'),{'ready':True}); compile(run.call_args.kwargs['input'],'<rpc>','exec')
            run.return_value=subprocess.CompletedProcess([],0,b'bad\n'+raw)
            with self.assertRaisesRegex(ValueError,'checksum'):s.rpc(q,'prepare')
            with self.assertRaisesRegex(ValueError,'Unexpected host'):s.rpc(dict(q,host='clevo'),'prepare')
