"""si#105: the four defects that sat between the design, the scaffolder and the manifest loader.

WHY THIS FILE EXISTS BESIDE test_toolchain.py. Every defect si#105 measured lives in a SEAM - between the
`with:` block the design writes, the impl the loader binds it to, and the command line Click renders from
that impl's signature. A unit test over `declared()` or `argv()` cannot see any of them, and that is
exactly how all four shipped: the pieces were each green on their own. So every test here goes through
the two steps a product actually takes, `ProductContext.manifest()` and `simplon.cli.assemble`, and
drives the result with Typer's runner.

AAA; the name states the behaviour under test.
"""
import os

import click
import pytest
import typer
import yaml
from typer.testing import CliRunner

from simplon import cli
from simplon.manifest import context
from simplon.kernel.product import StepFactoryContext
from simplon.kernel.run import Result
from simplon.tasks import taskgen, testrun, toolchain


# A product manifest in the shape `simplon init` writes: no `instance:` section, because nothing writes
# one (si#105 defect 4), and the two toolchain coordinates placed the way a product places them.
_MANIFEST = """\
product: demo
words: 2
ci:
  build:
    tasks:
{commands}
support:
  tasks:
    toolchain: { command: "support:toolchain" }
cd:
  default: dev
  environments:
    dev: { backend: local, description: "Local." }
"""

# The design's section 1 block, verbatim in shape: image / workdir / argv at the TOP LEVEL of `with:`.
_COMPILE = """\
      compile:
        command: "toolchain:run"
        help: "Compile in the containerised toolchain."
        with:
          image: "gradle:jdk25"
          workdir: /work
          argv: ["gradle", "build", "--no-daemon"]
"""

# A build group that holds SOMETHING the cpp profile will not collide with, so a scaffold test starts
# from a legal manifest (a declared group with no command anywhere under it is a load error).
_OTHER = """\
      smoke:
        command: "toolchain:run"
        with:
          image: "alpine:3.20"
          argv: ["true"]
"""

_COMPILE_WITH_CACHE = """\
      compile:
        command: "toolchain:run"
        with:
          image: "gradle:jdk25"
          workdir: /work
          argv: ["gradle", "build"]
          env: { GRADLE_USER_HOME: /home/gradle/.gradle }
          caches:
            - { volume: gradle-cache, path: /home/gradle/.gradle }
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A registered product context over a manifest this test writes. Returns the manifest path."""
    path = tmp_path / "demo.yaml"
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, path))
    monkeypatch.setattr(toolchain, "_manifest_path", lambda: path)
    return path


def _write(path, commands: str) -> None:
    path.write_text(_MANIFEST.replace("{commands}", commands), encoding="utf-8")


def _app(path) -> typer.Typer:
    """The product's CLI, assembled from its manifest exactly as `orchestrator/cli.py` assembles it."""
    app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
    cli.assemble(app, context.current().manifest(), product="demo")
    return app


@pytest.fixture
def docker_lines(monkeypatch):
    """Capture the docker argv instead of running it, and pin the uid flags so the line is comparable.

    The container name is pinned for the same reason: it is unique per invocation by construction
    (si#409), and two lines that differ only in it are not what a comparison here is asking about."""
    seen: list[list[str]] = []
    monkeypatch.setattr(toolchain.docker, "user_args", lambda: ["--user", "1000:1000"])
    monkeypatch.setattr(toolchain.docker, "container_name", lambda product: f"simplon-{product}-pinned")
    monkeypatch.setattr(toolchain.docker, "run_container",
                        lambda a, name, **kw: seen.append(list(a)) or Result(rc=0, out="", err=""))
    return seen


# --- defect 2: the block the design writes must ASSEMBLE ----------------------------------------------

def test_the_with_block_the_design_writes_binds_to_the_impl(product, docker_lines):
    # arrange: image / workdir / argv at the top level of `with:`, which is the design's section 1 form
    _write(product, _COMPILE)

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert: it assembles, it runs, and the manifest's argv is what the container is handed
    assert result.exit_code == 0, result.output
    assert docker_lines[0][-3:] == ["gradle", "build", "--no-daemon"]
    assert "gradle:jdk25" in docker_lines[0]


