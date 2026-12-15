"""Local availability, actual scanner entry hook, and isolated SQL checks."""
import ast
from contextlib import nullcontext, closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock
from PIL import Image
from test_scanner_connection_reuse import ROOT, SOURCE, load_file
from test_scanner_history import ScannerHistoryTests as HistoryFixture
setup_fixture = HistoryFixture.setUp
fixture_methods = {name: getattr(HistoryFixture, name) for name in ("add_photo", "versions", "history", "snapshot")}
del HistoryFixture

HERE = Path(__file__).resolve().parent
MODULE = Path(os.environ.get("DB8B4_MODULE", HERE / "local_availability.py"))
if not MODULE.is_file():
    MODULE = ROOT / 'pictureframe/local_availability.py'
av = load_file('local_availability_test', MODULE)


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='availability-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.photos = self.root / 'photos'
        self.photos.mkdir()
        self.catalog = self.root / 'catalog.db'
        self.conn = sqlite3.connect(self.catalog)
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript('CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT UNIQUE,show INTEGER,width INTEGER,height INTEGER,dimensions_file_stamp TEXT,lastShownTS TEXT,text_only INTEGER,text_scan_stamp TEXT); CREATE TABLE text_keeps(path TEXT PRIMARY KEY);')
        self.state = self.root / 'private' / 'snapshot.json'
        self.addCleanup(patch.stopall)
        patch.object(av, 'state_path', return_value=self.state).start()
        for i, name in enumerate(('valid.jpg', 'missing.jpg', 'bad.jpg', 'skip.gif', 'hidden.jpg', "quoted'path.jpg"),1):
            self.conn.execute('INSERT INTO pictures(id,path,show,lastShownTS) VALUES (?,?,?,?)', (i,name,int(name!='hidden.jpg'),f'2026-01-0{i}'))
        self.conn.commit()
        for name in ('valid.jpg','hidden.jpg',"quoted'path.jpg",'skip.gif'):
            with Image.new('RGB',(7,5)) as image:
                image.save(self.photos/name)
        (self.photos/'bad.jpg').write_bytes(b'not an image')

    @staticmethod
    def dimensions(path):
        try:
            with Image.open(path) as image:
                return image.size
        except OSError:
            return None

    def collect(self):
        return av.collect(self.catalog,self.photos,self.conn.execute('SELECT * FROM pictures').fetchall(),self.dimensions)

    def refresh(self):
        value=self.collect();av.publish(self.catalog,value);return value

    def query(self,sql,params=()):
        return self.conn.execute(*av.filter_query(sql,params,av.read(self.catalog))).fetchall()

    def test_collect_missing_invalid_and_excluded(self):
        self.assertEqual(self.collect()['unavailable'],{'missing.jpg':'unavailable','bad.jpg':'invalid_header','skip.gif':'excluded_format'})
        self.assertEqual(self.conn.execute('SELECT count(*) FROM pictures').fetchone()[0],6)
        self.assertFalse(self.conn.in_transaction)

    def test_published_private_and_bound_paths(self):
        self.refresh()
        self.assertEqual(self.state.stat().st_mode & 0o777,0o600)
        self.assertEqual(self.state.parent.stat().st_mode & 0o777,0o700)
        self.assertEqual([r[0] for r in self.query('SELECT path FROM pictures WHERE show=? ORDER BY id',(1,))],['valid.jpg',"quoted'path.jpg"])
        self.assertEqual(self.query('SELECT count(*) FROM pictures WHERE show=0')[0][0],1)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM pictures').fetchone()[0],6)

    def test_restore_missing_on_next_scan(self):
        self.refresh()
        with Image.new('RGB',(5,6)) as image:
            image.save(self.photos/'missing.jpg')
        self.refresh()
        self.assertEqual(self.query('SELECT count(*) FROM pictures WHERE show=1')[0][0],3)

    def test_root_disconnect_excludes_all(self):
        self.refresh(); self.photos.rename(self.root/'offline')
        self.assertEqual(av.read(self.catalog),(True,()))
        self.assertEqual(self.query('SELECT count(*) FROM pictures')[0][0],0)
        with self.assertRaises(OSError): self.collect()
        self.assertTrue(self.state.exists())

    def test_replaced_root_excludes_all(self):
        self.refresh();self.photos.rename(self.root/'old');self.photos.mkdir()
        self.assertEqual(av.read(self.catalog),(True,()))

    def test_corrupt_state_unknown_not_delete(self):
        self.refresh(); self.state.write_text('{broken')
        self.assertEqual(av.read(self.catalog),(False,()))
        self.assertEqual(self.query('SELECT count(*) FROM pictures')[0][0],6)

    def test_stale_catalog_identity_ignored(self):
        value=self.collect();value['catalog_id']=[0,0];av.publish(self.catalog,value)
        self.assertEqual(av.read(self.catalog),(False,()))

    def test_private_state_rejects_symlink_and_world_readable(self):
        self.refresh();self.state.chmod(0o644)
        self.assertEqual(av.read(self.catalog),(False,()))
        self.state.unlink();self.state.symlink_to(self.catalog)
        self.assertEqual(av.read(self.catalog),(False,()))

    def test_cached_valid_header_not_reopened(self):
        info=(self.photos/'valid.jpg').stat()
        row=dict(path='valid.jpg',width=7,height=5,dimensions_file_stamp=f'{info.st_mtime_ns}:{info.st_ctime_ns}:{info.st_size}')
        reader=Mock(side_effect=AssertionError('unexpected header read'))
        self.assertFalse(av.collect(self.catalog,self.photos,[row],reader)['unavailable'])
        reader.assert_not_called()

    def test_large_exclusion_one_bound_parameter(self):
        paths=tuple('missing'+str(i) for i in range(40000))+("quoted'path.jpg",)
        sql, params=av.filter_query('SELECT path FROM pictures WHERE show=?',(1,),(False,paths))
        self.assertEqual(len(params),2)
        self.assertNotIn("quoted'path.jpg",sql)
        self.assertEqual(len(self.conn.execute(sql,params).fetchall()),4)

    def test_history_limit_and_correlated_text_filter(self):
        self.refresh()
        sql='SELECT count(*) FROM (SELECT path FROM pictures WHERE lastShownTS IS NOT NULL ORDER BY lastShownTS DESC LIMIT 2) WHERE path NOT IN (?)'
        self.assertEqual(self.query(sql,('hidden.jpg',))[0][0],1)
        self.conn.execute("UPDATE pictures SET text_only=1,text_scan_stamp='x',dimensions_file_stamp='x' WHERE path='valid.jpg'")
        self.conn.execute("INSERT INTO text_keeps VALUES ('valid.jpg')")
        sql='SELECT count(*) FROM pictures WHERE show=1 AND NOT (text_only IS 1 AND text_scan_stamp IS NOT NULL AND text_scan_stamp IS dimensions_file_stamp AND NOT EXISTS (SELECT 1 FROM text_keeps WHERE text_keeps.path=pictures.path))'
        self.assertEqual(self.query(sql)[0][0],2)

    def test_atomic_publish_failure_retains_prior(self):
        self.refresh();before=self.state.read_bytes()
        with patch.object(av.os,'replace',side_effect=OSError('failure')):
            with self.assertRaises(OSError):av.publish(self.catalog,self.collect())
        self.assertEqual(self.state.read_bytes(),before)
        self.assertEqual(list(self.state.parent.iterdir()),[self.state])


