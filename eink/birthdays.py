"""Birthday easter egg for the idle screen.

Add to config.py (git-ignored, so names and dates stay off the repo):

    BIRTHDAYS = {
        "Alex": "March 14",
        "Sam": "12-16",        # MM-DD
        "Jo": "Feb 29",        # shown on Feb 28 in non-leap years
    }

Accepted date styles: "March 14", "Mar 14", "14 March", "03-14", "3/14".
No year is needed (any year given is ignored).

The banner shows for BIRTHDAY_BANNER_SECONDS (default 20) each time the
idle screen appears on a birthday; see BirthdayBanner.
"""

import calendar
import re
import sys
from datetime import datetime

_FORMATS = ("%B %d", "%b %d", "%d %B", "%d %b", "%m-%d", "%m/%d")


def parse_day(text):
    """'March 14' -> (3, 14). Raises ValueError if unrecognised."""
    cleaned = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", str(text).strip())
    cleaned = re.sub(r",?\s*\d{4}$", "", cleaned)  # drop a trailing year
    cleaned = re.sub(r"^\d{4}-", "", cleaned)  # or a leading one (YYYY-MM-DD)
    for fmt in _FORMATS:
        try:
            # 2000 is a leap year, so "Feb 29" parses.
            d = datetime.strptime(f"{cleaned} 2000", f"{fmt} %Y")
            return d.month, d.day
        except ValueError:
            continue
    raise ValueError(f"unrecognised birthday date: {text!r}")


def parse_birthdays(birthdays):
    """{name: date} -> [(name, (month, day))], skipping (and reporting) bad dates."""
    parsed = []
    for name, when in (birthdays or {}).items():
        try:
            parsed.append((name, parse_day(when)))
        except ValueError as e:
            print(f"BIRTHDAYS: {e} (for {name})", file=sys.stderr)
    return parsed


def birthdays_on(date, parsed):
    """Names whose birthday falls on date (Feb 29 -> Feb 28 outside leap years)."""
    names = []
    for name, (month, day) in parsed:
        if (month, day) == (2, 29) and not calendar.isleap(date.year):
            month, day = 2, 28
        if (date.month, date.day) == (month, day):
            names.append(name)
    return names


def join_names(names):
    """['Alex'] -> 'Alex'; ['Alex', 'Sam', 'Jo'] -> 'Alex, Sam & Jo'."""
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " & " + names[-1]


try:
    from config import BIRTHDAYS
except (ModuleNotFoundError, NameError, ImportError):
    BIRTHDAYS = {}

try:
    from config import BIRTHDAY_BANNER_SECONDS
except (ModuleNotFoundError, NameError, ImportError):
    BIRTHDAY_BANNER_SECONDS = 20

CONFIGURED = parse_birthdays(BIRTHDAYS)


class BirthdayBanner:
    """Decides when the idle screen shows the birthday banner.

    On a birthday the banner appears for `duration` seconds each time the
    idle screen comes up (the last flight leaves, or the tracker starts), and
    when a birthday begins while idle (midnight); then the weather returns.
    Call names() on every frame; pass its result to render(birthdays=...).
    """

    def __init__(self, duration=BIRTHDAY_BANNER_SECONDS, parsed=None):
        self.duration = duration
        self.parsed = CONFIGURED if parsed is None else parsed
        self._was_idle = False
        self._last = []
        self._started = None

    def restart(self):
        """Show the banner again on the next frame (e.g. a preview)."""
        self._was_idle = False

    def names(self, now, idle, today=None):
        """Names to show right now ([] = no banner). `today` overrides the
        configured birthdays (used by the mockup's preview)."""
        today = birthdays_on(now, self.parsed) if today is None else list(today)

        if idle and today and (not self._was_idle or today != self._last):
            self._started = now
        self._was_idle = idle
        self._last = today if idle else []

        showing = (
            idle and today and self._started is not None
            and (now - self._started).total_seconds() < self.duration
        )
        return today if showing else []
