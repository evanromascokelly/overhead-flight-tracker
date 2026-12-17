"""Weather for the e-ink idle screen.

get_weather() is what eink/app.py calls (in a background thread, every
WEATHER_INTERVAL seconds). It returns the dict eink.render.render_idle()
expects, already in the configured UNITS:

    {"temp": 45, "condition": "rain", "label": "Light rain",
     "high": 48, "low": 39, "location": "Seattle",
     "hourly": [{"hour": 15, "temp": 46, "condition": "cloudy"}, ...]}

temp/high/low are whole degrees; hour is the location's local hour (0-23);
the hourly strip has up to 6 entries starting at the next full hour.
condition is one of eink.icons.WEATHER_CONDITIONS: between sunset and
sunrise "sun" becomes "night" and "partly" becomes "partly_night".

Any failure raises (WeatherError, or the urllib/JSON error); the app logs it
and keeps showing the last good weather.

Providers (WEATHER_PROVIDER in config.py):

- "open-meteo" (default): https://open-meteo.com, free, no API key.
- "openweather": OpenWeather's One Call API 3.0, with OPENWEATHER_API_KEY.
  One Call 3.0 needs a (free up to 1,000 calls/day) "One Call by Call"
  subscription; a plain free key only gets the 2.5 APIs, which have no hourly
  forecast or daily high/low, so they aren't supported.

The location is LOCATION_HOME rounded to 2 decimal places (~1 km) before it's
sent; the name shown on screen is WEATHER_LOCATION.
"""

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
OPENWEATHER_URL = "https://api.openweathermap.org/data/3.0/onecall"
TIMEOUT = 10  # seconds
USER_AGENT = "eink-flight-tracker/1.0 (weather)"
HOURS = 6  # length of the hourly strip


class WeatherError(Exception):
    """The provider's response couldn't be used."""


# --- conditions -----------------------------------------------------------------

# WMO weather interpretation codes (as used by Open-Meteo) ->
# (icon condition, day label, night label or None for the same)
WMO_CODES = {
    0: ("sun", "Sunny", "Clear"),
    1: ("partly", "Mostly sunny", "Mostly clear"),
    2: ("partly", "Sunny intervals", "Partly cloudy"),
    3: ("cloudy", "Overcast", None),
    45: ("fog", "Fog", None),
    48: ("fog", "Freezing fog", None),
    51: ("rain", "Light drizzle", None),
    53: ("rain", "Drizzle", None),
    55: ("rain", "Heavy drizzle", None),
    56: ("rain", "Freezing drizzle", None),
    57: ("rain", "Freezing drizzle", None),
    61: ("rain", "Light rain", None),
    63: ("rain", "Rain", None),
    65: ("rain", "Heavy rain", None),
    66: ("rain", "Freezing rain", None),
    67: ("rain", "Freezing rain", None),
    71: ("snow", "Light snow", None),
    73: ("snow", "Snow", None),
    75: ("snow", "Heavy snow", None),
    77: ("snow", "Snow grains", None),
    80: ("rain", "Light showers", None),
    81: ("rain", "Showers", None),
    82: ("rain", "Heavy showers", None),
    85: ("snow", "Snow showers", None),
    86: ("snow", "Heavy snow showers", None),
    95: ("thunder", "Thunderstorms", None),
    96: ("thunder", "Thunder and hail", None),
    99: ("thunder", "Thunder and hail", None),
}

NIGHT_ICONS = {"sun": "night", "partly": "partly_night"}


def _condition(entry, day):
    """(condition, label) for a WMO_CODES-style entry, by day or night."""
    condition, label, night_label = entry
    if day:
        return condition, label
    return NIGHT_ICONS.get(condition, condition), night_label or label


def wmo_condition(code, day=True):
    """(icon condition, short label) for a WMO weather code."""
    entry = WMO_CODES.get(int(code)) if code is not None else None
    if entry is None:
        return "cloudy", ""
    return _condition(entry, day)


