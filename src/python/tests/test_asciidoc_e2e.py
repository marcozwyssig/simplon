"""si#1440: `test:asciidoc` against the real Asciidoctor.

Holds what the task's reading rests on: which message each broken document gets, at which place, and that a document's
own text stays out of what is printed."""
import os
import re
from pathlib import Path

import pytest
import typer
import yaml
from typer.testing import CliRunner

from conftest import docker_is_usable
from simplon import cli
from simplon.adapters import modelstart
from simplon.manifest import catalogue, load
from simplon.manifest import context as context_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import asciidoc

IMAGE = "asciidoctor/docker-asciidoctor:1.108.1@sha256:0b75447cc4b616e18746a77cd2739ec4eedc0d2fb3d7e6db121a9dd2dd9dc078"
#: Stands in every broken document and may not be printed.
PRIVATE = "Kronjuwel"

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Asciidoctor in")


class _Ctx:
    command_path = "test asciidoc"


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


@pytest.fixture
def product(tmp_path: Path, monkeypatch) -> Path:
    (tmp_path / "sample.yaml").write_text("product: sample\nwords: 2\n")
    monkeypatch.setattr(context_mod, "_current", ProductContext("sample", tmp_path, tmp_path / "sample.yaml"))
    write(tmp_path, {
        "docs/book.adoc": "= Book\n\n[[start]]\n== Start\n\nSee <<end>> and <<The End>>.\n\n|===\n|a |b\n\n|1 |2\n|===\n\n"
                          "include::parts/end.adoc[]\n",
        # by itself this one has a dead link and no title
        "docs/parts/end.adoc": "[[end]]\n== The End\n\nBack to <<start>>.\n\ninclude::../../shared/größe.adoc[]\n",
        "shared/größe.adoc": "[plantuml, Überblick, svg]\n....\ncomponent \"Größe\" as g\n....\n"})
    return tmp_path


def check(**given) -> int:
    return asciidoc.check(_Ctx(), image=IMAGE, **given)


def test_a_document_with_its_parts_is_green_and_nothing_is_written_beside_it(product, capfd):
    before = {p for p in product.rglob("*")}

    rc = check()

    got = capfd.readouterr()
    assert rc == 0, got.err
    assert "1 document(s) and 2 file(s) they include converted" in got.out
    assert {p for p in product.rglob("*") if "build" not in p.relative_to(product).parts} == before
    assert {p.stat().st_uid for p in product.rglob("*")} == {os.getuid()}


@pytest.mark.parametrize("text, place, says", [
    (f"|===\n|a |b\n\n|{PRIVATE}\n|===\n", ":6", "dropping cells from incomplete row"),
    (f"|===\n|a |b\n\n|1 |{PRIVATE}\n", ":3", "unterminated table block"),
    (f"{PRIVATE}\ninclude::gone.adoc[]\n", ":4", "include file not found: docs/gone.adoc"),
    (f"{PRIVATE}\nstill the same\nparagraph <<gone,{PRIVATE}>> here\n", ":5", "nothing here has the id a link names: gone"),
    (f"|===\n|a |{PRIVATE}\n\n|1 |<<gone>>\n|===\n", ":6", "nothing here has the id a link names: gone"),
    (f"* {PRIVATE}\n* xref:gone[{PRIVATE}]\n", ":4", "nothing here has the id a link names: gone"),
    (f"[d2]\n----\n{PRIVATE} -> b\n----\n", ":4", "the diagram is not rendered: Could not find the 'd2' executable in PATH"),
    (f"[plantuml]\n----\na -> b : {PRIVATE}\nfoo (((\n----\n", ":4", "the diagram does not render"),
    ("include::/etc/passwd[]\n", ":3", "include leads out of the product root"),
], ids=["cell", "table", "include", "link", "link-in-a-cell", "link-in-a-list", "program", "diagram", "outside"])
def test_what_is_broken_is_red_with_its_place_and_without_the_text_around_it(product, capfd, text, place, says):
    write(product, {"docs/bad.adoc": "= Bad\n\n" + text})

    rc = check()

    got = capfd.readouterr()
    assert rc == 1, got.out
    named = [line for line in got.err.splitlines() if line.startswith("docs/bad.adoc")]
    assert len(named) == 1 and named[0].startswith(f"docs/bad.adoc{place}: ") and says in named[0], got.err
    assert PRIVATE not in got.out + got.err and "root:x:" not in got.err


