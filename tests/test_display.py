"""The e-paper wrapper (against a fake Waveshare driver), the dev backends and
the Display facade."""

import subprocess
import sys

import pytest
from PIL import Image, ImageDraw

from eink import HEIGHT, WIDTH
from eink.display import Display, MemoryBackend, PngBackend, make_backend
from eink.epaper import EPaper, full_buffer, pack_region
from eink.refresh import FAST, FULL, NONE, PARTIAL, RefreshPolicy

from tests.conftest import ROOT


class FakeEPD:
    """Records the calls EPaper makes to Waveshare's EPD object."""

    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def _record(self, name, *args):
        self.calls.append((name, *args))
        if name == self.fail:
            raise OSError(f"{name} failed")
        return 0

    def __getattr__(self, name):
        if name in ("init", "init_fast", "init_part", "Clear", "sleep", "ReadBusy",
                    "display", "send_command", "send_data", "send_data2"):
            return lambda *args: self._record(name, *args)
        raise AttributeError(name)

    def names(self):
        return [c[0] for c in self.calls]

    def sent(self):
        """Commands, each with the data bytes sent after it."""
        out = []
        for name, *args in self.calls:
            if name == "send_command":
                out.append([args[0], b""])
            elif name == "send_data":
                out[-1][1] += bytes([args[0]])
            elif name == "send_data2":
                out[-1][1] += bytes(args[0])
        return [tuple(c) for c in out]


def frame(*boxes):
    image = Image.new("1", (WIDTH, HEIGHT), 1)
    draw = ImageDraw.Draw(image)
    for box in boxes:
        draw.rectangle(box, fill=0)
    return image


@pytest.fixture
def fake():
    return FakeEPD()


@pytest.fixture
def panel(fake):
    return EPaper(driver=fake, sleep=lambda s: None)


# --- buffers -----------------------------------------------------------------


def test_full_buffer_is_inverted_msb_first():
    image = frame((0, 0, 0, 0), (9, 1, 9, 1))  # black pixels at (0,0) and (9,1)
    buf = full_buffer(image)
    assert len(buf) == WIDTH * HEIGHT // 8
    assert buf[0] == 0b1000_0000  # 1 = black, leftmost pixel in the top bit
    assert buf[100 + 1] == 0b0100_0000
    assert buf.count(0) == len(buf) - 2


def test_full_buffer_matches_waveshare_getbuffer():
    """Same bytes as the driver's getbuffer(): convert('1'), raw, xor 0xFF."""
    image = frame((3, 4, 200, 7), (400, 100, 799, 479))
    expected = bytearray(image.convert("1").tobytes("raw"))
    for i in range(len(expected)):
        expected[i] ^= 0xFF
    assert full_buffer(image) == bytes(expected)


def test_full_buffer_thresholds_grey_images():
    image = Image.new("L", (WIDTH, HEIGHT), 200)
    image.putpixel((0, 0), 60)
    buf = full_buffer(image)
    assert buf[0] == 0x80 and buf.count(0) == len(buf) - 1  # no dithering


def test_pack_region():
    image = frame((17, 3, 17, 3), (31, 4, 31, 4))
    buf = pack_region(image, (16, 3, 32, 5))
    # Two rows of two bytes, PIL polarity (1 = white), leftmost pixel in the top bit.
    assert buf == bytes([0b1011_1111, 0xFF, 0xFF, 0b1111_1110])


def test_pack_region_full_screen_is_raw_frame():
    image = frame((5, 5, 300, 300))
    assert pack_region(image, (0, 0, WIDTH, HEIGHT)) == image.tobytes("raw")


@pytest.mark.parametrize("box", [(1, 0, 8, 1), (0, 0, 9, 1), (8, 0, 8, 1), (0, 5, 8, 5),
                                 (792, 0, 808, 1), (0, 0, 8, 481)])
def test_pack_region_rejects_bad_windows(box):
    with pytest.raises(ValueError):
        pack_region(frame(), box)


def test_wrong_size_image_rejected(panel):
    with pytest.raises(ValueError):
        panel.show(Image.new("1", (480, 800), 1), FULL)


# --- EPaper against the fake driver -------------------------------------------


def test_first_full_refresh_clears_then_sleeps(panel, fake):
    image = frame((10, 10, 50, 50))
    panel.show(image, FULL)
    assert fake.names() == ["init", "Clear", "display", "sleep"]
    assert fake.calls[2][1] == full_buffer(image)
    fake.calls.clear()
    panel.show(frame(), FULL)
    assert fake.names() == ["init", "display", "sleep"]
    assert set(panel.timings) == {"init", "refresh", "sleep", "total"}


