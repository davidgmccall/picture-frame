"""Live audit behavior exercised using disposable SQLite catalogs and transport."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import sync_live_audit as a, sync_messages as sm, sync_delivery as sd, sync_ordering as so, sync_consumer as sc

class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.transport=self.root/'transport';self.transport.mkdir();self.roster={h:'frame.db' for h in (*a.HOSTS,'clevo')};self.dbs={}
        self.path='all/test.jpg'
        for h in a.HOSTS:
            d=self.root/h;d.mkdir();conn=sqlite3.connect(d/'frame.db');self.addCleanup(conn.close);self.dbs[h]=conn
            conn.executescript('CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER); CREATE TABLE text_keeps(path TEXT PRIMARY KEY); CREATE TABLE sync_message_receipts(recipient TEXT,catalog TEXT,message_id TEXT,sha256 TEXT,sender TEXT,created_ns INTEGER, PRIMARY KEY(recipient,catalog,message_id)); CREATE TABLE sync_message_outbox(message_id TEXT PRIMARY KEY,sender TEXT,data BLOB,attempts INTEGER DEFAULT 0,acknowledged INTEGER DEFAULT 0);')
            conn.execute('INSERT INTO pictures VALUES (?,0,0,1)',(self.path,));so._schema(conn);conn.commit()
        self.origin=self.dbs['raspad'];self.data=so.queue_edit(self.origin,sender='raspad',recipients={h:'frame.db' for h in ('raspad5','framepi5','clevo')},path=self.path,changes={'show':False})
        self.entries=a.outbox(self.origin,'raspad',self.roster)
    def publish(self):
        sd.deliver_pending(self.origin,self.transport,sender='raspad')
    def receive(self,host):
        data=next(d for d in self.data if sm.decode_message(d)['recipient']==host);conn=self.dbs[host]
        result=sc.consume_message(conn,data,recipient=host,catalog='frame.db')
        if result!=sc.DEFERRED:sd.publish_receipt(conn,self.transport,data,recipient=host,catalog='frame.db')
        return result
    def observe(self):
        entries=a.outbox(self.origin,'raspad',self.roster);names={p.name for p in self.transport.iterdir()};obs={}
        for h in a.HOSTS:
            database=a.db_observations(self.dbs[h],h,entries)
            for v in database.values():v['photo_file']='present'
            views={mid:dict(message=a.file_state(self.transport/sm.message_name(row['data'].encode()),row['data'].encode(),names),ack=a.file_state(self.transport/sd.acknowledgement_name(row['data'].encode()),sd.acknowledgement_bytes(row['data'].encode()),names)) for mid,row in entries.items()}
            obs[h]=dict(observations=database,transport=views,other_message_files=0)
        return entries,obs
    def test_exact_message_original_retained(self):
        self.publish();a.original_retained(self.entries,a.outbox(self.origin,'raspad',self.roster))
    def test_original_missing_or_modified(self):
        with self.assertRaisesRegex(ValueError,'absent or changed'):a.original_retained(self.entries,{})
        bad={k:dict(v,data='wrong') for k,v in self.entries.items()}
        with self.assertRaisesRegex(ValueError,'absent or changed'):a.original_retained(self.entries,bad)
    def test_sender_attempt_not_publication(self):
        entries,obs=self.observe();r=a.analyze(entries,set(entries),obs)
        self.assertEqual(sum(v['state']=='sender_publication_not_visible' for v in r.values()),2)
    def test_deferred_missing_catalog_with_local_file(self):
        self.publish();self.dbs['raspad5'].execute('DELETE FROM pictures');self.dbs['raspad5'].commit();self.assertEqual(self.receive('raspad5'),sc.DEFERRED)
        entries,obs=self.observe();report=a.analyze(entries,set(entries),obs)
        self.assertIn('deferred_missing_catalog_present',{v['state'] for v in report.values()})
    def test_visibility_pending(self):
        self.publish();entries,obs=self.observe();mid=next(k for k,v in entries.items() if sm.decode_message(v['data'].encode())['recipient']=='raspad5');obs['raspad5']['transport'][mid]['message']='missing'
        self.assertEqual(a.analyze(entries,set(entries),obs)[mid]['state'],'recipient_visibility_pending')
    def test_receipt_waits_for_sender_ack(self):
        self.publish();self.receive('raspad5');entries,obs=self.observe();self.assertIn('receipt_waiting_ack_or_visibility',{x['state'] for x in a.analyze(entries,set(),obs).values()})
    def test_live_edit_and_duplicate(self):
        self.publish();self.assertEqual(self.receive('raspad5'),sc.APPLIED);self.assertEqual(self.receive('raspad5'),sc.DUPLICATE);self.receive('framepi5');self.publish()
        entries,obs=self.observe();report=a.analyze(entries,set(),obs);result=a.verify_new_edit(entries,report,{})
        self.assertTrue(result['passed']);self.assertEqual(result['states']['clevo'],'offline_pending_published')
        self.assertEqual(self.dbs['raspad5'].execute('SELECT count(*) FROM sync_message_receipts').fetchone()[0],1)
        self.assertEqual(self.dbs['raspad5'].execute('SELECT show FROM pictures').fetchone()[0],0)
    def test_wrong_current_field_blocks_edit(self):
        self.publish();self.receive('raspad5');self.receive('framepi5');self.publish();self.dbs['raspad5'].execute('UPDATE pictures SET show=1');self.dbs['raspad5'].commit()
        entries,obs=self.observe();report=a.analyze(entries,set(),obs);self.assertFalse(a.verify_new_edit(entries,report,{})['passed']);self.assertIn('field_value_mismatch',{x['state'] for x in report.values()})
    def test_ack_without_receipt(self):
        self.publish();self.receive('raspad5');self.publish();self.dbs['raspad5'].execute('DELETE FROM sync_message_receipts');self.dbs['raspad5'].commit()
        entries,obs=self.observe();self.assertIn('ack_without_verified_receipt',{v['state'] for v in a.analyze(entries,set(),obs).values()})
    def test_file_content_and_listing(self):
        p=self.transport/'file';p.write_bytes(b'x');self.assertEqual(a.file_state(p,b'x',set()),'exact_not_listed');self.assertEqual(a.file_state(p,b'y',{'file'}),'content_mismatch');p.unlink();self.assertEqual(a.file_state(p,b'x',{'file'}),'missing')
        target=self.transport/'target';target.write_bytes(b'x');p.symlink_to(target);self.assertEqual(a.file_state(p,b'x',{'file'}),'not_regular')
    def test_photo_alias_and_escape(self):
        p=self.root/'photos';p.mkdir();(p/'Camera Uploads').mkdir();(p/'Camera Uploads'/'a.jpg').touch();self.assertEqual(a.photo_state(p,'CameraUploads/a.jpg'),'present');self.assertEqual(a.photo_state(p,'missing.jpg'),'missing')
        (p/'escape.jpg').symlink_to(self.transport);self.assertEqual(a.photo_state(p,'escape.jpg'),'outside_root')
    def test_baseline_requires_single_event(self):
        entries,obs=self.observe();report=a.analyze(entries,set(),obs);self.assertFalse(a.verify_new_edit(entries,report,entries)['passed'])
    def test_read_snapshot_cannot_write(self):
        catalog=self.root/'raspad'/'frame.db';before=a.s.m.sha(catalog)
        with self.assertRaises(sqlite3.OperationalError):a.with_read(catalog,lambda c:c.execute('UPDATE pictures SET show=1'))
        self.assertEqual(a.s.m.sha(catalog),before)
    def test_coordinator_private_evidence(self):
        self.publish();self.receive('raspad5');self.receive('framepi5');self.publish();entries,obs=self.observe();requests={h:dict(host=h,committed={'outbox_messages':0}) for h in a.HOSTS}
        def call(q,stage):
            h=q['host'];return dict(host=h,stage=stage,**(dict(messages=entries if h=='raspad' else {},original_ids=[]) if stage=='collect' else obs[h]))
        with patch.object(a.s.a,'private_state',return_value=self.root):result=a.coordinate(requests,self.root/'report',baseline={},call=call)
        self.assertTrue(result['edit_verification']['passed']);self.assertEqual(json.loads((self.root/'report'/'summary.json').read_text()),result)

    def test_original_delivery_regression_and_outbox_guards(self):
        mid=next(iter(self.entries))
        with self.assertRaisesRegex(ValueError,'regressed'):
            a.original_retained({mid:dict(self.entries[mid],attempts=1)},self.entries)
        with self.assertRaisesRegex(ValueError,'identity/route'):
            a.outbox(self.origin,'framepi5',self.roster)
        with patch.object(a,'MAX_MESSAGES',1), self.assertRaisesRegex(ValueError,'Audit limit'):
            a.outbox(self.origin,'raspad',self.roster)
        self.origin.execute('UPDATE sync_message_outbox SET attempts=-1')
        with self.assertRaisesRegex(ValueError,'counters'):
            a.outbox(self.origin,'raspad',self.roster)

    def test_file_descriptor_validation_and_unreadable(self):
        from types import SimpleNamespace
        import stat
        p=self.transport/'sample';p.write_bytes(b'x')
        with patch.object(a.os,'fstat',return_value=SimpleNamespace(st_mode=stat.S_IFDIR)):
            self.assertEqual(a.file_state(p,b'x',{'sample'}),'not_regular')
        with patch.object(a.os,'open',side_effect=PermissionError('denied')):
            self.assertEqual(a.file_state(p,b'x',{'sample'}),'unreadable')

    def test_photo_alias_collision_and_read_error(self):
        p=self.root/'photos';p.mkdir()
        (p/'Camera Uploads').mkdir();(p/'CameraUploads').mkdir()
        x=p/'Camera Uploads'/'a.jpg';y=p/'CameraUploads'/'a.jpg'
        x.touch();y.touch()
        self.assertEqual(a.photo_state(p,'Camera Uploads/a.jpg'),'ambiguous_alias')
        y.unlink();y.hardlink_to(x)
        self.assertEqual(a.photo_state(p,'CameraUploads/a.jpg'),'present')
        self.assertEqual(a.photo_state(p,'CameraUploads'),'not_regular')
        with patch.object(Path,'resolve',side_effect=RuntimeError('loop')):
            self.assertEqual(a.photo_state(p,'a.jpg'),'unreadable')

    def test_field_versions_and_all_metadata(self):
        conn=self.origin
        body=sm.decode_message(so.queue_edit(conn,sender='raspad',recipients={'raspad5':'frame.db'},path=self.path,changes={'rotation':90,'rotation_mirror':None,'keep_text':True,'show':True})[0])
        self.assertEqual(a.field_state(conn,body,self.path),'exact')
        self.assertEqual(a.field_state(conn,dict(body,version=1),self.path),'unversioned_message')
        self.assertEqual(a.field_state(conn,body,None),'missing_catalog_path')
        conn.execute('UPDATE pictures SET rotation_mirror=1')
        self.assertEqual(a.field_state(conn,body,self.path),'value_mismatch')
        conn.execute('UPDATE pictures SET rotation_mirror=NULL,show=2')
        self.assertEqual(a.field_state(conn,body,self.path),'value_mismatch')
        conn.execute('UPDATE pictures SET show=1')
        conn.execute("UPDATE sync_field_versions SET counter=counter+1 WHERE field='show'")
        self.assertEqual(a.field_state(conn,body,self.path),'superseded')
        conn.execute("UPDATE sync_field_versions SET value=? WHERE field='rotation'",(b'wrong',))
        self.assertEqual(a.field_state(conn,body,self.path),'value_mismatch')
        conn.execute('DELETE FROM sync_field_versions')
        self.assertEqual(a.field_state(conn,body,self.path),'not_applied')
        with self.assertRaisesRegex(ValueError,'Wrong message identifier'):
            a.db_observations(conn,'raspad',{'wrong':next(iter(self.entries.values()))})

    def test_read_retries_are_bounded(self):
        from unittest.mock import Mock
        catalog=self.root/'raspad'/'frame.db'
        op=Mock(side_effect=[sqlite3.OperationalError('locked'),sqlite3.OperationalError('busy'),42])
        with patch.object(a.time,'sleep') as sleep:
            self.assertEqual(a.with_read(catalog,op),42)
            self.assertEqual(sleep.call_count,2)
            sleep.reset_mock();op.side_effect=sqlite3.OperationalError('database locked')
            with self.assertRaisesRegex(sqlite3.OperationalError,'locked'):
                a.with_read(catalog,op)
            self.assertEqual(sleep.call_count,5)
            sleep.reset_mock();op.side_effect=sqlite3.OperationalError('syntax error')
            with self.assertRaisesRegex(sqlite3.OperationalError,'syntax'):
                a.with_read(catalog,op)
            sleep.assert_not_called()
        self.assertFalse(self.origin.in_transaction)

    def test_execute_collect_and_observe(self):
        from contextlib import ExitStack
        from types import SimpleNamespace
        catalog=self.root/'raspad'/'frame.db'
        saved=self.root/'committed-catalog.db'
        with closing(sqlite3.connect(saved)) as conn:self.origin.backup(conn)
        photos=self.root/'photos';(photos/'all').mkdir(parents=True);(photos/self.path).touch()
        self.publish()
        entries=a.outbox(self.origin,'raspad',self.roster)
        settings=SimpleNamespace(hosts=self.roster,transfer_dir=str(self.transport))
        q=dict(checkout=str(self.root),source_sha256={},host='raspad',recovery={'private_directory':str(self.root)},committed={'outbox_messages':len(entries)},messages=entries)
        with ExitStack() as stack:
            stack.enter_context(patch.object(a.s,'check_sources'))
            stack.enter_context(patch.object(a.s,'configuration',return_value=(catalog,settings)))
            process=stack.enter_context(patch.object(a.s,'frame_process',return_value=(123,'frame')))
            lock=stack.enter_context(patch.object(a.s,'owns_worker_lock',return_value=True))
            stack.enter_context(patch.object(a.s,'catalog_status',return_value={'checked':True}))
            stack.enter_context(patch.object(a.s.c,'fence_required'))
            stack.enter_context(patch.object(a.s.m,'local'))
            parser=stack.enter_context(patch('envconfigparser.EnvConfigParser')).return_value
            parser.read.return_value=['picture-frame.ini'];parser.__getitem__.return_value={'LOCAL_DIR':str(photos)}
            v=a.execute(q,'collect');self.assertEqual(v['messages'],entries);self.assertEqual(v['original_ids'],sorted(entries));self.assertEqual(v['pid'],123)
            with self.assertRaisesRegex(ValueError,'Preserved outbox count'):
                a.execute(dict(q,committed={'outbox_messages':99}),'collect')
            # A recipient observation uses the real local temporary recipient database.
            q['host']='raspad5';self.receive('raspad5')
            with patch.object(a.s,'configuration',return_value=(self.root/'raspad5'/'frame.db',settings)):
                v=a.execute(q,'observe')
                mid=next(k for k,r in entries.items() if sm.decode_message(r['data'].encode())['recipient']=='raspad5')
                self.assertEqual(v['observations'][mid]['photo_file'],'present')
                self.assertEqual(v['transport'][mid],{'message':'exact','ack':'exact'})
                self.assertEqual(v['other_message_files'],0)
                extra=sm.new_message(sender='raspad',recipient='clevo',catalog='frame.db',path=self.path,changes={'show':True})
                (self.transport/sm.message_name(extra)).write_bytes(extra)
                self.assertEqual(a.execute(q,'observe')['other_message_files'],1)
                with self.assertRaisesRegex(ValueError,'Invalid requested'):
                    a.execute(dict(q,messages={'bad':next(iter(entries.values()))}),'observe')
                with patch.object(a,'MAX_MESSAGES',0),self.assertRaisesRegex(ValueError,'Combined audit limit'):
                    a.execute(q,'observe')
                parser.read.return_value=[]
                with self.assertRaisesRegex(ValueError,'Missing frame INI'):a.execute(q,'observe')
                parser.read.return_value=['picture-frame.ini']
                with self.assertRaisesRegex(ValueError,'Unknown audit stage'):a.execute(q,'invalid')
                lock.return_value=False
                with self.assertRaisesRegex(ValueError,'worker lock not owned'):a.execute(q,'observe')
                lock.return_value=True;process.side_effect=[(123,'frame'),(456,'frame')]
                with self.assertRaisesRegex(ValueError,'changed during observation'):a.execute(q,'observe')

    def test_rpc_local_and_remote_validation(self):
        import hashlib
        from types import SimpleNamespace
        q=dict(host='raspad',checkout=str(self.root),source_sha256={})
        with patch.object(a.socket,'gethostname',return_value='raspad'),patch.object(a,'execute',return_value={'local':True}) as execute:
            self.assertEqual(a.rpc(q,'collect'),{'local':True});execute.assert_called_once_with(q,'collect')
        raw=b'{"stage":"collect"}'
        with patch.object(a.socket,'gethostname',return_value='clevo'),patch.object(a.subprocess,'run') as run:
            run.return_value=SimpleNamespace(stdout=hashlib.sha256(raw).hexdigest().encode()+b'\n'+raw)
            self.assertEqual(a.rpc(q,'collect'),{'stage':'collect'})
            self.assertEqual(run.call_args.args[0][-2:],["dgmpi@raspad","python3 -B -"])
            compile(run.call_args.kwargs['input'],'<remote>','exec')
            for invalid in (b'no delimiter',b'wrong\n'+raw):
                run.return_value=SimpleNamespace(stdout=invalid)
                with self.assertRaisesRegex(ValueError,'checksum mismatch'):a.rpc(q,'collect')
            with self.assertRaisesRegex(ValueError,'Wrong host'):a.rpc(dict(q,host='unknown'),'collect')

    def test_remaining_delivery_states(self):
        self.publish();entries,obs=self.observe()
        mid=next(k for k,v in entries.items() if sm.decode_message(v['data'].encode())['recipient']=='raspad5')
        offline=next(k for k,v in entries.items() if sm.decode_message(v['data'].encode())['recipient']=='clevo')
        self.assertEqual(a.analyze(entries,set(),obs)[mid]['state'],'recipient_processing_pending')
        target=obs['raspad5']['observations'][mid]
        target['receipt']='mismatch';self.assertEqual(a.analyze(entries,set(),obs)[mid]['state'],'receipt_mismatch')
        target.update(receipt='exact',fields='missing_catalog_path');self.assertEqual(a.analyze(entries,set(),obs)[mid]['state'],'receipted_catalog_path_missing')
        obs['raspad5']['transport'][mid]['ack']='unreadable';self.assertEqual(a.analyze(entries,set(),obs)[mid]['state'],'transport_error')
        entries[offline]['acknowledged']=True;self.assertEqual(a.analyze(entries,set(),obs)[offline]['state'],'offline_ack_unverified')
        entries[offline]['acknowledged']=False;obs['raspad5']['transport'][offline]['message']='missing'
        self.assertEqual(a.analyze(entries,set(),obs)[offline]['state'],'offline_pending_visibility')

    def test_edit_rejects_unrelated_events(self):
        entries,obs=self.observe();report=a.analyze(entries,set(),obs)
        mid=next(iter(entries));body=sm.decode_message(entries[mid]['data'].encode())
        body['event_id']=sm.decode_message(sm.new_message(sender='raspad',recipient='clevo',catalog='frame.db',path=self.path,changes={'show':True},logical_clock=1))['event_id']
        changed=dict(entries);changed[mid]=dict(entries[mid],data=sm._encode(body).decode())
        self.assertFalse(a.verify_new_edit(changed,report,{})['passed'])
        with self.assertRaisesRegex(ValueError,'disappeared'):a.verify_new_edit({},report,entries)
        with self.assertRaisesRegex(ValueError,'changed'):a.verify_new_edit(changed,report,entries)

    def test_coordinator_rejects_wrong_response_and_duplicate(self):
        requests={h:dict(host=h,committed={'outbox_messages':0}) for h in a.HOSTS}
        entries,obs=self.observe()
        def call(q,stage):
            h=q['host'];return dict(host=h,stage=stage,**(dict(messages=entries if h=='raspad' else {},original_ids=[]) if stage=='collect' else obs[h]))
        with patch.object(a.s.a,'private_state',return_value=self.root):
            with self.assertRaisesRegex(ValueError,'Wrong roster'):a.coordinate({},self.root/'bad',call=call)
            with self.assertRaisesRegex(ValueError,'Wrong collection'):a.coordinate(requests,self.root/'bad-collect',call=lambda q,s:dict(call(q,s),host='bad'))
            with self.assertRaisesRegex(ValueError,'Duplicate message'):a.coordinate(requests,self.root/'bad-duplicate',call=lambda q,s:dict(call(q,s),messages=entries))
            with self.assertRaisesRegex(ValueError,'baseline count'):a.coordinate(requests,self.root/'bad-count',call=lambda q,s:dict(call(q,s),original_ids=['bad']))
            with self.assertRaisesRegex(ValueError,'Wrong observation'):a.coordinate(requests,self.root/'bad-observe',call=lambda q,s:call(q,s) if s=='collect' else dict(call(q,s),stage='bad'))
            result=a.coordinate(requests,self.root/'good',call=call)
            self.assertNotIn('edit_verification',result)
