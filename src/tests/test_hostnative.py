"""si#686: `build:native` and `test:host-file` build and run a native binary ON THE HOST, with toolchains pinned by
url and sha256.

The build and the smoke run for real here, on this Linux host: the toolchain is an archive made in the test, holding
a `bin/` with a build script that writes a small program, and the smoke runs that program. Only the download is
replaced (nothing touches the network), by a writer of the archive's bytes. What cannot run here - a macOS or
Windows runner, MSVC's vcvarsall - is said where it is stubbed.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import tarfile
import zipfile
from pathlib import Path

import pytest

from simplon.adapters import fetch as transfer
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import fetchfile, hostnative

HERE = hostnative.host_platform()

#: The build script the fake toolchain carries: it writes the "binary" to the path its one argument names, a shell
#: script that prints a version naming the tag the checkout derives - and what JAVA_HOME it was built under.
BUILD_SCRIPT = """#!/bin/sh
mkdir -p "$(dirname "$1")"
printf '#!/bin/sh\\necho "demo %s built with %s"\\n' "${DEMO_VERSION:-v1.2.3}" "$JAVA_HOME" > "$1"
chmod +x "$1"
"""


def _tarball(members: dict[str, tuple[bytes, int]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, (body, mode) in members.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(body), mode
            tar.addfile(info, io.BytesIO(body))
    return buffer.getvalue()


TOOLCHAIN = _tarball({"jdk-1/Contents/Home/bin/java": (b"#!/bin/sh\n", 0o755),
                      "jdk-1/Contents/Home/bin/fakebuild": (BUILD_SCRIPT.encode(), 0o755)})
SHA = hashlib.sha256(TOOLCHAIN).hexdigest()


def _manifest(platform: str = HERE, sha: str = SHA) -> str:
    return f"""
product: demo
artifacts:
  jdk:
    kind: file
    path: build/dist/jdk.tar.gz
    url: https://example.org/jdk.tar.gz
    sha256: "{sha}"
  demo-bin:
    kind: file
    path: build/release/files/demo-bin
    platform: {platform}
  demo-version: {{ kind: test-result, path: build/test/demo-version.json }}
"""


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    """The download cache, pointed into the test's own directory (si#600)."""
    monkeypatch.setenv(fetchfile.CACHE_ENV, str(tmp_path / "cache"))


@pytest.fixture
def served(monkeypatch):
    calls: list[str] = []

    def download(url, dest, **kwargs):
        calls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(TOOLCHAIN)
        return dest

    monkeypatch.setattr(transfer, "download", download)
    return calls


def _product(root: Path, monkeypatch, text: str | None = None) -> Path:
    root.mkdir(exist_ok=True)
    (root / "demo.yaml").write_text(text or _manifest(), encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, root / "demo.yaml"))
    return root


def _build(**kwargs) -> int:
    args = {"file": "demo-bin", "toolchains": ["jdk"], "argv": "fakebuild build/native/demo",
            "built": "build/native/demo", "timeout": 60, **kwargs}
    return hostnative.build(**args)


# --- the platform --------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("system", "machine", "spelt"), [
    ("Darwin", "arm64", "darwin/arm64"), ("Windows", "AMD64", "windows/amd64"), ("Linux", "x86_64", "linux/amd64"),
    ("Linux", "aarch64", "linux/arm64"), ("Plan9", "x86_64", ""), ("Linux", "mips", "")])
def test_the_host_is_spelt_as_a_file_entry_spells_its_platform(system, machine, spelt):
    assert hostnative.host_platform(system, machine) == spelt


def test_a_file_for_another_platform_is_refused_before_anything_is_fetched(tmp_path, monkeypatch, served, capsys):
    _product(tmp_path, monkeypatch, _manifest(platform="windows/amd64" if HERE != "windows/amd64" else "darwin/arm64"))

    assert _build() == 1

    assert served == []
    assert "would be uploaded under another platform's name" in capsys.readouterr().err


def test_a_file_without_a_platform_is_refused_naming_the_key(tmp_path, monkeypatch, served, capsys):
    _product(tmp_path, monkeypatch, _manifest().replace(f"    platform: {HERE}\n", ""))

    with pytest.raises(ValueError, match="declares no `platform:`, which build:native needs"):
        _build()

    assert served == []


# --- the build -----------------------------------------------------------------------------------------------

