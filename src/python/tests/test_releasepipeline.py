"""The release workflow derived through the firn workflow model (si#862).

The release job used to be assembled from `workflowgen`'s own dataclasses by `workflowgen._release`, beside
the model every other derived workflow is built from. It is now a `workflowschema.Workflow`, built by
`releasepipeline.derive` and converted by `releasepipeline.to_workflow`, as `cipipeline` does for ci.yml.
`test_release_workflow.py` holds the rendered file equal to the one the old path wrote.

Since si#862 task 3 the release is derived from the ReleaseTask alone: `workflows: release:` no longer names
the aggregate, its `ci: { runner:, emulates:, timeout_minutes: }` say the machine, the emulation and the time
limit, and the entry only adds jobs beside the derived `release` job.

AAA throughout.
"""
import re

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.model import workflowschema
from simplon.tasks import cipipeline, releasepipeline, workflowgen

import ownmanifest
from conftest import ROOT

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

MANIFEST = ownmanifest.PATH


def _simplon():
    text = ownmanifest.TEXT
    data = yaml.safe_load(text)
    entry = next(w for w in workflowgen.parse(data) if w.key == workflowgen.RELEASE_KEY)
    return manifest_mod.load(text, catalogue=catalogue_mod.load()), data, entry


def test_the_release_is_a_model_instance():
    # arrange
    manifest, data, entry = _simplon()

    # act
    model = releasepipeline.derive(manifest, data, entry)

    # assert
    assert isinstance(model, workflowschema.Workflow)
    (trigger,) = model.trigger
    inputs = {i.input_name: i for i in trigger.dispatch_input}
    assert list(inputs) == ["version", "dry_run", "commit"]
    assert (inputs["version"].input_type, inputs["version"].required) == ("string", True)
    # si#1170: the commit the release is cut from, empty for the newest green one
    assert (inputs["commit"].input_type, inputs["commit"].required) == ("string", False)
    assert (inputs["dry_run"].input_type, inputs["dry_run"].required,
            inputs["dry_run"].default_value) == ("boolean", True, "true")
    (job,) = [job for job in model.job if job.key == "release"]
    # si#1272: `packages: write` for the metamodel's upload, `release maven`
    assert {p.scope: p.access for p in job.permission} == {"contents": "write", "actions": "read", "packages": "write"}
    assert job.timeout_minutes == workflowgen.RELEASE_TIMEOUT_MINUTES


def test_the_old_path_is_gone():
    # act / assert
    assert not hasattr(workflowgen, "_release")
    assert not hasattr(workflowgen, "_RELEASE_TRIGGER")
    assert not hasattr(workflowgen, "_release_key")


# --- si#862 task 3: the release is the ReleaseTask's -------------------------------------------------------

PRODUCT = """
product: app
words: 2
artifacts:
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-release: { kind: release }
ci:
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      tag: { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
      all:
        depends_on: [check, notes, tag]
        passes: [tag]
        produces: { release: app-release }
        stop_on_failure: true
        help: "The release."
"""

#: si#1234: an unattended push leaf, so the kernel derives ci.yml beside the release: the derived release asks ci.yml's
#: runs for its verdict, and a release with no workflow at that file name is refused. PRODUCT has none, so a test that
#: adds its own `ci test` or `ci build` group can still write it; one that derives the release without adds this.
CI_LEAF = '  test:\n    tasks:\n      unit: { command: "toolchain:run", level: unit, type: functional, unattended: true, with: { command: "true" } }\n'


def _with_a_ci_leaf(product: str) -> str:
    return product.replace("ci:\n", "ci:\n" + CI_LEAF, 1)


#: The release beside a derived ci.yml, which the release asks for its verdict.
RELEASED = _with_a_ci_leaf(PRODUCT)


def _with_ci(product: str, ci: str) -> str:
    return product.replace("        stop_on_failure: true\n", f"        stop_on_failure: true\n        ci: {ci}\n")


def _workflows(product: str = RELEASED, extra: str = "") -> dict[str, workflowgen.Workflow]:
    text = product + extra
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    return {w.key: w for w in cipipeline.workflows(loaded, yaml.safe_load(text), product="app")}


def _rendered(product: str = RELEASED, extra: str = "") -> dict:
    text = product + extra
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    release = _workflows(product, extra)["release"]
    return yaml.safe_load(workflowgen.render(release, manifest=loaded, product="app", source="app.yaml", artifacts={}))


def test_a_release_command_and_no_workflows_entry_derives_release_yml_on_the_product_runner():
    """(a) The ReleaseTask alone derives release.yml: the dispatch with its two inputs, and the `release` job
    on the product's top-level `runner:`."""
    # arrange
    product = RELEASED + "runner: { kind: self-hosted-debian, labels: ghr-9 }\n"

    # act
    release = _workflows(product)["release"]
    doc = _rendered(product)

    # assert
    assert release.path == ".github/workflows/release.yml" and release.derived and release.release == "release all"
    assert list(doc[True]["workflow_dispatch"]["inputs"]) == ["version", "dry_run", "commit"]
    assert list(doc["jobs"]) == ["release"]
    assert doc["jobs"]["release"]["runs-on"] == "ghr-9"
    assert doc["permissions"] == {"contents": "read"}


def test_without_a_product_runner_the_release_runs_on_github_ubuntu():
    # act
    doc = _rendered()

    # assert
    assert doc["jobs"]["release"]["runs-on"] == "ubuntu-latest"
    assert doc["jobs"]["release"]["timeout-minutes"] == workflowgen.RELEASE_TIMEOUT_MINUTES


def _python_versions(job: dict) -> list[str]:
    return [step["with"]["python-version"] for step in job["steps"] if "setup-python" in str(step.get("uses", ""))]


def test_the_product_runners_python_reaches_the_release_job_on_it():
    # arrange: si#997 (Marco, 2026-12-08, option 1) - every derived job on the product runner
    product = RELEASED + 'runner: { kind: github-ubuntu, python: "3.14" }\n'

    # act
    doc = _rendered(product)

    # assert
    assert _python_versions(doc["jobs"]["release"]) == ["3.14"]


def test_a_release_on_its_own_machine_takes_no_python_from_the_product_runner():
    # arrange: `ci: { runner: }` names another machine, which the product runner's pin does not describe
    product = _with_ci(RELEASED + 'runner: { kind: github-ubuntu, python: "3.14" }\n',
                       "{ runner: { kind: self-hosted-container, labels: firn } }")

    # act
    doc = _rendered(product)

    # assert
    assert _python_versions(doc["jobs"]["release"]) == []


def test_the_release_aggregates_ci_names_the_machine_and_the_time_limit():
    # arrange
    product = _with_ci(RELEASED + "runner: { kind: self-hosted-debian, labels: ghr-9 }\n",
                       "{ runner: { kind: self-hosted-container, labels: firn }, timeout_minutes: 45 }")

    # act
    job = _rendered(product)["jobs"]["release"]

    # assert: the kind's own env beside the version's
    assert job["runs-on"] == "firn" and job["timeout-minutes"] == 45
    assert job["env"] == {"RELEASE_VERSION": "${{ inputs.version }}", "DELIVERY_DOCKER_BOOTSTRAP": "1",
                          "DELIVERY_BUILD_COPY": "1"}  # si#1311: it can publish


@pytest.mark.parametrize("blank", ["{ runner: }", "{ runner: null }", "{ runner: ~ }"])
def test_a_release_runner_written_with_no_value_is_refused_naming_the_way_out(blank):
    """si#1076: a blank `runner:` loaded as github-ubuntu, moving the release off the product's runner without a word.
    Written and blank is not missing: missing keeps the product's runner (the tests above)."""
    product = _with_ci(PRODUCT + "runner: { kind: self-hosted-debian, labels: ghr-9 }\n", blank)
    with pytest.raises(ValueError, match=r"aggregate 'release all' declares `ci: runner:` with no value.*"
                                         r"name a runner.*or drop the key to run on the product's `runner:`"):
        manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


def test_a_declared_release_entry_adds_its_jobs_after_the_derived_one():
    """(b) `workflows: release:` holds jobs only; they land in release.yml after `release`."""
    # arrange
    extra = """workflows:
  release:
    exception: "a test fixture"
    permissions: { contents: read, id-token: write }
    jobs:
      extra:
        needs: release
        runs-on: ubuntu-latest
        steps: [{ run: echo released }]
"""

    # act
    doc = _rendered(extra=extra)

    # assert
    assert list(doc["jobs"]) == ["release", "extra"]
    assert doc["permissions"] == {"contents": "read", "id-token": "write"}
    assert doc["jobs"]["release"]["permissions"] == {"contents": "write", "id-token": "write", "actions": "read"}
    assert list(doc[True]) == ["workflow_dispatch"]


#: firn's `workflows: release:` as it stands on its main (fetched 2026-11-25), shortened to the keys that matter.
FIRN_ENTRY = {"release": "release all", "timeout_minutes": 120, "runs-on": "firn",
              "env": {"DELIVERY_DOCKER_BOOTSTRAP": "1"},
              "jobs": {"builder": {"needs": "release", "runs-on": "firn", "steps": [{"run": "echo"}]}}}
_JOBS = {"jobs": {"a": {"runs-on": "x", "steps": [{"run": "y"}]}}}


@pytest.mark.parametrize("key, body, said", [
    ("release", {"release": "release all", **_JOBS}, ["`release:` is retired"]),
    ("release", {"emulates": ["linux/arm64"], **_JOBS}, ["`emulates:` is retired"]),
    ("release", {"timeout_minutes": 30, **_JOBS}, ["`timeout_minutes:` is retired"]),
    ("release", {"runs-on": "ubuntu-latest", **_JOBS}, ["`runs-on:` is retired here"]),
    ("release", {"runs_on": "ubuntu-latest", **_JOBS}, ["`runs_on:` is retired here"]),
    ("release", {"runner": "github-ubuntu", **_JOBS}, ["`runner:` is retired here"]),
    ("rel", {"release": "release all", **_JOBS}, ["`release:` is retired"]),
    ("ci", {"on": ["push"], "emulates": ["linux/arm64"], **_JOBS}, ["`emulates:` is retired"]),
    ("ci", {"on": ["push"], "timeout_minutes": 30, **_JOBS}, ["`timeout_minutes:` is retired"]),
    ("release", FIRN_ENTRY, ["`release:` is retired", "`timeout_minutes:` is retired", "`runs-on:` is retired here"]),
], ids=["release", "emulates", "timeout", "runs-on", "runs_on", "runner", "release-elsewhere", "emulates-elsewhere",
        "timeout-elsewhere", "firn"])
def test_a_retired_key_is_refused_naming_its_new_place(key, body, said):
    """(c) Diagnosis: nothing reads these keys any more. Each is named with the place that now says it, all of
    them in one message, so firn's entry learns its whole move from one run."""
    # act
    with pytest.raises(ValueError) as refused:
        workflowgen.parse({"workflows": {key: body}})

    # assert
    message = str(refused.value)
    assert f"workflow '{key}'" in message and "si#862" in message
    for words in said:
        assert words in message, message
    assert ("ReleaseTask under `ci: release:`" in message) or ("from the ReleaseTask" in message)
    if "runs-on" in body:
        assert "`ci: { runner: }` on the ReleaseTask" in message


