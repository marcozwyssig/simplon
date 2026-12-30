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

WHICH TASKS ARE TESTS (`is_test`): each in the group `test`, each that runs a `test:` command elsewhere, and each that
says a level or a type. A task that only plans others is none, and neither are the commands of `NO_TESTS` and the one
`suites: logs_command:` names, which collects what the tests left.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import NamedTuple

from simplon.manifest import yamlwords
from simplon.model.work import Task, TaskBase

LEVEL, TYPE = "level", "type"
LEVELS = ("unit", "component", "integration", "system", "acceptance")
TYPES = ("functional", "performance-efficiency", "compatibility", "usability", "reliability", "security",
         "maintainability", "portability", "safety")
ALLOWED = {LEVEL: LEVELS, TYPE: TYPES}

#: The command that executes a run of `suites:`, or directories of its own.
SUITE = "test:suite"
#: The commands of the group `test` that test nothing: they report what the tests left, or compose the verdict of others.
NO_TESTS = frozenset({"test:report", "test:accept", "test:failures"})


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


def values(key: str, value: object, where: str) -> tuple[str, ...]:
    """`level:` or `type:` as written, one word or a list of them. A word that is none would put the test under a
    heading no reader looks for."""
    said = value if isinstance(value, list) else [value]
    wrong = [one for one in said if one not in ALLOWED[key]]
    if wrong or not said:
        what = f"'{wrong[0]}' is none" if wrong else "the list is empty"
        raise ValueError(f"{where}: `{key}:` is one of {', '.join(ALLOWED[key])}, or a list of them, and {what}")
    twice = [one for n, one in enumerate(said) if one in said[:n]]
    if twice:
        raise ValueError(f"{where}: `{key}:` names '{twice[0]}' twice")
    return tuple(str(one) for one in said)


def kind_of(entry: Mapping[str, object], where: str) -> Kind:
    return Kind(*(values(key, entry[key], where) if key in entry else () for key in (LEVEL, TYPE)))


def runs(data: Mapping[str, object]) -> tuple[Run, ...]:
    """The runs of `suites:`. What is wrong with the section otherwise is its reader's to say (`tasks.testrun.declared`)."""
    section = data.get(yamlwords.SUITES)
    listed = section.get(yamlwords.SUITE_RUNS) if isinstance(section, Mapping) else None
    return tuple(Run(str(entry.get("name") or ""), str(entry.get("command") or "").strip(),
                     kind_of(entry, f"suites.{yamlwords.SUITE_RUNS}.{entry.get('name') or n}"))
                 for n, entry in enumerate(listed if isinstance(listed, list) else []) if isinstance(entry, Mapping))


#: What only a `test:suite` over directories of the product takes, and what only one over an entry of `suites:` does.
OF_PATHS, OF_A_SUITE = ("paths", "requirements", "config", "timeout"), ("name", "binary")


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
        or bool(leaf.spec.level or leaf.spec.type)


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
    """Where a test is declared that does not say all it has to."""

    list: str                   # `MEMBERS` for a task, `SUITE_RUNS` for an entry of `suites:`
    name: str                   # what is typed (`test shop`), or the name of the entry
    written: str                # as the manifest nests it
    missing: tuple[str, ...]


class Untold(ValueError):
    """The refusal, with its places for the migration."""

    def __init__(self, said: str, places: Sequence[Place]) -> None:
        super().__init__(said)
        self.places = tuple(places)


def listed(places: Sequence[Place]) -> str:
    return "\n".join(f"  {place.written} {' and '.join(f'`{key}:`' for key in place.missing)}" for place in places)


def check(tasks: Mapping[str, Mapping[str, TaskBase]], data: Mapping[str, object], source: str,
          written_at: Callable[[str], str]) -> None:
    """Refuse a manifest with a test whose level or type nobody says, and name every one, so that a product can write
    them in one sitting. `written_at` spells a group as the manifest nests it."""
    declared = runs(data)
    kinds = of(tasks, declared, logs_command(data))
    every = leaves(tasks)
    for leaf in every:
        check_form(leaf.spec, f"{source}: {written_at(leaf.group)} {yamlwords.MEMBERS}: {leaf.name}:", [run.name for run in declared])
    places = [Place(yamlwords.MEMBERS, leaf.words, f"{written_at(leaf.group)} {yamlwords.MEMBERS}: {leaf.name}:",
                    kinds.tasks[leaf.words].missing) for leaf in every if leaf.words in kinds.tasks]
    # a run a task stands for is named by the task alone: written there, it holds for both
    places += [Place(yamlwords.SUITE_RUNS, run.name, f"{yamlwords.SUITES}: {yamlwords.SUITE_RUNS}: {run.name}:",
                     kinds.runs[run.name].missing) for run in declared
               if not any(leaf.stands_for(run) and leaf.words in kinds.tasks for leaf in every)]
    if open_ := [place for place in places if place.missing]:
        raise Untold(f"{source}: every test says its level and its type (si#450), and {len(open_)} "
                     f"{'does' if len(open_) == 1 else 'do'} not. Write what is missing here:\n{listed(open_)}\n{CHOICES}", open_)


CHOICES = (f"`{LEVEL}:` is what the test looks at: unit (one building block of the code), component (one component), integration "
           f"(parts that work together), system (the whole product), acceptance (the whole product as its customer sees "
           f"it).\n`{TYPE}:` is one of {', '.join(TYPES)}.\nEither may be a list. A task that tests nothing belongs in "
           f"another group than `test`.")
