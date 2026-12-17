"""Example settings for the e-ink flight tracker.

Copy this file to config.py in the repo root and edit it:

    cp config.example.py config.py

config.py is git-ignored, so your home location, birthdays and any API key
stay on your machine and out of the repo. Every setting is optional: delete
the ones you don't change and the defaults in eink/settings.py apply (the
values below are those defaults, except where a comment says otherwise).
The example location is downtown Seattle; replace it with your own.
"""

# --- where you are ------------------------------------------------------------

# The area searched for flights. Only this box is sent to FlightRadar24. A box
# about 10 miles across is plenty: flights far beyond what you can see from
# the window just crowd the screen. Give it one of three ways (with miles, the
# corners are rounded outward to 2 decimal places, ~1 km, so the box doesn't
# pinpoint your home):
#
#   - a size in miles, centred on LOCATION_HOME (below) unless you add
#     "center": (lat, lon):
#         ZONE_HOME = {"width_mi": 10, "height_mi": 10}
#   - a size in miles from a top-left (north-west) corner:
#         ZONE_HOME = {"top_left": (47.68, -122.40), "width_mi": 10, "height_mi": 8}
#   - four corners, latitudes/longitudes in degrees:
#         ZONE_HOME = {"tl_y": 47.68, "tl_x": -122.45, "br_y": 47.54, "br_x": -122.25}
ZONE_HOME = {
    "width_mi": 10,  # east-west
    "height_mi": 10,  # north-south
}

# Your home point: flights are sorted by distance from it, and the weather is
# fetched for it (rounded to 2 decimal places, ~1 km, before it's sent).
# Latitude, longitude, altitude in km (the altitude is not used).
LOCATION_HOME = [47.6062, -122.3321, 0]

# Flights outside this altitude band (feet) are ignored: the low limit drops
# aircraft on the ground, the high limit cruising traffic you can't see.
MIN_ALTITUDE = 100
MAX_ALTITUDE = 10000

# --- flight data ----------------------------------------------------------------

FETCH_INTERVAL = 30  # seconds between flight fetches
STALE_AFTER = 300  # seconds without a good fetch before "Flight data delayed" shows

# FlightRadar24 is used by default. To use your own ADS-B receiver instead,
# set the URL of its tar1090 aircraft.json (see the README), e.g.
#   TAR1090_URL = "http://your-receiver:8080/data/aircraft.json"
TAR1090_URL = None

# --- screen -------------------------------------------------------------------

LAYOUT = "list"  # flights screen: "list" (equal rows) or "hero" (nearest flight large)
LOGO_STYLE = "icon"  # airline marks: "icon" (square tail icons) or "wordmark" (FR24 logos)
UNITS = "imperial"  # "imperial" (ft, mi, °F) or "metric" (ft, km, °C)
CLOCK_24H = False  # True: "18:12" instead of "6:12 PM"
DATE_DAY_FIRST = False  # True: "16 December 2026" instead of "December 16, 2026"

# Per-airline icon tweaks, merged over the table in eink/icon_overrides.py
# (see assets/logos/README.md), e.g.
#   ICON_OVERRIDES = {
#       "CAL": {"threshold": 140},  # lower = only the darkest parts stay black
#       "AAL": {"tile": True},      # always the black code tile
#       "QXE": {"alias": "ASA"},    # use another airline's icon
#   }
ICON_OVERRIDES = {}
ICON_RETRY_HOURS = 6  # retry a failed icon download after this many hours

# --- weather (idle screen) ------------------------------------------------------

WEATHER_LOCATION = "Seattle"  # the name shown on the idle screen
WEATHER_INTERVAL = 900  # seconds between weather fetches
# "open-meteo" (free, no key) or "openweather" (One Call API 3.0, which needs
# the "One Call by Call" subscription; a plain free key is not enough).
WEATHER_PROVIDER = "open-meteo"
OPENWEATHER_API_KEY = None  # only for WEATHER_PROVIDER = "openweather"

# --- birthdays --------------------------------------------------------------------

# A banner on the idle screen on these days. Dates like "March 14", "Mar 14",
# "14 March", "03-14" or "3/14"; no year. Default: none. These are examples:
BIRTHDAYS = {
    "Alex": "March 14",
    "Sam": "12-16",
}
BIRTHDAY_BANNER_SECONDS = 20  # how long the banner shows each time the idle screen appears

# --- e-paper panel and refreshes ------------------------------------------------

# "V2" for the 7.5" e-Paper HAT V2 sold since September 2023; "V2_old" for
# earlier V2 panels (if the picture is garbled or the refresh hangs, try it).
EPD_VERSION = "V2"
FULL_REFRESH_EVERY = 10  # partial refreshes between full (flashing) ones
FULL_REFRESH_INTERVAL = 3600  # seconds; a full refresh at least this often
FAST_REFRESH_FLIGHTS = False  # True: the faster (~1.5 s) flash instead of a full one on the flights screen

# --- screensaver (see assets/screensaver/README.md) -----------------------------

# While idle, alternate the clock + weather screen with your own pictures
# from SCREENSAVER_DIR. Flights interrupt at once.
SCREENSAVER_ENABLED = False
SCREENSAVER_DIR = "assets/screensaver"  # relative to the repo root, or absolute
SCREENSAVER_WEATHER_INTERVAL = 300  # seconds of weather screen between pictures; 0 = pictures only
SCREENSAVER_INTERVAL = 300  # seconds each picture shows
SCREENSAVER_FIT = "cover"  # "cover" (fill, crop the centre) or "contain" (whole picture on white)
SCREENSAVER_BAR = "bottom"  # the clock bar: "bottom" or "top"
