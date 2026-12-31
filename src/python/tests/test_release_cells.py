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

from simplon.adapters import modelstart
from simplon.manifest import artifactsection, catalogue
from simplon.manifest import load as manifest
from simplon.tasks import cipipeline, workflowgen

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

_RELEASE = ".github/workflows/release.yml"

#: asbundle-shaped: every cell builds, checks and publishes a bundle, and one image is made from the two Linux cells'.
_TEXT = """
words: 2
commands:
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
    tasks:
      make: { command: make, produces: { dist: dist } }
      stage: { command: stage, consumes: { dist: dist }, ci: { skip: "it takes what the release's cells hand over" } }
  test:
    tasks:
      check: { command: check, level: system, type: functional, consumes: { dist: dist }, produces: { result: checked } }
  release:
    tasks:
      dist: { command: "release:artifact", consumes: { directory: dist, evidence: checked } }
      asset: { command: "release:asset", with: { name: dist } }
      image: { command: ship }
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


def _files(text: str, start_image: str | None = None) -> dict[str, dict]:
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    data = yaml.safe_load(text)
    return {workflow.path: yaml.safe_load(workflowgen.render(workflow, manifest=loaded, product="demo", source="demo.yaml",
                                                             artifacts=artifactsection.declared(data)))
            for workflow in cipipeline.workflows(loaded, data, product="demo", start_image=start_image)}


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


def test_cells_whose_rows_the_plan_chooses_take_the_manifest_of_a_firn_model_too():
    """si#1458: the rows are an expression, so what the matrix can hold is read from the entry's `platforms:`."""
    # act
    jobs = _files(_text(), "ghcr.io/o/firn:v1")[_RELEASE]["jobs"]
    linux_only = _files(_text("platforms: [linux-x64, linux-arm64], timeout_minutes: 45"), "ghcr.io/o/firn:v1")[_RELEASE]["jobs"]

    # assert
    assert jobs["cells"]["needs"] == ["plan", "delivery-model"]
    assert json.loads(jobs["cells"]["env"][modelstart.RESULT_ENV])["job"] == "delivery-model"
    assert "delivery-model" not in linux_only


def test_a_publishing_member_is_skipped_on_a_dry_run_and_nothing_else_is():
    cells = _release(_text())["jobs"]["cells"]

    assert _step(cells, "release dist")["if"] == _step(cells, "release asset")["if"] == "${{ !inputs.dry_run }}"
    assert "if" not in _step(cells, "build make") and "if" not in _step(cells, "test check")


def test_the_cells_token_is_the_entrys_raised_to_what_the_tasks_need_and_the_plans_only_reads():
    plain, declared = _release(_text())["jobs"], _release(_text(tail=_SCOPES))["jobs"]
    without = _release(_text(tail=_SCOPES).replace("[build stage, release image]", "[build stage]"))["jobs"]

    assert plain["cells"]["permissions"] == {"contents": "write", "packages": "write"}
    assert plain["release-later"]["permissions"] == {"contents": "read"}
    # its member `ship` is the product's own and holds the token; without one the entry's writes stay away
    assert declared["release-later"]["permissions"] == {"contents": "write", "packages": "write"}
    assert without["release-later"]["permissions"] == {"contents": "read", "packages": "read"}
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
    text = _text().replace("      check: { command: check, level: system, type: functional,", '      night: { help: "N.", depends_on: [test unit], ci: { '
                           'cadence: nightly } }\n      unit: { command: stage, level: unit, type: functional, unattended: true }\n      check: { command: check, level: system, type: functional,')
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
        "image: { command: ship }", 'image: { command: "census", token: app, unattended: true, '
                                 'env: { pass: [FEED_KEY] }, with: { owner: o, output: census.json } }').replace(
        "commands:\n", 'commands:\n  census: { impl: "simplon.tasks.workflowscensus:census", help: "Measure.", publishes: false }\n')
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


def _plan(tmp_path, asked: str, runs: "list[dict] | None" = None, dry_run: str = "true", text: str = ""):
    """The script's exit code, what it said, its outputs and its summary, with `runs` as GitHub's answer (None: none)."""
    if shutil.which("jq") is None:
        pytest.skip("jq is not installed here; GitHub's runners carry it")
    step = _release(text or _text())["jobs"]["plan"]["steps"][-1]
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
        "LATER": step["env"]["LATER"], "REFRESH": step["env"]["REFRESH"], "ASKED": asked, "DRY_RUN": dry_run, "GH_TOKEN": "x"})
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

    assert "website" not in summary
    assert "Dry run" not in summary and "**release later**: runs after linux-x64, linux-arm64" in summary


