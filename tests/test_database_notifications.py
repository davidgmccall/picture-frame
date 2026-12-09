"""Exercise DB3 notification policy without contacting external services."""
import os
import sqlite3
import unittest
from unittest.mock import Mock, patch
from test_support import load_database
from pictureframe import diagnostics, push_notifications


def locked(code=sqlite3.SQLITE_BUSY):
    error = sqlite3.OperationalError('database is locked')
    error.sqlite_errorcode = code
    return error


class DatabaseNotificationTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'PICTURE_FRAME_DB_NOTIFY_COOLDOWN': '300'})
        env.start()
        self.addCleanup(env.stop)
        self.db = load_database(mock_exceptions=False)
        self.db.logger = Mock()
        sender = patch.object(push_notifications, 'push_message')
        self.push = sender.start()
        self.addCleanup(sender.stop)
        clock = patch.object(diagnostics.time, 'monotonic', return_value=10)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def test_nested_exception_keeps_local_logs(self):
        error = ValueError('unexpected error')
        try:
            try:
                raise error
            except ValueError as caught:
                self.db.log_exception(caught)
                raise
        except ValueError as caught:
            self.db.log_exception(caught)
        self.assertEqual(self.push.call_count, 1)
        self.assertEqual(self.db.logger.exception.call_count, 2)

    def test_locks_share_key_across_tracebacks_and_codes(self):
        for code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_BUSY | 256):
            try:
                raise locked(code)
            except sqlite3.OperationalError as caught:
                self.db.log_exception(caught, additional=f'context {code}')
        self.assertEqual(self.push.call_count, 1)
        self.assertEqual(self.db.logger.exception.call_count, 3)
        self.assertIn('database is locked', self.push.call_args.args[0])
        self.assertEqual(self.db._exception_reporter.notifications.keys(), {'catalog-lock'})

    def test_new_lock_after_cooldown(self):
        self.db.log_exception(locked())
        self.clock.return_value = 309
        self.db.log_exception(locked())
        self.assertEqual(self.push.call_count, 1)
        self.clock.return_value = 310
        self.db.log_exception(locked())
        self.assertEqual(self.push.call_count, 2)

    def test_different_failures_are_not_hidden_by_lock(self):
        self.db.log_exception(locked())
        self.db.log_exception(sqlite3.OperationalError('no such table'))
        self.db.log_exception(ValueError('invalid data'))
        self.assertEqual(self.push.call_count, 3)
        self.assertEqual(self.db.logger.exception.call_count, 3)

    def test_disabled_notification_logs_and_does_not_consume_cooldown(self):
        self.db.log_exception(locked(), push_over=False)
        self.push.assert_not_called()
        self.db.logger.exception.assert_called_once()
        self.db.log_exception(locked())
        self.push.assert_called_once()

    def test_gui_polling_still_owns_lock_reporting(self):
        token = self.db.display_handles_catalog_locks.set(True)
        try:
            self.db.log_exception(locked())
            self.push.assert_not_called()
            self.db.logger.exception.assert_not_called()
            self.db.log_exception(ValueError('unrelated'))
            self.push.assert_called_once()
        finally:
            self.db.display_handles_catalog_locks.reset(token)

    def test_failed_send_does_not_consume_window(self):
        self.push.side_effect = [OSError('offline'), None]
        self.db.log_exception(locked())
        self.assertFalse(self.db._exception_reporter.notifications)
        self.db.log_exception(locked())
        self.db.log_exception(locked())
        self.assertEqual(self.push.call_count, 2)
        self.db.logger.exception.assert_any_call('Unable to send exception notification')

    def test_cooldown_configuration(self):
        for value, expected in [('0', 0), ('45', 45), ('86400', 86400), ('oops', 300), ('-1', 300), ('86401', 300)]:
            with self.subTest(value=value), patch.dict(os.environ, {'PICTURE_FRAME_DB_NOTIFY_COOLDOWN': value}):
                self.assertEqual(self.db._database_notification_interval(), expected)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(self.db._database_notification_interval(), 300)

    def test_existing_reporter_behavior_and_options(self):
        reporter = diagnostics.ExceptionReporter(deduplicate=True, repeat_interval=300)
        for error in [ValueError('a'), ValueError('a'), ValueError('b')]:
            reporter.report(error, logger=self.db.logger, hostname='host', filename='frame.py', app_token='test')
        self.assertEqual(self.push.call_count, 2)
        self.assertEqual(self.push.call_args.kwargs, {'app_token': 'test'})
        self.db.log_exception(locked())
        self.assertNotIn('notification_key', self.push.call_args.kwargs)

    def test_nopushover_switch_still_prevents_backend_import(self):
        # Restore the real wrapper just for this check; the backend import is mocked.
        # The outer mock remains installed; use the original captured at import.
        with patch.object(push_notifications.importlib, 'import_module') as backend:
            original_enabled = push_notifications._enabled
            try:
                push_notifications.configure(['--nopushover'])
                ORIGINAL_PUSH('test')
                backend.assert_not_called()
            finally:
                push_notifications._enabled = original_enabled


ORIGINAL_PUSH = push_notifications.push_message
