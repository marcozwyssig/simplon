"""Every key a kernel reader reads from a manifest, as the PATH of keys it stands at (si#1021).

The census (`test_refusal_census.sections_read`) derives the TOP-LEVEL sections the kernel reads and the firn
coverage test holds `simplon.manifest.Product` to them. A key read INSIDE a section - `ci: gate: paths:` on a
command, `backend:` on an environment, `pages:` under `website:` - passed unseen: si#1021 found most of what
shapes a derived pipeline modelled nowhere. This walk follows the manifest one level further down than the census
does, and on the same rules, so `test_firn_manifest_coverage` can hold every read path to a property.

THE POPULATION IS THE CENSUS'S. The document is born at the census's two seams - `manifest.load(text)` and
`manifest_data()` - and the census's helpers parse every kernel module, resolve every call and read every key
constant. One seam is added, and it is the census's own convention: a function whose FIRST parameter is the
pydantic command spec (`spec: "_CommandSpecModel"`) rules on one command ("`spec` first: the refusal census
records a rule's first argument as the population it rules on"), so its parameter stands at `<command>`, and the
command's keys are the model's fields.

What the walk follows, each step a rule:
  - A path travels by assignment (`raw = spec.ci`, `gate = raw["gate"]`, `x = y or {}`, the first element of
    `context.section(...)`), by iteration (`for name, spec in declared.items()` puts `spec` at `<...>/*`), by
    being handed to a kernel function (its parameter then stands there), and back out of a small helper that
    returns it or a dict literal of it (`environments.matrix_section`).
  - A path stored by keyword into a kernel class's field annotated `object` - a value the loader keeps as
    written for a reader above it, `Environment.servers` (si#881) - is held by that attribute of a parameter
    annotated with the class (`env: Environment` -> `env.servers`).
  - It is READ by `X.get(k)`, `X[k]`, `k in X`, `context.section(X, k, ...)`, an attribute of the command
    spec, and `Model.model_validate(X)`, which reads the model's fields.
  - A binding is seen by a read below it, or by one in a loop around both. Without that,
    `declared = declared.get("kind")` reads its own result back (`runner: kind: kind:`).
  - A key that is not a key - `"${{" in label`, `":" in spec.task`, a string searched - is dropped by its
    spelling: a manifest key is `[A-Za-z_][A-Za-z0-9_-]*`.
  - A function HANDED a path that returns no value is a CHECK, the census's rule: it reads to refuse.

What it cannot see, said rather than discovered: the census's own list (a starred hand-off, a method call
through `self`, a pydantic validator's own reads) and a path deeper than `DEPTH`, which a recursive tree walk
would otherwise grow without end. So the set is a LOWER bound: a read it finds is a read, and
`test_the_walk_finds_the_reads_it_was_built_for` holds that it still finds the ones it was built for.
"""
from __future__ import annotations

import ast
import functools
import re
from pathlib import Path
from typing import NamedTuple

import test_refusal_census as census

#: The command spec seam (see the module docstring).
SPEC_MODEL = "_CommandSpecModel"
COMMAND = "<command>"
#: Every element of a mapping or a list, whatever its key: `cd: environments: <name>:`.
ANY = "*"
#: Paths deeper than this are cut: a recursive tree walk would otherwise grow them without end.
DEPTH = 6
_METHODS = frozenset({"get", "items", "values", "keys", "copy", "pop", "setdefault", "update"})
_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")


class NestedRead(NamedTuple):
    """One read: the path of keys it reads at, where, and whether the function only reads to refuse."""

    path: tuple[str, ...]
    module: str
    function: str
    line: int
    check: bool


def _cut(paths) -> frozenset:
    return frozenset(p for p in paths if len(p) <= DEPTH)


def _is_key(step: str) -> bool:
    return step in (ANY, COMMAND) or bool(_KEY.fullmatch(step))


def _callee(module, called):
    if isinstance(called, ast.Name) and called.id in module.funcs:
        return module.dotted, called.id
    if isinstance(called, ast.Name) and called.id in module.names:
        return module.names[called.id]
    if isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
        imported = module.imports.get(called.value.id)
        if imported:
            return imported, called.attr
    return None


