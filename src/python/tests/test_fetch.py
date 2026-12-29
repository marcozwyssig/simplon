"""`simplon.adapters.fetch` - the kernel's one download, driven rather than described.

WHY THIS FILE LOOKS LIKE WORK. A progress bar is display, so the cheap test is an assertion over a
format string, and si#142 says in as many words that such a test proves nothing about the case that
matters. So nothing here stubs the transport. A real HTTPS server on a real socket serves a real file,
the download runs for real, and the two output modes are told apart by what file descriptor 1 REALLY is
- a pty for the terminal half, a pipe for the CI half - rather than by a `StringIO` with a lying
`isatty`. That distinction is the whole ticket: a test over a fake `isatty` proves the branch is
reachable and says nothing about whether the branch is ever taken.

WHY THE SERVER SPEAKS TLS. `download` refuses anything but https, one place, for every caller. The
obvious way to test its mechanics is to turn that guard off for localhost; the cost is that every
mechanics test then runs down a path production never takes. A self-signed certificate plus
`SSL_CERT_FILE` costs one fixture, and it was measured BEFORE it was chosen: all four served
behaviours - a whole body, no `Content-Length`, a truncated body, a server that never answers - come
out of urllib identically over TLS and in the clear, because Python's `SSLSocket` is built with
`suppress_ragged_eofs=True` and returns `b""` on a close carrying no `close_notify`. The guard keeps its
own tests, against `http://`, `file://` and `ftp://`, which is where its evidence belongs.

THE ONE THING THE SERVER TAUGHT THE IMPLEMENTATION. `/half` announces a length and sends half of it.
`HTTPResponse.read(amt)` on that returns `b""` and raises NOTHING, so a loop that trusts EOF finishes
happily and renames a half file onto the final name - the very defect the temporary-name rule exists to
prevent, walking in through a door that rule was not watching. That is why `download` compares what it
received against what was announced.

WHAT si#176 ADDED TO THAT, AND WHY IT IS THE SAME PROOF STANDARD. A resume is the one change that can
reopen the hole above: appending to bytes nobody proved anything about produces a file of exactly the
right length made of two different objects, which no length check can see. So the server below grew a
VERSION - an ETag and a body that a test can change between two calls - and four range behaviours a real
server really has: one that honours a `Range`, one that says `Accept-Ranges: none`, one that ignores the
header without a word, and one that answers `206` confirming a range it did not serve. The dropped
connection is produced rather than simulated: a request with no `Range` announces the whole length and
sends half of it, then closes. What every resume test finally asserts is the file, byte for byte.
"""
import datetime
import errno
import fcntl
import itertools
import os
import pty
import re
import ssl
import struct
import sys
import termios
import threading
import time
import types
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from simplon.adapters import fetch

#: Big enough that a bar has something to repaint over, small enough that the suite does not notice.
#: The handler spends it in eight slices with a pause between them, so a transfer takes ~0.4s and the
#: 0.1s repaint interval produces several paints rather than exactly one.
BODY = b"simplon-" * 32_000        # 256000 bytes

#: Where a redirecting path sends the caller next. Filled by the test that needs the hop, because the
#: ports only exist once the server fixtures have run.
ROUTES: dict = {}
SLICES = 8
PAUSE_S = 0.05

#: A second body, DIFFERENT from `BODY` in every byte and of the same length. Same length on purpose:
#: an object that changed under a resume must be caught by the validator and not by arithmetic that
#: happens to disagree, so the test cannot pass for the wrong reason.
OTHER = b"changed!" * 32_000

#: The object `/resumable`, `/norange` and `/ignores-range` are serving RIGHT NOW. A dict rather than a
#: constant because "the object changed between the two halves of a resume" is the case that corrupts a
#: file, and the only way to drive it is to change it.
#: `send_etag` is separate from `etag` on purpose: a server that HAS a version and does not put it in
#: this particular response is the case the review found, and it cannot be produced by blanking the
#: version, because then there is nothing for `If-Range` to match either.
#:
#: `drop` makes every answer to a RANGED request die halfway - the `200` fallback and the `206` alike.
#: It is the only way to look at what a resume LEAVES BEHIND, because a transfer that completes takes
#: the partial file and the sidecar with it whatever the rule about keeping them says.
VERSION: dict = {"etag": '"v1"', "body": BODY, "send_etag": True, "drop": False}

#: What `/flaky` does with each request in turn, the last entry for every further one (si#1444): a status, "drop" (closed without an
#: answer), "half" (a body that ends early) or "silent" (nothing for as long as the client waits). `FLAKED` is how often it was asked.
FLAKY: list = []
FLAKED: list = []

#: Every `(path, Range, If-Range)` the server was asked for. A resume that is really a silent full
#: download produces the same file, so the file alone cannot tell the two apart; this can.
SEEN: list = []


