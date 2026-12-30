"""A product's manifest as its delivery model (si#1219): the YAML document in, `.firn` text out, nothing lost.

FROM THE DOCUMENT, NOT FROM THE LOADED MANIFEST. `simplon.manifest.manifestmodel` exports the merged tree and answers
"what does this product run"; this one carries what the product WROTE, because the model replaces the file: the
template (`templates/delivery/manifest.firnt`) writes the same document back, and `difference` says whether it did.

A PROPERTY WHERE THE M2 HAS ONE, A `Value` ELSEWHERE. `simplon.manifest.modelschema`, generated from the M2 with the
template, says which key of which record has a property and in which shape. A key it does not know, or a value that is
not of the shape (a number where the property holds a text), becomes an `entry`, which holds any value. So a manifest
is never refused for a key: the loader judges keys, and it reads the same ones afterwards. An artifact's `kind:` is the
class of its resource (si#647), so it is the one value that must be known here.

ORDER. The keys of a record (a command's `task:`, `with:`) are read by name, so they come in the M2's order. Names an
author chose (commands, artifacts, commands, `with:` keys) and lists keep the order written, and `Exported.ordered` names
those mappings for the comparison.

COMMENTS. Every comment line becomes a `//` line above the entry it stood above, or, for one behind a value, above that
value's entry. One indented deeper than what follows it closes a block, and goes behind that block's last entry;
`firn fmt` moves such a comment out of the braces, in front of what follows. An entry that
the model writes in another place takes its comments along; a key with no line of its own (`commands:`) leaves them to
the first thing below it.

EVERY ModelExportError IS A DIAGNOSIS: the document holds something the model has no way to say, and the message names
the path. They fire at run time of `support model migrate`, outside the refusal census, as the one-way export's do.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from simplon.manifest import yamlwords
from simplon.manifest.catalogue import Catalogue
from simplon.manifest.manifestmodel import KERNEL_SECTIONS, ModelExportError
from simplon.manifest.modelschema import KINDS, RECORDS, SECTIONS, Field
from simplon.model.work import mangle

Path = tuple[str | int, ...]

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(-[A-Za-z0-9_]+)*")
_VALUE = "simplon.pipeline.Value"
_AREAS = ("ci", "cd", "support")
#: The kernel's packages a product's model imports (si#1363). A name that stands in two of them stays written in full,
#: and no further one may join (`test_no_further_name_stands_in_two_packages_a_model_imports`).
IMPORTABLE = ("catalogue", "manifest", "pipeline", "vocabulary")
#: What is no name in a model's text: strings and comments.
_NO_NAME = re.compile(r'"""(?s:.*?)"""|"(?:[^"\\\n]|\\.)*"|//[^\n]*')


class Exported(NamedTuple):
    """The model text, how many comment lines it carries, and for each mapping
    whose order is the author's, those keys as written."""

    text: str
    comments: int
    ordered: Mapping[Path, tuple[str, ...]]


# --- what is written -----------------------------------------------------------------------------------------------

@dataclass
class _Assign:
    """`prop = a, b`: each value with the path it came from."""

    prop: str
    values: list[tuple[str, Path]]
    path: Path


@dataclass
class _Block:
    """`prop name { ... }`, with `typeOf cls` where the property's range does not say the class."""

    prop: str
    name: str
    path: Path
    items: list["_Assign | _Block"] = field(default_factory=list)
    cls: str = ""


_Item = _Assign | _Block


def _q(text: str) -> str:
    out = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")
    return f'"{out}"'


def spelled(path: Path) -> str:
    """A path as a reader finds it: `ci.build.commands.wheel`, `suites.runs[2]`."""
    out = ""
    for step in path:
        out += f"[{step}]" if isinstance(step, int) else f".{step}" if out else step
    return out or "the document"


class _Names:
    """One owner's children: a name each, whatever property holds them, because that is firn's namespace."""

    def __init__(self) -> None:
        self.taken: set[str] = set()

    def __call__(self, key: str, prefix: str) -> str:
        """`key` where firn can spell it and it is free, else a name that says what kind of thing it is; the block then
        carries the `key`."""
        name = key if _NAME.fullmatch(key) else mangle(key) or "_"
        if name in self.taken:
            name = f"{prefix}-{name}"
        base, number = name, 2
        while name in self.taken:
            name, number = f"{base}-{number}", number + 1
        self.taken.add(name)
        return name


