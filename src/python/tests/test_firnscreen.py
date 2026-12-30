"""si#1418: what firn says about a library outside the product's root is counted, and its text is in no log.

The reports are firn's own shapes (measured on v0.30.0 and v0.32.0: a diagnostic's block, the places it is also about, the count at
the end, the JSON of `validate`, `gen` and `decorate`), with an invented library. SECRET stands wherever firn quotes one.
"""
import json

import pytest

from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import firngen, firnscreen

SECRET = "SECRET"
LIB = "../../opt/lib/src/a.firn"
OWN = "model/own.firn"


def _block(kind, code, *files):
    """One diagnostic as firn's text report writes it, about each of `files`."""
    return f"{kind}[{code}]: {_quote(files[0])} is wrong\n" + "".join(
        f"   --> {file}:7:3\n    |\n  7 |   x = {_quote(file)}\n    |   ^^^ {_quote(file)}\n    |\n" for file in files)


def _quote(file):
    return SECRET if file == LIB else "ours"


def _json(severity, code, file, related=()):
    return {"severity": severity, "code": code, "message": f"{_quote(file)} is wrong", "label": _quote(file),
            "primary": {"file": file, "line": 7, "column": 3},
            "related": [{"message": _quote(r), "span": {"file": r, "line": 9, "column": 1}} for r in related], "help": None}