# --- the server ---------------------------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    """Four behaviours a real server really has, one per path."""

    protocol_version = "HTTP/1.1"

    def do_GET(self):                                    # noqa: N802 - BaseHTTPRequestHandler's name
        if self.path == "/whole":
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self._slowly()
        elif self.path == "/nolength":
            # HTTP/1.0 so there is no keep-alive to need a length: the close IS the end of the body.
            # Sent slowly like /whole, because the indeterminate path is only exercised by a transfer
            # that lasts longer than one repaint - a body that arrives in one gulp would let a bar that
            # never advances pass this test.
            self.protocol_version = "HTTP/1.0"
            self.send_response(200)
            self.end_headers()
            self._slowly()
            self.close_connection = True
        elif self.path == "/gzipped":
            # A length that describes the COMPRESSED body. urllib does not ask for gzip and does not
            # decode it, so the bytes on the wire match this number - but a caller that unpacks them
            # would not, and a bar has no way to know which of the two it is measuring.
            self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY)
        elif self.path == "/flaky":
            does = FLAKY[min(len(FLAKED), len(FLAKY) - 1)]
            FLAKED.append((self.headers.get("Range"), self.headers.get("Authorization")))
            if does in ("drop", "silent"):
                time.sleep(2 if does == "silent" else 0)
                self.close_connection = True
                return
            self.send_response(200 if does == "half" else does)
            if does == 429:
                self.send_header("Retry-After", "20")
            body = BODY if does in (200, "half") else b""
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:len(body) // 2] if does == "half" else body)
            self.close_connection = True
        elif self.path == "/half":
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY[:len(BODY) // 2])
            self.wfile.flush()
            self.close_connection = True
        elif self.path == "/resumable":
            self._object(honour_range=True, accept_ranges="bytes")
        elif self.path == "/norange":
            self._object(honour_range=False, accept_ranges="none")
        elif self.path == "/ignores-range":
            self._object(honour_range=False, accept_ranges=None)
        elif self.path == "/wrongrange":
            # `206`, and a `Content-Range` saying it is serving from zero whatever was asked for. The
            # status line says "partial" and the only header that says WHICH part disagrees with the
            # request, so a client that reads the status and not the header appends the whole object
            # onto its own partial copy.
            SEEN.append((self.path, self.headers.get("Range"), self.headers.get("If-Range")))
            self.send_response(206)
            self.send_header("ETag", VERSION["etag"])
            self.send_header("Content-Range", f"bytes 0-{len(BODY) - 1}/{len(BODY)}")
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY)
        elif self.path in ROUTES:
            # A redirect to wherever a test has pointed this path. The handlers are shared classes and
            # the ports are only known once the fixtures have run, so where a hop leads is data rather
            # than something written into the handler.
            self.send_response(302)
            self.send_header("Location", ROUTES[self.path])
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/storage":
            # Object storage behind a signed URL that refuses a second credential: a request still carrying
            # the API's `Authorization` is a 400, not the file (si#900). GitHub's own storage accepted it
            # when measured on 2026-11-28; the strict store is what makes forwarding observable here.
            SEEN.append((self.path, self.headers.get("Authorization"), self.headers.get("Accept")))
            if self.headers.get("Authorization"):
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY)
        elif self.path == "/blackhole":
            # Accepts, answers nothing. Bounded so a broken test cannot wedge the suite for a minute.
            time.sleep(20)
        else:
            self.send_error(404)

    def _object(self, *, honour_range, accept_ranges):
        """One versioned object, served the four ways a real server serves one.

        NO `Range` AT ALL: announce the whole length and send HALF of it, then close. That is the
        dropped connection the whole ticket is about, produced rather than simulated - and it is what
        leaves a `.part` for the next call to resume.

        A `Range` THIS SERVER HONOURS, with an `If-Range` naming the version it still has: `206` and a
        `Content-Range` saying which bytes are coming.

        A `Range` IT DOES NOT HONOUR, or an `If-Range` naming a version it no longer has: `200` and the
        WHOLE body again. RFC 9110 requires exactly this of the second case, and the first is what a
        server with no range support does anyway - which is why the client has one rule for both.

        A `Range` STARTING PAST THE END: `416`. A partial file longer than the object it claims to be
        can only come from a stale one, and without this the download would be wedged forever.
        """
        body = VERSION["body"]
        etag = VERSION["etag"]
        wanted = self.headers.get("Range")
        conditional = self.headers.get("If-Range")
        SEEN.append((self.path, wanted, conditional))

        start = None
        if wanted and honour_range and conditional in (None, etag):
            start = int(wanted.removeprefix("bytes=").split("-")[0])

        if start is not None and start >= len(body):
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(body)}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if start is not None:
            self.send_response(206)
            if VERSION["send_etag"]:
                self.send_header("ETag", etag)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
            self.send_header("Content-Length", str(len(body) - start))
            self.end_headers()
            remaining = body[start:]
            if VERSION["drop"]:
                self.wfile.write(remaining[:len(remaining) // 2])
                self.wfile.flush()
                self.close_connection = True
            else:
                self.wfile.write(remaining)
            return

        self.send_response(200)
        if VERSION["send_etag"]:
            self.send_header("ETag", etag)
        if accept_ranges is not None:
            self.send_header("Accept-Ranges", accept_ranges)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if wanted is None or VERSION["drop"]:
            self.wfile.write(body[:len(body) // 2])
            self.wfile.flush()
            self.close_connection = True
        else:
            self.wfile.write(body)

    def _slowly(self):
        """The body in eight slices with a pause between them, so a bar has time to be a bar."""
        step = len(BODY) // SLICES
        for start in range(0, len(BODY), step):
            self.wfile.write(BODY[start:start + step])
            self.wfile.flush()
            time.sleep(PAUSE_S)

    def log_message(self, *args):                        # noqa: A002 - silence the stderr access log
        pass


def _certificate(directory: Path) -> tuple[Path, Path]:
    """A self-signed cert for `localhost`, EC rather than RSA because a 2048-bit keygen is a tenth of a
    second the suite has no reason to spend. `cryptography` is already a kernel dependency."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    certificate = directory / "cert.pem"
    private = directory / "key.pem"
    certificate.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                          serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    return certificate, private


class _CleartextHandler(BaseHTTPRequestHandler):
    """A plaintext hop that sends the chain back to https - the middle of the attack, in miniature."""

    def do_GET(self):                                    # noqa: N802
        self.send_response(302)
        self.send_header("Location", ROUTES.get("cleartext-onward", "https://localhost/whole"))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def cleartext():
    """A real `http://` server, so the middle hop is genuinely in the clear rather than simulated."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _CleartextHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    """(base url, path to the CA the client has to trust). One server for the whole module."""
    directory = tmp_path_factory.mktemp("tls")
    certificate, private = _certificate(directory)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, private)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"https://localhost:{httpd.server_address[1]}", certificate
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture
def base(server, monkeypatch):
    """The base URL, with this module's CA trusted for the duration of ONE test.

    Set per test rather than per session on purpose: `SSL_CERT_FILE` is read by OpenSSL whenever a
    default context is built, so a session-wide value would quietly be in force for every other suite
    in the run.
    """
    url, certificate = server
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    return url


# --- what file descriptor 1 really received -------------------------------------------------------


class _Captured:
    """Filled once the block has ended, because a pty is drained after the writer is done with it."""

    text = ""


@contextmanager
def _capture(*, tty: bool):
    """Run the block with fd 1 REALLY being a terminal, or really not being one.

    The kernel's log functions `print`, and `print` writes through `sys.stdout`'s own buffered wrapper
    over whatever fd 1 was when the interpreter started. So both have to move: the descriptor, because
    that is what `isatty()` and `shutil.get_terminal_size` ask about, and the wrapper, because that is
    where the bytes actually go.

    ONLCR is turned off on the pty. A terminal in its default mode rewrites every `\\n` on the way out
    as `\\r\\n`, which would put carriage returns into the capture that the code under test never wrote -
    and a carriage return is precisely what the terminal half is asserting about.
    """
    if tty:
        read_fd, write_fd = pty.openpty()
        attributes = termios.tcgetattr(write_fd)
        attributes[1] &= ~termios.ONLCR
        termios.tcsetattr(write_fd, termios.TCSANOW, attributes)
        # A fresh pty reports 0x0, and `shutil.get_terminal_size` passes a zero straight through. A
        # real terminal has a size; this one gets 100 columns so the bar has room to be a bar.
        fcntl.ioctl(write_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))
    else:
        read_fd, write_fd = os.pipe()

    captured = _Captured()
    saved = os.dup(1)
    stashed = sys.stdout
    os.dup2(write_fd, 1)
    sys.stdout = os.fdopen(os.dup(1), "w", buffering=1)
    try:
        yield captured
    finally:
        sys.stdout.flush()
        sys.stdout.close()
        sys.stdout = stashed
        os.dup2(saved, 1)
        os.close(saved)
        blocks = []
        os.set_blocking(read_fd, False)
        while True:
            try:
                block = os.read(read_fd, 65536)
            except BlockingIOError:
                break
            except OSError:                      # a pty with no writer left answers EIO, not EOF
                break
            if not block:
                break
            blocks.append(block)
        os.close(read_fd)
        os.close(write_fd)
        captured.text = b"".join(blocks).decode("utf-8", "replace")


def test_the_harness_reports_a_terminal_as_a_terminal_and_a_pipe_as_a_pipe():
    """The harness is the whole proof standard, so it is checked before anything is proved with it. A
    harness nobody verified is where a green suite that means nothing comes from."""
    # act
    with _capture(tty=True) as terminal:
        print("hello", end="", flush=True)
        was_a_tty = sys.stdout.isatty()
    with _capture(tty=False) as pipe:
        print("hello", end="", flush=True)
        was_a_pipe = not sys.stdout.isatty()

    # assert
    assert was_a_tty and was_a_pipe
    assert terminal.text == "hello"
    assert pipe.text == "hello"


# --- the four driven behaviours -------------------------------------------------------------------


def test_a_terminal_gets_one_line_repainted_rather_than_a_page_of_them(base, tmp_path):
    """The terminal half. A bar is only a bar if it paints over itself, MORE THAN ONCE, with a
    different number each time.

    Counting carriage returns alone was the first version of this and it was weaker than it looked:
    the closing `clear_line` writes one of its own, so a bar that painted exactly once and then
    finished would have passed a `>= 2` count while being no bar at all. What is asserted instead is
    the property with no way to fake it - several paints, several distinct percentages, and still only
    one line on the screen.
    """
    # act
    with _capture(tty=True) as shown:
        fetch.download(f"{base}/whole", tmp_path / "f.bin")

    # assert
    text = shown.text
    assert text.count("==>") >= 3, f"the bar painted fewer than three times: {text!r}"
    assert text.count("\r") >= text.count("==>"), "a paint left the cursor where the next one starts"
    advanced = set(re.findall(r"(\d+)%", text))
    assert len(advanced) >= 2, f"the bar never advanced; it showed {sorted(advanced)}: {text!r}"
    assert len([line for line in text.split("\n") if line.strip()]) <= 2, (
        f"a terminal got more than the bar line and the line that closes it: {text!r}")
    assert (tmp_path / "f.bin").read_bytes() == BODY


def human_bytes_of(body: bytes) -> str:
    """What the closing line has to say the transfer was, computed rather than typed."""
    return fetch.human_bytes(len(body))


def test_a_pipe_gets_no_carriage_return_at_all(base, tmp_path):
    """THE MAIN CORRECTNESS QUESTION of si#142. This runs in CI far more often than in a terminal, and
    a bar repainting with `\\r` into a GitHub Actions log is either thousands of lines or a smear.

    The other half of the assertion matters as much: a pipe must still be told SOMETHING. Degrading to
    silence would answer the ticket's complaint by making it true everywhere.
    """
    # act
    with _capture(tty=False) as shown:
        fetch.download(f"{base}/whole", tmp_path / "f.bin")

    # assert
    text = shown.text
    assert "\r" not in text, f"a carriage return reached a log file: {text!r}"
    assert "\033[K" not in text, f"a cursor-movement escape reached a log file: {text!r}"
    assert text.strip(), "a pipe was told nothing at all, which is the defect this ticket is about"
    assert "[####" not in text and "[----" not in text, (
        f"bar cells were drawn into a log file, where nobody watches them move: {text!r}")
    assert (tmp_path / "f.bin").read_bytes() == BODY


@pytest.mark.parametrize("path", ["nolength", "gzipped"])
def test_a_length_that_cannot_be_trusted_never_becomes_a_percentage(path, base, tmp_path):
    """A server may send no `Content-Length`, or send one describing a compressed body. Both are
    "unknown" to a bar, and the second is the one that looks knowable: the number is right there, it
    just is not the number of bytes the caller ends up with."""
    # act
    with _capture(tty=True) as shown:
        fetch.download(f"{base}/{path}", tmp_path / "f.bin")

    # assert
    assert "%" not in shown.text, f"a percentage was claimed that nobody could know: {shown.text!r}"
    assert shown.text.strip(), "an unknown length is not a reason to say nothing"
    assert human_bytes_of(BODY) in shown.text, "the count nobody needs a total for was not shown either"
    assert (tmp_path / "f.bin").read_bytes() == BODY


def test_a_body_that_stops_halfway_leaves_nothing_at_all_behind(base, tmp_path):
    """A half-written docker.tgz that a later run reads as cached is a defect that hides for weeks.

    Two claims, and the second is the one the server had to teach us: nothing under the FINAL name, and
    nothing under the temporary one either. `HTTPResponse.read` returns `b""` on a truncated body and
    raises nothing, so without the length check this download reports success.
    """
    # arrange
    dest = tmp_path / "docker.tgz"

    # act
    with _capture(tty=True) as shown:
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/half", dest)

    # assert
    assert not dest.exists(), "a partial file is sitting under the name a cache check looks for"
    assert list(tmp_path.iterdir()) == [], "a temporary file was left behind"
    # A third claim, about the moment a message matters most: a paint leaves the cursor at column one
    # with the bar still standing to its right, so a failure that did not close the line would have its
    # reason printed ON the remains of a progress bar.
    assert shown.text.endswith("\r\033[K"), f"the bar was left on the screen: {shown.text!r}"


def test_a_destination_another_process_is_holding_says_which_process_class_to_look_for(
        base, tmp_path, monkeypatch):
    """si#193's position, on the WRITE side. The transfer succeeds and the rename onto the destination
    is what meets the hold, which is where a Windows sync client actually sits in this function: the
    temporary is a fresh `mkstemp` name nothing else knows about, so `os.replace` is the first moment
    this download touches a name somebody else may be holding.

    HALF REAL, HALF CONSTRUCTED, and the docstring of `tests/test_filelock.py` says which. Real: the
    server, the transfer, the staging file, the funnel, the cleanup. Constructed: the `winerror` on the
    failure, because Linux has no such field and this repository has no Windows runner - si#161's method.

    What is asserted is that the message keeps BOTH halves. `fetch.download` raises `DownloadError` and
    nothing else on purpose, so the position arrives as text: the URL and the operating system's own
    wording first, and behind them the sentence saying who is likely holding the file, what to exclude,
    and that no retry is coming.
    """
    # arrange
    dest = tmp_path / "docker.tgz"
    real = os.replace

    def held(src, target, *args, **kwargs):
        if Path(target) == dest:
            failure = OSError(errno.EACCES, "Permission denied")
            failure.winerror = 32          # ERROR_SHARING_VIOLATION
            failure.filename = str(dest)
            raise failure
        return real(src, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", held)

    # act
    with pytest.raises(fetch.DownloadError) as raised:
        fetch.download(f"{base}/whole", dest)

    # assert
    message = str(raised.value)
    assert f"could not download {base}/whole" in message, "the URL stopped being in the message"
    assert f"{dest} is held by another process" in message
    assert "virus scanner" in message and "does not retry" in message
    assert isinstance(raised.value.__cause__, OSError), "the raw failure was not kept as the cause"
    assert not dest.exists() and list(tmp_path.iterdir()) == [], (
        "a download that could not land left something behind")


def test_an_ordinary_failure_to_land_is_not_dressed_up_as_a_hold(base, tmp_path, monkeypatch):
    """The other direction of the same branch, and the one that would otherwise never fail: an `OSError`
    with no `winerror` has to reach the caller as the message it always had. A version of the branch
    that keyed on `errno` instead would explain this one as a sync client, and the operator would go
    looking for a process that is not there."""
    # arrange
    dest = tmp_path / "docker.tgz"

    def refused(src, target, *args, **kwargs):
        # EACCES deliberately, and it is the whole point of the test: Windows reports BOTH holds as
        # EACCES, so a branch that keyed on errno rather than on `winerror` would explain this ordinary
        # permission failure as a sync client. Seen red against exactly that mutation.
        raise OSError(errno.EACCES, "Permission denied")

    # act
    #
    # THE PATCH IS SCOPED TO THE CALL, and that is a repair rather than a style. `monkeypatch.setattr`
    # holds until the test's own teardown, and `os.replace` is not only this product's - allure's
    # listener writes its result files with it from `pytest_fixture_post_finalizer`, which runs INSIDE
    # that window. On the self-hosted runner the two met: every assertion passed and the test ended in
    # `PermissionError` raised by this stub, out of a plugin that has nothing to do with the subject.
    #
    # A stub that can reach code the test is not about is not a narrow stub. The context manager undoes
    # it before the function returns, so teardown sees the real `os.replace`.
    #
    # ITS NEIGHBOUR TWO TESTS UP ALREADY DOES THIS RIGHT, by delegating every target that is not its own
    # (`return real(src, target, ...)`), which is why that one never met allure. So this was the odd one
    # out rather than a shape the file had chosen - measured, not assumed.
    with monkeypatch.context() as patched:
        patched.setattr(os, "replace", refused)
        with pytest.raises(fetch.DownloadError) as raised:
            fetch.download(f"{base}/whole", dest)

    # assert
    message = str(raised.value)
    assert "Permission denied" in message
    assert "held by another process" not in message and "virus scanner" not in message


def test_a_full_disk_and_a_refused_rename_are_this_machines_fault(base, tmp_path, monkeypatch):
    """si#1299: a caller with a second source asks it for a server that does not deliver, and not for a full disk.
    `/dev/full` answers every write with the real ENOSPC, so the disk is constructed and the failure is not."""
    # act / assert: the body meets the full disk
    with monkeypatch.context() as patched:
        patched.setattr(fetch, "_sink", lambda *args: open("/dev/full", "wb"))
        with pytest.raises(fetch.LocalFault, match="No space left on device"):
            fetch.download(f"{base}/whole", tmp_path / "f.bin")

    # act / assert: the rename is refused
    def refused(src, target, *args, **kwargs):
        raise PermissionError(errno.EACCES, "Permission denied")
    with monkeypatch.context() as patched:
        patched.setattr(os, "replace", refused)
        with pytest.raises(fetch.LocalFault, match="Permission denied"):
            fetch.download(f"{base}/whole", tmp_path / "f.bin")


@pytest.mark.parametrize("path", ["half", "blackhole", "nowhere"])
def test_what_the_server_or_the_network_did_is_no_fault_of_this_machine(base, tmp_path, path):
    with pytest.raises(fetch.DownloadError) as raised:
        fetch.download(f"{base}/{path}", tmp_path / "f.bin", timeout=0.5)

    assert not isinstance(raised.value, fetch.LocalFault)


def test_a_read_that_breaks_mid_body_is_no_fault_of_this_machine(base, tmp_path, monkeypatch):
    """A stall and a reset are an `OSError` as a full disk is; when it happened tells them apart."""
    real = fetch._respond

    def breaking(*args):
        response = real(*args)
        response.read = lambda size: (_ for _ in ()).throw(ConnectionResetError(errno.ECONNRESET, "reset by peer"))
        return response
    monkeypatch.setattr(fetch, "_respond", breaking)

    with pytest.raises(fetch.DownloadError, match="reset by peer") as raised:
        fetch.download(f"{base}/whole", tmp_path / "f.bin")

    assert not isinstance(raised.value, fetch.LocalFault)


def test_a_server_that_accepts_and_never_answers_fails_instead_of_hanging(base, tmp_path):
    """`urlretrieve` has no timeout, so a hung server hangs the command forever with no output at all -
    the second half of the same complaint that motivates the ticket."""
    # arrange
    started = time.monotonic()

    # act / assert
    with pytest.raises(fetch.DownloadError):
        fetch.download(f"{base}/blackhole", tmp_path / "f.bin", timeout=0.5)

    assert time.monotonic() - started < 10, "the timeout did not fire; the server sleeps for 20s"
    assert list(tmp_path.iterdir()) == []


# --- the one place a scheme is refused ------------------------------------------------------------


@pytest.mark.parametrize("url", [
    "http://download.docker.com/x.tgz",
    "file:///etc/passwd",
    "ftp://ftp.gnu.org/x.tgz",
    "/etc/passwd",
])
def test_only_https_is_ever_fetched(url, tmp_path):
    """The argument both `# noqa: S310` comments used to make in prose, made once in code instead.

    `urlretrieve` opens `file://` and `ftp://` without comment, so "the URL is a pinned https asset" was
    a property of the call site rather than of the code - true of the three call sites that existed and
    of no call site a consuming product writes.
    """
    # act / assert
    with pytest.raises(fetch.DownloadError, match="https"):
        fetch.download(url, tmp_path / "f.bin")

    assert list(tmp_path.iterdir()) == [], "a refused download still created a file"


# --- every hop of a redirect, not the first and the last ------------------------------------------
#
# The headers below are how the servers are told where to send the chain next: the handlers are shared
# module-level classes and the ports are only known at fixture time, so the URL travels with the
# request instead of being baked into the handler.


def test_an_ordinary_https_redirect_is_still_followed(base, tmp_path, monkeypatch):
    """The guard below must not become "refuse every redirect". The oras release asset IS one - GitHub
    redirecting to objects.githubusercontent.com - and it is one of the three call sites."""
    # arrange
    monkeypatch.setitem(ROUTES, "/hop", f"{base}/whole")

    # act
    with _capture(tty=False):
        fetch.download(f"{base}/hop", tmp_path / "f.bin")

    # assert
    assert (tmp_path / "f.bin").read_bytes() == BODY


def test_a_redirect_chain_may_not_pass_through_cleartext(base, cleartext, tmp_path, monkeypatch):
    """THE HOLE REVIEW FOUND, and the reason this file has a plaintext server in it.

    Checking the URL that was asked for and the URL that answered leaves the MIDDLE of the chain
    unchecked, and urllib's own rule there is not this module's: it admits `http`, `ftp` and even an
    empty scheme, and follows the whole thing before a caller sees anything. This chain starts on
    https and ENDS on https, so both checks passed while one hop travelled in the clear - and whoever
    is on the path for that hop writes the Location of the next one. What these call sites then do
    with what arrives is `chmod 0755` and run it.
    """
    # arrange: https -> http -> https, all three real
    monkeypatch.setitem(ROUTES, "/hop", f"{cleartext}/onward")
    monkeypatch.setitem(ROUTES, "cleartext-onward", f"{base}/whole")

    # act / assert
    with pytest.raises(fetch.DownloadError, match="https"):
        with _capture(tty=False):
            fetch.download(f"{base}/hop", tmp_path / "f.bin")

    assert list(tmp_path.iterdir()) == []


# --- what a CI log actually costs ------------------------------------------------------------------


def test_a_short_download_costs_a_log_two_lines(base, tmp_path):
    """The claim the module docstring makes, held to a count.

    Its first draft said ONE line and nothing disagreed - the opening paint happens before the
    throttle can suppress anything, so there were always two. Two is the right number (the opening
    line is where the size is), and now it is the number that is written down.
    """
    # act
    with _capture(tty=False) as shown:
        fetch.download(f"{base}/whole", tmp_path / "f.bin")

    # assert
    assert len([line for line in shown.text.split("\n") if line.strip()]) == 2, repr(shown.text)


def test_a_long_download_leaves_a_heartbeat_between_those_two(base, tmp_path, monkeypatch):
    """And the other half: a log is not left silent for the length of a 20-minute transfer. The
    interval is a module constant precisely so this can be driven without the function growing a
    parameter nobody asked for."""
    # arrange
    monkeypatch.setattr(fetch, "_LOG_INTERVAL_S", 0.05)

    # act
    with _capture(tty=False) as shown:
        fetch.download(f"{base}/whole", tmp_path / "f.bin")

    # assert
    assert len([line for line in shown.text.split("\n") if line.strip()]) > 2, repr(shown.text)
    assert "\r" not in shown.text, "the heartbeat is still ordinary log lines"


# --- the arithmetic, which is the only part worth a unit test -------------------------------------


def test_a_server_that_over_sends_cannot_produce_a_hundred_and_one_percent():
    """Clamped rather than trusted: the number is the server's, and the bar is ours."""
    line = fetch.render("x", received=120, total=100, elapsed=1.0, width=200, tick=0)

    assert "100%" in line and "101%" not in line


def test_all_but_the_last_bytes_is_not_a_hundred_percent():
    """Measured on the real 87.3 MB docker bundle, where a rounded percentage said `100%` beside
    `87.0 MB/87.3 MB`. An outcome that cannot tell "nearly" from "done" is the defect this repository
    hunts, and a bar is not exempt from it because it is only a display."""
    line = fetch.render("x", received=99_600, total=100_000, elapsed=1.0, width=200, tick=0)

    assert "100%" not in line
    assert " 99%" in line


def test_an_unknown_total_produces_no_percentage_and_no_bar():
    line = fetch.render("x", received=120, total=None, elapsed=1.0, width=200, tick=0)

    assert "%" not in line and "[" not in line


def test_no_elapsed_time_yet_is_not_a_division_by_zero():
    line = fetch.render("x", received=120, total=1000, elapsed=0.0, width=200, tick=0)

    assert "0 B/s" in line


def test_the_line_never_outgrows_the_room_it_was_given():
    """A wrapped `\\r` line is not a cosmetic problem: the terminal leaves a trail of half-lines behind,
    which is the exact failure the terminal branch exists to avoid."""
    line = fetch.render("a-long-label-for-a-narrow-window", received=1, total=2, elapsed=1.0,
                        width=20, tick=0)

    assert len(line) <= 20


# --- a short read can be resumed (si#176) ---------------------------------------------------------
#
# The discard this replaces exists for a measured reason and the replacement may not soften it: a
# `.part` that is resumed has to be provably the same object it was. So every test below ends on the
# FILE, byte for byte, and the three refusal shapes are driven against real servers rather than argued
# about - a server with no range support, a server that ignores the header without a word, and a `.part`
# that nothing proves anything about.


@pytest.fixture
def versioned():
    """The served object back at v1, and the request log empty. Both are module state, because the case
    worth driving is the object CHANGING between the two halves of one resume."""
    VERSION.update(etag='"v1"', body=BODY, send_etag=True, drop=False)
    SEEN.clear()
    yield VERSION
    VERSION.update(etag='"v1"', body=BODY, send_etag=True, drop=False)
    SEEN.clear()


def _ranges_asked_for():
    return [asked for _, asked, _ in SEEN if asked]


def test_a_dropped_connection_leaves_a_part_that_the_next_call_finishes(base, tmp_path, versioned):
    """THE TICKET. Five gigabytes over a VPN that drops at four and a half is not a retry policy.

    Both halves are real: the server announces the whole length and closes after half of it, and the
    second call carries a `Range` the server honours. The last assertion is the only one that settles
    it - the finished file against the original, byte for byte, because a resume that appends the wrong
    bytes produces a file of exactly the right length.
    """
    # arrange
    dest = tmp_path / "big.iso"

    # act: the drop
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)
    part = tmp_path / "big.iso.part"
    kept = part.stat().st_size

    # act: the resume
    with _capture(tty=False):
        fetch.download(f"{base}/resumable", dest, resume=True)

    # assert
    assert kept == len(BODY) // 2, "the part did not keep what arrived before the drop"
    assert _ranges_asked_for() == [f"bytes={kept}-"], f"the second call did not resume: {SEEN}"
    assert dest.read_bytes() == BODY, "the finished file is not the object that was served"
    assert not part.exists(), "the part outlived the file it became"
    assert not (tmp_path / "big.iso.part.source").exists(), "the sidecar was left behind"


def test_the_bytes_already_on_disk_are_not_fetched_a_second_time(base, tmp_path, versioned):
    """The property the ticket is actually buying, and the file alone cannot show it: a silent full
    re-download produces exactly the same file. What separates them is what crossed the wire."""
    # arrange
    dest = tmp_path / "big.iso"
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)

    # act
    with _capture(tty=False) as shown:
        fetch.download(f"{base}/resumable", dest, resume=True)

    # assert
    assert _ranges_asked_for() == [f"bytes={len(BODY) // 2}-"]
    # And the reporting counts the bytes already on disk: a resume that started its percentage at zero
    # would tell the operator it is doing the whole thing again.
    assert "50%" in shown.text or "51%" in shown.text, (
        f"the resumed transfer did not start from what it already had: {shown.text!r}")


def test_a_server_with_no_range_support_is_downloaded_again_rather_than_appended_to(
        base, tmp_path, versioned):
    """The decision si#176 asks for out loud: no range support means a FRESH download, in the same call.

    It is the same rule as the case below and that is deliberate - `Accept-Ranges: none` is a claim, and
    a claim is not what this reads. The status line is: anything that is not a `206` is the whole object
    again, so the part is truncated before a byte of it is written.
    """
    # arrange
    dest = tmp_path / "tool.tgz"
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/norange", dest, resume=True, repeat=False)
    assert (tmp_path / "tool.tgz.part").stat().st_size == len(BODY) // 2

    # act
    with _capture(tty=False):
        fetch.download(f"{base}/norange", dest, resume=True)

    # assert
    assert _ranges_asked_for() == [f"bytes={len(BODY) // 2}-"], "no range was ever asked for"
    assert dest.read_bytes() == BODY, "half a body was left in front of a whole one"
    assert len(dest.read_bytes()) == len(BODY), "the file grew by the half that was already there"


def test_a_server_that_ignores_range_without_a_word_is_detected_rather_than_appended_to(
        base, tmp_path, versioned):
    """THE CASE THAT CORRUPTS A FILE WHILE LOOKING LIKE IT WORKED, and the reason the rule is the status
    line rather than a header.

    This server says nothing at all: no `Accept-Ranges`, no `Content-Range`, no `206`. It just sends the
    whole body to a request that asked for the tail of it. A client that trusts its own `Range` and
    appends ends up with 384000 bytes where 256000 were served - the right file nowhere inside it - and
    no length check can see it, because the length it compares against is the one the server announced
    for the part it never sent.
    """
    # arrange
    dest = tmp_path / "tool.tgz"
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/ignores-range", dest, resume=True, repeat=False)

    # act
    with _capture(tty=False):
        fetch.download(f"{base}/ignores-range", dest, resume=True)

    # assert
    assert _ranges_asked_for() == [f"bytes={len(BODY) // 2}-"]
    assert dest.read_bytes() == BODY
    assert BODY[:len(BODY) // 2] + BODY != dest.read_bytes(), "the naive append is what landed"


def test_a_range_the_server_confirms_but_did_not_serve_is_refused(base, tmp_path, versioned):
    """A `206` whose `Content-Range` starts somewhere else is not a partial response to THIS request.

    Nothing here can guess what to do with it: the bytes may be the whole object, they may be a
    different window, and the only honest answer is to refuse rather than to decide. Driven because a
    client that reads the status and skips the header treats this exactly like a good resume.
    """
    # arrange
    dest = tmp_path / "tool.tgz"
    part = tmp_path / "tool.tgz.part"
    part.write_bytes(BODY[:len(BODY) // 2])
    (tmp_path / "tool.tgz.part.source").write_text(f"{base}/wrongrange\n\"v1\"\n")

    # act / assert
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError, match="Content-Range"):
            fetch.download(f"{base}/wrongrange", dest, resume=True, repeat=False)

    assert not dest.exists(), "a body nobody could place was written to the final name"
    assert part.read_bytes() == BODY[:len(BODY) // 2], (
        "bytes that were already proven were deleted over a failure that said nothing about them")


def test_a_part_the_object_no_longer_matches_is_thrown_away_rather_than_completed(
        base, tmp_path, versioned):
    """The `.part` that does not match. The bytes are half of one object, the server now has another,
    and the two are the same length so no arithmetic will ever notice.

    What notices is `If-Range`: the sidecar recorded the version those bytes came from, the server no
    longer has it, and RFC 9110 says the answer is the whole current object with a `200`. Which is the
    same rule as the two tests above, arriving from a third direction.
    """
    # arrange
    dest = tmp_path / "big.iso"
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)
    VERSION["etag"], VERSION["body"] = '"v2"', OTHER

    # act
    with _capture(tty=False):
        fetch.download(f"{base}/resumable", dest, resume=True)

    # assert
    assert SEEN[-1][2] == '"v1"', f"the resume did not say which version it had: {SEEN}"
    assert dest.read_bytes() == OTHER, "the object that is actually there is not what landed"
    assert dest.read_bytes() != BODY[:len(BODY) // 2] + OTHER[len(OTHER) // 2:], (
        "two different objects were spliced into one file of exactly the right length")


def test_a_part_nothing_proves_anything_about_is_not_resumed(base, tmp_path, versioned):
    """A `.part` with no sidecar beside it - left by an older version, a crash between the two writes,
    or a completely different URL. There is no validator, so there is no way to ask the server whether
    those bytes are still the right ones, and a resume that cannot ask is a guess.

    Discarded locally, before a socket is opened: the request that follows carries no `Range` at all.
    """
    # arrange
    dest = tmp_path / "f.bin"
    part = tmp_path / "f.bin.part"
    part.write_bytes(b"garbage" * 1000)

    # act: this server drops halfway whenever it is asked without a `Range`, which is exactly what has
    # to happen here - so the first call is the proof and the second one only shows the recovery works.
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)
    with _capture(tty=False):
        fetch.download(f"{base}/resumable", dest, resume=True)

    # assert
    assert _ranges_asked_for() == [f"bytes={len(BODY) // 2}-"], (
        f"bytes nobody vouched for were resumed: {SEEN}")
    assert dest.read_bytes() == BODY
    assert b"garbage" not in dest.read_bytes()


def test_a_part_recorded_against_another_url_is_not_resumed(base, tmp_path, versioned):
    """The same rule with the sidecar present and naming somewhere else. One destination, two sources,
    and the bytes belong to the one that is not being asked for."""
    # arrange
    dest = tmp_path / "f.bin"
    (tmp_path / "f.bin.part").write_bytes(BODY[:1000])
    (tmp_path / "f.bin.part.source").write_text('https://elsewhere.test/f.bin\n"v1"\n')

    # act
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)
    first = list(SEEN)
    with _capture(tty=False):
        fetch.download(f"{base}/resumable", dest, resume=True)

    # assert
    assert [asked for _, asked, _ in first if asked] == [], (
        f"a part recorded against another URL was resumed: {first}")
    assert dest.read_bytes() == BODY


def test_a_part_longer_than_the_object_does_not_wedge_the_download_forever(
        base, tmp_path, versioned):
    """`416 Range Not Satisfiable`, which is what a server answers when the part claims more bytes than
    the object has. Without an answer to it the retry asks the same impossible question every run and
    the download never completes again - a resume that cannot recover is worse than no resume."""
    # arrange
    dest = tmp_path / "big.iso"
    part = tmp_path / "big.iso.part"
    part.write_bytes(BODY + b"and then some")
    (tmp_path / "big.iso.part.source").write_text(f"{base}/resumable\n\"v1\"\n")

    # act: the impossible range is asked once, refused with 416, and the same call asks again for the
    # whole object - which this server answers by dropping halfway, so the recovery takes two calls.
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)
    after_the_416 = part.stat().st_size
    with _capture(tty=False):
        fetch.download(f"{base}/resumable", dest, resume=True)

    # assert
    assert _ranges_asked_for()[0] == f"bytes={len(BODY) + 13}-", f"the 416 was never provoked: {SEEN}"
    assert after_the_416 == len(BODY) // 2, "the part that cannot exist survived the refusal"
    assert dest.read_bytes() == BODY
    assert not part.exists()


