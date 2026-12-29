"""`test:plantuml` (si#1328): what is cut out of the files, and which verdict each outcome gets. PlantUML itself is a
stand-in here, saying what plantuml/plantuml 1.2026.10 was measured to say; `test_plantuml_e2e.py` runs the real one."""
from pathlib import Path

import pytest

from simplon.kernel.run import Result
from simplon.manifest import context as context_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import plantuml

IMAGE = "plantuml/plantuml:1.2026.10"
GOOD = "@startuml\nA -> B\n@enduml\n"


class _Ctx:
    command_path = "test plantuml"


def adoc(tmp_path: Path, text: str) -> list[plantuml.Cut]:
    path = tmp_path / "doc.adoc"
    path.write_text(text)
    return list(plantuml.cut_adoc(path, tmp_path))


def said(cut: list[plantuml.Cut]) -> list[tuple[str, int]]:
    return [(type(each).__name__, each.number) for each in cut]


# --- cutting ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("head", [
    "[plantuml]", "[plantuml, name, svg]", '["plantuml","name"]', "[plantuml#id.role%step,format=svg]", "a|[plantuml]",
    "[plantuml]\n.A title", "[plantuml]\n// a comment\n[.role]\n"])
@pytest.mark.parametrize("delimiter", ["----", "....", "......", "--"])
def test_a_block_is_cut_whatever_its_attributes_and_its_delimiter(tmp_path, head, delimiter):
    cut = adoc(tmp_path, f"= Doc\n\n{head}\n{delimiter}\nA -> B\n{delimiter}\nafter\n")

    assert said(cut) == [("Diagram", 3)]
    assert [line.text for line in cut[0].lines] == ["@startuml", "A -> B", "@enduml"]


def test_a_block_that_brings_its_own_start_line_loses_only_the_name(tmp_path):
    cut = adoc(tmp_path, "[plantuml]\n----\n\n@startuml Level_2: Platform <X> (W)\nA -> B\n@enduml\n----\n")

    assert [(line.text, line.number) for line in cut[0].lines] == [("@startuml", 4), ("A -> B", 5), ("@enduml", 6)]


def test_blocks_closed_by_another_line_are_each_found_and_the_next_good_one_is_still_cut(tmp_path):
    """cleon-firn's 03_kontextabgrenzung.adoc: the second block's opening line is what AsciiDoc takes for the end of the
    first."""
    broken = "[plantuml, png]\n....\nA -> B\n...\n\ntext\n\n"
    cut = adoc(tmp_path, broken + broken + "[plantuml]\n----\nA -> B\n----\n")

    assert said(cut) == [("Finding", 1), ("Finding", 8), ("Diagram", 15)]
    assert "never closes" in cut[0].message and "line 4 is `...`" in cut[0].message


def test_a_plantuml_line_without_a_block_is_a_finding(tmp_path):
    assert said(adoc(tmp_path, "[plantuml]\nA -> B\n\n[plantuml]\n")) == [("Finding", 1), ("Finding", 4)]


def test_a_block_shown_as_text_is_noted_and_is_no_diagram(tmp_path):
    cut = adoc(tmp_path, "[source]\n....\n[plantuml]\n----\nA -> B\n----\n....\n\n////\n[plantuml]\n////\n")

    assert said(cut) == [("Note", 3), ("Note", 10)]


@pytest.mark.parametrize("above", ["....\nnever closed\n\n", "Test\n----\n", "++++\nnever closed\n"])
def test_an_open_block_or_a_two_line_title_above_hides_no_diagram(tmp_path, above):
    cut = adoc(tmp_path, above + "[plantuml]\n....\nA -> B\n....\n\n[plantuml]\n----\nA -> B\n----\n")

    assert [name for name, _ in said(cut)] == ["Diagram", "Diagram"]


def test_the_lines_under_two_titles_do_not_enclose_the_diagram_between_them(tmp_path):
    cut = adoc(tmp_path, "Test\n----\n\n[plantuml]\n....\nA -> B\n....\n\nNext\n----\n")

    assert said(cut) == [("Diagram", 4)]


def test_an_included_file_stands_in_the_block_with_its_own_lines(tmp_path):
    (tmp_path / "x.puml").write_text("' head\n" + GOOD)
    cut = adoc(tmp_path, "[plantuml]\n----\ninclude::x.puml[]\n----\n")

    assert cut[0].number == 1 and [(line.file.name, line.number) for line in cut[0].lines] == [
        ("x.puml", 2), ("x.puml", 3), ("x.puml", 4)]


