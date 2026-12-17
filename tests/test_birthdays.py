from datetime import date, datetime, timedelta

import pytest

from eink import birthdays as bday
from eink.birthdays import BirthdayBanner


@pytest.mark.parametrize(
    "text",
    [
        "March 14",
        "Mar 14",
        "march 14",
        "14 March",
        "14 Mar",
        "03-14",
        "3-14",
        "3/14",
        "03/14",
        "March 14th",
        "14th March",
        "March 14, 1990",
        "March 14 1990",
        "1990-03-14",
        "  March 14  ",
    ],
)
def test_parse_day_formats(text):
    assert bday.parse_day(text) == (3, 14)


@pytest.mark.parametrize(
    "text, expected",
    [("Feb 29", (2, 29)), ("1st Jan", (1, 1)), ("Dec 2nd", (12, 2)), ("Aug 23rd", (8, 23))],
)
def test_parse_day_other_dates(text, expected):
    assert bday.parse_day(text) == expected


@pytest.mark.parametrize("text", ["", "Smarch 14", "13-45", "Feb 30", "tomorrow", None])
def test_parse_day_rejects_bad_dates(text):
    with pytest.raises(ValueError):
        bday.parse_day(text)


def test_parse_birthdays_skips_and_reports_bad_dates(capsys):
    parsed = bday.parse_birthdays({"Alex": "March 14", "Sam": "Smarch 3", "Jo": "12-16"})
    assert parsed == [("Alex", (3, 14)), ("Jo", (12, 16))]
    assert "Sam" in capsys.readouterr().err


def test_parse_birthdays_empty():
    assert bday.parse_birthdays(None) == []
    assert bday.parse_birthdays({}) == []


def test_birthdays_on():
    parsed = bday.parse_birthdays({"Alex": "March 14", "Sam": "Mar 14", "Jo": "Dec 16"})
    assert bday.birthdays_on(date(2027, 3, 14), parsed) == ["Alex", "Sam"]
    assert bday.birthdays_on(datetime(2027, 12, 16, 23, 59), parsed) == ["Jo"]
    assert bday.birthdays_on(date(2027, 3, 15), parsed) == []


def test_feb_29_shown_on_feb_28_in_non_leap_years():
    parsed = bday.parse_birthdays({"Leap": "Feb 29", "Eve": "Feb 28"})
    assert bday.birthdays_on(date(2027, 2, 28), parsed) == ["Leap", "Eve"]
    assert bday.birthdays_on(date(2027, 3, 1), parsed) == []
    # Leap year: on the real day only.
    assert bday.birthdays_on(date(2028, 2, 28), parsed) == ["Eve"]
    assert bday.birthdays_on(date(2028, 2, 29), parsed) == ["Leap"]
    assert bday.birthdays_on(date(2100, 2, 28), parsed) == ["Leap", "Eve"]  # not a leap year


@pytest.mark.parametrize(
    "names, expected",
    [
        ([], ""),
        (["Alex"], "Alex"),
        (["Alex", "Sam"], "Alex & Sam"),
        (["Alex", "Sam", "Jo"], "Alex, Sam & Jo"),
        (["A", "B", "C", "D"], "A, B, C & D"),
    ],
)
def test_join_names(names, expected):
    assert bday.join_names(names) == expected


# --- BirthdayBanner timing ---------------------------------------------------

PARSED = [("Alex", (12, 16))]
MORNING = datetime(2026, 12, 16, 9, 0, 0)


def s(seconds, start=MORNING):
    return start + timedelta(seconds=seconds)


def test_banner_shows_for_duration_when_idle_screen_appears():
    banner = BirthdayBanner(duration=20, parsed=PARSED)
    assert banner.names(s(0), idle=True) == ["Alex"]
    assert banner.names(s(10), idle=True) == ["Alex"]
    assert banner.names(s(19.9), idle=True) == ["Alex"]
    assert banner.names(s(20), idle=True) == []


def test_banner_does_not_repeat_while_idle():
    banner = BirthdayBanner(duration=20, parsed=PARSED)
    banner.names(s(0), idle=True)
    for t in (20, 60, 600, 3600, 4 * 3600):
        assert banner.names(s(t), idle=True) == []


def test_banner_shows_again_after_flights_come_and_go():
    banner = BirthdayBanner(duration=20, parsed=PARSED)
    banner.names(s(0), idle=True)
    assert banner.names(s(30), idle=True) == []
    assert banner.names(s(40), idle=False) == []  # flights overhead
    assert banner.names(s(70), idle=False) == []
    assert banner.names(s(100), idle=True) == ["Alex"]  # last flight left
    assert banner.names(s(119), idle=True) == ["Alex"]
    assert banner.names(s(120), idle=True) == []


def test_banner_never_shows_with_flights_on_screen():
    banner = BirthdayBanner(duration=20, parsed=PARSED)
    assert banner.names(s(0), idle=False) == []
    assert banner.names(s(5), idle=True) == ["Alex"]


def test_banner_starts_at_midnight_when_birthday_begins_while_idle():
    banner = BirthdayBanner(duration=20, parsed=PARSED)
    before = datetime(2026, 12, 15, 23, 59, 30)
    assert banner.names(before, idle=True) == []
    assert banner.names(s(20, before), idle=True) == []
    midnight = datetime(2026, 12, 16, 0, 0, 0)
    assert banner.names(midnight, idle=True) == ["Alex"]
    assert banner.names(s(19, midnight), idle=True) == ["Alex"]
    assert banner.names(s(20, midnight), idle=True) == []


def test_banner_ends_with_the_birthday():
    banner = BirthdayBanner(duration=20, parsed=PARSED)
    late = datetime(2026, 12, 16, 23, 59, 50)
    assert banner.names(late, idle=True) == ["Alex"]
    assert banner.names(s(10, late), idle=True) == []  # Dec 17


def test_banner_no_birthday_today():
    banner = BirthdayBanner(duration=20, parsed=PARSED)
    assert banner.names(datetime(2026, 12, 17, 9), idle=True) == []


def test_banner_restart_and_today_override():
    banner = BirthdayBanner(duration=20, parsed=[])
    assert banner.names(s(0), idle=True) == []
    assert banner.names(s(1), idle=True, today=["Sam", "Jo"]) == ["Sam", "Jo"]
    assert banner.names(s(30), idle=True, today=["Sam", "Jo"]) == []
    banner.restart()
    assert banner.names(s(31), idle=True, today=["Sam", "Jo"]) == ["Sam", "Jo"]


def test_banner_defaults_to_configured_birthdays(monkeypatch):
    monkeypatch.setattr(bday, "CONFIGURED", PARSED)
    assert BirthdayBanner(duration=20).names(MORNING, idle=True) == ["Alex"]
