"""`build:choco-pack` and `test:choco` - a private Chocolatey package around the MSI, packed and proven on the Windows
host (si#530, Marco's decisions of 2026-12-19, firn#1620).

ON THE WINDOWS HOST JOB, AFTER `build:msi`. `choco` is on the windows-2025 runner (Chocolatey 2.8), and the install
test has to run on Windows anyway, so both commands refuse a host whose platform is not the msi's.

THE MSI IS INSIDE THE PACKAGE. `build:choco-pack` copies the installer `build:msi` wrote into the package's `tools/`,
so nothing is downloaded at install and the checksum is inherent: the package is the bytes it installs. The kernel
writes the nuspec and both scripts (`nuspec`, `install_script`, `uninstall_script`); the product writes nothing. The
package id is the product name, the version the msi's (`msi.version_for`: `vX.Y.Z` -> `X.Y.Z`; without a tag, the
cadence smoke's case, the `vX.Y.Z` in front of the checkout's describe, said as not a release - Marco's option A of
si#547, which this inherits). The install script runs `msiexec /i` on the embedded msi silently, the uninstall script
`msiexec /x`; 3010 and 1641 are success with a restart pending, as in `test:host-msi`.

THE OUTPUT IS A PLAIN `nuget` ENTRY, NOT A KIND OF ITS OWN. Measured 2026-12-19: `choco pack` (Chocolatey 2.8.0, in
the chocolatey/choco image) writes `<id>.<version>.nupkg`, the name `nuget.packed` looks for; `dotnet nuget push` in
`mcr.microsoft.com/dotnet/sdk:9.0` pushed it to a folder feed and to a NuGet v3 server (BaGet), which then listed the
version. `release:nuget` needs `registry`, `image` and `path` of the entry, and no `project`, so the existing kind and
the existing push carry the package; the nupkg crosses to the release job through the hand-off like any file.

NO `<repository>` IN THE NUSPEC. Measured 2026-12-19, Chocolatey 2.8.0: `choco pack` refuses it, "CHCU0002:
<repository> elements are not supported in Chocolatey CLI, use <packageSourceUrl> instead." GitHub links a NuGet
package to a repository through that element, so this package is pushed unlinked. UNMEASURED: whether a push with the
workflow's GITHUB_TOKEN may create an unlinked new package on GitHub Packages; the first real release measures it.
GitHub's size limit is no concern: "The `nupkg` archive for a NuGet package version must be smaller than 2.147 GB".

"NOTHING TO DO" AND "FAILED" ARE TWO ANSWERS. `build:choco-pack` empties the entry's `path:` of packages first, so a
package found there afterwards is this run's; a `choco pack` that fails, hangs or cannot start is red, a green one that
left no `<id>.<version>.nupkg` is red, and a package without the msi and the scripts in `tools/` is red. `test:choco`
removes its record first, writes none for a refused run, and writes a red verdict naming the step for a run that went
wrong. Before it installs it refuses what the uninstall could take away, as `test:host-msi` does: the package already
installed, the install directory already there, any installed product with the msi's upgrade code, and a system PATH
already holding the install directory. `choco list` always lists Chocolatey itself, so an answer without it is no
reading, never "not installed" or "gone"; an empty PATH reading is no reading either.

WHAT ONLY A WINDOWS RUN CAN MEASURE. Nothing here runs a Windows host: the nuspec, the scripts, the command lines and
their order, and the record logic are tested against a stand-in, and the nuspec and the scripts were packed by the real
`choco pack` 2.8.0 on Linux. The first run on `github-windows-x64` measures whether choco installs from the local
directory as written, whether the scripts run as assumed under choco's PowerShell host, whether choco's automatic
uninstaller stays out of the way once the script removed the product, and whether `choco list` names Chocolatey
itself there.

`choco list` NAMING CHOCOLATEY IS AN ASSUMPTION, read from source and not run: the runner image's
Install-Chocolatey.ps1 (actions/runner-images) runs the official install.ps1, which copies chocolatey.nupkg into
`lib\chocolatey`, so Chocolatey is an installed package of itself there. The Linux chocolatey/choco image lists
nothing (measured 2026-12-19). Only the first Windows run measures it; should Windows list nothing too, `test:choco`
is red with "no reading" on every run, never green.

THE AUTOMATIC UNINSTALLER, read from Chocolatey 2.8's source: it runs after a successful `chocolateyuninstall.ps1`
too, but `AutomaticUninstallerService.Remove` skips an uninstall registry key that is already gone, so once the
script's `msiexec /x` has removed the product it has nothing left to run. Measured likewise only by the first Windows
run.
"""
from __future__ import annotations

