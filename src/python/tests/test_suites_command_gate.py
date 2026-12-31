"""si#106: a gate whose runner is a COMMAND in the product's own tree, and the wrong green it removes.

THE CASE, measured on a containerised toolchain rather than argued. `simplon.tasks.testrun.SuiteRun` took a
pytest root (`suite:`) or a product callable (`impl:`). A `toolchain:run` command is neither - it is a
COMMAND in the tree - so a product whose test runner is `ctest`, `dotnet test` or `gradle test` got an
exit code and no verdict at all: no `setup-failed`, no `SIMPLON_SETUP_FAILED` marker, no allure results,
no archive.

AND ONE STEP WORSE THAN THAT, which is what the first test below pins. On the C++ product:

    $ ./cppdemo.sh build compile     # a deliberate type error
    error: cannot initialize a variable of type 'int' with an lvalue of type 'const char *'
    rc 2
    $ ./cppdemo.sh build unit        # ctest, over the binaries the failed compile did not replace
    100% tests passed, 0 tests failed out of 3
    rc 0

Two commands, no gate between them, and the second one is a POSITIVELY WRONG GREEN: three passing tests
reported for a product that does not compile. Nothing in the kernel could see the pair, because neither
half was a gate.

WHAT THE FIX IS. A gate may name a command (`command: "build unit"`), and its setup may name one too
(`preamble: "build compile"`). The kernel runs the setup first, and a non-zero setup rc is `SETUP_FAILED`
with the body NEVER RUN - the same rule a pytest gate's preamble has always had, which is exactly the
sentence this case needs: the suite did not run, so the run has learned nothing about the product.

Every command here resolves through the product's real manifest, deliberately: the gate runs a command
the way the CLI runs it - the impl the `command:` names, with the command's own `with:` pinned - so a test
that stubbed the resolution would verify the stub and not the seam.

AND THAT WAS ONLY HALF TRUE, WHICH IS si#136. The manifest is real; every command in it resolved to
`simplon.test_impls:pinned_rc`, a body that takes no CLI context - and the command a C++ or a .NET level
actually has is a `toolchain:run` one, whose body takes one and was therefore refused outright. So this
file proved the sequencing over a shape no product writes, and stayed green while the kind was
unreachable for exactly the products it was invented for. `reads_the_command_path` below is the shape
that was missing, and `tests/test_suites_command_gate_e2e.py` drives the real coordinate in the real
image - because the defect was that everything here is a stub, and a better stub does not repair it.

AAA throughout.
"""
import textwrap

import pytest
import typer

from simplon.manifest import context
from simplon import test_impls
from simplon.manifest.context import ProductContext
from simplon.tasks import runreport, testrun
from simplon.kernel.verdict import Verdict

RESULTS = testrun.RESULTS

#: A C++ product's build commands, as the manifest declares them: two commands over one body, each
#: pinning the rc the measurement above observed. `pinned_rc` records its call, so a test can assert
#: that a command did NOT run - which is half of what the wrong green is about.
MANIFEST = """
product: cppdemo
words: 2
commands:
  toolchain: {{ impl: "simplon.test_impls:pinned_rc", help: "Run a pinned toolchain image." }}
  gate:      {{ impl: "simplon.tasks.testrun:gate", help: "Run a declared level.", passthrough_args: true }}
  accept:    {{ impl: "simplon.tasks.testrun:accept_cmd", help: "Run every level.", passthrough_args: true }}
  ctxbody:   {{ impl: "test_suites_command_gate:reads_the_command_path", help: "Takes a CLI context." }}
  strict:    {{ impl: "simplon.test_impls:needs_a_value", help: "Needs a value nothing pins." }}
  framed:    {{ impl: "test_suites_command_gate:framed_body", help: "A body with a typer default." }}
ci:
  build:
    tasks:
      compile: {{ command: toolchain, with: {{ rc: {compile_rc}, tag: "compile" }}, help: "Compile." }}
      unit:    {{ command: toolchain, level: unit, type: functional, with: {{ rc: {unit_rc}, tag: "unit", marker: "{marker}" }}, help: "ctest." }}
      loose:   {{ command: strict, help: "Nothing pinned at all." }}
      framed:  {{ command: framed, help: "A body whose default is a typer declaration." }}
      typo:    {{ command: toolchain, with: {{ rc: 0, tagg: "unit" }}, help: "A `with:` key with a typo in it." }}
      mistyped: {{ command: toolchain, with: {{ rc: 0, tag: true }}, help: "A `with:` value YAML typed as a bool." }}
      all:     {{ depends_on: ["compile"], help: "Plans other commands, runs none of its own." }}
      planned: {{ command: toolchain, with: {{ rc: 0, tag: "planned" }}, depends_on: ["compile"], help: "Plans, then runs." }}
  test:
    tasks:
      unit:   {{ command: gate, level: unit, type: functional, with: {{ name: "unit" }}, help: "The gate itself." }}
      accept: {{ command: accept, level: system, type: functional, help: "Every gate, in order." }}
      ctx:    {{ command: ctxbody, level: system, type: functional, with: {{ rc: 0 }}, help: "A body whose first parameter is a context." }}
"""


