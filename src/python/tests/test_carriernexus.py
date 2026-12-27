"""The network's package server (si#1393): what is written to it, what a person has to do, and what a machine hears.

The server is `nexusfake.FakeNexus`; `test_carriernexus_e2e.py` asks the real one. AAA throughout.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
import yaml

import simplon
from nexusfake import FakeNexus
from simplon.adapters import carriernexus, nexusapi, nexusclient, portainer
from simplon.adapters.nexusapi import V1, Answer
from simplon.manifest import context
from simplon.model import carrierspec
from simplon.tasks import carrier, deploy

NEXUS = carrierspec.Nexus(8081, 30, "PACKAGES")
BROUGHT = ["maven-releases", "maven-snapshots", "maven-central", "maven-public", "nuget-hosted", "nuget-group",
           "nuget.org-proxy"]
TARGET = portainer.PortainerTarget("https://packages.lan:9443", "t", 1, carriernexus.STACK)


# --- the set-up -----------------------------------------------------------------------------------------


def test_the_first_set_up_replaces_what_nexus_brings_and_creates_the_rest() -> None:
    # arrange
    server = FakeNexus(BROUGHT)

    # act
    done = carriernexus.configure(server, NEXUS)

    # assert
    assert not nexusapi.failures(done.items)
    assert set(server.repositories) == {one.name for one in carrierspec.NEXUS_REPOSITORIES}
    assert done.waiting == ["licence", "telemetry"]
    assert server.realms == ["NexusAuthenticatingRealm", "DockerToken"]


def test_the_second_set_up_writes_nothing() -> None:
    # arrange
    server = FakeNexus(BROUGHT)
    carriernexus.configure(server, NEXUS)
    server.writes.clear()

    # act
    done = carriernexus.configure(server, NEXUS)

    # assert
    assert server.writes == []
    assert {item.outcome for item in done.items} == {"as declared"}


def test_a_repository_added_by_hand_is_named_and_stays() -> None:
    # arrange
    server = FakeNexus(BROUGHT)
    carriernexus.configure(server, NEXUS)
    server.repositories["by-hand"] = "npm"

    # act
    done = carriernexus.configure(server, NEXUS)

    # assert
    assert done.notes == ["not declared and left alone: by-hand"]
    assert "by-hand" in server.repositories


def test_everybody_may_read_the_declared_repositories_and_nothing_more() -> None:
    # arrange
    server = FakeNexus()

    # act
    carriernexus.configure(server, NEXUS)

    # assert
    role = server.things[f"{V1}/security/roles/{carriernexus.ROLE}"]
    assert server.user["roles"] == [carriernexus.ROLE] and server.anonymous["enabled"] is True
    assert role["privileges"] == sorted(
        f"nx-repository-view-{ {'maven': 'maven2'}.get(one.format, one.format)}-{one.name}-{act}"
        for one in NEXUS.repositories for act in ("browse", "read"))
    assert not any("*" in privilege for privilege in role["privileges"])


def test_anonymous_reading_stays_off_when_the_role_could_not_be_given() -> None:
    # arrange: as shipped, that user reads every repository
    server = FakeNexus()
    real = server._answer
    server._answer = lambda method, path, said: Answer(403, "no") if method == "PUT" and "/users/" in path \
        else real(method, path, said)

    # act
    done = carriernexus.configure(server, NEXUS)

    # assert
    assert [item.what for item in nexusapi.failures(done.items)] == ["the anonymous user's role"]
    assert server.anonymous["enabled"] is False


def test_a_repository_that_could_not_be_created_stops_what_needs_it_and_is_named() -> None:
    # arrange
    server = FakeNexus()
    real = server._thing
    server._thing = lambda method, path, said: Answer(400, "Proxy URL blocked") \
        if method == "POST" and said.get("name") == "npm" else real(method, path, said)

    # act
    done = carriernexus.configure(server, NEXUS)

    # assert
    assert [item.line() for item in nexusapi.failures(done.items)] == [
        "repository npm: failed (HTTP 400 Proxy URL blocked)"]
    assert server.tasks == [] and server.anonymous["enabled"] is False


def test_no_upstream_carries_a_login_and_one_set_by_hand_is_taken_out() -> None:
    """Everybody in the network reads what the server copies, so it copies only what an upstream gives everybody."""
    # arrange
    server = FakeNexus()
    carriernexus.configure(server, NEXUS)
    path = f"{V1}/repositories/docker/proxy/docker-hub"
    server.things[path]["httpClient"]["authentication"] = {"type": "username", "username": "me", "password": "x"}

    # act
    done = carriernexus.configure(server, NEXUS)

    # assert
    assert [item.line() for item in done.items if item.wrote] == ["repository docker-hub: changed"]
    assert all(thing["httpClient"]["authentication"] is None for where, thing in server.things.items()
               if "/repositories/" in where)


# --- the password of the database ---------------------------------------------------------------------------


@pytest.fixture
def portal(monkeypatch):
    """What Portainer and Docker hold: the stack, its values, the volumes; and what was deployed."""
    held: dict = {"stack": None, "volumes": [], "deployed": []}

    def deploy_(target, document, values):
        held["deployed"].append((document, values))
        held["stack"] = {"Id": 1, "Env": [{"name": name, "value": value} for name, value in values.items()]}
        held["volumes"] = [f"{carriernexus.STACK}-database"]
        return "stack created"

    monkeypatch.setattr(portainer, "find_stack", lambda target: held["stack"])
    monkeypatch.setattr(portainer, "_settled", lambda *_, **__: None)
    monkeypatch.setattr(portainer, "deploy", deploy_)
    monkeypatch.setattr(portainer, "_docker_json", lambda target, method, path, body=None: {
        "Volumes": [{"Name": name} for name in held["volumes"]]} if path.startswith("/volumes?") else None)
    monkeypatch.setattr(portainer, "run_inside", lambda *_: (0, ""))
    monkeypatch.setattr(carriernexus, "_container",
                        lambda target, service: ("c1", "running", carriernexus.IMAGE) if held["stack"] else None)
    monkeypatch.setattr(portainer, "stack_text", lambda target: "another document")
    return held


def test_the_database_gets_a_password_of_its_own_and_keeps_it(portal, capsys) -> None:
    # act
    carriernexus.bring_up(TARGET, NEXUS)
    carriernexus.bring_up(TARGET, NEXUS)

    # assert: handed over as a value of the stack, in no document and in no output
    first, second = (values[carriernexus.DATABASE_PASSWORD] for _, values in portal["deployed"])
    assert first == second and len(first) >= 32
    assert all(first not in document for document, _ in portal["deployed"])
    assert first not in "".join(capsys.readouterr())


def test_two_servers_do_not_share_a_password(portal) -> None:
    # arrange
    carriernexus.bring_up(TARGET, NEXUS)
    portal.update(stack=None, volumes=[])

    # act
    carriernexus.bring_up(TARGET, NEXUS)

    # assert
    assert portal["deployed"][0][1] != portal["deployed"][1][1]


@pytest.mark.parametrize("stack", [None, {"Id": 1, "Env": []}])
def test_a_lost_password_is_said_and_never_replaced(portal, stack) -> None:
    # arrange
    portal.update(stack=stack, volumes=[f"{carriernexus.STACK}-database"])

    # act / assert
    with pytest.raises(carriernexus.NexusError, match="password of Nexus' database is lost"):
        carriernexus.bring_up(TARGET, NEXUS)
    assert portal["deployed"] == []


def test_the_database_trusts_nobody_and_nexus_is_no_superuser() -> None:
    # act
    document = yaml.safe_load(carriernexus.compose(NEXUS))
    database, server = (document["services"][name]["environment"] for name in ("database", "server"))

    # assert
    assert "trust" not in carriernexus.compose(NEXUS)
    assert "scram-sha-256" in database["POSTGRES_INITDB_ARGS"] and "ports" not in document["services"]["database"]
    assert "POSTGRES_USER" not in database, "that account would be the superuser"
    assert server["NEXUS_DATASTORE_NEXUS_PASSWORD"] == f"${{{carriernexus.DATABASE_PASSWORD}:?}}"
    assert "ALTER ROLE postgres PASSWORD NULL" in document["configs"]["role"]["content"]


# --- what only a person does --------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [nexusapi.LICENCE, nexusapi.TELEMETRY, nexusapi.LICENCE + "/", nexusapi.LICENCE + "?a=b"])
@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_no_request_answers_the_licence_or_the_telemetry_notice(path: str, method: str) -> None:
    # arrange
    server = FakeNexus()

    # act / assert
    with pytest.raises(nexusapi.NexusError, match="answered by a person"):
        nexusapi.asked(server, method, path, {"accepted": True})
    assert server.writes == []


def test_every_request_goes_through_the_one_place_that_refuses() -> None:
    """The kernel's source, read: the two addresses stand in `nexusapi` alone and are only read there, and an `Ask` is
    called by `asked` alone."""
    # arrange
    root, addresses, reads, calls = Path(simplon.__file__).parent, [], [], []

    # act
    for file in sorted(root.rglob("*.py")):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(word in ast.unparse(node.value) for word in (
                    "system/eula", "telemetry-ack")):
                addresses.append((file.name, ast.unparse(node.targets[0])))
            if isinstance(node, ast.Call) and any(isinstance(arg, (ast.Name, ast.Attribute)) and ast.unparse(arg).split(
                    ".")[-1] in ("LICENCE", "TELEMETRY") for arg in node.args):
                reads.append((ast.unparse(node.func).split(".")[-1], [ast.unparse(arg) for arg in node.args][1:2]))
        if file.name in ("nexusapi.py", "carriernexus.py", "nexusproxy.py"):
            calls += [(file.name, function.name) for function in ast.walk(tree) if isinstance(function, ast.FunctionDef)
                      for node in ast.walk(function) if isinstance(node, ast.Call) and ast.unparse(node.func) == "ask"]

    # assert
    assert addresses == [("nexusapi.py", "LICENCE"), ("nexusapi.py", "TELEMETRY")]
    assert sorted(reads) == [("_read", ["LICENCE"]), ("_read", ["TELEMETRY"]), ("asked", ["'GET'"])]
    assert calls == [("nexusapi.py", "asked")]


def test_the_person_hears_what_is_open_and_how_to_sign_in_safely() -> None:
    # act
    said = carriernexus.please_agree(TARGET, NEXUS, ["telemetry"])

    # assert
    assert "usage data" in said and "the licence of Nexus" not in said
    assert "ssh -L 18081:127.0.0.1:8081 root@packages.lan" in said
    assert "PACKAGES_PASSWORD" in said


# --- the command ------------------------------------------------------------------------------------------------


@pytest.fixture
def estate(monkeypatch, tmp_path):
    """A repository that declares the server on a Portainer somebody else built."""
    document = {"carriers": {"packages": {"portainer": {"url_from": "PACKAGES"}, "nexus": {
        "port": 8081, "keep_days": 30, "password_from": "PACKAGES"}}},
        "cd": {"default": "network", "environments": {"network": {"backend": "local", "carrier": "packages"}}}}
    (tmp_path / "estate.yaml").write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("estate", tmp_path, tmp_path / "estate.yaml"))
    for name in ("URL", "TOKEN", "PASSWORD"):
        monkeypatch.setenv(f"PACKAGES_{name}", f"http://{name.lower()}")
    monkeypatch.delenv(nexusclient.VARIABLE, raising=False)
    monkeypatch.setattr(carriernexus, "bring_up", lambda target, nexus: "stack created")
    return document


def _set_up(monkeypatch, waiting: "list[str]") -> None:
    monkeypatch.setattr(carriernexus, "set_up", lambda *_: carriernexus.Outcome(
        [nexusapi.Item("repository npm", "as declared")], waiting))


def test_deploy_carrier_is_red_until_a_person_has_agreed(estate, monkeypatch, capsys) -> None:
    # arrange
    _set_up(monkeypatch, ["licence", "telemetry"])
    monkeypatch.setattr(carriernexus, "proven", lambda target: pytest.fail("nothing is loaded before that"))

    # act
    rc = carrier.up("network")

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1
    assert "it waits for a person" in said and "nothing was changed" in said


@pytest.mark.parametrize(("serves", "expected"), [(nexusclient.Serves.YES, 0), (nexusclient.Serves.NOT_THIS, 1)])
def test_deploy_carrier_is_green_when_every_repository_gave_a_file(estate, monkeypatch, serves, expected) -> None:
    # arrange
    _set_up(monkeypatch, [])
    monkeypatch.setattr(carriernexus, "proven", lambda target: [
        ("npm", nexusclient.Verdict(nexusclient.Serves.YES, "")), ("pypi", nexusclient.Verdict(serves, "why"))])

    # act / assert
    assert carrier.up("network") == expected


def test_deploy_carrier_asks_for_the_password_before_anything_is_made(estate, monkeypatch, capsys) -> None:
    # arrange
    monkeypatch.delenv("PACKAGES_PASSWORD")
    monkeypatch.setattr(carriernexus, "bring_up", lambda *_: pytest.fail("the password was not asked for first"))

    # act / assert
    with pytest.raises(SystemExit):
        carrier.up("network")
    assert "PACKAGES_PASSWORD is not set" in "".join(capsys.readouterr())


def test_the_launcher_hands_the_status_what_it_reads(estate) -> None:
    # act / assert
    assert deploy.variables_read(estate, "support:nexus") == ("PACKAGES_URL", "PACKAGES_TOKEN", "PACKAGES_PASSWORD")


# --- another version ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("image", "dumped"), [
    ("sonatype/nexus3:3.98.6@sha256:00", True),
    (carriernexus.IMAGE.partition("@")[0] + "@sha256:00", False),
])
def test_a_newer_version_is_preceded_by_a_dump(monkeypatch, image: str, dumped: bool) -> None:
    # arrange
    seen: list[str] = []
    monkeypatch.setattr(carriernexus, "dump", lambda target, server: seen.append(server))

    # act
    carriernexus._before_another_version(TARGET, "c1", image)

    # assert
    assert seen == (["c1"] if dumped else [])


@pytest.mark.parametrize(("image", "said"), [("sonatype/nexus3:3.100.0", "Nexus cannot go back"),
                                             ("sonatype/nexus3:latest", "cannot be read from its image")])
def test_a_version_the_kernel_cannot_follow_is_refused_before_anything_changes(monkeypatch, image: str, said: str) -> None:
    # arrange
    monkeypatch.setattr(carriernexus, "dump", lambda *_: pytest.fail("nothing may be stopped"))

    # act / assert
    with pytest.raises(carriernexus.NexusError, match=said):
        carriernexus._before_another_version(TARGET, "c1", image)


def test_a_failed_dump_starts_the_server_again(monkeypatch) -> None:
    # arrange
    class Closed:
        def close(self) -> None: ...

    calls: list[str] = []
    monkeypatch.setattr(portainer, "_docker", lambda target, method, path, body=None: calls.append(path) or Closed())
    monkeypatch.setattr(carriernexus, "_running", lambda target, service: "db")
    monkeypatch.setattr(carriernexus, "_container", lambda target, service: ("c1", "exited", ""))
    monkeypatch.setattr(portainer, "run_inside", lambda *_: (1, "no space left on device"))

    # act / assert
    with pytest.raises(carriernexus.NexusError, match="was not changed: no space left"):
        carriernexus.dump(TARGET, "c1")
    assert calls == [f"/containers/c1/stop?t={carriernexus.STOP_S}", "/containers/c1/start"]


def test_the_stack_is_pinned_by_digest_and_the_database_stays_inside() -> None:
    # act
    services = yaml.safe_load(carriernexus.compose(NEXUS))["services"]

    # assert
    assert all("@sha256:" in one["image"] for one in services.values())
    assert services["server"]["ports"] == ["8081:8081"] and "ports" not in services["database"]


# --- how full it is ---------------------------------------------------------------------------------------------------


def test_a_number_the_server_does_not_give_is_not_known_and_never_nothing() -> None:
    # arrange
    server = FakeNexus()

    # act
    usage = nexusapi.usage(server)

    # assert
    assert usage == nexusapi.Usage(None, None)
    assert all("not known" in line for line in usage.lines())


def test_the_newest_day_counts_and_of_it_the_largest_number() -> None:
    # arrange: 3.99.2 lists a day more than once
    server = FakeNexus()
    server.usage = {"requests": [{"date": "2026-12-26", "value": 900}, {"date": "2026-12-27", "value": 5},
                                 {"date": "2026-12-27", "value": 100_000}, {"date": "2026-12-27", "value": 7}]}

    # act
    usage = nexusapi.usage(server)

    # assert
    assert (usage.requests, usage.day, usage.over) == (100_000, "2026-12-27", True)


# --- what a machine hears ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("code", "body", "serves"), [
    (200, "", nexusclient.Serves.YES),
    (None, "timed out", nexusclient.Serves.NO_ANSWER),
    (403, "You must accept the End User License Agreement (EULA) through", nexusclient.Serves.NO_LICENCE),
    (403, "Forbidden", nexusclient.Serves.NOT_THIS),
    (401, "", nexusclient.Serves.NOT_THIS),
    (404, "", nexusclient.Serves.NOT_THIS),
])
def test_only_a_file_that_came_counts_as_serving(code, body, serves) -> None:
    # act / assert
    assert nexusclient.check("http://n:8081", "npm", lambda url: (code, body)).serves is serves


def test_nobody_at_the_address_is_no_answer_and_no_exception() -> None:
    # act / assert: port 9 of this machine, and something that is no address
    assert nexusclient.check("http://127.0.0.1:9", "npm").serves is nexusclient.Serves.NO_ANSWER
    assert nexusclient.check("nexus", "npm").serves is nexusclient.Serves.NO_ANSWER


def test_every_repository_of_the_kernel_has_a_file_to_ask_for() -> None:
    # act / assert
    assert set(nexusclient.PROBES) == {one.name for one in carrierspec.NEXUS_REPOSITORIES}


def _product(monkeypatch, tmp_path, url: str) -> None:
    (tmp_path / "p.yaml").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setenv(nexusclient.VARIABLE, url)


def test_the_status_of_a_machine_without_an_address_says_so_and_is_red(monkeypatch, tmp_path, capsys) -> None:
    # arrange
    _product(monkeypatch, tmp_path, "")

    # act
    rc = carriernexus.dispatch("status")

    # assert
    assert rc == 1
    assert "DELIVERY_NEXUS_URL is not set on this machine" in "".join(capsys.readouterr())


def test_the_status_of_a_machine_with_an_address_asks_every_repository(monkeypatch, tmp_path, capsys) -> None:
    # arrange
    _product(monkeypatch, tmp_path, "http://n:8081/")
    monkeypatch.setattr(nexusclient, "check", lambda url, name: nexusclient.judged(200 if name != "npm" else 404, ""))

    # act
    rc = carriernexus.dispatch("status")

    # assert
    said = capsys.readouterr().out
    assert rc == 1
    assert "http://n:8081 is plain HTTP" in said and "needs HTTPS or hashes" in said
    assert "npm at http://n:8081: answers and does not serve the file (HTTP 404)" in said
    assert said.count("serves files") == len(nexusclient.PROBES) - 1


def test_the_status_refuses_an_address_with_a_login_and_does_not_show_it(monkeypatch, tmp_path, capsys) -> None:
    # arrange
    _product(monkeypatch, tmp_path, "https://me:hunter2@n:8081")

    # act
    rc = carriernexus.dispatch("status")

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1 and nexusclient.VARIABLE in said and "hunter2" not in said


def test_a_member_only_an_own_service_has_is_refused(monkeypatch, tmp_path, capsys) -> None:
    # arrange
    _product(monkeypatch, tmp_path, "")

    # act / assert
    with pytest.raises(SystemExit):
        carriernexus.dispatch("up")
    assert "declares no `nexus:` section" in "".join(capsys.readouterr())
