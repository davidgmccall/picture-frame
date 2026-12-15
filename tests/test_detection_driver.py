from contextlib import contextmanager, redirect_stdout
from io import StringIO
import os
import runpy
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from pictureframe import detection_driver as driver
from pictureframe.detection_cache import fingerprint_photo, make_detection
from pictureframe.face_detection_transfer import face_recipe
from pictureframe.face_scan import FaceDetectorError
from pictureframe.face_zoom import cached_face_bounds


class DriverTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root/'catalog.db'
        self.catalog = sqlite3.connect(self.db, isolation_level=None)
        self.checkpoint = sqlite3.connect(self.root/'bulk.db', isolation_level=None)
        self.addCleanup(self.catalog.close)
        self.addCleanup(self.checkpoint.close)
        self.catalog.executescript('''CREATE TABLE pictures(id INTEGER PRIMARY KEY, path TEXT UNIQUE,
            rotation INTEGER, rotation_mirror INTEGER, show INTEGER, lastShownTS INTEGER,
            width INTEGER,height INTEGER,dimensions_file_stamp TEXT,text_only INTEGER,
            text_scan_stamp TEXT,face_scan_key TEXT,face_bounds TEXT);
            CREATE TABLE text_keeps(path TEXT PRIMARY KEY);
            INSERT INTO text_keeps VALUES ('0.png');''')
        for i in range(12):
            path = f'{i}.png'
            with Image.new('RGB', (40, 30), (i, i, i)) as image:
                image.save(self.root/path)
            self.catalog.execute('INSERT INTO pictures(id,path,rotation,rotation_mirror,show,lastShownTS) VALUES (?,?,0,NULL,1,?)', (i,path,i))
        self.exe = self.root/'tesseract'
        self.exe.write_bytes(b'engine')
        self.language = self.root/'eng.traineddata'
        self.language.write_bytes(b'language')
        self.model = self.root/'model.onnx'
        self.model.write_bytes(b'model')
        self.model_hash = fingerprint_photo(self.model).sha256
        self.text_id = 'a'*64
        self.row = dict(path='0.png',rotation=0,rotation_mirror=None)
        self.text, self.face = self.records('0.png')

    def records(self,path):
        f = fingerprint_photo(self.root/path)
        return (make_detection('text',f,0,None,self.text_id,True),
                make_detection('face',f,0,None,face_recipe(self.model_hash),(.1,.2,.8,.9)))

    def apply(self, text=None, face=None):
        return driver.apply_pair(self.catalog,self.root,'0.png',self.text if text is None else text,
                                 self.face if face is None else face,self.text_id,self.model_hash)

    def test_pair_and_manual_metadata(self):
        self.assertEqual(self.apply(),'applied')
        self.assertEqual(self.apply(),'duplicate')
        self.catalog.row_factory = sqlite3.Row
        row = self.catalog.execute('SELECT * FROM pictures WHERE id=0').fetchone()
        stamp = fingerprint_photo(self.root/'0.png').local_stamp
        self.assertEqual((row['width'],row['height'],row['dimensions_file_stamp'],row['text_scan_stamp']),(40,30,stamp,stamp))
        self.assertEqual(cached_face_bounds(row,tuple(map(int,stamp.split(':')))),(.1,.2,.8,.9))
        self.assertEqual(row['text_only'],1)
        self.assertEqual(self.catalog.execute('SELECT path FROM text_keeps').fetchone()[0],'0.png')
        self.assertEqual(self.apply(dict(self.text,value=False),dict(self.face,value=None)),'applied')
        self.assertIsNone(self.catalog.execute('SELECT face_bounds FROM pictures WHERE id=0').fetchone()[0])
        self.assertEqual(self.apply(dict(self.text,value=False),dict(self.face,value=None)),'duplicate')
        self.catalog.execute('UPDATE pictures SET show=0 WHERE id=0')
        self.assertEqual(self.apply(),'missing')
        with self.assertRaises(ValueError): self.apply(self.face,self.face)
        with self.assertRaises(ValueError): self.apply(self.text,self.text)

    def test_pair_guards(self):
        self.assertEqual(self.apply(dict(self.text,recipe='b'*64)),'stale')
        self.assertEqual(self.apply(face=dict(self.face,recipe='b'*64)),'stale')
        with patch.object(driver,'read_photo_dimensions',return_value=None): self.assertEqual(self.apply(),'unavailable')
        with patch.object(driver,'_stamp_matches',return_value=False): self.assertEqual(self.apply(),'unavailable')
        with patch.object(driver,'_stamp_matches',side_effect=[True,False]): self.assertEqual(self.apply(),'changed')
        with patch.object(driver,'_stamp_matches',side_effect=[True,OSError()]): self.assertEqual(self.apply(),'unavailable')
        with patch.object(driver,'_catalog_row',side_effect=[driver._catalog_row(self.catalog,'0.png'),None]): self.assertEqual(self.apply(),'changed')
        self.catalog.execute("CREATE TRIGGER refuse BEFORE UPDATE ON pictures BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.apply()
        self.assertFalse(self.catalog.in_transaction)
        self.assertIsNone(self.catalog.execute('SELECT face_scan_key FROM pictures WHERE id=0').fetchone()[0])
        self.catalog.execute('DROP TRIGGER refuse')
        (self.root/'0.png').unlink()
        self.assertEqual(self.apply(),'unavailable')

    def test_ocr_identity(self):
        header = f'List of available languages in "{self.root}/" (1):\neng\n'
        with patch.object(driver.shutil,'which',return_value=None):
            with self.assertRaises(OSError): driver.ocr_setup('missing','eng')
        with patch.object(driver.shutil,'which',return_value=str(self.exe)):
            for bad in ('','bad header'):
                with patch.object(driver.subprocess,'check_output',side_effect=['version',bad]):
                    with self.assertRaises(OSError): driver.ocr_setup('tesseract','eng')
            for language,langs in [('fra',header),('bad!',header),('/eng',header+'/eng\n'),('../eng',header+'../eng\n')]:
                with patch.object(driver.subprocess,'check_output',side_effect=['version',langs]):
                    with self.assertRaises(OSError): driver.ocr_setup('tesseract',language)
            with patch.object(driver.subprocess,'check_output',side_effect=['version',header,'version',header]):
                result = driver.ocr_setup('tesseract','eng')
                self.language.write_bytes(b'new language')
                self.assertNotEqual(result[1],driver.ocr_setup('tesseract','eng')[1])
                self.assertEqual(result[0],str(self.exe))

    def setup_classifiers(self):
        files = [self.exe,self.language]
        return str(self.exe),self.text_id,files,[fingerprint_photo(f) for f in files]

    def test_classifiers(self):
        setup = self.setup_classifiers()
        with patch.object(driver,'ocr_setup',return_value=setup), patch.object(driver,'YuNetDetector',return_value=lambda _: [(.1,.2,.8,.9)]):
            text_id, model_hash, text, face = driver.classifiers('tesseract','eng',self.model)
            self.assertEqual((text_id,model_hash),(self.text_id,self.model_hash))
            with patch.object(driver,'inspect_photo',return_value={'decision':'candidate'}):
                self.assertEqual(text(self.root,self.row)['detection'],self.text)
            self.assertEqual(face(self.root,self.row)['detection'],self.face)
            with patch.object(driver,'classify_entry',side_effect=OSError): self.assertIsNone(text(self.root,self.row))
            with patch.object(driver,'classify_face_entry',side_effect=OSError): self.assertIsNone(face(self.root,self.row))
            with patch.object(driver,'classify_face_entry',side_effect=FaceDetectorError):
                with self.assertRaises(FaceDetectorError): face(self.root,self.row)
            with patch.object(driver,'_stamp_matches',side_effect=[True,True,True,False]), patch.object(driver,'inspect_photo',return_value={'decision':'keep'}):
                with self.assertRaises(OSError): text(self.root,self.row)
            self.language.write_bytes(b'changed')
            with self.assertRaises(OSError): text(self.root,self.row)
            def mutate(path):
                path.write_bytes(b'changed model')
                return lambda _: []
            with patch.object(driver,'YuNetDetector',side_effect=mutate):
                with self.assertRaises(OSError): driver.classifiers('tesseract','eng',self.model)

    def test_run_resume_and_apply(self):
        def classify(which):
            return lambda root,row: {'path':row['path'],'detection':self.records(row['path'])[which]}
        with patch.object(driver,'classifiers',return_value=(self.text_id,self.model_hash,classify(0),classify(1))):
            logs=[]
            first=driver.run(self.catalog,self.checkpoint,self.root,self.model,'tesseract','eng',10,False,logs.append)
            self.assertEqual(first['text']['completed'],10)
            self.assertIsNone(self.catalog.execute('SELECT max(face_bounds) FROM pictures').fetchone()[0])
            second=driver.run(self.catalog,self.checkpoint,self.root,self.model,'tesseract','eng',10,True,logs.append)
            self.assertEqual(second['face']['cached'],10)
            self.assertEqual(second['catalog']['applied'],10)
            self.assertEqual(second['catalog']['with_faces'],10)
            third=driver.run(self.catalog,self.checkpoint,self.root,self.model,'tesseract','eng',10,True,logs.append)
            self.assertEqual(third['catalog']['duplicate'],10)
            self.assertEqual(third['catalog']['applied'],2)
            self.assertEqual(third['face']['attempted'],0)
            self.assertTrue(any('elapsed=' in line for line in logs))
            (self.root/'0.png').unlink()
            self.assertEqual(driver.apply_ready(self.catalog,self.checkpoint,self.root,self.text_id,self.model_hash,10)['unavailable'],1)

    def test_large_backfill_and_resume(self):
        # 1,001 real files and catalog rows, with deterministic simulated detectors.
        # One inventory walk per detector, even above the former CLI limit.
        for i in range(12, 1001):
            path = f'{i}.png'
            (self.root/path).write_bytes((self.root/'0.png').read_bytes())
            self.catalog.execute('INSERT INTO pictures(id,path,rotation,rotation_mirror,show,lastShownTS) VALUES (?,?,0,NULL,1,?)', (i,path,i))
        def classify(which):
            return lambda root,row: {'path':row['path'],'detection':self.records(row['path'])[which]}
        logs=[]
        with patch.object(driver,'classifiers',return_value=(self.text_id,self.model_hash,classify(0),classify(1))), \
                patch.object(driver.bulk,'_rows',wraps=driver.bulk._rows) as inventory:
            first=driver.run(self.catalog,self.checkpoint,self.root,self.model,'tesseract','eng',1001,True,logs.append)
            self.assertEqual(inventory.call_count,2)
            self.assertEqual(first['text']['completed'],1001)
            self.assertEqual(first['face']['completed'],1001)
            self.assertEqual(first['catalog']['applied'],1001)
            self.assertTrue(any('checked=1000/1001' in line for line in logs))
            self.assertTrue(any("'attempted': 1000" in line for line in logs))
            second=driver.run(self.catalog,self.checkpoint,self.root,self.model,'tesseract','eng',1001,True,logs.append)
            self.assertEqual(inventory.call_count,4)
            self.assertEqual(second['text']['cached'],1001)
            self.assertEqual(second['face']['attempted'],0)
            self.assertEqual(second['catalog']['duplicate'],1001)
            self.assertNotEqual(second['catalog'].get('applied',0),1001)

    def test_bulk_linked_photo_directory(self):
        # Reproduce clevo's storage layout, without using any private images.
        root = self.root/'Pictures'
        root.mkdir()
        (root/'all').symlink_to(self.root, target_is_directory=True)
        self.catalog.execute("UPDATE pictures SET path='all/' || path")
        def classify(which):
            def result(directory, row):
                self.assertEqual(directory, root)
                return {'path': row['path'], 'detection': self.records(row['path'][4:])[which]}
            return result
        with patch.object(driver,'classifiers',return_value=(self.text_id,self.model_hash,classify(0),classify(1))):
            result = driver.run(self.catalog,self.checkpoint,root,self.model,'tesseract','eng',10,True,lambda _: None)
        self.assertEqual(result['text']['completed'],10)
        self.assertEqual(result['face']['completed'],10)
        self.assertEqual(result['catalog']['applied'],10)
        self.assertEqual(result['catalog']['with_faces'],10)
        self.catalog.row_factory = sqlite3.Row
        row = self.catalog.execute('SELECT * FROM pictures WHERE id=11').fetchone()
        stamp = fingerprint_photo(root/row['path']).local_stamp
        self.assertEqual(cached_face_bounds(row,tuple(map(int,stamp.split(':')))),(.1,.2,.8,.9))

    def test_state_guards(self):
        local = lambda _: 'ext4'
        state=self.root/'private'
        self.assertEqual(driver._private_directory(state,local,{'ext4'}),state)
        with self.assertRaises(ValueError): driver._private_directory(state,lambda _: 'fuse.rclone',{'ext4'})
        state.chmod(0o755)
        with self.assertRaises(ValueError): driver._private_directory(state,local,{'ext4'})
        state.chmod(0o700)
        checkpoint=driver._checkpoint_path(state)
        self.assertEqual(checkpoint.stat().st_mode & 0o777,0o600)
        checkpoint.chmod(0o644)
        with self.assertRaises(ValueError): driver._checkpoint_path(state)
        checkpoint.unlink()
        checkpoint.symlink_to(self.db)
        with self.assertRaises(OSError): driver._checkpoint_path(state)
        checkpoint.unlink()
        os.link(self.db,checkpoint)
        with self.assertRaises(ValueError): driver._checkpoint_path(state)

    def test_main(self):
        host='clevo'
        settings={'FRAME_DB':str(self.db),'LOCAL_DIR':str(self.root),'FACE_SCAN_MODEL':str(self.model)}
        @contextmanager
        def lock(_): yield True
        @contextmanager
        def busy(_): yield False
        with patch.object(driver.socket,'gethostname',return_value=host), patch.dict(os.environ,{'XDG_STATE_HOME':str(self.root/'state')}), \
             patch('pictureframe.configuration.load_config',return_value={host:settings}), \
             patch('pictureframe.sync_worker.filesystem_type',return_value='ext4'), \
             patch('picturesDB5.scanner_process_lock',lock), patch.object(driver,'run') as run, redirect_stdout(StringIO()):
            with self.assertRaises(SystemExit): driver.main(self.root,['--limit','0'])
            with self.assertRaises(SystemExit): driver.main(self.root,['--limit','50001'])
            self.assertEqual(driver.main(self.root,[]),0)
            self.assertEqual(driver.main(self.root,['--limit','5','--apply']),0)
            self.assertEqual(run.call_args.args[-2:],(5,True))
            self.assertEqual(driver.main(self.root,['--limit','50000','--apply']),0)
            self.assertEqual(run.call_args.args[-2:],(50000,True))
            with patch('picturesDB5.scanner_process_lock',busy):
                with self.assertRaises(RuntimeError): driver.main(self.root,[])
            with patch('pictureframe.sync_worker.filesystem_type',return_value='fuse.rclone'):
                with self.assertRaises(ValueError): driver.main(self.root,[])
            settings['LOCAL_DIR']=str(self.db)
            with self.assertRaises(ValueError): driver.main(self.root,[])
            settings['LOCAL_DIR']=str(self.root)
            settings['FRAME_DB']=str(self.root)
            with self.assertRaises(ValueError): driver.main(self.root,[])
            settings['FRAME_DB']=str(self.db)
            settings['FACE_SCAN_MODEL']=None
            with self.assertRaises(ValueError): driver.main(self.root,[])

    def test_entrypoint(self):
        script = Path(__file__).resolve().parents[1] / 'bulk-detection.py'
        with patch.object(driver,'main',return_value=0) as main:
            with self.assertRaises(SystemExit) as exit_code:
                runpy.run_path(str(script),run_name='__main__')
            self.assertEqual(exit_code.exception.code,0)
            main.assert_called_once_with(script.parent)
            runpy.run_path(str(script),run_name='test_import')
            main.assert_called_once()
