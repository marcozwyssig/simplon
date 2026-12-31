"""si#1422: `support:migrate` for a product whose manifest is a firn model.

`docker` is the staged script of `test_modelstart.py`, so each answer of firn is one written here. That the real firn makes the
same manifest before and after is `test_migratefirn_e2e.py`. AAA throughout.
"""
import hashlib
import re
from pathlib import Path

import pytest

from simplon.cli import bootstrap
from simplon.manifest import context, modelfiles, modelwords
from simplon.tasks import migrate, migratefirn, migratewords
from test_deliverymodel import SHAPES, _export
from test_modelstart import client, fresh, product   # noqa: F401 - fixtures

OLD_MODEL = (Path(__file__).parent / "fixtures" / "delivery" / "shapes-0.99.0.firn").read_text(encoding="utf-8")

OLD_YAML = "product: demo\ntasks:\n  pack: { impl: \"a.b:c\" }\nci:\n  test:\n    commands:\n      unit: { task: pack }\n"
NEW_YAML = migratewords.swap(OLD_YAML).text


@pytest.fixture
def old(product):   # noqa: F811
    """The product with a model in the words of before, written as a checkout on Windows holds it."""
    path = product.root / "src" / "firn" / "delivery" / "demo.firn"
    path.write_bytes(OLD_MODEL.replace("\n", "\r\n").encode("utf-8"))
    return path


def _answers(client, *runs: str) -> None:   # noqa: F811
    for number, script in enumerate(runs):
        client.says(f"run.{number}", script)


def _gives(client, name: str, manifest: str) -> str:   # noqa: F811
    (client.home / name).write_text(manifest, encoding="utf-8")
    return f'cat "$FAKE/{name}"; exit 0'


def _refused_untouched(old: Path, capsys, said: str) -> str:
    before = old.read_bytes()
    assert migratefirn.migrate(old.parents[3]) == 1
    err = " ".join(capsys.readouterr().err.split())
    assert "nothing written" in err and said in err, err
    assert old.read_bytes() == before
    return err


# --- the words, by their place ------------------------------------------------------------------------------------


@pytest.mark.parametrize("before, after", [
    ("command x typeOf TaskCommand {", "task x typeOf Task {"),
    ("command = simplon.catalogue.docs_site", "command = simplon.catalogue.build_site"),
    ("task = docs_workflows_census", "command = support_workflows_census"),
    ("import simplon.catalogue.docs_render", "import simplon.catalogue.build_documents"),
    ("Own typeOf Class extends TaskCommand {", "Own typeOf Class extends Task {"),
    ("Own typeOf Class extends mine.Base, simplon.pipeline.ProductTask {", "Own typeOf Class extends mine.Base, simplon.pipeline.ProductCommand {"),
    ("range = simplon.pipeline.TaskCommand", "range = simplon.pipeline.Task"),
    ("range = AggregateCommand", "range = AggregateTask"),
    ("command x typeOf simplon.pipeline.AggregateCommand {", "task x typeOf simplon.pipeline.AggregateTask {"),
    ("run x typeOf ReleaseCommand {", "run x typeOf ReleaseTask {"),
    ("import simplon.pipeline.TaskCommand", "import simplon.pipeline.Task"),
    ("task = simplon.catalogue.test_image", "command = simplon.catalogue.test_image"),
    ("task = simplon.catalogue.test_gate", "command = simplon.catalogue.test_suite"),
    ("command = test_gate", "command = test_suite"),
    ("gates unit typeOf SuiteGate {", "runs unit typeOf SuiteRun {"),
    ("gates unit typeOf simplon.manifest.SuiteGate {", "runs unit typeOf simplon.manifest.SuiteRun {"),
    ("  suites {\n    gates {", "  suites {\n    runs {"),
    ("Own typeOf Class extends simplon.manifest.SuiteGate {", "Own typeOf Class extends simplon.manifest.SuiteRun {"),
    ("tasks pack {", "commands pack {"),
    ("tasks t typeOf ProductTask { params p typeOf TaskParam {", "commands t typeOf ProductCommand { params p typeOf CommandParam {"),
])
def test_an_old_word_becomes_the_new_one_of_its_place(before, after):
    assert modelwords.swap(before) == after
    assert modelwords.swap(after) == after


