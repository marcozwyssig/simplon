"""si#686: native binaries per OS runner. A release member that is an aggregate with `ci: { runner: }` of a kind that is
a platform cell (`github-macos-arm64`, `github-windows-x64`) runs in a job of its own on that GitHub-hosted machine,
before `release`, on the commit a `commit` job fixed, with the tag cut and the version stamped as the release job
does; the release job takes the binaries and their smoke records through the hand-off and attaches them. The same
aggregate runs on its cadence in a CI file of its own (si#1167), which is the CI smoke Marco asked for.

Measured on generated workflows only: nothing here runs a macOS or Windows runner (the PR for si#686 lists what the
first real release run must check).
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from simplon.manifest import artifactsection, runners
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.model.work import EnvValue
from simplon.tasks import hostnative, taskgen, workflowgen, workflows

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

_PRODUCT = """
product: app
words: 2
commands:
  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }
artifacts:
  app-release: { kind: release }
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-darwin-arm64: { kind: binary, path: build/release/files/app-darwin-arm64, platform: darwin/arm64, asset_name: "app-{tag}-darwin-arm64" }
  app-windows-amd64: { kind: binary, path: build/release/files/app-windows-amd64.exe, platform: windows/amd64, asset_name: "app-{tag}-windows-amd64.exe" }
  app-darwin-version: { kind: test-result, path: build/test/app-darwin-version.json }
  app-windows-version: { kind: test-result, path: build/test/app-windows-version.json }
  graalvm-macos: { kind: file, path: build/dist/graalvm-macos.tar.gz, url: "https://example.org/g.tar.gz", sha256: "0000000000000000000000000000000000000000000000000000000000000000" }
  graalvm-windows: { kind: file, path: build/dist/graalvm-windows.zip, url: "https://example.org/g.zip", sha256: "1111111111111111111111111111111111111111111111111111111111111111" }
ci:
  build:
    tasks:
      native-macos-bin:
        command: "build:compile"
        produces: { binary: app-darwin-arm64 }
        with: { tool: gradle, target: ":cli:nativeCompile", toolchains: [graalvm-macos], timeout: 1800 }
      native-windows-bin:
        command: "build:compile"
        produces: { binary: app-windows-amd64 }
        with: { tool: gradle, target: ":cli:nativeCompile", toolchains: [graalvm-windows], timeout: 1800 }
  test:
    tasks:
      unit: { command: ship, level: unit, type: functional }
      native-macos-version:
        command: "test:host-file"
        level: system
        consumes: { file: app-darwin-arm64 }
        produces: { test-result: app-darwin-version }
        with: { argv: "--version", expect: "app {tag}", timeout: 60 }
      native-windows-version:
        command: "test:host-file"
        level: system
        consumes: { file: app-windows-amd64 }
        produces: { test-result: app-windows-version }
        with: { argv: "--version", expect: "app {tag}", timeout: 60 }
      native-macos:
        depends_on: [native-macos-bin, native-macos-version]
        ci: { cadence: "23 3 * * 1", runner: github-macos-arm64, timeout_minutes: 60 }
        help: m
      native-windows:
        depends_on: [native-windows-bin, native-windows-version]
        ci: { cadence: "23 3 * * 1", runner: github-windows-x64, timeout_minutes: 60 }
        help: w
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      draft: { command: "release:github-draft", consumes: { release-notes: app-notes } }
      attach:
        command: "release:github-attach"
        consumes: { files: [app-darwin-arm64, app-windows-amd64], evidence: [app-darwin-version, app-windows-version] }
      tag: { command: "release:tag" }
      publish: { command: "release:github-publish" }
      all: { depends_on: [check, notes, draft, native-macos, native-windows, attach, tag, publish], passes: [tag], produces: { release: app-release }, stop_on_failure: true, help: p }
"""


def _rendered(text: str, tmp_path: Path) -> dict[str, dict]:
    """Every generated workflow of `text`, parsed back, by file name."""
    manifest = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = yaml.safe_load(text)
    out = {}
    for workflow in workflows.assemble(manifest, data, product="app", root=tmp_path):
        if workflow.generated:
            out[workflow.path.rsplit("/", 1)[-1]] = yaml.safe_load(workflowgen.render(
                workflow, manifest=manifest, product="app", source="app.yaml", environments=data,
                artifacts=artifactsection.declared(data)))
    return out


def _needs(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def _runs(job: dict) -> list[str]:
    return [step["run"] for step in job["steps"] if "run" in step]


@pytest.fixture(scope="module")
def release(tmp_path_factory) -> dict:
    return _rendered(_PRODUCT, tmp_path_factory.mktemp("app"))["release.yml"]


# --- the runner kinds ------------------------------------------------------------------------------------

@pytest.mark.parametrize(("kind", "cell"), [("github-macos-arm64", "macos-arm64"),
                                            ("github-windows-x64", "windows-x64")])
def test_a_hosted_kind_is_its_platform_cell_and_takes_the_cells_label(kind, cell):
    runner, labels = runners.resolve(kind, "test")

    assert runner.platform == cell
    assert labels == (workflowgen.host_cell(runner).label,)
    assert runner.disk_persists is False
    assert runner.env == {"DELIVERY_ROUTE": "venv"}


def test_the_hosted_kinds_cannot_emulate_and_the_older_kinds_are_no_cell():
    assert not runners.TABLE["github-macos-arm64"].platform == ""
    assert {kind for kind, runner in runners.TABLE.items() if runner.platform} == {"github-macos-arm64",
                                                                                     "github-windows-x64"}
    from simplon.model import workflowschema
    assert workflowschema.RUNNER_KINDS["github-macos-arm64"].can_emulate is False
    assert workflowschema.RUNNER_KINDS["github-windows-x64"].can_emulate is False


# --- cmd -------------------------------------------------------------------------------------------------

def test_in_cmd_a_variable_is_percent_quoted_and_a_literal_is_double_quoted():
    seen = frozenset({"RELEASE_VERSION"})

    assert workflowgen._rendered(EnvValue("RELEASE_VERSION"), seen, "cmd") == '"%RELEASE_VERSION%"'
    assert workflowgen._rendered("a b", seen, "cmd") == '"a b"'
    assert workflowgen._rendered('say "hi"', seen, "cmd") == '"say ""hi"""'
    assert workflowgen._rendered("plain-1.0", seen, "cmd") == "plain-1.0"
    assert workflowgen._rendered(EnvValue("RELEASE_VERSION"), seen, None) == '"$RELEASE_VERSION"'
    assert workflowgen._rendered("a b", seen, "bash") == "'a b'"


