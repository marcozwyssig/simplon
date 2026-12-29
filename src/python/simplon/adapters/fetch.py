"""Every file this kernel pulls over HTTP, with the transfer saying that it is alive (si#142).

WHY ONE FUNCTION. Three places downloaded a file and all three were a bare `urllib.request.urlretrieve`
- the static docker CLI bundle, the oras release archive, `get-pip.py`. A user waiting on the first of
those saw nothing at all: no bytes, no total, no indication the process was running rather than hung.
Three call sites is also three places where the same four questions were answered differently or not at
all, and the fourth answer was going to be written by a consuming product. So the function is PUBLIC:
`simplon.adapters.fetch.download` is what a product reaches for instead of writing a fourth silent one.

WHAT IT REFUSES, AND WHY THAT IS THE INTERESTING PART. `urlretrieve` opens `file://` and `ftp://`
without comment. Two of the three call sites carried a `# noqa: S310` with a comment arguing that their
URL was a pinned https asset, which was true of those three URLs and is a property of the CALL SITE
rather than of the code - it says nothing at all about the next caller. Here the argument is made once,
in code, for everybody: anything but https is refused, before a socket is opened, and on EVERY HOP of a
redirect chain. The last part is a review correction. The first draft checked the URL asked for and the
URL that answered, which leaves the middle of a chain to urllib's rule rather than to this one - and
urllib's admits `http`, `ftp` and an empty scheme, so `https -> http -> https` passed both checks with
one hop travelling in the clear.

THE THREE OTHER THINGS `urlretrieve` DOES NOT DO.

  - It has NO timeout. A server that accepts the connection and never answers hangs the command
    forever, with no output - which is the same complaint as the silence, arriving from the other side.
  - It writes straight to the destination, so an interrupted download leaves a file under the final
    name. A half-written `docker.tgz` that the next run reads as cached is a defect that hides for
    weeks. Here the bytes land on a temporary name in the same directory and are `os.replace`d into
    place only once the whole body has arrived.
  - It cannot tell a complete body from a truncated one, and neither can the layer under it. Measured:
    `http.client.HTTPResponse.read(amt)` on a connection that closed halfway returns `b""` and raises
    NOTHING. A loop that trusts EOF therefore renames a half file onto the final name - the very defect
    the temporary name exists to prevent, walking in through a door the temporary name was not
    watching. That is why what arrived is compared with what was announced.

NO NEW DEPENDENCY, AND `rich` IN PARTICULAR. `pyproject.toml` records the decision: this kernel imports
nothing from rich, and a floor of its own could only be tighter than typer's for no gain. A bar is about
thirty lines of standard library, and acquiring a dependency in a package every product installs in
order to draw one is the wrong trade. Importing an undeclared one would be worse, not better: a
dependency we do not import is a claim we cannot keep, and an import we do not declare is a claim we
cannot make.

WHAT si#176 ADDED, AND WHERE THE ARGUMENT FOR IT IS. `download(..., resume=True)` keeps what arrived
when a transfer dies mid-body and continues from there on the next call. It is opt-in: the three
artefacts this kernel fetches are small, and for them a clean retry beats the machinery. It exists
because the moment a product fetches something large - a five-gigabyte medium over a link that is
sometimes a VPN - discarding four and a half gigabytes stops being a retry policy and becomes a reason
to write a fourth downloader, which is the thing this module was made to prevent. A resume is also the
one change that can reopen the truncation hole above, so the rules it has to satisfy, and the case that
corrupts a file while looking like it worked, are written out above `_validator` rather than here.

WHAT si#1444 ADDED. A download that got no answer (a lost connection, a time limit, a name that could not be resolved, a body that ended
early) or a 429, 502, 503 or 504 is asked for again, with the pauses and the limits of `askagain` and a line per repeat. This module used
to leave that to its caller, and no caller did it: in one night three runs of simplon's own CI were red for one lost connection each.
NOT ASKED AGAIN: every other answer, above all 401, 403 and 404; a body that is not the pinned one; a refused address; a certificate that
is not trusted; and a `LocalFault`. A caller with another source for the same bytes passes `repeat=False` and asks that one first.
"""
from __future__ import annotations

import http.client
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import IO, Any
from urllib.parse import urlsplit

from simplon.adapters import askagain, checksum
from simplon.kernel import filelock, log

#: How long a single socket operation may take. It bounds the connect AND every individual read, which
#: is the shape this needs: a slow 60 MB download is fine and a stall of half a minute is not.
DEFAULT_TIMEOUT_S = 30.0

#: THE ONE PLACE A SCHEME IS REFUSED, for every caller in this kernel and in every product that imports
#: this module. A frozenset rather than a literal because the refusal message reads it, so the rule and
#: what the rule says it is cannot disagree.
ALLOWED_SCHEMES = frozenset({"https"})

#: Read size. Large enough that the loop is not the bottleneck, small enough that a bar moves.
_CHUNK = 64 * 1024

