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
