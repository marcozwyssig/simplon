"""si#447: `build:compile` compiles the source into one `binary` for this host's platform, and is red for every
way the binary is not there and right. These run it with the host's toolchain; with `toolchains:` pinned it is
test_hostnative's (si#1233 merged the two).

The toolchain here is a `gradlew` the test writes into the product, a real process the body starts and waits
for: it writes the bytes it is told to, or fails, or hangs. That is the build's own wrapper path; a real
Gradle and a real native-image are not on this machine, so what Gradle itself does is outside this file
(the PR records a manual run against firn-builder's Gradle and native-image). The executable headers are
crafted per platform, and one test reads the real interpreter binary this suite runs on.

AAA; the name states the behaviour under test.
"""
from __future__ import annotations

import os
import shutil
import stat
import struct
from pathlib import Path

import pytest

from simplon.manifest import artifactsection, catalogue, context
from simplon.manifest import load as manifest_mod
from simplon.manifest.context import ProductContext
from simplon.model import artifactschema
from simplon.tasks import binary, githubrelease, hostnative, testrun

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the stand-in gradlew is a POSIX shell script")

OUT = "cli/build/native/nativeCompile/tool"


def _elf(machine: int) -> bytes:
    return b"\x7fELF" + bytes([2, 1, 1, 0]) + bytes(8) + struct.pack("<HH", 2, machine) + bytes(64)


def _macho(cpu: int) -> bytes:
    return struct.pack("<II", 0xFEEDFACF, cpu) + bytes(64)


def _pe(machine: int) -> bytes:
    head = bytearray(b"MZ" + bytes(0x3A) + struct.pack("<I", 0x40))
    return bytes(head) + b"PE\0\0" + struct.pack("<H", machine) + bytes(64)


HEADERS = {
    "linux/amd64": _elf(0x3E), "linux/arm64": _elf(0xB7),
    "darwin/amd64": _macho(0x01000007), "darwin/arm64": _macho(0x0100000C),
    "windows/amd64": _pe(0x8664), "windows/arm64": _pe(0xAA64),
}

HOST = binary.host_platform() or "unknown/unknown"


def _manifest(platform: str) -> str:
    return f"""
product: demo
words: 2
artifacts:
  tool:
    kind: binary
    path: {OUT}
    platform: {platform}
    asset_name: "tool-{{tag}}-{platform.replace('/', '-')}"
  notes: {{ kind: release-notes, path: build/notes.md }}
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product declaring the binary `tool` for this host, with a `gradlew` that does what `script` says."""
    root = tmp_path / "demo"
    root.mkdir()
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, root / "demo.yaml"))

    def make(platform: str = HOST, script: str = "", payload: bytes = b"") -> Path:
        (root / "demo.yaml").write_text(_manifest(platform), encoding="utf-8")
        (root / "payload").write_bytes(payload)
        wrapper = root / "gradlew"
        wrapper.write_text("#!/bin/sh\necho \"$@\" > \"$(dirname \"$0\")/called\"\n" + script, encoding="utf-8")
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
        return root
    return make


WRITES = f'mkdir -p "$(dirname "$0")/{os.path.dirname(OUT)}" && cp "$(dirname "$0")/payload" "$(dirname "$0")/{OUT}"\n'


def test_a_green_compile_that_writes_the_hosts_executable_is_green_and_says_its_sha256(product, capsys):
    # arrange
    if HOST not in HEADERS:
        pytest.skip(f"this host is {HOST}, which no binary declares")
    root = product(script=WRITES, payload=HEADERS[HOST])

    # act
    rc = hostnative.build(name="tool", tool="gradle", target=":cli:nativeCompile",
                               args=["-PnativeStatic=true", "--no-daemon"])

    # assert: the wrapper got the target and the args in that order, and the file is held to the platform
    assert rc == 0
    assert (root / "called").read_text().split() == [":cli:nativeCompile", "-PnativeStatic=true", "--no-daemon"]
    said = capsys.readouterr()
    assert f"compiled {OUT} for {HOST}" in said.out + said.err
    assert "sha256 " in said.out + said.err


def test_a_binary_left_by_an_earlier_run_is_not_this_runs_and_a_compile_that_writes_none_is_red(product, capsys):
    # arrange: last run's binary is there, and this run's build is green and writes nothing
    root = product(script="exit 0\n")
    (root / OUT).parent.mkdir(parents=True)
    (root / OUT).write_bytes(HEADERS.get(HOST, b"x"))

    # act
    rc = hostnative.build(name="tool", tool="gradle", target=":cli:nativeCompile")

    # assert
    assert rc == 1
    assert not (root / OUT).exists()
    said = capsys.readouterr()
    assert "was green and left nothing at" in said.out + said.err


