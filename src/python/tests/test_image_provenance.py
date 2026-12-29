"""si#675: `test:image-provenance` holds an image's labels against the checkout it is asked in.

Git is real (a repository in `tmp_path`); docker's answer is a stand-in, and `test_image_per_platform_e2e.py` asks a
real daemon about a real image.
"""
from __future__ import annotations

import json
import subprocess

import pytest

from simplon.adapters import docker
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import image, imageprovenance

_MANIFEST = """
product: demo
words: 2
artifacts:
  lab: { kind: image, dockerfile: Dockerfile, context: ., local: "demo-lab:local" }
  app: { kind: image, registry: ghcr.io/owner, repository: demo, dockerfile: Dockerfile, context: ., tag: "1", platforms: [linux/amd64, linux/arm64] }
"""


def _git(root, *argv: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *argv], cwd=root,
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(autouse=True)
def lab(tmp_path, monkeypatch):
    """(the checkout's HEAD, reference -> the labels docker answers with; a missing reference is not there)."""
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "one")
    _git(tmp_path, "remote", "add", "origin", "https://someone:hunter2@example.invalid/owner/demo.git")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    monkeypatch.setattr(docker, "ensure_docker", lambda: None)
    labels: dict[str, dict | None] = {}

    def run(argv, **_):
        ref = argv[-1]
        return Result(0, json.dumps(labels[ref]) + "\n", "") if ref in labels else Result(1, "", "No such image")

    monkeypatch.setattr(image, "run", run)
    monkeypatch.setattr(imageprovenance, "run", run)
    return _git(tmp_path, "rev-parse", "HEAD"), labels


def _said(capsys) -> str:
    return "".join(capsys.readouterr())


def test_an_image_built_from_this_commit_passes(lab, capsys):
    head, labels = lab
    labels["demo-lab:local"] = {"demo.revision": head}
    assert imageprovenance.check(name="lab", revision="demo.revision") == 0
    assert head in _said(capsys)


def test_an_image_of_another_commit_is_red_and_both_are_named(lab, capsys):
    head, labels = lab
    labels["demo-lab:local"] = {"demo.revision": "0" * 40}
    assert imageprovenance.check(name="lab", revision="demo.revision") == 1
    said = _said(capsys)
    assert head in said and "0" * 40 in said


@pytest.mark.parametrize("found", [None, {}, {"other": "x"}, {"demo.revision": ""}])
def test_an_image_without_the_label_is_cannot_tell_and_not_a_pass(lab, capsys, found):
    lab[1]["demo-lab:local"] = found
    assert imageprovenance.check(name="lab", revision="demo.revision") == 1
    assert "cannot tell" in _said(capsys)


def test_an_image_that_is_not_there_is_neither(lab, capsys):
    assert imageprovenance.check(name="lab", revision="demo.revision") == 1
    said = _said(capsys)
    assert "does not hold demo-lab:local" in said and "cannot tell" not in said


def test_a_tree_with_uncommitted_changes_cannot_be_what_the_label_names(lab, capsys, tmp_path):
    lab[1]["demo-lab:local"] = {"demo.revision": lab[0]}
    (tmp_path / "Dockerfile").write_text("FROM scratch\n# changed\n", encoding="utf-8")
    assert imageprovenance.check(name="lab", revision="demo.revision") == 1
    said = _said(capsys)
    assert "cannot tell" in said and "uncommitted" in said


def test_the_source_is_compared_without_credentials_or_spelling(lab, capsys):
    head, labels = lab
    labels["demo-lab:local"] = {"demo.revision": head, "demo.source": "git@example.invalid:owner/demo.git"}
    assert imageprovenance.check(name="lab", revision="demo.revision", source="demo.source") == 0
    assert "hunter2" not in _said(capsys)


def test_an_image_of_another_repository_is_red_even_at_the_same_revision(lab, capsys):
    head, labels = lab
    labels["demo-lab:local"] = {"demo.revision": head, "demo.source": "https://example.invalid/owner/fork"}
    assert imageprovenance.check(name="lab", revision="demo.revision", source="demo.source") == 1
    said = _said(capsys)
    assert "example.invalid/owner/fork" in said and "example.invalid/owner/demo" in said and "hunter2" not in said


def test_every_declared_platform_is_asked_and_one_stale_one_is_red(lab, capsys):
    head, labels = lab
    labels["ghcr.io/owner/demo:1-linux-amd64"] = {"demo.revision": head}
    labels["ghcr.io/owner/demo:1-linux-arm64"] = {"demo.revision": "f" * 40}
    assert imageprovenance.check(name="app", revision="demo.revision") == 1
    said = _said(capsys)
    assert "demo:1-linux-arm64" in said and "f" * 40 in said
    assert imageprovenance.check(name="app", revision="demo.revision", platform="linux/amd64") == 0


TREE = {"revision": "demo.revision", "tree": "demo.tree"}