#: How often the two output modes are allowed to say something. A terminal repaints ten times a second
#: because that is what looks alive; a log gets a line every ten seconds, so a download that finishes
#: inside that budget puts TWO lines in a CI log - the opening one, which carries the size, and the
#: closing one - and a long one adds a heartbeat per interval between them.
_TTY_REPAINT_S = 0.1
_LOG_INTERVAL_S = 10.0

_BAR_CELLS = 20
_SPINNER = "-\\|/"

#: The narrowest line worth drawing. `shutil.get_terminal_size` reports a zero for a terminal that has
#: never been sized (a fresh pty, some CI shells) and passes it straight through, so without a floor a
#: perfectly ordinary situation truncates every line to nothing.
_MIN_WIDTH = 20

#: What a line may occupy when nothing is watching it. A log file has no width, and truncating there
#: would cut off the rate for no reader's benefit.
_UNBOUNDED = 10_000

#: Where a RESUMABLE transfer parks its bytes, and the sidecar saying what those bytes are (si#176).
#: Derived from the destination rather than random, because a name the next run cannot predict is a name
#: the next run cannot resume - which is the whole difference between this and the temporary file below.
_PART_SUFFIX = ".part"
_SOURCE_SUFFIX = ".part.source"

#: `bytes 4096-8191/8192`, the only header that says which part of the object a `206` is actually
#: carrying. Parsed rather than trusted: a status line says "partial" and says nothing about WHICH part.
_CONTENT_RANGE = re.compile(r"^\s*bytes\s+(\d+)-(\d+)/(\d+|\*)\s*$")

#: The status a server sends when the range asked for starts past the end of the object. It is the
#: answer to a stale partial file that claims more bytes than the thing it claims to be, and without a
#: reply to it that file wedges the download for good: every run asks the same impossible question.
_RANGE_NOT_SATISFIABLE = 416


class DownloadError(RuntimeError):
    """Anything that stopped a download from finishing, with the original cause attached.

    ONE type on purpose. Underneath are `urllib.error.HTTPError`, `URLError`, `TimeoutError`,
    `ssl.SSLError` and `http.client.HTTPException`, which share no base a caller can name in one
    `except` (three of them are `OSError`s, one is not, and catching `OSError` would also swallow the
    caller's own file handling). A consuming product should not have to know that list to write a
    sensible message, so it is collapsed here and the cause is kept with `raise ... from`.
    """

    #: What `download` asks again for (si#1444), and None for an answer that stands.
    again: "askagain.Answer | None" = None


class LocalFault(DownloadError):
    """A `DownloadError` this machine caused - a full disk, a directory it may not write - and not the server
    (si#1299). A subclass, so the one type still catches everything; asked for by a caller with a second source,
    which another source could not help."""


# --- what the numbers look like -------------------------------------------------------------------


def human_bytes(count: float) -> str:
    """`947 B`, `2.4 MB`, `1.1 GB`, `5,000.0 GB` - decimal, not 1024-based.

    Decimal because the number beside it is a `Content-Length`, which is what a server advertises and
    what a release page prints. `MB` meaning `MiB` is the ambiguity worth avoiding, and writing `MiB`
    everywhere is louder than a progress bar deserves. si#178 arrived with the measurement that settles
    it: the product it came from caps a channel at 450'000'000 bytes because the channel rejects at
    500 MB decimal, and a 1024-based helper called that `429.2 MB` - comfortably under a cap it was in
    fact sitting on. That confusion cost it a failed publish. So the scale does not move.

    WHAT DID MOVE, AND WHY IT IS WORTH TWO CHARACTERS (si#178). `kB` is the strictly correct spelling -
    SI says the lower-case k - and it is now `KB` anyway. The reason is that this function exists to be
    the only one: three products had written it, each with the argument above in its own words, and the
    one that has published fact sheets beside every medium it ships could not adopt this copy without
    every one of those numbers changing shape. `KB` costs a character of pedantry the reader has never
    needed; not adopting costs a fourth implementation, which is the thing this function was made to
    prevent. The ambiguity actually being defended is decimal against binary, and `KB` here is a
    thousand bytes, said in the line above and driven in the tests.

    The thousands separator is the other half of the same request, and it reaches less than the ticket
    implies - measured on this function rather than on the product's. Every unit but the largest hands
    over at the next 1000, so `KB` and `MB` carry three digits and never a separator, and the bare-byte
    step stops at `999 B`, so si#178's `11,240,000,000 B` cannot arise here at all (that count is
    `11.2 GB`). `GB` has nothing above it, which is the one place the separator is both reachable and
    wanted: the terabyte totals a run of 5 GB media adds up to. Hence the format below carries it in the
    scaled branch only - putting it on a number that can never exceed three digits would be decoration
    claiming to be a feature.
    """
    for unit, scale in (("GB", 1_000_000_000), ("MB", 1_000_000), ("KB", 1_000)):
        if count >= scale:
            return f"{count / scale:,.1f} {unit}"
    return f"{int(count)} B"


