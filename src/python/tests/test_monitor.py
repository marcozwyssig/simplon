"""si#1015, si#684: `monitor:status` and `monitor:collect-logs` over what `instancerecord.find` answers. AAA."""
import gzip

import pytest

from simplon.adapters import instancerecord
from simplon.adapters.instancerecord import Container, Found, Record, Unreadable
from simplon.kernel import secrets
from simplon.manifest import context, environments
from simplon.tasks import deploy, monitor

_RECORD = Record("demo", "dev", "own", "1.4.0", "2026-12-26T10:00:00Z", estate="lab")
_WEB, _DB = Container("c1", "web", "running healthy"), Container("c2", "db", "exited")


class _Backend:
    name = "own"

    def __init__(self, found):
        self.found = found

    def status(self, env):
        return f"{env.name}: asked"

    def instance(self, env):
        if isinstance(self.found, Exception):
            raise self.found
        return self.found


@pytest.fixture
def running(tmp_path, monkeypatch):
    class _Context:
        name, root, work, manifest_path = "demo", tmp_path, tmp_path, tmp_path / "demo.yaml"

    monkeypatch.setattr(context, "current", lambda: _Context())
    env = environments.parse_data({"cd": {"environments": {"dev": {"backend": "own"}}, "default": "dev"}}
                                  ).environments["dev"]
    monkeypatch.setattr(deploy, "_environment", lambda: env)

    def answer(found):
        monkeypatch.setattr(deploy, "drivable_backends", lambda: {"own": _Backend(found)})
        return tmp_path / "build" / "logs"
    return answer


def _text(container):
    if container is _DB:
        raise Unreadable("no answer")
    return "a line\n"


def test_status_says_the_version_since_when_and_every_container(running, capsys):
    # arrange
    running(Found((_WEB, _DB), _RECORD))

    # act
    rc = monitor.status()

    # assert
    said = capsys.readouterr().out
    assert rc == 0 and "1.4.0 since 2026-12-26T10:00:00Z, own, estate lab" in said
    assert "web  running healthy" in said and "db  exited" in said


def test_status_names_an_instance_without_a_record(running, capsys):
    # arrange
    running(Found((_WEB,)))

    # act / assert
    assert monitor.status() == 0
    assert "running, not recorded" in capsys.readouterr().out


@pytest.mark.parametrize("task", [monitor.status, monitor.collect_logs])
def test_nothing_running_is_named_and_green(running, capfd, task):
    # arrange
    logs = running(Found((), note="looked here"))

    # act / assert
    assert task() == 0
    said = "".join(capfd.readouterr())
    assert "no containers" in said and "looked here" in said and not logs.exists()


@pytest.mark.parametrize("task", [monitor.status, monitor.collect_logs])
def test_not_being_able_to_ask_is_red(running, task):
    # arrange
    running(Unreadable("docker is away"))

    # act / assert
    assert task() == 1


def test_logs_are_written_and_an_unreadable_one_is_named(running, capfd):
    # arrange: a log of an earlier run lies there
    logs = running(Found((_WEB, _DB), _RECORD, log=_text))
    logs.mkdir(parents=True)
    (logs / "gone.log.gz").write_bytes(b"old")

    # act
    rc = monitor.collect_logs()

    # assert
    assert rc == 0 and "the log of db could not be read" in "".join(capfd.readouterr())
    assert [p.name for p in logs.iterdir()] == ["web.log.gz"]
    assert gzip.decompress((logs / "web.log.gz").read_bytes()) == b"a line\n"


def test_containers_with_not_one_readable_log_are_red(running):
    # arrange
    running(Found((_DB,), _RECORD, log=_text))

    # act / assert
    assert monitor.collect_logs() == 1