@pytest.mark.parametrize("kept", [
    'command = "test suite"',                                      # a gate's: what a person types
    'help = "a command x typeOf TaskCommand { task = y"',
    '// command x typeOf TaskCommand { task = y',
    '"""\ntasks pack {\n  task = x\n"""',
    "group tasks typeOf Group {", "group tasks {",                 # the kernel's group of that name
    "command {", "x.task = y", "sub-task = y", "gates = 3", "group gates {", "test_gate typeOf Task {",
])
def test_what_is_no_word_of_the_model_stays(kept):
    assert modelwords.swap(kept) == kept


#: The shapes without what came after 0.99.0: `token_reads:` (si#1451).
SHAPES_OF_THEN = re.sub(r", (?:token: github, )?token_reads: \[[\w, ]*\]", "", SHAPES)


def test_every_shape_a_manifest_has_comes_out_as_todays_export_writes_it():
    """The fixture is what 0.99.0's `support model migrate` made of the old `shapes.yaml`; the other side is today's export
    of the migrated one."""
    assert modelwords.swap(OLD_MODEL) == _export(SHAPES_OF_THEN).text != OLD_MODEL


# --- the proof ----------------------------------------------------------------------------------------------------


def test_a_model_is_rewritten_when_both_give_the_same_manifest(client, old, capsys):   # noqa: F811
    # arrange: the second start answers with another comment and another break, which say nothing
    _answers(client, _gives(client, "a", OLD_YAML), _gives(client, "b", "# another\n" + NEW_YAML.replace("{ command: pack }", "\n        command: pack")))
    # act
    rc = migratefirn.migrate(old.parents[3])
    # assert: every line kept its ending, and the metamodel of each start was its own
    said = capsys.readouterr()
    assert rc == 0, said.err
    assert old.read_bytes().decode("utf-8") == modelwords.swap(OLD_MODEL).replace("\n", "\r\n")
    # the third start is the one that has to prove the levels, and this one answers without them
    assert "1 file(s)" in said.out + said.err and len(client.lines("run")) == 3


def test_run_again_it_changes_nothing_and_says_so(client, old, capsys):   # noqa: F811
    """firn is asked what the model says (si#450): a test without a level is not to be seen in the text."""
    old.write_bytes(modelwords.swap(OLD_MODEL).encode("utf-8"))
    before = old.read_bytes()
    assert migratefirn.migrate(old.parents[3]) == 0
    assert "nothing to migrate" in capsys.readouterr().out
    assert old.read_bytes() == before and len(client.lines("run")) == 1


@pytest.mark.parametrize("other, said", [
    (NEW_YAML.replace("unit:", "units:"), "where it has to say"),
    (NEW_YAML.replace("words: 2\n", ""), "where it has to say"),
    ("ci: {}\n" + NEW_YAML.replace("ci:", "cd:"), "where it has to say"),
])
def test_another_manifest_writes_nothing_and_names_the_difference(client, old, capsys, other, said):   # noqa: F811
    _answers(client, _gives(client, "a", OLD_YAML), _gives(client, "b", other))
    _refused_untouched(old, capsys, said)


def test_a_model_no_kernel_reads_is_told_from_one_the_rewriting_broke(client, old, capsys):   # noqa: F811
    _answers(client, 'echo "error[E1]: half" >&2; exit 101')
    assert "take back" in _refused_untouched(old, capsys, "error[E1]: half").lower()
    (client.home / "runs").unlink()
    _answers(client, _gives(client, "a", OLD_YAML), 'echo "error[E2]: new" >&2; exit 101')
    assert "take back" not in _refused_untouched(old, capsys, "error[E2]: new").lower()


def test_without_docker_it_says_to_start_it_and_run_the_same_again(client, old, capsys, monkeypatch):   # noqa: F811
    # arrange
    monkeypatch.setenv("PATH", "/nonexistent")
    # act
    said = _refused_untouched(old, capsys, "docker is missing")
    # assert
    assert "Start docker and run the same command again." in said and "<" not in said
    assert "-v /var/run/docker.sock:/var/run/docker.sock" in said
    assert "stat -c %g /var/run/docker.sock 2>/dev/null || stat -f %g /var/run/docker.sock" in said


