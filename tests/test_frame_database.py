import datetime
import sqlite3
from contextlib import nullcontext
import unittest
from unittest.mock import Mock, MagicMock, patch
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
        module = load_database()
        with patch.object(module, 'Connection', db):
            for method, field, value in [('update_rotation', 'rotation', 90), ('update_show', 'show', False), ('update_last_shown_ts', 'lastShownTS', None)]:
                with self.subTest(method=method):
                    self.assertEqual(getattr(module, method)('db', 7, value), {'id': 7})
                    conn.execute.assert_called_with(f'update pictures set {field} = ? where id = ?;', (value, 7))
                    conn.fetchone.assert_called_with('select * from pictures where id = ?;', (7,))
            conn.fetchone.return_value = None
            self.assertIsNone(module.update_show('db', 7, True))

    def test_failed_select_closes_cursor(self):
        cursor = Mock()
        cursor.execute.side_effect = sqlite3.OperationalError('bad query')
        db = load_database()
        obj = db.Connection.__new__(db.Connection)
        obj.conn = Mock()
        obj.conn.cursor.return_value = cursor
        obj._read_busy_timeout = lambda _limit: nullcontext()
        with self.assertRaises(sqlite3.OperationalError):
            db.Connection.select(obj, 'bad query')
        cursor.close.assert_called_once_with()
