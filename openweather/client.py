"""Weather retrieval and icon caching, independent of Tkinter."""
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import struct_time
from urllib.request import urlopen
from urllib.parse import urlencode

WEATHER_URL = 'https://api.openweathermap.org/data/3.0/onecall'
ICON_URL = 'https://openweathermap.org/img/w/'


@dataclass(frozen=True)
class Weather:
    outside_temp: str
    min_temp: str
    max_temp: str
    description: str
    sunrise: struct_time
    sunset: struct_time
    icon: str


def parse_weather(data):
    current = data["current"]
    daily = data["daily"][0]["temp"]
    conditions = current["weather"][0]
    return Weather(
        f'{float(current["temp"]):.1f}',
        f'{float(daily["min"]):.1f}',
        f'{float(daily["max"]):.1f}',
        conditions["description"],
        datetime.fromtimestamp(int(current["sunrise"])).timetuple(),
        datetime.fromtimestamp(int(current["sunset"])).timetuple(),
        conditions["icon"],
    )


def fetch_weather(*, api_key, latitude, longitude, units):
    query = urlencode({'lat': latitude, 'lon': longitude,
                       'exclude': 'hourly,minutely', 'units': units,
                       'appid': api_key})
    with urlopen(f'{WEATHER_URL}?{query}', timeout=10) as response:
        return parse_weather(json.loads(response.read()))


def fetch_icon(icon):
    with urlopen(ICON_URL + icon + ".png", timeout=10) as response:
        return response.read()


def save_icon(path, png):
    Path(path).write_bytes(png)
