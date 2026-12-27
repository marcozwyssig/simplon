"""The package server on a real Portainer with the REAL Nexus image (si#1393), up to its licence.

NOBODY AGREES TO ANYTHING HERE, so no test loads a file through the server: Nexus refuses every file until a person has
accepted its licence. What is checked is everything before that, and that the kernel says so instead of "reachable".

LIMITS, recorded where the next reader finds them: loading each format, a second load with the internet cut off, the
clean-up of real packages, the limits of the edition and a server in an unprivileged LXC are not measured here. They are the
list a person goes through on the real server.

One start of the server for the whole file, with 4 GB at most together with its database. Skipped without Docker, and on
a machine without the memory. The steps share the server and run in file order.

AAA throughout.
"""
from __future__ import annotations

import json
import re
import socket
import subprocess
import uuid
from contextlib import closing

import pytest

from conftest import docker_is_usable
from portainerlab import docker as _docker
from portainerlab import running_portainer
from simplon.adapters import carriernexus, nexusapi, nexusclient, portainer
from simplon.manifest import context
from simplon.model import carrierspec
from simplon.tasks import carrier

PASSWORD = "simplon-e2e-nexus-password"


def _available_mb() -> int:
    with open("/proc/meminfo", encoding="utf-8") as said:
        return int(re.search(r"MemAvailable:\s+(\d+)", said.read()).group(1)) // 1024


pytestmark = [pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Portainer on"),
              pytest.mark.skipif(docker_is_usable() and _available_mb() < 5000, reason="Nexus needs 4 GB, and this machine "
                                                                                       "has not that much left")]


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    mark = uuid.uuid4().hex[:6]
    stack, root = f"si1393nexus{mark}", tmp_path_factory.mktemp("estate")
    with closing(socket.socket()) as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    for image in (carriernexus.IMAGE, carriernexus.DATABASE_IMAGE):
        _docker("pull", "-q", image, timeout=900)
    with pytest.MonkeyPatch.context() as patched, running_portainer(f"si1393-e2e-{mark}", [stack]) as (
            url, token, endpoint):
        document = {"carriers": {"packages": {
            "portainer": {"url_from": "PACKAGES", "endpoint": endpoint},
            "nexus": {"port": port, "keep_days": 30, "password_from": "PACKAGES", "repositories": [
                {"name": "files-example", "format": "raw", "upstream": "https://example.org/"}]}}},
            "cd": {"default": "network", "environments": {"network": {"backend": "local", "carrier": "packages"}}}}
        (root / "estate.yaml").write_text(json.dumps(document), encoding="utf-8")
        patched.setattr(context, "_current", context.ProductContext("estate", root, root / "estate.yaml"))
        patched.setattr(carriernexus, "STACK", stack)
        patched.setattr(carriernexus, "SERVER_MEMORY", "3400m")
        for name, value in (("PACKAGES_URL", url), ("PACKAGES_TOKEN", token), ("PACKAGES_PASSWORD", PASSWORD)):
            patched.setenv(name, value)
        yield (portainer.PortainerTarget(url=url, token=token, endpoint_id=endpoint, stack_name=stack),
               carrierspec.declared(document)["packages"].nexus, f"http://127.0.0.1:{port}")


def _ask(lab) -> nexusapi.Ask:
    target, _, _ = lab
    return carriernexus.administrator(target, carriernexus._running(target), PASSWORD)


def _containers(lab) -> str:
    return _docker("ps", "--no-trunc", "--filter", f"label=com.docker.compose.project={lab[0].stack_name}",
                   "--format", "{{.ID}} {{.Names}}")


def _writes_of(monkeypatch) -> list[str]:
    seen: list[str] = []
    real = nexusapi.asked

    def watched(ask, method, path, *more):
        if method != "GET":
            seen.append(f"{method} {path}")
        return real(ask, method, path, *more)

    monkeypatch.setattr(nexusapi, "asked", watched)
    return seen


def test_a_first_run_that_fails_can_be_repeated(lab) -> None:
    # arrange: somebody else holds the port, which Docker says after the database was made
    target, nexus, _ = lab
    with closing(socket.socket()) as holder:
        holder.bind(("0.0.0.0", nexus.port))
        holder.listen()

        # act
        with pytest.raises(portainer.PortainerError) as refused:
            carriernexus.bring_up(target, nexus)
    given = carriernexus._database_password(target)

    # assert: the password of the database that is there now is still known
    assert "port" in str(refused.value)
    assert given == portainer.stack_env(portainer.find_stack(target))[carriernexus.DATABASE_PASSWORD]


