import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from pictureframe import detection_transfer as transfer
from pictureframe import face_detection_transfer as face
from pictureframe.detection_cache import fingerprint_photo
from pictureframe.face_zoom import cached_face_bounds


class FaceTransferTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'source'
        self.peer = self.root / 'peer'
        self.exchange = self.root / 'exchange'
        for directory in (self.source, self.peer, self.exchange):
            directory.mkdir()
        with Image.new('RGB', (40, 30)) as image:
            image.save(self.source / 'a.png')
        shutil.copyfile(self.source / 'a.png', self.peer / 'a.png')
        os.utime(self.peer / 'a.png', ns=(1000000000, 1000000000))
        self.model = 'a' * 64
        self.row = dict(path='a.png', rotation=0, rotation_mirror=None)
        self.entry = self.classify([(.1, .2, .3, .4), (.5, .3, .9, .8)])
        self.db = sqlite3.connect(self.root / 'peer.db', isolation_level=None)
        self.addCleanup(self.db.close)
        self.stamp = fingerprint_photo(self.peer / 'a.png').local_stamp
        self.db.execute('''CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT UNIQUE,
          rotation INTEGER,rotation_mirror INTEGER,dimensions_file_stamp TEXT,
          face_scan_key TEXT,face_bounds TEXT,show INTEGER,text_only INTEGER,text_scan_stamp TEXT)''')
        self.db.execute('INSERT INTO pictures VALUES (1,?,0,NULL,?,NULL,NULL,0,1,?)',
                        ('a.png', self.stamp, self.stamp))
        self.db.execute('CREATE TABLE text_keeps(path TEXT PRIMARY KEY)')
        self.db.execute("INSERT INTO text_keeps VALUES ('a.png')")

    def classify(self, boxes):
        return face.classify_face_entry(self.source, self.row, self.model, lambda _: boxes)

    def apply(self, entry=None, model=None):
        return face.apply_face_entry(self.db, self.peer, self.entry if entry is None else entry,
                                     self.model if model is None else model)

    def test_transfer_display_and_negative(self):
        path = transfer.publish_batch(self.exchange, 'clevo', [self.entry], version=2)
        self.assertEqual(path, transfer.publish_batch(self.exchange, 'clevo', [self.entry], version=2))
        received = transfer.read_batch(path, 'clevo')[0]
        self.assertEqual(self.apply(received), 'applied')
        self.assertEqual(self.apply(received), 'duplicate')
        self.db.row_factory = sqlite3.Row
        row = self.db.execute('SELECT * FROM pictures').fetchone()
        self.assertEqual(cached_face_bounds(row, tuple(map(int, self.stamp.split(':')))), (.1,.2,.9,.8))
        self.assertEqual(json.loads(row['face_scan_key']), [self.stamp,0,None,self.model])
        self.assertEqual((row['show'], row['text_only'], row['text_scan_stamp']), (0,1,self.stamp))
        self.assertEqual(self.db.execute('SELECT path FROM text_keeps').fetchone()[0], 'a.png')
        negative = self.classify([])
        self.assertEqual(self.apply(negative), 'conflict')
        self.db.execute('UPDATE pictures SET face_scan_key=NULL')
        self.assertEqual(self.apply(negative), 'applied')
        self.assertEqual(self.apply(negative), 'duplicate')
        self.assertIsNone(self.db.execute('SELECT face_bounds FROM pictures').fetchone()[0])
        self.assertEqual(self.apply(), 'conflict')

    def test_validation(self):
        for digest in (None, '', 'x'*64):
            with self.assertRaises(ValueError): face.face_recipe(digest)
        for boxes in (None, [None], [(0,0,2,1)], [(.2,.2,.1,.1)]):
            with self.assertRaises(ValueError): self.classify(boxes)
        with self.assertRaises(ValueError): transfer.encode_batch('clevo', [self.entry])
        data = transfer.encode_batch('clevo', [self.entry], version=2)
        wrong = self.exchange / ('pf-detect-v1-'+hashlib.sha256(data).hexdigest()+'.json')
        wrong.write_bytes(data)
        with self.assertRaises(ValueError): transfer.read_batch(wrong, 'clevo')
        with self.assertRaises(ValueError): transfer.apply_entry(self.db,self.peer,self.entry,'a'*64)
        text = transfer.classify_entry(self.source,self.row,'a'*64,lambda *_:'keep')
        with self.assertRaises(ValueError): self.apply(text)

    def test_stale_missing_and_races(self):
        self.assertEqual(self.apply(model='b'*64), 'stale')
        self.db.execute('UPDATE pictures SET rotation=90')
        self.assertEqual(self.apply(), 'stale')
        self.db.execute('UPDATE pictures SET rotation=0,dimensions_file_stamp=NULL')
        self.assertEqual(self.apply(), 'stale')
        self.db.execute('UPDATE pictures SET dimensions_file_stamp=?',(self.stamp,))
        self.db.execute('BEGIN')
        with self.assertRaises(ValueError): self.apply()
        self.db.rollback()
        original = face._row
        with patch.object(face,'_row',side_effect=[original(self.db,'a.png'),None]):
            self.assertEqual(self.apply(),'changed')
        with patch.object(face,'_photo',side_effect=[self.peer/'a.png',OSError()]):
            self.assertEqual(self.apply(),'unavailable')
        with patch.object(face,'_photo',side_effect=[self.peer/'a.png',self.source/'a.png']):
            self.assertEqual(self.apply(),'changed')
        (self.peer/'a.png').unlink()
        self.assertEqual(self.apply(),'unavailable')
        (self.peer/'a.png').symlink_to(self.source/'a.png')
        self.assertEqual(self.apply(),'unavailable')
        self.db.execute('DELETE FROM pictures')
        self.assertEqual(self.apply(),'missing')

    def test_failure_and_rollback(self):
        def fail(_):
            raise OSError('inference failed')
        with self.assertRaises(OSError): face.classify_face_entry(self.source,self.row,self.model,fail)
        self.db.execute("CREATE TRIGGER refuse BEFORE UPDATE ON pictures BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.apply()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute('SELECT face_scan_key,face_bounds FROM pictures').fetchone(),(None,None))
        self.db.execute('DROP TRIGGER refuse')
        self.assertEqual(self.apply(),'applied')
        for corrupt in ('bad','[0,0,2,1]'):
            self.db.execute('UPDATE pictures SET face_bounds=?',(corrupt,))
            self.assertEqual(self.apply(),'conflict')
        def changed(_):
            (self.source/'a.png').write_bytes(b'other')
            return []
        with self.assertRaises(OSError): face.classify_face_entry(self.source,self.row,self.model,changed)