def test_down_takes_the_estate_off_the_record(running, monkeypatch, tmp_path):
    # arrange
    running(Found((_WEB,), _RECORD))
    (tmp_path / "lab.yaml").write_text("x: 1\n")
    document = {"cd": {"environments": {"dev": {"backend": "own"}}, "default": "dev",
                       "estates": {"paths": {"lab": "lab.yaml"}}}}
    monkeypatch.setattr(type(context.current()), "manifest_data", lambda self: document, raising=False)
    for name in (deploy.estates.ESTATE_ENV, deploy.estates.ESTATE_FILE_ENV):
        monkeypatch.setenv(name, "")
    env = deploy._environment()

    # act
    deploy._take_the_running_estate(env, deploy.drivable_backends()["own"])

    # assert
    assert deploy.estates.selected() == ("lab", tmp_path / "lab.yaml")


def test_down_goes_on_where_the_record_cannot_be_read(running, monkeypatch, capfd):
    # arrange
    running(Unreadable("docker is away"))
    document = {"cd": {"environments": {"dev": {"backend": "own"}}, "default": "dev",
                       "estates": {"paths": {"lab": "lab.yaml"}}}}
    monkeypatch.setattr(type(context.current()), "manifest_data", lambda self: document, raising=False)
    monkeypatch.setenv(deploy.estates.ESTATE_ENV, "")

    # act
    deploy._take_the_running_estate(deploy._environment(), deploy.drivable_backends()["own"])

    # assert
    assert "docker is away" in "".join(capfd.readouterr())


def test_a_run_that_finds_nothing_leaves_no_older_logs(running):
    # arrange
    logs = running(Found(()))
    logs.mkdir(parents=True)
    (logs / "web.log.gz").write_bytes(b"old")

    # act / assert
    assert monitor.collect_logs() == 0
    assert list(logs.iterdir()) == []


@pytest.mark.parametrize("task", [monitor.status, monitor.collect_logs])
def test_an_instance_only_the_record_could_find_is_a_warning(running, capfd, task):
    # arrange
    running(Found((), note="not seen", sure=False))

    # act / assert
    assert task() == 0
    assert "! dev: no containers with the record of this environment (not seen)" in "".join(capfd.readouterr())


@pytest.mark.parametrize("task", ["monitor:status", "monitor:collect-logs"])
def test_both_tasks_keep_what_a_teardown_reads_to_find_the_stack(task):
    """Without it the container route unsets the carrier's address and token before the body runs (si#810)."""
    # arrange
    data = {"cd": {"default": "prod", "environments": {"prod": {
                "backend": "portainer", "carrier": "haus", "stack": "app", "required": ["DB_PASSWORD"],
                "secret": ["DB_PASSWORD"], "repository": {"url": "github.com/a/b", "compose": "c.yml"}}}},
            "carriers": {"haus": {"portainer": {"url_from": "HAUS", "endpoint": 1}}}}

    # act / assert
    kept = deploy.variable_roles(data, task)
    assert {"HAUS_URL", "HAUS_TOKEN"} <= set(kept) and kept == deploy.variable_roles(data, "deploy:down")


def test_a_value_only_the_second_container_holds_is_masked_in_the_first_ones_log(running):
    # arrange: reading a log registers what its container holds
    def text(container):
        if container is _DB:
            secrets.register("DB_PASSWORD", "canary-old")
        return "canary-old\n"
    logs = running(Found((_WEB, _DB), _RECORD, log=text))

    # act / assert
    try:
        assert monitor.collect_logs() == 0
        written = [gzip.decompress(one.read_bytes()) for one in logs.iterdir()]
        assert len(written) == 2 and all(b"canary" not in one for one in written)
    finally:
        secrets.reset()


@pytest.mark.parametrize("settled", [True, False])
def test_logs_of_an_unsettled_deployment_warn_that_a_secret_may_show(running, monkeypatch, capfd, settled):
    # arrange
    running(Found((_WEB,), None, "the last deployment failed", _text, settled=settled))
    env = environments.parse_data({"cd": {"default": "dev", "environments": {"dev": {
        "backend": "own", "required": ["DB_PASSWORD"], "secret": ["DB_PASSWORD"]}}}}).environments["dev"]
    monkeypatch.setattr(deploy, "_environment", lambda: env)

    # act / assert
    assert monitor.collect_logs() == 0
    assert ("may stand in these logs in clear" in "".join(capfd.readouterr())) != settled
