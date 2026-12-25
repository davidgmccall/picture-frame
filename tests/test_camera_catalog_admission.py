"""Exercise the actual patched scanner transaction, not a mock admission function."""
import os
import unittest
from unittest.mock import patch
from test_scanner_connection_reuse import ScannerReuseTests as Fixture
setup_fixture=Fixture.setUp
del Fixture

class CameraFenceTests(unittest.TestCase):
    def setUp(self):
        setup_fixture(self)
        self.db=self.cls(self.path,copy=False,import_db=False)
        self.addCleanup(self.db.close)
        self.ns['HOSTNAME']='clevo'
        self.home=self.root/'home'; (self.home/'Pictures').mkdir(parents=True)
        (self.home/'Pictures/.frame.dropbox.db').symlink_to(self.path)
        env=patch.dict(os.environ,{'HOME':str(self.home)})
        env.start(); self.addCleanup(env.stop)
        self.old={'doNotShow':{},'rotate':{}}
        self.stamp=(2026,12,25,'2026-12-25 00:00:00')
        self.src='CameraUploads/Photo.jpg'
        self.dst='CameraUploads/2026/2026-12/Photo.jpg'
    def scan(self,p,names=('Alice',)):
        self.ns['_store_scanned_picture'](self.db,p,self.stamp,names,self.old,write_pause=0)
    def rows(self):
        return [tuple(x) for x in self.db.fetchall('SELECT id,path FROM pictures ORDER BY id')]
    def seed(self,p):
        self.db.execute('INSERT INTO pictures(path,rotation,show) VALUES (?,90,0)',(p,))
    def test_new_root_deferred_both_aliases(self):
        for p in (self.src,'Camera Uploads/Other.jpg','camera uploads/Third.jpg'):
            self.scan(p)
        self.assertEqual(self.rows(),[])
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM people')[0],0)
        self.assertFalse(self.db.conn.in_transaction)
    def test_indexed_root_preserved_and_updated(self):
        self.seed(self.src); before=self.rows(); self.scan(self.src)
        self.assertEqual(self.rows(),before)
        self.assertEqual(tuple(self.db.fetchone('SELECT rotation,show FROM pictures')),(90,0))
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM people')[0],1)
    def test_dest_deferred_if_original_exists(self):
        self.seed('Camera Uploads/Photo.jpg'); before=self.rows()
        self.scan(self.dst); self.assertEqual(self.rows(),before)
    def test_unicode_casefold(self):
        self.seed('Camera Uploads/STRAẞE.jpg'); before=self.rows()
        self.scan('CameraUploads/2026/2026-12/strasse.jpg'); self.assertEqual(self.rows(),before)
    def test_unindexed_organized_photo_admitted(self):
        self.scan(self.dst); self.assertEqual(len(self.rows()),1)
        self.assertEqual(self.rows()[0][1],self.dst)
    def test_alias_does_not_duplicate_organized_row(self):
        self.seed(self.dst); before=self.rows(); self.scan(self.dst.replace('CameraUploads','Camera Uploads'))
        self.assertEqual(self.rows(),before)
    def test_reconciled_row_and_stale_source(self):
        self.seed(self.src); row=self.rows()[0][0]
        self.db.execute('UPDATE pictures SET path=? WHERE id=?',(self.dst,row))
        self.scan(self.src); self.scan(self.dst.replace('CameraUploads','Camera Uploads')); self.scan(self.dst)
        self.assertEqual(self.rows(),[(row,self.dst)])
    def test_non_camera_unchanged(self):
        self.scan('all/Photo.jpg'); self.assertEqual(self.rows()[0][1],'all/Photo.jpg')
    def test_other_host_unchanged(self):
        self.ns['HOSTNAME']='raspad'; self.scan(self.src); self.assertEqual(self.rows()[0][1],self.src)
    def test_other_catalog_unchanged(self):
        (self.home/'Pictures/.frame.dropbox.db').unlink(); self.scan(self.src); self.assertEqual(self.rows()[0][1],self.src)
    def test_existing_conflicting_rows_not_merged(self):
        self.seed(self.src); self.seed(self.dst); before=self.rows(); self.scan(self.dst); self.assertEqual(self.rows(),before)
    def test_root_override_blocks_admission(self):
        self.db.execute('INSERT INTO text_keeps(path) VALUES (?)',(self.src,)); self.scan(self.dst)
        self.assertEqual(self.rows(),[])
    def test_guard_is_inside_transaction(self):
        original=self.helper.camera_insert_allowed
        def check(conn,path):
            self.assertTrue(conn.in_transaction); return original(conn,path)
        with patch.object(self.helper,'camera_insert_allowed',side_effect=check) as guard:
            self.scan(self.dst); guard.assert_called_once()
    def test_admission_requires_transaction(self):
        with self.assertRaises(RuntimeError): self.helper.camera_insert_allowed(self.db.conn,self.src)
    def test_invalid_camera_path_rejected(self):
        with self.assertRaises(ValueError): self.scan('CameraUploads/../Photo.jpg')
        self.assertFalse(self.db.conn.in_transaction); self.assertEqual(self.rows(),[])

if __name__=='__main__': unittest.main()
