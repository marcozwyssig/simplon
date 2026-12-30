"""What `support manifest migrate` does about the level and the type of each test (si#450), after the words are right.

A NAME THAT SAYS THE LEVEL GIVES IT. Until 0.100.0 the report read `unit`, `component`, `integration`, `system` or
`acceptance` from the first part of a test's name (`acceptance-ui`). That is what the product meant, so it is written down
as `level:`, and no name changes. Everything else is a person's to say: `Told.open` lists it, with what may be written. No
guess and no filler, which would load and be wrong.

A `test:unit` TASK BECOMES `level: unit`, `type: functional`: the command is `test:suite` now, and its old name said that.

ONE PACKAGE, IMAGE OR FILE IS A `component` BY DEFAULT (`artifactschema.DEFAULT_LEVEL`), and the product knows whether it is
all it ships. So the tasks that got the default are named in one line, and a name that said a level is written down there too.

WHAT IS MISSING IS THE LOADER'S TO SAY (`testlevels.Untold`), so the list here and the refusal are one. Of a manifest it
refuses for another reason the tests are read from the text as far as that goes (`_surveyed`), and the reason is named: what
a `test:unit` task was is known in this run alone, because the next one finds `test:suite`.

PROVED: the new text says what the old one said and the added keys, or nothing is added.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Iterator, Mapping, Set
from typing import NamedTuple

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from simplon.manifest import catalogue, load, modelwords, testlevels, treeform, yamlkeys, yamlwords
from simplon.manifest.testlevels import LEVEL, TYPE, Place
from simplon.manifest.treeform import DATA_KEYS
from simplon.model import artifactschema
from simplon.model.work import CiVariant, Task

#: What to write: the place, and the keys with their values.
Additions = dict[Place, dict[str, str]]


class Told(NamedTuple):
    text: str
    moved: tuple[str, ...] = ()
    open: tuple[str, ...] = ()   # what a person has to do
    note: str = ""               # what a person may want otherwise


def _missing(text: str) -> tuple[tuple[Place, ...], str]:
    """The tests that do not say all they have to, or why that is not known."""
    try:
        load.load(text, catalogue=catalogue.load(), manifest_path="the manifest")
    except testlevels.Untold as untold:
        return untold.places, ""
    except ValueError as refused:
        return _surveyed(_parsed(text)), str(refused)
    return (), ""


def _surveyed(data: object) -> tuple[Place, ...]:
    """The tests of a manifest the loader does not take, read from the data alone: each task that says what it runs, with
    what its command says."""
    if not isinstance(data, dict):
        return ()
    bodies = {**catalogue.load().commands, **(data.get(yamlwords.BODIES) or {})}
    areas = {str(name): area for area in ("ci", "cd") if isinstance(data.get(area), dict) for name in data[area]}
    tasks: dict[str, dict[str, Task]] = {}
    for kind, words, body in _entries(data):
        runs = body.get(yamlwords.RUNS)
        if kind != yamlwords.MEMBERS or not isinstance(runs, str):
            continue
        *group, name = words.split(" ")
        command = bodies.get(runs)
        said = testlevels.kind_of(body).over(testlevels.kind_of(command if isinstance(command, Mapping) else {}))
        params = _mapping(_mapping(body.get("ci")).get("params"))
        tasks.setdefault(".".join(group), {})[name] = Task(command=runs, with_=_mapping(body.get("with")),
                                                           ci=CiVariant(params=params), **said._asdict())
    return testlevels.untold(tasks, data, lambda group: treeform.written_at(
        part for part in (areas.get(group.split(".")[0], ""), *group.split(".")) if part))


def _mapping(said: object) -> dict:
    return said if isinstance(said, dict) else {}


def _entries(data: object) -> Iterator[tuple[str, str, dict]]:
    """Each task and each run of `suites:` in the DATA of a manifest: the list it is in, what is typed, its mapping."""
    def group(node: object, path: tuple[str, ...]) -> Iterator[tuple[str, str, dict]]:
        for key, held in (node.items() if isinstance(node, dict) else ()):
            for name, body in (held.items() if isinstance(held, dict) else ()):
                if key == yamlwords.MEMBERS and isinstance(body, dict):
                    yield yamlwords.MEMBERS, " ".join((*path, str(name))), body
                elif key == "groups":
                    yield from group(body, (*path, str(name)))

    for area, held in (data.items() if isinstance(data, dict) else ()):
        if area in DATA_KEYS and isinstance(held, dict):
            for name, node in held.items():
                if name not in DATA_KEYS[area]:
                    yield from group(node, (str(name),))
        elif area == "support":
            yield from group(held, ("support",))
        elif area == yamlwords.SUITES and isinstance(held, dict):
            for body in held.get(yamlwords.SUITE_RUNS) or ():
                if isinstance(body, dict):
                    yield yamlwords.SUITE_RUNS, str(body.get("name")), body


def unit_tests(manifest: str) -> frozenset[str]:
    """What is typed for each task that runs `test:unit`, in a manifest of before si#450 in either words."""
    def group(node: object, path: tuple[str, ...]) -> Iterator[str]:
        for key, held in (node.items() if isinstance(node, dict) else ()):
            for name, body in (held.items() if isinstance(held, dict) else ()):
                if key == "groups":
                    yield from group(body, (*path, str(name)))
                elif key in (yamlwords.MEMBERS, yamlwords.OLD_MEMBERS) and isinstance(body, dict) \
                        and "test:unit" in (body.get(yamlwords.RUNS), body.get(yamlwords.OLD_RUNS)):
                    yield " ".join((*path, str(name)))

    data = _parsed(manifest)
    areas = [data.get(area) for area in ("ci", "cd")] if isinstance(data, dict) else []
    return frozenset(words for held in areas if isinstance(held, dict) for name, node in held.items()
                     for words in group(node, (str(name),)))