def test_the_first_run_sets_everything_up_and_ends_waiting_for_a_person(lab, capfd) -> None:
    # act
    rc = carrier.up("network")

    # assert
    said = "".join(capfd.readouterr())
    assert rc == 1
    assert "it waits for a person, and simplon does not agree in anybody's name" in said, said
    assert "the licence of Nexus" in said and "usage data" in said
    assert "failed" not in said and PASSWORD not in said
    assert nexusapi.waits_for(_ask(lab)) == ["licence", "telemetry"]


def test_a_second_run_changes_nothing(lab, monkeypatch, capfd) -> None:
    # arrange
    before, writes = _containers(lab), _writes_of(monkeypatch)

    # act
    rc = carrier.up("network")

    # assert: red as before, because nobody agreed
    said = "".join(capfd.readouterr())
    assert rc == 1
    assert "nothing was changed" in said, said
    assert writes == []
    assert _containers(lab) == before


def test_exactly_what_somebody_changed_is_repaired(lab, monkeypatch) -> None:
    # arrange
    target, nexus, _ = lab
    ask = _ask(lab)
    path = f"{nexusapi.V1}/repositories/npm/proxy/npm"
    there = nexusapi._found(ask, path)
    there["proxy"]["remoteUrl"] = "https://example.org/"
    assert nexusapi.asked(ask, "PUT", path, there).code == 204
    writes = _writes_of(monkeypatch)

    # act
    done = carriernexus.set_up(target, nexus, PASSWORD)

    # assert
    assert [item.line() for item in done.items if item.wrote] == ["repository npm: changed"]
    assert writes == [f"PUT {path}"]


def test_other_days_change_the_tasks_and_nothing_else(lab) -> None:
    # arrange
    target, nexus, _ = lab

    # act
    done = carriernexus.set_up(target, nexus._replace(keep_days=60), PASSWORD)
    back = carriernexus.set_up(target, nexus, PASSWORD)

    # assert
    for run in (done, back):
        assert [item.what for item in run.items if item.wrote] == [f"task `unused {one.name}`"
                                                                   for one in nexus.repositories]


def test_a_login_somebody_gives_an_upstream_is_taken_out(lab) -> None:
    # arrange: Nexus itself takes it and gives everybody what that account may read
    target, nexus, _ = lab
    ask = _ask(lab)
    path = f"{nexusapi.V1}/repositories/docker/proxy/docker-hub"
    there = nexusapi._found(ask, path)
    there["httpClient"]["authentication"] = {"type": "username", "username": "somebody", "password": "x"}
    assert nexusapi.asked(ask, "PUT", path, there).code == 204

    # act
    done = carriernexus.set_up(target, nexus, PASSWORD)

    # assert
    assert [item.line() for item in done.items if item.wrote] == ["repository docker-hub: changed"]
    assert nexusapi._found(ask, path)["httpClient"]["authentication"] is None


def _sql(lab, account: str, password: str, database: str = "nexus") -> "subprocess.CompletedProcess[str]":
    """One question to the database from another container in the stack's own network."""
    return subprocess.run(
        ["docker", "run", "--rm", "--network", f"{lab[0].stack_name}_default", "-e", f"PGPASSWORD={password}",
         carriernexus.DATABASE_IMAGE, "psql", "-w", "-h", carriernexus.DATABASE, "-U", account, "-d", database, "-tAc",
         "select rolsuper or rolcreaterole or rolcreatedb from pg_roles where rolname = current_user"],
        capture_output=True, text=True, timeout=60)


def test_the_database_lets_nobody_in_without_its_password(lab) -> None:
    # arrange
    target, _, _ = lab
    given = portainer.stack_env(portainer.find_stack(target))[carriernexus.DATABASE_PASSWORD]

    # act
    without = _sql(lab, "nexus", "")
    guessed = _sql(lab, "nexus", "nexus")
    superuser = _sql(lab, "postgres", given, "postgres")
    nexus = _sql(lab, "nexus", given)

    # assert: and what Nexus signs in as may neither rule the server nor make others
    assert "no password supplied" in without.stderr and "authentication failed" in guessed.stderr
    assert "authentication failed" in superuser.stderr
    assert nexus.stdout.strip() == "f", nexus.stderr
    assert _docker("ps", "--filter", f"label=com.docker.compose.project={target.stack_name}",
                   "--filter", "label=com.docker.compose.service=database", "--format", "{{.Ports}}").strip() == "5432/tcp"


