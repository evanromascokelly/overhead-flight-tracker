from FlightRadarAPI import FlightRadar24API

from threading import Thread, Lock, Event
from time import sleep
import math
import os

from utilities.airline_icons import ensure_icon

try:
    from config import MIN_ALTITUDE
except (ModuleNotFoundError, NameError, ImportError):
    MIN_ALTITUDE = 0  # feet


RETRIES = 3
RATE_LIMIT_DELAY = 1
MAX_FLIGHT_LOOKUP = 5
MAX_ALTITUDE = 10000  # feet
EARTH_RADIUS_KM = 6371
BLANK_FIELDS = ["", "N/A", "NONE"]

LOGO_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "assets", "logos", "fr24"
)


try:
    from config import ZONE_HOME, LOCATION_HOME

    ZONE_DEFAULT = ZONE_HOME
    LOCATION_DEFAULT = LOCATION_HOME
except (ModuleNotFoundError, NameError, ImportError):
    ZONE_DEFAULT = {"tl_y": 62.61, "tl_x": -13.07, "br_y": 49.71, "br_x": 3.46}
    LOCATION_DEFAULT = [51.509865, -0.118092, 0]


def _clean_field(value):
    if value is None:
        return ""

    try:
        value = value.strip()
    except AttributeError:
        value = str(value).strip()

    if value.upper() in BLANK_FIELDS:
        return ""

    return value


def _get(data, *keys):
    """Nested dict lookup that tolerates missing keys and None values."""
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def ground_distance_km(lat1, lon1, lat2, lon2):
    """Great-circle (haversine) distance."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def bearing_deg(lat1, lon1, lat2, lon2):
    """Initial compass bearing from point 1 to point 2."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def distance_from_flight_to_home(flight, home=LOCATION_DEFAULT):
    """Straight-line distance (km) from home to the aircraft, altitude included.

    Only home's latitude/longitude are used. (Previously home's third element
    was treated as a radius from the Earth's centre, so a config altitude like
    0.018 km made every flight ~6371 km away and the sort followed altitude.)
    """
    try:
        ground = ground_distance_km(home[0], home[1], flight.latitude, flight.longitude)
        height = 0.0003048 * flight.altitude
        return math.hypot(ground, height)

    except (AttributeError, TypeError, ValueError, IndexError):
        return 1e6


