"""si#916 (Marco, 2026-12-08, option 1), first slice: the release derives one promotion job per publishing command
of the release group that the release aggregate does not plan and no declared job runs.

The job is named after the command, `needs:` the jobs that make what it consumes, and carries `contents: read` and
the token scopes the catalogue gives its task (`artifactschema.PERMISSIONS`, generated from tasks.firn). The shape
is firn's: `release open-vsx` outside `release all`, publishing the .vsix and its test record the release built.

AAA throughout.
"""
import json
import os
import re
import subprocess

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.model import artifactschema
from simplon.tasks import cipipeline, homebrewbinary, releasepipeline, workflowgen

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

_DIGEST = "a" * 64

_HEAD = f"""
product: app
words: 2
artifacts:
  ext:
    kind: vsix
    path: build/ext.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
  ext-check: {{ kind: test-result, path: build/test/ext.json }}
  app-notes: {{ kind: release-notes, path: build/release/notes.md }}
  app-tag: {{ kind: tag }}
  app-gh: {{ kind: github-release }}
  app-release: {{ kind: release }}
ci:
  build:
    tasks:
      extension: {{ command: "build:vsix-pack", produces: {{ vsix: ext }} }}
  test:
    tasks:
      vsix: {{ command: "test:vsix", level: system, consumes: {{ vsix: ext }}, produces: {{ test-result: ext-check }} }}
  release:
    tasks:
      check: {{ command: "release:check" }}
      notes: {{ command: "release:notes", produces: {{ release-notes: app-notes }} }}
      open-vsx: {{ command: "release:open-vsx", consumes: {{ vsix: ext, evidence: [ext-check] }},
                   env: {{ pass: [OVSX_PAT] }} }}
      tag: {{ command: "release:tag", consumes: {{ release-notes: app-notes }}, produces: {{ tag: app-tag }} }}
      gh-publish: {{ command: "release:github-publish", produces: {{ github-release: app-gh }} }}
"""

#: firn's shape: the extension is built and checked by members of the aggregate, `open-vsx` is no member.
_FIRN_SHAPE = "check, notes, extension, vsix, tag, gh-publish"


def _product(members: str = _FIRN_SHAPE, tail: str = "") -> str:
    return _HEAD + (f"      all: {{ depends_on: [{members}], passes: [tag], produces: {{ release: app-release }},\n"
                    f"              stop_on_failure: true, help: 'The release.' }}\n") + tail


def _load(text: str):
    return manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


def _rendered(text: str) -> str:
    loaded = _load(text)
    data = yaml.safe_load(text)
    entry = {w.key: w for w in cipipeline.workflows(loaded, data, product="app")}["release"]
    return workflowgen.render(entry, manifest=loaded, product="app", source="app.yaml",
                              artifacts=artifactsection.declared(data))


def _jobs(text: str) -> dict:
    return yaml.safe_load(_rendered(text))["jobs"]


def _named(job: dict) -> list[str]:
    return [step.get("name") or step.get("run") or step.get("uses") for step in job["steps"]]


# --- (a) the catalogue carries the scopes -------------------------------------------------------------------


def test_the_catalogue_gives_each_release_task_its_scopes():
    # act
    scopes = artifactschema.PERMISSIONS

    # assert: Marco's decision - release:image packages, the github-* tasks contents; none for open-vsx and the tap
    assert scopes["release:image"] == {"packages": "write"}
    assert all(scopes[f"release:github-{name}"] == {"contents": "write"}
               for name in ("draft", "attach", "publish"))
    # `release:github-unpublished` only reads a published release (GET /releases/tags/{tag}, a 404 is "draft or
    # none"), which the `contents: read` every derived job has already covers; it writes nothing.
    assert "release:github-unpublished" not in scopes
    assert "release:open-vsx" not in scopes
    assert "release:homebrew-tap" not in scopes


# --- (b) one promotion job per publishing command outside the aggregate -------------------------------------


def test_a_publishing_command_outside_the_aggregate_gets_a_job_of_its_own():
    # act
    jobs = _jobs(_product())

    # assert
    assert list(jobs) == ["release", "open-vsx"]
    assert jobs["open-vsx"]["needs"] == "release"
    assert jobs["open-vsx"]["permissions"] == {"contents": "read"}
    assert jobs["open-vsx"]["runs-on"] == jobs["release"]["runs-on"]
    assert jobs["open-vsx"]["timeout-minutes"] == jobs["release"]["timeout-minutes"]
    assert jobs["open-vsx"]["env"]["RELEASE_VERSION"] == "${{ inputs.version }}"
    assert not any("app.sh release open-vsx" in str(step.get("run", "")) for step in jobs["release"]["steps"])


def test_the_promotion_job_rehearses_without_the_secret_and_publishes_with_it():
    # act
    steps = _jobs(_product())["open-vsx"]["steps"]
    runs = [step for step in steps if "app.sh release open-vsx" in str(step.get("run", ""))]

    # assert
    assert [step["if"] for step in runs] == ["${{ inputs.dry_run }}", "${{ !inputs.dry_run }}"]
    assert runs[0]["run"].endswith('release open-vsx --tag "$RELEASE_VERSION" --dry-run')
    assert "env" not in runs[0]
    assert runs[1]["run"].endswith('release open-vsx --tag "$RELEASE_VERSION"')
    assert runs[1]["env"] == {"OVSX_PAT": "${{ secrets.OVSX_PAT }}"}


def test_the_promotion_job_provisions_before_the_token_and_checks_the_tag_first():
    # act
    names = _named(_jobs(_product())["open-vsx"])

    # assert: the order the derived jobs keep (si#718, si#491); the secrets are the release job's (below)
    order = ["Provision the launcher before any step holds a token", "Cut the tag in this checkout",
             "The tag is on origin at this commit"]
    assert [name for name in names if name in order] == order
    assert releasepipeline.PASS_SECRETS_CHECK_NAME not in names
    assert names.index(order[-1]) < max(i for i, name in enumerate(names) if "release open-vsx" in str(name))


def test_the_release_job_checks_the_promotions_secrets_before_the_cut():
    # act: Marco, 2026-12-08 - a missing OVSX_PAT stops the release before the tag, not after it
    steps = _jobs(_product())["release"]["steps"]
    names = _named(_jobs(_product())["release"])
    check = next(step for step in steps if step.get("name") == releasepipeline.PASS_SECRETS_CHECK_NAME)

    # assert
    assert names.index(releasepipeline.PASS_SECRETS_CHECK_NAME) < names.index("Cut the tag in this checkout")
    assert check["env"] == {"SET_OVSX_PAT": "${{ secrets.OVSX_PAT != '' }}"}
    assert "release open-vsx" in check["run"]