# --- the release -----------------------------------------------------------------------------------------

def test_the_commit_job_and_the_host_jobs_run_before_the_release_which_waits_for_them(release):
    jobs = list(release["jobs"])

    assert jobs[:4] == ["commit", "test-native-macos", "test-native-windows", "release"]
    assert _needs(release["jobs"]["release"]) == ["commit", "test-native-macos", "test-native-windows"]
    for host in ("test-native-macos", "test-native-windows"):
        assert _needs(release["jobs"][host]) == ["commit"]


def test_every_host_job_checks_out_the_commit_the_commit_job_fixed_and_so_does_the_release(release):
    commit = release["jobs"]["commit"]
    assert commit["outputs"]["commit"] == "${{ steps.commit.outputs.commit }}"
    for host in ("test-native-macos", "test-native-windows"):
        checkout = next(step for step in release["jobs"][host]["steps"] if "checkout" in step.get("uses", ""))
        assert checkout["with"]["ref"] == "${{ needs.commit.outputs.commit }}"
    fixing = next(step for step in release["jobs"]["release"]["steps"] if step.get("id") == "commit")
    assert fixing["env"]["RELEASE_COMMIT"] == "${{ inputs.commit || needs.commit.outputs.commit }}"


def test_a_host_job_runs_on_its_cell_with_the_venv_route_and_no_container_reap(release):
    mac, win = release["jobs"]["test-native-macos"], release["jobs"]["test-native-windows"]

    assert mac["runs-on"] == "macos-latest" and win["runs-on"] == "windows-latest"
    for job in (mac, win):
        assert job["env"]["DELIVERY_ROUTE"] == "venv"
        assert job["env"]["RELEASE_VERSION"] == "${{ inputs.version }}"
        assert not any("orphaned containers" in run for run in _runs(job))
    assert "defaults" not in mac
    assert win["defaults"] == {"run": {"shell": "cmd"}}


def test_a_host_job_checks_its_architecture_then_cuts_and_stamps_before_its_members(release):
    for key, arch, entry in (("test-native-macos", "arm64", "exec ./app.sh"), ("test-native-windows", "x86_64",
                                                                              "app.cmd")):
        steps = release["jobs"][key]["steps"]
        names = [step.get("name") or step.get("run") or step.get("uses") for step in steps]
        check = names.index(workflowgen.HOST_ARCH_CHECK_NAME)
        cut, stamp = names.index("Cut the tag in this checkout"), names.index("The build will be stamped with the version")
        version = '"%RELEASE_VERSION%"' if entry == "app.cmd" else '"$RELEASE_VERSION"'
        # si#1253: the compile takes `tag`, so its line hands the release's version on as the smoke's does.
        build = names.index(f"{entry} build native-{key.rsplit('-', 1)[1]}-bin --tag {version}")
        assert check < cut < stamp < build
        assert steps[check]["env"]["EXPECTED_ARCH"] == arch
        for at in (check, cut, stamp):
            assert steps[at]["shell"] == "bash"


def test_release_all_hands_its_tag_to_the_compile_as_to_the_smoke():
    """si#1253: `release all --tag` reaches `build:compile`, read off its body as every other taker is."""
    manifest = manifest_mod.load(_PRODUCT, catalogue=catalogue_mod.load(), manifest_path="app.yaml")

    passed = taskgen.receivers(manifest, "release", "all", manifest.spec_for("release", "all"))
    takers = {each.leaf for each in passed["tag"]}

    assert {"native-macos-bin", "native-windows-bin", "native-macos-version"} <= takers


def test_on_windows_the_launcher_is_the_cmd_file_and_the_version_reaches_it_as_cmd_reads_it(release):
    runs = _runs(release["jobs"]["test-native-windows"])

    assert "app.cmd help" in runs
    assert 'app.cmd test native-windows-version --tag "%RELEASE_VERSION%"' in runs
    assert not any("$RELEASE_VERSION" in run and run.startswith("app.cmd") for run in runs)
    guard = next(step for step in release["jobs"]["test-native-windows"]["steps"]
                 if step.get("name") == workflowgen.EMPTY_REF_NAME)
    assert guard["shell"] == "bash"


def test_the_binaries_and_their_smoke_records_cross_into_the_release_and_nothing_host_runs_there(release):
    job = release["jobs"]["release"]
    fetched = [step["with"]["name"] for step in job["steps"]
               if "download-artifact" in step.get("uses", "") and "name" in step["with"]]      # si#1476: the results go by a pattern

    assert sorted(fetched) == ["app-darwin-arm64", "app-darwin-version", "app-windows-amd64", "app-windows-version"]
    assert not any("native-" in run for run in _runs(job))
    for host in ("test-native-macos", "test-native-windows"):
        uploaded = [step["with"]["name"] for step in release["jobs"][host]["steps"]
                    if "upload-artifact" in step.get("uses", "")]
        assert len(uploaded) == 3 and uploaded[-1].startswith(f"test-results-release-{host}-")
    attach = next(run for run in _runs(job) if "release attach" in run)
    assert attach


