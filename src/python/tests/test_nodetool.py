"""Unit tests for the Node gate (si#921): the declared version, the archive names, and what `ensure` decides.

The download is a stand-in that serves a SHASUMS256.txt and a real .tar.xz shaped like Node's (a top-level
`node-v<ver>-<os>-<arch>/` holding bin/node, bin/npm -> ../lib/node_modules/npm/bin/npm-cli.js), and refuses a
digest that is not the listed one, as `fetch.download` does. Its limit: it confirms the layout written
here; the real release is checked by hand in the task report.
"""
import hashlib
import io
import os
import tarfile

import pytest

from simplon.adapters import fetch, hostinstall, nodetool
from simplon.adapters.hostinstall import State
from simplon.manifest import context

VERSION = "26.13.0"
NAME = f"node-v{VERSION}-linux-x64.tar.xz"
TOP = NAME.removesuffix(".tar.xz")


@pytest.fixture(autouse=True)
def _product_context(tmp_path, monkeypatch):
    monkeypatch.setattr(context, "_current", context.ProductContext("cleon", tmp_path, tmp_path / "cleon.yaml"))


# --- declared_version -------------------------------------------------------------------------------

def test_declared_version_happy_path():
    assert nodetool.declared_version({"node": {"version": "26.13.0"}}, ("node",), "p.yaml") == "26.13.0"


def test_not_declared_is_none():
    assert nodetool.declared_version({}, ("gh",), "p.yaml") is None


def test_declared_without_a_version_is_refused():
    with pytest.raises(ValueError, match="p.yaml.*node: \\{ version"):
        nodetool.declared_version({}, ("node",), "p.yaml")
    with pytest.raises(ValueError, match="node: \\{ version"):
        nodetool.declared_version({"node": {}}, ("node",), "p.yaml")


def test_a_section_without_the_toolchain_is_refused():
    with pytest.raises(ValueError, match="not in `toolchains:`"):
        nodetool.declared_version({"node": {"version": "26.13.0"}}, ("gh",), "p.yaml")


@pytest.mark.parametrize("bad", ["26", "26.13", "v26.13.0", "26.13.0-rc1", 26, 26.13])
def test_a_version_that_is_not_x_y_z_is_refused(bad):
    with pytest.raises(ValueError, match="x.y.z"):
        nodetool.declared_version({"node": {"version": bad}}, ("node",), "p.yaml")


# --- archive names ----------------------------------------------------------------------------------

@pytest.mark.parametrize("system, machine, name", [
    ("Linux", "x86_64", "node-v1.2.3-linux-x64.tar.xz"),
    ("Linux", "aarch64", "node-v1.2.3-linux-arm64.tar.xz"),
    ("Darwin", "arm64", "node-v1.2.3-darwin-arm64.tar.xz"),
    ("Darwin", "x86_64", "node-v1.2.3-darwin-x64.tar.xz"),
])
def test_archive_names(system, machine, name):
    assert nodetool.archive_name("1.2.3", system, machine) == name


@pytest.mark.parametrize("system, machine", [("Windows", "AMD64"), ("Linux", "riscv64"), ("FreeBSD", "x86_64")])
def test_no_archive_for_other_hosts(system, machine):
    assert nodetool.archive_name("1.2.3", system, machine) is None


# --- ensure -----------------------------------------------------------------------------------------

def _script(version: str) -> bytes:
    return f"#!/bin/sh\necho 'v{version}'\n".encode()


def _tarball(version=VERSION, members=("bin/node",), extra=()) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:xz") as tar:
        for member in members:
            data = _script(version)
            info = tarfile.TarInfo(f"{TOP}/{member}")
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
        cli = b"// npm"
        info = tarfile.TarInfo(f"{TOP}/lib/node_modules/npm/bin/npm-cli.js")
        info.size, info.mode = len(cli), 0o755
        tar.addfile(info, io.BytesIO(cli))
        for program, script in (("npm", "npm-cli.js"), ("npx", "npx-cli.js")):
            link = tarfile.TarInfo(f"{TOP}/bin/{program}")
            link.type, link.linkname = tarfile.SYMTYPE, f"../lib/node_modules/npm/bin/{script}"
            tar.addfile(link)
        for info, data in extra:
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _serve(monkeypatch, body: bytes, *, listed: str | None = None, line: bool = True):
    """Patch the download: SHASUMS256.txt lists `listed` (default: body's digest); the archive is refused
    when its digest is not the one asked for."""
    urls = []
    listed = listed or hashlib.sha256(body).hexdigest()
    listing = (f"{listed}  {NAME}\n" if line else "0" * 64 + "  node-v0.0.0-other.tar.xz\n").encode()

    def fake(url, dest, *, label="", sha256="", **_):
        urls.append(url)
        data = listing if url.endswith("SHASUMS256.txt") else body
        if sha256 and hashlib.sha256(data).hexdigest() != sha256:
            raise fetch.DownloadError(f"{url} is not the pinned file")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest
    monkeypatch.setattr(nodetool.fetch, "download", fake)
    return urls


