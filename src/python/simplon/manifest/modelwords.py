"""The words of a delivery model of an earlier release: how to tell them, how to say them the new way, and the metamodel
they were written against.

The words change by PLACE. In a group, `command x typeOf TaskCommand` is the thing the group holds and becomes
`task x typeOf Task`; in a suite's gate, `command = "test suite"` is what a person types and stays. Strings and comments
are never read. Text in and text out: nothing here knows whether the new text is right. `simplon.tasks.migratefirn`
has firn say that, with both metamodels, before a file is written.

TWO RELEASES ARE FROZEN, as `templates/delivery/words-<release>.zip`: the M2 packages and the template a start of that
release handed to firn. 0.99.0 is the last with the words of before si#1422, and 0.100.0 the last with `test:gate` and
`suites: gates:` (si#450). Not a renaming of today's, which would prove the table of names against itself. The archives
go out with the tombstones (`simplon.kernel.moved.GONE_DUE_AFTER`). A product that skips every release carrying them moves
to one of those first, migrates there, and then goes on.
"""
from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable, Iterable, Mapping, Set
from importlib.resources import files

from simplon.manifest.modelfiles import OUTPUT, KernelFiles
from simplon.manifest.yamlwords import COORDINATES

#: The releases the archives were taken from: the last in the words of before si#1422, and the last before si#450.
OLD_RELEASE = "0.99.0"
LAST_RELEASE = "0.100.0"
#: Their archives, below `templates/delivery`.
OLD_KERNELS = tuple(f"words-{release}.zip" for release in (OLD_RELEASE, LAST_RELEASE))

#: The classes of `simplon.pipeline` by their old names. `Task` and `Command` are not here: a product never wrote the old
#: ones (both were abstract), and the new ones are what these become.
CLASSES = {
    "CatalogueTask": "Command", "ProductTask": "ProductCommand", "TaskParam": "CommandParam",
    "TaskPermission": "CommandPermission", "TaskCommand": "Task", "AggregateCommand": "AggregateTask",
    "ReleaseCommand": "ReleaseTask", "CatalogueCommand": "PlacedTask", "CommandEnv": "TaskEnv",
}
#: The class of `simplon.manifest` si#450 renamed, with the property that holds it (`_SINCE_THEN`).
SUITES = {"SuiteGate": "SuiteRun"}


def _name(coordinate: str) -> str:
    """What the catalogue's model calls a coordinate."""
    return coordinate.replace(":", "_").replace("-", "_")


#: The instances of `simplon.catalogue` for the coordinates that moved.
NAMES = {_name(old): _name(new) for old, new in COORDINATES.items()}

_TEXT = re.compile(r'"""(?s:.*?)"""|"(?:[^"\\\n]|\\.)*"|//[^\n]*')
_NAMED = r"(?=\s+[\w$`-]+\s*(?:typeOf\b|\{))"
_Place = tuple[re.Pattern[str], Callable[[re.Match[str]], str]]


def _classes(package: str, names: Mapping[str, str]) -> tuple[_Place, ...]:
    """The places a class of the kernel's `package` stands at, each with its new name."""
    said = rf"(?:simplon\.{package}\.)?)({'|'.join(names)})\b"
    return ((re.compile(rf"((?:\btypeOf\s+|\bimport\s+|\brange\s*=\s*){said}"), lambda found: found[1] + names[found[2]]),
            # a class of the product's own, over one or more of the kernel's
            (re.compile(r"\bextends\s+[\w.]+(?:\s*,\s*[\w.]+)*"),
             lambda found: re.sub(rf"(?<!\w)({said}(?!\.)", lambda one: one[1] + names[one[2]], found[0])))


