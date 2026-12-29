"""si#530: `build:choco-pack` and `test:choco`, a private Chocolatey package around the MSI, packed and proven on the
Windows host.

NO WINDOWS HOST RUNS HERE. What is tested is what the kernel decides: the nuspec and the two scripts it writes, the
command lines it renders and their order, every refusal, and the record `test:choco` writes for each way a run goes.
The host is stubbed to windows/amd64 (`binary.host_platform`), and `run` (in `choco` and in `msi`, whose PATH and
fresh-shell steps `test:choco` reuses) is a stand-in that plays choco, msiexec and PowerShell. The nuspec and the
scripts were packed by the real `choco pack` 2.8.0 (chocolatey/choco image) on 2026-12-19, and that package went
through `dotnet nuget push` to a NuGet v3 server; `test_the_generated_package_sources_pack_with_the_real_choco` repeats
the pack where docker can run the image. Whether choco installs from the local directory as written and the scripts
run under choco's PowerShell host is measured only by the first run on `github-windows-x64`.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

from simplon.kernel.run import Result
from simplon.manifest import context, results
from simplon.manifest.context import ProductContext
from simplon.tasks import binary, choco, maven, msi, nuget

from nugetpackage import nupkg

WIN = "windows/amd64"
MSI_PATH = "build/release/files/demo.msi"
PKG_DIR = "build/choco"
MSI_BYTES = msi.OLE_SIGNATURE + b"an installer"
PE = b"MZ an exe"


def _manifest(platform: str = WIN, pkg_path: str = PKG_DIR) -> str:
    return f"""
product: demo
words: 2
artifacts:
  demo-msi:
    kind: msi
    path: {MSI_PATH}
    platform: {platform}
  demo-choco:
    kind: nuget
    registry: nuget.pkg.github.com/marcozwyssig
    image: mcr.microsoft.com/dotnet/sdk:9.0@sha256:{"a" * 64}
    path: {pkg_path}
  demo-choco-check: {{ kind: test-result, path: build/test/demo-choco.json }}
