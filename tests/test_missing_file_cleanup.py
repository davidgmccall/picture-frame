from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pictureframe'))
import missing_file_cleanup as cleanup

SCHEMA = '''CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT UNIQUE NOT NULL,show INT NOT NULL,lastShownTS TEXT,face_bounds TEXT);
CREATE TABLE person(id INTEGER PRIMARY KEY,name TEXT);
CREATE TABLE grp_name(id INTEGER PRIMARY KEY,name TEXT);
CREATE TABLE people(id INTEGER PRIMARY KEY,picture_id INTEGER REFERENCES pictures(id),person_id INTEGER REFERENCES person(id));
CREATE TABLE groups(id INTEGER PRIMARY KEY,group_id INTEGER REFERENCES grp_name(id),person_id INTEGER REFERENCES person(id));
CREATE TABLE text_keeps(path TEXT PRIMARY KEY);
INSERT INTO pictures VALUES(1,'all/gone.jpg',1,'old','face'),(2,'all/keep.jpg',1,'new','bounds'),(3,'CameraUploads/moved.jpg',1,'history','face');
INSERT INTO person VALUES(1,'Person'); INSERT INTO grp_name VALUES(1,'Group'); INSERT INTO groups VALUES(1,1,1);
INSERT INTO people VALUES(1,1,1),(2,2,1),(3,3,1);
INSERT INTO text_keeps VALUES('all/gone.jpg');'''

