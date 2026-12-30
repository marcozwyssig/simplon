"""`build:msi` and `test:host-msi` - a Windows installer for one binary, built and proven on the Windows host (si#547,
Marco's decisions of 2026-12-19, firn#1620).

ON THE WINDOWS HOST JOB, AFTER `build:compile`. The exe is already there, and the install test has to run on Windows
anyway, so si#449's "not OS-dependent" rule is set aside for this kind. Both commands refuse a host whose platform is not
the entry's: candle and light are Windows programs, and an install proven elsewhere proves nothing.

WIX 3.14, PINNED. `toolchains:` names the `kind: file` entry of WiX 3.14's binaries zip (url and sha256, the checksum
policy of si#668), fetched by `build:fetch`'s own body and cache (si#1265 restores it on a hosted cell) and unpacked
by `hostnative.unpack`. The runner image's preinstalled WiX is never used, because it drifts with the image, so
`toolchains:` is required. The zip carries candle.exe and light.exe at its top level, not under `bin/`, so this module
looks for the two itself rather than through `hostnative.bin_of`.

THE PRODUCT WRITES NOTHING ABOUT THE INSTALLER. The kernel writes the .wxs (`wxs`): the product name as the MSI's name
and manufacturer, the version from the tag (`vX.Y.Z` -> `X.Y.Z`, `vsix.release_version`, the one mapping from a
release tag to a published version; without a tag, the smoke's case, the `vX.Y.Z` in front of the checkout's describe,
said as "not a release", `version_for`), the binary installed under its own file name in Program Files\\<product>, that
directory appended to the system PATH (removed again by the uninstall), and an UpgradeCode derived from the product
name (`upgrade_code`, UUIDv5), so every version of one product carries the same code and `MajorUpgrade` replaces the
old one. THE UPGRADE CODE MAY NEVER CHANGE: a product whose code moved would install side by side with its old
versions, which is why the namespace and the derivation are pinned by a test with a literal value.

UNSIGNED, AND SAID. This version signs nothing (signing is si#687); Windows SmartScreen and an organisation's policy
may warn about or refuse an unsigned installer.

"NOTHING TO DO" AND "FAILED" ARE TWO ANSWERS. `build:msi` removes the entry's `path:` first, so a file found there
afterwards is this run's; a candle or light that fails, hangs or cannot start is red, a green light that left no file
is red, and a file that is not an OLE compound document (every MSI is one) is red. `test:host-msi` removes its record
first, writes none for a refused run, and writes a red verdict for a run that went wrong, naming the step: the install,
the PATH entry, the command the fresh shell found, its `--version`, the uninstall, and what was left behind. A product
it installed is uninstalled before the verdict, whatever step failed after the install. An empty reading of PATH is no
reading (it would say "removed" of nothing). Before it installs anything (review of si#547), `test:host-msi` refuses an
install directory already there, any installed product with the same upgrade code (MajorUpgrade would replace it,
the uninstall would then remove it), and a system PATH already holding the install directory (the PATH check would
not prove the installer wrote it). msiexec's 3010 and 1641 are success with a restart pending, said. `hostnative.no_tag`
is not reused for the missing tag: its sentence is about a `{tag}` placeholder, which neither command has.

WHAT ONLY A WINDOWS RUN CAN MEASURE. Nothing here can run a Windows host: the commands are rendered and their
order, the .wxs and the record logic are tested, and the first run on `github-windows-x64` is the measurement of
whether candle and light accept the .wxs, whether ICE validation passes on the runner, whether WiX 3.14 starts on the
runner's .NET Framework, whether `msiexec` behaves as assumed, and whether PowerShell reaches `RelatedProducts` on the
Windows Installer COM object as written.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import quoteattr

from simplon.adapters import checksum
from simplon.kernel import log
from simplon.kernel.run import Result, run
from simplon.manifest import artifactsection, context, outputs
from simplon.manifest import results as results_mod
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema
from simplon.tasks import binary as binaries
from simplon.tasks import fetchfile, hostnative, vsix

#: The manifest section both commands read, their coordinates, and the kind `build:msi` writes.
SECTION = "artifacts"
BUILD = "build:msi"
CHECK = "test:host-msi"
ENTRY = artifactschema.MsiEntry

#: The seconds each of candle and light may run when the command names none.
DEFAULT_TIMEOUT = 600

#: Where the .wxs, the .wixobj and the msiexec logs are written, under the output root, one directory per entry.
WORK = "msi"

#: The two WiX 3 programs `build:msi` runs, found in the unpacked toolchain.
CANDLE, LIGHT = "candle.exe", "light.exe"
#: How deep below the unpacked tree the two are looked for (the official zip has them at its top level).
TOOL_DEPTH = 3

#: The architecture candle is told (`-arch`), per `<os>/<arch>` arch. WiX 3.14 added arm64.
ARCHES = {"amd64": "x64", "arm64": "arm64"}

#: si#547: the UUIDv5 namespace of every UpgradeCode this kernel derives. PINNED: a changed namespace changes every
#: product's code, and an installer with a new code installs beside the old versions instead of replacing them.
UPGRADE_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "simplon:msi:upgrade-code")

#: An MSI is an OLE compound document; its first eight bytes.
OLE_SIGNATURE = bytes.fromhex("d0cf11e0a1b11ae1")

#: The largest version fields an MSI's ProductVersion carries: major.minor.build, 255.255.65535.
VERSION_LIMITS = (255, 255, 65535)

#: How both commands name a host `binary.host_platform` has no `<os>/<arch>` for.
UNNAMED = "a platform simplon cannot name"

#: What both commands say when no tag was given and the checkout derives no version.
NO_TAG = ("no tag was given and no version could be derived from the product's own git checkout (the warning above "
          "says what git answered); pass --tag, or `tag:` under `with:` - a release hands its tag on")

#: The PowerShell line that gives a fresh shell the PATH a new login would get: the registry's Machine and User
#: values, not this process's environment, which predates the install.
FRESH_PATH = ("$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + "
              "[Environment]::GetEnvironmentVariable('Path', 'User')")



def upgrade_code(product: str) -> str:
    """The UpgradeCode of `product`'s installers: UUIDv5 of the product name in `UPGRADE_NAMESPACE`, upper case and
    braced as WiX writes GUIDs. The same for every version, so a new version replaces the old one."""
    return "{" + str(uuid.uuid5(UPGRADE_NAMESPACE, product)).upper() + "}"


def msi_version(tag: str) -> str:
    """`vX.Y.Z` -> `X.Y.Z` as an MSI ProductVersion, or a ValueError: a tag that is no release tag (the one mapping,
    `vsix.release_version`), or a field larger than an MSI carries (255.255.65535)."""
    version = vsix.release_version(tag, "the installer")
    fields = [int(part) for part in version.split(".")]
    over = [f"{name} {value} > {limit}" for name, value, limit in zip(("major", "minor", "patch"), fields,
                                                                       VERSION_LIMITS) if value > limit]
    if over:
        raise ValueError(f"'{tag}' cannot be an MSI's ProductVersion, whose fields are at most 255.255.65535 "
                         f"({', '.join(over)}); Windows Installer compares only those three")
    return version


#: si#547 (Marco, 2026-12-19, option A): what `git describe --tags --always --dirty` derives when no tag is handed on
#: (the cadence smoke): a release tag, optionally followed by commits since it and `-dirty`.
DESCRIBE = re.compile(r"(v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))(-[0-9]+-g[0-9a-f]+)?(-dirty)?")


def version_for(tag: str, derived: str) -> tuple[str, bool]:
    """The MSI ProductVersion, and whether it is a release's. An explicit `tag` is strict (`msi_version`): a release
    passes only `vX.Y.Z`, and a near miss stamped into an installer cannot be taken back. Without one, the checkout's
    describe `derived`: its `vX.Y.Z` prefix becomes the version (Marco, 2026-12-19), so the smoke builds and installs
    an installer too. It is never a release, not even on a tagged commit where the describe is the bare tag: a release
    hands its tag on, so a run without one is said as not a release every time. The full describe is in the package's
    Description and is what `test:host-msi` expects. A describe with no release tag in front is refused."""
    if tag:
        return msi_version(tag), True
    matched = DESCRIBE.fullmatch(derived)
    if matched is None:
        raise ValueError(f"the checkout derives '{derived}', which is no release tag or describe of one "
                         f"(vX.Y.Z[-N-gSHA][-dirty]), so the installer has no version to take from it; pass --tag, or "
                         f"`tag:` under `with:`")
    return msi_version(matched.group(1)), False


def wxs(product: str, version: str, tag: str, exe: str, source: str) -> str:
    """The WiX 3 source of the installer: one per-machine package, the exe `exe` (copied from `source`, an absolute
    path) into Program Files\\<product>, that directory appended to the system PATH, and `MajorUpgrade`, so a newer
    version replaces an older one and an older one is refused over a newer one. `-arch` on candle's line gives the
    package its platform and makes the component 64-bit. Pure."""
    name = quoteattr(product)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!-- GENERATED by simplon's {BUILD} (si#547). Do not edit: the next build rewrites it. -->
<Wix xmlns="http://schemas.microsoft.com/wix/2006/wi">
  <Product Id="*" Name={name} Language="1033" Version="{version}" Manufacturer={name} UpgradeCode="{upgrade_code(product)}">
    <Package InstallerVersion="500" Compressed="yes" InstallScope="perMachine" Description={quoteattr(f"{product} {tag}")} />
    <MajorUpgrade DowngradeErrorMessage={quoteattr(f"A newer version of {product} is already installed.")} />
    <MediaTemplate EmbedCab="yes" />
    <Directory Id="TARGETDIR" Name="SourceDir">
      <Directory Id="ProgramFiles64Folder">
        <Directory Id="INSTALLDIR" Name={name}>
          <Component Id="MainExecutable" Guid="*">
            <File Id="MainExecutable" Name={quoteattr(exe)} Source={quoteattr(source)} KeyPath="yes" />
            <Environment Id="PathEntry" Name="PATH" Value="[INSTALLDIR]" Action="set" Part="last" System="yes" Permanent="no" />
          </Component>
        </Directory>
      </Directory>
    </Directory>
    <Feature Id="Main" Level="1">
      <ComponentRef Id="MainExecutable" />
    </Feature>
  </Product>
</Wix>
"""


