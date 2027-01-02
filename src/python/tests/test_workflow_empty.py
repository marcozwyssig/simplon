"""si#1311: which generated jobs start from an empty workspace, and what the step that empties it does.

AAA; the name states the behaviour under test. The script is run for real over a directory, the way GitHub runs
`shell: bash`; the machine condition itself (`runner.environment`) is GitHub's to evaluate and is not run here.
"""
import os
import shutil
import subprocess
import textwrap

import pytest
import yaml

from conftest import ROOT
from ownworkflows import generated_workflows
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import workflowgen

MANIFEST = """
product: sample
words: 2
commands:
  suite: { impl: "simplon.test_impls:nullary", help: "Run the suite.", unattended: true }
  send: { impl: "simplon.test_impls:nullary", help: "Send it.", unattended: true, publishes: true }
ci:
  build:
    tasks:
      suite: { command: suite }
  release:
    tasks:
      send: { command: send }
"""


@pytest.fixture(scope="module")
def manifest():
    return manifest_mod.load(MANIFEST, catalogue=catalogue_mod.load(), manifest_path="sample.yaml")


def _job(manifest, body: str, workflow: str = "") -> list[dict]:
    """The steps of the one job `body` declares, in a workflow with the extra keys `workflow`."""
    text = ("workflows:\n  ci:\n    exception: \"a test fixture\"\n    on: [push]\n" + textwrap.indent(workflow, "    ")
            + "    jobs:\n      one:\n        runs-on: ghr-1\n" + textwrap.indent(textwrap.dedent(body), "        "))
    picked = workflowgen.parse(yaml.safe_load(text))[0]
    doc = yaml.safe_load(workflowgen.render(picked, manifest=manifest, product="sample", source="sample.yaml",
                                            artifacts={}))
    return doc["jobs"]["one"]["steps"]


def _empties(steps: list[dict]) -> bool:
    return workflowgen.EMPTY_NAME in [step.get("name") for step in steps]


_SUITE = "steps:\n  - command: build suite\n"


@pytest.mark.parametrize("body, workflow, expected", [
    # no permissions anywhere is the repository's default, which may write
    (_SUITE, "", True),
    (_SUITE, "permissions: { contents: read }\n", False),
    ("permissions: { contents: read, packages: read }\n" + _SUITE, "", False),
    ("permissions: { contents: write }\n" + _SUITE, "", True),
    ("permissions: { id-token: write }\n" + _SUITE, "", True),
    ("permissions: write-all\n" + _SUITE, "", True),
    ("permissions: read-all\n" + _SUITE, "", False),
    ("permissions: {}\n" + _SUITE, "", False),
    ("permissions: { contents: none }\n" + _SUITE, "", False),
    # what cannot be read here may write: an expression, or a key with nothing in it
    ("permissions: { contents: \"${{ inputs.scope }}\" }\n" + _SUITE, "", True),
    ("permissions:\n" + _SUITE, "", True),
    # the workflow's scopes hold where the job names none, and a job's own replace them
    (_SUITE, "permissions: { packages: write }\n", True),
    ("permissions: { contents: read }\n" + _SUITE, "permissions: { packages: write }\n", False),
    # writing check runs publishes nothing (`test:failures`), and does not hide a scope that does
    ("permissions: { contents: read, checks: write }\n" + _SUITE, "", False),
    ("permissions: { checks: write, packages: write }\n" + _SUITE, "", True),
    # a credential that is not the run's token: an App token, or whatever a publishing task holds
    (_SUITE + "  - uses: actions/create-github-app-token@v3\n", "", True),
    ("steps:\n  - command: release send\n", "", True),
    # si#1493: a job with an environment holds that environment's values
    ("permissions: { contents: read }\nenvironment: prod\n" + _SUITE, "", True),
    ("permissions: { contents: read }\nenvironment: { name: prod }\n" + _SUITE, "", True),
])
def test_a_job_that_can_publish_starts_from_an_empty_workspace_and_no_other_does(manifest, body, workflow, expected):
    # act / assert
    assert _empties(_job(manifest, body, workflow)) is expected


def test_the_workspace_is_emptied_after_its_files_are_reclaimed_and_before_the_checkout(manifest):
    # act
    steps = _job(manifest, "permissions: { contents: write }\n" + _SUITE)

    # assert: under the condition of the two steps before it, so the three never disagree about the machine
    assert [step.get("name") or step.get("uses") for step in steps[:4]] == [
        workflowgen.REAP_NAME, workflowgen.RECLAIM_NAME, workflowgen.EMPTY_NAME, workflowgen.CHECKOUT_ACTION]
    assert steps[2]["if"] == workflowgen.REAP_CONDITION
    assert steps[2]["shell"] == "bash" and isinstance(steps[2]["timeout-minutes"], int)


def test_every_job_of_this_repository_that_can_write_starts_empty():
    # arrange: read off the committed files, not off the generator's own answer
    seen = []
    for path in generated_workflows(ROOT):
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            checks_out = any(str(step.get("uses", "")).startswith("actions/checkout") for step in job.get("steps", ()))
            if checks_out and set((job.get("permissions") or {}).values()) & {"write"}:
                seen.append(name)
                assert _empties(job["steps"]), f"{path.name}: {name}"

    # assert
    assert {"release", "pypi", "push-image", "pin-pr"} <= set(seen)


# --- the script, for real --------------------------------------------------------------------------------------


