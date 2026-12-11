"""Availability cache correctness and realistic-size timing."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import statistics
import tempfile
import time
import unittest
from unittest.mock import patch
from pictureframe import local_availability as av

class AvailabilityCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='availability-cache-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.catalog = self.root / 'catalog.db'
        self.catalog.touch()
        self.photos = self.root / 'photos'
        self.photos.mkdir()
        self.state = self.root / 'private' / 'scan.json'
        p = patch.object(av, 'state_path', return_value=self.state)
        p.start(); self.addCleanup(p.stop)
        self.clear(); self.addCleanup(self.clear)

    @staticmethod
    def clear():
        av._snapshot_cache.clear()
        av._recovery_cache.clear()
        av._encoded_paths.cache_clear()

    def publish(self, paths):
        av.publish(self.catalog, dict(version=1, catalog=str(self.catalog.resolve()),
            catalog_id=av.identity(self.catalog), root=str(self.photos),
            root_id=av.identity(self.photos), unavailable=dict.fromkeys(paths,'unavailable'),
            signatures=dict.fromkeys(paths)))

    def test_unchanged_inventory_reuses_parse_sort_and_encode(self):
        self.publish(['a.jpg','b.jpg'])
        with patch.object(av.json,'loads',wraps=av.json.loads) as loads, patch.object(av.json,'dumps',wraps=av.json.dumps) as dumps:
            first=av.read(self.catalog)
            sql1=av.filter_query('SELECT count(*) FROM pictures',(),first)
            for _ in range(10):
                second=av.read(self.catalog)
                self.assertIs(first[1],second[1])
                sql2=av.filter_query('SELECT count(*) FROM pictures',(),second)
                self.assertIs(sql1[1][0],sql2[1][0])
            self.assertEqual(loads.call_count,1)
            self.assertEqual(dumps.call_count,1)

    def test_atomic_replacement_and_inplace_damage_invalidate(self):
        self.publish(['old.jpg']);self.assertEqual(av.read(self.catalog),(False,('old.jpg',)))
        self.publish(['new.jpg']);self.assertEqual(av.read(self.catalog),(False,('new.jpg',)))
        self.state.write_text('{broken')
        self.assertEqual(av.read(self.catalog),(False,()))
        self.publish(['again.jpg']);self.assertEqual(av.read(self.catalog),(False,('again.jpg',)))

    def test_warm_cache_permission_symlink_and_catalog_identity_checks(self):
        self.publish(['a.jpg']);av.read(self.catalog)
        self.state.chmod(0o644);self.assertEqual(av.read(self.catalog),(False,()))
        self.state.chmod(0o600);self.assertEqual(av.read(self.catalog),(False,('a.jpg',)))
        moved=self.state.with_suffix('.old');self.state.rename(moved);self.state.symlink_to(moved)
        self.assertEqual(av.read(self.catalog),(False,()))
        self.state.unlink();moved.rename(self.state)
        self.catalog.rename(self.catalog.with_suffix('.old'));self.catalog.touch()
        self.assertEqual(av.read(self.catalog),(False,()))

    def test_root_disconnect_and_recovery_after_warm_cache(self):
        self.publish(['a.jpg']);av.read(self.catalog)
        self.photos.rename(self.root/'offline');self.assertEqual(av.read(self.catalog),(True,()))
        (self.root/'offline').rename(self.photos);self.assertEqual(av.read(self.catalog),(False,('a.jpg',)))
        (self.photos/'a.jpg').write_bytes(b'returned')
        with patch.object(av,'RECHECK_INTERVAL',0):
            self.assertEqual(av.read(self.catalog),(False,()))

    def test_failed_runtime_publish_never_mutates_cached_snapshot(self):
        av.record_failure(self.catalog,self.photos,'a.jpg',None,'missing')
        self.assertEqual(av.read(self.catalog),(False,('a.jpg',)))
        with patch.object(av,'_publish_private',side_effect=OSError('simulated')):
            with self.assertRaises(OSError):av.record_failure(self.catalog,self.photos,'b.jpg',None,'missing')
        self.assertEqual(av.read(self.catalog),(False,('a.jpg',)))
        av.record_failure(self.catalog,self.photos,'b.jpg',None,'missing')
        self.assertEqual(av.read(self.catalog),(False,('a.jpg','b.jpg')))

    def test_concurrent_readers_reuse_cache(self):
        self.publish(['a.jpg','b.jpg'])
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:av.read(self.catalog),range(32)))
        self.assertTrue(all(r==(False,('a.jpg','b.jpg')) for r in results))
        self.assertTrue(all(r[1] is results[0][1] for r in results))

    def test_deeply_nested_malformed_json_is_nonfatal(self):
        self.publish(['a.jpg']);av.read(self.catalog)
        self.state.write_text('['*2000+'0'+']'*2000)
        self.assertEqual(av.read(self.catalog),(False,()))

    def test_large_inventory_cold_and_warm_queries(self):
        n=46000;available=128
        paths=[f'p{i:05}.jpg' for i in range(n)]
        self.publish(paths[available:])
        with closing(sqlite3.connect(self.catalog)) as db:
            db.execute('CREATE TABLE pictures(path TEXT NOT NULL UNIQUE, show INTEGER NOT NULL)')
            db.executemany('INSERT INTO pictures VALUES (?,1)',((p,) for p in paths));db.commit()
            sql='SELECT count(*) FROM pictures WHERE show=1'
            def measure():
                start=time.perf_counter()
                query=av.filter_query(sql,(),av.read(self.catalog))
                prepared=time.perf_counter()
                self.assertEqual(db.execute(*query).fetchone()[0],available)
                end=time.perf_counter()
                return ((prepared-start)*1000,(end-start)*1000)
            cold=[]
            for _ in range(3):self.clear();cold.append(measure())
            warm=[measure() for _ in range(12)]
            print('DB8c.2 large inventory: cold preparation median %.3f ms, warm preparation median %.3f ms; cold total median %.3f ms, warm total median %.3f ms, warm max %.3f ms' % (
                statistics.median(t[0] for t in cold),statistics.median(t[0] for t in warm),statistics.median(t[1] for t in cold),statistics.median(t[1] for t in warm),max(t[1] for t in warm)),flush=True)
            self.assertEqual(db.execute('SELECT count(*) FROM pictures').fetchone()[0],n)
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_scan_unstable_root_and_photo(self):
        row = dict(path='a.jpg', width=None, height=None, dimensions_file_stamp=None)
        file = self.photos / 'a.jpg'
        file.touch()
        result = av.collect(self.catalog, self.photos, [row], lambda _: (1, 1))
        self.assertEqual(result['unavailable'], {'a.jpg': 'not_regular_or_empty'})
        self.assertIn('a.jpg', result['signatures'])
        file.write_bytes(b'old')
        def changed(filename):
            Path(filename).write_bytes(b'new content')
            return (1, 1)
        self.assertEqual(av.collect(self.catalog, self.photos, [row], changed)['unavailable'],
                         {'a.jpg': 'changed_during_check'})
        with self.assertRaisesRegex(OSError, 'Photo root unavailable'):
            av.collect(self.catalog, file, [], lambda _: (1, 1))
        def replace_catalog(_):
            self.catalog.rename(self.root / 'old.db')
            self.catalog.touch()
            return (1, 1)
        with self.assertRaisesRegex(OSError, 'changed during availability scan'):
            av.collect(self.catalog, self.photos, [row], replace_catalog)

    def test_private_state_size_and_permissions(self):
        self.publish(['a.jpg'])
        original = self.state.read_bytes()
        with patch.object(av, 'MAX_BYTES', 1):
            self.assertEqual(av.read(self.catalog), (False, ()))
            with self.assertRaisesRegex(ValueError, 'size limit'):
                self.publish(['b.jpg'])
        self.state.parent.chmod(0o755)
        with self.assertRaisesRegex(OSError, 'not private'):
            self.publish(['b.jpg'])
        with self.assertRaisesRegex(OSError, 'not private'):
            av.record_failure(self.catalog, self.photos, 'b.jpg', None, 'missing')
        self.state.parent.chmod(0o700)
        self.assertEqual(self.state.read_bytes(), original)
        lock = av.runtime_path(self.catalog).with_suffix('.lock')
        lock.touch(mode=0o644)
        lock.chmod(0o644)
        with self.assertRaisesRegex(OSError, 'lock is not private'):
            av.record_failure(self.catalog, self.photos, 'b.jpg', None, 'missing')

    def test_malformed_private_snapshot_fields(self):
        import json
        self.publish(['a.jpg'])
        original = json.loads(self.state.read_text())
        for field, value in [('version', 2), ('catalog', 'wrong'), ('catalog_id', [0, 0]),
                             ('unavailable', []), ('unavailable', {'a.jpg': 7}),
                             ('root', 7), ('root', 'relative'), ('root_id', {}),
                             ('root_id', [1]), ('root_id', [True, 1]),
                             ('signatures', []), ('signatures', {'a.jpg': 1}),
                             ('signatures', {'a.jpg': [1, 2, 3]}),
                             ('signatures', {'a.jpg': [1, 2, 3, False]})]:
            with self.subTest(field=field, value=value):
                av.publish(self.catalog, dict(original, **{field: value}))
                self.assertEqual(av.read(self.catalog), (False, ()))
        av.publish(self.catalog, original)
        self.assertEqual(av.read(self.catalog), (False, ('a.jpg',)))

    def test_runtime_rejects_invalid_input_and_duplicate_is_noop(self):
        for path in ('', '../outside', '/outside', 'bad\x00path', None):
            with self.subTest(path=path), self.assertRaises(ValueError):
                av.record_failure(self.catalog, self.photos, path, None, 'missing')
        with self.assertRaisesRegex(ValueError, 'reason'):
            av.record_failure(self.catalog, self.photos, 'a.jpg', None, 'unknown')
        av.record_failure(self.catalog, self.photos, 'a.jpg', None, 'missing')
        with patch.object(av, '_publish_private') as publish:
            av.record_failure(self.catalog, self.photos, 'a.jpg', None, 'missing')
            publish.assert_not_called()
        self.assertFalse(av._changed(self.photos, '../outside', None))
        self.assertFalse(av._changed(self.photos, 'missing.jpg', None))

    def test_new_scan_supersedes_old_runtime_root(self):
        av.record_failure(self.catalog, self.photos, 'a.jpg', None, 'missing')
        old = self.photos
        self.photos = self.root / 'other'
        self.photos.mkdir()
        self.publish(['b.jpg'])
        self.assertEqual(av.read(self.catalog), (False, ('b.jpg',)))
        old.rmdir()
        self.assertEqual(av.read(self.catalog), (False, ('b.jpg',)))

    def test_caches_are_bounded_across_catalogs(self):
        for n in range(10):
            self.catalog = self.root / f'catalog-{n}.db'
            self.catalog.touch()
            self.state = self.root / 'private' / f'scan-{n}.json'
            self.publish([f'{n}.jpg'])
            self.assertEqual(av.read(self.catalog), (False, (f'{n}.jpg',)))
        self.assertEqual(len(av._snapshot_cache), 4)
        self.assertEqual(len(av._recovery_cache), 8)

    def test_snapshot_read_rejects_races_and_oversized_payload(self):
        from types import SimpleNamespace
        self.publish(['a.jpg'])
        info = self.state.stat()
        attrs = dict(st_dev=info.st_dev, st_ino=info.st_ino, st_mtime_ns=info.st_mtime_ns,
                     st_ctime_ns=info.st_ctime_ns, st_size=info.st_size,
                     st_mode=info.st_mode, st_uid=info.st_uid)
        with patch.object(av.os, 'fstat', side_effect=[SimpleNamespace(**attrs),
                SimpleNamespace(**dict(attrs, st_size=info.st_size + 1))]):
            self.assertEqual(av._private_snapshot(self.catalog, self.state), (None, None))
        # Model growth that was not reported by either fstat call.
        small = SimpleNamespace(**dict(attrs, st_size=1))
        with patch.object(av.os, 'fstat', return_value=small), patch.object(av, 'MAX_BYTES', 2):
            self.assertEqual(av._private_snapshot(self.catalog, self.state), (None, None))

    def test_runtime_root_identity_failure_is_nonfatal(self):
        snapshot = {'root': str(self.photos), 'root_id': av.identity(self.photos)}
        with patch.object(av, 'identity', side_effect=OSError('unavailable')):
            self.assertFalse(av._root_current(snapshot))

    def test_catalog_replacement_during_failure_recording(self):
        actual = av.identity
        calls = []
        def identity(path):
            calls.append(path)
            value = actual(path)
            if len(calls) == 4:
                value[1] += 1
            return value
        with patch.object(av, 'identity', side_effect=identity):
            with self.assertRaisesRegex(OSError, 'changed during failure recording'):
                av.record_failure(self.catalog, self.photos, 'a.jpg', None, 'missing')
        self.assertFalse(av.runtime_path(self.catalog).exists())

    def test_default_state_is_host_private_and_catalog_specific(self):
        # Undo the fixture's state_path replacement just for this test.
        import importlib.util
        spec = importlib.util.spec_from_file_location('availability_paths_test', av.__file__)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with patch.object(module.Path, 'home', return_value=self.root):
            first = module.state_path(self.catalog)
            second = module.state_path(self.root / 'other.db')
        self.assertEqual(first.parent, self.root / '.local/state/picture-frame/availability')
        self.assertNotEqual(first, second)
        self.assertEqual(len(first.stem), 64)