def test_without_resume_nothing_survives_a_failed_download(base, tmp_path, versioned):
    """The promise si#142 made and si#176 may not quietly withdraw. `resume` is opt-in precisely so the
    three call sites this kernel has - a docker bundle, an oras archive, `get-pip.py`, all small - keep
    the behaviour they were given: a failure leaves the destination directory as it found it.
    """
    # act
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", tmp_path / "small.tgz")

    # assert
    assert list(tmp_path.iterdir()) == [], "a partial file survived a download that did not ask to"


def test_a_resume_that_fails_again_keeps_what_it_got_and_says_so(base, tmp_path, versioned):
    """The message, because the discard's message is what the ticket quoted. A failure that kept the
    bytes must not print the sentence that says it threw them away."""
    # act
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError) as refusal:
            fetch.download(f"{base}/resumable", tmp_path / "big.iso", resume=True, repeat=False)

    # assert
    assert "discarded" not in str(refusal.value), str(refusal.value)
    assert "resume" in str(refusal.value).lower(), str(refusal.value)
    assert (tmp_path / "big.iso.part").read_bytes() == BODY[:len(BODY) // 2]


def test_bytes_no_response_vouched_for_are_not_kept_beside_a_sidecar_that_names_another_version(
        base, tmp_path, versioned):
    """FOUND IN REVIEW, and the reason `keep` is decided by the response and not by what was on disk
    before the request.

    The sequence: a partial file and a sidecar naming `"v1"` exist; the object has moved on, so the
    server answers `200` with the whole current body - and THIS response carries no validator at all,
    which servers do inconsistently. The partial file is then truncated and refilled from an object
    nobody vouched for. If that transfer also dies, keeping the pair would leave bytes on disk beside a
    sidecar naming a version they are not, and the only thing standing between that and a spliced file
    on the next run would be the server getting `If-Range` right a second time.
    """
    # arrange
    dest = tmp_path / "big.iso"
    part = tmp_path / "big.iso.part"
    source = tmp_path / "big.iso.part.source"
    part.write_bytes(BODY[:len(BODY) // 2])
    source.write_text(f"{base}/resumable\n\"v1\"\n")
    VERSION.update(etag='"v2"', body=OTHER, send_etag=False, drop=True)

    # act
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)

    # assert
    assert SEEN[-1][2] == '"v1"', f"the version on disk was never put to the server: {SEEN}"
    assert not part.exists(), "bytes no response vouched for were kept for a later resume"
    assert not source.exists(), "a sidecar outlived the bytes it was describing"


def test_a_confirmed_206_that_carries_no_etag_still_resumes(base, tmp_path, versioned):
    """The other side of the same decision, and the reason it is not simply "no validator, no keep".

    A `206` is the server having compared `If-Range` and honoured it. Whether it repeats the version in
    that response is its own business - many do not - and the sidecar's validator is exactly the one it
    just ruled on. Throwing the partial file away there would turn a resume off against those servers
    and nothing would ever say so.
    """
    # arrange
    dest = tmp_path / "big.iso"
    part = tmp_path / "big.iso.part"
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)
    VERSION.update(send_etag=False, drop=True)

    # act: a 206 with no ETag that ALSO dies halfway. A transfer that completes takes the partial file
    # with it whatever the rule says, so this is the only shape that can see the decision at all.
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)
    grown = part.stat().st_size
    VERSION["drop"] = False
    with _capture(tty=False):
        fetch.download(f"{base}/resumable", dest, resume=True)

    # assert
    assert grown == len(BODY) // 2 + len(BODY) // 4, (
        "the confirmed 206 that carried no ETag was thrown away instead of continued")
    assert (tmp_path / "big.iso.part.source").exists() is False, "the sidecar outlived the file"
    assert _ranges_asked_for() == [f"bytes={len(BODY) // 2}-", f"bytes={grown}-"], repr(SEEN)
    assert dest.read_bytes() == BODY


