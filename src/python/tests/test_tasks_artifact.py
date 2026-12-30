"""`release:artifact` - publishing a declared directory as an OCI artifact.

What is the product's is DATA: which registry, which package, which directory, which media type. The
mechanics - zip, log in, push - are the same everywhere, which is why they are here and not in three
products. AAA throughout; nothing pushes anything.
"""
import pytest

from simplon.manifest import context
from simplon.adapters import githubpackages
from simplon.manifest.context import ProductContext
from simplon.tasks import artifact
from simplon.tasks import release as release_task

_MANIFEST = """
product: demo
words: 2
artifacts:
  updatesite:
    kind: directory
    registry: ghcr.io/owner
    repository: demo-updatesite
    path: build-out/site
    media_type: application/vnd.demo.updatesite.v1+zip
  website:
    kind: directory
    registry: ghcr.io/owner
    repository: demo-website
    path: build-out/website
    media_type: application/vnd.demo.website.v1+zip
    tag: latest
"""


@pytest.fixture(autouse=True)
def _product(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "build-out" / "site").mkdir(parents=True)
    return tmp_path


@pytest.fixture
def published(monkeypatch):
    calls: list = []
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: None)
    monkeypatch.setattr(githubpackages, "push_directory",
                        lambda ref, directory, media, **kw: calls.append((ref, str(directory), media)))
    return calls


def test_a_declared_artifact_is_published_under_the_tag_it_was_given(published, _product):
    rc = artifact.publish(name="updatesite", tag="0.4.149")

    assert rc == 0
    assert published == [("ghcr.io/owner/demo-updatesite:0.4.149",
                          str(_product / "build-out" / "site"),
                          "application/vnd.demo.updatesite.v1+zip")]


def test_a_tag_declared_in_the_manifest_needs_no_argument(published, _product, monkeypatch):
    """A product whose artefact is always 'latest' should not have to pass it on every call."""
    (_product / "build-out" / "website").mkdir(parents=True)

    artifact.publish(name="website")

    assert published[0][0] == "ghcr.io/owner/demo-website:latest"


def test_without_a_tag_anywhere_it_says_both_places_one_could_be(published):
    """cleon's tag comes out of a generated jar at runtime and cannot be declared - so the message has
    to name the argument as well as the manifest key, or the reader concludes the task cannot do it."""
    with pytest.raises(ValueError, match="--tag"):
        artifact.publish(name="updatesite")


def test_an_undeclared_artifact_lists_the_ones_that_are(published):
    with pytest.raises(ValueError, match="updatesite, website"):
        artifact.publish(name="nope", tag="1")


def test_a_source_that_is_not_there_is_named_before_anything_is_pushed(published, _product):
    import shutil
    shutil.rmtree(_product / "build-out" / "site")

    with pytest.raises(ValueError, match="build-out/site"):
        artifact.publish(name="updatesite", tag="1")

    assert published == []


def test_a_declared_archive_name_reaches_the_publisher(_product, monkeypatch):
    """The manifest names the file, so a consumer pulling by hand sees what it holds - and a consumer
    reading the name is not coupled to the publisher's directory layout."""
    (_product / "demo.yaml").write_text(
        _MANIFEST.replace("    path: build-out/site",
                          "    path: build-out/site\n    archive: demo-updatesite"), encoding="utf-8")
    seen: list = []
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: None)
    monkeypatch.setattr(githubpackages, "push_directory",
                        lambda ref, directory, media, **kw: seen.append(kw.get("archive_name")))

    artifact.publish(name="updatesite", tag="1")

    assert seen == ["demo-updatesite"]


def test_an_entry_of_another_kind_is_refused_by_the_kind_it_is(published, _product):
    # arrange
    (_product / "demo.yaml").write_text(
        _MANIFEST + "  app:\n    kind: image\n    registry: ghcr.io/owner\n", encoding="utf-8")

    # act
    with pytest.raises(ValueError) as caught:
        artifact.publish(name="app", tag="1")

    # assert
    assert str(caught.value) == (
        "demo.yaml: 'artifacts.app' is of kind 'image', and this command reads a 'directory' or a kind that "
        "refines it - name an entry of that kind, or change the entry's `kind:`")
    assert published == []


def test_a_site_entry_is_published_as_the_directory_it_refines(published, _product):
    # arrange
    new = _MANIFEST.replace("  updatesite:\n    kind: directory\n", "  updatesite:\n    kind: site\n")
    assert new != _MANIFEST  # the replace really made it a `site`, or this would pass on a `directory`
    (_product / "demo.yaml").write_text(new, encoding="utf-8")

    # act
    rc = artifact.publish(name="updatesite", tag="1")

    # assert
    assert rc == 0 and published[0][0] == "ghcr.io/owner/demo-updatesite:1"


