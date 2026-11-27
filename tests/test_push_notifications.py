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
        load.return_value.pushMessage.assert_called_once_with('test', app_token='example')

    @patch('pictureframe.push_notifications.importlib.import_module')
    def test_disabled(self, load):
        for flag in ('--nopushover', '-nopushover', 'nopushover'):
            with self.subTest(flag=flag):
                notifications.configure([flag])
                self.assertIsNone(notifications.push_message('test'))
        load.assert_not_called()
