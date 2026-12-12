"""si#994 (Marco, 2026-12-08, option A, sub-choice ii): an aggregate under `ci: release:` that declares
`ci: { publish: [push, dispatch] }` derives a publish workflow of its own, named after it.

The shape is agile-cockpit's: an image built and tested by CI leaves, published under `sha-<7>` after a green CI
push run, with `latest` on the same digest (`release:image`'s `also:`). No release is cut by it.

AAA throughout.
"""
import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import cipipeline, workflowgen

_HEAD = """
product: app
artifacts:
  app:
    kind: image
    registry: ghcr.io/owner
    repository: app
    dockerfile: Dockerfile
    context: "."
    platforms: [linux/amd64, linux/arm64]
  app-oci: { kind: directory, path: build/image }
  app-checked: { kind: test-result, path: build/test/app-checked.json }
ci:
  build:
    commands:
      image: { task: "build:image", produces: { image: app, archive: app-oci } }
  test:
    commands:
      image: { task: "test:image", consumes: { image: app }, produces: { test-result: app-checked },
               with: { argv: "app --help", expect: "usage" } }
  release:
    commands:
      push-image:
        task: "release:image"
        consumes: { image: app, archive: app-oci, evidence: [app-checked] }
        with: { also: [latest] }
"""


def _product(publish: str = "[push, dispatch]", aggregate: str = "", tail: str = "") -> str:
    said = aggregate or f"{{ depends_on: [push-image], passes: [tag], ci: {{ publish: {publish} }}, help: p }}"
    return _HEAD + f"      publish: {said}\n" + tail


def _load(text: str):
    return manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


def _workflows(text: str) -> dict:
    return {w.key: w for w in cipipeline.workflows(_load(text), yaml.safe_load(text), product="app")}


def _rendered(text: str, key: str = "publish") -> dict:
    loaded = _load(text)
    data = yaml.safe_load(text)
    entry = _workflows(text)[key]
    return yaml.safe_load(workflowgen.render(entry, manifest=loaded, product="app", source="app.yaml",
                                             artifacts=artifactsection.declared(data)))


def _runs(job: dict) -> list[str]:
    return [str(step.get("run", "")) for step in job["steps"]]


# --- the trigger, and no release ----------------------------------------------------------------------------


def test_a_publish_aggregate_derives_its_own_workflow_after_green_ci_and_by_dispatch():
    # act
    doc = _rendered(_product())

    # assert: `on:` is read by PyYAML as True
    on = doc[True]
    assert on["workflow_run"] == {"workflows": ["ci"], "types": ["completed"]}
    assert on["workflow_dispatch"]["inputs"]["tag"]["required"] is False
    assert doc["permissions"] == {"contents": "read"}
    assert doc["concurrency"] == {"group": "publish-publish", "cancel-in-progress": False}
    assert doc["jobs"]["artifacts"]["if"] == (
        "github.event_name == 'workflow_dispatch' || (github.event.workflow_run.conclusion == 'success' && "
        "(github.event.workflow_run.event == 'push' || github.event.workflow_run.event == 'workflow_dispatch') && "
        "github.event.workflow_run.head_branch == 'main')")


def _holds(condition: str, event_name: str, run: dict) -> bool:
    """Evaluate a job's `if:` as GitHub would, for the few contexts it reads: `github.event_name` and
    `github.event.workflow_run.<key>`. Strings and `==`, `&&`, `||` and parentheses only, which is all it writes."""
    import re as _re
    python = _re.sub(r"github\.event\.workflow_run\.(\w+)", lambda m: repr(run.get(m.group(1), "")), condition)
    python = python.replace("github.event_name", repr(event_name)).replace("&&", " and ").replace("||", " or ")
    assert _re.fullmatch(r"[\s()'\w.=-]*(?:\s(?:and|or)\s[\s()'\w.=-]*)*", python), python
    return eval(python)  # noqa: S307 - built above from the rendered condition and literals only


@pytest.mark.parametrize(("event", "branch", "conclusion", "runs"), [
    ("push", "main", "success", True),
    ("workflow_dispatch", "main", "success", True),       # si#899: the auto-merge path
    ("schedule", "main", "success", False),
    ("pull_request", "main", "success", False),
    ("workflow_dispatch", "feature", "success", False),
    ("push", "feature", "success", False),
    ("workflow_dispatch", "main", "failure", False),
])
def test_a_green_ci_run_starts_the_publish_only_when_release_check_would_count_it(event, branch, conclusion, runs):
    """si#899 (Marco, 2026-12-12): one answer to "is this commit green" - the `workflow_run` trigger accepts what
    `release check` accepts (`github.CI_EVENTS`): a green ci.yml run on the default branch started by a push or a
    dispatch, and nothing else."""
    # act
    condition = _rendered(_product("[push]"))["jobs"]["artifacts"]["if"]

    # assert
    assert _holds(condition, "workflow_run",
                  {"event": event, "head_branch": branch, "conclusion": conclusion}) is runs


