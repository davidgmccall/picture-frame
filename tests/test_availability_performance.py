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