def test_a_file_that_cannot_be_written_puts_every_other_back(client, old, capsys, monkeypatch):   # noqa: F811
    # arrange: two files, and the second cannot be opened for writing
    second = old.with_name("second.firn")
    second.write_text("tasks more {\n}\n", encoding="utf-8")
    before = {path: path.read_bytes() for path in (old, second)}
    _answers(client, _gives(client, "a", OLD_YAML), _gives(client, "b", NEW_YAML))
    write = Path.write_bytes

    def full(path, data):
        if path.name == second.name:
            raise OSError(28, "No space left on device")
        return write(path, data)
    monkeypatch.setattr(Path, "write_bytes", full)
    # act
    rc = migratefirn.migrate(old.parents[3])
    # assert
    assert rc == 1 and "No space left" in capsys.readouterr().err
    assert {path: path.read_bytes() for path in before} == before


# --- how a product comes to it --------------------------------------------------------------------------------------


def test_both_commands_reach_it(client, old, product, monkeypatch):   # noqa: F811
    was = old.read_bytes()
    for call in (lambda: bootstrap.main(["manifest", "migrate"]), migrate.migrate):
        old.write_bytes(was)
        (client.home / "runs").unlink(missing_ok=True)
        _answers(client, _gives(client, "a", OLD_YAML), _gives(client, "b", NEW_YAML))
        monkeypatch.chdir(product.root)
        monkeypatch.setattr(context, "_current", product)
        assert call() == 0 and old.read_bytes() != was


def test_one_file_of_a_model_is_not_migrated_alone(old, capsys):
    before = old.read_bytes()
    assert migrate.migrate(str(old)) == 1
    assert "without a file" in capsys.readouterr().err and old.read_bytes() == before


def test_a_model_in_the_old_words_is_told_the_command_last_after_firns_first_error(client, old, product):   # noqa: F811
    # arrange
    client.says("run", 'for n in 1 2 3; do printf "error[E10$n]: TaskCommand is not defined\\n  --> here:$n\\n\\n" >&2; done; exit 101')
    # act
    with pytest.raises(context.ManifestUnreadable) as refused:
        product.manifest_data()
    # assert: the line it was seen by, one error of firn, and the command
    said = str(refused.value)
    assert "src/firn/delivery/demo.firn:22: task = product.shapes.shapes.pack" in said
    assert said.index("error[E101]") < said.index("here:1") < said.index("simplon manifest migrate")
    assert "E102" not in said and said.endswith("simplon manifest migrate")


def test_a_model_that_is_wrong_for_another_reason_is_not_sent_to_the_migration(client, old, product):   # noqa: F811
    old.write_text(modelwords.swap(OLD_MODEL), encoding="utf-8")
    client.says("run", 'echo "error[E101]: x is not defined" >&2; exit 101')
    with pytest.raises(context.ManifestUnreadable) as refused:
        product.manifest_data()
    assert "error[E101]" in str(refused.value) and "migrate" not in str(refused.value)


# --- what it leaves to a person ------------------------------------------------------------------------------------


