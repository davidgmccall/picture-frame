from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from pictureframe import detection_bulk as bulk
from pictureframe.detection_cache import make_detection, fingerprint_photo
from pictureframe.detection_transfer import read_batch


class BulkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = sqlite3.connect(self.root/'catalog.db', isolation_level=None)
        self.check = sqlite3.connect(self.root/'checkpoint.db', isolation_level=None)
        self.addCleanup(self.catalog.close)
        self.addCleanup(self.check.close)
        self.catalog.execute('CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT UNIQUE,rotation INTEGER,rotation_mirror INTEGER,show INTEGER,lastShownTS INTEGER)')
        for i in range(3):
            path = f'{i}.jpg'
            (self.root/path).write_bytes(bytes([i]))
            self.catalog.execute('INSERT INTO pictures VALUES (?,?,0,NULL,1,?)', (i,path,i))
        self.recipe = 'a'*64
        self.calls = []
        self.kind = 'text'
        self.value = False

    def classify(self, root, row):
        self.calls.append(row['path'])
        return {'path':row['path'], 'detection':make_detection(self.kind, fingerprint_photo(root/row['path']),row['rotation'],row['rotation_mirror'],self.recipe,self.value)}

    def run_bulk(self, limit=2, classifier=None):
        return bulk.run_batch(self.catalog,self.check,self.root,self.kind,self.recipe,classifier or self.classify,limit)

    def test_resume_publish_and_orientation(self):
        original = (self.root/'catalog.db').read_bytes()
        self.assertEqual(self.run_bulk()['completed'],2)
        self.assertEqual(self.calls,['2.jpg','1.jpg'])
        self.assertEqual(self.run_bulk()['cached'],2)
        self.assertEqual(self.calls,['2.jpg','1.jpg','0.jpg'])
        self.assertEqual(self.run_bulk()['attempted'],0)
        self.assertEqual((self.root/'catalog.db').read_bytes(),original)
        files = bulk.publish_ready(self.catalog,self.check,self.root,self.root,'clevo','text',self.recipe)
        self.assertEqual(len(read_batch(files[0],'clevo')),3)
        self.catalog.execute('UPDATE pictures SET rotation=90 WHERE id=1')
        self.assertEqual(self.run_bulk()['completed'],1)
        (self.root/'2.jpg').write_bytes(b'changed')
        self.assertEqual(self.run_bulk()['completed'],1)
        self.recipe = 'b'*64
        self.assertEqual(self.run_bulk(3)['completed'],3)
        self.kind, self.value = 'face', None
        self.assertEqual(self.run_bulk(3)['completed'],3)
        files = bulk.publish_ready(self.catalog,self.check,self.root,self.root,'clevo','face',self.recipe)
        self.assertIsNone(read_batch(files[0],'clevo')[0]['detection']['value'])

    def test_failure_retry_order_and_interruption(self):
        (self.root/'2.jpg').unlink()
        self.assertEqual(self.run_bulk(1)['deferred'],1)
        self.assertEqual(self.run_bulk(1,lambda *_: None)['deferred'],1)
        self.assertEqual(self.run_bulk(1)['completed'],1)
        (self.root/'2.jpg').write_bytes(b'back')
        self.assertEqual(self.run_bulk(1)['completed'],1)
        def fail(*_):
            raise RuntimeError('interrupted')
        with self.assertRaises(RuntimeError): self.run_bulk(1,fail)
        self.assertEqual(self.run_bulk(1)['completed'],1)
        self.assertEqual(self.run_bulk()['cached'],3)

    def test_changes_and_corruption(self):
        def change(root,row):
            entry = self.classify(root,row)
            (root/row['path']).unlink()
            return entry
        self.assertEqual(self.run_bulk(1,change)['deferred'],1)
        def rotate(root,row):
            entry = self.classify(root,row)
            self.catalog.execute('UPDATE pictures SET rotation=90 WHERE path=?',(row['path'],))
            return entry
        self.assertEqual(self.run_bulk(1,rotate)['deferred'],1)
        self.assertEqual(self.run_bulk(1)['completed'],1)
        self.check.execute("UPDATE bulk_detection SET record=x'00' WHERE path='0.jpg'")
        self.assertEqual(self.run_bulk(3)['completed'],2)
        self.assertEqual(self.run_bulk(1)['deferred'],1)
        # A missing file after a valid result is excluded from export.
        (self.root/'0.jpg').unlink()
        self.assertEqual(len(read_batch(bulk.publish_ready(self.catalog,self.check,self.root,self.root,'clevo','text',self.recipe)[0],'clevo')),1)

    def test_validation(self):
        for kind,limit in [('other',1),('text',0),('text',True)]:
            with self.assertRaises(ValueError): bulk.run_batch(self.catalog,self.check,self.root,kind,self.recipe,self.classify,limit)
        with self.assertRaises(ValueError): bulk.run_batch(self.catalog,self.catalog,self.root,'text',self.recipe,self.classify,1)
        with closing(sqlite3.connect(self.root/'catalog.db')) as same:
            with self.assertRaises(ValueError): bulk.run_batch(self.catalog,same,self.root,'text',self.recipe,self.classify,1)
        self.check.execute('BEGIN')
        with self.assertRaises(ValueError): bulk.initialize(self.check)
        with self.assertRaises(ValueError): self.run_bulk()
        self.check.rollback()
        self.catalog.execute('BEGIN')
        with self.assertRaises(ValueError): self.run_bulk()
        self.catalog.rollback()
        def wrong(root,row): return dict(self.classify(root,row),path='wrong.jpg')
        with self.assertRaises(ValueError): self.run_bulk(1,wrong)
        with self.assertRaises(ValueError): bulk.publish_ready(self.catalog,self.check,self.root,self.root,'clevo','other',self.recipe)
        def wrong_recipe(root,row):
            entry=self.classify(root,row)
            entry['detection']['recipe']='f'*64
            return entry
        self.assertEqual(self.run_bulk(1,wrong_recipe)['deferred'],1)

    def test_real_transfer_and_publication_retry(self):
        self.run_bulk(3)
        with patch.object(bulk,'MAX_ENTRIES',1):
            first=bulk.publish_ready(self.catalog,self.check,self.root,self.root,'clevo','text',self.recipe)
            self.assertEqual(len(first),3)
            self.assertEqual(first,bulk.publish_ready(self.catalog,self.check,self.root,self.root,'clevo','text',self.recipe))
        self.catalog.execute('UPDATE pictures SET show=0')
        self.assertEqual(bulk.publish_ready(self.catalog,self.check,self.root,self.root,'clevo','text',self.recipe),[])