def test_without_a_promotion_passing_a_secret_the_release_job_checks_none():
    # arrange: the same product, its promotion passing no secret
    text = _product().replace(",\n                   env: { pass: [OVSX_PAT] }", "")

    # act
    names = _named(_jobs(text)["release"])

    # assert: "nothing to check" is not a check that passes on nothing
    assert releasepipeline.PASS_SECRETS_CHECK_NAME not in names


def test_what_the_release_built_is_handed_to_the_promotion_job():
    # act
    jobs = _jobs(_product())
    uploads = [step["with"]["name"] for step in jobs["release"]["steps"]
               if str(step.get("uses", "")).startswith("actions/upload-artifact")]
    downloads = [step["with"]["name"] for step in jobs["open-vsx"]["steps"]
                 if str(step.get("uses", "")).startswith("actions/download-artifact")]

    # assert
    assert sorted(uploads) == ["ext", "ext-check"]
    assert sorted(downloads) == ["ext", "ext-check"]


def test_a_promotion_whose_input_is_built_on_the_tag_needs_the_artifacts_job():
    # arrange: the build and the check are no members, so `artifacts` builds them on the tag
    text = _product("check, notes, tag, gh-publish")

    # act
    jobs = _jobs(text)

    # assert
    assert list(jobs) == ["release", "artifacts", "open-vsx"]
    assert jobs["open-vsx"]["needs"] == ["release", "artifacts"]   # si#1170: `release` hands on the commit
    assert [leaf.words for leaf in releasepipeline.producers_on_tag(_load(text), yaml.safe_load(text))] == [
        "build extension", "test vsix"]


def test_the_scopes_of_the_promotion_job_are_its_tasks():
    # arrange: the GitHub release published in a job of its own, which its task's scope has to reach
    text = _product("check, notes, extension, vsix, tag")

    # act
    jobs = _jobs(text)

    # assert
    assert jobs["gh-publish"]["permissions"] == {"contents": "write"}


def test_a_task_whose_dry_run_asks_github_is_skipped_on_a_rehearsal():
    # arrange: `release:github-publish` takes a `dry_run` since si#1251, and that dry run asks GitHub and origin, which
    # a promotion rehearsal cannot: it holds no token (si#916)
    text = _product("check, notes, extension, vsix, tag")

    # act
    steps = _jobs(text)["gh-publish"]["steps"]
    runs = [step for step in steps if "app.sh release gh-publish" in str(step.get("run", ""))]

    # assert: skipped as before, and the note says why rather than "takes no `dry_run`", which is no longer true
    assert [step["if"] for step in runs] == ["${{ !inputs.dry_run }}"]
    said = " ".join(_rendered(text).split())
    assert "promotion rehearsal holds no token (si#1251)" in said.replace("# ", "")
    assert "release:github-publish" in releasepipeline.REHEARSED_WITH_A_TOKEN


def test_a_publishing_command_a_declared_job_runs_gets_no_derived_job():
    # arrange: the product still writes the job, as firn does until it deletes it
    tail = """workflows:
  release:
    exception: "a test fixture"
    jobs:
      open-vsx:
        runs-on: ubuntu-latest
        needs: release
        steps:
          - command: release open-vsx
            params: { tag: { env: RELEASE_VERSION } }
            if: "${{ !inputs.dry_run }}"
        env: { RELEASE_VERSION: "${{ inputs.version }}" }
"""
    text = _product(tail=tail)

    # act
    jobs = _jobs(text)

    # assert
    assert [leaf.words for leaf in releasepipeline.promotions(_load(text), yaml.safe_load(text))] == []
    assert list(jobs) == ["release", "open-vsx"]
    assert jobs["open-vsx"]["runs-on"] == "ubuntu-latest"


def test_a_declared_job_running_the_command_as_a_run_line_gets_no_derived_job():
    # arrange: the review of PR #982, Minor 3 - a verbatim `run:` that invokes the launcher runs it too
    tail = """workflows:
  release:
    exception: "a test fixture"
    jobs:
      publish-vsx:
        runs-on: ubuntu-latest
        needs: release
        steps:
          - run: exec ./app.sh release open-vsx --tag "$RELEASE_VERSION"
            if: "${{ !inputs.dry_run }}"
        env: { RELEASE_VERSION: "${{ inputs.version }}" }
"""
    text = _product(tail=tail)

    # act
    jobs = _jobs(text)

    # assert: one publish of the .vsix, not two
    assert releasepipeline.promotions(_load(text), yaml.safe_load(text)) == ()
    assert list(jobs) == ["release", "publish-vsx"]


@pytest.mark.parametrize("script", ["echo ./app.sh release open-vsx-mirror", "./app.sh release notes",
                                    "app.sh release open-vsx", "echo 'release open-vsx'",
                                    "echo ./app.sh release open-vsx", "# ./app.sh release open-vsx",
                                    "true  # ./app.sh release open-vsx",
                                    'echo "run ./app.sh release open-vsx by hand"',
                                    "exec ./app.sh release open-vsx --tag v1 --dry-run",
                                    "set -e\n./app.sh release open-vsx --dry-run || exit 1"])
def test_a_run_line_that_does_not_invoke_the_command_does_not_claim_it(script):
    # arrange: another command, a longer name, no launcher, no launcher path, the command only mentioned (an
    # argument, a comment), or a rehearsal only - each would drop the promotion with nothing publishing it
    tail = f"""workflows:
  release:
    exception: "a test fixture"
    jobs:
      other:
        runs-on: ubuntu-latest
        steps:
          - run: {json.dumps(script)}
"""
    text = _product(tail=tail)

    # act
    promoted = releasepipeline.promotions(_load(text), yaml.safe_load(text))

    # assert
    assert [leaf.words for leaf in promoted] == ["release open-vsx"]


@pytest.mark.parametrize("script", ["./app.sh release open-vsx", "cd ext && ./app.sh release open-vsx",
                                    "set -e\n  ./app.sh release open-vsx --tag v1 || exit 1",
                                    "if [ -n \"$X\" ]; then exec ./app.sh release open-vsx; fi"])
def test_a_run_line_that_invokes_the_command_claims_it(script):
    # arrange: the launcher in command position, at the start of a line or after a shell separator
    tail = f"""workflows:
  release:
    exception: "a test fixture"
    jobs:
      other:
        runs-on: ubuntu-latest
        steps:
          - run: {json.dumps(script)}
"""
    text = _product(tail=tail)

    # act
    promoted = releasepipeline.promotions(_load(text), yaml.safe_load(text))

    # assert
    assert promoted == ()


