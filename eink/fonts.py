import os
from functools import lru_cache

from PIL import ImageFont

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fonts")

# family -> weight -> font file (relative to fonts/, or an absolute path)
FAMILIES = {
    "inter": {
        "regular": "inter/Inter-Regular.otf",
        "medium": "inter/Inter-Medium.otf",
        "semibold": "inter/Inter-SemiBold.otf",
        "bold": "inter/Inter-Bold.otf",
        "black": "inter/Inter-Black.otf",
    },
}


def register_family(name, weights):
    """Add a font family: {weight: path}. Missing weights fall back to the
    nearest heavier/lighter one that exists."""
    FAMILIES[name] = dict(weights)
    font.cache_clear()


_ORDER = ["regular", "medium", "semibold", "bold", "black"]


def _resolve(family, weight):
    files = FAMILIES[family]
    if weight in files:
        return files[weight]
    # Nearest available weight, preferring heavier.
    i = _ORDER.index(weight)
    for step in range(1, len(_ORDER)):
        for j in (i + step, i - step):
            if 0 <= j < len(_ORDER) and _ORDER[j] in files:
                return files[_ORDER[j]]
    raise KeyError(f"no weights for font family {family!r}")


@lru_cache(maxsize=None)
def font(size, weight="regular", family="inter"):
    return ImageFont.truetype(os.path.join(FONT_DIR, _resolve(family, weight)), size)
