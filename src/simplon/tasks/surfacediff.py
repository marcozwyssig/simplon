"""The promised Python surface between two refs: what `release:notes` asks a releaser to check (si#1062).

WHY. si#889 changed `simplon.adapters.labhost.parse_colima_resources` from a tuple to a `VmSize` and
removed `warn_if_vm_underprovisioned`, and the 0.54.0 notes said neither; netctl broke on macOS. The
modules a product may import are declared, in `simplon.cli.surface.LIBRARY`; the names inside them are
not, and nothing compared them between releases. This does, and `release:notes` PRINTS the result. It
refuses nothing and changes no exit code (Marco, 2026-12-11, option 3 of si#1062): a signature diff does
not see behaviour (`None` turning into a raise passes it), so it is a list to read, not a verdict.

WHAT IS LISTED. For every module in `LIBRARY` at the earlier ref: the module itself when it is gone or
no longer promised, and each public top-level name (function, class, value, or a name re-exported from
another kernel module) that was removed, changed kind, changed its return annotation, or changed an
existing parameter (removed, renamed, moved, kind, annotation, lost its default), plus a new REQUIRED
parameter or field. Additive changes - a new name, a new parameter or field with a default, a new base -
are not listed. Annotations are compared as source text.

THREE OUTCOMES, EACH ITS OWN VALUE, because an empty list must mean "nothing changed" and never "could not
look" (CLAUDE.md, the recurring defect): `Diff` (computed; `unread` names every module that could not be
read, beside the list), `Absent` (this repository tracks no `simplon/cli/surface.py`: a product's release,
which promises no Python surface), `Unknown` (there is a surface and the diff could not be computed).

`release:notes` runs from the kernel IMAGE in CI, whose own `surface` is the pinned release, not the tree
being released: so `LIBRARY` is read out of each ref with `ast`, never imported.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from simplon.tasks import gitops

#: The package (`simplon`): what an absolute import has to start with to be the kernel's.
PACKAGE = __name__.split(".")[0]
#: Where the promise lives, as a path below a source root: `simplon.cli.surface`'s file. Spelled, not
#: derived from the module, because `tasks` may not import `cli` (si#390's layers);
#: `test_surfacediff.py` holds it to the real module's path.
SURFACE_FILE = f"{PACKAGE}/cli/surface.py"


@dataclass(frozen=True)
class Change:
    """One promised name a caller may break on, and how."""
    name: str
    what: tuple[str, ...]


@dataclass(frozen=True)
class Diff:
    start: str
    end: str
    changes: tuple[Change, ...]
    #: Modules that could not be read at one of the refs, each with why. Non-empty means the list is
    #: partial, and `lines` says so before anything else.
    unread: tuple[str, ...]


@dataclass(frozen=True)
class Absent:
    """No promised surface in this repository."""
    end: str


@dataclass(frozen=True)
class Unknown:
    """A promised surface, and no diff of it."""
    reason: str


class _Unreadable(Exception):
    pass


# --- reading a ref -----------------------------------------------------------------------------------

class _Ref:
    """The package's files at one ref, read through git and parsed on demand."""

    def __init__(self, root: Path, ref: str, package_dir: str) -> None:
        self.root, self.ref, self.package_dir = root, ref, package_dir
        listing = gitops.git(root, "ls-tree", "-r", "--name-only", ref, "--", package_dir)
        if not listing.ok:
            raise _Unreadable(f"`git ls-tree {ref}` failed (rc={listing.rc}): "
                              f"{(listing.err or '').strip() or 'no output'}")
        self.files = frozenset(line.strip() for line in (listing.out or "").splitlines() if line.strip())
        self._trees: dict[str, ast.Module] = {}

    def module_path(self, module: str) -> str | None:
        """`adapters.labhost` -> its file at this ref, or None when the ref has no such module."""
        base = f"{self.package_dir}/{module.replace('.', '/')}" if module else self.package_dir
        for candidate in (f"{base}.py", f"{base}/__init__.py"):
            if candidate in self.files:
                return candidate
        return None

    def tree(self, path: str) -> ast.Module:
        if path not in self._trees:
            shown = gitops.git(self.root, "show", f"{self.ref}:{path}")
            if not shown.ok:
                raise _Unreadable(f"`git show {self.ref}:{path}` failed (rc={shown.rc})")
            try:
                self._trees[path] = ast.parse(shown.out or "")
            except SyntaxError as exc:
                raise _Unreadable(f"does not parse (line {exc.lineno})") from exc
        return self._trees[path]

    def library(self, surface_path: str) -> frozenset[str]:
        try:
            tree = self.tree(surface_path)
        except _Unreadable as exc:
            raise _Unreadable(f"{surface_path} at {self.ref}: {exc}") from exc
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "LIBRARY"
                                                    for t in node.targets):
                return frozenset(n.value for n in ast.walk(node.value)
                                 if isinstance(n, ast.Constant) and isinstance(n.value, str))
        raise _Unreadable(f"{surface_path} at {self.ref} has no `LIBRARY =`")


