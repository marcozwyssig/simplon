"""The level and the type of each test a manifest declares (si#450): `level:` and `type:`.

EVERY TEST HAS BOTH, and one that says neither is refused at load, all of them in one message (Marco, 2026-12-30). A run's
report is grouped by them, and a test without them stood in it nowhere or under a wrong heading.

WHO SAYS THEM, the first that does, each key for itself:
  - a task: its own keys; the command it runs (the catalogue's or the product's); the run of `suites: runs:` it stands for;
  - a run: its own keys; the task that stands for it (`Leaf.stands_for`).
A NAME SAYS NEITHER. It names the test object (`backend`, `image`), and a level read from it was a second source.

THE LEVEL IS THAT OF WHAT THE TEST LOOKS AT: `unit` one building block of the code, `component` one component,
`integration` parts that work together, `system` all components together, which is the product, and `acceptance` the
same system as its customer sees it. A static check follows the same rule: one source, model or document by itself is
`unit`; things that have to agree, a generated file and its source, are `integration`. THE TYPE is `functional`, or the
quality characteristic of ISO/IEC 25010:2023 the test looks at. Several of either are a list.

WHICH TASKS ARE TESTS (`is_test`): each in the group `test`, each that runs a `test:` command elsewhere, `build unit`,
where the kernel's own scaffold puts the tests of a compiled language, and each that says a level or a type. A task that only plans others is none, and neither are the commands of `NO_TESTS` and the one
`suites: logs_command:` names, which collects what the tests left.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import NamedTuple

import yaml
from yaml.nodes import MappingNode, Node, SequenceNode

from simplon.manifest import yamlwords
from simplon.model.work import Task, TaskBase

LEVEL, TYPE = "level", "type"
LEVELS = ("unit", "component", "integration", "system", "acceptance")
TYPES = ("functional", "performance-efficiency", "compatibility", "usability", "reliability", "security",
         "maintainability", "portability", "safety")
ALLOWED = {LEVEL: LEVELS, TYPE: TYPES}

#: The command that executes a run of `suites:`, or directories of its own.
SUITE = "test:suite"
#: The commands of the group `test` that test nothing: they report what the tests left, compose the verdict of others,
#: or check where the product's files stand: placed in every product (si#1482), that one would give each workflow a report.
NO_TESTS = frozenset({"test:report", "test:accept", "test:failures", "test:layout"})
#: Where a C++ or .NET profile puts its tests (`simplon.tasks.profiles`), so that a product with one from an earlier release
#: is told what to write rather than missing it in its report.
SCAFFOLDED = "build unit"


class Kind(NamedTuple):
    """What a test says of itself, `()` for what it does not say."""

    level: tuple[str, ...] = ()
    type: tuple[str, ...] = ()

    def over(self, other: "Kind") -> "Kind":
        return Kind(self.level or other.level, self.type or other.type)

    @property
    def missing(self) -> tuple[str, ...]:
        return tuple(key for key, said in zip((LEVEL, TYPE), self) if not said)


class Run(NamedTuple):
    """An entry of `suites: runs:`, as much of it as matters here."""

    name: str
    command: str
    kind: Kind


def kind_of(entry: Mapping[str, object]) -> Kind:
    """`level:` and `type:` as written, one word or a list of them. An empty list says nothing. A word that is none is
    refused with everything else that is missing (`check`), so nothing is said about it here."""
    def words(said: object) -> tuple[str, ...]:
        return tuple(map(str, said)) if isinstance(said, list) else () if said is None else (str(said),)

    return Kind(words(entry.get(LEVEL)), words(entry.get(TYPE)))


def wrong(key: str, said: Sequence[str]) -> str:
    """What is wrong with the words of one key, "" for nothing. A word that is none would put the test under a heading no
    reader looks for."""
    unknown = [one for one in said if one not in ALLOWED[key]]
    twice = [one for n, one in enumerate(said) if one in said[:n]]
    return f"`{key}: {unknown[0]}` is none of the words" if unknown else f"`{key}:` says '{twice[0]}' twice" if twice else ""


def runs(data: Mapping[str, object]) -> tuple[Run, ...]:
    """The runs of `suites:`. What is wrong with the section otherwise is its reader's to say (`tasks.testrun.declared`)."""
    section = data.get(yamlwords.SUITES)
    listed = section.get(yamlwords.SUITE_RUNS) if isinstance(section, Mapping) else None
    return tuple(Run(str(entry.get("name") or ""), str(entry.get("command") or "").strip(),
                     kind_of(entry))
                 for entry in (listed if isinstance(listed, list) else []) if isinstance(entry, Mapping))


