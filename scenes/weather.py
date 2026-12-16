import urllib.request
import time
import json
from functools import lru_cache
from rgbmatrix import graphics
from utilities.animator import Animator
from setup import colours, fonts, frames
from config import WEATHER_LOCATION

# Attempt to load config data
try:
    from config import OPENWEATHER_API_KEY

except (ModuleNotFoundError, NameError, ImportError):
    # If there's no config data
    OPENWEATHER_API_KEY = None

try:
    from config import TEMPERATURE_UNITS

except (ModuleNotFoundError, NameError, ImportError):
    # If there's no config data
    TEMPERATURE_UNITS = "metric"

if TEMPERATURE_UNITS != "metric" and TEMPERATURE_UNITS != "imperial":
    TEMPERATURE_UNITS = "metric"

# Weather API
WEATHER_API_URL = "https://taps-aff.co.uk/api/"
OPENWEATHER_API_URL = "https://api.openweathermap.org/data/2.5/"
WEATHER_RETRIES = 3


# Scene Setup
TEMPERATURE_REFRESH_SECONDS = 60
TEMPERATURE_FONT = fonts.extrasmall
TEMPERATURE_FONT_HEIGHT = 5
TEMPERATURE_POSITION = (48, TEMPERATURE_FONT_HEIGHT + 1)

TEMPERATURE_COLOURS = (
    (0, colours.WHITE),
    (1, colours.BLUE_LIGHT),
    (8, colours.PINK_DARK),
    (18, colours.YELLOW),
    (30, colours.ORANGE),
)

# Cache grabbing weather data
class WeatherError(Exception):
    """Raised when weather data cannot be retrieved after all retries."""
    pass


@lru_cache()
def grab_weather(location, ttl_hash=None):
    del ttl_hash  # not used directly, just part of the cache key

    content = None
    retries = WEATHER_RETRIES

    while retries:
        try:
            request = urllib.request.Request(WEATHER_API_URL + location)
            raw_data = urllib.request.urlopen(request, timeout=3).read()
            content = json.loads(raw_data.decode("utf-8"))
            break
        except Exception as e:
            retries -= 1
    else:
        # We've ran out of retries without getting new weather data
        raise WeatherError(
            f"Failed to fetch weather data for '{location}' after {WEATHER_RETRIES} retries"
        )

    return content


def get_ttl_hash(seconds=60):
    """Return the same value withing `seconds` time period"""
    return round(time.time() / seconds)


def grab_current_temperature(location, units="metric"):
    current_temp = None

    try:
        weather = grab_weather(location, ttl_hash=get_ttl_hash())
        current_temp = weather["temp_c"]

    except WeatherError:
        grab_weather.cache_clear()

    if units == "imperial":
        current_temp = (current_temp * (9.0 / 5.0)) + 32

    return current_temp


def grab_current_temperature_openweather(location, apikey, units):
    current_temp = None
    retries = WEATHER_RETRIES

    while retries:
        try:
            request = urllib.request.Request(
                OPENWEATHER_API_URL
                + "weather?q="
                + location
                + "&appid="
                + apikey
                + "&units="
                + units
            )
            raw_data = urllib.request.urlopen(request, timeout=3).read()
            content = json.loads(raw_data.decode("utf-8"))
            current_temp = content["main"]["temp"]
            break
        except Exception as e:
            retries -= 1
    else:
        raise WeatherError(
            f"Failed to fetch current temperature for '{location}' "
            f"after {WEATHER_RETRIES} retries"
        )

    return current_temp


class WeatherScene(object):
    def __init__(self):
        super().__init__()
        self._last_temperature = None
        self._last_temperature_str = None

        # Attempt to grab the current temperature using OPENWEATHER if a key
        # is provided otherwise fallback on the taps-aff service
        self._temperature_providers = [
            *( [lambda: grab_current_temperature_openweather(
                    WEATHER_LOCATION, OPENWEATHER_API_KEY, TEMPERATURE_UNITS
                )] if OPENWEATHER_API_KEY else [] ),
            lambda: grab_current_temperature(WEATHER_LOCATION, TEMPERATURE_UNITS)
        ]

    def colour_gradient(self, colour_A, colour_B, ratio):
        return graphics.Color(
            colour_A.red + ((colour_B.red - colour_A.red) * ratio),
            colour_A.green + ((colour_B.green - colour_A.green) * ratio),
            colour_A.blue + ((colour_B.blue - colour_A.blue) * ratio),
        )

    def temperature_to_colour(self, current_temperature):
        # Set some defaults
        min_temp = TEMPERATURE_COLOURS[0][0]
        max_temp = TEMPERATURE_COLOURS[1][0]
        min_temp_colour = TEMPERATURE_COLOURS[0][1]
        max_temp_colour = TEMPERATURE_COLOURS[1][1]

        # Search to find where in the current
        # temperature lies within the
        # defined colours
        for i in range(1, len(TEMPERATURE_COLOURS) - 1):
            if current_temperature > TEMPERATURE_COLOURS[i][0]:
                min_temp = TEMPERATURE_COLOURS[i][0]
                max_temp = TEMPERATURE_COLOURS[i + 1][0]
                min_temp_colour = TEMPERATURE_COLOURS[i][1]
                max_temp_colour = TEMPERATURE_COLOURS[i + 1][1]

        if current_temperature > max_temp:
            ratio = 1
        elif current_temperature > min_temp:
            ratio = (current_temperature - min_temp) / max_temp
        else:
            ratio = 0

        temp_colour = self.colour_gradient(min_temp_colour, max_temp_colour, ratio)

        return temp_colour

    @Animator.KeyFrame.add(frames.PER_SECOND * 1)
    def temperature(self, count):

        if len(self._data):
            # Don't draw if there's plane data
            return

        if not (count % TEMPERATURE_REFRESH_SECONDS):
            self.current_temperature = None
            for temperature in self._temperature_providers:
                try:
                    self.current_temperature = temperature()
                    break
                except WeatherError:
                    continue

        if self._last_temperature_str is not None:
            # Undraw old temperature
            _ = graphics.DrawText(
                self.canvas,
                TEMPERATURE_FONT,
                TEMPERATURE_POSITION[0],
                TEMPERATURE_POSITION[1],
                colours.BLACK,
                self._last_temperature_str,
            )

        if self.current_temperature:
            temp_str = f"{round(self.current_temperature)}°".rjust(4, " ")

            temp_colour = self.temperature_to_colour(self.current_temperature)

            # Draw temperature
            _ = graphics.DrawText(
                self.canvas,
                TEMPERATURE_FONT,
                TEMPERATURE_POSITION[0],
                TEMPERATURE_POSITION[1],
                temp_colour,
                temp_str,
            )

            self._last_temperature = self.current_temperature
            self._last_temperature_str = temp_str