@pytest.fixture(autouse=True)
def _calls():
    """`test_impls.CALLS` is a module-level list, so the isolation has to be structural rather than a
    line every arrange has to remember. Cleared on both sides: a test that leaves entries behind must not
    reach the next one, and one that inherits them must not read them as its own."""
    test_impls.CALLS.clear()
    yield
    test_impls.CALLS.clear()


def _product(monkeypatch, tmp_path, *, compile_rc=0, unit_rc=0, marker=""):
    """A product rooted at `tmp_path` whose manifest declares the two toolchain commands."""
    (tmp_path / "cppdemo.yaml").write_text(
        textwrap.dedent(MANIFEST.format(compile_rc=compile_rc, unit_rc=unit_rc, marker=marker)),
        encoding="utf-8")
    monkeypatch.setattr(context, "_current",
                        ProductContext("cppdemo", tmp_path, tmp_path / "cppdemo.yaml"))


def _section(*gates, **overrides):
    """An otherwise complete `suites:` section around the given gates, so a refusal can only be about
    the gates - every other key it needs is present and valid."""
    section = {"reports": "build/reports", "runs": list(gates),
               "report": {"parent_suite": "Cpp", "merge": ["build/test-results"]}}
    section.update(overrides)
    return {"suites": section}


def _results_dir(tmp_path):
    return tmp_path / "build" / "reports" / RESULTS


def framed_body(deep: bool = typer.Option(False, "--deep", help="A typer DECLARATION, not a value.")):
    """A body in the shape two consumer products still write: its default is a `typer.Option(...)`.

    Typer resolves that into the value behind it; a direct call does not. It lives here rather than in
    `simplon.test_impls`, whose bodies are deliberately framework-free.
    """
    test_impls.CALLS.append(("framed_body", deep))
    return 0


def reads_the_command_path(ctx, rc: int = 0):
    """A body shaped like `simplon.tasks.toolchain:run_toolchain` - a leading CLI context it reads exactly
    one attribute off, and payload the manifest pins (si#136).

    It lives here rather than in `simplon.test_impls` for `framed_body`'s reason: those bodies are
    deliberately framework-free, and this one's whole point is the parameter a framework supplies.
    """
    test_impls.CALLS.append(("reads_the_command_path", ctx.command_path))
    return rc


def _cfg(*gates, merge=()):
    return testrun.Suites(reports="build/reports", filtered_results=f"{RESULTS}-filtered",
                          runs=gates, merge=tuple(merge), parent_suite="Cpp")


def _ran():
    """The tags of the commands that actually ran, in order."""
    return [call[1] for call in test_impls.CALLS if call[0] == "pinned_rc"]


# --- the wrong green -----------------------------------------------------------------------------