def _by_default(data: object) -> tuple[Place, ...]:
    """Each task whose level is the default of a command that looks at one package, image or file."""
    return tuple(Place(kind, name, "", (LEVEL,)) for kind, name, body in _entries(data)
                 if kind == yamlwords.MEMBERS and body.get(yamlwords.RUNS) in artifactschema.DEFAULT_LEVEL and LEVEL not in body)


def _by_name(places: tuple[Place, ...], data: object, units: Set[str]) -> Additions:
    """The level of each place whose name says it, as the report read it until now: a `test:suite` task had the name of
    the suite it executes, and `build unit` was a level's command by its two words."""
    said: Additions = {}
    bodies = {(kind, name): body for kind, name, body in _entries(data)}
    for place in places:
        if place.list == yamlwords.MEMBERS and place.name in units:
            said[place] = {key: value for key, value in ((LEVEL, "unit"), (TYPE, "functional")) if key in place.missing}
            continue
        body = bodies.get((place.list, place.name), {})
        name = place.name.rpartition(" ")[2]
        given = body.get("with")
        if body.get(yamlwords.RUNS) == testlevels.SUITE and isinstance(given, dict):
            name = str(given.get("name") or name)
        level = name.split("-", 1)[0]
        if LEVEL in place.missing and level in testlevels.LEVELS:
            said[place] = {LEVEL: level}
    return said


def _with(data: object, said: Additions) -> object:
    """`data` with the additions: what the new text is held to."""
    want = copy.deepcopy(data)
    keys = {(place.list, place.name): added for place, added in said.items()}
    for kind, name, body in _entries(want):
        body.update(keys.get((kind, name), {}))
    return want


def wanted(manifest: str, units: Set[str] = frozenset()) -> tuple[Additions, str]:
    """What the names in `manifest` say and nothing else does, or why that is not known. `units`: what `unit_tests` found
    in the manifest it was before."""
    places, unknown = _missing(manifest)
    data = _parsed(manifest)
    return _by_name((*places, *_by_default(data)), data, units), unknown and (
        "the manifest is refused for another reason than its tests, so what is said here of `level:` and `type:` is what can be "
        f"read of it. Put that right and run the same command again: {unknown}")


def proved(said: Additions, before: str, after: str) -> bool:
    """Whether `after` says what `before` said and additions of `said`, and nothing else."""
    old, new = _parsed(before), _parsed(after)
    return new == _with(old, _kept(said, new))


def told(said: Additions, manifest: str, *, model: bool = False) -> Told:
    """What was written into `manifest`, a line for each addition; what a person has to write, one list; and one line with the
    tasks that got a default. `model`: the product writes a firn model."""
    data = _parsed(manifest)
    moved = tuple(f"{f'`{place.name}`:' if model or not place.written else place.written} {key}: {value}, which its name said"
                  for place, keys in _kept(said, data).items() for key, value in keys.items())
    places, _ = _missing(manifest)
    system = 'level = "system"' if model else "level: system"
    default = [f"`{place.name}`" for place in _by_default(data)]
    return Told(manifest, moved, tuple(
        [f"{len(places)} test(s) do not say their level or their type, and the manifest is refused until they do. {testlevels.how(model=model)}\n"
         f"{testlevels.lines(places, manifest, model=model)}"] if places else ()),
        f"{len(default)} task(s) look at one package, image or file, which is a `component` unless the task says otherwise: "
        f"{', '.join(default)}. Write `{system}` on one that is the whole product" if default else "")


def _parsed(text: str) -> object:
    try:
        return yaml.load(text, Loader=yamlkeys.UniqueKeyLoader)
    except yaml.YAMLError:
        return None


def _kept(said: Additions, after: object) -> Additions:
    """The additions that are in the new manifest: one that has no place in the text is left to a person."""
    bodies = {(kind, name): body for kind, name, body in _entries(after)}
    return {place: keys for place, keys in said.items()
            if all(bodies.get((place.list, place.name), {}).get(key) == value for key, value in keys.items())}


# --- YAML ----------------------------------------------------------------------------------------------------------