def test_a_sidecar_that_is_not_valid_utf8_raises_downloaderror_and_nothing_else(
        base, tmp_path, versioned):
    """FOUND IN REVIEW. `_resume_point` runs BEFORE this function's own try block, and `read_text`
    answers a corrupted sidecar with `UnicodeDecodeError` - a `ValueError`, caught by nothing. It
    escaped `download` raw, past a docstring promising `DownloadError` and only that. Same shape as the
    idna `ValueError` this module already recorded once.
    """
    # arrange
    dest = tmp_path / "big.iso"
    (tmp_path / "big.iso.part").write_bytes(BODY[:1000])
    (tmp_path / "big.iso.part.source").write_bytes(b"\xff\xfe not utf-8 at all\n")

    # act / assert: a half-written sidecar is provenance nobody has, so it downloads from scratch -
    # and the server drops halfway, which is an ordinary DownloadError and not a decoding crash.
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)

    assert _ranges_asked_for() == [], f"a sidecar nobody could read was trusted anyway: {SEEN}"


def test_a_resume_still_refuses_a_chain_through_cleartext(base, cleartext, tmp_path, monkeypatch,
                                                          versioned):
    """si#176 changed HOW the request is built - a `Request` carrying headers instead of a bare URL -
    and the scheme guard rides on the opener, not on the argument. So the hop rule is re-driven on the
    resumed path, because a guard that used to hold and is never asked again is how one quietly stops.
    """
    # arrange: a part to resume, then a chain https -> http -> https
    dest = tmp_path / "big.iso"
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, repeat=False)
    monkeypatch.setitem(ROUTES, "/hop", f"{cleartext}/onward")
    monkeypatch.setitem(ROUTES, "cleartext-onward", f"{base}/resumable")
    (tmp_path / "big.iso.part.source").write_text(f"{base}/hop\n\"v1\"\n")

    # act / assert
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError, match="https"):
            fetch.download(f"{base}/hop", dest, resume=True, repeat=False)

    assert not dest.exists()
    assert (tmp_path / "big.iso.part").read_bytes() == BODY[:len(BODY) // 2], (
        "the proven bytes were deleted over a redirect that said nothing about them")