def human_bytes_binary(count: float) -> str:
    """`947 B`, `429.2 MiB`, `1.0 GiB` - 1024-based, and the UNIT says so out loud.

    THE TWIN OF `human_bytes`, AND DELIBERATELY NOT A FLAG ON IT (si#192). A `binary=True` keyword would
    be two ways to reach one verdict, which is the shape this repository refuses: the caller writes the
    flag once and every reader afterwards has to go and look it up. Two names decide it where it is
    read.

    THE UNIT IS THE HALF THE TICKET DID NOT ASK FOR, and it is the half that mattered. si#192 arrived
    with the measurement that settles the scale question and, read again, settles the spelling too: the
    product it comes from caps a channel at 450'000'000 bytes because the channel rejects at 500 MB
    decimal, and its own 1024-based helper called that `429.2 MB` - comfortably under a cap it was in
    fact sitting on. That confusion cost it a failed publish. The arithmetic was never the defect. The
    LABEL was: `429.2 MB` is a true division wearing the other scale's unit. A second function that
    reproduced that string would have shipped the defect into the kernel under a safer name.

    So a distinct NAME keeps the pair apart at the call site, and `KiB`/`MiB`/`GiB` keeps them apart in
    the log - where si#192's publish was actually lost, and where the reader has a string and no call
    site to consult. `450.0 MB` against `429.2 MiB` disagree about the unit, not only about the digits.

    `human_bytes` argues that writing `MiB` everywhere is louder than a progress bar deserves, and that
    still holds where it stands: beside a `Content-Length`, decimal is what the server advertised. Here
    the loudness is the entire point of the function, so the two heads do not contradict each other -
    they place the same character where each is worth its cost.

    BELOW 1000 THE TWO ARE THE SAME STRING, and that is honest rather than an oversight: `947 B` is the
    same count of the same bytes on either scale, so there is no ambiguity for a unit to resolve. Note
    the threshold is the DECIMAL function's first scale, not this one's - from 1000 to 1023 the two part
    company (`1.0 KB` against `1000 B`) rather than agreeing, which is the case a "below 1024" reading
    of this paragraph would get wrong.

    The shape and the separator mirror `human_bytes` down to the format spec, because a pair a reader
    has to learn twice is a pair that gets misread - so the separator is in the scaled branch only,
    where `GiB` is the unit it is wanted for and `1,024.0 KiB` is the rounding edge it also lands on.
    That edge is `human_bytes`'s own wart carried across rather than fixed: a display that rounds is
    allowed to round, and a twin rounding differently from its partner would be the worse answer.
    """
    for unit, scale in (("GiB", 1024 ** 3), ("MiB", 1024 ** 2), ("KiB", 1024)):
        if count >= scale:
            return f"{count / scale:,.1f} {unit}"
    return f"{int(count)} B"


def human_rate(per_second: float) -> str:
    return f"{human_bytes(per_second)}/s"


def render(label: str, received: int, total: int | None, elapsed: float, width: int, tick: int,
           *, bar: bool = True) -> str:
    """One progress line, at most `width` characters. Pure, which is what makes the arithmetic testable
    apart from the socket - and the arithmetic is the only part of a display worth a unit test.

    `total is None` is the honest answer to a server that sent no length, or a length describing a body
    it also said was compressed. In that state there is no percentage and no bar, because there is no
    denominator; what is left is the count, the rate and a spinner, which together still answer the
    question the whole ticket is about - is this thing moving.

    `bar=False` drops the drawn cells and the spinner, keeping the numbers. It is what a LOG gets. Bar
    cells are a thing a reader watches move; in a file where each line stands alone they are twenty-two
    characters saying what the percentage beside them already said, and they are what makes a bar look
    bolted onto a log rather than written for it.

    The truncation is not cosmetic. A line longer than the terminal wraps, and a wrapped line that is
    then repainted with `\\r` leaves a trail of half-lines behind it - the exact failure the terminal
    branch exists to avoid.
    """
    rate = received / elapsed if elapsed > 0 else 0.0
    parts = [label]
    if total is not None and total > 0:
        share = min(received / total, 1.0)
        if bar:
            filled = int(share * _BAR_CELLS)
            parts.append(f"[{'#' * filled}{'-' * (_BAR_CELLS - filled)}]")
        # FLOORED, not rounded. Measured on the real 87.3 MB docker bundle: `%3.0f` printed
        # `100%  87.0 MB/87.3 MB`, which says finished while 300 kB are still coming. A percentage
        # that cannot tell "nearly" from "done" is the defect this repository hunts, in miniature.
        parts.append(f"{int(share * 100):3d}%")
        parts.append(f" {human_bytes(received)}/{human_bytes(total)}")
    else:
        if bar:
            parts.append(_SPINNER[tick % len(_SPINNER)])
        parts.append(f" {human_bytes(received)}")
    parts.append(f" {human_rate(rate)}")
    return " ".join(parts)[:max(width, 0)]


