"""si#686, si#1233: `build:compile` with `toolchains:` pinned by url and sha256, and `test:host-file`, build and run a
native binary ON THE HOST.

The build and the smoke run for real here, on this Linux host: the toolchain is an archive made in the test, holding
a `bin/` with a `gradle` script that copies a payload to the binary's path, and the smoke runs a program. The payload
is the head of the interpreter this suite runs on, so the header check reads a real executable of this host. Only
the download is replaced (nothing touches the network), by a writer of the archive's bytes. What cannot run here -
a macOS or Windows runner, MSVC's vcvarsall - is said where it is stubbed.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import zipapp
import zipfile
from pathlib import Path

import pytest

from simplon.adapters import fetch as transfer
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import binary, fetchfile, gitops, hostnative

HERE = hostnative.host_platform()
OUT = "build/native/demo-bin"

#: The `gradle` the fake toolchain carries: it says what it was called with and under which JAVA_HOME, and copies
#: the product's `payload` to the binary's path - or fails with the rc in `rc`, when the product has that file.
GRADLE = f"""#!/bin/sh
echo "pinned $* JAVA_HOME=$JAVA_HOME" > called
[ -f rc ] && exit "$(cat rc)"
mkdir -p "$(dirname {OUT})"
cp payload {OUT}
"""

#: The build's own wrapper, which must NOT run when a Gradle is pinned (si#1233, S1).
WRAPPER = "#!/bin/sh\necho \"wrapper $*\" > called\n"


def _tarball(members: dict[str, tuple[bytes, int]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, (body, mode) in members.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(body), mode
            tar.addfile(info, io.BytesIO(body))
    return buffer.getvalue()


TOOLCHAIN = _tarball({"jdk-1/Contents/Home/bin/java": (b"#!/bin/sh\n", 0o755),
                      "jdk-1/Contents/Home/bin/gradle": (GRADLE.encode(), 0o755)})
SHA = hashlib.sha256(TOOLCHAIN).hexdigest()
#: A JDK and nothing else: a pin that holds no Gradle, the shape of a GraalVM pinned alone.
JDK_ONLY = _tarball({"jdk-2/bin/java": (b"#!/bin/sh\n", 0o755)})
JDK_ONLY_SHA = hashlib.sha256(JDK_ONLY).hexdigest()

#: A real executable of this host: the head of the interpreter running this suite.
with open(os.path.realpath(sys.executable), "rb") as _interpreter:
    PAYLOAD = _interpreter.read(4096)
#: A Windows arm64 executable's header, for a build that writes another platform's binary.
OTHER = b"MZ" + bytes(0x3A) + struct.pack("<I", 0x40) + b"PE\0\0" + struct.pack("<H", 0xAA64) + bytes(64)


def _manifest(platform: str = HERE, sha: str = SHA) -> str:
    return f"""
product: demo
words: 2
artifacts:
  jdk:
    kind: file
    path: build/dist/jdk.tar.gz
    url: https://example.org/jdk.tar.gz
    sha256: "{sha}"
  graalvm:
    kind: file
    path: build/dist/graalvm.tar.gz
    url: https://example.org/graalvm.tar.gz
    sha256: "{JDK_ONLY_SHA}"
  demo-bin:
    kind: binary
    path: {OUT}
    platform: {platform}
  smoked-bin:
    kind: binary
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
        dest.write_bytes(JDK_ONLY if "graalvm" in url else TOOLCHAIN)
        return dest

    monkeypatch.setattr(transfer, "download", download)
    return calls


def _product(root: Path, monkeypatch, text: str | None = None, payload: bytes = PAYLOAD) -> Path:
    root.mkdir(exist_ok=True)
    (root / "demo.yaml").write_text(text or _manifest(), encoding="utf-8")
    (root / "payload").write_bytes(payload)
    wrapper = root / "gradlew"
    wrapper.write_text(WRAPPER, encoding="utf-8")
    wrapper.chmod(0o755)
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, root / "demo.yaml"))
    return root


def _build(**kwargs) -> int:
    args = {"name": "demo-bin", "tool": "gradle", "target": ":cli:nativeCompile", "toolchains": ["jdk"],
            "timeout": 60, **kwargs}
    return hostnative.build(**args)


def _said(capsys) -> str:
    said = capsys.readouterr()
    return said.out + said.err


# --- the platform --------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("said", "spelt", "windows"), [
    ("darwin/arm64", "darwin/arm64", False), ("windows/amd64", "windows/amd64", True), (None, "", False)])
def test_the_host_is_the_one_mapping_binary_keeps(monkeypatch, said, spelt, windows):
    """si#447 (#1226): `binary.host_platform` is the one host mapping; this module keeps no table of its own."""
    monkeypatch.setattr(binary, "host_platform", lambda: said)

    assert hostnative.host_platform() == spelt
    assert hostnative.windows() is windows


def test_a_binary_for_another_platform_is_refused_before_anything_is_fetched(tmp_path, monkeypatch, served, capsys):
    other = "windows/amd64" if HERE != "windows/amd64" else "darwin/arm64"
    _product(tmp_path, monkeypatch, _manifest(platform=other))

    assert _build() == 1

    assert served == []
    assert f"declared for {other} and this host is {HERE}" in _said(capsys)


def test_a_binary_without_a_platform_is_refused_naming_the_key(tmp_path, monkeypatch, served):
    _product(tmp_path, monkeypatch, _manifest().replace(f"    path: {OUT}\n    platform: {HERE}\n",
                                                        f"    path: {OUT}\n"))

    with pytest.raises(ValueError, match="declares no `platform:`, which build:compile needs"):
        _build()

    assert served == []


# --- the build with pinned toolchains (si#1233) --------------------------------------------------------------

@pytest.mark.skipif(not HERE or os.name == "nt", reason="the fake toolchain is a POSIX shell script")
def test_the_toolchain_is_fetched_unpacked_and_its_gradle_runs_rather_than_the_wrapper(tmp_path, monkeypatch, served,
                                                                                       capsys):
    root = _product(tmp_path / "p", monkeypatch)

    assert _build(args=["--no-daemon"]) == 0

    assert served == ["https://example.org/jdk.tar.gz"]
    home = root / "build" / hostnative.TOOLCHAINS / "jdk" / "jdk-1" / "Contents" / "Home"
    assert (root / "called").read_text().split() == ["pinned", ":cli:nativeCompile", "--no-daemon",
                                                     f"JAVA_HOME={home}"]
    assert (root / OUT).read_bytes() == PAYLOAD
    assert (root / "build" / hostnative.TOOLCHAINS / "jdk" / hostnative.MARKER).read_text().strip() == SHA
    assert f"compiled {OUT} for {HERE}" in _said(capsys)


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the stand-in gradlew is a POSIX shell script")
def test_without_toolchains_the_hosts_wrapper_runs_and_nothing_is_fetched(tmp_path, monkeypatch, served):
    root = _product(tmp_path / "p", monkeypatch)

    assert _build(toolchains=None) == 1  # the wrapper writes no binary

    assert served == []
    assert (root / "called").read_text().split() == ["wrapper", ":cli:nativeCompile"]


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the fake toolchain is a POSIX shell script")
def test_a_pinned_build_that_writes_another_platforms_binary_is_red(tmp_path, monkeypatch, served, capsys):
    """si#1233: the header check holds the pinned build too (the pinned half had none before the merge)."""
    _product(tmp_path / "p", monkeypatch, payload=OTHER)

    assert _build() == 1

    assert f"{OUT} is windows/arm64, and the entry declares {HERE}" in _said(capsys)


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the fake toolchain is a POSIX shell script")
def test_a_pinned_build_that_fails_is_red_with_its_rc(tmp_path, monkeypatch, served, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    (root / "rc").write_text("3")

    assert _build() == 1

    assert "failed with rc 3" in _said(capsys)


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the stand-in gradlew is a POSIX shell script")
def test_a_pinned_jdk_alone_leaves_the_wrapper_to_build_and_says_so(tmp_path, monkeypatch, served, capsys):
    """si#1233 review: a pin with no Gradle in it does not drop the wrapper, and the run claims no pinned gradle."""
    root = _product(tmp_path / "p", monkeypatch)
    (root / "gradlew").write_text(GRADLE.replace("pinned", "wrapper"), encoding="utf-8")

    assert _build(toolchains=["graalvm"]) == 0

    home = root / "build" / hostnative.TOOLCHAINS / "graalvm" / "jdk-2"
    assert (root / "called").read_text().split() == ["wrapper", ":cli:nativeCompile", f"JAVA_HOME={home}"]
    said = _said(capsys)
    assert "gradle is the build's own wrapper, with graalvm pinned first on PATH" in said
    assert "pinned toolchain" not in said


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the stand-in gradle is a POSIX shell script")
def test_a_pinned_jdk_alone_and_no_wrapper_builds_with_the_hosts_gradle_and_says_so(tmp_path, monkeypatch, served,
                                                                                    capsys):
    root = _product(tmp_path / "p", monkeypatch)
    (root / "gradlew").unlink()
    host_bin = tmp_path / "host-bin"
    host_bin.mkdir()
    (host_bin / "gradle").write_text(GRADLE.replace("pinned", "host"), encoding="utf-8")
    (host_bin / "gradle").chmod(0o755)
    monkeypatch.setenv("PATH", f"{host_bin}{os.pathsep}{os.environ['PATH']}")

    assert _build(toolchains=["graalvm"]) == 0

    assert (root / "called").read_text().split()[0] == "host"
    assert "gradle is gradle on the host's PATH, with graalvm pinned first on PATH" in _said(capsys)


def test_no_gradle_pinned_no_wrapper_and_none_on_the_host_is_red_and_says_where_it_looked(tmp_path, monkeypatch,
                                                                                          served, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    (root / "gradlew").unlink()
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    assert _build(toolchains=["graalvm"]) == 1

    assert ("no gradle in the `bin/` of the pinned graalvm, no gradlew in the product root and no gradle on the "
            "host's PATH") in _said(capsys)
    assert not (root / "called").exists()


def test_a_toolchain_whose_checksum_does_not_match_builds_nothing(tmp_path, monkeypatch, served, capsys):
    root = _product(tmp_path / "p", monkeypatch, _manifest(sha="0" * 64))

    assert _build() == 1

    assert "could not be fetched" in _said(capsys)
    assert not (root / "build" / hostnative.TOOLCHAINS).exists()
    assert not (root / "called").exists()


@pytest.mark.parametrize(("change", "said"), [
    ({"timeout": 0}, "`timeout: 0` is no limit"),
    ({"toolchains": "jdk"}, "it is the string 'jdk'"),
    ({"args": "--no-daemon -Px"}, "`args:` is a list, one item per argument, and it is the string '--no-daemon -Px'"),
    ({"tool": "argv"}, "`tool: argv` is no toolchain this kernel runs"),
    ({"target": " "}, "no `target:`")])
def test_a_build_without_what_it_needs_is_refused_by_name(tmp_path, monkeypatch, served, capsys, change, said):
    root = _product(tmp_path / "p", monkeypatch)

    assert _build(**change) == 1

    assert said in _said(capsys)
    assert served == []
    assert not (root / "called").exists()


# --- cmake and dotnet, in the kernel's toolchain (si#1285; the compiles are in test_compile_in_container_e2e) --------

@pytest.mark.parametrize("tool", ["cmake", "dotnet"])
@pytest.mark.parametrize("platform", ["darwin/arm64", "windows/amd64"])
def test_a_platform_the_kernel_has_no_such_toolchain_for_is_refused_on_every_host(tmp_path, monkeypatch, capsys, tool,
                                                                                  platform):
    _product(tmp_path, monkeypatch, _manifest(platform=platform))
    monkeypatch.setattr(hostnative, "host_platform", lambda: platform)

    assert _build(tool=tool, target="demo", toolchains=None) == 1

    assert f"the kernel has no {tool} toolchain for {platform}" in _said(capsys)


@pytest.mark.parametrize("tool", ["cmake", "dotnet"])
def test_pinned_archives_beside_a_tool_in_a_container_are_refused(tmp_path, monkeypatch, served, capsys, tool):
    _product(tmp_path, monkeypatch, _manifest(platform="linux/amd64"))

    assert _build(tool=tool, target="demo") == 1

    assert "leave `toolchains:` out" in _said(capsys)
    assert served == []


# --- {tag} in args (si#1253) ---------------------------------------------------------------------------------

STAMP = ["-PfirnVersion={tag}", "--no-daemon"]


def _commit_and_tag(root: Path, tag: str) -> None:
    """The product root as a real git checkout with `tag` at HEAD: the describe is git's answer, not a stub's."""
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e",
           "PATH": "/usr/bin:/bin", "HOME": str(root)}
    for argv in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "first"], ["tag", tag]):
        subprocess.run(["git", "-C", str(root), *argv], check=True, env=env)


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the fake toolchain is a POSIX shell script")
def test_a_tag_is_stamped_into_the_args_and_the_log_shows_the_argv_it_ran(tmp_path, monkeypatch, served, capsys):
    root = _product(tmp_path / "p", monkeypatch)

    assert _build(args=STAMP, tag="v1.2.3") == 0

    assert (root / "called").read_text().split()[:3] == ["pinned", ":cli:nativeCompile", "-PfirnVersion=v1.2.3"]
    assert "gradle :cli:nativeCompile -PfirnVersion=v1.2.3 --no-daemon in ." in _said(capsys)


