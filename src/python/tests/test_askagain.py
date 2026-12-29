"""A registry that does not answer once, against a real HTTP server on this machine (si#1434).

`script` is what the server does with each request in turn, the last entry for every further one: a status, "drop" (the connection is
closed without an answer), "silent" (nothing comes until the client gives up) or "short" (a 200 whose body ends early).

AAA throughout.
"""
from __future__ import annotations

import http.server
import json
import threading
import types
import urllib.request

import pytest

from simplon.adapters import askagain, openvsx, pypi
from simplon.tasks import maven, nuget

BASE = "g/h/core/1.0/core-1.0"
FILES = [(f"{BASE}{end}", b"tested") for end in (".jar", ".jar.sha512", ".pom")]


@pytest.fixture
def server(monkeypatch):
    state = types.SimpleNamespace(script=[200], asked=[], retry_after="", body=b"tested", slept=[], over=threading.Event())

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            does = state.script[min(len(state.asked), len(state.script) - 1)]
            state.asked.append(self.path.removeprefix("/o/r/"))
            if does == "silent":
                state.over.wait(20)
            if does in ("silent", "drop"):
                self.close_connection = True
                return
            if does == "short":
                self.send_response(200)
                self.send_header("Content-Length", "500")
                self.end_headers()
                self.wfile.write(b'{"files"')
                return
            self.send_response(does)
            if does == 302:
                self.send_header("Location", "http://example.com/elsewhere")
            if does == 429 and state.retry_after:
                self.send_header("Retry-After", state.retry_after)
            self.end_headers()
            self.wfile.write(state.body if does == 200 else b"")

        def log_message(self, *_):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    state.url = f"http://127.0.0.1:{httpd.server_port}"
    monkeypatch.setattr(maven, "repository_url", lambda registry, checked=False: f"{state.url}/o/r")
    monkeypatch.setattr(maven, "TIMEOUT", 0.3)
    monkeypatch.setattr(askagain, "PAUSES", (5.0, 15.0, 30.0))
    monkeypatch.setattr(askagain.time, "sleep", state.slept.append)
    yield state
    state.over.set()
    httpd.shutdown()
    httpd.server_close()


def _said(capsys) -> str:
    said = capsys.readouterr()
    return said.out + said.err


@pytest.mark.parametrize("once, named", [("drop", "no answer"), ("silent", "no answer"), (429, "HTTP 429"), (502, "HTTP 502"),
                                         (503, "HTTP 503"), (504, "HTTP 504")])
def test_a_read_that_fails_once_is_asked_again_and_said(server, capsys, once, named):
    # arrange
    server.script = [once, 200]

    # act
    there = maven.held("r", FILES, "t")

    # assert: one line for the one repeat, naming the file
    assert there.same == [path for path, _ in FILES] and not there.unread
    assert server.asked == [FILES[0][0], *(path for path, _ in FILES)] and server.slept == [5.0]
    said = _said(capsys)
    assert said.count("attempt 2 of 4") == 1 and named in said and FILES[0][0] in said


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 500])
def test_every_other_answer_stands_and_is_asked_for_once(server, status):
    # arrange
    server.script = [status]

    # act
    there = maven.held("r", FILES[:1], "t")

    # assert
    assert len(server.asked) == 1 and server.slept == []
    assert there.unread == ("" if status == 404 else f"{FILES[0][0]} (HTTP {status})")
    assert there.may_not_read == (status in (401, 403))


@pytest.mark.parametrize("does, named", [("silent", "no answer"), (503, "HTTP 503")])
def test_a_registry_that_stays_down_ends_the_reading_at_the_first_file(server, does, named):
    # arrange
    server.script = [does]

    # act
    there = maven.held("r", FILES, "t")

    # assert: how often and how long it was asked
    assert server.asked == [FILES[0][0]] * 4 and server.slept == [5.0, 15.0, 30.0]
    assert there.unread.startswith(f"{FILES[0][0]} ({named} in 4 attempts over ") and there.unread.endswith(" s)")


@pytest.mark.parametrize("header, waits", [("20", 20.0), ("1", 5.0), ("86400", askagain.LONGEST_PAUSE), ("soon", 5.0),
                                           ("Wed, 21 Oct 2015 07:28:00 GMT", 5.0)])
