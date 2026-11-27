import unittest
from unittest.mock import Mock, patch
from pictureframe import optional_hardware as hardware, push_notifications


class OptionalHardwareTests(unittest.TestCase):
    def test_missing_backend(self):
        with patch.object(hardware.importlib, 'import_module', side_effect=ImportError):
            self.assertEqual(hardware.load_optional('missing', 'a', 'b'), (None, None))
        self.assertFalse(hardware.create_sensor(None, None).valid)
        self.assertIsNone(hardware.noop(1))

    def test_sensor_initialization_failure(self):
        self.assertFalse(hardware.create_sensor(Mock(side_effect=OSError), None).valid)

    def test_missing_notification(self):
        push_notifications.configure([])
        with patch.object(push_notifications.importlib, 'import_module', side_effect=ImportError):
            self.assertIsNone(push_notifications.push_message('test'))