def openweather_condition(code, day=True):
    """(icon condition, short label) for an OpenWeather condition id
    (https://openweathermap.org/weather-conditions)."""
    code = int(code)
    specific = {
        300: "Light drizzle", 301: "Drizzle", 302: "Heavy drizzle",
        500: "Light rain", 501: "Rain", 502: "Heavy rain", 503: "Heavy rain",
        504: "Heavy rain", 511: "Freezing rain", 520: "Light showers",
        521: "Showers", 522: "Heavy showers", 531: "Showers",
        600: "Light snow", 601: "Snow", 602: "Heavy snow", 611: "Sleet",
        612: "Sleet", 613: "Sleet", 615: "Rain and snow", 616: "Rain and snow",
        620: "Snow showers", 621: "Snow showers", 622: "Heavy snow showers",
        701: "Mist", 711: "Smoke", 721: "Haze", 731: "Dust", 741: "Fog",
        751: "Sand", 761: "Dust", 762: "Ash", 771: "Squalls", 781: "Tornado",
    }
    if code == 800:
        entry = WMO_CODES[0]
    elif code == 801:
        entry = WMO_CODES[1]
    elif code == 802:
        entry = WMO_CODES[2]
    elif code == 803:
        entry = ("cloudy", "Mostly cloudy", None)
    elif code == 804:
        entry = WMO_CODES[3]
    elif 200 <= code < 300:
        entry = ("thunder", "Thunderstorms", None)
    elif 300 <= code < 400:
        entry = ("rain", specific.get(code, "Drizzle"), None)
    elif 500 <= code < 600:
        entry = ("rain", specific.get(code, "Rain"), None)
    elif 600 <= code < 700:
        entry = ("snow", specific.get(code, "Snow"), None)
    elif 700 <= code < 800:
        entry = ("fog", specific.get(code, "Fog"), None)
    else:
        return "cloudy", ""
    return _condition(entry, day)


# --- requests -------------------------------------------------------------------


def _round_coords(lat, lon):
    lat, lon = float(lat), float(lon)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"not a latitude/longitude: {lat}, {lon}")
    # (+ 0.0 turns a rounded -0.0 into 0.0)
    return f"{round(lat, 2) + 0.0:.2f}", f"{round(lon, 2) + 0.0:.2f}"


def _get_json(url):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def open_meteo_url(lat, lon, units="imperial"):
    lat, lon = _round_coords(lat, lon)
    query = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,weather_code,is_day",
        "hourly": "temperature_2m,weather_code,is_day",
        "daily": "temperature_2m_max,temperature_2m_min,sunrise,sunset",
        "timezone": "auto",
        "forecast_days": 2,
        "temperature_unit": "fahrenheit" if units == "imperial" else "celsius",
    }
    return f"{OPEN_METEO_URL}?{urlencode(query, safe=',')}"


def openweather_url(lat, lon, api_key, units="imperial"):
    lat, lon = _round_coords(lat, lon)
    query = {
        "lat": lat,
        "lon": lon,
        "exclude": "minutely,alerts",
        "units": "imperial" if units == "imperial" else "metric",
        "appid": api_key,
    }
    return f"{OPENWEATHER_URL}?{urlencode(query, safe=',')}"


# --- parsing --------------------------------------------------------------------


def _whole(value):
    if value is None:
        raise WeatherError("missing temperature")
    return round(float(value))