def test_a_gate_whose_build_command_failed_never_reports_the_test_command_as_passed(monkeypatch,
                                                                                    tmp_path):
    """si#106's measurement, as a gate: the compile exits 2 and the test command must not run at all,
    let alone report green off the binaries the failed compile left standing."""
    # arrange: the compile fails, the test command would pass
    _product(monkeypatch, tmp_path, compile_rc=2, unit_rc=0)
    gate = testrun.SuiteRun(name="unit", command="build unit", preamble="build compile", results="clear")

    # act
    gv = testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: the run learned nothing about the product, and says so
    assert gv.verdict is Verdict.SETUP_FAILED, f"a failed build reported {gv.verdict}: {gv.line}"
    assert gv.rc == 2, f"the gate lost the build's own rc: {gv.rc}"
    assert not gv.ok
    assert _ran() == ["compile"], (
        f"the test command ran over the binaries a failed compile left behind: {_ran()}")


def test_the_setup_that_succeeded_lets_the_body_run_and_the_gate_reports_it(monkeypatch, tmp_path):
    """The other half of the pair: a compile that works is not a verdict of its own, it is the setup the
    test command needed, and what the gate reports is what the test command found."""
    # arrange: both commands green
    _product(monkeypatch, tmp_path, compile_rc=0, unit_rc=0)
    gate = testrun.SuiteRun(name="unit", command="build unit", preamble="build compile", results="clear")

    # act
    gv = testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: both ran, in that order, and the verdict is the body's
    assert _ran() == ["compile", "unit"], f"the gate ran {_ran()}"
    assert gv.verdict is Verdict.PASSED and gv.rc == 0 and gv.ok


def test_a_red_command_gate_names_the_command_and_claims_nothing_about_a_suite(monkeypatch, tmp_path):
    """#65 on the new kind. The kernel ran a command, not a suite, so the record says which command
    returned the rc rather than borrowing 'the suite ran and reported failures' - a sentence about
    something nobody here observed."""
    # arrange: the test command itself is red
    _product(monkeypatch, tmp_path, unit_rc=1)
    gate = testrun.SuiteRun(name="unit", command="build unit", results="clear")

    # act
    gv = testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert
    assert gv.verdict is Verdict.FAILED and gv.rc == 1
    assert "'build unit' returned this rc" in gv.line, gv.line
    assert "the suite ran and reported failures" not in gv.line, gv.line


def test_the_gate_runs_the_command_with_the_with_block_the_manifest_pinned(monkeypatch, tmp_path):
    """THE SEAM, stated as a measurement: the gate runs the command the way the CLI runs it - the body
    its `command:` names, with its own `with:` pinned - so the verdict is about the command a person types
    and the two cannot drift into meaning different things."""
    # arrange: the manifest pins a different rc and tag per command over ONE body
    _product(monkeypatch, tmp_path, compile_rc=0, unit_rc=3)
    gate = testrun.SuiteRun(name="unit", command="build unit", preamble="build compile", results="clear")

    # act
    gv = testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: each call carries the values ITS command pinned, not the other's
    assert test_impls.CALLS == [("pinned_rc", "compile", 0), ("pinned_rc", "unit", 3)]
    assert gv.rc == 3


def test_a_command_gate_reaches_the_setup_marker_like_every_other_gate(monkeypatch, tmp_path):
    """#59 carried over. A runner that knows its own preparation fell over says so through the marker
    file, and its claim wins over the rc it returned - including over a green one."""
    # arrange: the command exits 0 and drops the marker anyway
    _product(monkeypatch, tmp_path, unit_rc=0, marker="the container never started")
    gate = testrun.SuiteRun(name="unit", command="build unit", results="clear")

    # act
    gv = testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert
    assert gv.verdict is Verdict.SETUP_FAILED, f"the marker was ignored: {gv.line}"
    assert gv.stage == "the container never started"
    assert gv.rc != 0, "a red record with a green exit is the confusion the marker exists against"


