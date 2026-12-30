"""Every file of a shipped artifact, opened as far as it can be, for `test:denylist` (si#1296).

ONE READER FOR EVERY KIND, because it looks at the content and not at the name: an image is a tar of layers, a wheel, a
jar, a `.vsix` or a `.nupkg` is a zip, and either may lie in the other. A zip, a tar and a gzip, bzip2 or xz stream is
opened wherever it stands; everything else is read as bytes. A path inside one is written `<path>!<path inside>`.

A STREAM, NOT A COPY. `docker save` is read as it comes, a layer at a time and a megabyte of a file at a time. Measured
2026-12-30 on an image of 1.7 GB: 31 s and 190 MB of memory, where reading whole layers took 61 s and 2.5 GB. Only a zip is
held whole, since its list of files stands at its end.

LOWER LAYERS COUNT. What a later layer deletes is still shipped, which a look into a running container would not show.

WHAT CANNOT BE OPENED IS SAID, NEVER COUNTED AS CLEAN (`Unread`). An MSI, a cabinet, a 7-Zip or a zstd file holds its
content compressed in a form this Python has no reader for, and its bytes show no word that is in it. So is a broken or
encrypted archive, and one nested deeper than `DEEPEST`. What a format compresses by itself (a PDF, a PNG, a self-extracting
program) is read as bytes only, and that is said on the page of the manifest rather than found here.
"""
from __future__ import annotations

import bz2
import gzip
import io
import lzma
import re
import subprocess
import tarfile
import threading
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, NamedTuple, cast

#: How much of a file is looked at in one go, and how many characters around a match an `allow` pattern gets to see.
CHUNK, AROUND = 1 << 20, 200
#: Archives in archives. A zip can hold itself (Go's own test data has one), and opening it would never end.
DEEPEST = 8
#: How long `docker save` may take. An image of 1.7 GB took 31 s.
SAVE_TIMEOUT_S = 1800.0

_PEEK, _ZIP = 512, b"PK\x03\x04"
_Opens = Callable[[IO[bytes]], IO[bytes]]
_PACKED: dict[bytes, _Opens] = {
    b"\x1f\x8b": lambda f: cast(IO[bytes], gzip.GzipFile(fileobj=f)), b"BZh": lambda f: bz2.BZ2File(f), b"\xfd7zXZ\x00": lambda f: lzma.LZMAFile(f)}
_CLOSED = {b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1": "an MSI, or another file of that form", b"MSCF": "a cabinet",
           b"7z\xbc\xaf\x27\x1c": "a 7-Zip file", b"\x28\xb5\x2f\xfd": "a zstd file"}
#: What docker writes around an image. It holds the name the image has on this machine, which is not in the image.
_AROUND_AN_IMAGE = frozenset({"manifest.json", "index.json", "oci-layout", "repositories"})
_BROKEN = (tarfile.TarError, zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, NotImplementedError, RuntimeError)


class SaveFailed(Exception):
    """docker did not give the image, or not all of it."""


class Hit(NamedTuple):
    """One match, with the text around it for the needle's `allow`."""

    needle: int      # its place in the list
    layer: str       # of an image, "" elsewhere
    path: str
    form: str        # its name or its content, and the encoding; places compare within one
    start: int
    end: int
    text: str
    at: int          # where in `text` it begins
    length: int      # and how long it is there


@dataclass
class Scan:
    files: int = 0
    opened: int = 0
    layers: set[str] = field(default_factory=set)
    hits: list[Hit] = field(default_factory=list)
    unread: list[tuple[str, str]] = field(default_factory=list)    # (path, why)


class _Peeked(io.RawIOBase):
    """A stream whose first bytes were looked at, from the start again."""

    def __init__(self, stream: IO[bytes]) -> None:
        self._stream = stream
        self.head = b""
        while len(self.head) < _PEEK and (more := stream.read(_PEEK - len(self.head))):
            self.head += more
        self._left = self.head

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: "memoryview") -> int:    # type: ignore[override]
        got, self._left = (self._left[:len(buffer)], self._left[len(buffer):]) if self._left else (self._stream.read(len(buffer)), b"")
        buffer[:len(got)] = got
        return len(got)


