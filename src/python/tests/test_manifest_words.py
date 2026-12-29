"""The keys a manifest says its commands with stand in one module, `simplon.manifest.yamlwords` (si#1422).

They are about to change places, and a reader left on the old word would not fail: `data.get("tasks")` on a document
that says something else under that key answers a mapping, or None, and both read as "nothing there". So no module
writes one of the words itself unless it is named here with what it means there instead.

The names of the classes changed with the words, and the second half holds that none of the old ones is left."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import simplon
from simplon.manifest import yamlwords

import sitepages

KERNEL = Path(simplon.__file__).resolve().parent
WORDS = {yamlwords.BODIES, yamlwords.MEMBERS, yamlwords.RUNS}

#: The modules that write one of the words, and why it is not the key of a manifest there.
NOT_THE_KEY = {
    "cli/library.py": "the word a person types for a command group",
    "cli/surface.py": "the package `simplon.tasks`",
    "manifest/deliverymodel.py": "the shape of a field in the firn model, and the prefix of a generated name",
    "manifest/load.py": "an attribute of the loaded catalogue",
    "manifest/modelschema.py": "generated: the firn model's own names beside the keys the writer prints",
    "manifest/treeform.py": "the field of the resolved spec the loader validates, which no manifest writes",
    "tasks/cliref.py": "an attribute of a click group, and of the loaded catalogue",
    "tasks/hostnative.py": "a field of the report a host run writes",
    "tasks/m2library.py": "the package `simplon.tasks` as a directory",
    "tasks/maven.py": "a scope the maven parser refuses",
    "tasks/migrate.py": "the forms before si#1422, which do not change any more",
    "tasks/profiles.py": "a key of the profile table, which `support toolchain` turns into the manifest's",
    "tasks/toolchain.py": "the profile table's key, read to write the manifest's",
}


def _writers(root: Path) -> dict[str, list[int]]:
    """Each module below `root` that writes one of the words as a string of its own, and the lines."""
    found: dict[str, list[int]] = {}
    for path in sorted(root.rglob("*.py")):
        lines = sorted({node.lineno for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                        if isinstance(node, ast.Constant) and node.value in WORDS})
        if lines:
            found[path.relative_to(root).as_posix()] = lines
    return found


def test_no_module_writes_a_manifest_word_itself():
    found = _writers(KERNEL)
    assert found.pop("manifest/yamlwords.py")
    strays = {module: lines for module, lines in found.items() if module not in NOT_THE_KEY}
    assert not strays, f"take the key from simplon.manifest.yamlwords, or name what the word means there: {strays}"
    assert not set(NOT_THE_KEY) - set(found), f"writes none of the words any more: {set(NOT_THE_KEY) - set(found)}"


def test_no_module_named_here_asks_a_mapping_for_one_of_the_words():
    """The excused modules too: `x.get("tasks")`, `x["tasks"]` and `"tasks" in x` read a document, whatever else the
    module means by the word. `migrate` reads the old forms and `toolchain` the profile table."""
    asks: list[str] = []
    for module in _writers(KERNEL):
        if module in ("tasks/migrate.py", "tasks/toolchain.py"):
            continue
        for node in ast.walk(ast.parse((KERNEL / module).read_text(encoding="utf-8"))):
            asked: list[ast.expr] = []
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "pop"):
                asked = node.args[:1]
            elif isinstance(node, ast.Subscript):
                asked = [node.slice]
            elif isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
                asked = [node.left]
            asks += [f"{module}:{each.lineno}" for each in asked if isinstance(each, ast.Constant) and each.value in WORDS]
    assert not asks


def test_the_walk_sees_a_reader_that_writes_the_word_itself(tmp_path):
    (tmp_path / "reader.py").write_text('def bodies(data):\n    return data.get("tasks")\n')
    assert _writers(tmp_path) == {"reader.py": [2]}


#: The class names si#1422 took away. `Task` and `Command` are not among them: both are still there and mean the other
#: thing, which no search for a name can tell. The old MODULES can be told, and importing one is held in test_surface.
OLD_NAMES = re.compile(r"\b(?:CatalogueTask|ProductTask|TaskParam|TaskPermission|TaskCommand|AggregateCommand|"
                       r"ReleaseCommand|CatalogueCommand|CommandEnv|task_class|simplon\.model\.(?:task|command))\b")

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