def test_the_publish_cuts_no_release():
    # act
    doc = _rendered(_product())
    every = "\n".join(run for job in doc["jobs"].values() for run in _runs(job))

    # assert: no tag cut, no version, no release job, no release.yml
    assert "git tag" not in every and "RELEASE_VERSION" not in every
    assert "release" not in doc["jobs"]
    assert "release" not in _workflows(_product())


def test_push_alone_has_no_dispatch_and_dispatch_alone_waits_for_no_run():
    # act
    pushed = _rendered(_product("[push]"))
    dispatched = _rendered(_product("[dispatch]"))

    # assert
    assert list(pushed[True]) == ["workflow_run"]
    assert list(dispatched[True]) == ["workflow_dispatch"]
    assert "if" not in dispatched["jobs"]["artifacts"]
    assert not any("actions/workflows" in run for run in _runs(pushed["jobs"]["artifacts"]))


# --- the tag ------------------------------------------------------------------------------------------------


def test_the_tag_is_sha_7_unless_the_dispatch_names_one_and_reaches_the_step_through_env_only():
    # act
    doc = _rendered(_product())
    job = doc["jobs"]["push-image"]

    # assert
    assert job["env"]["PUBLISH_SHA"] == "${{ github.event.workflow_run.head_sha || github.sha }}"
    assert job["env"]["PUBLISH_INPUT"] == "${{ inputs.tag }}"
    named = next(step for step in job["steps"] if step.get("name") == "Name the tag this run publishes under")
    assert 'tag="${PUBLISH_INPUT:-sha-${PUBLISH_SHA:0:7}}"' in named["run"]
    assert any(run.endswith('release push-image --tag "$PUBLISH_TAG"') for run in _runs(job))
    assert not any("${{ inputs." in run for j in doc["jobs"].values() for run in _runs(j))


def test_every_job_checks_out_the_commit_ci_verified():
    # act
    doc = _rendered(_product())

    # assert
    for job in doc["jobs"].values():
        checkout = next(step for step in job["steps"] if str(step.get("uses", "")).startswith("actions/checkout"))
        assert checkout["with"]["ref"] == "${{ github.event.workflow_run.head_sha || github.sha }}"


def _ci_check(steps: list) -> int:
    return next(i for i, step in enumerate(steps) if "actions/workflows/ci.yml/runs" in str(step.get("run", "")))


def test_a_dispatch_first_asks_for_a_green_ci_run():
    # act
    steps = _rendered(_product())["jobs"]["artifacts"]["steps"]
    checked = _ci_check(steps)
    provisioned = next(i for i, step in enumerate(steps) if str(step.get("run", "")).endswith("app.sh help"))

    # assert
    assert steps[checked]["if"] == "github.event_name == 'workflow_dispatch'"
    assert checked < provisioned


#: A stand-in `gh` for the dispatch's check: it answers `.total_count` of the green runs in `$FAKE_RUNS`
#: (`sha event branch` per line) that match the query's head_sha, event and branch, as GitHub's runs API does, and
#: logs every query it got.
_FAKE_GH = """#!/usr/bin/env python3
import os, sys, urllib.parse
url = next(a for a in sys.argv[1:] if "actions/workflows" in a)
query = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
open(os.environ["FAKE_LOG"], "a").write(url + "\\n")
# a broken answer per event, `event=answer` per line; `fail` exits 1 as a refused `gh api` does
broken = dict(line.split("=", 1) for line in os.environ.get("FAKE_BROKEN", "").splitlines() if line.strip())
if query.get("event") in broken:
    if broken[query["event"]] == "fail":
        sys.exit("gh: HTTP 502")
    print(broken[query["event"]])
    sys.exit(0)
runs = [line.split() for line in os.environ["FAKE_RUNS"].splitlines() if line.strip()]
# a filter the query leaves out filters nothing, as on GitHub
print(sum(1 for sha, event, branch in runs if query.get("status", "success") == "success"
          and query.get("head_sha", sha) == sha and query.get("event", event) == event
          and query.get("branch", branch) == branch))
"""


