"""si#344 C.4: which artifacts cross from one job to another, and which cannot (spec C.6).

AAA; the name states the behaviour under test. The specs come from a loaded manifest, so the edges are the ones
the loader binds, not hand-built tuples.
"""
import pytest

from simplon.manifest import artifactsection, catalogue, load as manifest
from simplon.tasks import handoff

import yaml

TEXT = """
product: demo
words: 2
commands:
  copy:
    impl: "simplon.test_impls:nullary"
    help: "Copy one directory into another."
    input:  { source: { accepts: directory } }
    output: { target: { accepts: directory } }
  seed:
    impl: "simplon.test_impls:nullary"
    help: "Write a directory."
    output: { target: { accepts: directory } }
artifacts:
  app: { kind: image, registry: ghcr.io/o, repository: app, dockerfile: Dockerfile, context: . }
  app-checked: { kind: test-result, path: build/test/app.json }
  left: { kind: directory, path: build/left }
  right: { kind: directory, path: build/right }
ci:
  build:
    tasks:
      image: { command: "build:image", produces: { image: app } }
      left: { command: "seed", produces: { target: left } }
      right: { command: "copy", consumes: { source: left }, produces: { target: right } }
      back: { command: "copy", consumes: { source: right }, produces: { target: left } }
  test:
    tasks:
      image: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked } }
  release:
    tasks:
      push-image: { command: "release:image", consumes: { image: app, evidence: [app-checked] } }
"""

LOADED = manifest.load(TEXT, catalogue=catalogue.load(), manifest_path="demo.yaml")
ARTIFACTS = artifactsection.declared(yaml.safe_load(TEXT))


def _leaf(path):
    group, name = path.rsplit(" ", 1)
    return (path, LOADED.spec_for(group, name))


def _run(job, *steps, matrix=False, needs=(), condition=""):
    """A job whose step i runs the one leaf `steps[i]`."""
    return handoff.Run(job, tuple((_leaf(step),) for step in steps), matrix=matrix, needs=needs, condition=condition)


def test_a_result_made_in_one_job_and_consumed_in_another_is_handed_over():
    # arrange
    runs = [_run("test", "build image", "test image"), _run("release", "build image", "release push-image")]

    # act
    out = handoff.plan("ci", runs, ARTIFACTS)

    # assert
    assert out["test"] == handoff.Handoff(uploads={1: ("app-checked",)})
    assert out["release"] == handoff.Handoff(needs=("test",), downloads={0: ("app-checked",)})


def test_producer_and_consumer_in_one_job_hand_nothing_over():
    # arrange
    runs = [_run("all", "build image", "test image", "release push-image")]

    # act
    out = handoff.plan("ci", runs, ARTIFACTS)

    # assert
    assert out == {"all": handoff.Handoff()}


def test_the_upload_follows_the_last_producing_step_and_the_download_precedes_the_jobs_first_step():
    # arrange: job a writes `left` twice (seed at step 0, back at step 2 - back consumes `right`, which
    # a also makes, at step 1); job b reads `left` at steps 1 and 2
    runs = [handoff.Run("a", ((_leaf("build left"),), (_leaf("build right"),), (_leaf("build back"),))),
            handoff.Run("b", ((_leaf("build image"),), (_leaf("build right"),), (_leaf("build right"),)))]

    # act
    out = handoff.plan("ci", runs, ARTIFACTS)

    # assert
    assert out["a"] == handoff.Handoff(uploads={2: ("left",)})
    # b makes `right` itself; `left` arrives before b's first step (si#789), not only before its first consumer
    assert out["b"] == handoff.Handoff(needs=("a",), downloads={0: ("left",)})


def test_a_consumer_whose_producer_runs_in_no_job_of_the_workflow_is_refused():
    # arrange: the release job runs the push, and no job runs the test that writes its evidence
    runs = [_run("release", "build image", "release push-image")]

    # act / assert
    with pytest.raises(ValueError, match="no job in this workflow produces it"):
        handoff.plan("release", runs, ARTIFACTS)


def test_a_consumed_artifact_with_a_registry_and_no_producer_in_the_workflow_is_fetched():
    # arrange: `app` has a registry; the test job does not build it
    runs = [_run("test", "test image")]

    # act
    out = handoff.plan("ci", runs, ARTIFACTS)

    # assert
    assert out == {"test": handoff.Handoff()}


