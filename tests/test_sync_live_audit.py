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
