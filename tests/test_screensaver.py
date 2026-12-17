"""The screensaver: picture processing and caching, rotation, the app and
the refresh policy."""

import logging
import os
import random

import pytest
from PIL import Image, ImageDraw
from samples import AIRLINE, NOW, weather
from test_app import Clock, FakeSource, make_app

from eink import HEIGHT, WIDTH, render, screensaver
from eink.birthdays import BirthdayBanner
from eink.refresh import FULL, NONE, PARTIAL, RefreshPolicy
from eink.screensaver import Library, Screensaver, caption_for, prepare, prettify

SIZE = render.screensaver_size()


def gradient(size=(400, 300), dark=False):
    image = Image.new("L", size)
    draw = ImageDraw.Draw(image)
    for x in range(size[0]):
        draw.line((x, 0, x, size[1]), fill=int(255 * x / size[0]) // (2 if dark else 1))
    return image


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "pictures"
    d.mkdir()
    for name in ("a_plane.png", "b-plane.jpg", "c_747-400.png"):
        gradient().convert("RGB").save(d / name)
    return d


def library(folder, **kw):
    return Library(str(folder), SIZE, **kw)


# --- processing -------------------------------------------------------------------


@pytest.mark.parametrize("fit", ["cover", "contain"])
def test_prepare_makes_a_dithered_1bit_picture_of_the_right_size(fit):
    out = prepare(gradient((1000, 300)), SIZE, fit)
    assert out.mode == "1" and out.size == SIZE
    # Dithered, not thresholded: the middle of a ramp is a mix of black and white.
    mid = out.crop((SIZE[0] // 2 - 20, SIZE[1] // 2 - 20, SIZE[0] // 2 + 20, SIZE[1] // 2 + 20))
    black = mid.convert("L").histogram()[0]
    assert 200 < black < 1400


def test_contain_pads_with_white_and_cover_fills():
    wide = Image.new("L", (1600, 200), 0)  # black panorama
    contained = prepare(wide, SIZE, "contain").convert("L")
    assert contained.getpixel((SIZE[0] // 2, 5)) == 255  # white above the picture
    assert contained.getpixel((SIZE[0] // 2, SIZE[1] // 2)) == 0
    covered = prepare(wide, SIZE, "cover").convert("L")
    assert covered.getextrema() == (0, 0)


def test_transparency_goes_on_white():
    clear = Image.new("RGBA", (400, 300), (0, 0, 0, 0))
    assert prepare(clear, SIZE).convert("L").getextrema() == (255, 255)


def test_exif_rotation_is_applied():
    tall = Image.new("L", (300, 600), 255)
    ImageDraw.Draw(tall).rectangle((0, 0, 300, 300), fill=0)  # top half black
    exif = Image.Exif()
    exif[0x0112] = 6  # stored rotated: display turned 90 degrees clockwise
    sideways = tall.copy()
    sideways.info["exif"] = exif.tobytes()
    sideways.getexif()[0x0112] = 6
    out = prepare(sideways, SIZE, "contain").convert("L")
    # Turned clockwise, the black top half ends up on the right.
    assert out.getpixel((SIZE[0] // 2 + 60, SIZE[1] // 2)) == 0
    assert out.getpixel((SIZE[0] // 2 - 60, SIZE[1] // 2)) == 255


def test_prettify():
    assert prettify("boeing_747-landing") == "Boeing 747 landing"
    assert prettify("c_747-400") == "C 747-400"
    assert prettify("  spirit__of_st-louis ") == "Spirit of st louis"


def test_sidecar_caption(folder):
    (folder / "a_plane.txt").write_text("Wright Flyer, 1903\n\nPublic domain (LOC)\n")
    assert caption_for(str(folder / "a_plane.png")) == "Wright Flyer, 1903  ·  Public domain (LOC)"
    assert caption_for(str(folder / "b-plane.jpg")) == "B plane"


def test_library_lists_images_only(folder):
    (folder / "notes.txt").write_text("hi")
    (folder / ".hidden.png").write_bytes(b"")
    (folder / "sub.png").mkdir()
    assert library(folder).names() == ["a_plane.png", "b-plane.jpg", "c_747-400.png"]
    assert Library(str(folder / "missing"), SIZE).names() == []


def test_pictures_are_processed_once_and_cached(folder, monkeypatch):
    lib = library(folder)
    calls = []
    real = screensaver.prepare
    monkeypatch.setattr(screensaver, "prepare", lambda *a: calls.append(1) or real(*a))
    first = lib.load("a_plane.png")
    assert first.image.mode == "1" and first.image.size == SIZE and first.caption == "A plane"
    assert os.path.exists(lib.cache_path("a_plane.png"))
    again = library(folder).load("a_plane.png")  # a fresh library reads the cache
    assert len(calls) == 1
    assert again.image.tobytes() == first.image.tobytes()

    library(folder, fit="contain").load("a_plane.png")  # other settings: new entry
    assert len(calls) == 2
    gradient(dark=True).save(folder / "a_plane.png")  # file changed: reprocessed
    os.utime(folder / "a_plane.png", ns=(1, 1))
    lib.load("a_plane.png")
    assert len(calls) == 3


def test_warm_processes_everything_and_prunes_stale_cache(folder):
    lib = library(folder)
    stale = os.path.join(lib.cache_dir, "0123456789abcdef0123.png")
    os.makedirs(lib.cache_dir)
    Image.new("1", SIZE).save(stale)
    lib.warm()
    cached = sorted(os.listdir(lib.cache_dir))
    assert len(cached) == 3 and not os.path.exists(stale)
    assert sorted(os.path.basename(lib.cache_path(n)) for n in lib.names()) == cached


def test_bad_files_are_skipped_and_logged_once(folder, caplog, monkeypatch):
    (folder / "broken.jpg").write_bytes(b"not a jpeg at all")
    lib = library(folder)
    with caplog.at_level(logging.WARNING, logger="flight-tracker"):
        assert lib.load("broken.jpg") is None
        assert lib.load("broken.jpg") is None
    assert caplog.text.count("skipping broken.jpg") == 1
    assert lib.load("missing.png") is None


def test_huge_images_are_skipped(folder, caplog):
    lib = library(folder, max_pixels=100 * 100)
    with caplog.at_level(logging.WARNING, logger="flight-tracker"):
        assert lib.load("a_plane.png") is None
    assert "pixel limit" in caplog.text


def test_a_corrupt_cache_file_is_redone(folder):
    lib = library(folder)
    lib.load("a_plane.png")
    with open(lib.cache_path("a_plane.png"), "wb") as f:
        f.write(b"garbage")
    assert lib.load("a_plane.png").image.size == SIZE


# --- rotation -----------------------------------------------------------------


class StubLibrary:
    def __init__(self, names, bad=()):
        self._names = list(names)
        self.bad = set(bad)

    def names(self):
        return list(self._names)

    def load(self, name):
        if name in self.bad:
            return None
        return screensaver.Picture(name, Image.new("1", SIZE, 1), name.upper())


def saver(names=("a", "b", "c"), idle=300, interval=300, bad=(), seed=0):
    t = {"now": 0.0}
    s = Screensaver(StubLibrary(names, bad), weather_interval=idle, interval=interval,
                    clock=lambda: t["now"], rng=random.Random(seed))
    return s, t


def test_rotation_alternates_weather_and_pictures():
    s, t = saver()
    shown = []
    for second in range(0, 1801, 10):
        t["now"] = second
        p = s.picture(idle=True)
        shown.append((second, p.name if p else None))
    seen = dict(shown)
    assert seen[0] is None and seen[290] is None  # weather for 5 minutes
    assert seen[300] is not None and seen[590] == seen[300]  # a picture for 5 minutes
    assert seen[600] is None and seen[890] is None  # weather again
    assert seen[900] not in (None, seen[300])  # the next picture
    assert seen[1500] not in (None, seen[300], seen[900])
    assert s.shown == 3


def test_flights_interrupt_and_idle_restarts_with_weather():
    s, t = saver()
    t["now"] = 0
    s.picture(idle=True)
    t["now"] = 300
    assert s.picture(idle=True) is not None
    t["now"] = 310
    assert s.picture(idle=False) is None
    t["now"] = 320
    assert s.picture(idle=True) is None  # weather first
    t["now"] = 619
    assert s.picture(idle=True) is None
    t["now"] = 620
    assert s.picture(idle=True) is not None


def test_birthday_banner_wins():
    s, t = saver(idle=10, interval=60)
    t["now"] = 0
    assert s.picture(idle=True, banner=True) is None
    t["now"] = 15
    assert s.picture(idle=True, banner=True) is None  # banner up: no picture yet
    t["now"] = 20
    assert s.picture(idle=True, banner=False) is not None  # banner down, weather time over
    t["now"] = 25
    assert s.picture(idle=True, banner=True) is None  # e.g. midnight: banner takes over
    assert s.phase == screensaver.WEATHER


def test_no_repeats_until_all_shown():
    s, t = saver(names=list("abcdefg"), idle=0, interval=1, seed=3)
    order = []
    for second in range(0, 70):
        t["now"] = second
        p = s.picture(idle=True)
        if not order or order[-1] != p.name:
            order.append(p.name)
    assert len(order) >= 63
    for i in range(0, 63, 7):
        assert sorted(order[i:i + 7]) == list("abcdefg")
    assert all(a != b for a, b in zip(order, order[1:]))  # not even across rounds


def test_new_and_removed_pictures():
    s, t = saver(names=["a", "b"], idle=0, interval=1)
    lib = s.library
    t["now"] = 0
    first = s.picture(idle=True).name
    lib._names.remove("b" if first == "a" else "a")  # the other one is deleted
    lib._names.append("z")
    names = set()
    for second in range(1, 6):
        t["now"] = second
        names.add(s.picture(idle=True).name)
    assert names == {first, "z"}


def test_bad_pictures_are_skipped_and_none_usable_means_weather():
    s, t = saver(names=["a", "b", "c"], bad={"a", "b"}, idle=0, interval=1)
    for second in range(5):
        t["now"] = second
        assert s.picture(idle=True).name == "c"
    s, t = saver(names=["a"], bad={"a"}, idle=10)
    for second in range(0, 60, 5):
        t["now"] = second
        assert s.picture(idle=True) is None
    s, t = saver(names=[], idle=10)
    t["now"] = 100
    assert s.picture(idle=True) is None


def test_skip_shows_the_next_picture_now():
    s, t = saver()
    t["now"] = 0
    assert s.picture(idle=True) is None
    s.skip()
    first = s.picture(idle=True)
    s.skip()
    assert s.picture(idle=True).name != first.name


def test_from_settings_is_off_by_default():
    from eink import settings

    assert settings.SCREENSAVER_ENABLED is False
    assert screensaver.from_settings(settings, SIZE) is None


# --- rendering ------------------------------------------------------------------


@pytest.mark.parametrize("bar", ["bottom", "top"])
def test_render_screensaver_bar(drawn, bar):
    picture = Image.new("1", SIZE, 1)
    frame = render.render([], NOW, weather(), picture=picture, caption="Runway at dusk", bar=bar)
    assert frame.mode == "1" and frame.size == (WIDTH, HEIGHT)
    top = 0 if bar == "top" else HEIGHT - render.HEADER_H
    texts = [t["text"] for t in drawn.text_in(top, top + render.HEADER_H)]
    assert texts == ["Runway at dusk", "12:58 PM", "9°"]
    assert frame.convert("L").getpixel((4, top + 4)) == 0  # black bar
    assert frame.convert("L").getpixel((4, render.HEADER_H + 10 if bar == "top" else 10)) == 255


def test_long_captions_are_truncated_before_the_temperature(drawn):
    render.render([], NOW, weather(), picture=Image.new("1", SIZE, 1), caption="Very long " * 20)
    bar = drawn.text_in(HEIGHT - render.HEADER_H, HEIGHT)
    caption = next(t for t in bar if t["text"].startswith("Very"))
    temp = next(t for t in bar if t["text"] == "9°")
    assert caption["text"].endswith("…") and caption["box"][2] < temp["box"][0]


def test_notice_replaces_the_caption(drawn):
    render.render([], NOW, None, picture=Image.new("1", SIZE, 1), caption="Runway",
                  notice="Flight data delayed")
    assert "Flight data delayed" in [t["text"] for t in drawn.texts]


def test_screensaver_off_leaves_the_idle_screen_alone():
    a = render.render([], NOW, weather())
    b = render.render([], NOW, weather(), picture=None, caption="x", bar="top")
    assert a.tobytes() == b.tobytes()


# --- refresh policy -------------------------------------------------------------


def test_policy_full_on_new_picture_partial_within_one():
    t = {"now": 0.0}
    policy = RefreshPolicy(full_every=10, full_interval=3600, fast_flights=False,
                           clock=lambda: t["now"])
    pic_a = Image.new("1", SIZE, 1)
    pic_b = Image.new("1", SIZE, 0)
    frame = lambda pic, minute: render.render(  # noqa: E731
        [], NOW.replace(minute=minute), None, picture=pic, caption="A")
    policy.decide(render.render([], NOW, None), "idle")
    d = policy.decide(frame(pic_a, 1), "screensaver", scene="a")
    assert (d.refresh, d.reason) == (FULL, "mode")
    d = policy.decide(frame(pic_a, 2), "screensaver", scene="a")
    assert d.refresh == PARTIAL and d.bbox[1] >= HEIGHT - render.HEADER_H  # just the bar
    assert policy.decide(frame(pic_a, 2), "screensaver", scene="a").refresh == NONE
    d = policy.decide(frame(pic_b, 2), "screensaver", scene="b")
    assert (d.refresh, d.reason) == (FULL, "scene")
    d = policy.decide(render.render([], NOW, None), "idle")
    assert (d.refresh, d.reason) == (FULL, "mode")


# --- the app ------------------------------------------------------------------


def app_with_saver(clock, folder, source=None, banner=None, idle=300, interval=300):
    saver_ = Screensaver(library(folder), weather_interval=idle, interval=interval,
                         clock=clock.monotonic, rng=random.Random(1))
    renders = []
    a, screen = make_app(clock, source or FakeSource(auto=[]), renders=renders,
                         screensaver=saver_, banner=banner)
    return a, screen, renders


def test_app_cycle(folder):
    clock = Clock(NOW.replace(second=0))
    source = FakeSource(auto=[])
    a, screen, renders = app_with_saver(clock, folder, source)
    assert a.step().refresh == FULL and a.display.policy.mode == "idle"
    for _ in range(299):
        clock.advance(1)
        a.step()
    assert a.display.policy.mode == "idle"
    clock.advance(1)
    d = a.step()  # 5 minutes: the first picture
    assert (d.refresh, d.reason) == (FULL, "mode") and a.display.policy.mode == "screensaver"
    assert renders[-1]["picture"] is not None and renders[-1]["caption"]
    first = a.display.policy.scene

    clock.advance(60)
    d = a.step()  # the clock in the bar moves on
    assert d.refresh == PARTIAL and d.bbox[1] >= HEIGHT - render.HEADER_H

    for _ in range(240):
        clock.advance(1)
        a.step()
    assert a.display.policy.mode == "idle"  # back to the weather after 5 minutes
    for _ in range(300):
        clock.advance(1)
        a.step()
    assert a.display.policy.mode == "screensaver" and a.display.policy.scene != first
    assert a.screensaver.shown == 2


def test_app_flights_interrupt_and_idle_restarts_with_weather(folder):
    clock = Clock(NOW.replace(second=0))
    source = FakeSource(auto=[])
    a, screen, renders = app_with_saver(clock, folder, source, idle=10, interval=600)
    a.step()
    clock.advance(10)
    a.step()
    assert a.display.policy.mode == "screensaver"
    source.auto = [AIRLINE]
    clock.advance(20)  # next fetch (t=30) brings a flight
    d = a.step()
    assert (d.refresh, a.display.policy.mode) == (FULL, "flights")
    source.auto = []
    clock.advance(30)
    a.step()
    assert a.display.policy.mode == "idle"  # weather first, not straight back to a picture


def test_app_birthday_banner_comes_first(folder):
    clock = Clock(NOW.replace(second=0))
    banner = BirthdayBanner(duration=20, parsed=[("Alex", (NOW.month, NOW.day))])
    a, screen, renders = app_with_saver(clock, folder, banner=banner, idle=5, interval=600)
    for _ in range(20):  # t = 0..19: the banner, well past the 5 s of weather
        a.step()
        assert renders[-1]["picture"] is None and renders[-1]["birthdays"] == ["Alex"]
        clock.advance(1)
    a.step()  # t = 20: banner down, straight to a picture
    assert a.display.policy.mode == "screensaver" and renders[-1]["birthdays"] == []


def test_app_without_screensaver_never_shows_pictures(folder):
    clock = Clock(NOW.replace(second=0))
    renders = []
    a, _ = make_app(clock, FakeSource(auto=[]), renders=renders)
    for _ in range(1200):
        a.step()
        clock.advance(1)
    assert a.display.policy.mode == "idle"
    assert all(r["picture"] is None for r in renders)
