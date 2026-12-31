"""Every file of a shipped artifact, opened as far as it can be, for `test:denylist` (si#1296).

ONE READER FOR EVERY KIND, because it looks at the content and not at the name: an image is a tar of layers, a wheel, a
jar, a `.vsix` or a `.nupkg` is a zip, a `.deb` is an `ar` of tars, and any may lie in another. A zip, a tar, an `ar` and a
gzip, bzip2, xz or lzma stream is opened wherever it stands; everything else is read as bytes. A path inside one is written
`<path>!<path inside>`.

A STREAM, NOT A COPY. `docker save` is read as it comes, a layer at a time and a megabyte of a file at a time. Measured
2026-12-30 with one word on an image that unpacks to 4.4 GB in 220000 files: 22 s and 144 MB of memory. Only a zip is
held whole, on disk above `IN_MEMORY`, since its list of files stands at its end.

READ TO THE END, WHICH PYTHON'S OWN READERS DO NOT PROMISE. `tarfile` stops at a damaged header and at the end mark of the
first of two tars, `bz2` and `lzma` leave out what follows a stream, and `zipfile` reads what the last list names and
nothing beside it. Each ended without an error over content nobody had looked at. So a tar goes on to its last byte
(`_untar`), a stream says what follows it (`_Unpacked`), and the bytes of a zip that belong to no file are looked at too.

LOWER LAYERS COUNT. What a later layer deletes is still shipped, which a look into a running container would not show.

WHAT CANNOT BE OPENED IS SAID, NEVER COUNTED AS CLEAN (`Scan.unread`). A form in `_CLOSED` holds its
content compressed, or in blocks, in a way this Python has no reader for, and its bytes show no word that is in it. So is a broken or
encrypted archive, and one nested deeper than `Limits.depth`. What a format compresses by itself (a PDF, a PNG, a program that
unpacks itself), and an archive inside a program that is no zip, is read as bytes only, and that is said on the page of the manifest rather than found here.

A SMALL FILE CAN UNPACK TO ANY SIZE, so the whole scan has limits (`Limits`), and past one it ends without a count.
"""
from __future__ import annotations

import bz2
import gzip
import io
import lzma
import re
import struct
import subprocess
import tarfile
import tempfile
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
GIGABYTE = 1_000_000_000
#: How much of a zip is held in memory; a larger one lies in a temporary file while it is read.
IN_MEMORY = 1 << 28
#: How long `docker save` may take. An image of 1.7 GB took 31 s.
SAVE_TIMEOUT_S = 1800.0

#: An ISO 9660 image says what it is after its first 32 KB.
_ISO_AT, _ISO = 32769, b"CD001"
_PEEK, _ZIP, _AR = _ISO_AT + len(_ISO), b"PK\x03\x04", b"!<arch>\n"
_XZ, _BZ2 = b"\xfd7zXZ\x00", b"BZh"
_Opens = Callable[[IO[bytes]], IO[bytes]]
_CLOSED = {b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1": "an MSI, or another file of that form", b"MSCF": "a cabinet",
           b"7z\xbc\xaf\x27\x1c": "a 7-Zip file", b"\x28\xb5\x2f\xfd": "a zstd file", b"\xed\xab\xee\xdb": "an RPM package",
           b"Rar!\x1a\x07": "a RAR file", b"\x04\x22\x4d\x18": "an lz4 file", b"\x02\x21\x4c\x18": "an lz4 file",
           b"LZIP": "an lzip file", b"\x89LZO\x00": "an lzop file", b"xar!": "a xar archive, such as a macOS package",
           b"hsqs": "a squashfs image", b"MSWIM\x00": "a Windows image (WIM)", b"070701": "a cpio archive", b"070702": "a cpio archive",
           b"070707": "a cpio archive", b"KDMV": "a virtual disk (VMDK)", b"QFI\xfb": "a virtual disk (QCOW2)",
           b"vhdxfile": "a virtual disk (VHDX)"}