def test_a_retry_after_is_kept_to_within_a_limit(server, header, waits):
    # arrange
    server.script, server.retry_after = [429, 200], header

    # act
    there = maven.held("r", FILES[:1], "t")

    # assert
    assert there.same and server.slept == [waits]


def test_many_files_that_each_need_a_repeat_do_not_add_up_without_end(server, monkeypatch):
    # arrange: every second question is answered, for more files than there is time for
    monkeypatch.setattr(askagain, "MOST", 20.0)
    server.script = [503, 200] * 10

    # act
    there = maven.held("r", [(f"{BASE}.{n}", b"tested") for n in range(10)], "t")

    # assert: three pauses of 5 s fit below 20 s with the asking, and the next one may not
    assert 3 <= len(server.slept) <= 4 and sum(server.slept) <= 20
    assert there.unread.startswith(f"{BASE}.{len(server.slept)} (HTTP 503 in 1 attempt")


def test_the_read_back_after_the_upload_is_asked_again_too(server, capsys):
    # arrange
    server.script = ["drop", 200]

    # act
    state, missing = maven.verify("r", "g.h", ["core"], "1.0", "t")

    # assert
    assert (state, missing) == (maven.PRESENT, []) and len(server.asked) == 2


def test_a_read_back_that_never_answers_names_the_file_and_the_attempts(server, capsys):
    # arrange
    server.script = [503]

    # act
    state, missing = maven.verify("r", "g.h", ["core", "model"], "1.0", "t")

    # assert
    assert (state, missing) == (maven.UNKNOWN, []) and len(server.asked) == 4
    assert "g/h/core/1.0/core-1.0.pom: HTTP 503 in 4 attempts over" in _said(capsys)


def test_the_versions_of_a_module_are_asked_for_again(server):
    # arrange: `vcs:maven-pin` reads this list
    server.script = ["drop", 200]
    server.body = b"<metadata><versioning><versions><version>1.0</version></versions></versioning></metadata>"

    # act
    found = maven.published("r", "g.h", "core", "t")

    # assert
    assert found == ["1.0"]


def test_a_nuget_feed_is_asked_again_before_the_push(server, monkeypatch):
    # arrange
    server.script = [503, 404, "drop", 200]
    monkeypatch.setattr(nuget, "package_url", lambda *_: f"{server.url}/package")
    monkeypatch.setattr(nuget, "search_url", lambda *_: f"{server.url}/query")
    package = nuget.Package("out/Core.1.0.0.nupkg", b"", {}, "Core", (), False, "")

    # act
    state, said = nuget.on_feed("r", package, "1.0.0", "t", askagain.Patience())

    # assert
    assert (state, said) == (nuget.ABSENT, "") and server.asked == ["/package", "/package", "/query", "/query"]


def test_the_read_back_of_a_nuget_push_keeps_its_own_waits_and_adds_none(server, monkeypatch):
    # arrange
    server.script = [503]
    monkeypatch.setattr(nuget, "package_url", lambda *_: f"{server.url}/package")
    package = nuget.Package("out/Core.1.0.0.nupkg", b"", {}, "Core", (), False, "")

    # act
    state, _ = nuget._read_back("r", package, "1.0.0", "t")

    # assert
    assert state == nuget.UNKNOWN and server.slept == [0, *nuget.READ_BACK_WAITS]


def test_the_feeds_index_is_asked_again(server, monkeypatch):
    # arrange
    server.script = ["drop", 200]
    server.body = json.dumps({"resources": []}).encode()
    monkeypatch.setattr(nuget, "index_url", lambda *_: f"{server.url}/index.json")

    # act
    _, problem = nuget._publish_address("r", "t")

    # assert: the second answer was read
    assert "names no" in problem and len(server.asked) == 2


def test_pypi_is_asked_again_and_a_404_is_not(server):
    # arrange
    server.script, server.body = ["drop", 503, 200], json.dumps({"urls": []}).encode()

    # act
    listed = pypi.files("demo", "1.0", index=server.url)
    server.script, before = [404], len(server.asked)
    with pytest.raises(pypi.PyPIError, match="not listed"):
        pypi.files("demo", "1.0", index=server.url)

    # assert
    assert listed == () and before == 3 and len(server.asked) == 4