#: si#547: the Windows host job builds the installer after the binary and installs it; attach takes both.
_WITH_MSI = (_PRODUCT
             .replace("  graalvm-windows:", "  app-windows-msi: { kind: msi, path: build/release/files/app.msi, "
                      "platform: windows/amd64, asset_name: \"app-{tag}-windows-amd64.msi\" }\n"
                      "  app-windows-msi-check: { kind: test-result, path: build/test/app-msi.json }\n"
                      "  wix: { kind: file, path: build/dist/wix314-binaries.zip, url: \"https://example.org/wix.zip\", "
                      "sha256: \"2222222222222222222222222222222222222222222222222222222222222222\" }\n"
                      "  graalvm-windows:")
             .replace("      native-macos-version:\n",
                      "      msi-windows:\n"
                      "        command: \"test:host-msi\"\n        level: system\n"
                      "        consumes: { file: app-windows-msi }\n"
                      "        produces: { test-result: app-windows-msi-check }\n"
                      "        with: { timeout: 300 }\n"
                      "      native-macos-version:\n")
             .replace("      native-windows-bin:\n",
                      "      msi-windows:\n"
                      "        command: \"build:msi\"\n"
                      "        consumes: { binary: app-windows-amd64 }\n"
                      "        produces: { msi: app-windows-msi }\n"
                      "        with: { toolchains: [wix] }\n"
                      "      native-windows-bin:\n")
             .replace("depends_on: [native-windows-bin, native-windows-version]",
                      "depends_on: [native-windows-bin, native-windows-version, build msi-windows, test msi-windows]")
             .replace("files: [app-darwin-arm64, app-windows-amd64], evidence: [app-darwin-version, app-windows-version]",
                      "files: [app-darwin-arm64, app-windows-amd64, app-windows-msi], "
                      "evidence: [app-darwin-version, app-windows-version, app-windows-msi-check]"))


def test_the_installer_is_built_and_tested_on_the_windows_host_job_and_crosses_into_the_release(tmp_path):
    """si#547: `build:msi` and `test:host-msi` are leaves of the Windows host aggregate like `build:compile`: they run
    there with the tag, WiX is cached by its sha256 (si#1265, from `toolchains:`), and the installer and its record
    reach the release job through the hand-off, which knows nothing about the kind."""
    assert _WITH_MSI.count("msi-windows") == 4
    jobs = _rendered(_WITH_MSI, tmp_path)["release.yml"]["jobs"]
    host = jobs["test-native-windows"]

    runs = _runs(host)
    assert 'app.cmd build msi-windows --tag "%RELEASE_VERSION%"' in runs
    assert 'app.cmd test msi-windows --tag "%RELEASE_VERSION%"' in runs
    assert runs.index('app.cmd build msi-windows --tag "%RELEASE_VERSION%"') > next(
        at for at, run in enumerate(runs) if "build native-windows-bin" in run)
    keys = [host["steps"][at]["with"]["key"] for at in _cache_steps(host)]
    assert keys == [_key("1" * 64, "https://example.org/g.zip", "graalvm-windows.zip"),
                    _key("2" * 64, "https://example.org/wix.zip", "wix314-binaries.zip")] * 2
    fetched = [step["with"]["name"] for step in jobs["release"]["steps"] if "download-artifact" in step.get("uses", "")]
    assert {"app-windows-msi", "app-windows-msi-check"} <= set(fetched)


#: si#530: the Windows host job packs the Chocolatey package around the msi and installs it; the release job pushes
#: the package with `release:nuget`, consuming the install test's record as its evidence.
_WITH_CHOCO = (_WITH_MSI
               .replace("  graalvm-windows:",
                        "  app-choco: { kind: nuget, registry: nuget.pkg.github.com/owner, "
                        "image: \"mcr.microsoft.com/dotnet/sdk:9.0@sha256:" + "3" * 64 + "\", path: build/choco }\n"
                        "  app-choco-check: { kind: test-result, path: build/test/app-choco.json }\n"
                        "  graalvm-windows:", 1)
               .replace("      native-macos-version:\n",
                        "      choco-windows:\n"
                        "        command: \"test:choco\"\n        level: system\n"
                        "        consumes: { nuget: app-choco }\n"
                        "        produces: { test-result: app-choco-check }\n"
                        "        with: { timeout: 600 }\n"
                        "      native-macos-version:\n", 1)
               .replace("      native-windows-bin:\n",
                        "      choco-windows:\n"
                        "        command: \"build:choco-pack\"\n"
                        "        consumes: { msi: app-windows-msi }\n"
                        "        produces: { nuget: app-choco }\n"
                        "      native-windows-bin:\n", 1)
               .replace("build msi-windows, test msi-windows]",
                        "build msi-windows, test msi-windows, build choco-windows, test choco-windows]")
               .replace("      tag: { command: \"release:tag\" }\n",
                        "      choco: { command: \"release:nuget\", consumes: { nuget: app-choco, evidence: [app-choco-check] } }\n"
                        "      tag: { command: \"release:tag\" }\n")
               .replace("native-windows, attach, tag, publish]", "native-windows, attach, tag, choco, publish]"))


