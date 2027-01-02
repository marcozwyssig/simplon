"""si#756: the generated job removes what a cancelled job left running, BEFORE its own checkout.

The kernel labels every container it starts `simplon.run=<product>` (si#409, si#412), and a runner's
SIGKILL ten seconds into a cancel is the one signal no handler sees, so on a machine that survives the
job the container runs on into the next job's checkout. firn wrote the reaping step by hand and had to
say `checkout: false` to put it first, which cost it the generator's checkout rules (firn#1314). Decided on
si#756: the kernel emits the step, ahead of the checkout it emits, and the product writes nothing.

Two halves. The generator half reads the rendered file. The behaviour half runs the rendered script
against the real docker daemon on this machine, with the shell GitHub uses for `shell: bash`, because a
stub would confirm exactly the assumptions written into it - and the three outcomes the script must keep
apart ("removed some", "nothing there", "could not look" / "could not remove") are exactly what a stub
would get right by construction.
"""
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
import yaml

from simplon.adapters import docker, tools
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import dockerpreflight, releasepipeline, workflowgen

from conftest import ROOT, docker_is_usable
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


@pytest.fixture(scope="module")
def manifest():
    return manifest_mod.load(_MANIFEST, catalogue=catalogue_mod.load())


def _render(manifest, product: str = "sample") -> str:
    workflow = workflowgen.parse(yaml.safe_load(_JOBS))[0]
    return workflowgen.render(workflow, manifest=manifest, product=product, source=f"{product}.yaml", artifacts={})


def _reap_step(manifest, product: str = "sample") -> dict:
    return yaml.safe_load(_render(manifest, product))["jobs"]["hosted"]["steps"][0]


# --- the generator ---------------------------------------------------------------------------------------------


def test_every_job_reaps_first_and_checks_out_second(manifest):
    # arrange / act: a GitHub-hosted job, a machine named only by its label, a kind, and a job without
    # the generated checkout - the step does not depend on how the machine was named
    jobs = yaml.safe_load(_render(manifest))["jobs"]

    # assert
    for name, job in jobs.items():
        assert job["steps"][0]["name"] == workflowgen.REAP_NAME, name
    # the reclaim step (si#991, `test_workflow_reclaim.py`) stands between the reap and the checkout
    for name in ("hosted", "own-machine", "kind"):
        assert jobs[name]["steps"][2]["uses"] == workflowgen.CHECKOUT_ACTION, name
    assert jobs["no-checkout"]["steps"][2] == {"run": "echo mine"}


def test_the_step_runs_wherever_the_machine_outlives_the_job(manifest):
    # arrange / act
    step = _reap_step(manifest)

    # assert: skipped on a GitHub-hosted machine, which is destroyed after every job, and on Windows,
    # where `shell: bash` is not a given. An EMPTY `runner.environment` (a runner too old to set it) is
    # not 'github-hosted', so the step runs there: unknown errs toward looking, never toward skipping.
    assert step["if"] == "runner.environment != 'github-hosted' && runner.os != 'Windows'"
    assert step["shell"] == "bash"


def test_the_step_has_a_time_limit(manifest):
    # a hung daemon is neither green nor red without one
    assert isinstance(_reap_step(manifest)["timeout-minutes"], int)


def test_the_step_selects_by_the_kernels_own_label_and_the_product(manifest):
    # arrange / act
    run = _reap_step(manifest, product="firn")["run"]

    # assert: the label the launcher and `docker.lifecycle_args` set, valued with this product
    assert f"label={docker.RUN_LABEL}=firn" in run


def test_simplons_own_workflows_reap_first_in_every_job():
    """Every job reaps first, but the derived `pages` job of release.yml (si#862): it checks nothing out and starts
    no container, so it gets no reap step - held here by what makes that safe, only `uses:` steps and no checkout."""
    # arrange: the committed, generated files, derived release jobs included
    files = generated_workflows(ROOT)
    jobs = {(path.name, name): job
            for path in files for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items()}
    pages = jobs.pop(("release.yml", releasepipeline.PAGES_JOB))

    # act
    firsts = {key: job["steps"][0].get("name") for key, job in jobs.items()}

    # assert
    assert firsts
    assert set(firsts.values()) == {workflowgen.REAP_NAME}, firsts
    assert all("uses" in step and "run" not in step for step in pages["steps"]), pages["steps"]
    assert not [step for step in pages["steps"] if str(step["uses"]).startswith("actions/checkout")]


# --- si#1140: nothing from the workspace runs before the checkout ------------------------------------------------


def test_the_step_names_no_path_in_the_workspace(manifest):
    """The bootstrap's static client lives in the workspace (si#477, si#1141); before the checkout that directory
    is whatever the last job left, a pull request's included, so the step does not even mention it."""
    # act
    script = _reap_step(manifest)["run"]

    # assert
    assert tools.BIN_DIR not in script


