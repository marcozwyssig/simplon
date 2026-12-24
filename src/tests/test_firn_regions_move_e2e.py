"""si#1351: `support:firn-regions-move` against the real firn: what it moves, what it refuses, and that a refusal
writes nothing.

THE IMAGE IS NAMED HERE, not simplon's pin: `firn regions move` is firn v0.29.0's, and simplon's gates run an older one,
which is what the too-old case runs.
"""
from pathlib import Path

import pytest

import scaffolds
from conftest import docker_is_usable
from firnrun import FIRN_IMAGE, firn_result, said
from simplon.manifest import context as context_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import firngen, m2library

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")

IMAGE = "ghcr.io/marcozwyssig/firn:v0.29.0"
#: The newest firn without the command.
BEFORE = "ghcr.io/marcozwyssig/firn:v0.28.1"
MODEL = """package app

Base typeOf firn.core.Class extends firn.core.NamedResource {
  allowRoot = true
}

one typeOf app.Base {}

two typeOf app.Base {}
"""
TEMPLATE = """template T {

  for b : `app.Base` {
    file "${b.name}.py" language python {
      |# ${b.name}
      protected "imports" {
        |# default imports
      }
      protected "body" {
        |# default body
      }
    }
  }
}
"""
TOML = 'name = "app"\nmodel = ["model"]\ntemplates = ["templates"]\n\n[target.out]\npath = "out"\ntemplates = ["T"]\n'
PINS = {"image": IMAGE, "cwd": "app", "network": "none"}
ONE, BOTH = ["out/one.py=out/uno.py"], ["out/one.py=out/uno.py", "out/two.py=out/dos.py"]


class _Move:
    command_path = "support firn regions-move"


class _Other:
    command_path = "build model"


def _product(root: Path, monkeypatch, extra: str = "") -> None:
    (root / "sample.yaml").write_text("product: sample\n" + extra)
    monkeypatch.setattr(context_mod, "_current", ProductContext("sample", root, root / "sample.yaml"))


def _gen(app: Path, *flags: str) -> None:
    made = firn_result(app.parent, "gen", *flags, cwd="app", image=IMAGE)
    assert made.rc == 0, said(made)


