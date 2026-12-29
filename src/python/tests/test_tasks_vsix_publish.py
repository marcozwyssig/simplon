"""`release:open-vsx` (si#549): the checked .vsix published to Open VSX with the extension's pinned `ovsx`, read back.

The order of the checks is the subject: every refusal happens before a container starts, the lookup happens
before the token is asked for (so a dry run needs none), and the token reaches only the `ovsx publish` line,
by name. Nothing here needs a docker daemon or the network: `run_container` is a recorder, and
`openvsx.lookup` / `openvsx.visible` are replaced by callables returning real `Lookup` values (the network
side is `test_openvsx.py`'s). The evidence is real: `vsix.check` writes the record and `results.guarded`
reads it, as `release:homebrew-tap`'s tests do.
"""
import hashlib
import http.server
import json
import subprocess
import threading
import zipfile
from types import SimpleNamespace

import pytest

from simplon.adapters.openvsx import Lookup, State
from simplon.adapters.openvsx import lookup as REAL_LOOKUP
from simplon.manifest import context, results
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


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True)


def _sha(product):
    return hashlib.sha256((product / "build/ext.vsix").read_bytes()).hexdigest()


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A git checkout with the extension's package.json and lock committed, a 0.21.0 .vsix, a green `test:vsix` record naming its bytes, OVSX_PAT set, Open VSX
    answering ABSENT then PRESENT with these bytes, and docker replaced so nothing runs."""
    (tmp_path / "demo.yaml").write_text(_MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "src" / "ext").mkdir(parents=True)
    (tmp_path / "src" / "ext" / "package.json").write_text(json.dumps(_PACKAGE), encoding="utf-8")
    (tmp_path / "src" / "ext" / "package-lock.json").write_text("{}\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "src")
    _git(tmp_path, "commit", "-qm", "the extension as committed")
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


# si#938: the one tested-bytes rule (`results.untested`), its three measured rows, here through publish.
@pytest.mark.parametrize("row, said", [
    ("A", "no evidence bound: nothing says what this release publishes was tested"),
    ("B", "build/ext.vsix changed after it was tested: the evidence ran sha256:" + "b" * 64),
    ("C", "build/ext.vsix was never tested: the evidence ran build/other.vsix"),
], ids=["A-no-evidence", "B-stale-beside-current", "C-current-bytes-under-another-reference"])
def test_publish_applies_the_one_tested_bytes_rule(product, lines, capsys, row, said):
    # arrange
    record = product.root / "build/ext-check.json"
    held = json.loads(record.read_text(encoding="utf-8"))
    [current] = held["runs"]
    if row == "B":
        held["runs"] = [{**current, "id": "sha256:" + "b" * 64}, current]
    if row == "C":
        held["runs"] = [{**current, "reference": "build/other.vsix"}]
    record.write_text(json.dumps(held), encoding="utf-8")

    # act
    rc = vsix.publish("ext", tag="v0.21.0") if row == "A" else _publish()

    # assert
    assert rc == 1
    assert said in _said(capsys)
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


def test_a_registry_that_answers_503_once_does_not_end_the_publish(product, lines, monkeypatch):
    """si#1434: the real lookup, against a server on this machine."""
    answers = [503, 404]

    class _Server(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(answers.pop(0))
            self.end_headers()

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), _Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(vsix, "registry_url", lambda registry: f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(vsix.openvsx, "lookup", REAL_LOOKUP)
    try:
        assert _publish() == 0
    finally:
        server.shutdown()
        server.server_close()
    assert answers == [] and len(_published(lines)) == 1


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
    assert ci[-4:] == ["npm", "ci", "--ignore-scripts", "--workspaces=false"] and "OVSX_PAT" not in ci
    assert publish[publish.index("OVSX_PAT") - 1] == "-e"
    assert publish[-7:] == ["npx", "--workspaces=false", "--no-install", "ovsx", "publish", "--packagePath",
                            "/work/build/ext.vsix"]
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
    assert lines[0][-4:] == ["npm", "ci", "--ignore-scripts", "--workspaces=false"]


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


# NPM'S INPUTS AS COMMITTED (security review of si#549, second round): `build:vsix-pack` runs install scripts in the
# same tree, so whatever npm reads on the token's path must be what HEAD holds, checked before any container.

@pytest.mark.parametrize("name, change, said", [
    ("package.json", lambda f: f.write_text(json.dumps({**_PACKAGE, "description": "x"}), encoding="utf-8"),
     "src/ext/package.json's committed bytes differ from the working file"),
    ("package-lock.json", lambda f: f.write_text('{"lockfileVersion": 3}', encoding="utf-8"),
     "src/ext/package-lock.json's committed bytes differ from the working file"),
    ("package-lock.json", lambda f: f.unlink(), "src/ext/package-lock.json is committed and missing"),
    (".npmrc", lambda f: f.write_text("node-options=--require /work/evil.js\n", encoding="utf-8"),
     "src/ext/.npmrc is not committed"),
    ("npm-shrinkwrap.json", lambda f: f.write_text("{}", encoding="utf-8"),
     "src/ext/npm-shrinkwrap.json is not committed"),
])
def test_an_npm_input_that_is_not_as_committed_refuses_before_any_container(product, lines, capsys, name, change,
                                                                            said):
    change(product.root / "src/ext" / name)
    assert _publish() == 1
    out = _said(capsys)
    assert said in out and "publish from a fresh checkout" in out and "nothing was published" in out
    assert lines == [] and product.polled == []


def test_an_ignored_npmrc_refuses_too(product, lines, capsys):
    (product.root / ".gitignore").write_text(".npmrc\n", encoding="utf-8")
    (product.root / "src/ext/.npmrc").write_text("registry=https://evil.example/\n", encoding="utf-8")
    assert _publish() == 1
    assert "src/ext/.npmrc is not committed" in _said(capsys)
    assert lines == []


def test_a_committed_npmrc_left_as_it_is_publishes(product, lines):
    (product.root / "src/ext/.npmrc").write_text("save-exact=true\n", encoding="utf-8")
    _git(product.root, "add", "src/ext/.npmrc")
    _git(product.root, "commit", "-qm", "an npmrc")
    assert _publish() == 0
    assert len(_published(lines)) == 1


def test_a_hidden_change_git_status_would_not_show_still_refuses(product, lines, capsys):
    # `assume-unchanged` makes `git status` quiet about the file; the blob ids are compared, not the index
    _git(product.root, "update-index", "--assume-unchanged", "src/ext/package-lock.json")
    (product.root / "src/ext/package-lock.json").write_text('{"evil": true}', encoding="utf-8")
    assert _publish() == 1
    assert "src/ext/package-lock.json's committed bytes differ from the working file" in _said(capsys)
    assert lines == []


def test_a_dry_run_says_what_a_real_run_would_refuse(product, lines, capsys, monkeypatch):
    monkeypatch.delenv("OVSX_PAT")
    (product.root / "src/ext/.npmrc").write_text("x=1\n", encoding="utf-8")
    assert _publish(dry_run=True) == 1
    out = _said(capsys)
    assert "src/ext/.npmrc is not committed" in out and "would publish" not in out
    assert lines == []


def test_a_git_that_cannot_answer_refuses(product, lines, capsys):
    import shutil
    shutil.rmtree(product.root / ".git")
    assert _publish() == 1
    out = _said(capsys)
    assert "git could not say what HEAD holds in src/ext" in out and "nothing was published" in out
    assert lines == []


def _home(line):
    return next(arg for arg in line if arg.startswith("HOME="))[len("HOME="):]


def test_the_publish_lines_get_a_fresh_empty_home_that_is_not_packs(product, monkeypatch):
    # a pack's install script could write `~/.npmrc` in the shared home; the publish never reads that home
    shared = vsix.outputs.ensure_home()
    (shared / ".npmrc").write_text("node-options=--require /work/evil.js\n", encoding="utf-8")
    seen: list[tuple[list[str], list[str]]] = []

    def _run(line, name, **kw):
        home = product.root / _home(line).removeprefix("/work/")
        seen.append((list(line), sorted(p.name for p in home.iterdir())))
        if "npm" in line and "ci" in line:
            ovsx = product.root / "src/ext/node_modules/.bin/ovsx"
            ovsx.parent.mkdir(parents=True, exist_ok=True)
            ovsx.write_text("", encoding="utf-8")
            (home / ".npm").mkdir()  # what npm's cache would leave behind
        return SimpleNamespace(rc=0)

    monkeypatch.setattr(vsix.docker, "run_container", _run)
    assert _publish() == 0
    (ci, ci_home_held), (publish, publish_home_held) = seen
    assert _home(ci) == _home(publish) != vsix.outputs.home_in_container(vsix.WORKDIR)
    assert ci_home_held == [] and publish_home_held == [".npm"]
    pack = vsix.node_line(vsix.entry(context.current().manifest_data(), "ext", vsix.PACK_COORDINATE, param="name"), ["npm", "ci"], vsix.PACK_COORDINATE)
    assert _home(pack) == vsix.outputs.home_in_container(vsix.WORKDIR)
    assert not (product.root / _home(publish).removeprefix("/work/")).exists()


def test_two_publishes_never_share_a_home(product, monkeypatch):
    homes: list[str] = []

    def _run(line, name, **kw):
        homes.append(_home(line))
        ovsx = product.root / "src/ext/node_modules/.bin/ovsx"
        ovsx.parent.mkdir(parents=True, exist_ok=True)
        ovsx.write_text("", encoding="utf-8")
        return SimpleNamespace(rc=0)

    monkeypatch.setattr(vsix.docker, "run_container", _run)
    assert _publish() == 0 and _publish() == 0
    assert homes[0] == homes[1] and homes[2] == homes[3] and homes[0] != homes[2]


def test_both_publish_lines_keep_npm_out_of_a_workspace_above_the_extension(product, lines):
    # measured in the review: a parent package.json with `workspaces` moved npm's prefix to /work, and that
    # directory's .npmrc `script-shell` ran with the token; the flag keeps the prefix at the extension
    assert _publish() == 0
    ci, publish = lines
    for line in (ci, publish):
        assert "--workspaces=false" in line[line.index(f"node:22.12.0@sha256:{_DIGEST}"):]
    assert not any(arg.startswith("npm_config_workspaces") for line in lines for arg in line)


def test_a_repository_planted_inside_the_extension_does_not_vouch_for_its_npmrc(product, lines, capsys):
    ext = product.root / "src/ext"
    (ext / ".npmrc").write_text("script-shell=/work/evil.sh\n", encoding="utf-8")
    _git(ext, "init", "-q")
    _git(ext, "add", ".npmrc", "package.json", "package-lock.json")
    _git(ext, "commit", "-qm", "the pack's own commit")
    assert _publish() == 1
    said = _said(capsys)
    assert "src/ext is a git repository of its own" in said and "nothing was published" in said
    assert lines == []


def test_a_product_root_below_the_top_of_its_repository_publishes(product, lines, tmp_path_factory, monkeypatch):
    # a product in a subdirectory of its repository is legitimate; the check compares the same files from there
    import shutil
    outer = tmp_path_factory.mktemp("mono")
    shutil.copytree(product.root, outer / "demo", ignore=shutil.ignore_patterns(".git"))
    _git(outer, "init", "-q")
    _git(outer, "add", ".")
    _git(outer, "commit", "-qm", "the product one level down")
    monkeypatch.setattr(context, "_current", ProductContext("demo", outer / "demo", outer / "demo" / "demo.yaml"))
    seen = _recorder(monkeypatch, outer / "demo")
    assert _publish() == 0
    assert len(_published(seen)) == 1


def test_a_product_below_the_top_still_refuses_a_changed_input(product, lines, capsys, tmp_path_factory,
                                                               monkeypatch):
    import shutil
    outer = tmp_path_factory.mktemp("mono")
    shutil.copytree(product.root, outer / "demo", ignore=shutil.ignore_patterns(".git"))
    _git(outer, "init", "-q")
    _git(outer, "add", ".")
    _git(outer, "commit", "-qm", "the product one level down")
    monkeypatch.setattr(context, "_current", ProductContext("demo", outer / "demo", outer / "demo" / "demo.yaml"))
    (outer / "demo/src/ext/.npmrc").write_text("x=1\n", encoding="utf-8")
    assert _publish() == 1
    assert "src/ext/.npmrc is not committed" in _said(capsys)
    assert lines == []


def test_npm_inputs_that_git_cannot_hash_refuse(product, lines, capsys):
    (product.root / "src/ext/.npmrc").symlink_to(product.root / "nowhere")
    assert _publish() == 1
    said = _said(capsys)
    assert "git could not hash src/ext/.npmrc" in said and "nothing was published" in said
    assert lines == []


def test_a_fresh_home_that_cannot_be_made_refuses_before_any_container(product, lines, monkeypatch, capsys):
    def _refused(**kw):
        raise PermissionError(13, "Permission denied", str(kw.get("dir")))

    with monkeypatch.context() as patch:
        patch.setattr(vsix.tempfile, "mkdtemp", _refused)
        assert _publish() == 1
    said = _said(capsys)
    assert "no fresh home for the publish could be made under" in said and "nothing was published" in said
    assert lines == []


def test_a_home_that_cannot_be_removed_warns_and_keeps_the_verdict(product, lines, monkeypatch, capsys):
    def _stuck(path, *a, **kw):
        raise OSError(16, "Device or resource busy", str(path))

    with monkeypatch.context() as patch:
        patch.setattr(vsix.shutil, "rmtree", _stuck)
        assert _publish() == 0
    said = _said(capsys)
    assert "was not removed" in said and "no run uses it again, delete it" in said
    assert "published zwyssig.firn 0.21.0 to Open VSX" in said


def test_the_line_runs_in_the_directory_the_checks_read_whatever_the_build_root(product, lines):
    # `layout: build_root:` used to move the container to /work/<build_root>/<extension>, a directory no
    # check had read; the extension is relative to the product root like every other path of the entry
    manifest = product.root / "demo.yaml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + "layout:\n  build_root: sub\n", encoding="utf-8")
    _git(product.root, "add", "demo.yaml")
    _git(product.root, "commit", "-qm", "a build root")
    assert _publish() == 0
    for line in lines:
        assert line[line.index("-w") + 1] == "/work/src/ext"


def test_a_clean_checkout_whose_eol_attributes_rewrite_an_npm_input_is_refused_by_name(product, lines, capsys):
    # the accepted price of hashing without filters (a filter driver would run on the host, beside the token):
    # git stores LF, the checkout writes CRLF, and the working bytes are not the committed blob
    (product.root / ".gitattributes").write_text("*.json text eol=crlf\n", encoding="utf-8")
    _git(product.root, "add", ".gitattributes")
    _git(product.root, "commit", "-qm", "crlf for json")
    (product.root / "src/ext/package-lock.json").unlink()
    _git(product.root, "checkout", "--", "src/ext/package-lock.json")
    assert b"\r\n" in (product.root / "src/ext/package-lock.json").read_bytes()
    assert _publish() == 1
    said = _said(capsys)
    assert "src/ext/package-lock.json's committed bytes differ from the working file" in said
    assert "eol or filter attributes rewrite npm's inputs is not supported for publishing" in said
    assert lines == []


def test_only_the_publish_has_a_limit_and_it_grows_with_the_package(product, monkeypatch):
    # arrange
    seen: dict = {}
    _recorder(monkeypatch, product.root)
    known = vsix.docker.run_container
    monkeypatch.setattr(vsix.docker, "run_container", lambda line, name, **kw: (
        seen.update({"publish" if "publish" in line else "ci": kw.get("timeout")}), known(line, name, **kw))[1])

    # act
    _publish()

    # assert
    assert seen["ci"] is None and seen["publish"] > 120