def _planted(workspace: Path, *names: str) -> tuple[Path, Path]:
    """Executables (`docker` unless named) where the bootstrap puts the static client; each leaves a mark when run."""
    bin_dir = workspace / tools.BIN_DIR
    bin_dir.mkdir(parents=True, exist_ok=True)
    mark = workspace.parent / "planted-ran"
    for name in names or ("docker",):
        planted = bin_dir / name
        planted.write_text(f'#!/bin/sh\necho {name} >> "{mark}"\n', encoding="utf-8")
        planted.chmod(0o755)
    return bin_dir / (names or ("docker",))[0], mark


def _bare_path(tmp_path: Path) -> str:
    """A PATH with no docker on it: one directory holding links to what the step needs besides docker."""
    bare = tmp_path / "bare"
    bare.mkdir()
    for tool in ("dirname", "basename", "mktemp", "rm", "tr", "awk"):
        found = shutil.which(tool)
        assert found, tool
        (bare / tool).symlink_to(found)
    return str(bare)


def test_a_docker_planted_in_the_workspace_is_not_run_when_none_is_on_path(manifest, tmp_path):
    # arrange: a runner with no docker of its own, and a previous job's file where the static client goes
    workspace = tmp_path / "ws"
    _, mark = _planted(workspace)

    # act
    result = _reap(manifest, "sample", workspace, env={"PATH": _bare_path(tmp_path)})

    # assert: not run, and the job is told the orphans were not looked for rather than "0 removed"
    assert result.returncode == 0, result.stdout + result.stderr
    assert not mark.exists()
    assert "::warning::orphaned containers were NOT looked for: no docker on PATH" in result.stdout
    assert "orphaned container(s) removed" not in result.stdout


@pytest.mark.parametrize("entry", ["absolute", "relative"])
def test_a_docker_on_path_that_lies_in_the_workspace_is_not_run(manifest, tmp_path, entry):
    # arrange: PATH itself points into the workspace, absolute or relative to the step's working directory
    workspace = tmp_path / "ws"
    planted, mark = _planted(workspace)
    first = str(planted.parent) if entry == "absolute" else tools.BIN_DIR

    # act
    result = _reap(manifest, "sample", workspace, env={"PATH": f"{first}:{_bare_path(tmp_path)}"}, cwd=workspace)

    # assert
    assert result.returncode == 0, result.stdout + result.stderr
    assert not mark.exists()
    assert "::warning::orphaned containers were NOT looked for: no docker on PATH" in result.stdout
    assert "orphaned container(s) removed" not in result.stdout


def test_a_path_with_only_workspace_entries_does_not_fall_back_to_the_working_directory(manifest, tmp_path):
    """An empty PATH makes bash search the working directory, which before the checkout IS the workspace."""
    # arrange: the only PATH entry lies in the workspace, and the step's working directory holds a stand-in for
    # every program it calls
    workspace = tmp_path / "ws"
    names = ("docker", "mktemp", "rm", "tr", "awk", "sleep")
    planted, mark = _planted(workspace, *names)
    for name in names:
        (workspace / name).write_text((planted.parent / name).read_text(encoding="utf-8"), encoding="utf-8")
        (workspace / name).chmod(0o755)

    # act
    result = _reap(manifest, "sample", workspace, env={"PATH": str(planted.parent)}, cwd=workspace)

    # assert
    assert not mark.exists(), mark.read_text()
    assert "::warning::orphaned containers were NOT looked for: no docker on PATH" in result.stdout


@pytest.mark.parametrize("entry", ["absolute", "relative"])
def test_no_tool_the_step_calls_is_taken_from_the_workspace(manifest, tmp_path, entry):
    """Not only docker: every program the step runs is looked up on PATH, and a PATH entry into the workspace
    would hand it a previous job's `dirname` or `mktemp` as readily as its `docker`."""
    # arrange
    workspace = tmp_path / "ws"
    names = ("docker", "dirname", "basename", "mktemp", "rm", "tr", "awk", "sleep")
    planted, mark = _planted(workspace, *names)
    first = str(planted.parent) if entry == "absolute" else tools.BIN_DIR

    # act
    result = _reap(manifest, "sample", workspace, env={"PATH": f"{first}:{_bare_path(tmp_path)}"}, cwd=workspace)

    # assert
    assert not mark.exists(), mark.read_text()
    assert result.returncode == 0, result.stdout + result.stderr


# --- the script, against the real daemon --------------------------------------------------------------------------

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to reap from")


def _docker(*argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *argv], capture_output=True, text=True, timeout=60)


