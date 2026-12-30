"""si#1170 decision 8, PR #1178 re-review: `release:tag` gets the App token on the container route, and knows it should.

The derived release job mints a GitHub App token right before `release tag` when the repository holds the App's
secrets and hands it over as GH_APP_TOKEN, with the job's decision as RELEASE_TAG_TOKEN (`app` or `github`). On the
container route the launcher forwards only the names it was rendered with, so both are derived for `release:tag`
the way si#810 derives `deploy:up`'s and si#1122 `release:open-vsx`'s (`deploy.variable_roles`): onto the launcher's
list, into the stale-launcher check, and into the tag command's keep-list and no other command's. Without that the
token was dropped at the container boundary and the push went out with GITHUB_TOKEN behind a successful mint.

And `release tag` refuses when it is told `app` and holds no token, so a token lost on any route is red at the
push, never a silent fall back to the run's token.

DRIVEN WHERE IT CAN BE, as test_vsix_env_derived.py is: the `.sh` launcher runs against the recording `docker` of
`test_launch_container.py`, so "forwarded" is asserted on the line a shell really assembled.

AAA; the name states the behaviour under test.
"""
import os

import pytest
import typer
import yaml
from typer.testing import CliRunner

from simplon import cli
from simplon.cli import bootstrap
from simplon.kernel import secrets
from simplon.manifest import context, launcherenv
from simplon.tasks import deploy, release, taskgen, workflowgen
from test_launch_container import _product, _run

SECRET = "fake-app-token-value-1170"
APP = workflowgen.APP_TOKEN_ENV
SAID = release.TAG_TOKEN_ENV

_COMMANDS = """\
ci:
  release:
    tasks:
      tag: { command: "release:tag" }
"""


def _document(commands: str = _COMMANDS) -> dict:
    return yaml.safe_load("product: demo\nwords: 2\n" + commands)


# --- the derivation ---------------------------------------------------------------------------------------------

def test_release_tag_reads_the_app_token_and_the_jobs_decision():
    assert deploy.READS["release:tag"] == "simplon.tasks.release:tag"
    assert deploy.variable_roles(_document(), "release:tag") == {APP: secrets.SECRET, SAID: secrets.PLAIN}


def test_the_launchers_list_carries_them_with_nothing_on_env_pass():
    document = _document()

    names = launcherenv.declared(document, derive=lambda task: deploy.variables_read(document, task))

    assert names == (APP, SAID)


def test_a_rendered_launcher_forwards_the_app_token_and_the_decision_by_name(tmp_path):
    # arrange: a release tag command, written into the scaffold's manifest
    root = _product(tmp_path)
    path = root / "democtl.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document.setdefault("ci", {}).setdefault("release", {}).setdefault("tasks", {}).update(
        _document()["ci"]["release"]["tasks"])
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    assert bootstrap.main(["init", "democtl", "--dir", str(root), "--launchers-only"]) == 0

    # act
    done = _run(root, "support", "doctor", env={APP: SECRET, SAID: "app"})

    # assert: both cross by name, the token's value is on no docker line, and the list is the launcher's export
    assert done.returncode == 0, done.stderr
    kernel = done.docker[-1]
    assert f" -e {APP} " in f" {kernel} " and f" -e {SAID} " in f" {kernel} "
    assert f"-e DELIVERY_ENV_PASS={APP} {SAID}" in kernel
    for line in done.docker:
        assert SECRET not in line


# --- the keep-list: the tag command keeps them, any other loses them ---------------------------------------------

@pytest.fixture
def product(tmp_path, monkeypatch):
    path = tmp_path / "demo.yaml"
    path.write_text(yaml.safe_dump(_document(_COMMANDS + "  build:\n    tasks:\n"
                                             "      model: { command: \"build:model\" }\n")), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, path))
    monkeypatch.setenv(APP, SECRET)
    monkeypatch.setenv(SAID, "app")
    monkeypatch.setenv("DELIVERY_ENV_PASS", f"{APP} {SAID}")
    return path


def _app() -> typer.Typer:
    from simplon.kernel.product import StepFactoryContext
    app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
    cli.assemble(app, context.current().manifest(), product="demo",
                 step_context=StepFactoryContext("demo", lambda name, **kw: None))
    return app


def test_the_tag_command_keeps_them_with_nothing_declared(product, monkeypatch):
    # arrange: what the body sees of the environment is the subject, not the cut
    seen: list[tuple[str | None, str | None]] = []
    monkeypatch.setattr(release, "_tag", lambda tag, **_: seen.append((os.environ.get(APP), os.environ.get(SAID))) or 0)

    # act
    result = CliRunner().invoke(_app(), ["release", "tag", "v1.0.0"])

    # assert
    assert result.exit_code == 0, result.output
    assert seen == [(SECRET, "app")]


def test_any_other_command_loses_them_to_the_keep_list(product, monkeypatch):
    """si#1156, si#1170. The launcher forwards the App token to every command it starts; the keep-list takes it
    back from every command but the tag. Recorded after the real `confine` and before the body would run."""
    # arrange
    seen: list[tuple[str | None, str | None]] = []
    confine = launcherenv.confine

    def confined(keep, body):
        confine(keep)
        seen.append((os.environ.get(APP), os.environ.get(SAID)))
        return 0

    monkeypatch.setattr(launcherenv, "confined", confined)

    # act
    result = CliRunner().invoke(_app(), ["build", "model"])

    # assert
    assert result.exit_code == 0, result.output
    assert seen == [(None, None)]


def test_the_generated_module_asks_for_the_derived_names_when_the_tag_runs(product):
    text = taskgen.render(context.current().manifest(), source="demo.yaml", product="demo")

    assert "_deploy.variables_kept('release:tag')" in text


# --- told `app`, holding no token: red at the push --------------------------------------------------------------

def test_release_tag_told_app_without_a_token_refuses_and_pushes_nothing(monkeypatch, capsys):
    # arrange: the token lost on the way; the run's own token is there and must not be used
    monkeypatch.setenv(SAID, "app")
    monkeypatch.setenv(APP, "")
    monkeypatch.setenv("GITHUB_TOKEN", "run-token")
    cut: list[str] = []
    monkeypatch.setattr(release, "_tag", lambda tag, **_: cut.append(tag) or 0)

    # act
    rc = release.tag("v1.0.0")

    # assert
    out = capsys.readouterr()
    assert rc == 1
    assert cut == []
    said = " ".join((out.out + out.err).split())
    assert APP in said and "GITHUB_TOKEN" in said
    # the same way out the stale-launcher sentence gives (`launcherenv.FIX`)
    assert f"`{launcherenv.FIX}`" in said


@pytest.mark.parametrize("said, token", [("app", SECRET), ("github", ""), ("", "")])
def test_release_tag_goes_on_when_the_decision_and_the_token_agree(monkeypatch, said, token):
    # arrange
    monkeypatch.setenv(SAID, said)
    monkeypatch.setenv(APP, token)
    cut: list[str] = []
    monkeypatch.setattr(release, "_tag", lambda tag, **_: cut.append(tag) or 0)

    # act
    rc = release.tag("v1.0.0")

    # assert
    assert (rc, cut) == (0, ["v1.0.0"])
