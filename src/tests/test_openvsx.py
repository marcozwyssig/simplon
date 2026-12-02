"""si#549: the Open VSX read-back answers ABSENT, PRESENT or UNKNOWN, and never lets a failure read as absent."""
from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from simplon.adapters import openvsx

DIGEST = "36194b35826bc8a291bfea8f58e8fdea94f6c1f92241ea848a9dbbaf39760b43"


class _Registry(ThreadingHTTPServer):
    #: path -> (status, body, headers); a handler reads it per request
    routes: dict[str, tuple[int, bytes, dict[str, str]]]
    #: how many times /api/... answered, to script "absent twice, then present"
    script: list[tuple[int, bytes, dict[str, str]]]


class _Handler(BaseHTTPRequestHandler):
    server: _Registry

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/api/") and self.server.script:
            status, body, headers = self.server.script.pop(0) if len(self.server.script) > 1 else self.server.script[0]
        else:
            status, body, headers = self.server.routes.get(self.path, (404, b"", {}))
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


def _meta(base: str) -> bytes:
    return ('{"files": {"sha256": "%s/redirect"}}' % base).encode()


@pytest.fixture
def server() -> Iterator[tuple[_Registry, str]]:
    srv = _Registry(("127.0.0.1", 0), _Handler)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    srv.script = []
    srv.routes = {
        "/api/zwyssig/firn/0.21.0": (200, _meta(base), {}),
        "/redirect": (302, b"", {"Location": base + "/digest"}),
        "/digest": (200, (DIGEST + "\n").encode(), {}),
    }
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield srv, base
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_published_version_is_present_with_its_digest(server: tuple[_Registry, str]) -> None:
    _, base = server
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base)
    assert found.state is openvsx.State.PRESENT and found.sha256 == DIGEST


def test_an_uppercase_digest_is_returned_lowercase(server: tuple[_Registry, str]) -> None:
    srv, base = server
    srv.routes["/digest"] = (200, DIGEST.upper().encode(), {})
    assert openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base).sha256 == DIGEST


def test_a_missing_version_is_absent(server: tuple[_Registry, str]) -> None:
    _, base = server
    found = openvsx.lookup("zwyssig", "firn", "9.9.9", registry=base)
    assert found.state is openvsx.State.ABSENT and found.sha256 == ""


def test_an_unreachable_registry_is_unknown_not_absent() -> None:
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry="http://127.0.0.1:1", timeout=2)
    assert found.state is openvsx.State.UNKNOWN and "127.0.0.1:1" in found.reason


def test_a_server_error_is_unknown(server: tuple[_Registry, str]) -> None:
    srv, base = server
    srv.routes["/api/zwyssig/firn/0.21.0"] = (500, b"boom", {})
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base)
    assert found.state is openvsx.State.UNKNOWN and "500" in found.reason and base in found.reason


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"files": {}}', b'{"files": {"sha256": 3}}', b'{"files": null}'])
def test_metadata_that_names_no_digest_url_is_unknown(server: tuple[_Registry, str], body: bytes) -> None:
    srv, base = server
    srv.routes["/api/zwyssig/firn/0.21.0"] = (200, body, {})
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base)
    assert found.state is openvsx.State.UNKNOWN and base in found.reason


@pytest.mark.parametrize("body", [b"<html>nope</html>", b"abc123", b"", (DIGEST + "00").encode(), b"z" * 64])
def test_a_digest_file_that_is_no_digest_is_unknown(server: tuple[_Registry, str], body: bytes) -> None:
    srv, base = server
    srv.routes["/digest"] = (200, body, {})
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base)
    assert found.state is openvsx.State.UNKNOWN and "/redirect" in found.reason


def test_a_missing_digest_file_is_unknown_not_absent(server: tuple[_Registry, str]) -> None:
    srv, base = server
    del srv.routes["/digest"]
    assert openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base).state is openvsx.State.UNKNOWN


