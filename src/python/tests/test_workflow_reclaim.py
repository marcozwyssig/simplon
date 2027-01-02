"""si#991: the generated job gives the workspace back to the runner's user, AFTER the reap and BEFORE its checkout.

A container that ran as root leaves root-owned files in the workspace; on a machine that outlives the job the
next job's actions/checkout dies in its cleanup with EACCES (si#899, netctl#478). Decided on si#991 (option A):
a kernel step under the reap's run-time condition, no manifest key.

Two halves. The generator half reads the rendered file. The script half runs the rendered script for real, with
the shell GitHub uses for `shell: bash`, against files really owned by another uid and the real `sudo`, because
the three outcomes it must keep apart are exactly what a stub of `find` or `sudo` would get right by
construction.

LIMITS of the script half, recorded here because nobody else will find them:
- It needs root (to create files owned by another uid) and `setpriv` (to run the script as an unprivileged uid).
  Without them it skips, and says so.
- The "reclaimed" outcome runs as root, whose passwordless sudo is real but whose checkout would never have hit
  EACCES. A non-root user with a sudoers entry for chown is what a real runner has; creating one here would mean
  writing /etc/sudoers on the test machine, which this suite does not do.
- The acceptance si#991 asks for - a real self-hosted job, a seeded root-owned file, red without the step and
  green with it - needs a real runner and is not in this file.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import workflowgen

from conftest import ROOT
from ownworkflows import generated_workflows

_MANIFEST = """
words: 2
commands:
  suite: { impl: "simplon.test_impls:nullary", help: "Run every test." }

ci:
  test:
    tasks:
      all: { command: suite, level: system, type: functional }
"""

_JOBS = """
words: 2
workflows:
  ci:
    exception: "a test fixture"
    on: [push]
    permissions: { contents: read }
    jobs:
      hosted:
        runs-on: ubuntu-latest
        steps:
          - command: test all
      own-machine:
        runs-on: firn
        steps:
          - command: test all
      kind:
        runner: { kind: self-hosted-debian, labels: ghr-8 }
        steps:
          - command: test all
      no-checkout:
        runs-on: firn
        checkout: false
        steps:
          - run: echo mine