def test_the_image_still_goes_through_the_one_pinned_gate(product, docker_lines):
    # arrange: the same block with an unpinned reference - the refusal must survive the new binding
    _write(product, _COMPILE.replace("gradle:jdk25", "gradle:latest"))

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert: refused before docker was asked, and the diagnosis names the command it was read from
    assert result.exit_code != 0
    assert docker_lines == []
    assert "latest" in result.output and "compile" in result.output


# --- defect 3: the appending rule needs a command line ------------------------------------------------

def test_the_caller_argv_is_appended_after_the_manifest_argv(product, docker_lines):
    # arrange
    _write(product, _COMPILE)

    # act: netctl#1091's promise - the full vocabulary survives behind a pinned default
    result = CliRunner().invoke(_app(product), ["build", "compile", "--rerun-tasks", "-x"])

    # assert
    assert result.exit_code == 0, result.output
    assert docker_lines[0][-5:] == ["gradle", "build", "--no-daemon", "--rerun-tasks", "-x"]


def test_an_empty_caller_argv_changes_the_line_by_not_one_byte(product, docker_lines):
    # arrange
    _write(product, _COMPILE)

    # act
    CliRunner().invoke(_app(product), ["build", "compile"])
    CliRunner().invoke(_app(product), ["build", "compile"])

    # assert: the manifest's declaration is the whole line when the caller adds nothing
    assert docker_lines[0] == docker_lines[1]
    assert docker_lines[0][-3:] == ["gradle", "build", "--no-daemon"]


def test_the_network_is_the_commands_own_option_and_not_the_tools(product, docker_lines):
    # arrange: the CALLER's half of the key - a scratch docker network really does only exist at call
    # time, which is what the design's section 5 was about. What it also said, and si#202 measured false,
    # is that a manifest cannot supply one; the test below is that half.
    _write(product, _COMPILE)

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile", "--network", "scratch-net", "-q"])

    # assert: `--network` is consumed here, everything after it still reaches the tool
    assert result.exit_code == 0, result.output
    assert ["--network", "scratch-net"] == docker_lines[0][3:5]
    assert docker_lines[0][-1] == "-q"


def test_a_manifest_may_pin_the_network_and_it_reaches_the_docker_line(product, docker_lines):
    """si#202: `run_toolchain`'s docstring said `network` is the one runtime value a manifest cannot
    supply. It is an ordinary parameter and it always bound. Driven on a scaffolded product on
    2026-09-12: pinned, `ip -o link` inside the container lists 1 interface; left out, 2.

    It matters because of what the default is. si#197's acceptance container, given no network, did not
    fail to reach its target - the service name resolved through the host's upstream resolver to
    185.199.109.153, which answered 404, and the scenario reported a defect in a product it never
    touched. A 200 would have made that a false green.
    """
    # arrange
    _write(product, _COMPILE.replace('          argv:', '          network: none\n          argv:'))

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert: the pin reached docker, and it left the command line (a pinned parameter is not an option)
    assert result.exit_code == 0, result.output
    assert ["--network", "none"] == docker_lines[0][3:5], docker_lines[0]
    assert "--network" not in CliRunner().invoke(_app(product), ["build", "compile", "--help"]).output


# --- defect 4: no `instance:` section until a cache needs one -----------------------------------------

def test_a_command_declaring_no_cache_runs_without_an_instance_section(product, docker_lines):
    # arrange: `simplon init` writes no `instance:` section, and neither does simplon.firn itself
    _write(product, _COMPILE)

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert: nothing in the line needs an instance, so nothing asked for one
    assert result.exit_code == 0, result.output
    assert not [a for a in docker_lines[0] if a.startswith("demo-")]


def test_a_cache_volume_still_carries_the_product_and_the_instance(product, docker_lines, monkeypatch):
    # arrange: the instance is resolved WHERE it is needed, so the netctl#453 property is untouched
    monkeypatch.setattr(toolchain.labinstance, "resolve", lambda *a, **k: "a1")
    _write(product, _COMPILE_WITH_CACHE)

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert
    assert result.exit_code == 0, result.output
    assert "demo-gradle-cache-a1:/home/gradle/.gradle" in docker_lines[0]


