"""si#1094: an image built and tested in the derived `artifacts` job crosses to its promotion job - firn's builder.

firn's `firn-builder` (si#893) is built and tested on the tag and published by `release push-builder`, a publishing
command outside `release all`, so the release derives a `push-builder` promotion job for it (si#916). An image lives
in one job's docker daemon, so it crosses only as the OCI archive the build of every platform writes beside it
(si#789, si#1004): `archive:` on the build and on the push. The test mounts a directory another command writes
(`build builder-product`), which reaches the `artifacts` job only when the test consumes it (`source:`, si#1094).

The shape is firn's firn.yaml as fetched on 2026-12-11 (marcozwyssig/firn c934b37), cut to the commands on that path
and the release aggregate's minimum. AAA throughout.
"""
import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import cipipeline, workflowgen

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

#: firn's builder as it stands: `build builder` pins linux/amd64 in `with:`, the build of both platforms is
#: `ci: { skip: }`, the test mounts what `build builder-product` writes, and nothing binds an archive.
FIRN = """
product: firn
words: 2
artifacts:
  firn-builder:
    kind: image
    registry: ghcr.io
    repository: marcozwyssig/firn-builder
    dockerfile: src/pkg/builder/Dockerfile
    context: .
    platforms: [linux/amd64, linux/arm64]
  firn-builder-check: { kind: test-result, path: build/test/firn-builder-check.json }
  firn-notes: { kind: release-notes, path: build/release/notes.md }
  firn-tag: { kind: tag }
  firn-release: { kind: release }
ci:
  build:
    tasks:
      builder:
        command: "build:image"
        produces: { image: firn-builder }
        with: { platform: linux/amd64 }
      release-builder:
        ci: { skip: "linux/arm64 under QEMU" }
        command: "build:image"
        produces: { image: firn-builder }
      builder-product:
        command: toolchain:run
        with: { image: "ghcr.io/marcozwyssig/firn-toolchain:25", argv: [gradle, ":firn-cli:builderProduct"] }
  test:
    tasks:
      builder:
        command: "test:image"
        level: system
        consumes: { image: firn-builder }
        produces: { test-result: firn-builder-check }
        with: { platform: linux/amd64, mount: "build/system/builder-product:/product", argv: "sh first-binary.sh" }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: firn-notes } }
      tag: { command: "release:tag", consumes: { release-notes: firn-notes }, produces: { tag: firn-tag } }
      all: { depends_on: [check, notes, tag], passes: [tag], produces: { release: firn-release },
             stop_on_failure: true, help: "The release." }
      push-builder:
        command: "release:image"
        consumes: { image: firn-builder, evidence: [firn-builder-check] }
"""


def _declared(text: str) -> str:
    """FIRN with what si#1094 asks of firn: one build of both platforms narrowed in ci.yml alone, writing the archive
    the push reads; its test narrowed in ci.yml alone too, so the tag tests every platform the push publishes; and
    the mounted product an artifact the test consumes."""
    out = (text
           .replace("  firn-builder-check: {",
                    "  firn-builder-oci: { kind: directory, path: build/oci/firn-builder }\n"
                    "  firn-builder-product: { kind: directory, path: build/system/builder-product }\n"
                    "  firn-builder-check: {", 1)
           .replace("        produces: { image: firn-builder }\n        with: { platform: linux/amd64 }\n",
                    "        produces: { image: firn-builder, archive: firn-builder-oci }\n"
                    "        ci: { params: { platform: linux/amd64 } }\n", 1)
           .replace('      release-builder:\n        ci: { skip: "linux/arm64 under QEMU" }\n        command: "build:image"\n'
                    "        produces: { image: firn-builder }\n", "", 1)
           .replace("        command: toolchain:run\n",
                    "        command: toolchain:run\n        produces: { out: firn-builder-product }\n", 1)
           .replace('        with: { platform: linux/amd64, mount:',
                    "        ci: { params: { platform: linux/amd64 } }\n        with: { mount:", 1)
           .replace("        consumes: { image: firn-builder }\n        produces: { test-result",
                    "        consumes: { image: firn-builder, source: firn-builder-product }\n"
                    "        produces: { test-result", 1)
           .replace("consumes: { image: firn-builder, evidence:",
                    "consumes: { image: firn-builder, archive: firn-builder-oci, evidence:", 1))
    assert out.count("firn-builder-oci") == 3 and out.count("firn-builder-product") == 3
    assert "with: { mount:" in out
    return out


