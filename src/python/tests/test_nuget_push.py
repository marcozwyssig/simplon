"""si#1340: `release:nuget` SENDS a package, against a real HTTP server on this machine that behaves like the feeds measured
in the ticket.

ONE THING STANDS IN: the connection to https://nuget.pkg.github.com is a plain one to that server. The request, the
urllib stack, the timeouts and the answers are real. What GitHub's own endpoint does is not shown here; only a real
release measures it (`tasks/nuget.py`'s head).

AAA; the name states the behaviour under test.
"""
import base64
import hashlib
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from simplon.manifest import context, results
from simplon.manifest.context import ProductContext
from simplon.tasks import maven, nuget

from nugetpackage import nupkg

HOST = "https://nuget.pkg.github.com"
MANIFEST = """
product: demo
words: 2
artifacts:
  lib: { kind: nuget, registry: nuget.pkg.github.com/Owner, path: build/nuget, tag: 1.4.0 }
"""
RELATIVE = "build/nuget/Core.1.4.0.nupkg"
TOKEN = "ghp_RECOGNISABLE_SECRET"
BASIC = base64.b64encode(f"Owner:{TOKEN}".encode()).decode()
#: The size of the package firn could not push.
BIG = 20_000_000
GET = maven._get


class _Feed(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _answer(self, status, body=b"", headers=()):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        state = self.server.state
        if not self.headers.get("Authorization"):
            return self._answer(401)
        if self.path.endswith("/index.json"):
            return self._answer(200, json.dumps({"resources": [
                {"@id": f"{HOST}/Owner", "@type": "PackagePublish/2.0.0"}]}).encode())
        if "/query?" in self.path:
            return self._answer(200, b'{"data":[]}')
        if state["puts"]:
            state["asked"] += 1
        if state["held"] is None or not state["puts"] or state["asked"] <= state["late"]:
            return self._answer(404)
        self._answer(state["read"], state["held"] if state["read"] == 200 else b"")

    def do_PUT(self):
        state = self.server.state
        state["puts"].append((self.path, dict(self.headers)))
        if self.headers.get("Authorization") != f"Basic {BASIC}":
            # What a feed does to a package without a credential. All three were measured with `dotnet nuget push`.
            if state["unidentified"] == "drain":
                self._body()
            if state["unidentified"] != "silent":
                self._answer(401)
            return state["over"].wait(30)
        if state["does"] == "silent":
            return state["over"].wait(30)
        if state["does"] in ("head", "body"):      # takes the package, and its answer trickles for ever
            state["held"] = self._package(self._body())
            self.wfile.write(b"HTTP/1.1 201 Created\r\n" + (b"X-More: " if state["does"] == "head" else b"Content-Length: 9999\r\n\r\n"))
            try:
                while not state["over"].wait(0.05):
                    self.wfile.write(b" ")
            except OSError:
                pass
            return None
        if state["does"] == "close":
            self.close_connection = True
            return self.connection.shutdown(socket.SHUT_RDWR)
        if state["does"] == "slow":
            for _ in range(100):
                if state["over"].wait(0.05):
                    break
                self.rfile.read(65536)
            return None
        if state["does"] == "early":
            self._answer(state["status"], state["body"])
            return state["over"].wait(30)
        body = self._body()
        if state["status"] in (200, 201, 202):
            state["held"] = state["other"] or self._package(body)
        self._answer(state["status"], state["body"], state["headers"])

    def _body(self):
        return self.rfile.read(int(self.headers["Content-Length"]))

    def _package(self, body):
        """The first part of the multipart body, which is all a NuGet feed reads."""
        boundary = self.headers["Content-Type"].split("boundary=")[1].encode()
        first = body.split(b"--" + boundary)[1]
        head, _, data = first.partition(b"\r\n\r\n")
        assert b'form-data; name="package"' in head
        return data.removesuffix(b"\r\n")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # A client that gives up breaks its connection, which is the point of half these tests.
    def handle_error(self, request, client_address):
        pass


@pytest.fixture
def feed(tmp_path, monkeypatch):
    state = {"puts": [], "asked": 0, "late": 0, "held": None, "read": 200, "other": None, "unidentified": "early",
             "does": "", "status": 201, "body": b"", "headers": (), "over": threading.Event()}
    server = _Server(("127.0.0.1", 0), _Feed)
    server.state = state
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    port = server.server_address[1]

    class Plain(nuget._Upload):
        def connect(self):
            assert (self.host, self.port) == ("nuget.pkg.github.com", 443)
            self.sock = self._create_connection(("127.0.0.1", port), self.timeout)
            self.reached = True
    monkeypatch.setattr(nuget, "_Upload", Plain)
    monkeypatch.setattr(maven, "_get", lambda url, token: GET(url.replace(HOST, f"http://127.0.0.1:{port}"), token))
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    state["slept"] = []
    monkeypatch.setattr(nuget.time, "sleep", state["slept"].append)

    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    (tmp_path / RELATIVE).parent.mkdir(parents=True)
    (tmp_path / RELATIVE).write_bytes(nupkg())
    yield state
    state["over"].set()
    server.shutdown()
    server.server_close()


def _push(**kwargs):
    data = (context.current().root / RELATIVE).read_bytes()
    token = results._tested.set((results.Subject("check", RELATIVE, "sha256:" + hashlib.sha256(data).hexdigest()),))
    try:
        return nuget.push("lib", **kwargs)
    finally:
        results._tested.reset(token)


@pytest.mark.parametrize("unidentified", ["early", "drain", "silent"])
@pytest.mark.parametrize("size", [0, BIG])
def test_the_first_request_with_the_package_carries_the_credential_and_every_feed_takes_it(feed, capsys, unidentified, size):
    feed["unidentified"] = unidentified
    package = nupkg(dll=bytes(size) or b"dll")
    (context.current().root / RELATIVE).write_bytes(package)

    assert _push() == 0
    ((path, headers),) = feed["puts"]
    assert path == "/Owner/" and headers["Authorization"] == f"Basic {BASIC}"
    assert "Transfer-Encoding" not in headers and int(headers["Content-Length"]) > len(package)
    assert feed["held"] == package
    assert "published 1.4.0" in capsys.readouterr().out


@pytest.mark.parametrize("status", [200, 201, 202])
def test_each_status_of_a_taken_package_is_good_once_the_feed_serves_it(feed, status):
    feed["status"] = status

    assert _push() == 0


def test_a_version_that_appears_late_is_asked_for_again(feed, capsys):
    feed["late"] = 2

    assert _push() == 0
    assert feed["slept"] == [0, 2, 4]
    assert "holds build/nuget/Core.1.4.0.nupkg with the tested content" in capsys.readouterr().out


def test_a_version_that_never_appears_is_red_and_the_questions_end(feed, capsys):
    feed["late"] = 1000

    assert _push() == 1
    said = capsys.readouterr()
    assert "took build/nuget/Core.1.4.0.nupkg (HTTP 201), and 60 s later it does not serve that version" in said.err
    assert "Run it again" in said.err and "published" not in said.out
    assert feed["slept"] == [0, *nuget.READ_BACK_WAITS]


def test_a_feed_that_serves_other_content_after_the_push_is_red(feed, capsys):
    feed["other"] = nupkg(dll=b"other")

    assert _push() == 1
    err = capsys.readouterr().err
    assert "serves other content than the tested package" in err and "lib/net9.0/Core.dll: other bytes" in err
    assert feed["slept"] == [0]


def test_a_token_that_may_push_and_not_read_warns(feed, capsys):
    feed["read"] = 403

    assert _push() == 0
    assert "may not read it back, so what it holds is not verified" in "".join(capsys.readouterr())


@pytest.mark.parametrize("status, said", [
    (409, "a published version is not replaced"), (401, "gh auth refresh"), (403, "gh auth refresh"),
    (400, "HTTP 400 (the package is odd)"), (500, "HTTP 500 (the package is odd)")])
def test_a_refusal_names_the_status_the_feeds_answer_and_what_to_do(feed, capsys, status, said):
    feed.update(status=status, body=b"the package\r\n  is odd")

    assert _push() == 1
    err = capsys.readouterr().err
    assert f"HTTP {status} (the package is odd)" in err and said in err
    assert len(feed["puts"]) == 1


def test_githubs_own_warning_header_is_what_the_feed_said(feed, capsys):
    feed.update(status=403, body=b"<html>", headers=(("X-NuGet-Warning", "no write access"),))

    assert _push() == 1
    assert "HTTP 403 (no write access)" in capsys.readouterr().err


@pytest.mark.parametrize("spelling", [TOKEN, BASIC])
def test_a_feed_that_repeats_the_credential_does_not_get_it_printed(feed, capsys, spelling):
    feed.update(status=500, body=f"you sent {spelling}".encode())

    assert _push() == 1
    said = "".join(capsys.readouterr())
    assert "you sent ***" in said and spelling not in said


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_red_and_neither_package_nor_token_follow_it(feed, capsys, status):
    feed.update(status=status, headers=(("Location", f"{HOST}/elsewhere"),))

    assert _push() == 1
    assert "That is a redirect" in capsys.readouterr().err
    assert [path for path, _ in feed["puts"]] == ["/Owner/"]


def test_a_feed_that_refuses_without_reading_the_package_is_named_by_its_status(feed, capsys, monkeypatch):
    monkeypatch.setattr(nuget, "SILENCE", 1.0)
    feed.update(does="early", status=403)
    (context.current().root / RELATIVE).write_bytes(nupkg(dll=bytes(BIG)))

    assert _push() == 1
    err = capsys.readouterr().err
    assert "HTTP 403" in err and "gh auth refresh" in err


@pytest.mark.parametrize("size", [0, BIG])
def test_a_feed_that_answers_nothing_is_red_within_its_limit(feed, capsys, monkeypatch, size):
    monkeypatch.setattr(nuget, "SILENCE", 0.5)
    monkeypatch.setattr(nuget, "LATE_ANSWER", 0.5)
    feed["does"] = "silent"
    (context.current().root / RELATIVE).write_bytes(nupkg(dll=bytes(size) or b"dll"))
    began = time.monotonic()

    assert _push() == 1
    assert time.monotonic() - began < 5
    err = capsys.readouterr().err
    assert "gave no answer to the upload" in err and "Whether it arrived is not known" in err


def test_a_connection_the_feed_closes_is_no_answer(feed, capsys):
    feed["does"] = "close"

    assert _push() == 1
    assert "gave no answer to the upload" in capsys.readouterr().err


def test_an_upload_past_its_limit_ends_though_the_feed_still_reads(feed, capsys, monkeypatch):
    monkeypatch.setattr(nuget, "push_limit", lambda size: 0.5)
    monkeypatch.setattr(nuget, "LATE_ANSWER", 0.2)
    feed["does"] = "slow"
    (context.current().root / RELATIVE).write_bytes(nupkg(dll=bytes(BIG)))

    assert _push() == 1
    assert "the upload was not finished within 0 s" in capsys.readouterr().err


@pytest.mark.parametrize("does", ["head", "body"])
def test_an_answer_that_trickles_ends_red_and_a_run_again_finds_the_package(feed, capsys, monkeypatch, does):
    """si#1446: every wait is short, so only a limit for the whole meets it."""
    # arrange
    monkeypatch.setattr(nuget, "push_limit", lambda size: 1.0)
    feed["does"] = does
    done = []

    # act: in a thread, because without the limit it never ends
    working = threading.Thread(target=lambda: done.append(_push()), daemon=True)
    working.start()
    working.join(10)

    # assert: nothing is sent again by itself
    assert done == [1] and len(feed["puts"]) == 1
    err = capsys.readouterr().err
    assert RELATIVE in err and "the upload was not finished within 1 s" in err
    assert _push() == 0 and len(feed["puts"]) == 1


def test_the_limit_grows_with_the_package():
    assert nuget.push_limit(BIG) - nuget.push_limit(0) == pytest.approx(BIG / nuget.SLOWEST)


def test_a_feed_nobody_reaches_is_said_as_such(feed, capsys, monkeypatch):
    def connect(self):
        raise ConnectionRefusedError(111, "Connection refused")
    monkeypatch.setattr(nuget._Upload, "connect", connect)

    assert _push() == 1
    assert "ConnectionRefusedError" in capsys.readouterr().err


def test_the_rehearsal_finds_the_push_address_and_sends_nothing(feed, capsys):
    assert _push(dry_run=True) == 0
    assert f"to {HOST}/Owner/" in capsys.readouterr().out
    assert feed["puts"] == []