def candle_argv(candle: Path, arch: str, source: Path, obj: Path) -> list[str]:
    """candle's line: the .wxs compiled to the .wixobj for `arch` (x64, arm64)."""
    return [str(candle), "-nologo", "-arch", arch, "-out", str(obj), str(source)]


def light_argv(light: Path, obj: Path, out: Path) -> list[str]:
    """light's line: the .wixobj linked to the MSI, with its ICE validation, and no .wixpdb beside it."""
    return [str(light), "-nologo", "-spdb", "-out", str(out), str(obj)]


def install_argv(msi: Path, log_file: Path) -> list[str]:
    """msiexec's silent install, with a verbose log."""
    return ["msiexec", "/i", str(msi), "/qn", "/norestart", "/l*v", str(log_file)]


def uninstall_argv(msi: Path, log_file: Path) -> list[str]:
    """msiexec's silent uninstall of the product the package names, with a verbose log."""
    return ["msiexec", "/x", str(msi), "/qn", "/norestart", "/l*v", str(log_file)]


def _quoted(text: str) -> str:
    """`text` as a PowerShell single-quoted string."""
    return "'" + text.replace("'", "''") + "'"


def fresh_shell_argv(command: str) -> list[str]:
    """A fresh PowerShell with the registry's PATH (`FRESH_PATH`) that says where `command` resolves (its first line)
    and runs `command --version` by name, exiting with its rc."""
    script = (f"{FRESH_PATH}; "
              f"(Get-Command -Name {_quoted(command)} -CommandType Application -ErrorAction Stop "
              f"| Select-Object -First 1).Source; "
              f"& {_quoted(command)} --version; exit $LASTEXITCODE")
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


