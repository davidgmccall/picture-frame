"""Weather polling and recovery without network, GUI or system commands."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from test_support import make_display


class WeatherPollTests(unittest.TestCase):
    def setUp(self):
        self.m, self.d = make_display()
        m, d = self.m, self.d
        d.showTime = True
        d.weatherRebootCount = m.WEATHER_REBOOT_LIMIT = 2
        d.firstCheckWebServer = True
        m.ICON_DIR = '/icons/'
        m.settings.update(WEATHER_API_KEY='test-key', WEATHER_LATITUDE=12.5,
                          WEATHER_LONGITUDE=-45.6, WEATHER_UNITS='metric')
        m.LOG_FILE = '/fake/log'
        d.threadQuit = False
        d.imageThreadEvent = Mock()
        d.imageThreadEvent.is_set.return_value = False
        d.job = None
        d.animate = False
        d.imageNameFrame = False
        d.lastWeatherGet = None
        d.forecastIconBytes = d.forecastIcon = None
        d.restartTS = None
        d.animationDuration = 20
        d.root = Mock()
        d.processQueue = Mock()
        d.getBrightness = Mock(return_value=.5)
        d.checkWebServer = Mock()
        d.reboot = Mock()

    def test_weather_refresh(self):
        m, d = self.m, self.d
        weather = SimpleNamespace(outside_temp=50, min_temp=40, max_temp=60,
                                  description='clear', sunrise=1, sunset=2, icon='01d')
        with patch.object(m.time, 'time', return_value=1000) as clock, \
             patch.object(m.weather_service, 'fetch_weather', return_value=weather) as fetch, \
             patch.object(m.weather_service, 'fetch_icon', return_value=b'png') as icon, \
             patch.object(m.weather_service, 'save_icon') as save, \
             patch.object(m.Image, 'open') as op, patch.object(m.ImageEnhance, 'Brightness'), \
             patch.object(m.ImageTk, 'PhotoImage') as photo:
            payloads = []
            op.side_effect = lambda source: payloads.append(source.getvalue()) or op.return_value
            d.weatherRebootCount = 0
            d.poll()
            self.assertEqual(d.weatherRebootCount, 2)
            self.assertEqual((d.outsideTemp, d.minTemp, d.maxTemp, d.forecast, d.sunrise, d.sunset), (50,40,60,'clear',1,2))
            self.assertIs(d.forecastIcon, photo.return_value)
            self.assertEqual(d.forecastIconBytes, b'png')
            self.assertEqual(payloads, [b'png'])
            self.assertTrue(op.call_args.args[0].closed)
            save.assert_called_once_with('/icons/01d.png', b'png')
            d.checkWebServer.assert_not_called()
            clock.return_value = 1900
            d.poll()
            fetch.assert_called_once_with(api_key='test-key', latitude=12.5,
                                          longitude=-45.6, units='metric')
            clock.return_value = 1901
            d.poll()
            self.assertEqual(fetch.call_count, 2)
            d.checkWebServer.assert_called_once()
            self.assertEqual(d.lastWeatherGet, 1901)
            photo.assert_called_once()
            icon.return_value = b'changed'
            clock.return_value = 2802
            d.poll()
            self.assertEqual(photo.call_count, 2)
            self.assertEqual(d.forecastIconBytes, b'changed')
            d.forecastIcon = None
            clock.return_value = 3703
            d.poll()
            self.assertEqual(photo.call_count, 3)
        m.logException.assert_not_called()

    def test_weather_failure_reboot(self):
        m, d = self.m, self.d
        with patch.object(m.time, 'time', return_value=1000), \
             patch.object(m.weather_service, 'fetch_weather', side_effect=OSError('offline')), \
             patch.object(m.push_notifications, 'push_message', side_effect=OSError('notification')) as push:
            for remaining in (1, 0, -1):
                d.lastWeatherGet = None
                d.poll()
                self.assertEqual(d.weatherRebootCount, remaining)
                if remaining >= 0:
                    d.reboot.assert_not_called()
            push.assert_called_once()
            m.logger.warning.assert_any_call("Unable to send weather failure notification")
            d.reboot.assert_called_once()
        self.assertEqual(m.logException.call_count, 3)
        self.assertFalse(m.logException.call_args.kwargs["pushOver"])

    def test_disabled_weather(self):
        m, d = self.m, self.d
        d.showTime = False
        with patch.object(m.time, "time", return_value=2000), patch.object(m.weather_service, "fetch_weather") as fetch:
            for previous in (None, 0):
                d.lastWeatherGet = previous
                d.poll()
                self.assertEqual(d.lastWeatherGet, previous)
            fetch.assert_not_called()
        m.logException.assert_not_called()

    def test_webserver_recovery(self):
        m, d = self.m, self.d
        m.START_WEBSERVER = False
        d.webServerProcessRestartCount = 2
        with patch.object(m.web_server, 'server_healthy') as healthy, \
             patch.object(m.Display, 'writeToWebServer') as write, \
             patch.object(m.push_notifications, 'push_message') as push:
            d.checkWebServerFunc()
            healthy.assert_not_called()
            m.START_WEBSERVER = True
            healthy.return_value = True
            d.checkWebServerFunc()
            self.assertEqual(d.webServerProcessRestartCount, 0)
            healthy.return_value = False
            d.checkWebServerFunc()
            write.assert_called_once_with("restart\n")
            write.return_value = False
            healthy.side_effect = OSError('offline')
            for count in range(2, 5):
                d.checkWebServerFunc()
                self.assertEqual(d.webServerProcessRestartCount, count)
            self.assertEqual(write.call_count, 4)
            write.assert_called_with('restart\n')
            d.checkWebServerFunc()
            push.assert_called_once()
            d.reboot.assert_called_once()

    def test_idle_restart(self):
        m, d = self.m, self.d
        d.showTime = False
        m.WAIT_SECS = 10
        m.picturesDB5 = Mock(is_in_review=Mock(return_value=True), is_in_text_review=Mock(return_value=False))
        d.restartTS = 100
        d.openImage = Mock(return_value=True)
        d.paint, d.setAnimation, d.reviewDoNotShowImages, d.setMenu = (Mock() for _ in range(4))
        with patch.object(m.time, 'time', return_value=111):
            d.poll()
        d.paint.assert_called_once()
        d.setAnimation.assert_called_once_with(True)
        d.reviewDoNotShowImages.assert_called_once()
        d.setMenu.assert_called_once_with(False)
        m.logException.assert_not_called()

    def test_inactivity_while_already_animating(self):
        m, d = self.m, self.d
        m.WAIT_SECS = 10
        d.restartTS = 100
        d.animate = True
        d.openImage = Mock()
        d.paint, d.setAnimation, d.reviewDoNotShowImages, d.setMenu = (Mock() for _ in range(4))
        m.picturesDB5.is_in_review.return_value = False
        d._resumeAfterInactivity(111)
        d.openImage.assert_not_called()
        d.paint.assert_not_called()
        d.setAnimation.assert_not_called()
        d.reviewDoNotShowImages.assert_not_called()
        d.setMenu.assert_called_once_with(False)