def _keyed(prop: str, name: str, key: str, path: Path) -> _Block:
    block = _Block(prop, name, path)
    if name != key:
        block.items.append(_Assign("key", [(_q(key), path)], path))
    return block


# --- the export ----------------------------------------------------------------------------------------------------

class _Command(NamedTuple):
    words: tuple[str, ...]
    ref: str


class _Export:
    def __init__(self, document: Mapping[str, object], coordinates: frozenset[str],
                 placed: frozenset[str]) -> None:
        self.document = document
        self.coordinates = coordinates
        self.placed = placed
        self.ordered: dict[Path, tuple[str, ...]] = {}
        self.names = _Names()
        product = document.get("product")
        if not isinstance(product, str):
            raise ModelExportError("the manifest has no `product:` with a name, and the model stands under it")
        self.key = product
        self.product = product if _NAME.fullmatch(product) else mangle(product)
        self.package = f"product.{self.product}"
        self.root = f"{self.package}.{self.product}"
        self.group_names: dict[Path, str] = {}
        self.command_names: dict[Path, str] = {}
        self.commands: list[_Command] = []
        self.inner: dict[Path, _Names] = {}
        for area in _AREAS:
            for name, group, path in self.groups_of(area):
                self.name_group(name, group, path, self.names, "group", self.root, ())
        self.artifacts = self.refs("artifacts", "artifact")
        self.tasks = self.refs(yamlwords.BODIES, "task")
        self.members = {self.member(command): command.ref for command in self.commands}
        self.paths = {" ".join(command.words): command.ref for command in self.commands}

    # names, before anything refers to one

    def refs(self, section: str, prefix: str) -> dict[str, str]:
        entries = self.document.get(section)
        if not isinstance(entries, Mapping):
            return {}
        return {key: f"{self.root}.{self.names(key, prefix)}" for key in entries}

    def groups_of(self, area: str) -> list[tuple[str, Mapping, Path]]:
        node = self.document.get(area)
        if not node:
            return []
        if not isinstance(node, Mapping):
            raise ModelExportError(f"{area}: is not a mapping, and the model has only groups to put there")
        if area == "support":
            return [("support", node, ("support",))]
        beside = {"ci": ("main_queue", "trigger", "take_over", "prepare"), "cd": ("default", "environments", "estates")}[area]
        found: list[tuple[str, Mapping, Path]] = []
        for name, group in node.items():
            if name in beside:
                continue
            if not isinstance(group, Mapping):
                raise ModelExportError(f"{area}.{name}: is neither a group nor a key the model knows below `{area}:`")
            found.append((name, group, (area, name)))
        self.ordered[(area,)] = tuple(name for name, _, _ in found)
        return found

    def name_group(self, name: str, group: Mapping, path: Path, names: _Names, prefix: str, owner: str,
                   above: tuple[str, ...]) -> None:
        own = self.group_names[path] = names(name, prefix)
        ref, words, inner = f"{owner}.{own}", (*above, name), _Names()
        for kind in (yamlwords.MEMBERS, "groups"):
            below = group.get(kind)
            if not isinstance(below, Mapping) or not all(isinstance(v, Mapping) for v in below.values()):
                continue
            for key, value in below.items():
                at = (*path, kind, key)
                if kind == "groups":
                    self.name_group(key, value, at, inner, "group", ref, words)
                else:
                    self.command_names[at] = inner(key, "command")
                    self.commands.append(_Command((*words, key), f"{ref}.{self.command_names[at]}"))
        self.inner[path] = inner

    def member(self, command: _Command) -> str:
        """The word the template writes for a member of a plan (its function `member`)."""
        word = command.words[-1]
        alone = sum(1 for other in self.commands if other.words[-1] == word) == 1 and word not in self.placed
        return word if alone else " ".join(command.words)

    # values

    def shapes(self, value: object, path: Path) -> list[_Item]:
        """`value` as the properties of a Value."""
        if value is None:
            return [_Assign("empty", [("simplon.pipeline.Empty.null", path)], path)]
        if isinstance(value, bool):
            return [_Assign("flag", [("true" if value else "false", path)], path)]
        if isinstance(value, int):
            return [_Assign("number", [(str(value), path)], path)]
        if isinstance(value, str):
            return [_Assign("text", [(_q(self.printable(value, path)), path)], path)]
        if isinstance(value, Mapping):
            if not value:
                return [_Assign("empty", [("simplon.pipeline.Empty.map", path)], path)]
            return self.entries(value, path, _VALUE, _Names())
        if isinstance(value, list):
            if not value:
                return [_Assign("empty", [("simplon.pipeline.Empty.list", path)], path)]
            if all(isinstance(item, str) for item in value):
                return [self.texts("texts", value, path)]
            return [_Block("item", "", (*path, i), self.shapes(item, (*path, i))) for i, item in enumerate(value)]
        raise ModelExportError(f"{spelled(path)}: a {type(value).__name__} has no shape in the model; quote it, so "
                               f"it is a text")

    def printable(self, text: str, path: Path) -> str:
        if any(ord(c) < 32 and c not in "\n\t\r" or c in "\x7f\x85\u2028\u2029\ufeff" for c in text):
            raise ModelExportError(f"{spelled(path)}: the text holds a control character, which the model cannot spell")
        return text

    def texts(self, prop: str, value: list, path: Path) -> _Assign:
        return _Assign(prop, [(_q(self.printable(text, (*path, i))), (*path, i)) for i, text in enumerate(value)], path)

    def entries(self, value: Mapping, path: Path, cls: str, names: _Names, prefix: str = "entry") -> list[_Item]:
        """Each key of `value` as an `entry` of class `cls`, or of Value where that class cannot hold it."""
        out: list[_Item] = []
        self.ordered[path] = tuple(value)
        for key, inner in value.items():
            if not isinstance(key, str):
                raise ModelExportError(f"{spelled(path)}: the key {key!r} is no text (YAML reads a bare `on`, `yes` or "
                                       f"`1` as another type); quote it")
            block = self.pair("entry", key, inner, (*path, key), cls, names, prefix)
            if block is None:
                raise ModelExportError(f"{spelled((*path, key))}: is not a mapping, and {cls} holds nothing else")
            out.append(block)
        return out

    def pair(self, prop: str, key: str, value: object, path: Path, cls: str, names: _Names,
             prefix: str) -> _Block | None:
        """`prop name { ... }` of class `cls`; None when the class cannot hold the value."""
        body = self.body(value, path, cls)
        if body is None:
            return None
        block = _keyed(prop, names(key, prefix), key, path)
        block.items += body
        return block

    def body(self, value: object, path: Path, cls: str) -> list[_Item] | None:
        record = RECORDS[cls]
        if cls == _VALUE:
            return self.shapes(value, path)
        if isinstance(value, Mapping):
            return self.record(value, path, cls)
        return self.shapes(value, path) if record.value else None

    def record(self, value: Mapping, path: Path, cls: str, skip: Iterable[str] = ()) -> list[_Item]:
        """A mapping as the properties of `cls`, in the M2's order, and what is left as entries."""
        out: list[_Item] = []
        done = set(skip)
        names = _Names()
        for known in RECORDS[cls].fields:
            if known.key in value and known.key not in done:
                got = self.typed(known, value[known.key], (*path, known.key), names)
                if got is not None:
                    out += got
                    done.add(known.key)
        left = {key: inner for key, inner in value.items() if key not in done}
        return out + self.entries(left, path, RECORDS[cls].entry, names)

    def typed(self, known: Field, value: object, path: Path, names: _Names) -> list[_Item] | None:
        """`value` in the property the M2 has for it, or None when it is not of that shape."""
        shape, prop = known.shape, known.name
        line = known.range == "firn.core.StringLiteral"
        if shape == "text":
            return ([_Assign(prop, [(_q(self.printable(value, path)), path)], path)]
                    if isinstance(value, str) and not (line and "\n" in value) else None)
        if shape == "flag":
            return [_Assign(prop, [(str(value).lower(), path)], path)] if isinstance(value, bool) else None
        if shape == "number":
            whole = isinstance(value, int) and not isinstance(value, bool)
            return [_Assign(prop, [(str(value), path)], path)] if whole else None
        if shape == "texts":
            fits = isinstance(value, list) and value and all(isinstance(v, str) and not (line and "\n" in v)
                                                             for v in value)
            return [self.texts(prop, value, path)] if fits else None  # type: ignore[arg-type]
        if shape == "words":
            # one or several; a list of one is spelled otherwise by the template
            many = value if isinstance(value, list) and len(value) > 1 else [value]
            return [self.texts(prop, many, path)] if all(isinstance(v, str) and "\n" not in v for v in many) else None
        if shape == "kind":
            return [_Assign(prop, [(KINDS[value], path)], path)] if isinstance(value, str) and value in KINDS else None
        if shape == "command":
            ref = self.command_ref(value)
            return [_Assign(prop, [(ref, path)], path)] if ref else None
        if shape == "plan":
            return self.plan(prop, value, path, self.members)
        if shape == "ports":
            return self.ports(prop, value, path)
        if shape == "one":
            body = self.body(value, path, known.range)
            if body is None:
                return None
            return [_Block(prop, "", path, body)]
        if shape == "map":
            if not isinstance(value, Mapping) or not value or not all(
                    isinstance(v, Mapping) or RECORDS[known.range].value for v in value.values()):
                return None
            return [_Block("", "", path, self.renamed(prop, self.entries(value, path, known.range, names, prop)))]
        if shape == "list":
            return self.listed(prop, value, path, known.range, names)
        return None  # an association a manifest does not spell (`artifacts`): the entry holds it

    @staticmethod
    def renamed(prop: str, blocks: list[_Item]) -> list[_Item]:
        for block in blocks:
            block.prop = prop
        return blocks

    def command_ref(self, value: object) -> str:
        if not isinstance(value, str):
            return ""
        if value in self.tasks:
            return self.tasks[value]
        return f"simplon.catalogue.{mangle(value)}" if value in self.coordinates else ""

    def plan(self, prop: str, value: object, path: Path, spelling: Mapping[str, str]) -> list[_Item] | None:
        """References to commands, when the template spells every one as the manifest does."""
        if not isinstance(value, list) or not value or not all(isinstance(v, str) and v in spelling for v in value):
            return None
        return [_Assign(prop, [(spelling[word], (*path, i)) for i, word in enumerate(value)], path)]

    def ports(self, prop: str, value: object, path: Path) -> list[_Item] | None:
        """One side of a command's ports, each `input`/`output` naming its artifacts; None for a side the template would
        spell otherwise (`binding` there): a list of one on a port other than `evidence`, one name on `evidence`."""
        if not isinstance(value, Mapping) or not value:
            return None
        names = _Names()
        out: list[_Item] = []
        for port, bound in value.items():
            many = isinstance(bound, list)
            artifacts = bound if many else [bound]
            if not artifacts or not all(isinstance(a, str) and a in self.artifacts for a in artifacts):
                return None
            if many != (len(artifacts) > 1 or port == "evidence"):
                return None
            at = (*path, port)
            block = _keyed(prop, names(port, "port"), port, at)
            block.items.append(_Assign("artifact", [(self.artifacts[a], (*at, i) if many else at)
                                                    for i, a in enumerate(artifacts)], at))
            out.append(block)
        self.ordered[path] = tuple(value)
        return out

    def listed(self, prop: str, value: object, path: Path, cls: str, names: _Names) -> list[_Item] | None:
        """A list of records: `name:` is the block's name where firn can spell it, else its `name`."""
        if not isinstance(value, list) or not value or not all(
                isinstance(v, Mapping) and isinstance(v.get("name", ""), str) and "\n" not in v.get("name", "")
                for v in value):
            return None
        out: list[_Item] = []
        for i, entry in enumerate(value):
            at = (*path, i)
            name = entry.get("name")
            own = name if name and _NAME.fullmatch(name) and name not in names.taken else ""
            if own:
                names.taken.add(own)
            block = _Block(prop, own, at)
            if name is not None and not own:
                block.items.append(_Assign("name", [(_q(name), (*at, "name"))], (*at, "name")))
            block.items += self.record(entry, at, cls, ("name",))
            out.append(block)
        return out

    # the structure

    def group(self, prop: str, name: str, group: Mapping, path: Path) -> _Block:
        block = _keyed(prop, self.group_names[path], name, path)
        rest = dict(group)
        if isinstance(rest.get("help"), str):
            text = self.printable(rest.pop("help"), (*path, "help"))
            block.items.append(_Assign("help", [(_q(text), (*path, "help"))], (*path, "help")))
        placed: list[_Item] = []
        for kind in (yamlwords.MEMBERS, "groups"):
            below = rest.get(kind)
            if not isinstance(below, Mapping) or not below or not all(isinstance(v, Mapping) for v in below.values()):
                continue
            del rest[kind]
            self.ordered[(*path, kind)] = tuple(below)
            for key, value in below.items():
                at = (*path, kind, key)
                placed.append(self.group("group", key, value, at) if kind == "groups" else self.command(key, value, at))
        return self._with(block, self.entries(rest, path, _VALUE, self.inner[path]) + placed)

    @staticmethod
    def _with(block: _Block, items: list[_Item]) -> _Block:
        block.items += items
        return block

    def command(self, key: str, spec: Mapping, path: Path) -> _Block:
        """`run` a command, `plan` other tasks, or `bundle` what a plan built into the release."""
        prop, cls = "run", "simplon.pipeline.Task"
        if yamlwords.RUNS not in spec and "depends_on" in spec:
            prop, cls = (("bundle", "simplon.pipeline.ReleaseTask") if "produces" in spec
                         else ("plan", "simplon.pipeline.AggregateTask"))
        return self._with(_keyed(prop, self.command_names[path], key, path), self.record(spec, path, cls))

    def top(self) -> _Block:
        root = _keyed("", self.product, self.key, ("product",))
        document = self.document
        left = [key for key in document if key not in ("product", yamlwords.KEY)]  # the template writes the key line
        for area in _AREAS:
            node = document.get(area)
            if not isinstance(node, Mapping) or not node:
                continue
            left.remove(area)
            root.items += self.beside(area, node)
            for name, group, path in self.groups_of(area):
                root.items.append(self.group(area, name, group, path))
        for section in SECTIONS:
            if section.key not in left:
                continue
            at: Path = (section.key,)
            got = self.known(section, document[section.key], at)
            if got is not None:
                root.items += got
                left.remove(section.key)
        for key in left:
            if not isinstance(key, str):
                raise ModelExportError(f"the top-level key {key!r} is no text; quote it")
            prop = "entry" if key in KERNEL_SECTIONS else "data"
            cls = _VALUE if prop == "entry" else "simplon.manifest.ProductData"
            block = self.pair(prop, key, document[key], (key,), cls, self.names, prop)
            assert block is not None  # both classes hold any value
            root.items.append(block)
        return root

    def known(self, section: Field, value: object, path: Path) -> list[_Item] | None:
        """One kernel section. The entries of `artifacts` and `tasks` were named before anything referred to them."""
        named = {"artifacts": self.artifacts, yamlwords.BODIES: self.tasks}.get(section.key)
        if named is None:
            return self.typed(section, value, path, self.names)
        if not named or not isinstance(value, Mapping) or not all(isinstance(v, Mapping) for v in value.values()):
            return None
        self.ordered[path] = tuple(value)
        out: list[_Item] = []
        for key, entry in value.items():
            at = (*path, key)
            block = _keyed(section.name, named[key].rpartition(".")[2], key, at)
            if section.key == "artifacts":
                block.cls = self.kind(entry, at)
                out.append(self._with(block, self.record(entry, at, block.cls, ("kind",))))
            else:
                out.append(self._with(block, self.record(entry, at, section.range)))
        return out

    @staticmethod
    def kind(entry: Mapping, path: Path) -> str:
        """The class of an artifact: its kind (si#647)."""
        kind = entry.get("kind")
        if not isinstance(kind, str) or kind not in KINDS:
            raise ModelExportError(f"{spelled((*path, 'kind'))}: {kind!r} is no artifact kind, and the kind is an "
                                   f"artifact's class in the model; the kinds are {', '.join(KINDS)}")
        return KINDS[kind]

    def beside(self, area: str, node: Mapping) -> list[_Item]:
        """What stands under `ci:` and `cd:` beside the groups, each a property of the Product."""
        text = "firn.core.StringLiteral"
        shapes = {"ci": (Field("main_queue", "main_queue", "text", text), Field("trigger", "trigger", "text", text),
                         Field("take_over", "take_over", "flag", "firn.core.BooleanLiteral")),
                  "cd": (Field("default", "default", "text", text),
                         Field("environments", "environments", "map", "simplon.pipeline.Environment"),
                         Field("estates", "estates", "one", "simplon.manifest.Estates")),
                  "support": ()}[area]
        out: list[_Item] = []
        for known in shapes:
            if known.key in node:
                got = self.typed(known, node[known.key], (area, known.key), self.names)
                if got is None:
                    raise ModelExportError(f"{area}.{known.key}: is not of the shape the model has for it")
                out += got
        if area == "ci" and "prepare" in node:
            got = self.plan("prepare", node["prepare"], ("ci", "prepare"), self.paths)
            if got is None:
                raise ModelExportError("ci.prepare: names a command by something else than its path, or none that this "
                                       "manifest declares")
            out += got
        return out