COUNT = "2 output files: 0 differ, 0 missing, 0 superfluous, 0 with a broken region marker; 0 files not in canonical form\n"


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product whose firn project, in src/, builds on /opt/lib of the image."""
    (tmp_path / "src" / "model").mkdir(parents=True)
    (tmp_path / "src" / "model" / "own.firn").write_text("package own\n")
    (tmp_path / "src" / "firn.toml").write_text('name = "own"\n[dependencies]\nlib = { path = "/opt/lib" }\n')
    monkeypatch.setattr(context, "_current", ProductContext("sample", tmp_path, tmp_path / "sample.yaml"))
    monkeypatch.setattr(firngen.toolchain, "invocation", lambda *a, **k: (("image", ["firn"]),))
    for name in ("CI", "GITHUB_ACTIONS", firnscreen.SHOW_ENV):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def _firn_says(monkeypatch, rc=0, out="", err=""):
    monkeypatch.setattr(firngen.docker, "run_container", lambda *a, **k: Result(rc=rc, out=out, err=err))


class _Typer:
    command_path = "x"


TASKS = {"gen": firngen.generate, "validate": firngen.validate, "verify": firngen.verify, "fmt": firngen.format_check,
         "fmt write": firngen.format_write, "regions": firngen.regions_move}
REPORTS = {
    "a warning": _block("warning", "W030", LIB),
    "an error": _block("error", "E200", LIB),
    "an error of ours that is also about it": _block("error", "E004", OWN, LIB),
    "an error of it that is also about ours": _block("error", "E001", LIB, OWN),
    "a message over two lines": f"error[E200]: a\n{SECRET}\n   --> {LIB}:1:1\n",
    "a project that does not load": f"E107: {LIB}:9:20: {SECRET}\n",
    "a stack trace": f"Exception in thread main: {SECRET}\n\tat x.y({SECRET})\n",
    "a usage text": f"Unknown option {SECRET}\n",
    "half a report": f'[{{"severity": "ERROR", "message": "{SECRET}',
    "a list": json.dumps([_json("WARNING", "W030", LIB), _json("ERROR", "E200", LIB, [OWN]), _json("ERROR", "E004", OWN, [LIB])]),
    "a diagnostic without a place": json.dumps([{"severity": "ERROR", "code": "E1", "message": SECRET}]),
    "gen's report": json.dumps({"diagnostics": [_json("WARNING", "W030", LIB)], "files": {"written": []},
                                "warnings": [{"sentence": f"W102: {SECRET}", "where": f"{LIB}:4:14"}]}),
    "an io error": json.dumps({"ioError": {"message": f"E107: {LIB}:1:1: {SECRET}"}}),
    "a decorate refusal": json.dumps({"error": {"code": "E9", "message": SECRET, "label": SECRET, "unsettled": [
        {"file": LIB, "line": 1, "column": 1, "relation": SECRET}]}}),
    "a key nobody knows": json.dumps({"diagnostics": [], "trace": SECRET}),
    "text that is JSON": json.dumps(SECRET),
}


@pytest.mark.parametrize("stream", ["out", "err"])
@pytest.mark.parametrize("rc", [0, 1, 2, 70])
@pytest.mark.parametrize("report", REPORTS)
@pytest.mark.parametrize("task", TASKS)
def test_no_task_prints_what_firn_quotes_from_a_library_outside(product, monkeypatch, capfd, task, report, rc, stream):
    # arrange
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv(firnscreen.SHOW_ENV, firnscreen.SHOW)      # and the switch does not help there
    _firn_says(monkeypatch, rc, **{stream: REPORTS[report]})

    # act
    TASKS[task](_Typer(), image="i", cwd="src")

    # assert
    said = "".join(capfd.readouterr())
    assert SECRET not in said
    assert "not shown" in said


@pytest.mark.parametrize("report", REPORTS)
@pytest.mark.parametrize("rc", [0, 1])
def test_decorate_prints_no_quote_either(product, monkeypatch, capfd, report, rc):
    (product / "src" / firngen.BINARY).parent.mkdir(parents=True)
    (product / "src" / firngen.BINARY).write_text("")
    _firn_says(monkeypatch, rc, out=REPORTS[report])
    firngen.decorate(_Typer(), image="i", cwd="src")
    assert SECRET not in "".join(capfd.readouterr())


def test_warnings_are_counted_and_the_count_of_files_stays(product, monkeypatch, capfd):
    # arrange
    _firn_says(monkeypatch, out=REPORTS["a warning"] * 3 + _block("warning", "W030", OWN), err=COUNT)

    # act
    rc = firngen.verify(_Typer(), image="i", cwd="src", expect_output=True)

    # assert: our own warning is there whole
    out, err = capfd.readouterr()
    assert rc == 0
    assert "3 warnings in dependencies outside this product, not shown" in out + err
    assert _block("warning", "W030", OWN) in out
    assert COUNT in err


@pytest.mark.parametrize("out", [json.dumps([_json("ERROR", "E200", OWN, [OWN])]), _block("error", "E200", OWN, OWN)])
def test_nothing_held_back_is_nothing_said(product, monkeypatch, capfd, out):
    _firn_says(monkeypatch, 1, out=out)
    firngen.validate(_Typer(), image="i", cwd="src")
    said = capfd.readouterr()
    assert said.out.strip() == out.strip()
    assert "not shown" not in said.err


def test_an_error_there_keeps_its_code_and_our_place(product, monkeypatch, capfd):
    _firn_says(monkeypatch, 1, out=REPORTS["an error of it that is also about ours"])
    assert firngen.verify(_Typer(), image="i", cwd="src") == 1
    assert f"error[E001]: {firnscreen.WITHHELD}\n  --> {OWN}:7:3\n" in capfd.readouterr().out


def test_an_error_in_a_json_report_keeps_its_code_and_our_place(product, monkeypatch, capfd):
    report = {"diagnostics": [_json("ERROR", "E001", LIB, [OWN])], "files": {}}
    _firn_says(monkeypatch, 1, out=json.dumps(report))
    assert firngen.generate(_Typer(), image="i", cwd="src") == 1
    assert f"firn E001: {firnscreen.WITHHELD}; it is also about {OWN}:9:1" in capfd.readouterr().err


@pytest.mark.parametrize("code", ["W300", "W301"])
def test_a_warning_the_kernel_rules_on_is_still_red(product, monkeypatch, code):
    _firn_says(monkeypatch, out=json.dumps({"diagnostics": [_json("WARNING", code, LIB)], "files": {"written": [OWN]}}))
    assert firngen.generate(_Typer(), image="i", cwd="src") == firngen.KEPT_RC


def test_a_templates_entry_that_names_nothing_is_still_red(product, monkeypatch, capfd):
    warning = {"sentence": f"W105: {SECRET}", "where": f"{LIB}:4:1"}
    _firn_says(monkeypatch, out=json.dumps({"diagnostics": [], "files": {"written": [OWN]}, "warnings": [warning]}))
    assert firngen.generate(_Typer(), image="i", cwd="src") == 1
    assert SECRET not in "".join(capfd.readouterr())


def test_dockers_own_words_are_shown(product, monkeypatch, capfd):
    _firn_says(monkeypatch, 125, err="docker: denied\n")
    firngen.verify(_Typer(), image="i", cwd="src")
    assert "docker: denied" in capfd.readouterr().err


def test_a_persons_own_machine_can_show_it_all(product, monkeypatch, capfd):
    monkeypatch.setenv(firnscreen.SHOW_ENV, firnscreen.SHOW)
    _firn_says(monkeypatch, out=REPORTS["a warning"])
    firngen.verify(_Typer(), image="i", cwd="src")
    assert SECRET in capfd.readouterr().out


@pytest.mark.parametrize("report", ["a stack trace", "a usage text", "half a report", "a key nobody knows"])
def test_a_project_without_such_a_library_still_shows_what_firn_printed(product, monkeypatch, capfd, report):
    (product / "src" / "firn.toml").write_text('name = "own"\n[dependencies]\nnear = { path = "../near" }\n')
    _firn_says(monkeypatch, 1, out=REPORTS[report])
    firngen.validate(_Typer(), image="i", cwd="src")
    said = capfd.readouterr()
    assert REPORTS[report].strip() in said.out
    assert "not shown" not in said.out + said.err


def test_a_warning_of_gens_report_without_a_place_is_shown_where_no_library_is_outside(product, monkeypatch, capfd):
    (product / "src" / "firn.toml").write_text('name = "own"\n')
    report = {"diagnostics": [], "files": {"written": []}, "run": {"templates": 0}, "warnings": [{"sentence": "W101: ours", "where": ""}]}
    _firn_says(monkeypatch, out=json.dumps(report))
    firngen.generate(_Typer(), image="i", cwd="src")
    said = "".join(capfd.readouterr())
    assert "W101: ours" in said and "not shown" not in said


def test_a_firn_without_the_regions_command_is_still_named_as_that(product, monkeypatch, capfd):
    _firn_says(monkeypatch, 2, err="Unmatched arguments from index 0: 'regions', 'move'\n")
    assert firngen.regions_move(_Typer(), image="i", cwd="src", pairs=["a.py=b.py"]) == 2
    assert firngen._NO_REGIONS in "".join(capfd.readouterr())


def test_what_the_client_said_before_the_daemon_went_away_is_screened_too(product, monkeypatch, capfd):
    monkeypatch.setattr(firngen.toolchain, "invocation", lambda *a, **k: (["docker", "run", "i"], "c"))
    monkeypatch.setattr(firngen.docker, "run", lambda *a, **k: Result(rc=1, out="", err=REPORTS["a stack trace"]))
    monkeypatch.setattr(firngen.docker, "_daemon_reachable", lambda: False)
    with pytest.raises(SystemExit):
        firngen.validate(_Typer(), image="i", cwd="src")
    assert SECRET not in "".join(capfd.readouterr())


@pytest.mark.parametrize("ci", [True, False])
def test_what_is_held_back_says_how_to_see_it(product, monkeypatch, capfd, ci):
    if ci:
        monkeypatch.setenv("CI", "true")
    _firn_says(monkeypatch, 1, out=REPORTS["an error"])
    firngen.validate(_Typer(), image="i", cwd="src")
    assert "on your own machine DELIVERY_FIRN_DEPENDENCIES=show shows" in "".join(capfd.readouterr())


@pytest.mark.parametrize("toml, outside", [
    (None, False), ('name = "a"', False), ('[dependencies]\na = { path = "../near" }', False),
    ('[dependencies]\na = { path = "../far" }', True), ('[dependencies]\na = { path = "../../x" }', True),
    ('[dependencies]\na = "1.0"', True), ("[dependencies", True)])
def test_a_library_outside_is_found_at_any_depth_and_doubt_counts_as_one(tmp_path, toml, outside):
    for name, text in {"src": toml, "near": '[dependencies]\nb = { path = "../src" }', "far": '[dependencies]\nb = { path = "/opt/x" }'}.items():
        (tmp_path / name).mkdir()
        if text is not None:
            (tmp_path / name / "firn.toml").write_text(text)
    assert firnscreen.builds_on_outside(tmp_path, "src") is outside