def test_a_publishing_command_that_needs_a_person_gets_no_job_and_a_note():
    # arrange: Marco, 2026-12-08 - no derived job and no refusal; release.yml names it
    text = _product().replace("env: { pass: [OVSX_PAT] } }", "env: { pass: [OVSX_PAT] }, unattended: false }")
    assert "unattended: false" in text
    loaded, data = _load(text), yaml.safe_load(text)

    # act
    jobs = _jobs(text)
    comments = " ".join(line.strip().lstrip("#").strip() for line in _rendered(text).splitlines()
                        if line.strip().startswith("#"))

    # assert
    assert list(jobs) == ["release"]
    assert releasepipeline.promotions(loaded, data) == ()
    assert [leaf.words for leaf in releasepipeline.left_to_a_person(loaded, data)] == ["release open-vsx"]
    assert "si#916: 'release open-vsx' publishes and runs in no job of this workflow" in comments
    assert "it declares `unattended: false`, so it needs a person" in comments
    # its secret is no longer the release's to check: nothing in release.yml hands it OVSX_PAT
    assert releasepipeline.PASS_SECRETS_CHECK_NAME not in _named(jobs["release"])


def test_a_declared_job_taking_the_promotions_name_is_refused():
    # arrange
    tail = """workflows:
  release:
    exception: "a test fixture"
    jobs:
      open-vsx:
        runs-on: ubuntu-latest
        steps:
          - run: echo something else
"""

    # act / assert
    with pytest.raises(ValueError, match=r"derives a job 'open-vsx' for it \(si#916\), and release.yml already has"):
        _jobs(_product(tail=tail))


# --- si#986: a release with both promotions and a rollout -----------------------------------------------------

#: A rollout beside the release (si#786): the release derives a `rollout` job that dispatches it.
_ROLLOUT = """carriers:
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


def _release_entry(text: str) -> workflowgen.Workflow:
    return {w.key: w for w in cipipeline.workflows(_load(text), yaml.safe_load(text), product="app")}["release"]


def test_a_release_with_a_promotion_and_a_rollout_lists_each_job_once():
    """si#786 and si#916 met first in the merge of #982: the `rollout` job is derived, and is no promotion."""
    # act
    entry = _release_entry(_product(tail=_ROLLOUT))
    jobs = _jobs(_product(tail=_ROLLOUT))

    # assert: the converter's list, where a duplicate would show (the rendered mapping keeps one of two)
    assert [job.name for job in entry.jobs] == ["release", "open-vsx", releasepipeline.ROLLOUT_JOB]
    assert list(jobs) == ["release", "open-vsx", releasepipeline.ROLLOUT_JOB]
    assert jobs["open-vsx"]["needs"] == "release"
    assert jobs[releasepipeline.ROLLOUT_JOB]["needs"] == "release"
    rollout = next(job for job in entry.jobs if job.name == releasepipeline.ROLLOUT_JOB)
    assert "si#786" in rollout.note and "si#916" not in rollout.note


@pytest.mark.parametrize("push, own", [
    ('command: "release:image", consumes: { image: app-image, evidence: [app-image-check] }', ""),   # what a deployment fetches
    ("command: push, help: Push.",                                      # a command of the product, which does not say
     'commands:\n  push: { impl: "simplon.test_impls:nullary", help: Push., unattended: true, publishes: true }\n'),
], ids=["image", "unsaid"])
def test_a_rollout_waits_for_every_job_that_publishes_what_it_can_deploy(push, own):
    """si#1495: the rollout started while the images were queued, and deployed the version before."""
    # arrange
    text = _product(tail=_ROLLOUT).replace("      open-vsx: {", f"      push: {{ {push} }}\n      open-vsx: {{")
    text = text.replace("artifacts:\n", (
        own + "artifacts:\n  app-image: { kind: image, registry: ghcr.io/me, repository: app, context: . }\n"
        "  app-image-check: { kind: test-result, path: build/test/image.json }\n"), 1)
    text = text.replace("      vsix: { command: \"test:vsix\"", (
        "      image: { command: \"test:image\", level: system, consumes: { image: app-image }, "
        "produces: { test-result: app-image-check }, with: { expect: ok } }\n      vsix: { command: \"test:vsix\""))

    # act
    jobs = _jobs(text)

    # assert: never for the marketplace's package, whose failure is not the deployment's
    assert {"push", "open-vsx"} < set(jobs)
    assert jobs[releasepipeline.ROLLOUT_JOB]["needs"] == ["release", "push"]


def _named_like(name: str) -> str:
    """The firn shape with `open-vsx` renamed `name`: a promotion whose job would take that key."""
    return _product().replace("      open-vsx: {", f"      {name}: {{")


@pytest.mark.parametrize(("name", "tail", "what"), [
    (releasepipeline.ROLLOUT_JOB, _ROLLOUT, "dispatches the rollout"),
    (workflowgen.RELEASE_JOB, "", "cuts the release"),
], ids=["rollout", "release"])
def test_a_promotion_named_like_a_derived_job_is_refused(name, tail, what):
    """GitHub keeps one of two jobs of one name, so one of them would silently not run. The way out is the
    product's: rename the command, or run it in a job declared under `workflows: release:`."""
    # act / assert
    with pytest.raises(ValueError, match=rf"derives a job '{name}' for it \(si#916\), and '{name}' is the "
                                         rf"derived job that {what} - rename the command"):
        _jobs(_named_like(name) + tail)


@pytest.mark.parametrize("name", [releasepipeline.ROLLOUT_JOB, releasepipeline.ARTIFACTS_JOB,
                                  releasepipeline.DOCS_JOB, releasepipeline.PAGES_JOB])
def test_a_promotion_named_like_a_job_not_derived_here_is_kept_as_a_promotion(name):
    """Only a derived job of that name collides; where the kernel derives none, the name is free - and the job is
    a promotion all the way: its secret checked before the cut, its note the promotion's (si#986 review: a
    name-based reading gave it an empty secrets check and the rollout's, website's or artifacts' note)."""
    # act
    rendered = _rendered(_named_like(name))
    jobs = yaml.safe_load(rendered)["jobs"]

    # assert
    assert list(jobs) == ["release", name]
    assert f"release {name}" in str(jobs[name]["steps"])
    check = next(step for step in jobs["release"]["steps"] if step.get("name") == releasepipeline.PASS_SECRETS_CHECK_NAME)
    assert "SET_OVSX_PAT" in check["env"]
    assert f"si#916: `release {name}` promotes what this run built" in rendered
    assert rendered.count("si#916, on a REHEARSAL only: the release job's own cut") == 1