def test_a_resume_survives_an_ordinary_https_redirect(base, tmp_path, monkeypatch, versioned):
    """And the other half, which the oras call site actually needs: GitHub redirects its release assets
    to objects.githubusercontent.com, so a resume that lost its `Range` on the hop would silently
    re-download the whole thing every time and nothing would ever say so."""
    # arrange
    dest = tmp_path / "big.iso"
    monkeypatch.setitem(ROUTES, "/hop", f"{base}/resumable")
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/hop", dest, resume=True, repeat=False)

    # act
    with _capture(tty=False):
        fetch.download(f"{base}/hop", dest, resume=True)

    # assert
    assert _ranges_asked_for() == [f"bytes={len(BODY) // 2}-"], (
        f"the Range did not survive the redirect: {SEEN}")
    assert dest.read_bytes() == BODY


# --- what the numbers look like (si#178) ----------------------------------------------------------


@pytest.mark.parametrize("count, shown", [
    (0, "0 B"),
    (947, "947 B"),
    (999, "999 B"),
    (1_000, "1.0 KB"),
    (1_024_000, "1.0 MB"),
    (2_400_000, "2.4 MB"),
    (450_000_000, "450.0 MB"),
    (1_100_000_000, "1.1 GB"),
    (11_240_000_000, "11.2 GB"),
    (5_000_000_000_000, "5,000.0 GB"),
])
def test_the_rendered_strings(count, shown):
    """Every string this function can produce a shape of, written out rather than described. si#178 is
    a request about two characters, and two characters are only arguable against the actual output."""
    assert fetch.human_bytes(count) == shown


