"""si#1193, review of PR #1215: the release job's decision `RELEASE_NEWEST` reaches `release:image` and
`release:github-publish` on the container route too.

The derived release job hands both steps the decision it made once (`releasepipeline.HANDS_NEWEST`). On the container
route the launcher forwards only the names it was rendered with, and `confine` takes back from a command every name
its keep-list does not hold - so without a role the decision was dropped at the container boundary and both bodies
asked origin a second time (red on a private repository, whose listing needs a token the body may not hold). The name
is derived for exactly those two tasks the way si#1170 derives `release:tag`'s (`deploy.variable_roles`): onto the
launcher's list, into the stale-launcher check, and into their keep-lists and no other command's.

AAA; the name states the behaviour under test.
"""
import os

import pytest
import typer
import yaml
from typer.testing import CliRunner

from simplon import cli
from simplon.kernel import secrets
from simplon.manifest import context, launcherenv
from simplon.tasks import deploy, release

NEWEST = release.NEWEST_ENV

_COMMANDS = """\
artifacts:
  app:
    kind: image
    registry: ghcr.io/owner
    repository: app
    dockerfile: Dockerfile
    context: .
  app-checked: { kind: test-result, path: build/test/app.json }
ci:
  build:
    tasks:
      model: { command: "build:model" }
      image: { command: "build:image", produces: { image: app } }
  test:
    tasks:
      image: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked },
               with: { argv: "app --help", expect: "usage" } }
  release:
    tasks:
      push-image: { command: "release:image", consumes: { image: app, evidence: [app-checked] },
                  with: { also: [latest] } }
      publish: { command: "release:github-publish" }
"""


def _document() -> dict:
    return yaml.safe_load("product: demo\nwords: 2\n" + _COMMANDS)


@pytest.mark.parametrize("task", ["release:image", "release:github-publish"])
def test_the_tasks_handed_the_decision_read_it_plain(task):
    assert deploy.variable_roles(_document(), task) == {NEWEST: secrets.PLAIN}


def test_a_release_image_without_also_is_handed_nothing_and_its_launcher_unchanged():
    """The decision is handed to `release:image` only where it sets `also:` tags, so a product publishing its image
    under the version alone (simplon itself) keeps the launcher it has."""
    document = _document()
    document["ci"]["release"]["tasks"]["push-image"].pop("with")

    assert deploy.variable_roles(document, "release:image") == {}


def test_a_release_artifact_is_handed_it_only_with_also():
    """si#1163: by its own `also:`, not by the image's beside it."""
    document = _document()
    commands = document["ci"]["release"]["tasks"]
    commands["site"] = {"command": "release:artifact", "with": {"name": "site"}}

    assert deploy.variable_roles(document, "release:artifact") == {}
    commands["site"]["with"]["also"] = ["latest"]
    commands["push-image"].pop("with")
    assert deploy.variable_roles(document, "release:artifact") == {NEWEST: secrets.PLAIN}
    assert deploy.variable_roles(document, "release:image") == {}


def test_the_launchers_list_carries_it_with_nothing_on_env_pass():
    document = _document()

    names = launcherenv.declared(document, derive=lambda task: deploy.variables_read(document, task))

    assert names == (NEWEST,)


def test_a_launcher_rendered_before_it_is_told_it_is_stale():
    """Products re-render their launchers once; until then the stale check names the missing variable."""
    document = _document()
    names = launcherenv.declared(document, derive=lambda task: deploy.variables_read(document, task))

    said = launcherenv.stale_launcher(names, {launcherenv.EXPORTED: "",
                                              launcherenv.FORWARDED_EXPORTED: " ".join(launcherenv.FORWARDED)},
                                      "demo.sh")

    assert said is not None and f"does not forward {NEWEST}" in said and launcherenv.FIX in said


@pytest.fixture
def product(tmp_path, monkeypatch):
    path = tmp_path / "demo.yaml"
    path.write_text(yaml.safe_dump(_document()), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, path))
    monkeypatch.setenv(NEWEST, "false")
    monkeypatch.setenv(launcherenv.EXPORTED, NEWEST)
    return path


def _app() -> typer.Typer:
    from simplon.kernel.product import StepFactoryContext
    app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
    cli.assemble(app, context.current().manifest(), product="demo",
                 step_context=StepFactoryContext("demo", lambda name, **kw: None))
    return app


@pytest.mark.parametrize("argv, kept", [(["release", "push-image", "--tag", "v1.0.1"], "false"),
                                        (["release", "publish", "--tag", "v1.0.1"], "false"),
                                        (["build", "model"], None)],
                         ids=["image-with-also", "github-publish", "any-other-command"])
def test_the_confined_environment_keeps_the_decision_only_where_it_is_handed(product, monkeypatch, argv, kept):
    """Recorded after the real `confine` and before the body would run."""
    # arrange
    seen: list[str | None] = []
    confine = launcherenv.confine

    def confined(keep, body):
        confine(keep)
        seen.append(os.environ.get(NEWEST))
        return 0

    monkeypatch.setattr(launcherenv, "confined", confined)

    # act
    result = CliRunner().invoke(_app(), argv)

    # assert
    assert result.exit_code == 0, result.output
    assert seen == [kept]
