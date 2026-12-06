import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from pictureframe import optional_hardware as hardware, push_notifications


class OptionalHardwareTests(unittest.TestCase):
    def test_missing_backend(self):
        with patch.object(hardware.importlib, 'import_module', side_effect=ImportError):
            self.assertEqual(hardware.load_optional('missing', 'a', 'b'), (None, None))
        self.assertFalse(hardware.create_sensor(None, None).valid)
        self.assertIsNone(hardware.noop(1))

    def test_sensor_initialization_failure(self):
        self.assertFalse(hardware.create_sensor(Mock(side_effect=OSError), None).valid)

    def test_pi_search_path_preserves_order_and_legacy_duplicates(self):
        script = 'relative/project/picture-frame.py'
        expected = os.path.abspath(os.path.join(os.path.dirname(script), '..', 'pi'))
        original = sys.path
        with patch.object(sys, 'path', ['existing', expected]):
            hardware.append_pi_module_path(script)
            self.assertEqual(sys.path, ['existing', expected, expected])
        self.assertIs(sys.path, original)

    def test_backend_callbacks_and_factory_are_independent(self):
        lux, temp, update, factory = Mock(), Mock(), Mock(), Mock()
        for callbacks, sensor, expected in (
            ((lux, temp, update), factory, (lux, temp, update, factory)),
            ((lux, None, False), factory, (lux, hardware.noop, hardware.noop, factory)),
            ((None, None, None), factory, (hardware.noop, hardware.noop, hardware.noop, factory)),
            ((lux, temp, update), None, (lux, temp, update, None)),
        ):
            with self.subTest(callbacks=callbacks, sensor=sensor):
                with patch.object(hardware, 'load_optional', side_effect=[callbacks, (sensor,)]) as load:
                    self.assertEqual(hardware.load_environment_backend(), expected)
                self.assertEqual(load.call_args_list, [
                    call('enviro_display', 'add_lux', 'add_temp', 'update_enviro_display'),
                    call('lux_temp', 'LuxTemp')])
                factory.assert_not_called()
        result = hardware.create_sensor(factory, 'temperature-file')
        self.assertIs(result, factory.return_value)
        factory.assert_called_once_with('temperature-file')

    def test_partial_backend_is_rejected_without_disabling_sensor(self):
        factory = Mock()
        partial = SimpleNamespace(add_lux=Mock(), add_temp=Mock())
        with patch.object(hardware.importlib, 'import_module',
                          side_effect=[partial, SimpleNamespace(LuxTemp=factory)]):
            callbacks = hardware.load_environment_backend()
        self.assertEqual(callbacks, (hardware.noop, hardware.noop, hardware.noop, factory))
        factory.assert_not_called()

    def test_missing_notification(self):
        push_notifications.configure([])
        with patch.object(push_notifications.importlib, 'import_module', side_effect=ImportError):
            self.assertIsNone(push_notifications.push_message('test'))
