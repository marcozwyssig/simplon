"""si#1184: every `token: app` command gets its App token on the container route, and is not run without it in Actions.

A derived workflow mints a GitHub App token in the step right before every `token: app` leaf and hands it over as
GH_APP_TOKEN (si#534). On the container route the launcher forwards only the names it was rendered with, and
`confine` unsets every forwarded name the running command does not keep - so `release homebrew-tap`, whose task
declares `token: app`, read an empty token there and refused with "check the app's secrets". PR #1178 closed the
same gap for `release:tag` alone (si#1170 decision 8). Here the App token is derived from the declaration itself -
the command's own `token: app`, or its task's - onto the launcher's list, into the stale-launcher check and into
that command's keep-list, with nothing written under `env: pass:`.

And a `token: app` command in an Actions run that holds no App token is not run: the token was lost on the way,
and a body that went on would blame the App's secrets or fall back to the run's GITHUB_TOKEN.

DRIVEN WHERE IT CAN BE, as test_release_tag_env_derived.py is: the `.sh` launcher runs against the recording
`docker` of `test_launch_container.py`, so "forwarded" is asserted on the line a shell really assembled.

AAA; the name states the behaviour under test.
"""
import os

import pytest
import typer
import yaml
from typer.testing import CliRunner

from simplon import cli
from simplon.cli import bootstrap
from simplon.manifest import context, launcherenv
from simplon.tasks import deploy, taskgen, workflowgen
from test_launch_container import _product, _run

SECRET = "fake-app-token-value-1184"
APP = workflowgen.APP_TOKEN_ENV

#: The tap as simplon's own manifest binds it: a catalogue task that declares `token: app`.
_TAP = """\
commands:
  render: { impl: "simplon.tasks.homebrewformula:build", help: "Render the formula", output: { formula: { accepts: homebrew-formula } } }
artifacts:
  formula: { kind: homebrew-formula, path: build/homebrew/demo.rb }
  checked: { kind: test-result, path: build/results/homebrew.json }
ci:
  release:
    tasks:
      homebrew-tap:
        command: "release:homebrew-tap"
        consumes: { formula: formula, evidence: [checked] }
        with: { repository: owner/homebrew-tap }
  test:
    tasks:
      homebrew-formula: { command: "test:homebrew-formula", level: system, consumes: { formula: formula }, produces: { test-result: checked } }
  build:
    tasks:
      formula: { command: render, produces: { formula: formula } }
      model: { command: "build:model" }
"""


def _document(commands: str = _TAP) -> dict:
    return yaml.safe_load("product: demo\nwords: 2\n" + commands)


def _declared(document: dict) -> tuple[str, ...]:
    return launcherenv.declared(document, derive=lambda task: deploy.variables_read(document, task))


# --- the derivation: from the declaration, wherever it is written -----------------------------------------------

def test_the_launchers_list_carries_the_app_token_of_a_task_that_declares_token_app():
    assert _declared(_document()) == (APP,)


def test_a_command_that_writes_token_app_itself_derives_it_too():
    """si#1026's form: the workflow census bound to an owner, its task declaring no `token:`."""
    document = _document("ci:\n  docs:\n    tasks:\n      census:\n        command: \"support:workflows-census\"\n"
                         "        token: app\n        with: { owner: someone, output: census.json }\n")

    assert _declared(document) == (APP,)


def test_a_product_task_that_declares_token_app_derives_it_for_its_command():
    document = _document("commands:\n  push-somewhere: { impl: \"demo.tasks:push\", token: app }\n"
                         "ci:\n  release:\n    tasks:\n      push: { command: push-somewhere }\n")

    assert _declared(document) == (APP,)


def test_a_command_that_writes_another_token_over_its_tasks_app_derives_nothing():
    document = _document(_TAP.replace("with: { repository: owner/homebrew-tap }",
                                      "with: { repository: owner/homebrew-tap }\n        token: github"))

    assert _declared(document) == ()


def test_a_manifest_without_a_token_app_command_derives_no_app_token():
    assert _declared(_document("ci:\n  build:\n    tasks:\n      model: { command: \"build:model\" }\n")) == ()


def test_the_workflow_hands_the_token_over_under_the_name_the_launcher_derives():
    assert launcherenv.APP_TOKEN == APP


# --- the container route, against the recording docker ----------------------------------------------------------

