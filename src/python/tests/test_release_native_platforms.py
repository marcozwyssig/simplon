"""si#1321: `ci: { native: [linux/arm64] }` on the release builds that platform in a job of its own, on a machine that is it.

The release body's half, one index out of several machines' archives, is `test_image_parts.py`; a real registry holds it
in `test_image_per_platform_e2e.py`. GitHub's arm64 machine itself is seen by a real release alone.
"""
from __future__ import annotations

import json
import re

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import cipipeline, workflowgen

DEMO = """
product: demo
runner: { kind: self-hosted-container, labels: [self-hosted, demo] }
artifacts:
  app: { kind: image, registry: ghcr.io/owner, repository: app, dockerfile: Dockerfile, context: ., platforms: [linux/amd64, linux/arm64] }
  app-oci: { kind: directory, path: build/oci/app }
  app-check: { kind: test-result, path: build/test/app.json }
  lib: { kind: directory, path: build/lib }
  bin-arm: { kind: file, path: build/bin/app-arm64, platform: linux/arm64 }
  bin-arm-check: { kind: test-result, path: build/test/bin-arm.json }
  one: { kind: image, registry: ghcr.io/owner, repository: one, dockerfile: Dockerfile, context: ., platforms: [linux/amd64] }
  one-oci: { kind: directory, path: build/oci/one }
  one-check: { kind: test-result, path: build/test/one.json }
  notes: { kind: release-notes, path: build/release/notes.md }
  tag: { kind: tag }
  release: { kind: release }
ci:
  build:
    commands:
      lib: { task: "toolchain:run", produces: { out: lib }, with: { image: "busybox:1", argv: [make] } }
      app: { task: "build:image", produces: { image: app, archive: app-oci } }
      bin-arm: { task: "build:image-file", consumes: { image: app }, produces: { file: bin-arm }, with: { inside: /app } }
      one: { task: "build:image", produces: { image: one, archive: one-oci } }
  test:
    commands:
      app: { task: "test:image", consumes: { image: app, source: lib }, produces: { test-result: app-check } }
      bin-arm: { task: "test:file", consumes: { file: bin-arm }, produces: { test-result: bin-arm-check } }
      one: { task: "test:image", consumes: { image: one }, produces: { test-result: one-check } }
  release:
    commands:
      check: { task: "release:check" }
      notes: { task: "release:notes", produces: { release-notes: notes } }
      tag: { task: "release:tag", consumes: { release-notes: notes }, produces: { tag: tag } }
      all: { depends_on: [check, notes, tag], passes: [tag], produces: { release: release }, stop_on_failure: true,
             help: "The release.", ci: { native: [linux/arm64] } }
      push-app: { task: "release:image", consumes: { image: app, archive: app-oci, evidence: [app-check] } }
      push-one: { task: "release:image", consumes: { image: one, archive: one-oci, evidence: [one-check] } }
"""
NATIVE = "artifacts-linux-arm64"


def _text(text: str = DEMO) -> str:
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="demo.yaml")
    data = yaml.safe_load(text)
    release = {w.key: w for w in cipipeline.workflows(loaded, data, product="demo")}["release"]
    return workflowgen.render(release, manifest=loaded, product="demo", source="demo.yaml",
                              artifacts=artifactsection.declared(data))


def _jobs(text: str = DEMO) -> dict:
    return yaml.safe_load(_text(text))["jobs"]


def _commands(job: dict) -> list[str]:
    """The product's commands of a job, without the launcher in front."""
    found = [re.search(r"\./demo\.sh ((?:build|test|release) .*)", str(step.get("run", ""))) for step in job["steps"]]
    return [each.group(1).strip() for each in found if each]


def test_the_native_platform_gets_a_job_on_its_own_machine_and_the_rest_stays():
    jobs = _jobs()
    assert jobs[NATIVE]["runs-on"] == "ubuntu-24.04-arm"
    assert jobs["artifacts"]["runs-on"] == ["self-hosted", "demo"]
    assert _commands(jobs[NATIVE]) == ["build app --tag \"$RELEASE_VERSION\" --platform linux/arm64 --part",
                                       "test app --tag \"$RELEASE_VERSION\" --platform linux/arm64"]
    rest = _commands(jobs["artifacts"])
    assert "build app --tag \"$RELEASE_VERSION\" --platform linux/amd64 --part" in rest
    assert "test app --tag \"$RELEASE_VERSION\" --platform linux/amd64" in rest
    assert "build one --tag \"$RELEASE_VERSION\"" in rest and "build lib" in rest