def test_a_step_consuming_before_the_step_that_produces_it_in_the_same_job_is_refused():
    # arrange
    runs = [_run("all", "test image", "build image")]

    # act / assert
    with pytest.raises(ValueError, match="runs 'test image' .step 1. before 'build image' .step 2."):
        handoff.plan("ci", runs, ARTIFACTS)


def test_an_artifact_made_in_two_jobs_and_consumed_in_a_third_is_refused():
    # arrange
    runs = [_run("t1", "build image", "test image"), _run("t2", "build image", "test image"),
            _run("release", "build image", "release push-image")]

    # act / assert
    with pytest.raises(ValueError, match="is produced in more than one job: 't1', 't2'"):
        handoff.plan("ci", runs, ARTIFACTS)


def test_an_artifact_made_in_a_matrix_job_and_consumed_elsewhere_is_refused():
    # arrange
    runs = [_run("test", "build image", "test image", matrix=True),
            _run("release", "build image", "release push-image")]

    # act / assert
    with pytest.raises(ValueError, match="runs once per matrix entry"):
        handoff.plan("ci", runs, ARTIFACTS)


def test_a_matrix_job_may_consume_what_another_job_hands_over():
    # arrange
    runs = [_run("test", "build image", "test image"),
            _run("release", "build image", "release push-image", matrix=True)]

    # act
    out = handoff.plan("ci", runs, ARTIFACTS)

    # assert
    assert out["release"].needs == ("test",)


def test_an_artifact_without_a_path_across_a_job_boundary_is_refused_whatever_its_kind():
    # arrange: `app` is built in one job and tested in another, and an image has no file to hand over
    runs = [_run("build", "build image"), _run("test", "test image")]

    # act / assert
    with pytest.raises(ValueError, match="declares no `path:`, so there is no file to hand over"):
        handoff.plan("ci", runs, ARTIFACTS)


#: si#789: `build image` writes the image's OCI archive beside the image, and the push takes both - the image for
#: its declaration, the archive for its bytes.
ARCHIVED = TEXT.replace("  left: { kind: directory", "  app-oci: { kind: directory, path: build/image }\n  left: { kind: directory", 1) \
    .replace("  app: { kind: image,", "  app: { kind: image, platforms: [linux/amd64],", 1) \
    .replace("produces: { image: app } }", "produces: { image: app, archive: app-oci } }", 1) \
    .replace("consumes: { image: app, evidence: [app-checked] } }",
             "consumes: { image: app, archive: app-oci, evidence: [app-checked] } }", 1)


def test_an_image_crosses_as_the_archive_its_producer_wrote_beside_it():
    # arrange
    loaded = manifest.load(ARCHIVED, catalogue=catalogue.load(), manifest_path="demo.yaml")
    leaf = lambda path: (path, loaded.spec_for(*path.rsplit(" ", 1)))
    runs = [handoff.Run("artifacts", ((leaf("build image"),), (leaf("test image"),))),
            handoff.Run("image", ((leaf("release push-image"),),))]

    # act
    out = handoff.plan("release", runs, artifactsection.declared(yaml.safe_load(ARCHIVED)))

    # assert: the archive and the evidence cross; the image itself is not handed over
    assert out["artifacts"] == handoff.Handoff(uploads={0: ("app-oci",), 1: ("app-checked",)})
    assert out["image"] == handoff.Handoff(needs=("artifacts",), downloads={0: ("app-oci", "app-checked")})


def test_an_image_whose_consumer_does_not_take_its_archive_is_still_refused():
    # arrange: the archive is written, but the test across the boundary binds only the image
    loaded = manifest.load(ARCHIVED, catalogue=catalogue.load(), manifest_path="demo.yaml")
    leaf = lambda path: (path, loaded.spec_for(*path.rsplit(" ", 1)))
    runs = [handoff.Run("build", ((leaf("build image"),),)), handoff.Run("test", ((leaf("test image"),),))]

    # act / assert
    with pytest.raises(ValueError, match="declares no `path:`, so there is no file to hand over"):
        handoff.plan("ci", runs, artifactsection.declared(yaml.safe_load(ARCHIVED)))


