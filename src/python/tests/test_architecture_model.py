"""si#1418: what holds for simplon's architecture model in the text of its `.firn` files, read without firn."""
import re

import pytest
import yaml

import ownmanifest
import sitepages
from conftest import ROOT
from generated import architecture
from simplon.manifest import catalogue, load, testlevels
from simplon.tasks import cipipeline

#: The two classes of what runs. Decided on si#1418: neither is typed per kind, because the type is in the command and in the
#: kind of the artifact. One subclass narrows the reference to simplon's own class. Named and not counted: a reading that
#: misses a spelling would find none, and "at most one" would call that right.
GENERAL = {"Filter": {"TaskFilter"}, "Pipe": {"ArtifactPipe"}}
#: Both spellings of the metaclass: with firn.core imported it is `Class` alone.
CLASS = re.compile(r"^(\w+) typeOf (?:firn\.core\.)?Class extends ([^{]*)\{", re.M)


def _parents(text: str) -> dict[str, set[str]]:
    """Each class of `text` with the short names of what it extends."""
    return {name: {parent.strip().rpartition(".")[2] for parent in parents.split(",")}
            for name, parents in CLASS.findall(text)}


def _below(parents: dict[str, set[str]], general: str) -> set[str]:
    """Every class below `general`, at any depth."""
    found: set[str] = set()
    while more := {name for name, above in parents.items() if above & (found | {general})} - found:
        found |= more
    return found


def _model() -> str:
    files = sorted((ROOT / "src" / "firn").rglob("*.firn"))
    assert files, "no .firn file below src/firn - this is measuring nothing"
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


@pytest.mark.parametrize("general", GENERAL)
def test_a_filter_and_a_pipe_have_no_class_per_kind(general):
    assert _below(_parents(_model()), general) == GENERAL[general]


def test_a_class_per_kind_is_found_at_any_depth():
    text = """
TaskFilter typeOf firn.core.Class extends simplon.patterns.Filter {
}
ImageFilter typeOf firn.core.Class extends firn.core.NamedResource, simplon.architecture.TaskFilter {
}
WheelFilter typeOf Class extends TaskFilter {
}
Other typeOf firn.core.Class extends simplon.pipeline.FilterTable {
}
"""
    assert _below(_parents(text), "Filter") == {"TaskFilter", "ImageFilter", "WheelFilter"}


def test_simplon_deploys_nothing_so_the_runtime_view_leaves_that_binding_out():
    """`deploy: source:` hands an artifact to `deploy:up` without a binding in the model: the YAML loader makes it
    (`ports.SECTION_BOUND`). simplon has no such section, so the selectors of `PipelineView` do not ask for it."""
    assert "deploy" not in ownmanifest.document(), (
        "simplon deploys something now: add `deploy: source:` to the selectors of PipelineView (arc42.firn), then run "
        "`build architecture-decorate`")


def _commands(node: dict, path: tuple[str, ...] = ()) -> dict[str, dict]:
    """Every command of simplon's manifest as its words, the nested ones included."""
    found: dict[str, dict] = {}
    for name, body in (node.get("tasks") or {}).items():
        words = (*path, name)
        found[" ".join(words)] = body if isinstance(body, dict) else {"command": body}
        found.update(_commands(found[" ".join(words)], words))
    return found


def test_the_runtime_view_holds_the_bound_commands_and_artifacts_and_no_other():
    """`build architecture-decorate` adds and removes both; one too many made `test architecture` red nowhere."""
    commands = {words: body for phase, group in ownmanifest.document()["ci"].items() if isinstance(group, dict)
                for words, body in _commands(group, (phase,)).items()}
    bound = {words: [name for side in ("consumes", "produces") for port in (body.get(side) or {}).values()
                     for name in ([port] if isinstance(port, str) else port)] for words, body in commands.items()}
    # an aggregate has a port and no task of its own: what it runs are the filters
    filters = {words for words, names in bound.items() if names and "command" in commands[words]}
    assert len(filters) > 5, "no port in the manifest - this is measuring nothing"
    assert sorted(architecture.FILTERS) == sorted(filters)
    assert sorted(architecture.PIPES) == sorted({name for names in bound.values() for name in names})


def test_the_filters_stand_in_the_order_of_the_phases():
    phases = [words.split()[0] for words in architecture.FILTERS]
    assert phases == sorted(phases, key=["build", "test", "release"].index)


@pytest.mark.parametrize("gate, workflow, groups", [
    ("main is green", "ci.yml", "build|test"), ("a release is published", "release.yml", "test")])
def test_a_gate_names_every_command_its_workflow_runs(gate, workflow, groups):
    # a job with a machine per platform names its launcher in the matrix
    ran = set(re.findall(rf"(?:simplon\.sh|{re.escape(cipipeline.CELL_ENTRY)}) ((?:{groups}) [\w-]+)",
                         (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")))
    # the two the kernel places: one shows the verdicts of the others, the other says where the files stand
    ran -= {"test report", "test layout"}
    assert len(ran) > 3, "no command in the workflow - this is measuring nothing"
    assert {command for name, command in architecture.GATES if name == gate} == ran


def test_every_test_is_decided_by_a_gate_or_by_a_person():
    decided = {command for _, command in architecture.GATES}
    assert [name for name, command, manual, *_ in architecture.TESTS if not manual and command not in decided] == []


def test_each_test_has_the_level_and_the_type_its_task_has():
    """One element of the model per level and type, where a task has several (si#450)."""
    data = ownmanifest.document()
    said = testlevels.of(load.load(yaml.safe_dump(data), catalogue=catalogue.load()).tasks, testlevels.runs(data)).tasks
    drawn = {command: testlevels.Kind(
        tuple(level for level in testlevels.LEVELS if (command, level) in {(one[1], one[3]) for one in architecture.TESTS}),
        tuple(type_ for type_ in testlevels.TYPES if (command, type_) in {(one[1], one[4]) for one in architecture.TESTS}))
        for _, command, *_ in architecture.TESTS}
    assert drawn == said


def test_a_test_is_static_where_its_command_is():
    tasks = _commands(ownmanifest.document()["ci"]["test"], ("test",))
    static = {command for _, command, _, _, _, static in architecture.TESTS if static}
    page = (sitepages.CONTENT / "with-what" / "coordinates.md").read_text(encoding="utf-8")
    marked = set(re.findall(r"^- `(test:[\w-]+)`.*, static$", page, re.MULTILINE))
    assert len(marked) > 3 and static == {words for words, task in tasks.items() if task.get("command") in marked}