@pytest.mark.skipif(not HERE or os.name == "nt" or shutil.which("git") is None,
                    reason="the fake toolchain is a POSIX shell script, and git's describe is what is measured")
def test_without_a_tag_the_args_get_the_checkouts_describe(tmp_path, monkeypatch, served):
    root = _product(tmp_path / "p", monkeypatch)
    _commit_and_tag(root, "v0.5.0")

    assert _build(args=STAMP) == 0

    assert (root / "called").read_text().split()[2] == "-PfirnVersion=v0.5.0"


def test_args_that_say_tag_with_no_tag_and_no_checkout_are_refused_naming_the_flag(tmp_path, monkeypatch, served,
                                                                                    capsys):
    root = _product(tmp_path / "p", monkeypatch)

    assert _build(args=STAMP) == 1

    said = _said(capsys)
    assert "is not a git checkout" in said
    assert f"build:compile 'demo-bin': {hostnative.no_tag('`args:`')}" in said
    assert "pass --tag" in said
    assert served == []
    assert not (root / "called").exists()


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the stand-in gradlew is a POSIX shell script")
def test_on_windows_the_msvc_environment_reaches_a_build_with_the_hosts_toolchain(tmp_path, monkeypatch, served):
    """si#1233 (S4): MSVC is set up on every Windows build, pinned or not. Windows is stubbed (`windows()`, and
    vcvarsall's answer); what is measured is that its environment reaches the toolchain."""
    root = _product(tmp_path / "p", monkeypatch)
    (root / "gradlew").write_text('#!/bin/sh\necho "$SIMPLON_MSVC_PROBE" > called\n', encoding="utf-8")
    monkeypatch.setattr(hostnative, "windows", lambda: True)
    monkeypatch.setattr(hostnative, "msvc_environment", lambda: {"SIMPLON_MSVC_PROBE": "cl.exe here"})

    _build(toolchains=None)

    assert (root / "called").read_text().strip() == "cl.exe here"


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
        if len(asked) == 1:
            return Result(0, f"{install}\n", "")
        return Result(0, "PATH=C:\\VC\\bin;/usr/bin\nINCLUDE=C:\\VC\\include\nUNCHANGED=x\n", "")

    monkeypatch.setenv("UNCHANGED", "x")

    found = hostnative.msvc_environment(runner)

    assert found == {"PATH": "C:\\VC\\bin;/usr/bin", "INCLUDE": "C:\\VC\\include"}
    assert hostnative.VC_TOOLS in asked[0]


def _vswhere_and_vcvarsall(tmp_path, monkeypatch) -> Path:
    install = tmp_path / "VS"
    (install / "VC/Auxiliary/Build").mkdir(parents=True)
    (install / "VC/Auxiliary/Build/vcvarsall.bat").write_text("")
    vswhere = tmp_path / "vswhere.exe"
    vswhere.write_text("")
    monkeypatch.setattr(hostnative, "VSWHERE", str(vswhere))
    monkeypatch.setattr(hostnative, "VCVARSALL", "VC/Auxiliary/Build/vcvarsall.bat")
    return install


def test_vcvarsall_is_asked_through_the_runner_in_a_line_that_needs_no_inner_quotes(tmp_path, monkeypatch):
    """Review of #1228: a list is joined by `subprocess.list2cmdline`, which escapes inner quotes with backslashes that
    cmd does not read, so a path with spaces cannot be in it. And si#1302: past `run`, its limit reached cmd alone."""
    install = _vswhere_and_vcvarsall(tmp_path, monkeypatch)
    asked: list[tuple[list[str], dict]] = []

    def runner(argv, **kwargs):
        asked.append((argv, kwargs))
        return Result(0, f"{install}\n" if len(asked) == 1 else "INCLUDE=C:\\VC\\include\n", "")

    hostnative.msvc_environment(runner)

    argv, how = asked[1]
    assert subprocess.list2cmdline(argv) == r'cmd /d /s /c ".\vcvarsall.bat x64 >nul && set"'
    assert how == {"timeout": hostnative.MSVC_TIMEOUT, "cwd": str(install / "VC/Auxiliary/Build")}


@pytest.mark.parametrize(("asked", "said"), [
    (Result(3, "", "boom"), "vswhere failed (rc 3): boom"),
    (Result(-9, "", "", timed_out=True), f"vswhere gave no answer within {hostnative.MSVC_TIMEOUT} s"),
    (Result(127, "", "not found", not_started="not found"), "vswhere did not start: not found")])
def test_a_vswhere_that_fails_is_said_as_its_failure_not_as_no_visual_studio(tmp_path, monkeypatch, capsys, asked,
                                                                             said):
    _vswhere_and_vcvarsall(tmp_path, monkeypatch)

    ran: list[list[str]] = []

    assert hostnative.msvc_environment(lambda argv, **kwargs: ran.append(argv) or asked) is None

    assert len(ran) == 1, "vcvarsall was asked although vswhere gave no answer"

    out = capsys.readouterr().out
    assert said in out
    assert "found no Visual Studio" not in out


@pytest.mark.parametrize("key", ["Path", "PATH", "path"])
def test_msvc_path_is_merged_into_one_path_key_with_the_toolchains_in_front(key):
    """Review of #1228: vcvars prints its whole `Path=`, and `env.update` replaced the toolchain PATH (or, spelt
    `Path`, added a second key that differs in case only), so `gradle` was on no PATH the build saw."""
    sep = os.pathsep
    env = {"PATH": sep.join(["/t/graalvm/bin", "/t/gradle/bin", "/usr/bin"]), "JAVA_HOME": "/t/graalvm"}
    msvc = {key: sep.join(["/vc/bin", "/usr/bin"]), "INCLUDE": "/vc/include"}

    merged = hostnative.with_msvc(env, msvc, 2)

    assert [name for name in merged if name.upper() == "PATH"] == ["PATH"]
    assert merged["PATH"].split(sep) == ["/t/graalvm/bin", "/t/gradle/bin", "/vc/bin", "/usr/bin"]
    assert merged["INCLUDE"] == "/vc/include" and merged["JAVA_HOME"] == "/t/graalvm"


def test_msvc_without_a_path_leaves_the_toolchain_path_alone():
    env = {"PATH": "/t/graalvm/bin"}

    assert hostnative.with_msvc(env, {"INCLUDE": "/vc"}, 1) == {"PATH": "/t/graalvm/bin", "INCLUDE": "/vc"}


@pytest.mark.parametrize(("argv", "windows", "words"), [
    (r'gradlew.bat -p C:\src\firn "a b"', True, ["gradlew.bat", "-p", r"C:\src\firn", "a b"]),
    (r'C:\tools\build.cmd', True, [r"C:\tools\build.cmd"]),
    ("./gradlew -p 'a b' x", False, ["./gradlew", "-p", "a b", "x"])])
def test_argv_keeps_windows_backslashes_and_still_honours_quotes(argv, windows, words):
    """Review of #1228: POSIX `shlex.split` reads a backslash as an escape, so `C:\\src` became `C:src`."""
    assert hostnative.words_of(argv, windows) == words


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