#: si#997: firn's shape (si#893) - two commands build the one image in one job, and only the later one writes the
#: archive beside it. si#1004: the job leaves the later build's image behind, so that is the build the hand-off reads.
TWO_BUILDS = ARCHIVED.replace("      image: { command: \"build:image\"",
                              "      bare: { command: \"build:image\", produces: { image: app } }\n"
                              "      image: { command: \"build:image\"", 1)
#: si#1004: both builds write the archive.
BOTH_ARCHIVED = TWO_BUILDS.replace('bare: { command: "build:image", produces: { image: app } }',
                                   'bare: { command: "build:image", produces: { image: app, archive: app-oci } }', 1)


def _two_builds(text: str, *order: str) -> dict[str, handoff.Handoff]:
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    leaf = lambda path: (path, loaded.spec_for(*path.rsplit(" ", 1)))
    runs = [handoff.Run("artifacts", tuple((leaf(path),) for path in order)),
            handoff.Run("image", ((leaf("release push-image"),),))]
    return handoff.plan("release", runs, artifactsection.declared(yaml.safe_load(text)))


#: si#1004, Marco's exact rule: the image crosses only when the last build of it before the evidence's producer
#: (`test image`) is the last producer of the archive in the job. Every order of the two builds with the test after
#: at least one of them, archive on the `image` build only (TWO_BUILDS) and on both (BOTH_ARCHIVED). Rows marked
#: "main" / "first PR" were answered wrongly there, and each test below was seen red against that code.


def test_an_image_with_no_archive_is_refused_naming_the_build_the_test_saw():
    # arrange: neither build writes an archive, and the push binds none
    runs = [_run("artifacts", "build image", "test image"), _run("image", "release push-image")]

    # act
    with pytest.raises(ValueError) as refused:
        handoff.plan("release", runs, ARTIFACTS)

    # assert: the whole text, pinned against the real message (si#997, si#1004)
    assert str(refused.value) == (
        "workflow 'release', job 'image': 'release push-image' consumes 'app' from job 'artifacts', and 'app' "
        "declares no `path:`, so there is no file to hand over - bind a `directory` artifact with a `path:` as "
        "`archive:` on 'build image', the last command in job 'artifacts' that produces 'app' before 'test image', "
        "and on 'release push-image', and it crosses as that archive; or run its producer and 'release push-image' "
        "in one job")


def test_archive_on_the_later_build_tested_last_crosses():
    # act: bare, image (archive), test - the test saw the archived build (main: refused)
    out = _two_builds(TWO_BUILDS, "build bare", "build image", "test image")

    # assert: the archive is uploaded after the build that wrote it, the one the test saw
    assert out["artifacts"] == handoff.Handoff(uploads={1: ("app-oci",), 2: ("app-checked",)})
    assert out["image"] == handoff.Handoff(needs=("artifacts",), downloads={0: ("app-oci", "app-checked")})


def test_archive_on_a_build_after_the_test_is_refused_naming_both_builds():
    # act: bare, test, image (archive) - the test saw the bare build, the archive holds the later one (first PR:
    # planned)
    with pytest.raises(ValueError) as refused:
        _two_builds(TWO_BUILDS, "build bare", "test image", "build image")

    # assert: the whole text, pinned against the real message
    assert str(refused.value) == (
        "workflow 'release', job 'image': 'release push-image' consumes 'app' from job 'artifacts' as the archive "
        "'app-oci', and that archive holds a build that was not tested - 'test image' (step 2) tested the 'app' "
        "'build bare' (step 1) built, and 'app-oci' holds the one 'build image' (step 3) built; produce 'app-oci' "
        "on 'build bare' and on no command after it in job 'artifacts', or run 'test image' after 'build image' "
        "with no other build of 'app' between")


def test_archive_on_a_build_before_another_build_and_the_test_is_refused_naming_both_builds():
    # act: image (archive), bare, test - the test saw the bare build, the archive holds the first one (main:
    # planned)
    with pytest.raises(ValueError) as refused:
        _two_builds(TWO_BUILDS, "build image", "build bare", "test image")

    # assert: the whole text, pinned against the real message
    assert str(refused.value) == (
        "workflow 'release', job 'image': 'release push-image' consumes 'app' from job 'artifacts' as the archive "
        "'app-oci', and that archive holds a build that was not tested - 'test image' (step 3) tested the 'app' "
        "'build bare' (step 2) built, and 'app-oci' holds the one 'build image' (step 1) built; produce 'app-oci' "
        "on 'build bare' and on no command after it in job 'artifacts', or run 'test image' after 'build image' "
        "with no other build of 'app' between")