def test_a_rollouts_machine_is_still_read_under_any_key():
    # act
    (parsed,) = workflowgen.parse({"workflows": {"release": {"exception": "ours", "on": {"push": None},
                                                             "flow": [{"to": "prod"}],
                                                             "runs-on": "ubuntu-latest"}}})

    # assert
    assert parsed.rollout_runs_on == "ubuntu-latest"


def test_emulates_on_a_runner_that_cannot_register_it_is_refused_naming_722():
    """(d) The release job's machine is the product's ghr-8-like LXC runner; `ci: emulates:` cannot register there."""
    # arrange
    product = _with_ci(PRODUCT + "runner: { kind: self-hosted-container, labels: ghr-8 }\n",
                       "{ emulates: [linux/arm64] }")

    # act / assert
    with pytest.raises(ValueError) as refused:
        _workflows(product)
    message = str(refused.value)
    assert "release aggregate 'release all'" in message and "#722" in message
    assert "runner kind `self-hosted-container` cannot register emulation" in message
    assert "`ci: { runner: }`" in message


def test_emulates_with_a_runner_that_can_renders_the_qemu_step():
    # arrange
    product = _with_ci(RELEASED + "runner: { kind: self-hosted-container, labels: ghr-8 }\n",
                       "{ runner: github-ubuntu, emulates: [linux/arm64] }")

    # act
    steps = _rendered(product)["jobs"]["release"]["steps"]

    # assert
    (qemu,) = [s for s in steps if s.get("uses") == workflowgen.QEMU_ACTION]
    assert qemu["with"]["platforms"] == "linux/arm64"
    assert _rendered(product)["jobs"]["release"]["runs-on"] == "ubuntu-latest"


def test_two_release_commands_are_refused_naming_both():
    """(e) Expression rule: each would derive release.yml."""
    # arrange
    product = PRODUCT.replace("artifacts:\n", "artifacts:\n  app-release2: { kind: release }\n") + """      again:
        depends_on: [check, notes, tag]
        passes: [tag]
        produces: { release: app-release2 }
        stop_on_failure: true
        help: "The release again."
"""

    # act / assert
    with pytest.raises(ValueError, match=re.escape("more than one release aggregate ('release all', 'release again')")):
        _workflows(product)


def test_a_handwritten_release_derives_no_release_yml():
    """(f) `handwritten:` switches the derivation off."""
    # arrange
    extra = 'workflows:\n  release: { exception: "ours" }\n'

    # act
    release = _workflows(extra=extra)["release"]

    # assert
    assert not release.generated and not release.derived


def test_a_release_ci_key_beside_a_handwritten_release_is_refused():
    # arrange
    extra = 'workflows:\n  release: { exception: "ours" }\n'

    # act / assert
    with pytest.raises(ValueError, match=r"'release all' declares `ci: runner:`.*`exception:`.*shape nothing"):
        _workflows(_with_ci(PRODUCT, "{ runner: github-ubuntu }"), extra)


def test_without_a_release_command_a_release_entry_is_an_ordinary_workflow():
    # arrange
    product = "product: app\nwords: 2\n"
    extra = ("workflows:\n  release:\n    exception: ours\n    on: { push: { tags: ['v*'] } }\n"
             "    jobs: { a: { runs-on: x, steps: [{ run: y }] } }\n")

    # act
    release = _workflows(product, extra)["release"]

    # assert
    assert not release.derived and release.on == {"push": {"tags": ["v*"]}}


@pytest.mark.parametrize("extra, complaint", [
    ("    on: [push]\n", "the trigger is derived from the release aggregate 'release all'"),
    ("    concurrency: { group: x }\n", "`concurrency:` is derived from the release aggregate 'release all'"),
    ("    on: [push]\n    flow: [{ to: prod }]\n    runs-on: x\n", "a rollout or a release, not both"),
    ("    jobs: { release: { runs-on: x, steps: [{ run: y }] } }\n", "the derived job is named 'release'"),
    ("    env: { RELEASE_VERSION: x }\n", "RELEASE_VERSION is the dispatch input's"),
    ("    permissions: read-all\n", "is a mapping of scope -> level"),
])
def test_what_the_release_derives_may_not_be_declared_beside_it(extra, complaint):
    # arrange
    jobs = "" if "jobs:" in extra or "flow:" in extra else "    jobs: { a: { runs-on: x, steps: [{ run: y }] } }\n"

    # act / assert
    with pytest.raises(ValueError, match=re.escape(complaint)):
        _workflows(extra="workflows:\n  release:\n    exception: ours\n" + extra + jobs)


def test_a_release_command_whose_plan_does_not_start_with_the_check_is_refused_at_load():
    """(g) si#487 holds every ReleaseTask, with no `workflows:` entry naming it."""
    # arrange
    product = PRODUCT.replace("depends_on: [check, notes, tag]", "depends_on: [notes, check, tag]")

    # act / assert
    with pytest.raises(ValueError, match=re.escape("the release aggregate 'release all' (it produces 'app-release' "
                                                   "and derives release.yml) starts its plan with 'notes'")):
        manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


@pytest.mark.parametrize("entry, expected", [
    ("    permissions: { id-token: write }\n", {"id-token": "write", "contents": "write", "actions": "read"}),
    ("    note: the release\n", {"contents": "write", "actions": "read"}),
], ids=["permissions", "note"])
def test_a_release_entry_without_jobs_shapes_the_derived_release(entry, expected):
    """Review of si#862 task 3: an entry that adds no job but a scope (PyPI's Trusted Publishing needs
    `id-token: write`) is a statement about the derived release, not an empty workflow."""
    # act
    doc = _rendered(extra="workflows:\n  release:\n" + entry)

    # assert
    assert list(doc["jobs"]) == ["release"]
    assert doc["jobs"]["release"]["permissions"] == expected


def test_a_release_entry_without_jobs_and_without_a_release_command_is_refused_naming_it():
    with pytest.raises(ValueError, match=r"`jobs:` must be a non-empty mapping.*ReleaseTask"):
        _workflows("product: app\nwords: 2\n", "workflows:\n  release:\n    permissions: { id-token: write }\n")


