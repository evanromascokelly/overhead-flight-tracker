"""Per-airline tweaks for the square airline icons.

Most downloaded icons convert to 1-bit well at the default threshold. These
didn't (chosen from contact sheets at the list rows' 54 / 42 px and the hero
layout's 88 px). Keys are airline ICAO codes; each value is a dict of:

  "source":    preferred download ("kiwi" or "google"); it's tried first. If
               set, "threshold" and "mode" only apply to an icon from that
               source (an icon from the other source keeps the defaults).
  "threshold": grey level (0-255) at or above which a pixel turns white;
               lower keeps only the darkest parts (default 200).
  "mode":      "fill" (default) or "outline" (just the edges of the black
               shapes, for marks that fill in solid).
  "tile":      True to always show the black code tile instead.
  "alias":     another airline's ICAO whose icon is used when it's cached.

Your own assets/logos/<ICAO>-icon.png always wins over all of this. Add or
replace entries from config.py with ICON_OVERRIDES (see eink/settings.py).
"""

from eink import settings

DEFAULT_THRESHOLD = 200

ICON_OVERRIDES = {
    "AAL": {"tile": True},  # the abstract flight symbol breaks into pieces
    "ASA": {"source": "kiwi"},  # Google's is the tiny "Alaska / Hawaiian" wordmark
    "BAW": {"source": "kiwi", "threshold": 80},  # keeps the speedmarque above "BA"
    "CAL": {"source": "kiwi", "mode": "outline"},  # the blossom fills in solid
    "DAL": {"source": "google"},  # Kiwi's red-on-navy turns into a black square
    "KEN": {"source": "kiwi"},  # bold "KA"; Google's floatplane is a smudge
    "QXE": {"alias": "ASA"},  # Horizon flies as Alaska, in Alaska's livery
    "SKW": {"tile": True},  # Kiwi's is a wordmark, too small to read at 54 px
}


def icon_override(icao, overrides=None):
    """The merged override dict for an airline ({} if none)."""
    table = {**ICON_OVERRIDES, **(settings.ICON_OVERRIDES if overrides is None else overrides)}
    return dict(table.get(icao or "", {}) or {})