def _release(text: str) -> str:
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="firn.yaml")
    data = yaml.safe_load(text)
    release = {w.key: w for w in cipipeline.workflows(loaded, data, product="firn")}["release"]
    return workflowgen.render(release, manifest=loaded, product="firn", source="firn.yaml",
                              artifacts=artifactsection.declared(data))


def _runs(job: dict) -> list[str]:
    return [str(step["run"]) for step in job["steps"] if str(step.get("run", "")).startswith("exec ./")]


def test_firns_builder_as_it_stands_is_refused_naming_the_pin_that_writes_no_archive():
    # act
    with pytest.raises(ValueError) as refused:
        _release(FIRN)

    # assert: the whole text, pinned against the real message - the way out no longer sends firn to bind the
    # archive on a build that writes none (si#1094)
    assert str(refused.value) == (
        "workflow 'release', job 'push-builder': 'release push-builder' consumes 'firn-builder' from job "
        "'artifacts', and 'firn-builder' declares no `path:`, so there is no file to hand over - 'build builder', "
        "the last command in job 'artifacts' that produces 'firn-builder' before 'test builder', pins `platform: "
        "linux/amd64` in `with:` and so writes no archive: move that pin to `ci: { params: }`, which narrows ci.yml "
        "alone, bind a `directory` artifact with a `path:` as `archive:` on 'build builder' and on 'release "
        "push-builder', and it crosses as that archive; or run its producer and 'release push-builder' in one job")


def test_the_rehearsal_of_a_moving_push_is_handed_the_decision_and_no_token():
    """si#1322: so the rehearsal cannot ask a private repository's origin, and takes the decision as handed."""
    # act
    text = _declared(FIRN).replace('        command: "release:image"\n',
                                   '        command: "release:image"\n        with: { also: [latest] }\n')
    steps = [step for step in yaml.safe_load(_release(text))["jobs"]["push-builder"]["steps"]
             if "release push-builder" in str(step.get("run", ""))]

    # assert
    (rehearsal,) = [step for step in steps if "--dry-run" in step["run"]]
    (real,) = [step for step in steps if "--dry-run" not in step["run"]]
    assert rehearsal["env"] == {"RELEASE_NEWEST": "${{ needs.release.outputs.newest }}"}
    assert set(real["env"]) == {"RELEASE_NEWEST", "GITHUB_TOKEN"}


def test_firns_builder_declared_crosses_as_its_archive_to_the_promotion_job():
    # act
    jobs = yaml.safe_load(_release(_declared(FIRN)))["jobs"]

    # assert: the artifacts job writes the product before the test mounts it, builds every platform (no
    # `--platform`) and hands over the archive and the verdict; the promotion job fetches both before its push
    assert list(jobs) == ["release", "artifacts", "push-builder"]
    assert _runs(jobs["artifacts"]) == ['exec ./firn.sh build builder --tag "$RELEASE_VERSION"',
                                        "exec ./firn.sh build builder-product",
                                        'exec ./firn.sh test builder --tag "$RELEASE_VERSION"']
    uploaded = [step["with"]["name"] for step in jobs["artifacts"]["steps"]
                if "upload-artifact" in str(step.get("uses", ""))]
    fetched = [step["with"]["name"] for step in jobs["push-builder"]["steps"]
               if "download-artifact" in str(step.get("uses", ""))]
    assert uploaded == ["firn-builder-oci", "firn-builder-check"]
    assert fetched == ["firn-builder-oci", "firn-builder-check"]
    assert "artifacts" in jobs["push-builder"]["needs"]


def test_firns_builder_with_its_product_unbound_leaves_the_product_off_the_tag():
    # arrange: everything declared but the `source:` binding - the edge that puts `build builder-product` on the tag
    text = _declared(FIRN).replace("consumes: { image: firn-builder, source: firn-builder-product }",
                                   "consumes: { image: firn-builder }", 1)

    # act
    jobs = yaml.safe_load(_release(text))["jobs"]

    # assert: what ticket si#1094 measured - the test would mount a directory nothing in the job wrote
    assert not any("builder-product" in run for run in _runs(jobs["artifacts"]))