def test_a_pypi_that_stays_down_says_how_often_it_was_asked(server):
    # arrange
    server.script = [503]

    # act
    with pytest.raises(pypi.PyPIError) as refused:
        pypi.files("demo", "1.0", index=server.url)

    # assert
    assert "503" in str(refused.value) and "in 4 attempts over" in str(refused.value)


def test_open_vsx_is_asked_again_before_the_publish(server):
    # arrange
    server.script = [503, "drop", 404]

    # act
    found = openvsx.lookup("ns", "ext", "1.0.0", registry=server.url, patience=askagain.Patience())

    # assert
    assert found.state is openvsx.State.ABSENT and len(server.asked) == 3


def test_open_vsx_is_asked_once_where_the_caller_polls(server):
    # arrange
    server.script = [503]

    # act
    found = openvsx.lookup("ns", "ext", "1.0.0", registry=server.url)

    # assert
    assert found.state is openvsx.State.UNKNOWN and len(server.asked) == 1 and server.slept == []


def test_an_open_vsx_answer_that_ends_early_is_asked_again(server):
    # arrange
    server.script = ["short", 404]

    # act
    found = openvsx.lookup("ns", "ext", "1.0.0", registry=server.url, patience=askagain.Patience())

    # assert
    assert found.state is openvsx.State.ABSENT and len(server.asked) == 2


@pytest.mark.parametrize("registry, asked", [("http://example.com", 0), ("", 1)])
def test_an_address_open_vsx_may_not_have_is_not_asked_again(server, registry, asked):
    """The second registry is the server here, which redirects to such an address."""
    # arrange
    server.script = [302]

    # act
    found = openvsx.lookup("ns", "ext", "1.0.0", registry=registry or server.url, patience=askagain.Patience())

    # assert
    assert found.state is openvsx.State.UNKNOWN and "needs https" in found.reason
    assert len(server.asked) == asked and server.slept == []


@pytest.fixture
def proxy(monkeypatch):
    """A real proxy that answers every CONNECT with `status`, and `seen`, what it was asked for."""
    state = types.SimpleNamespace(status=407, seen=[])

    class Proxy(http.server.BaseHTTPRequestHandler):
        def do_CONNECT(self):  # noqa: N802
            state.seen.append(self.path)
            self.send_error(state.status)

        def log_message(self, *_):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    monkeypatch.setenv("https_proxy", f"http://127.0.0.1:{httpd.server_port}")
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setattr(urllib.request, "_opener", None)        # the one an earlier test left holds that test's proxies
    yield state
    httpd.shutdown()
    httpd.server_close()


@pytest.mark.parametrize("status, asked", [(403, 1), (407, 1), (503, 4)])
def test_a_proxy_that_refuses_has_answered(server, proxy, status, asked):
    """si#1441: `http.client` raises a proxy's answer as an `OSError`, which was taken for no answer."""
    # arrange
    proxy.status = status

    # act
    with pytest.raises(pypi.PyPIError, match=f"Tunnel connection failed: {status}"):
        pypi.files("demo", "1.0", index="https://pypi.example.invalid")

    # assert
    assert len(proxy.seen) == asked and len(server.slept) == asked - 1


@pytest.mark.parametrize("status", [403, 407])
def test_a_proxys_refusal_of_a_maven_registry_is_said_once_and_is_not_the_registrys(server, proxy, monkeypatch, status):
    """si#1446. A registry's own 403 means "this token may not read", after which a release goes on: a proxy's must not."""
    # arrange
    proxy.status = status
    monkeypatch.setattr(maven, "repository_url", lambda registry, checked=False: "https://maven.example.invalid/o/r")

    # act
    there = maven.held("r", FILES, "t")

    # assert
    assert len(proxy.seen) == 1 and server.slept == [] and not there.may_not_read
    assert f"Tunnel connection failed: {status}" in there.unread


def test_a_proxys_refusal_of_a_nuget_feed_is_no_answer_with_its_reason(server, proxy):
    # act
    state, said = nuget.on_feed("nuget.pkg.github.com/o", nuget.Package("p.nupkg", b"", {}, "P", (), False, ""), "1.0", "t", askagain.Patience())

    # assert
    assert state == nuget.UNKNOWN and "Tunnel connection failed: 407" in said and len(proxy.seen) == 1