def test_the_cells_and_the_job_after_them_get_the_reads_their_own_commands_name():
    """si#1451: `make` in each cell, `stage` in the job after them."""
    text = _text().replace("unattended: true, output: { dist: {", "unattended: true, token: github, publishes: false, token_reads: [checks], output: { dist: {", 1)
    text = text.replace('help: "Stage.", unattended: true', 'help: "Stage.", unattended: true, token: github, publishes: false, token_reads: [issues]')
    jobs, before = _release(text)["jobs"], _release(_text())["jobs"]
    for key, scope in (("each", "checks"), ("later", "issues")):
        (name,) = [each for each in jobs if (jobs[each].get("permissions") or {}).get(scope) == "read"]
        assert {k: v for k, v in jobs[name]["permissions"].items() if k != scope} == before[name]["permissions"]


# --- what is refused ------------------------------------------------------------------------------------------------

_COMMAND = '      verify: { command: "release:check" }\n      cut: { command: "release:tag" }\n      all: { help: "All.", depends_on: [verify, cut], passes: [tag], stop_on_failure: true, produces: { release: rel } }\n'


def _with_command(text: str) -> str:
    return text.replace("      image: { command: ship }\n", "      image: { command: ship }\n" + _COMMAND).replace(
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
    (_text().replace("      image: { command: ship }\n", '      image: { command: "release:tag" }\n'),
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
    ("make: { command: make, produces: { dist: dist }, ci: { cells: [linux-x64] } }", r"'build make' declares `ci:` key cells"),
    ("bundle: { depends_on: [make], help: x, ci: { cells: [linux-x64] } }\n      make: { command: make, produces: { dist: dist } }",
     r"aggregate 'build bundle' declares `ci: cells:`")], ids=["a-leaf", "a-build-aggregate"])
def test_cells_belong_to_an_aggregate_of_the_release(place, says):
    with pytest.raises(ValueError, match=says):
        _files(_text().replace("make: { command: make, produces: { dist: dist } }", place))


# --- the website that includes what this release publishes (si#1223) ------------------------------------------------

_SITE = """
website: { image: "hugomods/hugo:exts-0.148.2", pages: push, by: "build site", include: { updates: dist } }
"""


def _with_site(text: str, publisher: str) -> str:
    return text.replace("tag_from: { file: build/dist/tags.env, key: TAG } }\n  checked", "tag: latest }\n  checked").replace(
        "consumes: { directory: dist, evidence: checked } }", "consumes: { directory: dist, evidence: checked }, with: { "
        "also: [latest], tag: x } }").replace("[build stage, release image]", publisher).replace(
        "  test:\n    tasks:\n", '      site: { command: "build:site" }\n  test:\n    tasks:\n') + textwrap.dedent(_SITE)


def test_the_website_is_built_again_after_the_cells_that_published_what_it_includes():
    jobs = _release(_with_site(_text(), "[build stage, release image]"))["jobs"]

    assert jobs["refresh-pages"]["needs"] == "cells"
    assert jobs["refresh-pages"]["if"] == "${{ !inputs.dry_run }}"
    assert jobs["refresh-pages"]["permissions"] == {"actions": "write"}


def test_a_constant_tag_a_cell_publishes_is_the_one_the_site_fetches_and_is_moved():
    """The entry's own `tag:` is what a cell publishes under: this release hands it no version."""
    text = _with_site(_text(), "[build stage, release image]").replace(", with: { also: [latest], tag: x } }", " }")
    (step,) = _release(text)["jobs"]["refresh-pages"]["steps"]

    assert step["name"].startswith("Start pages.yml")


def test_and_after_the_later_job_where_that_one_publishes_it():
    text = _with_site(_text(later="cells: [linux-x64]"), "[release dist]").replace("test check, release dist, release asset]", "test check, release asset]")
    jobs = _release(text)["jobs"]

    assert jobs["refresh-pages"]["needs"] == ["cells", "release-later"]


def test_a_site_that_includes_nothing_of_this_release_is_left_alone():
    assert "refresh-pages" not in _release(_text())["jobs"]