class _Progress:
    """One transfer's reporting, and the ONE place the terminal question is asked.

    The two modes are not two styles of the same thing. A terminal gets a line repainted over itself,
    ten times a second, and one closing line. A pipe gets ordinary log lines and NEVER a carriage
    return: si#142 names this as the main correctness question, because this code runs in CI far more
    often than in a terminal, and a bar repainting into a GitHub Actions log is either thousands of
    lines or an unreadable smear. Degrading to silence is not the answer either - that would settle the
    ticket's complaint by making it true everywhere - so a pipe gets a heartbeat instead, rare enough
    that a short download costs a log two lines and no more: the opening one, which is where the size
    is, and the closing one. Counted by a test, because the first draft of this paragraph said ONE and
    nothing disagreed with it.
    """

    def __init__(self, label: str, total: int | None, started: float) -> None:
        self.label = label
        self.total = total
        self.started = started
        self.terminal = sys.stdout.isatty()
        self.painted: float | None = None
        self.tick = 0
        self.closed = False

    def _width(self) -> int:
        if not self.terminal:
            return _UNBOUNDED
        columns = shutil.get_terminal_size((80, 24)).columns
        return max(columns - log.PREFIX_WIDTH - 1, _MIN_WIDTH)

    def step(self, received: int, now: float) -> None:
        """Say where we are, unless we said so too recently."""
        interval = _TTY_REPAINT_S if self.terminal else _LOG_INTERVAL_S
        if self.painted is not None and now - self.painted < interval:
            return
        self.painted = now
        line = render(self.label, received, self.total, now - self.started, self._width(), self.tick,
                      bar=self.terminal)
        self.tick += 1
        if self.terminal:
            log.inplace(line)
        else:
            log.info(line)

    def close(self) -> None:
        """Leave the terminal line ready for whatever prints next, on EVERY path out.

        The failure path is why this is not simply the first line of `done`. A paint leaves the cursor
        at column one with the bar still standing to the right of it, so the exception message a caller
        prints lands ON the remains of a progress bar and is legible up to the point the bar is longer.
        A download that failed is exactly the moment its message has to be readable.
        """
        if self.terminal and not self.closed:
            log.clear_line()
        self.closed = True

    def done(self, received: int, now: float) -> None:
        """The one line both modes end on, and the only line a fast download in CI produces."""
        self.close()
        elapsed = now - self.started
        rate = received / elapsed if elapsed > 0 else 0.0
        log.ok(f"{self.label}  {human_bytes(received)} in {elapsed:.1f}s ({human_rate(rate)})")


# --- the download ----------------------------------------------------------------------------------


class _HttpsOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """urllib's redirect handler, with the scheme rule applied to EVERY hop.

    Checking the URL that was asked for and the URL that answered leaves the MIDDLE of a redirect chain
    unchecked, and urllib's own rule there is not this module's: `HTTPRedirectHandler.http_error_302`
    admits `http`, `ftp` and even an empty scheme, and follows the whole chain before a caller sees
    anything at all. So `https -> http -> https` was accepted, and the check on `response.url` passed
    because the chain ended where it was supposed to. Whoever is on the path for the cleartext hop
    writes the `Location` of the next one, and what these three call sites do with what arrives is
    `chmod 0755` and run it, or hand it to the venv's own interpreter.

    Found in review, after this module had claimed in three places to have vetted the redirect - which
    was true of the last hop only.
    """

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> Any:
        _refuse_other_schemes(newurl, after_redirect=True)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener() -> urllib.request.OpenerDirector:
    """An opener carrying that handler. `urllib.request.urlopen` would use the default one, whose
    redirect handler is exactly what is being replaced.

    Built per call rather than once at import, and that is not tidiness. `HTTPSHandler.__init__`
    creates its SSL context eagerly, so an opener built at import freezes whatever certificate
    authorities were configured at import - a process that sets `SSL_CERT_FILE` afterwards, which is
    how a corporate proxy's CA usually arrives, would be ignored. Building one costs a few objects;
    a download costs a network round trip.
    """
    return urllib.request.build_opener(_HttpsOnlyRedirects)


def _refuse_other_schemes(url: str, *, after_redirect: bool = False) -> None:
    scheme = urlsplit(url).scheme.lower()
    if scheme in ALLOWED_SCHEMES:
        return
    allowed = "/".join(sorted(ALLOWED_SCHEMES))
    where = "the redirect led to" if after_redirect else "this is"
    raise DownloadError(
        f"refusing to download {url}: only {allowed} is fetched, and {where} "
        f"'{scheme or 'no scheme at all'}'. This is the kernel's one place to say so, so the answer is "
        f"the same for every caller rather than an argument in a comment beside each of them.")


def _announced_length(response: http.client.HTTPResponse) -> int | None:
    """How many bytes are coming, or None when nobody can know.

    A `Content-Length` beside a `Content-Encoding` is the interesting case: the number is right there
    and it describes the COMPRESSED body, so a caller that unpacks the bytes ends up with a different
    total than the one the bar was counting towards. urllib neither asks for nor decodes an encoding,
    so what lands on disk does match - but a bar has no way to tell which of the two it is measuring,
    and a percentage nobody can stand behind is worse than no percentage at all.
    """
    encoding = (response.headers.get("Content-Encoding") or "").strip().lower()
    if encoding not in ("", "identity"):
        return None
    declared = response.headers.get("Content-Length")
    if declared is None:
        return None
    try:
        return int(declared)
    except ValueError:
        return None


