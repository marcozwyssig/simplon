"""Operating a deployed Portainer stack: stop, start, its version, a one-off in a service (si#922).

WHAT THE STUBS BELOW CONFIRM IS WHAT WAS MEASURED, AND ONLY THAT. Every Portainer answer here was taken off a
real portainer-ce 2.45.0 on 2026-12-08 (stop removes the containers and answers 400 the second time, start
answers 409 the second time, the compose project is the stack's name). The behaviour against the real thing
is `test_portainer_ops_e2e.py`; these pin the decisions a stub can decide: what the one-off container is
built from, and which outcome each answer becomes.

No network: `_request` is replaced, and the one-off's Docker calls are only reached in the e2e.

AAA throughout.
"""
from __future__ import annotations

import io

from types import SimpleNamespace

import pytest

from simplon.adapters import instancerecord, portainer
from simplon.kernel import secrets
from simplon.manifest import context
from simplon.tasks import deploy

from conftest import Recorder

TARGET = portainer.PortainerTarget("https://portainer.local", "t", 3, "app-prod")


def _stack(status: int, **extra: object) -> dict:
    return {"Name": "app-prod", "EndpointId": 3, "Id": 7, "Status": status,
            "Env": [{"name": "SIMPLON_VERSION", "value": "1.4.0"}], **extra}


class Stacks(Recorder):
    """A Portainer whose stack takes the status a stop or start leaves it in, as the real one did."""

    def __init__(self, stack: dict) -> None:
        super().__init__({"/stacks": [stack]})
        self.stack = stack

    def __call__(self, target, method: str, path: str, body: dict | None = None, **_named: object) -> object:
        answer = super().__call__(target, method, path, body)
        if method == "POST" and path.startswith("/stacks/7/stop"):
            self.stack["Status"] = portainer.STATUS_INACTIVE
        if method == "POST" and path.startswith("/stacks/7/start"):
            self.stack["Status"] = portainer.STATUS_UP
        return answer


def _posts(recorder: Recorder) -> list[str]:
    return [path for method, path, _ in recorder.calls if method == "POST"]


# --- stop and start ---------------------------------------------------------------------------------

def test_stopping_a_running_stack_stops_it_and_says_what_is_kept(monkeypatch) -> None:
    # arrange
    recorder = Stacks(_stack(portainer.STATUS_UP))
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    said = portainer.stop(TARGET)

    # assert
    assert _posts(recorder) == ["/stacks/7/stop?endpointId=3"]
    assert "stopped" in said and "volumes are kept" in said


def test_stopping_a_stopped_stack_changes_nothing_and_says_so(monkeypatch) -> None:
    """"Already stopped" is neither "stopped" nor a failure: Portainer would answer 400 to a second stop."""
    # arrange
    recorder = Stacks(_stack(portainer.STATUS_INACTIVE))
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    said = portainer.stop(TARGET)

    # assert
    assert _posts(recorder) == []
    assert "already stopped" in said and "nothing was changed" in said


def test_a_stop_portainer_accepted_and_did_not_do_is_not_reported_as_done(monkeypatch) -> None:
    # arrange: a Portainer that answers 200 and leaves the stack up
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": [_stack(portainer.STATUS_UP)]}))

    # act / assert
    with pytest.raises(portainer.PortainerError, match="rather than stopped"):
        portainer.stop(TARGET)


def test_starting_a_stopped_stack_starts_it(monkeypatch) -> None:
    # arrange
    recorder = Stacks(_stack(portainer.STATUS_INACTIVE))
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    said = portainer.start(TARGET)

    # assert
    assert _posts(recorder) == ["/stacks/7/start?endpointId=3"]
    assert said == "stack app-prod started"


def test_starting_a_running_stack_changes_nothing_and_says_so(monkeypatch) -> None:
    # arrange
    recorder = Stacks(_stack(portainer.STATUS_UP))
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    said = portainer.start(TARGET)

    # assert
    assert _posts(recorder) == [] and "already running" in said