def test_firns_builder_declared_tests_on_the_tag_every_platform_the_push_publishes():
    # act: a `with:` pin rides along into the `artifacts` job, where `ci: { params: }` does not (`_leaf_step`)
    text = _declared(FIRN)
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="firn.yaml")

    # assert: the test is narrowed in ci.yml alone, so on the tag it runs linux/amd64 and linux/arm64 - the
    # platforms `release push-builder` publishes, which `release:image` holds against the evidence per platform
    spec = loaded.spec_for("test", "builder")
    assert "platform" not in spec.with_
    assert spec.ci.params == {"platform": "linux/amd64"}


# --- si#1098: `test builder-arm64`, a leaf on the tag alone ---------------------------------------------------------

#: firn's linux/arm64 check (firn#1229: its own `one-binary` argv and a 9000 s limit), on the tag alone: not in ci.yml
#: on every push, but in the release's `artifacts` job, so `push-builder` has both platforms' records.
_ARM64_TAG = '        ci: { skip: "native-image under QEMU, 9000 s: too slow for every push", cadence: tag }\n'

_ARM64 = """      builder-arm64:
%s        command: "test:image"
        level: system
        consumes: { image: firn-builder, source: firn-builder-product }
        produces: { test-result: firn-builder-check-arm64 }
        with: { platform: linux/arm64, mount: "build/system/builder-product:/product", argv: "sh first-binary.sh one-binary", timeout: 9000 }
"""


def _with_arm64(text: str, ci: str = _ARM64_TAG) -> str:
    """`_declared(FIRN)` with firn's arm64 check beside `test builder`, its record a second piece of `push-builder`'s
    evidence. `test builder` keeps its linux/amd64 pin in `with:`: with the arm64 check on the tag the two records
    cover both platforms the push publishes, as firn's declared `builder` job has them today (firn#1229's split)."""
    out = (text
           .replace("  firn-notes: {", "  firn-builder-check-arm64: { kind: test-result, path: "
                                       "build/test/firn-builder-check-arm64.json }\n  firn-notes: {", 1)
           .replace("  release:\n    tasks:\n", _ARM64 % ci + "  release:\n    tasks:\n", 1)
           .replace("evidence: [firn-builder-check] }", "evidence: [firn-builder-check, firn-builder-check-arm64] }", 1)
           .replace("        ci: { params: { platform: linux/amd64 } }\n        with: { mount:",
                    "        with: { platform: linux/amd64, mount:", 1))
    assert out.count("firn-builder-check-arm64") == 4 and "with: { platform: linux/amd64, mount:" in out
    return out


def _ci_yml(text: str) -> str:
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="firn.yaml")
    data = yaml.safe_load(text)
    ci = {w.key: w for w in cipipeline.workflows(loaded, data, product="firn")}["ci"]
    return workflowgen.render(ci, manifest=loaded, product="firn", source="firn.yaml",
                              artifacts=artifactsection.declared(data))


def test_firns_arm64_check_on_the_tag_alone_runs_in_the_artifacts_job_and_feeds_the_push():
    """si#1098: with `cadence: tag` beside its `skip:` the arm64 check is on the tag, so firn's declared `builder`
    job can go: the `artifacts` job runs it after the product and the build, and `push-builder` fetches both checks'
    records. Before si#1098 the only manifest forms were `skip:` (off the tag too: si#1093 refuses the release) and
    `cadence: nightly` (refused: a nightly consumer of a per-push producer)."""
    # act
    jobs = yaml.safe_load(_release(_with_arm64(_declared(FIRN))))["jobs"]

    # assert
    assert list(jobs) == ["release", "artifacts", "push-builder"]
    assert _runs(jobs["artifacts"]) == ['exec ./firn.sh build builder --tag "$RELEASE_VERSION"',
                                        "exec ./firn.sh build builder-product",
                                        'exec ./firn.sh test builder --tag "$RELEASE_VERSION"',
                                        'exec ./firn.sh test builder-arm64 --tag "$RELEASE_VERSION"']
    fetched = [step["with"]["name"] for step in jobs["push-builder"]["steps"]
               if "download-artifact" in str(step.get("uses", ""))]
    assert fetched == ["firn-builder-oci", "firn-builder-check", "firn-builder-check-arm64"]
    assert "artifacts" in jobs["push-builder"]["needs"]