# --- what a name looks like to a caller --------------------------------------------------------------

@dataclass(frozen=True)
class _Param:
    name: str
    kind: str       # "positional-only", "positional", "keyword-only", "*args", "**kwargs"
    position: int   # among the positional ones; -1 otherwise
    annotation: str
    default: bool


@dataclass(frozen=True)
class _Function:
    params: tuple[_Param, ...]
    returns: str


@dataclass(frozen=True)
class _Class:
    bases: tuple[str, ...]
    fields: tuple[_Param, ...]
    methods: tuple[tuple[str, _Function], ...]


@dataclass(frozen=True)
class _Value:
    pass


@dataclass(frozen=True)
class _Unresolved:
    """A re-export whose source could not be read: no shape, and never compared (the reason is in
    `unread`, so the outcome cannot come out as "nothing changed")."""


_Shape = _Function | _Class | _Value | _Unresolved


def _text(node: ast.expr | None) -> str:
    """An annotation as source text; a quoted one (`'Size | None'`) reads as its contents, so quoting alone
    is no change."""
    if node is None:
        return "(none)"
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return ast.unparse(ast.parse(node.value, mode="eval").body)
        except SyntaxError:
            return node.value
    return ast.unparse(node)


def _function(node: ast.FunctionDef | ast.AsyncFunctionDef, *, method: bool = False) -> _Function:
    args = node.args
    positional = [*args.posonlyargs, *args.args]
    if method and positional:
        positional = positional[1:]
    defaults_from = len(positional) - len(args.defaults)
    params: list[_Param] = []
    for index, arg in enumerate(positional):
        kind = "positional-only" if arg in args.posonlyargs else "positional"
        params.append(_Param(arg.arg, kind, index, _text(arg.annotation), index >= defaults_from))
    if args.vararg is not None:
        params.append(_Param(f"*{args.vararg.arg}", "*args", -1, _text(args.vararg.annotation), True))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        params.append(_Param(arg.arg, "keyword-only", -1, _text(arg.annotation), default is not None))
    if args.kwarg is not None:
        params.append(_Param(f"**{args.kwarg.arg}", "**kwargs", -1, _text(args.kwarg.annotation), True))
    return _Function(tuple(params), _text(node.returns))


def _class(node: ast.ClassDef) -> _Class:
    fields: list[_Param] = []
    methods: list[tuple[str, _Function]] = []
    for item in node.body:
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) \
                and not item.target.id.startswith("_"):
            fields.append(_Param(item.target.id, "field", -1, _text(item.annotation), item.value is not None))
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and (not item.name.startswith("_") or item.name in ("__init__", "__call__")):
            static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in item.decorator_list)
            methods.append((item.name, _function(item, method=not static)))
    return _Class(tuple(_text(b) for b in node.bases), tuple(fields), tuple(methods))


