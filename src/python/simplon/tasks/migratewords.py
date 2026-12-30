"""The last pass of `support manifest migrate` (si#1422): a manifest that says `tasks:`, `commands:` and `task:` the old
way round says them the new way, and carries `words: 2`. And each coordinate that moved becomes the one it moved to, and
`suites: gates:` becomes `suites: runs:` (si#450), also in a manifest that is in the new words already.

BY POSITION. Each key is found in the parsed document, by where it stands, and only that word is replaced. So comments,
order, quotes, anchors, flow style, line endings and a missing last newline stay, and a `task:` in a product's own
section or in a sentence is not touched.

`swap` ANSWERS OR RAISES. The new text is parsed back and compared with what the data must be then, built without
looking at the text. `Unjudged` says why a manifest is left alone, and above all: one that is written in both words,
because only a person knows which half is meant.

The words stand here themselves and are not taken from `simplon.manifest.yamlwords`: these are the old ones and the
new ones of one change, and a later change makes neither of them another.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from simplon.manifest import yamlkeys
from simplon.manifest.treeform import DATA_KEYS, misplaced, written_at
from simplon.manifest.yamlwords import COORDINATES

#: The key a manifest says its words with, and the value for the words of si#1422.
KEY, VERSION = "words", 2

#: old -> new, by the place a key stands in.
_TOP = {"tasks": "commands"}
_GROUP = {"commands": "tasks"}
_ENTRY = {"task": "command"}
#: In `suites:` (si#450). Apart from the three above: it says nothing about which words a manifest is in.
_SUITES = {"gates": "runs"}
_ALL = _TOP | _GROUP | _ENTRY | _SUITES
#: The key of an entry that names what it runs, in either words.
_RUNS = ("task", "command")

_IN_A_COMMENT = re.compile(r"(?:^|\s)#.*\b(?:tasks|commands|task):")
_MOVED_IN_A_COMMENT = re.compile(rf"(?:^|\s)#.*\b(?:{'|'.join(COORDINATES)})\b")


class Unjudged(ValueError):
    """This manifest is not rewritten; the message is the reason."""


class Swap(NamedTuple):
    text: str
    moved: tuple[str, ...] = ()   # what changed, one line per place; empty when nothing had to
    checks: tuple[str, ...] = ()  # what a person has to look at


class _Found(NamedTuple):
    """A key at a place where it is one of the words: the node, what it holds, the place, and what it becomes ("" for a
    new word)."""

    node: ScalarNode
    value: Node
    where: str
    becomes: str


def _pairs(node: Node | None) -> Iterator[tuple[ScalarNode, Node]]:
    """What a mapping holds, with what it merges (`<<:`): the reader sees both alike."""
    if not isinstance(node, MappingNode):
        return
    for key, value in node.value:
        if key.tag == yamlkeys.MERGE_TAG:
            for merged in value.value if isinstance(value, SequenceNode) else [value]:
                yield from _pairs(merged)
        elif isinstance(key, ScalarNode):
            yield key, value


def _words(node: Node, words: dict[str, str], where: str) -> Iterator[_Found]:
    for key, value in _pairs(node):
        if key.value in words or key.value in words.values():
            yield _Found(key, value, f"{where}{key.value}:", words.get(key.value, ""))


def _in_group(node: Node, path: tuple[str, ...]) -> Iterator[_Found]:
    where = written_at(path)
    yield from _words(node, _GROUP, f"{where} ")
    for key, value in _pairs(node):
        if key.value in ("commands", "tasks"):
            for name, entry in _pairs(value):
                yield from _words(entry, _ENTRY, f"{where} {key.value}: {name.value}: ")
        elif key.value == "groups":
            for name, group in _pairs(value):
                yield from _in_group(group, (*path, name.value))


def _found(root: MappingNode) -> list[_Found]:
    found = list(_words(root, _TOP, ""))
    for key, value in _pairs(root):
        if key.value in DATA_KEYS:
            for name, group in _pairs(value):
                if name.value not in DATA_KEYS[key.value]:
                    found += _in_group(group, (key.value, name.value))
        elif key.value == "support":
            found += _in_group(value, ("support",))
    return found


def _mapped(value: object, change: Callable[[Any, Any], tuple[Any, Any]]) -> object:
    return dict(change(key, held) for key, held in value.items()) if isinstance(value, dict) else value


def _expected(data: dict) -> dict:
    """The document in the new words, from the old document's DATA: what the new text is held to. One that is in the new
    words already changes in its coordinates alone."""
    def run(key: Any, held: object) -> tuple[object, object]:
        moved = COORDINATES.get(held, held) if key in _RUNS and isinstance(held, str) else held
        return _ENTRY.get(key, key), moved

    def entry(name: object, body: object) -> tuple[object, object]:
        return name, _mapped(body, run)

    def group(name: object, node: object) -> tuple[object, object]:
        def key_of(key: Any, held: object) -> tuple[object, object]:
            if key == "groups":
                return key, _mapped(held, group)
            return (_GROUP.get(key, key), _mapped(held, entry)) if key in ("commands", "tasks") else (key, held)
        return name, _mapped(node, key_of)

    def top(key: Any, held: object) -> tuple[object, object]:
        if key in DATA_KEYS:
            return key, _mapped(held, lambda name, node: (name, node) if name in DATA_KEYS[key] else group(name, node))
        if key == "suites":
            return key, _mapped(held, lambda name, node: (_SUITES.get(name, name), node))
        return group(key, held) if key == "support" else (_TOP.get(key, key), held)

    return {KEY: VERSION, **dict(top(key, held) for key, held in data.items())}


def _shared(expected: object, got: object, where: str = "") -> list[str]:
    """The mappings outside the command tree whose key changed with it, because an anchor makes them one mapping with a
    command. `Unjudged` for any other difference."""
    if expected == got:
        return []
    if isinstance(expected, dict) and isinstance(got, dict) and len(expected) == len(got):
        found: list[str] = []
        for key, held in expected.items():
            now = key if key in got else _ALL.get(key, key)
            if now not in got:
                break
            if now != key:
                found.append(where or "the top level")
            found += _shared(held, got[now], f"{where} {key}:".strip())
        else:
            return found
    elif isinstance(expected, list) and isinstance(got, list) and len(expected) == len(got):
        return [one for a, b in zip(expected, got) for one in _shared(a, b, where)]
    raise Unjudged(f"the rewritten text does not say the same manifest, first at `{where or 'the top level'}`")


def _with_the_key(text: str, root: MappingNode) -> tuple[int, str]:
    """Where `words: 2` goes, and how it is written there: below `product:`, or first where that line has no end of its
    own (a flow mapping, an alias, a block scalar) or there is no `product:`."""
    line = f"{KEY}: {VERSION}"
    first = root.value[0][0].start_mark.index
    if root.flow_style:
        return first, f"{line}, "
    newline = "\r\n" if "\r\n" in text else "\n"
    for key, value in root.value:
        if key.value == "product" and isinstance(value, ScalarNode) and value.style not in ("|", ">") \
                and value.start_mark.index >= key.end_mark.index:
            rest = re.compile(r"[^\r\n]*").match(text, value.end_mark.index)
            assert rest is not None
            return rest.end(), f"{newline}{' ' * key.start_mark.column}{line}"
    return first, f"{line}{newline}{' ' * root.value[0][0].start_mark.column}"


def _counted(places: list[_Found]) -> tuple[str, ...]:
    """One line per key that names a list, and one for all entries."""
    keys = [f"{found.where} -> {found.becomes}:" for found in places if found.node.value not in _ENTRY]
    entries = len({found.node.start_mark.index for found in places if found.node.value in _ENTRY})
    return (*dict.fromkeys(keys), *([f"task: -> command: on {entries} entr{'y' if entries == 1 else 'ies'}"] if entries else []))


def _suites(root: MappingNode) -> list[_Found]:
    """The old name of the list in `suites:`. `Unjudged` where the new one stands beside it."""
    found = [one for key, value in _pairs(root) if key.value == "suites" for one in _words(value, _SUITES, "suites: ")]
    old = [one for one in found if one.becomes]
    if old and len(found) > len(old):
        raise Unjudged(f"it writes `suites: gates:` (line {old[0].node.start_mark.line + 1}) and `suites: runs:`, which are "
                       f"one list by its old and its new name. Make one of them, and run again")
    return old


def _coordinates(found: list[_Found]) -> list[ScalarNode]:
    """The values of the entries that name a coordinate which moved."""
    return [one.value for one in found
            if one.node.value in _RUNS and isinstance(one.value, ScalarNode) and one.value.value in COORDINATES]


def _renamed(places: list[ScalarNode]) -> tuple[str, ...]:
    """One line per coordinate."""
    times = Counter({node.start_mark.index: node.value for node in places}.values())
    return tuple(f"{old} -> {COORDINATES[old]} on {count} entr{'y' if count == 1 else 'ies'}" for old, count in times.items())


def swap(text: str) -> Swap:
    """`text` in the words of si#1422 and with its coordinates, and unchanged when it says both already. `Unjudged`, with
    the reason, for one that cannot be judged. The text parses and writes no key twice: the pass before this one saw to that."""
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if not isinstance(root, MappingNode) or not root.value:
        return Swap(text)
    data = yaml.safe_load(text)
    try:
        found = _found(root)
        old, new = [one for one in found if one.becomes], [one for one in found if not one.becomes]
        moved, suites = _coordinates(found), _suites(root)
        if KEY in data:
            if type(data[KEY]) is not int:
                raise Unjudged(f"it says `{KEY}: {data[KEY]!r}`, which is no whole number. Write `{KEY}: {VERSION}` if it is in "
                               f"the words of si#1422, or take the line out, and run again")
            if data[KEY] != VERSION:
                raise Unjudged(f"it says `{KEY}: {data[KEY]}`, and this simplon knows `{KEY}: {VERSION}` alone; it needs "
                               f"another version of simplon")
            if old:
                raise Unjudged(f"it says `{KEY}: {VERSION}` and still writes `{old[0].where}` "
                               f"(line {old[0].node.start_mark.line + 1}), which is `{old[0].becomes}:` in those words. "
                               f"Write that, or take `{KEY}:` out if the whole manifest is in the old words, and run again")
            if not moved and not suites:
                return Swap(text)
        if old and new:
            raise Unjudged(f"it is written in both words: `{old[0].where}` (line {old[0].node.start_mark.line + 1}) is an "
                           f"old one and `{new[0].where}` (line {new[0].node.start_mark.line + 1}) a new one. Write "
                           f"either in the words of the other by hand, and run again")
        if new and all(one.node.value == "commands" for one in new):
            raise Unjudged(f"`commands:` at the top level (line {new[0].node.start_mark.line + 1}) is no key of the old "
                           f"words, and no group says which words are meant. If it holds what the tasks run, write "
                           f"`{KEY}: {VERSION}` below `product:` by hand; if it is a section of your own, rename it")
        expected = _expected(data)
        edits = {} if KEY in data else {(at, at): line for at, line in [_with_the_key(text, root)]}
        for node, becomes in [*((one.node, one.becomes) for one in [*old, *suites]), *((node, COORDINATES[node.value]) for node in moved)]:
            start, end = node.start_mark.index, node.end_mark.index
            if node.value not in text[start:end]:
                raise Unjudged(f"line {node.start_mark.line + 1} writes `{node.value}` with an escape, {text[start:end]}. Write the "
                               f"plain word, and run again")
            edits[start, end] = text[start:end].replace(node.value, becomes)
        out = text
        for (start, end), word in sorted(edits.items(), reverse=True):
            out = out[:start] + word + out[end:]
        try:
            got = yaml.load(out, Loader=yamlkeys.UniqueKeyLoader)
        except yaml.YAMLError as broken:
            raise Unjudged(f"the rewritten text does not parse: {getattr(broken, 'problem', None) or broken}") from None
        shared = _shared(expected, got)
    except RecursionError:
        raise Unjudged("an anchor in it holds itself") from None
    checks = [f"{where} is one mapping with a command (an anchor), so its key changed too" for where in shared]
    for says, pattern in (("a key", _IN_A_COMMENT if old else None), ("a command by its old name", _MOVED_IN_A_COMMENT)):
        said = [str(number) for number, row in enumerate(out.splitlines(), 1) if pattern and pattern.search(row)]
        if said:
            checks.append(f"comments that name {says} are as they were, on the new line(s) {', '.join(said)}")
    checks += misplaced(got).values()
    added = () if KEY in data else (f"{KEY}: {VERSION} added",)
    return Swap(out, (*added, *_counted([*old, *suites]), *_renamed(moved)), tuple(checks))
