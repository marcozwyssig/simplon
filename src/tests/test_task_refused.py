"""si#544: a task body's refusal reaches the terminal as its message alone, rc 1; a bug keeps its traceback.

Measured before: `build homebrew-formula` with no `--source` printed 112 lines, rc 1, with every local of
every frame (the parameter values included), and the diagnosis in the last two. Run here through a real
scaffolded product, in a subprocess, because Typer installs its own excepthook when the app is called and
only a real call shows what wins.

AAA; the name states the behaviour under test.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import simplon
from simplon.cli import bootstrap
from simplon.manifest.context import TaskRefused

PKG = bootstrap.pkg_dir_for(bootstrap.DEFAULT_ORCH_DIR)
ANSI = re.compile(r"\x1b\[[0-9;]*m")
SAID = "the refusal is the whole diagnosis - bind `source` to go on"


@pytest.fixture
def product(tmp_path):
    """A scaffolded product whose `build` refuses and whose `check` has a bug that raises ValueError."""
    bootstrap.write("fooctl", tmp_path)
    cli = tmp_path / PKG / "cli.py"
    text = cli.read_text()
    build = '    return _placeholder("build")\n'
    check = '    return _placeholder("check")\n'
    assert build in text and check in text
    text = text.replace(build, "    from simplon.manifest.context import TaskRefused\n"
                               f"    secret = 'hun' + 'ter2'\n    raise TaskRefused({SAID!r})\n")
    text = text.replace(check, "    secret = 'hun' + 'ter2'\n    int('x')\n")
    cli.write_text(text)
    return tmp_path


def _run(root: Path, *argv: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONSAFEPATH="1", COLUMNS="100",
               PYTHONPATH=os.pathsep.join([str(Path(simplon.__file__).resolve().parents[1]),
                                           str(root / bootstrap.DEFAULT_ORCH_DIR)]))
    ran = subprocess.run([sys.executable, "-m", "orchestrator", *argv], env=env, capture_output=True,
                         text=True, cwd=root, timeout=120)
    # A runner that sets FORCE_COLOR (GitHub-hosted does) makes rich colour the traceback, splitting
    # "int('x')" with escape codes; the assertions are about the text, so they read it without them.
    ran.stdout, ran.stderr = ANSI.sub("", ran.stdout), ANSI.sub("", ran.stderr)
    return ran


def test_a_task_refusal_is_its_message_alone_with_rc_1(product):
    # act
    ran = _run(product, "build")

    # assert
    assert ran.returncode == 1
    assert ran.stderr.strip() == SAID
    assert "Traceback" not in ran.stderr and "hunter2" not in ran.stderr + ran.stdout


def test_a_bug_that_raises_valueerror_keeps_its_traceback_without_the_locals(product):
    # act
    ran = _run(product, "test", "check")

    # assert: the traceback is there, the bug's line with it; the locals (a parameter's value) are not
    assert ran.returncode == 1
    assert "Traceback" in ran.stderr and "int('x')" in ran.stderr
    assert "invalid literal for int()" in ran.stderr
    assert "hunter2" not in ran.stderr + ran.stdout


def test_a_task_refusal_is_still_a_valueerror():
    # assert: every caller and test that catches a body's ValueError keeps catching it
    assert issubclass(TaskRefused, ValueError)


# --- si#697: a package failure is a refusal too ---------------------------------------------------------

@pytest.fixture
def a_product_that_needs_a_token(tmp_path):
    """A scaffolded product whose `build` asks `githubpackages.token()` - the first line every nuget and
    maven body that needs a credential runs - on a host with no token and no `gh`."""
    bootstrap.write("fooctl", tmp_path)
    cli = tmp_path / PKG / "cli.py"
    text = cli.read_text()
    build = '    return _placeholder("build")\n'
    assert build in text
    cli.write_text(text.replace(build, "    from simplon.adapters import githubpackages\n"
                                       "    githubpackages.token()\n"))
    (tmp_path / "no-gh").mkdir()
    return tmp_path


def test_a_package_failure_is_its_message_alone_with_rc_1(a_product_that_needs_a_token, monkeypatch):
    # arrange: no token in the environment, and a PATH on which `gh` cannot be found
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("PATH", str(a_product_that_needs_a_token / "no-gh"))

    # act
    ran = _run(a_product_that_needs_a_token, "build")

    # assert: the way out is printed, and nothing above it
    assert ran.returncode == 1
    assert ran.stderr.startswith("no GitHub token: GITHUB_TOKEN is not set and `gh` could not be run")
    assert "export GITHUB_TOKEN" in ran.stderr
    assert "Traceback" not in ran.stderr and "PackageError" not in ran.stderr


def test_a_package_error_is_a_task_refusal():
    # assert: run_app prints it as a refusal, and every caller that catches PackageError keeps catching it
    from simplon.adapters.githubpackages import PackageError
    assert issubclass(PackageError, TaskRefused)


# --- si#876: a deployment that names no version, or one the registry does not serve, is a refusal too -----

_DEPLOYABLE = """
artifacts:
  app:
    kind: image
    registry: ghcr.io/acme
    repository: demo-app
    dockerfile: Dockerfile
deploy:
  kind: server
  source: { artifacts: app }
"""


@pytest.fixture
def a_deployable_product(tmp_path):
    """A scaffolded product with a `deploy:` section, whose `build` runs `deploy:up` with no version and
    whose `check` asks for a version the registry does not serve (the registry answer handed in, so no
    network is touched)."""
    bootstrap.write("fooctl", tmp_path)
    manifest = tmp_path / "fooctl.yaml"
    manifest.write_text(manifest.read_text() + _DEPLOYABLE)
    cli = tmp_path / PKG / "cli.py"
    text = cli.read_text()
    build = '    return _placeholder("build")\n'
    check = '    return _placeholder("check")\n'
    assert build in text and check in text
    text = text.replace(build, "    from simplon.tasks import deploy\n    return deploy.up('')\n")
    text = text.replace(check, "    from simplon.manifest import deployment\n"
                               "    deployment.resolve('9.9.9', deployment.declared(), newest=lambda s: '',\n"
                               "                       serves=lambda s, t: False)\n")
    cli.write_text(text)
    return tmp_path


def test_a_deployment_with_no_version_is_its_message_alone_with_rc_1(a_deployable_product):
    # act
    ran = _run(a_deployable_product, "build")

    # assert: the question is printed, and nothing above it
    assert ran.returncode == 1
    assert ran.stderr.startswith("which version? A deployment names one")
    assert "Traceback" not in ran.stderr


def test_a_version_the_registry_does_not_serve_is_its_message_alone_with_rc_1(a_deployable_product):
    # act
    ran = _run(a_deployable_product, "test", "check")

    # assert
    assert ran.returncode == 1
    assert ran.stderr.startswith("ghcr.io/acme/demo-app does not serve '9.9.9'")
    # si#883: a private package answers a host that is not logged in exactly as a missing tag
    assert "would not say because this host is not logged in" in ran.stderr
    assert "`docker login ghcr.io` first" in ran.stderr
    assert "Traceback" not in ran.stderr
