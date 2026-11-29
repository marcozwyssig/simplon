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

REDIRECTS. They are followed by urllib's stock handler (http and https only), not by the https-only
opener in `simplon.adapters.fetch`. That opener guards a download written to disk; this module only
reads 64 hex characters and compares them, and a digest read over a hop in the clear is still checked
against the digest of the bytes about to be published. Keeping the stock handler also lets the tests
run against a real local http server instead of a stub of the redirect.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any

REGISTRY = "https://open-vsx.org"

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


def _get(url: str, timeout: float) -> tuple[int, bytes]:
    """Return (status, body); a 404 is an answer, every other failure raises."""
    req = urllib.request.Request(url, headers={"User-Agent": "simplon"})  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return resp.status, resp.read(_MAX_BODY)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return 404, b""
        raise


def lookup(namespace: str, name: str, version: str, *, registry: str = REGISTRY, timeout: float = 20) -> Lookup:
    url = f"{registry.rstrip('/')}/api/{namespace}/{name}/{version}"
    digest_url = url
    try:
        status, body = _get(url, timeout)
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
        status, body = _get(digest_url, timeout)
        if status != 200:
            return _unknown(f"{digest_url} (files.sha256 of {url}) answered HTTP {status}, expected 200")
        text = body.decode("ascii", errors="replace").strip()
        if not _HEX64.fullmatch(text):
            return _unknown(f"{digest_url} (files.sha256 of {url}) is no sha256 digest: {text[:80]!r}")
        return Lookup(State.PRESENT, sha256=text.lower())
    except urllib.error.HTTPError as err:
        return _unknown(f"{digest_url} answered HTTP {err.code}, expected 200 or 404")
    except (urllib.error.URLError, OSError, ValueError, AttributeError) as err:
        # URLError and timeouts are OSError; json errors and bad bytes are ValueError.
        return _unknown(f"{digest_url} could not be read: {type(err).__name__}: {err}")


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