def test_archive_on_the_tested_build_crosses_though_a_later_build_follows_the_test():
    # act: image (archive), test, bare - the test saw the archived build; the later bare build is not pushed
    # (first PR: refused)
    out = _two_builds(TWO_BUILDS, "build image", "test image", "build bare")

    # assert
    assert out["artifacts"] == handoff.Handoff(uploads={0: ("app-oci",), 1: ("app-checked",)})


def test_archive_on_both_builds_tested_last_crosses_as_the_last_ones():
    # act: bare (archive), image (archive), test
    out = _two_builds(BOTH_ARCHIVED, "build bare", "build image", "test image")

    # assert: the archive is uploaded after the last build, the one the test saw
    assert out["artifacts"] == handoff.Handoff(uploads={1: ("app-oci",), 2: ("app-checked",)})


def test_archive_on_both_builds_with_the_test_between_them_is_refused():
    # act: bare (archive), test, image (archive) - the test saw the first build, the archive is overwritten by the
    # second (main and first PR: planned)
    with pytest.raises(ValueError) as refused:
        _two_builds(BOTH_ARCHIVED, "build bare", "test image", "build image")

    # assert
    assert str(refused.value) == (
        "workflow 'release', job 'image': 'release push-image' consumes 'app' from job 'artifacts' as the archive "
        "'app-oci', and that archive holds a build that was not tested - 'test image' (step 2) tested the 'app' "
        "'build bare' (step 1) built, and 'app-oci' holds the one 'build image' (step 3) built; produce 'app-oci' "
        "on 'build bare' and on no command after it in job 'artifacts', or run 'test image' after 'build image' "
        "with no other build of 'app' between")


def test_archive_on_both_builds_crosses_as_the_last_ones_when_the_bare_build_is_tested():
    # act: image (archive), bare (archive), test - the archive holds the bare build, the one the test saw
    out = _two_builds(BOTH_ARCHIVED, "build image", "build bare", "test image")

    # assert: uploaded after the bare build, the last that writes it
    assert out["artifacts"] == handoff.Handoff(uploads={1: ("app-oci",), 2: ("app-checked",)})


def test_archive_on_both_builds_with_the_test_after_the_first_is_refused():
    # act: image (archive), test, bare (archive) - the test saw the first build, the bare build overwrites the
    # archive (main and first PR: planned)
    with pytest.raises(ValueError) as refused:
        _two_builds(BOTH_ARCHIVED, "build image", "test image", "build bare")

    # assert
    assert str(refused.value) == (
        "workflow 'release', job 'image': 'release push-image' consumes 'app' from job 'artifacts' as the archive "
        "'app-oci', and that archive holds a build that was not tested - 'test image' (step 2) tested the 'app' "
        "'build image' (step 1) built, and 'app-oci' holds the one 'build bare' (step 3) built; produce 'app-oci' "
        "on 'build image' and on no command after it in job 'artifacts', or run 'test image' after 'build bare' "
        "with no other build of 'app' between")


def test_a_build_and_its_test_in_one_aggregate_step_are_ordered_by_their_place_in_the_plan():
    # arrange: step 1 builds bare; step 2 is an aggregate whose plan runs `build image` (archive) and then
    # `test image` - the test saw the archived build, though both sit in one step
    loaded = manifest.load(TWO_BUILDS, catalogue=catalogue.load(), manifest_path="demo.yaml")
    leaf = lambda path: (path, loaded.spec_for(*path.rsplit(" ", 1)))
    runs = [handoff.Run("artifacts", ((leaf("build bare"),), (leaf("build image"), leaf("test image")))),
            handoff.Run("image", ((leaf("release push-image"),),))]

    # act
    out = handoff.plan("release", runs, artifactsection.declared(yaml.safe_load(TWO_BUILDS)))

    # assert: judged by step alone, the test would seem to have seen the bare build and the push be refused
    assert out["artifacts"] == handoff.Handoff(uploads={1: ("app-oci", "app-checked")})