# --- si#1064: a promotion job's own time limit -----------------------------------------------------------------


def _timed(minutes: object = 30, key: str = "timeout_minutes") -> str:
    """The firn shape with `ci: { <key>: <minutes> }` on `release open-vsx`."""
    text = _product().replace("env: { pass: [OVSX_PAT] } }", f"env: {{ pass: [OVSX_PAT] }}, ci: {{ {key}: {minutes} }} }}")
    assert f"ci: {{ {key}: {minutes} }}" in text
    return text


def test_a_promotions_own_time_limit_is_its_jobs():
    """firn's `open-vsx` had 30 minutes in its declared job and got the release job's 120 once derived (firn#1549):
    a hung read-back held the one self-hosted runner four times as long. The promoting command's `ci: {
    timeout_minutes: }` is its job's, and the `release` job keeps its own."""
    # act
    jobs = _jobs(_timed(30))

    # assert
    assert jobs["open-vsx"]["timeout-minutes"] == 30
    assert jobs["release"]["timeout-minutes"] == workflowgen.RELEASE_TIMEOUT_MINUTES


@pytest.mark.parametrize("value", [0, -5, "thirty", 1.5])
def test_a_promotion_limit_that_is_no_positive_whole_number_is_refused(value):
    # act / assert: the reader every `timeout_minutes:` takes
    with pytest.raises(ValueError, match=r"`ci: timeout_minutes:` is a positive whole number of minutes"):
        _load(_timed(value))


def test_another_ci_key_on_a_publishing_command_of_the_release_group_is_refused():
    """Only the time limit shapes a promotion job: its machine is the release job's, and a CI key would shape
    nothing, since a derived CI never runs a command of the release group."""
    # act / assert
    with pytest.raises(ValueError, match=r"declares `ci: emulates:`, and a publishing command of `ci release` "
                                         r"holds `ci: timeout_minutes:` alone, the time limit of the job derived"):
        _load(_timed("[linux/arm64]", key="emulates"))


def test_a_time_limit_on_a_release_command_that_does_not_publish_is_still_refused():
    # arrange: `release notes` publishes nothing, so no promotion job is ever derived for it
    text = _product().replace('notes: { command: "release:notes",', 'notes: { command: "release:notes", '
                                                                 'ci: { timeout_minutes: 30 },')
    assert "ci: { timeout_minutes: 30 }" in text

    # act / assert
    with pytest.raises(ValueError, match=r"a derived CI runs only the leaves under `ci build` and"):
        _load(text)


_DECLARED_JOB = """workflows:
  release:
    exception: "a test fixture"
    jobs:
      publish-vsx:
        runs-on: ubuntu-latest
        needs: release
        steps:
          - command: release open-vsx
            params: { tag: { env: RELEASE_VERSION } }
            if: "${{ !inputs.dry_run }}"
        env: { RELEASE_VERSION: "${{ inputs.version }}" }
"""


@pytest.mark.parametrize(("change", "why"), [
    (lambda text: text.replace("check, notes, extension, vsix, tag, gh-publish",
                               "check, notes, extension, vsix, open-vsx, tag, gh-publish"),
     "the release aggregate 'release all' plans it, so it runs in the `release` job"),
    (lambda text: text + _DECLARED_JOB, "a job declared under `workflows: release:` runs it"),
    (lambda text: text.replace("ci: { timeout_minutes: 30 }", "ci: { timeout_minutes: 30 }, unattended: false"),
     "it declares `unattended: false`, so a person runs it"),
    (lambda text: text + "workflows:\n  release: { exception: ours, path: .github/workflows/release.yml }\n",
     "`workflows: release:` is an `exception:` without jobs, so the kernel derives no release.yml"),
    (lambda text: text.replace("produces: { release: app-release },", ""),
     "this manifest declares no ReleaseTask"),
], ids=["planned", "declared", "unattended-false", "handwritten", "no-release"])
def test_a_promotion_limit_where_no_promotion_job_is_derived_is_refused(change, why):
    """The key shapes only a derived promotion job. Where none is derived for the command, it would shape nothing
    and say nothing: a DIAGNOSIS, with the reason the command has no job of its own."""
    # arrange
    text = change(_timed(30))
    loaded, data = _load(text), yaml.safe_load(text)

    # act / assert
    with pytest.raises(ValueError, match=r"'release open-vsx' declares `ci: timeout_minutes:`, the time limit of "
                                         r"the job the release derives for it \(si#1064\), and no such job is "
                                         r"derived: " + re.escape(why) + r"\. Take the key off"):
        cipipeline.workflows(loaded, data, product="app")


# --- si#1084: the `artifacts` job's own time limit -------------------------------------------------------------

#: The members that leave the extension and its check to `artifacts`, which builds them on the tag.
_ON_TAG = "check, notes, tag, gh-publish"


def _artifacts_timed(minutes: object = 240, members: str = _ON_TAG, release: object = None) -> str:
    """The product with `ci: { artifacts_timeout_minutes: <minutes> }` (and the release job's own limit, where
    given) on the release aggregate `release all`."""
    own = f"timeout_minutes: {release}, " if release is not None else ""
    text = _product(members).replace("stop_on_failure: true,",
                                     f"stop_on_failure: true, ci: {{ {own}artifacts_timeout_minutes: {minutes} }},")
    assert f"artifacts_timeout_minutes: {minutes} }}" in text
    return text


def test_the_artifacts_job_takes_the_release_jobs_limit_when_it_has_none_of_its_own():
    # act
    jobs = _jobs(_product(_ON_TAG))

    # assert: unwritten, nothing changes
    assert jobs["artifacts"]["timeout-minutes"] == jobs["release"]["timeout-minutes"]


def test_the_artifacts_job_takes_its_own_limit_from_the_release_aggregate():
    """firn's `builder` job (build release-builder 57.4 min, test builder-arm64 53.8 min, 1 h 57 min in all in run
    45722147118) stays declared while the `artifacts` job can only take the release job's 120 minutes (si#1084).
    The release aggregate's `ci: { artifacts_timeout_minutes: }` is that job's limit; the `release` job and a
    promotion job keep theirs."""
    # act
    jobs = _jobs(_artifacts_timed(240, release=120))

    # assert
    assert jobs["artifacts"]["timeout-minutes"] == 240
    assert jobs["release"]["timeout-minutes"] == 120
    assert jobs["open-vsx"]["timeout-minutes"] == 120


