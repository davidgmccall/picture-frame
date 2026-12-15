import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from pictureframe import detection_transfer as transfer
from pictureframe.detection_cache import fingerprint_photo, make_detection


class DetectionTransferTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'source'
        self.peer = self.root / 'peer'
        self.exchange = self.root / 'exchange'
        for directory in (self.source, self.peer, self.exchange):
            directory.mkdir()
        (self.source / 'a.jpg').write_bytes(b'photo')
        shutil.copyfile(self.source / 'a.jpg', self.peer / 'a.jpg')
        os.utime(self.peer / 'a.jpg', ns=(1000000000, 1000000000))
        self.recipe = transfer.text_recipe('eng', 'tesseract-test-engine')
        self.row = dict(path='a.jpg', rotation=0, rotation_mirror=None)
        self.entry = transfer.classify_entry(self.source, self.row, self.recipe, lambda *_: 'candidate')
        self.db = sqlite3.connect(self.root / 'peer.db', isolation_level=None)
        self.addCleanup(self.db.close)
        self.stamp = fingerprint_photo(self.peer / 'a.jpg').local_stamp
        self.db.execute('''CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT UNIQUE,
            rotation INTEGER,rotation_mirror INTEGER,dimensions_file_stamp TEXT,
            text_only INTEGER,text_scan_stamp TEXT,show INTEGER,face_bounds TEXT)''')
        self.db.execute('INSERT INTO pictures VALUES (1,?,0,NULL,?,NULL,NULL,0,?)', ('a.jpg',self.stamp,'face'))
        self.db.execute('CREATE TABLE text_keeps(path TEXT PRIMARY KEY)')
        self.db.execute("INSERT INTO text_keeps VALUES ('a.jpg')")

    def apply(self, entry=None, recipe=None):
        return transfer.apply_entry(self.db,self.peer, self.entry if entry is None else entry,
                                    self.recipe if recipe is None else recipe)

    def test_real_sqlite_transfer_and_retry(self):
        path = transfer.publish_batch(self.exchange,'clevo',[self.entry])
        self.assertEqual(path, transfer.publish_batch(self.exchange,'clevo',[self.entry]))
        result = transfer.read_batch(path,'clevo')[0]
        self.assertEqual(self.apply(result),'applied')
        self.assertEqual(self.apply(result),'duplicate')
        self.assertEqual(self.db.execute('SELECT text_only,text_scan_stamp,rotation,rotation_mirror,show,face_bounds FROM pictures').fetchone(),
                         (1,self.stamp,0,None,0,'face'))
        self.assertEqual(self.db.execute('SELECT path FROM text_keeps').fetchall(),[('a.jpg',)])
        negative = transfer.classify_entry(self.source,self.row,self.recipe,lambda *_:'keep')
        self.assertEqual(self.apply(negative),'conflict')
        self.db.execute('UPDATE pictures SET text_scan_stamp=NULL')
        self.assertEqual(self.apply(negative),'applied')
        self.assertEqual(self.db.execute('SELECT text_only FROM pictures').fetchone(),(0,))

    def test_stale_missing_and_unsafe(self):
        self.assertEqual(self.apply(recipe='0'*64),'stale')
        self.db.execute('UPDATE pictures SET rotation=90')
        self.assertEqual(self.apply(),'stale')
        self.db.execute('UPDATE pictures SET rotation=0,dimensions_file_stamp=NULL')
        self.assertEqual(self.apply(),'stale')
        self.db.execute('UPDATE pictures SET dimensions_file_stamp=?',(self.stamp,))
        (self.peer/'a.jpg').unlink()
        self.assertEqual(self.apply(),'unavailable')
        (self.peer/'a.jpg').symlink_to(self.source/'a.jpg')
        self.assertEqual(self.apply(),'unavailable')
        self.db.execute('DELETE FROM pictures')
        self.assertEqual(self.apply(),'missing')
        self.db.execute('BEGIN')
        with self.assertRaises(ValueError): self.apply()
        self.db.rollback()

    def test_locally_linked_directories(self):
        # The source and receiver may use independent local directory links.
        for root, name in ((self.source, 'Camera Uploads'), (self.peer, 'Camera Uploads')):
            target = self.root / (root.name + '-photos')
            target.mkdir()
            (root / 'a.jpg').rename(target / 'a.jpg')
            (root / name).symlink_to(target, target_is_directory=True)
            (root / 'CameraUploads').symlink_to(target, target_is_directory=True)
        path = 'Camera Uploads/a.jpg'
        row = dict(self.row, path=path)
        entry = transfer.classify_entry(self.source, row, self.recipe, lambda *_: 'candidate')
        self.assertEqual(entry['detection'], self.entry['detection'])
        self.assertEqual(transfer._photo(self.source, 'CameraUploads/a.jpg').read_bytes(), b'photo')
        stamp = fingerprint_photo(self.peer/path).local_stamp
        self.db.execute('UPDATE pictures SET path=?,dimensions_file_stamp=?', (path,stamp))
        self.assertEqual(self.apply(entry), 'applied')
        self.assertEqual(self.apply(entry), 'duplicate')
        outside = self.root/'outside.jpg'
        outside.write_bytes(b'outside')
        (self.peer/'Camera Uploads'/'escape.jpg').symlink_to(outside)
        (self.peer/'Camera Uploads'/'escape-dir').symlink_to(self.root, target_is_directory=True)
        (self.peer/'ordinary').mkdir()
        (self.peer/'ordinary'/'escape.jpg').symlink_to(outside)
        (self.peer/'external.jpg').symlink_to(outside)
        for unsafe in ('Camera Uploads/escape.jpg', 'Camera Uploads/escape-dir/outside.jpg',
                       'ordinary/escape.jpg', 'external.jpg', 'Camera Uploads',
                       '../outside.jpg', str(outside)):
            with self.subTest(path=unsafe), self.assertRaises(ValueError):
                transfer._photo(self.peer, unsafe)
        with self.assertRaises(FileNotFoundError):
            transfer._photo(self.peer, 'Camera Uploads/missing.jpg')

    def test_races(self):
        original=transfer._row
        with patch.object(transfer,'_row',side_effect=[original(self.db,'a.jpg'),None]):
            self.assertEqual(self.apply(),'changed')
        with patch.object(transfer,'_photo',side_effect=[self.peer/'a.jpg',OSError()]):
            self.assertEqual(self.apply(),'unavailable')
        def changed(*_):
            (self.source/'a.jpg').write_bytes(b'other')
            return 'candidate'
        with self.assertRaises(OSError): transfer.classify_entry(self.source,self.row,self.recipe,changed)
        self.assertIsNone(transfer.classify_entry(self.source,self.row,self.recipe,lambda *_:'unreadable'))
        with patch.object(transfer,'_photo',side_effect=[self.peer/'a.jpg',self.source/'a.jpg']):
            self.assertEqual(self.apply(),'changed')

    def test_validation(self):
        valid=dict(version=1,sender='clevo',entries=[self.entry])
        for invalid in (None, {}, dict(valid,version=True),dict(valid,version=2),dict(valid,sender=1),dict(valid,sender='bad/host'),dict(valid,entries=1),dict(valid,entries=[]),dict(valid,entries=[self.entry]*129),dict(valid,entries=[self.entry]*2),dict(valid,entries=[None]),dict(valid,entries=[{}])):
            with self.subTest(invalid=type(invalid)),self.assertRaises(ValueError): transfer._encode(invalid)
        for path in (1,'','\0','a\\b','/a','a/../b','a//b','x'*4097):
            with self.assertRaises(ValueError): transfer.encode_batch('clevo',[dict(self.entry,path=path)])
        face=make_detection('face',fingerprint_photo(self.source/'a.jpg'),0,None,'a'*64,None)
        with self.assertRaises(ValueError): transfer.encode_batch('clevo',[dict(self.entry,detection=face)])
        for lang,engine in ((None,'x'),('','x'),('eng',1),('eng','')):
            with self.assertRaises(ValueError): transfer.text_recipe(lang,engine)
        with patch.object(transfer,'MAX_BYTES',10),self.assertRaises(ValueError): transfer.encode_batch('clevo',[self.entry])
        data=transfer.encode_batch('clevo',[self.entry])
        for invalid in ('text',b'',b'x'*(transfer.MAX_BYTES+1),b'\xff',b'['*2000,b'{}',data+b' '):
            with self.assertRaises(ValueError): transfer.decode_batch(invalid,'clevo')
        with self.assertRaises(ValueError): transfer.decode_batch(data,'other')

    def test_publication_errors(self):
        path=transfer.publish_batch(self.exchange,'clevo',[self.entry])
        with self.assertRaises(ValueError): transfer.read_batch(self.exchange/'other.part','clevo')
        path.write_bytes(b'bad')
        with self.assertRaises(ValueError): transfer.read_batch(path,'clevo')
        with self.assertRaises(ValueError): transfer.publish_batch(self.exchange,'clevo',[self.entry])
        path.unlink()
        with self.assertRaises(ValueError): transfer.read_batch(path,'clevo')
        path.symlink_to(self.source/'a.jpg')
        with self.assertRaises(ValueError): transfer.read_batch(path,'clevo')
        path.unlink()
        with patch.object(transfer.os,'replace',side_effect=OSError('failure')),self.assertRaises(OSError):
            transfer.publish_batch(self.exchange,'clevo',[self.entry])
        self.assertEqual(list(self.exchange.iterdir()),[])
        # Existing content is re-read and compared after validation.
        path=transfer.publish_batch(self.exchange,'clevo',[self.entry])
        with patch.object(transfer,'read_batch',return_value=[]),self.assertRaises(ValueError):
            transfer.publish_batch(self.exchange,'clevo',[self.entry])
        with patch.object(transfer,'read_batch',return_value=[self.entry]),patch.object(transfer,'_read',return_value=b'bad'),self.assertRaises(ValueError):
            transfer.publish_batch(self.exchange,'clevo',[self.entry])

    def test_racing_publication(self):
        data=transfer.encode_batch('clevo',[self.entry])
        path=self.exchange/('pf-detect-v1-'+hashlib.sha256(data).hexdigest()+'.json')
        original=transfer.tempfile.NamedTemporaryFile
        def race(payload,symlink=False):
            def create(**kwargs):
                if symlink:
                    target=self.root/'racer'
                    target.write_bytes(payload)
                    path.symlink_to(target)
                else:
                    path.write_bytes(payload)
                return original(**kwargs)
            return create
        for payload,symlink,ok in [(data,False,True),(b'bad',False,False),(data,True,False)]:
            with patch.object(transfer.tempfile,'NamedTemporaryFile',side_effect=race(payload,symlink)):
                if ok: self.assertEqual(transfer.publish_batch(self.exchange,'clevo',[self.entry]),path)
                else:
                    with self.assertRaises(ValueError): transfer.publish_batch(self.exchange,'clevo',[self.entry])
            path.unlink()
        # A write failure must remove the temporary file.
        stream=original(dir=self.exchange,delete=False)
        with patch.object(transfer.tempfile,'NamedTemporaryFile',return_value=stream),patch.object(stream,'write',side_effect=OSError()):
            with self.assertRaises(OSError): transfer.publish_batch(self.exchange,'clevo',[self.entry])
        self.assertEqual(list(self.exchange.iterdir()),[])

    def test_write_rollback(self):
        self.db.execute("CREATE TRIGGER refuse BEFORE UPDATE ON pictures BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.apply()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute('SELECT text_only FROM pictures').fetchone(),(None,))
