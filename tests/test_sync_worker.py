"""Worker checks using disposable local catalogs and simulated rclone mounts."""
from contextlib import closing
import fcntl
import logging
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace

from pictureframe import sync_worker as sw, sync_delivery as sd, sync_registry as sr, sync_messages as sm, sync_edits as se
from test_sync_edits import functions


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.remote = self.root/'remote'
        self.remote.mkdir()
        self.logger = Mock(spec=logging.Logger)
        self.a = self.make_host('a')
        self.b = self.make_host('b')
        self.mount = patch.object(sw, 'filesystem_type', side_effect=lambda path: 'fuse.rclone' if Path(path) == self.remote else 'ext4')
        self.mount.start()
        self.addCleanup(self.mount.stop)

    def make_host(self, host, batch=32):
        path = self.root/host/'frame.db'
        path.parent.mkdir()
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript('''CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT UNIQUE,rotation INTEGER,rotation_mirror INTEGER,show INTEGER,text_only INTEGER,text_scan_stamp TEXT);
                CREATE TABLE text_keeps(path TEXT PRIMARY KEY);
                INSERT INTO pictures VALUES(1,'all/a.jpg',0,NULL,1,1,'stamp');''')
            cfg = sr.load_settings(dict(SYNC_ENABLED=True,SYNC_HOSTS=[('a','frame.db'),('b','frame.db'),('offline','frame.db')],SYNC_TRANSFER_DIR=str(self.remote),SYNC_RETRY_SECONDS=1,SYNC_BATCH_SIZE=batch),hostname=host,catalog='frame.db')
            sr.reconcile(conn,cfg)
        return sw.SyncWorker(path,cfg,self.logger)

    def edit(self, worker, show):
        with closing(sqlite3.connect(worker.path)) as conn:
            conn.row_factory=sqlite3.Row
            se.edit_picture(conn,worker.settings,1,'show',show)

    def pending(self, worker):
        with closing(sqlite3.connect(worker.path)) as conn:
            return sd.status(conn,sender=worker.settings.hostname)['pending']

    def value(self, worker):
        with closing(sqlite3.connect(worker.path)) as conn:
            return conn.execute('SELECT show FROM pictures WHERE id=1').fetchone()[0]

    def publish(self, sender='b', recipient='a', photo='all/a.jpg', show=False):
        data=sm.new_message(sender=sender,recipient=recipient,catalog='frame.db',path=photo,changes={'show':show})
        return sm.publish_message(self.remote,data), data

    def test_offline_peer_and_sender_restart(self):
        self.edit(self.a,False)
        self.assertEqual(self.a.cycle()['published'],2)
        self.assertEqual(self.pending(self.a),2)
        self.assertEqual(self.b.cycle()['applied'],1)
        restarted=sw.SyncWorker(self.a.path,self.a.settings,self.logger)
        self.assertEqual(restarted.cycle()['acknowledged'],1)
        self.assertEqual(self.pending(restarted),1)
        self.assertEqual(self.value(self.b),0)

    def test_unmounted_directory_rejected_then_recovery(self):
        self.edit(self.a,False)
        with patch.object(sw,'filesystem_type',return_value='ext4'), self.assertRaises(OSError):
            self.a.cycle()
        self.assertEqual(list(self.remote.iterdir()),[])
        self.assertEqual(self.pending(self.a),2)
        self.assertEqual(self.a.cycle()['published'],2)

    def test_remote_catalog_rejected_before_sqlite(self):
        with patch.object(sw,'filesystem_type',return_value='fuse.rclone'), patch.object(sw.sqlite3,'connect') as connect:
            with self.assertRaises(ValueError): self.a.cycle()
            connect.assert_not_called()

    def test_missing_catalog_not_created(self):
        self.a.path.unlink()
        with self.assertRaises(FileNotFoundError): self.a.cycle()
        self.assertFalse(self.a.path.exists())

    def test_fair_scan_corrupt_missing_and_other_recipient(self):
        from dataclasses import replace
        self.a.settings=replace(self.a.settings,batch_size=1)
        missing,_=self.publish(photo='missing.jpg')
        other,_=self.publish(recipient='offline')
        corrupt,_=self.publish(show=True)
        corrupt.write_bytes(b'bad')
        good,_=self.publish()
        results=[self.a.cycle() for _ in range(4)]
        self.assertEqual(sum(r['applied'] for r in results),1)
        self.assertEqual(sum(r['deferred'] for r in results),1)
        self.assertEqual(sum(r['errors'] for r in results),1)
        self.assertEqual(self.value(self.a),0)
        self.assertTrue(all(p.exists() for p in (missing,other,corrupt,good)))

    def test_unknown_sender_rejected(self):
        _,data=self.publish(sender='unknown')
        self.assertEqual(self.a.cycle()['errors'],1)
        self.assertEqual(self.value(self.a),1)
        self.assertFalse((self.remote/sd.acknowledgement_name(data)).exists())

    def test_ack_failure_and_duplicate_retry(self):
        _,data=self.publish()
        with patch.object(sd,'publish_receipt',side_effect=OSError('outage')):
            self.assertEqual(self.a.cycle()['errors'],1)
        self.assertEqual(self.value(self.a),0)
        self.assertEqual(self.a.cycle()['duplicate'],1)
        self.assertTrue((self.remote/sd.acknowledgement_name(data)).exists())

    def test_network_publication_without_write_transaction(self):
        self.edit(self.a,False)
        publish=sm.publish_message
        def checked(*args):
            with closing(sqlite3.connect(self.a.path,timeout=0)) as independent:
                independent.execute('BEGIN IMMEDIATE')
                independent.rollback()
            return publish(*args)
        with patch.object(sm,'publish_message',side_effect=checked):
            self.assertEqual(self.a.cycle()['published'],2)

    def test_background_retry_and_stop(self):
        completed=threading.Event()
        def cycle():
            if fake.call_count==1: raise OSError('offline')
            completed.set()
            return {'errors':0}
        with patch.object(self.a,'cycle',side_effect=cycle) as fake:
            self.addCleanup(self.a.stop)
            self.assertTrue(self.a.start())
            self.assertFalse(self.a.start())
            self.assertTrue(completed.wait(4))
            self.assertTrue(self.a.stop())
            self.logger.error.assert_called_once()
            self.logger.info.assert_called_once()

    def test_local_worker_lock_prevents_overlap(self):
        with open(str(self.a.path)+'.sync-worker.lock','a+b') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(self.a,'cycle') as fake:
                self.a.start()
                deadline=time.monotonic()+2
                while not self.logger.error.called and time.monotonic()<deadline: time.sleep(.01)
                self.assertTrue(self.a.stop())
                fake.assert_not_called()
                self.logger.error.assert_called()

    def test_shutdown_bounded_during_blocked_transport(self):
        entered=threading.Event(); release=threading.Event()
        def blocked():
            entered.set(); release.wait(5); return {'errors':0}
        with patch.object(self.a,'cycle',side_effect=blocked):
            self.a.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertFalse(self.a.stop(.02))
                self.assertTrue(self.a.thread.daemon)
            finally:
                release.set(); self.assertTrue(self.a.stop(2))

    def test_lifecycle_hooks_and_activation_gate(self):
        display=SimpleNamespace(threadQuit=False,imageThread=None,exportThread=None,determineNextImage=Mock(),exportDB=Mock())
        lifecycle=Mock()
        namespace=dict(application_lifecycle=lifecycle, settings={}, HOSTNAME='a', FRAME_DB=str(self.a.path), logger=self.logger)
        methods=functions('picture-frame.py', ['startWorkers','_releaseDisplayResources'],namespace,'Display')
        methods['startWorkers'](display)
        self.assertFalse(hasattr(display,'_metadata_sync_worker'))
        self.assertEqual(lifecycle.start_worker.call_count,2)
        with self.assertRaisesRegex(ValueError,'migration'):
            sw.start_application_worker(display,{'SYNC_ENABLED':True},'a',self.a.path,self.logger)
        sw.stop_application_worker(display)
        self.assertIn('stop_application_worker', methods['_releaseDisplayResources'].__code__.co_names)

    def test_mount_parser_actual_local_filesystem(self):
        self.mount.stop()
        self.assertIn(sw.filesystem_type(self.a.path),sw._LOCAL_FILESYSTEMS)
