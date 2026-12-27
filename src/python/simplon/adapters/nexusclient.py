"""How a machine finds the network's package server, and what the server answers (si#1393).

ONE VARIABLE PER MACHINE, `DELIVERY_NEXUS_URL`, and no default: a machine without it loads from the internet as before. A
product writes nothing, so its repository never holds the address.

THE CHECK FETCHES A FILE. Measured 2026-12-27 on 3.99.2: until a person accepts the licence, the lists of npm, PyPI and
NuGet answer 200 and every file behind them 403. A check of a list, or one that takes any answer, would send pip to a server
that gives it nothing.
"""
from __future__ import annotations

import enum
import functools
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Mapping, NamedTuple

from simplon.kernel import log

VARIABLE = "DELIVERY_NEXUS_URL"
#: How long the server may take. It stands in the same network, and an answer later than this is a reason to go past it.
TIMEOUT_S = 3.0
#: What Nexus says instead of a file until its licence is accepted.
LICENCE_TEXT = "end user license agreement"

#: One small file of each of the kernel's repositories, below `/repository/<name>/`. `deploy:carrier` loads each once, so
#: the server has them when a machine asks and need not go to the internet within `TIMEOUT_S`.
PROBES = {
    "docker-hub": "v2/library/hello-world/manifests/latest",
    "ghcr": "v2/homebrew/core/hello/manifests/2.12.1",
    "npm": "is-number/-/is-number-7.0.0.tgz",
    "pypi": "packages/six/1.17.0/six-1.17.0-py2.py3-none-any.whl",
    "maven-central": "junit/junit/4.13.2/junit-4.13.2.pom",
    "gradle-plugins": "com/gradle/plugin-publish/com.gradle.plugin-publish.gradle.plugin/1.2.1/"
                      "com.gradle.plugin-publish.gradle.plugin-1.2.1.pom",
    "nuget": "v3/content/0/microsoft.netcore.platforms/1.1.0/microsoft.netcore.platforms.1.1.0.nupkg",
    "files-github": "jqlang/jq/releases/download/jq-1.7.1/sha256sum.txt",
    "files-nodejs": "v22.11.0/SHASUMS256.txt",
}

#: What to ask for before the file. Nexus reads a wheel's own address off the package's list, so without the list it does not
#: know the file. Not measured: no file is given out before a person accepted the licence.
LISTS = {"pypi": "simple/six/"}


class Serves(enum.Enum):
    """What a fetch of one file says about the server."""

    YES = "serves"
    NO_ANSWER = "no answer"
    NO_LICENCE = "its licence is not accepted"
    NOT_THIS = "it does not serve the file"


class Verdict(NamedTuple):
    serves: Serves
    said: str


#: (status code or None when nothing answered, body) of a GET.
Fetch = Callable[[str], "tuple[int | None, str]"]


def address(environ: "Mapping[str, str] | None" = None) -> str:
    """The server's address on this machine without a trailing slash, or "" when the machine names none."""
    return (os.environ if environ is None else environ).get(VARIABLE, "").strip().rstrip("/")


def repository(url: str, name: str) -> str:
    """Where the repository `name` answers, with a trailing slash."""
    return f"{url}/repository/{name}/"


def judged(code: "int | None", body: str) -> Verdict:
    """What the answer to a fetch of one file means."""
    if code is None:
        return Verdict(Serves.NO_ANSWER, body or "no answer")
    if code == 200:
        return Verdict(Serves.YES, "serves files")
    if code == 403 and LICENCE_TEXT in body.lower():
        return Verdict(Serves.NO_LICENCE, "answers and serves no file: a person has to accept its licence first")
    return Verdict(Serves.NOT_THIS, f"answers and does not serve the file (HTTP {code})")


def fetched(url: str, seconds: float = TIMEOUT_S) -> "tuple[int | None, str]":
    """GET without a login, from this process."""
    try:
        with urllib.request.urlopen(url, timeout=seconds) as answer:  # noqa: S310
            answer.read(1)
            return int(answer.status), ""
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.read(2000).decode(errors="replace")
        except OSError:
            return error.code, ""
    except (OSError, ValueError) as error:  # a refused connection, a name nobody knows, a limit reached, no address at all
        return None, str(getattr(error, "reason", None) or error)


def check(url: str, name: str, fetch: Fetch = fetched) -> Verdict:
    """Whether the repository `name` serves files to whoever `fetch` is."""
    if name in LISTS:
        fetch(repository(url, name) + LISTS[name])
    return judged(*fetch(repository(url, name) + PROBES[name]))


@functools.cache
def _pip_verdict(url: str) -> Verdict:
    """Asked once per run, and said once when the answer is no."""
    verdict = check(url, "pypi")
    if verdict.serves is not Serves.YES:
        log.warn(f"{url} gives no Python package ({verdict.said}), so pip loads from the internet")
    return verdict


def pip_environment(environ: "Mapping[str, str] | None" = None) -> dict[str, str]:
    """What pip needs in its environment to load through the server, or nothing: no address, a PIP_INDEX_URL of the
    caller's own, or a server that gives no file. The launchers' `PIP_INDEX` is the same rule for before the kernel."""
    env = os.environ if environ is None else environ
    url = address(env)
    if not url or env.get("PIP_INDEX_URL") or _pip_verdict(url).serves is not Serves.YES:
        return {}
    index = {"PIP_INDEX_URL": repository(url, "pypi") + "simple"}
    where = urllib.parse.urlsplit(url)
    if where.scheme == "http":  # on https a trusted host would no longer have its certificate checked
        index["PIP_TRUSTED_HOST"] = f"{env.get('PIP_TRUSTED_HOST', '')} {where.netloc}".strip()
    return index