def _fields(klass: ast.ClassDef) -> tuple[str, ...]:
    """The keys a pydantic model reads: `census._model_fields` without a `ClassVar` (the census's own caveat:
    the generated artifact models carry `KIND` and `SHAPES`, which are no key)."""
    return tuple(key for key, statement in zip(census._model_fields(klass),
                                               [s for s in klass.body if isinstance(s, ast.AnnAssign)
                                                and isinstance(s.target, ast.Name)])
                 if "ClassVar" not in ast.unparse(statement.annotation))


@functools.lru_cache(maxsize=None)
def _spec_aliases() -> dict[str, str]:
    """The command spec's attribute -> the key the manifest writes (`with_` is `with`)."""
    klass = census._module(census.LOADER_ENTRY[0]).classes[SPEC_MODEL]
    out: dict[str, str] = {}
    for statement in klass.body:
        if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            alias = [kw.value.value for kw in getattr(statement.value, "keywords", ())
                     if kw.arg == "alias" and isinstance(kw.value, ast.Constant)]
            out[statement.target.id] = alias[0] if alias else statement.target.id
    return out


class _Body:
    """One function's syntax, indexed once: the statements that bind a local, the expressions that may read,
    and where each stands."""

    def __init__(self, function) -> None:
        self.binds: list[ast.AST] = []
        self.nodes: list[ast.AST] = []
        for node in ast.walk(function):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.For, ast.comprehension)):
                self.binds.append(node)
            if isinstance(node, (ast.Call, ast.Subscript, ast.Compare, ast.Attribute)):
                self.nodes.append(node)
        self.after: dict[int, int] = {id(node): ((node.target if isinstance(node, (ast.For, ast.comprehension))
                                                  else node).end_lineno or 0) for node in self.binds}
        self.line: dict[int, int] = {}
        self.loops: dict[int, frozenset[int]] = {}
        loop_kinds = (ast.For, ast.While, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
        stack: list[tuple[ast.AST, int, frozenset[int]]] = [(function, 0, frozenset())]
        while stack:
            node, line, loops = stack.pop()
            line = getattr(node, "lineno", line)
            self.line[id(node)] = line
            self.loops[id(node)] = loops
            inner = loops | {id(node)} if isinstance(node, loop_kinds) else loops
            stack.extend((child, line, inner) for child in ast.iter_child_nodes(node))

    def sees(self, source: object, at: int) -> bool:
        """Is the binding `source` in force where the node `at` stands?"""
        if not isinstance(source, int):
            return True   # handed, or born at the seam
        return self.after[source] < self.line[at] or bool(self.loops[source] & self.loops[at])


@functools.lru_cache(maxsize=None)
def _body(dotted: str, name: str, index: int) -> _Body:
    return _Body(census._module(dotted).funcs[name][index])


class _Flow:
    """The paths each local of one function holds, given what its parameters were handed."""

    def __init__(self, module, function, index: int, handed: dict[str, frozenset] | None) -> None:
        self.module = module
        self.function = function
        self.body = _body(module.dotted, function.name, index)
        #: parameter -> the class its annotation names, last dotted part (`env: "environments.Environment"`)
        self.annotated = _annotated(function)
        self.names = dict(census._string_constants(module))
        for node in self.body.binds:
            if isinstance(node, ast.For) and isinstance(node.target, ast.Name):
                strings = census._strings(node.iter, self.names)
                if strings:
                    self.names[node.target.id] = strings
        # each local's paths BY the statement that bound them, so a read sees only the bindings in force there
        self.env: dict[str, dict[object, frozenset]] = {}
        self.dicts: dict[str, dict[str, frozenset]] = {}
        self.at: int = id(function)
        self.cache: dict[int, frozenset] = {}
        if handed is None:   # the loader: the document is what it parses its text into (the census's rule)
            text = census._positional(function)[0]
            for node in self.body.binds:
                if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                        and any(isinstance(c, ast.Call) and any(isinstance(a, ast.Name) and a.id == text
                                                                 for a in c.args) for c in ast.walk(node.value))):
                    self.env[node.targets[0].id] = {"seam": frozenset({()})}
        else:
            self.env.update({name: {"handed": paths} for name, paths in handed.items()})
        # the keys the kernel writes into a spread of what it read (`{**data, "groups": resolved}`) are its own
        # output, not the manifest's: the census's rule, for the model a spread is validated into
        self.written = {key.value for node in self.body.binds if isinstance(getattr(node, "value", None), ast.Dict)
                        and None in node.value.keys
                        for key in node.value.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)}
        self._settle()

    def _at(self, node) -> None:
        self.at, self.cache = id(node), {}

    def keys(self, node) -> tuple[str, ...]:
        return census._strings(node, self.names)

    def value(self, node) -> frozenset:
        key = id(node)
        if key not in self.cache:
            self.cache[key] = frozenset()   # a cycle answers empty
            self.cache[key] = _cut(self._value(node))
        return self.cache[key]

    def _value(self, node) -> frozenset:
        if isinstance(node, ast.Name):
            return frozenset().union(*(paths for source, paths in self.env.get(node.id, {}).items()
                                       if self.body.sees(source, self.at)))
        if census._is_the_accessor_call(node):
            return frozenset({()})
        if isinstance(node, ast.BoolOp):
            return frozenset().union(*(self.value(v) for v in node.values))
        if isinstance(node, ast.IfExp):
            return self.value(node.body) | self.value(node.orelse)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
            return self.step(node.func.value, node.args[0])
        if isinstance(node, ast.Subscript):
            return self.step(node.value, node.slice)
        if isinstance(node, ast.Attribute) and node.attr not in _METHODS:
            return self.attribute(node)
        if isinstance(node, ast.Call):
            return self.returned(node)[0]
        return frozenset()

    def attribute(self, node: ast.Attribute) -> frozenset:
        """An attribute of the command spec is the key its field reads; a field the loader keeps as written
        (`_CARRIED`), read off a parameter annotated with its class, holds what was stored in it."""
        carried = frozenset()
        if isinstance(node.value, ast.Name) and node.value.id in self.annotated:
            carried = _CARRIED.get((self.annotated[node.value.id], node.attr), frozenset())
        return frozenset(p + (_spec_aliases().get(node.attr, node.attr),)
                         for p in self.value(node.value) if p == (COMMAND,)) | carried

    def carries(self) -> None:
        """Record what this function stores, by keyword, into a field the loader keeps as written."""
        for node in self.body.nodes:
            if isinstance(node, ast.Call):
                klass, fields = _kept_as_written(self.module, node.func)
                for keyword in node.keywords:
                    if keyword.arg in fields:
                        self._at(node)
                        paths = self.value(keyword.value)
                        if paths:
                            field = (klass, keyword.arg)
                            _CARRIED[field] = _CARRIED.get(field, frozenset()) | paths

    def step(self, base_node, key_node) -> frozenset:
        base = self.value(base_node)
        if base:
            return frozenset(p + (k,) for p in base for k in self.keys(key_node))
        table = self.dict_of(base_node)
        if table is not None:
            return frozenset().union(*(table.get(k, frozenset()) for k in self.keys(key_node)))
        return frozenset()

    def dict_of(self, node):
        if isinstance(node, ast.Name):
            return self.dicts.get(node.id)
        if isinstance(node, ast.Call):
            return self.returned(node)[1]
        return None

    def handed(self, call) -> tuple[dict[int, frozenset], dict[str, frozenset]]:
        positions = {i: self.value(a) for i, a in enumerate(call.args)}
        keywords = {k.arg: self.value(k.value) for k in call.keywords if k.arg}
        return ({i: v for i, v in positions.items() if v}, {k: v for k, v in keywords.items() if v})

    def returned(self, call):
        """What a kernel function hands back when handed a path: the paths it returns, or the dict literal of
        paths it returns (`environments.matrix_section`)."""
        positions, keywords = self.handed(call)
        target = _callee(self.module, call.func) if positions or keywords else None
        if target is None:
            return frozenset(), None
        out, table = frozenset(), None
        module = census._module(target[0])
        for index, callee in enumerate(module.funcs.get(target[1], [])):
            params = _params(callee, positions, keywords)
            if params:
                paths, got = _summary(target[0], target[1], index, params)
                out |= paths
                table = got if got is not None else table
        return out, table

    def bind(self, name: str, paths: frozenset, source: object) -> bool:
        paths = _cut(paths)
        held = self.env.setdefault(name, {})
        if paths and not paths <= held.get(source, frozenset()):
            held[source] = held.get(source, frozenset()) | paths
            return True
        return False

    def _settle(self) -> None:
        grew = True
        while grew:
            grew = False
            for node in self.body.binds:
                self._at(node)
                if isinstance(node, (ast.For, ast.comprehension)):
                    grew |= self._iterate(node.target, node.iter, id(node))
                    continue
                target = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else (
                    node.target if isinstance(node, ast.AnnAssign) else None)
                if target is None or node.value is None:
                    continue
                if (isinstance(target, ast.Tuple) and isinstance(node.value, ast.Call)
                        and census._is_the_section_walk(node.value.func, self.module) and node.value.args
                        and isinstance(target.elts[0], ast.Name)):
                    steps = [self.keys(a) for a in node.value.args[1:]]
                    if all(len(s) == 1 for s in steps):
                        grew |= self.bind(target.elts[0].id, frozenset(
                            p + tuple(s[0] for s in steps) for p in self.value(node.value.args[0])), id(node))
                    continue
                if isinstance(target, ast.Name):
                    grew |= self.bind(target.id, self.value(node.value), id(node))
                    table = self.dict_of(node.value)
                    if table is not None and target.id not in self.dicts:
                        self.dicts[target.id] = table
                        grew = True
        self._at(self.function)

    def _iterate(self, target, it, source) -> bool:
        if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr == "items":
            if isinstance(target, ast.Tuple) and len(target.elts) == 2 and isinstance(target.elts[1], ast.Name):
                return self.bind(target.elts[1].id, frozenset(p + (ANY,) for p in self.value(it.func.value)), source)
            return False
        if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr == "values":
            if isinstance(target, ast.Name):
                return self.bind(target.id, frozenset(p + (ANY,) for p in self.value(it.func.value)), source)
            return False
        if isinstance(target, ast.Name):
            return self.bind(target.id, frozenset(p + (ANY,) for p in self.value(it)), source)
        return False

    def reads(self, check: bool) -> list[NestedRead]:
        out: list[NestedRead] = []
        where = (self.module.dotted, self.function.name)
        for node in self.body.nodes:
            self._at(node)
            got: frozenset = frozenset()
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
                    and node.args and self.value(node.func.value)):
                got = self.step(node.func.value, node.args[0])
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr == "model_validate" and isinstance(node.func.value, ast.Name)
                  and self.module.is_model(node.func.value.id) and node.args):
                got = frozenset(p + (field,) for p in self.value(node.args[0])
                                for field in _fields(self.module.classes[node.func.value.id])
                                if field not in self.written)
            elif isinstance(node, ast.Subscript) and self.value(node.value):
                got = self.step(node.value, node.slice)
            elif isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)):
                got = frozenset(p + (k,) for p in self.value(node.comparators[0]) for k in self.keys(node.left))
            elif isinstance(node, ast.Attribute) and node.attr not in _METHODS:
                got = self.attribute(node)
            elif isinstance(node, ast.Call) and census._is_the_section_walk(node.func, self.module) and node.args:
                steps = [self.keys(a) for a in node.args[1:]]
                if all(len(s) == 1 for s in steps):
                    got = frozenset(p + tuple(s[0] for s in steps[:i + 1])
                                    for p in self.value(node.args[0]) for i in range(len(steps)))
            out.extend(NestedRead(p, *where, node.lineno, check) for p in got if all(map(_is_key, p)))
        return out

    def handoffs(self):
        """(callee module, callee name, {parameter: paths}) for every call handed a path."""
        for node in self.body.nodes:
            if not isinstance(node, ast.Call) or census._is_the_section_walk(node.func, self.module):
                continue
            self._at(node)
            positions, keywords = self.handed(node)
            if not (positions or keywords):
                continue
            target = _callee(self.module, node.func)
            if target is None:
                continue
            for callee in census._module(target[0]).funcs.get(target[1], []):
                params = _params(callee, positions, keywords)
                if params:
                    yield target[0], target[1], params


