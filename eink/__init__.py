"""Rendering for the 800x480 black/white e-ink display.

Rendering (render, fonts, icons, ...) and the refresh policy (refresh) are
pure PIL: they never talk to hardware, so the same code drives both the
browser mockup and the real panel. Only eink.epaper talks to the panel, via
Waveshare's driver in eink/waveshare_epd, which it imports on first use.
eink.display has the dev backends (PNG files, in-memory) and the Display
facade that ties a backend to the refresh policy.
"""

WIDTH = 800
HEIGHT = 480