# --- resuming what a dropped connection left behind (si#176) ---------------------------------------
#
# THE HOLE THIS MAY NOT REOPEN. The discard above exists because `HTTPResponse.read(amt)` returns `b""`
# on a truncated body and raises nothing, so before si#142 a short download reported success and the
# next run treated a half file as cached. A resume is the one change that can walk straight back into
# that: appending to bytes nobody proved anything about produces a file of exactly the right LENGTH made
# of two different objects, which the length check cannot see and no later step will either.
#
# So a resume is allowed only when three things hold, and each is checked against what the server
# actually said rather than against what it supports in general:
#
#   1. the partial file carries a sidecar naming the URL it came from and the VERSION of the object it
#      was - the `ETag`, or the `Last-Modified` if that is all there is. Without one there is nothing to
#      ask the server about, so those bytes are discarded before a socket is opened;
#   2. the request carries `If-Range` with that version beside the `Range`, so the decision about whether
#      the bytes are still current is made by the only party that can make it. RFC 9110 requires a server
#      whose validator no longer matches to answer `200` with the whole object;
#   3. the answer is a `206` whose `Content-Range` starts at exactly the offset asked for. Anything else
#      is not a partial response to THIS request.
#
# AND THE CASE THAT CORRUPTS A FILE WHILE LOOKING LIKE IT WORKED: a server that ignores `Range` and sends
# the whole body again, saying nothing about it. Detected by the same rule as (3) and answered by
# TRUNCATING the partial file rather than appending to it - which is also the answer to a server with no
# range support at all, deliberately. `Accept-Ranges` is a claim; the status line is what happened, and
# only one of those two can be wrong about the bytes now arriving.
#
# THE REPEATS ARE `download`'s (si#1444), one for a small file and a resume alike. Each attempt reads the
# partial file anew, so with `resume` it goes on from what the one before it left. A partial file that
# SURVIVES the call is what makes calling again cheap once the repeats are used up.


def _validator(response: http.client.HTTPResponse) -> str:
    """Which version of the object answered, in the one form a later request can quote back.

    `ETag` first because it is exact; `Last-Modified` because a surprising number of asset hosts send
    only that, and a one-second-granularity timestamp is still a validator the SERVER compares - the
    client never has to reason about it. Empty means the server offered neither, and then no resume is
    possible at all: there is no question to ask, so the bytes cannot be vouched for.
    """
    for header in ("ETag", "Last-Modified"):
        value = (response.headers.get(header) or "").strip()
        if value:
            return value
    return ""


def _remember(source: Path, url: str, validator: str) -> None:
    """Two lines beside the partial file: where the bytes came from, and which version they are.

    Written as soon as the headers are in rather than when the transfer fails, because the failure this
    is for is a socket dying mid-body - there is no later moment that reliably runs.
    """
    source.write_text(f"{url}\n{validator}\n", encoding="utf-8")


def _resume_point(part: Path, source: Path, url: str) -> tuple[int, str]:
    """How many bytes may be kept, and the validator that lets the server rule on them. `(0, "")` means
    start over, and every path that cannot PROVE otherwise ends there."""
    try:
        have = part.stat().st_size
    except OSError:
        return 0, ""
    if have <= 0:
        return 0, ""
    try:
        recorded = source.read_text(encoding="utf-8").split("\n")
    except (OSError, ValueError):
        # OSError: no sidecar at all - an older version wrote the part, or a crash landed between the
        # two writes. ValueError: `read_text` raises UnicodeDecodeError, which IS one, on a sidecar
        # that is not valid UTF-8 - a half-written or corrupted file. This runs BEFORE `download`'s own
        # try block, so an escape here is an escape past a docstring promising only `DownloadError`.
        # Found in review, and it is the same shape as the idna ValueError recorded further down.
        return 0, ""
    if len(recorded) < 2 or recorded[0] != url or not recorded[1]:
        return 0, ""          # a different URL, or a version the server was never asked to confirm
    return have, recorded[1]


def _request(url: str, offset: int, validator: str,
             headers: Mapping[str, str] | None = None) -> urllib.request.Request:
    """The request, with the two headers a resume needs, and the caller's `headers` for this host only.

    urllib's redirect handler carries both across a hop, including to another host, which is what the
    oras call site needs - GitHub redirects a release asset to objects.githubusercontent.com, and a
    `Range` lost there would silently re-download the whole thing. It is also safe by construction
    rather than by luck: a validator the target does not recognise makes it answer `200` with the whole
    object, which `_served_offset` reads as "truncate and start over".

    The caller's `headers` are the opposite case, and are added UNREDIRECTED: a credential is for the host
    that was asked, never for whichever host a `Location` names. A private release asset is the case
    (si#900): the API answers `302` to a signed URL on release-assets.githubusercontent.com, which needs no
    token. si#900 expected that storage to refuse a forwarded `Authorization` with a 400; measured
    2026-11-28, it accepted the forwarded token and served the file. So the reason that holds today is
    that a token sent onward reaches a host it was not issued for, and a stricter store is a second one.
    """
    request = urllib.request.Request(url)
    for key, value in (headers or {}).items():
        request.add_unredirected_header(key, value)
    if offset > 0:
        request.add_header("Range", f"bytes={offset}-")
        request.add_header("If-Range", validator)
    return request


