"""The git route against a REAL Portainer and a repository it clones (si#1337).

A stack created from `main` and deployed again with another `ref:` ran `main` again while the kernel reported
the new one. What each call takes is Portainer's to say, so this asks it: the pinned portainer-ce, on this
machine's Docker, cloning over HTTP from a repository with two branches that `git http-backend` serves here.

LIMITS: one Portainer version. 2.27.0 and 2.33.0 were measured by hand on 2026-12-23 (both ignore a changed url
and compose file on an existing stack); `test_portainer_git.py` pins that as a stub. The server listens on the
default bridge's gateway, so a Docker whose bridge is not on this machine skips. AAA throughout.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import docker_is_usable
from portainerlab import docker, load, running_portainer
from simplon.adapters import portainer
from simplon.manifest.environments import Repository

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Portainer on")

READER = ("reader", "e2e-pat")
IDENTITY = {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
            for what, value in (("NAME", "e2e"), ("EMAIL", "e2e@example.invalid"))}


class _Git(BaseHTTPRequestHandler):
    """`git http-backend` over HTTP; `/private*` wants READER."""
    root = ""

    def _serve(self) -> None:
        path, _, query = self.path.partition("?")
        wanted = "Basic " + base64.b64encode(":".join(READER).encode()).decode()
        if path.startswith("/private") and self.headers.get("Authorization") != wanted:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="e2e"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        length = self.headers.get("Content-Length") or "0"
        answer = subprocess.run(["git", "http-backend"], input=self.rfile.read(int(length)), capture_output=True, env={
            **os.environ, "GIT_PROJECT_ROOT": self.root, "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": path,
            "QUERY_STRING": query, "REQUEST_METHOD": self.command, "CONTENT_LENGTH": length,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", "")}, timeout=60).stdout
        head, _, body = answer.partition(b"\r\n\r\n")
        headers = dict(line.split(": ", 1) for line in head.decode().splitlines())
        self.send_response(int(headers.pop("Status", "200").split()[0]))
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _serve

    def log_message(self, *args) -> None:
        pass


def _compose(mark: str) -> str:
    return (f'services:\n  app:\n    image: alpine:3.20\n    pull_policy: missing\n    command: [sleep, "100000"]\n'
            f'    environment: {{ MARK: "{mark}" }}\n')


BROKEN = "services:\n  app: [this is: not\n"
JOB = _compose("job") + '  job:\n    image: alpine:3.20\n    pull_policy: missing\n    command: [sleep, "100000"]\n'
VOLUMES = """services:
  app:
    image: alpine:3.20
    pull_policy: missing
    command: [sleep, "100000"]
    environment: { MARK: git }
    volumes: ["named:/named", /nameless]