@pytest.mark.parametrize("directive, says", [
    ("include::gone.puml[]", "no such file"), ("include::{dir}/x.puml[]", "no other AsciiDoc directive"),
    ("include::x.puml[tag=a]", "no other AsciiDoc directive"), ("ifdef::x[]", "no other AsciiDoc directive")])
def test_a_directive_that_is_not_resolved_is_a_finding(tmp_path, directive, says):
    (tmp_path / "x.puml").write_text(GOOD)
    cut = adoc(tmp_path, f"[plantuml]\n----\n{directive}\n----\n")

    assert said(cut) == [("Finding", 3)] and says in cut[0].message


def test_an_empty_block_and_a_start_without_an_end_are_findings(tmp_path):
    cut = adoc(tmp_path, "[plantuml]\n----\n\n----\n\n[plantuml]\n----\n@startuml\n@enduml\n----\n\n"
                         "[plantuml]\n----\n@startuml\nA -> B\n----\n")

    assert said(cut) == [("Finding", 1), ("Finding", 6), ("Finding", 14)]


def test_a_puml_file_is_cut_into_its_diagrams(tmp_path):
    path = tmp_path / "x.puml"
    path.write_text(f"{GOOD}\n' @startuml two\nA -> B\n' @enduml\n@startuml\nA -> B\n@startmindmap\n* a\n@endmindmap\n")

    assert said(list(plantuml.cut_puml(path))) == [("Diagram", 1), ("Diagram", 5), ("Finding", 8), ("Diagram", 10)]


def test_a_puml_file_without_a_diagram_is_noted(tmp_path):
    path = tmp_path / "style.puml"
    path.write_text("skinparam x y\n")

    assert said(list(plantuml.cut_puml(path))) == [("Note", 1)]


# --- the verdict --------------------------------------------------------------------------------------------

@pytest.fixture
def product(tmp_path, monkeypatch):
    (tmp_path / "sample.yaml").write_text("product: sample\nwords: 2\n")
    monkeypatch.setattr(context_mod, "_current", ProductContext("sample", tmp_path, tmp_path / "sample.yaml"))
    return tmp_path


def fake(monkeypatch, *, rc=0, err="", draws=lambda n: True, timed_out=False):
    """PlantUML as a stand-in: writes the images `draws` allows and answers `rc` and `err`. Returns the lines run."""
    lines: list[list[str]] = []

    def run_container(argv, name, *, capture=False, timeout=None):
        lines.append(argv)
        root = Path(argv[argv.index("-v") + 1].split(":")[0])
        images = root / argv[argv.index("-o") + 1].removeprefix("/workspace/")
        for n, _ in enumerate(argv[argv.index("-o") + 2:], 1):
            if draws(n):
                (images / f"simplon-{images.parent.name}-{n:05d}.svg").write_text("<svg/>")
        return Result(rc, "", err.replace("RUN", images.parent.name), timed_out=timed_out)

    monkeypatch.setattr(plantuml.docker, "run_container", run_container)
    return lines


def two(product: Path) -> None:
    (product / "a.puml").write_text(GOOD)
    (product / "b.adoc").write_text("= Doc\n\n[plantuml]\n----\nA -> B\nfoo (((\n----\n")


def test_all_rendered_is_green_counted_and_leaves_nothing_behind(product, monkeypatch, capsys):
    two(product)
    lines = fake(monkeypatch)

    assert plantuml.check(_Ctx(), image=IMAGE) == 0
    assert "all 2 diagram(s) rendered, from 2 file(s)" in capsys.readouterr().out
    assert list((product / "build" / "plantuml").iterdir()) == []


def test_an_error_is_named_at_its_line_in_the_source_with_its_block(product, monkeypatch, capsys):
    two(product)
    fake(monkeypatch, rc=200, err="simplon-RUN-00002.puml:3:error:Syntax Error?\n", draws=lambda n: n == 1)

    assert plantuml.check(_Ctx(), image=IMAGE) == 1
    err = capsys.readouterr().err
    assert "b.adoc:6: Syntax Error? (the block on line 3)" in err
    assert "1 diagram(s) rendered, 1 did not" in err


def test_an_error_in_an_included_file_names_the_diagram_and_the_file(product, monkeypatch, capsys):
    two(product)
    lines = fake(monkeypatch, rc=200, draws=lambda n: n == 1, err="../x.iuml:2:error:Syntax Error?\n")

    assert plantuml.check(_Ctx(), image=IMAGE) == 1 and lines
    assert "b.adoc:3: PlantUML refused it for an error in an included file: ../x.iuml:2:" in capsys.readouterr().err