def _empty(workspace, *, path: str | None = None, home: str = "/nonexistent") -> subprocess.CompletedProcess:
    script = workflowgen._empty_step().verbatim["run"]
    bash = shutil.which("bash")
    assert bash
    cwd = workspace if workspace.is_dir() else workspace.parent
    return subprocess.run([bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=cwd, timeout=60,
                          capture_output=True, text=True,
                          env={**os.environ, "GITHUB_WORKSPACE": str(workspace), "HOME": home,
                               "PATH": path or os.environ["PATH"]})


def test_nothing_the_last_job_left_is_there_afterwards(tmp_path):
    # arrange: a checkout, a directory without write permission, and a link to a directory outside
    workspace, outside = tmp_path / "ws", tmp_path / "outside"
    (workspace / ".git" / "hooks").mkdir(parents=True)
    (workspace / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (workspace / "cache" / "module").mkdir(parents=True)
    (workspace / "cache" / "module" / "a").write_text("a", encoding="utf-8")
    (workspace / "cache" / "module").chmod(0o555)
    (workspace / "cache").chmod(0o555)
    outside.mkdir()
    (outside / "kept").write_text("kept", encoding="utf-8")
    (workspace / "link").symlink_to(outside)

    # act
    done = _empty(workspace)

    # assert: empty and still there, and what the link points at untouched
    assert done.returncode == 0, done.stdout + done.stderr
    assert workspace.is_dir() and list(workspace.iterdir()) == []
    assert (outside / "kept").read_text(encoding="utf-8") == "kept"


def test_a_workspace_that_is_a_link_is_emptied_where_it_points(tmp_path):
    # arrange
    real = tmp_path / "real"
    (real / ".git").mkdir(parents=True)
    (tmp_path / "ws").symlink_to(real)

    # act
    done = _empty(tmp_path / "ws")

    # assert
    assert done.returncode == 0 and list(real.iterdir()) == [] and (tmp_path / "ws").is_symlink()


def test_a_workspace_that_does_not_exist_yet_is_said_and_green(tmp_path):
    # act
    done = _empty(tmp_path / "ws")

    # assert
    assert done.returncode == 0 and "does not exist yet" in done.stdout


def test_a_workspace_that_is_the_home_directory_is_not_emptied(tmp_path):
    # arrange
    (tmp_path / "ws").mkdir()
    (tmp_path / "ws" / "kept").write_text("kept", encoding="utf-8")

    # act
    done = _empty(tmp_path / "ws", home=str(tmp_path / "ws"))

    # assert
    assert done.returncode == 1 and "::error::" in done.stdout and (tmp_path / "ws" / "kept").exists()


def test_no_program_is_taken_from_the_workspace(tmp_path):
    # arrange: a stand-in for what the step calls, in a directory of the workspace that is first on PATH
    workspace, mark = tmp_path / "ws", tmp_path / "ran"
    (workspace / "bin").mkdir(parents=True)
    for name in ("find", "chmod"):
        (workspace / "bin" / name).write_text(f'#!/bin/sh\necho {name} >> "{mark}"\n', encoding="utf-8")
        (workspace / "bin" / name).chmod(0o755)

    # act
    done = _empty(workspace, path=f"{workspace / 'bin'}:{os.environ['PATH']}")

    # assert
    assert done.returncode == 0 and not mark.exists() and list(workspace.iterdir()) == []


def _find_that_deletes_nothing(tools):
    (tools / "find").write_text(f'#!/bin/sh\nfor word; do [ "$word" != -delete ] || exit 1; done\nexec {shutil.which("find")} "$@"\n',
                                encoding="utf-8")
    (tools / "find").chmod(0o755)


@pytest.mark.parametrize("where", ["mount", "deep/mount"])
def test_a_mount_in_the_workspace_is_not_emptied_and_is_red(tmp_path, where):
    # arrange: a file system of its own below the workspace, where this machine lets the test mount one
    workspace = tmp_path / "ws"
    (workspace / where).mkdir(parents=True)
    mounted = subprocess.run(["mount", "-t", "tmpfs", "si1311", str(workspace / where)], capture_output=True)
    if mounted.returncode != 0:
        pytest.skip("no right to mount a file system here")
    try:
        (workspace / where / "kept").write_text("kept", encoding="utf-8")

        # act
        done = _empty(workspace)

        # assert
        assert (workspace / where / "kept").exists()
        assert done.returncode == 1 and "is still there" in done.stdout
    finally:
        subprocess.run(["umount", str(workspace / where)], check=True)


def test_a_file_name_does_not_start_a_line_of_its_own(tmp_path):
    # arrange: a `find` that deletes nothing, and a name with a newline in it
    workspace, tools = tmp_path / "ws", tmp_path / "tools"
    (workspace / "a\n::notice::b").mkdir(parents=True)
    tools.mkdir()
    _find_that_deletes_nothing(tools)

    # act
    done = _empty(workspace, path=f"{tools}:{os.environ['PATH']}")

    # assert
    assert done.returncode == 1 and [line[:9] for line in done.stdout.splitlines()] == ["::error::"]


def test_what_cannot_be_removed_is_red_and_named(tmp_path):
    # arrange: a `find` that deletes nothing, the way a busy mount leaves its directory
    workspace, tools = tmp_path / "ws", tmp_path / "tools"
    (workspace / "busy").mkdir(parents=True)
    tools.mkdir()
    _find_that_deletes_nothing(tools)

    # act
    done = _empty(workspace, path=f"{tools}:{os.environ['PATH']}")

    # assert
    assert done.returncode == 1 and f"{workspace / 'busy'} is still there" in done.stdout