volumes: { named: {} }
"""

#: Values that compose reads as something else, or could (si#1412), each in a variable of its own.
VALUES = {f"V{at}": value for at, value in enumerate((
    "a$b$$c", "$", "a$", "${x} $(y)", "a\\$b", "#a", "a#b", "a\t#b", "it's", 'say "hi"', "a b  c", "a\\b\\n", "\\", "C:\\new\\",
    "a=b: {c}", "`d` !e %s", "\u00e9\u2028", "a\rb", "x #y",
    "'x #y'", '"q"', "'a", '"', " a ", "-----BEGIN-----\nab+/=\\n $x\r\n#\n-----END-----\n", "\\\n\"\\\"$", "\n", "l1\nV0=l2"))}
READS = ('services:\n  app:\n    image: alpine:3.20\n    pull_policy: missing\n    command: [sleep, "100000"]\n    environment:\n'
         + "".join(f'      {name}: "${{{name}?}}"\n' for name in VALUES))


@pytest.fixture(scope="module")
def repositories(tmp_path_factory):
    """The base URL of three repositories - `app`, `moved`, `private` - each with branches `main` and `next` and the
    files `docker-compose.yml` and `other.yml`, every one marked with where it came from. On `broken` the first does not parse."""
    root = tmp_path_factory.mktemp("git")
    for name in ("app", "moved", "private"):
        work = root / f"{name}.git"
        work.mkdir()

        def git(*args: str) -> None:
            subprocess.run(["git", *args], cwd=work, check=True, capture_output=True, timeout=60,
                           env={**os.environ, **IDENTITY})
        git("init", "-q", "-b", "main")
        for branch in ("main", "next"):
            if branch != "main":
                git("checkout", "-q", "-b", branch)
            for file in ("docker-compose.yml", "other.yml"):
                (work / file).write_text(_compose(f"{name}/{branch}/{file}"))
            (work / "volumes.yml").write_text(VOLUMES)
            (work / "values.yml").write_text(READS)
            git("add", ".")
            git("commit", "-q", "-m", branch)
        git("checkout", "-q", "-b", "broken")
        (work / "docker-compose.yml").write_text(BROKEN)
        git("commit", "-q", "-a", "-m", "broken")
        git("checkout", "-q", "main")
    gateway = docker("network", "inspect", "bridge", "--format", "{{(index .IPAM.Config 0).Gateway}}").strip()
    handler = type("Served", (_Git,), {"root": str(root)})
    try:
        server = ThreadingHTTPServer((gateway, 0), handler)
    except OSError as error:
        pytest.skip(f"the Docker bridge's gateway {gateway} is not an address of this machine: {error}")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://{gateway}:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def lab(repositories):
    load("alpine:3.20")
    prefix = f"si1337e2e{uuid.uuid4().hex[:6]}"
    stacks = [f"{prefix}{which}" for which in ("ref", "moved", "private", "text", "job", "values")]
    with running_portainer(prefix, stacks) as (url, token, endpoint):
        yield {name[len(prefix):]: portainer.PortainerTarget(url=url, token=token, endpoint_id=endpoint, stack_name=name)
               for name in stacks}


def _mark(target: portainer.PortainerTarget) -> str:
    """What the running container was deployed from, asked of Docker and not of Portainer."""
    [running] = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={target.stack_name}").split()
    env = json.loads(docker("inspect", running, "--format", "{{json .Config.Env}}"))
    return next(entry.removeprefix("MARK=") for entry in env if entry.startswith("MARK="))


def test_a_changed_ref_is_what_an_existing_stack_runs_and_what_the_message_names(lab, repositories) -> None:
    # arrange
    target, app = lab["ref"], Repository(f"{repositories}/app.git")
    created = portainer.deploy_from_repository(target, app)
    assert _mark(target) == "app/main/docker-compose.yml" and "(refs/heads/main at " in created

    # act
    moved = portainer.deploy_from_repository(target, app._replace(ref="next"))

    # assert
    assert _mark(target) == "app/next/docker-compose.yml"
    assert "redeployed" in moved and "(refs/heads/next at " in moved


def test_a_ref_that_does_not_exist_is_refused_with_portainers_reason_and_nothing_is_touched(lab, repositories) -> None:
    # arrange
    target = lab["ref"]
    before = portainer._container_ids(target)

    # act / assert
    with pytest.raises(portainer.Refused, match="reference not found"):
        portainer.deploy_from_repository(target, Repository(f"{repositories}/app.git", ref="nowhere"))
    assert before and portainer._untouched(target, before)


def test_a_job_that_ends_and_a_restart_change_nothing_and_a_container_that_is_gone_does(lab) -> None:
    # arrange
    target = lab["job"]
    portainer.deploy(target, JOB, {})
    portainer._settled(target, portainer.find_stack(target), "sent")
    before = portainer._container_ids(target)

    # act
    docker("stop", "-t", "0", f"{target.stack_name}-job-1")
    docker("restart", "-t", "0", f"{target.stack_name}-app-1")

    # assert
    assert before and len(before) == 2 and portainer._untouched(target, before)
    docker("rm", f"{target.stack_name}-job-1")
    assert not portainer._untouched(target, before)


@pytest.mark.parametrize("way", ["repository", "repository again", "text"])
def test_a_value_arrives_as_it_was_given(lab, repositories, way) -> None:
    # arrange: the second and the third find the stack of the first
    target = lab["values"]

    # act
    if way == "text":
        portainer.deploy(target, READS, VALUES)
        portainer._settled(target, portainer.find_stack(target), "sent")
    else:
        portainer.deploy_from_repository(target, Repository(f"{repositories}/app.git", compose="values.yml"), env_vars=VALUES)

    # assert: in the container, in what the kernel reads back, and in a command beside it
    [running] = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={target.stack_name}").split()
    held = dict(entry.partition("=")[::2] for entry in json.loads(docker("inspect", running, "--format", "{{json .Config.Env}}")))
    assert {name: held[name] for name in VALUES} == VALUES
    assert portainer.stack_env(portainer.find_stack(target)) == VALUES
    once: list[str] = []
    portainer.run_once(target, "app", ["printenv", "V0"], write=once.append)
    assert "".join(once).strip() == VALUES["V0"]


@pytest.mark.parametrize("way", ["repository", "text"])
def test_a_file_that_does_not_parse_is_accepted_and_fails_with_the_same_containers(lab, repositories, way) -> None:
    """Portainer answers 200 to it, so the end is the status and not the answer."""
    # arrange
    target, ended = lab["ref"], []  # type: ignore[var-annotated]
    portainer.deploy_from_repository(target, Repository(f"{repositories}/app.git"))
    before = portainer._container_ids(target)

    # act
    with pytest.raises(portainer.PortainerError, match="could not bring it up.*failed to parse") as red:
        if way == "repository":
            portainer.deploy_from_repository(target, Repository(f"{repositories}/app.git", ref="broken"), ended=ended.append)
        else:
            portainer.deploy(target, BROKEN, {})
            portainer._settled(target, portainer.find_stack(target), "sent", ended=ended.append)

    # assert
    assert not isinstance(red.value, portainer.Refused) and ended == [portainer.STATUS_FAILED]
    assert before and portainer._container_ids(target) == before


def test_a_changed_url_and_compose_file_reach_an_existing_stack(lab, repositories) -> None:
    # arrange
    target = lab["moved"]
    portainer.deploy_from_repository(target, Repository(f"{repositories}/app.git"))

    # act
    message = portainer.deploy_from_repository(target, Repository(f"{repositories}/moved.git", "next", "other.yml"))

    # assert
    assert _mark(target) == "moved/next/other.yml"
    assert f"from {repositories}/moved (refs/heads/next at " in message and message.endswith("other.yml")


def test_moving_a_stack_to_a_private_repository_stores_no_credential(lab, repositories) -> None:
    """The credential goes with the deployment: the clone works, and afterwards Portainer holds none to clone with
    (it keeps only the one a stack is CREATED with)."""
    # arrange
    target = lab["private"]
    portainer.deploy_from_repository(target, Repository(f"{repositories}/app.git"))
    private = Repository(f"{repositories}/private.git", "next")

    # act
    portainer.deploy_from_repository(target, private, credential=READER)

    # assert
    assert _mark(target) == "private/next/docker-compose.yml"
    assert not portainer.find_stack(target)["GitConfig"].get("Authentication")
    with pytest.raises(portainer.PortainerError, match="authentication required"):
        portainer.deploy_from_repository(target, private)


def test_a_cloned_stack_takes_a_text_and_keeps_its_named_volume(lab, repositories) -> None:
    """si#1149: the way from `repository:` to `compose:` needs no `down`. The volume without a name is left behind, on the
    host and with its data, as every deployment through Portainer leaves it."""
    # arrange
    target = lab["text"]
    portainer.deploy_from_repository(target, Repository(f"{repositories}/app.git", compose="volumes.yml"))

    def running() -> tuple[str, dict[str, str]]:
        [container] = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={target.stack_name}").split()
        return container, {one["Destination"]: one["Name"] for one in json.loads(docker("inspect", container))[0]["Mounts"]}
    before, held = running()
    docker("exec", before, "sh", "-c", "echo kept > /named/data; echo kept > /nameless/data")

    # act
    portainer.deploy(target, VOLUMES.replace("MARK: git", "MARK: text"), {})
    stack = portainer._settled(target, portainer.find_stack(target), "sent")

    # assert
    after, now = running()
    try:
        assert not stack.get("GitConfig") and _mark(target) == "text"
        assert docker("exec", after, "cat", "/named/data") == "kept\n" and now["/named"] == held["/named"]
        assert now["/nameless"] != held["/nameless"]
        assert docker("run", "--rm", "-v", f"{held['/nameless']}:/old", "alpine:3.20", "cat", "/old/data") == "kept\n"
    finally:
        docker("rm", "-f", after)
        docker("volume", "rm", held["/nameless"], now["/nameless"])