# --- the comments --------------------------------------------------------------------------------------------------

class Comment(NamedTuple):
    """One `#` of the YAML: its line, column and text behind the `#`, and whether it has the line to itself."""

    line: int
    column: int
    text: str
    alone: bool


def yaml_comments(text: str) -> list[Comment]:
    """Every comment of the YAML text. A `#` inside a scalar is none, and the scanner says where the scalars are."""
    marks: list[tuple[Any, Any]] = [(token.start_mark, token.end_mark) for token in yaml.scan(text, Loader=yaml.SafeLoader)
                                    if isinstance(token, yaml.ScalarToken)]     # a scanned one has both, whatever its type says
    inside = [(start.index, end.index) for start, end in marks]
    found: list[Comment] = []
    at = 0
    for number, line in enumerate(text.split("\n")):
        spans = [(max(start - at, 0), end - at) for start, end in inside if start <= at + len(line) and end > at]
        for column, char in enumerate(line):
            if char == "#" and (column == 0 or line[column - 1] in " \t") and not any(
                    start <= column < end for start, end in spans):
                found.append(Comment(number, column, line[column + 1:].rstrip(), not line[:column].strip()))
                break
        at += len(line) + 1
    return found


def model_comments(text: str) -> list[str]:
    """The text of every `//` line of a model; one inside a string is none."""
    pattern = re.compile(r'"""(?s:.*?)"""|"(?:[^"\\\n]|\\.)*"|//([^\n]*)')
    return [match.group(1).rstrip() for match in pattern.finditer(text) if match.group(1) is not None]


