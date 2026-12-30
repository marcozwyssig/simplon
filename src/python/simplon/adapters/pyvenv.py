"""Self-healing venv provisioning for the test venvs (netctl#475, extracted to the delivery kernel in
netctl#592 Train B).

Mirrors the shim's bootstrap: a venv whose bin/pip is missing counts as half-created and is rebuilt
(netctl#467), and a host python WITHOUT ensurepip (bare Debian/Ubuntu, CI runner containers) gets the
venv created --without-pip with pip fetched straight into it via get-pip.py - no root needed, only egress.
Product-agnostic: any *ctl orchestrator that spins its own test venvs reuses this.

THIS MODULE IS THE HOST DEPENDENCY si#199 NAMES, and si#202 measured exactly where it sits. `test:suite`
is the only caller, and the dependency is narrower than the ticket assumed: it is on PROVISIONING and not
on running. Driven on 2026-09-12 against a scaffolded product with every `python*` removed from PATH:

  * with the suite venv already built, the gate is GREEN - `1 passed`, rc 0. The venv's own interpreter
    is an absolute path, so nothing is looked up;
  * with the venv removed, the run ends in `FileNotFoundError: [Errno 2] No such file or directory:
    'python3'` and a rendered traceback. Not a diagnosis, and it names neither the tool nor the way out.

Both refusals below come from that run. What the module does NOT do is move into a container, and si#202
records why: `test:suite`'s runner is the kernel's own pytest, so a containerised suite is a `command:`
gate naming a `toolchain:run` command with `results_from:` (si#106, si#133), which needs no kernel change
and was driven green in si#197. Two routes to one verdict, and this one owes its user an honest refusal
rather than a stack trace.
"""
from __future__ import annotations

import os
import shlex
import shutil
from pathlib import Path

from simplon.adapters import fetch, nexusclient
from simplon.kernel import log
from simplon.kernel.run import run

# get-pip.py, PINNED (si#668): pypa/get-pip at one commit, checked against its sha256 before it runs.
# bootstrap.pypa.io/get-pip.py is that repository's public/get-pip.py at its head, and moves. Source of the
# digest: measured, by downloading GET_PIP_URL on 2026-11-17; on that day the head served by
# bootstrap.pypa.io was byte-identical to it. Bump the commit and the digest together, deliberately.
GET_PIP_COMMIT = "8c427468071b5d15717839ffd76c53a96df8b703"  # 2026-11-03
GET_PIP_SHA256 = "356e0d0de21cdc348c3394084d90939b85e4246c4d14c76aee6ca4f46646ea98"
GET_PIP_URL = f"https://raw.githubusercontent.com/pypa/get-pip/{GET_PIP_COMMIT}/public/get-pip.py"


def _require_host_python(venv: Path) -> None:
    """Refuse, by name, when the one host tool this module needs is not there (si#202).

    BEFORE THE `rmtree`, and the order is the whole of it. Without this gate a host with no `python3` and
    a half-built venv had the venv WIPED and then met `FileNotFoundError: [Errno 2] No such file or
    directory: 'python3'` out of `subprocess`, so the run destroyed the only thing it might have reused
    on its way to a traceback that named nothing. Measured on a scaffolded product with every `python*`
    removed from PATH; with the venv intact the same run is green, which is why the check is here and not
    at the top of the module.

    It names the second route rather than only the missing package, because "install python3" is the
    wrong advice on the host si#199 is about: a machine with bash and docker runs a containerised suite
    as a `command:` gate today and needs no python at all.
    """
    if shutil.which("python3"):
        return
    log.die(f"python3 is not on PATH, so the suite venv at {venv} cannot be created - and a suite that "
            f"never ran is not a red suite. Either put a python3 with venv support on PATH (apt install "
            f"python3-venv), or run this level in a container instead: a `command:` gate naming a "
            f"`toolchain:run` command, with `results_from:` pointing at what the container wrote")


