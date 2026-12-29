"""si#1419: a product with two sites, each command a process of its own as the launcher starts it.

Two web servers stand in for the two sites' Portainers: they keep the stacks they are sent and answer nothing else, so
what a real Portainer does with a stack is not shown here (`test_portainer_compose.py` holds what was measured there).
A script stands in for `oras`, which says that every version is published. AAA throughout.
"""
import http.server
import json
import os
import threading
from pathlib import Path

import pytest
import yaml

import scaffolds

FIXTURES = Path(__file__).parent / "fixtures"
NAME = "depot"
VALUES = {"DEPOT_NAME": "depot.example.org", "DEPOT_DATA": "/srv/depot", "DEPOT_PASSWORD": "password-of-the-test"}


class Portainer(http.server.ThreadingHTTPServer):
    """The stacks of one site, kept as they were sent, and every request that changed one."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.stacks: list[dict] = []
        self.changes: list[tuple[str, str]] = []

    def held(self) -> dict[str, str]:
        stack, = self.stacks
        return {one["name"]: one["value"] for one in stack["Env"]}


class _Handler(http.server.BaseHTTPRequestHandler):
    server: Portainer

    def _answer(self) -> None:
        path = self.path.partition("?")[0]
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "null")
        if self.command != "GET":
            self.server.changes.append((self.command, path))
        if self.command == "POST" and path == "/api/stacks/create/standalone/string":
            self.server.stacks.append({"Id": 7, "Name": body["name"], "EndpointId": 1, "Status": 1, "Env": body["env"]})
        elif self.command == "PUT" and path == "/api/stacks/7":
            self.server.stacks[0]["Env"] = body["env"]
        elif self.command == "DELETE" and path == "/api/stacks/7":
            self.server.stacks.clear()
        elif not (self.command == "GET" and path == "/api/stacks"):
            self.send_response(404)
            self.end_headers()
            return
        said = json.dumps(self.server.stacks).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    do_GET = do_POST = do_PUT = do_DELETE = _answer

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def boxes():
    servers = {"NORTH": Portainer(), "SOUTH": Portainer()}
    for server in servers.values():
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield servers
    for server in servers.values():
        server.shutdown()
        server.server_close()


@pytest.fixture
def depot(tmp_path, boxes):
    """`depot(manifest)` writes one of the two fixtures as the product's manifest; `depot.run(line)` runs a command."""
    root, tools = tmp_path / "product", tmp_path / "tools"
    (root / "deploy").mkdir(parents=True)
    (root / "deploy/compose.yml").write_text('services: { app: { image: "registry.invalid/depot:${SIMPLON_VERSION:?}" } }\n')
    tools.mkdir()
    (tools / "oras").write_text("#!/bin/sh\necho '{}'\n")
    (tools / "oras").chmod(0o755)
    environ = {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "NO_COLOR": "1", "COLUMNS": "200", "SIMPLON_NO_TUI": "1",
               **VALUES, **{f"{prefix}_URL": f"http://127.0.0.1:{box.server_port}" for prefix, box in boxes.items()},
               **{f"{prefix}_TOKEN": "token-of-the-test" for prefix in boxes}}

    class Depot:
        def __call__(self, fixture: str) -> None:
            document = yaml.safe_load((FIXTURES / fixture).read_text(encoding="utf-8"))
            for spec in document["cd"]["environments"].values():
                spec.pop("directories", None)       # a helper container on the carrier looks at them, and there is none
            (root / f"{NAME}.yaml").write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")

        def run(self, line: str, **more: str):
            return scaffolds.run(root, NAME, line.split(), env={**environ, **more})

        path = root
    return Depot()


def _said(ran) -> str:
    assert "Traceback" not in ran.stdout + ran.stderr, ran.stderr
    return " ".join((ran.stdout + ran.stderr).split())


def test_a_stack_deployed_before_the_move_is_the_sites_after_it(depot, boxes):
    # arrange: the stack as the flat environment `prod-north` left it
    depot("sites-flat.yaml")
    before = depot.run("prod-north deploy up --version v1.4.0")
    assert before.returncode == 0, _said(before)
    recorded = boxes["NORTH"].held()
    assert recorded["SIMPLON_DEPLOYMENT_ENVIRONMENT"] == "prod-north" and boxes["NORTH"].changes == [
        ("POST", "/api/stacks/create/standalone/string")]

    # act
    depot("sites.yaml")
    version, again = depot.run("prod-north deploy version"), depot.run("prod-north deploy up --version v1.5.0")

    # assert: the same stack, updated and neither removed nor made anew
    assert version.returncode == 0 and "v1.4.0" in version.stdout, _said(version)
    assert again.returncode == 0, _said(again)
    assert boxes["NORTH"].changes[1:] == [("PUT", "/api/stacks/7")]
    now = boxes["NORTH"].held()
    assert now["SIMPLON_DEPLOYMENT_ENVIRONMENT"] == "prod-north" and now["SIMPLON_VERSION"] == "v1.5.0"
    assert boxes["SOUTH"].stacks == [] and boxes["SOUTH"].changes == []


