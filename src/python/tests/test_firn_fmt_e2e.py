"""si#1317: `support:firn-fmt` and `test:model-format` against the real firn, over a project with a path dependency.

Holds what the task's reading of firn rests on: the fix and the check cover the same files, those of the
dependency included; firn formats the other files beside one it cannot parse; comments stay. firn
replaces a file it writes, so the file belongs to whoever ran the task, whoever owned it before.
"""
import os
from pathlib import Path

import pytest

from conftest import docker_is_usable
from firnrun import FIRN_IMAGE
from simplon.manifest import context as context_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import firngen

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

LIB = """package lib

// what a thing is
Base typeOf firn.core.Class extends firn.core.NamedResource {
      allowRoot = true
}
"""
APP = """package app

// copy this one
thing typeOf lib.Base {   // trailing
}
/* a block */
other typeOf lib.Base {
      // inner
}
"""


class _Check:
    command_path = "test model-format"


class _Fmt:
    command_path = "support firn fmt"


PINS = {"image": FIRN_IMAGE, "cwd": "app", "network": "none"}


@pytest.fixture
def product(tmp_path: Path, monkeypatch) -> Path:
    for name, text, dependencies in (("lib", LIB, ""), ("app", APP, '[dependencies]\nlib = { path = "../lib" }\n')):
        (tmp_path / name / "model").mkdir(parents=True)
        (tmp_path / name / "firn.toml").write_text(f'name = "{name}"\nmodel = ["model"]\ntemplates = []\n{dependencies}')
        (tmp_path / name / "model" / f"{name}.firn").write_text(text)
    (tmp_path / "sample.yaml").write_text("product: sample\nwords: 2\n")
    monkeypatch.setattr(context_mod, "_current", ProductContext("sample", tmp_path, tmp_path / "sample.yaml"))
    return tmp_path


@needs_docker
def test_the_fix_makes_the_check_green_and_a_second_run_changes_nothing(product, capsys):
    # arrange
    app, lib = product / "app" / "model" / "app.firn", product / "lib" / "model" / "lib.firn"

    # act
    before = firngen.format_check(_Check(), **PINS)
    listed = capsys.readouterr().out
    untouched = (app.read_text(), lib.read_text())
    wrote = firngen.format_write(_Fmt(), **PINS)
    said = capsys.readouterr().out
    formatted = (app.read_text(), lib.read_text())
    after = firngen.format_check(_Check(), **PINS)
    capsys.readouterr()
    again = firngen.format_write(_Fmt(), **PINS)
    said_again = capsys.readouterr().out

    # assert: the check and the fix name the same files, the dependency's with them
    assert (before, wrote, after, again) == (1, 0, 0, 0)
    assert untouched == (APP, LIB) and formatted[0] != APP and formatted[1] != LIB
    assert listed.split() == ["model/app.firn", "../lib/model/lib.firn"]
    assert "changed 2 file(s):\n  model/app.firn\n  ../lib/model/lib.firn\n" in said
    assert "nothing to format" in said_again and (app.read_text(), lib.read_text()) == formatted
    # assert: comments stay, and the files are owned by whoever ran it
    assert all(c in formatted[0] for c in ("// copy this one", "// trailing", "/* a block */", "// inner"))
    assert "// what a thing is" in formatted[1]
    assert {p.stat().st_uid for p in (app, lib)} == {os.getuid()}


@needs_docker
def test_a_file_that_does_not_parse_is_red_named_and_left_alone(product, capsys):
    # arrange
    bad = product / "app" / "model" / "bad.firn"
    bad.write_text("package app\n\nbroken typeOf {{{\n")

    # act
    rc = firngen.format_write(_Fmt(), **PINS)
    got = capsys.readouterr()
    checked = firngen.format_check(_Check(), **PINS)

    # assert: the others are written, so what the check still says is the model error and not the format
    assert rc == 1 and "model/bad.firn:3:" in got.err and "firn exited 1" in got.err
    assert bad.read_text() == "package app\n\nbroken typeOf {{{\n"
    assert "changed 2 file(s)" in got.out and "bad.firn" not in got.out
    err = capsys.readouterr().err
    assert checked == 1 and "MODEL_ERROR" in err and "not formatted" not in err