def test_a_cached_command_without_an_instance_section_is_refused_by_name(product, docker_lines):
    # arrange: moving the resolve behind the cache must not SILENTLY drop it - a cache still needs the id
    _write(product, _COMPILE_WITH_CACHE)

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert: the manifest is named, and the missing section with it
    assert result.exit_code != 0
    assert "instance" in str(result.exception) + result.output


# --- defect 1: the scaffolder receives the version ----------------------------------------------------

def test_the_scaffolder_takes_the_version_from_the_command_line(product):
    # arrange: `**kwargs` never reached the body, so every language raised KeyError: 'version'
    _write(product, _OTHER)

    # act
    result = CliRunner().invoke(_app(product), ["support", "toolchain", "cpp", "19"])

    # assert
    assert result.exit_code == 0, result.output
    written = yaml.safe_load(product.read_text())["ci"]["build"]["tasks"]
    assert written["compile"]["with"]["image"] == "silkeh/clang:19"


def test_the_scaffolder_takes_a_version_the_manifest_pins(product):
    # arrange: the design's 1b - the product declares its parameters and the command carries them
    _write(product, _OTHER)
    data = yaml.safe_load(product.read_text())
    data["support"]["tasks"]["toolchain"] = {
        "command": "support:toolchain", "with": {"version": "20"}}
    product.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    # act
    result = CliRunner().invoke(_app(product), ["support", "toolchain", "cpp"])

    # assert
    assert result.exit_code == 0, result.output
    written = yaml.safe_load(product.read_text())["ci"]["build"]["tasks"]
    assert written["compile"]["with"]["image"] == "silkeh/clang:20"


def test_what_the_scaffolder_writes_is_a_manifest_that_then_LOADS_and_RUNS(product, docker_lines):
    # arrange: the design's own test list asks for exactly this round trip, and it never ran
    _write(product, _OTHER)
    assert CliRunner().invoke(_app(product), ["support", "toolchain", "cpp", "19"]).exit_code == 0

    # act: a SECOND assembly, over the file the scaffolder just wrote
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert
    assert result.exit_code == 0, result.output
    assert docker_lines[0][-4:] == ["cmake", "--build", "build", "-j"]
    assert "silkeh/clang:19" in docker_lines[0]


# --- an UNPINNED key is still a real option, so it must refuse the way the gate refuses -------------

def test_a_stray_env_on_the_command_line_is_refused_and_not_a_traceback(product, docker_lines):
    # arrange: no profile pins `env:`, so every scaffolded command carries a real `--env` (the price of
    # binding the manifest's keys as parameters). It has to end in the gate's refusal like everything
    # else - a body that coerces the value first hands the caller a raw ValueError instead
    _write(product, _COMPILE)

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile", "--env", "foo"])

    # assert: refused by name, nothing run, and no exception escaping to the terminal
    assert result.exit_code != 0
    assert docker_lines == []
    assert isinstance(result.exception, SystemExit)
    assert "env" in result.output


def test_a_stray_caches_on_the_command_line_is_refused_the_same_way(product, docker_lines):
    # arrange: the second unpinned key, and it must fail like the first rather than in its own dialect
    _write(product, _COMPILE)

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile", "--caches", "bar"])

    # assert: the shape it wanted, not a report about one CHARACTER of the string it was handed - a
    # coerced value reached `_caches` as a sequence of letters and the refusal then named 'b'. Since si#1336
    # the CLI refuses it before the body, for every parameter a command line cannot write
    assert result.exit_code != 0
    assert docker_lines == []
    assert isinstance(result.exception, SystemExit)
    assert "list[dict[str, str]] | None" in " ".join(click.unstyle(result.output).replace("│", " ").split())


# --- si#319: a home the calling uid owns, and a tree that is still somebody else's ----------------------

def test_a_run_gets_a_home_under_the_output_directory(product, docker_lines, tmp_path):
    """The kernel hands the container a HOME it can actually write, created host-side as the caller, so a
    tool that wants one stops needing a hand-made variable pointing wherever happens to be writable."""
    # arrange
    _write(product, _COMPILE)

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert: the flag is in container coordinates, and the directory exists on the host
    assert result.exit_code == 0, result.output
    assert "HOME=/work/build/home" in docker_lines[0]
    assert (tmp_path / "build" / "home").is_dir()


