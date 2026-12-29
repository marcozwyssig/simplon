"""si#692: `test:model-projects` and `build:model-projects` against the real pinned firn: every project gets its verdict, a
red one is not hidden behind green ones, and no project is not green."""
from __future__ import annotations

import types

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
