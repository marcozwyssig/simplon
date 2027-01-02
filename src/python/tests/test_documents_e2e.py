"""si#1499: `build:documents` against the real docToolchain and D2, and `test:asciidoc` on the same documents."""
import os
import re
import subprocess
from pathlib import Path

import pytest

from conftest import docker_is_usable
from simplon.manifest import context as context_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import asciidoc, docs

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run docToolchain in")

_MANIFEST = "product: sample\nwords: 2\nlayout: {template: 1}\ndocuments:\n  files:\n    guide/guide.adoc:\n"
_GUIDE = ("= Guide\n\n== Parts\n\n[plantuml, guide-one, format=svg]\n----\n@startuml\na -> b\n@enduml\n----\n\n"
          "include::01_more/more.adoc[]\n")
_MORE = "== More\n\n[d2, guide-two, format=svg]\n----\n%s\n----\n"


class _Ctx:
    command_path = "test asciidoc"


@pytest.fixture
def product(tmp_path: Path, monkeypatch) -> Path:
    (tmp_path / "sample.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context_mod, "_current", ProductContext("sample", tmp_path, tmp_path / "sample.yaml"))
    (tmp_path / "src/adoc/guide/01_more").mkdir(parents=True)
    (tmp_path / "src/adoc/guide/guide.adoc").write_text(_GUIDE, encoding="utf-8")
    return tmp_path


def _more(product: Path, diagram: str) -> None:
    (product / "src/adoc/guide/01_more/more.adoc").write_text(_MORE % diagram, encoding="utf-8")


def test_a_document_with_a_plantuml_and_a_d2_diagram_is_html_and_pdf_with_both(product, capfd):
    # arrange: what an earlier run left is gone afterwards
    _more(product, "shop -> db: reads")
    (product / "build/docs/pdf").mkdir(parents=True)
    (product / "build/docs/pdf/old.pdf").write_text("old", encoding="utf-8")
    # act
    rendered, checked = docs.render(), asciidoc.check(_Ctx())
    # assert
    said = "".join(capfd.readouterr())
    page = (product / "build/docs/html5/guide/guide.html").read_text(encoding="utf-8")
    assert (rendered, checked) == (0, 0), said
    assert len(re.findall(r'<img src="data:image/svg\+xml;base64,', page)) == 2
    assert (product / "build/docs/pdf/guide/guide.pdf").read_bytes().startswith(b"%PDF")
    assert {each.name for each in (product / "build/docs/images").glob("*.svg")} == {"guide-one.svg", "guide-two.svg"}
    assert not (product / "build/docs/pdf/old.pdf").exists()
    assert {each.stat().st_uid for each in product.rglob("*")} == {os.getuid()}


def test_a_d2_diagram_with_a_mistake_is_red_in_both_commands_with_its_document_and_line(product, capfd):
    # arrange
    _more(product, "shop -> -> {{")
    # act
    with pytest.raises(SystemExit):
        docs.render()
    rendered = "".join(capfd.readouterr())
    checked = asciidoc.check(_Ctx())
    # assert
    assert "src/adoc/guide/01_more/more.adoc:4: d2 failed" in rendered and "1 diagram(s) were not rendered" in rendered
    assert checked == 1 and "src/adoc/guide/01_more/more.adoc:4: error: the diagram does not render" in capfd.readouterr().err


def test_a_diagram_whose_program_is_missing_is_red_in_both_commands(product, capfd, monkeypatch):
    # arrange: the same image without D2
    _more(product, "shop -> db: reads")
    without = f"simplon-documents-without-d2:{os.getpid()}"
    subprocess.run(["docker", "build", "-q", "-t", without, "-"], check=True, capture_output=True, text=True,
                   input=f"FROM {docs.IMAGE}\nUSER root\nRUN rm /usr/local/bin/d2\n")
    monkeypatch.setattr(docs, "IMAGE", without)
    monkeypatch.setattr(asciidoc, "IMAGE", without)
    # act
    try:
        with pytest.raises(SystemExit):
            docs.render()
        rendered = "".join(capfd.readouterr())
        checked = asciidoc.check(_Ctx())
    finally:
        subprocess.run(["docker", "image", "rm", "-f", without], capture_output=True)
    # assert
    assert "src/adoc/guide/01_more/more.adoc:4: " in rendered and "1 diagram(s) were not rendered" in rendered
    assert checked == 1 and "src/adoc/guide/01_more/more.adoc:4: " in capfd.readouterr().err
