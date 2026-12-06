import json
import tempfile
import traceback
import requests
import unittest
from datetime import datetime
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
from unittest.mock import patch
from openweather import client as weather

DATA = {'current': {'temp': 42.25, 'sunrise': 1700000000, 'sunset': 1700040000, 'weather': [{'description': 'clear sky', 'icon': '01d'}]}, 'daily': [{'temp': {'min': 30, 'max': 55.6}}]}

class WeatherTests(unittest.TestCase):
    def test_parse(self):
        result = weather.parse_weather(DATA)
        self.assertEqual((result.outside_temp, result.min_temp, result.max_temp), ('42.2', '30.0', '55.6'))
        self.assertEqual((result.description, result.icon), ('clear sky', '01d'))
        self.assertEqual(result.sunrise, datetime.fromtimestamp(1700000000).timetuple())
        self.assertEqual(result.sunset, datetime.fromtimestamp(1700040000).timetuple())

    def test_missing_data(self):
        with self.assertRaises(KeyError):
            weather.parse_weather({})

    @patch('openweather.client.requests.get')
    def test_fetch(self, get):
        get.return_value.__enter__.return_value.status_code = 200
        get.return_value.__enter__.return_value.content = json.dumps(DATA).encode()
        self.assertEqual(weather.fetch_weather(api_key='test+key', latitude=12.5, longitude=-45.6, units='metric').icon, '01d')
        get.assert_called_once()
        url = urlsplit(get.call_args.args[0])
        self.assertEqual(url.scheme, 'https')
        self.assertEqual(parse_qs(url.query), {'lat': ['12.5'], 'lon': ['-45.6'],
                         'exclude': ['hourly,minutely'], 'units': ['metric'], 'appid': ['test+key']})
        self.assertEqual(get.call_args.kwargs, {'timeout': 10, 'allow_redirects': False})

    @patch('openweather.client.requests.get')
    def test_request_failures_do_not_disclose_api_key(self, get):
        key = 'fixture+private'
        url = weather.WEATHER_URL + '?appid=fixture%2Bprivate'
        response = requests.Response()
        response.status_code = 401
        response.url = url
        response.reason = 'Unauthorized'
        for failure in (requests.ConnectionError('Failed: ' + url), None):
            get.side_effect = failure
            get.return_value.__enter__.return_value = response
            try:
                weather.fetch_weather(api_key=key, latitude=0, longitude=0, units='metric')
            except RuntimeError as exc:
                report = ''.join(traceback.format_exception(exc))
                self.assertIn('Weather request failed', report)
                self.assertNotIn('fixture%2Bprivate', report)
                self.assertNotIn('fixture+private', report)
                self.assertTrue(exc.__suppress_context__)
            else:
                self.fail('Expected sanitized request failure')

    @patch('openweather.client.requests.get')
    def test_icon(self, get):
        get.return_value.__enter__.return_value.status_code = 200
        get.return_value.__enter__.return_value.content = b'png'
        self.assertEqual(weather.fetch_icon('01d'), b'png')
        get.assert_called_once_with(weather.ICON_URL + '01d.png', timeout=10, allow_redirects=False)

    @patch('openweather.client.requests.get')
    def test_invalid_icon(self, get):
        for icon in ('../secret', '01d?x', 'https://example.org', '01x'):
            with self.assertRaises(ValueError):
                weather.fetch_icon(icon)
        get.assert_not_called()

    @patch('openweather.client.requests.get')
    def test_redirects_rejected(self, get):
        get.return_value.__enter__.return_value.status_code = 302
        with self.assertRaises(ValueError):
            weather.fetch_weather(api_key='test', latitude=0, longitude=0, units='metric')
        with self.assertRaises(ValueError):
            weather.fetch_icon('01d')

    def test_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'weather.png'
            weather.save_icon(path, b'png')
            self.assertEqual(path.read_bytes(), b'png')
