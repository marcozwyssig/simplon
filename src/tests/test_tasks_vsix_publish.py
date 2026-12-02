"""`release:open-vsx` (si#549): the checked .vsix published to Open VSX with the extension's pinned `ovsx`, read back.

The order of the checks is the subject: every refusal happens before a container starts, the lookup happens
before the token is asked for (so a dry run needs none), and the token reaches only the `ovsx publish` line,
by name. Nothing here needs a docker daemon or the network: `run_container` is a recorder, and
`openvsx.lookup` / `openvsx.visible` are replaced by callables returning real `Lookup` values (the network
side is `test_openvsx.py`'s). The evidence is real: `vsix.check` writes the record and `results.guarded`
reads it, as `release:homebrew-tap`'s tests do.
"""
import hashlib
import json
import zipfile
from types import SimpleNamespace

import pytest

from simplon.adapters.openvsx import Lookup, State
from simplon.manifest import context, results
from simplon.manifest.context import ProductContext
from simplon.tasks import vsix

_DIGEST = "a" * 64

_MANIFEST = f"""
product: demo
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


def _vsix(path, version, extra=""):
    package = {"name": "firn", "publisher": "zwyssig", "version": version,
               "engines": {"vscode": "^1.90.0"}, "main": "./out/extension.js"}
    identity = (f'<PackageManifest xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011"><Metadata>'
                f'<Identity Id="firn" Publisher="zwyssig" Version="{version}"/></Metadata></PackageManifest>')
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("extension.vsixmanifest", identity)
        archive.writestr("extension/package.json", json.dumps(package))
        archive.writestr("extension/out/extension.js", extra)


def _sha(product):
    return hashlib.sha256((product / "build/ext.vsix").read_bytes()).hexdigest()


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product with a 0.21.0 .vsix, a green `test:vsix` record naming its bytes, OVSX_PAT set, Open VSX
    answering ABSENT then PRESENT with these bytes, and docker replaced so nothing runs."""
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "src" / "ext").mkdir(parents=True)
    (tmp_path / "src" / "ext" / "package.json").write_text(json.dumps(_PACKAGE), encoding="utf-8")
    (tmp_path / "build").mkdir()
    _vsix(tmp_path / "build/ext.vsix", "0.21.0")
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 0
    monkeypatch.setattr(vsix.docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(vsix.docker, "user_args", lambda: ["-u", "1000:1000"])
    monkeypatch.setenv("OVSX_PAT", "RECOGNISABLE")
    registry = SimpleNamespace(lookup=Lookup(State.ABSENT), visible=Lookup(State.PRESENT, sha256=_sha(tmp_path)),
                               asked=[], polled=[])

    def _lookup(namespace, name, version, **kw):
        registry.asked.append((namespace, name, version))
        return registry.lookup

    def _visible(namespace, name, version, **kw):
        registry.polled.append((namespace, name, version, kw.get("limit")))
        return registry.visible

    monkeypatch.setattr(vsix.openvsx, "lookup", _lookup)
    monkeypatch.setattr(vsix.openvsx, "visible", _visible)
    registry.root = tmp_path
    return registry


def _recorder(monkeypatch, root, *, installs_ovsx=True, rc_of=lambda line: 0):
    seen: list[list[str]] = []

    def _run(line, name, **kw):
        seen.append(list(line))
        if "npm" in line and "ci" in line and installs_ovsx:
            ovsx = root / "src/ext/node_modules/.bin/ovsx"
            ovsx.parent.mkdir(parents=True, exist_ok=True)
            ovsx.write_text("", encoding="utf-8")
        return SimpleNamespace(rc=rc_of(line))

    monkeypatch.setattr(vsix.docker, "run_container", _run)
    return seen


@pytest.fixture
def lines(monkeypatch, product):
    return _recorder(monkeypatch, product.root)


def _said(capsys):
    seen = capsys.readouterr()
    return seen.out + seen.err


def _publish(**kw):
    kw.setdefault("tag", "v0.21.0")
    return results.guarded(("checked",), lambda: vsix.publish("ext", **kw))


def _published(lines):
    return [line for line in lines if "publish" in line and "ovsx" in line]


def test_publish_refuses_bytes_the_evidence_did_not_check(product, lines, capsys):
    checked = "sha256:" + _sha(product.root)
    _vsix(product.root / "build/ext.vsix", "0.21.0", extra="// repacked after the check")
    assert _publish() == 1
    said = _said(capsys)
    assert checked in said and "sha256:" + _sha(product.root) in said
    assert lines == [] and product.asked == []


def test_publish_refuses_without_evidence_bound(product, lines, capsys):
    assert vsix.publish("ext", tag="v0.21.0") == 1
    assert "no evidence bound" in _said(capsys)
    assert lines == [] and product.asked == []


def test_publish_refuses_an_empty_tag(product, lines, capsys):
    assert _publish(tag="") == 1
    assert "no development build reaches a registry" in _said(capsys)
    assert lines == [] and product.asked == []


def test_publish_refuses_a_package_of_another_version(product, lines, capsys):
    assert _publish(tag="v0.22.0") == 1
    assert "'0.22.0' was expected" in _said(capsys)
    assert lines == [] and product.asked == []


def test_publish_refuses_when_the_lookup_has_no_answer(product, lines, capsys):
    product.lookup = Lookup(State.UNKNOWN, reason="https://open-vsx.org/api/zwyssig/firn/0.21.0 answered HTTP 503")
    assert _publish() == 1
    assert "answered HTTP 503" in _said(capsys)
    assert lines == []


def test_a_version_already_there_with_these_bytes_is_present(product, lines, capsys):
    product.lookup = Lookup(State.PRESENT, sha256=_sha(product.root))
    assert _publish() == 0
    assert "present, nothing to do" in _said(capsys)
    assert lines == []


def test_a_version_already_there_with_other_bytes_is_refused(product, lines, capsys):
    product.lookup = Lookup(State.PRESENT, sha256="b" * 64)
    assert _publish() == 1
    said = _said(capsys)
    assert "sha256:" + "b" * 64 in said and "sha256:" + _sha(product.root) in said
    assert lines == []


@pytest.mark.parametrize("token", [None, ""])
def test_a_real_publish_without_the_token_starts_nothing(product, lines, capsys, monkeypatch, token):
    if token is None:
        monkeypatch.delenv("OVSX_PAT")
    else:
        monkeypatch.setenv("OVSX_PAT", token)
    assert _publish() == 1
    assert "OVSX_PAT" in _said(capsys)
    assert lines == []


def test_a_dry_run_needs_no_token_and_publishes_nothing(product, lines, capsys, monkeypatch):
    monkeypatch.delenv("OVSX_PAT")
    assert _publish(dry_run=True) == 0
    assert "would publish zwyssig.firn 0.21.0" in _said(capsys)
    assert product.asked == [("zwyssig", "firn", "0.21.0")]
    assert _published(lines) == [] and product.polled == []


def test_the_token_reaches_only_the_publish_line_by_name(product, lines):
    assert _publish() == 0
    ci, publish = lines
    assert ci[-3:] == ["npm", "ci", "--ignore-scripts"] and "OVSX_PAT" not in ci
    assert publish[publish.index("OVSX_PAT") - 1] == "-e"
    assert publish[-6:] == ["npx", "--no-install", "ovsx", "publish", "--packagePath", "/work/build/ext.vsix"]
    assert not any("OVSX_PAT=" in arg or "RECOGNISABLE" in arg for line in lines for arg in line)
    assert all("-i" not in line and "--interactive" not in line for line in lines)


def test_a_missing_ovsx_names_the_devdependency(product, monkeypatch, capsys):
    seen = _recorder(monkeypatch, product.root, installs_ovsx=False)
    assert _publish() == 1
    said = _said(capsys)
    assert "ovsx" in said and "devDependenc" in said
    assert _published(seen) == []


def test_a_publish_then_visible_with_the_digest_is_green(product, lines, capsys):
    assert _publish() == 0
    assert product.polled == [("zwyssig", "firn", "0.21.0", vsix.READBACK_LIMIT)]
    assert "sha256:" + _sha(product.root) in _said(capsys)


def test_a_publish_not_visible_in_time_is_red_with_its_sentence(product, lines, capsys):
    product.visible = Lookup(State.ABSENT)
    assert _publish() == 1
    assert "published (ovsx rc 0) but not visible after 300 s; rerun this job to confirm" in _said(capsys)


def test_a_registry_with_no_answer_at_the_limit_is_red_with_its_reason(product, lines, capsys):
    product.visible = Lookup(State.UNKNOWN, reason="https://open-vsx.org/api/zwyssig/firn/0.21.0 answered HTTP 503")
    assert _publish() == 1
    said = _said(capsys)
    assert "published (ovsx rc 0) but not visible after 300 s; rerun this job to confirm" in said
    assert "(last answer: https://open-vsx.org/api/zwyssig/firn/0.21.0 answered HTTP 503)" in said


def test_a_tree_another_uid_owns_is_refused_once_and_publishes_nothing(product, lines, monkeypatch, capsys):
    monkeypatch.setattr(vsix.docker, "ownership_fault", lambda paths, root: "build/ is owned by uid 1234")
    assert _publish() == 1
    said = _said(capsys)
    assert "build/ is owned by uid 1234; nothing was published" in said and "failed with" not in said
    assert lines == [] and product.polled == []


def test_a_publish_visible_with_other_bytes_is_red(product, lines, capsys):
    product.visible = Lookup(State.PRESENT, sha256="c" * 64)
    assert _publish() == 1
    said = _said(capsys)
    assert "sha256:" + "c" * 64 in said and "sha256:" + _sha(product.root) in said


def test_a_failed_ovsx_publish_is_red_and_skips_the_read_back(product, monkeypatch, capsys):
    _recorder(monkeypatch, product.root, rc_of=lambda line: 4 if "ovsx" in line and "publish" in line else 0)
    assert _publish() == 4
    said = _said(capsys)
    assert "ovsx publish failed with 4" in said and "was not published" not in said
    assert "rerunning this job confirms it rather than publishing again" in said
    assert product.polled == []


def test_the_publish_path_installs_without_running_install_scripts(product, lines):
    assert _publish() == 0
    assert lines[0][-3:] == ["npm", "ci", "--ignore-scripts"]


def test_bytes_swapped_while_installing_are_not_published(product, monkeypatch, capsys):
    checked = "sha256:" + _sha(product.root)
    seen: list[list[str]] = []

    def _run(line, name, **kw):
        seen.append(list(line))
        if "ci" in line and "npm" in line:
            ovsx = product.root / "src/ext/node_modules/.bin/ovsx"
            ovsx.parent.mkdir(parents=True, exist_ok=True)
            ovsx.write_text("", encoding="utf-8")
            _vsix(product.root / "build/ext.vsix", "0.21.0", extra="// swapped during npm ci")
        return SimpleNamespace(rc=0)

    monkeypatch.setattr(vsix.docker, "run_container", _run)
    assert _publish() == 1
    said = _said(capsys)
    assert checked in said and "sha256:" + _sha(product.root) in said and "nothing was published" in said
    assert _published(seen) == [] and product.polled == []