def _respond(url: str, timeout: float, offset: int, validator: str,
             headers: Mapping[str, str] | None = None) -> Any:
    """Open the transfer, and answer a `416` by asking again for the whole thing.

    The one retry is not a retry policy. `416` says the partial file is at least as long as the object
    it claims to be, which no amount of asking again will change - so the second request is a DIFFERENT
    question, and there is no third.
    """
    try:
        return _opener().open(_request(url, offset, validator, headers), timeout=timeout)
    except urllib.error.HTTPError as refusal:
        if refusal.code != _RANGE_NOT_SATISFIABLE or offset == 0:
            raise
        refusal.close()
        return _opener().open(_request(url, 0, "", headers), timeout=timeout)


def _served_offset(response: http.client.HTTPResponse, asked: int) -> int:
    """Where the body about to arrive actually starts, which is not what was asked for.

    `0` for anything that is not a `206`: the server sent the whole object, either because it has no
    range support or because `If-Range` told it the caller's bytes are stale. Both mean the partial file
    is truncated, and BOTH ARE THE POINT - a client that assumed its own `Range` had been honoured would
    append a whole object onto half of one and produce a file that passes every check it has left.
    """
    if asked == 0 or getattr(response, "status", None) != 206:
        return 0
    served = _CONTENT_RANGE.match(response.headers.get("Content-Range") or "")
    if served is None or int(served.group(1)) != asked:
        raise DownloadError(
            f"{response.url} answered 206 for bytes {asked}- with Content-Range "
            f"{response.headers.get('Content-Range')!r}, which is not the range that was asked for. "
            f"Where those bytes belong in the file is exactly what a resume may not guess, so nothing "
            f"is written.")
    return asked


def _served_total(response: http.client.HTTPResponse, offset: int) -> int | None:
    """The size of the WHOLE object, which is what `received` is compared against at the end.

    For a `206` it is the third field of the `Content-Range`, because `Content-Length` there describes
    the slice and comparing against that would let a resume off the truncation check the whole module
    exists for.
    """
    if offset == 0:
        return _announced_length(response)
    served = _CONTENT_RANGE.match(response.headers.get("Content-Range") or "")
    if served is not None and served.group(3) != "*":
        return int(served.group(3))
    announced = _announced_length(response)
    return None if announced is None else offset + announced


def unique_file(directory: Path, prefix: str, suffix: str) -> tuple[int, Path]:
    """A new file under a name nobody else holds, opened, with the mode a plain `open()` gives it (si#497).

    `mkstemp`'s uniqueness - `O_CREAT | O_EXCL` under a random name - without `mkstemp`'s mode, which is
    0600 whatever the umask. The file is asked for at 0o666 and the umask takes its bits off, exactly as
    for `open(path, "w")`. That is the reason this is not `mkstemp` plus a `chmod`: reading the umask
    means setting it, `os.umask` is process-wide, and `kernel.steps` runs parallel branches as threads in
    this process, so a branch creating a file in that window would get the wrong mode.
    """
    for _ in range(tempfile.TMP_MAX):
        path = directory / f"{prefix}{secrets.token_hex(8)}{suffix}"
        try:
            return os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o666), path
        except FileExistsError:
            continue
    raise FileExistsError(f"no unused name {prefix}*{suffix} in {directory} after {tempfile.TMP_MAX} tries")


def _staging(dest: Path, resume: bool) -> tuple[Path, IO[bytes] | None, Path | None]:
    """Where the bytes land before they are the file, and the trade between the two answers.

    WITHOUT `resume`: a unique name (`unique_file`), so two runs downloading the same destination cannot
    land on one another. That is si#142's answer and it stays the default. The mode is the umask's either
    way (si#497): this path once took `mkstemp`'s 0600, so a file's mode depended on whether `resume` was
    asked for.

    WITH `resume`: `<dest>.part`, derived rather than random, because a name the next run cannot predict
    is a name the next run cannot resume. The cost is the uniqueness: two processes resuming the same
    destination at the same time would write into one file. That is the reason `resume` is opt-in rather
    than the default, and the reason this says so here - the caller asking for it is fetching one large
    medium into its own directory, not racing itself.
    """
    if resume:
        return (dest.parent / f"{dest.name}{_PART_SUFFIX}", None,
                dest.parent / f"{dest.name}{_SOURCE_SUFFIX}")
    # The descriptor is opened here and not at the point of writing, because `unique_file` hands back a
    # descriptor to the file it created and nothing else may open that name in between. The caller
    # closes it on every path out, including the ones that never write a byte into it.
    handle, temporary = unique_file(dest.parent, f"{dest.name}.", ".part")
    # `r+b` rather than `wb` only so that `_sink` has one kind of stream to position; the file just
    # created is empty either way, and this path never resumes.
    return temporary, os.fdopen(handle, "r+b"), None