@pytest.mark.skipif(not HERE or os.name == "nt", reason="a zipapp starts by its #! line, which Windows does not read")
@pytest.mark.parametrize("name", ["PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE"])
def test_a_python_file_is_run_without_the_callers_python_variables(tmp_path, monkeypatch, capfd, name):
    """si#1304: a zipapp that forgot to bundle its module was green, because it found the module on the caller's
    PYTHONPATH or in the user site (the kernel's container route sets PYTHONUSERBASE); under a foreign PYTHONHOME no
    interpreter starts, so its own error is not reached."""
    # arrange
    root = _product(tmp_path / "p", monkeypatch)
    app, checkout = tmp_path / "app", tmp_path / "checkout"
    app.mkdir()
    # The base interpreter, not this suite's venv: a venv never reads the user site.
    base = sys._base_executable
    modules = checkout if name != "PYTHONUSERBASE" else Path(subprocess.run(
        [base, "-c", "import site; print(site.getusersitepackages())"], check=True, capture_output=True, text=True,
        env={**os.environ, name: str(checkout)}).stdout.strip())
    modules.mkdir(parents=True)
    (app / "__main__.py").write_text("import smoke_unbundled\n", encoding="utf-8")
    (modules / "smoke_unbundled.py").write_text("print('usage: smoke')\n", encoding="utf-8")
    target = root / "build" / "release" / "files" / "demo-bin"
    target.parent.mkdir(parents=True)
    zipapp.create_archive(app, target, interpreter=base)
    monkeypatch.setenv(name, str(checkout))

    # act
    rc = hostnative.check(file="smoked-bin", expect="usage: smoke", timeout=30)

    # assert: red for the file's own reason
    said = capfd.readouterr()
    assert rc == 1
    assert "No module named 'smoke_unbundled'" in said.out + said.err


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the stand-in is a POSIX shell script")
def test_the_rest_of_the_callers_environment_reaches_the_file(tmp_path, monkeypatch):
    # arrange
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, '#!/bin/sh\necho "kept=$SI1304_KEPT path=$PYTHONPATH"\n')
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("SI1304_KEPT", "yes")

    # act / assert
    assert hostnative.check(file="smoked-bin", expect="kept=yes path=\n", timeout=30) == 0


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the smoke runs a POSIX shell script")
def test_the_smoke_runs_the_file_on_the_host_and_writes_test_files_record(tmp_path, monkeypatch):
    root = _product(tmp_path / "p", monkeypatch)
    binary = _smoke(root, '#!/bin/sh\necho "demo $1"\n')

    rc = hostnative.check(file="smoked-bin", argv="v9.9.9", expect="demo {tag}", tag="v9.9.9", timeout=30,
                          results="demo-version")

    assert rc == 0
    record = json.loads((root / "build/test/demo-version.json").read_text())
    assert record["verdict"] == 0
    assert record["runs"][0]["id"] == "sha256:" + hashlib.sha256(binary.read_bytes()).hexdigest()
    assert record["runs"][0]["reference"] == "build/release/files/demo-bin"
    assert record["runs"][0]["platform"] == HERE


def test_a_smoke_that_expects_tag_with_no_tag_and_no_checkout_is_refused_as_the_compile_is(tmp_path, monkeypatch,
                                                                                            capsys):
    """si#1253: one resolution and one refusal for both tasks, naming --tag."""
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, '#!/bin/sh\necho "demo"\n')

    assert hostnative.check(file="smoked-bin", expect="demo {tag}", timeout=30, results="demo-version") == 1

    said = _said(capsys)
    assert f"test:host-file: {hostnative.no_tag('`expect:`')}" in said
    assert "pass --tag" in said
    assert not (root / "build/test/demo-version.json").exists()


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the smoke runs a POSIX shell script")
def test_a_smoke_that_does_not_say_what_was_expected_is_red_and_recorded_red(tmp_path, monkeypatch, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, '#!/bin/sh\necho "something else"\n')

    rc = hostnative.check(file="smoked-bin", expect="demo", timeout=30, results="demo-version")

    assert rc == 1
    assert json.loads((root / "build/test/demo-version.json").read_text())["verdict"] == 1


#: si#1264: the one wording the three run-and-expect tasks share, pinned against a real run's output.
ON_STDERR = ("demo-bin exited 0 and did not print what was expected on stdout, the stream `expect:` searches.\n"
             "  expected to find: 2 output files\n"
             "  found on stderr; `expect:` searches stdout\n"
             "  stdout:\n"
             "    something else\n"
             "  stderr:\n"
             "    2 output files written\n")


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the smoke runs a POSIX shell script")
def test_expect_on_stderr_is_red_and_the_refusal_says_stdout_was_searched_and_where_the_text_stood(
        tmp_path, monkeypatch, capsys):
    """si#1264: firn's `gen` prints its summary on stderr; the refusal showed that text and called it missing."""
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, '#!/bin/sh\necho "something else"\necho "2 output files written" >&2\n')

    rc = hostnative.check(file="smoked-bin", expect="2 output files", timeout=30, results="demo-version")

    assert rc == 1
    assert ON_STDERR in capsys.readouterr().err
    assert json.loads((root / "build/test/demo-version.json").read_text())["verdict"] == 1


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the smoke runs a POSIX shell script")
def test_expect_on_neither_stream_names_stdout_and_claims_nothing_about_stderr(tmp_path, monkeypatch, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, '#!/bin/sh\necho "something else"\n')

    assert hostnative.check(file="smoked-bin", expect="2 output files", timeout=30) == 1

    err = capsys.readouterr().err
    assert ("demo-bin exited 0 and did not print what was expected on stdout, the stream `expect:` searches.\n"
            "  expected to find: 2 output files\n"
            "  stdout:\n"
            "    something else\n"
            "  stderr:\n"
            "    (nothing)\n") in err
    assert "found on stderr" not in err


@pytest.mark.skipif(not HERE or os.name == "nt", reason="the smoke runs a POSIX shell script")
def test_a_smoke_past_its_timeout_is_red(tmp_path, monkeypatch, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, "#!/bin/sh\nsleep 30\n")

    assert hostnative.check(file="smoked-bin", timeout=1, results="demo-version") == 1
    assert "gave no answer within 1 s" in capsys.readouterr().err


def test_a_smoke_that_cannot_run_writes_no_record(tmp_path, monkeypatch, capsys):
    root = _product(tmp_path / "p", monkeypatch, _manifest(platform="windows/amd64" if HERE != "windows/amd64"
                                                           else "darwin/arm64"))
    record = root / "build/test/demo-version.json"
    record.parent.mkdir(parents=True)
    record.write_text("an earlier run's record")

    assert hostnative.check(file="smoked-bin", timeout=30, results="demo-version") == 1

    assert not record.exists()
    assert "a smoke of a binary nobody ran on its own machine" in capsys.readouterr().err


# --- the written tree (si#1249) ------------------------------------------------------------------------------

#: A `gen` that writes the tree its first argument names: `a.txt` and `sub/b.txt`, LF.
GEN = '#!/bin/sh\nmkdir -p "$1/sub"\nprintf "one\\n" > "$1/a.txt"\nprintf "two\\n" > "$1/sub/b.txt"\necho written\n'


def _expected(root: Path, files: dict[str, bytes]) -> None:
    for name, body in files.items():
        path = root / "case/expected" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)


def _checkout(root: Path) -> Path:
    """The product as a git checkout, which `written:` asks whether it holds tracked files."""
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def _gen(root: Path) -> None:
    _smoke(root, GEN)


def _compare(root: Path, **kwargs) -> int:
    args = {"file": "smoked-bin", "argv": str(root / "case/gen"), "timeout": 30, "results": "demo-version",
            "written": "case/gen", "expected": "case/expected", **kwargs}
    return hostnative.check(**args)


posix = pytest.mark.skipif(not HERE or os.name == "nt", reason="the smoke runs a POSIX shell script")


@posix
def test_a_written_tree_equal_to_the_expected_one_byte_for_byte_is_green(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _gen(root)
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})

    assert _compare(root) == 0
    assert "holds the 2 file(s) of `expected: case/expected`, byte for byte" in _said(capsys)
    record = json.loads((root / "build/test/demo-version.json").read_text())
    assert record["verdict"] == 0
    assert record["tree"] == {"written": "case/gen", "expected": "case/expected", "compared": True, "verdict": 0,
                              "differing": 0, "missing": 0, "extra": 0, "irregular": 0, "removed": True}


@posix
def test_a_green_compare_removes_the_written_tree_so_no_later_step_picks_it_up(tmp_path, monkeypatch, capsys):
    """si#1273: firn's acceptance level copied a fixture whole and saw the gen/ a green compare had left."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _gen(root)
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})

    assert _compare(root) == 0
    assert not (root / "case/gen").exists()
    assert (root / "case/expected/a.txt").read_bytes() == b"one\n"
    assert "removed `written: case/gen` after the green compare" in _said(capsys)


@posix
def test_a_written_tree_that_cannot_be_removed_after_a_green_compare_is_red(tmp_path, monkeypatch, capsys):
    """A leftover tree is what a later step would pick up, so a failed removal is no green."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _gen(root)
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})

    def refused(path, *args, **kwargs):  # nothing is there before the run, so this is the removal after the compare
        raise PermissionError(13, "Permission denied", str(path))

    with monkeypatch.context() as patch:
        patch.setattr(hostnative.shutil, "rmtree", refused)
        assert _compare(root) == 1
    said = _said(capsys)
    assert "could not be removed after the green compare" in said
    assert "a later step would pick it up as its own" in said
    record = json.loads((root / "build/test/demo-version.json").read_text())
    assert record["verdict"] == 1
    assert record["tree"]["verdict"] == 0 and record["tree"]["removed"] is False


@posix
def test_a_removal_that_returns_and_leaves_the_tree_is_red_never_removed(tmp_path, monkeypatch, capsys):
    """`removed: true` is observed after the removal, not assumed from it returning."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _gen(root)
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})

    with monkeypatch.context() as patch:
        patch.setattr(hostnative.shutil, "rmtree", lambda path, *args, **kwargs: None)
        assert _compare(root) == 1
    assert (root / "case/gen/a.txt").exists()
    said = _said(capsys)
    assert "is still there after it was removed after the green compare" in said
    assert "a later step would pick it up as its own" in said
    record = json.loads((root / "build/test/demo-version.json").read_text())
    assert record["verdict"] == 1 and record["tree"]["removed"] is False


@posix
def test_a_differing_tree_names_every_file_that_differs_is_missing_or_is_extra(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _gen(root)
    _expected(root, {"a.txt": b"ONE\n", "sub/b.txt": b"two\n", "c.txt": b"three\n", "sub/d.txt": b"four\n"})
    (root / "case/expected/sub/b.txt").unlink()

    assert _compare(root) == 1

    said = _said(capsys)
    assert "(1 differ, 2 missing, 1 extra, 0 not a regular file)" in said
    assert "  differs: a.txt\n" in said
    assert "  missing: c.txt" in said and "  missing: sub/d.txt" in said
    assert "  extra:   sub/b.txt" in said
    record = json.loads((root / "build/test/demo-version.json").read_text())
    assert record["verdict"] == 1
    assert record["tree"] == {"written": "case/gen", "expected": "case/expected", "compared": True, "verdict": 1,
                              "differing": 1, "missing": 2, "extra": 1, "irregular": 0, "removed": False}
    assert (root / "case/gen/a.txt").read_bytes() == b"one\n", "a red compare keeps the tree: it is the evidence"
    assert "kept `written: case/gen` as the evidence" in said


@posix
def test_a_file_that_differs_only_in_line_endings_is_red_and_says_so(tmp_path, monkeypatch, capsys):
    """si#1250: strict bytes on every system; the CRLF fold is a diagnosis, never a pass."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _gen(root)
    _expected(root, {"a.txt": b"one\r\n", "sub/b.txt": b"two\n"})

    assert _compare(root) == 1
    assert "differs: a.txt (only in its line endings" in (said := _said(capsys))
    assert "`-text` in .gitattributes" in said


@posix
def test_a_run_that_writes_no_tree_is_red_never_no_differences(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, "#!/bin/sh\necho nothing\n")
    _expected(root, {"a.txt": b"one\n"})

    assert _compare(root) == 1
    assert "the run wrote no file under `written: case/gen`" in _said(capsys)
    assert json.loads((root / "build/test/demo-version.json").read_text())["verdict"] == 1


