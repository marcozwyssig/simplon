"""si#1224: a run that names an environment takes the estate that environment declares.

netctl's lab workflow is hand-written and calls `./netctl.sh up`, `seed` and the suites with no `--estate`;
the kernel wrote `--estate` only into DERIVED run lines (`estates.ci_estate`). Marco's decision
(2026-12-15): at run time the kernel reads the `estate:` of the environment the run selected - the env token
on the line, else `cd: default:` - when neither `--estate` nor `DELIVERY_ESTATE` names one, and says so in
the log. An explicit name that contradicts it is refused. With no `estate:` the si#883 c refusal stands.

Driven through `cli.main` with a real manifest on disk, as `test_rollout_environment` does: the commands
at the end are stubs, one that asks `estates.current()` as a deploy task does and one that reads no estate,
so the assertions are about the selection and not about a deployment.

AAA; the name states the behaviour under test.
"""
import os
import sys

import pytest
import typer

from simplon import cli
from simplon.adapters import estates, hostpath
from simplon.manifest import context, environments

_MANIFEST = """\
product: app
words: 2
commands:
  gate: { impl: "simplon.test_impls:nullary", help: "Gate.", unattended: true }
cd:
  default: dev
  estates:
    paths: { lab: estates/lab.yml, unifi: estates/unifi.yml }
  environments:
    dev: { backend: local, estate: lab }
    uat: { backend: local }
    prod: { backend: local, estate: unifi }
  deploy:
    tasks:
      up: { command: "deploy:up" }
      status: { command: gate }
"""

#: The product's own variable, netctl's `NETCTL_ENV` in this test's spelling.
PRODUCT_ENV = "APP_ENV"


