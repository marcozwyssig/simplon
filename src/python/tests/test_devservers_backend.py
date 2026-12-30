"""`backend: dev-servers` (si#881): `deploy <env> up` runs the product from source through `devservers.run_group`.

The environment's `servers:` is the one place a server set is declared (decision F6), and
`deploy:dev-servers` only selects names from it; the backend hands it to the same body. `local` is the only version; `down` has nothing to remove and says so with rc 0; a
server's `venv:` is provisioned through `pyvenv.ensure_venv` and a pip install gated on a stamp."""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

import pytest

from simplon.manifest import context, deployment, environments
from simplon.manifest.context import TaskRefused
from simplon.tasks import deploy, devservers

COMMAND = "democtl deploy up"

_MANIFEST = """\
product: democtl
words: 2
cd:
  default: dev
  environments:
    dev:
      backend: dev-servers
      servers:
        web:
          argv: [PYTHON, "-c", "print('served'); raise SystemExit(5)"]
    prod: { backend: portainer }
"""


def _product(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, manifest: str = _MANIFEST) -> None:
    (tmp_path / "democtl.yaml").write_text(manifest.replace("PYTHON", sys.executable))
    monkeypatch.setattr(context, "_current",
                        context.ProductContext("democtl", tmp_path, tmp_path / "democtl.yaml"))
    monkeypatch.delenv("DELIVERY_ROUTE", raising=False)
    monkeypatch.delenv(context.ENVIRONMENT_ENV, raising=False)
    monkeypatch.setattr(devservers.ports, "free", lambda port: [])


def _dev() -> environments.Environment:
    return environments.parse_data(context.current().manifest_data()).environments["dev"]


LOCAL = deployment.Version(selector=deployment.LOCAL, tag="", builds=True)


# --- the environment carries the servers ------------------------------------------------------------------


def test_a_dev_servers_environment_carries_its_servers_block(tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    _product(tmp_path, monkeypatch)
    env = _dev()
    assert env.backend == environments.DEV_SERVERS == "dev-servers"
    assert list(env.servers or {}) == ["web"]


def test_a_dev_servers_environment_without_servers_is_refused() -> None:
    data = {"cd": {"default": "dev", "environments": {"dev": {"backend": "dev-servers"}}}}
    with pytest.raises(ValueError, match=r"environment 'dev': backend `dev-servers` runs the `servers:` it "
                                         r"declares, and it declares none"):
        environments.parse_data(data)


def test_servers_on_another_kernel_backend_are_refused() -> None:
    data = {"cd": {"default": "prod", "environments": {
        "prod": {"backend": "portainer", "servers": {"web": {"argv": ["x"]}}}}}}
    with pytest.raises(ValueError, match=r"environment 'prod': declares `servers:` and backend `portainer`"):
        environments.parse_data(data)


def test_servers_on_a_product_backend_are_handed_on() -> None:
    # A backend the product registers is itself what reads the environment: the kernel cannot know it
    # ignores `servers:`, so it does not refuse them there.
    data = {"cd": {"default": "dev", "environments": {
        "dev": {"backend": "local", "servers": {"web": {"argv": ["x"]}}}}}}
    assert environments.parse_data(data).environments["dev"].servers == {"web": {"argv": ["x"]}}


def test_the_kernel_ships_the_backend() -> None:
    assert isinstance(deploy.drivable_backends()["dev-servers"], devservers.DevServersBackend)
    assert environments.DEV_SERVERS in environments.KERNEL_BACKENDS


# --- the backend ------------------------------------------------------------------------------------------


def test_up_runs_the_servers_through_the_group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                               capfd: pytest.CaptureFixture[str]) -> None:
    _product(tmp_path, monkeypatch)
    assert devservers.DevServersBackend().deploy(_dev(), LOCAL) == 5
    assert "[web] served" in capfd.readouterr().out


@pytest.mark.parametrize("selector, tag", [("latest", "latest"), ("1.4.0", "1.4.0")])
def test_a_published_version_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                        selector: str, tag: str) -> None:
    _product(tmp_path, monkeypatch)
    version = deployment.Version(selector=selector, tag=tag, builds=False)
    with pytest.raises(TaskRefused, match=rf"^environment 'dev': the dev servers run the source tree.*'{selector}'.*`local`"):
        devservers.DevServersBackend().deploy(_dev(), version)


