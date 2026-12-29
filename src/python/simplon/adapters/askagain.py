"""A question to a server, asked again when no answer came (si#1434; a download, si#1444).

A release reads its registry at the end of a long job, and one lost connection ended it: a dry run stopped after 13 s, and five minutes
later the same address answered at once. So no answer (a lost connection, a time limit) is asked again, and so are 429, 502, 503 and
504, with which a server says "not now". EVERY OTHER ANSWER STANDS and is never asked for twice, above all 401, 403 and 404.

HOW LONG ONE QUESTION CAN TAKE. The caller's time limit holds for one address of the host, and Python tries every address the name has,
each with a limit of its own. A silent host with one address costs four time limits and the pauses: 170 s at 30 s each. One with five
addresses can cost five times the limits, about 650 s. A redirect to another host is a further connection.

ONLY FOR READING. An upload without an answer may have arrived, which is a question of its own (`tasks.maven._again`).
"""
from __future__ import annotations

import http.client
import re
import time
import urllib.error
from collections.abc import Callable
from email.message import Message
from typing import NamedTuple, TypeVar

from simplon.kernel import log

T = TypeVar("T")

#: The seconds before each further attempt at one question: as many attempts more as there are entries.
PAUSES = (5.0, 15.0, 30.0)

#: The longest pause a server's `Retry-After` gets, in seconds.
LONGEST_PAUSE = 60.0

#: The seconds one `Patience` may lose to questions without an answer and the pauses after them, over all its questions.
#: It is looked at between two attempts, so the last attempt may run past it by as long as it takes.
MOST = 600.0

#: The answers that say "not now".
AGAIN = frozenset({429, 502, 503, 504})


class Answer(NamedTuple):
    """What came back: the HTTP status, or 0 for no answer."""
    status: int
    body: bytes = b""
    #: The seconds the server asked to wait, 0 where it named none.
    retry_after: float = 0.0
    #: What happened, where "no answer" would be wrong.
    said: str = ""
    #: The time was not lost, because what arrived is kept and the next attempt goes on from there.
    kept: bool = False
    #: Without a status, and asking again changes nothing: a proxy's refusal, which is not the server's 403 (si#1446).
    stands: bool = False


class Asked(NamedTuple):
    """How a question ended."""
    status: int
    body: bytes
    #: "HTTP 404" or "no answer", and how often and how long it was asked where that was more than once.
    said: str


def retry_after(headers: "Message | None") -> float:
    """The seconds a `Retry-After` names. 0 for none, and for one that is a date, which `PAUSES` answers well enough."""
    named = (headers.get("Retry-After") or "").strip() if headers is not None else ""
    return float(named) if named.isdecimal() else 0.0


def unanswered(failure: BaseException, kept: bool = False) -> "Answer | None":
    """What an error of urllib's is to `Patience.ask`, or None for one that asking again does not change."""
    if isinstance(failure, urllib.error.HTTPError):
        return Answer(failure.code, retry_after=retry_after(failure.headers)) if failure.code in AGAIN else None
    reason = failure.reason if isinstance(failure, urllib.error.URLError) else failure
    # A str is urllib's own word on the url ("no host given"). A certificate that is not trusted is a ValueError, too.
    if isinstance(reason, (str, ValueError, http.client.InvalidURL)):
        return None
    refused = re.match(r"Tunnel connection failed: (\d+)", str(reason))    # a proxy's answer, which http.client raises as an OSError
    if refused:
        return Answer(int(refused[1])) if int(refused[1]) in AGAIN else None
    return Answer(0, kept=kept)


class Patience:
    """The repeats of one reading of a registry. One for all its files, so that files which each need a repeat do not add up without end."""

    def __init__(self) -> None:
        self._lost = 0.0
        #: How often and how long the last question was asked: " in 4 attempts over 52 s".
        self.tried = ""

    def ask(self, what: str, question: "Callable[[], Answer]") -> Asked:
        """`question`'s answer, asked again while it is none; each repeat has a line of its own, naming `what`."""
        began = time.monotonic()
        most = len(PAUSES) + 1
        for attempt in range(1, most + 1):
            asked_at = time.monotonic()
            got = question()
            said = got.said or (f"HTTP {got.status}" if got.status else "no answer")
            self.tried = ""
            if got.stands or got.status and got.status not in AGAIN:
                break
            if not got.kept:
                self._lost += time.monotonic() - asked_at
            pause = min(max(PAUSES[attempt - 1], got.retry_after), LONGEST_PAUSE) if attempt < most else 0.0
            if attempt == most or self._lost + pause > MOST:
                self.tried = f" in {attempt} attempt{'s' if attempt > 1 else ''} over {time.monotonic() - began:.0f} s"
                break
            log.warn(f"{what}: {said}; attempt {attempt + 1} of {most} in {pause:g} s")
            time.sleep(pause)
            self._lost += pause
        return Asked(got.status, got.body, said + self.tried)

    def ask_urllib(self, what: str, question: "Callable[[], T]") -> T:
        """`ask` for a question that returns its result and raises as urllib does; the last error is raised."""
        ended: "list[T]" = []
        failed: "list[Exception]" = []

        def once() -> Answer:
            failed.clear()
            try:
                ended.append(question())
                return Answer(200)
            except (http.client.HTTPException, OSError) as lost:        # URLError, HTTPError and a time limit are OSError
                failed.append(lost)
                return unanswered(lost) or Answer(200)      # one that stands, raised below

        self.ask(what, once)
        if failed:
            raise failed[0]
        return ended[0]