def _dispatch_check(tmp_path, runs: str, broken: str = ""):
    """Run the dispatch's rendered CI check in bash against `_FAKE_GH`; (the finished process, the queries)."""
    import subprocess
    script = _rendered(_product())["jobs"]["artifacts"]["steps"]
    script = script[_ci_check(script)]["run"]
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(_FAKE_GH)
    gh.chmod(0o755)
    log = tmp_path / "queries"
    log.write_text("")
    env = {"PATH": f"{gh.parent}:/usr/bin:/bin", "PUBLISH_SHA": "abc1234", "GITHUB_REPOSITORY": "o/r",
           "FAKE_RUNS": runs, "FAKE_LOG": str(log), "FAKE_BROKEN": broken}
    done = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=60)
    return done, log.read_text().split()


@pytest.mark.parametrize(("broken", "said"), [
    ("push=null", "which is no count"),             # bash would read `null` as 0 and sum on
    ("push=", "which is no count"),                 # an empty answer, the same
    ("push=fail", "could not ask GitHub"),          # the question itself refused
    ("workflow_dispatch=null", "which is no count"),
    ("workflow_dispatch=fail", "could not ask GitHub"),
])
def test_a_dispatch_check_that_gets_no_count_is_red_even_beside_a_green_run(tmp_path, broken, said):
    """si#899 review: with two answers summed, one broken answer must not hide behind the other's green run - a
    `null`, an empty answer or a refused question is no verdict, and says so."""
    # arrange: a green run of this commit under both events, so only the broken answer can turn it red
    runs = "abc1234 push main\nabc1234 workflow_dispatch main"

    # act
    done, _ = _dispatch_check(tmp_path, runs, broken)

    # assert
    assert done.returncode == 1, done.stdout + done.stderr
    assert said in done.stdout + done.stderr


@pytest.mark.parametrize(("runs", "published"), [
    ("abc1234 push main", True),
    ("abc1234 workflow_dispatch main", True),             # si#899: an auto-merged commit carries only this run
    ("other99 push main\nother99 workflow_dispatch main", False),   # another commit's green runs
    ("abc1234 workflow_dispatch feature\nabc1234 push feature", False),  # this commit, but not on main
    ("abc1234 schedule main", False),
    ("", False),
])
def test_a_dispatch_publishes_only_a_commit_release_check_would_count_green(tmp_path, runs, published):
    """si#899 (Marco, 2026-12-12): the dispatch's check asks what `release check` asks - a green ci.yml run of THIS
    commit on the default branch, started by a push or a dispatch - and is run here against a stand-in `gh` that
    filters as GitHub does."""
    # act
    done, asked = _dispatch_check(tmp_path, runs)

    # assert: the verdict first, then the questions that gave it
    assert (done.returncode == 0) is published, done.stdout + done.stderr
    assert len(asked) == 2 and all("head_sha=abc1234" in url and "branch=main" in url for url in asked)
    assert sorted(url.split("event=")[1].split("&")[0] for url in asked) == ["push", "workflow_dispatch"]


# --- the jobs -----------------------------------------------------------------------------------------------


def test_artifacts_builds_and_tests_and_the_promotion_publishes_what_was_handed_over():
    # act
    jobs = _rendered(_product())["jobs"]

    # assert
    assert list(jobs) == ["artifacts", "push-image"]
    built = _runs(jobs["artifacts"])
    assert any("app.sh build image --tag \"$PUBLISH_TAG\"" in run for run in built)
    assert any("app.sh test image --tag \"$PUBLISH_TAG\"" in run for run in built)
    assert jobs["push-image"]["needs"] == "artifacts"
    assert jobs["push-image"]["permissions"] == {"contents": "read", "packages": "write"}
    downloads = [step["with"]["name"] for step in jobs["push-image"]["steps"]
                 if step.get("uses") == workflowgen.DOWNLOAD_ACTION]
    assert downloads == ["app-oci", "app-checked"]
    assert not any("if" in step for step in jobs["push-image"]["steps"] if "release push-image" in str(step.get("run")))


# --- what no reachable manifest says changes nothing ---------------------------------------------------------


def test_without_the_key_no_publish_workflow_is_derived():
    # act
    keys = set(_workflows(_HEAD))

    # assert
    assert "publish" not in keys


# --- the diagnoses ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("publish", ["[push, nightly]", "[]", "push", "[push, push]"])
def test_an_unknown_trigger_is_refused_at_load(publish):
    # act / assert
    with pytest.raises(ValueError, match="names the triggers of the publish workflow derived for it"):
        _load(_product(publish))