#: A disk image of macOS says it in its last 512 bytes.
_DMG_AT, _DMG = 512, b"koly"
_ZIP_END, _ZIP_LIST, _ZIP64 = b"PK\x05\x06", b"PK\x01\x02", b"PK\x06\x07"
#: What docker writes around an image. It holds the name the image has on this machine, which is not in the image.
_AROUND_AN_IMAGE = frozenset({"manifest.json", "index.json", "oci-layout", "repositories"})
_BROKEN = (tarfile.TarError, zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, NotImplementedError, RuntimeError)


class SaveFailed(Exception):
    """docker did not give the image, or not all of it."""


class PastALimit(Exception):
    """The scan ended early, so it has no count."""


class Limits(NamedTuple):
    """Where a scan gives up. `gigabytes` counts what is unpacked at every level: a file in a zip in a layer is read three
    times. The largest images measured, toolchains of over 100000 files, read 4.5. `depth`: archives in archives, since a zip can hold itself (Go's own test data has
    one). `hits`: matches of all needles, before `allow`; each is kept with the text around it."""

    gigabytes: int = 50
    depth: int = 8
    hits: int = 100_000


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

    def __init__(self, stream: IO[bytes], count: Callable[[int], None] = lambda _: None) -> None:
        self._stream, self._count = stream, count
        self.head = b""
        while len(self.head) < _PEEK and (more := stream.read(_PEEK - len(self.head))):
            self.head += more
        count(len(self.head))
        self._left = self.head

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: "memoryview") -> int:    # type: ignore[override]
        if self._left:
            got, self._left = self._left[:len(buffer)], self._left[len(buffer):]
        else:
            got = self._stream.read(len(buffer))
            self._count(len(got))
        buffer[:len(got)] = got
        return len(got)


