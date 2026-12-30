"""The website's `include:` follows the release (si#1298, si#1223, si#1320).

A site that includes an artifact a release publishes has three seams a green run did not show: the CI step that builds
the site was handed no token, nothing started pages.yml after the release, and the release's own `docs` job did not
wait for the job that publishes. Each is read off the rendered workflows here.

AAA; the name states the behaviour under test.
"""
import os
import subprocess
from pathlib import Path

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.model import workflowschema
from simplon.tasks import cipipeline, releasepipeline, workflowgen

UPDATESITE = "registry: ghcr.io/owner, repository: app-updatesite, tag: latest"

#: cleon's shape: `ci build` makes the update site, a test speaks for it, `release updatesite` publishes it outside the
#: release aggregate, and the website includes it under p2/.
PRODUCT = """
product: app
words: 2
artifacts:
  updatesite: { kind: directory, path: build/p2, media_type: application/zip, %s }
  u-check: { kind: test-result, path: build/test/u.json }
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-release: { kind: release }
commands:
  pack: { impl: "simplon.test_impls:nullary", help: pack, unattended: true, output: { out: { accepts: directory } } }
  probe: { impl: "simplon.test_impls:nullary", help: probe, unattended: true, input: { dir: { accepts: directory } }, output: { res: { accepts: test-result } } }
ci:
  build:
    tasks:
      p2: { command: pack, produces: { out: updatesite } }
      site: { command: "build:site" }
  test:
    tasks:
      p2: { command: probe, level: system, type: functional, consumes: { dir: updatesite }, produces: { res: u-check } }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      updatesite: { command: "release:artifact", consumes: { directory: updatesite, evidence: [u-check] }, with: { also: [latest] } }
      tag: { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
      all: { depends_on: [check, notes, tag], passes: [tag], produces: { release: app-release }, stop_on_failure: true, help: R }
website: { image: "hugomods/hugo:exts-0.148.2", pages: push, by: "build site", include: { p2: updatesite } }
""" % UPDATESITE
UNMOVED = PRODUCT.replace(", with: { also: [latest] } }", " }")
IN_THE_RELEASE_JOB = PRODUCT.replace("depends_on: [check, notes, tag]",
                                     "depends_on: [check, notes, build p2, test p2, release updatesite, tag]")
ON_RELEASE = "pages: release"


def _loaded(text: str):
    return manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml"), yaml.safe_load(text)


def _files(text: str) -> dict[str, dict]:
    loaded, data = _loaded(text)
    return {w.key: yaml.safe_load(workflowgen.render(w, manifest=loaded, product="app", source="app.yaml",
                                                     artifacts=artifactsection.declared(data)))
            for w in cipipeline.workflows(loaded, data, product="app") if w.generated}


def _notes(text: str) -> dict[str, str]:
    loaded, data = _loaded(text)
    release = next(w for w in cipipeline.workflows(loaded, data, product="app") if w.key == "release")
    return {job.name: " ".join(job.note.split()) for job in release.jobs}


def _step(job: dict, words: str) -> dict:
    (step,) = [step for step in job["steps"] if words in str(step.get("run", "")) and "app.sh" in step["run"]]
    return step


# --- si#1298: the token, and only where an include needs it ------------------------------------------------------

def test_ci_hands_the_site_step_the_token_and_the_job_packages_read_where_the_site_includes_a_package():
    ci = _files(PRODUCT)["ci"]["jobs"]["ci"]

    assert _step(ci, "build site")["env"] == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
    assert ci["permissions"] == {"contents": "read", "packages": "read"}
    assert "GITHUB_TOKEN" not in _step(ci, "build p2").get("env", {})


@pytest.mark.parametrize("text", [
    PRODUCT.replace(", include: { p2: updatesite }", ""),
    PRODUCT.replace("registry: ghcr.io/owner", "registry: registry.example.com/team"),
], ids=["no-include", "from-another-registry"])
def test_a_site_that_reads_no_github_package_is_built_without_a_token(text):
    files = _files(text)

    for job in (files["ci"]["jobs"]["ci"], files["pages"]["jobs"]["docs"]):
        assert "GITHUB_TOKEN" not in _step(job, "build site").get("env", {})
        assert "packages" not in job.get("permissions", {})


# --- si#1223: a release that publishes the include starts pages.yml ------------------------------------------------

def test_a_release_starts_pages_yml_after_the_job_that_publishes_the_include():
    files = _files(PRODUCT)

    job = files["release"]["jobs"][releasepipeline.REFRESH_JOB]
    assert job["needs"] == ["release", "updatesite"]
    assert job["permissions"] == {"actions": "write"}
    assert job["runs-on"] == "ubuntu-latest" and not any("uses" in step for step in job["steps"])
    (step,) = job["steps"]
    assert "gh workflow run pages.yml" in step["run"]
    assert step["env"] == {"GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
                           "RELEASE_DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}"}
    assert "workflow_dispatch" in files["pages"][True]