@posix
def test_a_tree_an_earlier_run_left_is_removed_before_the_run(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, "#!/bin/sh\necho nothing\n")
    _expected(root, {"a.txt": b"one\n"})
    left = root / "case/gen/a.txt"
    left.parent.mkdir(parents=True)
    left.write_bytes(b"one\n")

    assert _compare(root) == 1
    assert not left.exists()


@pytest.mark.parametrize("files", [None, {}], ids=["missing", "empty"])
def test_an_expected_tree_that_is_missing_or_empty_is_refused_before_the_run(tmp_path, monkeypatch, capsys, files):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _gen(root)
    if files is not None:
        (root / "case/expected/sub").mkdir(parents=True)

    assert _compare(root) == 1
    assert "`expected: case/expected` holds no file" in _said(capsys)
    assert not (root / "case/gen").exists()
    assert not (root / "build/test/demo-version.json").exists()


@pytest.mark.parametrize("kwargs, said", [
    ({"expected": ""}, "`written:` is given without `expected:`"),
    ({"written": ""}, "`expected:` is given without `written:`"),
    ({"written": "case/expected/gen"}, "overlap"),
    ({"written": "case"}, "overlap"),
    ({"written": "../gen"}, "is not a directory name"),
])
def test_trees_named_half_or_overlapping_or_outside_are_refused(tmp_path, monkeypatch, capsys, kwargs, said):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _gen(root)
    _expected(root, {"a.txt": b"one\n"})

    assert _compare(root, **kwargs) == 1
    assert said in _said(capsys)
    assert (root / "case/expected/a.txt").exists()


@posix
def test_a_red_run_says_the_tree_was_not_compared_and_records_so(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, '#!/bin/sh\nmkdir -p "$1"\nprintf "half\\n" > "$1/a.txt"\nexit 3\n')
    _expected(root, {"a.txt": b"one\n"})

    assert _compare(root) == 3
    assert (root / "case/gen/a.txt").read_bytes() == b"half\n", "a red run keeps what it wrote"
    assert "the run was red, so `written: case/gen` was not compared with `expected: case/expected`" in _said(capsys)
    record = json.loads((root / "build/test/demo-version.json").read_text())
    assert record["tree"] == {"written": "case/gen", "expected": "case/expected", "compared": False, "verdict": None,
                              "removed": False}


@pytest.mark.parametrize("written, word", [("build/release", "file"), ("build/release/files", "file"),
                                           ("case/in", "stdin")])
def test_a_written_tree_that_holds_the_file_or_the_stdin_is_refused_before_anything_is_removed(
        tmp_path, monkeypatch, capsys, written, word):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    binary = _smoke(root, GEN)
    fed = root / "case/in/frames.txt"
    fed.parent.mkdir(parents=True)
    fed.write_text("x\n")
    _expected(root, {"a.txt": b"one\n"})

    assert _compare(root, written=written, stdin="case/in/frames.txt") == 1

    assert f"the {word} this run needs" in _said(capsys)
    assert binary.exists() and fed.exists()
    assert not (root / "build/test/demo-version.json").exists()


def test_a_written_tree_that_holds_tracked_files_is_refused(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, GEN)
    _expected(root, {"a.txt": b"one\n"})
    source = root / "src/main.c"
    source.parent.mkdir()
    source.write_text("int main;\n")
    subprocess.run(["git", "-C", str(root), "add", "src/main.c"], check=True)

    assert _compare(root, written="src") == 1

    assert "`written: src` holds 1 file(s) git tracks (first: src/main.c)" in _said(capsys)
    assert source.exists()


def test_a_written_tree_git_cannot_answer_for_is_refused_never_untracked(tmp_path, monkeypatch, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, GEN)
    _expected(root, {"a.txt": b"one\n"})
    left = root / "case/gen/kept.txt"
    left.parent.mkdir(parents=True)
    left.write_text("not removed\n")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))

    assert _compare(root) == 1

    assert "git could not say whether `written: case/gen` holds tracked files" in _said(capsys)
    assert left.exists()


def test_a_symlinked_written_tree_that_aliases_the_expected_one_is_refused(tmp_path, monkeypatch, capsys):
    """Compared with itself it would be green; the overlap is decided on the resolved paths."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, "#!/bin/sh\necho nothing\n")
    _expected(root, {"a.txt": b"one\n"})
    (root / "case/gen").symlink_to(root / "case/expected")

    assert _compare(root) == 1

    assert "overlap" in _said(capsys)
    assert (root / "case/expected/a.txt").exists()


def test_a_written_tree_that_a_symlink_leads_out_of_the_root_is_refused(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, GEN)
    _expected(root, {"a.txt": b"one\n"})
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep\n")
    (root / "case/link").symlink_to(outside)

    assert _compare(root, written="case/link/gen") == 1

    assert "which is not a directory under the product root" in _said(capsys)
    assert (outside / "precious.txt").exists()


# --- what else the run leaves (si#1292) ----------------------------------------------------------------------

#: firn's shape: the tree, and beside it a build cache that ignores itself, so a plain `git status` shows nothing.
CACHING = GEN + 'mkdir -p "$1/../.cache"\nprintf "*\\n" > "$1/../.cache/.gitignore"\n' \
                'printf "x\\n" > "$1/../.cache/build.bin"\n'


def _record_of(root: Path) -> dict:
    return json.loads((root / "build/test/demo-version.json").read_text())


@posix
def test_a_green_compare_removes_what_removes_names_and_nothing_else(tmp_path, monkeypatch, capsys):
    """firn's acceptance refuses a fixture that ships a dot folder, and `firn gen` left `.firn-cache/` in it."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, CACHING + 'printf "log\\n" > "$1/../run.log"\n')
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})

    assert _compare(root, removes=["case/.cache"]) == 0

    assert sorted(each.name for each in (root / "case").iterdir()) == ["expected", "run.log"]
    assert "removed `removes: case/.cache` after the green run" in _said(capsys)
    assert _record_of(root)["removes"] == {"case/.cache": "removed"}


@posix
def test_a_leftover_of_an_earlier_run_is_removed_before_the_run_and_said(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, '#!/bin/sh\n[ -e "$1" ] && exit 9\nexit 0\n')
    left = root / "case/.cache/build.bin"
    left.parent.mkdir(parents=True)
    left.write_text("stale\n")

    assert _compare(root, argv=str(left.parent), written="", expected="", removes=["case/.cache"]) == 0

    said = _said(capsys)
    assert "removed `removes: case/.cache` before the run" in said
    assert "`removes: case/.cache` was not there after the run" in said
    assert _record_of(root)["removes"] == {"case/.cache": "absent"} and "tree" not in _record_of(root)


@posix
def test_a_green_run_without_a_written_tree_removes_a_file_and_a_directory(tmp_path, monkeypatch):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, CACHING + 'printf "log\\n" > "$1/../run.log"\n')

    assert _compare(root, written="", expected="", removes=["case/.cache", "case/run.log"]) == 0

    assert [each.name for each in (root / "case").iterdir()] == ["gen"]


@posix
@pytest.mark.parametrize("script, expected, rc", [(CACHING, b"ONE\n", 1), (CACHING + "exit 3\n", b"one\n", 3)],
                         ids=["red compare", "red run"])
def test_a_red_verdict_keeps_what_removes_names_as_the_evidence(tmp_path, monkeypatch, capsys, script, expected, rc):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, script)
    _expected(root, {"a.txt": expected, "sub/b.txt": b"two\n"})

    assert _compare(root, removes=["case/.cache"]) == rc

    assert (root / "case/.cache/build.bin").exists()
    assert "what `removes:` names is kept as the evidence: case/.cache" in _said(capsys)
    assert _record_of(root)["removes"] == {"case/.cache": "kept"}


@posix
def test_a_removes_path_that_stays_after_a_green_run_is_red(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, CACHING + 'printf "log\\n" > "$1/../run.log"\n')
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})
    real = shutil.rmtree

    with monkeypatch.context() as patch:
        patch.setattr(hostnative.shutil, "rmtree",
                      lambda path, *args, **kwargs: None if path.name == ".cache" else real(path, *args, **kwargs))
        assert _compare(root, removes=["case/.cache", "case/run.log"]) == 1

    assert "is still there after it was removed after the green run" in _said(capsys)
    record = _record_of(root)
    assert record["verdict"] == 1 and record["tree"]["removed"] is True
    assert record["removes"] == {"case/.cache": "failed", "case/run.log": "removed"}


@pytest.mark.parametrize("removes, said", [
    ("case/.cache", "`removes:` is a list of paths"),
    ([7], "`removes:` is a list of paths"),
    ({"case/.cache": "why"}, "`removes:` is a list of paths"),
    (["../cache"], "is not a directory name"),
    ([""], "is empty"),
    (["case/expected"], "overlap"),
    (["case"], "overlap"),
    (["case/expected/sub"], "overlap"),
    (["build/release"], "holds build/release/files/demo-bin, the file this run needs"),
    (["in"], "holds in/frames.txt, the stdin this run needs"),
    (["src"], "`removes: src` holds 1 file(s) git tracks (first: src/main.c)"),
    (["src/main.c"], "`removes: src/main.c` holds 1 file(s) git tracks"),
    (["to-src"], "`removes: to-src` holds 1 file(s) git tracks (first: src/main.c)"),
    (["tracked-link"], "`removes: tracked-link` holds 1 file(s) git tracks (first: tracked-link)"),
    (["out/precious.txt"], "is not a path under the product root"),
    (["out"], "is not a path under the product root"),
])
def test_a_removes_that_would_take_something_else_is_refused_before_anything_is_removed(
        tmp_path, monkeypatch, capsys, removes, said):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    binary = _smoke(root, GEN)
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})
    outside = tmp_path / "outside"
    for path in (root / "in/frames.txt", root / "src/main.c", outside / "precious.txt", root / "case/gen/old.txt",
                 root / "first/kept.txt"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
    (root / "out").symlink_to(outside)
    (root / "to-src").symlink_to(root / "src")
    (root / "tracked-link").symlink_to(root / "nowhere")
    subprocess.run(["git", "-C", str(root), "add", "src/main.c", "tracked-link"], check=True)
    named = ["first", *removes] if isinstance(removes, list) else removes

    assert _compare(root, stdin="in/frames.txt", removes=named) == 1

    assert said in _said(capsys)
    for path in (binary, root / "in/frames.txt", root / "src/main.c", outside / "precious.txt",
                 root / "case/expected/a.txt", root / "case/gen/old.txt", root / "first/kept.txt"):
        assert path.exists(), path
    assert (root / "tracked-link").is_symlink()
    assert not (root / "build/test/demo-version.json").exists()


def test_a_removes_git_cannot_answer_for_is_refused_never_untracked(tmp_path, monkeypatch, capsys):
    root = _product(tmp_path / "p", monkeypatch)
    _smoke(root, GEN)
    left = root / "case/.cache/kept.txt"
    left.parent.mkdir(parents=True)
    left.write_text("not removed\n")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))

    assert _compare(root, written="", expected="", removes=["case/.cache"]) == 1

    assert "git could not say whether `removes: case/.cache` holds tracked files" in _said(capsys)
    assert left.exists()