def test_firns_arm64_check_on_the_tag_alone_stays_out_of_ci_yml_and_says_why():
    # act
    text = _ci_yml(_with_arm64(_declared(FIRN)))

    # assert: ci.yml runs the amd64 build and check, not the arm64 one, and names it among what it leaves out
    runs = [line.strip() for line in text.splitlines() if line.strip().startswith("run: exec ./")]
    assert runs == ["run: exec ./firn.sh build builder --platform linux/amd64", "run: exec ./firn.sh build builder-product",
                    "run: exec ./firn.sh test builder"]
    assert "test builder-arm64" in text
    assert "native-image under QEMU, 9000 s: too slow for every push" in text
    assert "on the tag alone" in text


def test_firns_arm64_check_with_a_plain_skip_is_still_refused_by_the_release():
    """The other side, si#1093's refusal unchanged: a plain `skip:` stays off the tag."""
    # arrange
    text = _with_arm64(_declared(FIRN), '        ci: { skip: "native-image under QEMU" }\n')

    # act / assert
    with pytest.raises(ValueError, match=r"'firn-builder-check-arm64' is consumed by 'release push-builder', and "
                                         r"nothing in this run builds it: 'test builder-arm64' is left off the tag "
                                         r"\(`ci: \{ skip: \}`: native-image under QEMU\)"):
        _release(text)


def test_a_ci_leaf_consuming_what_only_a_tag_leaf_produces_is_refused_naming_it():
    """si#1098: ci.yml never runs the tag leaf, so a ci.yml leaf consuming its output would fail on a missing file
    (`cipipeline._refuse_consumers_of_absent_producers`, a DIAGNOSIS); the refusal says the producer is on the tag
    alone."""
    # arrange: a summary of the arm64 record, run in ci.yml
    text = _with_arm64(_declared(FIRN)).replace(
        "  release:\n    tasks:\n",
        "      arm64-summary: { command: toolchain:run, level: system, type: functional, consumes: { source: firn-builder-check-arm64 },\n"
        "                       with: { image: \"ghcr.io/marcozwyssig/firn-toolchain:25\", argv: [true] } }\n"
        "  release:\n    tasks:\n", 1)

    # act / assert
    with pytest.raises(ValueError, match=r"derived CI: 'test arm64-summary' consumes 'firn-builder-check-arm64', "
                                         r"which 'test builder-arm64' produces, and 'test builder-arm64' is not run "
                                         r"by the CI \(native-image under QEMU, 9000 s: too slow for every push; "
                                         r"`cadence: tag`: it runs on the tag alone"):
        _ci_yml(text)


def test_a_ci_leaf_consuming_a_registry_image_only_a_tag_leaf_builds_is_not_refused():
    """The registry exemption `select` gives every absent producer: the image is fetched, not handed over."""
    # arrange: the only build of the image is on the tag alone; ci.yml's check takes it from the registry
    text = _with_arm64(_declared(FIRN)).replace(
        "      builder:\n        command: \"build:image\"\n",
        "      builder:\n        ci: { skip: \"every platform under QEMU\", cadence: tag }\n        command: \"build:image\"\n", 1)
    text = text.replace("        produces: { image: firn-builder, archive: firn-builder-oci }\n"
                        "        ci: { params: { platform: linux/amd64 } }\n",
                        "        produces: { image: firn-builder, archive: firn-builder-oci }\n", 1)
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="firn.yaml")
    data = yaml.safe_load(text)

    # act
    selection = cipipeline.select(loaded, artifacts=artifactsection.declared(data), data=data)

    # assert
    assert [leaf.words for leaf in selection.leaves] == ["build builder-product", "test builder"]