class _Unpacked(io.RawIOBase):
    """A bzip2, xz or lzma stream, and every further one behind it. Anything else behind it is an error, where Python's own
    file objects leave it out; zeros are padding."""

    def __init__(self, stream: IO[bytes], make: "Callable[[], bz2.BZ2Decompressor | lzma.LZMADecompressor]", magic: bytes) -> None:
        self._stream, self._make, self._magic = stream, make, magic
        self._one, self._in, self._ended = make(), b"", False

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: "memoryview") -> int:    # type: ignore[override]
        while not self._ended:
            if self._one.eof:
                self._next()
                continue
            if self._one.needs_input and not self._in and not (more := self._stream.read(1 << 16)):
                raise EOFError("the compressed stream ends early")
            given, self._in = self._in or (more if self._one.needs_input else b""), b""
            got = self._one.decompress(given, len(buffer))
            if got:
                buffer[:len(got)] = got
                return len(got)
        return 0

    def _next(self) -> None:
        rest = self._one.unused_data
        while not (rest := rest.lstrip(b"\0")) and (more := self._stream.read(1 << 16)):
            rest = more
        if not rest:
            self._ended = True
            return
        rest += self._stream.read(len(self._magic)) if len(rest) < len(self._magic) else b""
        if not self._magic or not rest.startswith(self._magic):
            raise EOFError("something else follows the compressed stream")
        self._one, self._in = self._make(), rest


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

    def __init__(self, words: Sequence[str], skips: Callable[[str], bool], limits: Limits = Limits()) -> None:
        self.scan, self.limits, self._bytes = Scan(), limits, 0
        self._skips = skips
        self._words = [word.lower() for word in words]
        self._patterns = [(number, *spelt) for number, word in enumerate(words) for spelt in spellings(word)]
        self._margin = 4 * AROUND + 4 * max(map(len, words))

    def file(self, path: Path, name: str) -> None:
        """A file or a directory on disk. The content of one that is an archive is named as it stands in it."""
        if name and path.is_symlink():      # the artifact itself may be a link to what was built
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
        with _untar(saved) as outer:
            for member in outer:
                stream = _content(outer, member)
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
        inside = path + "!" if path else ""
        try:
            peeked = _Peeked(stream, self._unpacked)
            head, whole = peeked.head, io.BufferedReader(peeked)
            if closed := _closed(head):
                self._unopened(shown, closed)
            elif not (head.startswith((_ZIP, _AR)) or _is_tar(head) or _opens(head)):
                self._bytes_of(layer, path, whole, depth, shown)
            elif depth >= self.limits.depth:
                self._too_deep(shown)
            elif head.startswith(_ZIP):
                with _held(whole) as held:
                    if not (ends := _zip_ends(held)) or self._zips(layer, path, held, ends, depth, shown, self._look):
                        raise zipfile.BadZipFile("no end, or a file in front that no list names")
            elif head.startswith(_AR):
                self._ar(layer, inside, whole, depth)
            elif _is_tar(head):
                self._tar(layer, inside, whole, depth)
            elif opens := _opens(head):
                self.scan.opened += 1
                self._look(layer, path, opens(whole), depth + 1, shown)     # one file, which has no name of its own
        except (*_BROKEN, OSError) as exc:
            self.scan.unread.append((shown, f"it does not open to its end ({type(exc).__name__})"))

    def _unopened(self, shown: str, what: str) -> None:
        self.scan.unread.append((shown, f"{what}, whose files cannot be opened here"))

    def _too_deep(self, shown: str) -> None:
        self.scan.unread.append((shown, f"an archive inside {self.limits.depth} others; `limits: {{ depth: ... }}` opens deeper ones"))

    def _unpacked(self, more: int) -> None:
        self._bytes += more
        if self._bytes > self.limits.gigabytes * GIGABYTE:
            raise PastALimit(f"it unpacks to more than {self.limits.gigabytes} GB, each level counted. If it really is that large, raise "
                             f"`limits: {{ gigabytes: ... }}`")

    def _bytes_of(self, layer: str, path: str, stream: IO[bytes], depth: int, shown: str) -> None:
        """A file of no form that is opened. Zips may still stand in it, as in a program that carries one, and only the end of
        each says so. The bytes in front of the first one were read as bytes."""
        before, watch = len(self.scan.hits), _Watch(stream)
        with watch.kept as held:
            self.scan.files += 1
            self._read(layer, path or shown, cast(IO[bytes], watch))
            if watch.tail[-_DMG_AT:].startswith(_DMG):
                self._unopened(shown, "a disk image of macOS")
            if watch.at is None:
                return
            first, ends = _size(held), _zip_ends(held)
            if ends and depth >= self.limits.depth:
                self._too_deep(shown)
            elif ends:
                kept, self.scan.hits[before:] = self.scan.hits[before:], []
                first = self._zips(layer, path, held, ends, depth, shown, self._bytes_of)
                self.scan.hits[before:before] = [hit for hit in kept if hit.start < watch.at + first]
            if any(_heads_a_file(held, at) for at in _marks(held, _ZIP) if at < first):
                self.scan.unread.append((shown, "it holds the beginning of a zip and not its end"))

    def _zips(self, layer: str, path: str, held: IO[bytes], ends: "Sequence[int]", depth: int, shown: str,
              behind: "Callable[[str, str, IO[bytes], int, str], None]") -> int:
        """Every zip in `held`, from the last one on, and with `behind` what follows each. Where the first one begins. In a program
        a zip is one piece of its data and the next piece belongs to no archive, so that one is read as bytes."""
        size = _size(held)
        for end in reversed(ends):
            if end > size:      # it lies in the zip behind it
                continue
            if (rest := _part(held, end, size)) is not None:
                with rest:
                    behind(layer, path, rest, depth + 1, shown)
            size = self._zip(layer, path, cast(IO[bytes], io.BufferedReader(_Window(held, end))), depth, shown)
        return size

    def _zip(self, layer: str, path: str, held: IO[bytes], depth: int, shown: str) -> int:
        inside = path + "!" if path else ""
        for part in _beside_the_files(held):
            with part:
                self._look(layer, path, part, depth + 1, shown)
        with zipfile.ZipFile(held) as archive:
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
            return min((entry.header_offset for entry in archive.infolist()), default=archive.start_dir)

    def _ar(self, layer: str, inside: str, stream: IO[bytes], depth: int) -> None:
        """A `.deb`, and a static library. A long name stands in a member of its own, or in front of the content, so it is read."""
        self.scan.opened += 1
        stream.read(len(_AR))
        while head := stream.read(60):
            if len(head) < 60 or head[58:] != b"`\n" or not head[48:58].strip().isdigit():
                raise EOFError("a damaged header, or something else behind the last file")
            own, size = head[:16].decode("utf-8", "surrogateescape").rstrip(" "), int(head[48:58])
            own = own.removesuffix("/") if own.strip("/") else own      # `/` and `//` are the lists of a library
            name = inside + own
            member = _Part(stream, size)
            if not self._skips(name):
                self._name(layer, own, name)
                self._look(layer, name, cast(IO[bytes], io.BufferedReader(member)), depth + 1, name)
            while member.read(CHUNK):
                pass
            if member.left or size % 2 and stream.read(1) not in (b"\n", b"", b"\0"):
                raise EOFError("a file in it is cut short")

    def _tar(self, layer: str, inside: str, stream: IO[bytes], depth: int) -> None:
        with _untar(stream) as archive:
            self.scan.opened += not (layer and not inside)     # a layer is counted as one
            for entry in archive:
                own = entry.name.removeprefix("./")
                name = inside + own
                if self._skips(name):
                    continue
                self._name(layer, own + (f" -> {entry.linkname}" if entry.linkname else ""), name)
                member = _content(archive, entry)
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
            if len(self.scan.hits) >= self.limits.hits:
                raise PastALimit(f"it holds more than {self.limits.hits} matches. A needle that is found in so many places is seldom the "
                                 f"word that is meant; if it is, raise `limits: {{ hits: ... }}`")
            self.scan.hits.append(Hit(needle, layer, path, what + encoding, base + start, base + end, before + word + after, len(before), len(word)))


