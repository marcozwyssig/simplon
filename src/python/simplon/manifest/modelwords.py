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

from simplon.manifest.modelfiles import OUTPUT, KernelFiles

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

_TEXT = re.compile(r'"""(?s:.*?)"""|"(?:[^"\\\n]|\\.)*"|//[^\n]*')
_NAMED = r"(?=\s+[\w$`-]+\s*(?:typeOf\b|\{))"
_PLACES = (
    (re.compile(rf"((?:\btypeOf\s+|\bimport\s+)(?:simplon\.pipeline\.)?)({'|'.join(CLASSES)})\b"),
     lambda found: found[1] + CLASSES[found[2]]),
    (re.compile(r"(?<![\w.$-])task(?=\s*=)"), lambda found: "command"),
    (re.compile(rf"(?<![\w.$-])command{_NAMED}"), lambda found: "task"),
    (re.compile(rf"(?<![\w.$-])tasks{_NAMED}"), lambda found: "commands"),
)


def swap(model: str) -> str:
    """The text of one `.firn` file in the new words; the same text when it holds no old one."""
    def code(text: str) -> str:
        for place, new in _PLACES:
            text = place.sub(new, text)
        return text

    out, at = [], 0
    for kept in _TEXT.finditer(model):
        out += [code(model[at:kept.start()]), kept[0]]
        at = kept.end()
    return "".join([*out, code(model[at:])])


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
