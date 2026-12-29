"""si#1328: `test:plantuml` against the real PlantUML.

Holds what the task's reading of PlantUML rests on: the form of its errors and their line numbers, diagrams of one name
counted apart, and an `!include` that resolves as from the diagram's own place."""
import os
from pathlib import Path

import pytest

from conftest import docker_is_usable
from simplon.manifest import context as context_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import plantuml

IMAGE = "plantuml/plantuml:1.2026.10@sha256:2cf2f097652701319e29b9e6a809e68d4ddb06fbeeb696705c097da8fa6d0507"

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run PlantUML in")


class _Ctx:
    command_path = "test plantuml"


@pytest.fixture
def product(tmp_path: Path, monkeypatch) -> Path:
    (tmp_path / "sample.yaml").write_text("product: sample\nwords: 2\n")
    monkeypatch.setattr(context_mod, "_current", ProductContext("sample", tmp_path, tmp_path / "sample.yaml"))
    for name, text in {
            "doc/a/same.puml": "@startuml same\nA -> B\n@enduml\n",
            "doc/b/same.puml": "@startuml same\nA -> B\n@enduml\n\n@startuml same\nB -> C\nnewpage\nC -> D\n@enduml\n",
            "doc/a/inc.puml": '@startuml\n!$n = "nested"\n!include $n.iuml\n!include ../common/c.iuml!0\nA -> B\n@enduml\n',
            "doc/a/nested.iuml": "!include ../common/d.iuml\nA -> N\n",
            "doc/common/c.iuml": "@startuml\nA -> C\n@enduml\n", "doc/common/d.iuml": "A -> D\n",
            "doc/b/grüße aus/doc.adoc": "= Doc\n\n[plantuml, Überblick, svg]\n....\ncomponent \"Größe\" as g\n....\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def check() -> int:
    return plantuml.check(_Ctx(), image=IMAGE, cwd="doc")


def test_diagrams_of_one_name_an_include_and_a_block_without_a_start_line_all_render(product, capsys):
    rc = check()

    got = capsys.readouterr()
    assert rc == 0, got.err
    assert "all 5 diagram(s) rendered" in got.out
    assert list((product / "build" / "plantuml").iterdir()) == []
    assert {p.stat().st_uid for p in product.rglob("*")} == {os.getuid()}


def test_every_diagram_that_does_not_render_is_named_and_no_other(product, capsys):
    # arrange
    (product / "doc/bad.adoc").write_text(
        "= Bad\n\n[plantuml]\n----\nA -> B\nfoo (((\n----\n\n[plantuml]\n----\n@startuml x\n\nA -> B\nfoo (((\n@enduml\n"
        "----\n\n[plantuml]\n....\nA -> B\n...\n\n[plantuml]\n....\nA -> B\n...\n")
    (product / "doc/bad.iuml").write_text("A -> B\nfoo (((\n")
    (product / "doc/uses.puml").write_text("@startuml\nA -> B\n!include bad.iuml\n@enduml\n")
    (product / "doc/gone.puml").write_text("@startuml\nA -> B\n!include gone.iuml\n@enduml\n")

    # act
    rc = check()

    # assert
    err = capsys.readouterr().err
    named = sorted(line.split(": ")[0] for line in err.splitlines() if line.startswith("doc/"))
    assert rc == 1
    assert named == ["doc/bad.adoc:14", "doc/bad.adoc:18", "doc/bad.adoc:23", "doc/bad.adoc:6", "doc/gone.puml:3",
                     "doc/uses.puml:1"], err
    assert "in an included file: bad.iuml:2: Syntax Error?" in err and "cannot include gone.iuml" in err
    assert "5 diagram(s) rendered, 4 did not, and 2 could not be cut out" in err


def test_an_edge_to_an_alias_nobody_defined_is_no_error_to_plantuml(product, capsys):
    """The limit the help text states. The day this is red, the help text may promise more."""
    (product / "doc/undef.puml").write_text("@startuml\ncomponent A\nA --> Undefined\n@enduml\n")

    assert check() == 0, capsys.readouterr().err


def test_plantuml_itself_reads_below_the_product_root_only(product, capsys):
    """A name from a variable is only known to PlantUML. The image holds this file; the profile refuses it."""
    (product / "doc/x.puml").write_text('@startuml\n!$n = "release"\n!include /opt/java/openjdk/$n\nA -> B\n@enduml\n')

    assert check() == 1
    assert "doc/x.puml:3: cannot include /opt/java/openjdk/release" in capsys.readouterr().err