def _bin(tmp_path):
    return tmp_path / "build" / "tools" / "bin"


def _ensure(**kw):
    return nodetool.ensure(VERSION, env={}, system="Linux", machine="x86_64", **kw)


def _put(tmp_path, version):
    directory = _bin(tmp_path)
    directory.mkdir(parents=True)
    node = directory / "node"
    node.write_bytes(_script(version))
    node.chmod(0o755)
    return node


def test_present_at_the_declared_version_downloads_nothing(tmp_path, monkeypatch):
    _put(tmp_path, VERSION)
    monkeypatch.setattr(nodetool.fetch, "download", lambda *a, **k: pytest.fail("must not download"))

    assert _ensure().state is State.PRESENT


def test_installed_after_a_checked_download(tmp_path, monkeypatch):
    urls = _serve(monkeypatch, _tarball())

    outcome = _ensure()

    assert outcome.state is State.INSTALLED
    assert urls == [f"https://nodejs.org/dist/v{VERSION}/SHASUMS256.txt",
                    f"https://nodejs.org/dist/v{VERSION}/{NAME}"]
    tree = tmp_path / "build" / "tools" / f"node-v{VERSION}"
    for program in ("node", "npm", "npx"):
        link = _bin(tmp_path) / program
        assert link.is_symlink() and link.resolve().is_relative_to(tree.resolve())
    assert (_bin(tmp_path) / "npm").resolve().name == "npm-cli.js"
    assert sorted(p.name for p in (tmp_path / "build" / "tools").iterdir()) == ["bin", f"node-v{VERSION}"]


def test_another_version_is_replaced(tmp_path, monkeypatch):
    _put(tmp_path, "20.0.0")
    _serve(monkeypatch, _tarball())

    outcome = _ensure()

    assert outcome.state is State.INSTALLED
    assert (_bin(tmp_path) / "node").is_symlink()


def test_a_missing_checksum_line_fails_naming_the_archive(tmp_path, monkeypatch):
    urls = _serve(monkeypatch, _tarball(), line=False)

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert NAME in outcome.detail
    assert len(urls) == 1
    assert not (_bin(tmp_path) / "node").exists()


def test_a_checksum_mismatch_fails_and_links_nothing(tmp_path, monkeypatch):
    _serve(monkeypatch, _tarball(), listed="1" * 64)

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert "pinned" in outcome.detail
    assert not _bin(tmp_path).exists() or not any(_bin(tmp_path).iterdir())
    assert not (tmp_path / "build" / "tools" / f"node-v{VERSION}").exists()


def test_an_archive_without_node_fails_and_leaves_no_tree(tmp_path, monkeypatch):
    _serve(monkeypatch, _tarball(members=()))

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert "bin/node" in outcome.detail
    assert sorted(p.name for p in (tmp_path / "build" / "tools").iterdir()) == []


def test_a_traversing_member_is_refused_and_leaves_nothing(tmp_path, monkeypatch):
    evil = tarfile.TarInfo(f"{TOP}/../../escaped")
    evil.size = 1
    _serve(monkeypatch, _tarball(extra=[(evil, b"x")]))

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert not (tmp_path / "escaped").exists() and not (tmp_path.parent / "escaped").exists()
    assert not (tmp_path / "build" / "tools" / f"node-v{VERSION}").exists()
    assert not (_bin(tmp_path) / "node").exists()


def test_an_install_that_reports_another_version_fails(tmp_path, monkeypatch):
    _serve(monkeypatch, _tarball(version="1.0.0"))

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert "v1.0.0" in outcome.detail


def test_a_hanging_node_is_could_not_ask_and_nothing_is_installed(tmp_path, monkeypatch):
    directory = _bin(tmp_path)
    directory.mkdir(parents=True)
    hang = directory / "node"
    hang.write_text("#!/bin/sh\nexec sleep 30\n")
    hang.chmod(0o755)
    monkeypatch.setattr(hostinstall, "VERSION_TIMEOUT_S", 0.5)
    monkeypatch.setattr(nodetool.fetch, "download", lambda *a, **k: pytest.fail("must not download"))

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert "could not ask" in outcome.detail
    assert hang.read_text().startswith("#!/bin/sh\nexec sleep")


def test_skipped_on_the_container_route(monkeypatch):
    monkeypatch.setattr(nodetool.fetch, "download", lambda *a, **k: pytest.fail("must not download"))

    assert _ensure(container=True).state is State.SKIPPED


@pytest.mark.parametrize("variable", ["CI", "GITHUB_ACTIONS"])
def test_skipped_in_ci(monkeypatch, variable):
    monkeypatch.setattr(nodetool.fetch, "download", lambda *a, **k: pytest.fail("must not download"))

    outcome = nodetool.ensure(VERSION, env={variable: "true"}, system="Linux", machine="x86_64")

    assert outcome.state is State.SKIPPED


def test_a_host_with_no_archive_is_no_route(tmp_path):
    assert nodetool.ensure(VERSION, env={}, system="Windows", machine="AMD64").state is State.NO_ROUTE