@pytest.mark.parametrize("operate", [portainer.stop, portainer.start])
def test_an_absent_stack_is_refused_and_not_nothing_to_do(monkeypatch, operate) -> None:
    # arrange
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": [{"Name": "other", "EndpointId": 3}]}))

    # act / assert
    with pytest.raises(portainer.PortainerError, match="no stack named 'app-prod'.*other"):
        operate(TARGET)


# --- the running version ----------------------------------------------------------------------------

def test_the_running_version_is_the_stacks_own_simplon_version() -> None:
    # arrange
    stack = _stack(portainer.STATUS_UP, Env=[{"name": "HTTP_PORT", "value": "80"},
                                             {"name": portainer.VERSION_VAR, "value": "1.4.0"}])

    # act / assert
    assert portainer.running_version(stack, "app-prod") == "1.4.0"


@pytest.mark.parametrize("stack, fragment", [
    (_stack(portainer.STATUS_DEPLOYING, Env=[{"name": "SIMPLON_VERSION", "value": "1.4.0"}]), "being deployed"),
    (_stack(portainer.STATUS_FAILED, Env=[{"name": "SIMPLON_VERSION", "value": "1.4.0"}],
            DeploymentStatus=[{"Message": "pull access denied"}]), "pull access denied"),
    (_stack(portainer.STATUS_UP, Env=[{"name": "HTTP_PORT", "value": "80"}]), "carries no SIMPLON_VERSION"),
])
def test_a_version_that_is_not_the_running_one_is_refused_and_never_guessed(stack, fragment) -> None:
    # act / assert
    with pytest.raises(portainer.PortainerError, match=fragment):
        portainer.running_version(stack, "app-prod")


# --- the one-off container, built from the deployed document ----------------------------------------

DOCUMENT = """
name: ignored-by-portainer
services:
  backend:
    image: ghcr.io/acme/app-backend:${SIMPLON_VERSION}
    user: "1000:1000"
    environment:
      DB_PATH: /data/app.db
      TOKEN: ${TOKEN:-}
      FROM_SHELL:
    volumes:
      - ${DATA_DIR:?DATA_DIR missing}:/data
      - ${TIMESHEETS}:/timesheets:ro
      - cache:/cache
      - named:/named
      - /anonymous
      - { type: tmpfs, target: /tmp }
  proxy:
    image: caddy:2-alpine
volumes:
  cache: {}
  named: { name: shared-named }
"""
VALUES = {"SIMPLON_VERSION": "1.4.0", "TOKEN": "s3", "DATA_DIR": "/srv/app/prod/data",
          "TIMESHEETS": "/srv/app/prod/ts"}


def test_the_one_off_takes_the_services_image_at_the_stacks_version_and_its_env_and_mounts() -> None:
    # act
    body = portainer.one_off_container(DOCUMENT, VALUES, "backend", "app-prod")

    # assert
    assert body["Image"] == "ghcr.io/acme/app-backend:1.4.0"
    assert body["Env"] == ["DB_PATH=/data/app.db", "TOKEN=s3"]
    assert body["User"] == "1000:1000"
    assert body["HostConfig"]["Mounts"] == [
        {"Type": "bind", "Source": "/srv/app/prod/data", "Target": "/data", "ReadOnly": False},
        {"Type": "bind", "Source": "/srv/app/prod/ts", "Target": "/timesheets", "ReadOnly": True},
        {"Type": "volume", "Source": "app-prod_cache", "Target": "/cache", "ReadOnly": False},
        {"Type": "volume", "Source": "shared-named", "Target": "/named", "ReadOnly": False},
        {"Type": "tmpfs", "Target": "/tmp"}]
    assert body["Labels"] == {portainer.ONEOFF_LABEL: "app-prod/backend"}


def test_a_value_the_stack_does_not_carry_where_the_document_demands_one_is_refused() -> None:
    # arrange
    values = {k: v for k, v in VALUES.items() if k != "DATA_DIR"}

    # act / assert
    with pytest.raises(portainer.PortainerError, match="no value for DATA_DIR: DATA_DIR missing"):
        portainer.one_off_container(DOCUMENT, values, "backend", "app-prod")


