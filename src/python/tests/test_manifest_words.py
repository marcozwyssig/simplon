"""The keys a manifest says its commands with stand in one module, `simplon.manifest.yamlwords` (si#1422).

They are about to change places, and a reader left on the old word would not fail: `data.get("tasks")` on a document
that says something else under that key answers a mapping, or None, and both read as "nothing there". So no place
in the kernel writes one of the words itself unless it is named here with what it means there instead.

The names of the classes changed with the words, and the second half holds that none of the old ones is left."""
from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

import pytest

import simplon
from simplon.manifest import yamlwords

import sitepages

KERNEL = Path(simplon.__file__).resolve().parent
#: Written out and not taken from `yamlwords`: `task` is a key of nothing any more, and a reader left on it is the one that
#: finds nothing and says nothing.
WORDS = {"commands", "tasks", "command", "task"}

#: The places that write one of the words themselves, and why it is not the key of a manifest there: the module and the
#: expression, as `_places` spells it. Not the module alone: the modules that read a manifest are most of these, and a
#: new reader beside an excused word is what this test is for.
NOT_THE_KEY = {
    ("cli/library.py", "words[0] in ('estate', 'build', 'test', 'release', 'support', 'tasks')"):
        "the word a person types for a command group",
    ("cli/surface.py", "frozenset({'tasks'})"): "the package `simplon.tasks`",
    ("adapters/carriernexus.py", "{'command': ['-c', f'max_connections={CONNECTIONS}']}"): "a compose service's `command:`",
    ("adapters/carrierproxy.py", "{'command': [f'--entrypoints.web.address=:{HTTP_PORT...}"): "a compose service's `command:`",
    ("manifest/deliverymodel.py", "inner(key, 'command')"): "the prefix of a generated name",
    ("manifest/deliverymodel.py", "shape == 'command'"): "the shape of a value in the model's schema",
    ("manifest/launcherenv.py", "getattr(leaf.spec, 'command', '')"): "an attribute of a loaded task",
    ("manifest/testlevels.py", "entry.get('command')"): "a suite's `command:`, the words a person types; it stays",
    ("manifest/ports.py", "getattr(spec, 'command', '')"): "an attribute of a loaded task",
    ("manifest/ports.py", "kind = 'task' if isinstance(spec, Task) else 'aggregate'"): "a word of a message",
    ("tasks/choco.py", "{'command': command}"): "a field of the report a host run writes",
    ("tasks/msi.py", "{'command': command}"): "a field of the report a host run writes",
    ("tasks/releasepipeline.py", "PREPARE_PARAM = 'command'"): "the parameter of `release:prepare`",
    ("tasks/testrun.py", "_str(body, 'command', where)"): "a gate's `command:`, the words a person types; it stays",
    ("tasks/testrun.py", "kind, article = ('impl', 'an') if impl else ('command', 'a')"): "a gate's `command:`",
    ("tasks/workflowgen.py", "item.get('command')"): "a workflow step's `command:`, the words a person types; it stays",
    ("tasks/workflowgen.py", "k == 'command'"): "a workflow step's `command:`",
    ("tasks/workflowgen.py", "sorted((k for k in ('command', 'uses', 'run') if k == 'command' and command or k in rest))"):
        "a workflow step's `command:`",
    ("tasks/workflowgen.py", "str(k) not in ('command', 'note', DERIVE_KEY)"): "a workflow step's `command:`",
    ("manifest/deliverymodel.py", "self.refs(yamlwords.BODIES, 'task')"): "the prefix of a generated name",
    ("manifest/load.py", "getattr(catalogue, 'commands', {})"): "an attribute of the loaded catalogue",
    ("tasks/cliref.py", "getattr(cat, 'commands', {})"): "an attribute of the loaded catalogue",
    ("tasks/cliref.py", "getattr(cmd, 'commands', {})"): "an attribute of a click group",
    ("tasks/cliref.py", "getattr(root, 'commands', {})"): "an attribute of a click group",
    ("tasks/hostnative.py", "{'task': TEST}"): "a field of the report a host run writes",
    ("tasks/m2library.py", "(root / 'src' / 'python' / 'simplon' / 'tasks' / 'm2library.py').resolve()"):
        "the package `simplon.tasks` as a directory",
    ("tasks/maven.py", "WITHDRAWN = ('task',)"): "a scope the maven parser refuses",
}

#: How often, where it is more than once: another reader in the same words beside an excused one is found by the count.
TIMES = {("manifest/load.py", "getattr(catalogue, 'commands', {})"): 3, ("manifest/ports.py", "getattr(spec, 'command', '')"): 2}
EXCUSED = Counter({place: TIMES.get(place, 1) for place in NOT_THE_KEY})

#: Whole files: the module the words stand in, the forms before si#1422, which do not change any more, the passes
#: that turn the old words into the new ones, and what firn writes from the model, whose names stand beside the keys the
#: template prints.
WHOLE = ("manifest/yamlwords.py", "tasks/migrate.py", "tasks/migratewords.py", "manifest/modelwords.py", "manifest/modelschema.py")


