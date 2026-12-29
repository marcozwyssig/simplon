"""si#547: `build:msi` and `test:host-msi`, a Windows installer for one binary, built and proven on the Windows host.

NO WINDOWS HOST RUNS HERE. What is tested is what the kernel decides: the .wxs it writes, the command lines it renders
and their order, the upgrade code, the version, every refusal, and the record `test:host-msi` writes for each way a run
goes. The host's platform is stubbed to windows/amd64 (`binary.host_platform`, the one mapping), and `msi.run` is
replaced by a stand-in that plays candle, light, msiexec and PowerShell: it writes what each would write and answers
what each would answer. Whether the real candle and light accept the .wxs, whether ICE validation passes on the
runner, whether WiX 3.14 starts on the runner's .NET Framework and whether msiexec behaves as assumed is measured only
by the first run on `github-windows-x64` (the module docstring of `simplon.tasks.msi` says so too).
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import struct
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

from simplon.adapters import fetch as transfer
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import binary, fetchfile, msi

WIN = "windows/amd64"
BIN = "build/native/demo.exe"
OUT = "build/release/files/demo.msi"
NS = "{http://schemas.microsoft.com/wix/2006/wi}"


def _zip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        for name, body in members.items():
            zipped.writestr(name, body)
    return buffer.getvalue()


#: WiX 3.14's binaries zip as the official one is laid out: candle.exe and light.exe at its top level, no `bin/`.
WIX = _zip({"candle.exe": b"MZ candle", "light.exe": b"MZ light", "doc/WiX.chm": b"doc"})
WIX_SHA = hashlib.sha256(WIX).hexdigest()
#: A zip with no candle in it.
NOT_WIX = _zip({"bin/tool.exe": b"MZ"})
NOT_WIX_SHA = hashlib.sha256(NOT_WIX).hexdigest()

#: A Windows amd64 executable's header.
PE_AMD64 = b"MZ" + bytes(0x3A) + struct.pack("<I", 0x40) + b"PE\0\0" + struct.pack("<H", 0x8664) + bytes(64)
#: What light writes: an OLE compound document, as every MSI is.
MSI_BYTES = msi.OLE_SIGNATURE + b"an installer"


def _manifest(platform: str = WIN, bin_platform: str = WIN, bin_path: str = BIN, wix_sha: str = WIX_SHA) -> str:
    return f"""
product: demo
words: 2
artifacts:
  wix:
    kind: file
    path: build/dist/wix314-binaries.zip
    url: https://example.org/wix314-binaries.zip
    sha256: "{wix_sha}"
  notwix:
    kind: file
    path: build/dist/notwix.zip
    url: https://example.org/notwix.zip
    sha256: "{NOT_WIX_SHA}"
  demo-bin:
    kind: binary
    path: {bin_path}
    platform: {bin_platform}
  demo-msi:
    kind: msi
    path: {OUT}
    platform: {platform}
    asset_name: "demo-{{tag}}-windows-amd64.msi"
  demo-msi-check: {{ kind: test-result, path: build/test/demo-msi.json }}
"""


@pytest.fixture(autouse=True)
def windows(tmp_path, monkeypatch):
    """This host is windows/amd64 by the one mapping; the download cache is the test's own (si#600)."""
    monkeypatch.setattr(binary, "host_platform", lambda system=None, machine=None: WIN)
    monkeypatch.setenv(fetchfile.CACHE_ENV, str(tmp_path / "cache"))
    monkeypatch.setenv("ProgramW6432", str(tmp_path / "ProgramFiles"))


@pytest.fixture
def served(monkeypatch):
    calls: list[str] = []

    def download(url, dest, **kwargs):
        calls.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(NOT_WIX if "notwix" in url else WIX)
        return dest

    monkeypatch.setattr(transfer, "download", download)
    return calls