def test_a_service_the_document_does_not_declare_is_refused_naming_the_ones_it_does() -> None:
    with pytest.raises(portainer.PortainerError, match="no service 'backnd'.*backend, proxy"):
        portainer.one_off_container(DOCUMENT, VALUES, "backnd", "app-prod")


@pytest.mark.parametrize("line, fragment", [
    ("    env_file: [prod.env]", "`env_file:`"),
    ("    secrets: [token]", "`secrets:`"),
    ("    volumes: [./Caddyfile:/etc/caddy/Caddyfile:ro]", "relative to Portainer's own checkout"),
    ("    volumes: [{ type: npipe, source: x, target: y }]", "`npipe` mount"),
])
def test_what_lives_beside_the_document_is_refused_rather_than_left_out(line, fragment) -> None:
    """A one-off without it would run with less than the service has, and could not say so."""
    # arrange
    document = f"services:\n  proxy:\n    image: caddy:2-alpine\n{line}\n"

    # act / assert
    with pytest.raises(portainer.PortainerError, match=fragment):
        portainer.one_off_container(document, {}, "proxy", "app-prod")


def test_an_interpolation_form_it_does_not_read_is_refused_rather_than_half_read() -> None:
    document = "services:\n  s:\n    image: a:${V:+set}\n"

    with pytest.raises(portainer.PortainerError, match="does not read"):
        portainer.one_off_container(document, {"V": "1"}, "s", "app-prod")


def test_running_services_excludes_compose_run_one_offs_and_asks_by_project(monkeypatch) -> None:
    # arrange
    import urllib.parse

    asked: list[str] = []

    def answer(_target, method, path, body=None):
        asked.append(path)
        return [{"Labels": {"com.docker.compose.service": "backend"}},
                {"Labels": {"com.docker.compose.service": "backend-run", "com.docker.compose.oneoff": "True"}},
                {"Labels": {}}]
    monkeypatch.setattr(portainer, "_docker_json", answer)

    # act
    running = portainer.running_services(TARGET)

    # assert
    assert running == {"backend"}
    assert "com.docker.compose.project=app-prod" in urllib.parse.unquote(asked[0])


def test_running_services_that_could_not_be_listed_raises_and_is_not_none_running(monkeypatch) -> None:
    monkeypatch.setattr(portainer, "_docker_json", lambda *_a, **_k: {"message": "?"})

    with pytest.raises(portainer.PortainerError, match="cannot be told"):
        portainer.running_services(TARGET)


def test_a_docker_log_stream_is_demultiplexed() -> None:
    raw = b"\x01\x00\x00\x00\x00\x00\x00\x03out" + b"\x02\x00\x00\x00\x00\x00\x00\x04err\n"

    assert portainer._demuxed(raw) == "outerr\n"


# --- the task bodies --------------------------------------------------------------------------------

class _Ctx:
    command_path = "acme prod deploy restore"


def test_an_environment_on_another_backend_is_refused_by_name(monkeypatch) -> None:
    # arrange
    from simplon.manifest import environments

    env = environments.Environment(name="dev", backend="local", description="")
    monkeypatch.setattr(deploy, "_environment", lambda: env)

    # act / assert
    with pytest.raises(context.TaskRefused, match="'dev' has backend 'local'.*`portainer` backend's"):
        deploy.stop(_Ctx())  # type: ignore[arg-type]


@pytest.mark.parametrize("kwargs, fragment", [
    ({"argv": ["true"]}, "no `service:`"),
    ({"service": "backend", "argv": "python -m app.backup"}, "must be a list of words"),
    ({"service": "backend", "argv": ["true"], "stopped": [1]}, "list of service names"),
])
def test_a_run_bound_wrongly_is_refused_before_portainer_is_asked(kwargs, fragment) -> None:
    with pytest.raises(context.TaskRefused, match=fragment):
        deploy.run_once(_Ctx(), **kwargs)  # type: ignore[arg-type]