@pytest.fixture
def product(tmp_path, monkeypatch):
    path = tmp_path / "app.yaml"
    path.write_text(_MANIFEST, encoding="utf-8")
    for name in ("lab", "unifi"):
        (tmp_path / "estates").mkdir(exist_ok=True)
        (tmp_path / "estates" / f"{name}.yml").write_text("opaque: true\n", encoding="utf-8")
    ctx = context.ProductContext(name="app", root=tmp_path, manifest_path=path)
    monkeypatch.setattr(context, "_current", None, raising=False)
    context.set_current(ctx)
    # What a CI runner or a container route may set; `main` and `current` export the estate themselves,
    # so monkeypatch takes each name first and hands it back afterwards.
    for name in (context.ENVIRONMENT_ENV, PRODUCT_ENV, "DELIVERY_ROUTE", estates.ESTATE_ENV,
                 estates.ESTATE_FILE_ENV, estates.RETIRED_ESTATE_ENV, estates.RETIRED_ESTATE_FILE_ENV, hostpath.HOST_ROOT_ENV, hostpath.MOUNT_ROOT_ENV,
                 hostpath.ESTATES_HOST_ENV, hostpath.ESTATES_MOUNT_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    return ctx


def _run(ctx: context.ProductContext, argv: list[str], monkeypatch,
         env: dict[str, str] | None = None) -> tuple[dict[str, str], int]:
    """Run `argv` through `cli.main`; what the command saw, and the exit code."""
    seen: dict[str, str] = {}
    app = typer.Typer()
    deploy = typer.Typer()

    @deploy.command("up")
    def up(version: str = typer.Option("")) -> None:
        # what a deploy task does: ask for the estate, then hand the exported file on
        seen["file"] = str(estates.current())
        seen["name"] = os.environ.get(estates.ESTATE_ENV, "")
        seen["exported"] = os.environ.get(estates.ESTATE_FILE_ENV, "")

    @deploy.command("status")
    def status() -> None:
        seen["status"] = "ran"
        # what a shell-style body does: read the exported file without asking `estates.current()`
        if estates.ESTATE_FILE_ENV in os.environ:
            seen["shell"] = os.environ[estates.ESTATE_FILE_ENV]

    app.add_typer(deploy, name="deploy")
    for name, value in (env or {}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["app", *argv])
    provider = environments.Provider(PRODUCT_ENV, shim="app", valid_backends=("local",))
    try:
        cli.main(app=app, context=ctx, environments=provider, aliases={})
        code = 0
    except SystemExit as stop:
        code = stop.code if isinstance(stop.code, int) else 1
    return seen, code


@pytest.mark.parametrize("argv", [["dev", "deploy", "up"], ["deploy", "up"]],
                         ids=["up-dev", "the-default-environment"])
def test_a_run_for_an_environment_declaring_an_estate_takes_it_and_says_where_from(
        product, monkeypatch, capsys, argv):
    # act
    seen, code = _run(product, argv, monkeypatch)

    # assert: the estate, its file exported for what the task hands it to, and the source in the log; the
    # NAME is not exported, because it was not named - a nested run must not read it as explicit
    lab = str((product.root / "estates" / "lab.yml").resolve())
    assert (code, seen) == (0, {"file": lab, "name": "", "exported": lab})
    assert "estate lab, from environment dev's `estate:`" in capsys.readouterr().out


def test_an_environment_without_an_estate_still_refuses_a_run_that_names_none(product, monkeypatch, capsys):
    # act
    seen, code = _run(product, ["uat", "deploy", "up"], monkeypatch)

    # assert: si#883 c's sentence, and the way out the environment now offers beside the flag
    said = capsys.readouterr().err
    assert code == 1 and "file" not in seen
    assert "this manifest declares estates, and this run named none: give --estate after the group" in said
    assert "or declare `estate: <name>` on environment uat" in said


@pytest.mark.parametrize("argv, env", [
    (["dev", "deploy", "--estate", "unifi", "up"], {}),
    (["dev", "deploy", "up"], {estates.ESTATE_ENV: "unifi"}),
], ids=["flag", "variable"])
def test_an_explicit_estate_contradicting_the_environments_is_refused(product, monkeypatch, capsys, argv, env):
    # act
    seen, code = _run(product, argv, monkeypatch, env)

    # assert: both sources named, nothing deployed
    said = capsys.readouterr().err
    assert code == 1 and "file" not in seen
    assert "names estate unifi (--estate or DELIVERY_ESTATE), and environment dev declares `estate: lab`" in said


@pytest.mark.parametrize("argv, env", [
    (["dev", "deploy", "--estate", "lab", "up"], {}),
    (["dev", "deploy", "up"], {estates.ESTATE_ENV: "lab"}),
], ids=["flag", "variable"])
def test_an_explicit_estate_equal_to_the_environments_passes(product, monkeypatch, capsys, argv, env):
    # act
    seen, code = _run(product, argv, monkeypatch, env)

    # assert: taken, and not announced as the environment's
    assert (code, seen["name"]) == (0, "lab")
    assert "from environment dev's" not in capsys.readouterr().out


def test_an_explicit_estate_on_an_environment_without_one_wins(product, monkeypatch):
    # act
    seen, code = _run(product, ["uat", "deploy", "--estate", "unifi", "up"], monkeypatch)

    # assert
    assert (code, seen["name"]) == (0, "unifi")


@pytest.mark.parametrize("env", [{}, {estates.ESTATE_ENV: "unifi"}], ids=["none-named", "contradicting"])
def test_a_command_that_reads_no_estate_is_unaffected(product, monkeypatch, capsys, env):
    # arrange: the environment's estate file is not even there
    (product.root / "estates" / "lab.yml").unlink()

    # act
    seen, code = _run(product, ["dev", "deploy", "status"], monkeypatch, env)

    # assert: it ran and nothing was refused; a shell body finds no file, and the warning says why
    out = capsys.readouterr()
    assert (code, seen) == (0, {"status": "ran"})
    assert f"{estates.ESTATE_FILE_ENV} is not set for this run" in out.out and "ERR" not in out.err


def test_the_environments_estate_is_refused_with_the_reason_when_its_file_is_not_there(
        product, monkeypatch, capsys):
    # arrange
    (product.root / "estates" / "lab.yml").unlink()

    # act
    seen, code = _run(product, ["dev", "deploy", "up"], monkeypatch)

    # assert: the reason, never "named none"
    said = capsys.readouterr().err
    assert code == 1 and "file" not in seen
    assert "estate 'lab' resolves to" in said and "which is not a file" in said
    assert "named none" not in said


def test_on_the_container_route_the_environments_estate_is_read_from_the_mounted_tree(
        product, monkeypatch, capsys):
    # arrange: what the launcher's container route declares (`launch.sh.j2`), and an up-to-date launcher;
    # the kernel resolves the environment inside, off the env token, so nothing estate-specific has to cross
    monkeypatch.setattr(cli, "launcherenv", _UpToDate(cli.launcherenv))
    env = {"DELIVERY_ROUTE": "inside", hostpath.HOST_ROOT_ENV: "/home/op/app",
           hostpath.MOUNT_ROOT_ENV: str(product.root)}

    # act
    seen, code = _run(product, ["dev", "deploy", "up"], monkeypatch, env)

    # assert
    assert (code, seen["file"]) == (0, str((product.root / "estates" / "lab.yml").resolve()))


class _UpToDate:
    """`launcherenv` with the stale-launcher check answering "up to date": the check is its own test's
    (`test_launch_container_env`), and this one is about what the kernel inside does next."""

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    @staticmethod
    def stale_launcher(*args, **kwargs):
        return None



def test_the_estate_variable_is_in_the_kernels_namespace_so_every_launcher_forwards_it():
    # si#1224 (Marco on #1231): `DELIVERY_*` crosses the container route by namespace, with no re-render
    from simplon.manifest import launcherenv

    assert launcherenv.forwarded_anyway(estates.ESTATE_ENV, "app")


#: Each retired name (si#1224, Marco on #1231) and the one that replaced it.
_RETIRED = [(estates.RETIRED_ESTATE_ENV, estates.ESTATE_ENV, "lab"),
            (estates.RETIRED_ESTATE_FILE_ENV, estates.ESTATE_FILE_ENV, "/somewhere/lab.yml")]


@pytest.mark.parametrize("retired, current, value", _RETIRED, ids=["name", "file"])
@pytest.mark.parametrize("argv", [["dev", "deploy", "up"], ["dev", "deploy", "--estate", "lab", "up"],
                                  ["uat", "deploy", "up"]], ids=["environment", "flag", "no-estate"])
def test_the_retired_name_is_refused_naming_the_one_that_replaced_it(product, monkeypatch, capsys, argv,
                                                                    retired, current, value):
    # arrange: a name si#883 shipped, left in an operator's shell; even when it agrees with the environment
    env = {retired: value}

    # act
    seen, code = _run(product, argv, monkeypatch, env)

    # assert: loud, and never read as an estate
    said = capsys.readouterr().err
    assert code == 1 and "file" not in seen
    assert f"{retired} is retired" in said and current in said


@pytest.mark.parametrize("route", [{}, {"DELIVERY_ROUTE": "inside"}], ids=["venv", "container"])
def test_an_inherited_estate_file_is_dropped_so_only_the_kernels_resolution_sets_it(product, monkeypatch, route):
    # arrange: a path the host set - on the container route it names nothing this container can see, and the
    # launcher forwards every `DELIVERY_*`, so it arrives; only the kernel's own resolution may set the name
    if route:
        monkeypatch.setattr(cli, "launcherenv", _UpToDate(cli.launcherenv))
    host = {**route, estates.ESTATE_FILE_ENV: "/home/op/elsewhere/lab.yml"}

    # act
    status, status_code = _run(product, ["dev", "deploy", "status"], monkeypatch, host)
    up, up_code = _run(product, ["dev", "deploy", "up"], monkeypatch, host)

    # assert: replaced by this run's own resolution, whether the command asked for the estate or not
    lab = str((product.root / "estates" / "lab.yml").resolve())
    assert (status_code, status) == (0, {"status": "ran", "shell": lab})
    assert (up_code, up["exported"]) == (0, lab)


# --- the hand-off across a process boundary (si#1224 review) ------------------------------------------------

@pytest.mark.parametrize("second, expected", [
    (["prod", "deploy", "up"], "unifi"),     # declares another estate: must take it, not be refused
    (["uat", "deploy", "up"], None),         # declares none: must refuse, not deploy dev's estate
], ids=["other-estate", "no-estate"])
def test_an_estate_taken_from_the_environment_does_not_cross_into_the_next_run_as_explicit(
        product, monkeypatch, capsys, second, expected):
    # arrange: a dev run takes lab from its environment; the next run (nested, or the next step) inherits
    # this process's environment, as `./<product>.sh <env> ...` under it would
    first, code = _run(product, ["dev", "deploy", "up"], monkeypatch)
    assert code == 0 and first["file"].endswith("lab.yml")
    capsys.readouterr()

    # act
    seen, code = _run(product, second, monkeypatch)

    # assert
    said = capsys.readouterr().err
    if expected:
        assert (code, seen["file"]) == (0, str((product.root / "estates" / f"{expected}.yml").resolve()))
    else:
        assert code == 1 and "file" not in seen and "named none" in said
    assert "contradict" not in said and "two sources" not in said


@pytest.mark.parametrize("argv, expected", [
    (["dev", "deploy", "status"], "lab"),
    (["prod", "deploy", "status"], "unifi"),
    (["dev", "deploy", "--estate", "lab", "status"], "lab"),
    (["uat", "deploy", "status"], None),
], ids=["environment", "other-environment", "flag", "no-estate"])
def test_a_shell_body_reads_the_file_this_runs_estate_resolves_to_or_finds_it_unset(
        product, monkeypatch, capsys, argv, expected):
    # act: `status` stands for a body that reads $DELIVERY_ESTATE_FILE and never asks `estates.current()`
    seen, code = _run(product, argv, monkeypatch)

    # assert: the file, or unset - and never a refusal, because the command may read no estate at all
    assert code == 0 and seen["status"] == "ran"
    if expected:
        assert seen["shell"] == str((product.root / "estates" / f"{expected}.yml").resolve())
    else:
        assert "shell" not in seen
