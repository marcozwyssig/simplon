"""A directory packed as a REPRODUCIBLE tar.gz: the same tree gives the same bytes, so the same sha256 (si#1195).

`release:github-attach` attaches a built site or any directory as one archive, and its evidence is
`test:directory`'s record, which names the archive's digest. The test packs the tree in one job and the attach
packs it again in another, after the tree crossed the hand-off; the attach holds its digest against the record's.
That comparison means something only when packing is a function of the tree alone, so everything the file system
or the clock would add is fixed here:

- ORDER: members sorted by their path relative to the directory, `/`-separated, and stored with no `./` prefix
  and no top directory, so the archive unpacks into wherever the reader chose.
- TIME: every member's mtime is `MTIME` (1980-01-01, the earliest a zip can carry and the wheel convention), and
  the gzip header carries mtime 0 and no file name.
- OWNER: uid and gid 0, with empty user and group names.
- MODE: a directory 0755, a file 0755 when its owner may execute it and 0644 otherwise; a symlink is stored as the
  link it is, never followed. Anything else (a socket, a fifo, a device) is refused by name: dropping it would be
  an archive that silently holds less than the tree.
- FORMAT: POSIX pax, gzip at level 9.

LIMIT, recorded rather than hidden: the gzip stream is zlib's, so two different zlib builds may compress the same
tar to different bytes. The tar itself is fixed by this module alone. The test and the attach run in the kernel's
own image, one zlib, so the comparison holds; a digest computed elsewhere is not promised to match.
"""
from __future__ import annotations

import gzip
import hashlib
import os
import stat
import tarfile
from pathlib import Path

#: 1980-01-01T00:00:00Z.
MTIME = 315532800
_CHUNK = 1 << 20


class NotPackable(Exception):
    """The directory holds something a reproducible archive cannot carry, or is not a directory."""


def members(directory: Path) -> list[Path]:
    """Every path under `directory`, excluding itself, in archive order. Symlinks are listed, never followed."""
    found: list[Path] = []
    for top, dirs, files in os.walk(directory, followlinks=False):
        base = Path(top)
        found += [base / name for name in dirs + files]
    return sorted(found, key=lambda path: path.relative_to(directory).as_posix())


def _info(path: Path, name: str) -> tarfile.TarInfo:
    seen = path.lstat()
    info = tarfile.TarInfo(name)
    info.mtime, info.uid, info.gid, info.uname, info.gname = MTIME, 0, 0, "", ""
    if stat.S_ISLNK(seen.st_mode):
        info.type, info.linkname, info.mode = tarfile.SYMTYPE, os.readlink(path), 0o777
    elif stat.S_ISDIR(seen.st_mode):
        info.type, info.mode = tarfile.DIRTYPE, 0o755
    elif stat.S_ISREG(seen.st_mode):
        info.type, info.size = tarfile.REGTYPE, seen.st_size
        info.mode = 0o755 if seen.st_mode & stat.S_IXUSR else 0o644
    else:
        raise NotPackable(f"{name} is neither a file, a directory nor a symlink, and an archive of the tree "
                          f"would silently leave it out")
    return info


def pack(directory: Path, target: Path) -> str:
    """Write `directory` to `target` as a reproducible tar.gz and return the archive's sha256 (hex)."""
    if not directory.is_dir():
        raise NotPackable(f"{directory} is not a directory")
    if target.resolve().is_relative_to(directory.resolve()):
        # the archive would be written into the tree it is packed from, and pack its own half-written self
        raise NotPackable(f"the archive {target} would be written inside {directory}, the directory it packs: "
                          f"declare the directory's `path:` outside the output root, e.g. build/site, not build")
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as zipped:
            with tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as archive:
                for path in members(directory):
                    info = _info(path, path.relative_to(directory).as_posix())
                    if info.isreg():
                        with open(path, "rb") as content:
                            archive.addfile(info, content)
                    else:
                        archive.addfile(info)
    digest = hashlib.sha256()
    with open(target, "rb") as written:
        while chunk := written.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()