class _At(NamedTuple):
    line: int
    column: int
    path: Path


def _entries(root: Node | None) -> list[_At]:
    """Every key and list element in document order, each where it is written; an alias is not followed again."""
    found: list[_At] = []
    visited: set[int] = set()

    def walk(node: Node, path: Path) -> None:
        if id(node) in visited:
            return
        visited.add(id(node))
        if isinstance(node, MappingNode):
            for key, value in node.value:
                step = key.value if isinstance(key, ScalarNode) else str(key.start_mark.line)
                found.append(_At(key.start_mark.line, key.start_mark.column, (*path, step)))
                walk(value, (*path, step))
        elif isinstance(node, SequenceNode):
            for i, item in enumerate(node.value):
                # the dash, not what follows it
                column = item.start_mark.column if node.flow_style else node.start_mark.column
                found.append(_At(item.start_mark.line, column, (*path, i)))
                walk(item, (*path, i))

    if root is not None:
        walk(root, ())
    return sorted(found, key=lambda at: at.line)


class _Placed(NamedTuple):
    above: dict[Path, list[Comment]]
    below: dict[Path, list[Comment]]


def _placed(comments: list[Comment], entries: list[_At]) -> _Placed:
    above: dict[Path, list[Comment]] = {}
    below: dict[Path, list[Comment]] = {}
    for comment in comments:
        if comment.alone:
            following = next((at for at in entries if at.line > comment.line), None)
            before = [at for at in entries if at.line < comment.line]
            if following is not None and following.column >= comment.column or not before:
                above.setdefault(following.path if following else (), []).append(comment)
                continue
            sibling = next((at for at in reversed(before) if at.column <= comment.column), before[-1])
            below.setdefault(sibling.path, []).append(comment)
        else:
            here = [at for at in entries if at.line == comment.line] or [
                [at for at in entries if at.line < comment.line][-1]]
            above.setdefault(here[0].path, []).append(comment)
    return _Placed(above, below)


