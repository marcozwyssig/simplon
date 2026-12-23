"""si#1286: a release per platform. An aggregate under `ci release` with `ci: { platforms: }` is the release's cells, one
with `ci: { cells: }` a job after them that takes files from the cells it names, and release.yml is derived from both.

The script of the `plan` job is RUN here, with real bash and jq, against a `gh` that answers from a file: what it does
with a typed selection and with ci.yml's runs is the part a rendered text cannot show. What no test here shows is a run
on GitHub: the token's write scopes in the derived matrix, two cells racing for one release, a `fromJSON` matrix.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import textwrap

import pytest
import yaml

from simplon.manifest import artifactsection, catalogue
from simplon.manifest import load as manifest
from simplon.tasks import cipipeline, workflowgen

_RELEASE = ".github/workflows/release.yml"

#: asbundle-shaped: every cell builds, checks and publishes a bundle, and one image is made from the two Linux cells'.
_TEXT = """
tasks:
  make: { impl: "simplon.test_impls:nullary", help: "Make.", unattended: true, output: { dist: { accepts: directory } } }
  check: { impl: "simplon.test_impls:nullary", help: "Check.", unattended: true, input: { dist: { accepts: directory } }, output: { result: { accepts: test-result } } }
  stage: { impl: "simplon.test_impls:nullary", help: "Stage.", unattended: true, input: { dist: { accepts: directory } } }
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true, publishes: true, token: github }
artifacts:
  dist: { kind: directory, path: build/dist, registry: ghcr.io/o, repository: dist, media_type: application/x, tag_from: { file: build/dist/tags.env, key: TAG } }
  checked: { kind: test-result, path: build/checked.json }
assets:
  dist: { source: "build/dist/*.zip", tag_from: { file: build/dist/tags.env, key: TAG } }
ci:
  build:
    commands:
      make: { task: make, produces: { dist: dist } }
      stage: { task: stage, consumes: { dist: dist }, ci: { skip: "it takes what the release's cells hand over" } }
  test:
    commands:
      check: { task: check, consumes: { dist: dist }, produces: { result: checked } }
  release:
    commands:
      dist: { task: "release:artifact", consumes: { directory: dist, evidence: checked } }
      asset: { task: "release:asset", with: { name: dist } }
      image: { task: ship }
      each: { help: "Each.", depends_on: [build make, test check, release dist, release asset], stop_on_failure: true, ci: { %(cells)s } }
      later: { help: "Once.", depends_on: [build stage, release image], ci: { %(later)s } }
"""
_CELLS = "platforms: [linux-x64, linux-arm64, windows-x64], timeout_minutes: 45"
_LATER = "cells: [linux-x64, linux-arm64], timeout_minutes: 30"
_SCOPES = """
workflows:
  release:
    permissions: { contents: write, packages: write }