def test_a_rendered_launcher_forwards_the_taps_app_token_by_name(tmp_path):
    # arrange: the scaffold without its `release:tag` (which derives the token on its own, si#1170) and with a tap
    root = _product(tmp_path)
    path = root / "democtl.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    commands = document["ci"]["release"]["tasks"]
    tags = [name for name, spec in commands.items() if isinstance(spec, dict) and spec.get("command") == "release:tag"]
    assert tags, "the scaffold binds no release:tag - this test would not show what the tap derives"
    for name in tags:
        del commands[name]
    tap = _document()
    document.setdefault("artifacts", {}).update(tap["artifacts"])
    commands.update(tap["ci"]["release"]["tasks"])
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    assert bootstrap.main(["init", "democtl", "--dir", str(root), "--launchers-only"]) == 0

    # act
    done = _run(root, "support", "doctor", env={APP: SECRET, "GITHUB_ACTIONS": "true"})

    # assert: it crosses by name, its value is on no docker line, and the list is the launcher's export
    assert done.returncode == 0, done.stderr
    kernel = done.docker[-1]
    assert f" -e {APP} " in f" {kernel} "
    assert f"-e DELIVERY_ENV_PASS={APP} " in f"{kernel} "
    for line in done.docker:
        assert SECRET not in line


# --- the keep-list: the tap keeps it, any other command loses it -------------------------------------------------

@pytest.fixture
def product(tmp_path, monkeypatch):
    path = tmp_path / "demo.yaml"
    path.write_text(yaml.safe_dump(_document()), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, path))
    monkeypatch.setenv(APP, SECRET)
    monkeypatch.setenv("DELIVERY_ENV_PASS", APP)
    return path


def _app() -> typer.Typer:
    from simplon.kernel.product import StepFactoryContext
    app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
    cli.assemble(app, context.current().manifest(), product="demo",
                 step_context=StepFactoryContext("demo", lambda name, **kw: None))
    return app


def _seen_after_confine(monkeypatch) -> list[str | None]:
    """What the App token is after the real `confine`, recorded where the body would run - and the body is not."""
    seen: list[str | None] = []
    confine = launcherenv.confine

    def confined(keep, body):
        confine(keep)
        seen.append(os.environ.get(APP))
        return 0

    monkeypatch.setattr(launcherenv, "confined", confined)
    return seen


def test_the_tap_command_keeps_its_app_token_with_nothing_declared(product, monkeypatch):
    # arrange
    seen = _seen_after_confine(monkeypatch)

    # act
    result = CliRunner().invoke(_app(), ["release", "homebrew-tap"])

    # assert
    assert result.exit_code == 0, result.output
    assert seen == [SECRET]


def test_any_other_command_loses_the_app_token_to_the_keep_list(product, monkeypatch):
    # arrange
    seen = _seen_after_confine(monkeypatch)

    # act
    result = CliRunner().invoke(_app(), ["build", "model"])

    # assert
    assert result.exit_code == 0, result.output
    assert seen == [None]


def test_the_generated_module_keeps_the_app_token_for_the_tap_and_guards_it(product):
    text = taskgen.render(context.current().manifest(), source="demo.yaml", product="demo")

    assert f"_launcherenv.confined(({APP!r},), lambda: _launcherenv.app_token_held('release homebrew-tap'" in text
    assert text.count("app_token_held") == 1


# --- in Actions, holding no App token: not run -------------------------------------------------------------------

def test_the_tap_in_actions_without_its_app_token_is_not_run(product, monkeypatch):
    # arrange: the token lost on the way; the run's own token is there and must not be used
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv(APP, "")
    monkeypatch.setenv("GITHUB_TOKEN", "run-token")

    # act
    result = CliRunner().invoke(_app(), ["release", "homebrew-tap"])

    # assert: the kernel's sentence, not the body's "check the app's secrets"
    said = " ".join(result.output.split())
    assert result.exit_code == 1, result.output
    assert "'release homebrew-tap' was NOT run" in said
    assert APP in said and "GITHUB_TOKEN" in said and f"`{launcherenv.FIX}`" in said
    assert "check the app's secrets" not in said


@pytest.mark.parametrize("actions, token, ran", [("true", "", False), ("true", "  ", False), ("true", SECRET, True),
                                                 ("", "", True), ("false", "", True)])