def _pip_interpreter(pip: Path) -> str | None:
    """The interpreter `pip` would run under, as its own launcher names it, or None if it names none.

    Two forms, both written by pip's script maker: `#!<python>` on the first line, or, when that path is
    longer than the kernel accepts in a shebang, `#!/bin/sh` followed by `'''exec' <python> "$0" "$@"`.
    """
    try:
        with open(pip, "rb") as handle:
            first, second = handle.readline(), handle.readline()
    except OSError:
        return None
    if not first.startswith(b"#!"):
        return None
    line = first[2:].decode(errors="replace").strip()
    if line == "/bin/sh" and second.startswith(b"'''exec'"):
        try:
            words = shlex.split(second.decode(errors="replace"))
        except ValueError:
            return None
        return words[1] if len(words) > 1 else None
    return line.split()[0] if line else None


def _pip_is_this_venvs(venv: Path) -> bool:
    """Healthy means `bin/pip` is executable AND runs under this venv's own `bin/` (si#717).

    Executable alone was the old test, and it passes a venv moved with its repository: `bin/pip` is still
    there, but its shebang names the old path, and the spawn fails with `No such file or directory`
    naming the pip that exists. A venv COPIED while the original stays put passes even a "does pip run"
    probe: the copy's pip runs under the ORIGINAL's python and installs into the original, so the suite
    starts without its dependencies. Both are caught by asking where the interpreter lives.

    Why the shebang and not `python -m pip --version` (measured 2026-11-20): in a moved venv `bin/python`
    is a working symlink to the host python, so `python -m pip` answers rc 0 and would call the venv
    healthy - the probe the ticket offered first does not see this defect at all. And it costs a
    subprocess, about 110 ms, on every gate; reading two lines of a file costs nothing measurable.
    `samefile` rather than a string comparison, so a venv reached through a symlinked path is not rebuilt
    on every run.
    """
    pip = venv / "bin" / "pip"
    if not os.access(pip, os.X_OK):
        return False
    interpreter = _pip_interpreter(pip)
    if interpreter is None or not os.access(interpreter, os.X_OK):
        return False
    try:
        return os.path.samefile(os.path.dirname(interpreter), venv / "bin")
    except OSError:
        return False


def _blocked_by(venv: Path) -> str:
    """Why `venv` cannot be written, named by the path that stops it and that path's owner, or ''.

    The nearest path on the way to `venv` that exists is the one `python3 -m venv` has to write into; when
    this uid cannot, its owner is the fact the reader needs. A root container that ran without --user is
    how a build tree comes to be root's (si#1069: gradle in `gradle:jdk25`, ahead of the unit tests), and the
    way out is the one `docker.ownership_fault` gives for such a tree. Not that function itself: it asks
    about ownership and calls the tree a build output, and a venv's parent may be a suite's source directory.
    """
    if not hasattr(os, "getuid"):
        return ""
    there = next((path for path in (venv, *venv.parents) if path.exists()), None)
    if there is None or os.access(there, os.W_OK | os.X_OK):
        return ""
    owner, me = there.stat().st_uid, os.getuid()
    if owner == me:
        # Not an ownership fault (a read-only mount, an ACL, root on /proc): the owner and the remedy
        # below would contradict the denial, so only the denial is named.
        return f"{there} is not writable by uid {me}."
    return (f"{there} is owned by uid {owner} and not writable by uid {me}. If it is a build output an "
            f"earlier container left (one that ran as root without --user), remove that tree - it takes a "
            f"root shell - then run this again; otherwise give uid {me} write access to it.")


def _create(venv: Path, args: list[str]) -> None:
    """`python3 -m venv`, refused by its own words when it fails (si#1069).

    THE RESULT USED TO BE DROPPED. A venv that could not be created then had no pip, and the pip check
    after it blamed ensurepip and sent the reader to `apt install python3-venv` - measured as uid 1001
    against a root-owned `build/venvs` on a host whose ensurepip works, where the venv module had said
    `Error: [Errno 13] Permission denied` and nobody printed it.
    """
    made = run(["python3", "-m", "venv", *args, str(venv)])
    if made.ok:
        return
    said = (made.err or made.out).rstrip() or "(it wrote nothing at all)"
    log.die(f"could not create the venv at {venv} (python3 -m venv rc {made.rc}):\n{said}\n"
            f"{_blocked_by(venv)}".rstrip())