def test_the_summary_says_when_the_website_is_not_built_again_because_a_cell_was_left_out(tmp_path):
    text = _with_site(_text(later="cells: [linux-x64]"), "[release dist]").replace(
        "test check, release dist, release asset]", "test check, release asset]")
    (tmp_path / "one").mkdir(), (tmp_path / "two").mkdir()

    _, _, _, left = _plan(tmp_path / "one", "windows-x64", text=text)
    _, _, _, whole = _plan(tmp_path / "two", "all", text=text)

    assert "**website**: not built again after this run, because release later is skipped" in left
    assert "start pages.yml" in left and "website" not in whole


# --- what a member asks for that the job would fold (si#1319) ------------------------------------------------------

_AXES = {"platforms": "[linux-x64, macos-arm64], cadence: manual", "python": '["3.12", "3.13"]', "routes": "[venv, container]"}


@pytest.mark.parametrize("aggregate", [False, True], ids=["a-leaf", "an-aggregate"])
@pytest.mark.parametrize("axis", sorted(_AXES))
@pytest.mark.parametrize("place", ["each", "later"])
def test_a_member_with_an_axis_of_its_own_is_refused_and_not_run_once(place, axis, aggregate):
    keys = f"ci: {{ {axis}: {_AXES[axis]} }}"
    member = (f"      probe: {{ help: P., depends_on: [one], {keys} }}\n      one: {{ command: plain, level: system, type: functional }}\n" if aggregate else
              f"      probe: {{ command: plain, level: system, type: functional, {keys} }}\n")
    text = _text().replace("  test:\n    tasks:\n", "  test:\n    tasks:\n" + member).replace(
        "\ncommands:\n", '\ncommands:\n  plain: { impl: "simplon.test_impls:nullary", help: "P.", unattended: true }\n')
    first = "depends_on: [build make," if place == "each" else "depends_on: [build stage,"
    text = text.replace(first, first + " test probe,")

    with pytest.raises(ValueError, match=f"'release {place}': 'test probe' declares `ci: {axis}:`.*would run once"):
        _files(text)


@pytest.mark.parametrize("place", ["each", "later"])
def test_a_member_with_a_machine_of_its_own_is_refused(place):
    text = _text().replace("  test:\n    tasks:\n", "  test:\n    tasks:\n      probe: { help: P., depends_on: [check], "
                           "ci: { cadence: manual, runner: github-macos-arm64 } }\n")
    text = (text.replace("[build make, test check,", "[build make, test probe,") if place == "each" else
            text.replace("[build stage, release image]", "[build make, test probe, release image]"))

    with pytest.raises(ValueError, match=f"'release {place}': 'test probe' declares `ci: runner: github-macos-arm64`"):
        _files(text)


# --- what a dry run may run ---------------------------------------------------------------------------------------

_FETCH = '\ncommands:\n  fetch: { impl: "simplon.test_impls:nullary", help: "F.", unattended: true%s }\n'


def _fetching(task: str, command: str = "{ command: fetch }") -> str:
    return _text().replace("\ncommands:\n", "\ncommands:\n" if "toolchain:run" in command else _FETCH % task).replace(
        "    tasks:\n      make:", f"    tasks:\n      fetch: {command}\n      make:").replace(
        "depends_on: [build make,", "depends_on: [build fetch, build make,")


@pytest.mark.parametrize("task, command, handed", [
    (", token: github", "{ command: fetch }", "`token: github`"),
    ("", "{ command: fetch, env: { pass: [KEY] } }", r"`env: pass:` \(KEY\)"),
    ("", '{ command: "toolchain:run", env: { pass: [KEY] } }', r"`env: pass:` \(KEY\)")], ids=["token", "secret", "own-line"])
def test_a_products_command_with_a_token_says_whether_it_publishes(task, command, handed):
    with pytest.raises(ValueError, match=rf"'build fetch' runs `[a-z:]*`, which is handed {handed} and does not say"):
        _files(_fetching(task, command))


def test_said_not_to_publish_it_runs_on_a_dry_run_and_said_to_publish_it_is_skipped():
    reads = _release(_fetching(", token: github, publishes: false"))["jobs"]["cells"]
    pushes = _release(_fetching(", token: github, publishes: true"))["jobs"]["cells"]

    line = _release(_fetching("", '{ command: "toolchain:run", publishes: false, env: { pass: [KEY] }, produces: { out: got } }')
                    .replace("\nartifacts:\n", "\nartifacts:\n  got: { kind: file, path: build/got }\n"))["jobs"]["cells"]

    assert "if" not in _step(reads, "build fetch") and "if" not in _step(line, "build fetch")
    assert _step(pushes, "build fetch")["if"] == "${{ !inputs.dry_run }}"