def test_without_a_login_the_administration_says_nothing(lab) -> None:
    # arrange
    _, _, url = lab
    closed = ["blobstores", "tasks", "security/users", "security/roles", "security/realms/active", "security/anonymous",
              "repositorySettings", "repositories/docker/proxy/docker-hub", "status/check", "usage-history?metric=requests"
              "&period=daily", "system/node", "support/supportzip"]

    # act
    answers = {path: nexusclient.fetched(f"{url}{nexusapi.V1}/{path}")[0] for path in closed}

    # assert
    assert not [path for path, code in answers.items() if code == 200], answers


def test_everybody_reads_a_declared_repository_and_no_other(lab) -> None:
    # arrange: a repository somebody adds by hand
    target, nexus, url = lab
    ask = _ask(lab)
    stranger = carrierspec.NexusRepository("by-hand", "npm", "https://registry.npmjs.org/")
    assert nexusapi.repository(ask, stranger, carriernexus.BLOB_STORE).outcome == "created"

    # act
    declared, _ = nexusclient.fetched(f"{url}/repository/npm/is-number", 60)
    undeclared, _ = nexusclient.fetched(f"{url}/repository/by-hand/is-number")
    again = carriernexus.set_up(target, nexus, PASSWORD)

    # assert
    assert (declared, undeclared) == (200, 401)
    assert again.notes == ["not declared and left alone: by-hand"]


def test_a_list_that_answers_is_not_taken_for_a_server_that_serves(lab) -> None:
    # arrange
    target, _, url = lab
    assert nexusclient.fetched(f"{url}/repository/pypi/simple/six/", 60)[0] == 200

    # act: from here, and from beside the server
    outside = {name: nexusclient.check(url, name).serves for name in nexusclient.PROBES}
    inside = {name: verdict.serves for name, verdict in carriernexus.proven(target)}

    # assert
    assert set(outside.values()) == {nexusclient.Serves.NO_LICENCE}, outside
    assert outside == inside


def test_the_status_says_what_is_missing_and_how_full_it_is(lab) -> None:
    # arrange
    target, nexus, _ = lab

    # act
    lines, well = carriernexus.status(target, nexus, PASSWORD)

    # assert
    said = "\n".join(lines)
    assert not well
    assert "licence: NOT accepted" in said and "telemetry notice: NOT acknowledged" in said
    assert re.search(r"^components: (not known|\d+ of 40000)", said, re.M), said
    assert re.search(r"^requests on \d{4}-\d\d-\d\d: \d+ of 100000", said, re.M), said
    assert re.search(r"^disk: \d+ % used", said, re.M), said
    assert "not checked, because no file of them is known: files-example" in said


def test_the_task_that_frees_the_disk_runs(lab) -> None:
    # arrange
    ask = _ask(lab)
    task = next(one for one in nexusapi._tasks(ask) if one["type"] == nexusapi.COMPACT_TASK)

    # act
    ran = nexusapi.asked(ask, "POST", f"{nexusapi.V1}/tasks/{task['id']}/run")

    # assert
    def ended() -> bool:
        now = nexusapi._found(ask, f"{nexusapi.V1}/tasks/{task['id']}")
        return now["currentState"] == "WAITING" and now["lastRunResult"] == "OK"

    assert ran.code == 204
    assert carriernexus._until(ended, 60)


def test_the_database_is_dumped_with_the_server_stopped_and_everything_is_there_afterwards(lab, monkeypatch) -> None:
    # arrange
    target, nexus, _ = lab

    # act
    carriernexus.dump(target, carriernexus._running(target))
    stopped = carriernexus._container(target, carriernexus.SERVER)
    size = portainer.run_inside(target, carriernexus._running(target, carriernexus.DATABASE),
                                ["sh", "-c", f"pg_restore -l {carriernexus.DUMP} | grep -c 'TABLE DATA'"])
    carriernexus.bring_up(target, nexus)
    done = carriernexus.set_up(target, nexus, PASSWORD)

    # assert
    assert stopped is not None and stopped[1] == "exited"
    assert size[0] == 0 and int(size[1]) > 50
    assert not [item.line() for item in done.items if item.wrote or item.failed]


def test_a_wrong_password_is_named_and_nothing_is_changed(lab) -> None:
    # arrange
    target, nexus, _ = lab

    # act / assert
    with pytest.raises(carriernexus.NexusError, match="is not the administrator's"):
        carriernexus.set_up(target, nexus, "another-password")


def test_a_lost_database_password_is_said_and_nothing_is_changed(lab) -> None:
    # arrange: the stack is gone from Portainer, its volumes stay
    target, nexus, _ = lab
    portainer.remove(target)

    # act / assert
    with pytest.raises(carriernexus.NexusError, match="password of Nexus' database is lost"):
        carriernexus.bring_up(target, nexus)
    assert portainer.find_stack(target) is None
