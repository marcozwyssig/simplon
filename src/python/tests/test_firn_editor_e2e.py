"""si#930: `support firn editor` against the real firn image - the aggregate's four files rendered through
editor.firnt, current on the second run, drift named under --check, and a hand edit kept rather than overwritten
(firn's W304, rc 4). The product runs in `tmp_path`, so the stage, the mount and the start directory are the
ones a product gets. AAA throughout."""
from __future__ import annotations

import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from conftest import docker_is_usable
from firnrun import FIRN_IMAGE
from simplon.manifest import context
from simplon.tasks import firnaggregate

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

#: A firn with the aggregate behaviour (firn#1460, v0.21.0 on): the pinned one, since firn deleted every ghcr.io tag
#: but v0.27.1 (2026-12-16) and v0.21.0 no longer pulls.
IMAGE = FIRN_IMAGE
CTX = SimpleNamespace(command_path="sample support firn editor")


def _project(root: Path, rel: str, name: str, java: bool) -> None:
    (root / rel).mkdir(parents=True)
    text = f'name = "{name}"\n'
    if java:
        text += 'kernel_templates = ["javamodel"]\n\n[java]\nregistry = "demo.FirnRegistry"\n'
        (root / rel / "build.gradle.kts").write_text("plugins { java }\n")
    (root / rel / "firn.toml").write_text(text)


@pytest.fixture
def product(tmp_path, monkeypatch):
    manifest = {"product": "sample", "words": 2, "toolchains": ["firn"],
                "ci": {"build": {"tasks": {"model": {"command": "build:model", "with": {"image": IMAGE}}}}}}
    path = tmp_path / "sample.yaml"
    path.write_text(yaml.safe_dump(manifest), encoding="utf-8")
    _project(tmp_path, "src/firn/common/xml", "common-xml", java=True)
    _project(tmp_path, "src/firn/doc", "doc", java=False)
    (tmp_path / "firn-workspace.toml").write_text('projects = ["src/firn/common/xml", "src/firn/doc", "editor"]\n')
    monkeypatch.setattr(context, "_current", None)
    context.set_current(context.ProductContext(name="sample", root=tmp_path, manifest_path=path))
    return tmp_path


def test_the_four_files_are_rendered_by_firn_and_then_current(product, capfd):
    # act
    first = firnaggregate.generate(CTX)
    again = firnaggregate.generate(CTX, check=True)

    # assert: the aggregate firn docs/05 section 7 describes, each file ending in firn's id line
    out = capfd.readouterr()
    assert first == 0 and again == 0, out.out + out.err
    editor = product / "editor"
    toml = tomllib.loads((editor / "firn.toml").read_text())
    assert toml == {"name": "editor", "model": [], "templates": [],
                    "dependencies": {"common-xml": {"path": "../src/firn/common/xml"}}}
    gradle = (editor / "build.gradle.kts").read_text()
    assert 'implementation(fileTree("../src/firn/common/xml/build/libs") { include("*.jar") })' in gradle
    assert "compileOnly(firnSdk)" in gradle
    # firn's plugin, which alone gives `firnBinary` from firn v0.29.0 on (firn#1630); no version, since the builder
    # image resolves the one it holds
    assert 'plugins {\n    java\n    id("info.zwyssig.firn")\n}\n' in gradle
    assert 'rootProject.name = "editor"' in (editor / "settings.gradle.kts").read_text()
    assert (editor / ".gitignore").read_text().splitlines()[1:3] == ["/build/", "/.gradle/"]
    for name in firnaggregate.FILES:
        assert firnaggregate._headed(editor / name), name


def test_a_project_that_gains_java_functions_is_drift_under_check(product, capfd):
    # arrange
    assert firnaggregate.generate(CTX) == 0
    _project(product, "src/firn/more", "more", java=True)
    (product / "firn-workspace.toml").write_text(
        'projects = ["src/firn/common/xml", "src/firn/doc", "src/firn/more", "editor"]\n')
    before = (product / "editor/firn.toml").read_text()
    capfd.readouterr()

    # act
    rc = firnaggregate.generate(CTX, check=True)

    # assert: named, and nothing written
    out = capfd.readouterr()
    assert rc == 1 and "editor/firn.toml is not what this command writes" in out.out + out.err
    assert (product / "editor/firn.toml").read_text() == before
    assert firnaggregate.generate(CTX) == 0
    assert '"more" = { path = "../src/firn/more" }' in (product / "editor/firn.toml").read_text()


def test_a_hand_edit_is_kept_by_firn_and_red(product, capfd):
    # arrange: a dependency line removed by hand
    assert firnaggregate.generate(CTX) == 0
    path = product / "editor/build.gradle.kts"
    edited = "".join(line for line in path.read_text().splitlines(keepends=True) if "fileTree" not in line)
    path.write_text(edited)
    capfd.readouterr()

    # act
    rc = firnaggregate.generate(CTX)

    # assert: firn's W304 and its rc 4, the file as the person left it
    out = capfd.readouterr()
    assert rc == 4, out.out + out.err
    assert "W304" in out.err and "editor/build.gradle.kts holds what firn did not write" in out.out + out.err
    assert path.read_text() == edited