def test_a_command_precondition_stops_the_gate_and_clears_nothing(monkeypatch, tmp_path):
    """A command gate's precondition is a command too - a product with no Python in it must not have to
    write a Python body to reach a hook. A failed one is NOT_RUN: nothing was prepared or cleared, and
    the previous archive stands."""
    # arrange: the health check is red, and there is a previous run's archive to protect
    _product(monkeypatch, tmp_path, compile_rc=1)
    _results_dir(tmp_path).mkdir(parents=True)
    (_results_dir(tmp_path) / "from-the-last-run.json").write_text("{}", encoding="utf-8")
    gate = testrun.SuiteRun(name="unit", command="build unit", precondition="build compile",
                        results="clear")

    # act
    gv = testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert
    assert gv.verdict is Verdict.NOT_RUN and gv.rc == 1
    assert _ran() == ["compile"], f"the body ran after a red precondition: {_ran()}"
    assert (_results_dir(tmp_path) / "from-the-last-run.json").exists(), (
        "a gate that never started cleared the last real run's archive")


def test_a_command_gate_may_own_the_results_dir_and_still_writes_nothing_into_it(monkeypatch, tmp_path):
    """si#61's property on the third kind. `results: clear` says whose run the directory is, not what
    the kernel learned - and the kernel learns exactly one number from a command."""
    # arrange
    _product(monkeypatch, tmp_path)
    _results_dir(tmp_path).mkdir(parents=True)
    (_results_dir(tmp_path) / "from-the-last-run.json").write_text("{}", encoding="utf-8")
    gate = testrun.SuiteRun(name="unit", command="build unit", results="clear")

    # act
    gv = testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: emptied, owned, and left empty
    assert gv.owned_results
    assert list(_results_dir(tmp_path).iterdir()) == []


# --- what the kernel refuses to run as a gate ------------------------------------------------------


def test_a_command_the_tree_does_not_hold_is_refused_by_name(monkeypatch, tmp_path):
    """A manifest typo, and the message has to be the one a reader can act on: which command was named
    and which ones exist."""
    # arrange
    _product(monkeypatch, tmp_path)
    gate = testrun.SuiteRun(name="unit", command="build ctest", results="clear")

    # act
    with pytest.raises(ValueError) as refused:
        testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert
    said = str(refused.value)
    assert "'build ctest' is not a command in this product's tree" in said, said
    assert "build unit" in said, f"the refusal lists no commands that DO exist: {said}"


def test_a_gate_that_cannot_start_does_not_clear_the_last_runs_archive(monkeypatch, tmp_path):
    """The reason the resolution happens before the clear. A mistyped command used to be discovered
    after the directory had been emptied, so a typo cost the last real run's report."""
    # arrange
    _product(monkeypatch, tmp_path)
    _results_dir(tmp_path).mkdir(parents=True)
    (_results_dir(tmp_path) / "from-the-last-run.json").write_text("{}", encoding="utf-8")
    gate = testrun.SuiteRun(name="unit", command="build ctest", results="clear")

    # act
    with pytest.raises(ValueError):
        testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert
    assert (_results_dir(tmp_path) / "from-the-last-run.json").exists()


def test_an_aggregate_cannot_back_a_gate(monkeypatch, tmp_path):
    """An aggregate plans other commands and runs no body of its own, so there is no single rc for a
    gate to report. Refused with the way out, not with a TypeError three frames down."""
    # arrange
    _product(monkeypatch, tmp_path)
    gate = testrun.SuiteRun(name="unit", command="build all", results="clear")

    # act
    with pytest.raises(ValueError) as refused:
        testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert
    assert "plans other commands and runs no body of its own" in str(refused.value)


def test_a_leaf_that_plans_cannot_back_a_gate(monkeypatch, tmp_path):
    """si#1126: a leaf with `depends_on:` runs its plan when it is typed; a gate calls its body in process, without
    that plan, so its rc would be about a different thing than the command a person runs. Refused before the body
    is called."""
    # arrange
    _product(monkeypatch, tmp_path)
    gate = testrun.SuiteRun(name="unit", command="build planned", results="clear")

    # act
    with pytest.raises(ValueError) as refused:
        testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert
    assert "plans compile before its own command" in str(refused.value)
    assert test_impls.CALLS == []