def test_a_tree_the_caller_does_not_own_is_refused_before_the_container_starts(product, docker_lines,
                                                                              tmp_path, monkeypatch):
    """The measured failure this ticket opened on: a containerised gradle died on `chmod` against state it
    could write and did not own - `Operation not permitted`, one line into its own bookkeeping. The run
    was going to fail either way; refusing first is the difference between a message about the tree and a
    stack trace about a registry file.
    """
    # arrange: an output directory that belongs to somebody else
    _write(product, _COMPILE)
    (tmp_path / "build" / "home").mkdir(parents=True)
    monkeypatch.setattr(toolchain.os, "getuid", lambda: (tmp_path / "build").stat().st_uid + 1)

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert: red, nothing started, and the message names the path and the way out
    assert result.exit_code != 0
    assert docker_lines == []
    assert "build/home" in result.output or "build" in result.output
    assert "own" in result.output


def test_a_host_toolchain_takes_no_version_on_the_command_line(product):
    # arrange: si#525 - claude and gh are toolchains with no image, so nothing to pin
    _write(product, _OTHER)

    # act
    result = CliRunner().invoke(_app(product), ["support", "toolchain", "claude"])

    # assert
    assert result.exit_code == 0, result.output
    assert yaml.safe_load(product.read_text())["toolchains"] == ["claude"]


# --- si#492: a command's `env: pass:` reaches its own toolchain:run line and no other -------------------

_PUBLISH = """\
      publish:
        command: "toolchain:run"
        env: { pass: [VSCE_PAT] }
        with:
          image: "alpine:3.20"
          argv: ["true"]
"""


def test_a_declared_name_reaches_the_toolchain_line_of_the_command_that_declares_it(product, docker_lines):
    # arrange
    _write(product, _PUBLISH + _OTHER)

    # act
    result = CliRunner().invoke(_app(product), ["build", "publish"])

    # assert: by name, as two argv elements, and never with a value
    assert result.exit_code == 0, result.output
    line = docker_lines[0]
    assert line[line.index("VSCE_PAT") - 1] == "-e"
    assert not any(arg.startswith("VSCE_PAT=") for arg in line)


def test_a_command_that_does_not_declare_the_name_never_sees_it(product, docker_lines):
    # arrange (firn's ask on si#492): another command of the same manifest declares VSCE_PAT
    _write(product, _PUBLISH + _OTHER)

    # act
    result = CliRunner().invoke(_app(product), ["build", "smoke"])

    # assert: the undeclared command's toolchain:run argv carries no `-e VSCE_PAT`
    assert result.exit_code == 0, result.output
    assert docker_lines and "VSCE_PAT" not in docker_lines[0]


def test_a_gate_runs_the_command_with_its_own_names_and_no_other(product, docker_lines):
    # arrange: a gate calls the command's body without the CLI's wrapper, so it sets the names itself
    _write(product, _PUBLISH + _OTHER)

    # act
    assert testrun._command("build publish", "gates.publish.command")() == 0
    assert testrun._command("build smoke", "gates.smoke.command")() == 0

    # assert
    publish, smoke = docker_lines
    assert publish[publish.index("VSCE_PAT") - 1] == "-e"
    assert "VSCE_PAT" not in smoke


def test_the_generated_module_wraps_only_the_declaring_command(product):
    # arrange
    _write(product, _PUBLISH + _OTHER)

    # act
    text = taskgen.render(context.current().manifest(), source="demo.yaml", product="demo")

    # assert
    assert "from simplon.manifest import launcherenv as _launcherenv" in text
    assert text.count("_launcherenv.within(") == 1
    assert "_launcherenv.within(('VSCE_PAT',)" in text


# --- si#757: a passed name the running command does not declare is gone from the kernel's own process -----

_AGGREGATES = """\
      everything: { help: "Both.", depends_on: [publish, smoke] }
      quiet: { help: "Smoke only.", depends_on: [smoke] }
"""


@pytest.fixture
def passed(monkeypatch):
    """The container route as the launcher leaves it: VSCE_PAT forwarded, and the list it was rendered with."""
    monkeypatch.setenv("VSCE_PAT", "s3cret-757")
    monkeypatch.setenv("DELIVERY_ENV_PASS", "VSCE_PAT")