def _params(callee, positions, keywords) -> dict[str, frozenset]:
    positional = census._positional(callee)
    every = {*positional, *(p.arg for p in callee.args.kwonlyargs)}
    out = {positional[i]: paths for i, paths in positions.items() if i < len(positional)}
    out.update({k: paths for k, paths in keywords.items() if k in every})
    return out


_SUMMARIES: dict = {}

#: (class name, field) -> the paths a kernel class was constructed with in a field annotated `object`: a manifest
#: value the loader keeps as written for a reader above it (`Environment.servers`, read by
#: `devservers.parse_servers`). Only a parameter ANNOTATED with the class holds them: matched by attribute name
#: alone, a carried `env` or `name` would smear false reads over the whole walk (measured in PR #1050's review).
#: A reader that takes the object from an unannotated local is not seen; `DevServersBackend.deploy` is annotated.
_CARRIED: dict[tuple[str, str], frozenset] = {}

#: Rounds of the walk before `nested_reads` gives up rather than hang.
_ROUNDS = 10


def _annotated(function) -> dict[str, str]:
    args = function.args
    return {a.arg: ast.unparse(a.annotation).strip("'\"").rpartition(".")[2]
            for a in (*args.posonlyargs, *args.args, *args.kwonlyargs) if a.annotation is not None}