"""


def _text(cells: str = _CELLS, later: str = _LATER, tail: str = "") -> str:
    return _TEXT % {"cells": cells, "later": later} + textwrap.dedent(tail)


def _files(text: str) -> dict[str, dict]:
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    data = yaml.safe_load(text)
    return {workflow.path: yaml.safe_load(workflowgen.render(workflow, manifest=loaded, product="demo", source="demo.yaml",
                                                             artifacts=artifactsection.declared(data)))
            for workflow in cipipeline.workflows(loaded, data, product="demo")}


def _release(text: str) -> dict:
    return _files(text)[_RELEASE]


def _runs(job: dict) -> list[str]:
    return [step["run"].split(" ", 1)[1] if step["run"].startswith("exec ") else step["run"]
            for step in job["steps"] if "\n" not in step.get("run", "\n")]


def _step(job: dict, ends: str) -> dict:
    (found,) = [step for step in job["steps"] if step.get("run", "").endswith(ends)]
    return found


# --- release.yml ------------------------------------------------------------------------------------------------------

def test_the_dispatch_asks_for_the_platforms_and_a_dry_run_and_for_no_version():
    inputs = _release(_text())[True]["workflow_dispatch"]["inputs"]

    assert set(inputs) == {"cells", "dry_run"}
    assert inputs["cells"]["required"] is True and "default" not in inputs["cells"]
    assert inputs["dry_run"]["default"] is True


def test_the_cells_run_the_members_in_order_on_the_rows_the_plan_chose():
    jobs = _release(_text())["jobs"]

    assert list(jobs) == ["plan", "cells", "release-later"]
    cells = jobs["cells"]
    assert cells["needs"] == "plan" and cells["timeout-minutes"] == 45
    assert cells["strategy"] == {"fail-fast": False,
                                 "matrix": {"include": "${{ fromJSON(needs.plan.outputs.rows) }}"}}
    assert cells["runs-on"] == "${{ matrix.os }}"
    assert [run for run in _runs(cells) if run.startswith("${{ matrix.entry }}")] == [
        f"${{{{ matrix.entry }}}} {words}" for words in ("help", "build make", "test check", "release dist", "release asset")]


def test_a_publishing_member_is_skipped_on_a_dry_run_and_nothing_else_is():
    cells = _release(_text())["jobs"]["cells"]

    assert _step(cells, "release dist")["if"] == _step(cells, "release asset")["if"] == "${{ !inputs.dry_run }}"
    assert "if" not in _step(cells, "build make") and "if" not in _step(cells, "test check")


def test_the_cells_token_is_the_entrys_raised_to_what_the_tasks_need_and_the_plans_only_reads():
    plain, declared = _release(_text())["jobs"], _release(_text(tail=_SCOPES))["jobs"]

    assert plain["cells"]["permissions"] == {"contents": "write", "packages": "write"}
    assert plain["release-later"]["permissions"] == {"contents": "read"}
    assert declared["release-later"]["permissions"] == {"contents": "write", "packages": "write"}
    assert plain["plan"]["permissions"] == declared["plan"]["permissions"] == {"contents": "read", "actions": "read"}


def test_every_job_builds_the_runs_own_commit_and_says_it_to_the_task_that_creates_a_release():
    jobs = _release(_text())["jobs"]

    for name in ("cells", "release-later"):
        (checkout,) = [step for step in jobs[name]["steps"] if step.get("uses", "").startswith("actions/checkout@")]
        assert "ref" not in checkout["with"]
        assert jobs[name]["env"]["DELIVERY_RELEASE_COMMIT"] == "${{ github.sha }}"


def test_no_version_is_handed_to_a_member_that_takes_a_tag():
    assert not any("--tag" in run for job in _release(_text())["jobs"].values() for run in _runs(job))


def test_a_nightly_runs_on_the_same_commit_before_any_cell():
    text = _text().replace("      check: { task: check,", '      night: { help: "N.", depends_on: [test unit], ci: { '
                           'cadence: nightly } }\n      unit: { task: stage, unattended: true }\n      check: { task: check,')
    jobs = _release(text)["jobs"]
    (nightly,) = [name for name, job in jobs.items() if "uses" in job]

    assert jobs[nightly]["with"] == {"commit": "${{ github.sha }}"}
    assert jobs["cells"]["needs"] == ["plan", nightly]


def test_the_entrys_own_jobs_are_added_after_the_derived_ones():
    jobs = _release(_text(tail="""
        workflows:
          release:
            exception: "si#1: it tells"
            jobs: { tell: { runs-on: ubuntu-latest, needs: cells, steps: [{ run: "echo done" }] } }
    """))["jobs"]

    assert list(jobs)[-1] == "tell"


def test_a_publishing_command_nothing_plans_is_named_in_the_plans_note():
    text = _text(later=_LATER).replace("depends_on: [build stage, release image]", "depends_on: [build stage]")
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    (release,) = [w for w in cipipeline.workflows(loaded, yaml.safe_load(text), product="demo") if w.release]

    assert "`release image`" in release.jobs[0].note


def test_a_missing_secret_is_red_in_the_plan_before_a_cell_starts():
    text = _text().replace(
        "image: { task: ship }", 'image: { task: "docs:workflows-census", token: app, unattended: true, '
                                 'env: { pass: [FEED_KEY] }, with: { owner: o, output: census.json } }')
    steps = _release(text)["jobs"]["plan"]["steps"]

    named = [step["name"] for step in steps]
    assert named[-1].startswith("Choose the platforms")
    assert {"Check the secrets every `token: app` step needs", "Check the secrets every `env: pass:` step needs"} <= set(named)


# --- what crosses from the cells ----------------------------------------------------------------------------------

def test_only_the_named_cells_upload_each_under_its_own_name():
    cells = _release(_text())["jobs"]["cells"]

    (upload,) = [step for step in cells["steps"] if step.get("uses", "").startswith("actions/upload-artifact@")]
    assert upload["with"]["name"] == "dist@${{ matrix.cell }}"
    assert upload["if"] == "${{ contains(fromJSON('[\"linux-x64\", \"linux-arm64\"]'), matrix.cell) }}"


def test_a_job_that_takes_from_several_cells_gets_each_in_a_directory_of_its_own():
    later = _release(_text())["jobs"]["release-later"]
    taken = {step["with"]["name"] for step in later["steps"] if step.get("uses", "").startswith("actions/download-artifact@")}

    assert taken == {"dist@linux-x64", "dist@linux-arm64"}
    assert [step["working-directory"] for step in later["steps"] if "working-directory" in step] == [
        "build/cells/linux-x64", "build/cells/linux-arm64"]
    assert "mkdir -p build/cells/linux-x64 build/cells/linux-arm64" in [step.get("run") for step in later["steps"]]
    assert later["needs"] == ["plan", "cells"]
    assert later["if"] == ("contains(fromJSON(needs.plan.outputs.names), 'linux-x64') && "
                           "contains(fromJSON(needs.plan.outputs.names), 'linux-arm64')")


def test_from_one_cell_the_files_land_at_the_artifacts_own_path():
    later = _release(_text(later="cells: [linux-x64]"))["jobs"]["release-later"]

    assert not any("working-directory" in step for step in later["steps"])
    assert not any("mkdir" in step.get("run", "") for step in later["steps"] if step.get("name", "").startswith("Make"))


def test_each_cells_files_unpack_into_its_directory(tmp_path):
    """The two unpack steps of the job, run on archives as the two cells pack them."""
    later = _release(_text())["jobs"]["release-later"]
    checkout, temp = tmp_path / "checkout", tmp_path / "temp"
    checkout.mkdir()
    for cell in ("linux-x64", "linux-arm64"):
        built = tmp_path / cell / "build" / "dist"
        built.mkdir(parents=True)
        (built / "bundle").write_text(cell)
        received = temp / f"simplon-received-dist%40{cell}"
        received.mkdir(parents=True)
        subprocess.run(["tar", "-cf", received / "simplon-handoff-dist.tar", "build/dist"], cwd=tmp_path / cell, check=True)

    for step in later["steps"]:
        if step.get("name", "").startswith(("Make a directory", "Take dist@")):
            subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], check=True,
                           cwd=checkout / step.get("working-directory", "."),
                           env={**os.environ, "RUNNER_TEMP": str(temp), **step.get("env", {})})

    for cell in ("linux-x64", "linux-arm64"):
        assert (checkout / "build/cells" / cell / "build/dist/bundle").read_text() == cell


# --- the plan job's script, run -----------------------------------------------------------------------------------

_GREEN = {"event": "push", "status": "completed", "conclusion": "success", "html_url": "https://ci/1"}


def _plan(tmp_path, asked: str, runs: "list[dict] | None" = None, dry_run: str = "true"):
    """The script's exit code, what it said, its outputs and its summary, with `runs` as GitHub's answer (None: none)."""
    if shutil.which("jq") is None:
        pytest.skip("jq is not installed here; GitHub's runners carry it")
    step = _release(_text())["jobs"]["plan"]["steps"][-1]
    answer, output, summary = tmp_path / "runs.json", tmp_path / "out", tmp_path / "summary"
    answer.write_text(json.dumps({"workflow_runs": [_GREEN] if runs is None else runs}))
    output.touch(), summary.touch()
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(f'#!/bin/bash\nif [ -e "{tmp_path}/deaf" ]; then exit 1; fi\necho "$2" > "{tmp_path}/asked"\n'
                  f'exec jq -c "$4" "{answer}"\n')
    gh.chmod(0o755)
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], capture_output=True, text=True, cwd=tmp_path, env={
        **os.environ, "PATH": f"{gh.parent}:{os.environ['PATH']}", "GITHUB_REPOSITORY": "o/r", "GITHUB_SHA": "abc123",
        "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary), "DECLARED": step["env"]["DECLARED"],
        "LATER": step["env"]["LATER"], "ASKED": asked, "DRY_RUN": dry_run, "GH_TOKEN": "x"})
    outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    return done.returncode, done.stdout + done.stderr, outputs, summary.read_text()


@pytest.mark.parametrize("asked, chosen", [
    ("all", ["linux-x64", "linux-arm64", "windows-x64"]), (" all ", ["linux-x64", "linux-arm64", "windows-x64"]),
    ("windows-x64", ["windows-x64"]), ("windows-x64, linux-x64", ["linux-x64", "windows-x64"]),
    ("linux-x64 linux-x64", ["linux-x64"])])
def test_the_plan_hands_on_the_kernels_rows_for_the_named_platforms(tmp_path, asked, chosen):
    code, said, outputs, _ = _plan(tmp_path, asked)

    assert code == 0, said
    assert json.loads(outputs["names"]) == chosen
    assert [row["cell"] for row in json.loads(outputs["rows"])] == chosen
    assert all(set(row) == {"cell", "os", "arch", "shell", "entry"} for row in json.loads(outputs["rows"]))


@pytest.mark.parametrize("asked, says", [
    ("", "names no platform"), (" , ", "names no platform"), ("amiga", "'amiga', which is no platform"),
    ("linux-x64 linux", "'linux', which is no platform"), ("all linux-x64", "'all', which is no platform"),
    ("*", "'*', which is no platform"), ('$(touch made)', "'$(touch', which is no platform"),
    ("linux-x64\n::warning::x", "'::warning::x', which is no platform")])
def test_a_selection_that_names_no_cell_is_red_and_is_only_ever_compared(tmp_path, asked, says):
    code, said, outputs, _ = _plan(tmp_path, asked)

    assert code == 1 and says in said and outputs == {}
    assert not (tmp_path / "made").exists()


@pytest.mark.parametrize("runs, says", [
    ([], "none was found"),
    ([{**_GREEN, "event": "pull_request"}], "none was found"),
    ([{**_GREEN, "status": "in_progress", "conclusion": None}], "is still running on abc123: https://ci/1"),
    ([{**_GREEN, "conclusion": "failure"}], "is red on abc123: failure, https://ci/1")])
def test_no_run_a_running_one_and_a_red_one_are_three_messages(tmp_path, runs, says):
    code, said, outputs, _ = _plan(tmp_path, "all", runs)

    assert code == 1 and says in said and outputs == {}


def test_a_question_github_did_not_answer_is_not_read_as_no_run(tmp_path):
    (tmp_path / "deaf").touch()

    code, said, outputs, _ = _plan(tmp_path, "all")

    assert code == 1 and "could not ask GitHub" in said and outputs == {}


def test_a_green_run_speaks_for_the_commit_beside_a_red_one(tmp_path):
    code, _, _, _ = _plan(tmp_path, "all", [{**_GREEN, "conclusion": "failure"}, _GREEN])

    assert code == 0
    assert "head_sha=abc123" in (tmp_path / "asked").read_text()


def test_the_summary_says_which_later_job_is_skipped_and_why(tmp_path):
    _, _, _, summary = _plan(tmp_path, "linux-x64 windows-x64")

    assert "**Dry run**" in summary
    assert "**release later**: skipped, it takes files from linux-arm64, which this run leaves out" in summary


def test_the_summary_of_a_real_run_with_every_cell_says_neither(tmp_path):
    _, _, _, summary = _plan(tmp_path, "all", dry_run="false")

    assert "Dry run" not in summary and "**release later**: runs after linux-x64, linux-arm64" in summary


# --- what is refused ------------------------------------------------------------------------------------------------

_COMMAND = '      verify: { task: "release:check" }\n      cut: { task: "release:tag" }\n      all: { help: "All.", depends_on: [verify, cut], passes: [tag], stop_on_failure: true, produces: { release: rel } }\n'


def _with_command(text: str) -> str:
    return text.replace("      image: { task: ship }\n", "      image: { task: ship }\n" + _COMMAND).replace(
        "  checked: {", "  rel: { kind: release }\n  checked: {")


@pytest.mark.parametrize("text, says", [
    (_with_command(_text()), r"'release each' declares `ci: platforms:`.*'release all' is a release aggregate.*one owner"),
    (_text(later="platforms: [linux-x64]"), r"more than one aggregate under `ci release` declares `ci: platforms:`"),
    (_text(cells="cells: [linux-x64]"), r"no aggregate under `ci release` declares `ci: platforms:`"),
    (_text(later="cells: [macos-x64]"), r"`ci: cells:` macos-x64, which 'release each' does not build"),
    (_text(later="cells: [amiga]"), r"`ci: cells:` amiga, which is no platform cell"),
    (_text(cells=_CELLS + ", cadence: manual"), r"`ci: cadence:` beside `ci: platforms:`"),
    (_text(cells=_CELLS + ", runner: github-ubuntu"), r"`ci: runner:` beside `ci: platforms:`"),
    (_text(later=_LATER + ", platforms: [linux-x64]"), r"`ci: platforms:` beside `ci: cells:`"),
    (_text().replace("depends_on: [build stage, release image]", "depends_on: [release each]"),
     r"'release each' declares `ci: platforms:`.*let the release's cells plan it"),
    (_text().replace("stage: { impl: \"simplon.test_impls:nullary\", help: \"Stage.\", unattended: true",
                     "stage: { impl: \"simplon.test_impls:nullary\", help: \"Stage.\", unattended: false"),
     r"'release later': 'build stage' cannot run in the release unattended"),
    (_text().replace("      image: { task: ship }\n", '      image: { task: "release:tag" }\n'),
     r"'release image' runs `release:tag`, which cannot run without `tag`.*started with no version"),
    (_text(tail='\nworkflows:\n  release: { exception: "ours" }\n'), r"kernel derives no release.yml and the key would shape"),
    (_text(tail="\nworkflows:\n  release: { exception: 'si#1: ours', on: { push: {} }, jobs: { own: { runs-on: x, steps: [{ run: x }] } } }\n"),
     r"declares `on:`.*a dispatch with the platforms"),
    (_text(tail="\nworkflows:\n  release: { concurrency: x }\n"), r"`concurrency:`.*one run per selection"),
    (_text(tail="\nworkflows:\n  release: { exception: 'si#1: ours', jobs: { cells: { runs-on: x, steps: [{ run: x }] } } }\n"),
     r"declares a job 'cells', the name of a job derived"),
    (_text().replace("[build make, test check, release dist, release asset]", "[release asset]").replace(
        "registry: ghcr.io/o, repository: dist, ", ""),
     r"'build stage' consumes 'dist', and no job in this workflow produces it")], ids=[
     "beside-a-release-command", "two-cells", "cells-of-nothing", "a-cell-not-built", "an-unknown-cell", "a-cadence",
     "a-runner", "both-keys", "the-cells-inside-a-later-job", "a-member-for-a-person", "a-member-that-needs-a-version",
     "declined", "a-trigger", "a-concurrency", "a-job-name", "nothing-made"])
def test_what_no_release_per_platform_can_mean_is_refused(text, says):
    with pytest.raises(ValueError, match=says):
        _files(text)


def test_a_matrix_of_the_products_own_is_no_cell_and_still_hands_nothing_over():
    """`cells:` takes files from the release's cells; a declared job's `strategy:` beside them stays refused."""
    text = _text(cells="platforms: [linux-x64]", later="cells: [linux-x64]").replace(
        "[build make, test check, release dist, release asset]", "[release asset]") + textwrap.dedent("""
        workflows:
          release:
            exception: "si#1: ours"
            jobs: { own: { runs-on: x, strategy: { matrix: { n: [1, 2] } }, steps: [{ command: "build make" }] } }
    """)
    with pytest.raises(ValueError, match=r"job 'own' produces, and 'own' runs once per matrix entry"):
        _files(text)


@pytest.mark.parametrize("place, says", [
    ("make: { task: make, produces: { dist: dist }, ci: { cells: [linux-x64] } }", r"'build make' declares `ci:` key cells"),
    ("bundle: { depends_on: [make], help: x, ci: { cells: [linux-x64] } }\n      make: { task: make, produces: { dist: dist } }",
     r"aggregate 'build bundle' declares `ci: cells:`")], ids=["a-leaf", "a-build-aggregate"])
def test_cells_belong_to_an_aggregate_of_the_release(place, says):
    with pytest.raises(ValueError, match=says):
        _files(_text().replace("make: { task: make, produces: { dist: dist } }", place))


# --- the website that includes what this release publishes (si#1223) ------------------------------------------------

_SITE = """
website: { image: "hugomods/hugo:exts-0.148.2", pages: push, by: "build site", include: { updates: dist } }
"""


def _with_site(text: str, publisher: str) -> str:
    return text.replace("tag_from: { file: build/dist/tags.env, key: TAG } }\n  checked", "tag: latest }\n  checked").replace(
        "consumes: { directory: dist, evidence: checked } }", "consumes: { directory: dist, evidence: checked }, with: { "
        "also: [latest], tag: x } }").replace("[build stage, release image]", publisher).replace(
        "  test:\n    commands:\n", '      site: { task: "docs:site" }\n  test:\n    commands:\n') + textwrap.dedent(_SITE)


def test_the_website_is_built_again_after_the_cells_that_published_what_it_includes():
    jobs = _release(_with_site(_text(), "[build stage, release image]"))["jobs"]

    assert jobs["refresh-pages"]["needs"] == "cells"
    assert jobs["refresh-pages"]["if"] == "${{ !inputs.dry_run }}"
    assert jobs["refresh-pages"]["permissions"] == {"actions": "write"}


def test_and_after_the_later_job_where_that_one_publishes_it():
    text = _with_site(_text(), "[release dist]").replace("test check, release dist, release asset]", "test check, release asset]")
    jobs = _release(text)["jobs"]

    assert jobs["refresh-pages"]["needs"] == ["cells", "release-later"]


def test_a_site_that_includes_nothing_of_this_release_is_left_alone():
    assert "refresh-pages" not in _release(_text())["jobs"]