@pytest.fixture
def seen_env(monkeypatch):
    """What the command's code sees of VSCE_PAT when it reaches its toolchain line, or an aggregate its plan."""
    seen: list[str | None] = []
    monkeypatch.setattr(toolchain.docker, "user_args", lambda: ["--user", "1000:1000"])
    monkeypatch.setattr(toolchain.docker, "container_name", lambda product: f"simplon-{product}-pinned")
    monkeypatch.setattr(toolchain.docker, "run_container",
                        lambda a, name, **kw: seen.append(os.environ.get("VSCE_PAT")) or Result(rc=0, out="", err=""))
    monkeypatch.setattr(cli, "run_command",
                        lambda name, mf, ctx, **kw: seen.append(os.environ.get("VSCE_PAT")) or 0)
    return seen


def _app_with_plans(path) -> typer.Typer:
    app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
    cli.assemble(app, context.current().manifest(), product="demo",
                 step_context=StepFactoryContext("demo", lambda name, **kw: None))
    return app


def test_a_passed_name_the_command_does_not_declare_is_unset_before_its_code_runs(product, passed, seen_env):
    # arrange
    _write(product, _PUBLISH + _OTHER)

    # act
    result = CliRunner().invoke(_app(product), ["build", "smoke"])

    # assert: the kernel process no longer holds it, so neither the body nor anything it starts can read it
    assert result.exit_code == 0, result.output
    assert seen_env == [None]
    assert "VSCE_PAT" not in os.environ


def test_a_passed_name_the_command_declares_stays(product, passed, seen_env):
    # arrange
    _write(product, _PUBLISH + _OTHER)

    # act
    result = CliRunner().invoke(_app(product), ["build", "publish"])

    # assert
    assert result.exit_code == 0, result.output
    assert seen_env == ["s3cret-757"]


def test_an_aggregate_keeps_the_names_its_members_declare(product, passed, seen_env):
    # arrange: its leaves run as their own processes, which inherit this one's environment
    _write(product, _PUBLISH + _OTHER + _AGGREGATES)

    # act
    result = CliRunner().invoke(_app_with_plans(product), ["build", "everything"])

    # assert
    assert result.exit_code == 0, result.output
    assert seen_env == ["s3cret-757"]


def test_an_aggregate_whose_members_declare_nothing_loses_the_name(product, passed, seen_env):
    # arrange
    _write(product, _PUBLISH + _OTHER + _AGGREGATES)

    # act
    result = CliRunner().invoke(_app_with_plans(product), ["build", "quiet"])

    # assert
    assert result.exit_code == 0, result.output
    assert seen_env == [None]


def test_without_the_launchers_list_nothing_is_unset(product, seen_env, monkeypatch):
    # arrange: the venv route, where no launcher forwarded anything and the caller's whole environment is
    # inherited on purpose
    monkeypatch.setenv("VSCE_PAT", "s3cret-757")
    monkeypatch.delenv("DELIVERY_ENV_PASS", raising=False)
    _write(product, _PUBLISH + _OTHER)

    # act
    result = CliRunner().invoke(_app(product), ["build", "smoke"])

    # assert
    assert result.exit_code == 0, result.output
    assert seen_env == ["s3cret-757"]


def test_the_generated_module_confines_every_command_to_its_own_names(product):
    # arrange
    _write(product, _PUBLISH + _OTHER + _AGGREGATES)

    # act
    text = taskgen.render(context.current().manifest(), source="demo.yaml", product="demo")

    # assert: each command and each aggregate keeps what it (or its plan) declares, and nothing else
    assert "_launcherenv.confined(('VSCE_PAT',), lambda: _launcherenv.within(('VSCE_PAT',)" in text
    assert "_launcherenv.confined((), lambda: _rc(" in text
    assert "_launcherenv.confined(('VSCE_PAT',), lambda: _plan('everything', 'build'))" in text
    assert "_launcherenv.confined((), lambda: _plan('quiet', 'build'))" in text