class Machine:
    """candle, light, msiexec and PowerShell as the stand-in plays them. `ran` is every argv in order; each knob
    breaks one step the way a real machine could."""

    def __init__(self, root: Path, target: Path):
        self.root, self.target = root, target
        self.ran: list[list[str]] = []
        self.candle_rc = 0
        self.light_writes: bytes | None = MSI_BYTES
        self.install_rc = 0
        self.installs: list[str] = ["demo.exe"]
        self.path_entry = True
        self.resolved: str | None = None
        self.version_out = "demo v1.2.3 (kernel 9)"
        self.uninstall_rc = 0
        self.uninstall_leaves: list[str] = []
        self.uninstall_keeps_path = False
        self.on_path = False
        self.related = ""
        self.related_rc = 0
        self.path_before = False
        self.empty_path_reads: set[int] = set()
        self.path_reads = 0

    def __call__(self, argv, **kwargs):
        self.ran.append(list(argv))
        tool = Path(argv[0]).name
        if tool == "candle.exe":
            if self.candle_rc:
                return Result(self.candle_rc, "", "error CNDL0000: broken")
            Path(argv[argv.index("-out") + 1]).write_text("wixobj")
            return Result(0, "", "")
        if tool == "light.exe":
            if self.light_writes is not None:
                Path(argv[argv.index("-out") + 1]).write_bytes(self.light_writes)
            return Result(0, "", "")
        if argv[:2] == ["msiexec", "/i"]:
            Path(argv[-1]).write_bytes("MSI log\r\nReturn value 3.\r\n".encode("utf-16"))
            if self.install_rc:
                return Result(self.install_rc, "", "")
            self.target.mkdir(parents=True)
            for name in self.installs:
                (self.target / name).write_bytes(PE_AMD64)
            self.on_path = self.path_entry
            return Result(0, "", "")
        if argv[:2] == ["msiexec", "/x"]:
            if self.uninstall_rc:
                return Result(self.uninstall_rc, "", "")
            shutil.rmtree(self.target)
            if self.uninstall_leaves:
                self.target.mkdir()
                for name in self.uninstall_leaves:
                    (self.target / name).write_text("left")
            self.on_path = self.uninstall_keeps_path
            return Result(0, "", "")
        if list(argv) == msi.related_products_argv(msi.upgrade_code("demo")):
            return Result(self.related_rc, self.related, "")
        if list(argv) == msi.machine_path_argv():
            self.path_reads += 1
            if self.path_reads in self.empty_path_reads:
                return Result(0, "\r\n", "")
            if self.path_reads == 1 and self.path_before:
                return Result(0, f"C:\\Windows;{self.target}", "")
            listing = r"C:\Windows\system32;C:\Windows" + (f";{self.target}\\" if self.on_path else "")
            return Result(0, listing + "\r\n", "")
        if argv[0] == "powershell":
            where = self.resolved if self.resolved is not None else f"{self.target}/demo.exe"
            return Result(0, f"{where}\r\n{self.version_out}\r\n", "")
        raise AssertionError(f"the stand-in does not play {argv}")


@pytest.fixture
def machine(tmp_path, monkeypatch):
    root = tmp_path / "p"
    root.mkdir()
    played = Machine(root, tmp_path / "ProgramFiles" / "demo")
    monkeypatch.setattr(msi, "run", played)
    return played


def _product(root: Path, monkeypatch, text: str | None = None, binary_bytes: bytes | None = PE_AMD64) -> Path:
    root.mkdir(exist_ok=True)
    (root / "demo.yaml").write_text(text or _manifest(), encoding="utf-8")
    if binary_bytes is not None:
        (root / BIN).parent.mkdir(parents=True, exist_ok=True)
        (root / BIN).write_bytes(binary_bytes)
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, root / "demo.yaml"))
    return root


def _build(**kwargs) -> int:
    return msi.build(**{"name": "demo-msi", "binary": "demo-bin", "toolchains": ["wix"], "tag": "v1.2.3",
                        "timeout": 60, **kwargs})


