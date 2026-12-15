"""Offline tests of conservative classification and read-only catalog access."""
import importlib.util
import json
from pathlib import Path
from contextlib import closing
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / 'pictureframe/missing_file_audit.py'
spec = importlib.util.spec_from_file_location('missing_file_audit', MODULE)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'Pictures'
        self.dropbox = self.base / 'Dropbox'
        self.root.mkdir()
        (self.dropbox / 'Pictures/all').mkdir(parents=True)
        (self.dropbox / 'Camera Uploads').mkdir()
        (self.root / 'all').symlink_to(self.dropbox / 'Pictures/all', target_is_directory=True)
        for name in ('CameraUploads', 'Camera Uploads'):
            (self.root / name).symlink_to(self.dropbox / 'Camera Uploads', target_is_directory=True)
        self.inventories = {'Pictures': {'all/remote.jpg': ('all/remote.jpg', 10)}, 'Camera Uploads': {}}

    def classify(self, path):
        counts, records = audit.classify(self.root, self.dropbox, [(1, path, 1)], self.inventories)
        self.assertEqual(sum(counts.values()), 1)
        return records[0]['classification'] if records else 'present'

    def test_present(self):
        (self.root / 'all/photo.jpg').write_bytes(b'x')
        self.assertEqual(self.classify('all/photo.jpg'), 'present')

    def test_remote_present(self):
        self.assertEqual(self.classify('all/remote.jpg'), 'remote_present')

    def test_remote_case_variant(self):
        self.assertEqual(self.classify('all/REMOTE.jpg'), 'remote_case_variant')

    def test_absent_candidate(self):
        self.assertEqual(self.classify('all/gone.jpg'), 'remote_absent_candidate')

    def test_camera_aliases_and_move(self):
        self.inventories['Camera Uploads']['temp.jpg'] = ('temp.jpg', 2)
        for name in ('CameraUploads', 'Camera Uploads'):
            self.assertEqual(self.classify(name + '/temp.jpg'), 'remote_present')
            self.assertEqual(self.classify(name + '/remote.jpg'), 'possible_move_or_duplicate')

    def test_same_basename_not_proof(self):
        self.assertEqual(self.classify('all/old/remote.jpg'), 'possible_move_or_duplicate')

    def test_unmapped(self):
        self.assertEqual(self.classify('other/photo.jpg'), 'unmapped_missing')

    def test_missing_anchor(self):
        self.assertEqual(self.classify('pi/photo.jpg'), 'mapping_unavailable')

    def test_broken_anchor(self):
        (self.root / 'all').unlink()
        (self.root / 'all').symlink_to(self.base / 'gone')
        self.assertEqual(self.classify('all/photo.jpg'), 'unavailable')

    def test_wrong_anchor(self):
        (self.root / 'all').unlink()
        (self.root / 'all').symlink_to(self.dropbox / 'Camera Uploads')
        self.assertEqual(self.classify('all/photo.jpg'), 'mapping_unavailable')

    def test_nested_link(self):
        (self.root / 'all/escape').symlink_to(self.base)
        self.assertEqual(self.classify('all/escape/photo.jpg'), 'unsafe_link')

    def test_nested_broken_link(self):
        (self.root / 'all/escape').symlink_to(self.base / 'gone')
        self.assertEqual(self.classify('all/escape/photo.jpg'), 'unsafe_link')

    def test_nonregular(self):
        (self.root / 'all/directory').mkdir()
        self.assertEqual(self.classify('all/directory'), 'nonregular')

    def test_bad_paths(self):
        for path in ('/absolute.jpg', '../escape', 'all/../escape', 'all//x', '', 'all/./x', 'all/\\x'):
            self.assertEqual(self.classify(path), 'invalid_path')

    def test_permission_error(self):
        with patch.object(Path, 'lstat', side_effect=PermissionError('denied')):
            self.assertEqual(audit.probe(self.root, 'all/remote.jpg'), 'unavailable')

    def test_empty_pictures_inventory_rejected(self):
        self.inventories['Pictures'].clear()
        with self.assertRaises(ValueError):
            self.classify('all/gone.jpg')

    def test_incomplete_inventory_rejected(self):
        del self.inventories['Camera Uploads']
        with self.assertRaises(ValueError):
            self.classify('all/gone.jpg')

    def test_missing_root(self):
        with self.assertRaises(FileNotFoundError):
            audit.classify(self.base / 'gone', self.dropbox, [], self.inventories)

    def test_mapping_changes(self):
        original = audit.probe
        def change(root, path):
            result = original(root, path)
            (self.root / 'all').unlink()
            return result
        with patch.object(audit, 'probe', side_effect=change):
            with self.assertRaisesRegex(ValueError, 'mapping changed'):
                self.classify('all/remote.jpg')

    def test_parse_inventory(self):
        self.assertEqual(audit.parse_inventory([{'Path': 'A/B.jpg', 'Size': 5, 'IsDir': False}]), {'a/b.jpg': ('A/B.jpg', 5)})

    def test_bad_inventory(self):
        good = {'Path': 'A.jpg', 'Size': 5, 'IsDir': False}
        for bad in ({}, [dict(good, Size=-1)], [dict(good, Size=True)], [dict(good, IsDir=True)], [dict(good, Path='../x')], [good, dict(good, Path='a.JPG')]):
            with self.assertRaises(ValueError):
                audit.parse_inventory(bad)

    def test_ssh_failure_no_inventory(self):
        target = self.base / 'remote.json'
        with patch.object(subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'ssh')):
            with self.assertRaises(subprocess.CalledProcessError):
                audit.fetch_inventory('Pictures', target)
        self.assertFalse(target.exists())

    def test_catalog_read_only_and_sync_guard(self):
        db = self.base / 'catalog.db'
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute('CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT,show INTEGER)')
            conn.execute("INSERT INTO pictures VALUES(1,'all/remote.jpg',1)")
            conn.execute('CREATE TABLE sync_receipts(id INTEGER)')
        before = db.read_bytes()
        self.assertEqual(audit.catalog_snapshot(db), ([(1, 'all/remote.jpg', 1)], True))
        self.assertEqual(db.read_bytes(), before)

    def test_report_never_authorizes_deletion(self):
        db = self.base / 'catalog.db'
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute('CREATE TABLE pictures(id INTEGER PRIMARY KEY,path TEXT,show INTEGER)')
            conn.execute("INSERT INTO pictures VALUES(1,'all/gone.jpg',1)")
        before = db.read_bytes()
        with patch.object(audit, 'fetch_inventory', side_effect=lambda namespace, output: self.inventories[namespace]):
            report = audit.run_audit(self.root, self.dropbox, db, self.base / 'out')
        self.assertFalse(report['deletion_authorized'])
        self.assertFalse(report['sync_history'])
        self.assertEqual(report['counts'], {'remote_absent_candidate': 1})
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(json.loads((self.base / 'out/report.json').read_text()), report)


if __name__ == '__main__':
    unittest.main()