def test_each_command_step_of_the_model_carries_its_command_words():
    """Review of si#862 (Task 1, item b): the converter reads the words off the model step, not off a lookup keyed
    by the spec's identity."""
    # arrange
    loaded = manifest_mod.load(PRODUCT, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act
    model = releasepipeline.derive(loaded, yaml.safe_load(PRODUCT), None)

    # assert
    (job,) = model.job
    assert [s.command_words for s in job.step if s.task is not None] == [
        "release check", "release notes", "release tag"]
    assert not hasattr(releasepipeline, "_words")


# --- si#862 task 4: `website: { pages: release, by: }` derives the docs and pages jobs (si#851) ---------------

#: A ReleaseTask, the site's leaves under `ci: build:` with the aggregate that plans both, and the switch.
WEB = PRODUCT.replace("ci:\n", """ci:
  build:
    tasks:
      reference: { command: "build:cli-reference", with: { output: site/content/ref.md, title: Ref } }
      site: { command: "build:site" }
      docs: { help: "The site.", depends_on: [reference, site] }
""", 1) + """commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
website: { image: "hugomods/hugo:exts-0.148.2", pages: release, by: "build docs" }
"""

#: Two jobs the product declares beside the release, as simplon's `publish` and `image` (D12, until #789).
DECLARED = """workflows:
  release:
    exception: "a test fixture"
    jobs:
      publish: { needs: release, runs-on: ubuntu-latest, steps: [{ run: echo publish }] }
      image: { needs: publish, runs-on: ubuntu-latest, steps: [{ run: echo image }] }
"""

_REAP = workflowgen.REAP_NAME


def _uses(job) -> list[str]:
    return [str(step.get("uses", "")) for step in job["steps"]]


def test_pages_release_derives_docs_after_the_release_and_pages_after_docs():
    """(a) `docs` waits for `release` and uploads the declared output LAST; `pages` deploys it alone. What else
    `docs` waits for is a `published` artefact since si#916 F10 (`test_release_promotion_pypi`)."""
    # act
    doc = _rendered(WEB, DECLARED)

    # assert
    jobs = doc["jobs"]
    assert list(jobs) == ["release", "publish", "image", "docs", "pages"]
    docs, pages = jobs["docs"], jobs["pages"]
    assert docs["needs"] == "release"
    assert docs["runs-on"] == jobs["release"]["runs-on"]
    assert docs["permissions"] == {"contents": "read"}
    assert docs["env"] == {"RELEASE_VERSION": "${{ inputs.version }}"}
    assert docs["steps"][-1] == {"if": "${{ %s }}" % releasepipeline.NEWEST_IN_STEP,
                                 "uses": workflowgen.UPLOAD_PAGES_ACTION, "with": {"path": "build/site"}}
    assert "exec ./app.sh build docs" in [step.get("run") for step in docs["steps"]]
    assert pages["runs-on"] == "ubuntu-latest" and pages["needs"] == "docs"
    assert pages["permissions"] == {"pages": "write", "id-token": "write"}
    assert pages["environment"] == {"name": "github-pages", "url": "${{ steps.deployment.outputs.page_url }}"}
    assert pages["concurrency"] == {"group": releasepipeline.PAGES_CONCURRENCY, "cancel-in-progress": False}
    assert pages["steps"] == [
        {"uses": workflowgen.CONFIGURE_PAGES_ACTION, "with": {"enablement": True}},
        {"id": "deployment", "uses": workflowgen.DEPLOY_PAGES_ACTION, "if": "${{ !inputs.dry_run }}"}]


def test_without_declared_jobs_docs_needs_the_release_only():
    """(b)"""
    # act
    doc = _rendered(WEB)

    # assert
    assert list(doc["jobs"]) == ["release", "docs", "pages"]
    assert doc["jobs"]["docs"]["needs"] == "release"


def test_docs_needs_the_release_only_beside_declared_jobs():
    """Marco, 2026-11-26: a declared job is not waited for, so a red homebrew-tap (si#638's missing secret) does not
    skip the site; since si#916 F10 no key can name one (`website: after:` is retired)."""
    # act
    doc = _rendered(WEB, DECLARED)

    # assert
    assert doc["jobs"]["docs"]["needs"] == "release"


def test_docs_names_no_declared_job_since_after_is_retired():
    """si#916 F10: `website: after:` was the one way `docs` named a declared job in `needs_declared`; retired, the
    derived `docs` names none, and the model jobs it needs are the release alone here."""
    # arrange
    text = WEB + DECLARED
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(text)
    entry = next(w for w in workflowgen.parse(data) if w.key == workflowgen.RELEASE_KEY)

    # act
    model = releasepipeline.derive(loaded, data, entry)

    # assert
    docs = next(job for job in model.job if job.key == releasepipeline.DOCS_JOB)
    assert [need.key for need in docs.needs] == ["release"]
    assert docs.needs_declared == ()
    assert all(job.step for job in model.job)


def test_only_the_release_job_computes_the_test_archive(monkeypatch):
    # arrange
    asked = []
    real = workflowgen._release_archive
    monkeypatch.setattr(workflowgen, "_release_archive", lambda *a, **k: asked.append(a) or real(*a, **k))

    # act
    _workflows(WEB)

    # assert
    assert len(asked) == 1


@pytest.mark.parametrize("ci, limit", [(None, workflowgen.RELEASE_TIMEOUT_MINUTES), ("{ timeout_minutes: 45 }", 45)])
def test_the_docs_job_carries_the_releases_time_limit(ci, limit):
    """The docs job builds on the release's machine, so it is bounded like the release job: the release
    aggregate's `ci: timeout_minutes:`, or the release's own limit when unwritten. A run that hangs is no
    verdict."""
    # act
    jobs = _rendered(WEB if ci is None else _with_ci(WEB, ci))["jobs"]

    # assert
    assert jobs["docs"]["timeout-minutes"] == jobs["release"]["timeout-minutes"] == limit


def test_the_release_aggregate_is_looked_up_once_per_workflow(monkeypatch):
    """The jobs are converted with the spec `to_workflow` already holds, not by a lookup per job."""
    # arrange
    asked = []
    real = releasepipeline._the_release
    monkeypatch.setattr(releasepipeline, "_the_release", lambda *a, **k: asked.append(a) or real(*a, **k))
    text = WEB
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(text)
    model = releasepipeline.derive(loaded, data, None)
    asked.clear()

    # act
    releasepipeline.to_workflow(model, loaded, data, None, product="app")

    # assert
    assert len(asked) == 1


def test_the_docs_job_runs_on_the_release_machine_and_pages_on_github_hosted():
    """Plan decision 2: `pages` takes no checkout and starts no container, so it needs none of a self-hosted kind's
    steps and gets no si#756 reap step beside `pages: write`; `docs` runs where the release ran."""
    # arrange
    product = _with_ci(WEB, "{ runner: { kind: self-hosted-debian, labels: ghr-9 } }")

    # act
    jobs = _rendered(product)["jobs"]

    # assert
    assert jobs["docs"]["runs-on"] == "ghr-9" and jobs["docs"]["env"]["DELIVERY_DOCKER_BOOTSTRAP"] == "1"
    assert jobs["pages"]["runs-on"] == "ubuntu-latest"
    assert not any(step.get("name") == _REAP for step in jobs["pages"]["steps"])
    assert not any(use.startswith("actions/checkout") for use in _uses(jobs["pages"]))


def test_after_the_upload_no_step_can_turn_docs_red():
    """si#851: on a kind with a disk the renderer appends its cleanup; it cannot change the verdict."""
    # arrange
    product = _with_ci(WEB, "{ runner: { kind: self-hosted-debian, labels: ghr-9 } }")

    # act
    steps = _rendered(product)["jobs"]["docs"]["steps"]

    # assert
    at = _uses({"steps": steps}).index(workflowgen.UPLOAD_PAGES_ACTION)
    assert all(step.get("continue-on-error") is True for step in steps[at + 1:])


@pytest.mark.parametrize("website", [
    'website: { image: "hugomods/hugo:exts-0.148.2" }\n',
    'website: { image: "hugomods/hugo:exts-0.148.2", base_url: "https://example.test/" }\n',
], ids=["firn", "biz-cockpit"])
def test_a_website_without_pages_derives_neither_job(website):
    """(c) firn's and biz-cockpit's shape: a website deployed elsewhere or nowhere."""
    # arrange
    product = WEB.replace('website: { image: "hugomods/hugo:exts-0.148.2", pages: release, by: "build docs" }\n',
                          website)

    # act
    doc = _rendered(product)

    # assert
    assert list(doc["jobs"]) == ["release"]


def test_only_the_deploy_is_skipped_on_a_dry_run():
    """(d) A rehearsal builds and uploads the site and configures Pages; it deploys nothing."""
    # act
    jobs = _rendered(WEB)["jobs"]

    # assert
    (upload,) = [s for s in jobs["docs"]["steps"] if s.get("uses") == workflowgen.UPLOAD_PAGES_ACTION]
    assert "dry_run" not in upload["if"]
    conditions = [(s.get("uses"), s.get("if")) for s in jobs["pages"]["steps"]]
    assert conditions == [(workflowgen.CONFIGURE_PAGES_ACTION, None),
                          (workflowgen.DEPLOY_PAGES_ACTION, "${{ !inputs.dry_run }}")]


def test_the_docs_job_cuts_on_a_rehearsal_and_requires_the_pushed_tag_on_a_real_run():
    """(f) The release job's own cut, and the script simplon's hand-written jobs require the tag with."""
    # act
    steps = _rendered(WEB)["jobs"]["docs"]["steps"]

    # assert
    opening = [s for s in steps if s.get("name") not in (*workflowgen.KERNEL_STEP_NAMES, workflowgen.EMPTY_REF_NAME)
               and not str(s.get("uses", "")).startswith("actions/")]
    cut, origin, again, build = opening[:4]
    assert (cut["run"], cut["if"]) == (workflowgen.RELEASE_CUT, "${{ inputs.dry_run }}")
    assert (origin["run"], origin["if"]) == (workflowgen.RELEASE_ON_ORIGIN, "${{ !inputs.dry_run }}")
    assert origin["name"] == "The tag is on origin at this commit"
    assert again["id"] == releasepipeline.NEWEST_OUTPUT   # si#1322, held in test_release_newest.py
    assert build["run"] == "exec ./app.sh build docs"


def test_the_origin_script_is_the_one_simplons_release_yml_requires_the_tag_with():
    # arrange
    doc = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))

    # act
    scripts = {step["run"] for job in doc["jobs"].values() for step in job["steps"]
               if step.get("name") == "The tag is on origin at this commit"}

    # assert
    assert scripts == {workflowgen.RELEASE_ON_ORIGIN}


def test_the_notes_carry_si851s_lessons():
    # act
    workflow = _workflows(WEB)["release"]

    # assert
    notes = {job.name: job.note for job in workflow.jobs}
    assert "LAST" in notes["docs"] and "si#851" in notes["docs"]
    for said in ("44901604309", "44938156739", "Re-run failed jobs", "delete the run's `github-pages` artifacts first"):
        assert said in " ".join(notes["pages"].split()), said


@pytest.mark.parametrize("product, extra, said", [
    ("product: app\nwords: 2\nwebsite: { image: \"hugomods/hugo:exts-0.148.2\", pages: release, by: \"support install\" }\n",
     "", "declares no ReleaseTask"),
    (WEB, 'workflows:\n  release: { exception: "ours" }\n', "is an `exception:` without jobs"),
    (WEB.replace('by: "build docs"', 'by: "build nothing"'), "", "names no command in group 'build'"),
    (WEB.replace('by: "build docs"', 'by: "publish docs"'), "", "names group 'publish', which this manifest"),
    (WEB.replace('by: "build docs"', 'by: "support ship"') + "support:\n  tasks:\n    ship: { command: ship }\n",
     "", "does not say whether it can run"),
    (WEB.replace('by: "build docs"', 'by: "support ship"')
     + "support:\n  tasks:\n    ship: { command: ship, unattended: false }\n", "",
     "'support ship' cannot run in the docs job unattended"),
    (WEB.replace('by: "build docs"', 'by: "build reference"'), "", "plans no `build:site` leaf"),
    (WEB, DECLARED.replace("      image:", "      docs:"), "declares a job 'docs'"),
    (WEB, DECLARED.replace("      image:", "      pages:"), "declares a job 'pages'"),
    (WEB.replace('by: "build docs" }', 'by: "build docs", after: [publish] }'), DECLARED,
     "`after:` is retired (si#916)"),
], ids=["no-release-command", "handwritten", "no-such-command", "no-such-group", "unattended-unsaid",
        "attended", "no-site-leaf", "job-docs", "job-pages", "after-retired"])
def test_a_pages_switch_the_release_cannot_derive_is_refused(product, extra, said):
    """(e) Each is a DIAGNOSIS: a switch that would derive nothing, or a docs job that would publish a site nobody
    built, never run, or collide with a job of the product's."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        _workflows(product, extra)
    assert said in str(refused.value), str(refused.value)


# --- si#995: `website: pages: push` derives pages.yml; `website: include:` merges a registry artifact -----------

#: No ReleaseTask: the site follows the repository, so it needs none.
PUSH = """
product: app
words: 2
artifacts:
  updatesite: { kind: directory, registry: ghcr.io/owner, repository: app-updatesite, tag: latest }
ci:
  build:
    tasks:
      site: { command: "build:site" }
website: { image: "hugomods/hugo:exts-0.148.2", pages: push, by: "build site" }
"""
INCLUDED = PUSH.replace('by: "build site" }', 'by: "build site", include: { p2: updatesite } }')


def _pages_doc(product: str = PUSH, extra: str = "") -> dict:
    text = product + extra
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    return yaml.safe_load(workflowgen.render(_workflows(product, extra)["pages"], manifest=loaded, product="app",
                                             source="app.yaml", artifacts={}))


#: si#1135: a command that runs a pinned ghcr.io image, and the release and site that run it or do not.
_PINNED = """  test:
    tasks:
      model: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/firn:v1" } }
      other: { command: "test:model", unattended: true, with: { image: "ghcr.io/o/other:v2" } }