@pytest.mark.skipif(not HERE or os.name == "nt", reason="the fake toolchain is a POSIX shell script")
def test_the_toolchain_is_fetched_unpacked_put_on_path_and_the_binary_copied_to_the_file(tmp_path, monkeypatch,
                                                                                         served):
    root = _product(tmp_path / "p", monkeypatch)

    assert _build() == 0

    assert served == ["https://example.org/jdk.tar.gz"]
    binary = root / "build/release/files/demo-bin"
    assert binary.stat().st_mode & stat.S_IXUSR
    home = root / "build" / hostnative.TOOLCHAINS / "jdk" / "jdk-1" / "Contents" / "Home"
    assert f"built with {home}" in binary.read_text(encoding="utf-8")
    assert (root / "build" / hostnative.TOOLCHAINS / "jdk" / hostnative.MARKER).read_text().strip() == SHA


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the fake toolchain is a POSIX shell script")
def test_a_build_that_exits_0_and_leaves_no_binary_is_red_naming_the_path(tmp_path, monkeypatch, served, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    (root / "build/release/files").mkdir(parents=True)
    (root / "build/release/files/demo-bin").write_text("an earlier run's binary")

    assert _build(built="build/native/elsewhere") == 1

    assert "exited 0 and left nothing at build/native/elsewhere" in capsys.readouterr().err
    assert (root / "build/release/files/demo-bin").read_text() == "an earlier run's binary"


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the fake toolchain is a POSIX shell script")
def test_a_binary_an_earlier_run_left_at_built_is_not_this_runs_answer(tmp_path, monkeypatch, served, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    (root / "build/native").mkdir(parents=True)
    (root / "build/native/demo").write_text("stale")

    assert _build(argv="true") == 1

    assert "left nothing at build/native/demo" in capsys.readouterr().err


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the fake toolchain is a POSIX shell script")
def test_a_build_that_fails_is_red_with_its_exit_code(tmp_path, monkeypatch, served, capsys):
    _product(tmp_path / "p", monkeypatch)

    assert _build(argv="false") == 1

    assert "`false` exited 1" in capsys.readouterr().err


def test_a_toolchain_whose_checksum_does_not_match_builds_nothing(tmp_path, monkeypatch, served, capsys):
    root = _product(tmp_path / "p", monkeypatch, _manifest(sha="0" * 64))

    assert _build() == 1

    assert "could not be fetched" in capsys.readouterr().err
    assert not (root / "build" / hostnative.TOOLCHAINS).exists()


@pytest.mark.parametrize(("change", "said"), [
    ({"timeout": 0}, "has no `timeout`"),
    ({"toolchains": []}, "names none"),
    ({"toolchains": "jdk"}, "names 'jdk'"),
    ({"built": ""}, "both are needed")])
def test_a_build_without_what_it_needs_is_refused_by_name(tmp_path, monkeypatch, served, capsys, change, said):
    _product(tmp_path / "p", monkeypatch)

    assert _build(**change) == 1

    assert said in capsys.readouterr().err
    assert served == []


# --- the toolchain archive -----------------------------------------------------------------------------------

def test_a_zip_keeps_the_mode_its_members_carry(tmp_path):
    archive = tmp_path / "gradle.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        info = zipfile.ZipInfo("gradle-9/bin/gradle")
        info.external_attr = (0o755 | stat.S_IFREG) << 16
        zipped.writestr(info, "#!/bin/sh\n")

    hostnative.unpack(archive, "a" * 64, tmp_path / "out")

    assert (tmp_path / "out/gradle-9/bin/gradle").stat().st_mode & 0o777 == 0o755
    assert hostnative.bin_of(tmp_path / "out") == (tmp_path / "out/gradle-9/bin", False)


def test_a_zip_member_that_climbs_out_is_refused(tmp_path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("../outside", "x")

    with pytest.raises(ValueError, match="would land outside"):
        hostnative.unpack(archive, "a" * 64, tmp_path / "out")
    assert not (tmp_path / "outside").exists()


def test_an_unpacked_tree_is_unpacked_again_only_for_another_archive(tmp_path, capsys):
    archive = tmp_path / "jdk.tar.gz"
    archive.write_bytes(TOOLCHAIN)
    hostnative.unpack(archive, SHA, tmp_path / "out")
    (tmp_path / "out" / "left-by-hand").write_text("x")

    hostnative.unpack(archive, SHA, tmp_path / "out")
    assert (tmp_path / "out" / "left-by-hand").exists()
    assert "nothing to unpack" in capsys.readouterr().out

    hostnative.unpack(archive, "b" * 64, tmp_path / "out")
    assert not (tmp_path / "out" / "left-by-hand").exists()


def test_an_archive_of_another_shape_is_refused(tmp_path):
    archive = tmp_path / "jdk.pkg"
    archive.write_bytes(b"xar!")

    with pytest.raises(ValueError, match="is not an archive"):
        hostnative.unpack(archive, "a" * 64, tmp_path / "out")


def test_the_bin_that_holds_java_wins_over_a_shallower_one(tmp_path):
    for path in ("jdk/bin/tool", "jdk/Contents/Home/bin/java"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("")

    assert hostnative.bin_of(tmp_path) == (tmp_path / "jdk/Contents/Home/bin", True)
    assert hostnative.bin_of(tmp_path / "jdk" / "nothing-here") is None


# --- MSVC (stubbed: no Windows here) -------------------------------------------------------------------------

def test_the_msvc_environment_is_what_vcvarsall_changes(tmp_path, monkeypatch):
    install = tmp_path / "VS"
    (install / "VC/Auxiliary/Build").mkdir(parents=True)
    vswhere = tmp_path / "vswhere.exe"
    vswhere.write_text("")
    monkeypatch.setattr(hostnative, "VSWHERE", str(vswhere))
    monkeypatch.setattr(hostnative, "VCVARSALL", "VC/Auxiliary/Build/vcvarsall.bat")
    (install / "VC/Auxiliary/Build/vcvarsall.bat").write_text("")
    monkeypatch.setenv("PATH", "/usr/bin")
    asked: list[list[str]] = []

    def runner(argv, **kwargs):
        asked.append(argv)
        if argv[0] == str(vswhere):
            return Result(0, f"{install}\n", "")
        return Result(0, "PATH=C:\\VC\\bin;/usr/bin\nINCLUDE=C:\\VC\\include\nUNCHANGED=x\n", "")

    monkeypatch.setenv("UNCHANGED", "x")

    found = hostnative.msvc_environment(runner)

    assert found == {"PATH": "C:\\VC\\bin;/usr/bin", "INCLUDE": "C:\\VC\\include"}
    assert hostnative.VC_TOOLS in asked[0]
    assert asked[1][-1].endswith('" x64 >nul && set')


def test_no_visual_studio_is_said_and_leaves_the_environment_alone(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(hostnative, "VSWHERE", str(tmp_path / "absent.exe"))

    assert hostnative.msvc_environment(lambda *a, **k: pytest.fail("nothing to ask")) is None
    assert "was looked for; native-image may find MSVC itself" in capsys.readouterr().out


# --- the smoke -----------------------------------------------------------------------------------------------

def _smoke(root: Path, body: str) -> Path:
    binary = root / "build/release/files/demo-bin"
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_text(body, encoding="utf-8")
    binary.chmod(0o755)
    return binary


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the smoke runs a POSIX shell script")
def test_the_smoke_runs_the_file_on_the_host_and_writes_test_files_record(tmp_path, monkeypatch):
    root = _product(tmp_path / "p", monkeypatch)
    binary = _smoke(root, '#!/bin/sh\necho "demo $1"\n')

    rc = hostnative.check(file="demo-bin", argv="v9.9.9", expect="demo {tag}", tag="v9.9.9", timeout=30,
                          results="demo-version")

    assert rc == 0
    record = json.loads((root / "build/test/demo-version.json").read_text())
    assert record["verdict"] == 0
    assert record["runs"][0]["id"] == "sha256:" + hashlib.sha256(binary.read_bytes()).hexdigest()
    assert record["runs"][0]["reference"] == "build/release/files/demo-bin"
    assert record["runs"][0]["platform"] == HERE


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the smoke runs a POSIX shell script")
def test_a_smoke_that_does_not_say_what_was_expected_is_red_and_recorded_red(tmp_path, monkeypatch, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, '#!/bin/sh\necho "something else"\n')

    rc = hostnative.check(file="demo-bin", expect="demo", timeout=30, results="demo-version")

    assert rc == 1
    assert json.loads((root / "build/test/demo-version.json").read_text())["verdict"] == 1


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the smoke runs a POSIX shell script")
def test_a_smoke_past_its_timeout_is_red(tmp_path, monkeypatch, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, "#!/bin/sh\nsleep 30\n")

    assert hostnative.check(file="demo-bin", timeout=1, results="demo-version") == 1
    assert "gave no answer within 1 s" in capsys.readouterr().err


def test_a_smoke_that_cannot_run_writes_no_record(tmp_path, monkeypatch, capsys):
    root = _product(tmp_path / "p", monkeypatch, _manifest(platform="windows/amd64" if HERE != "windows/amd64"
                                                           else "darwin/arm64"))
    record = root / "build/test/demo-version.json"
    record.parent.mkdir(parents=True)
    record.write_text("an earlier run's record")

    assert hostnative.check(file="demo-bin", timeout=30, results="demo-version") == 1

    assert not record.exists()
    assert "a smoke of a binary nobody ran on its own machine" in capsys.readouterr().err