def _portainer_env(monkeypatch, recorder) -> None:
    from simplon.manifest import environments

    env = environments.Environment(name="prod", backend=portainer.BACKEND, description="", stack="app-prod")
    monkeypatch.setattr(deploy, "_portainer_target", lambda where: (env, TARGET))
    monkeypatch.setattr(portainer, "_request", recorder)
    monkeypatch.setattr(instancerecord, "current_estate", lambda environment: "")
    monkeypatch.setattr(context, "current", lambda: SimpleNamespace(name="app"))


def test_a_stopped_precondition_naming_no_service_of_the_stack_is_refused(monkeypatch) -> None:
    """A typo would make the precondition hold vacuously: nothing of that name ever runs."""
    # arrange
    _portainer_env(monkeypatch, Recorder({"/stacks/7/file": {"StackFileContent": DOCUMENT},
                                          "/stacks": [_stack(portainer.STATUS_UP)]}))

    # act / assert
    with pytest.raises(context.TaskRefused, match="names backnd, which stack app-prod does not declare"):
        deploy.run_once(_Ctx(), service="backend", argv=["true"], stopped=["backnd"])  # type: ignore[arg-type]


def test_a_run_beside_a_service_that_must_be_stopped_is_refused_with_the_way_to_stop_it(monkeypatch) -> None:
    # arrange
    _portainer_env(monkeypatch, Recorder({"/stacks/7/file": {"StackFileContent": DOCUMENT},
                                          "/stacks": [_stack(portainer.STATUS_UP)]}))
    monkeypatch.setattr(portainer, "running_services", lambda _t: {"backend", "proxy"})
    monkeypatch.setattr(deploy.environments, "bound_command", lambda task, env: {
        "deploy:stop": "./acme.sh prod deploy stop", "deploy:start": "./acme.sh prod deploy start"}[task])
    started: list = []
    monkeypatch.setattr(portainer, "run_once", lambda *a, **k: started.append(a) or 0)

    # act / assert
    with pytest.raises(context.TaskRefused) as refused:
        deploy.run_once(_Ctx(), service="backend", argv=["true"], stopped=["backend"])  # type: ignore[arg-type]
    assert "backend of 'prod' is running" in str(refused.value)
    assert "`./acme.sh prod deploy stop`" in str(refused.value)
    assert "`./acme.sh prod deploy start` afterwards" in str(refused.value)
    assert started == []


def test_with_no_stop_command_bound_the_hint_names_the_coordinate_and_portainer(monkeypatch) -> None:
    # arrange
    from simplon.manifest import environments

    monkeypatch.setattr(deploy.environments, "bound_command", lambda task, env: "")
    env = environments.Environment(name="prod", backend=portainer.BACKEND, description="", stack="app-prod")

    # act
    hint = deploy._stop_hint(env)

    # assert
    assert "`deploy:stop`" in hint and "Stacks -> app-prod -> Stop" in hint and "removes the stack" in hint


def test_the_callers_tail_is_appended_to_the_bound_argv_and_the_rc_is_the_commands(monkeypatch) -> None:
    # arrange
    _portainer_env(monkeypatch, Recorder({"/stacks": [_stack(portainer.STATUS_INACTIVE)]}))
    seen: list = []
    monkeypatch.setattr(portainer, "run_once", lambda target, service, argv, **k: seen.append((service, argv, k)) or 3)

    # act
    rc = deploy.run_once(_Ctx(), service="backend", argv=["python", "-m", "app.backup", "restore"],  # type: ignore[arg-type]
                         cwd="/backups", extra=["snap.db"])

    # assert
    assert rc == 3
    assert seen == [("backend", ["python", "-m", "app.backup", "restore", "snap.db"],
                     {"cwd": "/backups", "timeout": portainer.RUN_TIMEOUT_S})]