class _Render:
    """The items as text, every comment beside the line that stands for its path."""

    def __init__(self, root: _Block, placed: _Placed) -> None:
        self.lines: list[str] = []
        homes: dict[Path, None] = {}
        self.collect(root, homes)
        self.above = self.home(placed.above, homes)
        self.below = self.home(placed.below, homes)

    def collect(self, item: _Item, homes: dict[Path, None]) -> None:
        homes.setdefault(item.path)
        if isinstance(item, _Assign):
            for _, path in item.values:
                homes.setdefault(path)
        else:
            for inner in item.items:
                self.collect(inner, homes)

    @staticmethod
    def home(comments: dict[Path, list[Comment]], homes: dict[Path, None]) -> dict[Path, list[Comment]]:
        """The path in the model for each path in the YAML: itself, the first thing below it, or what it stands in."""
        out: dict[Path, list[Comment]] = {}
        for path, own in comments.items():
            at = path
            while at not in homes:
                inner = next((home for home in homes if at and home[:len(at)] == at), None)
                if inner is not None:
                    at = inner
                elif at:
                    at = at[:-1]
                else:
                    at = ("product",)
            out.setdefault(at, []).extend(own)
        return {path: sorted(own) for path, own in out.items()}

    def comments(self, source: dict[Path, list[Comment]], path: Path, indent: str) -> None:
        self.say(source.pop(path, []), indent)

    def say(self, comments: list[Comment], indent: str) -> None:
        for comment in comments:
            self.lines.append(f"{indent}//{comment.text}")

    def item(self, item: _Item, indent: str) -> None:
        self.comments(self.above, item.path, indent)
        closing = self.below.pop(item.path, [])  # taken first: a line inside may stand for the same path
        if isinstance(item, _Assign):
            run: list[str] = []
            for value, path in item.values:
                if path in self.above:
                    self.assign(item.prop, run, indent)
                    self.comments(self.above, path, indent)
                    run = []
                run.append(value)
                if path != item.path and path in self.below:
                    self.assign(item.prop, run, indent)
                    self.comments(self.below, path, indent)
                    run = []
            self.assign(item.prop, run, indent)
        elif not item.prop and not item.name:  # several blocks that stand for one key
            for inner in item.items:
                self.item(inner, indent)
        else:
            typed = f"typeOf {item.cls}" if item.cls else ""
            self.lines.append(f"{indent}{' '.join(part for part in (item.prop, item.name, typed) if part)} {{")
            for inner in item.items:
                self.item(inner, indent + "  ")
            self.lines.append(f"{indent}}}")
        self.say(closing, indent)

    def assign(self, prop: str, values: list[str], indent: str) -> None:
        if values:
            self.lines.append(f"{indent}{prop} = {', '.join(values)}")


