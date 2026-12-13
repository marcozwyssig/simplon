"""si#1122 (Marco, 2026-12-12): `release:open-vsx` publishes to one Open VSX server per release, chosen by the product.

Without `open_vsx:` on the `kind: vsix` entry: open-vsx.org with OVSX_PAT, as before. With it: the server a literal
`url:` or the variable `url_from:` names, and the token in the secret `token_from:` names; the lookup,
`--registryUrl` and the read-back all ask that one server.

THE STUB AND ITS LIMITS. The publish tests run the real `openvsx.lookup` and `openvsx.visible` against a real HTTP
server on 127.0.0.1 that answers Open VSX's two read paths the way open-vsx.org was measured to (si#549:
`/api/{namespace}/{name}/{version}` with `files.sha256`, a 302, the bare digest). What it does NOT do: it is no
Open VSX - no `ovsx publish` reaches it, because the container line is recorded, not run (no docker here). The
recorder stands in for the upload by making the stub hold the file's digest when it sees the publish line, so
what is measured is that the lookup and the read-back ask the named server, which paths, and what the line
carries; that `ovsx` itself honours `--registryUrl` against a real server is not measured here. It speaks
http to a loopback host, which the read-back's scheme rule allows for exactly this reason; a manifest's URL is
held to the same rule.
"""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from simplon.manifest import context, results
from simplon.manifest.context import ProductContext
from simplon.model import artifactschema
from simplon.tasks import vsix
from test_tasks_vsix_publish import _DIGEST, _PACKAGE, _git, _said, _sha, _vsix