#: What si#1422 changed: the words.
_PLACES: tuple[_Place, ...] = (
    *_classes("pipeline", CLASSES),
    (re.compile(r"(?<![\w.$-])task(?=\s*=)"), lambda found: "command"),
    (re.compile(rf"(?<![\w.$-])command{_NAMED}"), lambda found: "task"),
    (re.compile(rf"(?<![\w.$-])tasks{_NAMED}"), lambda found: "commands"),
)
#: A command of the catalogue that moved: by its whole name anywhere, by the short one where a task says what it runs.
_MOVED = re.compile(rf"(\bsimplon\.catalogue\.|(?<![\w.$-])command\s*=\s*)({'|'.join(NAMES)})(?![\w-])")
#: Where a product declares a command of its own under one of these names: there the short one is the product's.
_OWN = re.compile(rf"(?<![\w.$-])({'|'.join(NAMES)})\s+typeOf\b")
#: What changed since, and in a model that is in the words already as well.
_SINCE_THEN: tuple[_Place, ...] = (
    (_MOVED, lambda found: found[1] + NAMES[found[2]]),
    *_classes("manifest", SUITES),
    (re.compile(rf"(?<![\w.$-])gates{_NAMED}"), lambda found: "runs"),
    # an entry whose name is no name of firn's, so it stands inside
    (re.compile(r"((?:^|[{}\n])[ \t]*)gates(?=\s*\{)"), lambda found: f"{found[1]}runs"),
)


def own(texts: Iterable[str]) -> frozenset[str]:
    """The names of moved commands that a product's model gives to commands of its own. In no file of that model does the
    short name mean the catalogue's."""
    return frozenset(name for text in texts for name in _OWN.findall(code(text)))


def swap(model: str, *, words_only: bool = False, own: Set[str] = frozenset()) -> str:
    """The text of one `.firn` file as this kernel reads it, or with `words_only` in the words of si#1422 and else as it
    was; the same text when it holds nothing old. `own`: what `own` found in the whole model."""
    def code(text: str) -> str:
        for place, new in _PLACES if words_only else (*_PLACES, *_SINCE_THEN):
            text = place.sub(lambda found: found[0] if place is _MOVED and found[2] in own and "catalogue." not in found[1]
                             else new(found), text)
        return text

    out, at = [], 0
    for kept in _TEXT.finditer(model):
        out += [code(model[at:kept.start()]), kept[0]]
        at = kept.end()
    return "".join([*out, code(model[at:])])


def code(model: str) -> str:
    """The text of a `.firn` file without its strings and comments, line for line."""
    return _TEXT.sub(lambda found: "\n" * found[0].count("\n"), model)


def blanked(model: str) -> str:
    """The text of a `.firn` file with blanks for its strings and comments, character for character."""
    return _TEXT.sub(lambda found: re.sub(r"[^\n]", " ", found[0]), model)


def first_old(model: Mapping[str, bytes]) -> str:
    """The first line of a model that is in the old words, as `file:line: text`, or "" when none is."""
    texts = {path: content.decode("utf-8", errors="replace") for path, content in model.items()}
    named = own(texts.values())
    for path, text in texts.items():
        for number, (old, new) in enumerate(zip(text.split("\n"), swap(text, own=named).split("\n")), 1):
            if old != new:
                return f"{path}:{number}: {old.strip()}"
    return ""


def frozen(release: str) -> KernelFiles:
    """What a start of `release` added to a product's model, as `modelfiles.kernel_files` answers today's."""
    archive = files("simplon") / "templates" / "delivery" / f"words-{release}.zip"
    with zipfile.ZipFile(io.BytesIO(archive.read_bytes())) as packed:
        return KernelFiles({name: packed.read(name) for name in sorted(packed.namelist())}, OUTPUT)


def kernel_before(model: Mapping[str, bytes]) -> KernelFiles:
    """The kernel's files a model that says something old was written against."""
    texts = [content.decode("utf-8") for content in model.values()]
    return frozen(OLD_RELEASE if any(swap(text, words_only=True) != text for text in texts) else LAST_RELEASE)