def test_the_choco_package_is_packed_and_tested_on_the_windows_host_job_and_pushed_by_the_release(tmp_path):
    """si#530: `build:choco-pack` after `build:msi` and `test:choco` after it, on the Windows host job with the tag;
    the package directory and the record cross to the release job through the hand-off, where `release:nuget`
    pushes it (with the release's tag, which it maps to the package's version)."""
    assert _WITH_CHOCO.count("choco-windows") == 4
    jobs = _rendered(_WITH_CHOCO, tmp_path)["release.yml"]["jobs"]
    runs = _runs(jobs["test-native-windows"])

    built, tested = ('app.cmd build choco-windows --tag "%RELEASE_VERSION%"',
                     'app.cmd test choco-windows --tag "%RELEASE_VERSION%"')
    assert built in runs and tested in runs
    assert runs.index('app.cmd build msi-windows --tag "%RELEASE_VERSION%"') < runs.index(built) < runs.index(tested)
    fetched = [step["with"]["name"] for step in jobs["release"]["steps"] if "download-artifact" in step.get("uses", "")]
    assert {"app-choco", "app-choco-check"} <= set(fetched)
    pushed = [step for step in jobs["release"]["steps"] if "release choco" in step.get("run", "")]
    # a dispatch dry run rehearses the push (si#1315), and the token is handed to these two steps alone
    token = {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
    assert [(step["if"], step["run"], step["env"]) for step in pushed] == [
        ("${{ inputs.dry_run }}", 'exec ./app.sh release choco --tag "$RELEASE_VERSION" --dry-run', token),
        ("${{ !inputs.dry_run }}", 'exec ./app.sh release choco --tag "$RELEASE_VERSION"', token)]


def test_the_release_needs_a_host_job_whose_outputs_it_does_not_consume(tmp_path):
    """Review of #1228: `release` waited for a host job only where the hand-off added it, i.e. only where it consumes
    the job's output. A smoke-only host job (or a binary not in attach's `files:`) that failed or never got a machine
    then let the release publish, and the smoke that did not run read green. `release` needs every host job."""
    text = _PRODUCT.replace("consumes: { files: [app-darwin-arm64, app-windows-amd64], evidence: [app-darwin-version, "
                            "app-windows-version] }", "consumes: { files: [app-darwin-arm64], evidence: "
                            "[app-darwin-version] }")

    jobs = _rendered(text, tmp_path)["release.yml"]["jobs"]

    assert "test-native-windows" in _needs(jobs["release"])
    assert not any("download-artifact" in step.get("uses", "") and "windows" in step["with"]["name"]
                   for step in jobs["release"]["steps"])


def test_a_member_whose_runner_is_a_linux_kind_stays_in_the_release_job_and_derives_no_commit_job(tmp_path):
    plain = _PRODUCT.replace("github-macos-arm64", "github-ubuntu").replace("github-windows-x64", "github-ubuntu")

    jobs = _rendered(plain, tmp_path)["release.yml"]["jobs"]

    assert list(jobs) == ["release"]
    assert _needs(jobs["release"]) == []
    assert 'exec ./app.sh build native-macos-bin --tag "$RELEASE_VERSION"' in _runs(jobs["release"])


@pytest.mark.parametrize("nested", [False, True])
def test_a_platforms_aggregate_in_the_release_is_refused_as_it_would_run_on_one_platform(tmp_path, nested):
    """si#1319: it was folded into the one `release` job, so of the declared cells one ran and nothing said so."""
    text = _PRODUCT.replace("      unit: { command: ship, level: unit, type: functional }", "      unit: { command: ship, level: unit, type: functional }\n      probe: { command: ship, level: system, type: functional }\n"
                            "      cells: { depends_on: [probe], help: c, ci: { platforms: [linux-x64, macos-arm64], "
                            "cadence: manual } }\n      outer: { depends_on: [cells], help: o }")
    text = text.replace("depends_on: [check, notes,", f"depends_on: [check, {'outer' if nested else 'cells'}, notes,")

    with pytest.raises(ValueError, match="release aggregate 'release all': 'test cells' declares `ci: platforms:`") as said:
        _rendered(text, tmp_path)

    assert "linux-x64, macos-arm64" in str(said.value) and "runner: <kind>" in str(said.value)


@pytest.mark.parametrize("axis, values", [("platforms", "[linux-x64, macos-arm64]"), ("python", '["3.12", "3.13"]'),
                                          ("routes", "[venv, container]")])
@pytest.mark.parametrize("aggregate", [False, True], ids=["a-leaf", "an-aggregate"])
def test_a_member_with_an_axis_is_refused_whether_it_is_a_leaf_or_an_aggregate(tmp_path, axis, values, aggregate):
    """si#1319: a leaf with cells of its own ran once in the `release` job, exactly as the aggregate did."""
    own = f"ci: {{ {axis}: {values} }}"
    text = _PRODUCT.replace("      unit: { command: ship, level: unit, type: functional }", "      unit: { command: ship, level: unit, type: functional }\n" + (
        f"      probe: {{ depends_on: [one], help: P, {own} }}\n      one: {{ command: ship, level: system, type: functional }}" if aggregate else
        f"      probe: {{ command: ship, level: system, type: functional, {own} }}")).replace("depends_on: [check, notes,", "depends_on: [check, probe, notes,")

    with pytest.raises(ValueError, match=f"'release all': 'test probe' declares `ci: {axis}:`.*it would run once"):
        _rendered(text, tmp_path)


def test_a_machine_named_deeper_in_the_plan_gets_no_job_and_is_refused(tmp_path):
    """`hosted` reads the release's own `depends_on:`, so one planned through another aggregate ran on Linux."""
    text = _PRODUCT.replace("      unit: { command: ship, level: unit, type: functional }", "      unit: { command: ship, level: unit, type: functional }\n"
                            "      outer: { depends_on: [inner], help: o }\n      inner: { depends_on: [unit], help: i, "
                            "ci: { cadence: manual, runner: github-macos-arm64 } }").replace(
        "depends_on: [check, notes,", "depends_on: [check, outer, notes,")

    with pytest.raises(ValueError, match="'test inner' declares `ci: runner: github-macos-arm64`.*itself, where it gets a job"):
        _rendered(text, tmp_path)


def test_a_publishing_member_of_a_hosted_aggregate_is_refused_before_it_could_publish_from_the_host_job(tmp_path):
    """It would publish before `release check` and the tag. The CI derivation of the aggregate's own file refuses it
    first, so the release derivation carries no refusal of its own (`releasepipeline.hosted`)."""
    text = _PRODUCT.replace("depends_on: [native-macos-bin, native-macos-version]",
                            "depends_on: [draft, native-macos-bin, native-macos-version]\n        stop_on_failure: true")

    with pytest.raises(ValueError, match="publishes nothing - only the release publishes"):
        _rendered(text, tmp_path)


def test_a_member_of_a_hosted_aggregate_that_is_not_unattended_is_refused(tmp_path):
    """A skipped member would release past it; refused, like the publishing one, by the CI derivation first."""
    text = _PRODUCT.replace("      unit: { command: ship, level: unit, type: functional }", "      unit: { command: ship, level: unit, type: functional }\n      ask: { command: asked, level: system, type: functional }"
                            ).replace("depends_on: [native-macos-bin, native-macos-version]",
                                      "depends_on: [native-macos-bin, native-macos-version, ask]").replace(
        '  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }',
        '  ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true }\n'
        '  asked: { impl: "simplon.test_impls:nullary", help: "Asks.", unattended: false }')

    with pytest.raises(ValueError, match="declares `unattended: false`"):
        _rendered(text, tmp_path)


def test_a_weekly_hosted_aggregate_runs_once_in_a_release_never_also_as_a_called_nightly(release):
    """Marco 2026-12-15: the smoke runs on a weekly cron. release.yml calls the `cadence: nightly` aggregates as its
    complete test (`cipipeline.nightly_runs`); a weekly one is not among them, so a release bills each host once."""
    called = [job["uses"] for job in release["jobs"].values() if "uses" in job]

    assert not any("native" in uses for uses in called)
    assert sum("native-macos-bin" in run for job in release["jobs"].values() for run in _runs(job)) == 1


# --- si#1265: the toolchain download cache, carried across runs by its pinned sha256 ---------------------------

_GRAALVM_MACOS = "0" * 64


def _key(sha256: str, url: str, name: str) -> str:
    return f"simplon-dist-{sha256}-{hashlib.sha256(f'{url}\n{name}'.encode()).hexdigest()[:12]}"


_MACOS_KEY = _key(_GRAALVM_MACOS, "https://example.org/g.tar.gz", "graalvm-macos.tar.gz")


def _cache_steps(job: dict) -> list[int]:
    return [at for at, step in enumerate(job["steps"]) if str(step.get("uses", "")).startswith("actions/cache/")]


@pytest.mark.parametrize("workflow", ["release.yml", "ci-test-native-macos.yml"])
def test_a_host_job_restores_its_toolchain_cache_by_sha256_before_its_leaves_and_saves_it_last(tmp_path, workflow):
    rendered = _rendered(_PRODUCT, tmp_path)[workflow]
    job = rendered["jobs"]["test-native-macos"]
    steps = job["steps"]
    names = [step.get("name") or step.get("run") or step.get("uses") for step in steps]

    restore, save = _cache_steps(job)
    ready = next(at for at, name in enumerate(names) if str(name).startswith("Make the download cache"))

    cache = {"path": f"${{{{ runner.tool_cache }}}}/simplon/dist/{_GRAALVM_MACOS}", "key": _MACOS_KEY}
    assert steps[restore]["uses"] == workflowgen.CACHE_RESTORE_ACTION and steps[restore]["with"] == cache
    assert ready == names.index(workflowgen.HOST_ARCH_CHECK_NAME) + 1 and restore == ready + 2
    assert all(step["shell"] == "bash" for step in (steps[ready], steps[ready + 1], steps[restore + 1]))
    assert restore < next(at for at, name in enumerate(names) if "build native-macos-bin" in str(name))
    assert save == len(steps) - 1
    assert steps[save]["uses"] == workflowgen.CACHE_SAVE_ACTION and steps[save]["with"] == cache
    assert steps[save - 1]["if"] == (f"${{{{ always() && steps.{steps[ready + 1]['id']}.outcome == 'success' "
                                     f"&& steps.{steps[restore]['id']}.outputs.cache-hit != 'true' }}}}")
    assert steps[save]["if"] == f"${{{{ always() && steps.{steps[save - 1]['id']}.outputs.save == 'yes' }}}}"


def test_each_host_job_caches_the_toolchains_its_own_leaves_name_and_no_other_job_caches_any(tmp_path):
    jobs = _rendered(_PRODUCT, tmp_path)["release.yml"]["jobs"]

    keys = {key: [jobs[key]["steps"][at]["with"]["key"] for at in _cache_steps(jobs[key])] for key in jobs}

    assert keys["test-native-macos"] == [_MACOS_KEY] * 2
    assert keys["test-native-windows"] == [_key("1" * 64, "https://example.org/g.zip", "graalvm-windows.zip")] * 2
    assert keys["commit"] == keys["release"] == []


def test_a_toolchain_leaf_on_a_linux_kind_gets_no_cache_step(tmp_path):
    """si#1265's scope is the platform cells: a self-hosted kind keeps its disk, and `github-ubuntu`, which starts empty
    too (`disk_persists=False`), stays uncached until a stalled download turns such a job red."""
    plain = _PRODUCT.replace("github-macos-arm64", "github-ubuntu").replace("github-windows-x64", "github-ubuntu")

    rendered = _rendered(plain, tmp_path)

    assert not any(_cache_steps(job) for workflow in rendered.values() for job in workflow["jobs"].values())


def test_a_toolchain_name_that_is_no_pinned_file_gets_no_cache_and_one_sha256_gets_one():
    artifacts = {"jdk": artifactsection.Declared("file", False, "build/dist/jdk.zip", (), "a" * 64, "https://x/j.zip"),
                 "jdk-again": artifactsection.Declared("file", False, "build/dist/jdk.zip", (), "a" * 64,
                                                       "https://x/j.zip"),
                 "bin": artifactsection.Declared("binary", False, "build/app", ())}

    restores, saves = workflowgen.dist_cache_steps(["jdk", "bin", "undeclared", "jdk-again"], artifacts)

    assert [step.verbatim["with"]["key"] for step in restores if "with" in step.verbatim] == [_key("a" * 64, "https://x/j.zip", "jdk.zip")]
    assert restores[2].verbatim["name"] == "Restore the download cache for jdk, jdk-again"
    assert len(saves) == 2
    assert workflowgen.dist_cache_steps(["bin", "undeclared"], artifacts) == ([], [])


@pytest.mark.parametrize("moved", [{"url": "https://mirror/j.zip"}, {"path": "build/dist/other.zip"},
                                   {"mirrors": ["https://mirror/j.zip"]}])
def test_a_moved_url_mirror_or_file_name_with_the_same_sha256_is_another_key(moved):
    """A key that hits must name an entry `fetchfile._restore` takes: it refuses one recorded for another url, and
    looks under another file name, so a hit on the sha256 alone would restore a dead entry and skip the save forever."""
    body = {"kind": "file", "path": "build/dist/j.zip", "url": "https://x/j.zip", "sha256": "a" * 64}
    before = artifactsection.declared({"artifacts": {"j": body}})
    after = artifactsection.declared({"artifacts": {"j": {**body, **moved}}})

    keys = [workflowgen.dist_cache_steps(["j"], each)[0][2].verbatim["with"]["key"] for each in (before, after)]

    assert keys[0] != keys[1] and all(key.startswith(f"simplon-dist-{'a' * 64}-") for key in keys)


def test_the_declared_sha256_is_read_lower_case_as_the_fetch_reads_it():
    declared = artifactsection.declared({"artifacts": {"g": {"kind": "file", "sha256": " " + "AB" * 32 + " "}}})

    assert declared["g"].sha256 == "ab" * 32


# --- the CI cadence --------------------------------------------------------------------------------------

def test_the_hosted_aggregate_runs_on_its_cadence_on_its_cell_and_never_per_push(tmp_path):
    rendered = _rendered(_PRODUCT, tmp_path)

    for name, label in (("ci-test-native-macos.yml", "macos-latest"), ("ci-test-native-windows.yml", "windows-latest")):
        workflow = rendered[name]
        assert set(workflow[True]) == {"schedule", "workflow_dispatch"}
        job = next(iter(workflow["jobs"].values()))
        assert job["runs-on"] == label
        assert any(step.get("name") == workflowgen.HOST_ARCH_CHECK_NAME for step in job["steps"])
        assert not any("orphaned containers" in run for run in _runs(job))
    assert not any("native-" in run for run in _runs(rendered["ci.yml"]["jobs"]["ci"]))
    windows = next(iter(rendered["ci-test-native-windows.yml"]["jobs"].values()))
    assert "app.cmd build native-windows-bin" in _runs(windows)


# --- si#1247: `ci: prepare:` is the product machine's, never a platform cell's -----------------------------

_PREPARED = _PRODUCT.replace("ci:\n  build:", "support:\n  tasks:\n    warm: { command: ship }\nci:\n  prepare: [support warm]\n  build:", 1)


def test_ci_prepare_runs_in_the_release_job_and_never_on_a_host_in_the_release_or_its_own_file(tmp_path):
    """si#1247 (Marco, C1): the release's host jobs ran no `ci: prepare:` command since si#686, by construction and
    untested; the aggregate's own CI file ran them, and firn's `build toolchain` (docker) failed on macos-latest
    before its first leaf. Both runs of the one declaration now agree, and the release job keeps its preparation."""
    rendered = _rendered(_PREPARED, tmp_path)
    jobs = rendered["release.yml"]["jobs"]

    assert any(run.endswith("support warm") for run in _runs(jobs["release"]))
    assert any(run.endswith("support warm") for run in _runs(rendered["ci.yml"]["jobs"]["ci"]))
    for key, name in (("test-native-macos", "ci-test-native-macos.yml"),
                      ("test-native-windows", "ci-test-native-windows.yml")):
        assert not any("support warm" in run for run in _runs(jobs[key])), key
        own = next(iter(rendered[name]["jobs"].values()))
        assert not any("support warm" in run for run in _runs(own)), name
        assert not any(str(step.get("id", "")).startswith("prepare_install") for step in own["steps"]), name


def test_a_windows_host_job_configures_git_right_before_its_checkout_and_a_macos_one_does_not(release):
    """si#1250: core.autocrlf and core.longpaths, set in bash on the Windows machine before actions/checkout."""
    steps = release["jobs"]["test-native-windows"]["steps"]
    at = next(i for i, step in enumerate(steps) if step.get("name") == workflowgen.WINDOWS_GIT_NAME)

    assert steps[at] == {"name": "Configure git for a Windows checkout", "shell": "bash",
                         "run": "git config --global core.autocrlf true\ngit config --global core.longpaths true\n"}
    assert steps[at + 1]["uses"] == workflowgen.CHECKOUT_ACTION
    assert not any(step.get("name") == workflowgen.WINDOWS_GIT_NAME
                   for step in release["jobs"]["test-native-macos"]["steps"])


def test_a_scheduled_aggregate_on_the_windows_kind_configures_git_before_its_checkout_too(tmp_path):
    """si#1250: the aggregate's own CI file (cipipeline's gate/scheduled job through `on_host`), not only release.yml."""
    files = _rendered(_PRODUCT, tmp_path)
    steps = files["ci-test-native-windows.yml"]["jobs"]["test-native-windows"]["steps"]
    at = next(i for i, step in enumerate(steps) if step.get("name") == workflowgen.WINDOWS_GIT_NAME)

    assert "if" not in steps[at] and steps[at]["shell"] == "bash"
    assert steps[at + 1]["uses"] == workflowgen.CHECKOUT_ACTION
    assert not any(step.get("name") == workflowgen.WINDOWS_GIT_NAME
                   for step in files["ci-test-native-macos.yml"]["jobs"]["test-native-macos"]["steps"])


# --- si#1248: an advisory member of a hosted aggregate --------------------------------------------------------

_ADVISORY = (_PRODUCT
             .replace("  app-windows-version: { kind: test-result",
                      "  app-windows-acceptance: { kind: test-result, path: build/test/app-windows-acceptance.json }\n"
                      "  app-windows-version: { kind: test-result", 1)
             .replace("      native-windows:\n        depends_on: [native-windows-bin, native-windows-version]\n",
                      "      native-windows-acceptance:\n"
                      "        command: \"test:host-gradle\"\n        level: system\n        type: functional\n"
                      "        advisory: true\n"
                      "        produces: { test-result: app-windows-acceptance }\n"
                      "        with: { tool: gradle, target: acceptanceTest, args: [-PnativeStatic=false],\n"
                      "                results_from: build/test-results/acceptanceTest, timeout: 3600 }\n"
                      "      native-windows:\n"
                      "        depends_on: [native-windows-bin, native-windows-acceptance, native-windows-version]\n"
                      "        stop_on_failure: true\n", 1))


def _advisory_steps(job: dict) -> tuple[dict, dict, list[dict]]:
    """The advisory member's step, the step after it, and the steps after that."""
    steps = job["steps"]
    at = next(i for i, step in enumerate(steps) if "native-windows-acceptance" in str(step.get("run", "")))
    return steps[at], steps[at + 1], steps[at + 2:]


@pytest.mark.parametrize("workflow", ["release.yml", "ci-test-native-windows.yml"])
def test_an_advisory_member_on_a_host_is_tolerated_and_said_in_the_release_and_on_its_cadence(tmp_path, workflow):
    rendered = _rendered(_ADVISORY, tmp_path)[workflow]
    job = rendered["jobs"]["test-native-windows"] if workflow == "release.yml" else next(iter(rendered["jobs"].values()))

    leaf, said, later = _advisory_steps(job)

    assert leaf["continue-on-error"] is True and leaf["id"].startswith("leaf_test_native_windows_acceptance")
    assert said["if"] == "always()" and said["shell"] == "bash"  # bash on the Windows cell, whose default is cmd
    assert said["env"]["OUTCOME"] == f"${{{{ steps.{leaf['id']}.outcome }}}}"
    version = next(step for step in later if "native-windows-version" in str(step.get("run", "")))
    assert leaf["id"] not in str(version.get("if", ""))  # the smoke after it never waits for it
    assert "continue-on-error" not in version


def test_without_advisory_the_hosted_workflows_are_as_they_were(tmp_path):
    plain = _rendered(_PRODUCT, tmp_path / "a")
    unwritten = _rendered(_ADVISORY.replace("        advisory: true\n", "", 1), tmp_path / "b")
    leaf, after, _ = _advisory_steps(unwritten["release.yml"]["jobs"]["test-native-windows"])
    assert "continue-on-error" not in leaf and "id" not in leaf and "OUTCOME" not in str(after)
    assert plain["release.yml"]["jobs"]["test-native-macos"] == unwritten["release.yml"]["jobs"]["test-native-macos"]


def test_an_advisory_test_about_a_released_binary_is_no_evidence_the_release_must_bind(tmp_path):
    """Review of si#1248: rule 6 asks a release to bind every test result about what it releases, and the advisory
    rule forbids a release consuming an advisory leaf's result. An advisory test about the released binary is not
    evidence: rule 6 does not ask for it, so the two rules never refuse one manifest in a circle."""
    text = (_PRODUCT
            .replace("  app-windows-version: { kind: test-result",
                     "  app-windows-lsp: { kind: test-result, path: build/test/app-windows-lsp.json }\n"
                     "  app-windows-version: { kind: test-result", 1)
            .replace("      native-windows:\n        depends_on: [native-windows-bin, native-windows-version]\n",
                     "      native-windows-lsp:\n"
                     "        command: \"test:host-file\"\n        level: system\n"
                     "        advisory: true\n"
                     "        consumes: { file: app-windows-amd64 }\n"
                     "        produces: { test-result: app-windows-lsp }\n"
                     "        with: { argv: \"lsp --stdio\", timeout: 60 }\n"
                     "      native-windows:\n"
                     "        depends_on: [native-windows-bin, native-windows-version, native-windows-lsp]\n", 1))

    rendered = _rendered(text, tmp_path)  # loads: neither rule 6 nor the advisory rule refuses

    assert "release.yml" in rendered
    with pytest.raises(ValueError, match=r"'test native-windows-lsp' is `advisory`"):
        manifest_mod.load(text.replace("evidence: [app-darwin-version, app-windows-version]",
                                       "evidence: [app-darwin-version, app-windows-version, app-windows-lsp]"),
                          catalogue=catalogue_mod.load(), manifest_path="app.yaml")


def test_an_advisory_publishing_leaf_is_refused_as_a_tolerated_publish_is_no_release():
    """si#1248 point 5 (Marco, 2026-12-18): a release whose publish is tolerated is no release."""
    text = _PRODUCT.replace('      publish: { command: "release:github-publish" }',
                            '      publish: { command: "release:github-publish", advisory: true }')
    with pytest.raises(ValueError, match=r"task 'release publish' publishes, and `advisory` would tolerate its red"):
        manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


# --- si#1261: the advisory records compared across the host cells ----------------------------------------------------

_ACROSS = (_ADVISORY
           .replace("  app-darwin-version: { kind: test-result",
                    "  app-darwin-acceptance: { kind: test-result, path: build/test/app-darwin-acceptance.json }\n"
                    "  app-darwin-version: { kind: test-result", 1)
           .replace("      native-macos:\n        depends_on: [native-macos-bin, native-macos-version]\n",
                    "      native-macos-acceptance:\n"
                    "        command: \"test:host-gradle\"\n        level: system\n        type: functional\n"
                    "        advisory: true\n"
                    "        produces: { test-result: app-darwin-acceptance }\n"
                    "        with: { tool: gradle, target: acceptanceTest,\n"
                    "                results_from: build/test-results/acceptanceTest, timeout: 3600 }\n"
                    "      native-macos:\n"
                    "        depends_on: [native-macos-bin, native-macos-acceptance, native-macos-version]\n", 1))


@pytest.fixture(scope="module")
def across(tmp_path_factory) -> dict:
    return _rendered(_ACROSS, tmp_path_factory.mktemp("across"))["release.yml"]


def test_the_comparison_job_runs_after_every_host_job_whatever_they_did_and_nothing_waits_for_it(across):
    job = across["jobs"]["advisory-across-cells"]

    assert _needs(job) == ["test-native-macos", "test-native-windows"]
    assert job["if"] == "always()"
    assert job["continue-on-error"] is True  # si#1471: red where GitHub never starts it, and that says nothing of the release
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] == 10
    assert job["permissions"] == {"contents": "read"}
    # No checkout, no launcher, no container to reap: python reads the records and nothing else.
    assert all("uses" not in step or "checkout" not in step["uses"] for step in job["steps"])
    assert not _runs(job)[:-1]
    assert all("advisory-across-cells" not in _needs(other) for key, other in across["jobs"].items())