def machine_path_argv() -> list[str]:
    """A fresh PowerShell that prints the system PATH as the registry holds it."""
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command",
            "[Environment]::GetEnvironmentVariable('Path', 'Machine')"]


def related_products_argv(code: str) -> list[str]:
    """A fresh PowerShell that asks Windows Installer for every installed product with the UpgradeCode `code`, one
    product code per line (none when there is none)."""
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command",
            f"(New-Object -ComObject WindowsInstaller.Installer).RelatedProducts({_quoted(code)})"]


def _normal(directory: str) -> str:
    """A Windows directory as PATH entries are compared: case and a trailing backslash ignored."""
    return str(PureWindowsPath(directory.strip().rstrip("\\/"))).lower()


def on_path(listing: str, directory: str) -> bool:
    """Whether the `;`-separated PATH `listing` holds `directory` (`_normal`)."""
    wanted = _normal(directory)
    return any(_normal(entry) == wanted for entry in listing.strip().split(";") if entry.strip())


def install_directory(product: str, environ: Mapping[str, str] | None = None) -> Path:
    """Where the installer puts the product: Program Files (the 64-bit one, `ProgramW6432`) \\ `product`."""
    env = os.environ if environ is None else environ
    base = env.get("ProgramW6432") or env.get("ProgramFiles") or r"C:\Program Files"
    return Path(base) / product


