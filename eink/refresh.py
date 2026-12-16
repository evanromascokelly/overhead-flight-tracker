"""When and how to refresh the e-paper panel.

Pure logic (no hardware): given each newly rendered frame, decide whether to
push it and with which refresh:

- "none"    the pixels didn't change: leave the panel alone
- "full"    the slow (~4 s) flashing refresh that clears ghosting. Used on
            startup, when switching between screens (flights, idle,
            screensaver), when the screensaver shows a new picture (a new
            "scene"), after FULL_REFRESH_EVERY partial refreshes, and at least
            every FULL_REFRESH_INTERVAL seconds while running
- "fast"    the shorter (~1.5 s) flashing refresh. With FAST_REFRESH_FLIGHTS,
            used instead of "full" for the switch to the flights screen and
            for the periodic counter-triggered refresh on it (startup and
            the hourly refresh stay "full")
- "partial" everything else: only the changed box, snapped outwards to
            multiples of 8 px horizontally, is redrawn, without flicker

Shared by the real display loop and the browser mockup.
"""

import time
from dataclasses import dataclass

from PIL import ImageChops

from eink import HEIGHT, WIDTH
from eink.settings import FAST_REFRESH_FLIGHTS, FULL_REFRESH_EVERY, FULL_REFRESH_INTERVAL

NONE, FULL, FAST, PARTIAL = "none", "full", "fast", "partial"
REFRESHES = (FULL, FAST, PARTIAL)


def changed_bbox(old, new):
    """(x0, y0, x1, y1) of the pixels that differ (exclusive right/bottom,
    as PIL's getbbox), or None if the images are identical."""
    return ImageChops.difference(old.convert("L"), new.convert("L")).getbbox()


def snap_bbox(bbox, width=WIDTH, height=HEIGHT):
    """Grow a box so its left and right edges fall on multiples of 8 (the
    panel addresses columns a byte at a time), clamped to the screen."""
    x0, y0, x1, y1 = bbox
    x0 = max(0, min(width, int(x0) // 8 * 8))
    x1 = max(0, min(width, -(-int(x1) // 8) * 8))
    y0 = max(0, min(height, int(y0)))
    y1 = max(0, min(height, int(y1)))
    return (x0, y0, x1, y1)


@dataclass(frozen=True)
class Decision:
    refresh: str  # NONE, FULL, FAST or PARTIAL
    bbox: tuple = None  # region to send for PARTIAL (8-px snapped), else None
    reason: str = ""  # why: "startup", "mode", "scene", "count", "interval", "forced",
    #                   "changed", "unchanged"

    @property
    def push(self):
        return self.refresh != NONE


class RefreshPolicy:
    """Decides each frame's refresh and remembers what's on the panel.

    `decide()` assumes the frame is then actually pushed when it returns
    anything but "none". `clock` returns seconds (monotonic) and is
    injectable for tests.
    """

    def __init__(
        self,
        full_every=None,
        full_interval=None,
        fast_flights=None,
        clock=time.monotonic,
        width=WIDTH,
        height=HEIGHT,
    ):
        self.full_every = FULL_REFRESH_EVERY if full_every is None else full_every
        self.full_interval = FULL_REFRESH_INTERVAL if full_interval is None else full_interval
        self.fast_flights = FAST_REFRESH_FLIGHTS if fast_flights is None else fast_flights
        self.clock = clock
        self.width = width
        self.height = height
        self.reset()

    def reset(self):
        """Forget the panel's contents: the next frame gets a full refresh."""
        self.frame = None
        self.mode = None
        self.scene = None
        self.partials = 0  # partial refreshes since the last full/fast one
        self.last_full = None  # clock() of the last full refresh

    def decide(self, image, mode, force=None, scene=None):
        """Decide how to show `image`.

        mode:  what the screen shows, e.g. "flights", "idle" or
               "screensaver"; any change triggers a full (or fast) refresh.
        force: FULL or FAST to push that refresh even if nothing changed.
        scene: optional identity of the content within a mode (the
               screensaver's picture): a change is a full refresh, while
               changes within one scene (its clock) stay partial.
        """
        now = self.clock()
        if force not in (None, FULL, FAST):
            raise ValueError(f"force must be None, {FULL!r} or {FAST!r}")

        bbox = None
        if self.frame is not None:
            bbox = changed_bbox(self.frame, image)
        interval_due = (
            self.last_full is not None
            and self.full_interval
            and now - self.last_full >= self.full_interval
        )

        if self.frame is None:
            refresh, reason = FULL, "startup"
        elif force:
            refresh, reason = force, "forced"
        elif interval_due:
            refresh, reason = FULL, "interval"
        elif bbox is None:
            return Decision(NONE, reason="unchanged")
        elif mode != self.mode:
            refresh, reason = FULL, "mode"
        elif scene != self.scene:
            refresh, reason = FULL, "scene"
        elif self.partials >= self.full_every:
            refresh, reason = FULL, "count"
        else:
            refresh, reason = PARTIAL, "changed"

        if refresh == FULL and reason in ("mode", "count") and self.fast_flights and mode == "flights":
            refresh = FAST

        if refresh == PARTIAL:
            self.partials += 1
            bbox = snap_bbox(bbox, self.width, self.height)
        else:
            self.partials = 0
            bbox = None
            if refresh == FULL:
                self.last_full = now

        self.frame = image.copy()
        self.mode = mode
        self.scene = scene
        return Decision(refresh, bbox, reason)
