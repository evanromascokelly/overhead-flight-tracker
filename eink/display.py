"""Display facade and development backends.

A backend puts frames somewhere; all have the same interface:

    backend.show(image, refresh, bbox=None)   # refresh: "full", "fast", "partial"
    backend.close()

- eink.epaper.EPaper   the real panel
- PngBackend           writes each pushed frame to a directory
- MemoryBackend        keeps the latest frame as PNG bytes (the browser mockup
                       serves it)

`Display` combines a backend with the refresh policy:

    display = Display(make_backend("png", directory="frames"))
    decision = display.update(image, "flights")   # pushes only if needed
"""

import io
import os

from eink.refresh import FAST, FULL, PARTIAL, RefreshPolicy


class MemoryBackend:
    """Keeps the last pushed frame (and its PNG) in memory."""

    def __init__(self):
        self.frame = None
        self.png = b""
        self.refresh = None
        self.bbox = None
        self.version = 0  # bumped on every push
        self.totals = {FULL: 0, FAST: 0, PARTIAL: 0}

    def show(self, image, refresh, bbox=None):
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        self.png = buf.getvalue()
        self.frame = image.copy()
        self.refresh = refresh
        self.bbox = bbox if refresh == PARTIAL else None
        self.totals[refresh] += 1
        self.version += 1

    def close(self):
        pass


class PngBackend:
    """Writes every pushed frame to `directory` as NNNNNN-<refresh>.png, plus
    latest.png. Partial frames are whole frames too; the refreshed box is in
    the log line (and `self.log`)."""

    def __init__(self, directory, keep_all=True):
        self.directory = directory
        self.keep_all = keep_all
        self.count = 0
        self.log = []  # (filename, refresh, bbox)
        os.makedirs(directory, exist_ok=True)

    def show(self, image, refresh, bbox=None):
        self.count += 1
        name = None
        if self.keep_all:
            name = f"{self.count:06d}-{refresh}.png"
            image.save(os.path.join(self.directory, name))
        image.save(os.path.join(self.directory, "latest.png"))
        self.log.append((name, refresh, bbox if refresh == PARTIAL else None))

    def close(self):
        pass


def make_backend(name, **kwargs):
    """"epaper" (kwargs: version, ...), "png" (directory) or "memory"."""
    if name == "epaper":
        from eink.epaper import EPaper

        return EPaper(**kwargs)
    if name == "png":
        return PngBackend(**kwargs)
    if name == "memory":
        return MemoryBackend(**kwargs)
    raise ValueError(f"unknown display backend {name!r}")


class Display:
    """Refresh policy + backend: call update() with every rendered frame."""

    def __init__(self, backend, policy=None):
        self.backend = backend
        self.policy = policy or RefreshPolicy()

    def update(self, image, mode, force=None, scene=None):
        """Push `image` if the policy says so; returns the policy's Decision.
        mode: "flights", "idle" or "screensaver". force: "full" or "fast" to
        push anyway. scene: see RefreshPolicy.decide()."""
        decision = self.policy.decide(image, mode, force=force, scene=scene)
        if decision.push:
            try:
                self.backend.show(image, decision.refresh, decision.bbox)
            except BaseException:
                self.policy.reset()  # panel state unknown: start with a full refresh
                raise
        return decision

    def close(self):
        self.backend.close()
