import unittest
from unittest.mock import patch
from pictureframe import push_notifications as notifications


class NotificationTests(unittest.TestCase):
    def tearDown(self):
        notifications.configure([])

    @patch('pictureframe.push_notifications.importlib.import_module')
    def test_enabled_by_default(self, load):
        notifications.configure([])
        self.assertIs(notifications.push_message('test', app_token='example'),
                      load.return_value.pushMessage.return_value)
        load.assert_called_once_with('pushover')
        load.return_value.pushMessage.assert_called_once_with('test', app_token='example', exit_too_many_duplicates=False)

    @patch('pictureframe.push_notifications.importlib.import_module')
    def test_disabled(self, load):
        for flag in ('--nopushover', '-nopushover', 'nopushover'):
            with self.subTest(flag=flag):
                notifications.configure([flag])
                self.assertIsNone(notifications.push_message('test'))
        load.assert_not_called()

    @patch('pictureframe.push_notifications.importlib.import_module')
    def test_explicit_duplicate_options(self, load):
        send = load.return_value.pushMessage
        notifications.push_message('test', exit_too_many_duplicates=True)
        send.assert_called_once_with('test', exit_too_many_duplicates=True)
        send.reset_mock()
        args = ('test', 'app', 'user', 'title', True)
        notifications.push_message(*args)
        send.assert_called_once_with(*args)

    @patch('pictureframe.push_notifications.importlib.import_module')
    def test_import_failures(self, load):
        for error in (ImportError(), OSError(), AttributeError()):
            load.side_effect = error
            self.assertIsNone(notifications.push_message('test'))
        for error in (SystemExit(213), ValueError('private detail')):
            load.side_effect = error
            with self.assertLogs(notifications.__name__, 'WARNING') as logs:
                self.assertIsNone(notifications.push_message('test'))
            self.assertEqual(logs.output, [
                'WARNING:pictureframe.push_notifications:Unable to initialize Pushover notifications'])

    @patch('pictureframe.push_notifications.importlib.import_module')
    def test_send_failures(self, load):
        for error in (SystemExit(123), SystemExit(213), SystemExit(255),
                      OSError('private detail'), ValueError('private detail')):
            load.return_value.pushMessage.side_effect = error
            with self.assertLogs(notifications.__name__, 'WARNING') as logs:
                self.assertIsNone(notifications.push_message('test'))
            self.assertEqual(logs.output, [
                'WARNING:pictureframe.push_notifications:Unable to send Pushover notification'])

    @patch('pictureframe.push_notifications.importlib.import_module')
    def test_keyboard_interrupt(self, load):
        load.return_value.pushMessage.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            notifications.push_message('test')
        load.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            notifications.push_message('test')
