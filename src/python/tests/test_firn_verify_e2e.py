"""si#1242: `test:model-verify` against the real pinned firn: green on a clean tree, red and named on each drift.

Each case drifts one committed tree one way, and holds firn's own code for it, since `VERIFY_CODES` names them.
"""
import shutil
from pathlib import Path

import pytest

from conftest import docker_is_usable
from firnrun import FIRN_IMAGE, firn_result, said
from simplon.manifest import context as context_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import firngen

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

MODEL = """package app

Base typeOf firn.core.Class extends firn.core.NamedResource {
  allowRoot = true
}

one typeOf Base {
}

two typeOf Base {
}
"""
TEMPLATE = """template T {

  for b : `app.Base` {
    file "${b.name}.md" language markdown {
      |${b.name}
    }
  }
}
"""
TOML = 'name = "app"\nmodel = ["model"]\ntemplates = ["templates"]\n\n[target.out]\npath = "out"\ntemplates = ["T"]\n'
PINS = {"image": FIRN_IMAGE, "cwd": "app", "network": "none"}


class _Verify:
    command_path = "test model-verify"


@pytest.fixture
def project(tmp_path: Path, monkeypatch) -> Path:
    """A formatted firn project with its output, as a product commits it: without firn's cache."""
    app = tmp_path / "app"
    for name, text in (("firn.toml", TOML), ("model/app.firn", MODEL), ("templates/t.firnt", TEMPLATE)):
        (app / name).parent.mkdir(parents=True, exist_ok=True)
        (app / name).write_text(text)
    for argv in (["fmt"], ["gen"]):
        made = firn_result(tmp_path, *argv, cwd="app")
        assert made.rc == 0, said(made)
    (tmp_path / "sample.yaml").write_text("product: sample\nwords: 2\n")
    monkeypatch.setattr(context_mod, "_current", ProductContext("sample", tmp_path, tmp_path / "sample.yaml"))
    return app


def _tree(app: Path) -> dict[str, bytes]:
    return {str(p.relative_to(app)): p.read_bytes() for p in sorted(app.rglob("*"))
            if p.is_file() and ".firn-cache" not in p.parts}


def test_a_clean_tree_is_green_and_says_how_much_it_compared(project, capsys):
    # act
    rc = firngen.verify(_Verify(), **PINS)

    # assert
    got = capsys.readouterr()
    assert rc == 0 and "firn exited" not in got.err
    assert "2 output files: 0 differ" in got.out + got.err


def test_a_project_declared_to_generate_is_green_with_its_output(project, capsys):
    """si#1375: the kernel reads the count line the pinned firn really writes."""
    assert firngen.verify(_Verify(), **PINS, expect_output=True) == 0
    assert "simplon's verdict" not in capsys.readouterr().err


def _lose_the_target(app: Path) -> None:
    (app / "firn.toml").write_text(TOML.partition("\n[target.out]")[0])


def _match_nothing(app: Path) -> None:
    shutil.rmtree(app / "out")
    model = app / "model" / "app.firn"
    model.write_text(model.read_text().partition("\none typeOf")[0])


@pytest.mark.parametrize("lose,warned", [(_lose_the_target, False), (_match_nothing, True)])
def test_a_project_that_lost_its_output_is_red_only_when_it_is_declared_to_generate(project, capsys, lose, warned):
    """si#1375: firn exits 0 for both, and names only the second (W302). The first still has its files committed."""
    # arrange
    lose(project)

    # act
    undeclared = firngen.verify(_Verify(), **PINS)
    before = capsys.readouterr()
    declared = firngen.verify(_Verify(), **PINS, expect_output=True)
    after = capsys.readouterr()

    # assert: firn's own words are the same in both runs; the verdict is added
    assert (undeclared, declared) == (0, 1)
    assert before.err == ("0 output files: 0 differ, 0 missing, 0 superfluous, 0 with a broken region marker; "
                          "0 files not in canonical form\n")
    assert ("W302" in before.out) is warned
    assert after.out == before.out and after.err.startswith(before.err)
    assert "compared 0 output files" in after.err and "simplon's verdict" in after.err


def _edit_output(app: Path) -> None:
    out = app / "out" / "one.md"
    out.write_text(out.read_text().replace("one", "uno", 1))


def _change_model(app: Path) -> None:
    template = app / "templates" / "t.firnt"
    template.write_text(template.read_text().replace("|${b.name}", "|is ${b.name}"))


def _delete_output(app: Path) -> None:
    (app / "out" / "one.md").unlink()


def _rename_resource(app: Path) -> None:
    model = app / "model" / "app.firn"
    model.write_text(model.read_text().replace("one typeOf", "uno typeOf"))


def _unformat(app: Path) -> None:
    model = app / "model" / "app.firn"
    model.write_text(model.read_text().replace("  allowRoot", "      allowRoot"))


@pytest.mark.parametrize("drift,codes", [(_edit_output, {"E185"}), (_change_model, {"E185"}),
                                         (_delete_output, {"E186"}), (_rename_resource, {"E186", "E187"}),
                                         (_unformat, {"E188"})])
def test_each_drift_is_red_named_and_left_as_it_is(project, capsys, drift, codes):
    # arrange
    drift(project)
    before = _tree(project)

    # act
    rc = firngen.verify(_Verify(), **PINS)

    # assert: firn's rc, firn's codes and no other, and the kernel's word for them, which is not `gen`'s
    got = capsys.readouterr()
    assert rc == 4
    assert {f"E{n}" for n in range(185, 189) if f"error[E{n}]" in got.out} == codes
    assert "firn exited 4, DRIFT" in got.err and "OUTPUT_NOT_CURRENT" not in got.err
    assert _tree(project) == before


def test_a_broken_model_is_firns_model_error(project, capsys):
    (project / "model" / "app.firn").write_text(MODEL + "broken typeOf {{{\n")

    assert firngen.verify(_Verify(), **PINS) == 1
    assert "firn exited 1, MODEL_ERROR" in capsys.readouterr().err