def test_it_is_skipped_on_a_rehearsal_and_on_an_older_line_and_the_run_says_the_latter():
    release = _files(PRODUCT)["release"]["jobs"]

    # one expression: `${{ a }} && b` would be a string, which is always true
    assert release[releasepipeline.REFRESH_JOB]["if"] == (
        "${{ !inputs.dry_run && needs.release.outputs.newest == 'true' }}")
    (decide,) = [step for step in release["release"]["steps"] if step.get("id") == releasepipeline.NEWEST_OUTPUT]
    said = decide["env"][releasepipeline.MOVERS_ENV]
    assert "`refresh-pages` is skipped (the website)" in said
    assert "'release updatesite' in `updatesite` sets no `also:` tag" in said
    assert _step(release["updatesite"], "release updatesite")["env"][releasepipeline.NEWEST_ENV] == (
        "${{ needs.release.outputs.newest }}")


def test_a_publish_inside_the_release_job_is_waited_for_there():
    jobs = _files(IN_THE_RELEASE_JOB)["release"]["jobs"]

    assert "updatesite" not in jobs and jobs[releasepipeline.REFRESH_JOB]["needs"] == "release"


@pytest.mark.parametrize("text", [
    PRODUCT.replace(", include: { p2: updatesite }", ""),
    PRODUCT.replace("pages: push", ON_RELEASE),
    PRODUCT.replace("include: { p2: updatesite }", "include: { p2: other }").replace(
        "artifacts:\n", "artifacts:\n  other: { kind: directory, registry: ghcr.io/owner, repository: else, tag: a }\n", 1),
], ids=["no-include", "pages-release", "an-include-the-release-does-not-publish"])
def test_a_release_with_nothing_to_refresh_gets_no_such_job(text):
    assert releasepipeline.REFRESH_JOB not in _files(text)["release"]["jobs"]


def test_a_publish_and_an_include_meet_at_the_package_and_not_at_the_entrys_name():
    text = PRODUCT.replace("include: { p2: updatesite }", "include: { p2: served }").replace(
        "artifacts:\n", "artifacts:\n  served: { kind: directory, %s }\n" % UPDATESITE, 1)

    assert "gh workflow run" in _files(text)["release"]["jobs"][releasepipeline.REFRESH_JOB]["steps"][0]["run"]


_DECLARED = """workflows:
  release:
    exception: "a test fixture"
    jobs:
      %s:
        runs-on: ubuntu-latest
        steps:
          - %s
"""


@pytest.mark.parametrize("step, dispatched", [
    ("{ command: release updatesite, params: { tag: next } }", False),
    ("command: release updatesite", True),
    ("run: ./app.sh release updatesite --tag latest", True),
], ids=["under-another-tag", "under-the-entrys-own-tag", "a-verbatim-run"])
def test_a_declared_job_that_publishes_the_include_is_waited_for_by_both(step, dispatched):
    declared = _DECLARED % ("ours", step)

    refresh = _files(UNMOVED + declared)["release"]["jobs"][releasepipeline.REFRESH_JOB]
    docs = _files(UNMOVED.replace("pages: push", ON_RELEASE) + declared)["release"]["jobs"]["docs"]

    assert refresh["needs"] == ["release", "ours"] and docs["needs"] == ["release", "ours"]
    assert ("gh workflow run" in refresh["steps"][0]["run"]) is dispatched


def test_a_declared_job_of_the_derived_jobs_name_is_refused():
    with pytest.raises(ValueError, match="declares a job 'refresh-pages', the name of the derived job that starts"):
        _files(PRODUCT + _DECLARED % ("refresh-pages", 'run: "true"'))


def test_a_publishing_command_of_the_derived_jobs_name_is_refused():
    with pytest.raises(ValueError, match="'refresh-pages' is the derived job that starts pages.yml"):
        _files(PRODUCT.replace("      updatesite: { command", "      refresh-pages: { command"))


def test_the_job_is_built_for_a_workflow_with_no_release_job_no_version_and_no_newest_gate():
    """A release of platform cells (si#1286) hangs it behind whichever job publishes, under a condition of its own."""
    # arrange
    loaded, data = _loaded(PRODUCT)
    publish = workflowschema.Step(task=loaded.tasks["release"]["updatesite"], command_words="release updatesite")
    cells = workflowschema.Job(key="cells", step=(publish,), runner=workflowschema.Runner(
        kind=workflowschema.RUNNER_KINDS["github-ubuntu"], labels=("ubuntu-latest",)))

    # act
    publishers = releasepipeline.include_publishers(loaded, data, None, (cells,))
    (job,) = releasepipeline.refresh_job(data, publishers, (cells,))

    # assert
    assert [(each.job, each.moved) for each in publishers] == [("cells", ("updatesite",))]
    assert [need.key for need in job.needs] == ["cells"] and job.condition == "" and job.env == ()
    assert "RELEASE_VERSION" not in str(releasepipeline._refresh_step()) and [
        step.kernel_step for step in job.step] == [releasepipeline.REFRESH_DISPATCH]


