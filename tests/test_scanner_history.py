"""Protect synchronized catalog rows without changing the catalog schema."""
import ast
from contextlib import closing, nullcontext
import sqlite3
import sys
import unittest
from unittest.mock import patch

from test_scanner_connection_reuse import ScannerReuseTests as ReuseFixture, ROOT, SOURCE, load_file
setup_fixture = ReuseFixture.setUp
del ReuseFixture


class ScannerHistoryTests(unittest.TestCase):
    def setUp(self):
        setup_fixture(self)
        self.db = self.cls(self.path, copy=False, import_db=False)
        self.addCleanup(self.db.close)
        names = {'remove_missing_picture', '_finish_scan', '_refresh_photo_dimensions',
                 '_dimension_update', '_dimension_file_stamp'}
        nodes = [n for n in self.tree.body if getattr(n, 'name', None) in names]
        self.assertEqual({n.name for n in nodes}, names)
        self.ns.update(_catalog_access=nullcontext,
                       _catalog_connection=lambda _: nullcontext(self.db),
                       read_photo_dimensions=lambda _: None)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), 'exec'), self.ns)
        self.store = self.ns['_store_scanned_picture']
        self.photo_root = self.root / 'photos'
        self.photo_root.mkdir()
        self.old = {'doNotShow': {}, 'rotate': {}}
        self.stamp = (2026, 12, 9, '2026-12-09 00:00:00')
        self.trace = []
        self.db.conn.set_trace_callback(self.trace.append)

    def add_photo(self, path='photo.jpg'):
        self.store(self.db, path, self.stamp, ['Alice'], self.old)
        self.db.execute('UPDATE pictures SET rotation=90,rotation_mirror=1,show=0 WHERE path=?', (path,))

    def history(self):
        # Load the actual deployed wire, delivery, ordering, and consumer modules.
        package = sys.modules['pictureframe']
        for name in ('sync_messages', 'sync_delivery', 'sync_ordering', 'sync_consumer'):
            module = load_file('pictureframe.' + name, ROOT / 'pictureframe' / (name + '.py'))
            sys.modules['pictureframe.' + name] = module
            setattr(package, name, module)
        return package.sync_messages, package.sync_consumer

    def versions(self, path='photo.jpg'):
        messages, consumer = self.history()
        data = messages.new_message(sender='peer', recipient='test', catalog='catalog.db',
                                    path=path, changes={'rotation':180,'rotation_mirror':False,'show':False},
                                    logical_clock=2, event_id='11111111411141118111111111111111')
        self.assertEqual(consumer.consume_message(self.db.conn, data, recipient='test', catalog='catalog.db'), consumer.APPLIED)
        return data, consumer

    def snapshot(self):
        return {t: [tuple(r) for r in self.db.fetchall('SELECT * FROM '+t+' ORDER BY rowid')]
                for t in ('pictures','people','person','text_keeps','sync_field_versions','sync_message_receipts','sync_logical_clock')}

    def finish(self):
        self.ns['_finish_scan'](str(self.photo_root), lambda: nullcontext(self.db))

    def test_missing_synchronized_photo_retains_exact_receipts_versions_and_tags(self):
        self.add_photo()
        data, consumer = self.versions()
        self.db.execute('INSERT INTO text_keeps VALUES (?)', ('photo.jpg',))
        before = self.snapshot()
        self.finish()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(consumer.consume_message(self.db.conn, data, recipient='test', catalog='catalog.db'), consumer.DUPLICATE)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.db.conn.in_transaction)

    def test_returning_photo_preserves_saved_metadata(self):
        self.add_photo()
        self.versions()
        self.finish()
        (self.photo_root / 'photo.jpg').touch()
        self.store(self.db, 'photo.jpg', self.stamp, ['Alice'], self.old)
        self.assertEqual(tuple(self.db.fetchone('SELECT rotation,rotation_mirror,show FROM pictures')), (180,0,0))
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0],1)

    def test_gui_removal_preserves_sync_rows_without_write(self):
        self.add_photo()
        self.versions()
        before = self.snapshot()
        self.trace.clear()
        self.assertFalse(self.ns['remove_missing_picture'](self.path, 'photo.jpg'))
        self.assertFalse(any(s.upper().startswith(('BEGIN','DELETE','UPDATE','INSERT')) for s in self.trace))
        self.assertEqual(self.snapshot(), before)

    def test_legacy_gui_removal_retains_children_and_parent(self):
        self.add_photo()
        self.db.conn.execute('PRAGMA foreign_keys=ON')
        self.trace.clear()
        self.assertFalse(self.ns['remove_missing_picture'](self.path,'photo.jpg'))
        self.assertFalse(any(s.upper().startswith(('BEGIN','DELETE','UPDATE','INSERT')) for s in self.trace))
        for table in ('pictures','people'):
            self.assertEqual(self.db.fetchone('SELECT count(*) FROM '+table)[0],1)
        self.assertEqual(self.db.fetchall('PRAGMA foreign_key_check'), [])

    def test_legacy_cleanup_retains_missing_and_excluded_rows(self):
        for name in ('missing.jpg','present.jpg','animated.gif','trace.log.jpg'):
            self.add_photo(name)
        (self.photo_root / 'present.jpg').touch()
        self.db.conn.execute('PRAGMA foreign_keys=ON')
        self.finish()
        self.assertEqual({r[0] for r in self.db.fetchall('SELECT path FROM pictures')},
                         {'present.jpg','missing.jpg','animated.gif','trace.log.jpg'})
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM people')[0],4)
        self.assertEqual(self.db.fetchall('PRAGMA foreign_key_check'), [])

    def test_excluded_formats_preserve_sync_and_unversioned_rows(self):
        for name in ('photo.jpg','animated.gif','trace.log.jpg'):
            self.add_photo(name)
            (self.photo_root / name).touch()
        self.versions()
        before = self.snapshot()
        self.finish()
        self.assertEqual(self.snapshot(), before)

    def test_v1_receipt_only_catalog_is_protected(self):
        self.add_photo()
        self.db.execute('CREATE TABLE sync_message_receipts(message_id TEXT PRIMARY KEY)')
        self.db.execute("INSERT INTO sync_message_receipts VALUES ('old-receipt')")
        self.assertFalse(self.db.remove_picture_rows('photo.jpg'))
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0],1)

    def test_partial_schema_and_unknown_sync_objects_fail_closed(self):
        self.add_photo()
        self.db.execute('CREATE TABLE SYNC_future_state(x)')
        self.assertTrue(self.db.has_sync_history())
        self.assertFalse(self.db.remove_picture_rows('photo.jpg'))
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0],1)

    def test_sync_rename_does_not_move_or_delete_original(self):
        self.add_photo()
        self.versions()
        for exists in (True, False):
            with patch.object(self.ns['os'].path,'exists',return_value=exists):
                new = '2026/2026-12/photo.jpg'
                self.store(self.db, new, self.stamp, ['Bob'], self.old)
        self.assertEqual([tuple(r) for r in self.db.fetchall('SELECT path,rotation,show FROM pictures ORDER BY path')],
                         [('2026/2026-12/photo.jpg',0,1),('photo.jpg',180,0)])
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM sync_field_versions WHERE path=?',('photo.jpg',))[0],2)

    def test_legacy_rename_does_not_guess_identity(self):
        self.add_photo()
        with patch.object(self.ns['os'].path,'exists',return_value=True):
            self.store(self.db,'2026/2026-12/photo.jpg',self.stamp,['Alice'],self.old)
        self.assertEqual([tuple(r) for r in self.db.fetchall('SELECT path,rotation,show FROM pictures ORDER BY path')],
                         [('2026/2026-12/photo.jpg',0,1),('photo.jpg',90,0)])

    def test_legacy_stale_path_retains_people(self):
        self.add_photo()
        self.db.conn.execute('PRAGMA foreign_keys=ON')
        with patch.object(self.ns['os'].path,'exists',return_value=False):
            self.store(self.db,'2026/2026-12/photo.jpg',self.stamp,['Bob'],self.old)
        self.assertEqual({r[0] for r in self.db.fetchall('SELECT path FROM pictures')},
                         {'2026/2026-12/photo.jpg','photo.jpg'})
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM people')[0],2)
        self.assertEqual(self.db.fetchall('PRAGMA foreign_key_check'),[])

    def test_guard_rechecks_after_concurrent_activation(self):
        self.add_photo()
        original=self.db.has_sync_history
        def activated():
            present=original()
            if not present:
                with closing(sqlite3.connect(self.path)) as other:
                    other.execute('CREATE TABLE sync_field_versions(path TEXT)')
                    other.commit()
            return present
        with patch.object(self.db,'has_sync_history',side_effect=activated):
            self.assertFalse(self.db.remove_picture_rows('photo.jpg'))
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0],1)
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM people')[0],1)

    def test_path_resolution_does_not_read_or_write_catalog(self):
        from unittest.mock import Mock
        con = Mock()
        path = '2026/2026-12/photo.jpg'
        self.assertEqual(self.ns['_resolve_legacy_scan_path'](con, path), path)
        self.assertEqual(con.mock_calls, [])

    def test_missing_photo_root_does_not_delete(self):
        self.add_photo()
        self.photo_root.rmdir()
        with self.assertRaisesRegex(OSError,'Photo directory unavailable'):
            self.finish()
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0],1)

    def test_guarded_cleanup_atomic_rollback(self):
        self.add_photo()
        self.db.execute("CREATE TRIGGER reject_delete BEFORE DELETE ON pictures BEGIN SELECT RAISE(ABORT,'reject'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError,'reject'):
            self.db.remove_picture_rows('photo.jpg')
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0],1)
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM people')[0],1)
        self.assertFalse(self.db.conn.in_transaction)

    def test_missing_legacy_photo_preserves_metadata_and_return(self):
        self.add_photo()
        self.db.execute("UPDATE pictures SET lastShownTS='2026-12-01 00:00:00',width=10,height=20,"
                        "dimensions_file_stamp='old',text_only=0,text_scan_stamp='old',"
                        "face_scan_key='old',face_bounds='[]' WHERE path='photo.jpg'")
        self.db.execute('INSERT INTO text_keeps VALUES (?)', ('photo.jpg',))
        tables = ('pictures','people','person','text_keeps')
        def saved():
            return {t: [tuple(r) for r in self.db.fetchall('SELECT * FROM '+t+' ORDER BY rowid')]
                    for t in tables}
        before = saved()
        self.finish()
        self.assertEqual(saved(), before)
        (self.photo_root / 'photo.jpg').touch()
        self.store(self.db, 'photo.jpg', self.stamp, ['Alice'], self.old)
        self.assertEqual(saved(), before)

    def test_camera_upload_relocation_keeps_original_identity(self):
        self.add_photo('CameraUploads/photo.jpg')
        before = tuple(self.db.fetchone("SELECT * FROM pictures WHERE path='CameraUploads/photo.jpg'"))
        self.store(self.db, 'CameraUploads/2026/2026-12/photo.jpg', self.stamp, ['Bob'], self.old)
        self.finish()
        self.assertEqual(tuple(self.db.fetchone("SELECT * FROM pictures WHERE path='CameraUploads/photo.jpg'")), before)
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM pictures')[0], 2)
        self.assertEqual(self.db.fetchone('SELECT count(*) FROM people')[0], 2)


if __name__=='__main__':
    unittest.main(verbosity=2)