def ensure_venv(venv: Path) -> Path:
    """Ensure a usable venv (python + pip) at `venv` and return it. Idempotent: a healthy venv
    short-circuits; a half-created one, or one whose pip is bound to another venv's python (moved or
    copied with its repository, si#717), is rebuilt; a venv-less host python falls back to get-pip."""
    if _pip_is_this_venvs(venv):
        return venv
    pip = venv / "bin" / "pip"
    _require_host_python(venv)
    shutil.rmtree(venv, ignore_errors=True)
    if run(["python3", "-m", "ensurepip", "--version"]).ok:
        _create(venv, [])
    else:
        log.info(f"python3 lacks ensurepip; bootstrapping pip into {venv.name} via get-pip.py")
        _create(venv, ["--without-pip"])
        script = venv / "get-pip.py"
        try:
            fetch.download(GET_PIP_URL, script, label="get-pip.py", sha256=GET_PIP_SHA256)
        except fetch.DownloadError as exc:
            log.die(f"could not provision pip into {venv}: {exc} Nothing was run.")
        fetched = nexusclient.pip_through(lambda env: run([str(venv / "bin" / "python"), str(script), "-q"], env=env))
        script.unlink(missing_ok=True)
        if not fetched.ok:
            # get-pip.py fetches pip from the package index, so a runner without egress ends here; its own
            # words say which, and the apt route is the one that needs no network (si#1069 review).
            said = (fetched.err or fetched.out).rstrip() or "(it wrote nothing at all)"
            log.die(f"could not provision pip into {venv}: get-pip.py exited rc {fetched.rc}:\n{said}\n"
                    f"It downloads pip from the package index, so it needs egress there; or install venv "
                    f"support (sudo apt install python3-venv) and ensurepip is used instead.")
    if not os.access(pip, os.X_OK):
        log.die(f"could not provision pip into {venv} (ensurepip missing and get-pip.py failed); "
                f"install venv support: sudo apt install python3-venv")
    if not _pip_is_this_venvs(venv):
        # Rebuilt and still bound elsewhere: the tree was not removed (`rmtree` ignores its errors) and
        # `python3 -m venv` kept the stale launcher. Running pip from here would fail or install into
        # another venv, so this is a refusal, never a venv returned without its suite's dependencies.
        log.die(f"the suite venv at {venv} has a pip that does not run as this venv (it names "
                f"{_pip_interpreter(pip) or 'no interpreter'}), and rebuilding it did not change that. "
                f"Remove {venv} by hand and run again; it is rebuilt from scratch")
    return venv


def venv_python_pip(directory: str | Path, venv: Path | None = None) -> tuple[str, str]:
    """Ensure a self-healing venv under ``<directory>/.venv`` (or at ``venv``, si#936), install the
    ``requirements.txt`` read from ``directory`` into it, and return the ``(python, pip)`` executable paths. The one-call convenience a product's test runner
    uses to prepare a suite's venv (netctl#730, extracted from netctl's orchestrator testrun)."""
    directory = Path(directory)
    venv = ensure_venv(venv if venv is not None else directory / ".venv")
    py = str(venv / "bin" / "python")
    pip = str(venv / "bin" / "pip")
    requirements = directory / "requirements.txt"
    installed = nexusclient.pip_through(
        lambda env: run([pip, "install", "-q", "--disable-pip-version-check", "-r", str(requirements)], env=env))
    if not installed.ok:
        # THE RC USED TO BE DROPPED, and si#202 measured what that costs. `run` captures, so pip's own
        # reason went nowhere; the venv came back without the suite's dependencies in it, and pytest was
        # then started out of it anyway. On a bad pin in a product's own requirements.txt the whole
        # transcript of the failure was one line - `.venv/bin/python: No module named pytest` - and the
        # gate recorded `unit: failed (rc 1) - the suite ran and reported failures`. The suite did not
        # run and reported nothing; the record named the product for the kernel's own silence, which is
        # this repository's hunted defect with the blame pointing the wrong way.
        #
        # So it dies here, before the gate clears anything, and it quotes pip rather than paraphrasing:
        # "could not find a version that satisfies" and "no matching distribution" are the product's to
        # fix and only pip can tell it which line of the file it was.
        said = (installed.err or installed.out).rstrip() or "(pip wrote nothing at all)"
        log.die(f"the suite's dependencies did not install from {requirements} (pip rc "
                f"{installed.rc}) - the suite cannot run, so nothing it might have reported would be "
                f"about the product:\n{said}")
    return py, pip