def _check(**kwargs) -> int:
    return msi.check(**{"file": "demo-msi", "tag": "v1.2.3", "timeout": 60, "results": "demo-msi-check", **kwargs})


def _said(capsys) -> str:
    said = capsys.readouterr()
    return said.out + said.err


# --- what the kernel derives ---------------------------------------------------------------------------------

def test_the_upgrade_code_is_pinned_per_product_name():
    """A changed code installs beside the old versions instead of replacing them: the derivation may never move."""
    assert str(msi.UPGRADE_NAMESPACE) == "6e447713-7d91-537f-881e-b7745b31df3e"
    assert msi.upgrade_code("firn") == "{7478D2FF-073A-5754-8389-1C34BD1EBA20}"
    assert msi.upgrade_code("firn") != msi.upgrade_code("netctl")


@pytest.mark.parametrize(("tag", "version"), [("v1.2.3", "1.2.3"), ("v0.0.1", "0.0.1"), ("v255.255.65535",
                                                                                         "255.255.65535")])
def test_the_version_is_the_tags(tag, version):
    assert msi.msi_version(tag) == version


@pytest.mark.parametrize(("tag", "said"), [("1.2.3", "is no release tag vX.Y.Z"),
                                           ("v1.2.3-rc.1", "is no release tag vX.Y.Z"),
                                           ("v256.0.0", "major 256 > 255"),
                                           ("v1.256.0", "minor 256 > 255"),
                                           ("v1.2.65536", "patch 65536 > 65535")])
def test_a_tag_an_msi_cannot_carry_is_refused(tag, said):
    with pytest.raises(ValueError, match=said):
        msi.msi_version(tag)


def test_the_wxs_installs_the_exe_per_machine_on_the_system_path_with_the_derived_upgrade_code():
    text = msi.wxs("demo", "1.2.3", "v1.2.3", "demo.exe", r"C:\src\build\native\demo.exe")
    tree = ElementTree.fromstring(text)
    product = tree.find(f"{NS}Product")
    assert product is not None
    assert (product.get("Id"), product.get("Name"), product.get("Version"), product.get("Manufacturer"),
            product.get("UpgradeCode")) == ("*", "demo", "1.2.3", "demo", msi.upgrade_code("demo"))
    package = product.find(f"{NS}Package")
    assert package is not None and package.get("InstallScope") == "perMachine" and package.get("Compressed") == "yes"
    assert product.find(f"{NS}MajorUpgrade") is not None
    media = product.find(f"{NS}MediaTemplate")
    assert media is not None and media.get("EmbedCab") == "yes"
    folder = product.find(f"{NS}Directory/{NS}Directory[@Id='ProgramFiles64Folder']/{NS}Directory")
    assert folder is not None and (folder.get("Id"), folder.get("Name")) == ("INSTALLDIR", "demo")
    file = folder.find(f"{NS}Component/{NS}File")
    assert file is not None
    assert (file.get("Name"), file.get("Source"), file.get("KeyPath")) == ("demo.exe", r"C:\src\build\native\demo.exe",
                                                                            "yes")
    path = folder.find(f"{NS}Component/{NS}Environment")
    assert path is not None
    assert {k: path.get(k) for k in ("Name", "Value", "Action", "Part", "System", "Permanent")} == {
        "Name": "PATH", "Value": "[INSTALLDIR]", "Action": "set", "Part": "last", "System": "yes", "Permanent": "no"}
    feature = product.find(f"{NS}Feature/{NS}ComponentRef")
    assert feature is not None and feature.get("Id") == "MainExecutable"


def test_the_wxs_escapes_what_it_is_handed():
    """`--` may not stand in an XML comment, so neither the product nor the tag is written into one."""
    text = msi.wxs('a&b"c--d', "1.0.0", "v1.0.0--x", "x.exe", r"C:\it's & <here>\x.exe")
    product = ElementTree.fromstring(text).find(f"{NS}Product")
    assert product is not None and product.get("Name") == 'a&b"c--d'
    file = ElementTree.fromstring(text).find(f".//{NS}File")
    assert file is not None and file.get("Source") == r"C:\it's & <here>\x.exe"