def test_no_job_registers_an_emulator_and_the_new_one_stamps_and_checks_the_tag():
    text = _text()
    assert "setup-qemu" not in text
    names = [step.get("name") for step in yaml.safe_load(text)["jobs"][NATIVE]["steps"]]
    assert {"Cut the tag in this checkout", "The tag is on origin at this commit",
            "The build will be stamped with the version"} <= set(names)


def test_what_the_test_mounts_is_built_once_and_handed_to_the_native_job():
    """The toolchain image need not exist for the other platform, and both machines test the same bytes."""
    jobs = _jobs()
    assert "build lib" not in _commands(jobs[NATIVE])
    assert "artifacts" in jobs[NATIVE]["needs"]
    downloaded = [step["with"]["name"] for step in jobs[NATIVE]["steps"] if "download-artifact" in str(step.get("uses"))]
    assert downloaded == ["lib"]


def test_a_native_job_that_needs_nothing_runs_beside_artifacts():
    assert _jobs(DEMO.replace(", source: lib", ""))[NATIVE]["needs"] == "release"


def test_each_machine_hands_its_part_on_under_a_name_of_its_own_and_the_push_takes_both():
    jobs = _jobs()

    def names(job: str, action: str) -> set[str]:
        return {step["with"]["name"] for step in jobs[job]["steps"] if action in str(step.get("uses"))}

    assert names(NATIVE, "upload-artifact") == {f"app-oci@{NATIVE}", f"app-check@{NATIVE}"}
    assert names("artifacts", "upload-artifact") >= {"app-oci@artifacts", "app-check@artifacts", "one-oci", "one-check"}
    push = jobs["push-app"]
    assert set(push["needs"]) == {"release", "artifacts", NATIVE}
    assert names("push-app", "download-artifact") == {f"{artifact}@{job}" for artifact in ("app-oci", "app-check")
                                                      for job in ("artifacts", NATIVE)}
    assert {step["working-directory"] for step in push["steps"] if "working-directory" in step} == {
        "build/cells/artifacts", f"build/cells/{NATIVE}"}
    assert set(jobs["push-one"]["needs"]) == {"release", "artifacts"}


def test_the_parts_cross_through_the_cache_too():
    text = DEMO.replace("runner: {", "handoffs: cache\nrunner: {", 1)
    jobs = _jobs(text)
    for source in ("artifacts", NATIVE):
        assert "handoff-app-oci" in jobs[source]["outputs"]
        keys = {step["with"]["key"] for step in jobs[source]["steps"] if "cache/save" in str(step.get("uses"))}
        assert any(key.endswith(f"app-oci@{source}") for key in keys)
    asked = [step["env"] for step in jobs["push-app"]["steps"] if str(step.get("name", "")).startswith("Look up app-oci")]
    assert [env["HANDED"] for env in asked] == [f"${{{{ needs.{job}.outputs.handoff-app-oci }}}}"
                                                for job in ("artifacts", NATIVE)]
    into = {step["env"]["INTO"] for step in jobs["push-app"]["steps"] if "INTO" in step.get("env", {})}
    assert into == {"build/cells/artifacts", f"build/cells/{NATIVE}"}


def test_a_file_of_the_native_platform_is_made_and_tested_there():
    text = DEMO.replace("      push-app:", """      attach:
        task: "release:github-attach"
        consumes: { files: [bin-arm], evidence: [bin-arm-check] }
      push-app:""").replace("kind: file, path: build/bin/app-arm64", "kind: file, asset_name: app-arm64, path: build/bin/app-arm64")
    jobs = _jobs(text)
    assert [each.split(" --")[0] for each in _commands(jobs[NATIVE])] == ["build app", "build bin-arm", "test app", "test bin-arm"]
    assert not any("bin-arm" in each for each in _commands(jobs["artifacts"]))


def test_without_the_key_the_release_is_what_it_was():
    jobs = _jobs(DEMO.replace(", ci: { native: [linux/arm64] }", ""))
    assert NATIVE not in jobs
    assert "build app --tag \"$RELEASE_VERSION\"" in _commands(jobs["artifacts"])


