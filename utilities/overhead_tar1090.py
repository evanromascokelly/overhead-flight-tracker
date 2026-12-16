"""Flight data from your own ADS-B receiver (tar1090 / readsb / dump1090-fa).

Same interface and flight dicts as utilities/overhead_fr24.py. The receiver's
aircraft.json lists everything it hears; this keeps the aircraft inside the
bounding box and altitude limits (airborne, with a recent position), sorts
them by distance from home and fills in each one's route from the adsb.im
route API. Airline details come from the callsign (eink.airlines).

Only the callsigns and positions of the aircraft shown are sent to adsb.im,
never the home point. Routes are cached per callsign and looked up in one
batched request per fetch.

The receiver's URL (TAR1090_URL) has no default: set it in config.py, e.g.

    TAR1090_URL = "http://your-receiver/tar1090/data/aircraft.json"

A base URL like "http://your-receiver/tar1090" also works.
"""

import json
import logging
import re
import urllib.parse
import urllib.request
from threading import Event, Lock, Thread
from time import monotonic

from eink import settings
from eink.airlines import airline_iata, airline_icao, airline_name
from utilities.airline_icons import ensure_icon
from utilities.flight_common import (
    bearing_deg,
    clean_field,
    ground_distance_km,
    in_zone,
    slant_distance_km,
)

log = logging.getLogger(__name__)

ROUTE_API = "https://adsb.im/api/0/routeset"
ROUTE_CACHE_TTL = 8 * 3600  # s to keep a route that was found
ROUTE_MISS_TTL = 3600  # s before asking again about a callsign with no known route
ROUTE_RETRY_AFTER = 300  # s to leave the route API alone after a failed request
MAX_FLIGHT_LOOKUP = 5
MAX_POSITION_AGE = 60  # s; aircraft whose last position is older are skipped
TIMEOUT = 10  # s per HTTP request
USER_AGENT = "overhead-flight-tracker"

_NAME_PARTICLES = {"DE", "DA", "DU", "LA", "LE"}  # De Havilland
_FLIGHT_NUMBER = re.compile(r"^[A-Z0-9]{2}\d{1,4}[A-Z]?$")  # e.g. AS1074


def aircraft_url(url):
    """The aircraft.json URL, given it or the tar1090 page's base URL."""
    url = (url or "").strip()
    if not url:
        raise ValueError("TAR1090_URL is not set")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("TAR1090_URL must be an http:// or https:// URL")
    if url.endswith(".json"):
        return url
    return url.rstrip("/") + "/data/aircraft.json"


def _get_json(url, payload=None):
    data = None
    headers = {"User-Agent": USER_AGENT}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json; charset=utf-8"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read())


def lookup_routes(planes):
    """Ask adsb.im for the routes of several flights in one request.

    `planes` is a list of {"callsign", "lat", "lng"} dicts (the position helps
    the API pick the right leg). Returns its list of route dicts.
    """
    routes = _get_json(ROUTE_API, {"planes": planes})
    return routes if isinstance(routes, list) else []


def _tidy_type(desc):
    """'BOEING 737-800' -> 'Boeing 737-800'. Only all-caps descriptions are
    changed; model codes (words with digits, like DHC-8-400) and 2-letter
    suffixes (LR, ER) stay upper case."""
    if not desc or desc != desc.upper():
        return desc

    def word(w):
        if any(c.isdigit() for c in w) or (len(w) <= 2 and w not in _NAME_PARTICLES):
            return w
        return w.capitalize()

    return " ".join(word(w) for w in desc.split())


def is_private(callsign):
    """No airline ICAO prefix (three letters then a digit) -> private / GA.
    That covers registrations used as callsigns: N4821Q, CGABC, GBXYZ."""
    return not airline_icao(callsign)


def _altitude(ac):
    alt = ac.get("alt_baro")
    if alt == "ground":
        return None
    if not isinstance(alt, (int, float)):
        alt = ac.get("alt_geom")
    return alt if isinstance(alt, (int, float)) else None


def _airport_code(value):
    code = clean_field(value)
    return "" if code.lower() == "unknown" else code


def _route_fields(route, callsign, iata):
    """origin, destination, their city names and the flight number."""
    origin = destination = origin_name = destination_name = number = ""

    if isinstance(route, dict):
        airports = route.get("_airports")
        if isinstance(airports, list) and len(airports) >= 2:
            first, last = airports[0] or {}, airports[-1] or {}
            origin, destination = _airport_code(first.get("iata")), _airport_code(last.get("iata"))
            origin_name = clean_field(first.get("location")) or clean_field(first.get("name"))
            destination_name = clean_field(last.get("location")) or clean_field(last.get("name"))
        else:
            codes = clean_field(route.get("_airport_codes_iata")).split("-")
            if len(codes) >= 2:
                origin, destination = _airport_code(codes[0]), _airport_code(codes[-1])

        # adsb.im gives the number without the airline ("1074"); FR24 style is "AS1074".
        # Anything else ("unknown", blank) falls back to the callsign.
        number = clean_field(route.get("number")).upper()
        if number.isdigit():
            number = f"{iata}{number}" if iata else ""
        elif not _FLIGHT_NUMBER.match(number):
            number = ""

    return origin, destination, origin_name, destination_name, number or callsign