def _names(ref: _Ref, module: str, unread: list[str], depth: int = 0) -> dict[str, tuple[_Shape, str]]:
    """The public top-level names of `module` at `ref`, each with the `module.name` that defines it. A name
    imported from another kernel module is the module's name too (it is importable from here), shaped as
    its definition there; when that module cannot be read the name is `_Unresolved` and `unread` says why."""
    path = ref.module_path(module)
    if path is None:
        raise _Unreadable("no such module")
    found: dict[str, tuple[_Shape, str]] = {}
    for node in ref.tree(path).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            found[node.name] = (_function(node), f"{module}.{node.name}")
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            found[node.name] = (_class(node), f"{module}.{node.name}")
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    found[target.id] = (_Value(), f"{module}.{target.id}")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module \
                and node.module.split(".")[0] == PACKAGE and depth < 5:
            source = node.module.split(".", 1)[1] if "." in node.module else ""
            for alias in node.names:
                name = alias.asname or alias.name
                if name.startswith("_") or alias.name == "*":
                    continue
                if ref.module_path(f"{source}.{alias.name}".strip(".")) is not None:
                    continue  # a module, not a name: modules are `LIBRARY`'s business
                try:
                    defined = _names(ref, source, unread, depth + 1).get(alias.name)
                except _Unreadable as exc:
                    unread.append(f"{module} re-exports `{alias.name}` from {source}, which could not be read "
                                  f"at {ref.ref}: {exc}")
                    defined = (_Unresolved(), f"{source}.{alias.name}")
                if defined is None:
                    unread.append(f"{module} re-exports `{alias.name}` from {source}, which defines it in no "
                                  f"top-level statement this reads at {ref.ref}")
                    defined = (_Unresolved(), f"{source}.{alias.name}")
                found[name] = defined
    return found


# --- comparing ---------------------------------------------------------------------------------------

def _kind(shape: _Shape) -> str:
    return {_Function: "a function", _Class: "a class", _Value: "a value", _Unresolved: "unread"}[type(shape)]


def _params(old: tuple[_Param, ...], new: tuple[_Param, ...], noun: str = "parameter") -> list[str]:
    said: list[str] = []
    by_name = {p.name: p for p in new}
    for before in old:
        after = by_name.get(before.name)
        if after is None:
            said.append(f"{noun} `{before.name}` removed")
            continue
        if after.kind != before.kind:
            said.append(f"`{before.name}` is {after.kind} now, was {before.kind}")
        elif after.position != before.position:
            said.append(f"`{before.name}` moved from position {before.position + 1} to {after.position + 1}")
        if after.annotation != before.annotation:
            said.append(f"`{before.name}` is `{after.annotation}`, was `{before.annotation}`")
        if before.default and not after.default:
            said.append(f"{noun} `{before.name}` lost its default")
    known = {p.name for p in old}
    for after in new:
        if after.name not in known and not after.default:
            said.append(f"new required {noun} `{after.name}`")
    return said


def _function_changes(old: _Function, new: _Function) -> list[str]:
    said = _params(old.params, new.params)
    if new.returns != old.returns:
        said.insert(0, f"returns `{new.returns}`, was `{old.returns}`")
    return said


def _changes(old: _Shape, new: _Shape) -> list[str]:
    if isinstance(old, _Unresolved) or isinstance(new, _Unresolved):
        return []  # nothing to compare; `unread` carries it
    if type(old) is not type(new):
        return [f"was {_kind(old)}, is {_kind(new)}"]
    if isinstance(old, _Function) and isinstance(new, _Function):
        return _function_changes(old, new)
    if isinstance(old, _Class) and isinstance(new, _Class):
        said = [f"no longer a subclass of `{base}`" for base in old.bases if base not in new.bases]
        said += _params(old.fields, new.fields, noun="field")
        methods = dict(new.methods)
        for name, before in old.methods:
            after = methods.get(name)
            if after is None:
                said.append(f"method `{name}` removed")
            else:
                said += [f"method `{name}` {line}" for line in _function_changes(before, after)]
        return said
    return []


def _surface_path(root: Path, ref: str) -> str | None:
    listing = gitops.git(root, "ls-tree", "-r", "--name-only", ref)
    if not listing.ok:
        raise _Unreadable(f"`git ls-tree {ref}` failed (rc={listing.rc}): "
                          f"{(listing.err or '').strip() or 'no output'}")
    hits = [line.strip() for line in (listing.out or "").splitlines()
            if line.strip() == SURFACE_FILE or line.strip().endswith("/" + SURFACE_FILE)]
    if len(hits) > 1:
        raise _Unreadable(f"more than one {SURFACE_FILE} at {ref}: {', '.join(hits)}")
    return hits[0] if hits else None