def test_a_site_that_loses_a_protection_says_so_when_it_is_deployed(depot, boxes):
    # arrange
    depot("sites.yaml")
    manifest = depot.path / f"{NAME}.yaml"
    document = yaml.safe_load(manifest.read_text())
    document["cd"]["environments"]["prod"]["sites"]["south"]["secret"] = []
    manifest.write_text(yaml.safe_dump(document, sort_keys=False))
    # act
    north, south = (depot.run(f"prod-{site} deploy up --version v1.4.0") for site in ("north", "south"))
    # assert: once, on stderr, and it is deployed
    assert (north.returncode, south.returncode) == (0, 0), _said(north) + _said(south)
    assert south.stderr.count("prod-south states a key itself, and so it is no longer secret: DEPOT_PASSWORD") == 1
    assert "no longer secret" not in south.stdout and "no longer secret" not in north.stdout + north.stderr


def test_each_site_has_a_stack_of_one_name_on_its_own_carrier(depot, boxes):
    # arrange
    depot("sites.yaml")
    # act
    north, south = (depot.run(f"prod-{site} deploy up --version v1.4.0") for site in ("north", "south"))
    down = depot.run("prod-south deploy down")
    # assert
    assert (north.returncode, south.returncode, down.returncode) == (0, 0, 0), _said(north) + _said(south) + _said(down)
    assert boxes["NORTH"].stacks[0]["Name"] == "depot-prod" and boxes["NORTH"].held()["SIMPLON_DEPLOYMENT_ENVIRONMENT"] == "prod-north"
    assert boxes["SOUTH"].changes == [("POST", "/api/stacks/create/standalone/string"), ("DELETE", "/api/stacks/7")]


@pytest.mark.parametrize("line, more", [
    ("prod deploy up --version v1.4.0", {}), ("--no-tui prod deploy down", {}),
    ("deploy up --version v1.4.0", {"DELIVERY_ENVIRONMENT": "prod"}), ("deploy down", {"DEPOT_ENV": "prod"})])
def test_the_environment_alone_reaches_no_site(depot, boxes, line, more):
    # arrange
    depot("sites.yaml")
    # act
    ran = depot.run(line, **more)
    # assert
    assert ran.returncode == 1
    assert "'prod' has sites, and a command runs on one of them: prod-north, prod-south" in _said(ran)
    assert not boxes["NORTH"].changes and not boxes["SOUTH"].changes


def test_everything_that_lists_or_writes_environments_has_the_sites(depot):
    # arrange
    depot("sites.yaml")
    # act
    listed, helped, completed, written = (depot.run(line) for line in (
        "support environments", "help", "support completion", "support workflows"))
    # assert
    assert "prod-south portainer The one that waits. (site of prod, states itself: carrier box-south, deploys v1.3.0, "
    assert "(site of prod, states itself: carrier box-north)" in _said(listed)
    assert (helped.returncode, completed.returncode, written.returncode) == (0, 0, 0), _said(completed) + _said(written)
    assert "deploy" in helped.stdout
    completion = (depot.path / "deploy/completions/depot.bash").read_text()
    assert "'prod-north'|'prod-south'" in completion and "'prod'" not in completion
    jobs = yaml.safe_load((depot.path / ".github/workflows/rollout.yml").read_text())["jobs"]
    assert list(jobs) == ["deploy-prod-north", "deploy-prod-south"]
    assert jobs["deploy-prod-south"]["environment"] == "prod-south" and jobs["deploy-prod-south"]["needs"] == "deploy-prod-north"
    assert "--version v1.3.0" in json.dumps(jobs["deploy-prod-south"])


def test_the_move_changes_no_generated_file(depot):
    # arrange
    def files() -> dict[str, str]:
        ran = [depot.run(line) for line in ("support completion", "support workflows")]
        assert [one.returncode for one in ran] == [0, 0], _said(ran[0]) + _said(ran[1])
        return {str(path.relative_to(depot.path)): path.read_text() for folder in ("deploy/completions", ".github")
                for path in (depot.path / folder).rglob("*") if path.is_file()}
    depot("sites-flat.yaml")
    before = files()
    # act
    depot("sites.yaml")
    # assert
    assert len(before) >= 2 and files() == before
