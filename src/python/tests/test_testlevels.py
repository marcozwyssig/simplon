"""si#450: `level:` and `type:` of a test: who says them, what is refused, and what the report's readers get. AAA."""
import inspect

import pytest
import yaml

from simplon import cli
from simplon.manifest import catalogue, load, testlevels
from simplon.manifest.testlevels import Kind
from simplon.model import artifactschema
from simplon.tasks import taskgen, testrun

HEAD = """\
product: demo
words: 2
commands:
  own: { impl: "demo.tasks:own", help: "Own." }
  typed: { impl: "demo.tasks:own", help: "Own.", level: unit, type: functional }
"""


def _load(body: str):
    return load.load(HEAD + body, catalogue=catalogue.load(), manifest_path="demo.yaml")


def _kinds(body: str) -> testlevels.Kinds:
    return testlevels.of(_load(body).tasks, testlevels.runs(yaml.safe_load(HEAD + body)))


def _test(*lines: str, more: str = "") -> str:
    return "ci:\n  test:\n    tasks:\n" + "".join(f"      {line}\n" for line in lines) + more


FULL = "level: system, type: functional"


# --- who says it -------------------------------------------------------------------------------------------------


def test_a_task_says_it_with_one_word_or_a_list():
    said = _kinds(_test("shop: { command: own, level: [system, acceptance], type: security }")).tasks
    assert said == {"test shop": Kind(("system", "acceptance"), ("security",))}


def test_a_task_says_what_its_command_leaves_open_and_wins_over_what_it_says():
    said = _kinds(_test("shop: { command: typed }", "price: { command: typed, level: component }",
                        'types: { command: "test:typecheck-python" }')).tasks
    assert said == {"test shop": Kind(("unit",), ("functional",)), "test price": Kind(("component",), ("functional",)),
                    "test types": Kind(("unit",), ("maintainability",))}


SUITES = "suites:\n  runs:\n    - { name: shop, suite: tests/shop, junit: j.xml, results: clear%s }\n"


@pytest.mark.parametrize("task, run", [
    ('shop: { command: "test:suite", with: { name: shop } }', f", {FULL}"),
    ('shop: { command: "test:suite" }', f", {FULL}"),
    (f'shop: {{ command: "test:suite", {FULL} }}', ""),
    ('any-word: { command: "test:suite", with: { name: shop }, level: system }', ", type: functional"),
    ("shop: { command: own }", f", {FULL}"),
])
def test_a_suite_and_the_task_that_stands_for_it_say_it_once_for_both(task, run):
    kinds = _kinds(_test(task, more=SUITES % run))
    assert set(kinds.tasks.values()) == set(kinds.runs.values()) == {Kind(("system",), ("functional",))}


def test_a_suite_that_runs_a_command_has_the_commands_level():
    suites = 'suites:\n  runs:\n    - { name: shop, command: "test backend", results: clear }\n'
    kinds = _kinds(_test(f"backend: {{ command: own, {FULL} }}", more=suites))
    assert kinds.runs == {"shop": Kind(("system",), ("functional",))}


# --- which tasks are tests ---------------------------------------------------------------------------------------


def test_a_task_that_plans_or_reports_is_no_test_and_one_elsewhere_that_says_a_level_is():
    said = _kinds(_test(f"shop: {{ command: own, {FULL} }}", "all: { depends_on: [shop], help: All. }",
                        'report: { command: "test:report" }',
                        more="  build:\n    tasks:\n      app: { command: own }\n      unit: { command: typed }\n")).tasks
    assert set(said) == {"test shop", "build unit"}


# --- what is refused ---------------------------------------------------------------------------------------------


def test_every_test_nobody_describes_is_named_at_once_with_the_place_and_the_key():
    suites = "suites:\n  runs:\n    - { name: lone, suite: tests/lone, junit: j.xml, results: clear }\n"
    with pytest.raises(ValueError) as refused:
        _load(_test("a: { command: own }", "b: { command: own, level: unit }", 'c: { command: "test:wheel" }',
                    more=suites))
    said = str(refused.value)
    assert said.startswith("demo.yaml: every test says its level and its type (si#450), and 4 do not.")
    assert [line.strip() for line in said.splitlines() if line.startswith("  ")] == [
        "ci: test: tasks: a: `level:` and `type:`", "ci: test: tasks: b: `type:`", "ci: test: tasks: c: `level:`",
        "suites: runs: lone: `level:` and `type:`"]
    assert all(word in said for words in testlevels.ALLOWED.values() for word in words)


@pytest.mark.parametrize("name", ["unit", "system-security", "acceptance-ui"])
def test_a_name_says_neither(name):
    with pytest.raises(ValueError, match="and 1 does not"):
        _load(_test(f"{name}: {{ command: own }}"))


@pytest.mark.parametrize("said, why", [
    ("level: ui, type: functional", r"task 'test shop': `level:` is one of unit, component, .*, and 'ui' is none"),
    ("level: unit, type: [functional, fast]", r"`type:` is one of .*, and 'fast' is none"),
    ("level: [], type: functional", r"`level:` is one of .*, and the list is empty"),
    ("level: [unit, unit], type: functional", r"`level:` names 'unit' twice"),
    ("level: 3, type: functional", r"and '3' is none"),
    ("level: ~, type: functional", r"and 1 does not"),
])
def test_a_value_no_reader_knows_is_refused_with_the_ones_there_are(said, why):
    with pytest.raises(ValueError, match=why):
        _load(_test(f"shop: {{ command: own, {said} }}"))


