"""Exercise negative admission comparisons and bounded import retry exits."""
import sqlite3
import unittest
from unittest.mock import Mock, patch
from test_camera_catalog_import import ImportFenceTests as Fixture
from pictureframe import photo_scanner
setup_fixture = Fixture.setUp
seed_fixture = Fixture.seed
queue_fixture = Fixture.queue
rows_fixture = Fixture.rows
del Fixture

class QualificationTests(unittest.TestCase):
    seed = seed_fixture
    queue = queue_fixture
    rows = rows_fixture
    def setUp(self):
        setup_fixture(self)

    def test_unrelated_camera_entries_do_not_block(self):
        self.seed('CameraUploads/2025/2025-01/unrelated.jpg')
        self.cat.execute('INSERT INTO text_keeps(path) VALUES (?)', ('CameraUploads/unrelated.jpg',))
        self.cat.conn.execute('BEGIN IMMEDIATE')
        try:
            self.assertTrue(photo_scanner.camera_insert_allowed(self.cat.conn, self.dst))
        finally:
            self.cat.conn.rollback()

    def test_deferred_without_logger(self):
        self.queue([self.src]); original = self.inbox.read_bytes()
        self.mod.logger = None
        self.assertFalse(self.mod._merge_camera_fenced_once(self.cat, [(self.src,)], []))
        self.assertFalse(self.cat.conn.in_transaction)
        self.assertEqual(self.inbox.read_bytes(), original)

    def test_rollback_failure_detected(self):
        real = self.cat.conn
        class BrokenRollback:
            @property
            def in_transaction(self): return real.in_transaction
            def execute(self, *args): return real.execute(*args)
            def __enter__(self): return self
            def __exit__(self, *args): return False
        wrapper = Mock(conn=BrokenRollback())
        with patch.object(self.mod, '_local_import_path', side_effect=lambda db, p:p):
            try:
                with self.assertRaisesRegex(RuntimeError, 'failed to roll back'):
                    self.mod._merge_camera_fenced_once(wrapper, [(self.src,)], [])
                self.assertTrue(real.in_transaction)
            finally:
                real.rollback()
        self.assertEqual(self.rows(), [])

    def test_last_worker_attempt_raises(self):
        with patch.object(self.mod, '_gui_catalog_context', return_value=False), patch.object(self.mod, '_merge_camera_fenced_once', side_effect=sqlite3.OperationalError('database is locked')) as attempt, patch.object(self.mod.time, 'sleep') as sleep:
            with self.assertRaises(sqlite3.OperationalError): self.mod._merge_camera_fenced(self.cat, [], [])
        self.assertEqual(attempt.call_count, 60)
        self.assertEqual(sleep.call_count, 59)

    def test_gui_does_not_retry(self):
        with patch.object(self.mod, '_gui_catalog_context', return_value=True), patch.object(self.mod, '_merge_camera_fenced_once', side_effect=sqlite3.OperationalError('database is locked')) as attempt, patch.object(self.mod.time, 'sleep') as sleep:
            with self.assertRaises(sqlite3.OperationalError): self.mod._merge_camera_fenced(self.cat, [], [])
        attempt.assert_called_once(); sleep.assert_not_called()

if __name__ == '__main__': unittest.main()
