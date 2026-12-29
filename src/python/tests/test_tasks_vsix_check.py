"""`test:vsix` (si#549): a .vsix is read the way VS Code reads it on install, at the version the tag names.

The archives are real zips written here, not stubs of the checker: every red case is a file that is wrong
in exactly one way, so each sentence is pinned against the file that earns it.
"""
import hashlib
import json
import zipfile

import pytest

from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import vsix

_DIGEST = "a" * 64

_MANIFEST = f"""
product: demo
words: 2
artifacts:
  ext:
    kind: vsix
    path: build/ext.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
  checked:
    kind: test-result
    path: build/ext-check.json
"""

_PACKAGE = {"name": "firn", "publisher": "zwyssig", "version": "0.0.0-dev",
            "engines": {"vscode": "^1.90.0"}, "main": "./out/extension.js"}


@pytest.fixture
def product(tmp_path, monkeypatch):
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "src" / "ext").mkdir(parents=True)
    (tmp_path / "src" / "ext" / "package.json").write_text(json.dumps(_PACKAGE), encoding="utf-8")
    (tmp_path / "build").mkdir()
    return tmp_path


def _vsix(path, version, *, main=True, engines=True, identity_version=None):
    package = {"name": "firn", "publisher": "zwyssig", "version": version}
    if engines:
        package["engines"] = {"vscode": "^1.90.0"}
    package["main"] = "./out/extension.js"
    identity = (f'<PackageManifest xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011"><Metadata>'
                f'<Identity Id="firn" Publisher="zwyssig" Version="{identity_version or version}"/>'
                f'</Metadata></PackageManifest>')
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("extension.vsixmanifest", identity)
        archive.writestr("extension/package.json", json.dumps(package))
        if main:
            archive.writestr("extension/out/extension.js", "")


def _record(product):
    return json.loads((product / "build/ext-check.json").read_text())


def test_version_for_takes_the_tag_without_its_v():
    assert vsix.version_for("v0.21.0", "0.0.0-dev") == "0.21.0"


def test_version_for_without_a_tag_is_the_committed_version():
    assert vsix.version_for("", "0.0.0-dev") == "0.0.0-dev"


@pytest.mark.parametrize("tag", ["v0.21", "0.21.0", "v0.21.0-rc1", "v0.21.0 "])
def test_version_for_refuses_a_near_miss_tag(tag):
    with pytest.raises(vsix.VersionRefused, match="is no release tag vX.Y.Z"):
        vsix.version_for(tag, "0.0.0-dev")


def test_a_good_vsix_is_green_and_records_its_digest(product):
    _vsix(product / "build/ext.vsix", "0.21.0")
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 0
    record = _record(product)
    assert record["verdict"] == 0
    assert record["runs"][0]["reference"] == "build/ext.vsix"
    assert record["runs"][0]["id"] == "sha256:" + hashlib.sha256((product / "build/ext.vsix").read_bytes()).hexdigest()


def test_without_a_tag_the_committed_version_is_expected(product):
    _vsix(product / "build/ext.vsix", "0.0.0-dev")
    assert vsix.check("ext", results="checked") == 0
    assert _record(product)["runs"][0]["version"] == "0.0.0-dev"


def test_another_version_is_red_with_its_own_sentence(product, capsys):
    _vsix(product / "build/ext.vsix", "0.20.0")
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 1
    assert "says version '0.20.0', and '0.21.0' was expected" in capsys.readouterr().err


def test_a_vsix_without_main_is_red_with_its_own_sentence(product, capsys):
    _vsix(product / "build/ext.vsix", "0.21.0", main=False)
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 1
    assert "the `main` its package.json names" in capsys.readouterr().err


def test_a_vsix_without_engines_is_red(product, capsys):
    _vsix(product / "build/ext.vsix", "0.21.0", engines=False)
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 1
    assert "declares no `engines.vscode`" in capsys.readouterr().err


def test_a_file_that_is_no_zip_is_red_with_its_own_sentence(product, capsys):
    (product / "build/ext.vsix").write_text("not a zip", encoding="utf-8")
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 1
    assert "is not a zip archive, so it is no VSIX" in capsys.readouterr().err


def test_an_identity_that_disagrees_is_red(product, capsys):
    _vsix(product / "build/ext.vsix", "0.21.0", identity_version="0.20.0")
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 1
    assert "Identity says Version" in capsys.readouterr().err


def test_a_missing_vsix_writes_no_record_and_says_what_builds_it(product, capsys):
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 1
    assert "build:vsix-pack" in capsys.readouterr().err
    assert not (product / "build/ext-check.json").exists()


def test_a_red_check_writes_its_verdict(product):
    _vsix(product / "build/ext.vsix", "0.20.0")
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 1
    record = _record(product)
    assert record["verdict"] == 1
    assert record["runs"][0]["problems"]


def test_an_earlier_record_is_removed_before_any_refusal(product):
    (product / "build/ext-check.json").write_text('{"verdict": 0}', encoding="utf-8")
    assert vsix.check("ext", tag="v0.21", results="checked") == 1
    assert not (product / "build/ext-check.json").exists()


def test_a_refused_tag_writes_no_record(product, capsys):
    _vsix(product / "build/ext.vsix", "0.21.0")
    assert vsix.check("ext", tag="0.21.0", results="checked") == 1
    assert "is no release tag vX.Y.Z" in capsys.readouterr().err
    assert not (product / "build/ext-check.json").exists()


def test_an_unknown_entry_lists_the_declared_ones(product, capsys):
    assert vsix.check("nope", results="checked") == 1
    assert "declared are: checked, ext" in capsys.readouterr().err


def test_a_source_without_package_json_is_a_refusal_not_a_green(product, capsys):
    (product / "src/ext/package.json").unlink()
    _vsix(product / "build/ext.vsix", "0.0.0-dev")
    assert vsix.check("ext", results="checked") == 1
    assert "package.json does not exist" in capsys.readouterr().err
    assert not (product / "build/ext-check.json").exists()