@posix
def test_a_removes_path_that_is_a_symlink_goes_as_the_link_and_its_target_stays(tmp_path, monkeypatch):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, '#!/bin/sh\nln -s "$1" "$2"\n')
    precious = root / "store/precious.txt"
    precious.parent.mkdir()
    precious.write_text("keep\n")
    (root / "cache").symlink_to(root / "store")

    assert _compare(root, argv=f"{root / 'store'} {root / 'cache'}", written="", expected="", removes=["cache"]) == 0

    assert precious.exists() and not (root / "cache").is_symlink()


# --- the guard both share: git's directory, a submodule, another spelling (si#1292) -----------------------------

IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "protocol.file.allow=always")


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *IDENTITY, *args], check=True, capture_output=True)


def _named(root: Path, word: str, path: str) -> int:
    """`path` named by `written:` (with an expected tree) or by `removes:`."""
    _smoke(root, GEN)
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})
    return _compare(root, written=path) if word == "written" else _compare(root, removes=[path])


both = pytest.mark.parametrize("word", ["written", "removes"])


@both
@pytest.mark.parametrize("path", [".git", ".git/objects", ".git/not-there"])
def test_a_path_in_gits_own_directory_is_refused(tmp_path, monkeypatch, capsys, word, path):
    """`git ls-files -- .git` answers nothing with rc 0, so "nothing tracked" said yes to deleting the history."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))

    assert _named(root, word, path) == 1

    assert f"`{word}: {path}` would take git's own directory" in _said(capsys)
    assert (root / ".git/HEAD").exists() and (root / ".git/objects").is_dir()


@both
@pytest.mark.parametrize("path", ["store", "store/repo.git", "store/repo.git/refs", ".git"])
def test_a_git_directory_kept_elsewhere_under_the_root_is_refused_as_is_the_file_that_names_it(
        tmp_path, monkeypatch, capsys, word, path):
    """The checkout's `.git` is a file here, and the directory it names lies in `store/`, which holds nothing tracked."""
    root = _product(tmp_path / "p", monkeypatch)
    (root / "store").mkdir()
    subprocess.run(["git", "init", "-q", "--separate-git-dir", str(root / "store/repo.git"), str(root)], check=True)

    assert _named(root, word, path) == 1

    assert f"`{word}: {path}` would take git's own directory" in _said(capsys)
    assert (root / ".git").is_file() and (root / "store/repo.git/HEAD").exists()


@both
@pytest.mark.parametrize("path", [".git", "main.git", "main.git/refs", "main.git/worktrees/p"])
def test_a_worktrees_git_file_and_the_common_directory_are_refused(tmp_path, monkeypatch, capsys, word, path):
    """In a worktree `--git-dir` is `<common>/worktrees/<name>`; the common one, with every branch, is another path."""
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", str(seed)], check=True)
    _git(seed, "commit", "--allow-empty", "-m", "x")
    root = tmp_path / "p"
    _git(seed, "worktree", "add", "--detach", str(root))
    # the common directory moved under the worktree's root, where a path can name it
    shutil.move(seed / ".git", root / "main.git")
    (root / ".git").write_text(f"gitdir: {root / 'main.git/worktrees/p'}\n")
    _product(root, monkeypatch)

    assert _named(root, word, path) == 1

    assert f"`{word}: {path}` would take git's own directory" in _said(capsys)
    assert (root / ".git").is_file() and (root / "main.git/HEAD").exists()


@both
def test_a_path_in_a_submodule_holds_what_the_submodule_tracks(tmp_path, monkeypatch, capsys, word):
    """The product's own index names the submodule and none of its files, so a path inside it listed nothing."""
    library = tmp_path / "library"
    (library / "src").mkdir(parents=True)
    (library / "src/lib.c").write_text("int lib;\n")
    subprocess.run(["git", "init", "-q", str(library)], check=True)
    _git(library, "add", "src")
    _git(library, "commit", "-m", "x")
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _git(root, "submodule", "add", str(library), "vendor")

    assert _named(root, word, "vendor/src") == 1

    assert f"`{word}: vendor/src` holds 1 file(s) git tracks (first: vendor/src/lib.c)" in _said(capsys)
    assert (root / "vendor/src/lib.c").exists()


@both
def test_a_tracked_file_under_another_spelling_is_refused_when_it_is_the_same_file(tmp_path, monkeypatch, capsys, word):
    """The substitute every disk has for a case-insensitive one: a hard link, one file under two spellings."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (root / "notes").write_text("tracked\n")
    subprocess.run(["git", "-C", str(root), "add", "notes"], check=True)
    if not (root / "Notes").exists():
        os.link(root / "notes", root / "Notes")

    assert _named(root, word, "Notes") == 1

    assert f"`{word}: Notes` holds 1 file(s) git tracks (first: notes)" in _said(capsys)
    assert (root / "notes").exists() and (root / "Notes").exists()


@posix
@both
def test_a_path_beside_a_tracked_one_in_another_case_is_another_path_on_a_case_sensitive_disk(
        tmp_path, monkeypatch, word):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    tracked = root / "case/Gen/a.txt"
    tracked.parent.mkdir(parents=True)
    tracked.write_text("tracked\n")
    if (root / "case/gen").exists():
        pytest.skip("this disk folds case, so the two are one path")
    subprocess.run(["git", "-C", str(root), "add", "case/Gen"], check=True)
    left = root / "case/gen/old.txt"  # both spellings exist when the guard asks
    left.parent.mkdir()
    left.write_text("left\n")
    _smoke(root, GEN if word == "written" else "#!/bin/sh\necho ok\n")
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})

    assert _compare(root, **({} if word == "written" else {"written": "", "expected": "", "removes": ["case/gen"]})) == 0

    assert tracked.read_text() == "tracked\n" and not left.parent.exists()


#: Run in a mount namespace of its own: a tmpfs that folds case, and the task on a product checked out there.
FOLDED = r"""
import subprocess, sys
from pathlib import Path
mnt = Path(sys.argv[1])
root = mnt / "p"
made = subprocess.run(["mount", "-t", "tmpfs", "-o", "casefold,size=16m", "none", str(mnt)], capture_output=True, text=True)
if made.returncode == 0:
    root.mkdir()
    made = subprocess.run(["chattr", "+F", str(root)], capture_output=True, text=True)
if made.returncode:
    print("NO FOLDING DISK:", made.stderr.strip())
    sys.exit(77)
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import hostnative
for name, body in (("tests/case/a", "tracked"), ("expected/a", "one"), ("build/bin/demo", "#!/bin/sh")):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(body + "\n")
(root / "build/bin/demo").chmod(0o755)
(root / "demo.yaml").write_text("product: demo\nwords: 2\nartifacts:\n  demo: { kind: binary, path: build/bin/demo, "
                                f"platform: {hostnative.host_platform()} }}\n")
subprocess.run(["git", "init", "-q", str(root)], check=True)
subprocess.run(["git", "-C", str(root), "add", "tests"], check=True)
assert (root / "TESTS/Case/A").exists()
context._current = ProductContext("demo", root, root / "demo.yaml")
for path in ("Tests/Case", "TESTS", "tests/case/A", ".GIT", ".Git/objects", "Build/Bin", "Expected"):
    for named in ({"written": path}, {"written": "out", "removes": [path]}):
        print(path, sorted(named), "rc", hostnative.check(file="demo", timeout=30, expected="expected", **named), flush=True)
        for kept in ("tests/case/a", ".git/HEAD", ".git/objects", "expected/a", "build/bin/demo"):
            assert (root / kept).exists(), (path, named, kept)
"""


@posix
def test_on_a_disk_that_folds_case_another_spelling_is_refused(tmp_path):
    """A real case-insensitive disk: a tmpfs with `casefold`, which needs root or a user namespace and a kernel that
    has it. Where it cannot be made, the hard-link test above is what runs."""
    if shutil.which("unshare") is None or shutil.which("chattr") is None:
        pytest.skip("no unshare or chattr, so no case-folding disk can be made here")
    (tmp_path / "mnt").mkdir()
    space = ["unshare", "-m"] if os.geteuid() == 0 else ["unshare", "-Urm"]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(each for each in sys.path if each)}
    done = subprocess.run([*space, sys.executable, "-c", FOLDED, str(tmp_path / "mnt")], capture_output=True,
                          text=True, timeout=120, env=env)
    said = done.stdout + done.stderr
    if done.returncode == 77 or "unshare:" in done.stderr:
        pytest.skip(f"no case-folding disk can be made here: {said.strip()[:200]}")

    assert done.returncode == 0, said
    assert said.count("rc 1\n") == 14, said
    assert said.count("git tracks (first: tests/case/a)") == 6, said
    assert said.count("would take git's own directory") == 4, said
    assert said.count("the file this run needs") == 2 and said.count("overlap") == 2, said


# --- the guard asked again after the run, and what it asks git (si#1292, review) ----------------------------------

def _uncompared(root: Path, *removes: str, **kwargs) -> int:
    return _compare(root, written="", expected="", removes=list(removes), **kwargs)


def _tracked(root: Path, name: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("tracked\n")
    subprocess.run(["git", "-C", str(root), "add", name], check=True)
    return path


@posix
@pytest.mark.parametrize("target, said", [("outside", "is not a path under the product root"),
                                          ("p/src", "holds 1 file(s) git tracks (first: src/x/main.c)")])
def test_a_run_that_puts_a_symlink_on_the_way_to_a_removes_path_deletes_nothing_behind_it(
        tmp_path, monkeypatch, capsys, target, said):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    kept = _tracked(root, "src/x/main.c") if target == "p/src" else tmp_path / "outside/x/precious"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text("keep\n")
    (root / "work").mkdir()
    _smoke(root, f"#!/bin/sh\nrmdir '{root}/work'\nln -s '{tmp_path / target}' '{root}/work'\n")

    assert _uncompared(root, "work/x") == 1

    assert kept.read_text() == "keep\n"
    assert said in (out := _said(capsys)) and "after the green run" in out
    record = _record_of(root)
    assert record["verdict"] == 1 and record["removes"] == {"work/x": "failed"}


@posix
@pytest.mark.parametrize("target", ["outside", "p/src"])
def test_a_run_that_puts_a_symlink_on_the_way_to_its_written_tree_deletes_nothing_behind_it(
        tmp_path, monkeypatch, capsys, target):
    """The tree behind the link equals the expected one, so a compare alone would be green and remove it."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    kept = _tracked(root, "src/gen/a.txt") if target == "p/src" else tmp_path / "outside/gen/a.txt"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text("one\n")
    (root / "work").mkdir()
    _smoke(root, f"#!/bin/sh\nrmdir '{root}/work'\nln -s '{tmp_path / target}' '{root}/work'\n")
    _expected(root, {"a.txt": b"one\n"})
    (root / "case/.cache").mkdir()

    assert _compare(root, written="work/gen", removes=["case/.cache"]) == 1

    assert kept.read_text() == "one\n"
    record = _record_of(root)
    assert record["verdict"] == 1
    assert record["tree"] == {"written": "work/gen", "expected": "case/expected", "compared": False, "verdict": None,
                              "removed": False}