def spellings(word: str) -> list[tuple[str, re.Pattern[bytes]]]:
    """(encoding, pattern) of `word` as it stands in a file: in UTF-8, and in UTF-16 of either byte order. The patterns are
    for bytes whose ASCII letters were made small, which finds a word several times faster than one in either case."""
    def pattern(encoding: str) -> re.Pattern[bytes]:
        return re.compile(b"".join(b"(?:" + b"|".join(re.escape(each) for each in sorted({
            form.encode(encoding).lower() for form in (char, char.lower(), char.upper())})) + b")" for char in word))
    if not word.isascii():
        return [(encoding, pattern(encoding)) for encoding in ("utf-8", "utf-16-le", "utf-16-be")]
    # Of an ASCII word both orders read alike from its first letter to its last, so one pattern finds either once.
    small = word.lower().encode()
    return [("utf-8", re.compile(re.escape(small)))] + ([("utf-16-le", re.compile(re.escape(b"\x00".join(
        small[at:at + 1] for at in range(len(small))))))] if len(word) > 1 else [])


class Scanner:
    """Looks for `words` in what it is given. `skips` says of a path whether the manifest leaves it out."""

    def __init__(self, words: Sequence[str], skips: Callable[[str], bool]) -> None:
        self.scan = Scan()
        self._skips = skips
        self._words = [word.lower() for word in words]
        self._patterns = [(number, *spelt) for number, word in enumerate(words) for spelt in spellings(word)]
        self._margin = 4 * AROUND + 4 * max(map(len, words))

    def file(self, path: Path, name: str) -> None:
        """A file or a directory on disk. The content of one that is an archive is named as it stands in it."""
        if path.is_symlink():
            self._name("", f"{name} -> {path.readlink()}", name)
        elif path.is_dir():
            for one in sorted(path.iterdir()):
                self.file(one, f"{name}/{one.name}" if name else one.name)
        elif not self._skips(name or path.name):
            self._name("", name or path.name, name or path.name)
            with path.open("rb") as stream:
                self._look("", name, stream, 0, name or path.name)

    def image(self, saved: IO[bytes]) -> None:
        """What `docker save` writes: a tar of the layers, each a tar, and of the image's settings."""
        with tarfile.open(fileobj=saved, mode="r|") as outer:
            for member in outer:
                stream = outer.extractfile(member) if member.isfile() else None
                if stream is None or member.name in _AROUND_AN_IMAGE:
                    continue
                peeked = _Peeked(stream)
                digest = next(part for part in reversed(member.name.split("/")) if part not in ("layer.tar", "json"))[:12]
                if _is_tar(peeked.head) or _opens(peeked.head):
                    self.scan.layers.add(digest)
                    self._look(digest, "", io.BufferedReader(peeked), 0, member.name)
                else:
                    self._look("", "the settings of the image", io.BufferedReader(peeked), 0, member.name)

    def _look(self, layer: str, path: str, stream: IO[bytes], depth: int, shown: str) -> None:
        """One file's content. `path` is "" for the artifact itself, whose files are named without it."""
        peeked = _Peeked(stream)
        head, whole = peeked.head, io.BufferedReader(peeked)
        inside = path + "!" if path else ""
        try:
            closed = next((what for magic, what in _CLOSED.items() if head.startswith(magic)), "")
            if closed:
                self.scan.unread.append((shown, f"{closed}, which is compressed in a form that cannot be opened here"))
            elif not (head.startswith(_ZIP) or _is_tar(head) or _opens(head)):
                self.scan.files += 1
                self._read(layer, path or shown, whole)
            elif depth == DEEPEST:
                self.scan.unread.append((shown, f"an archive inside {DEEPEST} others"))
            elif head.startswith(_ZIP):
                self._zip(layer, inside, whole, depth)
            elif _is_tar(head):
                self._tar(layer, inside, whole, depth)
            elif opens := _opens(head):
                self.scan.opened += 1
                self._look(layer, path, opens(whole), depth + 1, shown)     # one file, which has no name of its own
        except (*_BROKEN, OSError) as exc:
            self.scan.unread.append((shown, f"it does not open to its end ({type(exc).__name__})"))

    def _zip(self, layer: str, inside: str, stream: IO[bytes], depth: int) -> None:
        with zipfile.ZipFile(io.BytesIO(stream.read())) as archive:
            self.scan.opened += 1
            for entry in archive.infolist():
                own = entry.filename.rstrip("/")
                name = inside + own
                if self._skips(name):
                    continue
                self._name(layer, own, name)
                if not entry.is_dir():
                    with archive.open(entry) as member:
                        self._look(layer, name, member, depth + 1, name)

    def _tar(self, layer: str, inside: str, stream: IO[bytes], depth: int) -> None:
        with tarfile.open(fileobj=stream, mode="r|") as archive:
            self.scan.opened += not (layer and not inside)     # a layer is counted as one
            for entry in archive:
                own = entry.name.removeprefix("./")
                name = inside + own
                if self._skips(name):
                    continue
                self._name(layer, own + (f" -> {entry.linkname}" if entry.linkname else ""), name)
                member = archive.extractfile(entry) if entry.isfile() else None
                if member is not None:
                    self._look(layer, name, member, depth + 1, name)

    def _name(self, layer: str, text: str, path: str) -> None:
        self._read(layer, path, io.BytesIO(text.encode("utf-8", "surrogateescape")), "name ")

    def _read(self, layer: str, path: str, stream: IO[bytes], what: str = "") -> None:
        """Every match in one stream, also one that a chunk's end divides: a match is taken when `_margin` bytes follow it
        or the stream has ended, and twice as many are kept in front of the next chunk."""
        held, base, done = b"", 0, [0] * len(self._patterns)      # `base` is where `held` begins in the stream
        while True:
            more = stream.read(CHUNK)
            held += more
            small, limit = held.lower(), len(held) - self._margin if more else len(held)
            for number, (needle, encoding, pattern) in enumerate(self._patterns):
                match = pattern.search(small, max(0, done[number] - base))
                while match and match.start() < limit:
                    self._hit(needle, encoding, layer, path, what, held, base, match.start(), match.end())
                    # One byte on: which of two that share letters counts is for `counted` to say.
                    match = pattern.search(small, match.start() + 1)
                done[number] = max(done[number], base + limit)
            if not more:
                return
            cut = max(0, len(held) - 2 * self._margin)
            held, base = held[cut:], base + cut

    def _hit(self, needle: int, encoding: str, layer: str, path: str, what: str, held: bytes, base: int, start: int, end: int) -> None:
        around, step = (AROUND, 1) if encoding == "utf-8" else (2 * AROUND, 2)
        first = max(start - around, start % step)      # of UTF-16 whole letters, counted from the match
        half = (end - start) % step       # an ASCII word's pattern ends at its last letter, before the byte that is 0
        word = (held[start:end] + b"\x00" * half).decode(encoding, "replace")
        if word.lower() == self._words[needle]:
            before = held[first:start].decode(encoding, "replace")
            after = held[end + half:end + half + around].decode(encoding, "replace")
            self.scan.hits.append(Hit(needle, layer, path, what + encoding, base + start, base + end, before + word + after, len(before), len(word)))


