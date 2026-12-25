"""si#1272: the `simplon-m2` jar with the real firn: written by `firn library`, and read back with `-cp` by the check
of this kernel's own manifest and by a project that extends the M2 as cleon-firn's blueprint does."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import ownmanifest
from conftest import ROOT, docker_is_usable
from firnrun import FIRN_IMAGE
from simplon.adapters import docker
from simplon.manifest import context
from simplon.tasks import firngen, m2library, manifestcheck, maven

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


#: What the project generates, over a class that is the library's by inheritance.
TEMPLATE = """template Keys {
  file "keys.txt" {
    |keys: <<for p : `demo.blueprint.DeliveryProduct` sep ", ">>"${p.key}"<<end>>
  }
}
"""


@pytest.fixture
def consumer(product):
    root = product / "consumer"
    for folder, name, text in (("model", "demo.firn", EXTENDS), ("templates", "keys.firnt", TEMPLATE)):
        (root / folder).mkdir(parents=True)
        (root / folder / name).write_text(text, encoding="utf-8")
    (root / "firn.toml").write_text('name = "consumer"\nmodel = ["model"]\ntemplates = ["templates"]\n\n'
                                    '[target.out]\npath = "out"\ntemplates = ["Keys"]\n', encoding="utf-8")
    # `build:model-decorate` runs the product's own firn: here the image's, where `build:model-binary` leaves it
    binary = root / firngen.BINARY
    binary.parent.mkdir(parents=True)
    name = docker.container_name("si1341")
    try:
        subprocess.run(["docker", "create", "--name", name, FIRN_IMAGE], check=True, capture_output=True)
        subprocess.run(["docker", "cp", f"{name}:/firn", str(binary)], check=True, capture_output=True)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    return root


def test_every_firn_task_resolves_the_metamodel_from_the_jar_and_none_without_it(consumer):
    """si#1341: which commands need the library is firn's answer: every one that loads the project, `fmt` too. Without
    the jar the same project is red, so the green is the jar's."""
    # arrange: in the order a person writes the project
    tasks = (firngen.format_write, firngen.format_check, firngen.validate, firngen.generate, firngen.verify,
             firngen.decorate)
    pins = {"image": FIRN_IMAGE, "cwd": "consumer", "network": "none"}

    # act
    given = {task.__name__: task(CTX, **pins, library="m2") for task in tasks}
    generated = (consumer / "out" / "keys.txt").read_text(encoding="utf-8")
    without = {task.__name__: task(CTX, **pins) for task in tasks}

    # assert
    assert given == dict.fromkeys(given, 0)
    assert generated.startswith('keys: "demo"\n')
    assert without == dict.fromkeys(without, 1)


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
