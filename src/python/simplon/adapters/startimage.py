"""An image that starts products, run over a person's answers (si#1461).

It carries `CHOICES` and a firn project at `BOOT`, two places that name no library. simplon puts the answers into a copy of
the project, runs `firn gen` there and takes the new product as a tar from stdout: built like `modelstart`, so nothing is
mounted, no path is translated and no file needs a user id. The container has no network, no privileges and an
empty folder, so a file the person already has cannot be kept in silence: who asked looks at the person's folder.

WHAT COMES OUT IS CHECKED BEFORE IT IS WRITTEN (`checked`). It does not make the product harmless: its delivery model
names commands that run on this machine. It holds that what is written is text, lies in the product's folder, is the same on
every file system, and is none of the files simplon writes itself.

Both texts and the tar cross in base64, because `run` hands on text and turns a line break into the machine's own.
"""
from __future__ import annotations

import base64
import binascii
import io
import re
import shutil
import sys
import tarfile
import unicodedata
from collections.abc import Mapping
from typing import NoReturn

from simplon.adapters import docker, hostpath
from simplon.kernel import limits
from simplon.kernel.run import Result, run
from simplon.manifest import modelfiles
from simplon.manifest.startchoices import StartRefused, printable, unshown
from simplon.model import layouttemplate

CHOICES = "/opt/start/choices.json"
BOOT = "/opt/start/boot"

#: The most `choices.json` may hold.
MOST_CHOICES = 64 * 1024
#: The most a new product may hold: files, and bytes in all of them together.
MOST_FILES, MOST_BYTES = 2000, 20 * 1024 * 1024
#: The tar has a head for each file and each folder on top.
_MOST_TAR = MOST_BYTES + 4 * MOST_FILES * tarfile.BLOCKSIZE

#: Codes of the scripts below. firn's own code arrives as `_FIRN + code`, apart from docker's 125 to 127.
_TOO_MUCH, _NO_START, _NOT_UNPACKED, _NO_PRODUCT, _FIRN = 96, 97, 98, 99, 100
_ASK = f"[ -f {CHOICES} ] && [ -f {BOOT}/firn.toml ] || exit {_NO_START}; head -c {MOST_CHOICES + 1} {CHOICES} | base64"
_START = (f"cp -r {BOOT} /tmp/w && mkdir /tmp/w/model && cd /tmp/w && base64 -d | tar x -C model || exit {_NOT_UNPACKED}; "
          f"/firn gen >&2 || exit $(({_FIRN} + $?)); "
          f"tar c -C product . > /tmp/product.tar || exit {_NO_PRODUCT}; "
          f"[ $(wc -c < /tmp/product.tar) -le {_MOST_TAR} ] || exit {_TOO_MUCH}; base64 /tmp/product.tar")

#: Where simplon writes itself: the workflows, the completion, Claude Code's settings.
_OWN_FOLDERS = (".claude/", ".github/workflows/", "deploy/completions/")


#: What Windows cannot hold, takes for a device, or reads as another name: `git~1` is `.git` there.
_NOT_ON_WINDOWS = re.compile(r"""[<>"|?*]|[. ]$|^(con|prn|aux|nul|com[0-9]|lpt[0-9]|conin\$|conout\$)\s*(\.|$)|^git~[0-9]+$""", re.IGNORECASE)


def get_ready(image: str) -> None:
    """docker answers, and `image` is on this machine or can be loaded. Asked first, so that nobody answers questions in vain."""
    if shutil.which("docker") is None:
        raise StartRefused("docker is missing, and a product is made in a container. " + (
            "This simplon runs in one itself, which cannot start another: --start needs Python 3.11 or newer on this machine" if hostpath.in_a_container()
            else "Install docker, or Colima on macOS"))
    answer = run(["docker", "version"], timeout=limits.FIRN_START, terminal=False)
    if not answer.ok:
        raise StartRefused(f"docker does not answer, and a product is made in a container. docker says: {answer.err.strip()}")
    if run(["docker", "image", "inspect", image], timeout=limits.FIRN_START, terminal=False).ok:
        return
    print(f"simplon: loading {image}", file=sys.stderr, flush=True)
    pulled = run(["docker", "pull", "--quiet", image], timeout=limits.DOCKER_PULL, terminal=False)
    if not pulled.ok:
        said = pulled.err.strip()
        raise StartRefused(docker.missing_helper(image) or docker.refused_pull(said, image)
                           or f"{image} is not on this machine and could not be loaded. docker says: {said}")


def choices(image: str) -> str:
    """The text of the image's `CHOICES`."""
    result = _run(image, _ASK)
    # 127 is docker's for an image without a shell.
    if result.rc in (_NO_START, 127):
        raise StartRefused(f"{image} cannot start a product: it has no {CHOICES} and {BOOT}/firn.toml. Take a newer version of it")
    if not result.ok:
        _ended(image, result)
    data = _decoded(image, result)
    if len(data) > MOST_CHOICES:
        raise StartRefused(f"the choices of {image} are longer than {MOST_CHOICES // 1024} KB")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as broken:
        raise StartRefused(f"the choices of {image} are not UTF-8 ({broken})") from None


