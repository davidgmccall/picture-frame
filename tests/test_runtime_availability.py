"""Runtime failures persist locally and replaced files are eligible for retry."""
import ast
from contextlib import ExitStack, closing
import importlib.util
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch
from PIL import Image

ROOT = Path(os.environ.get('DB8B1_ROOT', Path(__file__).resolve().parents[1]))
MODULE = Path(os.environ.get('DB8B4_MODULE', ROOT/'pictureframe/local_availability.py'))
APP = Path(os.environ.get('DB8B4B_APP', ROOT/'picture-frame.py'))
spec = importlib.util.spec_from_file_location('runtime_availability_test', MODULE)
av = importlib.util.module_from_spec(spec)
spec.loader.exec_module(av)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.photos = self.root/'photos'; self.photos.mkdir()
        self.catalog = self.root/'catalog.db'
        self.conn = sqlite3.connect(self.catalog)
        self.addCleanup(self.conn.close)
        self.conn.execute('CREATE TABLE pictures(path TEXT PRIMARY KEY, show INTEGER, rotation INTEGER)')
        self.conn.execute("INSERT INTO pictures VALUES ('photo.jpg',1,90)")
        self.conn.commit()
        self.state = self.root/'private'/'scan.json'
        for attr, value in (('state_path', lambda _: self.state), ('RECHECK_INTERVAL', 0)):
            p = patch.object(av, attr, value); p.start(); self.addCleanup(p.stop)
        av._recovery_cache.clear()
        self.addCleanup(av._recovery_cache.clear)

    def photo(self, name='photo.jpg', size=(8,9)):
        with Image.new('RGB',size) as img:
            img.save(self.photos/name)

    def signature(self, name='photo.jpg'):
        return av.file_signature((self.photos/name).stat())

    def record(self, name='photo.jpg', signature=None, reason='missing'):
        av.record_failure(self.catalog,self.photos,name,signature,reason)

    def scan(self, names):
        rows=[dict(path=n,width=None,height=None,dimensions_file_stamp=None) for n in names]
        def dimensions(filename):
            try:
                with Image.open(filename) as img:return img.size
            except OSError:return None
        av.publish(self.catalog,av.collect(self.catalog,self.photos,rows,dimensions))

    def test_runtime_missing_survives_restart_and_recovers(self):
        self.record();self.assertEqual(av.read(self.catalog),(False,('photo.jpg',)))
        av._recovery_cache.clear();self.assertEqual(av.read(self.catalog),(False,('photo.jpg',)))
        self.photo();self.assertEqual(av.read(self.catalog),(False,()))
        self.assertEqual(self.conn.execute('SELECT * FROM pictures').fetchall(),[('photo.jpg',1,90)])

    def test_decode_failure_survives_successful_header_scan(self):
        self.photo();self.record(signature=self.signature(),reason='decode_failed')
        self.scan(['photo.jpg']);av._recovery_cache.clear()
        self.assertEqual(av.read(self.catalog),(False,('photo.jpg',)))
        self.photo(size=(20,30));self.assertEqual(av.read(self.catalog),(False,()))

    def test_actual_truncated_jpeg_has_header_but_failed_pixels(self):
        path = self.photos/'photo.jpg'
        with Image.new('RGB', (100, 100), (20, 30, 40)) as img:
            img.save(path)
        path.write_bytes(path.read_bytes()[:-30])
        with Image.open(path) as img:
            self.assertEqual(img.size, (100, 100))
            with self.assertRaises(OSError):
                img.load()
        self.record(signature=self.signature(), reason='decode_failed')
        self.scan(['photo.jpg'])
        self.assertEqual(av.read(self.catalog), (False, ('photo.jpg',)))
        self.photo(size=(101, 100))
        self.assertEqual(av.read(self.catalog), (False, ()))

    def test_malformed_root_identity_does_not_crash_queries(self):
        self.scan(['photo.jpg'])
        import json
        value = json.loads(self.state.read_text())
        del value['root_id']
        av.publish(self.catalog, value)
        self.assertEqual(av.read(self.catalog), (False, ()))

    def test_scan_missing_recovers_between_scans(self):
        self.scan(['photo.jpg']);self.assertEqual(av.read(self.catalog),(False,('photo.jpg',)))
        self.photo();self.assertEqual(av.read(self.catalog),(False,()))

    def test_invalid_header_stays_excluded_until_changed(self):
        (self.photos/'photo.jpg').write_bytes(b'invalid');self.scan(['photo.jpg'])
        self.assertEqual(av.read(self.catalog),(False,('photo.jpg',)))
        self.photo();self.assertEqual(av.read(self.catalog),(False,()))

    def test_permanent_exclusion_not_recovered_by_runtime(self):
        self.photo('skip.gif');self.scan(['skip.gif']);self.record('skip.gif')
        self.assertEqual(av.read(self.catalog),(False,('skip.gif',)))

    def test_bounded_round_robin_and_interval(self):
        self.scan([f'missing-{i}.jpg' for i in range(25)])
        with patch.object(av,'_changed',wraps=av._changed) as probe,patch.object(av,'RECHECK_INTERVAL',1),patch.object(av.time,'monotonic',side_effect=[0,0.5,1,2,3]):
            for _ in range(5):av.read(self.catalog)
            self.assertEqual(probe.call_count,32)
            self.assertEqual(len({c.args[1] for c in probe.call_args_list}),25)

    def test_runtime_query_excludes_without_catalog_writes(self):
        self.record()
        self.assertEqual(self.conn.execute(*av.filter_query('SELECT count(*) FROM pictures WHERE show=?',(1,),av.read(self.catalog))).fetchone()[0],0)
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.conn.execute('SELECT show,rotation FROM pictures').fetchone(),(1,90))

    def test_atomic_failure_preserves_runtime_and_scan(self):
        self.scan(['other.jpg']);self.record();runtime=av.runtime_path(self.catalog)
        before=(self.state.read_bytes(),runtime.read_bytes())
        with patch.object(av.os,'replace',side_effect=OSError('write failed')):
            with self.assertRaises(OSError):self.record('other.jpg')
        self.assertEqual((self.state.read_bytes(),runtime.read_bytes()),before)
        self.assertEqual(runtime.stat().st_mode & 0o777,0o600)

    def test_busy_runtime_lock_fails_without_losing_prior_observation(self):
        self.record()
        with av._runtime_lock(av.runtime_path(self.catalog)):
            with self.assertRaises(BlockingIOError):self.record('other.jpg')
        self.assertEqual(av.read(self.catalog),(False,('photo.jpg',)))

    def test_runtime_only_root_disconnect(self):
        self.record();self.photos.rename(self.root/'offline')
        self.assertEqual(av.read(self.catalog),(True,()))

    def test_path_traversal_and_invalid_signature_rejected(self):
        for path,sig in (('../outside.jpg',None),('/outside.jpg',None),('photo.jpg',[1,2])):
            with self.assertRaises(ValueError):self.record(path,sig)
        self.assertFalse(av.runtime_path(self.catalog).exists())