def _msi_entry(document: Mapping[str, object], name: str, coordinate: str, param: str) -> artifactschema.MsiEntry:
    """The `msi` entry `name`, with its `path` validated and its `platform:` a Windows one. Handed the DOCUMENT, so the
    refusal census walks it (si#928)."""
    if not name:
        raise ValueError(f"which msi? bind one from the `{SECTION}:` section with "
                         f"`{'produces' if param == 'name' else 'consumes'}: {{ msi: ... }}`, or pass --{param}")
    section = document.get(SECTION)
    section = section if isinstance(section, Mapping) else {}
    source = context.current().manifest_path.name
    if name not in section:
        raise ValueError(f"{source}: no artifact '{name}' in the `{SECTION}:` section; declared are: "
                         f"{', '.join(sorted(str(k) for k in section)) or '(none)'}")
    entry = artifactsection.entry(section, name, ENTRY, source, coordinate, param=param)
    where = f"{source}: '{SECTION}.{name}'"
    path = validate_relative_dir(entry.path or "", f"{where}: 'path'",
                                 "give the path under the product root the installer is written to, e.g. "
                                 "'build/release/files/tool.msi'", inside="the product root")
    system, _, arch = (entry.platform or "").partition("/")
    if system != "windows" or arch not in ARCHES:
        raise ValueError(f"{where}: 'platform' is {entry.platform!r}, and an MSI is a Windows installer: give "
                         f"`platform:` as one of {', '.join(f'windows/{a}' for a in ARCHES)}")
    return entry.model_copy(update={"path": path})


def _declared(document: Mapping[str, object], name: str, binary_name: str) -> tuple[artifactschema.MsiEntry, str]:
    """`build:msi`'s two entries read together: the msi `name` and the binary `binary_name` it carries, of one
    platform, the binary's file name ending in .exe. The msi entry and the exe's file name. Handed the DOCUMENT, so
    the refusal census walks it (si#928)."""
    entry = _msi_entry(document, name, BUILD, "name")
    bin_entry, bin_path = binaries.declared(document, binary_name, BUILD, "binary")
    source = context.current().manifest_path.name
    if bin_entry.platform != entry.platform:
        raise ValueError(f"{source}: '{SECTION}.{name}' is for {entry.platform} and the binary '{binary_name}' it "
                         f"carries is for {bin_entry.platform}; an installer carries a binary of its own platform")
    exe = PureWindowsPath(bin_path).name
    if not exe.lower().endswith(".exe"):
        raise ValueError(f"{source}: '{SECTION}.{binary_name}': the installer puts the binary on PATH under its own "
                         f"file name, {exe!r}, and Windows finds a command on PATH by its extension (PATHEXT): give "
                         f"`path:` a file name ending in .exe")
    return entry, exe