@pytest.mark.parametrize("before, after, said", [
    ("native: [linux/arm64]", "native: linux/arm64", "non-empty list of platforms as buildx spells them"),
    ("native: [linux/arm64]", "native: [linux/arm/v7]", "GitHub has no hosted Linux machine for linux/arm/v7"),
    ("platforms: [linux/amd64, linux/arm64]", "platforms: [linux/amd64]", "nothing the release builds or tests is for linux/arm64"),
    ("platforms: [linux/amd64, linux/arm64]", "platforms: [linux/amd64, linux/arm64, linux/s390x]",
     "one job builds one platform of it"),
])
def test_what_would_shape_nothing_or_cannot_be_built_is_refused(before, after, said):
    assert before in DEMO
    with pytest.raises(ValueError, match=re.escape(said)):
        _text(DEMO.replace(before, after, 1))


def test_a_command_pinned_to_a_platform_runs_on_that_machine_alone():
    text = DEMO.replace("      bin-arm: { task: \"test:file\"", "      app-arm: { task: \"test:image\", consumes: { image: app }, "
                        "produces: { test-result: app-arm-check }, with: { platform: linux/arm64, argv: more } }\n"
                        "      bin-arm: { task: \"test:file\"").replace(
        "\n  bin-arm: {", "\n  app-arm-check: { kind: test-result, path: build/test/app-arm.json }\n  bin-arm: {").replace(
        "evidence: [app-check]", "evidence: [app-check, app-arm-check]")
    jobs = _jobs(text)
    assert 'test app-arm --tag "$RELEASE_VERSION"' in _commands(jobs[NATIVE])
    assert not any("app-arm" in each for each in _commands(jobs["artifacts"]))


# The release aggregate itself builds, tests and pushes (the review of si#1321): the shape of a product whose one release
# command plans everything. `probe` is a task of the product, which the kernel knows only by its `platform:`.
PLANNED = """
product: demo
runner: { kind: self-hosted-container, labels: [self-hosted, demo] }
tasks:
  probe: { impl: "test_release_native_platforms:probe", help: "Ask the image.", unattended: true }
artifacts:
  app: { kind: image, registry: ghcr.io, repository: owner/app, dockerfile: Dockerfile, context: ., platforms: [linux/amd64, linux/arm64] }
  app-oci: { kind: directory, path: build/oci/app }
  tools: { kind: directory, path: build/tools }
  fixture: { kind: directory, path: build/fixture }
  runs-amd64: { kind: test-result, path: build/test/runs-amd64.json }
  runs-arm64: { kind: test-result, path: build/test/runs-arm64.json }
  bin-amd64: { kind: file, path: build/bin/app-amd64, asset_name: app-amd64, platform: linux/amd64 }
  bin-arm64: { kind: file, path: build/bin/app-arm64, asset_name: app-arm64, platform: linux/arm64 }
  bin-amd64-check: { kind: test-result, path: build/test/bin-amd64.json }
  bin-arm64-check: { kind: test-result, path: build/test/bin-arm64.json }
  assets: { kind: release-assets, path: build/release/assets.json }
  notes: { kind: release-notes, path: build/release/notes.md }
  tag: { kind: tag }
  release: { kind: release }
ci:
  prepare: [build tools]
  build:
    commands:
      tools: { task: "toolchain:run", produces: { out: tools }, with: { image: "busybox:1", argv: [make, tools] }, ci: { skip: "a preparation" } }
      fixture: { task: "toolchain:run", produces: { out: fixture }, with: { image: "busybox:1", argv: [make] } }
      app: { task: "build:image", produces: { image: app, archive: app-oci }, ci: { skip: "the release" } }
      bin-amd64: { task: "build:image-file", consumes: { image: app }, produces: { file: bin-amd64 }, with: { inside: /app, source: local }, ci: { skip: "the release" } }
      bin-arm64: { task: "build:image-file", consumes: { image: app }, produces: { file: bin-arm64 }, with: { inside: /app, source: local }, ci: { skip: "the release" } }
  test:
    commands:
      runs-amd64: { task: "test:image", consumes: { image: app }, produces: { test-result: runs-amd64 }, with: { platform: linux/amd64 }, ci: { skip: "the release" } }
      runs-arm64: { task: "test:image", consumes: { image: app }, produces: { test-result: runs-arm64 }, with: { platform: linux/arm64 }, ci: { skip: "the release" } }
      probe-amd64: { task: probe, with: { platform: linux/amd64 }, ci: { skip: "the release" } }
      probe-arm64: { task: probe, with: { platform: linux/arm64 }, ci: { skip: "the release" } }
      bin-amd64: { task: "test:file", consumes: { file: bin-amd64 }, produces: { test-result: bin-amd64-check }, ci: { skip: "the release" } }
      bin-arm64: { task: "test:file", consumes: { file: bin-arm64 }, produces: { test-result: bin-arm64-check }, ci: { skip: "the release" } }
  release:
    commands:
      check: { task: "release:check" }
      notes: { task: "release:notes", produces: { release-notes: notes } }
      draft: { task: "release:github-draft", consumes: { release-notes: notes } }
      attach: { task: "release:github-attach", consumes: { files: [bin-amd64, bin-arm64], evidence: [bin-amd64-check, bin-arm64-check] }, produces: { release-assets: assets } }
      tag: { task: "release:tag", consumes: { release-notes: notes }, produces: { tag: tag } }
      push: { task: "release:image", consumes: { image: app, archive: app-oci, evidence: [runs-amd64, runs-arm64] } }
      publish: { task: "release:github-publish" }
      all:
        depends_on: [check, notes, draft, build fixture, build app, test runs-amd64, test runs-arm64, test probe-amd64, test probe-arm64,
                     build bin-amd64, build bin-arm64, test bin-amd64, test bin-arm64, attach, tag, release push, publish]
        passes: [tag]
        produces: { release: release }
        stop_on_failure: true
        help: "The release."
        ci: { native: [linux/arm64] }
"""
BEFORE = "release-linux-arm64"