def test_an_image_that_is_missing_is_red_although_plantuml_said_0(product, monkeypatch, capsys):
    """Measured: PlantUML ends 0 with a stack trace when it may not write the image."""
    two(product)
    fake(monkeypatch, draws=lambda n: n == 1, err="java.io.FileNotFoundException: x\n")

    assert plantuml.check(_Ctx(), image=IMAGE) == 1
    err = capsys.readouterr().err
    assert "b.adoc:3: PlantUML wrote no image of it and named no error" in err and "FileNotFoundException" in err


def test_an_error_plantuml_did_not_name_is_red(product, monkeypatch, capsys):
    two(product)
    fake(monkeypatch, rc=200)

    assert plantuml.check(_Ctx(), image=IMAGE) == 1
    assert "an error it did not name" in capsys.readouterr().err


@pytest.mark.parametrize("rc", [1, 50, 100, 125, 127, 137])
def test_any_other_rc_is_no_verdict_even_with_every_image_there(product, monkeypatch, capsys, rc):
    two(product)
    fake(monkeypatch, rc=rc, err="what it said\n")

    assert plantuml.check(_Ctx(), image=IMAGE) == 1
    err = capsys.readouterr().err
    assert f"rc {rc}, which is no verdict" in err and "what it said" in err


def test_a_run_past_its_limit_is_no_verdict(product, monkeypatch, capsys):
    two(product)
    fake(monkeypatch, rc=0, timed_out=True)

    assert plantuml.check(_Ctx(), image=IMAGE, timeout=7) == 1
    assert "did not finish within 7 s" in capsys.readouterr().err


def test_no_diagram_is_red_and_starts_nothing(product, monkeypatch, capsys):
    (product / "a.adoc").write_text("= Doc\n")
    lines = fake(monkeypatch)

    assert plantuml.check(_Ctx(), image=IMAGE) == 1 and not lines
    assert "no diagram found: 1 .puml and .adoc file(s)" in capsys.readouterr().err


def test_a_block_that_never_closes_is_red_beside_diagrams_that_render(product, monkeypatch, capsys):
    two(product)
    (product / "c.adoc").write_text("[plantuml]\n....\nA -> B\n...\n")
    fake(monkeypatch)

    assert plantuml.check(_Ctx(), image=IMAGE) == 1
    err = capsys.readouterr().err
    assert "c.adoc:1: the [plantuml] block opened here never closes" in err
    assert "2 diagram(s) rendered, 0 did not, and 1 could not be cut out" in err


def test_a_file_that_is_not_utf8_is_red_and_named(product, monkeypatch, capsys):
    two(product)
    (product / "c.puml").write_bytes(b"@startuml\nA -> \xff\n@enduml\n")
    fake(monkeypatch)

    assert plantuml.check(_Ctx(), image=IMAGE) == 1
    assert "c.puml:1: cannot be read" in capsys.readouterr().err


def test_the_output_root_and_hidden_directories_are_not_searched(product, monkeypatch, capsys):
    two(product)
    for name in ("build", ".venv"):
        (product / name).mkdir()
        (product / name / "x.adoc").write_text("[plantuml]\n....\n")
    fake(monkeypatch)

    assert plantuml.check(_Ctx(), image=IMAGE) == 0


def test_a_mirror_finds_what_stands_beside_and_above_a_diagram(product):
    (product / "src" / "sub").mkdir(parents=True)
    (product / "src" / "common").mkdir()
    (product / "src" / "common" / "c.iuml").write_text("x")
    (product / "src" / "sub" / "a.puml").write_text(GOOD)

    staged = plantuml.stage(list(plantuml.cut_puml(product / "src" / "sub" / "a.puml")), product, product / "build" / "m", "r")

    here = product / "build" / "m" / next(iter(staged))
    assert here.parent == product / "build" / "m" / "src" / "sub" and here.read_text() == GOOD
    assert (here.parent / "../common/c.iuml").read_text() == "x"


def test_staging_never_writes_to_a_name_that_is_there(product):
    """A mirrored entry is a link to the product's own file, so a staged file may not land on one."""
    own = product / "simplon-r-00001.puml"
    own.write_text("the product's own\n")
    (product / "a.puml").write_text(GOOD)

    with pytest.raises(FileExistsError):
        plantuml.stage(list(plantuml.cut_puml(product / "a.puml")), product, product / "build" / "m", "r")

    assert own.read_text() == "the product's own\n"