def test_an_image_built_from_a_dirty_tree_that_was_cleaned_since_is_red(lab, capsys):
    lab[1]["demo-lab:local"] = {"demo.revision": lab[0], "demo.tree": "dirty"}
    assert imageprovenance.check(name="lab", **TREE) == 1
    assert "uncommitted or untracked" in _said(capsys)


def test_an_image_built_from_a_clean_tree_at_this_commit_passes(lab):
    lab[1]["demo-lab:local"] = {"demo.revision": lab[0], "demo.tree": "clean"}
    assert imageprovenance.check(name="lab", **TREE) == 0


@pytest.mark.parametrize("said", [None, "", "$SOURCE_TREE"])
def test_an_image_that_does_not_say_how_its_tree_was_is_cannot_tell(lab, capsys, said):
    lab[1]["demo-lab:local"] = {"demo.revision": lab[0], **({"demo.tree": said} if said is not None else {})}
    assert imageprovenance.check(name="lab", **TREE) == 1
    assert "cannot tell" in _said(capsys)


def test_without_the_label_named_the_output_says_what_was_not_asked(lab, capsys):
    lab[1]["demo-lab:local"] = {"demo.revision": lab[0]}
    assert imageprovenance.check(name="lab", revision="demo.revision") == 0
    said = _said(capsys)
    assert "not asked" in said and "SOURCE_TREE" in said


def test_an_untracked_file_is_a_change_and_an_ignored_one_is_not(lab, capsys, tmp_path):
    lab[1]["demo-lab:local"] = {"demo.revision": lab[0], "demo.tree": "clean"}
    (tmp_path / ".git/info/exclude").write_text("ignored\n", encoding="utf-8")
    (tmp_path / "ignored").write_text("x", encoding="utf-8")
    assert imageprovenance.check(name="lab", **TREE) == 0
    (tmp_path / "new.txt").write_text("x", encoding="utf-8")
    assert imageprovenance.check(name="lab", **TREE) == 1
    assert "cannot tell" in _said(capsys)


@pytest.mark.parametrize("made, state", [(None, "clean"), ("new.txt", "dirty"), ("Dockerfile", "dirty")])
def test_the_build_hands_over_the_state_of_its_tree_to_a_dockerfile_that_asks_for_it(tmp_path, monkeypatch, made, state):
    monkeypatch.undo()
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    asking = "FROM scratch\nARG REVISION SOURCE_TREE\nLABEL demo.tree=$SOURCE_TREE\n"
    (tmp_path / "Dockerfile").write_text(asking, encoding="utf-8")
    _git(tmp_path, "commit", "-qam", "ask")
    if made:
        (tmp_path / made).write_text(asking + "# more\n", encoding="utf-8")
    cfg, root = image._declared_for("lab", "build:image")
    found = image.build_arguments(cfg, root)
    assert found["SOURCE_TREE"] == state and found["REVISION"] == _git(tmp_path, "rev-parse", "HEAD")


def test_a_dockerfile_that_does_not_ask_is_handed_nothing_new(tmp_path, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    cfg, root = image._declared_for("lab", "build:image")
    assert set(image.build_arguments(cfg, root)) == {"VERSION", "REVISION"}


def test_a_tree_git_says_nothing_about_is_unknown_and_not_the_dockerfiles_default(tmp_path, monkeypatch):
    """Without the argument, `ARG SOURCE_TREE=clean` would speak for a tree nobody asked about."""
    monkeypatch.undo()
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "Dockerfile").write_text("FROM scratch\nARG SOURCE_TREE=clean\n", encoding="utf-8")
    cfg, root = image._declared_for("lab", "build:image")
    monkeypatch.setattr(image, "tree_state", lambda root: "")
    assert image.build_arguments(cfg, root)["SOURCE_TREE"] == "unknown"
    monkeypatch.undo()
    (tmp_path / ".git").rename(tmp_path / "gone")
    assert image.build_arguments(cfg, root)["SOURCE_TREE"] == "unknown"


def test_each_image_of_a_bake_is_handed_the_state_its_own_dockerfile_asks_for(tmp_path, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "demo.yaml").write_text("""
product: demo
words: 2
artifacts:
  base: { kind: image, dockerfile: base.Dockerfile, context: ., local: "demo-base:local" }
  app: { kind: image, registry: ghcr.io/owner, repository: demo, dockerfile: Dockerfile, context: ., tag: "1", platforms: [linux/amd64], contexts: [base] }
""", encoding="utf-8")
    (tmp_path / "base.Dockerfile").write_text("FROM scratch\nARG SOURCE_TREE\n", encoding="utf-8")
    cfg, root = image._declared_for("app", "build:image")
    targets = image.bake_definition(cfg, "app", "r:1", image.derived_arguments(cfg, root), root, staging=tmp_path)["target"]
    assert targets["base"]["args"]["SOURCE_TREE"] == "dirty" and "SOURCE_TREE" not in targets["app"]["args"]