def test_each_advisory_record_is_handed_on_right_after_its_member_says_how_it_went(across):
    for job, artifact in (("test-native-macos", "app-darwin-acceptance"),
                          ("test-native-windows", "app-windows-acceptance")):
        steps = across["jobs"][job]["steps"]
        at = next(i for i, step in enumerate(steps) if step.get("name", "").startswith("Say how test native-"))
        upload = steps[at + 1]
        assert upload["if"] == "always()" and upload["uses"] == workflowgen.UPLOAD_ACTION
        # A failed upload never turns the host job red: the release waits for that job.
        assert upload["continue-on-error"] is True
        assert upload["with"]["name"] == f"simplon-advisory-{job}-{artifact}"
        assert upload["with"]["path"] == f"build/test/{artifact}.json"
        # No record is said by the comparison, never an error in the host job.
        assert upload["with"]["if-no-files-found"] == "ignore"


def test_the_comparison_groups_the_cells_by_target_with_each_host_jobs_result(across):
    steps = across["jobs"]["advisory-across-cells"]["steps"]
    downloads = [step for step in steps if step.get("uses") == workflowgen.DOWNLOAD_ACTION]
    compare = steps[-1]

    assert [step["with"]["name"] for step in downloads] == ["simplon-advisory-test-native-macos-app-darwin-acceptance",
                                                            "simplon-advisory-test-native-windows-app-windows-acceptance"]
    assert [step["with"]["path"] for step in downloads] == ["simplon-advisory/test-native-macos/app-darwin-acceptance",
                                                            "simplon-advisory/test-native-windows/app-windows-acceptance"]
    assert all(step["continue-on-error"] is True for step in downloads)  # a cancelled job handed nothing on
    assert compare["shell"] == "python" and compare["run"] == hostnative.ACROSS_CELLS_SCRIPT
    assert json.loads(compare["env"]["COMPARE"]) == {"groups": [{"target": "acceptanceTest", "cells": [
        {"cell": "test-native-macos", "words": "test native-macos-acceptance",
         "result": "${{ needs.test-native-macos.result }}",
         "dir": "simplon-advisory/test-native-macos/app-darwin-acceptance", "record": "app-darwin-acceptance.json"},
        {"cell": "test-native-windows", "words": "test native-windows-acceptance",
         "result": "${{ needs.test-native-windows.result }}",
         "dir": "simplon-advisory/test-native-windows/app-windows-acceptance",
         "record": "app-windows-acceptance.json"}]}]}