def test_a_tag_leaf_the_release_does_not_run_is_refused():
    """si#1098: a leaf on the tag alone runs where the release consumes what it builds (`producers_on_tag`). One the
    release does not need would run nowhere while the manifest says it runs on the tag - a DIAGNOSIS."""
    # arrange: a second leaf on the tag alone, whose output nothing on the tag consumes
    text = _with_arm64(_declared(FIRN)).replace(
        "  test:\n    tasks:\n",
        "      lsp-arm64:\n"
        "        ci: { skip: \"the arm64 language server under QEMU\", cadence: tag }\n"
        "        command: toolchain:run\n"
        "        with: { image: \"ghcr.io/marcozwyssig/firn-toolchain:25\", argv: [gradle, \":firn-lsp:arm64\"] }\n"
        "  test:\n    tasks:\n", 1)
    loaded, data = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="firn.yaml"), yaml.safe_load(text)

    # act / assert: the arm64 check the release consumes passes; the other is named
    with pytest.raises(ValueError, match=r"'build lsp-arm64' declares `ci: \{ skip: \}` with `cadence: tag`, and "
                                         r"nothing on the tag runs it: no step of release.yml consumes what it "
                                         r"produces"):
        cipipeline.workflows(loaded, data, product="firn")


def test_a_tag_leaf_without_a_release_is_refused():
    # arrange: no ReleaseTask, so no tag
    text = _with_arm64(_declared(FIRN)).replace(", produces: { release: firn-release }", "", 1).replace(
        "  firn-release: { kind: release }\n", "", 1)
    loaded, data = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="firn.yaml"), yaml.safe_load(text)

    # act / assert
    with pytest.raises(ValueError, match=r"'test builder-arm64' declares `ci: \{ skip: \}` with `cadence: tag`, the "
                                         r"leaf the derived release.yml runs on the tag \(si#1098\), and no "
                                         r"release.yml is derived \(this manifest declares no ReleaseTask\), so "
                                         r"the key shapes nothing the kernel derives"):
        cipipeline.workflows(loaded, data, product="firn")


def test_a_tag_leaf_beside_a_handwritten_release_shapes_nothing_the_kernel_derives():
    """A hand-written release.yml may run the leaf itself; the kernel cannot tell, so it says the key shapes nothing
    it derives rather than that the leaf runs nowhere (si#1098 review)."""
    # arrange
    text = _with_arm64(_declared(FIRN)) + 'workflows:\n  release: { exception: "ours", path: .github/workflows/release.yml }\n'
    loaded, data = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="firn.yaml"), yaml.safe_load(text)

    # act / assert
    with pytest.raises(ValueError, match=r"no release.yml is derived \(`workflows: release:` is an `exception:` without jobs.*\), so "
                                         r"the key shapes nothing the kernel derives") as refused:
        cipipeline.workflows(loaded, data, product="firn")
    assert "run nowhere" not in str(refused.value)


def test_a_tag_leaf_a_declared_release_job_runs_is_not_refused():
    """si#1098 review: a step of a job declared under `workflows: release:` runs the leaf in release.yml, so it is on
    the tag even where the `artifacts` job would also select it."""
    # arrange
    text = _with_arm64(_declared(FIRN)) + (
        "workflows:\n  release:\n    exception: ours\n    jobs:\n      arm64:\n        runs-on: ubuntu-latest\n"
        "        steps:\n          - command: test builder-arm64\n")
    lsp = text.replace(
        "  test:\n    tasks:\n",
        "      lsp-arm64:\n        ci: { skip: \"QEMU\", cadence: tag }\n        command: toolchain:run\n"
        "        with: { image: \"ghcr.io/marcozwyssig/firn-toolchain:25\", argv: [true] }\n"
        "  test:\n    tasks:\n", 1).replace("          - command: test builder-arm64\n",
                                                 "          - command: test builder-arm64\n          - command: build lsp-arm64\n", 1)

    # act: the arm64 check run by the declared job; and beside it a tag leaf whose output nothing consumes
    keys = [{w.key for w in cipipeline.workflows(
        manifest_mod.load(each, catalogue=catalogue_mod.load(), manifest_path="firn.yaml"), yaml.safe_load(each),
        product="firn")} for each in (text, lsp)]

    # assert
    assert all("release" in each for each in keys)