def test_a_missing_key_is_named_with_everything_the_coordinate_needs(published, _product):
    # arrange
    new = _MANIFEST.replace("    media_type: application/vnd.demo.updatesite.v1+zip\n", "", 1)
    assert new != _MANIFEST
    (_product / "demo.yaml").write_text(new, encoding="utf-8")

    # act
    with pytest.raises(ValueError) as caught:
        artifact.publish(name="updatesite", tag="1")

    # assert
    assert str(caught.value) == ("demo.yaml: 'artifacts.updatesite' declares no `media_type:`, which "
                                 "release:artifact needs - it reads registry, repository, media_type, path")


def test_the_login_and_the_push_share_a_docker_config_that_ends_with_them(_product, monkeypatch, tmp_path):
    # arrange: si#443
    import os

    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path / "operator"))
    seen: list = []
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: seen.append(os.environ["DOCKER_CONFIG"]))
    monkeypatch.setattr(githubpackages, "push_directory",
                        lambda *a, **kw: seen.append(os.environ["DOCKER_CONFIG"]))

    # act
    rc = artifact.publish(name="updatesite", tag="0.4.149")

    # assert
    assert rc == 0
    assert seen[0] == seen[1] != str(tmp_path / "operator")
    assert os.environ["DOCKER_CONFIG"] == str(tmp_path / "operator")


def _elsewhere(product) -> None:
    new = _MANIFEST.replace("registry: ghcr.io/owner", "registry: registry.example.com/team")
    assert new != _MANIFEST  # the replace really moved the registry, or these tests would pass on ghcr.io
    (product / "demo.yaml").write_text(new, encoding="utf-8")


def test_a_registry_that_is_not_githubs_never_receives_the_github_token(_product, monkeypatch, tmp_path):
    """si#983: `registry:` is a manifest key, so a product naming a third-party host must not have this
    task hand it the run's GitHub token. The stub sits at the process seam, below `login`, so the test
    sees what would really reach `oras login`, not whether one Python function was called."""
    # arrange
    from types import SimpleNamespace

    from simplon.kernel import run as kernel_run

    _elsewhere(_product)
    launched: list = []
    monkeypatch.setattr(githubpackages, "token", lambda: "SENTINEL-GITHUB-TOKEN")
    monkeypatch.setattr(githubpackages, "require_oras", lambda: None)
    def _run(argv, **kw):  # a login that succeeds, so a regression fails on what it sent and not on a crash
        launched.append((list(argv), kw.get("input_text")))
        return SimpleNamespace(rc=0, timed_out=False, out="", err="")

    monkeypatch.setattr(kernel_run, "run", _run)
    monkeypatch.setattr(githubpackages, "push_directory",
                        lambda ref, *a, **kw: launched.append((["push", ref], None)))

    # act
    rc = artifact.publish(name="updatesite", tag="1")

    # assert
    assert rc == 0
    assert launched == [(["push", "registry.example.com/team/demo-updatesite:1"], None)]
    assert not any("SENTINEL-GITHUB-TOKEN" in str(call) for call in launched)


def test_a_registry_that_is_not_githubs_pushes_with_the_operators_own_stored_login(_product, monkeypatch,
                                                                                    tmp_path, capsys):
    """No scoped config there: the scope would hide the credential `oras login <host>` already stored,
    which is the only one this task may use for a host that is not GitHub's (conan's rule, si#443)."""
    # arrange
    import os

    _elsewhere(_product)
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path / "operator"))
    seen: list = []
    # stubbed even though it must not be called: a regression would otherwise send a real token out
    monkeypatch.setattr(githubpackages, "login", lambda registry, **kw: seen.append("login"))
    monkeypatch.setattr(githubpackages, "push_directory", lambda *a, **kw: seen.append(os.environ["DOCKER_CONFIG"]))

    # act
    artifact.publish(name="updatesite", tag="1")

    # assert
    assert seen == [str(tmp_path / "operator")]
    assert "registry.example.com is not GitHub Packages" in capsys.readouterr().out