def test_the_unit_stays_decimal_which_is_the_half_of_the_argument_that_does_not_move():
    """si#178 asks for `KB` and a separator. It does NOT ask for 1024, and the ticket is the best
    argument against it: the product it came from caps a channel at 450'000'000 bytes because the
    channel rejects at 500 MB decimal, and its 1024-based helper called that `429.2 MB` - comfortably
    under a cap it was in fact sitting on. That confusion cost it a failed publish."""
    assert fetch.human_bytes(450_000_000) == "450.0 MB"
    assert fetch.human_bytes(450_000_000) != "429.2 MB"
    assert fetch.human_bytes(1_024) == "1.0 KB", "1024 bytes is a kilobyte and a bit, not a kibibyte"


def test_a_thousands_separator_is_reachable_in_the_top_unit_and_at_one_rounding_edge():
    """Worth writing down because si#178's two examples imply a separator is everywhere, and it is not.

    Every unit but the largest hands over at the next 1000, so `KB` and `MB` carry three digits and no
    separator - `450.0 MB`, `999.9 MB`. `GB` has nothing above it, which is where a separator is both
    reachable and wanted: a run that moves twelve 5 GB media says `60.0 GB` and a year of them says
    `5,000.0 GB`.

    The one exception is arithmetic rather than design and it predates this change: `.1f` rounds
    `999.999` up, so the fifty byte counts just under a megabyte render as `1,000.0 KB` instead of
    handing over to `1.0 MB`. Recorded rather than fixed - si#178 asked for two characters, the wart is
    a scale boundary, and a display that rounds is allowed to round.
    """
    assert fetch.human_bytes(999_499) == "999.5 KB"
    assert fetch.human_bytes(999_499_000) == "999.5 MB"
    assert fetch.human_bytes(999_999) == "1,000.0 KB"
    assert fetch.human_bytes(1_000_000_000_000) == "1,000.0 GB"


