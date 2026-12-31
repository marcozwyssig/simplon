"""si#916 slice 2 (Marco, 2026-12-08): the PyPI release, the formula after it, and what a promotion job does beyond
running its one command.

- `release:pypi` is a promotion like any other, and its job adds the pypa upload as a kernel step on a real run, in
  the GitHub environment `pypi`, with `id-token: write` from the catalogue (decision 1). The record it writes leaves
  the job only after that upload (`workflowgen.Step.holds_handoff`).
- A producer that consumes a promotion's output runs in the job of the promotion that consumes it, before its step
  (decision 2), with the parameters a rehearsal and a real run bind differently (decision 3, `BRANCHED`).
- `docs` waits for the jobs that write a `published` artefact, or publish what it reads (si#1458), and for no other promotion (decision 6, and si#638).
- Rule 6 asks no test result that can be written only after the release published (`ports._downstream`), and still
  refuses a release with no test before it - the wheel's is `test:wheel`.

AAA throughout.
"""
import pytest
import yaml

import ownmanifest
from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.model import artifactschema
from simplon.tasks import cipipeline, releasepipeline, workflowgen

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

_PRODUCT = """
product: app
words: 2
artifacts:
  dist: { kind: directory, path: dist }
  wheel-check: { kind: test-result, path: build/test/wheel.json }
  pypi-out: { kind: published, path: build/release/pypi.json }
  formula: { kind: homebrew-formula, path: build/homebrew/app.rb }
  formula-check: { kind: test-result, path: build/test/formula.json }
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-release: { kind: release }
commands:
  pack: { impl: "simplon.test_impls:nullary", help: pack, unattended: true, output: { out: { accepts: directory } } }
ci:
  build:
    tasks:
      wheel: { command: pack, produces: { out: dist } }
      formula: { command: "build:homebrew-formula", consumes: { wheel: dist, published: pypi-out },
                 produces: { formula: formula }, ci: { skip: "after PyPI" } }
  test:
    tasks:
      wheel: { command: "test:wheel", level: system, consumes: { wheel: dist }, produces: { test-result: wheel-check },
               with: { argv: "app --help" } }
      formula: { command: "test:homebrew-formula", level: system, consumes: { formula: formula, wheel: dist },
                 produces: { test-result: formula-check }, ci: { skip: "after PyPI" } }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      tag: { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
      pypi: { command: "release:pypi", consumes: { wheel: dist, evidence: [wheel-check] }, produces: { published: pypi-out } }
      tap: { command: "release:homebrew-tap", consumes: { formula: formula, evidence: [formula-check] },
             with: { repository: owner/homebrew-tap } }
      all: { depends_on: [check, notes, tag], passes: [tag], produces: { release: app-release },
             stop_on_failure: true, help: 'The release.' }
"""


def _load(text: str):
    return manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


def _jobs(text: str = _PRODUCT) -> dict:
    loaded = _load(text)
    data = yaml.safe_load(text)
    entry = {w.key: w for w in cipipeline.workflows(loaded, data, product="app")}["release"]
    return yaml.safe_load(workflowgen.render(entry, manifest=loaded, product="app", source="app.yaml",
                                             artifacts=artifactsection.declared(data)))["jobs"]


def _runs(job: dict, words: str) -> list[dict]:
    return [step for step in job["steps"] if f"app.sh {words}" in str(step.get("run", ""))]


# --- decision 1: the PyPI upload ---------------------------------------------------------------------------------


def test_the_catalogue_gives_release_pypi_the_oidc_scope():
    # act / assert
    assert artifactschema.PERMISSIONS["release:pypi"] == {"id-token": "write"}


def test_the_pypi_job_runs_in_the_pypi_environment_with_the_oidc_scope():
    # act
    job = _jobs()["pypi"]

    # assert
    assert job["environment"] == releasepipeline.PYPI_ENVIRONMENT == "pypi"
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert job["needs"] == ["release", "artifacts"]   # si#1170: `release` hands on the commit


def test_the_pypi_job_uploads_with_the_pypa_action_after_the_check_on_a_real_run_only():
    # act
    steps = _jobs()["pypi"]["steps"]
    upload = next(at for at, step in enumerate(steps) if step.get("uses") == releasepipeline.PYPI_PUBLISH_ACTION)
    real = next(at for at, step in enumerate(steps)
                if step.get("run", "").endswith('release pypi --tag "$RELEASE_VERSION"'))

    # assert
    assert real < upload
    assert steps[upload]["if"] == "${{ !inputs.dry_run }}"
    assert steps[upload]["with"] == {"packages-dir": "dist", "skip-existing": True}