def _tools(home: Path) -> tuple[Path, Path] | None:
    """candle.exe and light.exe in the unpacked tree `home`: the shallowest directory that holds both."""
    found = sorted((len(path.relative_to(home).parts), str(path)) for path in home.rglob(CANDLE)
                   if len(path.relative_to(home).parts) <= TOOL_DEPTH and (path.parent / LIGHT).is_file())
    if not found:
        return None
    candle = Path(found[0][1])
    return candle, candle.parent / LIGHT


def _is_msi(path: Path) -> bool:
    """Whether `path` starts as every MSI does (an OLE compound document)."""
    with path.open("rb") as handle:
        return handle.read(len(OLE_SIGNATURE)) == OLE_SIGNATURE


#: msiexec's exit codes that mean done, with a restart pending: ERROR_SUCCESS_REBOOT_REQUIRED and
#: ERROR_SUCCESS_REBOOT_INITIATED.
REBOOT_CODES = (3010, 1641)


def _msiexec(where: str, what: str, result: Result, timeout: int) -> tuple[bool, str]:
    """Whether msiexec's `what` succeeded, and what the record says about it: rc 0, or one of `REBOOT_CODES`, which is
    success with a restart pending and said as such (`/norestart` keeps the machine up)."""
    if not result.timed_out and not result.not_started and result.rc in REBOOT_CODES:
        log.warn(f"{where}: {what} succeeded with rc {result.rc}: Windows asks for a restart, which /norestart "
                 f"held off")
        return True, f"rc {result.rc} (restart pending)"
    return _ran(where, what, result, timeout), "" if result.rc == 0 else f"rc {result.rc}"


def _machine_path(where: str, when: str, timeout: int) -> str | None:
    """The system PATH as the registry holds it, or None, said, when it could not be read. An EMPTY answer is no
    reading either: a Windows machine's PATH is never empty, and an empty one would read as "not on PATH" - the
    verdict "removed" from a read that said nothing."""
    listed = run(machine_path_argv(), timeout=timeout)
    if not _ran(where, f"reading the system PATH {when}", listed, timeout):
        return None
    if not listed.out.strip():
        log.error(f"{where}: reading the system PATH {when} answered nothing, which is no reading of it")
        return None
    return listed.out


def _ran(where: str, what: str, result: Result, timeout: int) -> bool:
    """Whether `what` was green; said in its own terms when not."""
    if result.timed_out:
        log.error(f"{where}: {what} gave no answer within {timeout} s and was stopped")
    elif result.not_started:
        log.error(f"{where}: {what} could not be started: {result.not_started}")
    elif result.rc != 0:
        said = "\n".join(f"  {line}" for line in (result.out + "\n" + result.err).strip().splitlines()[-30:])
        log.error(f"{where}: {what} failed with rc {result.rc}" + (f"\n{said}" if said else ""))
    else:
        return True
    return False