def test_a_failed_compile_is_red_and_names_the_toolchains_rc(product, capsys):
    # arrange
    root = product(script=WRITES + "exit 3\n", payload=HEADERS.get(HOST, b"x"))

    # act
    rc = hostnative.build(name="tool", tool="gradle", target=":cli:nativeCompile")

    # assert
    assert rc == 1
    assert (root / "called").is_file()
    said = capsys.readouterr()
    assert "failed with rc 3" in said.out + said.err


def test_a_compile_past_its_limit_is_stopped_and_red(product, capsys):
    # arrange
    product(script="sleep 30\n")

    # act
    rc = hostnative.build(name="tool", tool="gradle", target=":cli:nativeCompile", timeout=1)

    # assert
    assert rc == 1
    said = capsys.readouterr()
    assert "did not finish within 1 s" in said.out + said.err


def test_a_file_for_another_platform_is_red_and_says_what_it_is(product, capsys):
    # arrange: the build writes a Windows executable where a binary for this host is declared
    other = "windows/arm64" if HOST != "windows/arm64" else "linux/amd64"
    product(script=WRITES, payload=HEADERS[other])

    # act
    rc = hostnative.build(name="tool", tool="gradle", target=":cli:nativeCompile")

    # assert
    assert rc == 1
    said = capsys.readouterr()
    assert f"is {other}, and the entry declares {HOST}" in said.out + said.err


def test_a_binary_declared_for_another_platform_is_refused_before_anything_compiles(product, capsys):
    # arrange
    other = "darwin/arm64" if HOST != "darwin/arm64" else "linux/amd64"
    root = product(platform=other, script=WRITES, payload=HEADERS[other])

    # act
    rc = hostnative.build(name="tool", tool="gradle", target=":cli:nativeCompile")

    # assert
    assert rc == 1
    assert not (root / "called").exists()
    said = capsys.readouterr()
    assert f"declared for {other} and this host is {HOST}" in said.out + said.err


def test_a_host_no_binary_can_be_declared_for_is_refused_before_anything_compiles(product, monkeypatch, capsys):
    # arrange
    root = product(platform="linux/amd64", script=WRITES, payload=HEADERS["linux/amd64"])
    monkeypatch.setattr(binary.host, "system", lambda: "FreeBSD")

    # act
    rc = hostnative.build(name="tool", tool="gradle", target=":cli:nativeCompile")

    # assert
    assert rc == 1
    assert not (root / "called").exists()
    said = capsys.readouterr()
    assert "which is no `<os>/<arch>` a binary declares" in said.out + said.err


def test_a_tool_this_kernel_does_not_run_is_refused_by_name(product, capsys):
    # arrange
    root = product(script=WRITES)

    # act
    rc = hostnative.build(name="tool", tool="make", target="all")

    # assert
    assert rc == 1
    assert not (root / "called").exists()
    said = capsys.readouterr()
    assert "`tool: make` is no toolchain this kernel runs; the toolchains are gradle, cmake, dotnet" in said.out + said.err


def test_no_wrapper_and_no_gradle_on_the_path_is_red_and_says_so(product, monkeypatch, capsys):
    # arrange
    root = product(script=WRITES)
    (root / "gradlew").unlink()
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None)

    # act
    rc = hostnative.build(name="tool", tool="gradle", target=":cli:nativeCompile")

    # assert
    assert rc == 1
    said = capsys.readouterr()
    assert "no gradlew in the product root and no gradle on the host's PATH" in said.out + said.err


@pytest.mark.parametrize("platform", ["linux/riscv64", "macos/arm64", "linux-amd64", "darwin"])
def test_a_platform_the_body_cannot_check_a_binary_against_is_refused_at_the_entry(product, platform):
    # arrange
    root = product(platform=platform)

    # act / assert
    with pytest.raises(ValueError, match="could not check this one"):
        binary.declared(context.current().manifest_data(), "tool")
    assert not (root / "called").exists()


def test_an_entry_of_another_kind_is_not_a_binary(product):
    # arrange
    product()

    # act / assert
    with pytest.raises(ValueError, match="is of kind 'release-notes'"):
        binary.declared(context.current().manifest_data(), "notes")


