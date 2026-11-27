"""Regression checks for uncommon resource and transaction failures."""
import sqlite3
import threading
import unittest
from unittest.mock import Mock, patch
from test_support import load_database
from pictureframe import application_lifecycle


class ResourceErrorTests(unittest.TestCase):
    def test_rollback_failure_preserves_original_error(self):
        db = load_database()
        conn = db.Connection.__new__(db.Connection)
        conn.conn = Mock()
        original = sqlite3.IntegrityError('constraint')
        rollback = sqlite3.OperationalError('rollback failed')
        conn.conn.execute.side_effect = [None, original]
        conn.conn.rollback.side_effect = rollback
        with self.assertRaises(sqlite3.IntegrityError) as caught:
            conn.commit('insert into pictures values (1)')
        self.assertIs(caught.exception, original)
        self.assertIs(caught.exception.__cause__, rollback)
        self.assertIn('Database rollback failed: rollback failed', original.__notes__)
        conn.conn.commit.assert_not_called()

    def test_interrupted_transaction_rolls_back(self):
        db = load_database()
        conn = db.Connection.__new__(db.Connection)
        conn.conn = Mock()
        conn.conn.execute.side_effect = [None, KeyboardInterrupt()]
        with self.assertRaises(KeyboardInterrupt):
            conn.commit('select 1')
        conn.conn.rollback.assert_called_once_with()
        conn.conn.commit.assert_not_called()
        db.log_exception.assert_not_called()

    def test_import_worker_does_not_join_itself(self):
        db = load_database()
        with db._import_workers_lock:
            db._import_workers.add(threading.current_thread())
        try:
            db.join_import_workers()
        finally:
            with db._import_workers_lock:
                db._import_workers.clear()

    def test_scanner_without_xmp(self):
        db = load_database()
        with patch.object(db, 'file_to_dict', None), patch('builtins.print') as output:
            self.assertEqual(db.main(), 1)
        self.assertIn('Picture scanning unavailable', output.call_args.args[0])

    def test_server_without_pipes(self):
        process = Mock(stdin=None, stdout=None, stderr=None)
        process.poll.return_value = 0
        application_lifecycle.terminate_server(process)
        process.terminate.assert_not_called()
        process.wait.assert_not_called()
