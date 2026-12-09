from pathlib import Path
import sqlite3,tempfile,unittest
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