def test_a_file_with_a_staged_files_name_stays_and_the_run_is_green(product, monkeypatch):
    names = [f"simplon-diagram-{n:05d}.puml" for n in (1, 2)]
    for name in names:
        (product / name).write_text(f"@startuml {name}\nA -> B\n@enduml\n")
    before = [(product / name).read_text() for name in names]
    fake(monkeypatch)

    assert plantuml.check(_Ctx(), image=IMAGE) == 0
    assert [(product / name).read_text() for name in names] == before


@pytest.fixture
def elsewhere(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("elsewhere") / "x.puml"
    path.write_text(GOOD)
    return path


@pytest.mark.parametrize("name, text, at", [
    ("a.puml", "@startuml\n!include {there}\nA -> B\n@enduml\n", "a.puml:2"),
    ("a.puml", "@startuml\n!includesub {there}!part\nA -> B\n@enduml\n", "a.puml:2"),
    ("a.puml", "@startuml\n!include link.puml\nA -> B\n@enduml\n", "a.puml:2"),
    ("a.adoc", "[plantuml]\n----\nA -> B\n!include {there}\n----\n", "a.adoc:4"),
    ("a.adoc", "[plantuml]\n----\ninclude::{there}[]\n----\n", "a.adoc:3"),
    ("a.adoc", "[plantuml]\n----\ninclude::link.puml[]\n----\n", "a.adoc:3")])
def test_an_include_that_leads_out_of_the_product_root_is_a_finding(product, monkeypatch, capsys, elsewhere, name, text,
                                                                    at):
    (product / "link.puml").symlink_to(elsewhere)
    (product / name).write_text(text.replace("{there}", str(elsewhere)))
    lines = fake(monkeypatch)

    assert plantuml.check(_Ctx(), image=IMAGE) == 1 and not lines
    err = capsys.readouterr().err
    assert any(line.startswith(f"{at}: ") and "leads out of the product root" in line for line in err.splitlines()), err


@pytest.mark.parametrize("name", ["link.puml", "link.adoc"])
def test_a_source_that_leads_out_of_the_product_root_is_a_finding_and_is_not_read(product, monkeypatch, capsys,
                                                                                  elsewhere, name):
    two(product)
    (product / name).symlink_to(elsewhere)
    fake(monkeypatch)

    assert plantuml.check(_Ctx(), image=IMAGE) == 1
    err = capsys.readouterr().err
    assert f"{name}:1: it leads out of the product root" in err and "2 diagram(s) rendered, 0 did not, and 1" in err


def test_an_include_inside_the_root_a_library_and_a_url_are_no_findings(product):
    (product / "a.puml").write_text("@startuml\n!include ./b.iuml\n!include <C4/C4_Context>\n!include https://x.test/y\n"
                                    "!include $x/../../y.iuml\nA -> B\n@enduml\n")

    assert list(plantuml.includes_outside(next(plantuml.cut_puml(product / "a.puml")), product)) == []


@pytest.mark.parametrize("network, joined, profile", [
    (None, "none", "ALLOWLIST"), ("", "none", "ALLOWLIST"), ("none", "none", "ALLOWLIST"), ("lab", "lab", "INTERNET")])
def test_the_container_has_no_network_unless_one_is_named_and_none_of_the_launchers_environment(
        product, monkeypatch, network, joined, profile):
    two(product)
    lines = fake(monkeypatch)
    monkeypatch.setattr(plantuml.toolchain.launcherenv, "running", lambda: ("PASSED_ON",))

    assert plantuml.check(_Ctx(), image=IMAGE, network=network) == 0
    line = lines[0]
    assert line[line.index("--network") + 1] == joined and IMAGE in line
    assert f"PLANTUML_SECURITY_PROFILE={profile}" in line and "PLANTUML_ALLOWLIST_PATH=/workspace" in line
    assert "PASSED_ON" not in line


@pytest.mark.parametrize("given, says", [
    ({"image": "plantuml/plantuml"}, "a toolchain must name its version"), ({"image": ""}, "no `image:`"),
    ({"image": IMAGE, "cwd": "../x"}, "cwd"), ({"image": IMAGE, "cwd": "gone"}, "is no directory"),
    ({"image": IMAGE, "timeout": 0}, "is no limit")])
def test_a_command_that_cannot_run_is_refused_and_starts_nothing(product, monkeypatch, capsys, given, says):
    two(product)
    lines = fake(monkeypatch)

    try:
        rc = plantuml.check(_Ctx(), **given)
    except SystemExit as died:
        rc = died.code

    assert rc == 1 and not lines and says in capsys.readouterr().err
