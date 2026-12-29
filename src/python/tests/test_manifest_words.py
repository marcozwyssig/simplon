"""The keys a manifest says its commands with stand in one module, `simplon.manifest.yamlwords` (si#1422).

They are about to change places, and a reader left on the old word would not fail: `data.get("tasks")` on a document
that says something else under that key answers a mapping, or None, and both read as "nothing there". So no place
in the kernel writes one of the words itself unless it is named here with what it means there instead.

The names of the classes changed with the words, and the second half holds that none of the old ones is left."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import simplon
from simplon.manifest import yamlwords

import sitepages

KERNEL = Path(simplon.__file__).resolve().parent
WORDS = {yamlwords.BODIES, yamlwords.MEMBERS, yamlwords.RUNS}

#: The places that write one of the words themselves, and why it is not the key of a manifest there: the module and the
#: expression, as `_places` spells it. Not the module alone: the modules that read a manifest are most of these, and a
#: new reader beside an excused word is what this test is for.
NOT_THE_KEY = {
    ("cli/library.py", "words[0] in ('estate', 'build', 'test', 'release', 'support', 'tasks')"):
        "the word a person types for a command group",
    ("cli/surface.py", "frozenset({'tasks'})"): "the package `simplon.tasks`",
    ("manifest/deliverymodel.py", "self.refs(yamlwords.BODIES, 'task')"): "the prefix of a generated name",
    ("manifest/load.py", "getattr(catalogue, 'commands', {})"): "an attribute of the loaded catalogue",
    ("manifest/treeform.py", "{'task': ref}"):
        "the field of the resolved spec the loader validates, which no manifest writes",
    ("tasks/cliref.py", "getattr(cat, 'commands', {})"): "an attribute of the loaded catalogue",
    ("tasks/cliref.py", "getattr(cmd, 'commands', {})"): "an attribute of a click group",
    ("tasks/cliref.py", "getattr(root, 'commands', {})"): "an attribute of a click group",
    ("tasks/hostnative.py", "{'task': TEST}"): "a field of the report a host run writes",
    ("tasks/m2library.py", "(root / 'src' / 'python' / 'simplon' / 'tasks' / 'm2library.py').resolve()"):
        "the package `simplon.tasks` as a directory",
    ("tasks/maven.py", "WITHDRAWN = ('task',)"): "a scope the maven parser refuses",
    ("tasks/profiles.py", "{'task': '...'}"):
        "a key of the profile table, which `support toolchain` turns into the manifest's",
    ("tasks/toolchain.py", "body.get('task', 'toolchain:run')"): "the profile table's key, read to write the manifest's",
    ("tasks/toolchain.py", "k != 'task'"): "the profile table's key, left out of what is copied",
}

#: Whole files: the module the words stand in, the forms before si#1422, which do not change any more, the pass that
#: turns the old words into the new ones, and what firn writes from the model, whose names stand beside the keys the
#: template prints.
WHOLE = ("manifest/yamlwords.py", "tasks/migrate.py", "tasks/migratewords.py", "manifest/modelschema.py")


def _places(tree: ast.AST) -> set[str]:
    """Each place of `tree` that writes one of the words as a string of its own: the call, comparison, subscript or
    mapping entry around it, else the statement. The text of a mapping's value is left out."""
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and node.value in WORDS):
            continue
        at: ast.AST = node
        while not isinstance(at, (ast.Call, ast.Compare, ast.Subscript, ast.stmt)):
            up = parent[at]
            if isinstance(up, ast.Dict) and at in up.keys:
                value = up.values[up.keys.index(at)]
                shown = "'...'" if isinstance(value, ast.Constant) and isinstance(value.value, str) else ast.unparse(value)
                found.add(f"{{{ast.unparse(at)}: {shown}}}")
                break
            at = up
        else:
            found.add(ast.unparse(at))
    return found


def _written(root: Path) -> set[tuple[str, str]]:
    return {(name, place) for path in sorted(root.rglob("*.py")) if (name := path.relative_to(root).as_posix()) not in WHOLE
            for place in _places(ast.parse(path.read_text(encoding="utf-8")))}