def _kept_as_written(module, called) -> tuple[str, frozenset[str]]:
    """The kernel class `called` names and its fields annotated `object`; no fields when it names no class."""
    if not isinstance(called, ast.Name):
        return "", frozenset()
    if called.id in module.classes:
        klass = module.classes[called.id]
    elif called.id in module.names:
        dotted, name = module.names[called.id]
        klass = census._module(dotted).classes.get(name)
    else:
        return "", frozenset()
    if klass is None:
        return "", frozenset()
    return klass.name, frozenset(s.target.id for s in klass.body if isinstance(s, ast.AnnAssign)
                                 and isinstance(s.target, ast.Name)
                                 and ast.unparse(s.annotation).strip("'\"") == "object")


def _summary(dotted: str, name: str, index: int, params: dict[str, frozenset]):
    """What one helper returns when handed these paths, computed once."""
    key = (dotted, name, index, frozenset(params.items()))
    if key not in _SUMMARIES:
        _SUMMARIES[key] = (frozenset(), None)  # a recursive helper answers empty
        module = census._module(dotted)
        function = module.funcs[name][index]
        flow = _Flow(module, function, index, params)
        paths, table = frozenset(), None
        for node in ast.walk(function):
            if isinstance(node, ast.Return) and node.value is not None:
                flow._at(node)
                if isinstance(node.value, ast.Dict):
                    table = dict(table or {})
                    for k, v in zip(node.value.keys, node.value.values):
                        if isinstance(k, ast.Constant) and isinstance(k.value, str):
                            table[k.value] = table.get(k.value, frozenset()) | flow.value(v)
                else:
                    paths |= flow.value(node.value)
        _SUMMARIES[key] = (paths, table)
    return _SUMMARIES[key]