def _package_dir(surface_path: str) -> str:
    return str(PurePosixPath(surface_path).parents[len(SURFACE_FILE.split("/")) - 2])


def diff(root: Path, start: str, end: str) -> Diff | Absent | Unknown:
    """The promised surface between `start` (the previous tag, "" for none) and `end`."""
    try:
        surface_path = _surface_path(root, end)
    except _Unreadable as exc:
        return Unknown(str(exc))
    if surface_path is None:
        return Absent(end)
    if not start:
        return Unknown("no earlier vX.Y.Z tag to compare with")
    try:
        # Asked at each ref: the package may have moved between them (si#1366).
        earlier_path = _surface_path(root, start)
        if earlier_path is None:
            return Unknown(f"no {SURFACE_FILE} tracked at {start}")
        before, after = _Ref(root, start, _package_dir(earlier_path)), _Ref(root, end, _package_dir(surface_path))
        promised_before, promised_after = before.library(earlier_path), after.library(surface_path)
    except _Unreadable as exc:
        return Unknown(str(exc))
    # One entry per DEFINITION: a class re-exported by four promised modules is one thing to check, named
    # where it is defined when that module is promised, else at the first promised module that has it.
    # Keyed by the definition at BOTH refs: a re-export that now points elsewhere is a change of its own.
    listed: dict[tuple[str, str], tuple[str, list[str], tuple[str, ...]]] = {}
    changes: list[Change] = []
    unread: list[str] = []
    for module in sorted(promised_before):
        dotted = f"{PACKAGE}.{module}"
        if after.module_path(module) is None:
            changes.append(Change(dotted, ("module removed",)))
            continue
        if module not in promised_after:
            changes.append(Change(dotted, (f"no longer in `LIBRARY` ({surface_path})",)))
            continue
        try:
            old = _names(before, module, unread)
        except _Unreadable as exc:
            unread.append(f"{module} at {start}: {exc}")
            continue
        try:
            new = _names(after, module, unread)
        except _Unreadable as exc:
            unread.append(f"{module} at {end}: {exc}")
            continue
        for name, (shape, origin) in sorted(old.items()):
            if name not in new:
                changes.append(Change(f"{dotted}.{name}", ("removed",)))
            elif said := _changes(shape, new[name][0]):
                here, key = f"{dotted}.{name}", (origin, new[name][1])
                if key not in listed:
                    listed[key] = (here, [], tuple(said))
                elif origin == f"{module}.{name}":
                    first, also, what = listed[key]
                    listed[key] = (here, [first, *also], what)
                else:
                    listed[key][1].append(here)
    for here, also, what in listed.values():
        name = here + (f" (also importable from {', '.join(n.rsplit('.', 1)[0] for n in sorted(also))})"
                       if also else "")
        changes.append(Change(name, what))
    changes.sort(key=lambda change: change.name)
    return Diff(start, end, tuple(changes), tuple(dict.fromkeys(unread)))


def lines(outcome: Diff | Absent | Unknown) -> list[tuple[str, str]]:
    """What `release:notes` prints, as (`log` level, text) pairs."""
    if isinstance(outcome, Absent):
        return [("info", f"no promised Python surface here (no {SURFACE_FILE} tracked at {outcome.end}): "
                         f"no surface list")]
    if isinstance(outcome, Unknown):
        return [("warn", f"could not compute the promised Python surface's changes: {outcome.reason}. "
                         f"this is not \"nothing changed\"; compare by hand")]
    span = f"{outcome.start}..{outcome.end}"
    said = [("warn", f"could not look at {entry}") for entry in outcome.unread]
    if not outcome.changes:
        if not outcome.unread:
            said.append(("ok", f"promised Python surface {span}: no removed or changed name "
                               f"(additive changes are not listed)"))
        else:
            said.append(("warn", f"promised Python surface {span}: no removed or changed name in the modules "
                                 f"that could be read"))
        return said
    said.append(("warn", f"promised Python surface {span}: {len(outcome.changes)} name(s) to check against "
                         f"the notes (removed, or a return type or existing parameter changed):"))
    said += [("warn", f"  {change.name}: {'; '.join(change.what)}") for change in outcome.changes]
    return said