_ATTESTS = """
workflows:
  release:
    permissions: { contents: read, id-token: write, attestations: write }
"""


@pytest.mark.parametrize("task, command, arrives", [
    (", publishes: true", "{ command: fetch }", True),
    (", publishes: false", "{ command: fetch, env: { pass: [KEY] } }", True),
    (", token: github, publishes: false", "{ command: fetch }", True),
    (", publishes: false", "{ command: fetch }", False), ("", "{ command: fetch }", False)],
    ids=["it-publishes", "it-is-handed-a-secret", "it-is-handed-the-token", "it-says-it-does-not", "it-says-nothing"])
def test_the_entrys_writes_reach_a_job_whose_own_command_may_need_them(task, command, arrives):
    """A command that signs keyless declares no `token:`: the runner hands `id-token: write` to every step of the job."""
    text = (_fetching(task, command) + _ATTESTS).replace("depends_on: [build stage, release image]", "depends_on: [build stage]")
    jobs = _release(text)["jobs"]
    whole = {"id-token": "write", "attestations": "write"}

    assert whole.items() <= jobs["cells"]["permissions"].items() if arrives else "id-token" not in jobs["cells"]["permissions"]
    assert jobs["cells"]["permissions"].get("attestations") == ("write" if arrives else "read")
    assert "id-token" not in jobs["release-later"]["permissions"] and "id-token" not in jobs["plan"]["permissions"]


def test_without_a_token_or_a_secret_nothing_has_to_be_said():
    assert "if" not in _step(_release(_fetching(""))["jobs"]["cells"], "build fetch")


# --- the job's title, and "newest" ---------------------------------------------------------------------------------

def test_github_titles_a_cells_job_with_the_cell_and_not_the_whole_row():
    jobs = _release(_text())["jobs"]

    assert jobs["cells"]["name"] == "cells (${{ matrix.cell }})"
    assert "name" not in jobs["release-later"]


def test_no_job_here_is_handed_a_newest_so_a_task_that_moves_a_pointer_asks_origin():
    """si#1322: "newest" is an answer of the `release` job, and there is none here. `release:artifact` asks by itself."""
    text = _with_site(_text(), "[build stage, release image]")
    jobs = _release(text)["jobs"]

    assert "release dist" in str(jobs["cells"]) and "also" in text
    assert "RELEASE_NEWEST" not in str(jobs) and "outputs.newest" not in str(jobs)
    assert not [name for name, job in jobs.items() if "newest" in job.get("outputs", {})]


# --- the tag, before the real run ---------------------------------------------------------------------------------

def test_a_dry_run_reads_the_tag_where_the_publishing_step_would_have():
    cells = _release(_text())["jobs"]["cells"]
    steps = [step.get("name") or step.get("run", "") for step in cells["steps"]]
    (asked,) = [step for step in cells["steps"] if step.get("name") == "Read the tag release asset would publish under"]

    assert asked["if"] == "${{ inputs.dry_run }}" and asked["shell"] == "bash"
    assert asked["env"] == {"WHERE": "assets.dist", "FILE": "build/dist/tags.env", "KEY": "TAG"}
    assert steps[steps.index(asked["name"]) + 1].endswith("release asset")


@pytest.mark.parametrize("text", [
    None, "TAG=v1\n", "TAG = v1 \r\nX=2\n", "TAG=v1\u00a0\n", "TAG=\u00a0v1\n", "TAG=v\u00fc\n", "TAG=v1\u2028X=2\n",
    b"TAG=v\xff\n", b"OTHER=\xff\nTAG=v1\n", b"T\xffG=v1\n", "TAG=v1\x0bX=2\n", "TAG=v1\rX=2\n", "TAG=v1\x7f\n", "TAG=v1+b/~!@\n",
    "\ufeffTAG=v1\n", "TAG=v1\n".encode("utf-16"), "OTHER=1\nTAG\n", "TAG=\n", "TAG=1\nTAG=2\n", "TAG=1\nTAG=\n", 'TAG="v1"\n',
    "TAG=v1 # x\n", "TAG='v1'\n", "MYTAG=1\nTAG.X=2\n", "TAG=a=b\n", "export TAG=1\n", "TAG=v1"])
