from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pictureframe'))
import automatic_missing_cleanup as auto
from test_missing_file_cleanup import SCHEMA

class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.base=Path(temp.name); self.root=self.base/'Pictures'; self.drop=self.base/'Dropbox'; self.runtime=self.base/'runtime'; self.runtime.mkdir(); self.root.mkdir()
        (self.drop/'Pictures/all').mkdir(parents=True); (self.drop/'Camera Uploads').mkdir(); (self.root/'all').symlink_to(self.drop/'Pictures/all'); (self.root/'CameraUploads').symlink_to(self.drop/'Camera Uploads')
        self.db=self.root/'catalog.db'; self.folder=self.base/'automatic'; self.audit=self.base/'audit'; self.now=100*auto.DAY
        self.inv={'Pictures':{'all/keep.jpg':('all/keep.jpg',4)},'Camera Uploads':{'moved.jpg':('moved.jpg',1)}}
        (self.root/'all/keep.jpg').write_bytes(b'keep'); (self.root/'CameraUploads/moved.jpg').write_bytes(b'x')
        with closing(sqlite3.connect(self.db)) as c,c:
            c.executescript(SCHEMA)
            for i in range(4,1004):
                p=f'all/{i}.jpg'; (self.root/p).write_bytes(b'x'); self.inv['Pictures'][p]=(p,1); c.execute('INSERT INTO pictures VALUES(?,?,1,NULL,NULL)',(i,p))
        self.mock=patch.object(auto.audit,'fetch_inventory',side_effect=lambda n,p:self.inv[n]); self.fetch=self.mock.start(); self.addCleanup(self.mock.stop)
    def run_cycle(self,days=0,observe_only=False):
        self.now+=days*auto.DAY; return auto.run(self.root,self.drop,self.db,self.runtime,self.folder,self.audit,clock=lambda:self.now,observe_only=observe_only)
    def query(self,sql):
        with closing(sqlite3.connect(self.db)) as c: return c.execute(sql).fetchall()
    def edit(self,sql):
        with closing(sqlite3.connect(self.db)) as c,c: c.execute(sql)
    def mature(self):
        self.run_cycle(); self.run_cycle(2); self.run_cycle(2); self.run_cycle(2)
    def test_real_cleanup_after_seven_days(self):
        self.mature(); self.assertEqual(self.query('SELECT id FROM pictures WHERE id=1'),[(1,)])
        r=self.run_cycle(1); self.assertEqual(r['deleted'],1); self.assertEqual(self.query('SELECT id FROM pictures WHERE id=1'),[]); self.assertEqual(self.query('SELECT id FROM people WHERE id=1'),[])
        self.assertEqual(self.query('SELECT * FROM text_keeps'),[('all/gone.jpg',)])
        self.assertTrue(Path(r['result']).with_name('before-cleanup.db').is_file()); self.assertEqual(self.run_cycle()['deleted'],0)
    def test_observe_only(self):
        before=self.db.read_bytes(); r=self.run_cycle(observe_only=True); self.assertEqual(r['deleted'],0); self.assertEqual(before,self.db.read_bytes()); self.assertFalse((self.folder/'observations.json').exists())
    def test_same_day_not_independent(self):
        for _ in range(3): self.run_cycle()
        self.assertEqual(auto.load(self.folder)['entries'][0]['samples'],1)
    def test_long_gap_resets(self):
        self.run_cycle(); self.run_cycle(8); self.assertEqual(auto.load(self.folder)['entries'][0]['samples'],1)
    def test_changed_metadata_resets(self):
        self.mature(); self.edit("UPDATE pictures SET lastShownTS='changed' WHERE id=1"); self.assertEqual(self.run_cycle(1)['deleted'],0); self.assertEqual(auto.load(self.folder)['entries'][0]['samples'],1)
    def test_local_return_resets(self):
        self.mature(); (self.root/'all/gone.jpg').write_bytes(b'x'); self.assertEqual(self.run_cycle(1)['deleted'],0); self.assertEqual(auto.load(self.folder)['entries'],[])
    def test_remote_move_resets(self):
        self.mature(); self.inv['Pictures']['all/new/gone.jpg']=('all/new/gone.jpg',1); self.assertEqual(self.run_cycle(1)['deleted'],0); self.assertEqual(auto.load(self.folder)['entries'],[])
    def test_remote_present_resets(self):
        self.mature(); self.inv['Pictures']['all/gone.jpg']=('all/gone.jpg',1); self.assertEqual(self.run_cycle(1)['deleted'],0); self.assertEqual(auto.load(self.folder)['entries'],[])
    def test_partial_inventory_resets(self):
        self.mature(); del self.inv['Pictures']['all/keep.jpg']; self.assertEqual(self.run_cycle(1)['deleted'],0); self.assertEqual(auto.load(self.folder)['entries'],[])
    def test_camera_never_selected(self):
        (self.root/'all/gone.jpg').write_bytes(b'x'); self.inv['Pictures']['all/gone.jpg']=('all/gone.jpg',1)
        (self.root/'CameraUploads/moved.jpg').unlink(); del self.inv['Camera Uploads']['moved.jpg']; self.inv['Camera Uploads']['other.jpg']=('other.jpg',1)
        self.mature(); self.assertEqual(self.run_cycle(1)['deleted'],0); self.assertEqual(auto.load(self.folder)['entries'],[])
    def test_sync_never_selected(self):
        self.mature(); self.edit('CREATE TABLE sync_receipts(id INTEGER)'); self.assertEqual(self.run_cycle(1)['deleted'],0)
    def test_failed_inventory_resets(self):
        self.mature(); self.fetch.side_effect=OSError('offline'); self.assertRaises(OSError,self.run_cycle,1); self.assertEqual(auto.load(self.folder)['entries'],[])
    def test_fresh_inventory_changed(self):
        self.mature(); calls=0
        def fetch(n,p):
            nonlocal calls
            calls+=1
            if calls>2 and n=='Pictures': return dict(self.inv[n], **{'all/gone.jpg':('all/gone.jpg',1)})
            return self.inv[n]
        self.fetch.side_effect=fetch; self.assertRaises(ValueError,self.run_cycle,1); self.assertEqual(self.query('SELECT id FROM pictures WHERE id=1'),[(1,)])
    def test_lock(self):
        with auto.cleanup.lock(self.runtime/'operation.lock'): self.assertRaises(BlockingIOError,self.run_cycle)
    def test_mass_absence_defers(self):
        self.edit("INSERT INTO pictures VALUES(2000,'all/other.jpg',1,NULL,NULL)"); self.assertEqual(self.run_cycle()['observed'],0)
    def test_clock_rollback(self):
        self.mature(); self.assertEqual(self.run_cycle(-1)['deleted'],0); self.assertEqual(auto.load(self.folder)['entries'][0]['samples'],1)
    def test_symlink_ledger_refused(self):
        self.folder.mkdir(mode=0o700); target=self.base/'target'; target.write_text('unchanged'); (self.folder/'observations.json').symlink_to(target); self.assertRaises(OSError,self.run_cycle); self.assertEqual(target.read_text(),'unchanged')
    def test_batch_limit(self):
        keys={(i,f'all/{i}.jpg',1):'a'*64 for i in range(20)}; counts={n:100 for n in auto.audit.REMOTE_ROOTS}; state=None
        for day in (0,2,4,6,7): state,ready=auto.advance(state,[1],day*auto.DAY,keys,counts)
        self.assertEqual(len(ready),10)
    def test_all_present_no_remote(self):
        (self.root/'all/gone.jpg').write_bytes(b'x'); self.fetch.side_effect=AssertionError('unexpected remote'); self.assertEqual(self.run_cycle()['deleted'],0)

if __name__=='__main__': unittest.main()