@pytest.mark.parametrize("platform", sorted(HEADERS))
def test_the_header_names_the_platform(tmp_path, platform):
    # arrange
    path = tmp_path / "bin"
    path.write_bytes(HEADERS[platform])

    # act / assert
    assert binary.file_platform(path) == platform


def test_a_header_laid_out_as_a_linker_writes_it_names_its_platform(tmp_path):
    # arrange: not a bare header - a PE whose header sits past a DOS stub, and a big-endian ELF
    pe = bytearray(0x200)
    pe[:2] = b"MZ"
    pe[0x3C:0x40] = struct.pack("<I", 0x80)
    pe[0x80:0x86] = b"PE\0\0" + struct.pack("<H", 0xAA64)
    elf = b"\x7fELF" + bytes([2, 2, 1, 0]) + bytes(8) + struct.pack(">HH", 2, 0xB7) + bytes(64)
    (tmp_path / "pe").write_bytes(bytes(pe))
    (tmp_path / "elf").write_bytes(elf)

    # act / assert
    assert binary.file_platform(tmp_path / "pe") == "windows/arm64"
    assert binary.file_platform(tmp_path / "elf") == "linux/arm64"


@pytest.mark.parametrize("payload, said", [
    (b"#!/bin/sh\n", "no executable this command reads"),
    (b"\xca\xfe\xba\xbe" + bytes(16), "no executable this command reads"),
    (_elf(0x28), "an ELF file for machine 0x28"),
])
def test_a_file_that_is_no_executable_for_a_known_platform_says_what_it_is(tmp_path, payload, said):
    # arrange
    path = tmp_path / "bin"
    path.write_bytes(payload)

    # act / assert
    assert binary.file_platform(path).startswith(said)


@pytest.mark.parametrize("system, machine, expected", [
    ("Linux", "x86_64", "linux/amd64"), ("Linux", "aarch64", "linux/arm64"),
    ("Darwin", "arm64", "darwin/arm64"), ("Darwin", "x86_64", "darwin/amd64"),
    ("Windows", "AMD64", "windows/amd64"), ("Windows", "ARM64", "windows/arm64"),
    ("windows", "amd64", "windows/amd64"), ("LINUX", "AARCH64", "linux/arm64"),
    ("FreeBSD", "amd64", None), ("Linux", "riscv64", None), ("", "", None),
])
def test_the_host_is_named_in_the_words_a_binary_declares(system, machine, expected):
    assert binary.host_platform(system, machine) == expected


def test_release_github_attachs_files_port_reads_a_binary_entry_as_a_file(product):
    # The reader call `githubrelease._planned` makes for each bound file, on a binary entry; the upload itself
    # is release:github-attach's own tests'.
    # arrange
    product()
    section = context.current().manifest_data()["artifacts"]

    # act
    entry = artifactsection.entry(section, "tool", artifactschema.FileEntry, "demo.yaml",
                                  githubrelease.ATTACH_COORDINATE, port="files")

    # assert
    assert isinstance(entry, artifactschema.BinaryEntry)
    assert artifactsection.is_a("binary", "file")
    assert entry.asset_name == f"tool-{{tag}}-{HOST.replace('/', '-')}"


# --- test:suite's `binary` input port (si#447, Marco 2026-12-15) ----------------------------------------------

@pytest.fixture
def gate_run(monkeypatch):
    """The level run replaced by a recorder of what the suite would have seen, so the gate's own half is
    what is measured: the refusals before any test runs, and the variables handed to the suite."""
    seen: list[dict[str, str | None]] = []

    def level(ctx, name):
        seen.append({k: os.environ.get(k) for k in (testrun.BINARY_ENV, testrun.BINARY_PLATFORM_ENV)})
        return 0
    monkeypatch.setattr(testrun, "_run_level", level)
    monkeypatch.delenv(testrun.BINARY_ENV, raising=False)
    monkeypatch.delenv(testrun.BINARY_PLATFORM_ENV, raising=False)
    return seen


class _Ctx:
    args: list[str] = []
    info_name = "unit"