def test_the_dry_runs_question_and_the_real_runs_answer_agree(tmp_path, text):
    (tmp_path / "build/dist").mkdir(parents=True)
    if text is not None:
        (tmp_path / "build/dist/tags.env").write_bytes(text if isinstance(text, bytes) else text.encode())
    (asked,) = [step for step in _release(_text())["jobs"]["cells"]["steps"]
                if step.get("name") == "Read the tag release asset would publish under"]

    done = subprocess.run(["bash", "-eo", "pipefail", "-c", asked["run"]], cwd=tmp_path, capture_output=True, text=True,
                          errors="replace", env={**os.environ, **asked["env"]})
    try:
        real = artifactsection.read_tag(artifactsection.TagFrom("build/dist/tags.env", "TAG", "assets.dist"), tmp_path)
    except ValueError:
        real = None

    assert (done.returncode == 0) == (real is not None), done.stdout + done.stderr
    assert real is None or f"the tag is {real}," in done.stdout
    assert ("more than once" in done.stdout) == (isinstance(text, str) and text.count("TAG=") == 2)
    assert real is not None or "assets.dist: tag_from: reads TAG from build/dist/tags.env, and" in done.stdout


@pytest.mark.parametrize("entry, says", [
    ("tag: v1, tag_from: { file: build/dist/tags.env, key: TAG }", "'assets.dist' declares `tag:` and `tag_from:`"),
    ("tag_from: { file: ../tags.env, key: TAG }", "tag_from.file"),
    ("tag_from: { file: x, key: TAG, kee: y }", "is exactly { file: "),
    ("tag_form: { file: x, key: TAG }", "publishes `assets.dist`, which declares neither `tag:` nor `tag_from:`")])
@pytest.mark.parametrize("section", ["assets", "artifacts"])
def test_a_wrong_tag_from_is_refused_at_generation(section, entry, says):
    head, tail = _text().split("assets:\n", 1)
    old = "tag_from: { file: build/dist/tags.env, key: TAG }"
    text = (head + "assets:\n" + tail.replace(old, entry) if section == "assets" else
            head.replace(old, entry.replace(entry, "") if "tag_form" in entry else entry) + "assets:\n" + tail)

    with pytest.raises(ValueError, match=says.replace("assets.", section + ".")):
        _files(text)


# --- what a later job is ------------------------------------------------------------------------------------------

def test_a_later_jobs_own_machine_emulators_time_limit_and_environment_are_its_job():
    later = _release(_text(later=_LATER + ", emulates: [linux/arm64], runner: { kind: self-hosted-debian, labels: [self-hosted, big] }, env: { HOW: later }"
                           ))["jobs"]["release-later"]
    plain = _release(_text())["jobs"]["release-later"]

    assert later["timeout-minutes"] == 30 and later["env"]["HOW"] == "later"
    assert later["runs-on"] == ["self-hosted", "big"] and plain["runs-on"] == "ubuntu-latest"
    (emulation,) = [step for step in later["steps"] if "setup-qemu" in step.get("uses", "")]
    assert emulation["with"]["platforms"] == "linux/arm64"
    assert not any("setup-qemu" in step.get("uses", "") for step in plain["steps"])


def test_the_cells_own_environment_is_theirs_and_each_checks_its_architecture_before_the_launcher():
    cells = _release(_text(cells=_CELLS + ", env: { HOW: cells }"))["jobs"]["cells"]
    names = [step.get("name", "") for step in cells["steps"]]

    assert cells["env"]["HOW"] == "cells"
    (arch,) = [step for step in cells["steps"] if "EXPECTED_ARCH" in step.get("env", {})]
    assert arch["env"] == {"EXPECTED_ARCH": "${{ matrix.arch }}", "CELL": "${{ matrix.cell }}"}
    assert names.index(arch["name"]) < names.index("Provision the launcher before any step holds a token")


def test_one_release_runs_at_a_time_whatever_it_selects():
    assert _release(_text())["concurrency"] == {"group": "${{ github.workflow }}", "cancel-in-progress": False}


def test_a_kernel_task_is_not_handed_one_artifact_from_several_cells():
    text = _text().replace("[build stage, release image]", "[release dist]")

    with pytest.raises(ValueError, match="'release dist' runs `release:artifact` on 'dist', and takes it from several cells"):
        _files(text)
    assert "release-later" in _release(text.replace("cells: [linux-x64, linux-arm64]", "cells: [linux-x64]"))["jobs"]
