from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pictureframe import relocation_receipt as r


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name); self.root = self.base/'Pictures'; self.root.mkdir()
        self.dropbox = self.base/'Dropbox'
        (self.dropbox/'Camera Uploads').mkdir(parents=True)
        (self.dropbox/'Pictures/all/2026/2026-12').mkdir(parents=True)
        for name in ('CameraUploads', 'Camera Uploads'):
            (self.root/name).symlink_to(self.dropbox/'Camera Uploads')
        (self.root/'all').symlink_to(self.dropbox/'Pictures/all')
        self.source = 'CameraUploads/a.jpg'; self.destination = 'all/2026/2026-12/a.jpg'
        (self.root/self.source).write_bytes(b'photo-content')
        self.db = self.root/'catalog.db'
        self.sql('CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT UNIQUE,show INT)')
        self.sql('INSERT INTO pictures VALUES(42,?,0)', (self.source,))
        self.before = self.db.read_bytes()

    def sql(self, query, args=()):
        with closing(sqlite3.connect(self.db)) as con, con: con.execute(query, args)

    def prep(self):
        return r.prepare(self.root,self.dropbox,self.db,self.source,self.destination)

    def verify(self, receipt):
        return r.verify(self.root,self.dropbox,self.db,receipt)

    def move(self):
        (self.root/self.source).rename(self.root/self.destination)

    def test_match_read_only(self):
        receipt=self.prep(); self.move(); result=self.verify(receipt)
        self.assertEqual(result['classification'],'content_match')
        self.assertFalse(result['metadata_write_authorized'])
        self.assertEqual(self.before,self.db.read_bytes())

    def test_copy_without_removal(self):
        receipt=self.prep(); shutil.copyfile(self.root/self.source,self.root/self.destination)
        with self.assertRaises(ValueError): self.verify(receipt)

    def test_destination_different_bytes(self):
        receipt=self.prep(); self.move(); (self.root/self.destination).write_bytes(b'PHOTO-CONTENT')
        with self.assertRaises(ValueError): self.verify(receipt)

    def test_existing_destination(self):
        (self.root/self.destination).write_bytes(b'photo-content')
        with self.assertRaises(ValueError): self.prep()

    def test_indexed_destination_before(self):
        self.sql('INSERT INTO pictures VALUES(43,?,1)',(self.destination,))
        with self.assertRaises(ValueError): self.prep()

    def test_indexed_destination_after(self):
        receipt=self.prep(); self.move(); self.sql('INSERT INTO pictures VALUES(43,?,1)',(self.destination,))
        self.assertEqual(self.verify(receipt)['catalog']['destination_rows'],[[43,self.destination]])

    def test_alias(self):
        self.sql('UPDATE pictures SET path=?',('Camera Uploads/a.jpg',))
        receipt=self.prep(); self.move(); self.assertEqual(self.verify(receipt)['catalog']['source_rows'],[[42,'Camera Uploads/a.jpg']])

    def test_ambiguous_alias(self):
        self.sql('INSERT INTO pictures VALUES(43,?,1)',('Camera Uploads/a.jpg',))
        with self.assertRaises(ValueError): self.prep()

    def test_no_original_row(self):
        self.sql('DELETE FROM pictures')
        with self.assertRaises(ValueError): self.prep()

    def test_changed_original_id(self):
        receipt=self.prep(); self.move(); self.sql('UPDATE pictures SET id=43')
        with self.assertRaises(ValueError): self.verify(receipt)

    def test_sync_change(self):
        receipt=self.prep(); self.move(); self.sql('CREATE TABLE sync_test(id INT)')
        with self.assertRaises(ValueError): self.verify(receipt)

    def test_wrong_mapping(self):
        (self.root/'CameraUploads').unlink(); (self.root/'CameraUploads').symlink_to(self.base)
        with self.assertRaises(ValueError): self.prep()

    def test_nested_symlink(self):
        (self.root/self.source).unlink(); (self.root/self.source).symlink_to(self.db)
        with self.assertRaises(ValueError): self.prep()

    def test_traversal(self):
        self.destination='all/../a.jpg'
        with self.assertRaises(ValueError): self.prep()

    def test_hash_race(self):
        original=r.hashlib.file_digest
        def changed(stream, algo):
            result=original(stream,algo); (self.root/self.source).write_bytes(b'new'); return result
        with patch.object(r.hashlib,'file_digest',changed):
            with self.assertRaises(ValueError): self.prep()

    def test_source_returns(self):
        receipt=self.prep(); self.move(); (self.root/self.source).write_bytes(b'photo-content')
        with self.assertRaises(ValueError): self.verify(receipt)

    def test_private_receipt(self):
        path=self.base/'receipt.json'; receipt=self.prep(); r.write_receipt(path,receipt)
        self.assertEqual(r.read_receipt(path),receipt)
        with self.assertRaises(FileExistsError): r.write_receipt(path,receipt)
        path.chmod(0o644)
        with self.assertRaises(ValueError): r.read_receipt(path)

    def test_receipt_symlink(self):
        path=self.base/'receipt.json'; path.symlink_to(self.db)
        with self.assertRaises(OSError): r.write_receipt(path,self.prep())
        with self.assertRaises(OSError): r.read_receipt(path)

    def test_replaced_anchor(self):
        receipt=self.prep(); self.move(); old=self.dropbox/'Camera Uploads'; old.rename(self.dropbox/'old'); old.mkdir()
        with self.assertRaises(ValueError): self.verify(receipt)

    def test_receipt_storage_mismatch(self):
        receipt=self.prep(); self.move(); receipt['root_identity']=[-1,-1]
        with self.assertRaises(ValueError): self.verify(receipt)

    def test_camera_nested_move(self):
        self.destination='CameraUploads/2026/2026-12/a.jpg'
        (self.root/self.destination).parent.mkdir(parents=True)
        receipt=self.prep(); self.move()
        self.assertEqual(self.verify(receipt)['classification'],'content_match')

    def test_destination_alias_indexed_before(self):
        self.destination='CameraUploads/2026/2026-12/a.jpg'
        self.sql('INSERT INTO pictures VALUES(43,?,1)',('Camera Uploads/2026/2026-12/a.jpg',))
        with self.assertRaises(ValueError): self.prep()

    def test_destination_alias_indexed_after(self):
        self.destination='CameraUploads/2026/2026-12/a.jpg'
        (self.root/self.destination).parent.mkdir(parents=True)
        receipt=self.prep(); self.move()
        self.sql('INSERT INTO pictures VALUES(43,?,1)',('Camera Uploads/2026/2026-12/a.jpg',))
        self.assertEqual(self.verify(receipt)['catalog']['destination_rows'],[[43,'Camera Uploads/2026/2026-12/a.jpg']])

    def test_same_location_rejected(self):
        self.destination='Camera Uploads/a.jpg'
        with self.assertRaises(ValueError): self.prep()

    def test_organizer_unindexed(self):
        self.sql('DELETE FROM pictures')
        path=self.base/'receipt.json'
        result=r.organizer_prepare(self.root,self.dropbox,self.db,self.source,'CameraUploads/2026/2026-12/a.jpg',path)
        self.assertEqual(result['classification'],'not_indexed')
        self.assertFalse(path.exists())

    def test_organizer_indexed(self):
        path=self.base/'receipt.json'
        result=r.organizer_prepare(self.root,self.dropbox,self.db,self.source,'CameraUploads/2026/2026-12/a.jpg',path)
        self.assertEqual(result['classification'],'receipt_prepared')
        self.assertEqual(r.read_receipt(path)['catalog_before']['source_rows'],[[42,self.source]])

    def test_organizer_no_catalog(self):
        self.db.unlink()
        with self.assertRaises(OSError):
            r.organizer_prepare(self.root,self.dropbox,self.db,self.source,'CameraUploads/2026/2026-12/a.jpg',self.base/'receipt.json')

    def test_organizer_wrong_destination(self):
        with self.assertRaises(ValueError):
            r.organizer_prepare(self.root,self.dropbox,self.db,self.source,'CameraUploads/2026/2026-12/b.jpg',self.base/'receipt.json')


if __name__=='__main__': unittest.main()