class Overhead:
    def __init__(
        self,
        zone=None,
        home=None,
        min_altitude=None,
        max_altitude=None,
        max_flights=MAX_FLIGHT_LOOKUP,
        logo_dir=LOGO_DIR,
    ):
        self._api = FlightRadar24API()
        self._lock = Lock()
        self._done = Event()

        self.zone = zone or ZONE_DEFAULT
        self.home = home or LOCATION_DEFAULT
        self.min_altitude = MIN_ALTITUDE if min_altitude is None else min_altitude
        self.max_altitude = MAX_ALTITUDE if max_altitude is None else max_altitude
        self.max_flights = max_flights
        self.logo_dir = logo_dir
        self._logo_misses = set()

        self._thread = None
        self._data = []
        self._new_data = False
        self._processing = False
        self._error = None

    def grab_data(self):
        """
        Start a background data grab.

        Returns:
            True if a new worker was started.
            False if one was already running.
        """
        with self._lock:
            if self._processing:
                return False

            self._processing = True
            self._new_data = False
            self._error = None
            self._done.clear()

            self._thread = Thread(
                target=self._grab_data,
                name="overhead-flightradar24-grabber",
            )

        self._thread.start()
        return True

    def refresh(self):
        """
        Run the data grab synchronously.

        Returns:
            True if the refresh was started.
            False if one was already running.
        """
        with self._lock:
            if self._processing:
                return False

            self._processing = True
            self._new_data = False
            self._error = None
            self._done.clear()

        self._grab_data()
        return True

    def wait(self, timeout=None):
        """
        Wait for the background task to finish.

        Returns:
            True if the worker finished.
            False if timeout expired.
        """
        finished = self._done.wait(timeout)

        if finished:
            thread = self._thread
            if thread is not None:
                thread.join()

        return finished

    def _airport(self, details, side, fallback_code):
        code = _clean_field(_get(details, "airport", side, "code", "iata"))
        city = _clean_field(_get(details, "airport", side, "position", "region", "city"))
        name = _clean_field(_get(details, "airport", side, "name"))
        return code or _clean_field(fallback_code), city or name

    def _entry(self, flight, details):
        """Build the flight dict shared by the LED and e-ink displays."""
        blocked = _get(details, "identification", "callsign") == "Blocked"

        airline_icao = _clean_field(flight.airline_icao) or _clean_field(
            _get(details, "airline", "code", "icao")
        )
        airline_iata = _clean_field(flight.airline_iata) or _clean_field(
            _get(details, "airline", "code", "iata")
        )
        airline_name = _clean_field(
            _get(details, "airline", "short") or _get(details, "airline", "name")
        )
        if airline_name.lower() == "private owner":
            airline_name = ""

        plane = _clean_field(_get(details, "aircraft", "model", "text"))
        origin, origin_name = self._airport(details, "origin", flight.origin_airport_iata)
        destination, destination_name = self._airport(
            details, "destination", flight.destination_airport_iata
        )

        # Blocked flights report their aircraft type code as the callsign.
        callsign = "" if blocked else _clean_field(flight.callsign)
        number = "" if blocked else _clean_field(flight.number)

        lat, lon = self.home[0], self.home[1]

        return {
            # Keys used by the LED matrix scenes
            "plane": plane,
            "origin": origin,
            "destination": destination,
            "vertical_speed": flight.vertical_speed,
            "altitude": flight.altitude,
            "callsign": callsign,
            # Extra detail used by the e-ink layouts
            "number": number,
            "registration": "" if blocked else _clean_field(flight.registration),
            "aircraft_code": _clean_field(flight.aircraft_code),
            "airline_icao": airline_icao,
            "airline_iata": airline_iata,
            "airline_name": airline_name,
            "private": blocked or not airline_icao,
            "blocked": blocked,
            "origin_name": origin_name,
            "destination_name": destination_name,
            "heading": flight.heading,
            "ground_speed": flight.ground_speed,
            "distance_km": ground_distance_km(lat, lon, flight.latitude, flight.longitude),
            "bearing": bearing_deg(lat, lon, flight.latitude, flight.longitude),
        }

    def _cache_logo(self, iata, icao):
        """Download an airline's logo from FR24 once and keep it on disk."""
        if not self.logo_dir or not icao or icao in self._logo_misses:
            return

        path = os.path.join(self.logo_dir, f"{icao}.png")
        if os.path.exists(path):
            return

        try:
            sleep(RATE_LIMIT_DELAY / 2)
            result = self._api.get_airline_logo(iata, icao)
        except Exception:
            result = None

        if not result or result[1] != "png":
            self._logo_misses.add(icao)
            return

        os.makedirs(self.logo_dir, exist_ok=True)
        with open(path, "wb") as f:
            f.write(result[0])

    def _grab_data(self):
        data = []

        try:
            bounds = self._api.get_bounds(self.zone)
            flights = self._api.get_flights(bounds=bounds)

            flights = [
                flight
                for flight in flights
                if not flight.on_ground
                and isinstance(flight.altitude, (int, float))
                and self.min_altitude < flight.altitude < self.max_altitude
            ]

            flights = sorted(
                flights, key=lambda f: distance_from_flight_to_home(f, self.home)
            )

            for flight in flights[: self.max_flights]:
                retries = RETRIES

                while retries:
                    sleep(RATE_LIMIT_DELAY)

                    try:
                        details = self._api.get_flight_details(flight)
                        entry = self._entry(flight, details)
                        data.append(entry)
                        self._cache_logo(entry["airline_iata"], entry["airline_icao"])
                        ensure_icon(entry["airline_iata"], entry["airline_icao"])
                        break

                    except (KeyError, AttributeError, TypeError):
                        retries -= 1

            with self._lock:
                self._data = data
                self._new_data = True
                self._error = None

        # FlightRadarAPI now uses curl_cffi, whose errors aren't requests/urllib3
        # exceptions, so any failure here is reported rather than crashing.
        except Exception as e:
            with self._lock:
                self._new_data = False
                self._error = e

        finally:
            with self._lock:
                self._processing = False

            self._done.set()

    @property
    def new_data(self):
        with self._lock:
            return self._new_data

    @property
    def processing(self):
        with self._lock:
            return self._processing

    @property
    def error(self):
        with self._lock:
            return self._error

    @property
    def data(self):
        with self._lock:
            self._new_data = False
            return list(self._data)

    @property
    def data_is_empty(self):
        with self._lock:
            return len(self._data) == 0


if __name__ == "__main__":
    o = Overhead()
    o.refresh()

    if o.error is not None:
        print(f"failed: {o.error}")
    else:
        print(o.data)