@pytest.mark.parametrize("value", [0, -5, "thirty", 1.5])
def test_an_artifacts_limit_that_is_no_positive_whole_number_is_refused(value):
    # act / assert: the reader every `timeout_minutes:` takes, naming the key as written
    with pytest.raises(ValueError, match=r"`ci: artifacts_timeout_minutes:` is a positive whole number of minutes"):
        _load(_artifacts_timed(value))


def test_an_artifacts_limit_where_no_artifacts_job_is_derived_is_refused():
    """The key shapes only the derived `artifacts` job. firn's shape today builds everything in `release all`, so
    no `artifacts` job is derived and the key would shape nothing and say nothing: a DIAGNOSIS."""
    # arrange
    text = _artifacts_timed(240, members=_FIRN_SHAPE)
    loaded, data = _load(text), yaml.safe_load(text)

    # act / assert
    with pytest.raises(ValueError, match=r"the release aggregate 'release all' declares `ci: "
                                         r"artifacts_timeout_minutes:`, the time limit of the `artifacts` job "
                                         r"\(si#1084\), and no such job is derived: no CI leaf builds on the tag "
                                         r"what release.yml consumes and does not make itself - release.yml makes "
                                         r"everything it consumes itself\. A producer runs on the tag only when"):
        cipipeline.workflows(loaded, data, product="app")


def _skipped(text: str, *commands: str) -> str:
    """`ci: { skip: }` on each of the named CI leaves of `_HEAD` (`extension`, `vsix`)."""
    for name in commands:
        text = text.replace(f"      {name}: {{ command:", f"      {name}: {{ ci: {{ skip: 'arm64 under QEMU' }}, command:", 1)
        assert f"{name}: {{ ci: {{ skip:" in text
    return text


def test_an_artifacts_limit_whose_every_producer_skips_ci_names_them_in_its_refusal():
    """firn's `build release-builder` and `test builder-arm64` say `ci: { skip: }`, and the tag runs only what
    ci.yml would run, so the key does not reach them. In this shape skipping one producer alone is refused by
    ci.yml or si#1093 first (its consumer would lack the file); with both skipped no `artifacts` job is
    derived, and the refusal names each producer left off the tag and why."""
    # arrange: both producers of what `open-vsx` consumes skip CI
    text = _skipped(_artifacts_timed(240), "extension", "vsix")
    loaded, data = _load(text), yaml.safe_load(text)

    # act / assert
    with pytest.raises(ValueError, match=r"no such job is derived: .*'build extension' builds 'ext' and is left off "
                                         r"the tag \(`ci: \{ skip: \}`: arm64 under QEMU\); 'test vsix' builds "
                                         r"'ext-check' and is left off the tag \(`ci: \{ skip: \}`: arm64 under "
                                         r"QEMU\)\. A producer runs on the tag only when ci.yml would run it"):
        cipipeline.workflows(loaded, data, product="app")


def test_an_artifacts_limit_beside_a_handwritten_release_is_refused():
    # arrange
    text = _artifacts_timed(240) + "workflows:\n  release: { exception: ours, path: .github/workflows/release.yml }\n"
    loaded, data = _load(text), yaml.safe_load(text)

    # act / assert: the reading si#862 gives every key of the release aggregate's `ci:`
    with pytest.raises(ValueError, match=r"the release aggregate 'release all' declares `ci: "
                                         r"artifacts_timeout_minutes:`, and `workflows: release:` is an `exception:` without jobs"):
        cipipeline.workflows(loaded, data, product="app")


# --- si#1093: what a release consumes and nothing on the tag builds, registry or not ------------------------------

#: firn's builder image (firn.yaml on main, 2026-12-10), without its declared `builder` job: `release push-builder`
#: publishes the image for both platforms on both checks' records, outside `release all`, so it is a promotion.
#: `build release-builder` and `test builder-arm64` say `ci: { skip: }`; `build builder` and `test builder` are the
#: amd64 builds and checks ci.yml runs.
_BUILDER = """
product: app
words: 2
artifacts:
  app-builder:
    kind: image
    registry: ghcr.io
    repository: acme/app-builder
    dockerfile: src/pkg/builder/Dockerfile
    context: .
    platforms: [linux/amd64, linux/arm64]
  app-builder-oci: { kind: directory, path: build/oci/app-builder }
  app-builder-check: { kind: test-result, path: build/test/app-builder-check.json }
  app-builder-check-arm64: { kind: test-result, path: build/test/app-builder-check-arm64.json }
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-gh: { kind: github-release }
  app-release: { kind: release }
ci:
  build:
    tasks:
      builder: { command: "build:image", produces: { image: app-builder, archive: app-builder-oci } }
      release-builder:
        ci: { skip: "linux/arm64 under QEMU like `build release-image`" }
        command: "build:image"
        produces: { image: app-builder }
  test:
    tasks:
      builder:
        command: "test:image"
        level: system
        consumes: { image: app-builder }
        produces: { test-result: app-builder-check }
        with: { platform: linux/amd64, expect: "Hello, Ada" }
      builder-arm64:
        ci: { skip: "native-image under QEMU in the linux/arm64 builder image" }
        command: "test:image"
        level: system
        consumes: { image: app-builder }
        produces: { test-result: app-builder-check-arm64 }
        with: { platform: linux/arm64, expect: "Hello, Ada" }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      push-builder:
        command: "release:image"
        consumes: { image: app-builder, archive: app-builder-oci,
                    evidence: [app-builder-check, app-builder-check-arm64] }
      tag: { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
      gh-publish: { command: "release:github-publish", produces: { github-release: app-gh } }
      all: { depends_on: [check, notes, tag, gh-publish], passes: [tag], produces: { release: app-release },
             stop_on_failure: true, help: 'The release.' }
"""

_ARM64_SKIP = '        ci: { skip: "native-image under QEMU in the linux/arm64 builder image" }\n'