def test_the_rendered_comparison_names_a_case_failing_on_one_cell_from_the_tasks_own_records(across, tmp_path):
    """The job's last step as GitHub runs it - its `run:` under python, its `env:` with the needs results filled in -
    over records the task's own writer wrote, as each download leaves them."""
    compare = across["jobs"]["advisory-across-cells"]["steps"][-1]
    for job, directory, platform, verdict in (
            ("test-native-macos", "app-darwin-acceptance", "darwin/arm64", "failed"),
            ("test-native-windows", "app-windows-acceptance", "windows/amd64", "passed")):
        hostnative._record(tmp_path / "simplon-advisory" / job / directory / f"{directory}.json", "acceptanceTest",
                           platform,
                           int(verdict == "failed"), True, 0, "", [("S::09-symlink", verdict), ("S::03", "passed")])
    env = {**os.environ, "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
           "COMPARE": compare["env"]["COMPARE"].replace("${{ needs.test-native-macos.result }}", "success")
           .replace("${{ needs.test-native-windows.result }}", "success")}

    done = subprocess.run([sys.executable, "-I", "-c", compare["run"]], cwd=tmp_path, env=env, capture_output=True,
                          text=True, timeout=60)

    assert done.returncode == 0
    assert "| `S::09-symlink` | test-native-macos | test-native-windows |" in done.stdout