class _Part(io.RawIOBase):
    """The next `size` bytes of a stream."""

    def __init__(self, stream: IO[bytes], size: int) -> None:
        self._stream, self.left = stream, size

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: "memoryview") -> int:    # type: ignore[override]
        got = self._stream.read(min(len(buffer), self.left))
        self.left -= len(got)
        buffer[:len(got)] = got
        return len(got)


class _Watch:
    """A stream that keeps what comes from its first zip header on, and its last bytes."""

    def __init__(self, stream: IO[bytes]) -> None:
        self._stream, self._read, self.at, self.tail = stream, 0, cast("int | None", None), b""
        self.kept = _spool()

    def read(self, size: int) -> bytes:
        more = self._stream.read(size)
        if self.at is None:
            edge = self.tail[-(len(_ZIP) - 1):]
            found = (edge + more).find(_ZIP)
            if found >= 0:
                self.at = self._read - len(edge) + found
                self.kept.write((edge + more)[found:])
        else:
            self.kept.write(more)
        self._read += len(more)
        self.tail = (self.tail + more)[-_DMG_AT:]
        return more


def _spool() -> IO[bytes]:
    return cast(IO[bytes], tempfile.SpooledTemporaryFile(max_size=IN_MEMORY))


@contextmanager
def _held(stream: IO[bytes]) -> Iterator[IO[bytes]]:
    with _spool() as held:
        while more := stream.read(CHUNK):
            held.write(more)
        yield held


def _size(held: IO[bytes]) -> int:
    return held.seek(0, io.SEEK_END)


class _Window(io.RawIOBase):
    """The first `size` bytes of a file, for a reader that looks for the end of a zip at the end of what it is given."""

    def __init__(self, held: IO[bytes], size: int) -> None:
        self._held, self._size, self._at = held, size, 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self._at = max(0, offset + {io.SEEK_SET: 0, io.SEEK_CUR: self._at, io.SEEK_END: self._size}[whence])
        return self._at

    def tell(self) -> int:
        return self._at

    def readinto(self, buffer: "memoryview") -> int:    # type: ignore[override]
        self._held.seek(self._at)
        got = self._held.read(max(0, min(len(buffer), self._size - self._at)))
        self._at += len(got)
        buffer[:len(got)] = got
        return len(got)