def test_a_malformed_servers_block_is_refused_naming_server_and_key(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    _product(tmp_path, monkeypatch, _MANIFEST.replace('argv: [PYTHON, "-c", "print(\'served\'); raise '
                                                      'SystemExit(5)"]', "argv: [x]\n          port: eighty"))
    with pytest.raises(TaskRefused, match=r"environment 'dev': web: `port`"):
        devservers.DevServersBackend().deploy(_dev(), LOCAL)


def test_the_container_route_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _product(tmp_path, monkeypatch)
    monkeypatch.setenv("DELIVERY_ROUTE", "inside")
    with pytest.raises(TaskRefused, match=r"container.*DELIVERY_ROUTE=venv"):
        devservers.DevServersBackend().deploy(_dev(), LOCAL)


def test_down_says_nothing_stays_deployed_rc_0(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                               capfd: pytest.CaptureFixture[str]) -> None:
    _product(tmp_path, monkeypatch)
    assert devservers.DevServersBackend().destroy(_dev()) == 0
    assert "nothing stays deployed" in capfd.readouterr().out


def test_status_says_nothing_stays_deployed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _product(tmp_path, monkeypatch)
    assert "nothing stays deployed" in devservers.DevServersBackend().status(_dev())


def test_deploy_dev_servers_accepts_a_dev_servers_environment(tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    # `_refuse_unless_local` also accepts the new backend: the servers it runs serve the local tree too.
    from types import SimpleNamespace
    _product(tmp_path, monkeypatch)
    monkeypatch.setenv(context.ENVIRONMENT_ENV, "dev")
    ctx = SimpleNamespace(command_path="democtl deploy dev")
    assert devservers.dev_servers(ctx, None) == 5  # the environment's own `web`


def test_deploy_dev_servers_still_refuses_portainer_naming_the_dev_servers_one(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    _product(tmp_path, monkeypatch)
    monkeypatch.setenv(context.ENVIRONMENT_ENV, "prod")
    ctx = SimpleNamespace(command_path="democtl deploy dev")
    with pytest.raises(TaskRefused, match=r"'prod' has backend 'portainer'.*`democtl dev deploy dev`"):
        devservers.dev_servers(ctx, ["web"])


# --- `venv:` on a server ----------------------------------------------------------------------------------


def test_venv_is_parsed_as_path_and_requirements() -> None:
    (server,) = devservers.parse_servers(
        {"web": {"argv": ["python", "wsgi.py"], "venv": {"path": "env", "requirements": "requirements.txt"}}},
        "deploy dev")
    assert server.venv == devservers.Venv(path="env", requirements="requirements.txt")


@pytest.mark.parametrize("raw", ["env", {"path": "env"}, {"requirements": "r.txt"},
                                 {"path": "/abs", "requirements": "r.txt"},
                                 {"path": "env", "requirements": "../r.txt"},
                                 {"path": "env", "requirements": "r.txt", "python": "3.12"}])
def test_a_malformed_venv_names_server_and_key(raw: object) -> None:
    with pytest.raises(ValueError, match=r"^deploy dev: web: `venv` must be "):
        devservers.parse_servers({"web": {"argv": ["python"], "venv": raw}}, "deploy dev")


_VENV_MANIFEST = """\
product: democtl
words: 2
cd:
  default: dev
  environments:
    dev:
      backend: dev-servers
      servers:
        web:
          argv: [python, "-c", "import sys; print('runs-in', sys.prefix); raise SystemExit(5)"]
          venv: { path: env, requirements: requirements.txt }
"""


def _venv_product(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, requirements: str = "# none\n") -> Path:
    _product(tmp_path, monkeypatch, _VENV_MANIFEST)
    (tmp_path / "requirements.txt").write_text(requirements)
    return tmp_path / "env"


def test_a_venv_is_built_installed_and_the_server_runs_in_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                             capfd: pytest.CaptureFixture[str]) -> None:
    venv = _venv_product(tmp_path, monkeypatch)
    assert devservers.DevServersBackend().deploy(_dev(), LOCAL) == 5
    out = capfd.readouterr().out
    assert f"[web] runs-in {venv}" in out
    assert (venv / devservers.VENV_STAMP).is_file()
    assert "installing" in out


def test_an_unchanged_requirements_file_is_not_installed_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                               capfd: pytest.CaptureFixture[str]) -> None:
    _venv_product(tmp_path, monkeypatch)
    devservers.DevServersBackend().deploy(_dev(), LOCAL)
    capfd.readouterr()
    installs: list[list[str]] = []
    real = devservers.stream
    monkeypatch.setattr(devservers, "stream", lambda argv, **kw: installs.append(argv) or real(argv, **kw))
    assert devservers.DevServersBackend().deploy(_dev(), LOCAL) == 5
    assert installs == []
    assert "requirements unchanged" in capfd.readouterr().out


def test_a_requirements_change_installs_before_the_next_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capfd: pytest.CaptureFixture[str]) -> None:
    _venv_product(tmp_path, monkeypatch)
    devservers.DevServersBackend().deploy(_dev(), LOCAL)
    (tmp_path / "requirements.txt").write_text("# none, but edited\n")
    capfd.readouterr()
    assert devservers.DevServersBackend().deploy(_dev(), LOCAL) == 5
    assert "installing" in capfd.readouterr().out


