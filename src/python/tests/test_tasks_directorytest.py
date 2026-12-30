"""`test:directory` (si#1195): a directory holds a file, a site an index.html at its root, and the record names the
digest of the reproducible archive the attach packs again."""
from __future__ import annotations

import json

import pytest

from simplon.adapters import treearchive
from simplon.manifest import context
from simplon.manifest.context import ProductContext, TaskRefused
from simplon.tasks import directorytest

MANIFEST = """product: demo
words: 2
artifacts:
  site: { kind: site, path: build/website/site, asset_name: "demo-{tag}-site.tar.gz" }
  tree: { kind: directory, path: build/tree }
  checked: { kind: test-result, path: build/checked.json }
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    site = tmp_path / "build" / "website" / "site"
    (site / "docs").mkdir(parents=True)
    (site / "index.html").write_text("<html>home</html>\n", encoding="utf-8")
    (site / "docs" / "index.html").write_text("<html>docs</html>\n", encoding="utf-8")
    return tmp_path


def _record(root) -> dict:
    return json.loads((root / "build" / "checked.json").read_text(encoding="utf-8"))


def _said(capsys) -> str:
    out = capsys.readouterr()
    return out.out + out.err


def test_a_site_with_an_index_is_green_and_names_its_archive_digest(product, tmp_path_factory, capsys):
    assert directorytest.check("site", "checked") == 0
    expected = treearchive.pack(product / "build" / "website" / "site", tmp_path_factory.mktemp("a") / "s.tar.gz")
    record = _record(product)
    assert record["verdict"] == 0
    assert record["runs"] == [{"reference": "build/website/site", "id": "sha256:" + expected, "verdict": 0,
                               "problem": ""}]
    assert "packs to sha256:" + expected in _said(capsys)
    assert not (product / "build" / "test-directory" / "site.tar.gz").exists(), "the scratch archive is left behind"


def test_a_site_without_an_index_at_its_root_is_red_and_the_record_says_why(product, capsys):
    (product / "build" / "website" / "site" / "index.html").unlink()
    assert directorytest.check("site", "checked") == 1
    record = _record(product)
    assert record["verdict"] == 1 and record["runs"][0]["id"] == ""
    assert "has no index.html at its root" in record["runs"][0]["problem"]
    assert "build/website/site: it is a `site` and has no index.html" in _said(capsys)


def test_a_plain_directory_needs_no_index(product):
    (product / "build" / "tree").mkdir()
    (product / "build" / "tree" / "data.bin").write_bytes(b"\0")
    assert directorytest.check("tree", "checked") == 0


@pytest.mark.parametrize("make, words", [
    (lambda tree: None, "there is no directory there"),
    (lambda tree: (tree / "only" / "dirs").mkdir(parents=True), "it holds no file"),
    (lambda tree: (tree.mkdir(), (tree / "link").symlink_to("/etc/hostname")), "it holds no file"),
], ids=["missing", "only-directories", "only-a-symlink"])
def test_a_directory_with_nothing_to_attach_is_red(product, capsys, make, words):
    make(product / "build" / "tree")
    assert directorytest.check("tree", "checked") == 1
    assert words in _record(product)["runs"][0]["problem"]
    assert words in _said(capsys)


def test_an_earlier_record_is_removed_before_a_refusal(product):
    record = product / "build" / "checked.json"
    record.write_text('{"verdict": 0, "runs": []}', encoding="utf-8")
    with pytest.raises(TaskRefused, match="no artifact 'nope'"):
        directorytest.check("nope", "checked")
    assert not record.exists()


def test_an_artifact_that_is_no_directory_is_refused_by_kind(product):
    with pytest.raises(ValueError, match="test-result"):
        directorytest.check("checked", "")


def test_without_a_name_it_asks_which(product):
    with pytest.raises(TaskRefused, match="which artifact"):
        directorytest.check("", "checked")


def test_a_directory_holding_the_output_root_is_red_and_says_why(product, capsys):
    """si#1195 review: `path: build` holds `build/test-directory/`, where the scratch archive goes."""
    (product / "demo.yaml").write_text(MANIFEST.replace("path: build/tree", "path: build"), encoding="utf-8")
    assert directorytest.check("tree", "checked") == 1
    assert "would be written inside" in _record(product)["runs"][0]["problem"]
    assert "could not be packed" in _said(capsys)