def test_the_tag_a_build_wrote_is_the_one_published(published, _product):
    """si#1286: asbundle's tag is known when its build is done, and nobody types it."""
    (_product / "demo.yaml").write_text(_MANIFEST.replace(
        "    path: build-out/site\n", "    path: build-out/site\n    tag_from: { file: build-out/tags.env, key: TAG }\n"))
    (_product / "build-out/tags.env").write_text("TAG=1.2-linux-x64\n")

    artifact.publish(name="updatesite")
    artifact.publish(name="updatesite", tag="typed")

    assert [ref for ref, *_ in published] == ["ghcr.io/owner/demo-updatesite:1.2-linux-x64",
                                              "ghcr.io/owner/demo-updatesite:typed"]


# --- si#1163: `also:`, a moving tag beside the version -----------------------------------------------------------
# The registry's half is measured in test_artifact_also_e2e.py; here is what is decided before and around it.

@pytest.fixture
def aliased(monkeypatch):
    calls: list = []
    monkeypatch.setattr(artifact.image, "set_aliases", lambda ref, aliases: calls.append((ref, list(aliases))) or 0)
    return calls


def test_also_sets_its_tags_on_the_version_just_pushed(published, aliased, monkeypatch):
    monkeypatch.setenv(release_task.NEWEST_ENV, "true")
    monkeypatch.setattr(release_task.gitops, "remote_tags", lambda: ["v1.1.0", "v1.2.0"])

    rc = artifact.publish(name="updatesite", tag="v1.2.0", also=["latest"])

    assert rc == 0 and len(published) == 1
    assert aliased == [("ghcr.io/owner/demo-updatesite:v1.2.0", ["latest"])]


def test_an_older_lines_patch_is_published_and_moves_nothing(published, aliased, monkeypatch, capsys):
    monkeypatch.setenv(release_task.NEWEST_ENV, "false")

    rc = artifact.publish(name="updatesite", tag="v1.0.1", also=["latest"])

    assert rc == 0 and len(published) == 1
    assert aliased == [("ghcr.io/owner/demo-updatesite:v1.0.1", [])]
    said = capsys.readouterr()
    assert "release:artifact 'updatesite': v1.0.1 is not the newest release, so latest is not moved" in said.out + said.err


def test_a_re_run_after_a_newer_release_is_published_and_moves_nothing(published, aliased, monkeypatch, capsys):
    """si#1322: the re-run job is handed the first attempt's `true`, and origin has v1.1.0 since."""
    monkeypatch.setenv(release_task.NEWEST_ENV, "true")
    monkeypatch.setattr(release_task.gitops, "remote_tags", lambda: ["v1.0.0", "v1.1.0"])

    rc = artifact.publish(name="updatesite", tag="v1.0.0", also=["latest"])

    assert rc == 0 and len(published) == 1
    assert aliased == [("ghcr.io/owner/demo-updatesite:v1.0.0", [])]
    said = capsys.readouterr()
    assert "origin has v1.1.0 since" in said.out + said.err


def test_a_tag_that_is_no_release_version_always_moves_it(published, aliased, monkeypatch):
    """cleon's 0.4.149 is on no line vX.Y, so there is nothing to compare and origin is not asked."""
    monkeypatch.setenv(release_task.NEWEST_ENV, "false")

    artifact.publish(name="updatesite", tag="0.4.149", also=["latest"])

    assert aliased == [("ghcr.io/owner/demo-updatesite:0.4.149", ["latest"])]


@pytest.mark.parametrize("name, tag, also, said", [
    ("updatesite", "v1.0.0", ["-latest"], "which is no tag a registry takes"),
    ("website", "", ["latest"], "the tag this release publishes under anyway"),
], ids=["no-tag", "the-entrys-own-tag"])
def test_an_also_that_could_set_nothing_is_refused_before_the_push(published, aliased, monkeypatch, capsys, _product,
                                                                 name, tag, also, said):
    (_product / "build-out" / "website").mkdir(parents=True)
    monkeypatch.setenv(release_task.NEWEST_ENV, "true")
    monkeypatch.setattr(release_task.gitops, "remote_tags", lambda: ["v1.0.0"])

    rc = artifact.publish(name=name, tag=tag, also=also)

    assert rc == 1 and published == [] and aliased == []
    assert said in capsys.readouterr().err


def test_a_newest_question_without_an_answer_publishes_nothing(published, aliased, monkeypatch):
    monkeypatch.setenv(release_task.NEWEST_ENV, "perhaps")

    assert artifact.publish(name="updatesite", tag="v1.0.0", also=["latest"]) == 1
    assert published == [] and aliased == []


def test_a_tag_that_could_not_be_set_is_red(published, monkeypatch):
    monkeypatch.setattr(artifact.image, "set_aliases", lambda ref, aliases: 1)

    assert artifact.publish(name="updatesite", tag="0.4.149", also=["latest"]) == 1
