from pathlib import Path
import os,sqlite3,stat,tempfile,unittest
from unittest.mock import patch
from pictureframe import sync_controlled_edit as e, sync_consumer as sc

class ControlledTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name);self.path='all/test.jpg';self.transport=self.root/'transport';self.transport.mkdir()
        self.roster={h:'frame.db' for h in (*e.HOSTS,'clevo')};self.dbs={};self.settings={}
        for h in self.roster:
            d=self.root/h;d.mkdir();conn=sqlite3.connect(d/'frame.db');self.addCleanup(conn.close);self.dbs[h]=conn
            conn.executescript('CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER); CREATE TABLE text_keeps(path TEXT PRIMARY KEY); CREATE TABLE sync_message_receipts(recipient TEXT,catalog TEXT,message_id TEXT,sha256 TEXT,sender TEXT,created_ns INTEGER, PRIMARY KEY(recipient,catalog,message_id)); CREATE TABLE sync_message_outbox(message_id TEXT PRIMARY KEY,sender TEXT,data BLOB,attempts INTEGER DEFAULT 0,acknowledged INTEGER DEFAULT 0);')
            conn.execute('INSERT INTO pictures VALUES (?,90,1,1)',(self.path,));e.so._schema(conn);conn.execute('UPDATE sync_logical_clock SET counter=1');conn.execute('INSERT INTO sync_field_versions VALUES (?,?,?,?,?,?)',(self.path,'show',1,'raspad','0'*32,e.sm._canonical({'show':True})));conn.commit()
            settings=e.sr.SyncSettings(True,h,'frame.db',tuple(sorted(self.roster.items())),str(self.transport),30,32);self.settings[h]=settings;e.sr.reconcile(conn,settings)
        self.conn=self.dbs['raspad'];self.before=e.state(self.conn,self.path)
    def edit(self,name,show,before=None):
        return e.write_event(self.conn,self.settings['raspad'],self.path,self.before if before is None else before,show,self.root/(name+'.json'))
    def publish(self):e.sd.deliver_pending(self.conn,self.transport,sender='raspad')
    def deliver(self,intent,host):
        raw=next(d.encode() for d in intent['messages'] if e.sm.decode_message(d.encode())['recipient']==host)
        res=sc.consume_message(self.dbs[host],raw,recipient=host,catalog='frame.db');e.sd.publish_receipt(self.dbs[host],self.transport,raw,recipient=host,catalog='frame.db');return res
    def observations(self):
        entries=e.live.outbox(self.conn,'raspad',self.roster);names={p.name for p in self.transport.iterdir()};obs={}
        for h in e.HOSTS:
            db=e.live.db_observations(self.dbs[h],h,entries)
            for v in db.values():v['photo_file']='present'
            transport={mid:{'message':e.live.file_state(self.transport/e.sm.message_name(row['data'].encode()),row['data'].encode(),names),'ack':e.live.file_state(self.transport/e.sd.acknowledgement_name(row['data'].encode()),e.sd.acknowledgement_bytes(row['data'].encode()),names)} for mid,row in entries.items()}
            obs[h]=dict(observations=db,transport=transport)
        return entries,e.live.analyze(entries,set(),obs)
    def test_candidate_exclusion_and_match(self):
        self.assertEqual(e.candidates(self.conn,set()),[self.path]);self.assertEqual(e.candidates(self.conn,{self.path}),[])
        views={h:{self.path:self.before} for h in e.HOSTS};self.assertEqual(e.matching(views),{'path':self.path,'before':self.before});views['raspad5']={}
        with self.assertRaises(ValueError):e.matching(views)
    def test_hide_atomic_and_preserves_other_fields(self):
        hide=self.edit('hide',False);self.assertEqual(len(hide['messages']),3);self.assertEqual(e.state(self.conn,self.path),e.validate_intent(hide,self.path,False));self.assertEqual(self.conn.execute('SELECT rotation,rotation_mirror,show FROM pictures').fetchone(),(90,1,0));self.assertEqual(list(self.transport.iterdir()),[])
    def test_stale_value_refuses_write(self):
        with self.assertRaisesRegex(ValueError,'changed'):self.edit('hide',False,{'show':True,'version':[99,'raspad','x']})
        self.assertEqual(e.state(self.conn,self.path),self.before);self.assertFalse((self.root/'hide.json').exists())
    def test_intent_write_failure_rolls_back(self):
        with patch.object(e.s.c,'durable_json',side_effect=OSError('full')):
            with self.assertRaises(OSError):self.edit('hide',False)
        self.assertEqual(e.state(self.conn,self.path),self.before);self.assertEqual(e.live.outbox(self.conn,'raspad',self.roster),{})
    def test_recovery_file_private_with_permissive_umask(self):
        path=self.root/'private.json'
        previous=os.umask(0o022)
        try:
            e.s.c.durable_json(path, {'test': True})
        finally:
            os.umask(previous)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        self.assertEqual(e.s.a.private_json(path),{'test': True})
        with self.assertRaises(FileExistsError):e.s.c.durable_json(path, {})
        self.assertEqual(e.s.a.private_json(path),{'test': True})
    def test_resume_checks_exact_committed_bytes(self):
        hide=self.edit('hide',False);self.assertEqual(e.committed_intent(self.conn,hide,self.path,False),e.state(self.conn,self.path));self.conn.execute('DELETE FROM sync_message_outbox');self.conn.commit()
        with self.assertRaisesRegex(ValueError,'not fully committed'):e.committed_intent(self.conn,hide,self.path,False)
    def test_repeated_intent_does_not_edit(self):
        hide=self.edit('hide',False);self.assertEqual(e.committed_intent(self.conn,hide,self.path,False),e.state(self.conn,self.path));self.assertEqual(len(e.live.outbox(self.conn,'raspad',self.roster)),3)
        with self.assertRaises(ValueError):self.edit('hide2',False)
    def test_round_trip_and_offline_reverse_order(self):
        hide=self.edit('hide',False);self.publish();self.assertEqual(self.deliver(hide,'raspad5'),sc.APPLIED);self.assertEqual(self.deliver(hide,'raspad5'),sc.DUPLICATE);self.deliver(hide,'framepi5');self.publish();first,report=self.observations();self.assertTrue(e.verify_exact(first,report,hide,{})['passed'])
        restored=self.edit('restore',True,e.validate_intent(hide,self.path,False));self.publish();self.deliver(restored,'raspad5');self.deliver(restored,'framepi5');self.publish();entries,report=self.observations();self.assertTrue(e.verify_exact(entries,report,restored,first)['passed']);self.assertEqual(len(entries),6);self.assertEqual(sum(v['acknowledged'] for v in entries.values()),4)
        self.deliver(restored,'clevo');self.deliver(hide,'clevo');self.assertTrue(all(e.state(c,self.path)['show'] for c in self.dbs.values()));self.assertTrue(all(e.state(c,self.path)==e.validate_intent(restored,self.path,True) for c in self.dbs.values()))
    def test_pending_ack_not_pass(self):
        hide=self.edit('hide',False);self.publish();entries,report=self.observations();self.assertFalse(e.verify_exact(entries,report,hide,{})['passed'])
    def test_unrelated_message_blocks_test(self):
        hide=self.edit('hide',False);entries,report=self.observations();entries['unrelated']={'data':'bad'}
        with self.assertRaisesRegex(ValueError,'Unexpected additional'):e.verify_exact(entries,report,hide,{})
    def test_newer_edit_prevents_restore(self):
        hide=self.edit('hide',False);hidden=e.validate_intent(hide,self.path,False);e.so.queue_edit(self.conn,sender='raspad',recipients={'clevo':'frame.db'},path=self.path,changes={'show':True})
        with self.assertRaisesRegex(ValueError,'changed'):self.edit('restore',True,hidden)
    def test_coordinator_resume_both_stages(self):
        from contextlib import ExitStack
        folder=self.root/'test';folder.mkdir(mode=0o700);q={h:{'host':h} for h in e.HOSTS}
        def op(q):return sqlite3.connect(self.root/'raspad'/'frame.db'),self.settings['raspad']
        def views(q,paths):return {h:{p:e.state(self.dbs[h],p) for p in paths} for h in e.HOSTS}
        def deliver(q,folder,baseline,intent):
            self.publish()
            for h in ('raspad5','framepi5'):self.deliver(intent,h)
            self.publish();entries,report=self.observations();result=e.verify_exact(entries,report,intent,baseline);self.assertTrue(result['passed']);return entries,result
        def fail_restore(q,folder,baseline,intent):
            if intent['show']:raise RuntimeError('timeout restore')
            return deliver(q,folder,baseline,intent)
        with ExitStack() as stack:
            stack.enter_context(patch.object(e,'audit',return_value=({}, {}, {})))
            stack.enter_context(patch.object(e,'rpc',return_value=[self.path]))
            stack.enter_context(patch.object(e,'current_states',side_effect=views))
            stack.enter_context(patch.object(e,'open_source',side_effect=op))
            with patch.object(e,'wait_delivery',side_effect=RuntimeError('timeout hide')):
                with self.assertRaisesRegex(RuntimeError,'timeout hide'):e.run(q,folder,{})
            self.assertFalse(e.state(self.conn,self.path)['show']);self.assertEqual(len(e.live.outbox(self.conn,'raspad',self.roster)),3)
            with patch.object(e,'wait_delivery',side_effect=fail_restore):
                with self.assertRaisesRegex(RuntimeError,'timeout restore'):e.run(q,folder,{})
            self.assertTrue(e.state(self.conn,self.path)['show']);self.assertEqual(len(e.live.outbox(self.conn,'raspad',self.roster)),6)
            with patch.object(e,'wait_delivery',side_effect=deliver):result=e.run(q,folder,{})
            self.assertTrue(result['visibility_restored']);self.assertEqual(result['new_messages'],6)
            self.assertEqual(len(e.live.outbox(self.conn,'raspad',self.roster)),6)

    def test_invalid_photo_state_and_matching(self):
        self.assertIsNone(e.state(self.conn, 'all/missing.jpg'))
        self.conn.execute('UPDATE pictures SET show=2')
        self.assertIsNone(e.state(self.conn,self.path))
        self.conn.execute('UPDATE pictures SET show=0')
        self.assertIsNone(e.state(self.conn,self.path))
        self.conn.execute('DELETE FROM sync_field_versions')
        self.assertIsNone(e.state(self.conn,self.path))
        with self.assertRaises(ValueError):
            e.matching({'raspad': {'all/a': None, 'all/b': {'show': False}}})

    def test_context_lock_retry_and_exhaustion(self):
        q={'checkout':str(self.root),'source_sha256':{}}
        catalog=self.root/'raspad'/'frame.db'
        settings=self.settings['raspad']; identity=(123,'frame')
        with patch.object(e.s,'check_sources') as sources, patch.object(e.s,'configuration',return_value=(catalog,settings)), patch.object(e.s,'frame_process',return_value=identity) as process, patch.object(e.s,'owns_worker_lock',side_effect=[False,True]+[False]*5) as lock, patch.object(e.time,'sleep') as sleep:
            self.assertEqual(e.context(q),(self.root,catalog,settings,identity))
            with self.assertRaisesRegex(ValueError,'lock not owned'):
                e.context(q)
            sources.assert_called_with(self.root,{})
            self.assertEqual(process.call_count,7)
            lock.assert_called_with(123,catalog)
            self.assertEqual(sleep.call_count,6)

    def test_execute_candidates_and_photo_filter(self):
        from unittest.mock import MagicMock
        catalog=self.root/'raspad'/'frame.db'
        q={'host':'raspad','excluded':[],'paths':[self.path,'all/missing.jpg']}
        parser=MagicMock();parser.read.return_value=['picture-frame.ini'];parser.__getitem__.return_value={'LOCAL_DIR':str(self.root)}
        with patch.object(e,'context',return_value=(self.root,catalog,self.settings['raspad'],(123,))), patch('envconfigparser.EnvConfigParser',return_value=parser), patch.object(e.s.m,'local') as local, patch.object(e.live,'photo_state',return_value='present') as photo:
            self.assertEqual(e.execute(q,'candidates'),[self.path])
            self.assertEqual(e.execute(q,'states'),{self.path:self.before})
            photo.assert_called_once_with(self.root,self.path)
            photo.return_value='missing'
            self.assertEqual(e.execute(q,'states'),{})
            local.assert_any_call(self.root)
            for request,stage,message in [(dict(q,host='raspad5'),'candidates','Wrong candidate source'),(q,'unknown','Unknown stage'),(dict(q,paths=['x']*501),'states','Too many candidates')]:
                with self.subTest(stage=stage,message=message), self.assertRaisesRegex(ValueError,message):
                    e.execute(request,stage)
            parser.read.return_value=[]
            with self.assertRaisesRegex(ValueError,'Missing frame INI'):
                e.execute(q,'states')

    def test_rpc_dispatch_and_checksum(self):
        from types import SimpleNamespace
        q={'host':'raspad','checkout':str(self.root),'source_sha256':{}}
        raw=b'{"all/test.jpg": true}'
        payload=e.hashlib.sha256(raw).hexdigest().encode()+b'\n'+raw
        with patch.object(e.socket,'gethostname',return_value='raspad'), patch.object(e,'execute',return_value={'local':True}) as execute, patch.object(e.subprocess,'run') as run:
            self.assertEqual(e.rpc(q,'states'),{'local':True})
            execute.assert_called_once_with(q,'states');run.assert_not_called()
        with patch.object(e.socket,'gethostname',return_value='clevo'), patch.object(e.subprocess,'run',return_value=SimpleNamespace(stdout=payload)) as run:
            self.assertEqual(e.rpc(q,'states'),{self.path:True})
            argv=run.call_args.args[0]
            self.assertIn('dgmpi@raspad',argv)
            self.assertIn('BatchMode=yes',argv)
            self.assertTrue(run.call_args.kwargs['check'])
            self.assertEqual(run.call_args.kwargs['timeout'],180)
            compile(run.call_args.kwargs['input'],'<remote request>','exec')
            for invalid in (raw,b'wrong\n'+raw):
                run.return_value=SimpleNamespace(stdout=invalid)
                with self.assertRaisesRegex(ValueError,'checksum mismatch'):e.rpc(q,'states')
            with self.assertRaisesRegex(ValueError,'Wrong host'):e.rpc(dict(q,host='unknown'),'states')
            self.assertEqual(run.call_count,3)

    def test_read_retry_success_and_exhaustion(self):
        q={'host':'raspad'}
        for errors in ([OSError('offline'),sqlite3.OperationalError('busy'),{'ok':True}], [ValueError('bad'),e.subprocess.SubprocessError('failed'),OSError('offline')]):
            with patch.object(e.live,'rpc',side_effect=errors) as rpc, patch.object(e.time,'sleep') as sleep:
                if isinstance(errors[-1],Exception):
                    with self.assertRaisesRegex(OSError,'offline'):e.read_retry(q,'states')
                else:self.assertEqual(e.read_retry(q,'states'),errors[-1])
                self.assertEqual(rpc.call_count,3);self.assertEqual(sleep.call_args_list,[unittest.mock.call(2)]*2)

    def test_audit_preserves_baseline_and_rejects_bad_evidence(self):
        baseline={'old':{'data':'original'}}; extra={'new':{'data':'new'}}
        report={'evidence':True};requests={'raspad':{}}
        for entries,intent,states,error in [(baseline,None,{},None),(baseline|extra,{'edit':True},{},None),({},None,{},'Baseline changed'),({'old':{'data':'changed'}},None,{},'Baseline changed'),(baseline|extra,None,{},'Additional edits'),(baseline,None,{'receipt_mismatch':1},'Inconsistent')]:
            with self.subTest(entries=entries,intent=intent,states=states), patch.object(e.live,'coordinate',return_value={'states':states}) as coordinate, patch.object(e.s.a,'private_json',side_effect=[entries,report]):
                if error:
                    with self.assertRaisesRegex(ValueError,error):e.audit(requests,self.root,baseline,intent)
                else:self.assertEqual(e.audit(requests,self.root,baseline,intent),(entries,report,{'states':states}))
                self.assertEqual(coordinate.call_args.kwargs,{'baseline':baseline if intent else None,'call':e.read_retry})
                self.assertEqual(coordinate.call_args.args[1].parent,self.root)

    def test_wait_delivery_pending_success_and_timeout(self):
        with patch.object(e,'audit',return_value=({'entry':1},{},{})), patch.object(e,'verify_exact',side_effect=[{'passed':False},{'passed':True}]), patch.object(e.time,'monotonic',side_effect=[0,1]), patch.object(e.time,'sleep') as sleep:
            self.assertEqual(e.wait_delivery({},self.root,{},{}),({'entry':1},{'passed':True}))
            sleep.assert_called_once_with(15)
        with patch.object(e,'audit',return_value=({}, {}, {})), patch.object(e,'verify_exact',return_value={'passed':False}), patch.object(e.time,'monotonic',side_effect=[0,360]), patch.object(e.time,'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError,'use --resume'):e.wait_delivery({},self.root,{},{})
            sleep.assert_not_called()

    def test_wait_delivery_times_out_after_pending_retry(self):
        with patch.object(e, 'audit', return_value=({}, {}, {})) as audit, \
             patch.object(e, 'verify_exact', return_value={'passed': False}), \
             patch.object(e.time, 'monotonic', side_effect=[0, 359, 374]), \
             patch.object(e.time, 'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, 'use --resume'):
                e.wait_delivery({}, self.root, {}, {})
            self.assertEqual(audit.call_count, 2)
            sleep.assert_called_once_with(15)

    def test_open_source_and_current_states(self):
        catalog=self.root/'raspad'/'frame.db';settings=self.settings['raspad']
        with patch.object(e,'context',return_value=(self.root,catalog,settings,(123,))):
            conn,actual=e.open_source({})
            try:
                self.assertIs(actual,settings)
                self.assertEqual(e.state(conn,self.path),self.before)
            finally:conn.close()
        with patch.object(e,'context',return_value=(self.root,self.root/'missing.db',settings,(123,))):
            with self.assertRaises(sqlite3.OperationalError):e.open_source({})
            self.assertFalse((self.root/'missing.db').exists())
        requests={h:{'host':h} for h in e.HOSTS}
        with patch.object(e,'rpc',side_effect=lambda q,stage: {self.path:q['host']}) as rpc:
            self.assertEqual(e.current_states(requests,[self.path]),{h:{self.path:h} for h in e.HOSTS})
            self.assertEqual(rpc.call_count,len(e.HOSTS))
            rpc.assert_any_call({'host':'raspad','paths':[self.path]},'states')

    def test_reject_wrong_source_registry_and_modified_intent(self):
        with self.assertRaisesRegex(ValueError,'Wrong edit source'):
            e.write_event(self.conn,self.settings['clevo'],self.path,self.before,False,self.root/'wrong.json')
        with patch.object(e.sr,'recipients',return_value={}):
            with self.assertRaisesRegex(ValueError,'Unexpected registry'):self.edit('wrong',False)
        self.assertEqual(e.state(self.conn,self.path),self.before)
        hide=self.edit('hide',False)
        with self.assertRaisesRegex(ValueError,'Incorrect fan-out'):e.validate_intent({'messages':hide['messages'][:2]},self.path,False)
        with self.assertRaisesRegex(ValueError,'Incorrect event'):e.validate_intent(hide,self.path,True)
        entries,report=self.observations();next(iter(entries.values()))['data']='different'
        with self.assertRaisesRegex(ValueError,'bytes changed'):e.verify_exact(entries,report,hide,{})
        self.conn.execute('UPDATE pictures SET show=1');self.conn.commit()
        with self.assertRaisesRegex(ValueError,'Current photo version differs'):e.committed_intent(self.conn,hide,self.path,False)

    def test_read_retry_stops_on_success_or_unexpected_error(self):
        q={'host':'raspad'}
        for responses,expected_waits in [([{'ok':True}],0),([OSError('offline'),{'ok':True}],1)]:
            with patch.object(e.live,'rpc',side_effect=responses) as rpc, patch.object(e.time,'sleep') as sleep:
                self.assertEqual(e.read_retry(q,'states'),{'ok':True})
                self.assertEqual(rpc.call_count,len(responses))
                self.assertEqual(sleep.call_count,expected_waits)
        with patch.object(e.live,'rpc',side_effect=TypeError('programming error')) as rpc, patch.object(e.time,'sleep') as sleep:
            with self.assertRaisesRegex(TypeError,'programming error'):e.read_retry(q,'states')
            rpc.assert_called_once_with(q,'states');sleep.assert_not_called()