def test_the_rendered_command_lines():
    candle, light, src, obj, out, log = (Path(p) for p in ("W/candle.exe", "W/light.exe", "w/d.wxs", "w/d.wixobj",
                                                           "o/d.msi", "w/i.log"))
    assert msi.candle_argv(candle, "x64", src, obj) == [str(candle), "-nologo", "-arch", "x64", "-out", str(obj),
                                                        str(src)]
    assert msi.light_argv(light, obj, out) == [str(light), "-nologo", "-spdb", "-out", str(out), str(obj)]
    assert msi.install_argv(out, log) == ["msiexec", "/i", str(out), "/qn", "/norestart", "/l*v", str(log)]
    assert msi.uninstall_argv(out, log) == ["msiexec", "/x", str(out), "/qn", "/norestart", "/l*v", str(log)]
    assert msi.machine_path_argv() == ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                       "[Environment]::GetEnvironmentVariable('Path', 'Machine')"]
    fresh = msi.fresh_shell_argv("it's")
    assert fresh[:4] == ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
    assert fresh[4] == (f"{msi.FRESH_PATH}; (Get-Command -Name 'it''s' -CommandType Application -ErrorAction Stop "
                        f"| Select-Object -First 1).Source; & 'it''s' --version; exit $LASTEXITCODE")
    assert "GetEnvironmentVariable('Path', 'Machine')" in msi.FRESH_PATH
    assert "GetEnvironmentVariable('Path', 'User')" in msi.FRESH_PATH


@pytest.mark.parametrize(("listing", "held"), [(r"C:\a;C:\Program Files\demo\;C:\b", True),
                                               (r"C:\a;c:\program files\DEMO", True),
                                               (r"C:\a;C:\Program Files\demo2", False),
                                               ("", False)])
def test_a_path_entry_is_compared_without_case_or_trailing_backslash(listing, held):
    assert msi.on_path(listing, r"C:\Program Files\demo") is held


# --- build:msi -------------------------------------------------------------------------------------------------

def test_the_installer_is_built_with_the_pinned_wix_from_the_binary(tmp_path, monkeypatch, served, machine, capsys):
    root = _product(machine.root, monkeypatch)
    (root / OUT).parent.mkdir(parents=True)
    (root / OUT).write_bytes(b"an old installer")

    assert _build() == 0

    assert served == ["https://example.org/wix314-binaries.zip"]
    wix = root / "build" / "toolchains" / "wix"
    work = root / "build" / msi.WORK / "demo-msi"
    assert machine.ran == [
        [str(wix / "candle.exe"), "-nologo", "-arch", "x64", "-out", str(work / "demo-msi.wixobj"),
         str(work / "demo-msi.wxs")],
        [str(wix / "light.exe"), "-nologo", "-spdb", "-out", str(root / OUT), str(work / "demo-msi.wixobj")]]
    assert (root / OUT).read_bytes() == MSI_BYTES
    written = (work / "demo-msi.wxs").read_text(encoding="utf-8")
    assert written == msi.wxs("demo", "1.2.3", "v1.2.3", "demo.exe", str(root / BIN))
    said = _said(capsys)
    assert f"built {OUT} for {WIN}" in said
    assert "unsigned (si#687)" in said


def test_a_light_that_writes_nothing_is_red_and_the_old_installer_is_not_taken(monkeypatch, served, machine, capsys):
    root = _product(machine.root, monkeypatch)
    (root / OUT).parent.mkdir(parents=True)
    (root / OUT).write_bytes(MSI_BYTES)
    machine.light_writes = None

    assert _build() == 1

    assert not (root / OUT).exists()
    assert "left nothing at" in _said(capsys)