def test_a_value_of_a_suite_is_refused_as_one_of_a_task_is():
    with pytest.raises(ValueError, match=r"suites\.runs\.shop: `level:` is one of"):
        _load(_test(f"shop: {{ command: own, {FULL} }}", more=SUITES % ", level: ui"))


def test_a_level_on_a_task_that_only_plans_is_refused():
    with pytest.raises(ValueError, match="'test all' declares `level:` and tests nothing itself: it plans shop"):
        _load(_test(f"shop: {{ command: own, {FULL} }}", "all: { depends_on: [shop], help: All., level: unit }"))


# --- the catalogue -----------------------------------------------------------------------------------------------

#: What a product has to say, because the command cannot know it: which part of the product the artifact is.
LEVEL_IS_THE_PRODUCTS = {
    "test:image", "test:image-provenance", "test:file", "test:host-file", "test:host-msi", "test:choco", "test:nuget",
    "test:wheel", "test:homebrew-formula", "test:homebrew-binary-formula", "test:vsix", "test:maven", "test:directory"}
#: And where it is the product's own tests that run.
BOTH_ARE_THE_PRODUCTS = {"test:suite", "test:host-gradle"}


def test_each_test_command_of_the_catalogue_says_what_it_can():
    tests = {key: spec for key, spec in catalogue.load().commands.items() if key.startswith("test:")}
    assert testlevels.NO_TESTS <= set(tests)
    lacking = {key: testlevels.kind_of(spec, key).missing for key, spec in tests.items() if key not in testlevels.NO_TESTS}
    assert {key for key, missing in lacking.items() if missing == ("level",)} == LEVEL_IS_THE_PRODUCTS
    assert {key for key, missing in lacking.items() if missing == ("level", "type")} == BOTH_ARE_THE_PRODUCTS
    assert not {key for key, missing in lacking.items() if missing == ("type",)}
    assert artifactschema.STATIC <= set(tests) - testlevels.NO_TESTS - BOTH_ARE_THE_PRODUCTS


# --- the two forms of test:suite ---------------------------------------------------------------------------------


@pytest.mark.parametrize("given, wrong", [
    ("paths: [t]", "has `paths:` without `requirements:`"), ("requirements: r", "has `requirements:` without `paths:`"),
    ("config: c", "has `config:` without `paths:`"), ("name: shop, paths: [t], requirements: r", "has `name:` beside `paths:`"),
    ("name: shop, timeout: 3", "has `name:` beside `timeout:`"),
    ("", "says no `paths:`, while the manifest has no `suites: runs:`")])
def test_half_of_a_form_and_a_mixture_are_refused_with_both_forms(given, wrong):
    with pytest.raises(ValueError) as refused:
        _load(_test(f'shop: {{ command: "test:suite", {FULL}, with: {{ {given} }} }}'))
    assert str(refused.value).endswith(f"and this one {wrong}")
    assert "ci: test: tasks: shop:" in str(refused.value) and "with: { name: <entry> }" in str(refused.value)


def test_an_entry_that_is_not_there_is_refused_and_one_that_may_be_typed_is_not():
    task = f'one: {{ command: "test:suite", {FULL}%s }}'
    with pytest.raises(ValueError, match="names 'store', which is none of the entries \\(shop\\)$"):
        _load(_test(task % ", with: { name: store }", more=SUITES % f", {FULL}"))
    _load(_test(task % "", more=SUITES % f", {FULL}"))


def test_a_suite_over_directories_stands_for_no_entry_of_suites():
    with_paths = "with: { paths: [t], requirements: r }"
    kinds = _kinds(_test(f'shop: {{ command: "test:suite", level: unit, type: functional, {with_paths} }}',
                         f'other: {{ command: own, {FULL} }}', more=SUITES % f", {FULL}"))
    assert kinds.tasks["test shop"] == Kind(("unit",), ("functional",))
    assert kinds.runs["shop"] == Kind(("system",), ("functional",))


@pytest.mark.parametrize("given, offered", [
    ("with: { name: shop }", {"binary"}), ("help: x", {"name", "binary"}),
    ("with: { paths: [t], requirements: r }", {"config", "timeout"})])
def test_a_suite_is_not_offered_the_options_of_the_other_form(given, offered):
    """`--timeout` typed for pytest went to pytest, and an option of the other form would take it and do nothing."""
    mf = _load(_test(f'shop: {{ command: "test:suite", {FULL}, {given} }}', more=SUITES % f', {FULL}'))
    spec = mf.tasks["test"]["shop"]
    # act: as the CLI assembles it, and as the generated module writes it
    live = inspect.signature(cli._bound(testrun.gate, spec, where="test shop")).parameters
    written = taskgen._params(testrun.gate, spec.with_, spec.params, where="x", left_out=testlevels.left_out(spec))
    # assert
    assert set(live) - {"ctx"} == {param.name for param in written if not param.pinned} == offered