def _sink(part: Path, opened: IO[bytes] | None, offset: int) -> IO[bytes]:
    """The file the body is written into, positioned where the body actually starts.

    A seek rather than append mode: `ab` ignores where the handle is pointed, so a server that answered
    `200` to a ranged request would have its whole body appended to the partial file by the one mode
    that cannot be told not to. Truncating at offset zero is the same rule stated once - whatever was
    in that file, the body now arriving replaces all of it.
    """
    stream = opened if opened is not None else open(part, "r+b" if offset > 0 else "wb")
    stream.seek(offset)
    if offset == 0:
        stream.truncate(0)
    return stream


def download(url: str, dest: str | Path, *, label: str = "",
             timeout: float = DEFAULT_TIMEOUT_S, resume: bool = False, sha256: str = "",
             headers: Mapping[str, str] | None = None, repeat: bool = True) -> Path:
    """Fetch `url` to `dest`, saying how far along it is, and return `dest`.

    `label` is what the progress line calls the thing; it defaults to the last segment of the URL,
    which is the file name in every case this kernel has. `timeout` bounds each socket operation
    rather than the whole transfer, so a large download over a slow link is fine and a stall is not.

    `resume` (si#176) keeps what arrived when a transfer dies mid-body, under `<dest>.part`, and
    continues from there at the next attempt, in this call or the next one with the same URL and destination.
    It is OPT-IN, and the default is the behaviour every caller in this kernel has today - a failure leaves the
    destination directory as it found it. The three artefacts this kernel fetches are small enough that
    a clean retry beats any of the machinery below; the caller it is for is fetching a five-gigabyte
    medium over a link that is sometimes a VPN, where discarding four and a half gigabytes is not a
    retry policy. The comment block above `_validator` carries the rules a resume has to satisfy and
    why none of them may be softened.

    A server with no range support is downloaded AGAIN, whole, inside the same call: the partial file is
    truncated first, so the fallback is a fresh download and never an append.

    `sha256` (si#668) pins the body: the whole file is hashed before it takes the name `dest`, and a
    digest that is not the pinned one is a `DownloadError` naming the file, the URL, the expected and the
    received digest, with nothing written - not under `dest`, and no part kept to resume from, because a
    part that completes into the wrong file would complete into the same refusal on every later call.
    Empty, the default, checks nothing; every pinned download in this kernel passes one.

    `headers` (si#900) go with the request to `url` and to no host a redirect leads to: a token for a
    private release asset is the case (see `_request`).

    `repeat` (si#1444) asks again, up to three times more, when no answer came (the module docstring says for what). A silent server
    costs 170 s at the default `timeout` and one address, and about ten minutes at most are lost to repeats; time in which `resume` kept
    what arrived is not lost. False asks once: for a caller that has another source to ask, or that repeats by itself.

    Raises `DownloadError` - and only `DownloadError` - for a refused scheme, an HTTP error, a timeout,
    a truncated body or any transport failure, with the original exception attached as its cause. One this
    machine caused while writing is the subclass `LocalFault`.

    On any of those, nothing is left on disk: not under `dest`, and not under the temporary name
    either. The ONE exception is the point of `resume=True`, where a failed transfer deliberately leaves
    `<dest>.part` and `<dest>.part.source` behind - never under `dest` itself, which is the name a later
    run reads as cached.
    """
    dest = Path(dest)
    name = label or urlsplit(url).path.rsplit("/", 1)[-1] or dest.name
    if not repeat:
        return _once(url, dest, name, timeout, resume, sha256, headers)
    patience = askagain.Patience()
    failed: list[DownloadError] = []

    def question() -> askagain.Answer:
        failed.clear()
        try:
            _once(url, dest, name, timeout, resume, sha256, headers)
        except DownloadError as failure:
            if failure.again is None:
                raise
            failed.append(failure)
            return failure.again
        return askagain.Answer(200)

    patience.ask(name, question)
    if failed:
        raise DownloadError(f"{failed[0]} (asked{patience.tried})") from failed[0].__cause__
    return dest


def _unanswered(failure: BaseException, kept: bool) -> "askagain.Answer | None":
    """What a failure while the network was asked is to `askagain`, or None for one that asking again does not change."""
    if isinstance(failure, urllib.error.HTTPError):
        return (askagain.Answer(failure.code, retry_after=askagain.retry_after(failure.headers))
                if failure.code in askagain.AGAIN else None)
    reason = failure.reason if isinstance(failure, urllib.error.URLError) else failure
    # A str is urllib's own word on the url ("no host given"). A certificate that is not trusted is a ValueError, too.
    if isinstance(reason, (str, ValueError, http.client.InvalidURL)):
        return None
    refused = re.match(r"Tunnel connection failed: (\d+)", str(reason))    # a proxy's answer, which http.client raises as an OSError
    if refused:
        return askagain.Answer(int(refused[1])) if int(refused[1]) in askagain.AGAIN else None
    return askagain.Answer(0, kept=kept)