def _marks(held: IO[bytes], mark: bytes) -> list[int]:
    """Every place `mark` stands at."""
    found, edge, base = [], b"", 0
    held.seek(0)
    while more := held.read(CHUNK):
        text = edge + more
        found += [base + match.start() for match in re.finditer(re.escape(mark), text)]
        edge = text[-(len(mark) - 1):]
        base += len(text) - len(edge)
    return found


def _zip_ends(held: IO[bytes]) -> list[int]:
    """Where each zip in `held` ends, wherever that is. The four letters of the mark stand in every program that reads zips, so
    the list of files it points at has to be there."""
    size, ends = _size(held), []
    for at in _marks(held, _ZIP_END):
        held.seek(at)
        record = held.read(22)
        if len(record) == 22:
            listed, comment = struct.unpack("<L4xH", record[12:])
            held.seek(max(0, at - 20))
            zip64 = held.read(4) == _ZIP64
            held.seek(max(0, at - listed))
            if zip64 or (listed and listed <= at and held.read(4) == _ZIP_LIST):
                ends.append(min(at + 22 + comment, size))
    return ends


def _heads_a_file(held: IO[bytes], at: int) -> bool:
    """Whether the header of a file in a zip stands there, and not only its four letters, which are in every program that
    reads zips: a version and a method there is, no flag that has no meaning, and a name that can be one."""
    held.seek(at)
    head = held.read(30)
    if len(head) < 30:
        return False
    version, system, flags, method, named = struct.unpack("<4xBBHH16xH2x", head)
    name = held.read(min(named, 1024))
    return version <= 63 and system <= 19 and not flags & 0xD780 and (method <= 20 or 93 <= method <= 99) and bool(name) \
        and min(name) >= 0x20


def _part(held: IO[bytes], first: int, last: int) -> "IO[bytes] | None":
    """A copy of these bytes, None where there are none or only a few zeros."""
    held.seek(first)
    if last <= first or (last - first <= _PEEK and not held.read(last - first).strip(b"\0")):
        return None
    held.seek(first)
    own, stream = _spool(), _Part(held, last - first)
    while more := stream.read(CHUNK):
        own.write(more)
    own.seek(0)
    return own


def _beside_the_files(held: IO[bytes]) -> Iterator[IO[bytes]]:
    """What a zip holds between its files and does not list, such as a file its list left out."""
    with zipfile.ZipFile(held) as archive:
        entries, listed = sorted(archive.infolist(), key=lambda entry: entry.header_offset), archive.start_dir
    reached, gaps = entries[0].header_offset if entries else listed, []
    for entry in entries:
        if entry.header_offset > reached:
            gaps.append((reached, entry.header_offset))
        held.seek(entry.header_offset)
        head = held.read(30)
        if len(head) < 30:
            raise zipfile.BadZipFile("a file header is cut short")
        named, extra = struct.unpack("<HH", head[26:30])
        end = entry.header_offset + 30 + named + extra + entry.compress_size
        if entry.flag_bits & 8:      # the sizes stand behind the content, with or without a mark, in 4 or in 8 bytes
            held.seek(end)
            behind = held.read(24)
            marked = 4 * behind.startswith(b"PK\x07\x08")
            wide = behind[marked + 4:marked + 12] == struct.pack("<Q", entry.compress_size) and \
                behind[marked + 12:marked + 20] == struct.pack("<Q", entry.file_size)
            end += marked + (20 if wide else 12)
        reached = max(reached, end)
    if listed > reached:
        gaps.append((reached, listed))
    for first, last in gaps:
        if (part := _part(held, first, last)) is not None:
            yield part


def _closed(head: bytes) -> str:
    """What a form that is not opened is called. The mark of `compress` has two letters, so its third byte has to be one too."""
    if head[:2] == b"\x1f\x9d" and not head[2:3].translate(None, bytes((*range(9, 17), *range(0x89, 0x91)))) and len(head) > 2:
        return "a file of `compress`"
    if head[1:4] == b"\x2a\x4d\x18" and head[0] >> 4 == 5:      # a frame both formats let a reader skip
        return "a zstd or lz4 file"
    return "an ISO image" if head[_ISO_AT:] == _ISO else next((what for magic, what in _CLOSED.items() if head.startswith(magic)), "")


