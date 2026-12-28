"""How a machine finds the network's package server, and what the server answers (si#1393).

ONE VARIABLE PER MACHINE, `DELIVERY_NEXUS_URL`, and no default: a machine without it loads from the internet as before. A
product writes nothing, so its repository never holds the address.

THE CHECK FETCHES A FILE. Measured 2026-12-27 on 3.99.2: until a person accepts the licence, the lists of npm, PyPI and
NuGet answer 200 and every file behind them 403. A check of a list, or one that takes any answer, would send pip to a server
that gives it nothing. A FILE THAT CAME PROVES THAT ONE AND NO OTHER: the server keeps a copy of it for ever, so whoever loads
through it goes on without it when its own load fails (`pip_through`).

OVER PLAIN HTTP ONLY WHAT THE CHECKOUT VERIFIES ITSELF COMES FROM THE SERVER: a file whose sha256 the manifest names, an image
by digest, packages whose lock file holds their hashes. Everything else needs HTTPS, or it goes to the internet as before.
pip installs without hashes today (si#1403), so it is of the second kind.

AN ADDRESS IS NEVER PRINTED AS IT WAS GIVEN, because somebody may have written a login into it. `address` refuses that one and
builds every other again from its parts, and `_why` shows only errors that cannot repeat it.

WHAT WENT PAST THE SERVER IS SAID AGAIN AT THE END OF THE RUN (si#1054, `said_again`): the line stands above everything a build
prints, and a rate limit that comes back unnoticed is what the server was set up against. The run is what one start of the
launcher does; `PAST_ENV` names the file in which the commands it starts leave their lines.
"""
from __future__ import annotations

import enum
import functools
import http.client
import os
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Callable, Mapping, NamedTuple

from simplon.kernel import log, secrets
from simplon.kernel.run import Result

VARIABLE = "DELIVERY_NEXUS_URL"
#: How long the server may take. It stands in the same network, and an answer later than this is a reason to go past it.
TIMEOUT_S = 3.0
#: Why an address is refused. Without the value: it may hold a password.
NO_ADDRESS = (f"{VARIABLE} is not an address like https://packages.example:8443 without a login; it is not shown here, because it "
              f"may hold a password")
#: Why a tool that does not check what it loads goes past the server.
PLAIN_HTTP = "needs HTTPS or hashes"
#: Names the file of the lines `went_past` said in this run, for the commands the run starts.
PAST_ENV = "DELIVERY_NEXUS_PAST"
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


class AddressError(ValueError):
    """The machine's address is none, or holds a login."""


#: (status code or None when nothing answered, body) of a GET.
Fetch = Callable[[str], "tuple[int | None, str]"]


def address(environ: "Mapping[str, str] | None" = None) -> str:
    """The server's address on this machine without a trailing slash, or "" when the machine names none. Built from
    scheme, host, port and path; anything else raises `AddressError`. An `@` anywhere counts as a login, because a password
    with a slash in it ends the host early."""
    given = (os.environ if environ is None else environ).get(VARIABLE, "").strip()
    if not given:
        return ""
    try:
        parts = urllib.parse.urlsplit(given)
        scheme, host, port = parts.scheme, parts.hostname, parts.port
    except ValueError:  # its text repeats the value
        raise AddressError(NO_ADDRESS) from None
    if "@" in given or scheme not in ("http", "https") or not host:
        raise AddressError(NO_ADDRESS)
    return (f"{scheme}://{f'[{host}]' if ':' in host else host}{f':{port}' if port else ''}"
            f"{parts.path.rstrip('/')}")


def _why(error: Exception) -> str:
    """The reason of a fetch that got no answer. Only the system's own errors are shown: a text of urllib's may repeat the
    address it was given."""
    reason = getattr(error, "reason", None) or error
    return str(reason) if isinstance(reason, OSError) else type(error).__name__


def repository(url: str, name: str) -> str:
    """Where the repository `name` answers, with a trailing slash."""
    return f"{url}/repository/{name}/"


def judged(code: "int | None", body: str) -> Verdict:
    """What the answer to a fetch of one file means."""
    if code is None:
        return Verdict(Serves.NO_ANSWER, body or "no answer")
    if code == 200:
        return Verdict(Serves.YES, "gave the file it was asked for")
    if code == 403 and LICENCE_TEXT in body.lower():
        return Verdict(Serves.NO_LICENCE, "answers and serves no file: a person has to accept its licence first")
    return Verdict(Serves.NOT_THIS, f"answers and does not serve the file (HTTP {code})")


def _answered(url: str, seconds: float) -> "tuple[int | None, str]":
    try:
        with urllib.request.urlopen(url, timeout=seconds) as answer:  # noqa: S310
            answer.read(1)
            return int(answer.status), ""
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.read(2000).decode(errors="replace")
        except OSError:
            return error.code, ""
    except (OSError, ValueError, http.client.HTTPException) as error:  # refused, unknown, too late, no address at all
        return None, _why(error)