BROKEN = "[[whole]]\n== Whole\n\ntext\n\n// tag::ok[]\nfine\n// end::ok[]\n\n|===\n|a |b\n\n|1\n|===\n"


SHOWS = {
    "listing": "----\ninclude::bad.adoc[]\n----\n",
    "paragraph": "[source,asciidoc]\ninclude::bad.adoc[]\n",
    "indent": "[source,asciidoc,indent=2]\n----\ninclude::bad.adoc[]\n----\n",
    "list": "* item\n+\n----\ninclude::bad.adoc[]\n----\n",
    "example": "====\n....\ninclude::bad.adoc[]\n....\n====\n",
    "cell": "[separator=!]\n!===\na!\n----\ninclude::bad.adoc[]\n----\n!===\n",
    "cell-indent": "[separator=!]\n!===\na!\n[source,indent=2]\n----\ninclude::bad.adoc[]\n----\n!===\n",
    "literal-cell": "[separator=!]\n!===\nl!\ninclude::bad.adoc[]\n!===\n",
    "ordinary-cell": "[separator=!]\n!===\n!\ninclude::bad.adoc[]\n!===\n",
    "pass": "++++\ninclude::bad.adoc[]\n++++\n",
    "tag": "include::bad.adoc[tag=ok]\n",
    "lines": "include::bad.adoc[lines=1..2]\n",
    "ifdef": "ifdef::never[]\ninclude::bad.adoc[]\nendif::[]\n"}


def test_a_file_another_one_only_shows_or_takes_a_piece_of_is_judged_by_itself(product, capfd):
    for name, shows in SHOWS.items():
        write(product, {f"docs/{name}/bad.adoc": BROKEN, f"docs/{name}/show.adoc": "= Show\n\n" + shows})

    rc = check()

    err = capfd.readouterr().err
    assert rc == 1
    assert {name for name in SHOWS
            if f"docs/{name}/bad.adoc:13: error: dropping cells from incomplete row" in err} == set(SHOWS), err


TAKES = {
    "plain": "include::part.adoc[]\n", "offset": "include::part.adoc[leveloffset=+1]\n",
    "example": "====\ninclude::part.adoc[]\n====\n", "list": "* item\n+\n--\ninclude::part.adoc[]\n--\n",
    "rows": "|===\ninclude::rows.adoc[]\n|===\n\ninclude::part.adoc[]\n",
    "both": "include::part.adoc[tag=ok]\n\ninclude::part.adoc[]\n", "between": "include::between.adoc[]\n"}


def test_a_part_taken_whole_is_not_judged_by_itself(product, capfd):
    # by itself `part` has a dead link; the listing in it is its own
    for name, takes in TAKES.items():
        write(product, {f"docs/{name}/show.adoc": "= Show\n\n[[top]]top\n\n" + takes,
                        f"docs/{name}/part.adoc": "// tag::ok[]\nsee <<top>>\n// end::ok[]\n\n----\nshown\n----\n\n"
                                                 "ifdef::never[]\nleft out\nendif::[]\n"})
    write(product, {"docs/between/between.adoc": "include::part.adoc[]\n", "docs/rows/rows.adoc": "|see <<top>> |b\n\n|1 |2\n"})

    rc = check()

    assert rc == 0, capfd.readouterr().err


def test_a_piece_that_does_not_stand_alone_has_a_way_out(product, capfd):
    write(product, {"docs/show.adoc": "= Show\n\n[[top]]top\n\ninclude::piece.adoc[tag=a]\n",
                    "docs/piece.adoc": "// tag::a[]\nsee <<top>>\n// end::a[]\n"})

    assert check() == 1

    err = capfd.readouterr().err
    assert "docs/piece.adoc:2: " in err
    assert "docs/show.adoc takes only a piece of docs/piece.adoc or shows it as text" in err and "`documents:`" in err
    assert check(documents=["docs/show.adoc"]) == 0


ANCHORED = {
    "cell": "|===\n|a [[x]] b |c\n|===\n", "item": "* item [[x]] text\n", "term": "term:: [[x]]text\n",
    "block-title": ".A [[x]] title\ntext\n", "section-title": "== A [[x]] title\n\ntext\n",
    "nested": "|===\na|\n* item [[x]] text\n|===\n", "paragraph": "[[x]]text\n"}


