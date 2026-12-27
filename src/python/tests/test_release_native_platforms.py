"""si#1321: `ci: { native: [linux/arm64] }` on the release builds that platform in a job of its own, on a machine that is it.

The release body's half, one index out of several machines' archives, is `test_image_parts.py`; a real registry holds it
in `test_image_per_platform_e2e.py`. GitHub's arm64 machine itself is seen by a real release alone.
"""
from __future__ import annotations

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
    ("platforms: [linux/amd64, linux/arm64]", "platforms: [linux/amd64]", "nothing the `artifacts` job builds is for linux/arm64"),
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