def product(image: str, answers: str, name: str) -> dict[str, bytes]:
    """The files of the new product `name` by their path, made from the text of `answers.firn`. firn's words about answers
    it refuses reach the person as they are."""
    packed, data = io.BytesIO(), answers.encode("utf-8")
    with tarfile.open(fileobj=packed, mode="w") as tar:
        entry = tarfile.TarInfo("answers.firn")
        entry.size = len(data)
        tar.addfile(entry, io.BytesIO(data))
    result = _run(image, _START, base64.b64encode(packed.getvalue()).decode("ascii"))
    said = printable(result.err.strip())
    if result.rc == _FIRN + 1:
        raise StartRefused(f"{image} does not take these answers:\n{said}")
    if result.rc == _TOO_MUCH:
        raise StartRefused(f"what {image} made is larger than {MOST_BYTES // 1024 ** 2} MB")
    if result.rc == _NOT_UNPACKED:
        raise StartRefused(f"{image} is not usable: its {BOOT} could not be copied, or the answers not be laid into it:\n{said}")
    if result.rc == _NO_PRODUCT:
        raise StartRefused(f"{image} is not usable: firn ended well and there is no folder `product`, which its {BOOT}/firn.toml has to name:\n{said}")
    if not result.ok:
        _ended(image, result)
    if "warning[" in said:
        print(f"simplon: {image} takes these answers and says:\n{said}", file=sys.stderr)
    return checked(_decoded(image, result), name)


def _decoded(image: str, result: Result) -> bytes:
    try:
        return base64.b64decode("".join(result.out.split()), validate=True)
    except (binascii.Error, ValueError) as broken:
        raise StartRefused(f"what {image} gave back is no base64 ({broken})") from None


def _ended(image: str, result: Result) -> NoReturn:
    if result.timed_out:
        raise StartRefused(f"{image} gave no answer after {limits.FIRN_START:g} s and was stopped")
    what = f"firn ended with exit code {result.rc - _FIRN}" if _FIRN < result.rc < 125 else f"the container ended with exit code {result.rc}"
    raise StartRefused(f"{what} ({image}):\n{printable(result.err.strip())}")


def _run(image: str, script: str, stdin: str = "") -> Result:
    name, flags = docker.lifecycle("init")
    argv = ["docker", "run", "--rm", "-i", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL", "--tmpfs", "/tmp",
            *flags, "--entrypoint", "/bin/sh", image, "-c", script]
    with docker.stopped_on_interrupt(name):
        result = run(argv, input_text=stdin, timeout=limits.FIRN_START, terminal=False)
    if result.timed_out:
        docker.remove(name)               # the limit ended the client; the container is stopped by its name
    return result


# --- what came out --------------------------------------------------------------------------------------------------


def checked(data: bytes, name: str) -> dict[str, bytes]:
    """The files of a tar, once each is one a product may begin with; else a refusal that names the file."""
    files: dict[str, bytes] = {}
    spelled: dict[str, str] = {}          # as a file system reads it that knows no case -> as it is written
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
            for member in tar:
                path = member.name.removeprefix("./").rstrip("/")
                if member.isdir() and path in ("", "."):
                    continue
                if fault := _fault(member, path, name):
                    _unusable(f"{member.name!r} {fault}")
                _one_spelling(path, spelled, files)
                if member.isdir():
                    continue
                if path in files:
                    _unusable(f"{path!r} is there twice")
                total += member.size
                if len(files) == MOST_FILES or total > MOST_BYTES:
                    _unusable(f"it has more than {MOST_FILES} files or {MOST_BYTES // 1024 ** 2} MB")
                held = tar.extractfile(member)
                assert held is not None   # it is a plain file
                files[path] = held.read()
                try:
                    files[path].decode("utf-8")
                except UnicodeDecodeError:
                    _unusable(f"{path!r} is no UTF-8 text")
            # `tarfile` takes a broken header after the first one for the end, and a tar that was cut off for a whole one.
            end = data[tar.offset:]
            if len(end) < 2 * tarfile.BLOCKSIZE or any(end):
                _unusable("its tar was cut off or is damaged")
    except tarfile.TarError as broken:
        _unusable(f"it is no tar ({broken})")
    if folder := next((path for path in files if any(other.startswith(f"{path}/") for other in files)), None):
        _unusable(f"{folder!r} is a file and a folder")
    if not any(path.startswith(f"{modelfiles.PROJECT_DIR}/") and path.endswith(".firn") for path in files):
        _unusable(f"it has no delivery model below {modelfiles.PROJECT_DIR}/, so it would have no command")
    return files


def _unusable(what: str) -> NoReturn:
    raise StartRefused(f"what the image made cannot be a product: {what}. That is for the image's maintainers to mend")


def _fault(member: tarfile.TarInfo, path: str, name: str) -> str:
    """What is wrong with one entry, "" when nothing is."""
    parts = path.split("/")
    if not (member.isreg() or member.isdir()):
        return "is neither a file nor a folder"
    # A backslash and a colon lead elsewhere on Windows.
    if any(each in ("", ".", "..") for each in parts) or "\\" in path or ":" in path or unshown(path):
        return "is no path inside the product"
    # macOS passes over a character nobody sees, so `.git` could be written with one.
    if any(_NOT_ON_WINDOWS.search(each) for each in parts) or any(unicodedata.category(each) == "Cf" for each in path):
        return "is no name on every system"
    folded = _folded(path)
    if ".git" in folded.split("/"):
        return "belongs to git"
    if folded in (f"{name}.sh", f"{name}.cmd", f"{name}.yaml") or f"{folded}/".startswith(_OWN_FOLDERS) and not member.isdir() \
            or folded.startswith(f"{layouttemplate.PLACES['orchestrator']}/requirements."):
        return "is a file simplon writes itself"
    if member.isreg() and member.mode & 0o111:
        return "is executable"
    return ""


def _folded(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


def _one_spelling(path: str, spelled: dict[str, str], files: Mapping[str, bytes]) -> None:
    """Refuse `path` when it or a folder above it is there in another case: two files here, one on macOS and Windows."""
    parts = path.split("/")
    for depth in range(1, len(parts) + 1):
        written = "/".join(parts[:depth])
        there = spelled.setdefault(_folded(written), written)
        if there != written:
            _unusable(f"{written!r} and {there!r} are one name on macOS and Windows")