@pytest.mark.parametrize("old, new, why", [
    (_ARM64_SKIP, _ARM64_SKIP, "`ci: { skip: }`: native-image under QEMU in the linux/arm64 builder image"),
    (_ARM64_SKIP, "        unattended: false\n", "`unattended: false`"),
], ids=["producer-ci-skipped", "producer-not-unattended"])
def test_an_unregistered_artifact_nothing_on_the_tag_builds_is_named_with_why(old, new, why):
    """si#1093: `test builder-arm64` is left off the tag, and what it writes has no `registry:`, so `release
    push-builder` would publish on a record nothing in the run wrote. `left_off_the_tag` names it, the step that
    consumes it, the producer and why, registry or not, and generation refuses it saying so - before si#1093 only
    `handoff.plan`'s "no job in this workflow produces it" said anything, and not why."""
    # arrange
    text = _BUILDER.replace(old, new, 1)
    assert _ARM64_SKIP in _BUILDER
    loaded, data = _load(text), yaml.safe_load(text)

    # act
    left = releasepipeline.left_off_the_tag(loaded, data)

    # assert
    assert [item.artifact for item in left] == ["app-builder-check-arm64"]
    assert left[0].consumers == ("release push-builder",)
    assert left[0].producers == (("test builder-arm64", why),)
    with pytest.raises(ValueError, match=r"workflow 'release' consumes what nothing in this run builds and no "
                                         r"`registry:` holds \(si#1093\):\n- 'app-builder-check-arm64' is consumed "
                                         r"by 'release push-builder', and nothing in this run builds it: 'test "
                                         r"builder-arm64' is left off the tag \(" + re.escape(why) + r"\)\n") as refused:
        cipipeline.workflows(loaded, data, product="app")
    # a promotion is no CI leaf, so a declared release job that runs the producer is a way out
    assert "run one in a job declared under `workflows: release:`" in str(refused.value)


def test_a_release_whose_unregistered_artifacts_are_all_built_on_the_tag_leaves_nothing_out():
    """The other side: with `test builder-arm64` back on the tag, nothing is left out and the release renders.
    `build release-builder` is still skipped and names nothing: `build builder` builds the image on the tag."""
    # arrange
    text = _BUILDER.replace(_ARM64_SKIP, "", 1)
    loaded, data = _load(text), yaml.safe_load(text)

    # act
    left = releasepipeline.left_off_the_tag(loaded, data)
    jobs = _jobs(text)

    # assert
    assert left == ()
    assert [step for step in _named(jobs["artifacts"]) if "builder" in str(step)]


# --- si#1239: firn's maven shape - test:maven makes release:maven placeable, rehearsable, held to evidence -----

_MAVEN = """
product: app
words: 2
artifacts:
  jars:
    kind: maven
    image: gradle:9.7.1-jdk21@sha256:{digest}
    registry: maven.pkg.github.com/o/app
    group: g.h
    modules: [core]
    gradle_plugins: [g.h.plugin]
    path: build/maven/app
  jars-check: {{ kind: test-result, path: build/test/jars.json }}
  app-notes: {{ kind: release-notes, path: build/release/notes.md }}
  app-tag: {{ kind: tag }}
  app-release: {{ kind: release }}
ci:
  build:
    tasks:
      maven-pack: {{ command: "build:maven-pack", produces: {{ maven: jars }} }}
  test:
    tasks:
      maven-jars: {{ command: "test:maven", level: system, consumes: {{ maven: jars }}, produces: {{ test-result: jars-check }} }}
  release:
    tasks:
      check: {{ command: "release:check" }}
      notes: {{ command: "release:notes", produces: {{ release-notes: app-notes }} }}
      maven: {{ command: "release:maven", consumes: {{ maven: jars{evidence} }} }}
      tag: {{ command: "release:tag", consumes: {{ release-notes: app-notes }}, produces: {{ tag: app-tag }} }}
      all: {{ depends_on: [check, notes, maven-pack, maven-jars, maven, tag], passes: [tag],
              produces: {{ release: app-release }}, stop_on_failure: true, help: 'The release.' }}
"""


def test_a_maven_release_with_its_test_loads_and_is_rehearsed_with_no_leaf_refused():
    # arrange: firn's placement (#1595): `test maven-jars` -> `jars-check`, bound to `release maven`'s evidence
    from simplon.tasks import taskgen
    loaded = _load(_MAVEN.format(digest=_DIGEST, evidence=", evidence: [jars-check]"))

    # act
    planned = taskgen.rehearsal(loaded, "release", "all")

    # assert: `release:maven` takes `dry_run` (si#1239), so `release all --dry-run` reaches it
    assert planned.blocked == ()
    assert planned.flags.get("maven") == "--dry-run", planned.flags


def test_a_maven_release_bound_to_no_test_result_is_refused_at_load_even_consuming_nothing():
    # arrange: the artifact named on the command line (`--name`) rather than bound, so rule 6 has no subject;
    # `release:maven` compares what it uploads with the evidence now (si#1239, COMPARES_EVIDENCE), so the load says it
    text = _MAVEN.format(digest=_DIGEST, evidence="").replace(
        '{ command: "release:maven", consumes: { maven: jars } }', '{ command: "release:maven" }')

    # act / assert
    with pytest.raises(ValueError, match=r"runs `release:maven`, which publishes only what a test ran, and binds no "
                                         r"test result to its `evidence` port"):
        _load(text)


def test_a_maven_promotion_is_skipped_on_a_rehearsal_that_holds_no_token():
    # arrange: its dry run asks GitHub Packages whether the version is taken, which needs the token
    assert {"release:maven", "release:nuget"} <= releasepipeline.REHEARSED_WITH_A_TOKEN