def test_a_gate_bound_to_this_hosts_binary_hands_the_suite_its_path_and_platform(product, gate_run):
    # arrange
    if HOST not in HEADERS:
        pytest.skip(f"this host is {HOST}, which no binary declares")
    root = product()
    (root / OUT).parent.mkdir(parents=True)
    (root / OUT).write_bytes(HEADERS[HOST])

    # act
    rc = testrun.gate(_Ctx(), name="unit", binary="tool")

    # assert: the suite saw both, and they are gone again afterwards
    assert rc == 0
    assert gate_run == [{testrun.BINARY_ENV: str(root / OUT), testrun.BINARY_PLATFORM_ENV: HOST}]
    assert testrun.BINARY_ENV not in os.environ
    assert testrun.BINARY_PLATFORM_ENV not in os.environ


def test_a_gate_with_no_binary_bound_hands_the_suite_nothing(product, gate_run):
    # arrange
    product()

    # act
    rc = testrun.gate(_Ctx(), name="unit")

    # assert
    assert rc == 0
    assert gate_run == [{testrun.BINARY_ENV: None, testrun.BINARY_PLATFORM_ENV: None}]


def test_a_gate_bound_to_another_platforms_binary_is_refused_before_any_test_runs(product, gate_run, capsys):
    # arrange
    other = "darwin/arm64" if HOST != "darwin/arm64" else "linux/amd64"
    root = product(platform=other)
    (root / OUT).parent.mkdir(parents=True)
    (root / OUT).write_bytes(HEADERS[other])

    # act
    rc = testrun.gate(_Ctx(), name="unit", binary="tool")

    # assert
    assert rc == 1
    assert gate_run == []
    said = capsys.readouterr()
    assert f"test:suite: binary 'tool' is declared for {other} and this host is {HOST}" in said.out + said.err


def test_a_gate_bound_to_a_binary_not_yet_compiled_is_refused_before_any_test_runs(product, gate_run, capsys):
    # arrange
    product()

    # act
    rc = testrun.gate(_Ctx(), name="unit", binary="tool")

    # assert
    assert rc == 1
    assert gate_run == []
    said = capsys.readouterr()
    assert f"is not at {OUT}: run the command that compiles it first" in said.out + said.err


def test_a_gate_bound_to_a_file_with_another_platforms_header_is_refused(product, gate_run, capsys):
    # arrange
    other = "windows/arm64" if HOST != "windows/arm64" else "linux/amd64"
    root = product()
    (root / OUT).parent.mkdir(parents=True)
    (root / OUT).write_bytes(HEADERS[other])

    # act
    rc = testrun.gate(_Ctx(), name="unit", binary="tool")

    # assert
    assert rc == 1
    assert gate_run == []
    said = capsys.readouterr()
    assert f"is {other}, and the entry declares {HOST}" in said.out + said.err


def test_a_gate_bound_to_an_entry_that_is_no_binary_is_refused_by_the_reader(product, gate_run):
    # arrange
    product()

    # act / assert
    with pytest.raises(ValueError, match="is of kind 'release-notes'"):
        testrun.gate(_Ctx(), name="unit", binary="notes")
    assert gate_run == []


def test_a_manifest_binds_a_compiled_binary_from_build_compile_to_a_gate():
    # arrange: the shape a product writes - one command compiles, the gate consumes what it produced
    text = """
product: demo
words: 2
ci:
  build:
    tasks:
      native:
        command: "build:compile"
        produces: { binary: tool }
        with: { tool: gradle, target: ":cli:nativeCompile" }
  test:
    tasks:
      unit:
        command: "test:suite"
        level: unit
        type: functional
        consumes: { binary: tool }
        with: { name: unit }
artifacts:
  tool: { kind: binary, path: build/tool, platform: linux/amd64 }
suites: { runs: [{ name: unit, level: unit, suite: tests/unit, junit: u.xml, results: clear }] }
"""

    # act
    loaded = manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")

    # assert: the gate consumes the entry the compile produces, through the port's own name
    assert loaded.spec_for("test", "unit").consumes == {"binary": ("tool",)}
    assert loaded.spec_for("build", "native").produces == {"binary": ("tool",)}


def test_a_gate_consuming_a_binary_no_command_compiles_is_refused_at_load():
    # act / assert
    with pytest.raises(ValueError, match="consumes 'tool', and no task produces it"):
        manifest_mod.load("""
product: demo
words: 2
ci:
  test:
    tasks:
      unit: { command: "test:suite", type: functional, consumes: { binary: tool }, with: { name: unit } }
artifacts:
  tool: { kind: binary, path: build/tool, platform: linux/amd64 }
suites: { runs: [{ name: unit, level: unit, suite: tests/unit, junit: u.xml, results: clear }] }
""", catalogue=catalogue.load(), manifest_path="demo.yaml")