def test_a_command_that_runs_the_gates_keeps_every_forwarded_name(product):
    # arrange: a gate calls other commands' bodies in this process, each with its own `env: pass:` - so
    # stripping to the gate command's own (empty) list would take a gated command's name away silently
    _write(product, _PUBLISH + _OTHER)
    product.write_text(product.read_text(encoding="utf-8").replace(
        "support:\n", '  test:\n    tasks:\n      gate: { command: "test:suite", level: system, type: functional }\nsuites: { runs: [{ name: gate, suite: t, junit: s.xml, results: clear }] }\nsupport:\n', 1), encoding="utf-8")

    # act
    text = taskgen.render(context.current().manifest(), source="demo.yaml", product="demo")

    # assert: the gate command's call is not confined, every other command's is
    gate_line = next(line for line in text.splitlines() if "TestSuite().run(" in line)
    assert "_launcherenv.confined(" not in gate_line
    assert "_launcherenv.confined((), lambda: _rc(" in text


def test_the_cli_leaves_every_forwarded_name_to_a_command_that_runs_the_gates(product, passed):
    # arrange: the same manifest, assembled reflectively
    _write(product, _PUBLISH + _OTHER)
    product.write_text(product.read_text(encoding="utf-8").replace(
        "support:\n", '  test:\n    tasks:\n      gate: { command: "test:suite", level: system, type: functional }\nsuites: { runs: [{ name: gate, suite: t, junit: s.xml, results: clear }] }\nsupport:\n', 1), encoding="utf-8")

    # act: the gate itself refuses (its directory is not there), after dispatch
    CliRunner().invoke(_app(product), ["test", "gate"])

    # assert
    assert os.environ.get("VSCE_PAT") == "s3cret-757"


def test_the_generated_module_of_a_manifest_that_passes_nothing_is_unchanged(product):
    # arrange
    _write(product, _OTHER)

    # act
    text = taskgen.render(context.current().manifest(), source="demo.yaml", product="demo")

    # assert
    assert "_launcherenv" not in text


def _plugin_step_seeing(monkeypatch, seen: list) -> None:
    """The launcher's plugin step asked for, with `claude plugin` replaced by a probe of VSCE_PAT."""
    from simplon.tasks import claudeplugins
    monkeypatch.setenv(cli.PLUGIN_STEP_ENV, "1")
    monkeypatch.setattr(cli, "_auto_install", lambda: True)
    monkeypatch.setattr(claudeplugins, "step", lambda: seen.append(os.environ.get("VSCE_PAT"))
                        or claudeplugins.Outcome(claudeplugins.State.OFF, "probe"))


def test_the_plugin_step_before_dispatch_sees_no_forwarded_name(product, passed, monkeypatch):
    # arrange: `claude plugin` installs third-party code, and no command has been picked yet
    seen: list[str | None] = []
    _plugin_step_seeing(monkeypatch, seen)

    # act
    cli.plugin_step_after_refresh()

    # assert
    assert seen == [None]


def test_the_command_dispatched_after_the_plugin_step_still_gets_its_declared_name(product, passed, seen_env,
                                                                                   monkeypatch):
    # arrange
    _write(product, _PUBLISH + _OTHER)
    _plugin_step_seeing(monkeypatch, [])

    # act
    cli.plugin_step_after_refresh()
    result = CliRunner().invoke(_app(product), ["build", "publish"])

    # assert
    assert result.exit_code == 0, result.output
    assert seen_env == ["s3cret-757"]


def test_a_forwarded_name_unset_before_the_plugin_step_is_unset_after_it(product, monkeypatch):
    # arrange: forwarded by the list, but the host never set it - and the step sets one itself
    monkeypatch.setenv("DELIVERY_ENV_PASS", "VSCE_PAT")
    monkeypatch.delenv("VSCE_PAT", raising=False)
    from simplon.tasks import claudeplugins
    monkeypatch.setenv(cli.PLUGIN_STEP_ENV, "1")
    monkeypatch.setattr(cli, "_auto_install", lambda: True)
    monkeypatch.setattr(claudeplugins, "step", lambda: os.environ.__setitem__("VSCE_PAT", "from-the-step")
                        or claudeplugins.Outcome(claudeplugins.State.OFF, "probe"))

    # act
    cli.plugin_step_after_refresh()

    # assert
    assert "VSCE_PAT" not in os.environ