def probe(platform: str = "") -> int:
    return 0


def _short(job: dict) -> list[str]:
    return [each.split(" --")[0] for each in _commands(job)]


def test_what_the_release_command_itself_plans_for_the_platform_moves_too():
    """Everything of the platform runs on its machine, before `release`, which pushes after the parts."""
    jobs = _jobs(PLANNED)
    assert set(jobs) == {"commit", BEFORE, "release"}
    native = jobs[BEFORE]
    assert native["runs-on"] == "ubuntu-24.04-arm" and native["needs"] == "commit"
    assert _short(native) == ["build tools", "build app", "test runs-arm64", "test probe-arm64", "build bin-arm64", "test bin-arm64"]
    assert "build app --tag \"$RELEASE_VERSION\" --platform linux/arm64 --part" in _commands(native)
    release = jobs["release"]
    assert set(release["needs"]) == {"commit", BEFORE}
    assert "build app --tag \"$RELEASE_VERSION\" --platform linux/amd64 --part" in _commands(release)
    assert not any("arm64" in each for each in _commands(release))
    assert _short(release)[-3:] == ["release tag", "release push", "release publish"]


def test_the_release_job_takes_the_other_machines_part_beside_its_own():
    jobs = _jobs(PLANNED)

    def names(job: str, action: str) -> set[str]:
        return {step["with"]["name"] for step in jobs[job]["steps"] if action in str(step.get("uses"))}

    sent = {f"app-oci@{BEFORE}", "runs-arm64", "bin-arm64", "bin-arm64-check"}
    assert names(BEFORE, "upload-artifact") == sent == names("release", "download-artifact")
    assert not names("release", "upload-artifact") - {"test-report"}


def test_the_native_job_builds_the_release_commit_under_the_release_version_and_writes_nothing():
    native = _jobs(PLANNED)[BEFORE]
    checkout = next(step for step in native["steps"] if "actions/checkout" in str(step.get("uses")))
    assert checkout["with"]["ref"] == "${{ needs.commit.outputs.commit }}"
    assert {"Cut the tag in this checkout", "The build will be stamped with the version"} <= {
        step.get("name") for step in native["steps"]}
    assert "write" not in native["permissions"].values()


def test_a_release_command_that_plans_nothing_for_the_platform_has_no_job_before_it():
    assert set(_jobs()) & {"commit", BEFORE} == set()


def test_without_the_key_the_planned_release_is_one_job():
    assert set(_jobs(PLANNED.replace("ci: { native: [linux/arm64] }", "ci: { timeout_minutes: 90 }"))) == {"release"}


