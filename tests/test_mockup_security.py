"""The mockup server only answers localhost names and its own page."""

from email.message import Message

import pytest

from mockup import server


@pytest.mark.parametrize(
    "host, ok",
    [("localhost:8080", True), ("localhost", True), ("127.0.0.1:8080", True),
     ("[::1]:8080", True), ("LOCALHOST:8080", True),
     ("evil.example:8080", False), ("192.168.1.20:8080", False),
     ("", False), (None, False), ("[bad", False)],
)
def test_host_allowed(host, ok):
    assert server.host_allowed(host, server.LOCAL_HOSTS) is ok


def test_extra_allowed_host():
    assert server.host_allowed("pi-desk.local:8080", server.LOCAL_HOSTS | {"pi-desk.local"})


@pytest.mark.parametrize(
    "origin, ok",
    [(None, True), ("", True), ("http://localhost:8080", True), ("http://[::1]:8080", True),
     ("https://evil.example", False), ("http://evil.example", False), ("null", False),
     ("file://", False)],
)
def test_origin_allowed(origin, ok):
    assert server.origin_allowed(origin, server.LOCAL_HOSTS) is ok


class FakeMockup:
    def __init__(self):
        import threading

        self.lock = threading.Lock()
        self.configured = []

    def configure(self, body):
        self.configured.append(body)

    def tick(self):
        pass

    def state(self):
        return {}


def request(monkeypatch, method, headers, body=b"{}"):
    import io

    mockup = FakeMockup()
    monkeypatch.setattr(server, "MOCKUP", mockup)
    handler = server.Handler.__new__(server.Handler)
    handler.path = "/api/config"
    handler.headers = Message()
    for name, value in headers.items():
        handler.headers[name] = value
    handler.headers["Content-Length"] = str(len(body))
    handler.rfile = io.BytesIO(body)
    sent = []
    handler._send = lambda status, data, content_type: sent.append(status)
    getattr(handler, "do_" + method)()
    return sent[0], mockup.configured


JSON = {"Host": "localhost:8080", "Content-Type": "application/json"}


def test_page_post_accepted(monkeypatch):
    status, configured = request(monkeypatch, "POST", {**JSON, "Origin": "http://localhost:8080"})
    assert status == 200 and configured == [{}]


@pytest.mark.parametrize(
    "headers",
    [{**JSON, "Host": "evil.example"},
     {**JSON, "Origin": "https://evil.example"},
     {**JSON, "Content-Type": "text/plain"},
     {"Host": "localhost:8080", "Content-Type": "application/x-www-form-urlencoded"}],
)
def test_untrusted_post_refused(monkeypatch, headers):
    status, configured = request(monkeypatch, "POST", headers)
    assert status == 403 and configured == []


def test_get_with_foreign_host_refused(monkeypatch):
    status, _ = request(monkeypatch, "GET", {"Host": "rebind.example:8080"})
    assert status == 403


def test_live_source_that_cant_start_is_shown(monkeypatch):
    """E.g. FlightRadarAPI not installed: an error in the page, not a crash."""
    mockup = server.Mockup()

    def missing():
        raise ModuleNotFoundError("No module named 'FlightRadarAPI'")

    monkeypatch.setattr(mockup, "_make_overhead", missing)
    mockup.configure({"source": "live"})
    mockup.tick()
    state = mockup.state()
    assert "FlightRadarAPI" in state["live_error"]
    assert state["banner_seconds"] == mockup.birthday_banner.duration