@pytest.mark.parametrize("path", ["test unit", "test accept"])
def test_a_gate_cannot_name_the_command_that_runs_the_gates(path, monkeypatch, tmp_path):
    """The loop, refused as itself since si#136 rather than as a side effect of the context rule.

    It used to ride on "the body takes a CLI context", which is a different statement and was never even
    a complete guard: a product body taking NO context and calling `testrun.accept()` passed that check
    and recursed until the interpreter stopped it (measured on 0.10.0). Both commands the kernel has that
    run gates are ruled on here, because `test:suite` is not the only way back in.
    """
    # arrange
    _product(monkeypatch, tmp_path)
    gate = testrun.SuiteRun(name="unit", command=path, results="clear")

    # act
    with pytest.raises(ValueError) as refused:
        testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: it names the recursion and the way out, not a parameter shape
    said = str(refused.value)
    assert f"'{path}' is the command that RUNS the suites" in said, said
    assert "name the command whose rc this level is about" in said, said


def test_a_body_that_takes_a_cli_context_is_run_and_told_which_command_it_is(monkeypatch, tmp_path):
    """si#136's decision, at the seam it was made at. A gate is not a CLI invocation, so it hands such a
    body a `GateContext` carrying the one thing it can state truthfully - the command path the manifest
    named - instead of refusing every context-taking body and leaving `toolchain:run` unreachable."""
    # arrange
    _product(monkeypatch, tmp_path)
    gate = testrun.SuiteRun(name="unit", command="test ctx", results="clear")

    # act
    gv = testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: it ran, and what it was told about itself is true
    assert gv.verdict is Verdict.PASSED and gv.rc == 0
    assert test_impls.CALLS == [("reads_the_command_path", "test ctx")]


def test_a_parameter_the_command_does_not_pin_is_refused_pointing_at_with(monkeypatch, tmp_path):
    """A gate has no command line, so every parameter the body needs has to be pinned in the command's
    own `with:`. Refused by NAME, so the manifest edit is obvious."""
    # arrange: a body whose parameter is required, instantiated by a command that pins nothing
    _product(monkeypatch, tmp_path)
    gate = testrun.SuiteRun(name="unit", command="build loose", results="clear")

    # act
    with pytest.raises(ValueError) as refused:
        testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: it names the parameter and where to put it
    said = str(refused.value)
    assert "needs value" in said, said
    assert "`with:`" in said, f"the refusal does not name the way out: {said}"


# --- what the section may say -----------------------------------------------------------------------


def test_a_command_only_taxonomy_loads_and_its_gate_owns_the_results_dir():
    """The section si#106 asks for: no pytest, no product-owned Python, two commands the product already
    has."""
    # arrange
    data = _section({"name": "unit", "command": "build unit", "preamble": "build compile",
                     "results": "clear"})

    # act
    cfg = testrun.declared(data, source="cppdemo.yaml")

    # assert
    assert cfg.runs[0].command == "build unit" and not cfg.runs[0].suite and not cfg.runs[0].impl
    assert cfg.runs[0].preamble == "build compile"
    assert cfg.runs[0].clears


def test_declaring_two_kinds_is_refused_and_the_refusal_names_all_three():
    """The exactly-one-kind lock, widened rather than duplicated - and the message has to offer the kind
    a reader has not met yet, or the third kind is one nobody finds."""
    # arrange
    data = _section({"name": "unit", "command": "build unit", "impl": "orchestrator.jvm:test",
                     "results": "clear"})

    # act
    with pytest.raises(ValueError) as refused:
        testrun.declared(data, source="cppdemo.yaml")

    # assert
    said = str(refused.value)
    assert "declare exactly one of 'suite'" in said, said
    assert "'command'" in said, f"the refusal does not offer the third kind: {said}"


