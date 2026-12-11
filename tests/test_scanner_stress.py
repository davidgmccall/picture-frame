"""Stress actual scanner and protocol definitions on disposable catalogs."""
import ast
from contextlib import closing, contextmanager
from contextvars import ContextVar
from concurrent.futures import ThreadPoolExecutor
import logging
import multiprocessing
import os
from pathlib import Path
import re
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from PIL import Image

ROOT = Path(os.environ.get('DB8B1_ROOT', Path(__file__).resolve().parents[1])).resolve()
sys.path.insert(0,str(ROOT))
from pictureframe import (local_availability as av, photo_scanner, sync_interlock,
    sync_worker as sw, sync_registry as sr, sync_delivery as sd, sync_edits as se)
N=46000
STAMP=(2026,12,9,'2026-12-09 00:00:00')
OLD={'doNotShow':{},'rotate':{}}

def report(label,samples):
    ordered=sorted(samples)
    print(f'DB8c {label}: n={len(samples)} median={statistics.median(samples)*1000:.3f}ms '
          f'p95={ordered[int(.95*(len(ordered)-1))]*1000:.3f}ms max={ordered[-1]*1000:.3f}ms',flush=True)

class ScannerStressTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix='db8c-isolated-');self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.catalog=self.root/'catalog.db'
        self.photos=self.root/'photos';self.photos.mkdir()
        self.transport=self.root/'transport';self.transport.mkdir()
        self.logger=logging.getLogger('db8c-isolated');self.logger.handlers=[logging.NullHandler()]
        self.logger.propagate=False;self.logger.setLevel(logging.CRITICAL)
        self.errors=[]
        self.load_scanner()
        for obj,attr,value in ((sync_interlock,'_state_dir',lambda:self.root/'fence'),
            (av,'state_path',lambda catalog:self.root/'state'/(Path(catalog).parent.name+'-'+Path(catalog).name+'.json')),
            (sw,'filesystem_type',lambda path:'fuse.rclone' if Path(path)==self.transport else 'ext4')):
            p=patch.object(obj,attr,value);p.start();self.addCleanup(p.stop)
        av._recovery_cache.clear();self.addCleanup(av._recovery_cache.clear)
        sync_interlock.block_legacy()
    def load_scanner(self):
        names={'Connection','CursorWrapper','is_catalog_locked','_gui_catalog_context',
               '_is_retryable_lock_error','_scanner_connections','_scan_files','_store_scanned_picture',
               '_resolve_legacy_scan_path','_sync_scan_people','_publish_scan_availability','_availability_query'}
        tree=ast.parse((ROOT/'picturesDB5.py').read_text())
        nodes=[n for n in tree.body if getattr(n,'name',None) in names]
        self.assertEqual({n.name for n in nodes},names)
        self.ns=dict(sqlite3=sqlite3,time=time,os=os,re=re,threading=threading,
            contextmanager=contextmanager,closing=closing,ContextVar=ContextVar,display_handles_catalog_locks=ContextVar('gui',default=False),
            photo_scanner=photo_scanner,IMPORT_DIR=str(self.root/'unused-legacy'),HOSTNAME='a',logger=self.logger,
            log_exception=lambda e,*_:self.errors.append(type(e).__name__),_is_rclone_transfer=lambda _:False,
            read_photo_dimensions=self.dimensions,find_files=lambda directory,_:(directory+f'p{i:05}.jpg' for i in range(N)),
            file_to_dict=lambda _: {},_scan_person_names=lambda *_:[],get_time_info=lambda *_:STAMP)
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(ROOT/'picturesDB5.py'),'exec'),self.ns)
        self.cls=self.ns['Connection']
    @staticmethod
    def dimensions(path):
        try:
            with Image.open(path) as im:return im.size
        except OSError:return None
    def seed(self,path,n):
        path.parent.mkdir(exist_ok=True)
        with self.cls(str(path),copy=False,import_db=False) as db:
            db.conn.executemany('INSERT INTO pictures(id,path,rotation,show,lastShownTS) VALUES (?,?,0,1,?)',
                ((i+1,f'p{i:05}.jpg','2026-12-01 00:00:00') for i in range(n)))
            db.conn.commit();self.assertEqual(db.fetchone('PRAGMA journal_mode')[0],'delete')
    def worker(self,path,host):
        cfg=sr.load_settings(dict(SYNC_ENABLED=True,SYNC_HOSTS=[('a','catalog.db'),('b','catalog.db')],
            SYNC_TRANSFER_DIR=str(self.transport),SYNC_RETRY_SECONDS=1,SYNC_BATCH_SIZE=128),hostname=host,catalog='catalog.db')
        with closing(sqlite3.connect(path)) as conn:sr.reconcile(conn,cfg)
        return sw.SyncWorker(path,cfg,self.logger)
    def integrity(self,path):
        with closing(sqlite3.connect(path)) as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchall(),[('ok',)])
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0],'delete')
    def test_46000_unchanged_scan(self):
        self.seed(self.catalog,N)
        counters=dict(connections=0,schema_checks=0,begins=0,writes=0)
        original=self.cls._schema_ready
        def schema(db):
            counters['schema_checks']+=1;return original(db)
        def trace(sql):
            verb=sql.lstrip().split(None,1)[0].upper()
            if verb=='BEGIN':counters['begins']+=1
            if verb in ('UPDATE','INSERT','DELETE','REPLACE'):counters['writes']+=1
        def connect(*args,**kwargs):
            counters['connections']+=1;db=self.cls(*args,**kwargs);db.conn.set_trace_callback(trace);return db
        self.ns['Connection']=connect;start=time.perf_counter()
        with patch.object(self.cls,'_schema_ready',schema),self.ns['_scanner_connections'](str(self.catalog)) as get:
            count=self.ns['_scan_files'](str(self.photos)+'/',re.compile(r'.*\.jpg$'),OLD,get,None)
        print(f'DB8c unchanged scan: {count} entries, {time.perf_counter()-start:.3f}s, {counters}',flush=True)
        self.assertEqual(count,N);self.assertEqual(counters,dict(connections=1,schema_checks=1,begins=0,writes=0))
        self.integrity(self.catalog);self.assertEqual(self.errors,[])
    def test_concurrent_scanner_display_and_worker(self):
        self.seed(self.catalog,N);peer=self.root/'peer'/'catalog.db';self.seed(peer,256)
        a=self.worker(self.catalog,'a');b=self.worker(peer,'b')
        with closing(sqlite3.connect(self.catalog)) as conn:
            conn.row_factory=sqlite3.Row
            for i in range(1,25):se.edit_picture(conn,a.settings,i,'show',False)
        with closing(sqlite3.connect(peer)) as conn:
            conn.row_factory=sqlite3.Row
            for i in range(25,49):se.edit_picture(conn,b.settings,i,'manual_rotation',90,True)
        av.record_failure(self.catalog,self.photos,'p00080.jpg',None,'missing')
        ready=threading.Barrier(3,timeout=10);scanned=threading.Event();delivered=threading.Event();abort=threading.Event()
        display_seen=threading.Event();cycle_seen=threading.Event()
        def scanner():
            ready.wait()
            with self.ns['_scanner_connections'](str(self.catalog)) as get:
                with get() as db:
                    db.conn.execute('PRAGMA foreign_keys=ON')
                    for i in range(256):
                        if abort.is_set():raise RuntimeError('Stress cancelled')
                        self.ns['_store_scanned_picture'](db,f'p{i:05}.jpg',STAMP,['Synthetic tag'],OLD)
                        self.assertFalse(db.conn.in_transaction)
                        time.sleep(.002)
                        if i==15:
                            # A bounded idle point proves successful reader and worker
                            # activity before the scan finishes, independent of CPU speed.
                            self.assertTrue(display_seen.wait(20))
                            self.assertTrue(cycle_seen.wait(20))
            scanned.set()
        def display():
            ready.wait();samples=[];busy=0;overlap=0;delivery_overlap=0
            with self.cls(str(self.catalog),copy=False,import_db=False,timeout=.25) as db:
                db.conn.execute('PRAGMA busy_timeout=0')
                token=self.ns['display_handles_catalog_locks'].set(True)
                try:
                    deadline=time.monotonic()+60
                    while (not scanned.is_set() or not delivered.is_set() or len(samples)<80) and not abort.is_set():
                        if time.monotonic()>deadline:raise TimeoutError('Display stress deadline')
                        start=time.perf_counter()
                        try:
                            count=db.fetchone(*self.ns['_availability_query'](str(self.catalog),'SELECT count(*) FROM pictures WHERE show=1'))[0]
                            self.assertEqual(count,N-25)
                            row=db.fetchone(*self.ns['_availability_query'](str(self.catalog),'SELECT path FROM pictures WHERE show=1 AND path=?',('p00080.jpg',)))
                            self.assertIsNone(row);samples.append(time.perf_counter()-start)
                            overlap+=int(not scanned.is_set());delivery_overlap+=int(not delivered.is_set());display_seen.set()
                        except sqlite3.OperationalError as exc:
                            if not self.ns['is_catalog_locked'](exc):raise
                            busy+=1
                        time.sleep(.002)
                finally:self.ns['display_handles_catalog_locks'].reset(token)
            self.assertGreaterEqual(len(samples),80);self.assertGreater(overlap,0)
            report('display count + lookup',samples)
            print(f'DB8c display busy={busy}, successes during scan={overlap}, during delivery={delivery_overlap}',flush=True)
        def worker():
            ready.wait();deadline=time.monotonic()+60;cycles=errors=busy=overlap=0
            while not abort.is_set() and time.monotonic()<deadline:
                for w in (a,b):
                    try:
                        result=w.cycle();cycles+=1;errors+=result['errors'];overlap+=int(not scanned.is_set());cycle_seen.set()
                    except sqlite3.OperationalError as exc:
                        if not self.ns['is_catalog_locked'](exc):raise
                        busy+=1
                with closing(sqlite3.connect(self.catalog)) as conn,closing(sqlite3.connect(peer)) as other:
                    if sd.status(conn,sender='a')['acknowledged']==24 and sd.status(other,sender='b')['acknowledged']==24:
                        self.assertEqual(sd.status(conn,sender='a')['pending'],0);self.assertEqual(sd.status(other,sender='b')['pending'],0)
                        delivered.set();break
                time.sleep(.003)
            self.assertTrue(delivered.is_set(),'Synchronization did not converge');self.assertGreater(overlap,0)
            print(f'DB8c worker cycles={cycles}, during scan={overlap}, errors={errors}, busy={busy}, 48 acknowledged',flush=True)
        def run(fn):
            try:fn()
            except BaseException:abort.set();raise
        start=time.perf_counter()
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures=[pool.submit(run,f) for f in (scanner,display,worker)]
            for f in futures:f.result(timeout=90)
        print(f'DB8c concurrent elapsed={time.perf_counter()-start:.3f}s',flush=True)
        for path in (self.catalog,peer):
            self.integrity(path)
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM pictures WHERE id BETWEEN 1 AND 24 AND show=0').fetchone()[0],24)
                self.assertEqual(conn.execute('SELECT count(*) FROM pictures WHERE id BETWEEN 25 AND 48 AND rotation=90 AND rotation_mirror=1').fetchone()[0],24)
                self.assertEqual(conn.execute('SELECT count(*) FROM sync_message_receipts').fetchone()[0],24)
                self.assertEqual(conn.execute('SELECT count(*) FROM sync_field_versions').fetchone()[0],48)
        with closing(sqlite3.connect(self.catalog)) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM pictures').fetchone()[0],N)
            self.assertEqual(conn.execute('SELECT count(*) FROM people').fetchone()[0],256)
        self.assertEqual(av.read(self.catalog),(False,('p00080.jpg',)));self.assertFalse((self.root/'unused-legacy').exists())
    def test_process_death_rolls_back_photo_and_tags(self):
        self.seed(self.catalog,1)
        ctx=multiprocessing.get_context('spawn')
        entered=ctx.Event()
        process=ctx.Process(target=crash_child,args=(self.catalog,entered))
        process.start()
        try:
            self.assertTrue(entered.wait(10),'Child did not reach uncommitted write')
            process.kill();process.join(10)
            self.assertFalse(process.is_alive());self.assertLess(process.exitcode,0)
        finally:
            if process.is_alive():process.kill();process.join(10)
            process.close()
        with self.cls(str(self.catalog),copy=False,import_db=False) as db:
            self.assertEqual(db.fetchone('SELECT count(*) FROM pictures')[0],1)
            self.assertEqual(db.fetchone('SELECT count(*) FROM people')[0],0)
            self.assertEqual(db.fetchone('SELECT count(*) FROM person')[0],0)
            self.ns['_store_scanned_picture'](db,'crash.jpg',STAMP,['Recovered tag'],OLD)
            self.assertEqual(db.fetchone('SELECT count(*) FROM pictures')[0],2)
            self.assertEqual(db.fetchone('SELECT count(*) FROM people')[0],1)
        self.integrity(self.catalog)
    def test_large_availability_snapshot(self):
        self.seed(self.catalog,N);self.worker(self.catalog,'a')
        for i in range(128):
            with Image.new('RGB',(8,8)) as image:image.save(self.photos/f'p{i:05}.jpg')
        start=time.perf_counter()
        with self.ns['_scanner_connections'](str(self.catalog)) as get:self.ns['_publish_scan_availability'](str(self.photos),get)
        print(f'DB8c availability collect + publish: {N} entries, {time.perf_counter()-start:.3f}s, {av.state_path(self.catalog).stat().st_size} bytes',flush=True)
        samples=[]
        with self.cls(str(self.catalog),copy=False,import_db=False) as db:
            for _ in range(12):
                start=time.perf_counter();count=db.fetchone(*self.ns['_availability_query'](str(self.catalog),'SELECT count(*) FROM pictures WHERE show=1'))[0]
                samples.append(time.perf_counter()-start);self.assertEqual(count,128)
            self.assertFalse(db.conn.in_transaction)
        report('large-exclusion availability count',samples);self.integrity(self.catalog)

def crash_child(catalog,entered):
    # The spawned process only receives a test-created disposable catalog.
    case=ScannerStressTests()
    case.root=Path(catalog).parent;case.photos=case.root/'photos'
    case.logger=logging.getLogger('db8c-crash-child');case.errors=[]
    case.load_scanner()
    original=case.ns['_sync_scan_people']
    def pause(*args):
        original(*args)
        entered.set()
        time.sleep(30)
    case.ns['_sync_scan_people']=pause
    with case.cls(str(catalog),copy=False,import_db=False) as db:
        case.ns['_store_scanned_picture'](db,'crash.jpg',STAMP,['Uncommitted tag'],OLD)

if __name__=='__main__':unittest.main(verbosity=2)