class ScannerAvailabilityTests(unittest.TestCase):
    locals().update(fixture_methods)
    def setUp(self):
        setup_fixture(self)
        import sys
        pkg=sys.modules['pictureframe'];pkg.local_availability=av
        self.ns.update(_is_rclone_transfer=lambda _:False,read_photo_dimensions=lambda _:None)
        nodes=[n for n in self.tree.body if getattr(n,'name','')=='_publish_scan_availability']
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(SOURCE),'exec'),self.ns)
        self.state=self.root/'state'/'snapshot.json'
        p=patch.object(av,'state_path',return_value=self.state);p.start();self.addCleanup(p.stop)

    def test_scanner_publishes_legacy_and_sync_catalog(self):
        self.add_photo()
        publish=self.ns['_publish_scan_availability']
        publish(str(self.photo_root),lambda:nullcontext(self.db))
        self.assertEqual(av.read(self.path),(False,('photo.jpg',)))
        self.versions()
        before=self.snapshot()
        publish(str(self.photo_root),lambda:nullcontext(self.db))
        self.assertEqual(av.read(self.path),(False,('photo.jpg',)))
        self.assertEqual(self.snapshot(),before)

    def test_production_query_routes_and_scan_order(self):
        nodes={n.name:n for n in self.tree.body if isinstance(n,ast.FunctionDef)}
        for name in ('_select_eligible_pictures','get_shown_index','get_num_displayed','get_num_new_past_days','prior','next','home','end'):
            self.assertTrue(any(isinstance(n,ast.Name) and n.id in ('_available_fetchall','_available_fetchone') for n in ast.walk(nodes[name])),name)
        self.assertEqual(sum(isinstance(n,ast.Name) and n.id=='_availability_query' for n in ast.walk(nodes['choose_older_than'])),2)
        self.assertNotIn('_available_fetchone',ast.unparse(nodes['get_by_id']))
        scan=ast.unparse(nodes['_scan_catalog'])
        self.assertLess(scan.index('_finish_scan('),scan.index('_publish_scan_availability('))