"""

#: An uid no account on a test machine is expected to own, for the litter.
_STRANGER = 54321
#: The unprivileged runner user: `nobody`, which no sudoers file grants anything.
_RUNNER = 65534


@pytest.fixture(scope="module")
def manifest():
    return manifest_mod.load(_MANIFEST, catalogue=catalogue_mod.load())


def _jobs(manifest) -> dict:
    workflow = workflowgen.parse(yaml.safe_load(_JOBS))[0]
    text = workflowgen.render(workflow, manifest=manifest, product="sample", source="sample.yaml", artifacts={})
    return yaml.safe_load(text)["jobs"]


def _reclaim_step(manifest) -> dict:
    return _jobs(manifest)["hosted"]["steps"][1]


# --- the generator ---------------------------------------------------------------------------------------------


def test_every_job_reclaims_after_the_reap_and_before_the_checkout(manifest):
    # arrange / act
    jobs = _jobs(manifest)

    # assert: second on every job, the reap first, the checkout (or the job's own first step) third
    for name, job in jobs.items():
        assert [step.get("name") for step in job["steps"][:2]] == [workflowgen.REAP_NAME, workflowgen.RECLAIM_NAME], name
    for name in ("hosted", "own-machine", "kind"):
        assert jobs[name]["steps"][2]["uses"] == workflowgen.CHECKOUT_ACTION, name
    assert jobs["no-checkout"]["steps"][2] == {"run": "echo mine"}


def test_the_step_runs_where_the_reap_runs_and_has_a_time_limit(manifest):
    # arrange / act
    step = _reclaim_step(manifest)

    # assert: the reap's run-time condition, not one of its own that could drift from it
    assert step["if"] == workflowgen.REAP_CONDITION
    assert step["shell"] == "bash"
    assert isinstance(step["timeout-minutes"], int)


def test_simplons_own_workflows_reclaim_before_every_generated_checkout():
    # arrange: the committed, generated files
    files = generated_workflows(ROOT)
    jobs = {(path.name, name): job
            for path in files for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items()}

    # act: every job that checks out, and where its reclaim stands relative to the checkout
    checking_out = {key: [step.get("name") or step.get("uses", "") for step in job["steps"]]
                    for key, job in jobs.items()
                    if any(str(step.get("uses", "")).startswith("actions/checkout") for step in job["steps"])}

    # assert
    assert checking_out
    for key, names in checking_out.items():
        checkout = next(at for at, name in enumerate(names) if str(name).startswith("actions/checkout"))
        assert workflowgen.RECLAIM_NAME in names[:checkout], key


# --- the script, for real --------------------------------------------------------------------------------------

needs_root = pytest.mark.skipif(
    not (hasattr(os, "geteuid") and os.geteuid() == 0 and shutil.which("setpriv") and shutil.which("sudo")),
    reason="needs root, setpriv and sudo to own files as another uid and run the script as one")


def _as(uid: int) -> list[str]:
    return [] if uid == 0 else ["setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups"]


@pytest.fixture
def base(manifest):
    """A directory every uid can traverse (pytest's own tmp_path is root's alone), holding the rendered script."""
    where = Path(tempfile.mkdtemp(prefix="simplon-reclaim-"))
    where.chmod(0o755)
    script = where / "reclaim.sh"
    script.write_text(_reclaim_step(manifest)["run"], encoding="utf-8")
    script.chmod(0o644)
    yield where
    shutil.rmtree(where)


def _workspace(base: Path, owner: int) -> Path:
    ws = base / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "main.py").write_text("print()\n", encoding="utf-8")
    temp = base / "runner-temp"
    temp.mkdir()
    for path in (ws, ws / "src", ws / "src" / "main.py", temp):
        os.chown(path, owner, owner)
    return ws


def _litter(ws: Path, owner: int) -> Path:
    """What a container that ran as `owner` leaves: a build directory and a file in it."""
    build = ws / "build"
    build.mkdir()
    (build / "out.class").write_bytes(b"\xca\xfe")
    for path in (build, build / "out.class"):
        os.chown(path, owner, owner)
    return build / "out.class"


def _reclaim(base: Path, uid: int) -> subprocess.CompletedProcess:
    """The rendered step, run the way GitHub runs `shell: bash`: `bash --noprofile --norc -eo pipefail`."""
    return subprocess.run([*_as(uid), "bash", "--noprofile", "--norc", "-eo", "pipefail", str(base / "reclaim.sh")],
                          capture_output=True, text=True, timeout=120,
                          env={**os.environ, "GITHUB_WORKSPACE": str(base / "ws"),
                               "RUNNER_TEMP": str(base / "runner-temp")})


@pytest.mark.parametrize("entry", ["absolute", "relative"])
def test_no_tool_the_step_calls_is_taken_from_the_workspace(manifest, tmp_path, entry):
    """si#1140: before the checkout the workspace holds what the last job left, so a PATH entry into it would run a
    previous job's `id`, `find` or `chown` here."""
    # arrange: the workspace's own tool dir, holding a stand-in for every program the step calls
    ws = tmp_path / "ws"
    bin_dir = ws / "build" / "tools" / "bin"
    bin_dir.mkdir(parents=True)
    mark = tmp_path / "planted-ran"
    for name in ("id", "find", "ls", "sudo", "chown", "mktemp", "rm", "tr"):
        (bin_dir / name).write_text(f'#!/bin/sh\necho {name} >> "{mark}"\n', encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    script = tmp_path / "reclaim.sh"
    script.write_text(_reclaim_step(manifest)["run"], encoding="utf-8")
    first = str(bin_dir) if entry == "absolute" else "build/tools/bin"
    bash = shutil.which("bash")
    assert bash

    # act
    subprocess.run([bash, "--noprofile", "--norc", "-eo", "pipefail", str(script)], capture_output=True, text=True,
                   timeout=120, cwd=ws, env={**os.environ, "GITHUB_WORKSPACE": str(ws), "RUNNER_TEMP": str(tmp_path),
                                            "PATH": f"{first}:{os.environ['PATH']}"})

    # assert
    assert not mark.exists(), mark.read_text()


def _owners(ws: Path) -> set[int]:
    return {os.lstat(path).st_uid for path in (ws, *ws.rglob("*"))}


@needs_root
def test_nothing_to_reclaim_is_green_and_says_so(base):
    # arrange: a workspace that is the runner user's throughout
    ws = _workspace(base, _RUNNER)

    # act
    result = _reclaim(base, _RUNNER)

    # assert
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"nothing to reclaim: every path in {ws} belongs to uid {_RUNNER}" in result.stdout
    assert "::error::" not in result.stdout
    assert _owners(ws) == {_RUNNER}


@needs_root
def test_litter_is_reclaimed_green_and_named(base):
    # arrange: litter of another uid, and a runner user whose passwordless sudo is real (root: see LIMITS)
    ws = _workspace(base, 0)
    litter = _litter(ws, _STRANGER)

    # act
    result = _reclaim(base, 0)

    # assert: green, the first path found named with its owner, and nothing foreign left
    assert result.returncode == 0, result.stdout + result.stderr
    assert "not owned by uid 0: " in result.stdout and str(litter.parent) in result.stdout
    assert f"reclaimed: every path in {ws} now belongs to 0:0" in result.stdout
    assert "::error::" not in result.stdout
    assert _owners(ws) == {0}


@needs_root
def test_a_workspace_that_is_a_link_is_looked_through_not_called_clean(base):
    # arrange: the workspace path is a link to the real directory (a runner's work dir moved to a bigger disk),
    # the litter in the real directory, and a link inside it to a stranger's directory outside the workspace
    real = _workspace(base, 0).rename(base / "real")
    (base / "ws").symlink_to(real)
    _litter(real, _STRANGER)
    outside = base / "outside"
    outside.mkdir()
    os.chown(outside, _STRANGER, _STRANGER)
    (real / "out").symlink_to(outside)

    # act
    result = _reclaim(base, 0)

    # assert: reclaimed through the link, not the green "nothing to reclaim" a look at the link alone gives,
    # and the link inside the workspace changed, never the directory it points at
    assert result.returncode == 0, result.stdout + result.stderr
    assert "nothing to reclaim" not in result.stdout
    assert _owners(real) == {0}
    assert os.lstat(outside).st_uid == _STRANGER


@needs_root
def test_a_workspace_find_cannot_read_is_red_not_nothing_to_reclaim(base):
    # arrange: the runner user's own directory it cannot read, so `find` fails before it names anything
    ws = _workspace(base, _RUNNER)
    locked = ws / "locked"
    locked.mkdir()
    os.chown(locked, _RUNNER, _RUNNER)
    locked.chmod(0)

    # act
    result = _reclaim(base, _RUNNER)

    # assert
    assert result.returncode != 0
    assert "nothing to reclaim" not in result.stdout
    assert "::error::the workspace was NOT looked through" in result.stdout and "Permission denied" in result.stdout


@needs_root
def test_litter_without_passwordless_sudo_is_red_and_names_the_way_out(base):
    # arrange: root's litter in the workspace of a user no sudoers file grants anything
    ws = _workspace(base, _RUNNER)
    _litter(ws, 0)
    probe = subprocess.run([*_as(_RUNNER), "sudo", "-n", "true"], capture_output=True, text=True, timeout=30)
    assert probe.returncode != 0, "uid 65534 has passwordless sudo here, so this cannot stage its absence"

    # act
    result = _reclaim(base, _RUNNER)

    # assert: red, not the green "nothing to reclaim", the way out named, the litter left as it was
    assert result.returncode != 0
    assert "nothing to reclaim" not in result.stdout
    assert "::error::" in result.stdout and "Way out: give the runner's user passwordless sudo" in result.stdout
    assert _owners(ws) == {_RUNNER, 0}