class _Server(ThreadingHTTPServer):
    held: str
    asked: list[str]


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_GET(self) -> None:  # noqa: N802
        self.server.asked.append(self.path)
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        if self.path == "/api/zwyssig/firn/0.21.0" and self.server.held:
            status, body, headers = 200, json.dumps({"files": {"sha256": base + "/sha"}}).encode(), {}
        elif self.path == "/sha" and self.server.held:
            status, body, headers = 302, b"", {"Location": base + "/digest"}
        elif self.path == "/digest" and self.server.held:
            status, body, headers = 200, (self.server.held + "\n").encode(), {}
        else:
            status, body, headers = 404, b"", {}
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[tuple[_Server, str]]:
    srv = _Server(("127.0.0.1", 0), _Handler)
    srv.held, srv.asked = "", []
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield srv, f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def _manifest(registry: str) -> str:
    return f"""
product: demo
artifacts:
  ext:
    kind: vsix
    path: build/ext.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
{registry}
  checked:
    kind: test-result
    path: build/ext-check.json
"""


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """`write(registry)` makes the product of test_tasks_vsix_publish with that `open_vsx:` line: a committed
    extension, a checked 0.21.0 .vsix, docker replaced by a recorder. The host holds open-vsx.org's OVSX_PAT."""
    monkeypatch.setattr(context, "_current", ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))
    (tmp_path / "src" / "ext").mkdir(parents=True)
    (tmp_path / "src" / "ext" / "package.json").write_text(json.dumps(_PACKAGE), encoding="utf-8")
    (tmp_path / "src" / "ext" / "package-lock.json").write_text("{}\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "src")
    _git(tmp_path, "commit", "-qm", "the extension as committed")
    (tmp_path / "build").mkdir()
    _vsix(tmp_path / "build/ext.vsix", "0.21.0")
    (tmp_path / "demo.yaml").write_text(_manifest(""), encoding="utf-8")
    assert vsix.check("ext", tag="v0.21.0", results="checked") == 0
    monkeypatch.setattr(vsix.docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(vsix.docker, "user_args", lambda: ["-u", "1000:1000"])
    monkeypatch.setattr(vsix, "READBACK_LIMIT", 1)  # one read-back, so a wrong server is red at once
    monkeypatch.setenv("OVSX_PAT", "OPEN-VSX-ORG-TOKEN")
    for name in ("OVSX_REGISTRY_URL", "ZW_OVSX_PAT"):
        monkeypatch.delenv(name, raising=False)
    state = SimpleNamespace(root=tmp_path, lines=[], tokens=[], server=None)

    def _run(line, name, **kw):
        state.lines.append(list(line))
        if "npm" in line and "ci" in line:
            ovsx = tmp_path / "src/ext/node_modules/.bin/ovsx"
            ovsx.parent.mkdir(parents=True, exist_ok=True)
            ovsx.write_text("", encoding="utf-8")
        if "publish" in line and "ovsx" in line:
            state.tokens.append(os.environ.get("OVSX_PAT"))
            if state.server is not None:  # the upload, as far as the stub can stand in for it
                state.server.held = _sha(tmp_path)
        return SimpleNamespace(rc=0)

    monkeypatch.setattr(vsix.docker, "run_container", _run)

    def write(registry: str) -> SimpleNamespace:
        (tmp_path / "demo.yaml").write_text(_manifest(registry), encoding="utf-8")
        return state

    return write


def _publish(**kw):
    kw.setdefault("tag", "v0.21.0")
    return results.guarded(("checked",), lambda: vsix.publish("ext", **kw))


def _published(lines):
    return [line for line in lines if "publish" in line and "ovsx" in line]


# --- the entry's `open_vsx:` -------------------------------------------------------------------------------------

def _entry(table):
    return artifactschema.VsixEntry.model_validate({"kind": "vsix", "open_vsx": table} if table is not None
                                                   else {"kind": "vsix"})


def test_no_open_vsx_is_open_vsx_org_with_ovsx_pat():
    assert vsix.registry_of(_entry(None), "demo.yaml") == vsix.Registry("https://open-vsx.org", "", "OVSX_PAT")


def test_url_from_and_url_each_name_the_server_with_their_own_token():
    assert vsix.registry_of(_entry({"url_from": "OVSX_REGISTRY_URL", "token_from": "ZW_OVSX_PAT"}), "w") == \
        vsix.Registry("", "OVSX_REGISTRY_URL", "ZW_OVSX_PAT")
    assert vsix.registry_of(_entry({"url": "https://vsx.example.org", "token_from": "ZW_OVSX_PAT"}), "w") == \
        vsix.Registry("https://vsx.example.org", "", "ZW_OVSX_PAT")


@pytest.mark.parametrize("table, said", [
    ({"url_from": "U", "token_from": "T", "insecure": "true"}, "`insecure:` is none of them"),
    ({"url_from": "U", "url": "https://vsx.example.org", "token_from": "T"}, "names the server twice"),
    ({"token_from": "T"}, "names no server"),
    ({}, "names no server"),
    ({"url_from": "https://vsx.example.org", "token_from": "T"}, "`url_from: https://vsx.example.org` is no variable"),
    ({"url_from": "U", "token_from": "my-pat"}, "`token_from: my-pat` is no variable name"),
    ({"url_from": "U"}, "names a server and no `token_from:`"),
    ({"url": "http://vsx.example.org", "token_from": "T"}, "http://vsx.example.org needs https"),
    ({"url": "https://", "token_from": "T"}, "https:// names no host"),
], ids=["unknown-key", "both", "neither", "empty", "url-in-url_from", "bad-token-name", "no-token", "http", "no-host"])
def test_an_open_vsx_table_that_names_no_one_server_is_refused_by_key(table, said):
    with pytest.raises(ValueError, match="demo.yaml: 'artifacts.ext': `open_vsx:`") as refused:
        vsix.registry_of(_entry(table), "demo.yaml: 'artifacts.ext'")
    assert said in str(refused.value)


@pytest.mark.parametrize("value", [None, "", "  "], ids=["unset", "empty", "blank"])
def test_an_unset_url_from_is_a_refusal_and_never_open_vsx_org(value):
    registry = vsix.Registry("", "OVSX_REGISTRY_URL", "ZW_OVSX_PAT")
    environ = {} if value is None else {"OVSX_REGISTRY_URL": value}
    with pytest.raises(ValueError, match="OVSX_REGISTRY_URL is not set") as refused:
        vsix.registry_url(registry, environ)
    assert "skips this command" in str(refused.value)


def test_url_from_is_read_and_held_to_https():
    registry = vsix.Registry("", "OVSX_REGISTRY_URL", "ZW_OVSX_PAT")
    assert vsix.registry_url(registry, {"OVSX_REGISTRY_URL": "https://vsx.example.org"}) == "https://vsx.example.org"
    with pytest.raises(ValueError, match="OVSX_REGISTRY_URL names the registry, and http://vsx.example.org needs https"):
        vsix.registry_url(registry, {"OVSX_REGISTRY_URL": "http://vsx.example.org"})


# --- the publish, against the stub ---------------------------------------------------------------------------------

_FROM = "    open_vsx: { url_from: OVSX_REGISTRY_URL, token_from: ZW_OVSX_PAT }"


def test_url_from_publishes_to_looks_up_in_and_reads_back_from_that_server(checkout, server, monkeypatch, capsys):
    # arrange
    srv, base = server
    state = checkout(_FROM)
    state.server = srv
    monkeypatch.setenv("OVSX_REGISTRY_URL", base)
    monkeypatch.setenv("ZW_OVSX_PAT", "ZW-TOKEN")

    # act
    rc = _publish()

    # assert: asked before (absent), published there, read back there with these bytes
    said = _said(capsys)
    assert rc == 0, said
    assert srv.asked[0] == "/api/zwyssig/firn/0.21.0"
    assert srv.asked[1:] == ["/api/zwyssig/firn/0.21.0", "/sha", "/digest"]
    [line] = _published(state.lines)
    assert line[-2:] == ["--registryUrl", base]
    assert f"published zwyssig.firn 0.21.0 to the Open VSX server {base} and read it back" in said

    # assert: the server's own token went to the line under the name ovsx reads, by name only, and the host's
    # open-vsx.org token is back once the line is done
    assert state.tokens == ["ZW-TOKEN"]
    assert line[line.index("OVSX_PAT") - 1] == "-e"
    assert not any("ZW-TOKEN" in arg or "OPEN-VSX-ORG-TOKEN" in arg for each in state.lines for arg in each)
    assert os.environ["OVSX_PAT"] == "OPEN-VSX-ORG-TOKEN"


def test_a_dry_run_asks_that_server_and_needs_no_token(checkout, server, monkeypatch, capsys):
    srv, base = server
    state = checkout(_FROM)
    monkeypatch.setenv("OVSX_REGISTRY_URL", base)

    assert _publish(dry_run=True) == 0

    assert srv.asked == ["/api/zwyssig/firn/0.21.0"]
    assert f"{base} does not hold it yet" in _said(capsys)
    assert _published(state.lines) == []


def test_the_same_bytes_already_on_that_server_are_present(checkout, server, monkeypatch, capsys):
    srv, base = server
    state = checkout(_FROM)
    srv.held = _sha(state.root)
    monkeypatch.setenv("OVSX_REGISTRY_URL", base)
    monkeypatch.setenv("ZW_OVSX_PAT", "ZW-TOKEN")

    assert _publish() == 0

    assert f"is on the Open VSX server {base} with these bytes" in _said(capsys)
    assert state.lines == []


def test_url_from_unset_publishes_nothing_and_asks_no_one(checkout, server, capsys):
    srv, _ = server
    state = checkout(_FROM)

    assert _publish(dry_run=True) == 1

    said = _said(capsys)
    assert "OVSX_REGISTRY_URL is not set" in said and "nothing was published" in said
    assert srv.asked == [] and state.lines == []


def test_the_server_s_token_is_asked_for_by_its_own_name(checkout, server, monkeypatch, capsys):
    # OVSX_PAT is set on the host and is open-vsx.org's: it does not stand in for the server's own token
    _, base = server
    state = checkout(_FROM)
    monkeypatch.setenv("OVSX_REGISTRY_URL", base)

    assert _publish() == 1

    assert "ZW_OVSX_PAT is not set" in _said(capsys)
    assert _published(state.lines) == []


def test_a_literal_url_is_that_server_too(checkout, server, monkeypatch, capsys):
    srv, base = server
    state = checkout(f"    open_vsx: {{ url: '{base}', token_from: ZW_OVSX_PAT }}")
    state.server = srv
    monkeypatch.setenv("ZW_OVSX_PAT", "ZW-TOKEN")

    assert _publish() == 0, _said(capsys)

    assert srv.asked[0] == "/api/zwyssig/firn/0.21.0"
    assert _published(state.lines)[0][-2:] == ["--registryUrl", base]


def test_without_open_vsx_the_publish_asks_open_vsx_org_with_ovsx_pat_and_no_registry_url(checkout, monkeypatch):
    # arrange: the read-back replaced, so nothing leaves this machine; what it is asked is the measurement
    state = checkout("")
    asked = []
    monkeypatch.setattr(vsix.openvsx, "lookup", lambda *a, **kw: asked.append(kw["registry"]) or
                        vsix.openvsx.Lookup(vsix.openvsx.State.ABSENT))
    monkeypatch.setattr(vsix.openvsx, "visible", lambda *a, **kw: asked.append(kw["registry"]) or
                        vsix.openvsx.Lookup(vsix.openvsx.State.PRESENT, sha256=_sha(state.root)))

    # act
    assert _publish() == 0

    # assert
    assert asked == ["https://open-vsx.org", "https://open-vsx.org"]
    [line] = _published(state.lines)
    assert "--registryUrl" not in line and line[-2:] == ["--packagePath", "/work/build/ext.vsix"]
    assert state.tokens == ["OPEN-VSX-ORG-TOKEN"]


# --- at load: every vsix entry, and the publish's `env: pass:` ------------------------------------------------------

def _load_with(registry: str, command: str = ""):
    from simplon.manifest import catalogue as catalogue_mod
    from simplon.manifest import load as manifest_mod
    text = f"""
product: app
artifacts:
  ext:
    kind: vsix
    path: build/ext.vsix
    image: node:22.12.0@sha256:{_DIGEST}
    extension: src/ext
{registry}
  ext-check: {{ kind: test-result, path: build/test/ext.json }}
""" + (f"""ci:
  build:
    commands:
      extension: {{ task: "build:vsix-pack", produces: {{ vsix: ext }} }}
  test:
    commands:
      vsix: {{ task: "test:vsix", consumes: {{ vsix: ext }}, produces: {{ test-result: ext-check }} }}
  release:
    commands:
{command}
""" if command else "")
    return manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="app.yaml")


@pytest.mark.parametrize("table, said", [
    ("{ bogus: 1 }", "`bogus:` is none of them"),
    ("{ url: 'http://evil.example', token_from: T }", "http://evil.example needs https"),
    ("{ url_from: A }", "names a server and no `token_from:`"),
], ids=["unknown-key", "http", "no-token"])
def test_a_broken_open_vsx_is_refused_at_load_with_no_command_publishing_it(table, said):
    with pytest.raises(ValueError, match=r"app.yaml: 'artifacts.ext': `open_vsx:`") as refused:
        _load_with(f"    open_vsx: {table}")
    assert said in str(refused.value)


def test_a_sound_open_vsx_loads_with_no_command_publishing_it():
    _load_with("    open_vsx: { url_from: OVSX_REGISTRY_URL, token_from: ZW_OVSX_PAT }")


_PUBLISH = ('      open-vsx: {{ task: "release:open-vsx", unattended: true, consumes: {{ vsix: ext, '
            'evidence: [ext-check] }}, env: {{ pass: [{passed}] }} }}')


@pytest.mark.parametrize("passed, missing", [
    ("ZW_OVSX_PAT", "reads OVSX_REGISTRY_URL when it runs"),
    ("OVSX_REGISTRY_URL", "reads ZW_OVSX_PAT when it runs"),
    ("OVSX_PAT", "reads OVSX_REGISTRY_URL and ZW_OVSX_PAT when it runs"),
], ids=["no-url", "no-token", "neither"])
def test_a_publish_that_does_not_pass_what_its_registry_reads_is_refused_at_load(passed, missing):
    with pytest.raises(ValueError, match="'release open-vsx' publishes 'ext'") as refused:
        _load_with("    open_vsx: { url_from: OVSX_REGISTRY_URL, token_from: ZW_OVSX_PAT }",
                   _PUBLISH.format(passed=passed))
    assert missing in str(refused.value)


def test_a_publish_that_passes_what_its_registry_reads_loads_and_open_vsx_org_asks_nothing():
    _load_with("    open_vsx: { url_from: OVSX_REGISTRY_URL, token_from: ZW_OVSX_PAT }",
               _PUBLISH.format(passed="OVSX_REGISTRY_URL, ZW_OVSX_PAT"))
    _load_with("", _PUBLISH.format(passed="OVSX_PAT"))
