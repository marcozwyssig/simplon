"""Which files `build:library` packs: those git tracks, and of the product's code the modules a command imports (si#1149).

A FOLDER HOLDS MORE THAN A COMMAND NEEDS: a `.env`, tests, the code of the lab. So the code is found from the command's
module along its imports, those inside functions too, into every package of the product. WHAT THIS DOES NOT SEE is a
module loaded by its name and a file read through the module's own path. Starting the library once finds only what is
loaded at the start, so each place in the code that may do either is said with its line.

A package from PyPI is not packed: it is installed at the version `requirements.txt` names.
"""
from __future__ import annotations

import ast
import importlib.util
from collections.abc import Iterator
from pathlib import Path

from simplon.kernel import log
from simplon.manifest import context
from simplon.tasks import gitops


def tracked(root: Path) -> frozenset[str]:
    """Every file git tracks below `root`, relative to it."""
    listed = gitops.git(root, "ls-files", "-z")
    if not listed.ok or "\ufffd" in listed.out:
        raise context.TaskRefused(f"git could not say which files it tracks in {root}, and only those are packed: "
                                  f"{listed.err.strip() or 'a name is not UTF-8'}")
    return frozenset(name for name in listed.out.split("\0") if name)


def taken(root: Path, known: frozenset[str], path: Path) -> Path:
    """`path`, when it is a file git tracks, and a link only when it leads to one; a refusal otherwise."""
    name = path.relative_to(root).as_posix()
    if name not in known:
        raise context.TaskRefused(f"git does not track {name}, and only what it tracks is packed. Add it with `git add`")
    if path.is_symlink():
        target = path.resolve()
        inside = target.relative_to(root.resolve()).as_posix() if target.is_relative_to(root.resolve()) else ""
        if inside not in known:
            raise context.TaskRefused(f"{name} is a link to something that is no file git tracks in this repository, so it "
                                      f"is not packed. Put the file itself there")
    if not path.is_file():
        raise context.TaskRefused(f"git tracks {name}, and it is no file here")
    return path


def imported(root: Path, known: frozenset[str], modules: list[str]) -> dict[str, Path]:
    """The files of `modules` and of every module of the product they import, by their place in the wheel."""
    out: dict[str, Path] = {}
    waiting = list(modules)
    seen: set[str] = set()
    while waiting:
        module = waiting.pop()
        if module in seen:
            continue
        seen.add(module)
        found = list(_files(root, module))
        if module in modules and not (found and found[-1][0] == module):
            raise context.TaskRefused(f"the module {module} of a command's `impl:` was not found in this product")
        for name, path in found:
            place = name.replace(".", "/") + ("/__init__.py" if path.name == "__init__.py" else ".py")
            if place not in out:
                out[place] = taken(root, known, path)
                waiting += _imports(name, path, path.relative_to(root).as_posix())
    return dict(sorted(out.items()))


def _files(root: Path, module: str) -> Iterator[tuple[str, Path]]:
    """The files that load `module`: the `__init__.py` of each package on the way and its own; none for a module that is
    not the product's. A name that is no module, as the last word of `from a import b` may be, ends the way."""
    top, *rest = module.split(".")
    try:
        spec = importlib.util.find_spec(top)
    except (ImportError, ValueError):
        return
    if spec is None or top == "simplon":
        return
    places = [Path(place) for place in spec.submodule_search_locations or ()]
    at = places[0] if places else Path(str(spec.origin))
    if not at.is_absolute() or not at.is_relative_to(root) or "site-packages" in at.parts:
        return
    if not places:
        yield top, at
        return
    name = top
    for word in [*rest, ""]:
        if (at / "__init__.py").is_file():
            yield name, at / "__init__.py"
        if not word:
            return
        name = f"{name}.{word}"
        if (at / f"{word}.py").is_file() and not (at / word / "__init__.py").is_file():
            yield name, at / f"{word}.py"
            return
        at = at / word
        if not at.is_dir():
            return


def _imports(module: str, path: Path, shown: str) -> list[str]:
    """Every name `path` imports, as an absolute module name; `from a import b` gives `a` and `a.b`. What may load a module
    or a file in another way is said, with `shown` and its line."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=path.name)
    except (SyntaxError, ValueError) as error:
        raise context.TaskRefused(f"{path.name} of a packed command cannot be read as Python: {error}") from error
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [one.name for one in node.names]
        elif isinstance(node, ast.Name) and node.id in ("__file__", "__import__"):
            _say(shown, node.lineno, node.id)
        elif isinstance(node, ast.Attribute) and node.attr == "import_module":
            _say(shown, node.lineno, node.attr)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                above = package.split(".")[:len(package.split(".")) - node.level + 1]
                base = ".".join([*above, *([base] if base else [])])
            if base == "importlib" and any(one.name == "import_module" for one in node.names):
                _say(shown, node.lineno, "import_module")
            out += [base, *(f"{base}.{one.name}" for one in node.names if one.name != "*")]
    return [name for name in out if name]


def _say(shown: str, line: int, word: str) -> None:
    if word == "__file__":
        log.warn(f"{shown}:{line}: `__file__` may lead to a file that is not packed. One that is read from here belongs into "
                 f"`files:`; it is then packed below this package too")
    else:
        log.warn(f"{shown}:{line}: `{word}` loads a module by its name, and the packing does not follow that. Import a module "
                 f"of the product plainly, `import a.b`, or it is missing at the estate")