def test_another_ci_key_beside_publish_is_refused():
    # act / assert
    with pytest.raises(ValueError, match="holds `publish:` alone"):
        _load(_product(aggregate="{ depends_on: [push-image], passes: [tag], ci: { publish: [push], gate: {} }, help: p }"))


def test_an_aggregate_that_passes_no_tag_is_refused():
    # act / assert
    with pytest.raises(ValueError, match="passes no `tag`"):
        _workflows(_product(aggregate="{ depends_on: [push-image], ci: { publish: [push] }, help: p }"))


def test_an_aggregate_that_plans_no_publishing_leaf_is_refused():
    # arrange
    text = _product(aggregate="{ depends_on: [check], passes: [tag], ci: { publish: [push] }, help: p }").replace(
        "      push-image:\n", "      check: { task: \"release:check\" }\n      push-image:\n")

    # act / assert
    with pytest.raises(ValueError, match="plans no leaf whose task publishes"):
        _workflows(text)


def test_a_handwritten_workflow_of_the_same_name_is_refused():
    # arrange
    text = _product(tail="workflows:\n  publish: { exception: \"our own\" }\n")

    # act / assert
    with pytest.raises(ValueError,
                       match=r"is an Exception the kernel does not generate \(our own\) - one file has one owner"):
        _workflows(text)


def test_a_generated_workflows_entry_of_the_same_name_is_refused():
    # arrange: a `workflows:` entry that is not hand-written still owns the file
    text = _product(tail="workflows:\n  publish:\n    exception: ours\n    jobs:\n"
                         "      j: { runs-on: ubuntu-latest, steps: [{ command: \"build image\" }] }\n")

    # act / assert
    with pytest.raises(ValueError, match="is declared there - one file has one owner"):
        _workflows(text)


def test_a_planned_leaf_nobody_may_run_unattended_is_refused():
    # arrange
    text = _HEAD.replace("        with: { also: [latest] }\n",
                         "        with: { also: [latest] }\n        unattended: false\n") + (
        "      publish: { depends_on: [push-image], passes: [tag], ci: { publish: [push] }, help: p }\n")

    # act / assert
    with pytest.raises(ValueError, match="cannot run in the publish workflow unattended"):
        _workflows(text)


def test_a_publish_with_no_ci_workflow_to_wait_for_is_refused():
    # arrange: no `ci build` or `ci test` leaf and another workflow declared, so no ci.yml is derived (cipipeline
    # only logs it) and none is declared
    text = """
product: app
ci:
  release:
    commands:
      cut: { task: "release:tag" }
      publish: { depends_on: [cut], passes: [tag], ci: { publish: [dispatch] }, help: p }
workflows:
  docs:
    exception: "a test fixture"
    jobs:
      j: { runs-on: ubuntu-latest, steps: [{ command: "release cut" }] }
"""

    # act / assert
    with pytest.raises(ValueError, match="and the product has no CI workflow"):
        _workflows(text)


def test_a_publishing_leaf_named_like_the_artifacts_job_is_refused():
    # arrange
    text = _product(aggregate="{ depends_on: [artifacts], passes: [tag], ci: { publish: [push] }, help: p }").replace(
        "      push-image:\n", "      artifacts:\n")

    # act / assert
    with pytest.raises(ValueError, match="the workflow already has a job of that name"):
        _workflows(text)


# --- `ci: prepare:` (si#992 F5, si#1003) -------------------------------------------------------------------------


@pytest.mark.parametrize("prepare, expected", [("prepare: [support install]\n  ", ["support install"]), ("", [])],
                         ids=["named", "unwritten"])
def test_every_publish_job_runs_the_named_preparation_before_its_commands(prepare, expected):
    """F5: `ci: prepare:` holds every derived job that runs a command, so a publish's `artifacts` and promotion
    jobs run the named commands after the launcher is provisioned and before the tag or any leaf; none without
    the key."""
    # arrange
    text = _product().replace("\nci:\n  ", f"\nci:\n  {prepare}", 1)

    # act
    doc = _rendered(text)

    # assert
    for key, job in doc["jobs"].items():
        launched = [run.split("app.sh ", 1)[1] for run in _runs(job) if "app.sh " in run and not run.endswith(" help")]
        assert launched[:len(expected)] == expected and launched.count("support install") == len(expected), (key,
                                                                                                         launched)


# --- si#1064: a publishing command's own time limit ------------------------------------------------------------