def fetched(url: str, seconds: float = TIMEOUT_S) -> "tuple[int | None, str]":
    """GET without a login, from this process. `seconds` is for everything: a socket's own timeout counts from one byte to
    the next, so a server that drips is left to a thread that ends with this process."""
    came: "list[tuple[int | None, str]]" = []
    asking = threading.Thread(target=lambda: came.append(_answered(url, seconds)), daemon=True)
    asking.start()
    asking.join(seconds)
    return came[0] if came else (None, f"no answer within {seconds:g} s")


def check(url: str, name: str, fetch: Fetch = fetched) -> Verdict:
    """Whether the repository `name` serves files to whoever `fetch` is."""
    if name in LISTS:
        fetch(repository(url, name) + LISTS[name])
    return judged(*fetch(repository(url, name) + PROBES[name]))


def went_past(line: str) -> None:
    """Say that a tool loads from the internet although this machine names a server, and keep it for the end of the run."""
    log.warn(line)
    if os.environ.get(PAST_ENV):
        with suppress(OSError), open(os.environ[PAST_ENV], "a", encoding="utf-8") as kept:
            kept.write(secrets.redact(line) + "\n")


def _silent() -> "Path | None":
    """The file of the servers that gave no answer in this run."""
    return Path(os.environ[PAST_ENV] + ".silent") if os.environ.get(PAST_ENV) else None


def gave_no_answer(url: str, network: str, said: str) -> None:
    """Remember for this run that `url` does not answer from the docker network `network`, so its next command need not wait for it."""
    if kept := _silent():
        with suppress(OSError), open(kept, "a", encoding="utf-8") as lines:
            lines.write(secrets.redact(f"{url}\t{network}\t{said.replace(chr(10), ' ')}") + "\n")


def no_answer(url: str, network: str) -> str:
    """What `gave_no_answer` remembers, or ""."""
    if kept := _silent():
        with suppress(OSError):
            for line in kept.read_text(encoding="utf-8").splitlines():
                if line.startswith(f"{url}\t{network}\t"):
                    return line.split("\t", 2)[2]
    return ""


@contextmanager
def said_again() -> Iterator[None]:
    """Around one start of the launcher. The outermost one says every line of `went_past` once more, each once."""
    if os.environ.get(PAST_ENV):
        yield
        return
    kept = Path(tempfile.gettempdir()) / f"simplon-past-{uuid.uuid4().hex}"
    os.environ[PAST_ENV] = str(kept)
    try:
        yield
    finally:
        os.environ.pop(PAST_ENV, None)
        Path(f"{kept}.silent").unlink(missing_ok=True)
        with suppress(OSError):
            lines = list(dict.fromkeys(kept.read_text(encoding="utf-8").splitlines()))
            kept.unlink()
            log.warn("this run loaded from the internet, past the package server:")
            for line in lines:
                print(f"  {line}", flush=True)


@functools.cache
def _pip_verdict(url: str) -> Verdict:
    """Asked once per run, and said once when the answer is no. Over plain http nobody is asked."""
    verdict = (check(url, "pypi") if url.startswith("https:") else
               Verdict(Serves.NOT_THIS, f"pip {PLAIN_HTTP}"))
    if verdict.serves is not Serves.YES:
        went_past(f"{url} gives no Python package ({verdict.said}), so pip loads from the internet")
    return verdict


def pip_environment(environ: "Mapping[str, str] | None" = None) -> dict[str, str]:
    """What pip needs in its environment to load through the server, or nothing: no address, a PIP_INDEX_URL of the
    caller's own, or a server that gives no file. For `pip_through`, which knows what to do when that was too good."""
    env = os.environ if environ is None else environ
    try:
        url = address(env)
    except AddressError as error:
        log.die(str(error))
    if not url or env.get("PIP_INDEX_URL") or _pip_verdict(url).serves is not Serves.YES:
        return {}
    index = {"PIP_INDEX_URL": repository(url, "pypi") + "simple"}
    if env.get("SSL_CERT_FILE") and not env.get("PIP_CERT"):  # what the check trusted; an older pip does not read it
        index["PIP_CERT"] = env["SSL_CERT_FILE"]
    return index


def pip_through(start: "Callable[[dict[str, str]], Result]", environ: "Mapping[str, str] | None" = None) -> Result:
    """Run pip through the server, and once more without it when that fails.

    THE CHECK LOADS ONE FILE, WHICH THE SERVER KEEPS A COPY OF. A server above its limits, on a full disk or without telemetry
    for 30 days still gives that copy and takes in nothing new, so only pip's own run shows it. The launchers' `PIP_INDEX` is
    the same rule for before the kernel."""
    ours = pip_environment(environ)
    done = start(ours)
    if done.ok or not ours:
        return done
    server = ours["PIP_INDEX_URL"].partition("/repository/")[0]
    went_past(f"pip failed with the packages of {server}: {(done.err or done.out).strip()[-300:] or '(it wrote nothing)'}. "
              f"It runs once more, from the internet")
    return start({})