def test_a_file_that_is_no_msi_is_red(monkeypatch, served, machine, capsys):
    _product(machine.root, monkeypatch)
    machine.light_writes = b"PK not an installer"

    assert _build() == 1

    assert "is no MSI" in _said(capsys)


def test_a_failed_candle_is_red_and_light_does_not_run(monkeypatch, served, machine, capsys):
    _product(machine.root, monkeypatch)
    machine.candle_rc = 1

    assert _build() == 1

    assert [Path(argv[0]).name for argv in machine.ran] == ["candle.exe"]
    said = _said(capsys)
    assert "candle.exe failed with rc 1" in said and "CNDL0000" in said


def test_a_toolchain_without_candle_and_light_is_refused(monkeypatch, served, machine, capsys):
    _product(machine.root, monkeypatch)

    assert _build(toolchains=["notwix"]) == 1

    assert machine.ran == []
    assert "no candle.exe beside a light.exe in notwix" in _said(capsys)


def test_another_host_is_refused_before_anything_is_fetched(monkeypatch, served, machine, capsys):
    _product(machine.root, monkeypatch)
    monkeypatch.setattr(binary, "host_platform", lambda system=None, machine=None: "linux/amd64")

    assert _build() == 1

    assert served == [] and machine.ran == []
    assert "the installer is for windows/amd64 and this host is linux/amd64" in _said(capsys)


def test_no_pinned_wix_is_refused(monkeypatch, served, machine, capsys):
    _product(machine.root, monkeypatch)

    assert _build(toolchains=None) == 1

    assert served == [] and machine.ran == []
    assert "built only with a pinned WiX" in _said(capsys)


@pytest.mark.parametrize("tag", ["v256.0.0", "nightly"])
def test_a_tag_the_installer_cannot_carry_is_refused_before_anything_is_fetched(monkeypatch, served, machine, tag):
    _product(machine.root, monkeypatch)

    assert _build(tag=tag) == 1

    assert served == [] and machine.ran == []


def test_a_binary_of_another_platform_is_refused(monkeypatch, served, machine):
    _product(machine.root, monkeypatch, _manifest(bin_platform="windows/arm64"))

    with pytest.raises(ValueError, match="is for windows/amd64 and the binary 'demo-bin' it carries is for "
                                         "windows/arm64"):
        _build()


def test_a_binary_whose_name_does_not_end_in_exe_is_refused(monkeypatch, served, machine):
    _product(machine.root, monkeypatch, _manifest(bin_path="build/native/demo"))

    with pytest.raises(ValueError, match=r"file name ending in \.exe"):
        _build()


def test_an_msi_for_another_system_is_refused(monkeypatch, served, machine):
    _product(machine.root, monkeypatch, _manifest(platform="linux/amd64"))

    with pytest.raises(ValueError, match="an MSI is a Windows installer"):
        _build()


def test_a_binary_that_is_not_there_is_red_before_wix_runs(monkeypatch, served, machine, capsys):
    _product(machine.root, monkeypatch, binary_bytes=None)

    assert _build() == 1

    assert served == [] and machine.ran == []
    assert "run the command that compiles it first" in _said(capsys)


# --- test:host-msi --------------------------------------------------------------------------------------------

def _record(root: Path) -> dict:
    return json.loads((root / "build/test/demo-msi.json").read_text(encoding="utf-8"))


def _installer(root: Path) -> None:
    (root / OUT).parent.mkdir(parents=True, exist_ok=True)
    (root / OUT).write_bytes(MSI_BYTES)


