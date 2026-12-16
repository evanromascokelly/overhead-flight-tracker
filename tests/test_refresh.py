"""The refresh policy: when to push a frame, and with which refresh."""

import pytest
from PIL import Image, ImageDraw

from eink import HEIGHT, WIDTH
from eink.refresh import FAST, FULL, NONE, PARTIAL, RefreshPolicy, changed_bbox, snap_bbox


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def frame(*boxes):
    image = Image.new("1", (WIDTH, HEIGHT), 1)
    draw = ImageDraw.Draw(image)
    for box in boxes:
        draw.rectangle(box, fill=0)
    return image


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def policy(clock):
    return RefreshPolicy(full_every=3, full_interval=3600, fast_flights=False, clock=clock)


def test_startup_is_full(policy):
    d = policy.decide(frame(), "idle")
    assert (d.refresh, d.bbox, d.reason) == (FULL, None, "startup")
    assert d.push


def test_unchanged_frame_is_not_pushed(policy):
    policy.decide(frame((10, 10, 20, 20)), "idle")
    d = policy.decide(frame((10, 10, 20, 20)), "idle")
    assert d.refresh == NONE and not d.push


def test_change_is_partial_with_snapped_box(policy):
    policy.decide(frame(), "idle")
    # PIL rectangles include their end pixel: pixels 13..21 x 5..9 change.
    d = policy.decide(frame((13, 5, 21, 9)), "idle")
    assert d.refresh == PARTIAL
    assert d.bbox == (8, 5, 24, 10)


def test_mode_switch_is_full(policy):
    policy.decide(frame(), "idle")
    d = policy.decide(frame((0, 0, 5, 5)), "flights")
    assert (d.refresh, d.reason) == (FULL, "mode")
    d = policy.decide(frame((0, 0, 9, 5)), "flights")
    assert d.refresh == PARTIAL
    d = policy.decide(frame(), "idle")
    assert (d.refresh, d.reason) == (FULL, "mode")


def test_nth_partial_becomes_full(policy):
    policy.decide(frame(), "idle")
    refreshes = [policy.decide(frame((i, 0, i, 0)), "idle").refresh for i in range(1, 9)]
    # full_every=3: three partials, then a full, and the count starts over.
    assert refreshes == [PARTIAL, PARTIAL, PARTIAL, FULL, PARTIAL, PARTIAL, PARTIAL, FULL]


def test_unchanged_frames_dont_count_as_partials(policy):
    policy.decide(frame(), "idle")
    for i in range(1, 4):
        policy.decide(frame((i, 0, i, 0)), "idle")
        policy.decide(frame((i, 0, i, 0)), "idle")
    assert policy.partials == 3


def test_hourly_full_refresh(policy, clock):
    policy.decide(frame(), "idle")
    clock.t += 1800
    assert policy.decide(frame((1, 1, 1, 1)), "idle").refresh == PARTIAL
    clock.t += 1799
    assert policy.decide(frame((2, 1, 2, 1)), "idle").refresh == PARTIAL
    clock.t += 1  # an hour since the startup full refresh
    d = policy.decide(frame((3, 1, 3, 1)), "idle")
    assert (d.refresh, d.reason) == (FULL, "interval")
    clock.t += 1
    assert policy.decide(frame((4, 1, 4, 1)), "idle").refresh == PARTIAL


def test_hourly_full_refresh_even_if_unchanged(policy, clock):
    policy.decide(frame(), "idle")
    clock.t += 3600
    assert policy.decide(frame(), "idle").refresh == FULL
    assert policy.decide(frame(), "idle").refresh == NONE


def test_counter_full_resets_hourly_timer(policy, clock):
    policy.decide(frame(), "idle")
    for i in range(1, 4):
        policy.decide(frame((i, 0, i, 0)), "idle")
    clock.t += 3000
    assert policy.decide(frame((9, 0, 9, 0)), "idle").refresh == FULL  # count
    clock.t += 3000  # 6000 s since startup, 3000 since the last full
    assert policy.decide(frame((10, 0, 10, 0)), "idle").refresh == PARTIAL


def test_force(policy):
    policy.decide(frame(), "idle")
    assert policy.decide(frame(), "idle", force=FULL).refresh == FULL
    assert policy.decide(frame(), "idle", force=FAST).refresh == FAST
    with pytest.raises(ValueError):
        policy.decide(frame(), "idle", force=PARTIAL)


def test_reset_gives_full(policy):
    policy.decide(frame(), "idle")
    policy.reset()
    assert policy.decide(frame(), "idle").refresh == FULL


def test_fast_flights(clock):
    policy = RefreshPolicy(full_every=2, full_interval=3600, fast_flights=True, clock=clock)
    assert policy.decide(frame(), "flights").refresh == FULL  # startup stays full
    assert policy.decide(frame((1, 0, 1, 0)), "idle").refresh == FULL  # to idle: full
    d = policy.decide(frame((2, 0, 2, 0)), "flights")
    assert (d.refresh, d.bbox) == (FAST, None)
    assert policy.decide(frame((3, 0, 3, 0)), "flights").refresh == PARTIAL
    assert policy.decide(frame((4, 0, 4, 0)), "flights").refresh == PARTIAL
    assert policy.decide(frame((5, 0, 5, 0)), "flights").refresh == FAST  # count
    clock.t += 3600
    assert policy.decide(frame((6, 0, 6, 0)), "flights").refresh == FULL  # hourly stays full


def test_fast_does_not_reset_hourly_timer(clock):
    policy = RefreshPolicy(full_every=1, full_interval=3600, fast_flights=True, clock=clock)
    policy.decide(frame(), "flights")
    clock.t += 3599
    policy.decide(frame((1, 0, 1, 0)), "flights")  # partial
    assert policy.decide(frame((2, 0, 2, 0)), "flights").refresh == FAST
    clock.t += 1
    assert policy.decide(frame((3, 0, 3, 0)), "flights").refresh == FULL


def test_config_defaults():
    policy = RefreshPolicy()
    assert (policy.full_every, policy.full_interval, policy.fast_flights) == (10, 3600, False)


@pytest.mark.parametrize(
    "box, snapped",
    [
        ((0, 0, 1, 1), (0, 0, 8, 1)),
        ((8, 3, 16, 4), (8, 3, 16, 4)),  # already aligned
        ((7, 0, 9, 480), (0, 0, 16, 480)),
        ((793, 470, 800, 480), (792, 470, 800, 480)),  # right/bottom edges
        ((795, 0, 799, 1), (792, 0, 800, 1)),
        ((790, 0, 805, 490), (784, 0, 800, 480)),  # clamped to the screen
        ((-3, -1, 5, 2), (0, 0, 8, 2)),
    ],
)
def test_snap_bbox(box, snapped):
    assert snap_bbox(box) == snapped


def test_change_at_right_edge(policy):
    policy.decide(frame(), "idle")
    d = policy.decide(frame((797, 479, 799, 479)), "idle")
    assert d.bbox == (792, 479, 800, 480)


def test_changed_bbox_ignores_mode():
    a = frame((5, 5, 6, 6))
    assert changed_bbox(a, a.convert("L")) is None
    assert changed_bbox(a, frame()) == (5, 5, 7, 7)