class DisplayHookTests(unittest.TestCase):
    def setUp(self):
        tree=ast.parse(APP.read_text())
        names={'_rememberUnavailable','_availableImageSignature','_loadPictureForDisplay'}
        nodes=[n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name in names]
        self.assertEqual({n.name for n in nodes},names)
        # Exercise the exact methods without constructing Tk or using a live catalog.
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name); self.path=str(root/'photo.jpg')
        self.av=Mock(); pkg=types.ModuleType('pictureframe');pkg.local_availability=self.av
        p=patch.dict(sys.modules,{'pictureframe':pkg});p.start();self.addCleanup(p.stop)
        self.db=Mock();self.log=Mock();self.cache=Mock()
        class DecodeError(Exception):pass
        self.image=Mock(ImageDecodeError=DecodeError);self.image._open_decoded.side_effect=DecodeError('bad pixels')
        ns=dict(os=os,logger=self.log,picturesDB5=self.db,FRAME_DB=str(root/'catalog.db'),LOCAL_DIR=str(root)+'/',image_processing=self.image,START_WEBSERVER=False,ExitStack=ExitStack,closing=closing)
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(APP),'exec'),ns)
        cls=type('FrameFixture',(),{name:ns[name] for name in names})
        self.frame=cls();self.frame._failed_images=self.cache
        self.ns=ns

    def test_missing_log_reflects_preservation(self):
        self.cache.signature.side_effect=FileNotFoundError();self.db.remove_missing_picture.return_value=False
        self.assertIsNone(self.frame._availableImageSignature(self.path,'photo.jpg'))
        self.av.record_failure.assert_called_once_with(self.ns['FRAME_DB'],self.ns['LOCAL_DIR'],'photo.jpg',None,'missing')
        self.log.info.assert_called_with('Retained missing image metadata: %s',self.path)

    def test_missing_legacy_never_calls_removal(self):
        self.cache.signature.side_effect=FileNotFoundError();self.db.remove_missing_picture.return_value=True
        self.frame._availableImageSignature(self.path,'photo.jpg')
        self.log.info.assert_called_with('Retained missing image metadata: %s',self.path)
        self.db.remove_missing_picture.assert_not_called()

    def test_decode_failure_persists_exact_signature(self):
        signature=(1,2,3,4)
        self.assertFalse(self.frame._loadPictureForDisplay({'path':'photo.jpg','rotation':0},self.path,signature))
        self.av.record_failure.assert_called_once_with(self.ns['FRAME_DB'],self.ns['LOCAL_DIR'],'photo.jpg',signature,'decode_failed')
        self.cache.add.assert_called_once_with(self.path,signature)

    def test_unreadable_and_failed_persistence_remain_nonfatal(self):
        self.cache.signature.side_effect=PermissionError();self.av.record_failure.side_effect=OSError('busy')
        self.assertIsNone(self.frame._availableImageSignature(self.path,'photo.jpg'))
        self.cache.add.assert_called_once_with(self.path,None)
        self.db.remove_missing_picture.assert_not_called()