def _sub(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


@pytest.fixture
def project(tmp_path: Path, monkeypatch) -> Path:
    """A generated project whose two files each hold hand-written lines."""
    app = tmp_path / "app"
    for name, text in (("firn.toml", TOML), ("model/app.firn", MODEL), ("templates/t.firnt", TEMPLATE)):
        (app / name).parent.mkdir(parents=True, exist_ok=True)
        (app / name).write_text(text)
    _gen(app)
    for name in ("one", "two"):
        _sub(app / "out" / f"{name}.py", "# default imports", f"import {name}_helper")
        _sub(app / "out" / f"{name}.py", "# default body", f"{name.upper()} = 1")
    _product(tmp_path, monkeypatch)
    return app


def _rename(app: Path, *names: tuple[str, str]) -> None:
    for old, new in names or (("one", "uno"),):
        _sub(app / "model" / "app.firn", f"{old} typeOf", f"{new} typeOf")
    _gen(app)


def _tree(app: Path) -> dict[str, bytes]:
    return {str(p.relative_to(app)): p.read_bytes() for p in sorted(app.rglob("*")) if p.is_file()}


def test_a_rename_is_carried_over_and_gen_and_verify_are_clean_after_it(project, capsys):
    # arrange
    _rename(project)
    red = (firngen.generate(_Other(), **PINS), firngen.verify(_Other(), **PINS))
    capsys.readouterr()

    # act
    rc = firngen.regions_move(_Move(), **PINS, pairs=ONE)

    # assert
    out = capsys.readouterr().out
    assert red == (4, 4) and rc == 0
    assert "moved 2 region(s) from out/one.py to out/uno.py (imports, body) and deleted out/one.py" in out
    assert "would move" not in out and "nothing to move" not in out
    new = (project / "out" / "uno.py").read_text()
    assert "import one_helper" in new and "ONE = 1" in new and "default" not in new
    assert not (project / "out" / "one.py").exists()
    assert firngen.generate(_Other(), **PINS) == 0
    assert "W30" not in capsys.readouterr().err
    assert firngen.verify(_Other(), **PINS) == 0


def test_check_is_red_lists_every_move_and_writes_nothing(project, capsys):
    # arrange
    _rename(project, ("one", "uno"), ("two", "dos"))
    before = _tree(project)

    # act
    rc = firngen.regions_move(_Move(), **PINS, pairs=BOTH, check=True)

    # assert
    got = capsys.readouterr()
    assert rc == firngen.KEPT_RC
    assert "would move 2 region(s) from out/one.py to out/uno.py" in got.out
    assert "would move 2 region(s) from out/two.py to out/dos.py" in got.out
    assert "simplon's verdict" in got.err and "firn exited" not in got.err and "moved" not in got.out
    assert _tree(project) == before


def test_two_pairs_are_moved_in_one_run(project, capsys):
    _rename(project, ("one", "uno"), ("two", "dos"))

    assert firngen.regions_move(_Move(), **PINS, pairs=BOTH) == 0

    assert capsys.readouterr().out.count("moved 2 region(s)") == 2
    assert "ONE = 1" in (project / "out" / "uno.py").read_text()
    assert "TWO = 1" in (project / "out" / "dos.py").read_text()
    assert firngen.verify(_Other(), **PINS) == 0


def _no_counterpart(app: Path) -> None:
    _sub(app / "templates" / "t.firnt", 'protected "body"', 'protected "corpus"')
    _sub(app / "out" / "two.py", "TWO = 1\n", "")          # emptied: firn drops it, and appends no W300 of its own
    _rename(app)


def _written_already(app: Path) -> None:
    _rename(app)
    _sub(app / "out" / "uno.py", "# default body", "UNO = 2")


def _edited_outside(app: Path) -> None:
    _sub(app / "out" / "one.py", "# one\n", "# one, edited\n")
    _rename(app)


def _not_generated(app: Path) -> None:
    _sub(app / "model" / "app.firn", "one typeOf", "uno typeOf")


@pytest.mark.parametrize("drift,pairs,rc,code,named", [
    (_no_counterpart, ONE, 4, "E191", "out/one.py:5:1"),
    (_written_already, ONE, 4, "E192", "out/uno.py:5:1"),
    (_rename, ["model/app.firn=out/uno.py"], 2, "E536", "model/app.firn"),
    (_rename, ["out/two.py=out/uno.py"], 3, "E537", "out/two.py"),
    (_edited_outside, ONE, 3, "E537", "out/one.py"),
    (_rename, ["out/one.py=out/none.py"], 3, "E538", "out/none.py"),
    (_not_generated, ONE, 3, "E538", "out/uno.py"),
])
@pytest.mark.parametrize("check", [False, True])
def test_each_refusal_is_red_with_its_code_and_file_and_changes_nothing(project, capsys, drift, pairs, rc, code,
                                                                        named, check):
    # arrange
    drift(project)
    before = _tree(project)

    # act
    got_rc = firngen.regions_move(_Move(), **PINS, pairs=pairs, check=check)

    # assert
    got = capsys.readouterr()
    assert got_rc == rc
    assert code in got.err and named in got.err and f"firn exited {rc}, REFUSED" in got.err
    assert "move" not in got.out
    assert _tree(project) == before


def test_one_refused_pair_stops_the_others_before_anything_is_written(project, capsys):
    # arrange: the first pair is fine, the second is refused
    _rename(project, ("one", "uno"), ("two", "dos"))
    _sub(project / "out" / "dos.py", "# default body", "DOS = 2")
    before = _tree(project)

    # act
    rc = firngen.regions_move(_Move(), **PINS, pairs=BOTH)

    # assert
    got = capsys.readouterr()
    assert rc == 4 and "E192" in got.err and "nothing was moved" in got.err and "moved" not in got.out
    assert _tree(project) == before


def test_without_pairs_nothing_kept_is_nothing_to_move(project, capsys):
    before = _tree(project)

    assert firngen.regions_move(_Move(), **PINS) == 0

    got = capsys.readouterr()
    assert "nothing to move" in got.out and "moved" not in got.out
    assert _tree(project) == before


def test_without_pairs_a_file_firn_will_delete_itself_is_nothing_to_move(project, capsys):
    """Its regions hold the defaults, so `firn gen` deletes it: there is no hand-written line to carry."""
    for name in ("import two_helper", "TWO = 1"):
        _sub(project / "out" / "two.py", name, "# default " + ("imports" if "import" in name else "body"))
    _sub(project / "model" / "app.firn", "two typeOf app.Base {}\n", "")

    assert firngen.regions_move(_Move(), **PINS) == 0
    assert "nothing to move" in capsys.readouterr().out


def test_without_pairs_a_kept_file_is_red_and_named(project, capsys):
    # arrange
    _rename(project, ("one", "uno"), ("two", "dos"))
    before = _tree(project)

    # act
    rc = firngen.regions_move(_Move(), **PINS)

    # assert
    got = capsys.readouterr()
    assert rc == 4 and "nothing to move" not in got.out
    assert "'out/one.py'" in got.err and "'out/two.py'" in got.err and "--pairs <old>=<new>" in got.err
    assert _tree(project) == before


def test_the_command_a_product_places_takes_the_pairs_on_its_command_line(project):
    """As cleon-firn places it: the image pinned, the project, the pairs and `--check` typed."""
    # arrange
    root = project.parent
    (root / "sample.yaml").write_text(
        "product: sample\nsupport:\n  groups:\n    firn:\n      commands:\n"
        f"        regions-move: {{ task: \"support:firn-regions-move\", with: {{ image: \"{IMAGE}\", network: none }} }}\n")
    _rename(project, ("one", "uno"), ("two", "dos"))
    typed = ["--no-tui", "support", "firn", "regions-move", "--cwd", "app"]
    pairs = [word for pair in BOTH for word in ("--pairs", pair)]

    # act
    listed, dry, moved, again = (scaffolds.run(root, "sample", [*typed, *more])
                                 for more in ([], [*pairs, "--check"], pairs, []))

    # assert
    assert (listed.returncode, dry.returncode, moved.returncode, again.returncode) == (4, 4, 0, 0), dry.stderr
    assert "--pairs <old>=<new>" in listed.stderr
    assert dry.stdout.count("would move") == 2 and moved.stdout.count("moved 2 region(s)") == 2
    assert "nothing to move" in again.stdout


def test_a_rename_and_a_deletion_beside_a_new_resource_are_one_report(project):
    """Why the task derives no pair: firn says the same of both, so the pair would be a guess, and firn takes a wrong
    pair of two files at their defaults without a word."""
    # arrange
    import json
    model = project / "model" / "app.firn"
    clean = _tree(project)

    def reported(text: str) -> object:
        for name, data in clean.items():
            (project / name).write_bytes(data)
        model.write_text(text)
        report = json.loads(firn_result(project.parent, "gen", "--format=json", cwd="app", image=IMAGE).out)
        (project / "out" / "uno.py").unlink()
        return report["files"], report["diagnostics"]

    # act
    renamed = reported(MODEL.replace("one typeOf", "uno typeOf"))
    replaced = reported(MODEL.replace("one typeOf app.Base {}\n\n", "") + "\nuno typeOf app.Base {}\n")

    # assert
    assert renamed == replaced and renamed[0]["kept"] == ["out/one.py"]


@pytest.mark.parametrize("pairs", [ONE, None])
def test_a_broken_model_is_firns_model_error_and_never_nothing_to_move(project, capsys, pairs):
    _rename(project)
    model = project / "model" / "app.firn"
    model.write_text(model.read_text() + "broken typeOf {{{\n")

    assert firngen.regions_move(_Move(), **PINS, pairs=pairs) == 1

    got = capsys.readouterr()
    assert "E124: model/app.firn:" in got.err and "MODEL_ERROR" in got.err and "nothing to move" not in got.out


@pytest.mark.parametrize("image", [BEFORE, FIRN_IMAGE])
def test_a_firn_without_the_command_is_told_which_version_has_it(project, capsys, image):
    _rename(project)
    before = _tree(project)

    assert firngen.regions_move(_Move(), **{**PINS, "image": image}, pairs=ONE) == 2

    err = capsys.readouterr().err
    assert f"has no `regions move`; it is in firn {firngen.REGIONS_SINCE}" in err
    assert "did not understand" not in err and _tree(project) == before


def test_a_project_on_a_library_jar_is_moved_with_it_and_refused_without(tmp_path, project, monkeypatch, capsys):
    # arrange: the class the project uses comes from a jar
    lib = tmp_path / "lib"
    (lib / "model").mkdir(parents=True)
    (lib / "firn.toml").write_text('name = "lib"\nversion = "1.0.0"\nmodel = ["model"]\ntemplates = []\n')
    (lib / "model" / "lib.firn").write_text(MODEL.split("one typeOf")[0].replace("package app", "package lib"))
    staged = firn_result(tmp_path, "library", "--into", "payload", cwd="lib", image=IMAGE)
    assert staged.rc == 0, said(staged)
    m2library.pack(lib / "payload", tmp_path / "lib.jar")
    _product(tmp_path, monkeypatch, "artifacts:\n  base: { kind: file, path: lib.jar }\n")
    (project / "model" / "app.firn").write_text(
        "package app\n\none typeOf lib.Base {}\n\ntwo typeOf lib.Base {}\n")
    _sub(project / "templates" / "t.firnt", "app.Base", "lib.Base")
    _gen(project, "-cp", "/workspace/lib.jar")
    _sub(project / "model" / "app.firn", "one typeOf", "uno typeOf")
    _gen(project, "-cp", "/workspace/lib.jar")

    # act
    without = firngen.regions_move(_Move(), **PINS, pairs=ONE)
    still = (project / "out" / "one.py").is_file()
    given = firngen.regions_move(_Move(), **PINS, pairs=ONE, library="base")

    # assert
    assert (without, still, given) == (1, True, 0)
    assert "ONE = 1" in (project / "out" / "uno.py").read_text()
