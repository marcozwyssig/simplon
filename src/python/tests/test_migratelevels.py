"""si#450: `support manifest migrate` writes the level a test's name says, and lists what a person has to write. AAA."""
import pytest
import yaml

from simplon.manifest import catalogue, load, testlevels
from simplon.tasks import migrate, migratelevels

HEAD = """\
product: demo
words: 2
commands:
  own: { impl: "demo.tasks:own", help: "Own." }
"""


def _doc(*lines: str, more: str = "") -> str:
    return HEAD + "ci:\n  test:\n    tasks:\n" + "".join(f"      {line}\n" for line in lines) + more


def _body(text: str, *path: "str | int") -> object:
    data = yaml.safe_load(text)
    for one in path:
        data = data[one]
    return data


def test_a_level_a_name_says_is_written_beside_the_command_and_the_type_is_left_to_a_person():
    text = _doc("system: { command: own }  # the lab", "acceptance-ui:", "  command: own  # slow", '  help: "Ui."')
    told = migratelevels.in_yaml(text)
    assert told.text == _doc("system: { command: own, level: system }  # the lab", "acceptance-ui:",
                             "  command: own  # slow", "  level: acceptance", '  help: "Ui."')
    assert told.moved == ("ci: test: tasks: system: level: system, which its name said",
                          "ci: test: tasks: acceptance-ui: level: acceptance, which its name said")
    assert len(told.open) == 1
    assert "2 test(s) do not say" in told.open[0] and "ci: test: tasks: system: `type:`\n" in told.open[0]
    assert "performance-efficiency" in told.open[0]


@pytest.mark.parametrize("name", ["backend", "systems", "ui-acceptance", "smoke"])
def test_a_name_that_is_no_level_gives_none(name):
    text = _doc(f"{name}: {{ command: own }}")
    told = migratelevels.in_yaml(text)
    assert told.text == text and not told.moved
    assert f"ci: test: tasks: {name}: `level:` and `type:`" in told.open[0]


SUITES = "suites:\n  runs:\n    - name: unit   # fast\n      suite: tests/unit\n      junit: j.xml\n      results: clear\n"


def test_a_suite_no_task_executes_gets_it_in_its_own_entry():
    told = migratelevels.in_yaml(_doc("backend: { command: own, level: system, type: safety }", more=SUITES))
    assert "    - name: unit   # fast\n      level: unit\n      suite:" in told.text
    assert "suites: runs: unit: `type:`" in told.open[0]


def test_a_task_that_executes_a_suite_has_the_level_of_the_suites_name():
    told = migratelevels.in_yaml(_doc('fast: { command: "test:suite", with: { name: unit } }', more=SUITES))
    assert _body(told.text, "ci", "test", "tasks", "fast") == {"command": "test:suite", "with": {"name": "unit"}, "level": "unit"}
    assert _body(told.text, "suites", "runs", 0, "name") == "unit" and "level" not in _body(told.text, "suites", "runs", 0)


def test_two_tasks_one_anchor_makes_one_are_left_to_a_person():
    text = _doc("system: &one { command: own }", "backend: *one")
    told = migratelevels.in_yaml(text)
    assert told.text == text and not told.moved
    assert "tasks: system: `level:` and `type:`" in told.open[0] and "tasks: backend: `level:`" in told.open[0]


def test_a_manifest_refused_for_another_reason_is_as_it_was_and_the_reason_is_said():
    text = _doc("system: { command: gone }")
    told = migratelevels.in_yaml(text)
    assert told.text == text and "is not known" in told.open[0] and "gone" in told.open[0]


def test_windows_line_ends_stay():
    text = _doc("system:", "  command: own").replace("\n", "\r\n")
    assert "command: own\r\n        level: system\r\n" in migratelevels.in_yaml(text).text


def test_what_the_migration_leaves_open_is_what_the_loader_refuses_and_filled_in_it_loads():
    text = migrate.migrate_text(_doc("system: { command: own }", "shop: { command: own }")).text
    with pytest.raises(testlevels.Untold) as refused:
        load.load(text, catalogue=catalogue.load())
    assert [(place.name, place.missing) for place in refused.value.places] == [
        ("test system", ("type",)), ("test shop", ("level", "type"))]
    filled = text.replace("level: system", "level: system, type: functional").replace(
        "shop: { command: own", "shop: { command: own, level: acceptance, type: usability")
    load.load(filled, catalogue=catalogue.load())
    assert migrate.migrate_text(filled) == migrate.Migration("current", filled)


def test_a_manifest_in_the_current_form_that_lacks_a_level_is_not_said_to_be_done():
    text = _doc("shop: { command: own }")
    result = migrate.migrate_text(text)
    assert result.status == "current" and "tasks: shop:" in result.checks[0]


# --- firn --------------------------------------------------------------------------------------------------------

MODEL = """\
demo typeOf Product {
  ci test typeOf Group {
    // command = "no" {
    run system typeOf Task {
      with one typeOf Value {
        command = "x"
      }
      command = own   // the lab
      input system typeOf Binding {
        artifact = app
      }
    }
    run odd typeOf simplon.pipeline.Task { command = own }
  }
  ci build typeOf Group {
    run system typeOf Task {
      command = own
    }
  }
  suites {
    runs unit {
      suite = "tests/{unit}"
    }
  }
}
"""


def _place(kind: str, name: str) -> testlevels.Place:
    return testlevels.Place(kind, name, name, ("level",))


def test_a_model_gets_it_below_what_the_task_or_the_suite_runs():
    said = {_place("tasks", "test system"): {"level": "system"}, _place("runs", "unit"): {"level": "unit"}}
    new = migratelevels.in_model({"src/firn/delivery/demo.firn": MODEL.encode()}, said)
    assert new["src/firn/delivery/demo.firn"].decode() == MODEL.replace(
        "      command = own   // the lab\n", '      command = own   // the lab\n      level = "system"\n').replace(
        '      suite = "tests/{unit}"\n', '      suite = "tests/{unit}"\n      level = "unit"\n')


@pytest.mark.parametrize("name, files", [
    ("test gone", {"a.firn": MODEL}), ("test system", {"a.firn": MODEL, "b.firn": MODEL})])
def test_a_task_whose_place_in_the_model_is_not_certain_is_left_alone(name, files):
    given = {path: text.encode() for path, text in files.items()}
    assert migratelevels.in_model(given, {_place("tasks", name): {"level": "system"}}) == given


def test_an_addition_the_new_manifest_does_not_have_is_not_said_to_be_written():
    text = _doc("system: { command: own }")
    said, _ = migratelevels.wanted(text)
    assert migratelevels.proved(said, text, text) and migratelevels.told(said, text)[0] == ()
    assert not migratelevels.proved(said, text, text.replace("command: own", "command: own, help: x"))


# --- test:unit ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("words, bodies, members, runs", [("", "tasks", "commands", "task"), ("words: 2\n", "commands", "tasks", "command")])
def test_a_test_unit_task_is_a_suite_of_level_unit_and_type_functional_and_loads(words, bodies, members, runs):
    text = f"""product: demo
{words}{bodies}:
  own: {{ impl: "demo.tasks:own", help: "Own." }}
ci:
  test:
    {members}:
      fast:
        {runs}: "test:unit"   # quick
        with: {{ paths: [tests/unit], requirements: r.txt }}
"""
    result = migrate.migrate_text(text)
    assert result.status == "migrated" and not result.checks
    assert """      fast:
        command: "test:suite"   # quick
        level: unit
        type: functional
        with: { paths: [tests/unit], requirements: r.txt }
""" in result.text
    load.load(result.text, catalogue=catalogue.load())