def _local_now(now, offset_seconds):
    """The location's local wall-clock time (naive) for aware UTC `now`. The
    device's own time zone doesn't matter, only that its clock is right."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return (now.astimezone(timezone.utc) + timedelta(seconds=offset_seconds)).replace(tzinfo=None)


def _next_hour(local_now):
    return local_now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def parse_open_meteo(data, location="", now=None):
    """render_idle's weather dict from an Open-Meteo /v1/forecast response
    (requested as open_meteo_url() does). now: aware datetime, default now."""
    try:
        local_now = _local_now(now, data.get("utc_offset_seconds", 0))
        current, hourly, daily = data["current"], data["hourly"], data["daily"]

        # Sunrise/sunset per local date, for hours without is_day.
        sun = {}
        for date, rise, set_ in zip(daily["time"], daily.get("sunrise") or [],
                                    daily.get("sunset") or []):
            if rise and set_:
                sun[date] = (datetime.fromisoformat(rise), datetime.fromisoformat(set_))

        def is_day(flag, when):
            if flag is not None:
                return bool(flag)
            rise_set = sun.get(when.date().isoformat())
            return rise_set is None or rise_set[0] <= when < rise_set[1]

        condition, label = wmo_condition(
            current.get("weather_code"), is_day(current.get("is_day"), local_now))

        today = local_now.date().isoformat()
        day = daily["time"].index(today) if today in daily["time"] else 0

        start = _next_hour(local_now)
        flags = hourly.get("is_day") or [None] * len(hourly["time"])
        strip = []
        for when, temp, code, flag in zip(hourly["time"], hourly["temperature_2m"],
                                          hourly["weather_code"], flags):
            when = datetime.fromisoformat(when)
            if when < start or temp is None:
                continue
            strip.append({
                "hour": when.hour,
                "temp": round(temp),
                "condition": wmo_condition(code, is_day(flag, when))[0],
            })
            if len(strip) == HOURS:
                break

        return {
            "temp": _whole(current.get("temperature_2m")),
            "condition": condition,
            "label": label,
            "high": _whole(daily["temperature_2m_max"][day]),
            "low": _whole(daily["temperature_2m_min"][day]),
            "location": location,
            "hourly": strip,
        }
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise WeatherError(f"unexpected Open-Meteo response: {type(e).__name__}: {e}") from e


def parse_openweather(data, location="", now=None):
    """render_idle's weather dict from a One Call 3.0 response."""
    try:
        offset = data.get("timezone_offset", 0)
        local_now = _local_now(now, offset)
        current, daily = data["current"], data["daily"]

        def condition_of(entry):
            weather = entry["weather"][0]
            return openweather_condition(weather["id"], not weather.get("icon", "").endswith("n"))

        condition, label = condition_of(current)

        def local(dt):
            return datetime.fromtimestamp(dt, timezone.utc).replace(tzinfo=None) + timedelta(
                seconds=offset)

        today = next((d for d in daily if local(d["dt"]).date() == local_now.date()), daily[0])

        start = _next_hour(local_now)
        strip = []
        for hour in data.get("hourly") or []:
            when = local(hour["dt"])
            if when < start or hour.get("temp") is None:
                continue
            strip.append({"hour": when.hour, "temp": round(hour["temp"]),
                          "condition": condition_of(hour)[0]})
            if len(strip) == HOURS:
                break

        return {
            "temp": _whole(current.get("temp")),
            "condition": condition,
            "label": label,
            "high": _whole(today["temp"]["max"]),
            "low": _whole(today["temp"]["min"]),
            "location": location,
            "hourly": strip,
        }
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise WeatherError(f"unexpected OpenWeather response: {type(e).__name__}: {e}") from e


# --- entry points ---------------------------------------------------------------


def fetch_weather(lat, lon, units="imperial", location="", provider="open-meteo",
                  api_key=None, now=None):
    """Fetch and parse the forecast for lat/lon (rounded before sending)."""
    if provider == "open-meteo":
        return parse_open_meteo(_get_json(open_meteo_url(lat, lon, units)), location, now)
    if provider == "openweather":
        if not api_key:
            raise WeatherError("WEATHER_PROVIDER is 'openweather' but OPENWEATHER_API_KEY is not set")
        return parse_openweather(_get_json(openweather_url(lat, lon, api_key, units)),
                                 location, now)
    raise WeatherError(f"unknown WEATHER_PROVIDER {provider!r} (use 'open-meteo' or 'openweather')")


def get_weather():
    """Weather for LOCATION_HOME in UNITS, from WEATHER_PROVIDER (settings)."""
    from eink import settings

    lat, lon = settings.LOCATION_HOME[0], settings.LOCATION_HOME[1]
    return fetch_weather(
        lat, lon,
        units=settings.UNITS,
        location=settings.WEATHER_LOCATION,
        provider=settings.WEATHER_PROVIDER,
        api_key=settings.OPENWEATHER_API_KEY,
    )
