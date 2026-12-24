"""si#1272: the `simplon-m2` jar with the real firn: written by `firn library`, and read back with `-cp` by the check
of this kernel's own manifest and by a project that extends the M2 as cleon-firn's blueprint does."""
from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

import ownmanifest
from conftest import ROOT, docker_is_usable
from firnrun import FIRN_IMAGE
from simplon.adapters import docker
from simplon.manifest import context
from simplon.tasks import firngen, m2library, manifestcheck, maven, toolchain

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

CTX = SimpleNamespace(command_path="")
JAR = "build/simplon-m2.jar"
#: A class of the product's own over the M2's, and an instance of it.
EXTENDS = """package demo.blueprint

DeliveryProduct typeOf firn.core.Class extends simplon.manifest.Product {
  allowRoot = true
}

demo typeOf DeliveryProduct {
  key = "demo"
}
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    text = ownmanifest.TEXT.replace(
        "\nartifacts:\n", f"\nartifacts:\n  m2: {{ kind: file, path: {JAR} }}\n", 1)
    (tmp_path / "simplon.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext(
        name="simplon", root=tmp_path, manifest_path=tmp_path / "simplon.yaml"))
    assert m2library.build(CTX, image=FIRN_IMAGE, library="m2") == 0
    return tmp_path


def test_a_second_build_is_the_same_bytes_and_the_manifest_validates_against_it(product):
    # arrange
    first = (product / JAR).read_bytes()

    # act
    again = m2library.build(CTX, image=FIRN_IMAGE, library="m2")
    rc = manifestcheck.check(CTX, image=FIRN_IMAGE, library="m2")

    # assert
    assert again == 0 and (product / JAR).read_bytes() == first
    assert rc == 0


def _validate(product: Path, *more: str) -> int:
    line = toolchain.invocation("t", image=FIRN_IMAGE, argv=["validate", *more], workdir="/workspace", env=None,
                                caches=None, network="none", cwd="consumer", extra=[])
    assert line is not None
    return docker.run_container(*line, timeout=firngen.FIRN_TIMEOUT).rc


def test_a_project_that_extends_the_metamodel_resolves_it_from_the_jar(product):
    # arrange
    (product / "consumer" / "model").mkdir(parents=True)
    (product / "consumer" / "firn.toml").write_text('name = "consumer"\nmodel = ["model"]\n', encoding="utf-8")
    (product / "consumer" / "model" / "demo.firn").write_text(EXTENDS, encoding="utf-8")

    # act / assert: without the jar the same project is red, so the green is the jar's
    assert _validate(product, "-cp", f"../{JAR}") == 0
    assert _validate(product) == 1


def test_simplons_own_release_stages_and_checks_that_jar_under_its_coordinate(tmp_path, monkeypatch, capfd):
    """The root's build.gradle in the pinned Gradle, driven by the tasks the release runs. The published jar is the one
    `build:m2-library` wrote, and a jar of another version is not staged."""
    # arrange: a checkout of the kernel as far as these tasks read it
    (tmp_path / "simplon.yaml").write_text(ownmanifest.TEXT, encoding="utf-8")
    for name in ("build.gradle", "settings.gradle"):
        shutil.copyfile(ROOT / name, tmp_path / name)
    monkeypatch.setattr(m2library, "version_of", lambda tag, root: tag.removeprefix("v"))
    monkeypatch.setattr(context, "_current", context.ProductContext(
        name="simplon", root=tmp_path, manifest_path=tmp_path / "simplon.yaml"))
    assert m2library.build(CTX, image=FIRN_IMAGE, library="m2-library", tag="v9.9.9") == 0

    # act
    packed = maven.pack("m2-maven", tag="v9.9.9")
    checked = maven.check("m2-maven", tag="v9.9.9", results="m2-maven-checked")
    staged = tmp_path / "build/maven/info/zwyssig/simplon/simplon-m2/9.9.9/simplon-m2-9.9.9.jar"
    published = staged.read_bytes()
    capfd.readouterr()
    other = maven.pack("m2-maven", tag="v9.9.8")

    # assert
    assert (packed, checked) == (0, 0)
    assert published == (tmp_path / "build/m2/simplon-m2.jar").read_bytes()
    assert other != 0
    said = capfd.readouterr()
    assert "is simplon-m2 9.9.9, not 9.9.8" in said.out + said.err
