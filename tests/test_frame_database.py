import datetime
import sqlite3
import threading
import unittest
from unittest.mock import Mock, MagicMock
from test_frame_navigation import load_functions
from test_support import load_database


class DatabaseTests(unittest.TestCase):
    def test_converter(self):
        ns = load_functions('picturesDB5.py', {'convert_datetime'}, {'datetime': datetime, 're': __import__('re')})
        convert = ns['convert_datetime']
        self.assertEqual(convert(b'2025-01-02 03:04:05.123'), datetime.datetime(2025, 1, 2, 3, 4, 5))
        self.assertEqual(convert(0), datetime.datetime.fromtimestamp(0))
        self.assertIsNone(convert(None))

    def test_updates(self):
        db = MagicMock()
        conn = db.return_value.__enter__.return_value
        conn.fetchone.return_value = {'id': 7}
        ns = load_functions('picturesDB5.py', {'_run_locked', '_update_picture', 'update_rotation', 'update_show', 'update_last_shown_ts'}, {'Connection': db, '_database_lock': threading.RLock(), 'log_exception': Mock()})
        for method, field, value in [('update_rotation', 'rotation', 90), ('update_show', 'show', False), ('update_last_shown_ts', 'lastShownTS', None)]:
            with self.subTest(method=method):
                self.assertEqual(ns[method]('db', 7, value), {'id': 7})
                conn.execute.assert_called_with(f'update pictures set {field} = ? where id = ?;', (value, 7))
                conn.fetchone.assert_called_with('select * from pictures where id = ?;', (7,))
        conn.fetchone.return_value = None
        self.assertIsNone(ns['update_show']('db', 7, True))

    def test_failed_select_closes_cursor(self):
        cursor = Mock()
        cursor.execute.side_effect = sqlite3.OperationalError('bad query')
        obj = Mock()
        obj.conn.cursor.return_value = cursor
        db = load_database()
        with self.assertRaises(sqlite3.OperationalError):
            db.Connection.select(obj, 'bad query')
        cursor.close.assert_called_once_with()
