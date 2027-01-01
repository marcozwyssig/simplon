"""si#692: `test:model-projects` and `build:model-projects` against the real pinned firn: every project gets its verdict, a
red one is not hidden behind green ones, and no project is not green."""
from __future__ import annotations

import subprocess
import types
import uuid

import pytest

from conftest import docker_is_usable
from firnrun import FIRN_IMAGE, firn_result, said
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import firnprojects

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

CTX = types.SimpleNamespace(command_path="p test projects")
PINS = {"image": FIRN_IMAGE, "network": "none"}
MODEL = """package {0}

Base typeOf firn.core.Class extends firn.core.NamedResource {{
  allowRoot = true
}}

one typeOf Base {{
}}
"""
TEMPLATE = """template T_{0} {{

  for b : `{0}.Base` {{
    file "out.md" language markdown {{
      |${{b.name}}
    }}
  }}
}}
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    """b depends on a; c stands alone. Each generates one file, committed."""
    for name in ("a", "b", "c"):
        for path, text in (("model/m.firn", MODEL.format(name)), ("templates/t.firnt", TEMPLATE.format(name))):
            (tmp_path / name / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name / path).write_text(text)
        (tmp_path / name / "firn.toml").write_text(
            f'name = "{name}"\nmodel = ["model"]\ntemplates = ["templates"]\n\n[target.out]\npath = "out"\n'
            f'templates = ["T_{name}"]\n' + ('\n[dependencies]\n"a" = { path = "../a" }\n' if name == "b" else ""))
    (tmp_path / "firn-workspace.toml").write_text('projects = ["a", "b", "c"]\n')
    (tmp_path / "p.yaml").write_text("product: p\nwords: 2\n")
    monkeypatch.setattr(context, "_current", ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    for name in ("a", "b", "c"):
        made = firn_result(tmp_path, "fmt", cwd=name)
        assert made.rc == 0, said(made)
    assert firnprojects.build(CTX, steps=["gen"], **PINS) == 0
    return tmp_path


def _verdicts(capfd) -> dict[str, str]:
    """Project -> firn's word for it."""
    lines = [line.split() for line in capfd.readouterr().out.splitlines()]
    return {words[1]: words[0] for words in lines if len(words) > 1 and words[0] in ("ok", "FAILED", "skipped")}


def test_every_project_is_generated_and_then_passes_each_check(product, capfd):
    assert all((product / name / "out/out.md").read_text().startswith("one") for name in "abc")
    capfd.readouterr()
    assert firnprojects.check(CTX, steps=["validate", "verify", "fmt"], **PINS) == 0
    assert _verdicts(capfd) == {"a": "ok", "b": "ok", "c": "ok"}


def test_one_red_project_is_red_by_name_and_what_depends_on_it_does_not_run(product, capfd):
    (product / "a/out/out.md").unlink()
    capfd.readouterr()
    assert firnprojects.check(CTX, steps=["verify"], **PINS) == 8
    assert _verdicts(capfd) == {"a": "FAILED", "b": "skipped", "c": "ok"}
    assert not (product / "a/out/out.md").exists()


def test_a_templates_entry_that_matches_nothing_is_red_though_firn_passes_the_project(product, capfd):
    toml = product / "c/firn.toml"
    toml.write_text(toml.read_text().replace('templates = ["T_c"]', 'templates = ["T_c", "Nope"]'))
    capfd.readouterr()
    assert firnprojects.build(CTX, steps=["gen"], **PINS) == 1
    got = capfd.readouterr()
    assert "c: gen" in got.err and "names no template" in got.err and "a: gen" not in got.err


def test_a_file_firn_kept_is_red_by_project(product, capfd):
    # arrange: a protected region in c's one file, and a template that then writes another
    template = product / "c/templates/t.firnt"
    template.write_text(template.read_text().replace("      |${b.name}\n",
                                                     '      |${b.name}\n      protected "body" {\n        |mine\n      }\n'))
    assert firnprojects.build(CTX, steps=["gen"], **PINS) == 0
    out = product / "c/out/out.md"
    out.write_text(out.read_text().replace("mine", "written by hand"))
    template.write_text(template.read_text().replace('file "out.md"', 'file "other.md"'))
    capfd.readouterr()

    # act / assert
    assert firnprojects.build(CTX, steps=["gen"], **PINS) == 4
    assert "c: gen" in capfd.readouterr().err


@pytest.mark.parametrize("workspace", ["projects = []\n", None], ids=["no-project", "no-file"])
def test_no_project_is_not_green(product, capfd, workspace):
    toml = product / "firn-workspace.toml"
    toml.unlink() if workspace is None else toml.write_text(workspace)
    assert firnprojects.check(CTX, steps=["validate"], **PINS) == 3
    assert "E529" in capfd.readouterr().err


@pytest.fixture
def library_image():
    """The pinned firn with a library in it that is wrong in two places and not the product's (si#1450)."""
    name = f"simplon-e2e-library:{uuid.uuid4().hex[:12]}"
    dockerfile = (f"FROM {FIRN_IMAGE}\nUSER 0\nRUN mkdir -p /opt/lib/model && "
                  "printf 'name = \"lib\"\\nmodel = [\"model\"]\\ntemplates = [\"nothere\"]\\n' > /opt/lib/firn.toml && "
                  "printf 'package lib\\n\\nSecret typeOf firn.core.Class { range = THEIRS }\\n' > /opt/lib/model/l.firn\n")
    subprocess.run(["docker", "build", "-q", "-t", name, "-"], input=dockerfile, text=True, check=True, capture_output=True,
                   timeout=120)
    yield name
    subprocess.run(["docker", "rmi", "-f", name], capture_output=True, timeout=60)


def test_a_library_in_the_image_is_quoted_neither_in_the_output_nor_in_a_log(product, library_image, capfd):
    # arrange: a project of its own on the library, with an error of the product's beside the library's
    (product / "d/model").mkdir(parents=True)
    (product / "d/firn.toml").write_text('name = "d"\nmodel = ["model"]\ntemplates = []\n\n[dependencies]\nlib = { path = "/opt/lib" }\n')
    (product / "d/model/m.firn").write_text("package d\n\nOurs typeOf firn.core.Class { range = Nope }\n")
    (product / "firn-workspace.toml").write_text('projects = ["a", "b", "c", "d"]\n')
    capfd.readouterr()

    # act
    rc = firnprojects.check(CTX, steps=["validate"], image=library_image, network="none")

    # assert
    out, err = capfd.readouterr()
    log = (product / "d/build/firn/projects/validate.log").read_text()
    assert rc == 8
    for text in (out, log):
        assert "THEIRS" not in text and "Secret" not in text
        assert "cannot resolve 'Nope'" in text and "model/m.firn:3:" in text
    assert "not shown" in out + err
    assert "ok       a" in out
