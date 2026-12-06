"""Environmental controls without hardware or Tk windows."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from test_support import make_display


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        m, d = self.m, self.d
        m.lux_temp = Mock(valid=True)
        m.LUX_NIGHT, m.LUX_EVENING = 10, 50
        for name, value in [('DAY', 1), ('EVENING', .6), ('NIGHT', .2)]:
            setattr(m, 'BRIGHTNESS_'+name, value)
            setattr(m, 'TEXT_COLOR_'+name, name)
            setattr(m, 'BORDER_COLOR_'+name, name+'border')
        d.forecastIconBytes = None
        d.showTime = False
        d.animate = True
        d.sunset = SimpleNamespace(tm_hour=18, tm_min=30)
        d.brightnessNight = (22, 6)
        d.lastBrightness = d.lastTextColor = d.lastBorderColor = None
        d.brightnessExceptionCount = 0

    def test_lux_thresholds(self):
        m, d = self.m, self.d
        for lux, expected, color in [(0,.2,'NIGHT'),(10,.2,'NIGHT'),(11,.6,'EVENING'),(50,.6,'EVENING'),(51,1,'DAY')]:
            with self.subTest(lux=lux):
                m.lux_temp.get_lux.return_value = lux
                self.assertEqual(d.getBrightness(), expected)
                self.assertEqual(d.lastTextColor, color)
                self.assertEqual(d.lastBorderColor, color+'border')
                m.add_lux.assert_called_with(lux)

    def test_clock_fallback(self):
        m, d = self.m, self.d
        m.lux_temp.valid = False
        with patch.object(m, 'datetime') as clock:
            for hour, minute, expected in [(6,0,.2),(7,0,1),(18,29,1),(18,30,.6),(19,0,.6),(22,0,.2)]:
                clock.now.return_value = datetime(2026,1,1,hour,minute)
                self.assertEqual(d.getBrightness(), expected)
            d.animate = False
            self.assertEqual(d.getBrightness(), 1)
            d.animate = True
            d.sunset = None
            self.assertEqual(d.getBrightness(), 1)

    def test_clock_policy_all_minutes_and_alternative_ranges(self):
        m, d = self.m, self.d
        m.lux_temp.valid = False
        for start, end, sunset_hour, sunset_minute in [
                (22, 6, 18, 30), (18, 6, 18, 30), (6, 22, 18, 30),
                (12, 12, 0, 0), (24, 0, 23, 59)]:
            d.brightnessNight = (start, end)
            d.sunset = SimpleNamespace(tm_hour=sunset_hour, tm_min=sunset_minute)
            with patch.object(m, 'datetime') as clock:
                for hour in range(24):
                    for minute in range(60):
                        clock.now.return_value = datetime(2026, 1, 1, hour, minute)
                        expected = (.2, 'NIGHT', 'NIGHTborder') if hour >= start or hour <= end else (
                            (.6, 'EVENING', 'EVENINGborder') if (hour, minute) >= (sunset_hour, sunset_minute)
                            else (1, 'DAY', 'DAYborder'))
                        self.assertEqual(d.getBrightness(), expected[0])
                        self.assertEqual((d.lastTextColor, d.lastBorderColor), expected[1:])
        m.lux_temp.get_lux.assert_not_called()
        m.add_lux.assert_not_called()

    def test_ambient_policy_boundaries_and_sampling_order(self):
        m, d = self.m, self.d
        events = []
        m.lux_temp.get_lux.side_effect = lambda: events.append('sample') or lux
        m.add_lux.side_effect = lambda value: events.append(('record', value))
        with patch.object(m, 'datetime') as clock:
            for night, evening in [(10, 50), (10, 10), (50, 10)]:
                m.LUX_NIGHT, m.LUX_EVENING = night, evening
                for lux in [-float('inf'), -1, 9.99, 10, 10.01, 49.99, 50, 50.01, float('inf'), float('nan')]:
                    events.clear()
                    expected = (.2, 'NIGHT') if lux <= night else ((.6, 'EVENING') if lux <= evening else (1, 'DAY'))
                    self.assertEqual(d.getBrightness(), expected[0])
                    self.assertEqual((d.lastTextColor, d.lastBorderColor), (expected[1], expected[1]+'border'))
                    self.assertEqual(events, ['sample', ('record', lux)])
            clock.now.assert_not_called()
            m.add_lux.side_effect = OSError('recording failed')
            self.assertEqual(d.getBrightness(), 1)
            self.assertEqual(d.brightnessExceptionCount, 1)
            clock.now.assert_not_called()

    def test_sensor_precedence_and_failure_do_not_use_clock(self):
        m, d = self.m, self.d
        d.animate = False
        d.sunset = None
        m.lux_temp.get_lux.return_value = 5
        with patch.object(m, 'datetime') as clock:
            self.assertEqual(d.getBrightness(), .2)
            m.lux_temp.get_lux.side_effect = OSError('sensor')
            self.assertEqual(d.getBrightness(), 1)
            self.assertEqual((d.lastTextColor, d.lastBorderColor), ('DAY', 'DAYborder'))
            self.assertEqual(d.brightnessExceptionCount, 1)
            m.lux_temp.get_lux.side_effect = None
            self.assertEqual(d.getBrightness(), .2)
            self.assertEqual(d.brightnessExceptionCount, 1)
            clock.now.assert_not_called()

    def test_brightness_widget_refresh_and_failure_state(self):
        m, d = self.m, self.d
        m.lux_temp.get_lux.return_value = 5
        with patch.object(d, '_updateBrightnessWidgets') as update:
            self.assertEqual(d.getBrightness(), .2)
            update.assert_not_called()
            d.showTime = True
            self.assertEqual(d.getBrightness(), .2)
            update.assert_not_called()
            m.TEXT_COLOR_NIGHT = 'new text'
            self.assertEqual(d.getBrightness(), .2)
            update.assert_called_once_with(.2, 'new text', 'NIGHTborder')
            update.reset_mock()
            m.BORDER_COLOR_NIGHT = 'new border'
            self.assertEqual(d.getBrightness(), .2)
            update.assert_called_once_with(.2, 'new text', 'new border')
            update.reset_mock()
            d.animate = False
            update.side_effect = RuntimeError('widget')
            self.assertEqual(d.getBrightness(), 1)
            update.assert_called_once_with(.2, 'new text', 'new border')
            self.assertEqual((d.lastTextColor, d.lastBorderColor), ('DAY', 'DAYborder'))
            self.assertEqual(d.brightnessExceptionCount, 1)
            m.logException.assert_not_called()

    def test_solar_icon_override_and_bundled_defaults(self):
        m, d = self.m, self.d
        with TemporaryDirectory() as directory, patch.object(m, 'ICON_DIR', directory):
            for name in ('sunrise-6.gif', 'sunset-6.gif'):
                bundled = Path(d._solarIconPath(name))
                self.assertEqual(bundled.parent.name, 'assets')
                with m.Image.open(bundled) as icon:
                    self.assertEqual(icon.size, (24, 24))
                    icon.verify()
                override = Path(directory) / name
                override.write_bytes(bundled.read_bytes())
                self.assertEqual(Path(d._solarIconPath(name)), override)

    def test_recolor_and_icons(self):
        m, d = self.m, self.d
        d.showTime = True
        m.ICON_DIR = '/fake/'
        m.lux_temp.get_lux.return_value = 5
        d.sunriseLabel, d.sunsetLabel, d.forecastLabelIcon = {}, {}, {}
        d.testLabel, d.testFrame = Mock(), Mock()
        # Brightness updates discover these attributes via vars(self), including absent widgets.
        d.emptyLabel = d.emptyFrame = None
        d.forecastIconBytes = b"png"
        with patch.object(m.Image, 'open') as op, patch.object(m.ImageEnhance, 'Brightness'), patch.object(m.ImageTk, 'PhotoImage'):
            payloads = []
            op.side_effect = lambda source: (payloads.append(source.getvalue()) if hasattr(source, "getvalue") else None) or op.return_value
            self.assertEqual(d.getBrightness(), .2)
            self.assertEqual(op.call_count, 3)
            self.assertEqual(payloads, [b"png"])
            self.assertTrue(op.call_args.args[0].closed)
            d.testLabel.config.assert_called_with(foreground='NIGHT')
            d.testFrame.config.assert_called_with(highlightbackground='NIGHTborder', highlightcolor='NIGHTborder')
            self.assertIn('image', d.forecastLabelIcon)
            d.getBrightness()
            self.assertEqual(op.call_count, 3)
            d.animate = False
            d.forecastIconBytes = None
            d.testLabel.config.side_effect = ValueError('label')
            d.testFrame.config.side_effect = ValueError('frame')
            d.getBrightness()
            self.assertEqual(op.call_count, 5)
            self.assertGreaterEqual(m.logException.call_count, 2)

    def test_brightness_widget_order_and_error_isolation(self):
        m, d = self.m, self.d
        d.sunsetLabel, d.sunriseLabel = MagicMock(), MagicMock()
        calls = []
        error = ValueError('first widget configuration')

        def configure(**options):
            calls.append(options)
            if 'foreground' in options:
                raise error

        d.dualLabelFrame = Mock()
        d.dualLabelFrame.config.side_effect = configure
        d.absentLabel = None
        d.laterFrame = Mock()
        d.laterFrame.config.side_effect = lambda **options: calls.append(options)
        d.unrelated = Mock()
        with patch.object(m, 'ICON_DIR', '/fake/'), patch.object(d, '_brightnessIcon', return_value=object()):
            d._updateBrightnessWidgets(.2, 'text', 'border')
        self.assertEqual(calls, [
            {'foreground': 'text'},
            {'highlightbackground': 'border', 'highlightcolor': 'border'},
            {'highlightbackground': 'border', 'highlightcolor': 'border'},
        ])
        m.logException.assert_called_once_with(error, 'attr=dualLabelFrame')
        d.unrelated.config.assert_not_called()

    def test_brightness_failure(self):
        m, d = self.m, self.d
        m.lux_temp.get_lux.side_effect = OSError('sensor')
        for _ in range(3):
            self.assertEqual(d.getBrightness(), 1)
        m.logException.assert_not_called()
        self.assertEqual(d.getBrightness(), 1)
        m.logException.assert_called_once()
        self.assertEqual(d.brightnessExceptionCount, 4)

    def test_temperature_sampling_and_recovery(self):
        m, d = self.m, self.d
        d.lastInsideTemp = 0
        d.insideTempFloat = -1
        d.insideTempLabel = {}
        d.insideTempExceptionCount = 0
        with patch.object(m.time, 'time', return_value=100) as clock:
            m.lux_temp.get_temperature_fahrenheit.return_value = 70
            d.setInsideTemp()
            self.assertEqual(d.insideTempLabel['text'], '70.0°')
            d.setInsideTemp()
            m.lux_temp.get_temperature_fahrenheit.assert_called_once()
            clock.return_value = 161
            m.lux_temp.get_temperature_fahrenheit.return_value = 74
            d.setInsideTemp()
            self.assertEqual(d.insideTempFloat, 72)
            m.add_temp.assert_called_with(72)
            clock.return_value = 222
            m.lux_temp.get_temperature_fahrenheit.side_effect = OSError('sensor')
            for _ in range(4):
                d.setInsideTemp()
            m.logException.assert_called_once()
            self.assertEqual(d.insideTempExceptionCount, 4)
            m.lux_temp.get_temperature_fahrenheit.side_effect = None
            d.setInsideTemp()
            self.assertEqual(d.insideTempExceptionCount, 0)
            m.lux_temp.valid = False
            clock.return_value = 300
            d.setInsideTemp()
            self.assertEqual(d.lastInsideTemp, 222)