@posix
def test_a_link_the_run_repoints_is_not_followed_to_a_place_nothing_cleared(tmp_path, monkeypatch, capsys):
    """`v2/.cache` was there before the run and is nobody's to delete: what the guard cleared was `v1/.cache`."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (root / "v1").mkdir()
    (root / "v2/.cache").mkdir(parents=True)
    (root / "v2/.cache/mine").write_text("keep\n")
    (root / "current").symlink_to("v1")
    _smoke(root, f"#!/bin/sh\ncd '{root}'\nrm current\nln -s v2 current\n")

    assert _uncompared(root, "current/.cache") == 1

    assert (root / "v2/.cache/mine").read_text() == "keep\n"
    assert "the run moved `removes: current/.cache`" in _said(capsys)
    assert _record_of(root)["removes"] == {"current/.cache": "failed"}


@posix
def test_one_path_refused_after_the_run_removes_nothing(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (tmp_path / "outside/x").mkdir(parents=True)
    (root / "work").mkdir()
    _smoke(root, CACHING + f"rmdir '{root}/work'\nln -s '{tmp_path}/outside' '{root}/work'\n")
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})

    assert _compare(root, removes=["case/.cache", "work/x", "case/never"]) == 1

    assert (root / "case/.cache/build.bin").exists() and (root / "case/gen/a.txt").exists()
    assert (tmp_path / "outside/x").exists() and "so nothing was removed" in _said(capsys)
    record = _record_of(root)
    assert record["removes"] == {"case/.cache": "kept", "work/x": "failed", "case/never": "absent"}
    assert record["tree"]["verdict"] == 0 and record["tree"]["removed"] is False and record["verdict"] == 1


def _swap(root: Path, outside: Path) -> None:
    """What a process the run left behind may do at any moment: `work` becomes a link out of the root."""
    if not (root / "work").is_symlink():
        shutil.move(root / "work", root / "work.was")
        (root / "work").symlink_to(outside)


@posix
def test_a_parent_swapped_after_the_look_is_seen_before_the_written_tree_is_removed(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (tmp_path / "outside/gen").mkdir(parents=True)
    (tmp_path / "outside/gen/precious").write_text("keep\n")
    _smoke(root, CACHING + f"touch '{root}/other'\n")
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})
    real = hostnative._aim

    def aim(*args, **kwargs):
        found = real(*args, **kwargs)
        _swap(root, tmp_path / "outside")
        return found

    with monkeypatch.context() as patch:
        patch.setattr(hostnative, "_aim", aim)
        assert _compare(root, argv=str(root / "work/gen"), written="work/gen", removes=["other"]) == 1

    assert (tmp_path / "outside/gen/precious").exists()
    record = _record_of(root)
    assert record["tree"]["removed"] is False and record["removes"] == {"other": "kept"}


@posix
def test_a_parent_swapped_during_the_sweep_is_seen_before_its_own_path_and_stops_it(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (tmp_path / "outside/x").mkdir(parents=True)
    _smoke(root, f"#!/bin/sh\ncd '{root}'\nmkdir -p a/x work/x z/x\n")
    real = hostnative._cleared

    def cleared(out, when, *args, **kwargs):
        found = real(out, when, *args, **kwargs)
        if when == hostnative.AFTER:
            _swap(root, tmp_path / "outside")
        return found

    with monkeypatch.context() as patch:
        patch.setattr(hostnative, "_cleared", cleared)
        assert _uncompared(root, "a/x", "work/x", "z/x") == 1

    assert (tmp_path / "outside/x").exists() and (root / "z/x").exists()
    assert _record_of(root)["removes"] == {"a/x": "removed", "work/x": "failed", "z/x": "kept"}


@posix
def test_a_link_and_a_path_through_it_are_both_removed(tmp_path, monkeypatch):
    """The path through the link goes first, or it would lead elsewhere once the link is gone."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (root / "store").mkdir()
    _smoke(root, f"#!/bin/sh\ncd '{root}'\n[ -e link ] || ln -s store link\nmkdir store/x\n")
    (root / "link").symlink_to("store")

    assert _uncompared(root, "link/x") == 0
    assert not (root / "store/x").exists() and (root / "link").is_symlink()
    assert hostnative._deepest_first(["link", "link/x", "a"]) == ["link/x", "link", "a"]


@posix
def test_a_tree_that_changes_during_the_compare_is_red_with_a_record(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _gen(root)
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})
    real = hostnative._entries

    def entries(tree):
        found = real(tree)
        if tree.name == "gen":
            (tree / "a.txt").unlink()  # listed, and gone before it is read
        return found

    with monkeypatch.context() as patch:
        patch.setattr(hostnative, "_entries", entries)
        assert _compare(root, removes=["case/.cache"]) == 1

    assert "a.txt" in _said(capsys)
    record = _record_of(root)
    assert record["verdict"] == 1 and record["tree"]["compared"] is False and record["tree"]["removed"] is False
    assert (root / "case/gen/sub/b.txt").exists()


def test_a_remote_git_call_leaves_out_the_variables_it_was_told_to(tmp_path, monkeypatch):
    """`GIT_DIR` of another repository, whose `origin` leads nowhere."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    _checkout(upstream)
    _git(upstream, "commit", "--allow-empty", "-m", "x")
    root, other = tmp_path / "root", tmp_path / "other"
    for each, url in ((root, upstream), (other, tmp_path / "nowhere")):
        each.mkdir()
        _checkout(each)
        _git(each, "remote", "add", "origin", str(url))
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))

    assert not gitops.git(root, "ls-remote", "origin").ok
    assert "HEAD" in gitops.git(root, "ls-remote", "origin", without=("GIT_DIR",)).out


@posix
def test_a_written_tree_the_run_moved_is_not_compared_since_nothing_cleared_it(tmp_path, monkeypatch, capsys):
    """`v2/gen` is an earlier run's and equals the expected tree; this run wrote nothing."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (root / "v1").mkdir()
    (root / "v2/gen").mkdir(parents=True)
    (root / "v2/gen/a.txt").write_text("one\n")
    (root / "current").symlink_to("v1")
    _smoke(root, f"#!/bin/sh\ncd '{root}'\nrm current\nln -s v2 current\n")
    _expected(root, {"a.txt": b"one\n"})

    assert _compare(root, written="current/gen") == 1

    assert "the run moved `written: current/gen`" in _said(capsys)
    assert (root / "v2/gen/a.txt").exists() and _record_of(root)["tree"]["compared"] is False


@both
@pytest.mark.parametrize("name", ["GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS",
                                  "GIT_ICASE_PATHSPECS"])
def test_a_pathspec_variable_does_not_hide_a_tracked_file(tmp_path, monkeypatch, capsys, word, name):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    kept = _tracked(root, "src/main.c")
    monkeypatch.setenv(name, "1")

    assert _named(root, word, "src") == 1

    assert "holds 1 file(s) git tracks (first: src/main.c)" in _said(capsys) and kept.exists()


@pytest.mark.parametrize("name", ["GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"])
def test_a_variable_that_points_git_at_another_repository_does_not_hide_a_tracked_file(
        tmp_path, monkeypatch, capsys, name):
    """A git hook hands `GIT_DIR` and `GIT_INDEX_FILE` to what it runs."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    kept = _tracked(root, "src/main.c")
    other = _checkout(tmp_path / "other")
    monkeypatch.setenv(name, str({"GIT_DIR": other / ".git", "GIT_INDEX_FILE": other / "no-index",
                                  "GIT_WORK_TREE": other}[name]))

    assert _named(root, "removes", "src") == 1

    assert "holds 1 file(s) git tracks (first: src/main.c)" in _said(capsys) and kept.exists()


def test_a_git_that_answers_for_another_work_tree_is_refused(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (tmp_path / "other").mkdir()
    _git(root, "config", "core.worktree", str(tmp_path / "other"))

    _smoke(root, GEN)
    assert _uncompared(root, "case/.cache") == 1

    said = _said(capsys)
    assert "git could not say whether `removes: case/.cache` holds tracked files" in said and "it answers for" in said


def test_an_index_that_is_gone_from_a_repository_with_commits_is_refused(tmp_path, monkeypatch, capsys):
    """Without an index `git ls-files` lists nothing with rc 0."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    kept = _tracked(root, "src/main.c")
    _git(root, "commit", "-m", "x")
    (root / ".git/index").unlink()

    assert _named(root, "removes", "src") == 1

    assert "its index" in _said(capsys) and kept.exists()


def test_an_index_git_cannot_read_is_refused(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    kept = _tracked(root, "src/main.c")
    (root / ".git/index").write_text("junk")

    assert _named(root, "removes", "src") == 1

    assert "git could not say whether" in _said(capsys) and kept.exists()


@posix
def test_a_product_in_a_directory_of_a_larger_repository_is_answered_by_that_one(tmp_path, monkeypatch, capsys):
    (tmp_path / "mono").mkdir()
    _checkout(tmp_path / "mono")
    root = _product(tmp_path / "mono/p", monkeypatch)
    _tracked(tmp_path / "mono", "p/src/main.c")
    _smoke(root, "#!/bin/sh\necho ok\n")
    (root / "left").write_text("x\n")

    assert _uncompared(root, "left") == 0 and not (root / "left").exists()
    assert _uncompared(root, "src") == 1
    assert "holds 1 file(s) git tracks (first: src/main.c)" in _said(capsys)


@posix
def test_a_red_run_tells_a_path_it_left_from_one_that_was_never_there(tmp_path, monkeypatch):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, CACHING + "exit 3\n")

    assert _uncompared(root, "case/.cache", "case/never") == 3

    assert _record_of(root)["removes"] == {"case/.cache": "kept", "case/never": "absent"}


@both
@pytest.mark.parametrize("path", ["clone/.git", "clone/.git/hooks", "clone/.GIT/hooks"])
def test_a_path_with_a_git_component_is_refused_in_any_repository(tmp_path, monkeypatch, capsys, word, path):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (root / "clone").mkdir()
    _checkout(root / "clone")

    assert _named(root, word, path) == 1

    assert f"`{word}: {path}` would take git's own directory" in _said(capsys)
    assert (root / "clone/.git/HEAD").exists()