def test_no_clear_on_start(fake):
    panel = EPaper(driver=fake, clear_on_start=False)
    panel.show(frame(), FULL)
    assert fake.names() == ["init", "display", "sleep"]


def test_fast_refresh(panel, fake):
    panel.show(frame(), FULL)
    fake.calls.clear()
    panel.show(frame((1, 1, 2, 2)), FAST)
    assert fake.names() == ["init_fast", "display", "sleep"]


def test_partial_before_anything_shown_is_full(panel, fake):
    panel.show(frame(), PARTIAL, (0, 0, 8, 8))
    assert fake.names()[:2] == ["init", "Clear"]


def test_partial_refresh_window_and_buffers(panel, fake):
    old = frame((100, 100, 120, 120))
    new = frame((100, 100, 120, 120), (203, 50, 210, 60))
    panel.show(old, FULL)
    fake.calls.clear()
    panel.show(new, PARTIAL, (203, 50, 211, 61))  # unsnapped, as from getbbox

    assert fake.names()[0] == "init_part"
    assert fake.names()[-2:] == ["ReadBusy", "sleep"]
    window = (200, 50, 216, 61)  # x snapped outwards to bytes
    assert fake.sent() == [
        (0x50, bytes([0xA9, 0x07])),
        (0x91, b""),
        # x0, x1 - 1, y0, y1 - 1 as big-endian pairs, then "scan whole panel"
        (0x90, bytes([0, 200, 0, 215, 0, 50, 0, 60, 0x01])),
        (0x10, pack_region(old, window)),
        (0x13, pack_region(new, window)),
        (0x12, b""),
    ]
    assert len(pack_region(new, window)) == 2 * 11
    assert panel.current.tobytes() == new.tobytes()


def test_partial_window_at_bottom_right(panel, fake):
    panel.show(frame(), FULL)
    fake.calls.clear()
    new = frame((797, 470, 799, 479))
    panel.show(new, PARTIAL, (797, 470, 800, 480))
    sent = dict(fake.sent())
    assert sent[0x90] == bytes([0x03, 0x18, 0x03, 0x1F, 0x01, 0xD6, 0x01, 0xDF, 0x01])  # 792..799, 470..479
    assert sent[0x13] == pack_region(new, (792, 470, 800, 480))
    assert len(sent[0x13]) == 10


def test_partial_without_bbox_uses_the_change(panel, fake):
    panel.show(frame(), FULL)
    fake.calls.clear()
    panel.show(frame((30, 7, 30, 7)), PARTIAL)
    assert dict(fake.sent())[0x90] == bytes([0, 24, 0, 31, 0, 7, 0, 7, 0x01])


def test_partial_without_change_does_nothing(panel, fake):
    panel.show(frame(), FULL)
    fake.calls.clear()
    panel.show(frame(), PARTIAL)
    assert fake.calls == []


def test_partial_without_old_rewrite(fake):
    panel = EPaper(driver=fake, rewrite_old=False, sleep=lambda s: None)
    panel.show(frame(), FULL)
    fake.calls.clear()
    panel.show(frame((0, 0, 1, 1)), PARTIAL)
    assert [c for c, _ in fake.sent()] == [0x50, 0x91, 0x90, 0x13, 0x12]


def test_failure_sleeps_panel_and_forgets_frame(fake):
    panel = EPaper(driver=fake, sleep=lambda s: None)
    panel.show(frame(), FULL)
    fake.fail = "send_data2"
    fake.calls.clear()
    with pytest.raises(OSError):
        panel.show(frame((0, 0, 1, 1)), PARTIAL)
    assert fake.names()[-1] == "sleep"
    assert panel.current is None
    fake.fail = None
    fake.calls.clear()
    panel.show(frame((0, 0, 1, 1)), PARTIAL)  # unknown panel: full refresh
    assert fake.names()[0] == "init"


def test_init_failure_raises(fake):
    class Failing(FakeEPD):
        def __getattr__(self, name):
            if name == "init":
                return lambda: -1
            return super().__getattr__(name)

    with pytest.raises(RuntimeError):
        EPaper(driver=Failing()).show(frame(), FULL)


def test_clear(panel, fake):
    panel.clear()
    assert fake.names() == ["init", "Clear", "sleep"]
    assert panel.current.tobytes() == frame().tobytes()  # all white


def test_unknown_version_rejected():
    with pytest.raises(ValueError):
        EPaper(version="V3")