def test_the_pypi_record_leaves_the_job_only_after_the_upload():
    # act
    steps = _jobs()["pypi"]["steps"]
    upload = next(at for at, step in enumerate(steps) if step.get("uses") == releasepipeline.PYPI_PUBLISH_ACTION)
    handed = next(at for at, step in enumerate(steps) if "simplon-handoff-pypi-out" in str(step.get("run", ""))
                  or "app-handoff-pypi-out" in str(step.get("run", "")))

    # assert: a failed upload stops the job before the record is uploaded for the jobs after it
    assert upload < handed


def test_the_pypi_rehearsal_checks_and_records_with_dry_run():
    # act
    runs = _runs(_jobs()["pypi"], "release pypi")

    # assert
    assert [step["if"] for step in runs] == ["${{ inputs.dry_run }}", "${{ !inputs.dry_run }}"]
    assert runs[0]["run"].endswith("--dry-run")


def test_the_wheels_test_runs_on_the_tag_and_its_record_reaches_the_pypi_job():
    # act
    jobs = _jobs()

    # assert
    assert _runs(jobs["artifacts"], "test wheel")
    assert any("handoff-wheel-check" in str(step.get("env", "")) for step in jobs["pypi"]["steps"])


# --- decisions 2 and 3: producers after a promotion, bound per branch ---------------------------------------------


def test_a_producer_of_a_promotions_output_runs_in_the_consuming_promotions_job_before_it():
    # act
    jobs = _jobs()
    tap = jobs["tap"]["steps"]
    at = {words: next(i for i, step in enumerate(tap) if f"app.sh {words}" in str(step.get("run", "")))
          for words in ("build formula", "test formula", "release tap")}

    # assert
    assert at["build formula"] < at["test formula"] < at["release tap"]
    assert not _runs(jobs["artifacts"], "build formula") and not _runs(jobs["artifacts"], "test formula")
    assert jobs["tap"]["needs"] == ["release", "artifacts", "pypi"]


def test_the_kernel_binds_source_and_online_per_branch():
    # act
    tap = _jobs()["tap"]

    # assert
    built = _runs(tap, "build formula")
    tested = _runs(tap, "test formula")
    assert [(step["if"], step["run"].split("build formula ")[1]) for step in built] == [
        ("${{ inputs.dry_run }}", "--source local"), ("${{ !inputs.dry_run }}", "--source pypi")]
    assert [(step["if"], step["run"].split("test formula ")[1]) for step in tested] == [
        ("${{ inputs.dry_run }}", "--online false"), ("${{ !inputs.dry_run }}", "--online true")]


def test_every_branched_parameter_is_one_its_task_takes():
    # act
    takes = {task: {port_or_param for port_or_param in releasepipeline.BRANCHED[task]}
             for task in releasepipeline.BRANCHED}

    # assert: a table entry naming a parameter the catalogue does not declare would bind nothing
    catalogue = catalogue_mod.load()
    for task, names in takes.items():
        declared = set(catalogue.commands[task]["params"])
        assert names <= declared, (task, names - declared)


def test_a_producer_after_a_promotion_that_needs_a_person_is_refused():
    # arrange
    text = _PRODUCT.replace('ci: { skip: "after PyPI" } }\n  test:',
                            'ci: { skip: "after PyPI" }, unattended: false }\n  test:', 1)
    assert text != _PRODUCT

    # act / assert
    with pytest.raises(ValueError, match="runs in that job before it .si#916., and it declares `unattended: false`"):
        _jobs(text)


# --- decision 6: the website waits for `published` --------------------------------------------------------------


def _simplons_release() -> dict:
    """simplon's release.yml rendered from the model now, not read from the committed file, so a change to the
    derivation shows here (the committed file is held equal by `support github workflows --check`)."""
    loaded = ownmanifest.loaded()
    data = ownmanifest.document()
    entry = {w.key: w for w in cipipeline.workflows(loaded, data, product="simplon",
                                                    start_image=ownmanifest.START_IMAGE)}["release"]
    return yaml.safe_load(workflowgen.render(entry, manifest=loaded, product="simplon", source=ownmanifest.PATH.name,
                                             artifacts=artifactsection.declared(data)))["jobs"]