@pytest.mark.parametrize("before, after, said", [
    # The push that bakes again from this machine's builder would build the other platform emulated.
    ("image: app, archive: app-oci, evidence", "image: app, evidence", "'release push' publishes 'app' without `archive:`"),
    # A path is not a declared input, so nothing would hand it over.
    ("with: { platform: linux/arm64 }, ci: { skip: \"the release\" } }\n      probe-amd64",
     "with: { platform: linux/arm64, mount: \"build/fixture:/work\" }, ci: { skip: \"the release\" } }\n      probe-amd64",
     "'test runs-arm64' mounts 'build/fixture', which 'build fixture' makes"),
    # Reads the published image on a real run, and runs before anything is published.
    ("bin-arm64: { task: \"build:image-file\", consumes: { image: app }, produces: { file: bin-arm64 }, with: { inside: /app, source: local }",
     "bin-arm64: { task: \"build:image-file\", consumes: { image: app }, produces: { file: bin-arm64 }, with: { inside: /app }",
     "Pin `source: local`"),
])
def test_what_cannot_move_is_named_at_generation_with_the_way_out(before, after, said):
    assert before in PLANNED
    text = PLANNED.replace(before, after, 1)
    if "source: local" in said:    # only a copy listed after the push reads the registry
        text = text.replace("build bin-arm64, test bin-amd64, test bin-arm64, attach, tag, release push,",
                            "test bin-amd64, tag, release push, build bin-arm64, test bin-arm64, attach,")
    with pytest.raises(ValueError, match=re.escape(said)):
        _text(text)


def test_a_mounted_path_a_preparation_makes_is_there_on_every_machine():
    text = PLANNED.replace("prepare: [build tools]", "prepare: [build tools, build fixture]").replace(
        "with: { platform: linux/arm64 }, ci: { skip: \"the release\" } }\n      probe-amd64",
        "with: { platform: linux/arm64, mount: \"build/fixture:/work\" }, ci: { skip: \"the release\" } }\n      probe-amd64")
    assert "build fixture" in _short(_jobs(text)[BEFORE])


def test_an_input_the_release_job_makes_is_a_loop_and_the_message_names_the_key():
    text = PLANNED.replace("consumes: { image: app }, produces: { test-result: runs-arm64 }",
                           "consumes: { image: app, source: fixture }, produces: { test-result: runs-arm64 }")
    with pytest.raises(ValueError, match="jobs need each other") as refused:
        _text(text)
    assert "ci: native:" in str(refused.value) and "ci: prepare:" in str(refused.value)


def test_a_test_of_the_machines_own_platform_runs_on_each_machine():
    """`platform: native` is one platform, and an image is published once every platform was tested."""
    jobs = _jobs(DEMO.replace("produces: { test-result: app-check } }", "produces: { test-result: app-check }, with: { platform: native } }"))
    for job in ("artifacts", NATIVE):
        assert "test app --tag \"$RELEASE_VERSION\"" in _commands(jobs[job])


def test_the_other_machines_part_lands_beside_the_release_jobs_own_and_not_on_it():
    """`release` builds its part at the artifact's own path, after what it was handed is unpacked."""
    text = PLANNED.replace("produces: { test-result: runs-arm64 }, with: { platform: linux/arm64 }", "produces: { test-result: runs-arm64 }")
    steps = _jobs(text)["release"]["steps"]
    where = {step["name"]: step.get("working-directory") for step in steps if str(step.get("name", "")).startswith("Take ")}
    assert where[f"Take app-oci@{BEFORE} into build/cells/{BEFORE}"] == f"build/cells/{BEFORE}"
    assert where[f"Take runs-arm64@{BEFORE} into build/cells/{BEFORE}"] == f"build/cells/{BEFORE}"
    assert where["Take bin-arm64 into the checkout"] is None


def test_the_parts_are_joined_before_the_tag_is_cut_on_a_real_run_and_on_a_dry_run():
    steps = _jobs(PLANNED)["release"]["steps"]
    lines = [str(step.get("run", "")) for step in steps]
    joined = lines.index("exec ./demo.sh release push --tag \"$RELEASE_VERSION\" --dry-run")
    assert "if" not in steps[joined] and "GITHUB_TOKEN" not in steps[joined].get("env", {})
    assert joined < next(at for at, line in enumerate(lines) if "./demo.sh release tag" in line)
    assert joined > next(at for at, line in enumerate(lines) if "test runs-amd64" in line)


