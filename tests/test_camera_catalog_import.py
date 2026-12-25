"""Real legacy import entry point with disposable SQLite catalogs."""
import os
import sqlite3
import unittest
from unittest.mock import Mock, patch
from test_support import load_database, temporary_root

class ImportFenceTests(unittest.TestCase):
    def setUp(self):
        self.root=temporary_root(self)
        self.home=self.root/'home'; (self.home/'Pictures').mkdir(parents=True)
        self.local=self.home/'Pictures/.frame.dropbox.db'
        self.inbox=self.root/'incoming.import.db'
        env=patch.dict(os.environ, HOME=str(self.home), XDG_STATE_HOME=str(self.home/'state'))
        env.start(); self.addCleanup(env.stop)
        self.mod=load_database(); self.mod.HOSTNAME='clevo'; self.mod.logger=Mock()
        self.cat=self.mod.Connection(str(self.local),copy=False,import_db=False)
        self.addCleanup(self.cat.close)
        self.src='CameraUploads/a.jpg'; self.dst='CameraUploads/2026/2026-12/a.jpg'
    def queue(self,paths=(),keeps=()):
        with self.mod.Connection(str(self.inbox),copy=False,import_db=False) as c:
            for p in paths: c.execute('INSERT INTO pictures(path,rotation,show) VALUES (?,90,0)',(p,))
            for p in keeps: c.execute('INSERT INTO text_keeps(path) VALUES (?)',(p,))
    def seed(self,p): self.cat.execute('INSERT INTO pictures(path,rotation,show) VALUES (?,0,1)',(p,))
    def merge(self): self.mod.merge_db(self.cat,str(self.inbox))
    def rows(self): return [tuple(r) for r in self.cat.fetchall('SELECT path,rotation,show FROM pictures ORDER BY path')]
    def keeps(self): return [r[0] for r in self.cat.fetchall('SELECT path FROM text_keeps ORDER BY path')]
    def test_new_root_deferred(self):
        self.queue([self.src]); before=self.inbox.read_bytes(); self.merge()
        self.assertEqual(self.rows(),[]); self.assertEqual(self.inbox.read_bytes(),before)
    def test_atomic_mixed_import(self):
        self.seed('all/b.jpg'); self.queue(['all/b.jpg',self.src]); self.merge()
        self.assertEqual(self.rows(),[('all/b.jpg',0,1)]); self.assertTrue(self.inbox.exists()); self.assertFalse(self.cat.conn.in_transaction)
    def test_existing_root_edits_preserved(self):
        self.seed(self.src); self.queue([self.src],[self.src]); self.merge()
        self.assertEqual(self.rows(),[(self.src,90,0)]); self.assertEqual(self.keeps(),[self.src]); self.assertFalse(self.inbox.exists())
    def test_alias_existing(self):
        self.seed(self.dst); other=self.dst.replace('CameraUploads','Camera Uploads'); self.queue([other],[other]); self.merge()
        self.assertEqual(self.rows(),[(self.dst,90,0)]); self.assertEqual(self.keeps(),[self.dst]); self.assertFalse(self.inbox.exists())
    def test_destination_conflict(self):
        self.seed(self.src); self.queue([self.dst]); self.merge()
        self.assertEqual(self.rows(),[(self.src,0,1)]); self.assertTrue(self.inbox.exists())
    def test_new_nested_allowed(self):
        self.queue([self.dst],[self.dst]); self.merge()
        self.assertEqual(self.rows(),[(self.dst,90,0)]); self.assertEqual(self.keeps(),[self.dst]); self.assertFalse(self.inbox.exists())
    def test_unknown_override_retains_entire_import(self):
        self.queue(['all/b.jpg'],[self.src]); self.merge()
        self.assertEqual(self.rows(),[]); self.assertEqual(self.keeps(),[]); self.assertTrue(self.inbox.exists())
    def test_non_camera_override_unchanged(self):
        self.queue(['all/b.jpg'],['all/c.jpg']); self.merge()
        self.assertEqual(self.rows(),[('all/b.jpg',90,0)]); self.assertEqual(self.keeps(),['all/c.jpg']); self.assertFalse(self.inbox.exists())
    def test_other_host_unchanged(self):
        self.mod.HOSTNAME='raspad'; self.queue([self.src],[self.src]); self.merge()
        self.assertEqual(self.rows(),[(self.src,90,0)]); self.assertFalse(self.inbox.exists())
    def test_guard_inside_transaction(self):
        self.queue([self.dst]); original=self.mod.photo_scanner.camera_insert_allowed
        def check(conn,p):
            self.assertTrue(conn.in_transaction); return original(conn,p)
        with patch.object(self.mod.photo_scanner,'camera_insert_allowed',side_effect=check) as m:
            self.merge(); m.assert_called_once()
    def test_casefold_conflict(self):
        self.seed('Camera Uploads/A.JPG'); self.queue([self.dst]); self.merge()
        self.assertEqual(len(self.rows()),1); self.assertTrue(self.inbox.exists())
    def test_duplicate_nested_case_conflict(self):
        self.seed(self.dst.upper()); self.queue([self.dst]); self.merge()
        self.assertEqual(len(self.rows()),1); self.assertTrue(self.inbox.exists())
    def test_prior_root_override_blocks_nested(self):
        self.cat.execute('INSERT INTO text_keeps(path) VALUES (?)',(self.src,)); self.queue([self.dst]); self.merge()
        self.assertEqual(self.rows(),[]); self.assertTrue(self.inbox.exists())
    def test_retry_after_blocked_identity_review(self):
        self.queue([self.src]); self.merge(); self.seed(self.src); self.merge()
        self.assertEqual(self.rows(),[(self.src,90,0)]); self.assertFalse(self.inbox.exists())
    def test_malformed_path_rollback(self):
        self.queue(['all/b.jpg','CameraUploads/../a.jpg']); before=self.inbox.read_bytes()
        with self.assertRaises(ValueError): self.merge()
        self.assertEqual(self.rows(),[]); self.assertEqual(self.inbox.read_bytes(),before); self.assertFalse(self.cat.conn.in_transaction)

    def test_other_catalog_unchanged(self):
        self.cat.close()  # sqlite3 close is idempotent
        self.cat=self.mod.Connection(str(self.root/'other.db'),copy=False,import_db=False)
        self.addCleanup(self.cat.close); self.queue([self.src]); self.merge()
        self.assertEqual(self.rows(),[(self.src,90,0)]); self.assertFalse(self.inbox.exists())
    def test_blocked_transfer_does_not_publish(self):
        self.queue([self.src])
        with patch.object(self.cat,'backup') as backup:
            self.merge(); backup.assert_not_called()
        self.assertTrue(self.inbox.exists())
    def test_trigger_error_rolls_back_picture_and_keeps(self):
        self.queue([self.dst],[self.dst]); before=self.inbox.read_bytes()
        self.cat.execute("CREATE TRIGGER reject_keep BEFORE INSERT ON text_keeps BEGIN SELECT RAISE(ABORT,'reject'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.merge()
        self.assertEqual(self.rows(),[]); self.assertEqual(self.keeps(),[])
        self.assertFalse(self.cat.conn.in_transaction); self.assertEqual(self.inbox.read_bytes(),before)
    def test_retry_lock_contention(self):
        self.queue([self.dst])
        with patch.object(self.mod,'_merge_camera_fenced_once',side_effect=[sqlite3.OperationalError('database is locked'), True]) as mocked, patch.object(self.mod.time,'sleep'):
            self.assertTrue(self.mod._merge_camera_fenced(self.cat,[],[])); self.assertEqual(mocked.call_count,2)
        self.assertFalse(self.cat.conn.in_transaction); self.assertTrue(self.inbox.exists())
    def test_caller_transaction_preserved(self):
        self.cat.conn.execute('BEGIN'); self.cat.conn.execute("INSERT INTO person(name) VALUES ('pending')")
        with self.assertRaises(RuntimeError): self.mod._merge_camera_fenced(self.cat,[],[])
        self.assertTrue(self.cat.conn.in_transaction); self.cat.conn.rollback()
        self.assertEqual(self.cat.fetchone('SELECT count(*) FROM person')[0],0)

if __name__=='__main__': unittest.main()
