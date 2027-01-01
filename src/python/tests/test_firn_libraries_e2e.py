"""si#1457: a firn project that builds on several library jars in one directory, against the real pinned firn."""
import types

import pytest

from conftest import docker_is_usable
from firnrun import FIRN_IMAGE, firn_result, said
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import firngen, m2library

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

CTX = types.SimpleNamespace(command_path="p model")
PINS = {"image": FIRN_IMAGE, "cwd": "app", "network": "none", "libraries": "libs"}
TEMPLATE = ("template T {\n\n  for b : `one.Base` {\n    file \"${b.name}.md\" language markdown {\n      |${b.name}\n"
            "    }\n  }\n}\n")


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A project `app` with an element of each of two libraries, packed by the real `firn library`."""
    for name in ("one", "two"):
        source = tmp_path / "sources" / name
        (source / "model").mkdir(parents=True)
        (source / "firn.toml").write_text(f'name = "{name}"\nversion = "1.0.0"\nmodel = ["model"]\ntemplates = []\n')
        (source / "model/m.firn").write_text(
            f"package {name}\n\nBase typeOf firn.core.Class extends firn.core.NamedResource {{\n  allowRoot = true\n}}\n")
        made = firn_result(tmp_path, "library", "--into", "out", cwd=f"sources/{name}")
        assert made.rc == 0, said(made)
        (tmp_path / "build/libraries").mkdir(parents=True, exist_ok=True)
        m2library.pack(source / "out", tmp_path / f"build/libraries/{name}.jar")
    app = tmp_path / "app"
    for path, text in (("firn.toml", 'name = "app"\nmodel = ["model"]\ntemplates = ["templates"]\n\n[target.out]\n'
                                     'path = "out"\ntemplates = ["T"]\n'),
                       ("model/app.firn", "package app\n\na typeOf one.Base {\n}\n\nb typeOf two.Base {\n}\n"),
                       ("templates/t.firnt", TEMPLATE)):
        (app / path).parent.mkdir(parents=True, exist_ok=True)
        (app / path).write_text(text)
    (tmp_path / "p.yaml").write_text("product: p\nwords: 2\nartifacts:\n  libs: { kind: directory, path: build/libraries }\n")
    monkeypatch.setattr(context, "_current", ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    return tmp_path


def test_a_project_on_two_libraries_is_formatted_generated_and_checked(product):
    given = [task(CTX, **PINS) for task in (firngen.format_write, firngen.generate, firngen.validate, firngen.verify,
                                            firngen.format_check)]

    assert given == [0] * 5
    assert (product / "app/out/a.md").read_text().startswith("a")


def test_a_library_that_is_missing_from_the_directory_is_red(product, capfd):
    (product / "build/libraries/two.jar").unlink()

    assert firngen.validate(CTX, **PINS) != 0
    assert "two.Base" in "".join(capfd.readouterr())