def test_close_without_driver_is_noop(panel):
    EPaper().close()  # never loaded the driver: nothing to release
    panel.close()


def test_hardware_libraries_load_lazily():
    """Importing the package, the wrapper and the hardware test must not
    import the Waveshare driver (spidev/gpiozero)."""
    code = (
        "import sys, types; sys.modules['config'] = types.ModuleType('config');"
        "import eink.epaper, eink.display, eink.hwtest, eink.refresh;"
        "eink.epaper.EPaper();"
        "bad = [m for m in sys.modules if m.startswith(('spidev', 'gpiozero', 'eink.waveshare_epd.'))];"
        "assert not bad, bad"
    )
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_hwtest_cycle_against_fake(fake):
    from eink import hwtest

    panel = EPaper(driver=fake, sleep=lambda s: None)
    hwtest.run(panel, partials=2)
    names = fake.names()
    assert [n for n in names if n.startswith("init") or n == "Clear"] == [
        "init", "Clear", "init_fast", "init_part", "init_part", "init", "init", "Clear"]
    assert names.count("sleep") == 6


# --- dev backends and the facade ----------------------------------------------


def test_memory_backend():
    backend = MemoryBackend()
    backend.show(frame(), FULL)
    backend.show(frame((0, 0, 1, 1)), PARTIAL, (0, 0, 8, 2))
    assert backend.version == 2
    assert (backend.refresh, backend.bbox) == (PARTIAL, (0, 0, 8, 2))
    assert backend.png.startswith(b"\x89PNG")
    assert backend.totals == {FULL: 1, FAST: 0, PARTIAL: 1}


def test_png_backend(tmp_path):
    backend = make_backend("png", directory=str(tmp_path / "frames"))
    backend.show(frame(), FULL)
    backend.show(frame((0, 0, 1, 1)), PARTIAL, (0, 0, 8, 2))
    files = sorted(p.name for p in (tmp_path / "frames").iterdir())
    assert files == ["000001-full.png", "000002-partial.png", "latest.png"]
    assert backend.log[1] == ("000002-partial.png", PARTIAL, (0, 0, 8, 2))
    with Image.open(tmp_path / "frames" / "latest.png") as latest:
        assert latest.convert("1").tobytes() == frame((0, 0, 1, 1)).tobytes()


def test_make_backend():
    assert isinstance(make_backend("memory"), MemoryBackend)
    assert isinstance(make_backend("epaper", driver=FakeEPD()), EPaper)
    with pytest.raises(ValueError):
        make_backend("hdmi")


def test_display_facade_pushes_only_changes(tmp_path):
    backend = PngBackend(str(tmp_path))
    display = Display(backend, RefreshPolicy(full_every=10, clock=lambda: 0))
    assert display.update(frame(), "idle").refresh == FULL
    assert display.update(frame(), "idle").refresh == NONE
    d = display.update(frame((40, 40, 41, 41)), "idle")
    assert (d.refresh, d.bbox) == (PARTIAL, (40, 40, 48, 42))
    assert [entry[1:] for entry in backend.log] == [(FULL, None), (PARTIAL, (40, 40, 48, 42))]


def test_display_facade_with_epaper(fake):
    display = Display(EPaper(driver=fake, sleep=lambda s: None),
                      RefreshPolicy(full_every=10, clock=lambda: 0))
    display.update(frame(), "idle")
    display.update(frame((40, 40, 41, 41)), "idle")
    assert dict(fake.sent())[0x90] == bytes([0, 40, 0, 47, 0, 40, 0, 41, 0x01])


def test_display_backend_failure_forces_full_next(fake):
    fake.fail = "display"
    display = Display(EPaper(driver=fake), RefreshPolicy(clock=lambda: 0))
    with pytest.raises(OSError):
        display.update(frame(), "idle")
    fake.fail = None
    assert display.update(frame(), "idle").refresh == FULL


def test_mockup_uses_the_shared_policy():
    from datetime import datetime

    from mockup.server import Mockup

    mockup = Mockup()
    mockup.now = lambda: datetime(2026, 6, 1, 12, 0)
    mockup.configure({"count": 0, "full_every": 3})
    first = mockup.state()
    assert (first["refresh"], first["mode"], first["version"]) == (FULL, "idle", 1)
    assert mockup.display.policy.full_every == 3
    assert mockup.state()["version"] == 1  # nothing changed: no push
    mockup.configure({"force_fast": True})
    assert mockup.state()["refresh"] == FAST
    mockup.configure({"fast_flights": True})
    assert mockup.state()["fast_flights"] is True