import json
import shutil
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path
from xml.sax.saxutils import escape

from simplon.adapters import checksum
from simplon.kernel import log
from simplon.kernel.run import run
from simplon.manifest import artifactsection, context, outputs
from simplon.manifest import results as results_mod
from simplon.model import artifactschema
from simplon.tasks import hostnative, msi, nuget

#: The manifest section both commands read (`nuget.SECTION`, `msi.SECTION`).
SECTION = "artifacts"

#: The kind `build:choco-pack` writes by `name` and `test:choco` reads by `file`: a plain `nuget` entry.
ENTRY = artifactschema.NugetEntry

#: The coordinates of the two commands.
BUILD = "build:choco-pack"
CHECK = "test:choco"

#: The seconds `choco pack` may run when the command names none.
DEFAULT_TIMEOUT = 600

#: Where the package's sources and the test's logs are written, under the output root, one directory per entry.
WORK = "choco-work"

#: The program both commands run, and the package Chocolatey always lists as installed (itself).
CHOCO = "choco"
ITSELF = "chocolatey"

#: The scripts Chocolatey runs from the package's `tools/`.
INSTALL_SCRIPT = "chocolateyinstall.ps1"
UNINSTALL_SCRIPT = "chocolateyuninstall.ps1"

#: msiexec's exit codes the scripts accept: success, and success with a restart pending (`msi.REBOOT_CODES`).
ACCEPTED = (0, *msi.REBOOT_CODES)


def nuspec(package: str, version: str, describe: str) -> str:
    """The package's nuspec: id and title and authors the product name, the msi's version, and the files of `tools/`.
    No `<repository>`: Chocolatey 2.8 refuses it (CHCU0002, the module docstring). Pure."""
    name = escape(package)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!-- GENERATED by simplon's {BUILD} (si#530). Do not edit: the next build rewrites it. -->
<package xmlns="http://schemas.microsoft.com/packaging/2015/06/nuspec.xsd">
  <metadata>
    <id>{name}</id>
    <version>{escape(version)}</version>
    <title>{name}</title>
    <authors>{name}</authors>
    <description>{escape(f"{package} {describe}, installed from the MSI inside this package (unsigned).")}</description>
  </metadata>
  <files>
    <file src="tools\\**" target="tools" />
  </files>
</package>
"""


def _script(verb: str, package: str, version: str, what: str) -> str:
    """One of the two scripts: msiexec `verb` on the msi beside the script, silently, with a verbose log, and a throw
    for an exit code that is not in `ACCEPTED`. Pure."""
    accepted = ", ".join(str(code) for code in ACCEPTED)
    log_name = f"{package}-{version}-{what}.log".replace("'", "''")
    msi_name = f"{package}.msi".replace("'", "''")
    return f"""# GENERATED by simplon's {BUILD} (si#530). Do not edit: the next build rewrites it.