def test_one_advisory_cell_or_two_targets_derive_no_comparison_and_no_upload(tmp_path):
    lone = _rendered(_ADVISORY, tmp_path / "a")["release.yml"]
    apart = _rendered(_ACROSS.replace("        with: { tool: gradle, target: acceptanceTest,\n",
                                      "        with: { tool: gradle, target: otherTest,\n", 1),
                      tmp_path / "b")["release.yml"]

    for rendered in (lone, apart):
        assert "advisory-across-cells" not in rendered["jobs"]
        assert "simplon-advisory-" not in json.dumps(rendered)


def test_one_advisory_leaf_in_two_host_aggregates_crosses_as_two_records_compared_as_two_cells(tmp_path):
    """si#1261 review I1: one leaf placed in two host aggregates writes one artifact in two jobs. Under the artifact's
    name alone the second upload would replace the first, and the comparison would read one record twice and report no
    difference; keyed by the host job, each cell's record crosses on its own."""
    text = (_ADVISORY
            .replace("      native-macos:\n        depends_on: [native-macos-bin, native-macos-version]\n",
                     "      native-macos:\n"
                     "        depends_on: [native-macos-bin, native-windows-acceptance, native-macos-version]\n"
                     "        stop_on_failure: true\n", 1))
    rendered = _rendered(text, tmp_path)["release.yml"]

    uploads = {job: [step["with"]["name"] for step in rendered["jobs"][job]["steps"]
                     if str(step.get("with", {}).get("name", "")).startswith("simplon-advisory-")]
               for job in ("test-native-macos", "test-native-windows")}
    assert uploads == {"test-native-macos": ["simplon-advisory-test-native-macos-app-windows-acceptance"],
                       "test-native-windows": ["simplon-advisory-test-native-windows-app-windows-acceptance"]}
    cells = json.loads(rendered["jobs"]["advisory-across-cells"]["steps"][-1]["env"]["COMPARE"])["groups"][0]["cells"]
    assert [cell["cell"] for cell in cells] == ["test-native-macos", "test-native-windows"]
    assert len({cell["dir"] for cell in cells}) == 2


def test_the_host_jobs_hand_their_results_to_the_releases_report(tmp_path):
    """si#450: the host jobs run tests too, so a last job reports on all of them, whether the release started or not."""
    text = _PRODUCT.replace("      unit: { command: ship, level: unit, type: functional }", """      unit: { command: ship, level: unit, type: functional }
      report: { command: "test:report" }""")
    jobs = _rendered(text, tmp_path)["release.yml"]["jobs"]
    report = jobs["test-report"]
    plan = {unit["name"]: unit["levels"] for unit in json.loads(report["env"]["DELIVERY_TEST_PLAN"])}
    assert plan == {"test-native-macos": ["test-native-macos-version"], "test-native-windows": ["test-native-windows-version"]}
    assert report["needs"] == ["commit", "test-native-macos", "test-native-windows"] and report["if"] == "${{ !cancelled() }}"
    for host in plan:
        assert jobs[host]["env"]["DELIVERY_TEST_JOB"] == host and jobs[host]["outputs"]["attempt"]
    assert "continue-on-error" not in report     # the product asked for it, so a missing one is red