def test_the_rate_carries_the_same_shape():
    assert fetch.human_rate(2_400_000) == "2.4 MB/s"
    assert fetch.human_rate(5_000_000_000_000) == "5,000.0 GB/s"


# --- the binary twin, and why it is a second name rather than a flag (si#192) -------------------------


@pytest.mark.parametrize("count, decimal, binary", [
    (0, "0 B", "0 B"),
    (947, "947 B", "947 B"),
    (999, "999 B", "999 B"),
    (1_000, "1.0 KB", "1000 B"),
    (1_024, "1.0 KB", "1.0 KiB"),
    (450_000_000, "450.0 MB", "429.2 MiB"),
    (1_100_000_000, "1.1 GB", "1.0 GiB"),
    (11_240_000_000, "11.2 GB", "10.5 GiB"),
    (5_000_000_000_000, "5,000.0 GB", "4,656.6 GiB"),
])
def test_the_rendered_strings_of_both_scales(count, decimal, binary):
    """The pair written out side by side rather than described, because si#192 is a request about which
    of two numbers a reader is looking at, and that is only arguable against the actual output."""
    assert fetch.human_bytes(count) == decimal
    assert fetch.human_bytes_binary(count) == binary


def test_the_ticket_s_own_number_renders_as_neither_of_the_two_strings_that_cost_a_publish():
    """si#192's whole case, driven. That product caps a channel at 450'000'000 bytes because the channel
    rejects at 500 MB decimal, and a 1024-based helper spelling its units `MB` called that `429.2 MB` -
    comfortably under a cap it was in fact sitting on. That confusion cost a failed publish.

    So the danger is not the arithmetic, it is the LABEL: `429.2 MB` is the string that lies. Neither
    function may produce it, and the binary one says `MiB` precisely so that the two outputs disagree
    about the unit and not only about the digits."""
    assert fetch.human_bytes(450_000_000) == "450.0 MB"
    assert fetch.human_bytes_binary(450_000_000) == "429.2 MiB"
    assert "429.2 MB" not in (fetch.human_bytes(450_000_000), fetch.human_bytes_binary(450_000_000))


def test_a_scaled_string_can_never_be_read_as_the_other_function_s():
    """THE PROPERTY THE NAME ALONE DOES NOT BUY, and the reason this is not `human_bytes(n, binary=True)`.

    A distinct name keeps the two apart at the CALL SITE. It does nothing for the reader of a LOG, who
    has one string and no call site - and the log is where si#192's publish was lost. So the unit tokens
    are disjoint the moment a scale is applied: `KB`/`MB`/`GB` against `KiB`/`MiB`/`GiB`.

    Stated as the whole disjunction rather than as a threshold: either the two strings are IDENTICAL,
    which may only happen below the decimal function's first scale, or their unit tokens differ. Below
    1000 both say `947 B` - the same count of the same bytes, with no ambiguity for a unit to resolve -
    and between 1000 and 1023 they part company on the unit (`1.0 KB` against `1000 B`) rather than
    agreeing. Writing it as one rule leaves no third case to forget.
    """
    for count in (0, 1, 947, 999, 1_000, 1_023, 1_024, 500_000, 999_999, 1_048_575,
                  450_000_000, 5_000_000_000_000):
        decimal, binary = fetch.human_bytes(count), fetch.human_bytes_binary(count)
        if decimal == binary:
            assert count < 1_000, (
                f"{count} renders identically as {decimal!r} on both scales, above the point where the "
                f"two disagree about the arithmetic - so the string is the same and the meaning is not")
            continue
        assert decimal.split()[-1] != binary.split()[-1], (
            f"{count} renders as {decimal!r} and {binary!r} - the units are the same token, so a "
            f"reader with one of these strings cannot tell which function produced it")


def test_the_separator_reaches_the_top_unit_only_here_too():
    """Mirrored from `human_bytes` deliberately, down to the wart, because a pair a reader has to learn
    twice is a pair that gets misread.

    `GiB` is the one unit with nothing above it and therefore the one place a separator is both
    reachable and wanted. The other place it appears is the rounding edge `human_bytes` already
    records: `.1f` rounds `1023.999` up, so the counts just under the next scale render as
    `1,024.0 KiB` instead of handing over to `1.0 MiB`. Carried across rather than fixed - it is a
    scale boundary in a display that is allowed to round, and a twin that rounded differently from its
    decimal partner would be a worse answer than a shared wart.
    """
    assert fetch.human_bytes_binary(1_048_575) == "1,024.0 KiB", "the shared rounding edge"
    assert fetch.human_bytes(999_999) == "1,000.0 KB", "which the decimal one has at its own boundary"
    assert fetch.human_bytes_binary(1_073_741_824) == "1.0 GiB"
    assert fetch.human_bytes_binary(1_099_511_627_776) == "1,024.0 GiB"


# --- the mode a fetched file gets (si#497) ------------------------------------------------------------


@contextmanager
def _umask(mask):
    old = os.umask(mask)
    try:
        yield
    finally:
        os.umask(old)


def test_a_fetched_file_has_the_mode_a_plain_open_gives_with_or_without_resume(base, tmp_path):
    """firn measured 0600 from `download` without `resume` (`mkstemp`) and the umask's mode with it, so
    one adapter gave two modes and another uid sharing the checkout could not read the first."""
    # arrange: a known umask, under which mkstemp's 0600 and open()'s 0644 differ
    with _umask(0o022):
        (tmp_path / "plain").write_bytes(b"")
        # act
        with _capture(tty=False):
            fetch.download(f"{base}/whole", tmp_path / "staged.bin")
            fetch.download(f"{base}/whole", tmp_path / "resumed.bin", resume=True)

    # assert
    modes = {name: (tmp_path / name).stat().st_mode & 0o777 for name in ("plain", "staged.bin", "resumed.bin")}
    assert modes == {"plain": 0o644, "staged.bin": 0o644, "resumed.bin": 0o644}


# --- a pinned sha256 (si#668) -------------------------------------------------------------------------


def test_a_body_that_matches_its_pinned_sha256_lands(base, tmp_path):
    # arrange
    import hashlib
    dest = tmp_path / "tool.tgz"

    # act
    with _capture(tty=False):
        fetch.download(f"{base}/whole", dest, sha256=hashlib.sha256(BODY).hexdigest())

    # assert
    assert dest.read_bytes() == BODY


def test_a_body_that_does_not_match_its_pinned_sha256_writes_nothing_and_says_what_it_got(base, tmp_path):
    """The whole of the pin: a tampered body is refused before anything can read it under the final name,
    and the refusal names the file, the URL, what was expected and what arrived."""
    # arrange
    import hashlib
    dest = tmp_path / "tool.tgz"
    pinned = "0" * 64

    # act
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError) as refused:
            fetch.download(f"{base}/whole", dest, sha256=pinned)

    # assert
    said = str(refused.value)
    assert f"{base}/whole" in said and str(dest) in said
    assert pinned in said and hashlib.sha256(BODY).hexdigest() in said
    assert list(tmp_path.iterdir()) == [], "a body that failed its pin was left on disk"


def test_a_resumed_body_that_does_not_match_its_pin_keeps_no_part_to_resume_from(base, tmp_path, versioned):
    """A part that ends in a wrong file is not worth resuming: the next call would complete it into the
    same refusal, forever."""
    # arrange
    dest = tmp_path / "big.iso"

    # act
    with _capture(tty=False):
        with pytest.raises(fetch.DownloadError):
            fetch.download(f"{base}/resumable", dest, resume=True, sha256="0" * 64)
        with pytest.raises(fetch.DownloadError, match="sha256"):
            fetch.download(f"{base}/resumable", dest, resume=True, sha256="0" * 64)

    # assert
    assert list(tmp_path.iterdir()) == [], "a part that can only complete into a refusal was kept"


# --- headers for the first hop only (si#900) --------------------------------------------------------


