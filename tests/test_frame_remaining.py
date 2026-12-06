"""Regression tests for remaining reachable helper branches."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch
from types import ModuleType

from pictureframe import image_transitions
from pictureframe import web_server
from pictureframe.configuration import load_config, ConfigurationError
from pictureframe.diagnostics import ExceptionReporter
from pictureframe.picture_messaging import send_picture
from PIL import Image


class RemainingTests(unittest.TestCase):
    def test_small_growth_keeps_original_image(self):
        d = Mock()
        d.transitionId = 1
        d.transitionSC = 1
        d.transitionSX = d.transitionSY = 1
        d.transitionImage.width.return_value = 2
        d.transitionImage.height.return_value = 2
        d.canvas.winfo_width.return_value = 100
        d.canvas.winfo_height.return_value = 100
        d.canvas.coords.return_value = (0, 0)
        original = Image.new('RGB', (30, 30))
        d.currentResizedImage.return_value = original
        with patch('pictureframe.image_transitions.ImageTk.PhotoImage') as photo:
            image_transitions.transition(d, steps=10, view_duration=20, log_exception=Mock())
        photo.assert_called_once_with(original)
        self.assertEqual(d.transitionId, 1)

    def test_notification_failure_without_logger(self):
        with patch('pictureframe.diagnostics.push_notifications.push_message', side_effect=OSError):
            ExceptionReporter().report(ValueError(), logger=None, hostname='host', filename='frame.py')

    def test_empty_web_write(self):
        stream = Mock()
        web_server.write_message(stream, '')
        web_server.write_message(None, 'message')
        stream.write.assert_not_called()
        stream.flush.assert_not_called()

    def test_config_disappearing_option(self):
        section = MagicMock()
        section.__iter__ = Mock(return_value=iter(['a']))
        section.__getitem__ = Mock(side_effect=KeyError('A'))
        parser = MagicMock()
        parser.__getitem__ = Mock(return_value=section)
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / 'frame.py'
            script.with_suffix('.ini').touch()
            with self.assertRaisesRegex(ConfigurationError, 'missing options: A'):
                load_config(script, 'host', ['A'], lambda: parser)

    def test_lazy_sdk_imports(self):
        img = ModuleType('imgbbpy')
        img.SyncClient = Mock()
        img.SyncClient.return_value.upload.return_value.url = 'https://example.test/image'
        twilio = ModuleType('twilio')
        rest = ModuleType('twilio.rest')
        rest.Client = Mock()
        rest.Client.return_value.balance.fetch.return_value.balance = '2'
        cs = ModuleType('clicksend_client')
        cs.Configuration = Mock()
        cs.ApiClient = Mock()
        cs.AccountApi = Mock()
        cs.AccountApi.return_value.account_get.return_value = repr({'data': {'balance': 1}})
        with patch.dict(sys.modules, {'imgbbpy': img, 'twilio': twilio, 'twilio.rest': rest, 'clicksend_client': cs}):
            result = send_picture('image.jpg', '123', 'title', logger=Mock(), **dict(zip(('imgbb_api_key', 'twilio_account_sid', 'twilio_auth_token', 'twilio_msg_svc_id', 'clicksend_username', 'clicksend_password'), ('key', 'sid', 'token', 'svc', 'user', 'pass'), strict=True)))
        self.assertEqual(result, '(T)')
        img.SyncClient.assert_called_once_with('key')
        rest.Client.assert_called_once_with('sid', 'token')
        rest.Client.return_value.messages.create.assert_called_once()