def test_a_link_to_an_anchor_found_only_while_converting_is_alive_and_a_dead_one_there_is_not(product, capfd):
    for name, anchored in ANCHORED.items():
        write(product, {f"docs/{name}.adoc": "= A\n\nsee <<x>>\n\n" + anchored})
    assert check() == 0, capfd.readouterr().err

    for name, anchored in ANCHORED.items():
        write(product, {f"docs/{name}.adoc": "= A\n\nsee <<x>>\n\n" + anchored.replace("[[x]]", "<<y>> `id=\"y\"` ")})
    assert check() == 1
    err = capfd.readouterr().err
    for name in ANCHORED:
        assert len(re.findall(rf"^docs/{name}\.adoc:\d+: .* names: [xy]$", err, re.M)) == 2, err


def test_a_name_in_the_head_or_in_a_comment_is_no_anchor(product, capfd):
    write(product, {"docs/m.adoc": "= M\n:description: d\n\n<<generator>> <<viewport>> <<description>> <<hidden>> <<old>>\n\n"
                                   '++++\n<!-- <a id="hidden"></a> -->\n<a name="old"></a>\n++++\n'})
    assert check() == 1
    assert re.findall(r"names: (\w+)$", capfd.readouterr().err, re.M) == ["generator", "viewport", "description", "hidden"]


def test_a_document_writes_nothing_into_the_product(product, capfd):
    write(product, {"keep.svg": "mine", "docs/w.adoc": "= W\n\n" + "".join(
        f"[plantuml,target={target},format=svg]\n----\na -> b\n----\n\n" for target in (
            "/workspace/x", "/workspace/keep", "img/fine", "../img/fine"))})
    before = {p: p.read_bytes() for p in product.rglob("*") if p.is_file()}

    rc = check()

    err = capfd.readouterr().err
    assert {p: p.read_bytes() for p in product.rglob("*") if p.is_file()} == before
    assert rc == 1
    assert [line.split(": ")[0] for line in err.splitlines() if line.startswith("docs/")] == ["docs/w.adoc:4", "docs/w.adoc:9"], err
    assert "is written into the product" in err


QUOTES = {
    "endif": (f"ifdef::x[]\nendif::x[{PRIVATE}]\n", "malformed preprocessor directive - text not permitted"),
    "ifdef": (f"ifdef::[{PRIVATE}]\n", "malformed preprocessor directive - missing target"),
    "ifeval": (f"ifeval::[{PRIVATE}]\nendif::[]\n", "malformed preprocessor directive - invalid expression"),
    "open": (f'ifeval::["{PRIVATE}" == "{PRIVATE}"]\ntext\n', "detected unterminated preprocessor conditional directive"),
    "include": (f":attribute-missing: drop-line\n\ninclude::{{nope}}/x.adoc[tag={PRIVATE}]\n", "include dropped due to missing attribute"),
    "footnote": (f"text footnoteref:[a,{PRIVATE}]\n", "found deprecated footnoteref macro")}


def test_a_message_that_holds_a_line_of_the_document_is_cut(product, capfd):
    for name, (text, _) in QUOTES.items():
        write(product, {f"docs/{name}.adoc": "= Q\n\n" + text})

    assert check() == 1

    err = capfd.readouterr().err
    assert PRIVATE not in err, err
    for name, (_, says) in QUOTES.items():
        assert re.search(rf"^docs/{name}\.adoc:\d+: \w+: {says}", err, re.M), err


def test_an_attribute_the_product_sets_reaches_an_include_and_a_condition(product, capfd):
    write(product, {"docs/attr.adoc": "= A\n\ninclude::{partsdir}/p.adoc[]\n\nifdef::extra[]\nsee <<gone>>\nendif::[]\n",
                    "elsewhere/p.adoc": "a part\n"})
    assert check() == 1

    assert check(attributes=["partsdir=../elsewhere"]) == 0
    capfd.readouterr()
    assert check(attributes=["partsdir=../elsewhere", "extra"]) == 1
    assert "docs/attr.adoc:6: " in capfd.readouterr().err


def test_more_documents_than_a_command_line_holds(product, capfd):
    write(product, {f"many/{'a-long-directory-name-' * 4}/{n:05}.adoc": "= T\n\ntext\n" for n in range(3200)})

    rc = check()

    assert rc == 0, capfd.readouterr().err


def test_an_image_that_cannot_be_fetched_is_named_as_that(product, capfd):
    rc = asciidoc.check(_Ctx(), image="nosuch.invalid/asciidoctor:1.0")

    err = capfd.readouterr().err
    assert rc == 1 and "could not be fetched" in err and "holds Asciidoctor" not in err