def test_the_products_own_files_are_named_once_each(tmp_path):
    # arrange
    for name, text in {
        "model/arc.firn": "import simplon.pipeline.Binding\nrange = simplon.pipeline.TaskCommand\nx typeOf TaskCommand\n",
        "model/own.firnt": "// simplon\nfor t : `simplon.pipeline.Task` {\n",       # there before and after, and another thing
        "model/other.firn": "x typeOf TaskCommand\n",                              # nothing of simplon in it
        "orchestrator/cli.py": "from simplon.manifest.load import TaskCommand\n",
        "orchestrator/read.py": "ctx.manifest_data()['tasks']\n",
        "orchestrator/free.py": "work['tasks']\n",
        "tools/own.py": "import yaml\ndata = yaml.safe_load(text)\nfor name in data.get(\"commands\", {}):\n    pass\n",
        "tools/other.py": "from ruamel.yaml import YAML\nfor x in YAML().load(open('demo.yaml'))['commands']:\n    pass\n",
        "tools/node.py": "from yaml import safe_load\nif \"task\" in node:\n    pass\n",
        "tools/said.py": "import yaml\nyaml.safe_load(t)\n# d['tasks']\ndef f():\n    \"\"\"d['tasks'], a TaskCommand and docs:site\"\"\"\n",
        "tools/string.py": "print('TaskCommand')\n", "tools/ran.py": "run('docs:site')\n",
        "model/text.firn": "import simplon.pipeline.Pipe\n// a Task and a TaskCommand\nx { help = \"One Task, a TaskCommand.\" }\n",
        "model/text.firnt": "// simplon\n\n\n  // `Task`\nThe Task of a Command\nfor t : `Task` {\n",
        "src/firn/delivery/m.firn": "// simplon\ncommand x typeOf TaskCommand {\n",   # the migration's own
        "build/old.py": "from simplon.model.command import Command\n", ".venv/a.py": "import simplon.model.command\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    # act
    found = migratefirn.leftovers(tmp_path, "demo.yaml")
    # assert
    assert found == ([
        "model/arc.firn: 2 line(s), the first is 2: range = simplon.pipeline.TaskCommand",
        "model/own.firnt: 1 line(s), the first is 2: for t : `simplon.pipeline.Task` {",
        "model/text.firnt: 1 line(s), the first is 6: for t : `Task` {",
        "orchestrator/cli.py: 1 line(s), the first is 1: from simplon.manifest.load import TaskCommand",
        "tools/ran.py: 1 line(s), the first is 1: run('docs:site')"], [
        "orchestrator/read.py: 1 line(s), the first is 1: ctx.manifest_data()['tasks']",
        "tools/node.py: 1 line(s), the first is 2: if \"task\" in node:",
        "tools/other.py: 1 line(s), the first is 2: for x in YAML().load(open('demo.yaml'))['commands']:",
        "tools/own.py: 1 line(s), the first is 3: for name in data.get(\"commands\", {}):"], [])


READS_THE_SUITES = {
    "wiring.py": "from simplon.tasks import testrun\ndef names(section):\n    return [gate.name for gate in section.gates]\n",
    "typed.py": "from simplon.tasks.testrun import Gate, Suites\ndef f(gate: Gate): ...\n",
    "level.py": "import simplon.tasks.testrun as testrun\nx = testrun.level_of('unit')\ny = testrun.LEVELS\n",
    "verdict.py": "from simplon.kernel import verdict\nprint(run.gates)\n",        # the kernel's verdicts keep the word
    "mine.py": "class Gate: ...\nLEVELS = 3\nhouse.gates\n",
}


def test_python_that_reads_the_suites_by_an_old_name_is_listed_in_a_product_that_is_migrated_too(tmp_path, capsys):
    for name, text in {**READS_THE_SUITES, "keys.py": "ctx.manifest_data()['tasks']\n"}.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    # act
    names, _, _ = migratefirn.leftovers(tmp_path)
    migratefirn.say_leftovers(tmp_path, names_only=True)
    # assert
    assert names == ["level.py: 2 line(s), the first is 2: x = testrun.level_of('unit')",
                     "typed.py: 1 line(s), the first is 1: from simplon.tasks.testrun import Gate, Suites",
                     "wiring.py: 1 line(s), the first is 3: return [gate.name for gate in section.gates]"]
    said = capsys.readouterr()
    assert "wiring.py" in said.out + said.err and "keys.py" not in said.out + said.err


def test_a_command_of_the_products_own_under_a_moved_name_keeps_it():
    """`test_unit` was the catalogue's, and a product may call its own command that. The short name is then the product's
    in every file of the model, and the catalogue's is still said by its whole name."""
    mine = "commands test_gate typeOf simplon.pipeline.ProductCommand {\n"
    use = "command = test_gate\ncommand = simplon.catalogue.test_gate\n"
    own = modelwords.own([mine, use])
    assert own == {"test_gate"} and modelwords.swap(mine, own=own) == mine
    assert modelwords.swap(use, own=own) == "command = test_gate\ncommand = simplon.catalogue.test_suite\n"
    assert modelwords.own([use, "// test_gate typeOf X\n"]) == frozenset()


def test_a_form_feed_or_a_dangling_link_does_not_stop_the_list(tmp_path):
    (tmp_path / "old.py").write_text("import yaml\n\f\n# a note\nx = yaml.safe_load(t)['tasks']  # \u2028 and\n", encoding="utf-8")
    (tmp_path / "gone.py").symlink_to(tmp_path / "nowhere.py")
    assert migratefirn.leftovers(tmp_path) == ([], ["old.py: 1 line(s), the first is 4: x = yaml.safe_load(t)['tasks']  # \u2028 and"], [])


def test_another_manifest_without_its_words_is_named_and_a_template_too(tmp_path, capsys):
    for name, text in {
        "demo.yaml": "product: demo\n", "templates/new/{{name}}.yaml": "product: {{ name }}\ntasks: {}\n",
        "templates/new.yml.j2": "# a new one\nproduct: {{ name }}\n", "done.yaml": "product: x\nwords: 2\n",
        "chart.yaml": "name: x\nmeta:\n  product: y\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    # act
    found = migratefirn.leftovers(tmp_path, "demo.yaml")
    migratefirn.say_leftovers(tmp_path, "demo.yaml")
    # assert
    assert found == ([], [], ["templates/new.yml.j2", "templates/new/{{name}}.yaml"])
    out = capsys.readouterr()
    assert "templates/new/{{name}}.yaml" in out.out + out.err and "does not say its words" in out.out + out.err


def test_python_that_reads_the_two_keys_is_named_with_what_they_mean_now(tmp_path, capsys):
    (tmp_path / "read.py").write_text("ctx.manifest_data()['tasks']\n", encoding="utf-8")
    # act
    migratefirn.say_leftovers(tmp_path)
    # assert
    said = capsys.readouterr()
    text = " ".join((said.out + said.err).split())
    assert "read.py: 1 line(s)" in text and "at the top level the bodies are now under `commands`" in text
    assert "without an error" in text


def test_a_tree_that_reads_neither_key_hears_nothing(tmp_path, capsys):
    (tmp_path / "free.py").write_text("work['tasks']\n", encoding="utf-8")
    migratefirn.say_leftovers(tmp_path)
    said = capsys.readouterr()
    assert not said.out + said.err


def test_what_types_a_word_that_would_change_is_listed_and_a_generated_file_with_what_writes_it(tmp_path, capsys):
    for name, text in {
        ".github/workflows/own.yml": "jobs:\n  x:\n    steps:\n      - run: ./demo.sh support site\n",
        ".github/workflows/ci.yml": "# GENERATED from demo.yaml by `demo support github workflows`. Do not edit.\n- run: ./demo.sh support site\n",
        "scripts/up.sh": "./demo.sh deploy lab pages\n", "orchestrator/run.py": "call(['support', 'site'])\n",
        "docs/read.md": "support sites, support site-map and my-support site\n",
        "orchestrator/cli.py": '"""GENERATED from demo.yaml. Do not edit.\n\nRegenerate with the product\'s `support tasks generate`; the gate."""\nfrom simplon.manifest.load import TaskCommand\n',
        "build/x.sh": "./demo.sh support site\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "logo.png").write_bytes(b"\0 support site")
    # act
    found = migratefirn.typed(tmp_path, ["support site", "deploy pages"])
    migratefirn.say_leftovers(tmp_path, "demo.yaml", ["support site"])
    # assert
    assert [line.partition(":")[0] for line in found] == [".github/workflows/ci.yml", ".github/workflows/own.yml",
                                                          "orchestrator/run.py", "scripts/up.sh"]
    out = capsys.readouterr()
    said = " ".join((out.out + out.err).split())
    assert "generated, so run `./demo.sh support github workflows` once the manifest is right; if the task moves" in said
    assert "look at by hand; if the task moves, it types the old word (`support site`): .github/workflows/own.yml: 1 line(s)" in said
    assert "generated, so run `./demo.sh support tasks generate` once the manifest is right; it says words that changed: orchestrator/cli.py" in said
    assert migratefirn.typed(tmp_path, []) == []


# --- the frozen metamodel ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("release, digest, holds", [
    ("0.99.0", "3bfc4b516840941eb5b7e66f2e575ad2bfede5042c909a32b73c3bbd5b8e37e5", b"TaskCommand typeOf"),
    ("0.100.0", "0b5ca38134fcbcb11a1d58f0e64f54f5b582e51ca812429784e8ac3a6819771c", b"SuiteGate typeOf"),
])
def test_the_frozen_metamodel_is_the_released_one(release, digest, holds):
    """Compared once with `modelfiles.kernel_files()` of the tag, file by file; the digest keeps it so. 0.100.0's was taken
    from the commit it is released from."""
    old = modelwords.frozen(release)
    assert hashlib.sha256(b"".join(name.encode() + b"\0" + data + b"\0" for name, data in old.files.items())).hexdigest() == digest
    assert old.output == modelfiles.OUTPUT
    assert holds in b"".join(old.files.values())