#: What only a `test:suite` over directories of the product takes, and what only one over an entry of `suites:` does.
OF_PATHS, OF_A_SUITE = ("paths", "requirements", "config", "timeout", "image", "network"), ("name", "binary")
#: `image:` of a command with a Python of its own image, for this machine's Python instead (si#848). No image: it has no tag.
HOST = "host"
#: The commands that take their Python from an image, and the parameter with which they do.
_IN_AN_IMAGE = {SUITE: "paths", "test:typecheck-python": "requirements"}


def in_an_image(spec: Task) -> bool:
    """Whether the task runs Python in a container of an image, and not this machine's (si#848)."""
    given = {**(spec.ci.params or {}), **(spec.with_ or {})}
    return _IN_AN_IMAGE.get(spec.command) in given and given.get("image") != HOST


#: Why `ci: python:` and a command in an image do not go together.
ONE_PYTHON = ("every cell of `ci: python:` would run with the one Python of the command's image, and the versions would only be "
              "the cells' names")


def suite_of(spec: Task, name: str) -> str:
    """The entry of `suites: runs:` the task `name` executes with `test:suite`; "" for one with `paths:`, and any other."""
    given = {**(spec.ci.params or {}), **(spec.with_ or {})}
    return "" if spec.command != SUITE or "paths" in given else str(given.get("name") or name)


def left_out(spec: Task) -> tuple[str, ...]:
    """The parameters of `test:suite` that do nothing in this task's form. The command line does not offer them: beside one
    that does nothing, `--timeout` typed for pytest would no longer reach it."""
    if spec.command != SUITE:
        return ()
    return OF_PATHS if suite_of(spec, "-") else OF_A_SUITE


def check_form(spec: Task, where: str, suites: Sequence[str]) -> None:
    """`test:suite` runs an entry of `suites:` or directories of the product. A mixture, half of the second, and an entry that
    is not there would be refused by the first run only. A task that names no entry while there are some is let through:
    `--name` may be typed."""
    if spec.ci.python and in_an_image(spec):
        raise ValueError(f"{where}: {ONE_PYTHON}. Write `image: host` beside it to test with each of them, or leave `ci: python:` out")
    if spec.command != SUITE:
        return
    given = {**(spec.ci.params or {}), **(spec.with_ or {})}
    paths, suite = [key for key in OF_PATHS if key in given], [key for key in OF_A_SUITE if key in given]
    lacking = [key for key in OF_PATHS[:2] if key not in given]
    name = given.get("name")
    wrong = ""
    if paths and (suite or lacking):
        wrong = f"has `{suite[0]}:` beside `{paths[0]}:`" if suite else f"has `{paths[0]}:` without `{lacking[0]}:`"
    elif not paths and not suites:
        wrong = "says no `paths:`, while the manifest has no `suites: runs:`"
    elif name and name not in suites:
        wrong = f"names '{name}', which is none of the entries ({', '.join(suites)})"
    if wrong:
        raise ValueError(f"{where}: `{SUITE}` runs either an entry of `suites: runs:` (`with: {{ name: <entry> }}`) or "
                         f"directories of the product (`with: {{ paths: [<dir>, ...], requirements: <file> }}`), and this one {wrong}")


