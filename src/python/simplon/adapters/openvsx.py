"""Read a published VS Code extension version back from Open VSX, with three answers (si#549).

MEASURED 2026-11-29 against `redhat/vscode-yaml`:

  - `GET https://open-vsx.org/api/{namespace}/{name}/{version}` answers 200 with JSON whose
    `files.sha256` is a URL; a version that was never published answers 404.
  - That URL answers 302, and the redirect target's body is the bare 64-char hex sha256 of the `.vsix`
    (trailing newline tolerated). Version 1.15.0 is
    36194b35826bc8a291bfea8f58e8fdea94f6c1f92241ea848a9dbbaf39760b43.

THREE ANSWERS, BECAUSE TWO WOULD BE THE RECURRING DEFECT. `release:open-vsx` publishes when the version
is ABSENT and must refuse when it cannot tell. A lookup that returned "absent" for an unreachable
registry would publish on a network blip. So only a 404 on the metadata URL is ABSENT; a network error,
a timeout, any other status, malformed JSON, a missing `files.sha256` and a digest file that is no
digest are all UNKNOWN, with a reason naming the URL and what came back. `lookup` never raises.

THE REGISTRY is open-vsx.org unless the caller names another (si#1122: a `kind: vsix` entry's `open_vsx:`).

SCHEMES. Every URL fetched (the registry, the `files.sha256` URL the registry's JSON names, and every
redirect hop) must be https, or http to a loopback host (127.0.0.1, ::1, localhost) so the tests can run
against a real local server. This is the rule of `simplon.adapters.fetch`, which records an
https -> http -> https chain slipping through urllib's stock handler. Here the stakes are the verdict
itself: the digest is public, so an on-path attacker could serve the right one and make `visible` report
PRESENT for a publish that never landed, or a forged PRESENT could suppress a needed publish. The JSON is
untrusted input too: a `file://` URL in `files.sha256` is refused before urllib is asked to open it.
"""
from __future__ import annotations

import http.client
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any
from urllib.parse import urljoin

# si#1122: the default server and the scheme rule live with the manifest's reader of `open_vsx:`, one layer down,
# so the load holds a manifest's URL to the same rule this module holds every fetch to.
from simplon.adapters import askagain
from simplon.manifest.vsixregistry import REGISTRY, scheme_fault


_HEX64 = re.compile(r"[0-9a-fA-F]{64}")
_MAX_BODY = 1 << 20


class State(Enum):
    ABSENT = "absent"
    PRESENT = "present"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Lookup:
    state: State
    sha256: str = ""
    reason: str = ""


def _unknown(reason: str) -> Lookup:
    return Lookup(State.UNKNOWN, reason=reason)


def _check_scheme(url: str) -> None:
    fault = scheme_fault(url)
    if fault:       # no URLError: that is a missing answer, which is asked for again, and this address stays wrong
        raise ValueError(fault)


class _SchemeRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        _check_scheme(urljoin(req.full_url, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_SchemeRedirects)


def _get(url: str, timeout: float) -> tuple[int, bytes]:
    """Return (status, body); a 404 is an answer, every other failure raises."""
    _check_scheme(url)
    req = urllib.request.Request(url, headers={"User-Agent": "simplon"})  # noqa: S310
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            announced = resp.headers.get("Content-Length", "")
            body = resp.read(_MAX_BODY)
            expected = min(int(announced), _MAX_BODY) if announced.isdecimal() else 0
            if len(body) < expected:        # `read` with a size does not say so itself
                raise http.client.IncompleteRead(body, expected - len(body))
            return resp.status, body
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return 404, b""
        raise


def lookup(namespace: str, name: str, version: str, *, registry: str = REGISTRY, timeout: float = 20,
           patience: askagain.Patience | None = None) -> Lookup:
    """What the registry holds. With `patience` a question without an answer is asked again (si#1434); `visible` polls and asks once."""
    def ask(url: str) -> tuple[int, bytes]:
        return _get(url, timeout) if patience is None else patience.ask_urllib(url, lambda: _get(url, timeout))

    tried = patience or askagain.Patience()
    url = f"{registry.rstrip('/')}/api/{namespace}/{name}/{version}"
    digest_url = url
    try:
        status, body = ask(url)
        if status == 404:
            return Lookup(State.ABSENT)
        if status != 200:
            return _unknown(f"{url} answered HTTP {status}, expected 200 or 404")
        meta: Any = json.loads(body)
        files = meta.get("files") if isinstance(meta, dict) else None
        named = files.get("sha256") if isinstance(files, dict) else None
        if not isinstance(named, str) or not named:
            return _unknown(f"{url} answered 200 but its JSON names no files.sha256 URL")
        digest_url = named
        status, body = ask(digest_url)
        if status != 200:
            return _unknown(f"{digest_url} (files.sha256 of {url}) answered HTTP {status}, expected 200")
        text = body.decode("ascii", errors="replace").strip()
        if not _HEX64.fullmatch(text):
            return _unknown(f"{digest_url} (files.sha256 of {url}) is no sha256 digest "
                            f"({len(text)} characters, not 64 hex)")
        return Lookup(State.PRESENT, sha256=text.lower())
    except urllib.error.HTTPError as err:
        if digest_url != url:  # the digest hop: a 404 there is no "absent", only the metadata URL's is
            return _unknown(f"{digest_url} (files.sha256 of {url}) answered HTTP {err.code}{tried.tried}, expected 200")
        return _unknown(f"{digest_url} answered HTTP {err.code}{tried.tried}, expected 200 or 404")
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, AttributeError) as err:
        # URLError and timeouts are OSError; json errors and bad bytes are ValueError.
        return _unknown(f"{digest_url} could not be read{tried.tried}: {type(err).__name__}: {err}")


def visible(
    namespace: str,
    name: str,
    version: str,
    *,
    registry: str = REGISTRY,
    limit: float = 300,
    every: float = 10,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Lookup:
    """Poll `lookup` until PRESENT or `limit` seconds; return the last answer so the caller can tell
    ABSENT from UNKNOWN at the limit."""
    start = clock()
    while True:
        found = lookup(namespace, name, version, registry=registry)
        if found.state is State.PRESENT or clock() - start + every > limit:
            return found
        sleep(every)