@functools.lru_cache(maxsize=None)
def nested_reads() -> tuple[NestedRead, ...]:
    """Every read of the manifest by key, as the path from the document (or from `<command>`) down.

    In rounds: a round that stores a path into a field kept as written (`_CARRIED`) learns it only where it
    constructs the class, so every reader of that field is walked again in the next, until none grows."""
    _CARRIED.clear()
    # It settles: `_CARRIED` only grows, each value is a set of paths cut at DEPTH over the finite keys the
    # kernel's source spells, so a round that adds nothing comes. `_ROUNDS` is the verdict if it ever does not.
    for _ in range(_ROUNDS):
        before = dict(_CARRIED)
        _SUMMARIES.clear()
        reads = _walk()
        if _CARRIED == before:
            return reads
    raise RuntimeError(f"nested_reads did not settle in {_ROUNDS} rounds; `_CARRIED` still grows: {sorted(_CARRIED)}")


def _walk() -> tuple[NestedRead, ...]:
    state: dict[tuple[str, str], dict[str, frozenset]] = {}
    pending: set[tuple[str, str]] = set()

    def hand(dotted: str, name: str, params: dict[str, frozenset]) -> None:
        current = state.setdefault((dotted, name), {})
        grew = not current and (dotted, name) not in pending
        for param, paths in params.items():
            paths = _cut(paths)
            if not paths <= current.get(param, frozenset()):
                current[param] = current.get(param, frozenset()) | paths
                grew = True
        if grew:
            pending.add((dotted, name))

    reads: list[NestedRead] = []
    loader = census._module(census.LOADER_ENTRY[0])
    # the command's own keys: the fields of the model the loader validates each command into
    reads += [NestedRead((COMMAND, field), loader.dotted, SPEC_MODEL, loader.classes[SPEC_MODEL].lineno, False)
              for field in _fields(loader.classes[SPEC_MODEL])]
    for dotted in census._kernel_modules():
        module = census._module(dotted)
        for name, functions in module.funcs.items():
            for function in functions:
                first = function.args.args[:1]
                if (first and isinstance(first[0].annotation, ast.Constant)
                        and first[0].annotation.value == SPEC_MODEL):
                    hand(dotted, name, {first[0].arg: frozenset({(COMMAND,)})})
                elif census._calls_the_accessor(function) or any(
                        isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and (_annotated(function).get(node.value.id), node.attr) in _CARRIED
                        for node in ast.walk(function)):
                    hand(dotted, name, {})
    for index, function in enumerate(loader.funcs.get(census.LOADER_ENTRY[1], [])):
        flow = _Flow(loader, function, index, None)
        reads += flow.reads(False)
        for target in flow.handoffs():
            hand(*target)
    while pending:
        dotted, name = pending.pop()
        module = census._module(dotted)
        handed = state[(dotted, name)]
        for index, function in enumerate(module.funcs.get(name, [])):
            flow = _Flow(module, function, index, dict(handed))
            reads += flow.reads(bool(handed) and not census._returns_a_value(function))
            flow.carries()
            for target in flow.handoffs():
                hand(*target)
    return tuple(sorted(set(reads)))


