"""Square airline icons (tail / symbol marks), cached on disk.

Icons are fetched once per airline by IATA code and saved as
assets/logos/icons/<ICAO>.png, with the source each came from recorded in
assets/logos/icons/sources.json. Sources are tried in order (Kiwi.com's
128 px set, then Google Flights' 70 px set; eink/icon_overrides.py can put
one first for an airline); known "no logo" placeholders are rejected. These
are airline trademarks served from undocumented URLs, so the cache is
git-ignored and intended for personal use.

Once an icon is cached no network is needed. A failed download (the screen
shows the code tile meanwhile) is retried after ICON_RETRY_HOURS, and an icon
from a lower-priority source is upgraded once a day if a better one appears.
Downloads happen in the flight-fetch thread, with short timeouts.

    python -m utilities.airline_icons                 # what's cached, from where
    python -m utilities.airline_icons --refresh ASA KEN   # re-download now
    python -m utilities.airline_icons --refresh XYZ=XY    # ICAO=IATA if unlisted
"""

import argparse
import hashlib
import http.client
import io
import json
import os
import threading
import time
import urllib.error
import urllib.request

from eink import settings
from eink.icon_overrides import icon_override

ICON_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "assets", "logos", "icons"
)
STATE_FILE = "sources.json"

# (name, URL template), best first. Kiwi's /128/ path redirects to /128x128/
# for some airlines, so ask for that directly; redirects aren't followed (an
# unknown code redirects to a resizer).
SOURCES = [
    ("kiwi", "https://images.kiwi.com/airlines/128x128/{iata}.png"),  # 128 px
    ("google", "https://www.gstatic.com/flights/airline_logos/70px/{iata}.png"),  # 70 px
]

# SHA-256 of images the sources serve instead of a real logo.
PLACEHOLDERS = {
    "b9ffde2bf8c2a7cb9eb6ee601ceece2a477b76157b8256290819c508832952fa",  # Google: grey tail
    "1fe23e6d0b1ae8e9a8b8102f7dde086e9e3dd4de6a82f5ee73fa4616fd820855",  # Kiwi: Kiwi's "K"
}

PNG_MAGIC = b"\x89PNG"
TIMEOUT = 5  # seconds per request
RETRY_AFTER = settings.ICON_RETRY_HOURS * 3600  # after a failed download
UPGRADE_AFTER = 24 * 3600  # between tries for a better source


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # urllib then raises HTTPError for the 3xx


_opener = urllib.request.build_opener(_NoRedirect)


def _download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with _opener.open(request, timeout=TIMEOUT) as response:
            data = response.read()
    # HTTPException covers IncompleteRead and bad status lines, which aren't OSErrors.
    except (OSError, ValueError, http.client.HTTPException):
        return None
    return data if data.startswith(PNG_MAGIC) else None


def _usable(data):
    """Reject placeholders, tiny images and anything that isn't a readable PNG."""
    if hashlib.sha256(data).hexdigest() in PLACEHOLDERS:
        return False
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            return image.width >= 32 and image.height >= 32
    except Exception:
        return False


def _write_atomic(path, data):
    tmp = f"{path}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def read_state(icon_dir=ICON_DIR):
    """{ICAO: {"source": name or None, "checked": unix time}} from sources.json."""
    try:
        with open(os.path.join(icon_dir, STATE_FILE)) as f:
            state = json.load(f)
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def cached_source(icao, icon_dir=ICON_DIR):
    """Which source the cached icon came from ("kiwi", "google"), or None."""
    entry = read_state(icon_dir).get(icao or "")
    return entry.get("source") if isinstance(entry, dict) else None


class IconCache:
    """Downloads and upgrades icons in icon_dir. download(url) -> bytes or None
    and clock() -> unix time are injectable for tests."""

    def __init__(self, icon_dir=ICON_DIR, download=None, clock=time.time,
                 retry_after=None, upgrade_after=UPGRADE_AFTER, sources=SOURCES,
                 overrides=None):
        self.icon_dir = icon_dir
        self.download = download or _download
        self.clock = clock
        self.retry_after = RETRY_AFTER if retry_after is None else retry_after
        self.upgrade_after = upgrade_after
        self.sources = list(sources)
        self.overrides = overrides
        self._lock = threading.Lock()

    def source_order(self, icao):
        preferred = icon_override(icao, self.overrides).get("source")
        return sorted(self.sources, key=lambda s: s[0] != preferred)

    def ensure(self, iata, icao, force=False):
        """Return the cached icon's path (downloading or upgrading it when
        due), or None if there's no icon yet. force: re-download now."""
        if not iata or not icao:
            return None
        override = icon_override(icao, self.overrides)
        path = os.path.join(self.icon_dir, f"{icao}.png")
        have = os.path.exists(path)
        if override.get("tile") and not force:
            return path if have else None

        with self._lock:
            state = read_state(self.icon_dir)
            entry = state.get(icao) if isinstance(state.get(icao), dict) else {}
            current = entry.get("source") if have else None
            order = self.source_order(icao)
            names = [name for name, _ in order]

            if have and current == names[0] and not force:
                return path  # already from the best source
            wait = self.upgrade_after if have else self.retry_after
            if not force and self.clock() - entry.get("checked", 0) < wait:
                return path if have else None

            # Sources better than the cached one (all of them if unknown).
            if have and current in names and not force:
                order = order[: names.index(current)]
            for name, template in order:
                data = self.download(template.format(iata=iata))
                if data and _usable(data):
                    os.makedirs(self.icon_dir, exist_ok=True)
                    _write_atomic(path, data)
                    current, have = name, True
                    break

            state[icao] = {"source": current, "checked": self.clock()}
            os.makedirs(self.icon_dir, exist_ok=True)
            _write_atomic(os.path.join(self.icon_dir, STATE_FILE),
                          json.dumps(state, indent=1, sort_keys=True).encode())
            return path if have else None


_caches = {}


def ensure_icon(iata, icao, icon_dir=ICON_DIR):
    """Download the airline's icon if it isn't cached (or a better source is
    due a retry). Returns the path or None. Safe to call on every fetch."""
    cache = _caches.get(icon_dir)
    if cache is None:
        cache = _caches[icon_dir] = IconCache(icon_dir)
    return cache.ensure(iata, icao)


def main(argv=None):
    from eink.airlines import airline_iata

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--refresh", nargs="+", metavar="ICAO[=IATA]",
                        help="re-download these airlines' icons now")
    args = parser.parse_args(argv)

    if args.refresh:
        cache = IconCache(ICON_DIR)
        for code in args.refresh:
            icao, _, iata = code.upper().partition("=")
            iata = iata or airline_iata(icao)
            if not iata:
                print(f"{icao}: unknown IATA code, use {icao}=XX")
                continue
            path = cache.ensure(iata, icao, force=True)
            print(f"{icao}: {cached_source(icao, ICON_DIR) or 'unknown source'}" if path
                  else f"{icao}: no icon found")
        return

    state = read_state(ICON_DIR)
    files = sorted(f[:-4] for f in os.listdir(ICON_DIR) if f.endswith(".png")) \
        if os.path.isdir(ICON_DIR) else []
    for icao in sorted(set(files) | set(state)):
        entry = state.get(icao, {})
        checked = entry.get("checked")
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(checked)) if checked else "never"
        source = entry.get("source") or ("unknown" if icao in files else "none (code tile)")
        print(f"{icao}  {source:<16}  checked {when}")


if __name__ == "__main__":
    main()