#: si#1004, Marco's decision B: the evidence comes from a registry (`registry:`), so the source job runs no test and
#: produces none of the evidence the push reads. No test in the run saw a build, so there is no order to check: the
#: archive crosses, and `release:image` holds its digests against the evidence at run time (`_untested_in_archive`).
FROM_REGISTRY = "app-checked: { kind: test-result, registry: ghcr.io/o, path: build/test/app.json }"


@pytest.mark.parametrize("archived", ["build bare", "build image"])
def test_an_archive_crosses_unordered_when_the_source_job_produces_none_of_the_evidence(archived):
    # arrange: bare, image - the archive on either build (the review's two measured orders: archive on `build bare`
    # was refused as "not tested", archive on `build image` planned)
    text = TWO_BUILDS.replace("app-checked: { kind: test-result, path: build/test/app.json }", FROM_REGISTRY, 1)
    if archived == "build bare":
        text = text.replace('bare: { command: "build:image", produces: { image: app } }',
                            'bare: { command: "build:image", produces: { image: app, archive: app-oci } }', 1) \
            .replace('image: { command: "build:image", produces: { image: app, archive: app-oci } }',
                     'image: { command: "build:image", produces: { image: app } }', 1)
    at = ["build bare", "build image"].index(archived)

    # act
    out = _two_builds(text, "build bare", "build image")

    # assert: the archive crosses after the build that wrote it; the evidence is not handed over by this run
    assert out["artifacts"] == handoff.Handoff(uploads={at: ("app-oci",)})
    assert out["image"] == handoff.Handoff(needs=("artifacts",), downloads={0: ("app-oci",)})


def test_an_image_with_no_archive_and_registry_evidence_is_still_refused():
    # arrange: the evidence comes from a registry, and no build writes an archive: there is still no file to hand over
    text = TEXT.replace("app-checked: { kind: test-result, path: build/test/app.json }", FROM_REGISTRY, 1)
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    leaf = lambda path: (path, loaded.spec_for(*path.rsplit(" ", 1)))
    runs = [handoff.Run("artifacts", ((leaf("build image"),),)), handoff.Run("image", ((leaf("release push-image"),),))]

    # act / assert
    with pytest.raises(ValueError, match="declares no `path:`, so there is no file to hand over"):
        handoff.plan("release", runs, artifactsection.declared(yaml.safe_load(text)))


#: A product task that takes the image and its archive on ports the catalogue does not declare
#: `verifies_against_evidence`: nothing says its body holds the archive against anything.
UNVERIFIED = ARCHIVED.replace("commands:\n", """commands:
  inspect:
    impl: "simplon.test_impls:nullary"
    help: "Read an image and a directory."
    input: { image: { accepts: image }, bundle: { accepts: directory } }
""", 1).replace("  release:\n", "      inspect: { command: \"inspect\", level: system, type: functional, consumes: { image: app, bundle: app-oci } }\n  release:\n", 1)


def test_an_image_crosses_with_its_archive_only_into_a_port_that_verifies_against_the_evidence():
    # arrange: `inspect` binds the image and the archive `build image` wrote beside it, as the push does,
    # but on ports outside artifactschema.VERIFIED_AGAINST_EVIDENCE - so the image is refused as on main
    loaded = manifest.load(UNVERIFIED, catalogue=catalogue.load(), manifest_path="demo.yaml")
    leaf = lambda path: (path, loaded.spec_for(*path.rsplit(" ", 1)))
    runs = [handoff.Run("build", ((leaf("build image"),),)), handoff.Run("test", ((leaf("test inspect"),),))]

    # act / assert
    with pytest.raises(ValueError, match="'test inspect' consumes 'app' from job 'build', and 'app' declares "
                                         "no `path:`, so there is no file to hand over"):
        handoff.plan("ci", runs, artifactsection.declared(yaml.safe_load(UNVERIFIED)))


def test_jobs_that_need_each_other_through_their_artifacts_are_refused():
    # arrange: a seeds `left` and copies `right` back into it; b copies `left` into `right`
    runs = [_run("a", "build left", "build back"), _run("b", "build right")]

    # act / assert
    with pytest.raises(ValueError, match="need each other: a -> b -> a"):
        handoff.plan("ci", runs, ARTIFACTS)


