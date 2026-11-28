"""Unit tests for the uv gate (si#921): which asset for which host, and what `ensure` decides.

The download is a stand-in that writes a real tarball shaped like uv's (a top-level `uv-<target>/`
directory holding `uv` and `uvx`) and refuses a digest that is not the pinned one, as `fetch.download`
does. Its limit: it confirms the archive layout written here; the real release is checked by hand in
the task report.
"""
import hashlib
import io
import os
import stat
import tarfile

import pytest

from simplon.adapters import fetch, hostinstall, uvtool
from simplon.adapters.hostinstall import State
from simplon.manifest import context

TARGET = "x86_64-unknown-linux-musl"


@pytest.fixture(autouse=True)
def _product_context(tmp_path, monkeypatch):
    monkeypatch.setattr(context, "_current", context.ProductContext("cleon", tmp_path, tmp_path / "cleon.yaml"))


def _script(version_line: str) -> bytes:
    return f"#!/bin/sh\necho '{version_line}'\n".encode()


def _tarball(version_line="uv 0.13.10 (abc 2026-11-28)", members=("uv", "uvx")) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name in members:
            data = _script(version_line)
            info = tarfile.TarInfo(f"uv-{TARGET}/{name}")
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
        readme = b"readme"
        info = tarfile.TarInfo(f"uv-{TARGET}/README.md")
        info.size = len(readme)
        tar.addfile(info, io.BytesIO(readme))
    return buffer.getvalue()


def _serve(monkeypatch, body: bytes, *, pin: bool = True):
    """Patch the download: write `body`, refusing it when the pinned digest says it is another file."""
    urls = []
    if pin:
        monkeypatch.setitem(uvtool._SHA256, TARGET, hashlib.sha256(_tarball()).hexdigest())

    def fake(url, dest, *, label="", sha256="", **_):
        urls.append(url)
        if sha256 and hashlib.sha256(body).hexdigest() != sha256:
            raise fetch.DownloadError(f"{url} is not the pinned file")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        return dest
    monkeypatch.setattr(uvtool.fetch, "download", fake)
    return urls


def _bin(tmp_path):
    return tmp_path / "build" / "tools" / "bin"


def _put(tmp_path, version_line):
    directory = _bin(tmp_path)
    directory.mkdir(parents=True)
    uv = directory / "uv"
    uv.write_bytes(_script(version_line))
    uv.chmod(0o755)
    return uv


def _ensure(**kw):
    return uvtool.ensure(env={}, system="Linux", machine="x86_64", **kw)


# --- asset names ------------------------------------------------------------------------------------

@pytest.mark.parametrize("system, machine, asset", [
    ("Linux", "x86_64", "uv-x86_64-unknown-linux-musl.tar.gz"),
    ("Linux", "aarch64", "uv-aarch64-unknown-linux-musl.tar.gz"),
    ("Darwin", "arm64", "uv-aarch64-apple-darwin.tar.gz"),
    ("Darwin", "x86_64", "uv-x86_64-apple-darwin.tar.gz"),
])
def test_asset_names_for_the_four_targets(system, machine, asset):
    assert uvtool.asset_name(system, machine) == asset


@pytest.mark.parametrize("system, machine", [("Windows", "AMD64"), ("Linux", "riscv64"), ("FreeBSD", "x86_64")])
def test_no_asset_for_other_hosts(system, machine):
    assert uvtool.asset_name(system, machine) is None


def test_every_target_has_a_pinned_digest():
    for target in uvtool._TARGETS.values():
        assert len(uvtool._SHA256[target]) == 64


# --- ensure -----------------------------------------------------------------------------------------

def test_present_at_the_pinned_version_downloads_nothing(tmp_path, monkeypatch):
    _put(tmp_path, "uv 0.13.10 (abc 2026-11-28)")
    monkeypatch.setattr(uvtool.fetch, "download", lambda *a, **k: pytest.fail("must not download"))

    outcome = _ensure()

    assert outcome.state is State.PRESENT


def test_installed_after_a_checked_download(tmp_path, monkeypatch):
    urls = _serve(monkeypatch, _tarball())

    outcome = _ensure()

    assert outcome.state is State.INSTALLED
    assert urls == [f"https://github.com/astral-sh/uv/releases/download/0.13.10/uv-{TARGET}.tar.gz"]
    assert sorted(p.name for p in _bin(tmp_path).iterdir()) == ["uv", "uvx"]
    assert stat.S_IMODE((_bin(tmp_path) / "uv").stat().st_mode) == 0o755
    assert not any(p.name.endswith(".part") for p in (tmp_path / "build" / "tools").iterdir())


def test_another_version_is_replaced(tmp_path, monkeypatch):
    uv = _put(tmp_path, "uv 0.9.0 (old)")
    _serve(monkeypatch, _tarball())

    outcome = _ensure()

    assert outcome.state is State.INSTALLED
    assert "0.13.10" in os.popen(str(uv) + " --version").read()


def test_a_checksum_mismatch_fails_and_leaves_no_binary(tmp_path, monkeypatch):
    _serve(monkeypatch, _tarball(version_line="uv 0.13.10 (tampered)") + b"x", pin=True)

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert "pinned" in outcome.detail
    assert not (_bin(tmp_path) / "uv").exists() and not (_bin(tmp_path) / "uvx").exists()


def test_an_archive_without_the_binaries_fails_and_leaves_nothing(tmp_path, monkeypatch):
    body = _tarball(members=("uv",))
    monkeypatch.setitem(uvtool._SHA256, TARGET, hashlib.sha256(body).hexdigest())
    _serve(monkeypatch, body, pin=False)

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert "uvx" in outcome.detail
    assert not (_bin(tmp_path) / "uvx").exists()


def test_an_install_that_reports_another_version_fails(tmp_path, monkeypatch):
    body = _tarball(version_line="uv 0.1.0 (wrong)")
    monkeypatch.setitem(uvtool._SHA256, TARGET, hashlib.sha256(body).hexdigest())
    _serve(monkeypatch, body, pin=False)

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert "0.1.0" in outcome.detail


def test_a_hanging_uv_is_could_not_ask_and_nothing_is_installed(tmp_path, monkeypatch):
    directory = _bin(tmp_path)
    directory.mkdir(parents=True)
    hang = directory / "uv"
    hang.write_text("#!/bin/sh\nexec sleep 30\n")
    hang.chmod(0o755)
    monkeypatch.setattr(hostinstall, "VERSION_TIMEOUT_S", 0.5)
    monkeypatch.setattr(uvtool.fetch, "download", lambda *a, **k: pytest.fail("must not download"))

    outcome = _ensure()

    assert outcome.state is State.FAILED
    assert "could not ask" in outcome.detail
    assert hang.read_text().startswith("#!/bin/sh\nexec sleep")


def test_skipped_on_the_container_route(tmp_path, monkeypatch):
    monkeypatch.setattr(uvtool.fetch, "download", lambda *a, **k: pytest.fail("must not download"))

    assert _ensure(container=True).state is State.SKIPPED


@pytest.mark.parametrize("variable", ["CI", "GITHUB_ACTIONS"])
def test_skipped_in_ci(tmp_path, monkeypatch, variable):
    monkeypatch.setattr(uvtool.fetch, "download", lambda *a, **k: pytest.fail("must not download"))

    outcome = uvtool.ensure(env={variable: "true"}, system="Linux", machine="x86_64")

    assert outcome.state is State.SKIPPED


def test_a_host_with_no_release_is_no_route_not_ok(tmp_path):
    outcome = uvtool.ensure(env={}, system="Windows", machine="AMD64")

    assert outcome.state is State.NO_ROUTE