@both
def test_a_git_component_that_is_a_symlink_is_refused_as_it_is_written(tmp_path, monkeypatch, capsys, word):
    """The resolved path no longer says `.git`; the declaration does."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    kept = root / "store/hooks/pre-push"
    kept.parent.mkdir(parents=True)
    kept.write_text("x\n")
    (root / "clone").mkdir()
    (root / "clone/.git").symlink_to(root / "store")

    assert _named(root, word, "clone/.git/hooks") == 1

    assert "would take git's own directory" in _said(capsys) and kept.exists()


@both
@pytest.mark.parametrize("inactive", [True, False], ids=["inactive submodule", "nested clone"])
def test_a_file_only_an_inner_repository_tracks_is_refused(tmp_path, monkeypatch, capsys, word, inactive):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    if inactive:
        library = tmp_path / "library"
        library.mkdir()
        _checkout(library)
        _tracked(library, "src/lib.c")
        _git(library, "commit", "-m", "x")
        _git(root, "submodule", "add", str(library), "vendor")
        _git(root, "config", "submodule.vendor.active", "false")
    else:
        (root / "vendor").mkdir()
        _checkout(root / "vendor")
        _tracked(root / "vendor", "src/lib.c")

    assert _named(root, word, "vendor/src") == 1

    assert "holds 1 file(s) git tracks (first: vendor/src/lib.c)" in _said(capsys)
    assert (root / "vendor/src/lib.c").exists()


@posix
def test_the_written_tree_named_again_in_removes_is_recorded_as_removed(tmp_path, monkeypatch):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, GEN)
    _expected(root, {"a.txt": b"one\n", "sub/b.txt": b"two\n"})

    assert _compare(root, removes=["case/gen", "case/gen/sub"]) == 0

    assert _record_of(root)["removes"] == {"case/gen": "removed", "case/gen/sub": "removed"}


@posix
@pytest.mark.parametrize("green", [True, False], ids=["green run", "red run"])
def test_a_path_the_disk_does_not_answer_for_is_never_absent(tmp_path, monkeypatch, capsys, green):
    """`Path.exists` answers False for a directory nobody may look into; the lookup is refused here by a stub, since
    root may look into every directory."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, f"#!/bin/sh\ntouch '{root}/ran'\nexit {0 if green else 3}\n")
    real = hostnative._lstat

    def closed(path):
        if (root / "ran").exists() and Path(path).name == ".cache":
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    with monkeypatch.context() as patch:
        patch.setattr(hostnative, "_lstat", closed)
        assert _uncompared(root, "case/.cache") == (1 if green else 3)

    assert _record_of(root)["removes"] == {"case/.cache": "failed" if green else "unknown"}
    assert "Permission denied" in _said(capsys)


def test_only_a_path_that_is_not_there_reads_as_absent(tmp_path, monkeypatch):
    (tmp_path / "file").write_text("x\n")
    assert hostnative._lstat(tmp_path / "none") is None and hostnative._lstat(tmp_path / "file/under") is None
    with pytest.raises(OSError):
        hostnative._lstat(tmp_path / ("x" * 5000))


@posix
def test_a_leftover_that_cannot_be_removed_before_the_run_stops_it(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    _smoke(root, f"#!/bin/sh\ntouch '{root}/ran'\n")
    (root / "case/.cache").mkdir(parents=True)

    with monkeypatch.context() as patch:
        patch.setattr(hostnative.shutil, "rmtree", lambda path, *args, **kwargs: None)
        assert _uncompared(root, "case/.cache") == 1

    assert "is still there after it was removed before the run" in _said(capsys)
    assert not (root / "ran").exists() and not (root / "build/test/demo-version.json").exists()


def test_a_removes_link_outside_the_root_is_refused_though_it_leads_back_in(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (tmp_path / "outside").mkdir()
    (root / "store").mkdir()
    (tmp_path / "outside/back").symlink_to(root / "store")
    (root / "out").symlink_to(tmp_path / "outside")

    assert _named(root, "removes", "out/back") == 1

    assert "is not a path under the product root" in _said(capsys)
    assert (tmp_path / "outside/back").is_symlink()


def test_a_removes_link_inside_the_expected_tree_is_refused_though_it_leads_out_of_it(tmp_path, monkeypatch, capsys):
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    (root / "store").mkdir()
    (root / "case/expected").mkdir(parents=True)
    (root / "case/expected/link").symlink_to(root / "store")

    assert _named(root, "removes", "case/expected/link") == 1

    assert "overlap" in _said(capsys) and (root / "case/expected/link").is_symlink()


@both
def test_a_tracked_directory_under_another_spelling_is_refused_where_the_disk_finds_it(
        tmp_path, monkeypatch, capsys, word):
    """The directory half of the folding guard without a folding disk, so no machine skips it: the one lookup the guard
    has (`_lstat`) answers for `Tests/case` with what is at `tests/case`, as such a disk does. Git and the refusal are
    real; that a real disk answers so is what the tmpfs test holds."""
    root = _checkout(_product(tmp_path / "p", monkeypatch))
    kept = _tracked(root, "tests/case/a")
    real = hostnative._lstat
    monkeypatch.setattr(hostnative, "_lstat", lambda path: real(Path(str(path).replace("/Tests/", "/tests/"))))

    assert _named(root, word, "Tests/case") == 1

    assert f"`{word}: Tests/case` holds 1 file(s) git tracks (first: tests/case/a)" in _said(capsys) and kept.exists()


def test_an_entry_that_is_not_a_regular_file_is_a_difference_named_with_its_kind(tmp_path, capsys):
    out, want = tmp_path / "gen", tmp_path / "expected"
    for tree in (out, want):
        tree.mkdir()
        (tree / "a.txt").write_bytes(b"one\n")
    (want / "sub").mkdir()
    (out / "empty").mkdir()
    (out / "dangling").symlink_to(tmp_path / "nowhere")
    (out / "loop").symlink_to(out)
    (want / "linked.txt").symlink_to(want / "a.txt")

    tree = hostnative.compare_trees(out, want, written="gen", expected="expected")

    assert tree["verdict"] == 1 and tree["irregular"] == 5
    said = _said(capsys)
    assert "not a regular file: dangling is a symlink in the written tree" in said
    assert "not a regular file: loop is a symlink in the written tree" in said
    assert "not a regular file: empty is an empty directory in the written tree" in said
    assert "not a regular file: sub is an empty directory in the expected tree" in said
    assert "not a regular file: linked.txt is a symlink in the expected tree" in said


# --- test:host-gradle (si#1248) ------------------------------------------------------------------------------

REPORTS = "build/test-results/acceptanceTest"

#: The build's own wrapper for `test:host-gradle`: it writes each file of the product's `scenario/` directory into
#: the reports directory, as Gradle writes one TEST-*.xml per test class, then exits with the rc in `rc` (0 without).
TESTING = f"""#!/bin/sh
echo "$*" > called
mkdir -p {REPORTS}
[ -d scenario ] && cp scenario/* {REPORTS}/
[ -f rc ] && exit "$(cat rc)"
exit 0
"""


def _junit(classname: str, cases: dict[str, str]) -> str:
    """One Gradle-shaped JUnit file: each case `passed`, `failed`, `error` or `skipped`."""
    body = {"passed": "", "failed": "<failure message='no'>trace</failure>", "error": "<error message='x'/>",
            "skipped": "<skipped/>"}
    rows = "".join(f"<testcase name='{name}' classname='{classname}'>{body[verdict]}</testcase>"
                   for name, verdict in cases.items())
    return f"<?xml version='1.0'?><testsuite name='{classname}' tests='{len(cases)}'>{rows}</testsuite>"


def _acceptance(root: Path, monkeypatch, files: dict[str, str], rc: int = 0) -> Path:
    # A runner sets its own summary file; a test that asks for one sets it after this, so no run writes into CI's.
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    _product(root, monkeypatch, _manifest() + "  acceptance-runs: { kind: test-result, path: build/test/acc.json }\n")
    wrapper = root / "gradlew"
    wrapper.write_text(TESTING, encoding="utf-8")
    wrapper.chmod(0o755)
    (root / "scenario").mkdir()
    for name, text in files.items():
        (root / "scenario" / name).write_text(text, encoding="utf-8")
    if rc:
        (root / "rc").write_text(str(rc), encoding="utf-8")
    return root


def _gradle_test(**kwargs) -> int:
    args = {"tool": "gradle", "target": "acceptanceTest", "args": ["-PnativeStatic=false"], "timeout": 60,
            "results_from": REPORTS, "results": "acceptance-runs", **kwargs}
    return hostnative.gradle_test(**args)


def _record(root: Path) -> dict:
    return json.loads((root / "build/test/acc.json").read_text(encoding="utf-8"))


posix_only = pytest.mark.skipif(os.name == "nt", reason="the stand-in gradlew is a POSIX shell script")


@posix_only
def test_every_fixture_is_said_with_its_verdict_and_a_green_run_is_green(tmp_path, monkeypatch, capsys):
    root = _acceptance(tmp_path / "p", monkeypatch, {
        "TEST-Scenario.xml": _junit("Scenario", {"03-hello-entity": "passed", "12-template-functions": "passed"})})
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    assert _gradle_test() == 0

    # review of si#1248: `--no-build-cache` last, so a FROM-CACHE task cannot restore an earlier run's reports
    assert (root / "called").read_text().split() == ["acceptanceTest", "-PnativeStatic=false", "--no-build-cache"]
    said = _said(capsys)
    assert "PASSED  Scenario::03-hello-entity" in said
    assert "PASSED  Scenario::12-template-functions" in said
    assert "2 passed, 0 failed" in said
    page = summary.read_text(encoding="utf-8")
    assert "| `Scenario::03-hello-entity` | passed |" in page and "| `Scenario::12-template-functions` | passed |" in page
    record = _record(root)
    assert record["verdict"] == 0 and record["ran"] is True and record["platform"] == HERE
    assert record["cases"] == [{"id": "Scenario::03-hello-entity", "verdict": "passed"},
                               {"id": "Scenario::12-template-functions", "verdict": "passed"}]


@posix_only
def test_a_failing_fixture_is_named_beside_the_passing_ones_and_the_run_is_red(tmp_path, monkeypatch, capsys):
    root = _acceptance(tmp_path / "p", monkeypatch, {
        "TEST-A.xml": _junit("A", {"01-ok": "passed", "02-broken": "failed"}),
        "TEST-B.xml": _junit("B", {"03-crash": "error", "04-later": "skipped"})}, rc=1)

    assert _gradle_test() == 1

    said = _said(capsys)
    assert "PASSED  A::01-ok" in said
    assert "FAILED  A::02-broken" in said
    assert "FAILED  B::03-crash" in said
    assert "SKIPPED B::04-later" in said
    assert "1 passed, 2 failed, 1 skipped" in said
    assert [case["verdict"] for case in _record(root)["cases"]] == ["passed", "failed", "failed", "skipped"]
    assert _record(root)["verdict"] == 1


@posix_only
def test_a_run_that_left_no_report_did_not_run_and_is_never_green(tmp_path, monkeypatch, capsys):
    root = _acceptance(tmp_path / "p", monkeypatch, {}, rc=1)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    assert _gradle_test() == 1

    said = _said(capsys)
    assert "did not run" in said and "PASSED" not in said
    assert "did not run" in summary.read_text(encoding="utf-8")
    assert _record(root) == {**_record(root), "ran": False, "verdict": 1, "cases": []}


@posix_only
def test_a_report_with_no_test_case_did_not_run_even_when_gradle_was_green(tmp_path, monkeypatch, capsys):
    root = _acceptance(tmp_path / "p", monkeypatch, {"TEST-Empty.xml": _junit("Empty", {})})

    assert _gradle_test() == 1

    assert "did not run" in _said(capsys)
    assert _record(root)["ran"] is False


@posix_only
def test_a_report_an_earlier_run_left_is_removed_before_the_run(tmp_path, monkeypatch, capsys):
    root = _acceptance(tmp_path / "p", monkeypatch, {}, rc=1)
    (root / REPORTS).mkdir(parents=True)
    (root / REPORTS / "TEST-Old.xml").write_text(_junit("Old", {"stale": "passed"}), encoding="utf-8")
    (root / REPORTS / "keep.txt").write_text("not a report", encoding="utf-8")

    assert _gradle_test() == 1

    assert "stale" not in _said(capsys)
    assert not (root / REPORTS / "TEST-Old.xml").exists()
    assert (root / REPORTS / "keep.txt").is_file()


@posix_only
def test_gradle_red_over_an_all_green_report_is_red_and_says_gradles_rc(tmp_path, monkeypatch, capsys):
    root = _acceptance(tmp_path / "p", monkeypatch, {"TEST-A.xml": _junit("A", {"01-ok": "passed"})}, rc=3)

    assert _gradle_test() == 1

    said = _said(capsys)
    assert "PASSED  A::01-ok" in said
    assert "failed with rc 3" in said
    assert _record(root)["verdict"] == 1 and _record(root)["rc"] == 3


@posix_only
def test_a_report_that_is_not_junit_xml_did_not_run(tmp_path, monkeypatch, capsys):
    _acceptance(tmp_path / "p", monkeypatch, {"TEST-A.xml": "<not xml"})

    assert _gradle_test() == 1

    assert "cannot be read as JUnit XML" in _said(capsys)


@pytest.mark.parametrize(("change", "said"), [
    ({"timeout": 0}, "`timeout: 0` is no limit"),
    ({"results_from": ""}, "no `results_from:`"),
    ({"tool": "maven"}, "`tool: maven` is no toolchain this kernel runs"),
    ({"target": " "}, "no `target:`"),
    ({"args": "-Px"}, "`args:` is a list"),
    ({"toolchains": "jdk"}, "it is the string 'jdk'")])
def test_a_gradle_test_without_what_it_needs_is_refused_by_name_and_runs_nothing(tmp_path, monkeypatch, capsys,
                                                                                 change, said):
    root = _acceptance(tmp_path / "p", monkeypatch, {"TEST-A.xml": _junit("A", {"01-ok": "passed"})})
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    assert _gradle_test(**change) == 1

    assert said in _said(capsys)
    assert not (root / "called").exists()
    # review of si#1248: a refusal is a run that did not run, said so in the record and the summary
    assert _record(root)["ran"] is False and _record(root)["verdict"] == 1 and said in _record(root)["why"]
    assert "did not run" in summary.read_text(encoding="utf-8")


@posix_only
def test_a_run_whose_every_case_was_skipped_did_not_run(tmp_path, monkeypatch, capsys):
    """Review of si#1248: no case passed and none failed is no verdict, as zero cases is - never green."""
    root = _acceptance(tmp_path / "p", monkeypatch, {"TEST-A.xml": _junit("A", {"01": "skipped", "02": "skipped"})})

    assert _gradle_test() == 1

    said = _said(capsys)
    assert "did not run" in said and "SKIPPED A::01" in said
    assert _record(root)["ran"] is False and len(_record(root)["cases"]) == 2


@posix_only
def test_a_toolchain_that_cannot_be_prepared_did_not_run_and_records_so(tmp_path, monkeypatch, capsys):
    root = _acceptance(tmp_path / "p", monkeypatch, {})
    (root / "gradlew").unlink()
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))

    assert _gradle_test(toolchains=None) == 1

    assert "no gradlew" in _said(capsys)
    assert _record(root)["ran"] is False