def _places(tree: ast.AST) -> list[str]:
    """Each place of `tree` that writes one of the words as a string of its own: the call, comparison, subscript or
    mapping entry around it, else the statement. Of a mapping's value the beginning is shown, and of a text nothing."""
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and node.value in WORDS):
            continue
        at: ast.AST = node
        while not isinstance(at, (ast.Call, ast.Compare, ast.Subscript, ast.stmt)):
            up = parent[at]
            if isinstance(up, ast.Dict) and at in up.keys:
                value = up.values[up.keys.index(at)]
                shown = "'...'" if isinstance(value, ast.Constant) and isinstance(value.value, str) else ast.unparse(value)
                shown = shown if len(shown) <= 40 else shown[:40] + "..."
                found.append(f"{{{ast.unparse(at)}: {shown}}}")
                break
            at = up
        else:
            found.append(ast.unparse(at))
    return found


def _written(root: Path) -> Counter[tuple[str, str]]:
    return Counter((name, place) for path in sorted(root.rglob("*.py")) if (name := path.relative_to(root).as_posix()) not in WHOLE
            for place in _places(ast.parse(path.read_text(encoding="utf-8"))))


def test_no_place_writes_a_manifest_word_itself():
    found = _written(KERNEL)
    strays = sorted((found - EXCUSED).elements())
    assert not strays, f"take the key from simplon.manifest.yamlwords, or say what the word means there: {strays}"
    assert not EXCUSED - found, f"not written any more: {sorted((EXCUSED - found).elements())}"
    assert all(_places(ast.parse((KERNEL / name).read_text(encoding="utf-8"))) for name in WHOLE)