class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.base = Path(temp.name); self.root = self.base/'Pictures'; self.dropbox = self.base/'Dropbox'
        self.root.mkdir(); (self.dropbox/'Pictures/all').mkdir(parents=True); (self.dropbox/'Camera Uploads').mkdir()
        (self.root/'all').symlink_to(self.dropbox/'Pictures/all'); (self.root/'CameraUploads').symlink_to(self.dropbox/'Camera Uploads')
        (self.root/'all/keep.jpg').write_bytes(b'keep')
        self.runtime = self.base/'runtime'; self.runtime.mkdir(); self.db = self.root/'catalog.db'
        with closing(sqlite3.connect(self.db)) as c, c: c.executescript(SCHEMA)
        self.approved = [{'id':1,'path':'all/gone.jpg','show':1}]
        self.prior = {'version':1,'sync_history':False,'deletion_authorized':False,'catalog':str(self.db), 'exceptions':[dict(self.approved[0],classification='remote_absent_candidate',local_state='missing')]}
        self.inv = {'Pictures': {'all/keep.jpg':('all/keep.jpg',4), 'all/2026/2026-12/moved.jpg':('all/2026/2026-12/moved.jpg',4)}, 'Camera Uploads':{}}
        self.n = 0

    def run_cleanup(self, apply=True):
        self.n += 1
        with patch.object(cleanup.audit,'fetch_inventory',side_effect=lambda ns,out:self.inv[ns]):
            return cleanup.cleanup(self.root,self.dropbox,self.db,self.runtime,self.prior,self.approved,self.base/f'out{self.n}',apply=apply)

    def query(self, sql):
        with closing(sqlite3.connect(self.db)) as c: return c.execute(sql).fetchall()

    def edit(self, sql):
        with closing(sqlite3.connect(self.db)) as c, c: c.executescript(sql)

    def test_apply_backup_and_preservation(self):
        result=self.run_cleanup(); self.assertEqual(result['deleted'],1); self.assertEqual(result['after_count'],2)
        self.assertEqual(self.query('SELECT id,lastShownTS,face_bounds FROM pictures ORDER BY id'),[(2,'new','bounds'),(3,'history','face')])
        self.assertEqual(self.query('SELECT id FROM people ORDER BY id'),[(2,),(3,)])
        self.assertEqual(self.query('SELECT * FROM text_keeps'),[('all/gone.jpg',)])
        self.assertEqual(self.query('SELECT * FROM groups'),[(1,1,1)])
        path=Path(result['backup']['path']); self.assertEqual(cleanup.sha256(path),result['backup']['sha256'])
        with closing(sqlite3.connect(path)) as c: self.assertEqual(c.execute('SELECT count(*) FROM pictures').fetchone(),(3,))
        self.assertIn('possible_move_or_duplicate',result['counts'])

    def test_preview_bytes_unchanged(self):
        old=self.db.read_bytes(); result=self.run_cleanup(False); self.assertEqual(result['deleted'],0); self.assertEqual(self.db.read_bytes(),old)

    def test_repeat(self):
        self.run_cleanup(); self.assertEqual(self.run_cleanup()['deleted'],0)

    def test_remote_return(self):
        self.inv['Pictures']['all/gone.jpg']=('all/gone.jpg',1)
        with self.assertRaises(ValueError): self.run_cleanup()
        self.assertEqual(len(self.query('SELECT * FROM pictures')),3)

    def test_local_return(self):
        (self.root/'all/gone.jpg').write_bytes(b'x')
        with self.assertRaises(ValueError): self.run_cleanup()

    def test_move(self):
        self.inv['Pictures']['all/new/gone.jpg']=('all/new/gone.jpg',1)
        with self.assertRaises(ValueError): self.run_cleanup()

    def test_sync(self):
        self.edit('CREATE TABLE sync_receipts(id INTEGER)')
        with self.assertRaises(ValueError): self.run_cleanup()

    def test_unknown_trigger(self):
        self.edit('CREATE TRIGGER surprise AFTER DELETE ON pictures BEGIN DELETE FROM person; END;')
        with self.assertRaises(ValueError): self.run_cleanup()

    def test_unknown_table(self):
        self.edit('CREATE TABLE unknown(id INTEGER)')
        with self.assertRaises(ValueError): self.run_cleanup()

    def test_changed_id(self):
        self.edit("UPDATE pictures SET path='all/different.jpg' WHERE id=1")
        with self.assertRaises(ValueError): self.run_cleanup()

    def test_changed_show(self):
        self.edit('UPDATE pictures SET show=0 WHERE id=1')
        with self.assertRaises(ValueError): self.run_cleanup()

    def test_wrong_mapping(self):
        (self.root/'all').unlink(); (self.root/'all').symlink_to(self.dropbox/'Camera Uploads')
        with self.assertRaises(ValueError): self.run_cleanup()

    def test_lock(self):
        with cleanup.lock(self.runtime/'operation.lock'):
            with self.assertRaises(BlockingIOError): self.run_cleanup()

    def test_remote_failure(self):
        with patch.object(cleanup.audit,'fetch_inventory',side_effect=RuntimeError('offline')):
            with self.assertRaises(RuntimeError): cleanup.cleanup(self.root,self.dropbox,self.db,self.runtime,self.prior,self.approved,self.base/'fail',apply=True)
        self.assertEqual(len(self.query('SELECT * FROM pictures')),3)

    def test_unapproved(self):
        self.prior['exceptions']=[]
        with self.assertRaises(ValueError): self.run_cleanup()

    def test_rollback_on_postcheck(self):
        real=cleanup.snapshot; calls=0
        def broken(conn):
            nonlocal calls
            calls+=1; result=real(conn)
            if calls==3: result['person']=[]
            return result
        with patch.object(cleanup,'snapshot',side_effect=broken):
            with self.assertRaises(ValueError): self.run_cleanup()
        self.assertEqual(len(self.query('SELECT * FROM pictures')),3)
        self.assertEqual(len(self.query('SELECT * FROM people')),3)

    def test_wal(self):
        self.edit('PRAGMA journal_mode=WAL;')
        self.assertEqual(self.run_cleanup()['deleted'],1)
        self.assertEqual(self.query('PRAGMA journal_mode'),[('wal',)])

    def test_unexpected_new_missing_not_deleted(self):
        self.edit("INSERT INTO pictures VALUES(4,'all/unknown.jpg',1,NULL,NULL)")
        self.assertEqual(self.run_cleanup()['deleted'],1)
        self.assertEqual(self.query('SELECT id FROM pictures ORDER BY id'),[(2,),(3,),(4,)])

if __name__=='__main__': unittest.main()