def _is_tar(head: bytes) -> bool:
    """By the mark at its place, or as the oldest form, which has none, by a first header whose checksum is right."""
    if head[257:262] == b"ustar":
        return True
    if len(head) < 512 or not head[0] or not head[148:154].strip(b" \0").isdigit():
        return False
    try:
        return bool(tarfile.TarInfo.frombuf(head[:512], "utf-8", "surrogateescape").name)
    except tarfile.TarError:
        return False


class _Last:
    """A stream that knows its last bytes."""

    def __init__(self, stream: IO[bytes]) -> None:
        self._stream, self.length, self.bytes = stream, 0, b""

    def read(self, size: int) -> bytes:
        more = self._stream.read(size)
        self.length, self.bytes = self.length + len(more), (self.bytes + more)[-tarfile.BLOCKSIZE:]
        return more


def _untar(stream: IO[bytes]) -> tarfile.TarFile:
    """With `ignore_zeros` tarfile goes past an end mark to the tar behind it, and past a damaged header without a word, so
    that one is made an error here. A last block that is short is padding when it holds zeros."""
    last = _Last(stream)

    class Strict(tarfile.TarInfo):
        @classmethod
        def fromtarfile(cls, archive: tarfile.TarFile) -> "Strict":
            try:
                return super().fromtarfile(archive)
            except tarfile.TruncatedHeaderError as short:    # type: ignore[attr-defined]
                if not last.bytes[-(last.length % tarfile.BLOCKSIZE):].strip(b"\0"):
                    raise tarfile.EOFHeaderError("padding") from None     # type: ignore[attr-defined]
                raise tarfile.ReadError("it ends in a header") from short
            except tarfile.InvalidHeaderError as damaged:    # type: ignore[attr-defined]
                raise tarfile.ReadError("a damaged header, or something else behind the last file") from damaged
    return tarfile.open(fileobj=cast(IO[bytes], last), mode="r|", tarinfo=Strict, ignore_zeros=True)


def _content(archive: tarfile.TarFile, entry: tarfile.TarInfo) -> "IO[bytes] | None":
    """An entry of a type nobody knows has content too, which `isfile` denies."""
    return None if entry.issym() or entry.islnk() or entry.isdir() or entry.isdev() else archive.extractfile(entry)


def _is_lzma(head: bytes) -> bool:
    """A `.lzma` file has no mark: the usual settings, a dictionary of a size its writers use, and a length that is not known or
    below 256 GB."""
    if len(head) < 14 or head[0] != 0x5D or head[13]:
        return False
    window, length = struct.unpack("<LQ", head[1:13])
    return window in _WINDOWS and (length == (1 << 64) - 1 or length < 1 << 38)


_WINDOWS = frozenset(size for bit in range(12, 31) for size in (1 << bit, (1 << bit) + (1 << (bit - 1)))) | {0xFFFFFFFF}


def _opens(head: bytes) -> "_Opens | None":
    if head.startswith(b"\x1f\x8b\x08"):
        return lambda f: cast(IO[bytes], gzip.GzipFile(fileobj=f))
    if head.startswith(_BZ2) and head[4:10] in (b"1AY&SY", b"\x17\x72\x45\x38\x50\x90"):
        return lambda f: _reader(f, bz2.BZ2Decompressor, _BZ2)
    if head.startswith(_XZ):
        return lambda f: _reader(f, lambda: lzma.LZMADecompressor(lzma.FORMAT_XZ), _XZ)
    return (lambda f: _reader(f, lambda: lzma.LZMADecompressor(lzma.FORMAT_ALONE), b"")) if _is_lzma(head) else None


def _reader(stream: IO[bytes], make: "Callable[[], bz2.BZ2Decompressor | lzma.LZMADecompressor]", magic: bytes) -> IO[bytes]:
    return cast(IO[bytes], io.BufferedReader(_Unpacked(stream, make, magic)))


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