"""


@pytest.fixture(autouse=True)
def windows(tmp_path, monkeypatch):
    monkeypatch.setattr(binary, "host_platform", lambda system=None, machine=None: WIN)
    monkeypatch.setenv("ProgramW6432", str(tmp_path / "ProgramFiles"))


def _packed(spec: Path, out: Path, members: list[str] | None = None) -> Path:
    """What `choco pack` writes for the nuspec `spec`: `<id>.<version>.nupkg` holding the files of `tools/`."""
    tree = ElementTree.parse(spec)
    ns = {"n": "http://schemas.microsoft.com/packaging/2015/06/nuspec.xsd"}
    pid = tree.findtext("n:metadata/n:id", namespaces=ns)
    version = tree.findtext("n:metadata/n:version", namespaces=ns)
    made = out / f"{pid}.{version}.nupkg"
    with zipfile.ZipFile(made, "w") as archive:
        archive.writestr(f"{pid}.nuspec", spec.read_bytes())
        for each in (members if members is not None else
                     [p.relative_to(spec.parent).as_posix() for p in (spec.parent / "tools").iterdir()]):
            archive.writestr(each, b"x")
    return made


class Machine:
    """choco, msiexec (through the scripts) and PowerShell as the stand-in plays them; each knob breaks one step."""

    def __init__(self, root: Path, target: Path):
        self.root, self.target = root, target
        self.ran: list[list[str]] = []
        self.pack_rc = 0
        self.pack_writes = True
        self.pack_members: list[str] | None = None
        self.listing = "chocolatey|2.8.0\r\n"
        self.list_without_itself: set[int] = set()
        self.lists = 0
        self.install_rc = 0
        self.install_lists = True
        self.uninstall_rc = 0
        self.uninstall_keeps_listing = False
        self.uninstall_leaves = False
        self.on_path = False
        self.path_before = False
        self.related = ""
        self.version_out = "demo v1.2.3"

    def __call__(self, argv, **kwargs):
        self.ran.append(list(argv))
        if argv[:2] == ["choco", "pack"]:
            if self.pack_rc:
                return Result(self.pack_rc, "", "ERROR: broken nuspec")
            if self.pack_writes:
                _packed(Path(argv[2]), Path(argv[argv.index("--outputdirectory") + 1]), self.pack_members)
            return Result(0, "Successfully created package", "")
        if argv[:2] == ["choco", "list"]:
            self.lists += 1
            if self.lists in self.list_without_itself:
                return Result(0, "", "")
            return Result(0, self.listing, "")
        if argv[:2] == ["choco", "install"]:
            if self.install_rc:
                return Result(self.install_rc, "", "")
            self.target.mkdir(parents=True)
            (self.target / "demo.exe").write_bytes(PE)
            self.on_path = True
            if self.install_lists:
                self.listing += "demo|1.2.3\r\n"
            return Result(0, "", "")
        if argv[:2] == ["choco", "uninstall"]:
            if self.uninstall_rc:
                return Result(self.uninstall_rc, "", "")
            shutil.rmtree(self.target)
            if self.uninstall_leaves:
                self.target.mkdir()
                (self.target / "demo.exe").write_bytes(PE)
            self.on_path = False
            if not self.uninstall_keeps_listing:
                self.listing = "chocolatey|2.8.0\r\n"
            return Result(0, "", "")
        if list(argv) == msi.related_products_argv(msi.upgrade_code("demo")):
            return Result(0, self.related, "")
        if list(argv) == msi.machine_path_argv():
            held = self.on_path or self.path_before
            return Result(0, r"C:\Windows" + (f";{self.target}" if held else "") + "\r\n", "")
        if argv[0] == "powershell":
            return Result(0, f"{self.target}/demo.exe\r\n{self.version_out}\r\n", "")
        raise AssertionError(f"the stand-in does not play {argv}")


@pytest.fixture
def machine(tmp_path, monkeypatch):
    root = tmp_path / "p"
    root.mkdir()
    played = Machine(root, tmp_path / "ProgramFiles" / "demo")
    monkeypatch.setattr(choco, "run", played)
    monkeypatch.setattr(msi, "run", played)
    return played


def _product(root: Path, monkeypatch, text: str | None = None, installer: bytes | None = MSI_BYTES) -> Path:
    (root / "demo.yaml").write_text(text or _manifest(), encoding="utf-8")
    if installer is not None:
        (root / MSI_PATH).parent.mkdir(parents=True, exist_ok=True)
        (root / MSI_PATH).write_bytes(installer)
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, root / "demo.yaml"))
    return root


def _build(**kwargs) -> int:
    return choco.build(**{"name": "demo-choco", "installer": "demo-msi", "tag": "v1.2.3", "timeout": 60, **kwargs})


def _check(**kwargs) -> int:
    return choco.check(**{"file": "demo-choco", "tag": "v1.2.3", "timeout": 60, "results": "demo-choco-check",
                          **kwargs})


def _said(capsys) -> str:
    said = capsys.readouterr()
    return said.out + said.err


# --- what the kernel writes ----------------------------------------------------------------------------------

def test_the_nuspec_names_the_product_and_the_version_and_carries_no_repository():
    text = choco.nuspec("demo", "1.2.3", "v1.2.3")
    ns = {"n": "http://schemas.microsoft.com/packaging/2015/06/nuspec.xsd"}
    tree = ElementTree.fromstring(text)

    assert [tree.findtext(f"n:metadata/n:{key}", namespaces=ns) for key in ("id", "version", "title", "authors")] == [
        "demo", "1.2.3", "demo", "demo"]
    assert "v1.2.3" in tree.findtext("n:metadata/n:description", namespaces=ns)
    # Chocolatey 2.8 refuses <repository> (CHCU0002, measured 2026-12-19)
    assert tree.find("n:metadata/n:repository", namespaces=ns) is None
    assert tree.find("n:files/n:file", namespaces=ns).attrib == {"src": "tools\\**", "target": "tools"}


def test_the_nuspec_escapes_what_it_is_handed():
    tree = ElementTree.fromstring(choco.nuspec("a&b", "1.0.0", "v1.0.0-<x>"))
    ns = {"n": "http://schemas.microsoft.com/packaging/2015/06/nuspec.xsd"}
    assert tree.findtext("n:metadata/n:id", namespaces=ns) == "a&b"


def test_the_scripts_run_msiexec_silently_on_the_embedded_msi_and_accept_a_pending_restart():
    install, uninstall = choco.install_script("demo", "1.2.3"), choco.uninstall_script("demo", "1.2.3")

    for script, verb in ((install, "/i"), (uninstall, "/x")):
        assert "$ErrorActionPreference = 'Stop'" in script
        assert "Split-Path -Parent $MyInvocation.MyCommand.Definition) 'demo.msi'" in script
        assert f"@('{verb}', \"`\"$msi`\"\", '/qn', '/norestart', '/l*v'" in script
        assert "@(0, 3010, 1641) -notcontains $process.ExitCode" in script
        assert "throw" in script
    assert "demo-1.2.3-install.log" in install and "demo-1.2.3-uninstall.log" in uninstall


def test_the_rendered_command_lines():
    assert choco.pack_argv(Path("w/demo.nuspec"), Path("o")) == [
        "choco", "pack", str(Path("w/demo.nuspec")), "--outputdirectory", "o", "--limit-output"]
    assert choco.install_argv("demo", "1.2.3", Path("src")) == [
        "choco", "install", "demo", "--source", "src", "--version", "1.2.3", "--yes", "--no-progress",
        "--limit-output"]
    assert choco.uninstall_argv("demo") == ["choco", "uninstall", "demo", "--yes", "--no-progress", "--limit-output"]
    assert choco.list_argv() == ["choco", "list", "--limit-output"]


@pytest.mark.parametrize(("listing", "found"), [
    ("chocolatey|2.8.0\r\n", {"chocolatey": "2.8.0"}),
    ("Chocolatey|2.8.0\nDemo|1.2.3\n", {"chocolatey": "2.8.0", "demo": "1.2.3"}),
    ("", None),
    ("demo|1.2.3\n", None),
    ("Chocolatey v2.8.0\n", None),
])
def test_a_listing_without_chocolatey_itself_is_no_reading(listing, found):
    assert choco.installed(listing) == found


# --- build:choco-pack ----------------------------------------------------------------------------------------

def test_the_package_is_packed_around_the_msi_with_the_tags_version(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    out = root / PKG_DIR
    out.mkdir(parents=True)
    (out / "demo.1.2.2.nupkg").write_bytes(b"old")

    assert _build() == 0

    work = root / "build" / choco.WORK / "demo-choco"
    assert machine.ran == [choco.pack_argv(work / "demo.nuspec", out.resolve())]
    assert sorted(p.name for p in out.iterdir()) == ["demo.1.2.3.nupkg"]
    assert (work / "tools" / "demo.msi").read_bytes() == MSI_BYTES
    assert (work / "tools" / choco.INSTALL_SCRIPT).read_text(encoding="utf-8") == choco.install_script("demo", "1.2.3")
    assert (work / "tools" / choco.UNINSTALL_SCRIPT).read_text(encoding="utf-8") == choco.uninstall_script(
        "demo", "1.2.3")
    assert "<version>1.2.3</version>" in (work / "demo.nuspec").read_text(encoding="utf-8")
    assert "packed demo.1.2.3.nupkg" in _said(capsys)
    # the file release:nuget pushes for the release tag (si#530's other half)
    assert nuget.packed(out, "1.2.3") == [out / "demo.1.2.3.nupkg"]


def test_without_a_tag_the_describes_release_prefix_is_the_version_said_as_not_a_release(monkeypatch, machine,
                                                                                        capsys):
    root = _product(machine.root, monkeypatch)
    monkeypatch.setattr(choco.hostnative, "resolved_tag", lambda root, tag: tag or "v1.2.3-4-gabc1234")

    assert _build(tag="") == 0

    assert (root / PKG_DIR / "demo.1.2.3.nupkg").is_file()
    assert "not a release" in _said(capsys)


def test_a_failed_pack_is_red(monkeypatch, machine, capsys):
    _product(machine.root, monkeypatch)
    machine.pack_rc = 1

    assert _build() == 1
    assert "choco pack failed with rc 1" in _said(capsys)


def test_a_green_pack_that_wrote_nothing_is_red_and_an_old_package_is_not_taken(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    (root / PKG_DIR).mkdir(parents=True)
    (root / PKG_DIR / "demo.1.2.3.nupkg").write_bytes(b"an earlier run's")
    machine.pack_writes = False

    assert _build() == 1
    assert "left nothing" in _said(capsys)
    assert not (root / PKG_DIR / "demo.1.2.3.nupkg").exists()


def test_a_package_without_the_msi_is_red(monkeypatch, machine, capsys):
    _product(machine.root, monkeypatch)
    machine.pack_members = ["tools/chocolateyinstall.ps1", "tools/chocolateyuninstall.ps1"]

    assert _build() == 1
    assert "lacks tools/demo.msi" in _said(capsys)


def test_another_host_is_refused_before_anything_is_packed(monkeypatch, machine, capsys):
    _product(machine.root, monkeypatch)
    monkeypatch.setattr(binary, "host_platform", lambda system=None, machine=None: "linux/amd64")

    assert _build() == 1
    assert machine.ran == []
    assert "this host is linux/amd64" in _said(capsys)


def test_no_installer_and_a_file_that_is_no_msi_are_red_before_anything_is_packed(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch, installer=None)
    assert _build() == 1
    assert "nothing at build/release/files/demo.msi" in _said(capsys)

    (root / MSI_PATH).parent.mkdir(parents=True)
    (root / MSI_PATH).write_bytes(b"MZ not an msi")
    assert _build() == 1
    assert "is no MSI" in _said(capsys)
    assert machine.ran == []


@pytest.mark.parametrize("tag", ["1.2.3", "v1.2", "v1.2.3-rc1"])
def test_a_tag_that_is_no_release_is_refused(monkeypatch, machine, capsys, tag):
    _product(machine.root, monkeypatch)

    assert _build(tag=tag) == 1
    assert "is no release tag vX.Y.Z" in _said(capsys)
    assert machine.ran == []


def test_a_package_path_outside_the_output_root_is_refused(monkeypatch, machine):
    _product(machine.root, monkeypatch, _manifest(pkg_path="dist/choco"))

    with pytest.raises(ValueError, match="not inside the output root"):
        _build()


def test_no_timeout_is_refused(monkeypatch, machine, capsys):
    _product(machine.root, monkeypatch)

    assert _build(timeout=0) == 1
    assert "is no limit" in _said(capsys)


# --- test:choco ----------------------------------------------------------------------------------------------

def _record(root: Path) -> dict:
    return json.loads((root / "build/test/demo-choco.json").read_text(encoding="utf-8"))


def _package(root: Path) -> Path:
    out = root / PKG_DIR
    out.mkdir(parents=True, exist_ok=True)
    made = out / "demo.1.2.3.nupkg"
    made.write_bytes(b"PK a package")
    return made


def test_the_package_is_installed_found_on_a_fresh_path_and_removed(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    made = _package(root)

    assert _check() == 0

    assert machine.ran == [choco.list_argv(), msi.related_products_argv(msi.upgrade_code("demo")),
                           msi.machine_path_argv(), choco.install_argv("demo", "1.2.3", (root / PKG_DIR).resolve()),
                           msi.machine_path_argv(), msi.fresh_shell_argv("demo"), choco.list_argv(),
                           choco.uninstall_argv("demo"), choco.list_argv(), msi.machine_path_argv()]
    record = _record(root)
    assert record["verdict"] == 0
    run = record["runs"][0]
    assert (run["reference"], run["id"], run["package"], run["version"], run["command"], run["tag"]) == (
        f"{PKG_DIR}/demo.1.2.3.nupkg", "sha256:" + hashlib.sha256(made.read_bytes()).hexdigest(), "demo", "1.2.3",
        "demo", "v1.2.3")
    assert [(s["step"], s["verdict"]) for s in run["steps"]] == [
        ("install", 0), ("installed-file", 0), ("path-entry", 0), ("version", 0), ("uninstall", 0),
        ("removed-package", 0), ("removed-file", 0), ("removed-path-entry", 0)]
    assert not machine.target.exists()
    assert "uninstalled without a trace" in _said(capsys)


def test_the_push_takes_the_record_of_the_install_test_and_no_other_package(monkeypatch, machine, capsys):
    """si#1315, firn's wiring: `release:nuget` on the entry `test:choco` tested, held to that test's own record."""
    # arrange
    root = _product(machine.root, monkeypatch)
    made = _package(root)
    made.write_bytes(nupkg("demo", "1.2.3", None, extra=[("tools/demo.msi", MSI_BYTES)]))
    assert _check() == 0
    monkeypatch.setenv("GITHUB_TOKEN", "placeholder")
    index = b'{"resources":[{"@id":"https://nuget.pkg.github.com/marcozwyssig","@type":"PackagePublish/2.0.0"}]}'
    monkeypatch.setattr(maven, "_get", lambda url, token: maven.askagain.Answer(200, index) if url.endswith("/index.json")
                        else maven.askagain.Answer(200 if "/query?" in url else 404))
    pushed: list = []
    monkeypatch.setattr(nuget, "_publish", lambda registry, address, package, version, token:
                        pushed.append(package.reference) or 0)

    def release() -> int:
        return results.guarded(["demo-choco-check"], lambda: nuget.push("demo-choco", tag="v1.2.3"))

    # act / assert
    assert release() == 0
    assert pushed == [f"{PKG_DIR}/demo.1.2.3.nupkg"]
    made.write_bytes(nupkg("demo", "1.2.3", None, extra=[("tools/demo.msi", b"another")]))
    assert release() == 1
    assert len(pushed) == 1


