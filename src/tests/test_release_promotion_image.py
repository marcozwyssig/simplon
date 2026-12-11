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

#: firn's builder as it stands: `build builder` pins linux/amd64 in `with:`, the build of both platforms is
#: `ci: { skip: }`, the test mounts what `build builder-product` writes, and nothing binds an archive.
FIRN = """
product: firn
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
    commands:
      builder:
        task: "build:image"
        produces: { image: firn-builder }
        with: { platform: linux/amd64 }
      release-builder:
        ci: { skip: "linux/arm64 under QEMU" }
        task: "build:image"
        produces: { image: firn-builder }
      builder-product:
        task: toolchain:run
        with: { image: "ghcr.io/marcozwyssig/firn-toolchain:25", argv: [gradle, ":firn-cli:builderProduct"] }
  test:
    commands:
      builder:
        task: "test:image"
        consumes: { image: firn-builder }
        produces: { test-result: firn-builder-check }
        with: { platform: linux/amd64, mount: "build/system/builder-product:/product", argv: "sh first-binary.sh" }
  release:
    commands:
      check: { task: "release:check" }
      notes: { task: "release:notes", produces: { release-notes: firn-notes } }
      tag: { task: "release:tag", consumes: { release-notes: firn-notes }, produces: { tag: firn-tag } }
      all: { depends_on: [check, notes, tag], passes: [tag], produces: { release: firn-release },
             stop_on_failure: true, help: "The release." }
      push-builder:
        task: "release:image"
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
           .replace('      release-builder:\n        ci: { skip: "linux/arm64 under QEMU" }\n        task: "build:image"\n'
                    "        produces: { image: firn-builder }\n", "", 1)
           .replace("        task: toolchain:run\n",
                    "        task: toolchain:run\n        produces: { out: firn-builder-product }\n", 1)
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