def test_a_results_from_outside_the_root_is_refused_and_did_not_run(tmp_path, monkeypatch, capsys):
    root = _acceptance(tmp_path / "p", monkeypatch, {})

    assert _gradle_test(results_from="../elsewhere") == 1

    assert "results_from" in _said(capsys)
    assert _record(root)["ran"] is False and not (root / "called").exists()


@posix_only
def test_a_gradle_test_past_its_timeout_has_no_verdict(tmp_path, monkeypatch, capsys):
    root = _acceptance(tmp_path / "p", monkeypatch, {})
    (root / "gradlew").write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")

    assert _gradle_test(timeout=1) == 1

    assert "did not finish within 1 s" in _said(capsys)
    assert _record(root)["ran"] is False


# --- si#1261: the advisory records compared across host cells ------------------------------------------------------

def _cell_record(root: Path, cell: str, cases: dict[str, str] | None, platform: str, why: str = "",
                 name: str = "") -> dict:
    """A cell of the comparison: its record written by the task's own writer, `hostnative._record`, into the directory
    its download lands in; `cases` None writes no record (the job handed nothing on)."""
    where = root / "simplon-advisory" / cell
    where.mkdir(parents=True)
    if cases is not None:
        hostnative._record(where / (name or f"{cell}.json"), "acceptanceTest", platform, int(bool(why) or "failed" in
                           cases.values()), not why, None if why else 0, why, list(cases.items()))
    return {"cell": f"test-{cell}", "words": f"test {cell}-acceptance", "result": "success" if cases is not None
            else "cancelled", "dir": f"simplon-advisory/{cell}", "record": name or f"{cell}.json"}


def _compared(root: Path, *cells: dict, compare: str | None = None) -> tuple[int, str, str]:
    """`ACROSS_CELLS_SCRIPT` run as the job runs it, a python of its own in the job's workspace: rc, stdout, summary."""
    summary = root / "summary.md"
    env = {**os.environ, "GITHUB_STEP_SUMMARY": str(summary),
           "COMPARE": compare if compare is not None else json.dumps(
               {"groups": [{"target": "acceptanceTest", "cells": list(cells)}]})}
    done = subprocess.run([sys.executable, "-I", "-c", hostnative.ACROSS_CELLS_SCRIPT], cwd=root, env=env,
                          capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout, summary.read_text(encoding="utf-8") if summary.exists() else ""


def test_a_case_that_fails_on_one_cell_and_passes_on_another_is_named_and_the_job_stays_green(tmp_path):
    rc, out, summary = _compared(
        tmp_path,
        _cell_record(tmp_path, "macos", {"S::03-hello": "passed", "S::09-symlink": "failed", "S::12-fn": "passed"},
                     "darwin/arm64"),
        _cell_record(tmp_path, "windows", {"S::03-hello": "passed", "S::09-symlink": "passed",
                                           "S::14-only-here": "failed"}, "windows/amd64"))

    assert rc == 0
    assert "**1 case fails on some cells and passes on others**, across all 2 cells" in summary
    assert "| `S::09-symlink` | test-macos | test-windows |" in summary
    # `:` and `,` end a workflow command's property, so the title escapes them.
    assert "::warning title=acceptanceTest%3A 1 case fails on some cells only (advisory)::S::09-symlink failed on " \
           "test-macos" in out
    assert "**2 cases are not in every record**" in summary
    # A case one record holds and the other does not is its own category, never a pass or a one-OS failure.
    assert "| `S::12-fn` | test-windows |" in summary and "| `S::14-only-here` | test-macos |" in summary
    assert "S::03-hello" not in summary
    assert "`test-macos` (`test macos-acceptance`): 3 cases on darwin/arm64" in summary


def test_a_cell_with_no_record_is_said_and_never_read_as_passed(tmp_path):
    rc, out, summary = _compared(
        tmp_path,
        _cell_record(tmp_path, "macos", {"S::03-hello": "passed", "S::09-symlink": "failed"}, "darwin/arm64"),
        _cell_record(tmp_path, "windows", None, "windows/amd64"))

    assert rc == 0
    assert "`test-windows` (`test windows-acceptance`): no record (its job's result: cancelled)" in summary
    assert "**Not compared**: 1 of 2 cells hold a record that ran" in summary
    assert "No case fails" not in summary and "pass on others" not in summary
    assert "::warning title=test windows-acceptance%3A no record to compare (advisory)::" in out


def test_a_record_that_did_not_run_is_said_with_its_reason_and_compares_nothing(tmp_path):
    rc, _, summary = _compared(
        tmp_path,
        _cell_record(tmp_path, "macos", {"S::03-hello": "passed"}, "darwin/arm64"),
        _cell_record(tmp_path, "windows", {"S::03-hello": "skipped"}, "windows/amd64",
                     why="every one of its 1 test cases was skipped"))

    assert rc == 0
    assert "`test-windows` (`test windows-acceptance`): did not run: every one of its 1 test cases was skipped" in summary
    assert "**Not compared**" in summary


def test_two_of_three_cells_compared_say_the_third_was_not(tmp_path):
    rc, _, summary = _compared(
        tmp_path,
        _cell_record(tmp_path, "macos", {"S::03-hello": "passed"}, "darwin/arm64"),
        _cell_record(tmp_path, "windows", {"S::03-hello": "passed"}, "windows/amd64"),
        _cell_record(tmp_path, "linux", None, "linux/amd64"))

    assert rc == 0
    assert ("No case fails on some cells and passes on others, across the 2 of 3 cells that hold a record; the "
            "others are not compared, so a case may fail there unseen.") in summary
    assert "across all" not in summary


def test_an_unreadable_record_is_said_as_such(tmp_path):
    cell = _cell_record(tmp_path, "windows", None, "windows/amd64")
    (tmp_path / "simplon-advisory" / "windows" / "windows.json").write_text("{not json", encoding="utf-8")

    rc, _, summary = _compared(tmp_path, _cell_record(tmp_path, "macos", {"S::a": "passed"}, "darwin/arm64"), cell)

    assert rc == 0
    assert "`test-windows` (`test windows-acceptance`): its record cannot be read (JSONDecodeError" in summary


def test_a_comparison_that_fails_itself_says_so_and_still_decides_nothing(tmp_path):
    rc, out, summary = _compared(tmp_path, compare="{}")

    assert rc == 0
    assert "**The comparison itself failed** (KeyError: 'groups')" in summary
    assert "::warning title=The comparison across cells failed (advisory)::KeyError: 'groups'" in out


def test_a_record_whose_name_does_not_end_in_json_is_read_where_the_upload_put_it(tmp_path):
    """si#1261 review M1: the record is opened by the name its declared path ends in, never looked for by a pattern,
    so a record named otherwise is read and never said to be missing under the wrong cause."""
    rc, _, summary = _compared(
        tmp_path,
        _cell_record(tmp_path, "macos", {"S::a": "failed"}, "darwin/arm64", name="acceptance.record"),
        _cell_record(tmp_path, "windows", {"S::a": "passed"}, "windows/amd64", name="acceptance"))

    assert rc == 0
    assert "| `S::a` | test-macos | test-windows |" in summary and "no record" not in summary