def test_a_version_without_the_tag_is_red_and_the_package_is_still_uninstalled(monkeypatch, machine):
    root = _product(machine.root, monkeypatch)
    _package(root)
    machine.version_out = "demo v1.2.2"

    assert _check() == 1

    assert choco.uninstall_argv("demo") in machine.ran
    assert not machine.target.exists()
    assert [(s["step"], s["verdict"]) for s in _record(root)["runs"][0]["steps"]][3] == ("version", 1)


def test_a_failed_install_is_red_and_reads_what_is_left_without_uninstalling_what_is_not_listed(monkeypatch,
                                                                                                machine):
    root = _product(machine.root, monkeypatch)
    _package(root)
    machine.install_rc = 1

    assert _check() == 1

    assert choco.uninstall_argv("demo") not in machine.ran
    steps = _record(root)["runs"][0]["steps"]
    assert steps[0] == {"step": "install", "verdict": 1, "said": "rc 1"}
    assert steps[1] == {"step": "uninstall", "verdict": 0, "said": "not listed"}
    assert [s["verdict"] for s in steps[2:]] == [0, 0, 0]


def test_an_uninstall_that_leaves_the_package_listed_is_red(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _package(root)
    machine.uninstall_keeps_listing = True

    assert _check() == 1
    assert "choco still lists demo 1.2.3" in _said(capsys)
    assert {"step": "removed-package", "verdict": 1, "said": "still listed"} in _record(root)["runs"][0]["steps"]


def test_an_uninstall_that_leaves_the_file_is_red(monkeypatch, machine):
    root = _product(machine.root, monkeypatch)
    _package(root)
    machine.uninstall_leaves = True

    assert _check() == 1
    assert {"step": "removed-file", "verdict": 1, "said": "demo.exe"} in _record(root)["runs"][0]["steps"]


def test_a_listing_without_chocolatey_after_the_uninstall_is_no_reading_never_gone(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _package(root)
    machine.list_without_itself = {3}

    assert _check() == 1

    assert {"step": "removed-package", "verdict": 1, "said": "unread"} in _record(root)["runs"][0]["steps"]
    assert "did not name Chocolatey itself" in _said(capsys)


def test_a_listing_without_chocolatey_before_the_uninstall_is_no_reading(monkeypatch, machine):
    root = _product(machine.root, monkeypatch)
    _package(root)
    machine.list_without_itself = {2}

    assert _check() == 1
    assert {"step": "uninstall", "verdict": 1, "said": "unread"} in _record(root)["runs"][0]["steps"]


def test_a_package_already_installed_is_refused_and_writes_no_record(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _package(root)
    machine.listing += "demo|1.0.0\r\n"

    assert _check() == 1

    assert machine.ran == [choco.list_argv()]
    assert "demo 1.0.0 is installed by Chocolatey" in _said(capsys)
    assert not (root / "build/test/demo-choco.json").exists()


def test_a_listing_without_chocolatey_before_the_install_is_refused(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    _package(root)
    machine.list_without_itself = {1}

    assert _check() == 1
    assert machine.ran == [choco.list_argv()]
    assert "did not name Chocolatey itself" in _said(capsys)


def test_an_install_directory_a_related_product_or_a_path_entry_already_there_is_refused(monkeypatch, machine,
                                                                                         capsys):
    root = _product(machine.root, monkeypatch)
    _package(root)
    machine.target.mkdir(parents=True)
    assert _check() == 1
    assert "is already there" in _said(capsys)

    machine.target.rmdir()
    machine.related = "{0000-PRODUCT}\r\n"
    assert _check() == 1
    assert "upgrade code" in _said(capsys)

    machine.related = ""
    machine.path_before = True
    assert _check() == 1
    assert "already holds" in _said(capsys)
    assert not any(argv[:2] == ["choco", "install"] for argv in machine.ran)
    assert not (root / "build/test/demo-choco.json").exists()


def test_another_host_no_package_and_no_timeout_are_refused(monkeypatch, machine, capsys):
    root = _product(machine.root, monkeypatch)
    (root / "build/test").mkdir(parents=True)
    (root / "build/test/demo-choco.json").write_text("{}")

    assert _check(timeout=0) == 1
    assert "has no `timeout`" in _said(capsys)
    assert not (root / "build/test/demo-choco.json").exists()

    assert _check() == 1
    assert "no demo.1.2.3.nupkg in build/choco" in _said(capsys)

    _package(root)
    monkeypatch.setattr(binary, "host_platform", lambda system=None, machine=None: "darwin/arm64")
    assert _check() == 1
    assert "installs on Windows and this host is darwin/arm64" in _said(capsys)
    assert machine.ran == []


@pytest.mark.parametrize("rc", [3010, 1641])
def test_a_restart_pending_install_is_success_and_said(monkeypatch, machine, capsys, rc):
    root = _product(machine.root, monkeypatch)
    _package(root)
    played = machine.__call__

    def install_with(argv, **kwargs):
        result = played(argv, **kwargs)
        return Result(rc, "", "") if argv[:2] == ["choco", "install"] else result

    monkeypatch.setattr(choco, "run", install_with)
    monkeypatch.setattr(msi, "run", install_with)

    assert _check() == 0
    assert _record(root)["runs"][0]["steps"][0] == {"step": "install", "verdict": 0, "said": f"rc {rc} (restart pending)"}
    assert "Windows asks for a restart" in _said(capsys)


# --- the real choco, where docker can run it -----------------------------------------------------------------

#: The chocolatey/choco image the pack was measured with on 2026-12-19 (Chocolatey 2.8.0), pinned by digest.
CHOCO_IMAGE = "chocolatey/choco@sha256:311cec48ebfbee122be655d6ea5ecf2ce9f2cc0910842febe9720f75a9cab654"


def _image_present() -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", CHOCO_IMAGE], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.mark.skipif(not _image_present(), reason=f"needs docker with {CHOCO_IMAGE} pulled")
def test_the_generated_package_sources_pack_with_the_real_choco(tmp_path):
    """The nuspec and the scripts as the kernel writes them, packed by Chocolatey 2.8 itself: the name is the one
    `nuget.packed` finds, and the package carries the msi and both scripts under `tools/`."""
    work = tmp_path / "w"
    (work / "tools").mkdir(parents=True)
    (work / "tools" / "demo.msi").write_bytes(MSI_BYTES)
    (work / "tools" / choco.INSTALL_SCRIPT).write_text(choco.install_script("demo", "1.2.3"), encoding="utf-8")
    (work / "tools" / choco.UNINSTALL_SCRIPT).write_text(choco.uninstall_script("demo", "1.2.3"), encoding="utf-8")
    (work / "demo.nuspec").write_text(choco.nuspec("demo", "1.2.3", "v1.2.3"), encoding="utf-8")
    work.chmod(0o777)

    done = subprocess.run(["docker", "run", "--rm", "-v", f"{work}:/w", "-w", "/w", CHOCO_IMAGE,
                           "choco", "pack", "demo.nuspec", "--outputdirectory", "/w/out", "--limit-output"],
                          capture_output=True, text=True, timeout=300)

    assert done.returncode == 0, done.stdout + done.stderr
    assert nuget.packed(work / "out", "1.2.3") == [work / "out" / "demo.1.2.3.nupkg"]
    assert choco._missing(work / "out" / "demo.1.2.3.nupkg", "demo") == []