# --- the model the reads are held to ----------------------------------------------------------------------

M2 = Path(__file__).resolve().parents[1] / "firn" / "model" / "simplon"
PRODUCT = "simplon.manifest.Product"
COMMAND_BASE = "simplon.pipeline.Command"
ARTIFACT = "simplon.pipeline.Artifact"
#: Beside the groups an area holds, the Product's own structure stands under it (`cd: environments:`).
AREAS = ("ci", "cd", "support")


class Property(NamedTuple):
    kind: str      # Attribute, Composition, Association, SelectorRelation
    range: str     # the range's full name
    many: bool     # 0..N or 1..N


_CLASS = re.compile(r"^(\w+) typeOf firn\.core\.Class extends ([\w.]+) \{(|\n.*?^)\}", re.MULTILINE | re.DOTALL)
_PROPERTY = re.compile(r"property (\w+) typeOf firn\.core\.(\w+)(?: extends [\w.]+)? \{(.*?)\}", re.DOTALL)


@functools.lru_cache(maxsize=None)
def model_classes() -> dict[str, tuple[str, dict[str, Property]]]:
    """Every class of the M2: full name -> (the class it extends, its own properties)."""
    out: dict[str, tuple[str, dict[str, Property]]] = {}
    for path in sorted(M2.rglob("*.firn")):
        text = path.read_text(encoding="utf-8")
        package = re.search(r"^package ([\w.]+)", text, re.MULTILINE)
        assert package, f"{path} declares no package"
        for name, base, body in _CLASS.findall(text):
            props: dict[str, Property] = {}
            for pname, kind, pbody in _PROPERTY.findall(body):
                rng = re.search(r"range = ([\w.]+)", pbody)
                card = re.search(r"subjectCardinality = (\S+)", pbody)
                assert rng and card, f"{path}: property {pname} without range or cardinality"
                props[pname] = Property(kind, rng.group(1), card.group(1).endswith("N"))
            out[f"{package.group(1)}.{name}"] = (base, props)
    assert PRODUCT in out and COMMAND_BASE in out, "the M2 reader found neither Product nor Command"
    return out