$ErrorActionPreference = 'Stop'
$msi = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Definition) '{msi_name}'
$log = Join-Path $env:TEMP '{log_name}'
$process = Start-Process -FilePath 'msiexec.exe' -ArgumentList @('{verb}', "`"$msi`"", '/qn', '/norestart', '/l*v', "`"$log`"") -Wait -PassThru
if (@({accepted}) -notcontains $process.ExitCode) {{
  throw "msiexec {verb} $msi failed with exit code $($process.ExitCode); its log is $log"
}}
"""


def install_script(package: str, version: str) -> str:
    """`chocolateyinstall.ps1`: the embedded msi installed silently. Pure."""
    return _script("/i", package, version, "install")


def uninstall_script(package: str, version: str) -> str:
    """`chocolateyuninstall.ps1`: the embedded msi uninstalled silently. Pure."""
    return _script("/x", package, version, "uninstall")


def pack_argv(spec: Path, out: Path) -> list[str]:
    """`choco pack` of the nuspec `spec` into the directory `out`."""
    return [CHOCO, "pack", str(spec), "--outputdirectory", str(out), "--limit-output"]


def install_argv(package: str, version: str, source: Path) -> list[str]:
    """`choco install` of exactly `version` of `package` from the local directory `source`, unattended."""
    return [CHOCO, "install", package, "--source", str(source), "--version", version, "--yes", "--no-progress",
            "--limit-output"]


def uninstall_argv(package: str) -> list[str]:
    """`choco uninstall` of `package`, unattended."""
    return [CHOCO, "uninstall", package, "--yes", "--no-progress", "--limit-output"]


def list_argv() -> list[str]:
    """`choco list`: every installed package, one `name|version` per line (Chocolatey 2 lists local packages only)."""
    return [CHOCO, "list", "--limit-output"]


def installed(listing: str) -> dict[str, str] | None:
    """The packages `choco list --limit-output` names, lower-cased name -> version, or None when the answer does not
    name Chocolatey itself, which every reading does: no reading, never "nothing installed"."""
    found: dict[str, str] = {}
    for line in listing.splitlines():
        name, bar, version = line.strip().partition("|")
        if bar and name:
            found[name.lower()] = version.strip()
    return found if ITSELF in found else None


def _package_entry(document: Mapping[str, object], name: str, coordinate: str,
                   param: str) -> artifactschema.NugetEntry:
    """The `nuget` entry `name` the package is written to or read from, bound by `param`. Handed the DOCUMENT, so the
    refusal census walks it (si#928)."""
    if not name:
        raise ValueError(f"which package? bind a `kind: nuget` entry from the `{SECTION}:` section with "
                         f"`{'produces' if param == 'name' else 'consumes'}: {{ nuget: ... }}`, or pass --{param}")
    section = document.get(SECTION)
    section = section if isinstance(section, Mapping) else {}
    source = context.current().manifest_path.name
    if name not in section:
        raise ValueError(f"{source}: no artifact '{name}' in the `{SECTION}:` section; declared are: "
                         f"{', '.join(sorted(str(k) for k in section)) or '(none)'}")
    return artifactsection.entry(section, name, ENTRY, source, coordinate, param=param)


def _entries(document: Mapping[str, object], name: str, installer: str) -> tuple[artifactschema.NugetEntry,
                                                                                 artifactschema.MsiEntry]:
    """`build:choco-pack`'s two entries: the nuget package `name` and the msi `installer` it carries. Handed the
    DOCUMENT, so the refusal census walks it (si#928)."""
    package = _package_entry(document, name, BUILD, "name")
    return package, msi._msi_entry(document, installer, BUILD, "installer")


def _version(where: str, root: Path, tag: str) -> tuple[str, str] | None:
    """The package's version and the describe it stands for, as `build:msi` derives them, or None, said."""
    resolved = hostnative.resolved_tag(root, tag)
    if not resolved:
        log.error(f"{where}: {msi.NO_TAG}")
        return None
    try:
        version, release = msi.version_for(tag, resolved)
    except ValueError as refused:
        log.error(f"{where}: {refused}")
        return None
    if not release:
        log.warn(f"{where}: not a release: no tag was handed on, so the package carries {version}, the release tag "
                 f"in front of the checkout's describe {resolved}")
    return version, resolved


def _on_its_host(where: str, platform: str) -> bool:
    """Whether this host is `platform`; said when not."""
    here = hostnative.host_platform()
    if here == platform:
        return True
    log.error(f"{where}: the package installs an msi for {platform} and this host is {here or msi.UNNAMED}; choco and "
              f"the install test run on that machine, so run it on the {platform} host job (`runner: "
              f"github-windows-x64`)")
    return False


def build(name: str = "", installer: str = "", tag: str = "", timeout: int = DEFAULT_TIMEOUT) -> int:
    """Pack the Chocolatey package `name` (a `nuget` entry) around the msi `installer`, with the msi's version. rc 1,
    said, for every way the package is not there and right."""
    ctx = context.current()
    package_entry, msi_entry = _entries(ctx.manifest_data(), name, installer)
    where = f"{BUILD} '{name}'"
    if timeout <= 0:
        log.error(f"{where}: `timeout: {timeout}` is no limit; give seconds greater than 0, or leave it out for "
                  f"{DEFAULT_TIMEOUT}")
        return 1
    root = ctx.root
    out = nuget._inside_the_output_root(root, package_entry.path or "", name)
    derived = _version(where, root, tag)
    if derived is None:
        return 1
    version, describe = derived
    if not _on_its_host(where, msi_entry.platform or ""):
        return 1
    installer_file = root / str(msi_entry.path)
    if not installer_file.is_file():
        log.error(f"{where}: nothing at {msi_entry.path}, so there is no installer to carry; build it first "
                  f"(`{msi.BUILD}` with `produces: {{ msi: {installer} }}`)")
        return 1
    if not msi._is_msi(installer_file):
        log.error(f"{where}: {msi_entry.path} is no MSI (no OLE compound document header), so the package would "
                  f"install nothing")
        return 1
    package = ctx.name
    work = outputs.root() / WORK / name
    if work.exists():
        shutil.rmtree(work)
    tools = work / "tools"
    tools.mkdir(parents=True)
    shutil.copyfile(installer_file, tools / f"{package}.msi")
    (tools / INSTALL_SCRIPT).write_text(install_script(package, version), encoding="utf-8")
    (tools / UNINSTALL_SCRIPT).write_text(uninstall_script(package, version), encoding="utf-8")
    spec = work / f"{package}.nuspec"
    spec.write_text(nuspec(package, version, describe), encoding="utf-8")
    # Emptied first, so a package there afterwards is this run's (the module docstring).
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.nupkg"):
        old.unlink()
    log.info(f"{where}: {package} {version} ({describe}) around {msi_entry.path}, into {package_entry.path}; "
             f"unsigned (si#687)")
    if not msi._ran(where, "choco pack", run(pack_argv(spec, out), timeout=timeout), timeout):
        return 1
    made = out / f"{package}.{version}.nupkg"
    if not made.is_file():
        left = ", ".join(p.name for p in sorted(out.glob("*.nupkg"))) or "nothing"
        log.error(f"{where}: choco pack was green and left {left} in {package_entry.path}, not {made.name}, so no "
                  f"package was built (simplon's verdict, rc 1)")
        return 1
    missing = _missing(made, package)
    if missing:
        log.error(f"{where}: {made.name} lacks {', '.join(missing)}, so it would install nothing (simplon's verdict, "
                  f"rc 1)")
        return 1
    log.ok(f"{where}: packed {made.name} into {package_entry.path}, {made.stat().st_size} bytes, sha256 "
           f"{checksum.sha256_of(made)}")
    return 0


def _missing(package_file: Path, package: str) -> list[str]:
    """What of the msi and the two scripts the package does not carry under `tools/` (all of it, said, for a file
    that is no zip archive)."""
    wanted = [f"tools/{package}.msi", f"tools/{INSTALL_SCRIPT}", f"tools/{UNINSTALL_SCRIPT}"]
    try:
        with zipfile.ZipFile(package_file) as archive:
            names = {entry.replace("\\", "/") for entry in archive.namelist()}
    except (OSError, zipfile.BadZipFile):
        return ["everything: it is no zip archive"]
    return [each for each in wanted if each not in names]


def _listed(where: str, when: str, timeout: int) -> dict[str, str] | None:
    """The installed packages, or None, said, when the answer is no reading (`installed`)."""
    asked = run(list_argv(), timeout=timeout)
    if not msi._ran(where, f"choco list {when}", asked, timeout):
        return None
    found = installed(asked.out)
    if found is None:
        log.error(f"{where}: choco list {when} did not name Chocolatey itself, which is no reading of what is "
                  f"installed")
    return found


def check(file: str = "", tag: str = "", timeout: int = 0, results: str = "") -> int:
    """Install the package `file` names from its local directory with choco, prove the command on a fresh shell's PATH
    says the tag, uninstall it with choco and prove it gone, writing a verdict record (the package's path and
    sha256). An earlier record is removed first; a refused run writes none; a red one names the step that failed."""
    record_path = results_mod.path_of(results) if results else None
    if record_path is not None:
        record_path.unlink(missing_ok=True)
    if timeout <= 0:
        log.error(f"{CHECK} has no `timeout`, and a run without a limit has no verdict; give `timeout:` in seconds, "
                  f"greater than 0, e.g. `with: {{ timeout: 600 }}`")
        return 1
    ctx = context.current()
    entry = _package_entry(ctx.manifest_data(), file, CHECK, "file")
    where = f"{CHECK} '{file}'"
    root = ctx.root
    here = hostnative.host_platform()
    if not here.startswith("windows/"):
        log.error(f"{where}: a Chocolatey package installs on Windows and this host is {here or msi.UNNAMED}; an "
                  f"install proven elsewhere proves nothing - run it on the Windows host job (`runner: "
                  f"github-windows-x64`)")
        return 1
    derived = _version(where, root, tag)
    if derived is None:
        return 1
    version, wanted = derived
    package = ctx.name
    source = (root / (entry.path or "")).resolve()
    nupkg = source / f"{package}.{version}.nupkg"
    if not nupkg.is_file():
        log.error(f"{where}: no {nupkg.name} in {entry.path}, so there is nothing to install; pack it first "
                  f"(`{BUILD}` with `produces: {{ nuget: {file} }}`)")
        return 1
    before = _listed(where, "before the install", timeout)
    if before is None:
        return 1
    if package.lower() in before:
        log.error(f"{where}: {package} {before[package.lower()]} is installed by Chocolatey on this machine, and the "
                  f"uninstall this test ends with would remove it; uninstall it first, or run the test on a fresh "
                  f"machine")
        return 1
    target = msi.install_directory(package)
    if target.exists():
        log.error(f"{where}: {target} is already there, so {package} looks installed on this machine, and the "
                  f"uninstall this test ends with would remove it; uninstall it first, or run the test on a fresh "
                  f"machine")
        return 1
    code = msi.upgrade_code(package)
    asked = run(msi.related_products_argv(code), timeout=timeout)
    if not msi._ran(where, "asking Windows Installer for the products with the upgrade code", asked, timeout):
        log.error(f"{where}: so nothing was installed: the install could upgrade away a {package} installed elsewhere")
        return 1
    if asked.out.strip():
        log.error(f"{where}: a product with {package}'s upgrade code {code} is installed on this machine "
                  f"({', '.join(asked.out.split())}), and the install would replace it and the uninstall remove it; "
                  f"uninstall it first, or run the test on a fresh machine")
        return 1
    path_before = msi._machine_path(where, "before the install", timeout)
    if path_before is None:
        return 1
    if msi.on_path(path_before, str(target)):
        log.error(f"{where}: the system PATH already holds {target} before the install, so the PATH entry check could "
                  f"not tell the package's entry from one that was there; remove it first, or run the test on a "
                  f"fresh machine")
        return 1
    steps: list[dict[str, object]] = []
    command = ""

    def step(name: str, verdict: int, said: str = "") -> int:
        steps.append({"step": name, "verdict": verdict, **({"said": said} if said else {})})
        return verdict

    result = run(install_argv(package, version, source), timeout=timeout)
    ok, said = msi._msiexec(where, "choco install", result, timeout)
    if not ok:
        verdict = step("install", 1, "timed out" if result.timed_out else said)
    else:
        step("install", 0, said)
        log.ok(f"{where}: installed {package} {version} from {entry.path}")
        verdict, command = msi._installed(where, target, wanted, timeout, step)
    # A red install may have left the package or the product behind, so the uninstall runs after every install
    # attempt, and its own reading decides what is left.
    verdict = _uninstalled(where, package, target, timeout, step) or verdict
    if record_path is not None:
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(json.dumps({
            "file": file, "verdict": verdict,
            "runs": [{"reference": nupkg.relative_to(root.resolve()).as_posix(),
                      "id": "sha256:" + checksum.sha256_of(nupkg), "package": package, "version": version,
                      "install_directory": str(target), "command": command, "tag": wanted, "steps": steps,
                      "verdict": verdict}]},
            indent=2) + "\n", encoding="utf-8")
    if verdict == 0:
        log.ok(f"{where}: installed with choco, found on a fresh PATH saying {wanted}, and uninstalled without a trace")
    return verdict


def _uninstalled(where: str, package: str, target: Path, timeout: int, step: Callable[..., int]) -> int:
    """`choco uninstall`, and nothing left of it: not listed by choco, no install directory, no PATH entry. Its
    verdict. A package choco no longer lists after a red install is not uninstalled again; its traces are still
    read."""
    listed = _listed(where, "before the uninstall", timeout)
    if listed is None:
        return step("uninstall", 1, "unread")
    if package.lower() in listed:
        result = run(uninstall_argv(package), timeout=timeout)
        ok, said = msi._msiexec(where, "choco uninstall", result, timeout)
        if not ok:
            log.error(f"{where}: {package} may still be installed on this machine")
            return step("uninstall", 1, "timed out" if result.timed_out else said)
        step("uninstall", 0, said)
    else:
        step("uninstall", 0, "not listed")
    after = _listed(where, "after the uninstall", timeout)
    if after is None:
        return step("removed-package", 1, "unread")
    if package.lower() in after:
        log.error(f"{where}: choco still lists {package} {after[package.lower()]} after the uninstall")
        return step("removed-package", 1, "still listed")
    step("removed-package", 0)
    left = sorted(p.name for p in target.iterdir()) if target.is_dir() else []
    if left or target.exists():
        log.error(f"{where}: the uninstall left {target}" + (f" with {', '.join(left)}" if left else ""))
        return step("removed-file", 1, ", ".join(left) or "the directory")
    step("removed-file", 0)
    path_after = msi._machine_path(where, "after the uninstall", timeout)
    if path_after is None:
        return step("removed-path-entry", 1, "unread")
    if msi.on_path(path_after, str(target)):
        log.error(f"{where}: the system PATH still holds {target} after the uninstall")
        return step("removed-path-entry", 1, "still there")
    log.ok(f"{where}: uninstalled; {package} is no longer listed, and {target} and its PATH entry are gone")
    return step("removed-path-entry", 0)