def test_app_token_held_runs_the_body_unless_actions_handed_no_token(monkeypatch, actions, token, ran):
    # arrange
    monkeypatch.setenv("GITHUB_ACTIONS", actions)
    monkeypatch.setenv(APP, token)
    calls: list[int] = []

    # act
    rc = launcherenv.app_token_held("release homebrew-tap", lambda: calls.append(1) or 0)

    # assert
    assert (rc, calls) == ((0, [1]) if ran else (1, []))


def test_the_launchers_reading_of_the_catalogues_tokens_is_the_catalogues_own():
    from simplon.manifest import catalogue

    tasks = catalogue.load().commands

    assert dict(launcherenv.catalogue_tokens()) == {coordinate: spec.get("token") for coordinate, spec in tasks.items()}
    assert "app" in launcherenv.catalogue_tokens().values(), "no catalogue task declares `token: app` any more"


# --- a leaf that plans, and an aggregate's plan (review of PR #1204) ---------------------------------------------

#: The tap as a leaf that plans (si#1126): its own task, run after `notes`, which it plans first.
_PLANNING_TAP = _TAP.replace("with: { repository: owner/homebrew-tap }",
                             "with: { repository: owner/homebrew-tap }\n        depends_on: [notes]").replace(
    "      homebrew-tap:\n", "      notes: { command: \"release:notes\" }\n      homebrew-tap:\n")

#: An aggregate over the tap and a sibling that holds no App token, and one over the sibling alone.
_SHIPPING = _TAP.replace("      homebrew-tap:\n", "      notes: { command: \"release:notes\" }\n"
                         "      ship: { help: \"Notes, then the tap\", depends_on: [notes, homebrew-tap] }\n"
                         "      quiet: { help: \"Notes alone\", depends_on: [notes] }\n      homebrew-tap:\n")


def test_a_leaf_that_plans_and_declares_token_app_derives_it_too(tmp_path, monkeypatch):
    # arrange: a shape the loader takes
    path = tmp_path / "demo.yaml"
    path.write_text(yaml.safe_dump(_document(_PLANNING_TAP)), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, path))
    tap = context.current().manifest().tasks["release"]["homebrew-tap"]
    assert (tap.command, tap.depends_on, tap.token) == ("release:homebrew-tap", ("notes",), "app")

    # act / assert
    assert _declared(_document(_PLANNING_TAP)) == (APP,)


def test_a_leaf_that_plans_passes_its_own_env_pass_to_the_launcher_too():
    document = _document(_PLANNING_TAP.replace("depends_on: [notes]", "depends_on: [notes]\n"
                                                                    "        env: { pass: [TAP_EXTRA] }"))

    assert _declared(document) == ("TAP_EXTRA", APP)


@pytest.fixture
def shipping(tmp_path, monkeypatch):
    path = tmp_path / "demo.yaml"
    path.write_text(yaml.safe_dump(_document(_SHIPPING)), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, path))
    return context.current().manifest()


def test_an_aggregate_over_the_tap_keeps_the_app_token_and_one_without_it_does_not(shipping):
    ship = launcherenv.of_plan(shipping.plan_tree_for("ship", group="release"))
    quiet = launcherenv.of_plan(shipping.plan_tree_for("quiet", group="release"))

    assert (ship, quiet) == ((APP,), ())


def test_the_generated_module_confines_the_aggregates_plan_to_the_app_token(shipping):
    text = taskgen.render(shipping, source="demo.yaml", product="demo")

    # (si#1124: `ship` plans a publishing leaf, so its plan is dispatched rehearsed or real - inside the same confinement)
    assert f"_launcherenv.confined(({APP!r},), lambda: (_plan_with('ship', 'release', " in text
    assert "if dry_run else _plan('ship', 'release')))" in text
    assert "_launcherenv.confined((), lambda: _plan('quiet', 'release'))" in text


def test_a_launcher_rendered_without_the_app_token_is_stale_for_a_token_app_command():
    environ = {launcherenv.EXPORTED: "", launcherenv.FORWARDED_EXPORTED: " ".join(launcherenv.FORWARDED)}

    said = launcherenv.stale_launcher(_declared(_document()), environ, "demo.sh")

    assert said is not None
    assert f"does not forward {APP}" in said
    assert "`token: app` command" in said