def test_the_release_job_rehearses_the_maven_upload_with_the_runs_token():
    """si#1284 (Marco, 2026-12-22): the release job holds the token already, so a dispatch dry run reads the registry."""
    # act
    steps = _jobs(_MAVEN.format(digest=_DIGEST, evidence=", evidence: [jars-check]"))["release"]["steps"]
    runs = [(step["if"], step["run"], step["env"]) for step in steps if "release maven" in str(step.get("run", ""))]

    # assert: the rehearsal first, then the real run, never both
    token = {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
    assert runs == [
        ("${{ inputs.dry_run }}", 'exec ./app.sh release maven --tag "$RELEASE_VERSION" --dry-run', token),
        ("${{ !inputs.dry_run }}", 'exec ./app.sh release maven --tag "$RELEASE_VERSION"', token)]


def test_the_other_publishers_of_the_release_job_stay_skipped_on_a_rehearsal():
    # act
    steps = _jobs(_MAVEN.format(digest=_DIGEST, evidence=", evidence: [jars-check]"))["release"]["steps"]

    # assert
    assert [step["if"] for step in steps if "app.sh release tag" in str(step.get("run", ""))] == ["${{ !inputs.dry_run }}"]


def test_a_maven_upload_pinned_to_a_real_run_is_not_rehearsed():
    # arrange: `with:` decided it, so a step under `inputs.dry_run` would upload
    text = _MAVEN.format(digest=_DIGEST, evidence=", evidence: [jars-check]").replace(
        '{ command: "release:maven",', '{ command: "release:maven", with: { dry_run: false },')

    # act
    steps = _jobs(text)["release"]["steps"]

    # assert
    assert [step["if"] for step in steps if "release maven" in str(step.get("run", ""))] == ["${{ !inputs.dry_run }}"]


def test_a_maven_promotion_job_still_gets_no_token_and_no_rehearsal():
    # arrange: the same upload outside the release aggregate, so in a job of its own (si#916)
    text = _MAVEN.format(digest=_DIGEST, evidence=", evidence: [jars-check]").replace("maven-jars, maven, tag]", "tag]")

    # act
    job = _jobs(text)["maven"]

    # assert
    assert [step["if"] for step in job["steps"] if "release maven" in str(step.get("run", ""))] == [
        "${{ !inputs.dry_run }}"]


def test_the_maven_rehearsal_is_handed_no_secret_the_command_passes():
    # arrange: the upload's own secret, which reading the registry does not need
    text = _MAVEN.format(digest=_DIGEST, evidence=", evidence: [jars-check]").replace(
        '{ command: "release:maven",', '{ command: "release:maven", env: { pass: [SIGNING_KEY] },')

    # act
    steps = _jobs(text)["release"]["steps"]
    rehearsed, real = [sorted(step["env"]) for step in steps if "app.sh release maven" in str(step.get("run", ""))]

    # assert
    assert rehearsed == ["GITHUB_TOKEN"]
    assert real == ["GITHUB_TOKEN", "SIGNING_KEY"]


def test_the_maven_rehearsal_keeps_the_mark_that_its_plan_has_run():
    # arrange: a `release maven` with a plan of its own, which the job runs as steps before it (si#1126)
    text = _MAVEN.format(digest=_DIGEST, evidence=", evidence: [jars-check]").replace(
        '{ command: "release:maven",', '{ command: "release:maven", depends_on: [build maven-pack, test maven-jars], stop_on_failure: true, '
        'env: { pass: [SIGNING_KEY] },')

    # act
    steps = _jobs(text)["release"]["steps"]
    rehearsed, real = [step["env"] for step in steps if "app.sh release maven" in str(step.get("run", ""))]

    # assert: without the mark the rehearsal would run its whole plan again; the secret alone is dropped
    assert rehearsed == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}", "DELIVERY_PLANNED": "release maven"}
    assert real == {**rehearsed, "SIGNING_KEY": "${{ secrets.SIGNING_KEY }}"}


# --- si#1300: firn's Homebrew leaves on a rehearsal, which attaches no asset for them to read ------------------

_FORMULA = """
product: app
words: 2
artifacts:
  mac: {{ kind: binary, path: build/native/app, platform: linux/amd64, asset_name: "app-{{tag}}-linux-amd64" }}
  mac-check: {{ kind: test-result, path: build/test/app.json }}
  assets: {{ kind: release-assets, path: build/release/assets.json }}
  formula: {{ kind: homebrew-formula, path: build/homebrew/app.rb }}
  formula-check: {{ kind: test-result, path: build/test/formula.json }}
  app-notes: {{ kind: release-notes, path: build/release/notes.md }}
  app-tag: {{ kind: tag }}
  app-release: {{ kind: release }}
ci:
  build:
    tasks:
      binary: {{ command: "build:compile", produces: {{ binary: mac }}, with: {{ tool: gradle, target: x, timeout: 60 }} }}
      formula: {{ command: "build:homebrew-binary-formula", {build} consumes: {{ binary: mac, assets: assets }},
                 produces: {{ formula: formula }} }}
  test:
    tasks:
      binary: {{ command: "test:host-file", level: system, consumes: {{ file: mac }}, produces: {{ test-result: mac-check }},
                with: {{ argv: "--version", timeout: 60 }} }}
      formula: {{ command: "test:homebrew-binary-formula", level: system, {test} consumes: {{ binary: mac, formula: formula }},
                 produces: {{ test-result: formula-check }}, with: {{ where: {where} }} }}
  release:
    tasks:
      check: {{ command: "release:check" }}
      notes: {{ command: "release:notes", produces: {{ release-notes: app-notes }} }}
      draft: {{ command: "release:github-draft", consumes: {{ release-notes: app-notes }} }}
      attach: {{ command: "release:github-attach", consumes: {{ files: [mac], evidence: [mac-check] }},
                produces: {{ release-assets: assets }} }}
      tag: {{ command: "release:tag", consumes: {{ release-notes: app-notes }}, produces: {{ tag: app-tag }} }}
      publish: {{ command: "release:github-publish" }}
      {tap}
      all: {{ depends_on: [check, notes, draft, build binary, test binary, attach, {planned} tag, publish],
              passes: [tag], produces: {{ release: app-release }}, stop_on_failure: true, help: 'The release.' }}
"""
_TAP = ('homebrew-tap: { command: "release:homebrew-tap", consumes: { formula: formula, evidence: [formula-check] }, '
        'with: { repository: o/homebrew-tap } }')
_ON_THE_TAG = 'ci: { skip: "reads what the release attached", cadence: tag },'


def _formula_release(build: str = 'ci: { skip: "release" },', test: str = 'ci: { skip: "release" },',
                     where: str = "image", tap: str = "", planned: str = "build formula, test formula,") -> str:
    return _FORMULA.format(build=build, test=test, where=where, tap=tap, planned=planned)


def _formula_steps(job: dict) -> list[tuple]:
    return [(step.get("if"), step["run"].removeprefix("exec ./app.sh "), step.get("env")) for step in job["steps"]
            if " formula" in str(step.get("run", "")) and "./app.sh" in step["run"]]