class Leaf(NamedTuple):
    group: str
    name: str
    spec: Task

    @property
    def words(self) -> str:
        """What a person types."""
        return f"{self.group.replace('.', ' ')} {self.name}"

    @property
    def executes(self) -> str:
        """The run of `suites:` a `test:suite` task executes; "" for one with directories of its own, and any other."""
        return suite_of(self.spec, self.name)

    def stands_for(self, run: "Run") -> bool:
        """Whether to type this task is to run that suite: the run names it, it names the run, or it is a body of the
        product's own called like it (`test acceptance-ui`)."""
        return self.words == run.command or self.executes == run.name or (
            self.group == "test" and self.name == run.name and self.spec.command != SUITE)


def leaves(tasks: Mapping[str, Mapping[str, TaskBase]]) -> tuple[Leaf, ...]:
    return tuple(Leaf(group, name, spec) for group, members in tasks.items() for name, spec in members.items()
                 if isinstance(spec, Task))


def logs_command(data: Mapping[str, object]) -> str:
    """What is typed to collect the logs (`suites: logs_command:`), "" where the manifest names none."""
    section = data.get(yamlwords.SUITES)
    return str(section.get("logs_command") or "") if isinstance(section, Mapping) else ""


def is_test(leaf: Leaf, logs_command: str = "") -> bool:
    if leaf.spec.command in NO_TESTS or leaf.words == logs_command:
        return False
    return leaf.group.split(".", 1)[0] == "test" or leaf.spec.command.startswith("test:") \
        or leaf.words == SCAFFOLDED or bool(leaf.spec.level or leaf.spec.type)


class Kinds(NamedTuple):
    tasks: dict[str, Kind]   # what is typed -> its kind, for each test
    runs: dict[str, Kind]    # the run's name -> its kind


def of(tasks: Mapping[str, Mapping[str, TaskBase]], declared: Sequence[Run], logs_command: str = "") -> Kinds:
    """What each test and each run of `suites:` is, as far as anything says it."""
    every = leaves(tasks)
    own = {leaf.words: Kind(leaf.spec.level, leaf.spec.type) for leaf in every}
    of_run = {run.name: run.kind for run in declared}
    for run in declared:
        for leaf in every:
            if leaf.stands_for(run):
                of_run[run.name] = of_run[run.name].over(own[leaf.words])
    said = {}
    for leaf in every:
        if is_test(leaf, logs_command):
            said[leaf.words] = own[leaf.words]
            for run in declared:
                if leaf.stands_for(run):
                    said[leaf.words] = said[leaf.words].over(of_run[run.name])
    return Kinds(said, of_run)


class Place(NamedTuple):
    """Where a test is declared that does not say all it has to, or says a word that is none."""

    list: str                   # `MEMBERS` for a task, `SUITE_RUNS` for an entry of `suites:`
    name: str                   # what is typed (`test shop`), or the name of the entry
    written: str                # as the manifest nests it
    missing: tuple[str, ...]    # the keys nobody says
    wrong: tuple[tuple[str, str], ...] = ()    # a key and what is wrong with its words

    @property
    def open(self) -> tuple[str, ...]:
        """The keys a person has to write."""
        return tuple(key for key in (LEVEL, TYPE) if key in (*self.missing, *dict(self.wrong)))


def _node(root: Node | None, path: Sequence[str]) -> Node | None:
    """The node at `path` in a composed manifest, an entry of a list by its `name:`."""
    for step in path:
        if isinstance(root, MappingNode):
            root = next((value for key, value in root.value if key.value == step), None)
        elif isinstance(root, SequenceNode):
            root = next((one for one in root.value if (name := _node(one, ("name",))) is not None and name.value == step), None)
        else:
            return None
    return root