def test_a_cycle_through_a_declared_needs_is_refused_too():
    # arrange: b needs a by hand-off; a declares `needs: b` itself
    runs = [_run("a", "build left", needs=("b",)), _run("b", "build right")]

    # act / assert
    with pytest.raises(ValueError, match="need each other"):
        handoff.plan("ci", runs, ARTIFACTS)


def test_a_declared_needs_is_not_repeated_in_the_added_ones():
    # arrange
    runs = [_run("test", "build image", "test image"),
            _run("release", "build image", "release push-image", needs=("test",))]

    # act
    out = handoff.plan("ci", runs, ARTIFACTS)

    # assert: the hand-off still downloads, and adds no second `test`
    assert out["release"] == handoff.Handoff(downloads={0: ("app-checked",)})


def _variant(old, new):
    """The same manifest with `old` replaced everywhere, so a spec binds the name or path being tried."""
    text = TEXT.replace(old, new)
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    leaf = lambda path: (path, loaded.spec_for(*path.rsplit(" ", 1)))  # noqa: E731
    return (lambda job, *steps, **kw: handoff.Run(job, tuple((leaf(s),) for s in steps), **kw),
            artifactsection.declared(yaml.safe_load(text)))


def test_the_forbidden_characters_are_upload_artifacts_own_as_read_at_v4_on_2026_12_11():
    """si#1024: a second source. The list is `invalidArtifactNameCharacters` in @actions/artifact's
    `src/internal/upload/path-and-artifact-name-validation.ts`, as bundled into actions/upload-artifact's
    `dist/upload/index.js` at the commit the major tag v4 pointed to on 2026-12-11
    (ea165f8d65b6e75b540449e92b4886f43607fa02, package 4.6.2), fetched with
    `gh api repos/actions/upload-artifact/contents/dist/upload/index.js?ref=v4`. A change of the tag in
    `UPLOAD_ACTION` turns this red until the list is read again; v4 moving on to a new commit is NOT detected."""
    from simplon.tasks import workflowgen

    assert workflowgen.UPLOAD_ACTION == "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02"
    assert handoff.UPLOAD_ARTIFACT_REFUSES == ('"', ":", "<", ">", "|", "*", "?", "\r", "\n", "\\", "/")


def _crossing(name):
    """`plan` for the split workflow, with the handed-over artifact named `name` (YAML-quoted, so any name is one)."""
    import json
    run, artifacts = _variant("app-checked", json.dumps(name))
    return handoff.plan("ci", [run("test", "build image", "test image"), run("release", "build image", "release push-image")],
                        artifacts)


@pytest.mark.parametrize("character", ['"', ":", "<", ">", "|", "*", "?", "\r", "\n", "\\", "/"])
def test_an_artifact_name_upload_artifact_rejects_is_refused_naming_the_character(character):
    # act / assert
    with pytest.raises(ValueError, match=r"consumes 'app.*, so it would be uploaded under that name, and upload-artifact rejects '.*' in an artifact name"):
        _crossing(f"app{character}checked")


@pytest.mark.parametrize("name", ["app-${{ github.run_attempt }}", "app${{ secrets.GITHUB_TOKEN }}", "app${{"])
def test_an_artifact_name_holding_a_github_expression_is_refused(name):
    """si#1024 review: `with: name:` is evaluated by GitHub, so the name uploaded would not be the one written - a
    job rerun alone could look for another, and a secret could land in an artifact name."""
    # act / assert
    with pytest.raises(ValueError, match=r"holds a `\$\{\{` expression. GitHub would evaluate it in `with: name:`"):
        _crossing(name)


@pytest.mark.parametrize("name", ["app+checked", "app@checked", "app checked", "app$HOME", "app`id`", "app[1]",
                                  "app'checked", "app%41", "app~1", "ä-checked"])
def test_an_artifact_name_upload_artifact_takes_is_handed_over(name):
    # act
    out = _crossing(name)

    # assert
    assert out["release"] == handoff.Handoff(needs=("test",), downloads={0: (name,)})