"""
_RELEASING_IT = PRODUCT.replace("ci:\n", "ci:\n" + _PINNED, 1).replace(
    "depends_on: [check, notes, tag]", "depends_on: [release check, test model, release notes, release tag]")
_SITE_RUNS_IT = PUSH.replace("ci:\n", "ci:\n" + _PINNED, 1).replace(
    '      site: { command: "build:site" }\n',
    '      site: { command: "build:site" }\n      all-site: { depends_on: [test model, build site], help: "Site." }\n').replace(
    'by: "build site"', 'by: "build all-site"')


def _login(job: dict) -> tuple[int, list[dict]]:
    steps = job["steps"]
    logins = [at for at, step in enumerate(steps) if step.get("name") == cipipeline.REGISTRY_PULL_NAME]
    # si#1135 option D: the persistent login of ci.yml never stands in these jobs
    assert not any(step.get("name") == cipipeline.REGISTRY_LOGIN_NAME for step in steps)
    return (logins[0] if len(logins) == 1 else -1), steps


def test_the_release_job_logs_in_to_ghcr_io_before_its_first_command_and_after_the_provisioning():
    """si#1135 F5: release.yml's own jobs got no login and no `packages: read`, so a release member that runs a
    private ghcr.io toolchain image (cleon-firn's `build editor-binary` in firn-builder) was refused. The login is
    the one ci.yml has, right before the first command, after the launcher's pip install; the scope goes on the
    job's own `permissions:`, which replace the workflow's."""
    # act
    doc = _rendered(_RELEASING_IT)

    # assert
    job = doc["jobs"]["release"]
    at, steps = _login(job)
    assert at >= 0, [step.get("name") or step.get("run") for step in steps]
    # the pull list is the pins the job's leaves name: `test other`'s image is pinned and runs nowhere here
    assert steps[at]["env"] == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}", "IMAGES": "ghcr.io/o/firn:v1"}
    assert steps[at]["run"] == cipipeline.REGISTRY_PULL_SCRIPT
    runs = [n for n, step in enumerate(steps) if "./app.sh" in step.get("run", "")]
    provision = [n for n, step in enumerate(steps) if step.get("name", "").startswith("Provision the launcher")]
    commands = [n for n in runs if n not in provision]
    assert provision and provision[0] < at < min(commands)
    assert job["permissions"]["packages"] == "read"
    assert doc["permissions"] == {"contents": "read"}


@pytest.mark.parametrize("product", [RELEASED, PRODUCT.replace("ci:\n", "ci:\n" + _PINNED, 1)],
                         ids=["no-pin", "pinned-where-the-release-does-not-run-it"])
def test_a_release_that_runs_no_pinned_image_logs_in_nowhere(product):
    """The second is biz-cockpit (measured with its manifest): its gate image is pinned and built only in ci.yml,
    never published, so a release job that asked ghcr.io for it would be red with 404."""
    # act
    doc = _rendered(product)

    # assert
    assert cipipeline.REGISTRY_LOGIN_NAME not in yaml.safe_dump(doc)
    assert cipipeline.REGISTRY_PULL_NAME not in yaml.safe_dump(doc)
    assert "packages" not in doc["jobs"]["release"]["permissions"]


def test_pages_yml_logs_in_to_ghcr_io_where_its_site_runs_a_pinned_image():
    """si#1135 F5: pages.yml's `docs` job runs the product and got no login; its `website: by:` here is an
    aggregate, counted by its leaves. The `pages` job, with no checkout and no container, needs none."""
    # act
    doc = _pages_doc(_SITE_RUNS_IT)

    # assert
    at, steps = _login(doc["jobs"]["docs"])
    assert at >= 0
    assert at < min(n for n, step in enumerate(steps) if "./app.sh build all-site" in step.get("run", ""))
    assert doc["jobs"]["docs"]["permissions"] == {"contents": "read", "packages": "read"}
    assert _login(doc["jobs"]["pages"])[0] == -1
    assert _login(_pages_doc(PUSH.replace("ci:\n", "ci:\n" + _PINNED, 1))["jobs"]["docs"])[0] == -1


def test_pages_push_derives_a_pages_workflow_after_green_ci_and_on_dispatch():
    """Decision A and F3: pages.yml of its own, after a green CI on the default branch (`workflow_run`, never a raw
    push) and on dispatch, no `paths:` filter; a
    `docs` job that builds and uploads LAST, then `pages` as release.yml's, with no tag and no rehearsal."""
    # act
    pages = _workflows(PUSH)["pages"]
    doc = _pages_doc()

    # assert
    assert pages.path == ".github/workflows/pages.yml" and pages.derived
    ci = _workflows(PUSH)["ci"].name
    assert doc[True] == {"workflow_run": {"branches": [workflowgen.DEFAULT_BRANCH], "workflows": [ci],
                                          "types": ["completed"]}, "workflow_dispatch": None}
    assert doc["jobs"]["docs"]["if"] == releasepipeline.AFTER_GREEN_CI
    assert "conclusion == 'success'" in releasepipeline.AFTER_GREEN_CI
    assert "event != 'pull_request'" in releasepipeline.AFTER_GREEN_CI
    assert doc["permissions"] == {"contents": "read"}
    jobs = doc["jobs"]
    assert list(jobs) == ["docs", "pages"]
    docs = jobs["docs"]
    assert "needs" not in docs and "env" not in docs
    assert docs["permissions"] == {"contents": "read"}
    assert docs["timeout-minutes"] == workflowgen.RELEASE_TIMEOUT_MINUTES
    runs = [step.get("run") for step in docs["steps"]]
    assert "exec ./app.sh build site" in runs
    assert workflowgen.RELEASE_CUT not in runs and workflowgen.RELEASE_ON_ORIGIN not in runs
    assert docs["steps"][-1] == {"uses": workflowgen.UPLOAD_PAGES_ACTION, "with": {"path": "build/site"}}
    assert jobs["pages"]["needs"] == "docs"
    assert jobs["pages"]["steps"] == [
        {"uses": workflowgen.CONFIGURE_PAGES_ACTION, "with": {"enablement": True}},
        {"id": "deployment", "uses": workflowgen.DEPLOY_PAGES_ACTION}]
    assert "the docs job's machine" in pages.jobs[1].note and "the release's machine" not in pages.jobs[1].note
    assert "pages: push" in pages.jobs[0].note


def test_pages_push_docs_job_runs_the_named_preparation_before_its_command():
    """si#992 F5 beside si#995: pages.yml's `docs` job runs a command of the product, so `ci: prepare:` holds it
    as it holds release.yml's `docs`; `pages` runs none and gets none."""
    doc = _pages_doc(PUSH.replace("\nci:\n", "\nci:\n  prepare: [support install]\n", 1))
    launched = [step["run"] for step in doc["jobs"]["docs"]["steps"] if "./app.sh" in str(step.get("run", ""))]
    assert launched == ["exec ./app.sh support install", "exec ./app.sh build site"]
    assert "support install" not in str(doc["jobs"]["pages"])


def test_pages_push_beside_a_release_adds_no_job_to_release_yml():
    # arrange
    product = WEB.replace("pages: release", "pages: push")

    # act
    found = _workflows(product)

    # assert
    assert [job.name for job in found["release"].jobs] == ["release"]
    assert [job.name for job in found["pages"].jobs] == ["docs", "pages"]


def test_without_an_include_no_job_holds_a_package_token():
    # act
    docs = _pages_doc()["jobs"]["docs"]

    # assert
    assert all("env" not in step for step in docs["steps"] if step.get("run") == "exec ./app.sh build site")


def test_an_include_gives_the_docs_command_the_runs_token_and_packages_read():
    """M1: `build:site` fetches the include with the run's GITHUB_TOKEN, so the docs job reads packages."""
    # act
    pages = _workflows(INCLUDED)["pages"]
    docs = _pages_doc(INCLUDED)["jobs"]["docs"]

    # assert
    assert docs["permissions"] == {"contents": "read", "packages": "read"}
    (build,) = [step for step in docs["steps"] if step.get("run") == "exec ./app.sh build site"]
    assert build["env"] == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
    assert "website: include:" in " ".join(pages.jobs[0].note.split())
    # si#718: the launcher's first run (its pip install) is a step of its own, with no token beside it.
    runs = [step.get("run") for step in docs["steps"]]
    provision = docs["steps"][runs.index("./app.sh help")]
    assert runs.index("./app.sh help") < runs.index("exec ./app.sh build site") and "env" not in provision


def test_an_include_reaches_the_docs_job_of_release_yml_too():
    # arrange
    product = WEB.replace('by: "build docs" }', 'by: "build docs", include: { p2: updatesite } }').replace(
        "artifacts:\n", "artifacts:\n  updatesite: { kind: directory, registry: ghcr.io/owner, repository: u, "
        "tag: latest }\n", 1)

    # act
    docs = _rendered(product)["jobs"]["docs"]

    # assert
    assert docs["permissions"] == {"contents": "read", "packages": "read"}


@pytest.mark.parametrize("product, extra, said", [
    (PUSH.replace('by: "build site" }', 'by: "build site", after: [publish] }'), "",
     "`after:` is retired (si#916)"),
    (PUSH, 'workflows:\n  pages: { exception: "ours" }\n', "which switches the derived one off"),
    (PUSH.replace('by: "build site"', 'by: "build nothing"'), "", "names no command in group 'build'"),
    (PUSH.replace("pages: push", "pages: nightly"), "", "the values are `release`"),
    (PUSH.replace('"build:site" }', '"build:site", ci: { skip: "the pages job builds it" } }'),
     'workflows:\n  other: { exception: "ours" }\n', "and the product has no CI workflow"),
], ids=["after", "declared", "no-such-command", "unknown-value", "no-ci"])
def test_a_pages_push_switch_that_would_deploy_nothing_is_refused(product, extra, said):
    # act / assert
    with pytest.raises(ValueError) as refused:
        _workflows(product, extra)
    assert said in str(refused.value), str(refused.value)


# --- si#789 task 4a: the producers run once more, on the tag, in the derived `artifacts` job --------------------


def _simplon_jobs() -> dict:
    """simplon's release.yml as the renderer writes it, parsed: the `artifacts` job beside the others."""
    from simplon.manifest import artifactsection
    manifest, data, entry = _simplon()
    release = releasepipeline.to_workflow(releasepipeline.derive(manifest, data, entry), manifest, data, entry,
                                          product="simplon")
    text = workflowgen.render(release, manifest=manifest, product="simplon", source=MANIFEST.name,
                              artifacts=artifactsection.declared(data), reports=workflowgen.report_dir(data))
    return yaml.safe_load(text)["jobs"]


def _leaf_runs(job) -> list[str]:
    return [str(step.get("run", "")) for step in job["steps"] if str(step.get("run", "")).startswith("exec ./")]


def test_simplons_producers_on_tag_are_wheel_image_and_its_test():
    """Design 4.3: the leaves whose artifact a release step consumes, and the test whose evidence one consumes.
    The suite, the type gate and the model tests do not run again; the green `main` run is their evidence."""
    # arrange
    manifest, data, _ = _simplon()

    # act
    words = [leaf.words for leaf in releasepipeline.producers_on_tag(manifest, data)]

    # assert
    assert words == ["build wheel", "build image", "test image", "test wheel"]   # si#916: `release pypi`'s evidence


def test_the_artifacts_job_builds_without_ci_params():
    """No `ci: params:`: the image builds and is tested on every platform the release publishes, so
    `kernel-checked` is about what goes out. The release's own parameter, the tag, is bound as in `release`."""
    # act
    runs = _leaf_runs(_simplon_jobs()[releasepipeline.ARTIFACTS_JOB])

    # assert
    assert runs == ["exec ./simplon.sh build wheel",
                    'exec ./simplon.sh build image --tag "$RELEASE_VERSION"',
                    'exec ./simplon.sh test image --tag "$RELEASE_VERSION"',
                    "exec ./simplon.sh test wheel"]
    assert not any("--platform" in run for run in runs)


def test_the_artifacts_job_may_read_packages_because_it_builds_an_image():
    """si#1235: `build:image` resolves a base image on GitHub Packages with the run's token, so a job running it gets
    the scope the catalogue gives the task (`packages: read`), read-only, and nothing it does not run."""
    # act
    permissions = _simplon_jobs()[releasepipeline.ARTIFACTS_JOB]["permissions"]

    # assert
    assert permissions == {"contents": "read", "packages": "read"}


def test_the_artifacts_job_runs_where_the_release_runs():
    """The release aggregate's `ci: { runner: github-ubuntu, emulates: [linux/arm64] }`, not the CI default:
    ghr-8 is LXC and cannot register emulation (#722). The claim Task 3's deleted release-job test made."""
    # act
    jobs = _simplon_jobs()
    job = jobs[releasepipeline.ARTIFACTS_JOB]

    # assert
    assert job["runs-on"] == "ubuntu-latest" == jobs["release"]["runs-on"]
    assert job["needs"] == "release"
    assert job["timeout-minutes"] == jobs["release"]["timeout-minutes"]
    steps = job["steps"]
    qemu = next(i for i, s in enumerate(steps) if s.get("uses") == workflowgen.QEMU_ACTION)
    build = next(i for i, s in enumerate(steps) if str(s.get("run", "")).startswith("exec ./simplon.sh build image"))
    assert steps[qemu]["with"]["platforms"] == "linux/arm64"
    assert qemu < build


def test_the_artifacts_job_cuts_on_a_rehearsal_and_requires_the_tag_on_a_real_run():
    """Design 4.3: a real run builds the pushed tag, a rehearsal cuts it locally; the stamp before the first leaf,
    so the rehearsal also builds with the real version (Review Focus 3)."""
    # act
    steps = _simplon_jobs()[releasepipeline.ARTIFACTS_JOB]["steps"]

    # assert
    runs = [s.get("run") for s in steps]
    cut = runs.index(workflowgen.RELEASE_CUT)
    origin = runs.index(workflowgen.RELEASE_ON_ORIGIN)
    stamp = runs.index(workflowgen.RELEASE_STAMP)
    first = next(i for i, run in enumerate(runs) if str(run).startswith("exec ./simplon.sh build "))
    assert steps[cut]["if"] == "${{ inputs.dry_run }}"
    assert steps[origin]["if"] == "${{ !inputs.dry_run }}"
    assert "if" not in steps[stamp]
    assert cut < origin < stamp < first


def test_a_release_consuming_nothing_built_gets_no_artifacts_job():
    """Review Focus 4: a build leaf whose artifact no release step consumes is not run on the tag, and with
    nothing selected there is no job, rather than a job of kernel steps that builds nothing."""
    # arrange
    product = PRODUCT.replace("artifacts:\n", "artifacts:\n  app-dist: { kind: directory, path: dist }\n", 1).replace(
        "ci:\n", "ci:\n  build:\n    tasks:\n      wheel: { command: pack, produces: { directory: app-dist } }\n", 1
    ) + ('commands:\n  pack: { impl: "simplon.test_impls:nullary", help: "Pack.", unattended: true,\n'
         '          output: { directory: { accepts: directory } } }\n')
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act
    selected = releasepipeline.producers_on_tag(loaded, yaml.safe_load(product))
    doc = _rendered(product)

    # assert
    assert selected == ()
    assert list(doc["jobs"]) == ["release"]


def test_an_artifact_the_release_workflow_produces_is_not_rebuilt():
    """Design 4.3's rule: whatever a step of release.yml produces is not rebuilt on the tag. `publish` renders the
    formula and tests it after the upload, so the formula's leaves stay out even where ci.yml WOULD run them: the
    `ci: skip:` that keeps them out of ci.yml is taken away here, so only the rule can hold them out."""
    # arrange
    data = ownmanifest.document()
    for phase in ("build", "test"):
        leaf = data["ci"][phase]["tasks"]["homebrew-formula"]
        assert leaf.pop("ci")["skip"].startswith("needs a tagged commit: the formula")
    manifest = manifest_mod.load(yaml.safe_dump(data, sort_keys=False), catalogue=catalogue_mod.load())

    # act
    words = [leaf.words for leaf in releasepipeline.producers_on_tag(manifest, data)]

    # assert
    assert "build homebrew-formula" not in words and "test homebrew-formula" not in words
    assert words == ["build wheel", "build image", "test image", "test wheel"]   # si#916: `release pypi`'s evidence


def test_the_jobs_stand_in_the_order_release_artifacts_declared_website():
    # act
    jobs = list(_simplon_jobs())

    # assert
    assert jobs[:2] == ["release", releasepipeline.ARTIFACTS_JOB]
    assert jobs[-3:] == [releasepipeline.DOCS_JOB, releasepipeline.PAGES_JOB, cipipeline.REPORT_JOB]


def test_what_the_release_aggregate_builds_is_not_rebuilt():
    """An aggregate that still builds and tests what it publishes (the demo product of the golden) has it on the
    tag before `artifacts` would start: the `release` job ran the plan. Rebuilding it would be a second build of
    one artifact in one run."""
    # arrange
    from test_workflowgen import _RELEASE_PRODUCT
    loaded = manifest_mod.load(_RELEASE_PRODUCT, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act
    selected = releasepipeline.producers_on_tag(loaded, yaml.safe_load(_RELEASE_PRODUCT))

    # assert
    assert selected == ()
    assert list(_rendered(_RELEASE_PRODUCT)["jobs"]) == ["release"]


def test_a_handwritten_release_has_no_producers_on_tag():
    """No release.yml is derived, so nothing is run on the tag by the kernel; the same aggregate derived selects
    the build and the test whose evidence it consumes."""
    # arrange
    product = CLOSURE.split("workflows:\n")[0].replace("depends_on: [check, notes, tag]",
                                                       "depends_on: [check, notes, ship, tag]")
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    derived = yaml.safe_load(product)
    handwritten = {**derived, "workflows": {"release": {"exception": "ours"}}}

    # act
    selected = [leaf.words for leaf in releasepipeline.producers_on_tag(loaded, derived)]

    # assert
    assert selected == ["build bin", "test bin"]
    assert releasepipeline.producers_on_tag(loaded, handwritten) == ()


#: A release step that consumes only a test's evidence, and the test consumes a file a build leaf makes: the build
#: is selected through the test, and the evidence crosses to the declared job by the hand-off.
CLOSURE = PRODUCT.replace("artifacts:\n", "artifacts:\n  app-bin: { kind: file, path: build/app.bin }\n"
                          "  app-checked: { kind: test-result, path: build/test/app.json }\n", 1).replace("ci:\n", """ci:
  build:
    tasks:
      bin: { command: make, produces: { file: app-bin } }
  test:
    tasks:
      bin: { command: check, level: system, type: functional, consumes: { file: app-bin }, produces: { result: app-checked } }
""", 1) + """commands:
  make: { impl: "simplon.test_impls:nullary", help: "Make.", unattended: true, output: { file: { accepts: file } } }
  check: { impl: "simplon.test_impls:nullary", help: "Check.", unattended: true, input: { file: { accepts: file } },
           output: { result: { accepts: test-result } } }
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true,
          input: { evidence: { accepts: test-result } } }
support:
  tasks:
    ship: { command: ship, consumes: { evidence: app-checked } }
workflows:
  release:
    exception: "a test fixture"
    jobs:
      ship: { needs: release, runs-on: ubuntu-latest, steps: [{ command: support ship }] }
"""


def test_the_producer_of_what_a_selected_test_consumes_is_selected_and_the_evidence_crosses():
    # arrange
    from simplon.manifest import artifactsection
    loaded = manifest_mod.load(CLOSURE, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(CLOSURE)

    # act
    words = [leaf.words for leaf in releasepipeline.producers_on_tag(loaded, data)]
    release = _workflows(CLOSURE)["release"]
    jobs = yaml.safe_load(workflowgen.render(release, manifest=loaded, product="app", source="app.yaml",
                                             artifacts=artifactsection.declared(data)))["jobs"]

    # assert
    assert words == ["build bin", "test bin"]
    assert list(jobs) == ["release", releasepipeline.ARTIFACTS_JOB, "ship"]
    assert jobs["ship"]["needs"] == ["release", releasepipeline.ARTIFACTS_JOB]
    assert any(s.get("with", {}).get("name") == "app-checked" for s in jobs[releasepipeline.ARTIFACTS_JOB]["steps"]
               if str(s.get("uses", "")).startswith("actions/upload-artifact"))
    assert any(s.get("with", {}).get("name") == "app-checked" for s in jobs["ship"]["steps"]
               if str(s.get("uses", "")).startswith("actions/download-artifact"))


#: CLOSURE with `make` running `target_and_mode(target, mode="fast")`: the body cannot run without `target`.
_PICKY = CLOSURE.replace('make: { impl: "simplon.test_impls:nullary"', 'make: { impl: "simplon.test_impls:target_and_mode"', 1)


def test_a_producer_on_the_tag_whose_required_parameter_only_ci_params_binds_is_refused():
    """si#903 meets si#789: ci.yml applies `ci: params:` and so binds `target`; the `artifacts` job does not (the
    release builds what it publishes), so its step would hand `make` nothing and be red on every release. Refused
    at generation, naming the step and the job."""
    # arrange
    product = _PICKY.replace("bin: { command: make, produces: { file: app-bin } }",
                             'bin: { command: make, produces: { file: app-bin }, ci: { params: { target: "a" } } }', 1)

    # act / assert
    with pytest.raises(ValueError) as refused:
        _workflows(product)
    message = str(refused.value)
    assert f"release job '{releasepipeline.ARTIFACTS_JOB}'" in message and "'build bin'" in message
    assert "`target`" in message and "`mode`" not in message
    assert "`ci: { params: }`" in message and "`with:`" in message


def test_a_producer_on_the_tag_whose_required_parameter_with_binds_is_derived():
    # arrange
    product = _PICKY.replace("bin: { command: make, produces: { file: app-bin } }",
                             'bin: { command: make, produces: { file: app-bin }, with: { target: "a" } }', 1)

    from simplon.manifest import artifactsection
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act
    jobs = yaml.safe_load(workflowgen.render(_workflows(product)["release"], manifest=loaded, product="app",
                                             source="app.yaml",
                                             artifacts=artifactsection.declared(yaml.safe_load(product))))["jobs"]

    # assert
    runs = _leaf_runs(jobs[releasepipeline.ARTIFACTS_JOB])
    assert [run for run in runs if "build bin" in run] == ["exec ./app.sh build bin"]


@pytest.mark.parametrize("product", [PRODUCT, CLOSURE.split("workflows:\n")[0]], ids=["nothing-selected", "selected"])
def test_a_declared_release_job_named_artifacts_is_refused(product):
    """A DIAGNOSIS, as for `release`, `docs` and `pages`: two jobs under one key, one would silently replace the
    other. Refused whether or not `producers_on_tag` selects anything, so the rule does not hide behind it."""
    # arrange
    extra = """workflows:
  release:
    exception: "a test fixture"
    jobs:
      artifacts: { needs: release, runs-on: ubuntu-latest, steps: [{ run: echo mine }] }
"""

    # act / assert
    with pytest.raises(ValueError) as refused:
        _workflows(product, extra)
    message = str(refused.value)
    assert "declares a job 'artifacts', the name of the derived job that runs the release's producers" in message, \
        message
    assert "rename yours" in message


@pytest.mark.parametrize("old, new, said", [
    # the build leaf may not run unattended, so `producers_on_tag` leaves it out and its file is made nowhere.
    # The release (si#1093) refuses first, naming the leaf on the tag that consumes the file (`test bin`), not the
    # release step (`support ship`) that consumes the evidence `test bin` would write, and why the producer is out.
    ('make: { impl: "simplon.test_impls:nullary", help: "Make.", unattended: true,',
     'make: { impl: "simplon.test_impls:nullary", help: "Make.", unattended: false,',
     "- 'app-bin' is consumed by 'test bin', and nothing in this run builds it: 'build bin' is left off the tag "
     "(`unattended: false`)\n"),
    # no leaf produces what the release step consumes at all: the load's own rule 2, naming the release step
    ("ship: { command: ship, consumes: { evidence: app-checked } }",
     "ship: { command: ship, consumes: { evidence: app-orphan } }",
     "task 'support ship' consumes 'app-orphan', and no task produces it"),
], ids=["only-producer-not-unattended", "no-producer"])
def test_a_release_consumed_artifact_nothing_on_the_tag_produces_is_refused_naming_it(old, new, said):
    """si#789 (4a's silent drop): an artifact a release step consumes that no CI candidate and no release step
    produces is not dropped quietly - generation refuses, naming the artifact and the step that consumes it. The
    refusals are the load's and, since si#1093, `releasepipeline._refuse_unbuilt_on_tag`'s, which says why each
    producer is left off the tag before the derived CI's or `handoff.plan`'s refusal of the same input would."""
    # arrange
    from simplon.manifest import artifactsection
    product = CLOSURE.replace(old, new, 1).replace(
        "artifacts:\n", "artifacts:\n  app-orphan: { kind: test-result, path: build/test/orphan.json }\n", 1)
    assert product != CLOSURE

    # act
    with pytest.raises(ValueError) as refused:
        loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
        release = _workflows(product)["release"]
        workflowgen.render(release, manifest=loaded, product="app", source="app.yaml",
                           artifacts=artifactsection.declared(yaml.safe_load(product)))

    # assert
    assert said in str(refused.value), str(refused.value)
    # si#1093 review (F2): `test bin` runs in ci.yml too, so a declared release job running `build bin` fixes nothing
    assert "workflows: release:" not in str(refused.value), str(refused.value)


#: si#920: CLOSURE with the evidence fetched from a registry. `handoff.plan` exempts a `registry:` artifact that no
#: job of the workflow produces, so the release consumes whatever the registry holds; nothing refuses.
_FETCHED = CLOSURE.replace("app-checked: { kind: test-result, path: build/test/app.json }",
                           "app-checked: { kind: test-result, path: build/test/app.json, registry: ghcr.io/acme }", 1)


def _job_notes(product: str) -> dict[str, str]:
    return {job.name: job.note for job in _workflows(product)["release"].jobs}


@pytest.mark.parametrize("old, new, why", [
    ('check: { impl: "simplon.test_impls:nullary", help: "Check.", unattended: true,',
     'check: { impl: "simplon.test_impls:nullary", help: "Check.", unattended: false,',
     "`unattended: false`"),
    ("produces: { result: app-checked } }", 'produces: { result: app-checked }, ci: { skip: "a lab only" } }',
     "`ci: { skip: }`: a lab only"),
], ids=["producer-not-unattended", "producer-ci-skipped"])
def test_a_fetched_artifact_nothing_on_the_tag_produces_is_named_on_the_release_job(old, new, why):
    """si#920: the only producer of what `support ship` consumes is left off the tag, so no `artifacts` job is
    derived at all - "nothing to build" and "cannot build" would look the same. The release job's note names
    the artifact, the step that consumes it, the producer left out and why."""
    # arrange
    product = _FETCHED.replace(old, new, 1)
    assert product != _FETCHED

    # act
    notes = _job_notes(product)

    # assert
    assert releasepipeline.ARTIFACTS_JOB not in notes
    note = " ".join(notes[workflowgen.RELEASE_JOB].split())
    assert "'app-checked'" in note and "'support ship'" in note and "'test bin'" in note, note
    assert why in note, note
    assert "`registry:`" in note, note


def test_a_fetched_artifact_a_command_outside_ci_produces_is_named_on_the_artifacts_job():
    """si#920: beside a release that does select producers, the one it cannot run is named on `artifacts`, the
    job that would have built it, and the note lands in the rendered file."""
    # arrange
    from simplon.manifest import artifactsection
    product = CLOSURE.replace(
        "artifacts:\n", "artifacts:\n  app-base: { kind: file, path: build/base.bin, registry: ghcr.io/acme }\n", 1).replace(
        "input: { evidence: { accepts: test-result } } }",
        "input: { evidence: { accepts: test-result }, file: { accepts: file } } }", 1).replace(
        "ship: { command: ship, consumes: { evidence: app-checked } }",
        "ship: { command: ship, consumes: { evidence: app-checked, file: app-base } }\n"
        "    base: { command: make, produces: { file: app-base } }", 1)
    assert product.count("app-base") == 3
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act
    notes = _job_notes(product)
    text = workflowgen.render(_workflows(product)["release"], manifest=loaded, product="app", source="app.yaml",
                              artifacts=artifactsection.declared(yaml.safe_load(product)))

    # assert
    note = " ".join(notes[releasepipeline.ARTIFACTS_JOB].split())
    assert "'app-base'" in note and "'support ship'" in note and "'support base'" in note, note
    assert "'support' group" in note, note
    assert "app-base" not in notes[workflowgen.RELEASE_JOB]
    comments = " ".join(line.strip().lstrip("#").strip() for line in text.splitlines() if line.strip().startswith("#"))
    assert "'app-base'" in comments, comments


def test_a_release_whose_every_consumed_artifact_is_built_says_nothing_left_out():
    """The note is absent, not empty prose, where nothing was left out."""
    # act
    notes = _job_notes(CLOSURE)

    # assert
    assert "left off the tag" not in notes[workflowgen.RELEASE_JOB]
    assert "left off the tag" not in notes[releasepipeline.ARTIFACTS_JOB]



#: si#1093 review: the evidence is made by `test bin`, which skips CI, in a declared release job through a `derive:`
#: step. `derive:` drops an `unattended: false` leaf, not a `ci: { skip: }` one, so the job runs `test bin`.
_DERIVED_IN_A_DECLARED_JOB = """product: app
words: 2
artifacts:
  app-bin: { kind: file, path: build/app.bin }
  app-checked: { kind: test-result, path: build/test/app.json }
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-release: { kind: release }
ci:
  build:
    tasks:
      bin: { command: make, produces: { file: app-bin } }
  test:
    tasks:
      bin: { command: check, level: system, type: functional, ci: { skip: "needs the release machine" }, produces: { result: app-checked } }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      tag: { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
      all:
        depends_on: [check, notes, tag]
        passes: [tag]
        produces: { release: app-release }
        stop_on_failure: true
        help: "The release."
commands:
  make: { impl: "simplon.test_impls:nullary", help: "Make.", unattended: true, output: { file: { accepts: file } } }
  check: { impl: "simplon.test_impls:nullary", help: "Check.", unattended: true,
           output: { result: { accepts: test-result } } }
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true,
          input: { evidence: { accepts: test-result } } }
support:
  tasks:
    ship: { command: ship, consumes: { evidence: app-checked } }
workflows:
  release:
    exception: "a test fixture"
    jobs:
      ship: { needs: release, runs-on: ubuntu-latest, steps: [{ derive: [test] }, { command: support ship }] }
"""


def test_what_a_derive_step_of_a_declared_release_job_makes_is_not_left_off_the_tag():
    """si#1093 review (F1): render expands a declared job's `derive:` step before `handoff.plan`, so `test bin`
    runs in job `ship` and `support ship` consumes what it made. The walk that finds what release.yml makes itself
    expands it the same way, or the release refuses a workflow that renders."""
    # arrange
    from simplon.manifest import artifactsection
    loaded = manifest_mod.load(_DERIVED_IN_A_DECLARED_JOB, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(_DERIVED_IN_A_DECLARED_JOB)

    # act
    left = releasepipeline.left_off_the_tag(loaded, data)
    text = workflowgen.render(_workflows(_DERIVED_IN_A_DECLARED_JOB)["release"], manifest=loaded, product="app",
                              source="app.yaml", artifacts=artifactsection.declared(data))

    # assert
    assert left == ()
    assert "./app.sh test bin" in text, text


# --- si#786: a rollout starts after a kernel-derived release -------------------------------------------------

#: The environment a rollout reaches, and the rollout itself without `on:` (Marco, 2026-12-07, option A).
ROLLOUT = """carriers:
  hausportainer: { portainer: { url_from: PORTAINER } }
cd:
  default: test
  deploy:
    tasks:
      up: { command: "deploy:up" }
  environments:
    test: { backend: portainer, carrier: hausportainer, stack: app-test, repository: { url: github.com/me/app },
            deploys: latest }
workflows:
  rollout:
    path: .github/workflows/deploy.yml
    runner: { kind: github-ubuntu }
    flow: [{ to: test }]
"""

#: A product without a ReleaseTask: nothing derives a release that could start its rollout.
NO_RELEASE = """
product: app
words: 2
commands:
  gate: { impl: "simplon.test_impls:nullary", help: "Gate.", unattended: true }
ci:
  test:
    tasks:
      gate: { command: gate, level: system, type: functional }
"""

#: A job declared beside the release, which the dispatch waits for.
BESIDE = """workflows:
  release:
    exception: a test fixture
    jobs:
      publish:
        needs: release
        runs-on: ubuntu-latest
        steps: [{ run: echo published }]
"""


def test_a_derived_release_beside_a_rollout_dispatches_it_last_on_the_tag():
    """GitHub starts no workflow for an event the run's GITHUB_TOKEN created, except `workflow_dispatch` (si#365,
    measured). So the release ends with a job that dispatches the rollout on the tag it pushed: after the release
    job and every job declared beside it, skipped on a rehearsal, with `actions: write` and nothing else."""
    # arrange
    extra = ROLLOUT.replace("workflows:\n", BESIDE)

    # act
    jobs = _rendered(extra=extra)["jobs"]

    # assert
    assert list(jobs) == ["release", "publish", releasepipeline.ROLLOUT_JOB]
    job = jobs[releasepipeline.ROLLOUT_JOB]
    assert job["needs"] == ["release", "publish"]
    assert job["if"] == "${{ !inputs.dry_run }}"
    assert job["permissions"] == {"actions": "write"}
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] == releasepipeline.ROLLOUT_TIMEOUT_MINUTES
    assert job["env"] == {"RELEASE_VERSION": "${{ inputs.version }}"}
    (step,) = job["steps"]
    assert step["env"] == {"GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
    assert 'gh workflow run deploy.yml --repo "$GITHUB_REPOSITORY" --ref "$RELEASE_VERSION"' in step["run"]
    assert "${{" not in step["run"]


def test_the_rollout_dispatch_takes_no_checkout_and_starts_no_container():
    # act
    job = next(j for j in _workflows(extra=ROLLOUT)["release"].jobs if j.name == releasepipeline.ROLLOUT_JOB)
    doc = _rendered(extra=ROLLOUT)["jobs"][releasepipeline.ROLLOUT_JOB]

    # assert
    assert not job.checkout and not job.reap
    assert doc["needs"] == "release"
    assert [step.get("uses") for step in doc["steps"]] == [None]


def test_a_release_without_a_rollout_derives_no_dispatch():
    # act
    jobs = _rendered()["jobs"]

    # assert
    assert list(jobs) == ["release"]
    assert all(job["permissions"].get("actions") != "write" for job in jobs.values())


def test_a_rollout_without_on_beside_a_derived_release_is_started_by_dispatch():
    """The product need not write `on:` for the trigger the release uses."""
    # act
    rollout = _workflows(extra=ROLLOUT)["rollout"]

    # assert
    assert rollout.on == {"workflow_dispatch": None}
    assert "si#786" in rollout.note


def test_the_dispatched_rollout_renders_with_the_dispatch_as_its_trigger():
    # arrange
    text = RELEASED + ROLLOUT
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(text)

    # act
    doc = yaml.safe_load(workflowgen.render(_workflows(extra=ROLLOUT)["rollout"], manifest=loaded, product="app",
                                            source="app.yaml", environments=data, artifacts={}))

    # assert
    assert doc[True] == {"workflow_dispatch": None}
    assert list(doc["jobs"]) == ["deploy-test"]


@pytest.mark.parametrize("on, expected", [
    ("[push]", {"push": None, "workflow_dispatch": None}),
    ("push", {"push": None, "workflow_dispatch": None}),
    ("{ schedule: [{ cron: '0 3 * * *' }] }", {"schedule": [{"cron": "0 3 * * *"}], "workflow_dispatch": None}),
    ("{ workflow_dispatch: { inputs: { why: { type: string } } } }",
     {"workflow_dispatch": {"inputs": {"why": {"type": "string"}}}}),
], ids=["list", "word", "mapping", "own-dispatch"])
def test_a_rollouts_own_on_is_kept_and_the_dispatch_added(on, expected):
    """A product-written `on:` still composes as an Exception (spec section 6.3, si#864): what it wrote is kept,
    and the dispatch the release needs is added where it is missing."""
    # arrange
    extra = ROLLOUT.replace("    flow:", f"    exception: ours\n    on: {on}\n    flow:")

    # act
    rollout = _workflows(extra=extra)["rollout"]

    # assert
    assert rollout.on == expected


def test_a_rollout_without_on_and_without_a_derived_release_is_refused():
    """The CI default is for a workflow that CHECKS. A rollout deploys, and one started by every pull request
    would deploy code nobody reviewed - so where no derived release dispatches it, its start is still the
    product's statement."""
    # arrange
    text = NO_RELEASE + ROLLOUT
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act / assert
    with pytest.raises(ValueError, match="declares no `on:` trigger.*no ReleaseTask"):
        cipipeline.workflows(loaded, yaml.safe_load(text), product="app")


def test_a_rollout_without_on_beside_a_handwritten_release_is_refused():
    # arrange
    text = PRODUCT + ROLLOUT.replace("workflows:\n", "workflows:\n  release: { exception: \"ours\" }\n")
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act / assert
    with pytest.raises(ValueError, match="declares no `on:` trigger.*exception"):
        cipipeline.workflows(loaded, yaml.safe_load(text), product="app")


def test_a_declared_release_job_named_like_the_dispatch_is_refused_beside_a_rollout():
    # arrange
    extra = ROLLOUT.replace("workflows:\n", BESIDE.replace("publish:", f"{releasepipeline.ROLLOUT_JOB}:"))

    # act / assert
    with pytest.raises(ValueError, match=f"declares a job '{releasepipeline.ROLLOUT_JOB}'"):
        _workflows(extra=extra)


def test_a_declared_release_job_named_like_the_dispatch_is_kept_without_a_rollout():
    """Only a derived job of that name collides; without a rollout the name is free."""
    # act
    jobs = _rendered(extra=BESIDE.replace("publish:", f"{releasepipeline.ROLLOUT_JOB}:"))["jobs"]

    # assert
    assert list(jobs) == ["release", releasepipeline.ROLLOUT_JOB]


def test_the_release_jobs_scopes_are_the_union_of_its_tasks_scopes():
    """si#984: the release job carries `contents: read` and the scopes the catalogue gives the tasks it runs
    (`artifactschema.PERMISSIONS`), no constant set. This aggregate pushes no image, so no `packages:`."""
    # act
    doc = _rendered()

    # assert
    assert doc["jobs"]["release"]["permissions"] == {"contents": "write", "actions": "read"}


def test_a_release_without_a_task_that_writes_keeps_contents_read():
    """si#984: the kernel's own steps (checkout, cut, stamp) need no write; only a task's scope raises one."""
    # arrange
    product = (RELEASED.replace('      tag: { command: "release:tag", consumes: { release-notes: app-notes }, '
                               'produces: { tag: app-tag } }\n', "")
               .replace("depends_on: [check, notes, tag]", "depends_on: [check, notes]")
               .replace("  app-tag: { kind: tag }\n", ""))

    # act
    doc = _rendered(product)

    # assert
    assert doc["jobs"]["release"]["permissions"] == {"contents": "read", "actions": "read"}


def test_a_workflow_scope_never_lowers_a_scope_a_task_needs():
    """si#984: the job's block is the workflow's default raised by its tasks' scopes; a higher level wins either
    way, so a workflow-level `actions: write` is not lowered to `release:check`'s `actions: read`."""
    # act
    doc = _rendered(extra="workflows:\n  release:\n    permissions: { actions: write, contents: read }\n")

    # assert
    assert doc["jobs"]["release"]["permissions"] == {"actions": "write", "contents": "write"}


# --- si#899: a derived release beside a ci.yml and a gate file the product keeps --------------------------------

#: netctl's shape (si#899, measured on netctl main 6db62ed2): ci.yml and lab.yml stay hand-written as counted
#: exceptions, and the release builds and publishes its images in the `release` job itself, with the run's token.
#: `pinned_rc` takes `tag`, as netctl's package and publish would, so the kernel hands them the version.
OWN_CI_AND_LAB = """
product: app
words: 2
commands:
  web-layout: { impl: "simplon.test_impls:nullary", unattended: true }
  setup: { impl: "simplon.test_impls:nullary", unattended: true }
  package: { impl: "simplon.test_impls:pinned_rc", unattended: true }
  publish: { impl: "simplon.test_impls:pinned_rc", unattended: true, publishes: true, token: github }
artifacts:
  app-tag: { kind: tag }
  app-release: { kind: release }
workflows:
  ci: { exception: "the product's own push gate; the release reads it by its file name" }
  lab: { exception: "the product's own lab gate on pull requests; not part of the release" }
  release: { permissions: { contents: read, packages: write } }
support:
  tasks:
    install: { command: setup, override: true, help: "The product's own install." }
ci:
  prepare: [support install]
  build:
    tasks:
      web-layout: { command: web-layout, help: "The layout the web image copies." }
  release:
    tasks:
      check: { command: "release:check" }
      tag: { command: "release:tag", produces: { tag: app-tag } }
      package: { command: package, help: "Build the registry-tagged images." }
      publish: { command: publish, help: "Push them." }
      all:
        depends_on: [release check, release tag, web-layout, package, publish]
        passes: [tag]
        produces: { release: app-release }
        stop_on_failure: true
        help: "The release."
"""


def test_a_release_is_derived_beside_a_ci_yml_and_a_gate_file_the_product_keeps():
    """si#899: `workflows: ci:` and `workflows: lab:` as `exception:` switch off those two files and nothing else;
    the ReleaseTask still derives release.yml."""
    # act
    files = _workflows(OWN_CI_AND_LAB)

    # assert
    assert not files["ci"].generated and not files["lab"].generated
    assert files["release"].derived and files["release"].release == "release all"


def test_the_derived_release_waits_on_no_gate_file():
    """si#899 (Marco, 2026-12-12): the lab proves the product without hardware on pull requests; the release does
    not depend on it. Dispatch is its only trigger, one job builds and publishes, nothing waits on another
    workflow and nothing names the gate's file."""
    # arrange
    text = OWN_CI_AND_LAB
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act
    rendered = workflowgen.render(_workflows(text)["release"], manifest=loaded, product="app", source="app.yaml",
                                  artifacts={})
    doc = yaml.safe_load(rendered)

    # assert
    assert list(doc[True]) == ["workflow_dispatch"]
    assert list(doc["jobs"]) == ["release"]
    assert "needs" not in doc["jobs"]["release"]
    assert "lab.yml" not in rendered and "workflow_run:" not in rendered
    # no step reaches another workflow: no reusable workflow, no `gh run`/`gh workflow`, no `--workflow`, no
    # workflows API path, and no workflow file named in a script - but the si#1170 commit step, which reads the
    # green runs of ci.yml by that name, the question `release check` asks
    (commit,) = [step for step in doc["jobs"]["release"]["steps"] if step.get("id") == "commit"]
    assert set(re.findall(r"[\w.-]+\.ya?ml\b", commit["run"])) == {"ci.yml"}
    steps = [step for step in doc["jobs"]["release"]["steps"] if step is not commit]
    assert not any(str(step.get("uses", "")).startswith("./") for step in steps)
    scripts = "\n".join(str(step.get("run", "")) for step in steps)
    for reach in ("gh run", "gh workflow", "--workflow", "actions/workflows", "actions/runs", "workflow_dispatch"):
        assert reach not in scripts, reach
    assert not re.search(r"[\w.-]+\.ya?ml\b", scripts), re.findall(r"[\w.-]+\.ya?ml\b", scripts)


def test_the_derived_release_checks_first_then_builds_and_publishes_with_the_version():
    """si#899: `release check` runs before the cut; the build, the package and the publish run in the `release` job
    after the tag, so nothing crosses a job boundary; the publish is skipped on a dry run and gets the run's token;
    each leaf that takes `tag` is handed the version."""
    # act
    steps = _rendered(OWN_CI_AND_LAB)["jobs"]["release"]["steps"]

    # assert
    runs = [step["run"] for step in steps if str(step.get("run", "")).startswith("exec ./app.sh")]
    assert runs == ["exec ./app.sh support install",
                    'exec ./app.sh release check -- "$RELEASE_VERSION"',
                    'exec ./app.sh release tag -- "$RELEASE_VERSION"',
                    "exec ./app.sh build web-layout",
                    'exec ./app.sh release package --tag "$RELEASE_VERSION"',
                    'exec ./app.sh release publish --tag "$RELEASE_VERSION"']
    cut = next(i for i, step in enumerate(steps) if step.get("name") == "Cut the tag in this checkout")
    assert steps.index(next(s for s in steps if s.get("run") == runs[1])) < cut
    assert all(steps.index(next(s for s in steps if s.get("run") == run)) > cut for run in runs[2:])
    publish = next(step for step in steps if step.get("run") == runs[-1])
    assert publish["if"] == "${{ !inputs.dry_run }}"


def test_the_job_token_reaches_check_tag_and_publish_and_no_build_step():
    """si#899 review F4: one job token (contents: write for the tag, packages: write from `workflows: release:
    permissions:`, actions: read for the check) reaches the three `token: github` commands - `release check`,
    `release tag`, `release publish` - and no other step: not the build, the package or the product's install."""
    # act
    job = _rendered(OWN_CI_AND_LAB)["jobs"]["release"]
    steps = job["steps"]

    # assert
    # si#1170: the commit step asks GitHub for the green ci.yml runs with the same token, as `gh`'s GH_TOKEN
    assert [step["env"]["GH_TOKEN"] for step in steps if step.get("id") == "commit"] == ["${{ secrets.GITHUB_TOKEN }}"]
    tokened = sorted(step["run"] for step in steps
                     if "GITHUB_TOKEN" in str(step.get("env", {})) and step.get("id") != "commit")
    assert tokened == ['exec ./app.sh release check -- "$RELEASE_VERSION"',
                       'exec ./app.sh release publish --tag "$RELEASE_VERSION"',
                       'exec ./app.sh release tag -- "$RELEASE_VERSION"']
    assert job["permissions"] == {"contents": "write", "packages": "write", "actions": "read"}
    for words in ("support install", "build web-layout", "release package"):
        (step,) = [s for s in steps if str(s.get("run", "")).startswith(f"exec ./app.sh {words}")]
        assert "env" not in step and "secrets." not in str(step), words



# --- si#1183: a rehearsal reads the image it built, the real run the one it pushed -----------------------------
# `release:image` publishes, so a rehearsal skips it, and a `build:image-file` after it handed the version read the
# registry, where nothing was pushed: red on the default dispatch whatever the order (si#1182 holds the order).

IMAGE_FILE = """
product: app
words: 2
artifacts:
  app: { kind: image, registry: ghcr.io, repository: o/app, dockerfile: Dockerfile, context: ., platforms: [linux/amd64] }
  app-checked: { kind: test-result, path: build/test/app.json }
  app-bin: { kind: file, path: build/release/app, platform: linux/amd64 }
  app-bin-checked: { kind: test-result, path: build/test/app-bin.json }
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-release: { kind: release }
ci:
  build:
    tasks:
      image: { command: "build:image", produces: { image: app }, unattended: true }
      bin: { command: "build:image-file", consumes: { image: app }, produces: { file: app-bin }, with: { inside: /app__PIN__ } }
  test:
    tasks:
      image: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked } }
      bin: { command: "test:file", level: system, consumes: { file: app-bin }, produces: { test-result: app-bin-checked }, with: { timeout: 60 } }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      ship: { command: "release:image", consumes: { image: app, evidence: [app-checked] } }
      tag: { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
      all:
        depends_on: [check, notes, build image, test image, ship, build bin, test bin, tag]
        passes: [tag]
        produces: { release: app-release }
        stop_on_failure: true
        help: "The release."
"""


def _release_runs(pin: str = "") -> list[tuple[str, str]]:
    doc = _rendered(IMAGE_FILE.replace("__PIN__", pin))
    return [(step.get("if", ""), step["run"]) for step in doc["jobs"]["release"]["steps"]
            if "./app.sh" in str(step.get("run", ""))]


def test_a_rehearsal_copies_the_file_out_of_the_build_and_the_real_run_out_of_the_push():
    # act
    runs = _release_runs()

    # assert: the push is skipped on a rehearsal, and the copy after it reads what is there on each branch
    assert ("${{ !inputs.dry_run }}", 'exec ./app.sh release ship --tag "$RELEASE_VERSION"') in runs
    copies = [each for each in runs if "build bin" in each[1]]
    assert copies == [
        ("${{ inputs.dry_run }}", 'exec ./app.sh build bin --tag "$RELEASE_VERSION" --source local'),
        ("${{ !inputs.dry_run }}", 'exec ./app.sh build bin --tag "$RELEASE_VERSION" --source registry')]
    # the file's test runs on both branches, after the copy each made
    assert ("", 'exec ./app.sh test bin --tag "$RELEASE_VERSION"') in runs
    assert runs.index(copies[-1]) < runs.index(("", 'exec ./app.sh test bin --tag "$RELEASE_VERSION"'))


def test_the_copy_that_reads_the_registry_carries_the_runs_token():
    # si#1276: cleon-firn's v0.2.0 copy out of its private package read anonymously and answered 401, because
    # `build:image-file` declared no `token: github` and the derived step was handed no GITHUB_TOKEN.

    # act
    doc = _rendered(IMAGE_FILE.replace("__PIN__", ""))

    # assert
    (step,) = [s for s in doc["jobs"]["release"]["steps"]
               if str(s.get("run", "")).endswith("build bin --tag \"$RELEASE_VERSION\" --source registry")]
    assert step.get("env", {}).get("GITHUB_TOKEN") == "${{ secrets.GITHUB_TOKEN }}"


def test_a_job_whose_only_reader_of_packages_is_the_copy_may_read_them():
    # arrange: si#1276 - a copy of a published image (bound by `with:`) and nothing else that reads packages, so
    # no `build:image` or `release:image` in the job lends it the scope
    text = """
product: app
words: 2
artifacts:
  app: { kind: image, registry: ghcr.io, repository: o/app, dockerfile: Dockerfile, context: ., platforms: [linux/amd64] }
  app-bin: { kind: file, path: build/release/app, platform: linux/amd64 }
ci:
  build:
    tasks:
      bin: { command: "build:image-file", with: { name: app, file: app-bin, inside: /app, tag: v1.0.0 }, unattended: true }
"""
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act
    doc = yaml.safe_load(workflowgen.render(_workflows(text)["ci"], manifest=loaded, product="app", source="app.yaml",
                                            artifacts=artifactsection.declared(yaml.safe_load(text))))

    # assert: a read, never more, and the step that reads carries the token
    assert doc["jobs"]["ci"]["permissions"] == {"contents": "read", "packages": "read"}
    (step,) = [s for s in doc["jobs"]["ci"]["steps"] if s.get("run") == "exec ./app.sh build bin"]
    assert step["env"] == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}


@pytest.mark.parametrize("pin", [", source: local", ", tag: v1.0.0"], ids=["source-local", "tag-pinned"])
def test_a_copy_that_does_not_read_the_handed_tag_from_the_registry_runs_once(pin):
    # act
    runs = _release_runs(pin)

    # assert: `with:` decided where it reads, so nothing is bound per branch
    copies = [each for each in runs if "build bin" in each[1]]
    assert len(copies) == 1 and copies[0][0] == "" and "--source" not in copies[0][1]


def test_a_copy_of_an_image_the_plan_does_not_push_runs_once():
    # arrange: the image is published by nothing in this plan, so the registry is where it is on either branch
    text = (IMAGE_FILE.replace("__PIN__", "").replace(" ship, build bin,", " build bin,")
            .replace('      ship: { command: "release:image", consumes: { image: app, evidence: [app-checked] } }\n', ""))

    # act
    doc = _rendered(text)

    # assert
    copies = [step for step in doc["jobs"]["release"]["steps"] if "build bin" in str(step.get("run", ""))]
    assert len(copies) == 1 and "if" not in copies[0] and "--source" not in copies[0]["run"]


def test_the_branch_values_are_the_ones_the_body_and_the_load_read():
    # A second source for two strings: the body's sources, and the pin `ports._check_plan_order` lets stand.
    from simplon.manifest import ports
    from simplon.tasks import imagefile

    name, dry, wet = releasepipeline.REHEARSED_FROM_THE_BUILD[imagefile.COORDINATE]
    assert (dry, wet) == (imagefile.SOURCE_LOCAL, imagefile.SOURCE_REGISTRY)
    assert ports.READS_THE_BUILD == (name, imagefile.SOURCE_LOCAL)
    assert ports.READS_THE_PUBLISHED_COORDINATE == imagefile.COORDINATE
    assert releasepipeline.PUBLISHER_AND_PORT[0] == ports.PUBLISHES_THE_IMAGE_COORDINATE


# --- si#1234: the derived release asks ci.yml for its verdict, so a workflow must stand at that file name ---------

def test_a_release_with_no_leaf_for_ci_yml_is_refused_naming_the_way_out():
    # arrange: a ReleaseTask, and `ci build` / `ci test` hold no unattended leaf, so no ci.yml is derived

    # act / assert
    with pytest.raises(ValueError, match=r"'release all' derives release.yml, which asks "
                                         r"\.github/workflows/ci\.yml.*no workflow is written there.*"
                                         r"`unattended: true` under `ci build` or `ci test`"):
        _workflows(PRODUCT)


def test_a_release_beside_a_ci_entry_at_another_path_is_refused_naming_the_way_out():
    # arrange: the product's own push CI, at another file name than the one the release asks
    extra = 'workflows:\n  ci: { path: .github/workflows/build.yml, exception: "ours" }\n'

    # act / assert
    with pytest.raises(ValueError, match=r"`workflows: ci:` writes \.github/workflows/build\.yml.*"
                                         r"Take `path:` off"):
        _workflows(_with_a_ci_leaf(PRODUCT), extra)


@pytest.mark.parametrize("product, extra", [
    (_with_a_ci_leaf(PRODUCT), ""),
    (PRODUCT, 'workflows:\n  ci: { exception: "ours" }\n'),
    (PRODUCT, 'workflows:\n  push: { path: .github/workflows/ci.yml, exception: "ours" }\n'),
], ids=["derived-ci-yml", "own-ci-yml", "own-ci-yml-under-another-key"])
def test_a_release_with_a_workflow_at_ci_yml_derives(product, extra):
    # act
    workflows = _workflows(product, extra)

    # assert
    assert workflows["release"].derived
    assert any(w.path == ".github/workflows/ci.yml" for w in workflows.values())


def test_a_handwritten_release_needs_no_ci_yml_from_the_kernel():
    # arrange: no release.yml is derived, so nothing derived asks ci.yml
    extra = 'workflows:\n  release: { exception: "ours" }\n'

    # act
    workflows = _workflows(PRODUCT, extra)

    # assert
    assert not workflows["release"].derived and "ci" not in workflows


def test_a_release_beside_a_handwritten_ci_yml_nobody_declares_derives(tmp_path):
    # arrange: no ci leaf and no `workflows: ci:`, but the product's own ci.yml is on disk; GitHub runs it, and its
    # runs are the ones the release asks
    from simplon.tasks import workflows as workflows_task
    own = tmp_path / ".github" / "workflows" / "ci.yml"
    own.parent.mkdir(parents=True)
    own.write_text("on: push\njobs: {}\n", encoding="utf-8")
    loaded = manifest_mod.load(PRODUCT, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act
    derived = workflows_task.assemble(loaded, yaml.safe_load(PRODUCT), product="app", root=tmp_path)

    # assert
    assert [w.key for w in derived] == ["release"]


def test_a_release_beside_no_ci_yml_on_disk_is_still_refused(tmp_path):
    # arrange: the same checkout without the file
    from simplon.tasks import workflows as workflows_task
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    loaded = manifest_mod.load(PRODUCT, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    # act / assert
    with pytest.raises(ValueError, match=r"no workflow is written there and none is on disk"):
        workflows_task.assemble(loaded, yaml.safe_load(PRODUCT), product="app", root=tmp_path)


def test_a_ci_entry_spelt_with_a_leading_dot_slash_speaks_for_the_release():
    # arrange: `_check_path` accepts `./`, and GitHub reads the same file
    extra = 'workflows:\n  ci: { path: ./.github/workflows/ci.yml, exception: "ours" }\n'

    # act
    workflows = _workflows(PRODUCT, extra)

    # assert
    assert workflows["release"].derived
