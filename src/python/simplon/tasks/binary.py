"""The `binary` kind's reader (si#447): an entry's `path:` and `platform:`, the host's platform, and the platform a
file's header names. `build:compile` (`hostnative.build`, si#1233) writes the entry; `test:suite` reads it.

WHY ONE TASK AND NOT ONE PER LANGUAGE. The catalogue decides the ports and the toolchain decides how (Marco,
si#447, 2026-10-15): the port is the same shape for Java, C++ and .NET - source in, a `binary` out - and what
differs is the command line, which `hostnative` holds one line per toolchain for.

ON THE HOST, FOR THE HOST. A native compiler builds for the platform it runs on - GraalVM's native-image does
not cross-compile - and on macOS and Windows there is no docker to run it in. So the entry's `platform:` must be
the platform of the machine the command runs on: a binary declared `darwin/arm64` and compiled on linux/amd64
would be a Linux binary under a macOS name. The header is the judge, not the name: `file_platform` reads the ELF,
Mach-O or PE header.
"""
from __future__ import annotations

import platform as host
import struct
from collections.abc import Mapping
from pathlib import Path

from simplon.kernel import log
from simplon.manifest import artifactsection, context
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema

#: The manifest section this command reads, and its coordinate.
SECTION = "artifacts"
COORDINATE = "build:compile"

#: The kind this command writes; its keys and what `build:compile` needs are the generated schema's.
ENTRY = artifactschema.BinaryEntry

#: The operating systems a binary's `platform:` names, as `<os>/<arch>` (the form `kind: file` entries
#: already use, `linux/amd64`), and the executable format each one's binaries have.
SYSTEMS = {"linux": "ELF", "darwin": "Mach-O", "windows": "PE"}

#: The architectures, and their numbers in each format's header.
ARCHES = ("amd64", "arm64")
_ELF_MACHINES = {0x3E: "amd64", 0xB7: "arm64"}
_MACHO_CPUS = {0x01000007: "amd64", 0x0100000C: "arm64"}
_PE_MACHINES = {0x8664: "amd64", 0xAA64: "arm64"}

#: What `platform.system()` and `platform.machine()` answer, in the `<os>/<arch>` words.
_HOST_SYSTEMS = {"linux": "linux", "darwin": "darwin", "windows": "windows"}
_HOST_MACHINES = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}


def declared(document: Mapping[str, object], name: str, coordinate: str = COORDINATE,
             param: str = "name") -> tuple[artifactschema.BinaryEntry, str]:
    """The binary entry `name` and its `path`, validated - everything that can be judged on the manifest,
    with nothing running - for `coordinate`, whose port binds the parameter `param` (`build:compile`'s
    output, `test:suite`'s input). Handed the DOCUMENT, so the refusal census walks it (si#928)."""
    if not name:
        raise ValueError(f"which binary? bind one with `produces: {{ binary: ... }}` from the `{SECTION}:` "
                         f"section, or pass --name")
    ctx = context.current()
    section = document.get(SECTION)
    section = section if isinstance(section, Mapping) else {}
    source = ctx.manifest_path.name
    if name not in section:
        raise ValueError(f"{source}: no artifact '{name}' in the `{SECTION}:` section; declared are: "
                         f"{', '.join(sorted(str(k) for k in section)) or '(none)'}")
    entry = artifactsection.entry(section, name, ENTRY, source, coordinate, param=param)
    where = f"{source}: '{SECTION}.{name}'"
    # `or ""` is for the type checker: `build:compile` NEEDS `path` and `platform`, and `entry` refused otherwise.
    path = validate_relative_dir(entry.path or "", f"{where}: 'path'",
                                 "give the path under the product root the toolchain writes the binary to, "
                                 "e.g. 'cli/build/native/nativeCompile/tool'", inside="the product root")
    system, _, arch = (entry.platform or "").partition("/")
    if system not in SYSTEMS or arch not in ARCHES:
        raise ValueError(f"{where}: 'platform' is {entry.platform!r}, and {coordinate} checks the binary "
                         f"against the platform it declares: it reads `<os>/<arch>` with the os one of "
                         f"{', '.join(SYSTEMS)} and the arch one of {', '.join(ARCHES)}, so it could not check "
                         f"this one - name the platform the binary is built for in that form")
    return entry, path


