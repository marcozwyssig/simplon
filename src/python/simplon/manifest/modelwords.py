"""The words of a delivery model from before si#1422: how to tell them, how to say them the new way, and the metamodel
they were written against.

The words change by PLACE. In a group, `command x typeOf TaskCommand` is the thing the group holds and becomes
`task x typeOf Task`; in a suite's gate, `command = "test suite"` is what a person types and stays. Strings and comments
are never read. Text in and text out: nothing here knows whether the new text is right. `simplon.tasks.migratefirn`
has firn say that, with both metamodels, before a file is written.

`old_kernel` IS THE LAST RELEASE'S, 0.99.0, frozen as `templates/delivery/words-0.99.0.zip`: the M2 packages and the
template a start of that release handed to firn. Not a renaming of today's, which would prove the table of names against
itself. The archive goes out with the tombstones (`simplon.kernel.moved.GONE_DUE_AFTER`). A product that skips every
release carrying it moves to one of those first, migrates there, and then goes on.
"""
from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Mapping
from importlib.resources import files

from simplon.manifest.modelfiles import OUTPUT, KernelFiles, kernel_files
from simplon.manifest.yamlwords import COORDINATES

#: The release the archive was taken from.
OLD_RELEASE = "0.99.0"
OLD_KERNEL = f"words-{OLD_RELEASE}.zip"

#: The classes of `simplon.pipeline` by their old names. `Task` and `Command` are not here: a product never wrote the old
#: ones (both were abstract), and the new ones are what these become.
CLASSES = {
    "CatalogueTask": "Command", "ProductTask": "ProductCommand", "TaskParam": "CommandParam",
    "TaskPermission": "CommandPermission", "TaskCommand": "Task", "AggregateCommand": "AggregateTask",
    "ReleaseCommand": "ReleaseTask", "CatalogueCommand": "PlacedTask", "CommandEnv": "TaskEnv",
}


def _name(coordinate: str) -> str:
    """What the catalogue's model calls a coordinate."""
    return coordinate.replace(":", "_").replace("-", "_")


#: The instances of `simplon.catalogue` for the coordinates that moved.
NAMES = {_name(old): _name(new) for old, new in COORDINATES.items()}

_TEXT = re.compile(r'"""(?s:.*?)"""|"(?:[^"\\\n]|\\.)*"|//[^\n]*')
_NAMED = r"(?=\s+[\w$`-]+\s*(?:typeOf\b|\{))"
_PLACES = (
    (re.compile(rf"((?:\btypeOf\s+|\bimport\s+|\brange\s*=\s*)(?:simplon\.pipeline\.)?)({'|'.join(CLASSES)})\b"),
     lambda found: found[1] + CLASSES[found[2]]),
    # a class of the product's own, over one or more of the kernel's
    (re.compile(r"\bextends\s+[\w.]+(?:\s*,\s*[\w.]+)*"),
     lambda found: re.sub(rf"(?<!\w)((?:simplon\.pipeline\.)?)({'|'.join(CLASSES)})\b(?!\.)",
                          lambda one: one[1] + CLASSES[one[2]], found[0])),
    (re.compile(r"(?<![\w.$-])task(?=\s*=)"), lambda found: "command"),
    (re.compile(rf"(?<![\w.$-])command{_NAMED}"), lambda found: "task"),
    (re.compile(rf"(?<![\w.$-])tasks{_NAMED}"), lambda found: "commands"),
)
#: A command of the catalogue that moved: by its whole name anywhere, by the short one where a task says what it runs.
_MOVED = re.compile(rf"(\bsimplon\.catalogue\.|(?<![\w.$-])command\s*=\s*)({'|'.join(NAMES)})(?![\w-])")


def swap(model: str, *, coordinates: bool = True) -> str:
    """The text of one `.firn` file in the new words, and with the names of the catalogue's commands that moved unless
    `coordinates` is off; the same text when it holds no old one."""
    def code(text: str) -> str:
        for place, new in _PLACES:
            text = place.sub(new, text)
        return _MOVED.sub(lambda found: found[1] + NAMES[found[2]], text) if coordinates else text

    out, at = [], 0
    for kept in _TEXT.finditer(model):
        out += [code(model[at:kept.start()]), kept[0]]
        at = kept.end()
    return "".join([*out, code(model[at:])])


def code(model: str) -> str:
    """The text of a `.firn` file without its strings and comments, line for line."""
    return _TEXT.sub(lambda found: "\n" * found[0].count("\n"), model)


def first_old(model: Mapping[str, bytes]) -> str:
    """The first line of a model that is in the old words, as `file:line: text`, or "" when none is."""
    for path, content in model.items():
        text = content.decode("utf-8", errors="replace")
        for number, (old, new) in enumerate(zip(text.split("\n"), swap(text).split("\n")), 1):
            if old != new:
                return f"{path}:{number}: {old.strip()}"
    return ""


def old_kernel() -> KernelFiles:
    """What a start of `OLD_RELEASE` added to a product's model, as `modelfiles.kernel_files` answers today's."""
    archive = files("simplon") / "templates" / "delivery" / OLD_KERNEL
    with zipfile.ZipFile(io.BytesIO(archive.read_bytes())) as packed:
        return KernelFiles({name: packed.read(name) for name in sorted(packed.namelist())}, OUTPUT)


def _old_names(model: Mapping[str, bytes]) -> set[str]:
    """The names that moved which the model still says as a command."""
    return {found[2] for content in model.values()
            for found in _MOVED.finditer(code(content.decode("utf-8", errors="replace")))}


def kernel_before(model: Mapping[str, bytes]) -> KernelFiles:
    """The kernel's files a model was written against: `old_kernel`, or, for one in the new words whose coordinates alone
    are old, today's with those commands called as they were. Those the model says and no other: a release that moved
    some of them left a model that says the new names of these."""
    if any(swap(text, coordinates=False) != text for text in (one.decode("utf-8") for one in model.values())):
        return old_kernel()
    said = _old_names(model)
    back = {new.encode(): old.encode() for table in (NAMES, COORDINATES) for old, new in table.items() if _name(old) in said}
    called = re.compile(rb"(?<![\w:-])(?:" + b"|".join(back) + rb")(?![\w-])")
    today = kernel_files()
    return today._replace(files={path: called.sub(lambda found: back[found[0]], text) if "/catalogue/" in path else text
                                 for path, text in today.files.items()})