def test_the_installer_is_installed_found_on_a_fresh_path_and_removed(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)

    assert _check() == 0

    work = root / "build" / msi.WORK / "demo-msi"
    assert machine.ran == [msi.related_products_argv(msi.upgrade_code("demo")), msi.machine_path_argv(),
                           msi.install_argv(root / OUT, work / "install.log"), msi.machine_path_argv(),
                           msi.fresh_shell_argv("demo"), msi.uninstall_argv(root / OUT, work / "uninstall.log"),
                           msi.machine_path_argv()]
    record = _record(root)
    assert record["verdict"] == 0
    run = record["runs"][0]
    assert (run["reference"], run["id"], run["platform"], run["command"], run["tag"]) == (
        OUT, "sha256:" + hashlib.sha256(MSI_BYTES).hexdigest(), WIN, "demo", "v1.2.3")
    assert [(s["step"], s["verdict"]) for s in run["steps"]] == [
        ("install", 0), ("installed-file", 0), ("path-entry", 0), ("version", 0), ("uninstall", 0),
        ("removed-file", 0), ("removed-path-entry", 0)]
    assert not machine.target.exists()
    assert "uninstalled without a trace" in _said(capsys)


def test_a_version_without_the_tag_is_red_and_the_product_is_still_uninstalled(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.version_out = "demo v1.2.2"

    assert _check() == 1

    assert machine.ran[-2][:2] == ["msiexec", "/x"]
    record = _record(root)
    assert record["verdict"] == 1
    assert [(s["step"], s["verdict"]) for s in record["runs"][0]["steps"]][3:] == [
        ("version", 1), ("uninstall", 0), ("removed-file", 0), ("removed-path-entry", 0)]
    assert "does not say v1.2.3" in _said(capsys)


def test_a_command_the_fresh_shell_finds_elsewhere_is_red(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.resolved = r"C:\tools\demo.exe"

    assert _check() == 1

    assert _record(root)["runs"][0]["steps"][3] == {"step": "version", "verdict": 1,
                                                     "said": r"resolved C:\tools\demo.exe"}
    assert "the PATH proves another install" in _said(capsys)


def test_an_install_that_writes_no_path_entry_is_red(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.path_entry = False

    assert _check() == 1

    assert msi.fresh_shell_argv("demo") not in machine.ran
    assert _record(root)["runs"][0]["steps"][2] == {"step": "path-entry", "verdict": 1, "said": "missing"}
    assert "does not hold" in _said(capsys)


def test_a_failed_install_is_red_with_its_log_and_nothing_is_uninstalled(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.install_rc = 1603

    assert _check() == 1

    assert [argv[:2] for argv in machine.ran][2:] == [["msiexec", "/i"]]
    assert _record(root)["runs"][0]["steps"] == [{"step": "install", "verdict": 1, "said": "rc 1603"}]
    said = _said(capsys)
    assert "msiexec /i failed with rc 1603" in said and "Return value 3." in said


def test_a_red_install_that_left_the_product_behind_is_still_uninstalled(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    real = machine.__call__

    def half_way(argv, **kwargs):
        if argv[:2] == ["msiexec", "/i"]:
            machine.ran.append(list(argv))
            machine.target.mkdir(parents=True, exist_ok=True)
            return Result(-1, "", "", timed_out=True)
        return real(argv, **kwargs)

    monkeypatch.setattr(msi, "run", half_way)

    assert _check() == 1

    assert [argv[:2] for argv in machine.ran][2:4] == [["msiexec", "/i"], ["msiexec", "/x"]]
    assert not machine.target.exists()
    assert [s["step"] for s in _record(root)["runs"][0]["steps"]][:2] == ["install", "uninstall"]


def test_an_uninstall_that_leaves_the_file_is_red(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.uninstall_leaves = ["demo.exe"]

    assert _check() == 1

    assert _record(root)["runs"][0]["steps"][-1] == {"step": "removed-file", "verdict": 1, "said": "demo.exe"}
    assert "the uninstall left" in _said(capsys)


def test_an_uninstall_that_leaves_the_path_entry_is_red(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.uninstall_keeps_path = True

    assert _check() == 1

    assert _record(root)["runs"][0]["steps"][-1] == {"step": "removed-path-entry", "verdict": 1,
                                                     "said": "still there"}
    assert "still holds" in _said(capsys)


def test_an_install_that_left_two_exes_is_red(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.installs = ["demo.exe", "other.exe"]

    assert _check() == 1

    assert _record(root)["runs"][0]["steps"][1] == {"step": "installed-file", "verdict": 1,
                                                     "said": "demo.exe, other.exe"}


def test_a_product_already_installed_is_refused_before_anything_runs(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.target.mkdir(parents=True)
    (root / "build/test").mkdir(parents=True)
    (root / "build/test/demo-msi.json").write_text('{"verdict": 0}')

    assert _check() == 1

    assert machine.ran == []
    assert not (root / "build/test/demo-msi.json").exists()
    assert "would remove it" in _said(capsys)


def test_another_host_is_refused_and_writes_no_record(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    monkeypatch.setattr(binary, "host_platform", lambda system=None, machine=None: "darwin/arm64")

    assert _check() == 1

    assert machine.ran == []
    assert not (root / "build/test/demo-msi.json").exists()
    assert "this host is darwin/arm64" in _said(capsys)


def test_no_installer_and_no_timeout_are_refused(monkeypatch, machine, capsys):
    _product(machine.root, monkeypatch)

    assert _check(timeout=0) == 1
    assert _check() == 1

    assert machine.ran == []
    said = _said(capsys)
    assert "has no `timeout`" in said and "nothing to install" in said


# --- without a tag: the checkout's describe (Marco, 2026-12-19, option A) ------------------------------------

@pytest.mark.parametrize(("tag", "derived", "version", "release"), [
    ("v1.2.3", "v9.9.9-1-gabc1234", "1.2.3", True),
    ("", "v1.2.3", "1.2.3", False),
    ("", "v1.2.3-4-gabc1234", "1.2.3", False),
    ("", "v1.2.3-4-gabc1234-dirty", "1.2.3", False),
    ("", "v1.2.3-dirty", "1.2.3", False)])
def test_without_a_tag_the_describes_release_prefix_is_the_version(tag, derived, version, release):
    assert msi.version_for(tag, derived) == (version, release)


@pytest.mark.parametrize(("tag", "derived", "said"), [
    ("v1.2.3-4-gabc1234", "", "is no release tag vX.Y.Z"),
    ("", "abc1234", "is no release tag or describe of one"),
    ("", "v1.2.3-rc.1-2-gabc1234", "is no release tag or describe of one"),
    ("", "v1.2-4-gabc1234", "is no release tag or describe of one"),
    ("", "v256.0.0-1-gabc1234", "major 256 > 255")])
def test_an_explicit_near_miss_and_a_describe_without_a_release_tag_are_refused(tag, derived, said):
    with pytest.raises(ValueError, match=said):
        msi.version_for(tag, derived)


def test_without_a_tag_the_build_says_not_a_release_and_names_the_describe(monkeypatch, served, machine, capsys):
    root = _product(machine.root, monkeypatch)
    monkeypatch.setattr(msi.hostnative.image, "provenance", lambda _root: {"VERSION": "v1.2.3-4-gabc1234"})

    assert _build(tag="") == 0

    work = root / "build" / msi.WORK / "demo-msi"
    assert (work / "demo-msi.wxs").read_text(encoding="utf-8") == msi.wxs("demo", "1.2.3", "v1.2.3-4-gabc1234",
                                                                          "demo.exe", str(root / BIN))
    assert 'Description="demo v1.2.3-4-gabc1234"' in (work / "demo-msi.wxs").read_text(encoding="utf-8")
    assert "not a release" in _said(capsys)


def test_with_a_release_tag_nothing_says_not_a_release(monkeypatch, served, machine, capsys):
    _product(machine.root, monkeypatch)

    assert _build() == 0

    assert "not a release" not in _said(capsys)


def test_without_a_tag_the_install_test_expects_the_describe(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    monkeypatch.setattr(msi.hostnative.image, "provenance", lambda _root: {"VERSION": "v1.2.3-4-gabc1234"})
    machine.version_out = "demo v1.2.3-4-gabc1234"

    assert _check(tag="") == 0

    assert _record(root)["runs"][0]["tag"] == "v1.2.3-4-gabc1234"
    machine.version_out = "demo v1.2.3"
    assert _check(tag="") == 1


# --- review of si#547: what the install could take away, and readings that said nothing -------------------------

def test_a_related_product_installed_elsewhere_is_refused_before_anything_installs(monkeypatch, machine, capsys):
    """MajorUpgrade would replace a product with the same upgrade code wherever it is installed, and the uninstall
    would then remove it: the test refuses before it installs anything, and writes no record."""
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.related = "{11111111-2222-3333-4444-555555555555}\r\n"

    assert _check() == 1

    assert machine.ran == [msi.related_products_argv(msi.upgrade_code("demo"))]
    assert not (root / "build/test/demo-msi.json").exists()
    assert "{11111111-2222-3333-4444-555555555555}" in _said(capsys)


def test_a_failed_related_products_question_is_refused_not_taken_as_none(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.related_rc = 1

    assert _check() == 1

    assert len(machine.ran) == 1
    assert "nothing was installed" in _said(capsys)


def test_a_path_that_already_holds_the_target_is_refused_before_anything_installs(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.path_before = True

    assert _check() == 1

    assert not any(argv[:2] == ["msiexec", "/i"] for argv in machine.ran)
    assert "already holds" in _said(capsys)


@pytest.mark.parametrize(("read", "steps", "said"), [
    (1, [], "before the install answered nothing"),
    (2, [("install", 0), ("installed-file", 0), ("path-entry", 1), ("uninstall", 0), ("removed-file", 0),
         ("removed-path-entry", 0)], "after the install answered nothing"),
    (3, [("install", 0), ("installed-file", 0), ("path-entry", 0), ("version", 0), ("uninstall", 0),
         ("removed-file", 0), ("removed-path-entry", 1)], "after the uninstall answered nothing")])
def test_an_empty_path_read_is_no_reading_and_red(monkeypatch, machine, capsys, read, steps, said):
    """The recurring defect: an empty answer would read as "not on PATH", which after the uninstall is "removed"."""
    root = _product(machine.root, monkeypatch)
    _installer(root)
    machine.empty_path_reads = {read}

    assert _check() == 1

    if steps:
        assert [(s["step"], s["verdict"]) for s in _record(root)["runs"][0]["steps"]] == steps
    else:
        assert not (root / "build/test/demo-msi.json").exists()
    assert said in _said(capsys)


@pytest.mark.parametrize("rc", [3010, 1641])
def test_a_restart_pending_install_and_uninstall_are_success_and_said(monkeypatch, machine, capsys, rc):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    real = machine.__call__

    def pending(argv, **kwargs):
        done = real(argv, **kwargs)
        return Result(rc, done.out, done.err) if argv[0] == "msiexec" else done

    monkeypatch.setattr(msi, "run", pending)

    assert _check() == 0

    steps = {s["step"]: s for s in _record(root)["runs"][0]["steps"]}
    assert steps["install"] == {"step": "install", "verdict": 0, "said": f"rc {rc} (restart pending)"}
    assert steps["uninstall"]["said"] == f"rc {rc} (restart pending)"
    assert "asks for a restart" in _said(capsys)


def test_a_timed_out_install_says_the_product_may_still_be_installed(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _installer(root)
    real = machine.__call__

    def stalled(argv, **kwargs):
        if argv[:2] == ["msiexec", "/i"]:
            machine.ran.append(list(argv))
            return Result(-1, "", "", timed_out=True)
        return real(argv, **kwargs)

    monkeypatch.setattr(msi, "run", stalled)

    assert _check() == 1

    assert _record(root)["runs"][0]["steps"] == [{"step": "install", "verdict": 1, "said": "timed out"}]
    said = _said(capsys)
    assert "may still be installed" in said and "may appear after this run" in said