def _placed_words(groups: Mapping[str, dict]) -> set[str]:
    """The words of the commands the catalogue places, at any depth."""
    words: set[str] = set()
    for node in groups.values():
        words |= {*(node.get(yamlwords.MEMBERS) or {}), *_placed_words(node.get("groups") or {})}
    return words


def written_out(document: Mapping[str, object]) -> dict[str, object]:
    """`document` with the trigger of every declared workflow under the text `on`. YAML 1.1 reads the bare word as the
    flag True, `workflowgen` takes a manifest's `on:` under either, and the model has names only. Everywhere else a
    key that is no text means what YAML made of it, and is refused."""
    out = dict(document)
    declared = out.get("workflows")
    if isinstance(declared, Mapping):
        out["workflows"] = {
            name: {"on" if key is True and "on" not in body else key: value for key, value in body.items()}
            if isinstance(body, Mapping) else body for name, body in declared.items()}
    return out


def export(text: str, document: Mapping[str, object], catalogue: Catalogue) -> Exported:
    """The delivery model of the manifest `text`, whose document is `document`, `written_out`.

    ModelExportError when the document holds something the model cannot say, or when a comment was lost on the way: the
    count is taken from both texts, not from what this module believes it wrote."""
    export_ = _Export(document, frozenset(catalogue.commands), frozenset(_placed_words(catalogue.groups)))
    root = export_.top()
    comments = yaml_comments(text)
    render = _Render(root, _placed(comments, _entries(yaml.compose(text, Loader=yaml.SafeLoader))))
    render.comments(render.above, root.path, "")
    render.lines += [f"package {export_.package}", "", f"{root.name} typeOf simplon.manifest.Product {{"]
    for number, item in enumerate(root.items):
        if number:
            render.lines.append("")
        render.item(item, "  ")
    render.lines.append("}")
    render.comments(render.below, root.path, "")
    model = "\n".join(render.lines) + "\n"
    lost = Counter(comment.text for comment in comments) - Counter(model_comments(model))
    if lost:
        raise ModelExportError(f"{sum(lost.values())} comment lines have no place in the model, the first "
                               f"`#{next(iter(lost))}`")
    return Exported(model, len(comments), export_.ordered)


