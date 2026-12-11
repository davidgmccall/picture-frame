import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from pictureframe import sync_baseline as b, sync_migration as m, sync_reconcile as r
from pictureframe import sync_consumer as sc, sync_messages as sm, sync_ordering as so, sync_registry as sr


class BaselineTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); self.review=self.root/'review'; self.review.mkdir()
        self.path='CameraUploads/photo.jpg'; self.other='all/absent.jpg'; self.roster={h:'.frame.dropbox.db' for h in (*r.HOSTS,'clevo')}
        self.reports={}; self.sources={}
        for host in r.HOSTS:
            folder=self.root/host; folder.mkdir(); db=folder/'local.db'; self.sources[host]=db
            with closing(sqlite3.connect(db)) as c:
                c.execute('CREATE TABLE pictures(path TEXT PRIMARY KEY,rotation INTEGER,rotation_mirror INTEGER,show INTEGER,lastShownTS INTEGER)')
                c.execute('CREATE TABLE text_keeps(path TEXT PRIMARY KEY)')
                c.execute('INSERT INTO pictures VALUES(?,?,NULL,1,99)',('Camera Uploads/photo.jpg' if host=='raspad' else self.path,-90 if host=='raspad' else 0))
                if host!='raspad': c.execute('INSERT INTO pictures VALUES(?,0,1,0,77)',(self.other,))
                if host=='raspad5': c.execute('INSERT INTO text_keeps VALUES(?)',(self.other,))
                c.commit()
            report=dict(format=1,host=host,catalog=self.roster[host],local_sha256=m.sha(db),local_rows=m.metadata(db),imports={})
            self.reports[host]=report; (self.review/(host+'.json')).write_text(json.dumps(report))
        review=m.review(list(self.reports.values()),migrating=r.HOSTS,replacements=['clevo'])
        baseline={p:dict(v) for p,v in review['uncontested'].items()}; decisions=[]
        for c in review['conflicts']:
            baseline[c['path']][c['field']]=[-90,None]; decisions.append(dict(c,selected=[-90,None],reason='verified_equivalent_raspad_override'))
        edits={}; deferred={}
        for h,rep in self.reports.items():
            edits[h]={}; deferred[h]={}
            for p,fields in baseline.items():
                old=rep['local_rows'].get(p,{})
                if 'rotation' not in old: deferred[h][p]=fields; continue
                delta={f:v for f,v in fields.items() if old.get(f)!=v}
                if delta: edits[h][p]={'expected':old,'desired':delta}
        self.plan=dict(format=1,executable=False,production_modified=False,catalogs=review['catalogs'],replacement_hosts=['clevo'],inventory_sha256={h:m.sha(self.review/(h+'.json')) for h in r.HOSTS},legacy_import_sha256={},baseline=baseline,decisions=decisions,changes=edits,deferred=deferred)
        self.planfile=self.root/'plan.json'; self.save()
    def save(self):
        self.planfile.write_text(json.dumps(self.plan)); self.digest=m.sha(self.planfile)
    def load(self): return b.load(self.planfile,self.review,self.digest,{'clevo':self.roster['clevo']})
    def stage(self,h):
        p,reps,roster=self.load(); out=self.root/('stage-'+h)
        result=b.rehearse_host(self.sources[h],out,host=h,plan=p,reports=reps,roster=roster,digest=self.digest)
        return out/roster[h],result
    def copy(self,h='raspad'):
        db=self.root/self.roster[h]; db.write_bytes(self.sources[h].read_bytes()); return db
    def apply(self,c,h='raspad',**kw):
        p,reps,roster=self.load(); return b._apply(c,h,p,reps,roster,self.digest,**kw)
    def test_all_hosts_and_clevo_registry(self):
        for h in r.HOSTS:
            db,result=self.stage(h)
            with closing(sqlite3.connect(db)) as c:
                settings=sr.SyncSettings(True,h,self.roster[h],tuple(self.roster.items()),None,30,32)
                self.assertEqual(sr.reconcile(c,settings),{k:v for k,v in self.roster.items() if k!=h})
                self.assertEqual(c.execute('SELECT rotation,lastShownTS FROM pictures WHERE path LIKE ?',('%photo.jpg',)).fetchone(),(-90,99))
                self.assertEqual(result['field_versions'],2 if h=='raspad' else 5)
                self.assertEqual(c.execute('PRAGMA journal_mode').fetchone()[0],'delete')
    def test_deferred_message_replays_after_scan(self):
        target,_=self.stage('raspad'); sender,_=self.stage('framepi5')
        with closing(sqlite3.connect(sender)) as c: data=c.execute('SELECT data FROM sync_message_outbox').fetchone()[0]
        with closing(sqlite3.connect(target)) as c:
            self.assertEqual(sc.consume_message(c,data,recipient='raspad',catalog=target.name),sc.DEFERRED)
            c.execute('INSERT INTO pictures VALUES(?,0,NULL,1,12)',(self.other,)); c.commit()
            self.assertEqual(sc.consume_message(c,data,recipient='raspad',catalog=target.name),sc.APPLIED)
            self.assertEqual(c.execute('SELECT rotation_mirror,show,lastShownTS FROM pictures WHERE path=?',(self.other,)).fetchone(),(1,0,12))
            self.assertEqual(c.execute('SELECT path FROM text_keeps').fetchone()[0],self.other)
    def test_versions_identical_across_aliases_and_new_edit_wins(self):
        versions=[]
        for h in r.HOSTS:
            db,_=self.stage(h)
            with closing(sqlite3.connect(db)) as c:
                versions.append(c.execute("SELECT counter,sender,event_id,value FROM sync_field_versions WHERE field='rotation' AND path LIKE '%photo.jpg'").fetchone())
                data=so.queue_edit(c,sender=h,recipients={'clevo':db.name},path=self.path,changes={'show':False})
                self.assertEqual(sm.decode_message(data[0])['logical_clock'],2)
        self.assertEqual(versions[0],versions[1]); self.assertEqual(versions[1],versions[2])
    def test_backup_unchanged_and_repeat_refuses(self):
        db,result=self.stage('raspad'); self.assertEqual(m.sha(db.parent/'recovery.db'),self.reports['raspad']['local_sha256'])
        self.assertEqual(m.sha(self.sources['raspad']),result['backup_sha256'])
        with self.assertRaises(FileExistsError):self.stage('raspad')
    def test_bad_digest(self):
        self.digest='0'*64
        with self.assertRaisesRegex(ValueError,'Plan digest'):self.load()
    def test_bad_inventory(self):
        f=self.review/'raspad.json'; f.write_bytes(f.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'Inventory digest'):self.load()
    def test_inconsistent_baseline(self):
        self.plan['baseline'][self.path]['show']=False; self.save()
        with self.assertRaisesRegex(ValueError,'Baseline differs'):self.load()
    def test_stale_guard_inside_transaction(self):
        db=self.copy()
        with closing(sqlite3.connect(db)) as c:
            c.execute('UPDATE pictures SET show=0'); c.commit()
            with self.assertRaisesRegex(ValueError,'Stale plan'):self.apply(c)
            self.assertFalse(c.in_transaction); self.assertEqual(c.execute('SELECT show FROM pictures').fetchone()[0],0)
            self.assertEqual(c.execute("SELECT count(*) FROM sqlite_master WHERE name LIKE 'sync_%'").fetchone()[0],0)
    def test_rollback_after_late_failure(self):
        db=self.copy('raspad5'); before=m.sha(db)
        with closing(sqlite3.connect(db)) as c:
            with self.assertRaisesRegex(RuntimeError,'injected'):self.apply(c,'raspad5',checkpoint=lambda:(_ for _ in ()).throw(RuntimeError('injected')))
        self.assertEqual(m.sha(db),before)
    def test_process_death_before_commit(self):
        db=self.copy('raspad5'); before=m.metadata(db)
        code='''import sys,os,sqlite3,json\nfrom pictureframe import sync_baseline as b\np,reps,roster=b.load(sys.argv[2],sys.argv[3],sys.argv[4],{'clevo':'.frame.dropbox.db'})\nc=sqlite3.connect(sys.argv[1]); b._apply(c,'raspad5',p,reps,roster,sys.argv[4],checkpoint=lambda:os._exit(42))'''
        env=dict(os.environ,PYTHONPATH=str(Path(b.__file__).resolve().parents[1]))
        proc=subprocess.run([sys.executable,'-c',code,str(db),str(self.planfile),str(self.review),self.digest],env=env,timeout=15)
        self.assertEqual(proc.returncode,42)
        with closing(sqlite3.connect(db)) as c: self.assertEqual(c.execute('SELECT rotation FROM pictures WHERE path=?',(self.path,)).fetchone()[0],0)
        self.assertEqual(m.metadata(db),before)
    def test_existing_history_rejected(self):
        db=self.copy()
        with closing(sqlite3.connect(db)) as c:
            c.execute('CREATE TABLE sync_fake(x)'); c.commit()
            with self.assertRaisesRegex(ValueError,'Existing synchronization'):self.apply(c)
    def test_corrupt_snapshot_rejected(self):
        db=self.sources['raspad']; db.write_bytes(db.read_bytes()+b'x')
        with self.assertRaisesRegex(ValueError,'snapshot digest'):self.stage('raspad')

    def test_reject_inconsistent_plan_inputs(self):
        import copy
        original=copy.deepcopy(self.plan)
        for key,value,message in (
            ('executable',True,'non-executable'),
            ('replacement_hosts',[],'Unexpected roster'),
            ('catalogs',dict(self.plan['catalogs'],raspad='other.db'),'Inventory route'),
            ('decisions',[],'Incomplete decisions'),
            ('decisions',[dict(self.plan['decisions'][0],selected=[180,None])],'Decision mismatch'),
            ('deferred',{},'Plan delta'),
        ):
            with self.subTest(key=key):
                self.plan=copy.deepcopy(original)
                self.plan[key]=value
                if key=='deferred': self.plan[key]={h:{} for h in r.HOSTS}
                self.save()
                with self.assertRaisesRegex(ValueError,message): self.load()
        self.plan=original; self.save()

    def test_invalid_rows_and_field_subsets(self):
        with closing(sqlite3.connect(':memory:')) as conn:
            with self.assertRaisesRegex(ValueError,'schema'): b._rows(conn)
            conn.execute('CREATE TABLE pictures(path,rotation,rotation_mirror,show)')
            conn.execute('CREATE TABLE text_keeps(path)')
            for rows in ([('a.jpg',0,None,2)], [('CameraUploads/a.jpg',0,None,1),('Camera Uploads/a.jpg',0,None,1)]):
                conn.execute('DELETE FROM pictures')
                conn.executemany('INSERT INTO pictures VALUES(?,?,?,?)',rows)
                with self.assertRaisesRegex(ValueError,'Ambiguous or invalid'): b._rows(conn)
        self.assertEqual(b._changes({'keep_text':True}),{'keep_text':True})
        self.assertEqual(b._changes({'rotation':[90,0]}),{'rotation':90,'rotation_mirror':False})

    def test_transaction_guard_failures(self):
        p,reps,roster=self.load()
        db=self.copy()
        with closing(sqlite3.connect(self.root/'wrong.db')) as conn:
            with self.assertRaisesRegex(ValueError,'Wrong catalog identity'): b._apply(conn,'raspad',p,reps,roster,self.digest)
        with closing(sqlite3.connect(db)) as conn:
            p['baseline']['ghost.jpg']={'show':True}
            with self.assertRaisesRegex(ValueError,'No catalog contains'): b._apply(conn,'raspad',p,reps,roster,self.digest)
            self.assertFalse(conn.in_transaction)
        p,reps,roster=self.load()
        with closing(sqlite3.connect(db)) as conn:
            actual=b._rows(conn)
            with patch.object(b,'_rows',side_effect=[actual,({}, {})]):
                with self.assertRaisesRegex(ValueError,'Baseline verification'): b._apply(conn,'raspad',p,reps,roster,self.digest)
            self.assertFalse(conn.in_transaction)
            conn.execute('PRAGMA journal_mode=WAL')
            with self.assertRaisesRegex(ValueError,'journal mode'): b._apply(conn,'raspad',p,reps,roster,self.digest)

    def test_integrity_failure_rolls_back(self):
        p,reps,roster=self.load(); db=self.copy()
        class BadIntegrity(sqlite3.Connection):
            def execute(self,sql,*args):
                if sql=='PRAGMA integrity_check': return super().execute("SELECT 'corrupt'")
                return super().execute(sql,*args)
        with closing(sqlite3.connect(db,factory=BadIntegrity)) as conn:
            with self.assertRaisesRegex(ValueError,'integrity'): b._apply(conn,'raspad',p,reps,roster,self.digest)
            self.assertFalse(conn.in_transaction)
            self.assertEqual(b._rows(conn)[0],reps['raspad']['local_rows'])

    def test_rehearsal_backup_and_reserved_names(self):
        p,reps,roster=self.load(); source=self.sources['raspad']
        def run(name, routes=roster):
            return b.rehearse_host(source,self.root/name,host='raspad',plan=p,reports=reps,roster=routes,digest=self.digest)
        with patch.object(m,'metadata',return_value={}):
            with self.assertRaisesRegex(ValueError,'Recovery backup verification'): run('bad-backup')
        for name in ('recovery.db','result.json'):
            with self.assertRaisesRegex(ValueError,'Reserved rehearsal'): run('reserved-'+name,dict(roster,raspad=name))
        with patch.object(b,'_apply',return_value={}), patch.object(m,'sha',side_effect=[reps['raspad']['local_sha256']]*2+['changed']):
            with self.assertRaisesRegex(ValueError,'Preserved backup changed'): run('changed')
