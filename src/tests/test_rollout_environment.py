"""si#1037: a derived rollout stage deploys to ITS environment, not the product's default.

`_rollout` writes each stage's deploy step with `DELIVERY_ENVIRONMENT: <stage>` in the step's env, and the
line itself names no environment. `cli.main` used to select the environment from the product's own
provider alone (`environments.default()`: the product's `env_var`, else `cd: default:`) and then OVERWROTE
`DELIVERY_ENVIRONMENT` with that answer - so every stage of a rollout ran against the default.

Driven end to end: the rollout is rendered from a real manifest, each stage's `run:` line and `env:` are
taken off the rendered file, and the line goes through `cli.main` with that env. The command at the end is
a stub that records the environment the run selected, so the assertion is about the selection and not
about a deploy.

The stage `test` is also a GROUP name here (`ci: test:`), the shape netctl and biz-cockpit have: a leading
`test` token would dispatch the group, so the environment cannot be named on the line for that stage.

AAA; the name states the behaviour under test.
"""
import os
import shlex
import sys

import pytest
import typer
import yaml

from simplon import cli
from simplon.manifest import context, environments

_MANIFEST = """\
product: app
tasks:
  gate: { impl: "simplon.test_impls:nullary", help: "Gate.", unattended: true }
ci:
  test:
    commands:
      gate: { task: gate }
cd:
  default: dev
  environments:
    dev: { backend: local }
    test: { backend: portainer, carrier: haus, stack: app-test,
            repository: { url: github.com/me/app }, deploys: latest }
    prod: { backend: portainer, carrier: haus, stack: app-prod,
            repository: { url: github.com/me/app }, deploys: "1.4.0" }
  deploy:
    commands:
      up: { task: "deploy:up" }
carriers:
  haus: { portainer: { url_from: PORTAINER } }
workflows:
  rollout:
    on: { release: { types: [published] } }
    runner: { kind: github-ubuntu }
    flow:
      - to: test
      - to: prod
        approval: true
"""

#: The product's own variable, netctl's `NETCTL_ENV` in this test's spelling.
PRODUCT_ENV = "APP_ENV"


@pytest.fixture
def product(tmp_path, monkeypatch):
    path = tmp_path / "app.yaml"
    path.write_text(_MANIFEST, encoding="utf-8")
    ctx = context.ProductContext(name="app", root=tmp_path, manifest_path=path)
    monkeypatch.setattr(context, "_current", None, raising=False)
    context.set_current(ctx)
    for name in (context.ENVIRONMENT_ENV, PRODUCT_ENV, "DELIVERY_ROUTE", "DELIVERY_ESTATE"):
        monkeypatch.delenv(name, raising=False)
    # `secrets.install` wraps the streams; give them back after the test
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    return ctx


def _stages(ctx: context.ProductContext) -> dict[str, tuple[list[str], dict[str, str]]]:
    """Each stage's deploy line as argv after the launcher, and the env its step sets, off the rendered file."""
    from simplon.tasks import workflowgen

    data = ctx.manifest_data()
    picked = next(w for w in workflowgen.parse(data) if w.key == "rollout")
    doc = yaml.safe_load(workflowgen.render(picked, manifest=ctx.manifest(), product="app", source="app.yaml",
                                            environments=data))
    stages = {}
    for name, job in doc["jobs"].items():
        step = next(s for s in job["steps"] if "./app.sh" in s.get("run", ""))
        words = shlex.split(step["run"])
        assert words[:2] == ["exec", "./app.sh"], step["run"]
        stages[name] = (words[2:], {k: str(v) for k, v in step.get("env", {}).items()})
    return stages


def _selected(ctx: context.ProductContext, argv: list[str], env: dict[str, str],
              monkeypatch) -> tuple[str | None, int]:
    """Run `argv` through `cli.main` with `env` set; the environment the deploy command saw, and the exit code."""
    seen: list[str] = []
    app = typer.Typer()
    deploy = typer.Typer()

    @deploy.command("up")
    def up(version: str = typer.Option("")) -> None:
        seen.append(os.environ.get(context.ENVIRONMENT_ENV, ""))

    app.add_typer(deploy, name="deploy")
    # `main` exports both variables itself; through monkeypatch first, so they are handed back afterwards
    for name in (context.ENVIRONMENT_ENV, PRODUCT_ENV):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["app", *argv])
    provider = environments.Provider(PRODUCT_ENV, shim="app", valid_backends=("local", "portainer"))
    try:
        cli.main(app=app, context=ctx, environments=provider, aliases={})
        code = 0
    except SystemExit as stop:
        code = stop.code if isinstance(stop.code, int) else 1
    return (seen[0] if seen else None), code


def test_each_rollout_stage_deploys_to_its_own_environment(product, monkeypatch):
    # arrange
    stages = _stages(product)
    assert sorted(stages) == ["deploy-prod", "deploy-test"]

    # act
    selected = {}
    for job, (argv, env) in stages.items():
        with monkeypatch.context() as each:
            selected[job] = _selected(product, argv, env, each)

    # assert: neither stage fell back to the default `dev`
    assert selected == {"deploy-test": ("test", 0), "deploy-prod": ("prod", 0)}


def test_with_nothing_named_the_manifest_default_still_applies(product, monkeypatch):
    # act / assert
    assert _selected(product, ["deploy", "up"], {}, monkeypatch) == ("dev", 0)


def test_the_products_own_variable_still_selects(product, monkeypatch):
    # act / assert: netctl's `NETCTL_ENV` route, unchanged
    assert _selected(product, ["deploy", "up"], {PRODUCT_ENV: "prod"}, monkeypatch) == ("prod", 0)


def test_both_variables_naming_the_same_environment_is_no_conflict(product, monkeypatch):
    """The shape every nested run of the same product has: `cli.main` exports both, with one answer."""
    # act / assert
    assert _selected(product, ["deploy", "up"], {PRODUCT_ENV: "prod", context.ENVIRONMENT_ENV: "prod"},
                     monkeypatch) == ("prod", 0)


def test_an_env_token_on_the_line_beats_an_inherited_environment(product, monkeypatch):
    """A step of a run in `dev` that runs `./app.sh prod deploy up` means prod: the token is the line's own
    word, the variables are what the parent run exported."""
    # act / assert
    assert _selected(product, ["prod", "deploy", "up"], {PRODUCT_ENV: "dev", context.ENVIRONMENT_ENV: "dev"},
                     monkeypatch) == ("prod", 0)


def test_the_two_variables_disagreeing_is_refused_naming_both(product, monkeypatch, capsys):
    # act
    seen, code = _selected(product, ["deploy", "up"], {PRODUCT_ENV: "dev", context.ENVIRONMENT_ENV: "prod"},
                           monkeypatch)

    # assert: no deploy ran, and the message says which variable said what
    err = capsys.readouterr().err
    assert (seen, code) == (None, 1)
    assert f"{PRODUCT_ENV}=dev" in err and f"{context.ENVIRONMENT_ENV}=prod" in err


@pytest.mark.parametrize("variable", [context.ENVIRONMENT_ENV, PRODUCT_ENV])
def test_a_variable_naming_no_declared_environment_is_refused_not_read_as_the_default(
        product, monkeypatch, capsys, variable):
    """The silent fallback the ticket forbids: `NETCTL_ENV=prdo` used to deploy to the default."""
    # act
    seen, code = _selected(product, ["deploy", "up"], {variable: "prdo"}, monkeypatch)

    # assert
    err = capsys.readouterr().err
    assert (seen, code) == (None, 1)
    assert f"{variable}=prdo" in err and "dev, prod, test" in err