def host_platform(system: str | None = None, machine: str | None = None) -> str | None:
    """This host as `<os>/<arch>` (`linux/amd64`, `darwin/arm64`, `windows/amd64`), or None for a host no
    binary can be declared for. THE ONE MAPPING from what `platform.system()` / `platform.machine()` answer to
    the `<os>/<arch>` words a `binary` (and a `file`) declares: every kernel module that names the host's
    platform asks here rather than keeping a table of its own. Case is ignored (Windows answers `AMD64`),
    `aarch64` and `arm64` are both arm64, and an unknown system or machine is None, never a guessed name."""
    said_system = (system if system is not None else host.system()).lower()
    said_machine = (machine if machine is not None else host.machine()).lower()
    os_name, arch = _HOST_SYSTEMS.get(said_system), _HOST_MACHINES.get(said_machine)
    return f"{os_name}/{arch}" if os_name and arch else None


def for_this_host(name: str, coordinate: str, param: str) -> tuple[Path, str] | None:
    """The absolute path and platform of the binary `name`, bound to `coordinate`'s input port through `param`,
    when it can run on this host: declared for this host's platform, present at its `path:`, and an executable
    for that platform by its header. None, said, otherwise - a suite run against a missing binary or another
    platform's would report on something it did not run. The entry is read by `declared`; what is judged here
    is the host and the file on disk, not the manifest."""
    entry, path = declared(context.current().manifest_data(), name, coordinate, param)
    return _runs_here(name, entry, path, coordinate)


def _runs_here(name: str, entry: artifactschema.BinaryEntry, path: str, coordinate: str) -> tuple[Path, str] | None:
    """`for_this_host` after the entry was read."""
    platform = entry.platform or ""
    where = f"{coordinate}: binary '{name}'"
    here = host_platform()
    if here != platform:
        log.error(f"{where} is declared for {platform} and this host is "
                  f"{here or f'{host.system()}/{host.machine()}'}; run this command on a {platform} host, or bind "
                  f"the binary built for this one")
        return None
    out = context.current().root / path
    if not out.is_file():
        log.error(f"{where} is not at {path}: run the command that compiles it first")
        return None
    found = file_platform(out)
    if found != platform:
        log.error(f"{where}: {path} is {found}, and the entry declares {platform}")
        return None
    return out, platform


def file_platform(path: Path) -> str:
    """The platform `path` is an executable for, as `<os>/<arch>`, read off its header; otherwise a phrase
    saying what it is instead, which matches no platform."""
    with path.open("rb") as handle:
        head = handle.read(4096)
    if head[:4] == b"\x7fELF" and len(head) >= 20:
        order = "<" if head[5] == 1 else ">"
        (machine,) = struct.unpack_from(order + "H", head, 18)
        arch = _ELF_MACHINES.get(machine)
        return f"linux/{arch}" if arch else f"an ELF file for machine {machine:#x}"
    if head[:4] in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf") and len(head) >= 8:
        order = "<" if head[0] == 0xCF else ">"
        (cpu,) = struct.unpack_from(order + "I", head, 4)
        arch = _MACHO_CPUS.get(cpu)
        return f"darwin/{arch}" if arch else f"a 64-bit Mach-O file for cpu {cpu:#x}"
    if head[:2] == b"MZ" and len(head) >= 0x40:
        (offset,) = struct.unpack_from("<I", head, 0x3C)
        if offset + 6 <= len(head) and head[offset:offset + 4] == b"PE\0\0":
            (machine,) = struct.unpack_from("<H", head, offset + 4)
            arch = _PE_MACHINES.get(machine)
            return f"windows/{arch}" if arch else f"a PE file for machine {machine:#x}"
        return "an MZ file with no PE header within its first 4096 bytes"
    return "no executable this command reads (neither ELF, 64-bit Mach-O nor PE)"