def _is_tar(head: bytes) -> bool:
    return head[257:262] == b"ustar"


def _opens(head: bytes) -> "_Opens | None":
    return next((opens for magic, opens in _PACKED.items() if head.startswith(magic)), None)


@contextmanager
def saved(reference: str) -> Iterator[IO[bytes]]:
    """What `docker save` writes for `reference`. An answer that ends early is an error and never a shorter image."""
    with subprocess.Popen(["docker", "save", reference], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        late = threading.Event()

        def stop() -> None:
            late.set()
            proc.kill()
        limit = threading.Timer(SAVE_TIMEOUT_S, stop)
        limit.start()
        try:
            assert proc.stdout is not None and proc.stderr is not None
            broken: Exception | None = None
            try:
                yield proc.stdout
                while proc.stdout.read(CHUNK):      # the padding after the last file
                    pass
            except (*_BROKEN, OSError) as exc:
                broken = exc        # the end of a stream that broke off; docker's own words say why
            if broken is not None:
                proc.stdout.close()
            said = proc.stderr.read().decode("utf-8", "replace").strip()
            code = proc.wait()
        except BaseException:
            proc.kill()
            raise
        finally:
            limit.cancel()
    if late.is_set():
        raise SaveFailed(f"`docker save` did not finish within {SAVE_TIMEOUT_S:g} s")
    if broken is not None or code:
        raise SaveFailed(f"`docker save` broke off (rc {code}): {said or broken}")


def counted(hits: Iterable[Hit]) -> Iterator[Hit]:
    """The matches without overlap: of two in one place that share letters the first."""
    ends: dict[tuple[int, str, str, str], int] = {}
    for hit in hits:
        where = (hit.needle, hit.layer, hit.path, hit.form)
        if hit.start >= ends.get(where, 0):
            ends[where] = hit.end
            yield hit