#: Ways to read or write the key that a list of modules let through, each in a module that was on it.
READERS = [
    'def f(data):\n    return data.get("tasks")\n',
    'def f(data):\n    return data.get("task")\n',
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
    assert (_written(tmp_path) - EXCUSED).total() == 1


def test_a_second_place_in_the_words_of_an_excused_one_is_found(tmp_path):
    module, place = "manifest/ports.py", "getattr(spec, 'command', '')"
    (tmp_path / module).parent.mkdir(parents=True)
    (tmp_path / module).write_text((KERNEL / module).read_text(encoding="utf-8") + f"\n\ndef f(spec):\n    return {place}\n",
                                   encoding="utf-8")
    assert _written(tmp_path) - EXCUSED == Counter({(module, place): 1})


#: The class names si#1422 took away. `Task` and `Command` are not among them: both are still there and mean the other
#: thing, which no search for a name can tell. The old MODULES can be told, and importing one is held in test_surface.
OLD_NAMES = re.compile(r"\b(?:CatalogueTask|ProductTask|TaskParam|TaskPermission|TaskCommand|AggregateCommand|"
                       r"CommandDecl|ReleaseCommand|CatalogueCommand|CommandEnv|task_class|"
                       r"simplon\.model\.(?:task|command)|simplon/model/(?:task|command)\.py)\b")

#: The files that say an old name because they tell a reader what it is called now, and the page of past releases.
SAYS_AN_OLD_NAME = {
    "src/python/simplon/kernel/moved.py", "src/python/simplon/model/work.py", "src/python/tests/test_surface.py",
    "src/python/simplon/manifest/modelwords.py", "src/python/simplon/tasks/migratefirn.py", "src/python/tests/test_migratefirn.py", "src/python/tests/test_migratefirn_e2e.py",
    "src/python/tests/test_manifest_words.py", "src/python/tests/test_surfacediff.py",
    "src/site/content/with-what/surface.md", "src/site/content/when/releases.md",
}


def _files_with_an_old_name(root: Path, old: re.Pattern[str] = OLD_NAMES) -> set[str]:
    """The files at the root, the model, the templates, the code firn writes, the code people write, the tests and the site. Not
    `src/markdown`, whose plans are of their day, and not the frozen manifests."""
    found = set()
    for folder, kinds in (("src/firn", (".firn", ".firnt", ".toml")), ("src/python/simplon", (".py", ".firnt", ".j2", ".yaml")),
                          ("src/python/tests", (".py", ".firn")), ("src/site/content", (".md",))):
        for path in (root / folder).rglob("*"):
            name = path.relative_to(root).as_posix()
            if path.suffix in kinds and "/fixtures/" not in name and old.search(path.read_text(encoding="utf-8")):
                found.add(name)
    return found | {path.name for path in root.iterdir() if path.suffix in (".toml", ".md", ".sh", ".py", ".yaml")
                    and old.search(path.read_text(encoding="utf-8"))}


def test_the_old_class_names_are_gone():
    found = _files_with_an_old_name(sitepages.ROOT)
    assert found == SAYS_AN_OLD_NAME, (
        f"an old name (si#1422): {sorted(found - SAYS_AN_OLD_NAME)}; says none any more: {sorted(SAYS_AN_OLD_NAME - found)}")


def test_an_old_class_name_in_a_template_is_found(tmp_path):
    (tmp_path / "src/firn/templates").mkdir(parents=True)
    (tmp_path / "src/firn/templates/own.firnt").write_text("for t : `simplon.pipeline.CatalogueTask` {\n")
    assert _files_with_an_old_name(tmp_path) == {"src/firn/templates/own.firnt"}


#: The coordinates si#1422 took away, as a manifest and as a model write them. A function of a module is none of them:
#: `simplon.tasks.docs:site` is where a body lives.
OLD_COORDINATES = re.compile(r"(?<![\w.])(?:" + "|".join(
    [*yamlwords.COORDINATES, *(old.replace(":", "_").replace("-", "_") for old in yamlwords.COORDINATES)]) + r")\b")

SAYS_AN_OLD_COORDINATE = {
    "src/python/simplon/manifest/yamlwords.py": "the table",
    "src/python/simplon/manifest/modelwords.py": "which release was the last with one",
    "src/python/simplon/tasks/carrier.py": "a sentence quoted from a ticket",
    "src/python/simplon/tasks/migrate.py": "the name of a variable",
    "src/python/tests/realmanifests.py": "the edits of frozen manifests",
    "src/python/tests/test_migratewords.py": "the migration", "src/python/tests/test_migratefirn.py": "the migration",
    "src/python/tests/test_migrategenerated_e2e.py": "the migration", "src/python/tests/test_migrate.py": "the migration",
    "src/python/simplon/tasks/migratelevels.py": "the migration", "src/python/tests/test_migratelevels.py": "the migration",
    "src/python/tests/test_surface.py": "the notices of the old modules",
    "src/site/content/how/manifest.md": "the table for a reader who migrates",
    "src/site/content/with-what/surface.md": "where a class of the kernel went",
    "src/site/content/with-what/rules.md": "what is refused", "src/site/content/when/releases.md": "past releases",
}


def test_the_old_coordinates_are_gone():
    found = _files_with_an_old_name(sitepages.ROOT, OLD_COORDINATES)
    assert found == set(SAYS_AN_OLD_COORDINATE), (
        f"an old coordinate: {sorted(found - set(SAYS_AN_OLD_COORDINATE))}; "
        f"says none any more: {sorted(set(SAYS_AN_OLD_COORDINATE) - found)}")


# --- what the kernel says ------------------------------------------------------------------------------------------

#: A key of the manifest as a message prints it, the `commands:` of "under `commands:`".
#: A sentence that ends in "the command:" is none.
SAID = re.compile(r"(?:^|[`{\n,]|: )\s*(?:tasks|commands|task|command)[\"'`]?:(?![\w:])")


def _said(tree: ast.AST) -> set[str]:
    """The texts of `tree`, documentation aside, that print a key themselves: the words around it."""
    documented = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    documentation = {id(statement.value) for node in ast.walk(tree) if isinstance(node, documented)
                     for statement in node.body if isinstance(statement, ast.Expr)}
    return {" ".join(node.value[max(0, found.start() - 30):found.end()].split()) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in documentation
            for found in SAID.finditer(node.value)}


#: The messages that print a key of something else.
OF_ANOTHER_FILE = {
    "adapters/pyvenv.py": "a workflow step's", "tasks/workflowgen.py": "a workflow step's",
    "tasks/carrier.py": "an Ansible play's", "tasks/library.py": "a parameter of `build:library`, written in its `with:`",
}


def _messages(root: Path) -> dict[str, set[str]]:
    """But for `manifest/starter.py`: its text is a manifest, and the tests of `simplon init` load it."""
    names = {path.relative_to(root).as_posix(): path for path in sorted(root.rglob("*.py"))}
    return {name: said for name, path in names.items() if name not in (*WHOLE, "manifest/starter.py")
            if (said := _said(ast.parse(path.read_text(encoding="utf-8"))))}


def test_no_message_prints_a_key_of_the_manifest_itself():
    """A message that says `tasks:` where the reader has to write `commands:` sends them to what is refused."""
    found = _messages(KERNEL)
    strays = {name: said for name, said in found.items() if name not in OF_ANOTHER_FILE}
    assert not strays, f"take the key from simplon.manifest.yamlwords: {strays}"
    assert set(OF_ANOTHER_FILE) <= set(found), f"prints none any more: {sorted(set(OF_ANOTHER_FILE) - set(found))}"


@pytest.mark.parametrize("message, found", [
    ('f"under `tasks: {name}:`"', True), ('"`{ task: x }`"', True), ('f"ci:\\n  build:\\n    commands:\\n"', True),
    ('f"{where} and `task:` {x}"', True), ('"this is the command: x"', False), ('f"under `{yamlwords.BODIES}:`"', False)])
def test_a_key_in_a_message_is_found_and_the_end_of_a_sentence_is_not(tmp_path, message, found):
    (tmp_path / "x.py").write_text(f"raise ValueError({message})\n", encoding="utf-8")
    assert bool(_messages(tmp_path)) is found


def test_the_model_writes_the_keys_the_kernel_reads():
    """firn's template prints them, where no module of the kernel is read."""
    template = (KERNEL / "templates" / "delivery" / "manifest.firnt").read_text(encoding="utf-8")
    assert f"|{yamlwords.KEY}: {yamlwords.VERSION}\n" in template
    for key in (yamlwords.BODIES, yamlwords.MEMBERS):
        assert f"{key}:" in template, key