def test_no_place_writes_a_manifest_word_itself():
    found = _written(KERNEL)
    strays = sorted(found - set(NOT_THE_KEY))
    assert not strays, f"take the key from simplon.manifest.yamlwords, or say what the word means there: {strays}"
    assert not set(NOT_THE_KEY) - found, f"not written any more: {sorted(set(NOT_THE_KEY) - found)}"
    assert all(_places(ast.parse((KERNEL / name).read_text(encoding="utf-8"))) for name in WHOLE)


#: Ways to read or write the key that a list of modules let through, each in a module that was on it.
READERS = [
    'def f(data):\n    return data.get("tasks")\n',
    'def f(data):\n    return [v for k, v in data.items() if k == "tasks"]\n',
    'def f(data):\n    return {"task"} & set(data)\n',
    'def f(data):\n    for key in ("commands", "groups"):\n        yield data[key]\n',
    'def f(data):\n    return data.setdefault("tasks", {})\n',
    'def f(data):\n    return {"commands": data}\n',
    'def f(data):\n    match data:\n        case {"tasks": found}:\n            return found\n',
    'KEY = "tasks"\n',
]


@pytest.mark.parametrize("source", READERS)
@pytest.mark.parametrize("module", ["manifest/load.py", "manifest/treeform.py", "manifest/launcherenv.py",
                                    "tasks/toolchain.py"])
def test_a_reader_that_writes_the_word_itself_is_found_in_an_excused_module_too(tmp_path, module, source):
    (tmp_path / module).parent.mkdir(parents=True)
    (tmp_path / module).write_text((KERNEL / module).read_text(encoding="utf-8") + "\n\n" + source, encoding="utf-8")
    assert len(_written(tmp_path) - set(NOT_THE_KEY)) == 1


#: The class names si#1422 took away. `Task` and `Command` are not among them: both are still there and mean the other
#: thing, which no search for a name can tell. The old MODULES can be told, and importing one is held in test_surface.
OLD_NAMES = re.compile(r"\b(?:CatalogueTask|ProductTask|TaskParam|TaskPermission|TaskCommand|AggregateCommand|"
                       r"CommandDecl|ReleaseCommand|CatalogueCommand|CommandEnv|task_class|simplon\.model\.(?:task|command))\b")

#: The files that say an old name because they tell a reader what it is called now, and the page of past releases.
SAYS_AN_OLD_NAME = {
    "src/python/simplon/kernel/moved.py", "src/python/simplon/model/work.py", "src/python/tests/test_surface.py",
    "src/python/tests/test_manifest_words.py", "src/python/tests/test_surfacediff.py",
    "src/site/content/with-what/surface.md", "src/site/content/when/releases.md",
}


def _files_with_an_old_name(root: Path) -> set[str]:
    """The model, the templates, the code firn writes, the code people write, the tests and the site. Not
    `src/markdown`, whose plans are of their day, and not the frozen manifests."""
    found = set()
    for folder, kinds in (("src/firn", (".firn", ".firnt", ".toml")), ("src/python/simplon", (".py", ".firnt", ".j2", ".yaml")),
                          ("src/python/tests", (".py", ".firn")), ("src/site/content", (".md",))):
        for path in (root / folder).rglob("*"):
            name = path.relative_to(root).as_posix()
            if path.suffix in kinds and "/fixtures/" not in name and OLD_NAMES.search(path.read_text(encoding="utf-8")):
                found.add(name)
    return found


def test_the_old_class_names_are_gone():
    found = _files_with_an_old_name(sitepages.ROOT)
    assert found == SAYS_AN_OLD_NAME, (
        f"an old name (si#1422): {sorted(found - SAYS_AN_OLD_NAME)}; says none any more: {sorted(SAYS_AN_OLD_NAME - found)}")


def test_an_old_class_name_in_a_template_is_found(tmp_path):
    (tmp_path / "src/firn/templates").mkdir(parents=True)
    (tmp_path / "src/firn/templates/own.firnt").write_text("for t : `simplon.pipeline.CatalogueTask` {\n")
    assert _files_with_an_old_name(tmp_path) == {"src/firn/templates/own.firnt"}
