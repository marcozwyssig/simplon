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
    assert "2 test(s) do not say" in told.open[0] and "  ci: test: tasks: system:\n      type: functional | " in told.open[0]
    assert "performance-efficiency" in told.open[0]


@pytest.mark.parametrize("name", ["backend", "systems", "ui-acceptance", "smoke"])
def test_a_name_that_is_no_level_gives_none(name):
    text = _doc(f"{name}: {{ command: own }}")
    told = migratelevels.in_yaml(text)
    assert told.text == text and not told.moved
    assert f"  ci: test: tasks: {name}:\n      level: unit | component" in told.open[0]


SUITES = "suites:\n  runs:\n    - name: unit   # fast\n      suite: tests/unit\n      junit: j.xml\n      results: clear\n"


def test_a_suite_no_task_executes_gets_it_in_its_own_entry():
    told = migratelevels.in_yaml(_doc("backend: { command: own, level: system, type: safety }", more=SUITES))
    assert "    - name: unit   # fast\n      level: unit\n      suite:" in told.text
    assert "  suites: runs: unit:\n      type: functional | " in told.open[0]


def test_a_task_that_executes_a_suite_has_the_level_of_the_suites_name():
    told = migratelevels.in_yaml(_doc('fast: { command: "test:suite", with: { name: unit } }', more=SUITES))
    assert _body(told.text, "ci", "test", "tasks", "fast") == {"command": "test:suite", "with": {"name": "unit"}, "level": "unit"}
    assert _body(told.text, "suites", "runs", 0, "name") == "unit" and "level" not in _body(told.text, "suites", "runs", 0)


def test_two_tasks_one_anchor_makes_one_are_left_to_a_person():
    text = _doc("system: &one { command: own }", "backend: *one")
    told = migratelevels.in_yaml(text)
    assert told.text == text and not told.moved
    assert "tasks: system:\n      level: unit" in told.open[0] and "tasks: backend:\n      level: unit" in told.open[0]


@pytest.mark.parametrize("why", ["gone", "nowhere"])
def test_of_a_manifest_refused_for_another_reason_the_reason_is_said_and_what_is_known(why):
    bad = "bad: { command: gone, level: unit, type: functional }" if why == "gone" else "bad: { depends_on: [nowhere], help: x }"
    text = _doc("system: { command: own }", 'types: { command: "test:typecheck-python" }', bad, more=SUITES)
    told = migratelevels.in_yaml(text)
    assert told.text == text.replace("system: { command: own }", "system: { command: own, level: system }").replace(
        "name: unit   # fast\n", "name: unit   # fast\n      level: unit\n")
    assert "refused for another reason" in told.open[0] and why in told.open[0]
    assert "2 test(s)" in told.open[1] and "tasks: system:\n      type: " in told.open[1] and "runs: unit:\n" in told.open[1]


def test_what_a_test_unit_task_was_is_written_in_the_first_run_whatever_else_is_wrong():
    text = _doc('fast: { command: "test:unit", with: { paths: [t], requirements: r.txt } }', "bad: { command: gone }")
    first = migrate.migrate_text(text)
    assert _body(first.text, "ci", "test", "tasks", "fast", "level") == "unit"
    assert _body(first.text, "ci", "test", "tasks", "fast", "type") == "functional"
    # nothing is left to forget: the next run has only the reason
    assert [line for line in migrate.migrate_text(first.text).checks if "fast" in line] == []


def test_the_tasks_with_the_default_of_one_package_are_named_and_a_name_that_said_a_level_is_kept():
    text = _doc('app: { command: "test:image" }', 'system-image: { command: "test:image" }',
                'whole: { command: "test:wheel", level: system }')
    result = migrate.migrate_text(text)
    assert _body(result.text, "ci", "test", "tasks", "system-image", "level") == "system"
    assert "level" not in _body(result.text, "ci", "test", "tasks", "app")
    assert result.note.startswith("1 task(s) look at one package, image or file") and "`test app`. Write `level: system`" in result.note
    assert not result.checks
    assert migrate.migrate_text(_doc("shop: { command: own, level: system, type: safety }")).note == ""


def test_the_scaffolded_tests_of_a_language_get_their_level():
    text = HEAD + "ci:\n  build:\n    tasks:\n      unit: { command: own }\n      analyse: { command: own }\n"
    told = migratelevels.in_yaml(text)
    assert told.text == text.replace("unit: { command: own }", "unit: { command: own, level: unit }")
    assert "1 test(s)" in told.open[0]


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


@pytest.mark.parametrize("model, several", [(False, "(`level: [unit, component]`)"), (True, '(`level = "unit", "component"`)')])
def test_what_a_person_has_to_write_is_said_in_the_form_of_the_product(model, several):
    text = _doc("own: { command: own }")
    said, _ = migratelevels.wanted(text)
    (check,) = migratelevels.told(said, text, model=model).open
    assert f"leave the right word of each, or several {several}. `level` is" in check


def test_an_addition_the_new_manifest_does_not_have_is_not_said_to_be_written():
    text = _doc("system: { command: own }")
    said, _ = migratelevels.wanted(text)
    assert migratelevels.proved(said, text, text) and migratelevels.told(said, text).moved == ()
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