def test_a_fault_in_a_part_is_named_once_at_the_part_though_two_documents_include_it(product, capfd):
    write(product, {"docs/other.adoc": "= Other\n\ninclude::parts/bad.adoc[]\n",
                    "docs/third.adoc": "= Third\n\ninclude::parts/bad.adoc[]\n",
                    "docs/parts/bad.adoc": "text\n\n|===\n|a |b\n\n|1\n|===\n\nx <<gone>>\ny <<gone>>\n\nsee <<gone>>\n"})

    assert check() == 1

    err = capfd.readouterr().err
    assert sorted(line.split(": ")[0] for line in err.splitlines() if line.startswith("docs/")) == [
        "docs/parts/bad.adoc:10", "docs/parts/bad.adoc:12", "docs/parts/bad.adoc:6", "docs/parts/bad.adoc:9"], err


def test_the_level_decides_what_is_red_and_a_message_below_it_is_still_shown(product, capfd):
    write(product, {"docs/link.adoc": "= Link\n\nsee <<gone>>\n"})

    assert check(level="info") == 1
    capfd.readouterr()
    assert check(level="warning") == 0

    got = capfd.readouterr()
    assert "docs/link.adoc:3: info: " in got.err and "1 message(s) above are not red here" in got.out


def test_without_diagrams_a_missing_program_is_not_asked_for(product, capfd):
    write(product, {"docs/d.adoc": "= D\n\n[d2]\n----\na -> b\n----\n"})

    assert check(diagrams=False) == 0

    got = capfd.readouterr()
    assert "diagrams were not rendered" in got.out and "docs/d.adoc:4: unknown style for listing block: d2" in got.err


def test_stray_bars_that_fill_a_row_are_not_found(product):
    """The limit the page names: to Asciidoctor this is a valid table with one row more."""
    write(product, {"docs/bars.adoc": "= Bars\n\n|===\n|a |b\n\n|1 | |2 |\n|===\n"})

    assert check() == 0


def test_an_image_without_asciidoctor_is_no_verdict(product, capfd):
    rc = asciidoc.check(_Ctx(), image="plantuml/plantuml:1.2026.10@sha256:"
                                      "2cf2f097652701319e29b9e6a809e68d4ddb06fbeeb696705c097da8fa6d0507")

    assert rc == 1
    assert "the container did not start Ruby" in capfd.readouterr().err


_YAML = """product: demo
words: 2
ci:
  test:
    tasks:
      asciidoc:
        command: test:asciidoc
        with:
          image: %s
          documents: ["docs/**/*.adoc"]
          attributes: ["draft", "partsdir=../parts"]
          level: warning
""" % IMAGE

_FIRN = """package product.demo

demo typeOf simplon.manifest.Product {
  ci test {
    run asciidoc {
      command = simplon.catalogue.test_asciidoc
      with image { text = "%s" }
      with documents { texts = "docs/**/*.adoc" }
      with attributes { texts = "draft", "partsdir=../parts" }
      with level { text = "warning" }
    }
  }
}
""" % IMAGE


def test_the_command_is_the_same_in_yaml_and_in_firn_and_runs(product, tmp_path_factory, monkeypatch):
    # arrange
    for name in (modelstart.RESULT_ENV, modelstart.SAID_ENV):
        monkeypatch.setenv(name, "")
    modelled = tmp_path_factory.mktemp("modelled")              # a product has one form, and `product` has the YAML one
    write(modelled, {"src/firn/delivery/demo.firn": _FIRN})
    text = modelstart.generated("demo", modelled)
    app = typer.Typer()
    cli.assemble(app, load.load(text, catalogue=catalogue.load()), product="demo")

    # act
    good = CliRunner().invoke(app, ["test", "asciidoc"])
    write(product, {"docs/bad.adoc": "= Bad\n\ninclude::gone.adoc[]\n"})
    bad = CliRunner().invoke(app, ["test", "asciidoc"])

    # assert
    assert yaml.safe_load(text)["ci"] == yaml.safe_load(_YAML)["ci"]
    assert (good.exit_code, bad.exit_code) == (0, 1), f"{good.output}{good.exception!r}{bad.output}"
    assert "docs/bad.adoc:3: error: include file not found: docs/gone.adoc" in bad.output