def test_a_release_with_no_part_from_elsewhere_rehearses_no_push():
    text = PLANNED.replace("native: [linux/arm64]", "timeout_minutes: 90")
    assert not any("--dry-run" in each for each in _commands(_jobs(text)["release"]))


def test_a_check_planned_after_the_push_is_refused_and_both_are_named():
    text = PLANNED.replace("test probe-arm64,", "", 1).replace("release push, publish]", "release push, test probe-arm64, publish]")
    with pytest.raises(ValueError, match="'test probe-arm64' comes after 'release push'"):
        _text(text)


def test_a_command_that_makes_a_file_runs_once_though_its_platform_is_the_machines():
    text = PLANNED.replace("with: { image: \"busybox:1\", argv: [make] }", "with: { image: \"busybox:1\", argv: [make], platform: native }")
    jobs = _jobs(text)
    assert "build fixture" in _short(jobs["release"]) and "build fixture" not in _short(jobs[BEFORE])


def test_a_products_own_task_for_the_machines_own_platform_runs_on_every_machine():
    text = PLANNED.replace("probe-arm64: { task: probe, with: { platform: linux/arm64 }", "probe-arm64: { task: probe, with: { platform: native }")
    jobs = _jobs(text)
    assert "test probe-arm64" in _commands(jobs[BEFORE]) and "test probe-arm64" in _commands(jobs["release"])


def test_such_a_task_alone_makes_no_machine():
    text = DEMO.replace("\nartifacts:\n", "\ntasks:\n  probe: { impl: \"test_release_native_platforms:probe\", help: \"Ask.\", unattended: true }\nartifacts:\n", 1)
    text = text.replace("  test:\n    commands:\n", "  test:\n    commands:\n      probe: { task: probe, with: { platform: native } }\n", 1)
    jobs = _jobs(text.replace("depends_on: [check, notes, tag]", "depends_on: [check, notes, test probe, tag]"))
    assert BEFORE not in jobs and "test probe" in _commands(jobs["release"])


def test_a_mount_of_the_directory_above_what_the_plan_makes_is_refused_too():
    text = PLANNED.replace("with: { platform: linux/arm64 }, ci: { skip: \"the release\" } }\n      probe-amd64",
                           "with: { platform: linux/arm64, mount: \"build:/work\" }, ci: { skip: \"the release\" } }\n      probe-amd64")
    with pytest.raises(ValueError, match="'test runs-arm64' mounts 'build', which holds what 'release notes' makes"):
        _text(text)


def test_the_native_job_holds_no_write_scope_whatever_its_commands_ask_for(monkeypatch):
    asked = cipipeline.scopes_of
    monkeypatch.setattr(cipipeline, "scopes_of", lambda spec: {**asked(spec), "checks": "write"})
    assert "write" not in _jobs(PLANNED)[BEFORE]["permissions"].values()


# --- what a `test:report` of the release says about a level that moved ------------------------------------------------

REPORTED = (PLANNED.replace("\nci:\n", """
suites:
  gates: [{ name: system, suite: tests/system, results: clear, junit: system.xml }]
ci:
""", 1).replace("      probe-arm64:", """      acceptance: { task: probe, with: { platform: linux/arm64 }, ci: { skip: "the release" } }
      report: { task: "test:report" }
      probe-arm64:""", 1).replace("attach, tag,", "test acceptance, test report, attach, tag,", 1))


def _elsewhere(text: str) -> object:
    said = _jobs(text)["release"]["env"].get("DELIVERY_TEST_ELSEWHERE")
    return json.loads(said) if said else None


def test_the_release_job_knows_which_job_ran_a_level_that_moved():
    assert _elsewhere(REPORTED) == {"test-acceptance": {BEFORE: "green"}}


def test_a_level_on_every_machine_is_said_to_be_planned_here_too():
    text = REPORTED.replace("acceptance: { task: probe, with: { platform: linux/arm64 }", "acceptance: { task: probe, with: { platform: native }")
    assert _elsewhere(text) == {"test-acceptance": {"": "", BEFORE: "green"}}


@pytest.mark.parametrize("text", [
    REPORTED.replace("test acceptance, ", ""),                                            # no level moved
    REPORTED.replace("test report, ", ""),                                                # nothing reports
    REPORTED.replace("ci: { native: [linux/arm64] }", "ci: { timeout_minutes: 90 }")])    # no other job
def test_nothing_is_said_where_there_is_nothing_to_say(text):
    assert _elsewhere(text) is None
