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
        _load(_test("a: { command: own }", "b: { command: own, level: unit }", 'c: { command: "test:wheel", level: ui }',
                    "d:", "  command: own", more=suites))
    said = str(refused.value)
    assert said.startswith("demo.yaml: every test says its level and its type (si#450), and 5 do not.")
    level, type_ = (f"{key}: {' | '.join(words)}," for key, words in testlevels.ALLOWED.items())
    assert [line.strip() for line in said.splitlines() if line.startswith("  ")] == [
        "ci: test: tasks: a:", f"{level} {type_}", "ci: test: tasks: b:", type_, "ci: test: tasks: c:, and `level: ui` is none of the words", level,
        "ci: test: tasks: d:", level.rstrip(","), type_.rstrip(","), "suites: runs: lone:", f"{level} {type_}"]


def test_the_printed_lines_pasted_and_cut_to_one_word_load():
    text = _test("a: { command: own }", "b:", "  command: own")
    with pytest.raises(testlevels.Untold) as refused:
        _load(text)
    assert [place.written for place in refused.value.places] == ["ci: test: tasks: a:", "ci: test: tasks: b:"]
    lines = refused.value.said().splitlines()
    flow = lines[lines.index("  ci: test: tasks: a:") + 1]
    at = lines.index("  ci: test: tasks: b:")
    pasted = text.replace("a: { ", f"a: {{ {flow.strip()} ").replace("  command: own\n", "  command: own\n" + "".join(
        f"  {line}\n" for line in lines[at + 1:at + 3]))
    with pytest.raises(testlevels.Untold, match="and 2 do not") as again:   # pasted and forgotten
        _load(pasted)
    assert "is none of the words" in str(again.value)
    _load(pasted.replace(" | ".join(testlevels.LEVELS), "system").replace(" | ".join(testlevels.TYPES), "functional"))


def test_a_product_on_a_firn_model_is_told_in_its_form():
    with pytest.raises(testlevels.Untold) as refused:
        _load(_test("a: { command: own, type: functional }", more="suites:\n  runs:\n    - { name: lone, suite: t, junit: j.xml, results: clear }\n"))
    level = f'level = "{" | ".join(testlevels.LEVELS)}"'
    assert [line.strip() for line in refused.value.said(model=True).splitlines()[1:]] == [
        "ci test: `run a`".removeprefix("ci "), level, "suites: `runs lone`", level, f'type = "{" | ".join(testlevels.TYPES)}"']
    # several levels, too, as each form writes them
    assert 'or several (`level = "unit", "component"`)' in refused.value.said(model=True)
    assert "or several (`level: [unit, component]`)" in str(refused.value)


@pytest.mark.parametrize("name", ["unit", "system-security", "acceptance-ui"])
def test_a_name_says_neither(name):
    with pytest.raises(ValueError, match="and 1 does not"):
        _load(_test(f"{name}: {{ command: own }}"))


@pytest.mark.parametrize("said, why", [
    ("level: ui, type: functional", r"ci: test: tasks: shop:, and `level: ui` is none of the words\n +level: unit \| component"),
    ("level: unit, type: [functional, fast]", r"`type: fast` is none of the words\n +type: functional"),
    ("level: [], type: functional", r"and 1 does not"),
    ("level: [unit, unit], type: functional", r"`level:` says 'unit' twice"),
    ("level: 3, type: functional", r"`level: 3` is none"),
    ("level: ~, type: functional", r"and 1 does not"),
])
def test_a_value_no_reader_knows_is_refused_with_the_ones_there_are(said, why):
    with pytest.raises(ValueError, match=why):
        _load(_test(f"shop: {{ command: own, {said} }}"))


def test_a_value_of_a_suite_is_refused_as_one_of_a_task_is():
    with pytest.raises(ValueError, match=r"suites: runs: shop:, and `level: ui` is none of the words"):
        _load(_test(f"shop: {{ command: own, {FULL} }}", more=SUITES % ", level: ui"))


def test_the_tests_of_a_scaffolded_language_are_tests_where_the_scaffold_puts_them():
    """0.100.0 had `build unit` in its report. Left out in silence, its tests would be missed by nobody."""
    with pytest.raises(testlevels.Untold, match="ci: build: tasks: unit:"):
        _load("ci:\n  build:\n    tasks:\n      unit: { command: own }\n      analyse: { command: own }\n")


def test_a_level_on_a_task_that_only_plans_is_refused():
    with pytest.raises(ValueError, match="'test all' declares `level:` and tests nothing itself: it plans shop"):
        _load(_test(f"shop: {{ command: own, {FULL} }}", "all: { depends_on: [shop], help: All., level: unit }"))


# --- the catalogue -----------------------------------------------------------------------------------------------

#: Where a product says otherwise, because one package can be all it ships.
OF_ONE_PACKAGE = {
    "test:image", "test:image-provenance", "test:file", "test:host-file", "test:host-msi", "test:choco", "test:nuget",
    "test:wheel", "test:homebrew-formula", "test:homebrew-binary-formula", "test:vsix", "test:maven", "test:directory"}
#: What a product has to say, because its own tests run.
BOTH_ARE_THE_PRODUCTS = {"test:suite", "test:host-gradle"}


def test_each_test_command_of_the_catalogue_says_what_it_can():
    tests = {key: spec for key, spec in catalogue.load().commands.items() if key.startswith("test:")}
    assert testlevels.NO_TESTS <= set(tests)
    lacking = {key: testlevels.kind_of(spec).missing for key, spec in tests.items() if key not in testlevels.NO_TESTS}
    assert {key: missing for key, missing in lacking.items() if missing} == {key: ("level", "type") for key in BOTH_ARE_THE_PRODUCTS}
    assert not [key for key, spec in tests.items() if testlevels.wrong("level", testlevels.kind_of(spec).level)
                or testlevels.wrong("type", testlevels.kind_of(spec).type)]


def test_one_package_is_a_component_and_the_whole_product_where_the_task_says_so():
    tests = catalogue.load().commands
    assert artifactschema.DEFAULT_LEVEL == OF_ONE_PACKAGE
    assert {testlevels.kind_of(tests[key]).level for key in OF_ONE_PACKAGE} == {("component",)}
    said = _kinds(_test('wheel: { command: "test:wheel" }', 'msi: { command: "test:host-msi", level: system }')).tasks
    assert [kind.level for kind in said.values()] == [("component",), ("system",)]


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
    with pytest.raises(ValueError, match="^demo.yaml: ci: test: tasks: [a-z]+: `test:suite` runs .* names 'store', which is none of the entries \\(shop\\)$"):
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
    ("with: { paths: [t], requirements: r }", {"config", "timeout", "image", "network"})])
def test_a_suite_is_not_offered_the_options_of_the_other_form(given, offered):
    """`--timeout` typed for pytest went to pytest, and an option of the other form would take it and do nothing."""
    mf = _load(_test(f'shop: {{ command: "test:suite", {FULL}, {given} }}', more=SUITES % f', {FULL}'))
    spec = mf.tasks["test"]["shop"]
    # act: as the CLI assembles it, and as the generated module writes it
    live = inspect.signature(cli._bound(testrun.gate, spec, where="test shop")).parameters
    written = taskgen._params(testrun.gate, spec.with_, spec.params, where="x", left_out=testlevels.left_out(spec))
    # assert
    assert set(live) - {"ctx"} == {param.name for param in written if not param.pinned} == offered