@pytest.mark.parametrize("key,value", [("junit", "unit.xml"), ("args", True)])
def test_a_command_gate_is_opaque_in_the_same_two_ways_an_impl_gate_is(key, value):
    """The kernel runs a command for its rc and writes no junit of its own, so those two keys are as
    inert here as on an impl gate and are refused for the same reason."""
    # arrange
    data = _section({"name": "unit", "command": "build unit", "results": "clear", key: value})

    # act
    with pytest.raises(ValueError) as refused:
        testrun.declared(data, source="cppdemo.yaml")

    # assert
    assert f"a 'command' suite cannot declare '{key}'" in str(refused.value)


def test_the_preamble_is_the_one_key_that_parts_the_two_opaque_kinds():
    """It is refused on an impl gate, where it does nothing, and it MEANS something on a command gate -
    which is the whole of si#106."""
    # arrange
    impl_gate = _section({"name": "unit", "impl": "orchestrator.jvm:test", "results": "clear",
                          "preamble": "build compile"})
    command_gate = _section({"name": "unit", "command": "build unit", "results": "clear",
                             "preamble": "build compile"})

    # act
    with pytest.raises(ValueError) as refused:
        testrun.declared(impl_gate, source="cppdemo.yaml")
    loaded = testrun.declared(command_gate, source="cppdemo.yaml")

    # assert
    assert "an 'impl' suite cannot declare 'preamble'" in str(refused.value)
    assert loaded.runs[0].preamble == "build compile"


def test_a_typer_declaration_standing_in_for_a_default_is_refused_rather_than_passed(monkeypatch,
                                                                                     tmp_path):
    """The half of "minus the command line" that would otherwise be silent. Typer turns a
    `typer.Option(...)` default into the value behind it; a direct call hands the body the OptionInfo
    OBJECT. A wrong value passed quietly is worse than a refusal, so the parameter counts as unpinned."""
    # arrange
    _product(monkeypatch, tmp_path)
    gate = testrun.SuiteRun(name="unit", command="build framed", results="clear")

    # act
    with pytest.raises(ValueError) as refused:
        testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: named, and the body never saw the sentinel
    assert "needs deep" in str(refused.value), str(refused.value)
    assert not [call for call in test_impls.CALLS if call[0] == "framed_body"]


def test_a_with_key_that_names_no_parameter_is_refused_the_way_the_cli_refuses_it(monkeypatch, tmp_path):
    """The refusal `simplon.cli._bound` makes, made here too, because this call claims to be that one
    minus the command line. A mistyped `with:` key is the likeliest error in a manifest whose author
    writes no Python, and it must not arrive as a TypeError from three frames down."""
    # arrange: `tagg:` for `tag:`
    _product(monkeypatch, tmp_path)
    gate = testrun.SuiteRun(name="unit", command="build typo", results="clear")

    # act
    with pytest.raises(ValueError) as refused:
        testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: the command, the key and what the body DOES take
    said = str(refused.value)
    assert "'build typo' pins tagg" in said, said
    assert "it takes: marker, rc, tag" in said, f"the refusal does not say what the body takes: {said}"
    assert not test_impls.CALLS, "the body ran with a key it does not take"


def test_a_with_value_whose_type_the_body_does_not_take_is_refused_before_it_runs(monkeypatch, tmp_path):
    # arrange: `tag: true` for `tag: str` - si#578, measured by cleon-firn as a traceback in the body
    _product(monkeypatch, tmp_path)
    gate = testrun.SuiteRun(name="unit", command="build mistyped", results="clear")

    # act
    with pytest.raises(ValueError) as refused:
        testrun.assess_gate(gate, _cfg(gate), [], filtered=False)

    # assert: the command, the key, both types and the way out; and the body never ran
    said = str(refused.value)
    assert "'build mistyped'" in said and "tag: True" in said, said
    assert "a bool" in said and "takes a str" in said and "quote it" in said, said
    assert not test_impls.CALLS, "the body ran with a value of the wrong type"
    # si#1368: and its hand-in is closed, so the next level of this process does not write into it
    assert runreport.junit_file() is None
