"""Every setting the e-ink tracker reads, with its default, in one place.

Override any of them in config.py (git-ignored) in the repo root, e.g.

    LAYOUT = "hero"
    UNITS = "metric"
    BIRTHDAYS = {"Alex": "March 14"}

A setting missing from config.py (or no config.py at all) keeps the default
below. Modules read settings from here rather than from config directly.
"""

from utilities.flight_common import zone_box

_MISSING = object()


def _setting(name, default):
    try:
        config = __import__("config")
    except ImportError:
        return default
    value = getattr(config, name, _MISSING)
    return default if value is _MISSING else value


# --- display ------------------------------------------------------------------

LAYOUT = _setting("LAYOUT", "list")  # flights screen: "list" (equal rows) or "hero"
LOGO_STYLE = _setting("LOGO_STYLE", "icon")  # airline marks: "icon" or "wordmark"
UNITS = _setting("UNITS", "imperial")  # "imperial" (ft, mi, °F) or "metric" (ft, km, °C)
CLOCK_24H = _setting("CLOCK_24H", False)  # "18:12" instead of "6:12 PM"
DATE_DAY_FIRST = _setting("DATE_DAY_FIRST", False)  # "16 December 2026"
# Per-airline icon tweaks, merged over eink/icon_overrides.py's table, e.g.
# {"CAL": {"threshold": 140}, "AAL": {"tile": True}, "QXE": {"alias": "ASA"}}
ICON_OVERRIDES = _setting("ICON_OVERRIDES", {})
ICON_RETRY_HOURS = _setting("ICON_RETRY_HOURS", 6)  # retry a failed icon download after this

# --- birthdays (see eink/birthdays.py for the date formats) -------------------

BIRTHDAYS = _setting("BIRTHDAYS", {})  # {"Alex": "March 14", ...}
BIRTHDAY_BANNER_SECONDS = _setting("BIRTHDAY_BANNER_SECONDS", 20)

# --- panel and refresh policy (see eink/refresh.py) ---------------------------

EPD_VERSION = _setting("EPD_VERSION", "V2")  # "V2", or "V2_old" for pre-Sept-2023 panels
FULL_REFRESH_EVERY = _setting("FULL_REFRESH_EVERY", 10)  # partial refreshes between full ones
FULL_REFRESH_INTERVAL = _setting("FULL_REFRESH_INTERVAL", 3600)  # s; a full refresh at least this often
FAST_REFRESH_FLIGHTS = _setting("FAST_REFRESH_FLIGHTS", False)  # fast instead of full on the flights screen

# --- flight data ----------------------------------------------------------------

# The home point flights are sorted by distance from (never sent anywhere),
# and the area searched (only this box is sent to FlightRadar24). ZONE_HOME
# is given as four corners or as a size in miles around a centre or from a
# top-left corner (see zone_box); it's turned into corners here. The default
# is a 10 x 10 mi box centred on LOCATION_HOME.
LOCATION_HOME = _setting("LOCATION_HOME", [47.6062, -122.3321, 0])  # lat, lon, (unused)
ZONE_HOME = zone_box(_setting("ZONE_HOME", {"width_mi": 10, "height_mi": 10}), LOCATION_HOME)
MIN_ALTITUDE = _setting("MIN_ALTITUDE", 100)  # feet
MAX_ALTITUDE = _setting("MAX_ALTITUDE", 10000)  # feet
FETCH_INTERVAL = _setting("FETCH_INTERVAL", 30)  # seconds between flight fetches
STALE_AFTER = _setting("STALE_AFTER", 300)  # s without a good fetch -> "data delayed" note
TAR1090_URL = _setting("TAR1090_URL", None)  # set to use a local tar1090 instead of FR24

# --- weather ------------------------------------------------------------------

WEATHER_LOCATION = _setting("WEATHER_LOCATION", "Seattle")  # name shown on the idle screen
WEATHER_INTERVAL = _setting("WEATHER_INTERVAL", 900)  # seconds between weather fetches
# Weather comes from LOCATION_HOME, rounded to 2 decimals (~1 km) before it's
# sent to the provider. See utilities/weather.py.
WEATHER_PROVIDER = _setting("WEATHER_PROVIDER", "open-meteo")  # or "openweather"
OPENWEATHER_API_KEY = _setting("OPENWEATHER_API_KEY", None)  # for "openweather" (One Call 3.0)

# --- screensaver (see eink/screensaver.py and assets/screensaver/README.md) ----

# While idle, alternate the clock + weather screen with full-screen pictures
# from SCREENSAVER_DIR (with a slim clock bar). Flights interrupt at once and
# a birthday banner wins. Off by default: the idle screen is then unchanged.
SCREENSAVER_ENABLED = _setting("SCREENSAVER_ENABLED", False)
SCREENSAVER_DIR = _setting("SCREENSAVER_DIR", "assets/screensaver")  # relative to the repo root
SCREENSAVER_WEATHER_INTERVAL = _setting("SCREENSAVER_WEATHER_INTERVAL", 300)  # s of weather screen between pictures; 0 = pictures only
SCREENSAVER_INTERVAL = _setting("SCREENSAVER_INTERVAL", 300)  # seconds each picture shows
SCREENSAVER_FIT = _setting("SCREENSAVER_FIT", "cover")  # "cover" (fill, crop centre) or "contain" (whole picture on white)
SCREENSAVER_BAR = _setting("SCREENSAVER_BAR", "bottom")  # clock bar: "bottom" or "top"