@pytest.mark.parametrize("status", [500, 404])
def test_a_failing_digest_hop_names_that_hop_and_what_it_expected(server: tuple[_Registry, str], status: int) -> None:
    srv, base = server
    srv.routes["/digest"] = (status, b"", {})
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base)
    assert found.state is openvsx.State.UNKNOWN
    assert f"files.sha256 of {base}/api/zwyssig/firn/0.21.0" in found.reason
    assert f"HTTP {status}, expected 200" in found.reason and "or 404" not in found.reason


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.now += s

    def __call__(self) -> float:
        return self.now


def test_visible_stops_at_present(server: tuple[_Registry, str]) -> None:
    srv, base = server
    ok = srv.routes["/api/zwyssig/firn/0.21.0"]
    srv.script = [(404, b"", {}), (404, b"", {}), ok]
    clk = _Clock()
    found = openvsx.visible("zwyssig", "firn", "0.21.0", registry=base, limit=300, every=10, sleep=clk.sleep, clock=clk)
    assert found.state is openvsx.State.PRESENT and clk.slept == [10, 10]


def test_visible_returns_the_last_answer_at_the_limit(server: tuple[_Registry, str]) -> None:
    srv, base = server
    srv.script = [(404, b"", {})]
    clk = _Clock()
    found = openvsx.visible("zwyssig", "firn", "0.21.0", registry=base, limit=30, every=10, sleep=clk.sleep, clock=clk)
    assert found.state is openvsx.State.ABSENT and clk.now == 30


def test_visible_tells_unknown_from_absent_at_the_limit(server: tuple[_Registry, str]) -> None:
    srv, base = server
    srv.script = [(500, b"", {})]
    clk = _Clock()
    found = openvsx.visible("zwyssig", "firn", "0.21.0", registry=base, limit=20, every=10, sleep=clk.sleep, clock=clk)
    assert found.state is openvsx.State.UNKNOWN


def test_the_real_registry_answers_a_known_version() -> None:
    found = openvsx.lookup("redhat", "vscode-yaml", "1.15.0")
    if found.state is openvsx.State.UNKNOWN:
        pytest.skip(found.reason)
    assert found.state is openvsx.State.PRESENT
    assert found.sha256 == DIGEST


@pytest.mark.parametrize("target", ["file:///etc/hostname", "ftp://example.invalid/x", "http://example.com/digest"])
def test_a_digest_url_off_the_scheme_rule_is_unknown_and_not_fetched(server: tuple[_Registry, str], target: str) -> None:
    srv, base = server
    srv.routes["/api/zwyssig/firn/0.21.0"] = (200, ('{"files": {"sha256": "%s"}}' % target).encode(), {})
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base)
    assert found.state is openvsx.State.UNKNOWN and target in found.reason and "needs https" in found.reason


@pytest.mark.parametrize("target", ["file:///etc/hostname", "http://example.com/digest"])
def test_a_redirect_off_the_scheme_rule_is_unknown(server: tuple[_Registry, str], target: str) -> None:
    srv, base = server
    srv.routes["/redirect"] = (302, b"", {"Location": target})
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base)
    assert found.state is openvsx.State.UNKNOWN and ("needs https" in found.reason or target.startswith("file:"))


def test_a_registry_that_is_plain_http_off_loopback_is_unknown() -> None:
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry="http://example.com")
    assert found.state is openvsx.State.UNKNOWN and "example.com" in found.reason and "needs https" in found.reason


def test_a_truncated_body_is_unknown_not_a_traceback(server: tuple[_Registry, str]) -> None:
    srv, base = server
    srv.routes["/digest"] = (200, b"abc", {"X-Lie": "1"})
    orig = _Handler.end_headers

    def lying(self: _Handler) -> None:
        if self.path == "/digest":
            self.send_header("Content-Length", "500")
        orig(self)

    _Handler.end_headers = lying  # type: ignore[method-assign]
    try:
        found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base)
    finally:
        _Handler.end_headers = orig  # type: ignore[method-assign]
    assert found.state is openvsx.State.UNKNOWN


def test_the_reason_does_not_echo_the_fetched_body(server: tuple[_Registry, str]) -> None:
    srv, base = server
    srv.routes["/digest"] = (200, b"SECRET-MARKER-body", {})
    found = openvsx.lookup("zwyssig", "firn", "0.21.0", registry=base)
    assert found.state is openvsx.State.UNKNOWN and "SECRET-MARKER" not in found.reason