_RUNS_TOKEN = {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
_FORMULA_PAIRS = [
    ("${{ inputs.dry_run }}", "build formula --dry-run", _RUNS_TOKEN),
    ("${{ !inputs.dry_run }}", "build formula", _RUNS_TOKEN),
    ("${{ inputs.dry_run }}", 'test formula --tag "$RELEASE_VERSION" --dry-run', None),
    ("${{ !inputs.dry_run }}", 'test formula --tag "$RELEASE_VERSION"', _RUNS_TOKEN)]


def _not_checked_steps(job: dict) -> list[dict]:
    return [step for step in job["steps"] if "NOT_CHECKED" in (step.get("env") or {})]


def test_the_release_job_rehearses_the_formula_leaves_and_hands_the_token_to_the_one_that_reads_it():
    # act
    job = _jobs(_formula_release())["release"]

    # assert
    assert _formula_steps(job) == _FORMULA_PAIRS


def test_the_summary_of_a_rehearsal_names_what_the_formula_check_did_not():
    # act
    job = _jobs(_formula_release())["release"]

    # assert: right after the rehearsed test, and on a rehearsal alone
    [said] = _not_checked_steps(job)
    assert said["if"] == "${{ inputs.dry_run }}" and '>> "$GITHUB_STEP_SUMMARY"' in said["run"]
    assert said["env"] == {"WORDS": "test formula", "NOT_CHECKED": ", ".join(homebrewbinary.NOT_CHECKED)}
    assert job["steps"][job["steps"].index(said) - 1]["run"].endswith("--dry-run")


def test_the_summary_line_is_written_as_a_shell_writes_it(tmp_path):
    # arrange
    [said] = _not_checked_steps(_jobs(_formula_release())["release"])
    page = tmp_path / "summary.md"

    # act
    subprocess.run(["bash", "-euo", "pipefail", "-c", said["run"]], check=True,
                   env={**os.environ, **said["env"], "GITHUB_STEP_SUMMARY": str(page)})

    # assert
    assert page.read_text(encoding="utf-8") == (
        "- **not checked**: `test formula` on a dry run did not check, because nothing was attached: "
        + ", ".join(homebrewbinary.NOT_CHECKED) + ".\n")


def test_advisory_formula_leaves_are_rehearsed_and_each_run_reports_its_own_step():
    # arrange: firn's shape
    advisory = 'ci: { skip: "release" }, advisory: true,'

    # act
    job = _jobs(_formula_release(build=advisory, test=advisory))["release"]
    reports = [step for step in job["steps"] if "(advisory)" in str(step.get("name", ""))]
    ran = {step["id"]: step for step in job["steps"] if step.get("continue-on-error")}

    # assert
    assert _formula_steps(job) == _FORMULA_PAIRS and len(ran) == 4
    assert [step["if"] for step in reports] == 2 * ["${{ always() && inputs.dry_run }}",
                                                    "${{ always() && !inputs.dry_run }}"]
    for step in reports:
        read = ran[step["env"]["OUTCOME"].split(".")[1]]
        assert step["if"] == "${{ always() && " + read["if"].removeprefix("${{ ")


def test_a_formula_leaf_that_reads_no_asset_or_pins_its_dry_run_is_one_step():
    # act: the twin on the binary's own machine, and a build pinned with `with:`
    job = _jobs(_formula_release(where="host", build='ci: { skip: "release" }, with: { dry_run: true },'))["release"]

    # assert
    assert [(when, run) for when, run, _ in _formula_steps(job)] == [
        (None, "build formula"), (None, 'test formula --tag "$RELEASE_VERSION"')]
    assert _not_checked_steps(job) == []


def test_formula_leaves_on_the_tag_are_rehearsed_and_the_record_crosses_on_a_real_run_alone():
    # act: in `artifacts`, so the attach's record crosses a job boundary
    jobs = _jobs(_formula_release(build=_ON_THE_TAG, test=_ON_THE_TAG, tap=_TAP, planned=""))

    # assert
    assert _formula_steps(jobs["artifacts"]) == _FORMULA_PAIRS and len(_not_checked_steps(jobs["artifacts"])) == 1
    crossing = [step for job in ("release", "artifacts") for step in jobs[job]["steps"]
                if "handoff-assets.tar" in str(step) or (step.get("with") or {}).get("name") == "assets"]
    assert len(crossing) == 4 and {step.get("if") for step in crossing} == {"${{ !inputs.dry_run }}"}
    # what the pair makes exists on either run, so it crosses on either
    made = [step for step in jobs["artifacts"]["steps"] if (step.get("with") or {}).get("name") == "formula"]
    assert len(made) == 1 and "if" not in made[0]


def test_formula_leaves_placed_in_the_tap_job_keep_the_runs_token_on_a_rehearsal():
    # arrange: the attach outside the aggregate is a promotion of its own, and what reads its record runs with the tap
    text = _formula_release(tap=_TAP, planned="").replace("test binary, attach,", "test binary,")

    # act
    jobs = _jobs(text)

    # assert
    assert _formula_steps(jobs["homebrew-tap"]) == _FORMULA_PAIRS and len(_not_checked_steps(jobs["homebrew-tap"])) == 1


def test_a_rehearsal_typed_by_hand_hands_the_formula_leaves_their_dry_run():
    # arrange
    from simplon.tasks import taskgen
    loaded = _load(_formula_release())

    # act
    planned = taskgen.rehearsal(loaded, "release", "all")

    # assert
    given = {loaded.path_by_name(leaf) for leaf in planned.flags}
    assert planned.blocked == () and {"build.formula", "test.formula"} <= given
    assert "build.binary" not in given


def test_the_formula_rehearsals_keep_the_mark_that_their_plan_has_run_and_get_no_passed_secret():
    # arrange: both leaves with a plan of their own, which the job runs as steps before them (si#1126), and a secret
    planning = 'ci: { skip: "release" }, depends_on: [test binary], stop_on_failure: true, env: { pass: [SIGNING_KEY] },'

    # act
    job = _jobs(_formula_release(build=planning, test=planning))["release"]
    rehearsed_build, real_build, rehearsed_test, real_test = [env for _, _, env in _formula_steps(job)]

    # assert: without the mark a rehearsal would run its whole plan again; the token goes where it is read
    secret = {"SIGNING_KEY": "${{ secrets.SIGNING_KEY }}"}
    assert rehearsed_build == {**_RUNS_TOKEN, "DELIVERY_PLANNED": "build formula"}
    assert real_build == {**rehearsed_build, **secret}
    assert rehearsed_test == {"DELIVERY_PLANNED": "test formula"}
    assert real_test == {**_RUNS_TOKEN, **rehearsed_test, **secret}


def test_the_step_that_runs_the_products_gradle_build_is_handed_no_token():
    """si#1309: in the release job the run's token may write, and the build must not
    read it. (It can still write the tree later steps run from: `tasks/maven.py`'s head.)"""
    # act
    steps = _jobs(_MAVEN.format(digest=_DIGEST, evidence=", evidence: [jars-check]"))["release"]["steps"]

    # assert
    (packed,) = [step for step in steps if "app.sh build maven-pack" in str(step.get("run", ""))]
    assert "env" not in packed