class Overhead:
    def __init__(
        self,
        zone=None,
        home=None,
        min_altitude=None,
        max_altitude=None,
        max_flights=MAX_FLIGHT_LOOKUP,
        logo_dir=None,
        url=None,
    ):
        """Same arguments as overhead_fr24.Overhead, plus `url` (default
        TAR1090_URL). `logo_dir` is accepted for compatibility and unused:
        wide wordmarks come from FR24; icons are fetched via airline_icons."""
        self._lock = Lock()
        self._done = Event()

        self.zone = zone or settings.ZONE_HOME
        self.home = home or settings.LOCATION_HOME
        self.min_altitude = settings.MIN_ALTITUDE if min_altitude is None else min_altitude
        self.max_altitude = settings.MAX_ALTITUDE if max_altitude is None else max_altitude
        self.max_flights = max_flights
        self.logo_dir = logo_dir
        self.url = settings.TAR1090_URL if url is None else url

        self._route_cache = {}  # callsign -> (route dict or None, expires at)
        self._route_backoff_until = 0.0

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

            self._thread = Thread(target=self._grab_data, name="overhead-tar1090-grabber")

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

    # --- filtering --------------------------------------------------------------

    def _candidates(self, aircraft):
        """Airborne aircraft in the zone and altitude band, nearest first."""
        found = []
        for ac in aircraft:
            if not isinstance(ac, dict):
                continue
            lat, lon = ac.get("lat"), ac.get("lon")
            if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
                continue
            seen_pos = ac.get("seen_pos")
            if isinstance(seen_pos, (int, float)) and seen_pos > MAX_POSITION_AGE:
                continue
            alt = _altitude(ac)
            if alt is None or not (self.min_altitude < alt < self.max_altitude):
                continue
            if not in_zone(lat, lon, self.zone):
                continue
            found.append((slant_distance_km(self.home, lat, lon, alt), ac))
        found.sort(key=lambda pair: pair[0])
        return [ac for _, ac in found]

    # --- routes -----------------------------------------------------------------

    def _routes(self, aircraft):
        """{callsign: route dict or None} for these aircraft's airline callsigns,
        from the cache or one batched request for the ones not cached."""
        now = monotonic()
        self._route_cache = {c: v for c, v in self._route_cache.items() if v[1] > now}

        wanted = {}
        for ac in aircraft:
            callsign = clean_field(ac.get("flight")).upper()
            if callsign and not is_private(callsign) and callsign not in self._route_cache:
                wanted.setdefault(callsign, {"callsign": callsign, "lat": ac["lat"],
                                             "lng": ac["lon"]})

        if wanted and now >= self._route_backoff_until:
            try:
                results = lookup_routes(list(wanted.values()))
            except Exception:  # noqa: BLE001 - routes are optional; try again later
                self._route_backoff_until = now + ROUTE_RETRY_AFTER
            else:
                by_callsign = {
                    clean_field(r.get("callsign")).upper(): r
                    for r in results
                    if isinstance(r, dict)
                }
                for callsign in wanted:
                    route = by_callsign.get(callsign)
                    known = bool(route and _route_fields(route, "", "")[0])
                    ttl = ROUTE_CACHE_TTL if known else ROUTE_MISS_TTL
                    self._route_cache[callsign] = (route if known else None, now + ttl)

        return {c: v[0] for c, v in self._route_cache.items()}

    # --- flight dicts -----------------------------------------------------------

    def _entry(self, ac, route):
        """Build the flight dict the e-ink renderer reads."""
        callsign = clean_field(ac.get("flight")).upper()
        private = not callsign or is_private(callsign)
        icao = "" if private else airline_icao(callsign)
        iata = airline_iata(icao)
        origin, destination, origin_name, destination_name, number = _route_fields(
            route, callsign, iata
        )

        heading = ac.get("track")
        if heading is None:
            heading = ac.get("true_heading", ac.get("mag_heading"))
        vertical_speed = ac.get("baro_rate")
        if vertical_speed is None:
            vertical_speed = ac.get("geom_rate", 0)

        lat, lon = self.home[0], self.home[1]

        return {
            # The basics: type, route, climb, altitude, callsign
            "plane": _tidy_type(clean_field(ac.get("desc"))),
            "origin": origin,
            "destination": destination,
            "vertical_speed": vertical_speed or 0,
            "altitude": _altitude(ac),
            "callsign": callsign,
            # More detail for the layouts and icons
            "number": number,
            "registration": clean_field(ac.get("r")).upper(),
            "aircraft_code": clean_field(ac.get("t")).upper(),
            "category": clean_field(ac.get("category")).upper(),  # ADS-B emitter; A7 = rotorcraft
            "airline_icao": icao,
            "airline_iata": iata,
            "airline_name": airline_name(icao),
            "private": private,
            "blocked": False,  # a receiver hears every aircraft's own ID
            "origin_name": origin_name,
            "destination_name": destination_name,
            "heading": heading,
            "ground_speed": ac.get("gs"),
            "distance_km": ground_distance_km(lat, lon, ac["lat"], ac["lon"]),
            "bearing": bearing_deg(lat, lon, ac["lat"], ac["lon"]),
        }

    def _grab_data(self):
        try:
            feed = _get_json(aircraft_url(self.url))
            aircraft = feed.get("aircraft", []) if isinstance(feed, dict) else []

            shown = self._candidates(aircraft)[: self.max_flights]
            routes = self._routes(shown)

            data = []
            for ac in shown:
                entry = self._entry(ac, routes.get(clean_field(ac.get("flight")).upper()))
                data.append(entry)
                # Icons are cosmetic: a failure to fetch or save one (no
                # network, read-only or full disk) mustn't lose the flights.
                try:
                    ensure_icon(entry["airline_iata"], entry["airline_icao"])
                except Exception:  # noqa: BLE001
                    log.warning(
                        "Couldn't cache icon for %s", entry["airline_icao"], exc_info=True
                    )

            with self._lock:
                self._data = data
                self._new_data = True
                self._error = None

        # Network, HTTP and JSON errors alike are reported rather than raised.
        except Exception as e:  # noqa: BLE001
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
        for flight in o.data:
            print(flight)
