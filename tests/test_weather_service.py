import json
import tempfile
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

    @patch('openweather.client.urlopen')
    def test_fetch(self, urlopen):
        urlopen.return_value.__enter__.return_value.read.return_value = json.dumps(DATA).encode()
        self.assertEqual(weather.fetch_weather(api_key='test+key', latitude=12.5, longitude=-45.6, units='metric').icon, '01d')
        urlopen.assert_called_once()
        url = urlsplit(urlopen.call_args.args[0])
        self.assertEqual(url.scheme, 'https')
        self.assertEqual(parse_qs(url.query), {'lat': ['12.5'], 'lon': ['-45.6'],
                         'exclude': ['hourly,minutely'], 'units': ['metric'], 'appid': ['test+key']})
        self.assertEqual(urlopen.call_args.kwargs, {'timeout': 10})

    @patch('openweather.client.urlopen')
    def test_icon(self, urlopen):
        urlopen.return_value.__enter__.return_value.read.return_value = b'png'
        self.assertEqual(weather.fetch_icon('01d'), b'png')
        urlopen.assert_called_once_with(weather.ICON_URL + '01d.png', timeout=10)

    def test_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'weather.png'
            weather.save_icon(path, b'png')
            self.assertEqual(path.read_bytes(), b'png')
