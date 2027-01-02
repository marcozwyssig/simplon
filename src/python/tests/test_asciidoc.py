"""`test:asciidoc` (si#1440): which files are documents and which verdict each outcome gets. Asciidoctor is a stand-in here,
saying what 2.0.26 was measured to say; `test_asciidoc_e2e.py` runs the real one."""
import json
from pathlib import Path

import pytest

from simplon.kernel.run import Result
from simplon.manifest import context as context_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import asciidoc



class _Ctx:
    command_path = "test asciidoc"


@pytest.fixture
def product(tmp_path: Path, monkeypatch) -> Path:
    (tmp_path / "sample.yaml").write_text("product: sample\nwords: 2\n")
    monkeypatch.setattr(context_mod, "_current", ProductContext("sample", tmp_path, tmp_path / "sample.yaml"))
    for name in ("docs/a.adoc", "docs/part.adoc", ".hidden/h.adoc", "build/out.adoc"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("= T\n\nsee <<x>>\n")
    return tmp_path


def document(name: str, *messages: dict, includes: tuple[str, ...] = (), stopped: str | None = None) -> dict:
    return {"document": name, "messages": list(messages), "includes": [f"/workspace/{each}" for each in includes], "whole": [f"/workspace/{each}" for each in includes],
            "stopped": stopped}


def report(*documents: dict, renders: bool = True) -> str:
    return json.dumps({"version": "2.0.26", "renders": renders, "documents": list(documents)})


@pytest.fixture
def answers(monkeypatch):
    """What the container answers; the arguments it was asked with are kept."""
    asked: list = []

    def set_to(result: Result):
        def run(argv, name, **_):
            handed = context_mod.current().root / Path(argv[-1]).relative_to("/workspace")
            asked.append((argv, json.loads(handed.read_text())))
            return result
        monkeypatch.setattr(asciidoc.docker, "run_container", run)
        return asked
    return set_to


def check(**given) -> int:
    return asciidoc.check(_Ctx(), **given)


def test_the_documents_are_looked_for_outside_hidden_directories_and_the_output_root(product, answers):
    asked = answers(Result(0, report(document("docs/a.adoc", includes=("docs/part.adoc",)), document("docs/part.adoc")), ""))

    assert check() == 0

    argv, handed = asked[0]
    assert handed["documents"] == ["docs/a.adoc", "docs/part.adoc"]
    assert argv[argv.index("--network") + 1] == "none"
    assert f"{product}:/workspace:ro" in argv and "--read-only" in argv
    assert not list((product / "build").glob("asciidoc*"))


def test_without_documents_of_its_own_the_check_takes_the_ones_the_manifest_names(product, answers):
    (product / "sample.yaml").write_text("product: sample\nwords: 2\ndocuments: {source: docs, files: {a.adoc: {}}}\n")
    asked = answers(Result(0, report(document("docs/a.adoc")), ""))

    assert check() == 0

    assert asked[0][1]["documents"] == ["docs/a.adoc"] and asciidoc.IMAGE in asked[0][0]


def test_a_section_that_cannot_be_read_is_red_and_no_container_starts(product, answers, capfd):
    (product / "sample.yaml").write_text("product: sample\nwords: 2\ndocuments: {files: {}}\n")
    asked = answers(Result(0, report(), ""))

    assert check() == 1

    assert asked == [] and "`documents:` names no document" in capfd.readouterr().err


@pytest.mark.parametrize("documents, says", [
    (["gone/**/*.adoc"], "no document found for gone/**/*.adoc"),
    (["docs/a.adoc", "docs/gone.adoc"], "no document found for docs/gone.adoc"),
    (["../else.adoc"], "no path or pattern below the product root"),
    (["/etc/*.adoc"], "no path or pattern below the product root")])
def test_an_entry_that_names_no_document_is_red_and_no_container_starts(product, answers, capfd, documents, says):
    asked = answers(Result(0, report(), ""))

    assert check(documents=documents) == 1

    assert asked == [] and says in capfd.readouterr().err


@pytest.mark.parametrize("given, says", [({"level": "debug"}, "`level: debug` is none of"), ({"timeout": 0}, "is no limit"),
                                         ({"attributes": ["=x"]}, "names no attribute")])
def test_a_value_that_gives_no_verdict_is_refused(product, answers, capfd, given, says):
    asked = answers(Result(0, report(), ""))

    assert check(**given) == 1

    assert asked == [] and says in capfd.readouterr().err


@pytest.mark.parametrize("result, says", [
    (Result(124, "", "", timed_out=True), "did not finish within"),
    (Result(127, "", "no ruby"), "did not start Ruby"),
    (Result(125, "", "docker: Error response from daemon: invalid mount"), "docker did not start the container"),
    (Result(125, "", "Unable to find image 'x/y:1' locally\ndocker: Error response from daemon: no such host"), "could not be fetched"),
    (Result(1, "", "SECRET"), "without a report"),
    (Result(0, "SECRET", ""), "without a report"),
    (Result(0, '{"fault": "the image holds no Asciidoctor for Ruby"}', ""), "holds no Asciidoctor")])
def test_a_run_without_a_report_has_no_verdict_and_quotes_nothing(product, answers, capfd, result, says):
    answers(result)

    assert check() == 1

    got = capfd.readouterr()
    assert says in got.err and "SECRET" not in got.out + got.err


@pytest.mark.parametrize("key", ["attributes", "documents"])
@pytest.mark.parametrize("value", [{"d": "q"}, [5], "docs/a.adoc", [["a"]], 5, True])
def test_what_is_no_list_of_texts_is_refused_with_the_form(product, answers, capfd, key, value):
    asked = answers(Result(0, report(document("docs/a.adoc")), ""))

    assert check(**{key: value}) == 1

    err = capfd.readouterr().err
    assert asked == [] and f"`{key}:` is a list of texts" in err and f"{key}: [" in err


def test_two_runs_on_one_tree_with_one_pid_do_not_share_the_list(product, monkeypatch):
    # on the container route each run has a container of its own, where the pids start again
    monkeypatch.setattr("os.getpid", lambda: 7)
    names = []

    def run(argv, name, **_):
        names.append((argv[-1], name))
        if len(names) == 1:
            assert check(documents=["docs/part.adoc"]) == 0
        handed = json.loads((product / Path(argv[-1]).relative_to("/workspace")).read_text())["documents"]
        return Result(0, report(*map(document, handed)), "")

    monkeypatch.setattr(asciidoc.docker, "run_container", run)
    assert check(documents=["docs/a.adoc"]) == 0
    assert len({path for path, _ in names}) == len({name for _, name in names}) == 2
    assert not list((product / "build").glob("asciidoc*"))


def test_nothing_is_quoted_when_the_daemon_goes_away_either(product, monkeypatch, capfd):
    monkeypatch.setattr(asciidoc.docker, "run", lambda *a, **k: Result(1, "", "SECRET"))
    monkeypatch.setattr(asciidoc.docker, "_daemon_reachable", lambda: False)
    with pytest.raises(SystemExit):
        check()
    assert "SECRET" not in "".join(capfd.readouterr())


def test_a_document_asciidoctor_stopped_at_is_red(product, answers, capfd):
    answers(Result(0, report(document("docs/a.adoc", stopped="NoMethodError")), ""))

    assert check() == 1
    assert "docs/a.adoc: error: Asciidoctor stopped with NoMethodError" in capfd.readouterr().err


def test_a_diagram_is_no_verdict_when_the_image_cannot_render_one(product, answers, capfd):
    style = {"severity": 0, "text": "unknown style for listing block: d2", "file": "/workspace/docs/a.adoc", "line": 4}
    answers(Result(0, report(document("docs/a.adoc", style), renders=False), ""))

    assert check() == 1
    assert "holds no asciidoctor-diagram" in capfd.readouterr().err
    assert check(diagrams=False) == 0


def test_an_include_marked_optional_is_shown_and_not_red(product, answers, capfd):
    gone = {"severity": 1, "text": "optional include dropped because include file not found: /workspace/docs/x.adoc",
            "file": "/workspace/docs/a.adoc", "line": 3}
    answers(Result(0, report(document("docs/a.adoc", gone)), ""))

    assert check() == 0
    assert "docs/a.adoc:3: info: optional include dropped because include file not found: docs/x.adoc" in capfd.readouterr().err


def test_documents_that_only_include_each_other_are_not_left_out():
    assert asciidoc.entries({"a": {"b"}, "b": {"a"}, "c": set(), "d": {"c"}, "e": {"e"}}) == ["a", "d", "e"]