def build(name: str = "", binary: str = "", toolchains: Sequence[str] | None = None, tag: str = "",
          timeout: int = DEFAULT_TIMEOUT) -> int:
    """Build the MSI `name` for the binary entry `binary` with the pinned WiX in `toolchains`, carrying the version
    `tag` names (else the checkout's). rc 1, said, for every way the installer is not there and right."""
    binary_name = binary
    ctx = context.current()
    document = ctx.manifest_data()
    entry, exe = _declared(document, name, binary_name)
    platform = entry.platform or ""
    where = f"{BUILD} '{name}'"
    if isinstance(toolchains, str):
        log.error(f"{where}: `toolchains:` is a list of `kind: file` archives (url and sha256), and it is the string "
                  f"{toolchains!r}; write `toolchains: [{toolchains}]`")
        return 1
    if not toolchains:
        log.error(f"{where}: no `toolchains:`, and the installer is built only with a pinned WiX (the runner's own "
                  f"drifts with its image): name the `kind: file` entry of WiX 3.14's binaries zip with url and "
                  f"sha256")
        return 1
    if timeout <= 0:
        log.error(f"{where}: `timeout: {timeout}` is no limit; give seconds greater than 0, or leave it out for "
                  f"{DEFAULT_TIMEOUT}")
        return 1
    pinned = [(each, fetchfile._from_document(document, each, ctx.manifest_path.name)) for each in toolchains]
    root = ctx.root
    resolved = hostnative.resolved_tag(root, tag)
    if not resolved:
        log.error(f"{where}: {NO_TAG}")
        return 1
    try:
        version, release = version_for(tag, resolved)
    except ValueError as refused:
        log.error(f"{where}: {refused}")
        return 1
    if not release:
        log.warn(f"{where}: not a release: no tag was handed on, so the installer carries {version}, the release "
                 f"tag in front of the checkout's describe {resolved}, which its Description names in full")
    here = hostnative.host_platform()
    if here != platform:
        log.error(f"{where}: the installer is for {platform} and this host is {here or UNNAMED}; WiX runs on "
                  f"Windows and the install test needs the same machine, so run it on the {platform} host job "
                  f"(`runner: github-windows-x64`)")
        return 1
    ready = binaries.for_this_host(binary_name, BUILD, "binary")
    if ready is None:
        return 1
    exe_path, _ = ready
    tools = None
    for each, spec in pinned:
        if fetchfile.without_token(each, BUILD) != 0:
            log.error(f"{where}: toolchain '{each}' could not be fetched (above); nothing ran")
            return 1
        dest = outputs.root() / hostnative.TOOLCHAINS / each
        hostnative.unpack(root / spec.path, spec.sha256, dest)
        tools = tools or _tools(dest)
    if tools is None:
        log.error(f"{where}: no {CANDLE} beside a {LIGHT} in {', '.join(n for n, _ in pinned)}, so nothing can build "
                  f"the installer; name WiX 3.14's binaries zip (wix314-binaries.zip) in `toolchains:`")
        return 1
    candle, light = tools
    out = root / str(entry.path)
    if out.is_dir():
        log.error(f"{where}: {entry.path} is a directory, and an installer is one file; give the file's path")
        return 1
    work = outputs.root() / WORK / name
    work.mkdir(parents=True, exist_ok=True)
    source, obj = work / f"{name}.wxs", work / f"{name}.wixobj"
    source.write_text(wxs(ctx.name, version, resolved, exe, str(exe_path)), encoding="utf-8")
    obj.unlink(missing_ok=True)
    # Removed first, so a file there afterwards is this run's (the module docstring).
    out.unlink(missing_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    arch = ARCHES[platform.partition("/")[2]]
    log.info(f"{where}: {ctx.name} {version} ({resolved}) for {platform}, {exe} on PATH, upgrade code "
             f"{upgrade_code(ctx.name)}, with WiX from {candle.parent}; unsigned (si#687)")
    if not _ran(where, CANDLE, run(candle_argv(candle, arch, source, obj), timeout=timeout), timeout):
        return 1
    if not _ran(where, LIGHT, run(light_argv(light, obj, out), timeout=timeout), timeout):
        return 1
    if not out.is_file():
        log.error(f"{where}: {LIGHT} was green and left nothing at {entry.path}, so no installer was built "
                  f"(simplon's verdict, rc 1)")
        return 1
    if not _is_msi(out):
        log.error(f"{where}: {entry.path} is no MSI (no OLE compound document header) (simplon's verdict, rc 1)")
        return 1
    log.ok(f"{where}: built {entry.path} for {platform}, {out.stat().st_size} bytes, sha256 "
           f"{checksum.sha256_of(out)}")
    return 0


def _log_tail(path: Path, lines: int = 30) -> str:
    """The last lines of an msiexec log (UTF-16 as msiexec writes it), indented, or why there are none."""
    try:
        raw = path.read_bytes()
    except OSError as fault:
        return f"  (no log at {path}: {fault})"
    text = raw.decode("utf-16", errors="replace") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else \
        raw.decode("utf-8", errors="replace")
    return "\n".join(f"  {line}" for line in text.strip().splitlines()[-lines:]) or "  (the log is empty)"


def check(file: str = "", tag: str = "", timeout: int = 0, results: str = "") -> int:
    """Install the MSI `file` names on this host, prove the command on a fresh shell's PATH says the tag, uninstall it
    and prove it gone, writing `test:file`'s record (the msi's path and sha256). An earlier record is removed first;
    a refused run writes none; a red one writes its verdict and the step that failed."""
    record_path = results_mod.path_of(results) if results else None
    if record_path is not None:
        record_path.unlink(missing_ok=True)
    if timeout <= 0:
        log.error(f"{CHECK} has no `timeout`, and a run without a limit has no verdict; give `timeout:` in seconds, "
                  f"greater than 0, e.g. `with: {{ timeout: 300 }}`")
        return 1
    ctx = context.current()
    entry = _msi_entry(ctx.manifest_data(), file, CHECK, "file")
    platform, path = entry.platform or "", str(entry.path)
    where = f"{CHECK} '{file}'"
    here = hostnative.host_platform()
    if here != platform:
        log.error(f"{where}: the installer is for {platform} and this host is {here or UNNAMED}; an install "
                  f"proven elsewhere proves nothing - run it on its own machine (`runner: github-windows-x64`)")
        return 1
    root = ctx.root
    msi = root / path
    if not msi.is_file():
        log.error(f"{where}: nothing at {path}, so there is nothing to install; build it first (`{BUILD}` with "
                  f"`produces: {{ msi: {file} }}`)")
        return 1
    wanted = hostnative.resolved_tag(root, tag)
    if not wanted:
        log.error(f"{where}: {NO_TAG}")
        return 1
    target = install_directory(ctx.name)
    if target.exists():
        log.error(f"{where}: {target} is already there, so {ctx.name} looks installed on this machine, and the "
                  f"uninstall this test ends with would remove it; uninstall it first, or run the test on a fresh "
                  f"machine")
        return 1
    code = upgrade_code(ctx.name)
    asked = run(related_products_argv(code), timeout=timeout)
    if not _ran(where, "asking Windows Installer for the products with the upgrade code", asked, timeout):
        log.error(f"{where}: so nothing was installed: the install could upgrade away a {ctx.name} installed elsewhere")
        return 1
    if asked.out.strip():
        log.error(f"{where}: a product with {ctx.name}'s upgrade code {code} is installed on this machine "
                  f"({', '.join(asked.out.split())}), and the install would replace it and the uninstall remove it; "
                  f"uninstall it first, or run the test on a fresh machine")
        return 1
    before = _machine_path(where, "before the install", timeout)
    if before is None:
        return 1
    if on_path(before, str(target)):
        log.error(f"{where}: the system PATH already holds {target} before the install, so the PATH entry check could "
                  f"not tell the installer's entry from one that was there; remove it first, or run the test on a "
                  f"fresh machine")
        return 1
    work = outputs.root() / WORK / file
    work.mkdir(parents=True, exist_ok=True)
    subject = "sha256:" + checksum.sha256_of(msi)
    steps: list[dict[str, object]] = []
    command = ""

    def step(name: str, verdict: int, said: str = "") -> int:
        steps.append({"step": name, "verdict": verdict, **({"said": said} if said else {})})
        return verdict

    verdict = 0
    installed = False
    install_log = work / "install.log"
    result = run(install_argv(msi, install_log), timeout=timeout)
    ok, said = _msiexec(where, "msiexec /i", result, timeout)
    if not ok:
        log.error(f"{where}: the install log {install_log} ends:\n{_log_tail(install_log)}")
        if result.timed_out:
            log.error(f"{where}: {ctx.name} may still be installed: the Windows Installer service goes on with an "
                      f"install msiexec was stopped waiting for"
                      + ("" if target.exists() else f", and {target} may appear after this run"))
        verdict = step("install", 1, "timed out" if result.timed_out else said)
    else:
        installed = True
        step("install", 0, said)
        log.ok(f"{where}: installed {path} silently")
        verdict, command = _installed(where, target, wanted, timeout, step)
    # A red install that left the directory (msiexec stopped by the timeout half way) is removed too. One stopped
    # before the directory exists may still be finished by the Windows Installer service after this run, which the
    # log above says; nothing here can wait for that.
    if installed or target.exists():
        verdict = _uninstalled(where, msi, work, target, timeout, step) or verdict
    if record_path is not None:
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(json.dumps({
            "file": file, "verdict": verdict,
            "runs": [{"reference": path, "id": subject, "platform": platform, "install_directory": str(target),
                      "command": command, "tag": wanted, "steps": steps, "verdict": verdict}]},
            indent=2) + "\n", encoding="utf-8")
    if verdict == 0:
        log.ok(f"{where}: installed, found on a fresh PATH saying {wanted}, and uninstalled without a trace")
    return verdict


def _installed(where: str, target: Path, wanted: str, timeout: int, step: Callable[..., int]) -> tuple[int, str]:
    """After the install: the one exe in the install directory, the system PATH holding the directory, and a fresh
    shell resolving the command there and saying `wanted` on `--version`. The verdict and the command's name."""
    exes = sorted(p.name for p in target.glob("*.exe")) if target.is_dir() else []
    if len(exes) != 1:
        log.error(f"{where}: the install left {len(exes) or 'no'} exe{'s' if len(exes) != 1 else ''} in {target}"
                  + (f" ({', '.join(exes)})" if exes else "") + f", and {BUILD} installs exactly one")
        return step("installed-file", 1, ", ".join(exes) or "none"), ""
    step("installed-file", 0, exes[0])
    command = exes[0][:-len(".exe")]
    listed = _machine_path(where, "after the install", timeout)
    if listed is None:
        return step("path-entry", 1, "unread"), command
    if not on_path(listed, str(target)):
        log.error(f"{where}: the system PATH does not hold {target} after the install")
        return step("path-entry", 1, "missing"), command
    step("path-entry", 0)
    asked = run(fresh_shell_argv(command), timeout=timeout)
    if not _ran(where, f"`{command} --version` in a fresh shell", asked, timeout):
        return step("version", 1, f"rc {asked.rc}"), command
    first, _, rest = asked.out.strip().partition("\n")
    resolved = first.strip()
    if not resolved or _normal(str(PureWindowsPath(resolved).parent)) != _normal(str(target)):
        log.error(f"{where}: a fresh shell finds {command} at {resolved or '(nowhere)'}, not in {target}: the PATH "
                  f"proves another install")
        return step("version", 1, f"resolved {resolved}"), command
    if wanted not in rest:
        shown = "\n".join(f"  {line}" for line in rest.strip().splitlines()) or "  (it said nothing on stdout)"
        log.error(f"{where}: `{command} --version` does not say {wanted}; stdout was:\n{shown}")
        return step("version", 1, "tag missing"), command
    log.ok(f"{where}: a fresh shell finds {resolved} on PATH, and `{command} --version` says {wanted}")
    return step("version", 0), command


def _uninstalled(where: str, msi: Path, work: Path, target: Path, timeout: int, step: Callable[..., int]) -> int:
    """The uninstall, and nothing left of it: no install directory, no PATH entry. Its verdict."""
    uninstall_log = work / "uninstall.log"
    result = run(uninstall_argv(msi, uninstall_log), timeout=timeout)
    ok, said = _msiexec(where, "msiexec /x", result, timeout)
    if not ok:
        log.error(f"{where}: the uninstall log {uninstall_log} ends:\n{_log_tail(uninstall_log)}\n  {target} may "
                  f"still be installed on this machine (the Windows Installer service goes on with a stopped one)")
        return step("uninstall", 1, "timed out" if result.timed_out else said)
    step("uninstall", 0, said)
    left = sorted(p.name for p in target.iterdir()) if target.is_dir() else []
    if left or target.exists():
        log.error(f"{where}: the uninstall left {target}" + (f" with {', '.join(left)}" if left else ""))
        return step("removed-file", 1, ", ".join(left) or "the directory")
    step("removed-file", 0)
    listed = _machine_path(where, "after the uninstall", timeout)
    if listed is None:
        return step("removed-path-entry", 1, "unread")
    if on_path(listed, str(target)):
        log.error(f"{where}: the system PATH still holds {target} after the uninstall")
        return step("removed-path-entry", 1, "still there")
    log.ok(f"{where}: uninstalled; {target} and its PATH entry are gone")
    return step("removed-path-entry", 0)