# --- the comparison ------------------------------------------------------------------------------------------------

def with_imports(model: str) -> str:
    """`model`, in full names, with an `import` for each of the kernel's packages it names. `firn fmt` then writes the
    names short (firn v0.30.0 on; one before it takes the imports away again). `model` is the text of a first `fmt`,
    which writes out every class; which of the imports nothing needs afterwards is firn's to say."""
    names = _NO_NAME.sub("", model)
    lines = [f"import simplon.{package}.*" for package in IMPORTABLE if f" simplon.{package}." in names]
    lines = [line for line in lines if line not in names]
    return re.sub(r"^package .*$", lambda found: "\n".join([found.group(), *lines]), model, count=1,
                  flags=re.MULTILINE)


def difference(old: object, new: object, ordered: Mapping[Path, tuple[str, ...]], path: Path = ()) -> str:
    """The first path at which two documents differ, with what differs; "" when they are the same. Types count (`1` is
    not `true`), and so does the order of a list and of the keys `ordered` names for a mapping."""
    if type(old) is not type(new):
        return f"{spelled(path)}: {type(old).__name__} in the YAML, {type(new).__name__} from the model"
    if isinstance(old, dict) and isinstance(new, dict):
        for key in old:
            if key not in new:
                return f"{spelled((*path, key))}: only in the YAML"
        for key in new:
            if key not in old:
                return f"{spelled((*path, key))}: only from the model"
        for key in old:
            found = difference(old[key], new[key], ordered, (*path, key))
            if found:
                return found
        kept = ordered.get(path, ())
        if tuple(key for key in new if key in kept) != kept:
            return f"{spelled(path)}: the order of its keys"
        return ""
    if isinstance(old, list) and isinstance(new, list):
        for i, (left, right) in enumerate(zip(old, new)):
            found = difference(left, right, ordered, (*path, i))
            if found:
                return found
        if len(old) != len(new):
            return f"{spelled(path)}: {len(old)} elements in the YAML, {len(new)} from the model"
        return ""
    return "" if old == new else f"{spelled(path)}: {old!r} in the YAML, {new!r} from the model"
