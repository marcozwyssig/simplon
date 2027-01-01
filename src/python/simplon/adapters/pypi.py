"""One release's files, as PyPI's JSON API lists them (si#536).

`files("simplon", "1.2.3")` reads `GET <index>/pypi/<name>/<version>/json` and returns each file's name,
URL, sha256 and package type ("bdist_wheel" or "sdist"). A generated formula takes its URLs and hashes
from here rather than from a build, so the formula names what PyPI serves.

NO ANSWER IS ASKED FOR AGAIN (si#1434, `askagain`), AND "NOT LISTED" IS ITS OWN ANSWER. PyPI can answer 404 for a minute after an upload. A reader
that comes right after one says so (`uploaded=True`) and is patient (`LAG_PAUSE`, `LAG_ASKS`); for any other, and past that, it is
raised as "not listed", with the way out (rerun), and is never an empty tuple: "nothing there" and
"failed" must not look alike. Every other status, a timeout and a malformed body raise `PyPIError` too.
"""
from __future__ import annotations

import http.client
import json
import socket
import time
import urllib.error
import urllib.request
from typing import NamedTuple

from simplon.adapters import askagain
from simplon.kernel import log

#: How long a version that was just uploaded may stay unlisted: so many seconds between two questions, and so many questions.
LAG_PAUSE, LAG_ASKS = 20.0, 16


class PyPIError(RuntimeError):
    pass


class NotListed(PyPIError):
    """The index answered, and it has no such version."""


class File(NamedTuple):
    filename: str
    url: str
    sha256: str
    packagetype: str


def files(name: str, version: str, *, index: str = "https://pypi.org", timeout: float = 30.0,
          uploaded: bool = False, once: bool = False) -> tuple[File, ...]:
    """`uploaded`: this run uploaded the version, so a 404 is PyPI's delay for the first minutes and is asked again. `once`: for
    a caller that goes on without an answer, so nothing is asked again."""
    for _ in range(LAG_ASKS - 1 if uploaded else 0):
        try:
            return _files(name, version, index, timeout)
        except NotListed:
            log.info(f"waiting for {index} to list {name} {version}, which was just uploaded: asked again in {LAG_PAUSE:g} s, "
                     f"for {LAG_PAUSE * (LAG_ASKS - 1) / 60:g} minutes at most")
            time.sleep(LAG_PAUSE)
    return _files(name, version, index, timeout, once)


def _files(name: str, version: str, index: str, timeout: float, once: bool = False) -> tuple[File, ...]:
    url = f"{index.rstrip('/')}/pypi/{name}/{version}/json"
    patience = askagain.Patience()

    def question() -> bytes:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - index is the caller's
            return bytes(response.read())

    try:
        body = question() if once else patience.ask_urllib(url, question)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotListed(f"{name} {version} is not listed on {index} (GET {url} answered 404). PyPI can lag "
                            "a minute behind an upload; if the release was just published, rerun is safe.") from e
        raise PyPIError(f"GET {url} answered {e.code} {e.reason}{patience.tried}; nothing was read. Rerun once PyPI is back.") from e
    except (TimeoutError, socket.timeout) as e:
        raise PyPIError(f"GET {url} did not answer within {timeout}s{patience.tried}; raise the timeout or rerun.") from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            raise PyPIError(f"GET {url} did not answer within {timeout}s{patience.tried}; raise the timeout or rerun.") from e
        raise PyPIError(f"GET {url} failed: {e.reason}{patience.tried}. Check the index address and the network.") from e
    except (http.client.HTTPException, OSError) as e:
        # urllib wraps OSError only around sending the request: a connection closed or reset while the
        # response is read (RemoteDisconnected, ConnectionResetError, IncompleteRead) arrives bare
        raise PyPIError(f"GET {url} broke off before an answer was read ({type(e).__name__}: {e}){patience.tried}; nothing was "
                        f"read, rerun.") from e
    try:
        data = json.loads(body)
    except ValueError as e:
        raise PyPIError(f"GET {url} did not return JSON ({e}); is {index} a PyPI index?") from e
    urls = data.get("urls") if isinstance(data, dict) else None
    if not isinstance(urls, list):
        raise PyPIError(f"GET {url} returned JSON without a `urls` list; is {index} a PyPI index?")
    try:
        return tuple(File(u["filename"], u["url"], u["digests"]["sha256"], u["packagetype"]) for u in urls)
    except (KeyError, TypeError) as e:
        raise PyPIError(f"GET {url} listed a file without {e}; the response is not PyPI's release JSON.") from e