def test_simplons_docs_job_waits_for_pypi_and_the_image_its_installer_names_and_for_no_other_promotion():
    # act
    jobs = _simplons_release()

    # assert: si#638 - a red pin or tap does not skip the site. si#1458: a red image push does, and `artifacts` hands it the wheel and the digest
    assert jobs["docs"]["needs"] == ["release", "pypi", "push-image", "artifacts"]


# --- simplon's own release: nothing hand-written is left ---------------------------------------------------------


def test_simplon_declares_no_release_job_and_every_promotion_is_derived():
    # arrange
    data = ownmanifest.document()

    # act
    jobs = _simplons_release()

    # assert
    assert "jobs" not in data["workflows"]["release"]
    assert list(jobs) == ["release", "artifacts", "pypi", "push-image", "pin-pr", "homebrew-tap", "docs", "pages", "test-report"]
    assert jobs["push-image"]["needs"] == ["release", "artifacts", "pypi"]
    assert jobs["pin-pr"]["needs"] == ["release", "push-image"]
    assert jobs["pin-pr"]["permissions"] == {"contents": "write", "pull-requests": "write", "actions": "write",
                                             "packages": "read"}   # si#1345: the firn image


# --- rule 6: no evidence from after the publish -----------------------------------------------------------------


def test_a_test_that_runs_after_the_publish_is_not_asked_as_its_evidence():
    # act: the formula's test is about `dist` too, and can run only after `pypi-out` exists
    loaded = _load(_PRODUCT)

    # assert
    assert loaded.spec_for("release", "pypi").consumes["evidence"] == ("wheel-check",)


def test_a_release_with_only_a_test_after_it_is_still_refused():
    # arrange
    text = _PRODUCT.replace("consumes: { wheel: dist, evidence: [wheel-check] }", "consumes: { wheel: dist }").replace(
        """      wheel: { command: "test:wheel", level: system, consumes: { wheel: dist }, produces: { test-result: wheel-check },
               with: { argv: "app --help" } }
""", "")

    # act / assert
    with pytest.raises(ValueError, match="releases 'dist', and no test produces a result about it"):
        _load(text)


def test_the_image_record_is_a_kind_of_its_own_that_rule_6_does_not_ask_about():
    # act / assert: decision 2 of the second round - `pushed`, not `published`, so the site does not wait for it
    from simplon.manifest import ports
    assert "pushed" in ports.OWN_KINDS and "published" in ports.OWN_KINDS
    assert next(p for p in artifactschema.PORTS["release:image"] if p.name == "record").accepts == "pushed"


# --- si#1064: the promotion's time limit is its whole job's ------------------------------------------------------


def test_the_promotions_time_limit_covers_the_producers_placed_in_its_job():
    """The `tap` job runs `build formula` and `test formula` before `release tap`. The job is the promotion's, so
    the promoting command's `ci: { timeout_minutes: }` is the whole job's, as the release aggregate's is the
    `release` job's over every member it plans; the other promotion keeps the release job's."""
    # arrange
    text = _PRODUCT.replace("with: { repository: owner/homebrew-tap } }",
                            "with: { repository: owner/homebrew-tap }, ci: { timeout_minutes: 50 } }")
    assert "ci: { timeout_minutes: 50 }" in text

    # act
    jobs = _jobs(text)

    # assert
    assert _runs(jobs["tap"], "build formula") and _runs(jobs["tap"], "test formula")
    assert jobs["tap"]["timeout-minutes"] == 50
    assert jobs["pypi"]["timeout-minutes"] == jobs["release"]["timeout-minutes"] == workflowgen.RELEASE_TIMEOUT_MINUTES


def test_producers_placed_in_a_promotion_job_may_be_on_the_tag_alone():
    """si#1098 review: the formula's build and test run in the `tap` promotion job, which is release.yml, so with
    `cadence: tag` beside their skips they are on the tag and nothing refuses them as running nowhere."""
    # arrange
    text = _PRODUCT.replace('ci: { skip: "after PyPI" }', 'ci: { skip: "after PyPI", cadence: tag }')
    assert text.count("cadence: tag") == 2

    # act
    jobs = _jobs(text)

    # assert
    assert _runs(jobs["tap"], "build formula") and _runs(jobs["tap"], "test formula")
