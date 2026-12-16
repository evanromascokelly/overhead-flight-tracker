"""Rendering for the 800x480 black/white e-ink display.

Everything in this package is pure PIL: it produces images and never talks to
hardware, so the same code drives both the browser mockup and the real panel.
"""

WIDTH = 800
HEIGHT = 480