@functools.lru_cache(maxsize=None)
def artifact_field_keys() -> frozenset[str]:
    """The keys the vocabulary gives an `artifacts:` entry beyond its class (si#344 B2: ArtifactField.key)."""
    text = (M2 / "vocabulary" / "kinds.firn").read_text(encoding="utf-8")
    return frozenset(re.findall(r"typeOf simplon\.pipeline\.ArtifactField \{\s*key = \"([^\"]+)\"", text))


def _ancestors(model, cls: str) -> list[str]:
    out = []
    while cls in model:
        out.append(cls)
        cls = model[cls][0]
    return out


def _with_subclasses(model, roots: set[str]) -> set[str]:
    """A range admits its subclasses: `Command.ci`'s CiSection is a CiVariant on a leaf, a CiRelease on a release."""
    found = set(roots)
    grew = True
    while grew:
        grew = False
        for name, (base, _) in model.items():
            if base in found and name not in found:
                found.add(name)
                grew = True
    return found


def _props(model, classes: set[str]) -> dict[str, list[Property]]:
    out: dict[str, list[Property]] = {}
    for cls in classes:
        for ancestor in _ancestors(model, cls):
            for name, prop in model[ancestor][1].items():
                out.setdefault(name, []).append(prop)
    return out


def _mangle(step: str) -> str:
    out = re.sub(r"[^A-Za-z0-9_]", "_", step)
    return f"_{out}" if out[:1].isdigit() else out


def unmodelled(path: tuple[str, ...], model=None, field_keys=None) -> str | None:
    """Why `path` has no property in the model, or None when each step it takes has one.

    From `Product` (or every Command class for `<command>`), each key must be a property, spelt as `mangle`
    spells a manifest name, of the class reached so far or of a subclass. A Composition steps into its range;
    an Attribute or an Association ends the walk, since what is below it is a value or a name the model does
    not structure. `*` is an element: of the 0..N property just taken, or of the class's 0..N Composition (the
    entries of a mapping keyed by name, as `carriers:`). An `artifacts:` entry also takes every key the
    vocabulary gives a kind (ArtifactField)."""
    model = model_classes() if model is None else model
    field_keys = artifact_field_keys() if field_keys is None else field_keys
    if path[0] == COMMAND:
        classes, steps = _with_subclasses(model, {COMMAND_BASE}), path[1:]
    else:
        classes, steps = {PRODUCT}, path
    many = False
    for at, step in enumerate(steps):
        here = ", ".join(sorted(classes))
        if step == ANY:
            if many:
                many = False
                continue
            entries = {p.range for props in _props(model, classes).values() for p in props
                       if p.kind == "Composition" and p.many}
            if not entries:
                return f"`{'/'.join(path)}`: {here} holds no entries for `*`"
            classes, many = _with_subclasses(model, entries), False
            continue
        found = _props(model, classes).get(_mangle(step), [])
        if not found:
            if any(ARTIFACT in _ancestors(model, cls) for cls in classes) and step in field_keys:
                return None
            return f"`{'/'.join(path)}`: no property `{_mangle(step)}` on {here}"
        if at == 0 and classes == {PRODUCT} and step in AREAS:
            continue
        if any(p.kind != "Composition" for p in found):
            return None
        classes, many = _with_subclasses(model, {p.range for p in found}), any(p.many for p in found)
    return None