def lines(places: Sequence[Place], text: str = "", *, model: bool = False) -> str:
    """The places, each with the lines to write there and every word there is, to be taken back to the right one. In the
    form the product writes: of a firn model, or of YAML, where a task in braces takes one line and `text` says which are."""
    root = None if model or not text else yaml.compose(text, Loader=yaml.SafeLoader)
    out = []
    for place in places:
        said = "".join(f", and {what}" for _, what in place.wrong)
        choices = [(key, " | ".join(ALLOWED[key])) for key in place.open]
        if model:
            words = place.name.split(" ")
            where = f"suites: `{yamlwords.SUITE_RUNS} {place.name}`" if place.list == yamlwords.SUITE_RUNS else \
                f"{' '.join(words[:-1])}: `run {words[-1]}`"
            out += [f"  {where}{said}", *(f'      {key} = "{words_}"' for key, words_ in choices)]
            continue
        node = _node(root, place.written.rstrip(":").split(": "))
        out.append(f"  {place.written}{said}")
        out += (["      " + " ".join(f"{key}: {words_}," for key, words_ in choices)]
                if isinstance(node, MappingNode) and node.flow_style else [f"      {key}: {words_}" for key, words_ in choices])
    return "\n".join(out)


def how(*, model: bool = False) -> str:
    several = f'{LEVEL} = "unit", "component"' if model else f"{LEVEL}: [unit, component]"
    return (f"Write these lines there and leave the right word of each, or several (`{several}`). `{LEVEL}` is what the test looks at: unit "
            f"(one building block of the code), component (one component), integration (parts that work together), system (the "
            f"whole product), acceptance (the whole product as its customer sees it). `{TYPE}` is `functional`, or the quality it "
            f"looks for. A task that tests nothing belongs in another group than `test`.")


class Untold(ValueError):
    """The refusal, with its places for the migration, and in the words of a firn model for a product on one."""

    def __init__(self, summary: str, places: Sequence[Place], text: str = "") -> None:
        self.summary, self.places, self.text = summary, tuple(places), text
        super().__init__(self.said())

    def said(self, *, model: bool = False) -> str:
        return f"{self.summary} {how(model=model)}\n{lines(self.places, self.text, model=model)}"


def untold(tasks: Mapping[str, Mapping[str, TaskBase]], data: Mapping[str, object],
           written_at: Callable[[str], str]) -> tuple[Place, ...]:
    """Every test whose level or type nobody says, or with a word that is none. `written_at` spells a group as the manifest
    nests it."""
    declared = runs(data)
    kinds = of(tasks, declared, logs_command(data))
    every = leaves(tasks)

    def place(list_: str, name: str, written: str, kind: Kind) -> Place:
        return Place(list_, name, written, kind.missing,
                     tuple((key, what) for key, said in zip((LEVEL, TYPE), kind) if (what := wrong(key, said))))
    places = [place(yamlwords.MEMBERS, leaf.words, f"{written_at(leaf.group)} {yamlwords.MEMBERS}: {leaf.name}:",
                    kinds.tasks[leaf.words]) for leaf in every if leaf.words in kinds.tasks]
    # a run a task stands for is named by the task alone: written there, it holds for both. A wrong word of its own is its own
    for run in declared:
        found = place(yamlwords.SUITE_RUNS, run.name, f"{yamlwords.SUITES}: {yamlwords.SUITE_RUNS}: {run.name}:", kinds.runs[run.name])
        if any(leaf.stands_for(run) and leaf.words in kinds.tasks for leaf in every):
            found = found._replace(missing=(), wrong=tuple((key, what) for key, said in zip((LEVEL, TYPE), run.kind) if (what := wrong(key, said))))
            if found.wrong:   # one word, one place: the task has it from here
                places = [one._replace(wrong=tuple(each for each in one.wrong if each not in found.wrong)) for one in places]
        places.append(found)
    return tuple(one for one in places if one.open)


def check(tasks: Mapping[str, Mapping[str, TaskBase]], data: Mapping[str, object], source: str,
          written_at: Callable[[str], str], text: str = "") -> None:
    """Refuse a manifest with a test whose level or type nobody says, and name every one, so that a product can write
    them in one sitting."""
    names = [run.name for run in runs(data)]
    for leaf in leaves(tasks):
        check_form(leaf.spec, f"{source}: {written_at(leaf.group)} {yamlwords.MEMBERS}: {leaf.name}", names)
    if open_ := untold(tasks, data, written_at):
        raise Untold(f"{source}: every test says its level and its type (si#450), and {len(open_)} "
                     f"{'does' if len(open_) == 1 else 'do'} not.", open_, text)