def _alive(cid: str) -> bool:
    return bool(_docker("ps", "--all", "--quiet", "--no-trunc", "--filter", f"id={cid}").stdout.strip())


def _start(*, label: str | None, mount: Path, rm: bool = True) -> str:
    out = _docker("run", "--detach", *(["--rm"] if rm else []), *(["--label", label] if label else []),
                  "-v", f"{mount}:/work", dockerpreflight.PROBE_IMAGE, "sleep", "300")
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def _reap(manifest, product: str, workspace: Path, *, env: dict | None = None,
          cwd: Path | None = None) -> subprocess.CompletedProcess:
    """The rendered step, run the way GitHub runs `shell: bash`: `bash --noprofile --norc -eo pipefail`."""
    script = workspace.parent / "reap.sh"
    script.write_text(_reap_step(manifest, product)["run"], encoding="utf-8")
    bash = shutil.which("bash")
    assert bash
    return subprocess.run([bash, "--noprofile", "--norc", "-eo", "pipefail", str(script)],
                          capture_output=True, text=True, timeout=120, cwd=cwd,
                          env={**os.environ, "GITHUB_WORKSPACE": str(workspace),
                               "RUNNER_TEMP": str(workspace.parent), **(env or {})})


@pytest.fixture
def staged(tmp_path):
    """A workspace, a directory outside it, a product nobody else uses, and every container cleaned up."""
    workspace, elsewhere = tmp_path / "ws", tmp_path / "elsewhere"
    (workspace / "build").mkdir(parents=True)
    elsewhere.mkdir()
    started: list[str] = []
    yield workspace, elsewhere, f"reap{uuid.uuid4().hex[:10]}", started
    for cid in started:
        _docker("rm", "--force", cid)


@needs_docker
def test_only_this_products_containers_mounting_this_workspace_are_removed(manifest, staged):
    # arrange
    workspace, elsewhere, product, started = staged
    label = f"{docker.RUN_LABEL}={product}"
    orphan_rm = _start(label=label, mount=workspace / "build")
    orphan_kept = _start(label=label, mount=workspace, rm=False)
    other_checkout = _start(label=label, mount=elsewhere)
    unlabelled = _start(label=None, mount=workspace)
    other_product = _start(label=f"{docker.RUN_LABEL}={product}x", mount=workspace)
    started += [orphan_rm, orphan_kept, other_checkout, unlabelled, other_product]

    # act
    result = _reap(manifest, product, workspace)

    # assert
    assert result.returncode == 0, result.stdout + result.stderr
    assert not _alive(orphan_rm) and not _alive(orphan_kept)
    assert _alive(other_checkout) and _alive(unlabelled) and _alive(other_product)
    assert "2 orphaned container(s) removed" in result.stdout
    assert "::warning::" not in result.stdout and "::error::" not in result.stdout


@needs_docker
def test_nothing_to_reap_is_green_and_says_so(manifest, staged):
    # arrange
    workspace, _, product, _ = staged

    # act
    result = _reap(manifest, product, workspace)

    # assert
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 orphaned container(s) removed" in result.stdout
    assert "::warning::" not in result.stdout


@needs_docker
def test_a_daemon_it_cannot_ask_is_a_warning_and_not_nothing_to_do(manifest, staged, tmp_path):
    # arrange: a client pointed at a socket that is not there
    workspace, _, product, _ = staged

    # act
    result = _reap(manifest, product, workspace, env={"DOCKER_HOST": f"unix://{tmp_path}/no.sock"})

    # assert: the job goes on - its own first docker step meets the same daemon and says why - but the
    # file's verdict is not the green "0 removed" a clean machine gets
    assert result.returncode == 0, result.stdout + result.stderr
    assert "::warning::" in result.stdout
    assert "orphaned container(s) removed" not in result.stdout


@needs_docker
def test_an_orphan_it_cannot_remove_fails_the_step(manifest, staged, tmp_path):
    # arrange: the real client on PATH, except that it refuses to remove anything
    workspace, _, product, started = staged
    orphan = _start(label=f"{docker.RUN_LABEL}={product}", mount=workspace, rm=False)
    started.append(orphan)
    shim = tmp_path / "bin"
    shim.mkdir()
    (shim / "docker").write_text(f'#!/bin/sh\n[ "$1" = rm ] && {{ echo refused >&2; exit 1; }}\n'
                                 f'exec {shutil.which("docker")} "$@"\n', encoding="utf-8")
    (shim / "docker").chmod(0o755)

    # act
    result = _reap(manifest, product, workspace, env={"PATH": f"{shim}:{os.environ['PATH']}"})

    # assert: the orphan writes into this job's checkout, so a green job on top of it is no verdict
    assert result.returncode != 0
    assert "::error::" in result.stdout
    assert _alive(orphan)