def test_a_failed_install_is_the_rc_with_pips_lines_and_nothing_starts(tmp_path: Path,
                                                                       monkeypatch: pytest.MonkeyPatch,
                                                                       capfd: pytest.CaptureFixture[str]) -> None:
    venv = _venv_product(tmp_path, monkeypatch, "./nonexistent\n")
    assert devservers.DevServersBackend().deploy(_dev(), LOCAL) == 1
    captured = capfd.readouterr()
    both = captured.out + captured.err
    assert "Invalid requirement" in both  # pip's own line
    assert "runs-in" not in both  # never a start against a stale venv
    assert not (venv / devservers.VENV_STAMP).exists()
    # and the next run tries again rather than taking the half-built venv for a finished one
    (tmp_path / "requirements.txt").write_text("# fixed\n")
    assert devservers.DevServersBackend().deploy(_dev(), LOCAL) == 5


def test_a_moved_venv_is_rebuilt_and_reinstalled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                 capfd: pytest.CaptureFixture[str]) -> None:
    first = tmp_path / "first"
    first.mkdir()
    _venv_product(first, monkeypatch)
    devservers.DevServersBackend().deploy(_dev(), LOCAL)
    moved = tmp_path / "moved"
    shutil.move(str(first), str(moved))
    _product(moved, monkeypatch, _VENV_MANIFEST)
    capfd.readouterr()
    assert devservers.DevServersBackend().deploy(_dev(), LOCAL) == 5
    out = capfd.readouterr().out
    assert f"[web] runs-in {moved / 'env'}" in out
    assert "installing" in out


def test_a_missing_requirements_file_is_refused_naming_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    venv = _venv_product(tmp_path, monkeypatch)
    os.remove(tmp_path / "requirements.txt")
    with pytest.raises(TaskRefused, match=r"web: `venv` requirements .*requirements.txt does not exist"):
        devservers.DevServersBackend().deploy(_dev(), LOCAL)
    assert not venv.exists()


@pytest.mark.parametrize("path", [".", "src"])
def test_a_venv_path_that_is_not_a_venv_is_refused_and_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                  path: str) -> None:
    # `pyvenv.ensure_venv` rebuilds a directory that is not a healthy venv by deleting it first: pointed at
    # the server's cwd (`path: .`) or a source directory, that deleted the product's tree (measured on the
    # PR before this test: `path: .` left only the new venv in the server's cwd).
    _venv_product(tmp_path, monkeypatch)
    _product(tmp_path, monkeypatch, _VENV_MANIFEST.replace("path: env", f"path: {path}"))
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("keep me\n")
    with pytest.raises(TaskRefused, match=rf"web: `venv` path {re.escape(path)} is .* not a venv"):
        devservers.DevServersBackend().deploy(_dev(), LOCAL)
    assert (tmp_path / "src" / "app.py").read_text() == "keep me\n"
    assert (tmp_path / "requirements.txt").is_file()


# --- one server form (si#881, decision F6): the command selects, the environment declares ------------------


def _command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, manifest: str = _MANIFEST):
    from types import SimpleNamespace
    _product(tmp_path, monkeypatch, manifest)
    return SimpleNamespace(command_path="democtl deploy dev")


def test_the_retired_with_servers_mapping_is_refused_naming_the_new_form(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _command(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused) as refused:
        devservers.dev_servers(ctx, {"backend": {"argv": ["uv"]}, "frontend": {"argv": ["npm"]}})
    message = str(refused.value)
    assert message.startswith("democtl deploy dev: `with: servers:` declares servers (backend, frontend)")
    assert "cd: environments: <env>: servers:" in message
    assert "`with: { servers: [backend, frontend] }`" in message


def test_the_selected_servers_run_and_the_others_do_not(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                        capfd: pytest.CaptureFixture[str]) -> None:
    two = _MANIFEST.replace("    prod: { backend: portainer }\n", """        other:
          argv: [PYTHON, "-c", "print('other ran'); raise SystemExit(9)"]
    prod: { backend: portainer }
""")
    ctx = _command(tmp_path, monkeypatch, two)
    assert devservers.dev_servers(ctx, ["other"]) == 9
    out = capfd.readouterr().out
    assert "[other] other ran" in out and "served" not in out


def test_a_selected_name_the_environment_does_not_declare_is_refused(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _command(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused, match=r"selects frontend, which environment 'dev' does not declare; it "
                                          r"declares web"):
        devservers.dev_servers(ctx, ["web", "frontend"])


@pytest.mark.parametrize("selected", [[], "web", [""], [3]])
def test_a_selection_that_is_not_a_list_of_names_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                            selected: object) -> None:
    ctx = _command(tmp_path, monkeypatch)
    with pytest.raises(TaskRefused, match=r"`with: servers:` must be a non-empty list of server names"):
        devservers.dev_servers(ctx, selected)  # type: ignore[arg-type]