def _nodes(node: Node, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Node]]:
    """Every node with the keys that lead to it, an entry of a list by its `name:`."""
    yield path, node
    if isinstance(node, MappingNode):
        for key, value in node.value:
            if isinstance(key, ScalarNode) and key.tag != yamlkeys.MERGE_TAG:
                yield from _nodes(value, (*path, key.value))
    elif isinstance(node, SequenceNode):
        for one in node.value:
            names = [value.value for key, value in one.value if key.value == "name"] if isinstance(one, MappingNode) else []
            yield from _nodes(one, (*path, *map(str, names[:1])))


def _in_yaml(text: str, said: Additions) -> str:
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if root is None:
        return text
    found = [(path, node) for path, node in _nodes(root) if isinstance(node, MappingNode)]
    held = [id(node) for _, node in found]
    edits: dict[int, str] = {}
    for place, keys in said.items():
        *where, name = place.name.split(" ") if place.list == yamlwords.MEMBERS else (yamlwords.SUITES, place.name)
        for path, node in found:
            if path[-2:] != (place.list, name) or [one for one in path[:-2] if one not in ("ci", "cd", "groups")] != where:
                continue
            after = next((value for key, value in node.value if key.value == (yamlwords.RUNS if place.list == yamlwords.MEMBERS else "name")
                          and isinstance(value, ScalarNode) and value.start_mark.index >= key.end_mark.index), None)
            if after is None or held.count(id(node)) > 1:   # one an anchor shares: written there it would hold for both
                continue
            written = [f"{key}: {value}" for key, value in keys.items()]
            if node.flow_style:
                edits[after.end_mark.index] = "".join(f", {one}" for one in written)
            else:
                rest = re.compile(r"[^\r\n]*").match(text, after.end_mark.index)
                assert rest is not None
                newline = "\r\n" if "\r\n" in text else "\n"
                edits[rest.end()] = "".join(f"{newline}{' ' * node.value[0][0].start_mark.column}{one}" for one in written)
    for at, added in sorted(edits.items(), reverse=True):
        text = text[:at] + added + text[at:]
    return text


def in_yaml(text: str, units: Set[str] = frozenset()) -> Told:
    """`text`, a manifest in the current words, with the levels its names say."""
    said, unknown = wanted(text, units)
    new = _in_yaml(text, said)
    if not proved(said, text, new):
        new = text
    result = told(said, new)
    return result._replace(open=(*filter(None, (unknown,)), *result.open))


# --- firn ----------------------------------------------------------------------------------------------------------

_BLOCK = re.compile(r"(?:(?:([\w$.-]+)[ \t]+)?([\w$`.-]+)\s*(?:\btypeOf\s+[\w.]+(?:\s*,\s*[\w.]+)*\s*)?)?(\{)|(\})")
_SAYS_WHAT_IT_RUNS = re.compile(r"(?m)^([ \t]*)(?:command|suite|impl)[ \t]*=[^\n]*$")


class _Block(NamedTuple):
    file: str
    prop: str       # the property it is a value of (`run`, `runs`)
    name: str
    parent: str     # the name of the block around it
    start: int      # behind its `{`
    end: int


def _blocks(file: str, code: str) -> Iterator[_Block]:
    open_: list[tuple[str, str, int]] = []
    for found in _BLOCK.finditer(code):
        if found[3]:
            open_.append((found[1] or "", (found[2] or "").strip("`"), found.end()))
        elif open_:
            prop, name, start = open_.pop()
            yield _Block(file, prop, name, open_[-1][1] if open_ else "", start, found.start())


def in_model(files: Mapping[str, bytes], said: Additions) -> dict[str, bytes]:
    """The files of a delivery model with each addition whose block stands in them exactly once. Nothing here knows
    whether that is right: the caller has firn say it (`proved`)."""
    texts = {path: content.decode("utf-8") for path, content in files.items()}
    code = {path: modelwords.blanked(text) for path, text in texts.items()}
    blocks = [block for path, text in code.items() for block in _blocks(path, text)]
    edits: list[tuple[str, int, str]] = []
    for place, keys in said.items():
        *around, name = place.name.split(" ") if place.list == yamlwords.MEMBERS else (place.name,)
        here = [block for block in blocks if block.name == name
                and (block.parent == around[-1] if around else block.prop == yamlwords.SUITE_RUNS)]
        if len(here) != 1:
            continue
        block = here[0]
        own = code[block.file][block.start:block.end]
        for inner in blocks:
            if inner.file == block.file and block.start < inner.start and inner.end < block.end:
                first, last = inner.start - block.start, inner.end - block.start
                own = own[:first] + re.sub(r"[^\n]", " ", own[first:last]) + own[last:]
        after = _SAYS_WHAT_IT_RUNS.search(own)
        if after is None:
            continue
        edits.append((block.file, block.start + after.end(),
                      "".join(f'\n{after[1]}{key} = "{value}"' for key, value in keys.items())))
    for path, at, added in sorted(edits, reverse=True):
        texts[path] = texts[path][:at] + added + texts[path][at:]
    return {path: text.encode("utf-8") for path, text in texts.items()}