def _run(step: dict, tmp_path: Path, gh: str) -> tuple[subprocess.CompletedProcess, str]:
    """The step's script as the runner runs it, with a stand-in for `gh` alone."""
    (tmp_path / "gh").write_text(f"#!/bin/sh\necho \"gh $*\"\n{gh}\n", encoding="utf-8")
    (tmp_path / "gh").chmod(0o755)
    summary = tmp_path / "summary"
    summary.touch()
    literal = {name: "main" if "${{" in str(value) else str(value) for name, value in step["env"].items()}
    done = subprocess.run(["bash", "-e", "-c", step["run"]], capture_output=True, text=True, timeout=30, env={
        **os.environ, **literal, "PATH": f"{tmp_path}:{os.environ['PATH']}", "GITHUB_REPOSITORY": "o/app",
        "GITHUB_STEP_SUMMARY": str(summary)})
    return done, summary.read_text(encoding="utf-8")


def test_the_dispatch_goes_to_the_default_branch_and_a_failed_one_is_red_with_the_way_out(tmp_path):
    (step,) = _files(PRODUCT)["release"]["jobs"][releasepipeline.REFRESH_JOB]["steps"]

    good, summary = _run(step, tmp_path, "exit 0")
    bad, unsaid = _run(step, tmp_path, "exit 1")

    assert good.returncode == 0 and "gh workflow run pages.yml --repo o/app --ref main" in good.stdout
    assert "pages.yml started on `main`" in summary
    assert bad.returncode == 1 and "Run: gh workflow run pages.yml --ref main" in bad.stdout and unsaid == summary


def test_a_release_that_leaves_the_included_tag_where_it_is_says_so_and_starts_nothing(tmp_path):
    jobs = _files(UNMOVED)["release"]["jobs"]
    (step,) = jobs[releasepipeline.REFRESH_JOB]["steps"]

    done, summary = _run(step, tmp_path, "exit 0")

    assert done.returncode == 0, done.stderr
    # a publish under its version alone moves no pointer, so it is handed no decision
    assert releasepipeline.NEWEST_ENV not in _step(jobs["updatesite"], "release updatesite")["env"]
    assert "gh workflow" not in done.stdout
    for said in (done.stdout, summary):
        assert "updatesite (ghcr.io/owner/app-updatesite:latest)" in said and "also: [<tag>]" in said
    assert "::warning::" in done.stdout


# --- si#1320: release.yml's own docs job waits for the publish -----------------------------------------------------

def test_the_docs_job_of_a_release_waits_for_the_job_that_publishes_the_include():
    text = PRODUCT.replace("pages: push", ON_RELEASE)

    assert _files(text)["release"]["jobs"]["docs"]["needs"] == ["release", "updatesite"]
    note = _notes(text)["docs"]
    assert "It waits for `updatesite` too, for what `website: include:` fetches (si#1320)" in note
    assert "waits for `release` alone" not in note


def test_a_docs_job_that_fetches_a_tag_the_release_leaves_where_it_is_says_so_before_the_upload(tmp_path):
    text = UNMOVED.replace("pages: push", ON_RELEASE)
    steps = _files(text)["release"]["jobs"]["docs"]["steps"]
    (step,) = [step for step in steps if "leaves unchanged" in step.get("name", "")]

    done, summary = _run(step, tmp_path, "exit 0")

    assert done.returncode == 0 and "::warning::" in done.stdout, done.stderr
    for said in (done.stdout, summary):
        assert "updatesite (ghcr.io/owner/app-updatesite:latest)" in said and "also: [<tag>]" in said
        assert "The site is built with what that tag names already" in said and "pages.yml" not in said
    # nothing is published on a rehearsal, and the upload stays last (si#851)
    assert step["if"] == "${{ !inputs.dry_run && steps.newest.outputs.newest == 'true' }}" and "upload-pages-artifact" in steps[-1]["uses"]
    note = _notes(text)["docs"]
    assert "does not move the tag of updatesite (ghcr.io/owner/app-updatesite:latest)" in note
    assert "never built with" not in note


def test_a_docs_job_whose_include_moves_with_the_release_gives_no_such_warning():
    text = PRODUCT.replace("pages: push", ON_RELEASE)

    assert "leaves unchanged" not in str(_files(text)["release"]["jobs"]["docs"])
    assert "so the site is never built with what the release before this one published." in _notes(text)["docs"]


def test_a_publish_the_site_does_not_include_cannot_hold_the_site():
    text = PRODUCT.replace("pages: push", ON_RELEASE).replace(", include: { p2: updatesite }", "")

    assert _files(text)["release"]["jobs"]["docs"]["needs"] == "release"
    assert "waits for `release` alone" in _notes(text)["docs"]