def test_a_publishing_commands_time_limit_is_its_publish_job_s():
    """The job a publish derives for a publishing command is the same kind as a release's promotion job, so the
    command's `ci: { timeout_minutes: }` is its time limit here too; `artifacts` keeps the kernel's."""
    # arrange
    text = _product().replace("with: { also: [latest] }", "with: { also: [latest] }\n        ci: { timeout_minutes: 25 }")
    assert "ci: { timeout_minutes: 25 }" in text

    # act
    jobs = _rendered(text)["jobs"]

    # assert
    assert jobs["push-image"]["timeout-minutes"] == 25
    assert jobs["artifacts"]["timeout-minutes"] == workflowgen.RELEASE_TIMEOUT_MINUTES


# --- si#1098: a leaf on the tag alone runs in release.yml, never in a publish run -----------------------------------

#: `_HEAD` with an arm64 check on the tag alone, whose record `push-image` publishes on.
_ARM64 = _HEAD.replace(
    "  app-checked: {", "  app-checked-arm64: { kind: test-result, path: build/test/app-checked-arm64.json }\n"
                        "  app-checked: {", 1).replace(
    "  release:\n    commands:\n",
    "      image-arm64: { task: \"test:image\", ci: { skip: \"QEMU, slow\", cadence: tag }, consumes: { image: app },\n"
    "                     produces: { test-result: app-checked-arm64 },\n"
    "                     with: { platform: linux/arm64, argv: \"app --help\", expect: \"usage\" } }\n"
    "  release:\n    commands:\n", 1).replace("evidence: [app-checked] }", "evidence: [app-checked, app-checked-arm64] }", 1)

#: and a release that runs it: `push-image` is its promotion (si#916), so its `artifacts` job runs the arm64 check.
_RELEASED = _ARM64.replace("  app-oci: {", "  app-notes: { kind: release-notes, path: build/release/notes.md }\n"
                                           "  app-release: { kind: release }\n  app-oci: {", 1) + (
    "      check: { task: \"release:check\" }\n"
    "      notes: { task: \"release:notes\", produces: { release-notes: app-notes } }\n"
    "      all: { depends_on: [check, notes], passes: [tag], produces: { release: app-release },\n"
    "             stop_on_failure: true, help: r }\n")


def test_a_publish_consuming_what_only_a_tag_leaf_produces_is_refused_naming_it():
    """Marco, 2026-12-11: a publish run may start on every green push, so it never runs a leaf on the tag alone, and
    what it would consume from one is refused by name (`publishpipeline._refuse_tag_alone_producers`, a DIAGNOSIS)
    rather than by `handoff.plan`'s "no job in this workflow produces it"."""
    # act / assert
    with pytest.raises(ValueError, match=r"publish aggregate 'release publish' consumes 'app-checked-arm64' "
                                         r"\('release push-image'\), and nothing in the publish run builds it: "
                                         r"'test image-arm64' produces it and runs on the tag alone"):
        _workflows(_product().replace(_HEAD, _RELEASED, 1))


def test_the_release_runs_the_tag_leaf_the_publish_may_not():
    """The other side: without the publish aggregate the same product renders, and the release's `artifacts` job runs
    the arm64 check."""
    # act
    doc = _rendered(_RELEASED, "release")

    # assert
    assert any("test image-arm64" in run for run in _runs(doc["jobs"]["artifacts"]))


def test_a_tag_leaf_in_a_product_with_a_publish_and_no_release_is_refused():
    """Without a ReleaseCommand nothing runs the tag leaf, the publish included: refused before the publish is
    derived, naming the leaf."""
    # act / assert
    with pytest.raises(ValueError, match=r"'test image-arm64' declares `ci: \{ skip: \}` with `cadence: tag`.*no "
                                         r"release.yml is derived \(this manifest declares no ReleaseCommand\)"):
        _workflows(_product().replace(_HEAD, _ARM64, 1))


def test_a_publish_aggregate_planning_a_tag_leaf_is_refused_naming_both():
    """si#1098 review: a tag leaf the publish aggregate plans itself would run in the publish workflow on every green
    push, which `cadence: tag` says it does not; the two contradict, so generation refuses rather than drop either."""
    # arrange
    text = _product(aggregate="{ depends_on: [image-arm64, push-image], passes: [tag], "
                              "ci: { publish: [push, dispatch] }, help: p }").replace(_HEAD, _RELEASED, 1)

    # act / assert
    with pytest.raises(ValueError, match=r"publish aggregate 'release publish' plans 'test image-arm64', which "
                                         r"declares `ci: \{ skip: \}` with `cadence: tag`: it runs on the tag alone"):
        _workflows(text)