def test_a_log_masks_the_value_the_container_runs_with_and_not_only_the_stacks(monkeypatch):
    """si#684: after a failed deployment the stack holds the new value and the container prints the old one."""
    # arrange
    target = portainer.PortainerTarget("https://portainer.local", "t", 1, "app")
    monkeypatch.setattr(portainer, "find_stack", lambda _: {
        "Status": 1, "Env": [{"name": "DB_PASSWORD", "value": "canary-new"}]})
    monkeypatch.setattr(portainer, "_docker_json", lambda _t, _m, path, *_: (
        [{"Id": "c1", "Names": ["/app-db-1"], "State": "running"}] if path.startswith("/containers/json")
        else {"Config": {"Tty": True, "Env": ["DB_PASSWORD=canary-old"]}}))
    monkeypatch.setattr(portainer, "_docker", lambda *_a, **_k: io.BytesIO(b"canary-old canary-new\n"))

    # act
    found = portainer.stack_instance(target, ("DB_PASSWORD",))
    text = found.read(found.containers[0])

    # assert
    try:
        assert "canary" in text and "canary" not in secrets.redact(text)
    finally:
        secrets.reset()


def test_a_failed_deployment_is_reported_as_unsettled_and_without_a_record(monkeypatch):
    # arrange
    target = portainer.PortainerTarget("https://portainer.local", "t", 1, "app")
    monkeypatch.setattr(portainer, "find_stack", lambda _: {"Status": portainer.STATUS_FAILED, "Env": []})
    monkeypatch.setattr(portainer, "_docker_json", lambda *_: [{"Id": "c1", "Names": ["/app-db-1"], "State": "running"}])

    # act
    found = portainer.stack_instance(target)

    # assert
    assert (found.record, found.settled, len(found.containers)) == (None, False, 1) and "failed" in found.note


# --- si#1469: what a rollout asks and what it runs first -----------------------------------------------------------

@pytest.mark.parametrize("stacks, said", [([], "none"), ([_stack(portainer.STATUS_UP)], "1.4.0"),
                                          ([_stack(portainer.STATUS_INACTIVE)], "1.4.0")], ids=["none", "runs", "stopped"])
def test_whether_a_version_runs_is_answered_where_nothing_does(monkeypatch, capsys, stacks, said) -> None:
    # arrange
    _portainer_env(monkeypatch, Recorder({"/stacks": stacks}))

    # act
    rc = deploy.version(_Ctx(), or_none=True)  # type: ignore[arg-type]

    # assert
    assert rc == 0 and capsys.readouterr().out.splitlines()[-1] == said


def _silent(*_args, **_named) -> object:
    raise portainer.PortainerError("Portainer did not answer")


@pytest.mark.parametrize("answers", [_silent, Recorder({"/stacks": {"message": "not a list"}}),
                                     Recorder({"/stacks": [_stack(portainer.STATUS_FAILED)]})],
                         ids=["silent", "no-list", "failed-deployment"])
def test_a_question_that_failed_is_never_the_answer_that_nothing_runs(monkeypatch, capsys, answers) -> None:
    # arrange
    _portainer_env(monkeypatch, answers)

    # act / assert
    with pytest.raises(context.TaskRefused):
        deploy.version(_Ctx(), or_none=True)  # type: ignore[arg-type]
    assert "none" not in capsys.readouterr().out.splitlines()


def test_without_the_flag_no_stack_is_still_refused(monkeypatch) -> None:
    # arrange
    _portainer_env(monkeypatch, Recorder({"/stacks": []}))

    # act / assert
    with pytest.raises(context.TaskRefused, match="there is no stack named 'app-prod'"):
        deploy.version(_Ctx())  # type: ignore[arg-type]


@pytest.mark.parametrize("answers", [_silent, Recorder({"/stacks": []}), Recorder({"/stacks": [_stack(portainer.STATUS_FAILED)]})],
                         ids=["silent", "no-stack", "failed-deployment"])
def test_a_one_off_that_never_started_is_refused_and_not_zero(monkeypatch, answers) -> None:
    # arrange
    _portainer_env(monkeypatch, answers)

    # act / assert
    with pytest.raises(context.TaskRefused):
        deploy.run_once(_Ctx(), service="backend", argv=["backup"])  # type: ignore[arg-type]
