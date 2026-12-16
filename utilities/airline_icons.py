"""Square airline icons (tail / symbol marks), cached on disk.

Icons are fetched once per airline by IATA code and saved as
assets/logos/icons/<ICAO>.png. Sources are tried in order; the first that
returns a PNG wins. These are airline trademarks served from undocumented
URLs, so the cache is git-ignored and intended for personal use.
"""

import io
import os
import urllib.request

ICON_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "assets", "logos", "icons"
)

SOURCES = [
    "https://images.kiwi.com/airlines/128/{iata}.png",  # 128 px
    "https://www.gstatic.com/flights/airline_logos/70px/{iata}.png",  # 70 px
]

PNG_MAGIC = b"\x89PNG"
_misses = set()


def _download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            data = response.read()
    except OSError:
        return None
    return data if data.startswith(PNG_MAGIC) else None


def _usable(data):
    """Reject tiny placeholder images some sources return for unknown codes."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            return image.width >= 32 and image.height >= 32
    except Exception:
        return True


def ensure_icon(iata, icao, icon_dir=ICON_DIR):
    """Download the airline's icon if it isn't cached yet. Returns the path or None."""
    if not iata or not icao:
        return None

    path = os.path.join(icon_dir, f"{icao}.png")
    if os.path.exists(path):
        return path
    if icao in _misses:
        return None

    for template in SOURCES:
        data = _download(template.format(iata=iata))
        if data and _usable(data):
            os.makedirs(icon_dir, exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
            return path

    _misses.add(icao)
    return None
