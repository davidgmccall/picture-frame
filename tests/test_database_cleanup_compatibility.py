"""Exercise retained legacy cleanup and read-only availability compatibility paths."""
from contextlib import nullcontext
import unittest
from unittest.mock import Mock, patch

from test_support import load_database, temporary_root


class DatabaseCleanupCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.db = load_database()
        self.root = temporary_root(self)
        self.path = str(self.root / 'catalog.db')

    def test_explicit_excluded_format_cleanup_preserves_regular_photos(self):
        # Explicit legacy maintenance only; a normal scan must not call it.
        with self.db.Connection(self.path, copy=False, import_db=False) as conn:
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute("INSERT INTO person(id,name) VALUES (1,'Alice')")
            for number, name in enumerate(('regular.jpg', 'animated.gif', 'trace.log.jpg'), 1):
                conn.execute('INSERT INTO pictures(id,path,rotation,show) VALUES (?,?,0,1)', (number, name))
                conn.execute('INSERT INTO people(person_id,picture_id) VALUES (1,?)', (number,))
            self.assertTrue(conn.remove_picture_rows(excluded_formats=True))
            self.assertEqual([tuple(row) for row in conn.fetchall('SELECT id,path FROM pictures')], [(1, 'regular.jpg')])
            self.assertEqual([tuple(row) for row in conn.fetchall('SELECT person_id,picture_id FROM people')], [(1,1)])
            self.assertEqual(conn.fetchall('PRAGMA foreign_key_check'), [])
            self.assertFalse(conn.conn.in_transaction)

    def test_missing_picture_without_logger_never_opens_catalog(self):
        with patch.object(self.db, 'logger', None), patch.object(self.db, 'Connection') as connect:
            self.assertFalse(self.db.remove_missing_picture(self.path, 'missing.jpg'))
            connect.assert_not_called()
        self.assertFalse((self.root / 'catalog.db').exists())

    def test_legacy_remote_catalog_skips_availability_publication(self):
        from pictureframe import local_availability
        with self.db.Connection(self.path, copy=False, import_db=False) as conn:
            self.assertFalse(conn.has_sync_history())
            changes = conn.conn.total_changes
            with patch.object(self.db, '_is_rclone_transfer', return_value=True) as transfer, \
                 patch.object(local_availability, 'collect') as collect, \
                 patch.object(local_availability, 'publish') as publish, \
                 patch.object(self.db, 'logger', Mock()) as logger:
                self.assertIsNone(self.db._publish_scan_availability(self.root, lambda: nullcontext(conn)))
                transfer.assert_called_once_with(self.path)
                collect.assert_not_called()
                publish.assert_not_called()
                logger.info.assert_not_called()
            self.assertEqual(conn.conn.total_changes, changes)
            self.assertFalse(conn.conn.in_transaction)
