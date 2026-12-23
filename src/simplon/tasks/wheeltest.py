"""`test:wheel` (si#916, Marco 2026-12-08): the wheel a release publishes to PyPI, installed and asked one command.

Rule 6 asks for a test result about every artifact a release publishes. The wheel had none before PyPI: the
Homebrew formula's test is about it too, but it runs after the upload and cannot be evidence for it
(`ports._downstream`). This is the test that can: a clean venv made with the interpreter the kernel runs on, the
wheel installed into it with its dependencies, and one command run from the venv's bin.

THE WHEEL AND NEVER THE CHECKOUT (si#1304): measured with the checkout's `src` on PYTHONPATH, a broken wheel was
green, because the command imported the checkout, and with the `egg-info` a build leaves there pip called the wheel
installed, installed nothing and exited 0. So every child runs without the caller's Python paths
(`without_python_paths`), and the command in an empty directory, which `python -m` puts first on the path. pip and
venv keep the caller's directory, for a relative path in pip's configuration, and `-P` keeps it off theirs. pip's
exit 0 is not taken for an install either (`_installed`): under PIP_DRY_RUN or PIP_TARGET the venv stays empty.

THE RECORD is the one every evidence reader takes (`results`): an integer `verdict`, 0 for green, and one run
naming the wheel by its path in the checkout and its `sha256:` digest, so `release:pypi` holds the bytes it
records for the upload against what ran here (`results.untested`). Written red too, so a red run says why. An
earlier run's record is removed first, so a refused setup leaves none.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

from simplon.kernel import log, secrets
from simplon.kernel.run import run, without_python_paths
from simplon.manifest import artifactsection, context
from simplon.manifest import results as results_mod
from simplon.manifest.context import TaskRefused
from simplon.model import artifactschema
from simplon.tasks import homebrewformula

COORDINATE = "test:wheel"
ARTIFACTS = "artifacts"
#: Making the venv and installing the wheel with its dependencies; one that hangs is no verdict.
INSTALL_TIMEOUT_S = 600
#: The one command run from the venv.
RUN_TIMEOUT_S = 120


def check(wheel: str = "", results: str = "", argv: str = "", expect: str = "") -> int:
    """Install the one wheel in the `wheel` artifact into a clean venv, run `argv` from it in an empty directory, and
    write the verdict to `results`. The verdict: 0 when the install and the command exit 0 and the output holds
    `expect`."""
    ctx = context.current()
    record = results_mod.path_of(results) if results else None
    if record is not None:
        record.unlink(missing_ok=True)
    directory = ctx.root / str(_entry(ctx.manifest_data(), wheel, "wheel", artifactschema.DirectoryEntry).path)
    words = shlex.split(argv)
    if not words:
        log.error("which command? pin one with `with: { argv: \"<command> <args>\" }`; it runs from the venv's bin")
        return 1
    if Path(words[0]).name != words[0]:
        log.error(f"`argv:` starts with {words[0]!r}, which is a path and could lead out of the venv; give the bare "
                  f"name of a command the wheel installs into the venv's bin")
        return 1
    try:
        path = homebrewformula.the_wheel(directory)
    except TaskRefused as refused:
        log.error(f"no wheel was tested: {refused}")
        return 1
    digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    work = Path(tempfile.mkdtemp(prefix="test-wheel-"))
    try:
        verdict, why = _run(work, path, digest, words, expect)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    reference = path.relative_to(ctx.root).as_posix() if path.is_relative_to(ctx.root) else str(path)
    if record is not None:
        record.parent.mkdir(parents=True, exist_ok=True)
        # Redacted: `problem` carries what pip or the command printed, which no rule keeps free of a secret.
        record.write_text(secrets.redact(json.dumps({
            "wheel": path.name, "verdict": verdict,
            "runs": [{"reference": reference, "id": digest, "argv": argv, "expect": expect, "verdict": verdict,
                      "problem": why}]}, indent=2) + "\n"), encoding="utf-8")
    if verdict == 0:
        log.ok(f"{path.name} installs into a clean venv and `{argv}` answers{f' {expect!r}' if expect else ''}")
    else:
        log.error(f"{path.name}: {why}")
    return verdict


def _run(work: Path, wheel: Path, digest: str, words: list[str], expect: str) -> tuple[int, str]:
    """(verdict, why) for one install and one command in a fresh venv under the empty directory `work`."""
    venv, empty, env = work / "venv", work / "cwd", without_python_paths()
    empty.mkdir()
    made = run([sys.executable, "-P", "-m", "venv", str(venv)], timeout=INSTALL_TIMEOUT_S, terminal=False, env=env,
               inherit=False)
    if not made.ok:
        return 1, f"no venv could be made with {sys.executable} (rc {made.rc}): {made.err.strip()}"
    bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
    installed = run([str(bin_dir / "python"), "-P", "-m", "pip", "install", "--quiet",
                     "--disable-pip-version-check", str(wheel)], timeout=INSTALL_TIMEOUT_S, terminal=False,
                    env=env, inherit=False)
    if not installed.ok:
        return 1, f"pip could not install it (rc {installed.rc}): {(installed.err or installed.out).strip()}"
    if not _installed(venv, wheel, digest):
        return 1, (f"pip exited 0 and the venv does not hold this wheel ({digest}): pip put it elsewhere or nowhere; "
                   f"look for PIP_TARGET, PIP_DRY_RUN and the like in the environment and in pip's configuration")
    command = bin_dir / words[0]
    if not command.exists():
        return 1, (f"the venv has no '{words[0]}' in {bin_dir.name}/ after installing it - the wheel declares no "
                   f"such entry point")
    ran = run([str(command), *words[1:]], timeout=RUN_TIMEOUT_S, terminal=False, cwd=str(empty), env=env,
              inherit=False)
    said = f"{ran.out}\n{ran.err}"
    if not ran.ok:
        return 1, (f"`{shlex.join(words)}` exited {ran.rc}: {said.strip()[-2000:]}\n(it runs in an empty directory by "
                   f"design, so a path relative to the checkout names nothing there)")
    if expect and expect not in said:
        return 1, f"`{shlex.join(words)}` exited 0 and its output does not contain {expect!r}"
    return 0, ""


def _installed(venv: Path, wheel: Path, digest: str) -> bool:
    """Whether the venv holds a package pip installed from `wheel`, the bytes of `digest`: pip records that in the
    package's `direct_url.json` for whatever it installs from a file. No such record is False: nothing says it is
    there. pip before 23.1 records no hash (measured: Debian 12's 23.0.1, Python 3.11.0's 22.3), so there the path it
    installed from is compared, which in a venv made a moment ago can only be this run's."""
    for path in venv.rglob("*.dist-info/direct_url.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        said = record.get("archive_info", {}).get("hashes", {}).get("sha256")
        if (f"sha256:{said}" == digest if said else
                url2pathname(urlsplit(record.get("url", "")).path) == os.path.abspath(wheel)):
            return True
    return False


def _entry(document: Mapping[str, Any], name: str, param: str,
           wanted: type[artifactsection.Entry]) -> artifactsection.Entry:
    """The `artifacts:` entry the port binding `param` names, validated as `wanted`'s kind. Handed the
    DOCUMENT, so the refusal census walks it (si#928)."""
    if not name:
        raise TaskRefused(f"which artifact? bind `{param}` with `consumes:` from the `{ARTIFACTS}:` section, or "
                          f"pass --{param}")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise TaskRefused(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section; "
                          f"declared are: {', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, wanted, ctx.manifest_path.name, COORDINATE, param=param)
