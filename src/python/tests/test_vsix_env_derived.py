"""si#1122 (Marco, 2026-12-13): `release:open-vsx` gets the names its vsix entry's `open_vsx:` reads, on the container route.

The URL variable `url_from:` names and the secret `token_from:` names are declared in the manifest already, so the
kernel derives them the way si#810 derives `deploy:up`'s (`deploy.variable_roles`): onto the launcher's forwarded
list, into the stale-launcher check, and into the publish command's keep-list and no other command's. A product
does not repeat them under `env: pass:`. (A guard asking for them there was measured to be an expression rule - the
venv route and CI publish without it - and dropped.)

DRIVEN WHERE IT CAN BE, as test_deploy_env_derived.py is: the `.sh` launcher runs against the fake `docker` of
`test_launch_container.py`, so "forwarded" is asserted on the line a shell really assembled; the keep-list through
`simplon.cli.assemble` and Typer's runner.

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
from simplon.tasks import deploy, release_open_vsx, taskgen
from test_launch_container import _product, _run

SECRET = "s3cret-1122"
URL = "OVSX_REGISTRY_URL"
TOKEN = "ZW_OVSX_PAT"

_ENTRY = f"""\
artifacts:
  ext:
    kind: vsix
    path: build/ext.vsix
    image: node:22.12.0@sha256:{"a" * 64}
    extension: src/ext
    open_vsx: {{ url_from: {URL}, token_from: {TOKEN} }}
  ext-check: {{ kind: test-result, path: build/test/ext.json }}
"""

_COMMANDS = """\
ci:
  build:
    tasks:
      extension: { command: "build:vsix-pack", produces: { vsix: ext } }
  test:
    tasks:
      vsix: { command: "test:vsix", level: system, consumes: { vsix: ext }, produces: { test-result: ext-check } }
  release:
    tasks:
      open-vsx: { command: "release:open-vsx", unattended: true, consumes: { vsix: ext, evidence: [ext-check] } }
"""


def _document(entry: str = _ENTRY, commands: str = _COMMANDS) -> dict:
    return yaml.safe_load("product: demo\nwords: 2\n" + entry + commands)


# --- the derivation ---------------------------------------------------------------------------------------------

def test_the_publish_reads_the_url_variable_and_the_token_its_entry_names():
    assert deploy.READS[release_open_vsx.ReleaseOpenVsx.KEY] == "simplon.tasks.vsix:publish"
    assert deploy.variables_read(_document(), "release:open-vsx") == (URL, TOKEN)
    assert deploy.variable_roles(_document(), "release:open-vsx") == {URL: secrets.PLAIN, TOKEN: secrets.SECRET}


def test_a_literal_url_derives_only_the_token_and_no_open_vsx_derives_nothing():
    literal = _ENTRY.replace(f"url_from: {URL}", "url: 'https://vsx.example.org'")
    assert deploy.variables_read(_document(literal), "release:open-vsx") == (TOKEN,)
    plain = _ENTRY.replace(f"    open_vsx: {{ url_from: {URL}, token_from: {TOKEN} }}\n", "")
    assert deploy.variables_read(_document(plain), "release:open-vsx") == ()


def test_the_launchers_list_carries_them_with_nothing_on_env_pass():
    document = _document()

    names = launcherenv.declared(document, derive=lambda task: deploy.variables_read(document, task))

    assert names == (URL, TOKEN)


def test_a_manifest_that_publishes_no_vsix_derives_nothing_for_its_launcher():
    document = _document(commands=_COMMANDS.split("  release:")[0])

    assert launcherenv.declared(document, derive=lambda task: deploy.variables_read(document, task)) == ()


def test_a_rendered_launcher_forwards_the_url_variable_and_the_token_by_name(tmp_path):
    # arrange: the release group with the publish, written into the scaffold's manifest
    root = _product(tmp_path)
    path = root / "democtl.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    extra = _document()
    document["artifacts"] = extra["artifacts"]
    for group, body in extra["ci"].items():
        document.setdefault("ci", {}).setdefault(group, {}).setdefault("tasks", {}).update(body["tasks"])
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    assert bootstrap.main(["init", "democtl", "--dir", str(root), "--launchers-only"]) == 0

    # act
    done = _run(root, "support", "doctor", env={URL: "https://vsx.example.org", TOKEN: SECRET})

    # assert: both cross by name, the token's value is on no docker line, and the list is the launcher's export
    assert done.returncode == 0, done.stderr
    kernel = done.docker[-1]
    assert f" -e {URL} " in f" {kernel} " and f" -e {TOKEN} " in f" {kernel} "
    assert f"-e DELIVERY_ENV_PASS=GH_APP_TOKEN RELEASE_TAG_TOKEN {URL} {TOKEN}" in kernel   # the scaffold's tag
    for line in done.docker:
        assert SECRET not in line


# --- the keep-list: the publish command keeps them, any other loses them -----------------------------------------

@pytest.fixture
def product(tmp_path, monkeypatch):
    path = tmp_path / "demo.yaml"
    path.write_text(yaml.safe_dump(_document()), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, path))
    monkeypatch.setenv(URL, "https://vsx.example.org")
    monkeypatch.setenv(TOKEN, SECRET)
    monkeypatch.setenv("DELIVERY_ENV_PASS", f"{URL} {TOKEN}")
    return path


_SEEN: list[tuple[str | None, str | None]] = []


def _look(*args, **kwargs) -> int:
    _SEEN.append((os.environ.get(URL), os.environ.get(TOKEN)))
    return 0


@pytest.fixture
def seen(monkeypatch):
    _SEEN.clear()
    monkeypatch.setattr(release_open_vsx.ReleaseOpenVsx, "run", staticmethod(
        lambda name="", tag="", dry_run=False: _look()))
    from simplon.tasks import build_vsix_pack
    from simplon.manifest import results
    # the evidence guard is not the subject: what the body sees of the environment is
    monkeypatch.setattr(results, "guarded", lambda evidence, body: body())
    monkeypatch.setattr(build_vsix_pack.BuildVsixPack, "run", staticmethod(lambda name="", tag="": _look()))
    return _SEEN


def _app() -> typer.Typer:
    from simplon.kernel.product import StepFactoryContext
    app = typer.Typer(add_completion=False, no_args_is_help=True, help="demo root")
    cli.assemble(app, context.current().manifest(), product="demo",
                 step_context=StepFactoryContext("demo", lambda name, **kw: None))
    return app


def test_the_publish_command_keeps_them_with_nothing_declared(product, seen):
    result = CliRunner().invoke(_app(), ["release", "open-vsx", "--dry-run", "true"])

    assert result.exit_code == 0, result.output
    assert seen == [("https://vsx.example.org", SECRET)]


def test_another_command_loses_them_before_its_code_runs(product, seen):
    result = CliRunner().invoke(_app(), ["build", "extension"])

    assert result.exit_code == 0, result.output
    assert seen == [(None, None)]


def test_the_generated_module_asks_for_the_derived_names_when_the_publish_runs(product):
    text = taskgen.render(context.current().manifest(), source="demo.yaml", product="demo")

    assert "_launcherenv.confined(() + _deploy.variables_kept('release:open-vsx'), lambda: " in text