def test_download_sends_headers_unredirected():
    """The token is for the host asked, never for the host a redirect names."""
    request = fetch._request("https://api.github.com/x", 0, "", headers={"Authorization": "token t"})
    assert request.unredirected_hdrs.get("Authorization") == "token t"
    assert "Authorization" not in request.headers


def test_a_private_asset_redirect_reaches_storage_without_the_token(base, tmp_path, monkeypatch):
    """A private release asset: the API is asked with the token, answers with a redirect to object
    storage, and this storage refuses a request still carrying `Authorization` - so the download only
    works when the header stays on the first hop, and the test cannot pass with the token forwarded."""
    # arrange
    monkeypatch.setitem(ROUTES, "/asset", f"{base}/storage")
    SEEN.clear()
    dest = tmp_path / "f.bin"

    # act
    with _capture(tty=False):
        fetch.download(f"{base}/asset", dest,
                       headers={"Authorization": "token t", "Accept": "application/octet-stream"})

    # assert
    assert dest.read_bytes() == BODY
    assert SEEN == [("/storage", None, None)], SEEN


# --- asked again when no answer came (si#1444) ------------------------------------------------------------


@pytest.fixture
def flaky(base, monkeypatch):
    """`/flaky` with its script to fill, and the pauses it cost."""
    slept: list = []
    monkeypatch.setattr(fetch.askagain, "PAUSES", (5.0, 15.0, 30.0))
    # a module of its own, because the server's pauses are `time.sleep` too
    monkeypatch.setattr(fetch.askagain, "time", types.SimpleNamespace(sleep=slept.append, monotonic=time.monotonic))
    FLAKY.clear()
    FLAKED.clear()
    yield f"{base}/flaky", slept
    FLAKY[:] = [200]
    FLAKED.clear()


@pytest.mark.parametrize("does, named", [("drop", "no answer"), ("silent", "no answer"), ("half", "the body broke off"), (429, "HTTP 429"),
                                         (502, "HTTP 502"), (503, "HTTP 503"), (504, "HTTP 504")])
def test_a_download_that_got_no_answer_once_is_asked_again_with_a_line_of_its_own(flaky, tmp_path, does, named):
    # arrange
    url, slept = flaky
    FLAKY[:] = [does, 200]

    # act
    with _capture(tty=False) as shown:
        fetch.download(url, tmp_path / "f.bin", label="the tool", timeout=0.5)

    # assert
    assert (tmp_path / "f.bin").read_bytes() == BODY and [each.name for each in tmp_path.iterdir()] == ["f.bin"]
    assert slept == [20.0 if does == 429 else 5.0]
    assert shown.text.count(f"the tool: {named}; attempt 2 of 4") == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410, 500])
def test_every_other_answer_to_a_download_stands(flaky, tmp_path, status):
    # arrange
    url, slept = flaky
    FLAKY[:] = [status]

    # act
    with pytest.raises(fetch.DownloadError, match=str(status)):
        fetch.download(url, tmp_path / "f.bin")

    # assert
    assert len(FLAKED) == 1 and slept == []


def test_a_server_that_stays_away_ends_the_download_and_says_how_often_it_was_asked(flaky, tmp_path):
    # arrange
    url, slept = flaky
    FLAKY[:] = [503]

    # act
    with pytest.raises(fetch.DownloadError, match=r"503.*asked in 4 attempts over \d+ s") as raised:
        fetch.download(url, tmp_path / "f.bin")

    # assert: the cause is the error itself, which `build:fetch` reads
    assert len(FLAKED) == 4 and slept == [5.0, 15.0, 30.0] and list(tmp_path.iterdir()) == []
    assert getattr(raised.value.__cause__, "code", 0) == 503


def test_a_caller_with_another_source_asks_once(flaky, tmp_path):
    # arrange
    url, slept = flaky
    FLAKY[:] = ["drop", 200]

    # act
    with pytest.raises(fetch.DownloadError):
        fetch.download(url, tmp_path / "f.bin", repeat=False)

    # assert
    assert len(FLAKED) == 1 and slept == []


def test_a_wrong_checksum_and_a_full_disk_are_not_asked_for_again(flaky, tmp_path, monkeypatch):
    # arrange
    url, slept = flaky
    FLAKY[:] = [200]

    # act
    with pytest.raises(fetch.DownloadError, match="not the pinned file"):
        fetch.download(url, tmp_path / "f.bin", sha256="0" * 64)
    monkeypatch.setattr(fetch, "_sink", lambda *args: open("/dev/full", "wb"))
    with pytest.raises(fetch.LocalFault):
        fetch.download(url, tmp_path / "f.bin")

    # assert
    assert len(FLAKED) == 2 and slept == []


def test_a_certificate_nobody_here_trusts_is_an_answer(flaky, tmp_path, monkeypatch):
    # arrange: the server's own CA is not trusted
    url, slept = flaky
    monkeypatch.delenv("SSL_CERT_FILE")

    # act
    with pytest.raises(fetch.DownloadError, match="CERTIFICATE_VERIFY_FAILED"):
        fetch.download(url, tmp_path / "f.bin")

    # assert
    assert slept == []


def test_a_resumed_download_goes_on_from_what_arrived_in_the_same_call(base, tmp_path, versioned):
    # act: the server drops a request without a `Range` halfway
    fetch.download(f"{base}/resumable", tmp_path / "big.iso", resume=True)

    # assert
    assert _ranges_asked_for() == [f"bytes={len(BODY) // 2}-"] and len(SEEN) == 2
    assert (tmp_path / "big.iso").read_bytes() == BODY


def test_a_long_transfer_whose_bytes_are_kept_is_no_time_lost(base, tmp_path, versioned, monkeypatch):
    """A medium that drops after a quarter of an hour goes on; without `resume` that time is lost, and the limit is reached."""
    # arrange: any attempt is longer than the limit
    monkeypatch.setattr(fetch.askagain, "MOST", 0.0)

    # act / assert
    fetch.download(f"{base}/resumable", tmp_path / "big.iso", resume=True)
    with pytest.raises(fetch.DownloadError, match="in 1 attempt over"):
        fetch.download(f"{base}/half", tmp_path / "f.bin")


def test_a_repeat_sends_the_token_to_the_first_host_only(flaky, base, tmp_path, monkeypatch):
    # arrange: the API redirects to a storage that is away once
    url, _ = flaky
    FLAKY[:] = [503, 200]
    monkeypatch.setitem(ROUTES, "/api", url)

    # act
    fetch.download(f"{base}/api", tmp_path / "f.bin", headers={"Authorization": "token T"})

    # assert
    assert [token for _, token in FLAKED] == [None, None]


@pytest.mark.parametrize("status, asked", [(403, 1), (407, 1), (503, 4)])
def test_a_proxy_that_refuses_has_answered(flaky, tmp_path, monkeypatch, status, asked):
    # arrange: a real proxy, which answers the CONNECT itself
    _, slept = flaky
    seen = []

    class Proxy(BaseHTTPRequestHandler):
        def do_CONNECT(self):  # noqa: N802
            seen.append(self.path)
            self.send_error(status)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("https_proxy", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("no_proxy", "")

    # act
    try:
        with pytest.raises(fetch.DownloadError, match=f"Tunnel connection failed: {status}"):
            fetch.download("https://example.invalid/f.bin", tmp_path / "f.bin")
    finally:
        server.shutdown()
        server.server_close()

    # assert
    assert len(seen) == asked and len(slept) == asked - 1


def test_a_url_without_a_host_is_not_asked_for_again(flaky, tmp_path):
    # arrange
    _, slept = flaky

    # act
    with pytest.raises(fetch.DownloadError, match="no host given"):
        fetch.download("https:///f.bin", tmp_path / "f.bin")

    # assert
    assert slept == []


@pytest.mark.parametrize("does", ["drop", "half"])
def test_the_time_of_an_attempt_that_kept_nothing_is_lost(flaky, tmp_path, monkeypatch, does):
    # arrange: every look at the clock is a second later, and there is room for the first pause and not for the attempt before it
    url, slept = flaky
    FLAKY[:] = [does, 200]
    clock = itertools.count()
    monkeypatch.setattr(fetch.askagain, "time", types.SimpleNamespace(sleep=slept.append, monotonic=lambda: float(next(clock))))
    monkeypatch.setattr(fetch.askagain, "MOST", 5.5)

    # act
    with pytest.raises(fetch.DownloadError):
        fetch.download(url, tmp_path / "f.bin")

    # assert
    assert len(FLAKED) == 1 and slept == []