def _once(url: str, dest: Path, name: str, timeout: float, resume: bool, sha256: str,
          headers: Mapping[str, str] | None) -> Path:
    """One attempt of `download`."""
    _refuse_other_schemes(url)
    dest.parent.mkdir(parents=True, exist_ok=True)

    # In the destination directory either way, so the rename at the end is a rename rather than a copy
    # across filesystems. Whether the name is unique or predictable is the resume trade; see `_staging`.
    temporary, handle, source = _staging(dest, resume)
    offset, validator = _resume_point(temporary, source, url) if source is not None else (0, "")
    started = time.monotonic()
    progress: _Progress | None = None
    received = 0
    # Bytes that were ALREADY proven before this call survive it whatever goes wrong here: a refused
    # redirect, a 503, a server answering nonsense. None of those says anything about what is on disk,
    # and deleting four and a half gigabytes over somebody else's misconfiguration is the behaviour this
    # whole change exists to stop.
    keep = offset > 0
    # si#1299: whether the network is being asked right now. An `OSError` at any other moment is this machine's, and the
    # exception alone cannot say so: a reset connection and a full disk are both an `OSError` with an errno.
    asking = True
    try:
        with _respond(url, timeout, offset, validator, headers) as response:
            asking = False
            _refuse_other_schemes(response.url, after_redirect=True)
            offset = _served_offset(response, offset)
            total = _served_total(response, offset)
            if source is not None:
                # As soon as the headers are in, not when the body ends: the failure this exists for is
                # a socket dying mid-body, and there is no later moment that reliably runs. An empty
                # validator leaves no sidecar, so the bytes below are kept by nobody and discarded.
                served_by = _validator(response)
                if served_by:
                    _remember(source, url, served_by)
                    keep = True
                else:
                    # NO validator in THIS response, and `keep` may not stay at what the offset before
                    # the request made it. On a confirmed `206` the sidecar's own validator is what the
                    # server just honoured, so it still describes what is on disk. On a `200` it does
                    # not: the partial file is about to be truncated and refilled from an object nobody
                    # vouched for, and leaving the old sidecar beside it would pair bytes with a
                    # version they are not. Found in review.
                    keep = offset > 0
            received = offset
            with _sink(temporary, handle, offset) as sink:
                progress = _Progress(name, total, started)
                progress.step(received, time.monotonic())
                while True:
                    asking = True
                    chunk = response.read(_CHUNK)
                    asking = False
                    if not chunk:
                        break
                    sink.write(chunk)
                    received += len(chunk)
                    progress.step(received, time.monotonic())
        if total is not None and received != total:
            short = DownloadError(
                f"{url} announced {total} bytes and sent {received}; " + (
                    f"the {received} bytes that did arrive are kept in {temporary.name} and the next "
                    f"call with resume=True continues from there."
                    if keep else
                    "the partial file was discarded.") +
                f" A truncated body is not an error urllib reports - the read simply ends - so this is "
                f"the check between a short download and a file the next run would treat as cached.")
            if received < total:
                short.again = askagain.Answer(0, said="the body broke off", kept=keep)
            raise short
        if sha256:
            got = checksum.sha256_of(temporary)
            if got != sha256:
                keep = False
                raise DownloadError(
                    f"{url} is not the pinned file: its sha256 is {got}, expected {sha256}. Nothing was "
                    f"written to {dest}.")
        os.replace(temporary, dest)
        keep = False          # the part IS the file now; the sweep below takes the sidecar with it
    except DownloadError:
        raise
    except (OSError, http.client.HTTPException, ValueError) as failure:
        # ValueError is not decoration. `https://` plus a 300-character host is a syntactically fine
        # URL that urllib rejects with a UnicodeEncodeError out of the idna codec - which is a
        # ValueError and neither of the other two, so it escaped this function unwrapped, past a
        # docstring promising it could not. Found in review.
        #
        # A file HELD by another process gets the kernel's one sentence about that appended (si#193),
        # rather than a type of its own: `DownloadError` is deliberately the only thing this function
        # raises, so the position reaches a caller as text and not as a second class to catch. The raw
        # message is kept in front of it, because on a download the URL and the OS's own wording are
        # both still worth reading; `filelock.explain` adds the part neither of them says, which is
        # which process is likely holding the file and what to exclude.
        held = filelock.explain(failure, dest)
        kind = LocalFault if isinstance(failure, OSError) and not asking else DownloadError
        stopped = kind(f"could not download {url}: "
                       f"{type(failure).__name__}: {failure}"
                       + (f" {held}" if held is not None else ""))
        if asking:
            stopped.again = _unanswered(failure, kept=keep and received > 0)
        raise stopped from failure
    finally:
        if progress is not None:
            progress.close()
        if handle is not None and not handle.closed:
            handle.close()          # the paths that failed before `_sink` ever took it over
        if not keep:
            temporary.unlink(missing_ok=True)
            if source is not None:
                source.unlink(missing_ok=True)

    # OUTSIDE the wrapping, deliberately. The file is in place by the time this runs, so an exception
    # from the closing line - a broken stdout is an OSError - would otherwise be re-raised as "could
    # not download" about a download that had already succeeded.
    if progress is not None:
        progress.done(received, time.monotonic())
    return dest