@pytest.mark.parametrize("path", ["/tmp/app.json", "../up/app.json", "a/../../app.json", "C:/app.json"])
def test_a_path_tar_would_store_somewhere_else_is_refused(path):
    # arrange
    run, artifacts = _variant("build/test/app.json", path)

    # act / assert
    with pytest.raises(ValueError, match="tar would store it somewhere else"):
        handoff.plan("ci", [run("test", "build image", "test image"), run("release", "build image", "release push-image")], artifacts)


def test_a_producer_that_runs_only_under_a_condition_its_consumer_lacks_is_refused():
    # arrange
    runs = [_run("test", "build image", "test image", condition="github.ref == 'refs/heads/main'"),
            _run("release", "build image", "release push-image")]

    # act / assert
    with pytest.raises(ValueError, match=r"runs only `if: github.ref == 'refs/heads/main'`, and job 'release' does not"):
        handoff.plan("ci", runs, ARTIFACTS)


def test_the_same_condition_on_both_jobs_is_allowed():
    # arrange: both are skipped together, so nothing is green by accident
    runs = [_run("test", "build image", "test image", condition="github.ref == 'x'"),
            _run("release", "build image", "release push-image", condition="github.ref == 'x'")]

    # act / assert
    assert handoff.plan("ci", runs, ARTIFACTS)["release"].needs == ("test",)


def test_a_loop_of_declared_needs_alone_is_not_blamed_on_artifacts():
    # arrange: no artifact crosses at all
    runs = [_run("a", "build image", needs=("b",)), _run("b", "build left", needs=("a",))]

    # act / assert
    with pytest.raises(ValueError, match=r"need each other: a -> b -> a - the jobs' own `needs:` form the loop"):
        handoff.plan("ci", runs, ARTIFACTS)


#: si#1094: `build image` pins the one platform the image declares - a pin that narrows nothing, so the build
#: writes the archive, and the way out must not tell the product to move the pin.
ONE_PLATFORM_PINNED = TEXT.replace("  app: { kind: image,", "  app: { kind: image, platforms: [' linux/amd64', linux/amd64],", 1) \
    .replace('image: { command: "build:image", produces: { image: app } }',
             'image: { command: "build:image", produces: { image: app }, with: { platform: linux/amd64 } }', 1)


def test_a_pin_to_the_one_declared_platform_gets_the_plain_way_out():
    # arrange
    loaded = manifest.load(ONE_PLATFORM_PINNED, catalogue=catalogue.load(), manifest_path="demo.yaml")
    leaf = lambda path: (path, loaded.spec_for(*path.rsplit(" ", 1)))
    runs = [handoff.Run("artifacts", ((leaf("build image"),), (leaf("test image"),))),
            handoff.Run("image", ((leaf("release push-image"),),))]

    # act
    with pytest.raises(ValueError) as refused:
        handoff.plan("release", runs, artifactsection.declared(yaml.safe_load(ONE_PLATFORM_PINNED)))

    # assert
    assert "bind a `directory` artifact with a `path:` as `archive:` on 'build image'" in str(refused.value)
    assert "pins `platform:" not in str(refused.value)


@pytest.mark.parametrize("path, covers", [(".", True), (".git", True), (".git/hooks", True), ("build", True),
                                          ("build/tools", True), ("build/tools/bin/oras", True), ("./build/", True),
                                          ("dist", False), ("build/toolset", False), ("build/test/app.json", False),
                                          (".github", False), (".GIT/hooks", True), ("Build/Tools", True)])
def test_a_path_that_covers_what_the_job_runs_is_told_apart(path, covers):
    """si#1311: the checkout itself, git's directory, and the directory of the programs the kernel fetched."""
    assert handoff.covers_what_runs(path) is covers


def test_an_artifact_that_covers_what_the_consuming_job_runs_does_not_cross():
    # arrange
    text = TEXT.replace("path: build/left", "path: build")
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    build = loaded.tasks["build"]
    runs = [handoff.Run("one", ((("build left", build["left"]),),)), handoff.Run("two", ((("build right", build["right"]),),))]

    # act / assert
    with pytest.raises(ValueError, match="'build right' consumes 'left' from job 'one', and its `path:` 'build' covers"):
        handoff.plan("ci", runs, artifactsection.declared(yaml.safe_load(text)))
