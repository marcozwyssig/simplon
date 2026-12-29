"""A product moves from a proxy of its own to the carrier's (si#1408): a front end, a back end and a login as containers in one stack,
deployed by the kernel's own backend to a real Portainer with a real Traefik.

Somebody without a login asks the name the whole time. What they get is the point: a green end says nothing about the minutes before.

LIMITS: plain HTTP (certificates are `test_carrierproxy_https_e2e`), high free ports, and the stack goes in by Portainer's string route,
because a clone needs a repository.

AAA throughout. The steps share one stack and run in file order.
"""
from __future__ import annotations

import http.client
import json
import threading
import time
import uuid
from contextlib import closing

import pytest
import yaml

from conftest import docker_is_usable
from freeport import free
from portainerlab import docker, load, running_portainer
from simplon.adapters import carrierproxy, portainer
from simplon.manifest import context, deployment, environments

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Portainer on")

HOST = "app.example.org"
PYTHON = "python:3.14-slim"
CADDY = "caddy:2-alpine"
#: One program for the three. A front end answers every path with its page, the login's own path too, as many do.
PRODUCT = """
import http.server, os, time
KIND = os.environ["KIND"]
time.sleep(float(os.environ.get("LATE", "0")))
class Answer(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        signed_in = "session=good" in (self.headers.get("Cookie") or "")
        status = 200 if KIND != "login" or signed_in else 401
        self.send_response(status)
        self.send_header("X-Auth-User", "somebody" if KIND == "login" and signed_in else "")
        self.end_headers()
        self.wfile.write(f"{KIND} for {self.headers.get('X-Auth-User') or 'nobody'}".encode())
    def log_message(self, *_): pass
http.server.ThreadingHTTPServer(("0.0.0.0", 80), Answer).serve_forever()
"""
CADDYFILE = """
:80 {
  forward_auth login:80 {
    uri /auth/check
    copy_headers X-Auth-User
  }
  handle /api/* {
    reverse_proxy back:80
  }
  handle {
    reverse_proxy front:80
  }
}
"""


def _stack(ports: "dict[str, str]", caddy: str = "") -> str:
    services: dict = {kind: {"image": PYTHON, "command": ["python", "-u", "/product.py"], "environment": {"KIND": kind},
                             "stop_grace_period": "1s", "configs": [{"source": "product", "target": "/product.py"}],
                             **({"ports": [f"{ports[kind]}:80"]} if kind in ports else {})} for kind in ("front", "back", "login")}
    configs = {"product": {"content": PRODUCT.replace("$", "$$")}}
    if caddy:
        services["caddy"] = {"image": CADDY, "ports": [f"{caddy}:80"],
                             "configs": [{"source": "caddyfile", "target": "/etc/caddy/Caddyfile"}]}
        configs["caddyfile"] = {"content": CADDYFILE}
    return yaml.safe_dump({"services": services, "configs": configs}, sort_keys=False)


def _ask(path: str = "/", cookie: str = "") -> "tuple[int, str]":
    with closing(http.client.HTTPConnection("127.0.0.1", carrierproxy.HTTP_PORT, timeout=20)) as line:
        line.request("GET", path, headers={"Host": HOST, **({"Cookie": cookie} if cookie else {})})
        answer = line.getresponse()
        return answer.status, answer.read().decode()


class Watched:
    """What somebody without a login gets from the name while the block runs."""

    def __enter__(self) -> "Watched":
        self.got: "set[tuple[int, str]]" = set()
        self._ended = threading.Event()
        self._thread = threading.Thread(target=self._watch)
        self._thread.start()
        return self

    def _watch(self) -> None:
        while not self._ended.is_set():
            for path in ("/", "/api/x"):
                try:
                    self.got.add(_ask(path))
                except OSError:
                    pass
            time.sleep(0.05)

    def __exit__(self, *_: object) -> None:
        self._ended.set()
        self._thread.join()


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    mark = uuid.uuid4().hex[:6]
    app, shared, root = f"si1408app{mark}", f"si1408shared{mark}", tmp_path_factory.mktemp("product")
    for image in (PYTHON, CADDY, carrierproxy.IMAGE):
        load(image)
    with pytest.MonkeyPatch.context() as patched, running_portainer(f"si1408-t-{mark}", [app, shared]) as (url, token, endpoint):
        patched.setattr(carrierproxy, "STACK", shared)
        for constant in ("HTTP_PORT", "HTTPS_PORT", "API_PORT"):
            patched.setattr(carrierproxy, constant, free())
        patched.setattr(context, "_current", context.ProductContext("p", root, root / "p.yaml"))
        patched.setattr(portainer, "check_registry_access", lambda *_: None)
        patched.setenv("HAUS_URL", url)
        patched.setenv("HAUS_TOKEN", token)
        carrierproxy.install(portainer.PortainerTarget(url=url, token=token, endpoint_id=endpoint, stack_name=shared))

        from_repository = portainer.deploy_from_repository

        def up(proxy: dict, compose: "str | None") -> int:
            document = {"words": 2, "carriers": {"haus": {"portainer": {"url_from": "HAUS", "endpoint": endpoint}, "proxy": {}}},
                        "cd": {"default": "prod", "environments": {"prod": {
                            "backend": "portainer", "carrier": "haus", "stack": app, "repository": {"url": "github.com/acme/app"},
                            "proxy": {"host": HOST, **proxy}}}}}
            (root / "p.yaml").write_text(json.dumps(document), encoding="utf-8")

            def brought_up(target, repository, credential, env_vars, sends, ended):
                said = portainer.deploy(target, compose, env_vars, pull=False, sends=sends)
                portainer._settled(target, portainer.find_stack(target), "created", timeout=180, ended=ended)
                return said
            patched.setattr(portainer, "deploy_from_repository", brought_up if compose is not None else from_repository)
            env = environments.parse_data(document).environments["prod"]
            return portainer.PortainerBackend().deploy(env, deployment.Version(selector="1", tag="1", builds=False))

        yield up, {kind: free() for kind in ("web", "back", "login")}
        patched.undo()


def _moved(ports: "dict[str, int]", **login: object) -> dict:
    return {"port": ports["web"], "paths": {"/api": ports["back"], "/auth": ports["login"]},
            "login": {"path": "/auth/check", "headers": ["X-Auth-User"], **login}}


def _local(ports: "dict[str, int]") -> "dict[str, str]":
    return {"front": f"127.0.0.1:{ports['web']}", "back": f"127.0.0.1:{ports['back']}", "login": f"127.0.0.1:{ports['login']}"}


def test_the_product_begins_behind_a_proxy_of_its_own(lab) -> None:
    # arrange
    up, ports = lab

    # act
    rc = up({"port": ports["web"]}, _stack({}, caddy=f"127.0.0.1:{ports['web']}"))

    # assert
    assert rc == 0 and carrierproxy._until(lambda: _ask()[0] == 401, 60)
    assert _ask("/api/x", "session=good") == (200, "back for somebody")


def test_a_move_that_ends_red_lets_nobody_in_and_says_so(lab, capfd) -> None:
    # arrange: the new stack has no proxy in front any more, and the back end is open past the carrier's
    up, ports = lab
    opened = {**_local(ports), "back": str(ports["back"])}

    # act
    with Watched() as somebody, pytest.raises(portainer.PortainerError, match="is open on"):
        up(_moved(ports), _stack(opened))

    # assert
    assert {403} <= {status for status, _ in somebody.got} <= {401, 403}, somebody.got
    assert (_ask()[0], _ask(cookie="session=good")[0]) == (403, 403)
    assert "what the name does now" in (said := "".join(capfd.readouterr())) and "SHUT, nobody passes" in said


def test_a_login_at_the_wrong_address_opens_nothing(lab) -> None:
    # arrange
    up, ports = lab

    # act: the front end says 200 to it
    with Watched() as somebody, pytest.raises(portainer.PortainerError, match="says yes to somebody who has not signed in"):
        up(_moved(ports, path="/login/check"), _stack(_local(ports)))

    # assert
    assert {status for status, _ in somebody.got} == {403}


def test_the_move_from_the_own_proxy_is_closed_from_its_first_moment_to_its_last(lab) -> None:
    # arrange: back to the beginning
    up, ports = lab
    assert up({"port": ports["web"]}, _stack({}, caddy=f"127.0.0.1:{ports['web']}")) == 0
    assert carrierproxy._until(lambda: _ask()[0] == 401, 60)

    # act
    with Watched() as somebody:
        rc = up(_moved(ports), _stack(_local(ports)))
        time.sleep(1)

    # assert
    assert rc == 0 and {403} <= {status for status, _ in somebody.got} <= {401, 403}, somebody.got
    assert _ask()[0] == 401 and _ask(cookie="session=good") == (200, "front for somebody")
    assert _ask("/api/x", "session=good") == (200, "back for somebody")


@pytest.mark.parametrize(("compose", "said"), [
    (None, "Portainer answered 4"), ("services:\n  front: [this is: not\n", "failed to parse")], ids=["refused", "does not parse"])
def test_a_deployment_that_changed_nothing_takes_no_working_product_away(lab, compose, said) -> None:
    # arrange: None asks Portainer to clone for a stack that has no repository, which it refuses
    up, ports = lab

    # act
    with Watched() as somebody, pytest.raises(portainer.PortainerError, match=said) as red:
        up(_moved(ports), compose)

    # assert
    assert isinstance(red.value, portainer.Refused) is (compose is None)
    assert {status for status, _ in somebody.got} == {401} and _ask(cookie="session=good") == (200, "front for somebody")


@pytest.mark.parametrize("login", ["refuses", "refuses after 4 s", "says yes"])
def test_a_red_deployment_with_the_same_login_leaves_the_name_open_only_when_the_login_refuses(lab, capfd, login) -> None:
    # arrange: the name is open, and the new version's back end is open past the proxy
    up, ports = lab
    opened = _stack({**_local(ports), "back": str(ports["back"])})
    if login == "refuses after 4 s":
        opened = opened.replace("KIND: login", "KIND: login\n      LATE: '4'")
    if login == "says yes":
        opened = opened.replace("KIND: login", "KIND: anybody")
    before = _ask()[0], _ask(cookie="session=good")[0]

    # act
    with Watched() as somebody, pytest.raises(portainer.PortainerError, match="is open on"):
        up(_moved(ports), opened)

    # assert
    said = "".join(capfd.readouterr())
    assert before == (401, 200) and "what the name does now" in said
    if login != "says yes":
        assert 200 not in {status for status, _ in somebody.got}
        assert (_ask()[0], _ask(cookie="session=good")[0]) == (401, 200)
    else:
        assert (_ask()[0], _ask(cookie="session=good")[0]) == (403, 403) and "says yes to somebody who has not signed in" in said


#: A login that answers at once, after 3 s, in pieces, with a line that never ends, or with one that goes on and on (1 MB a second).
ANSWERS = """
import socketserver, time
class Answer(socketserver.StreamRequestHandler):
    def handle(self):
        path = self.rfile.readline().split()[1].decode()
        time.sleep(3 * (path == "/late"))
        for piece in {"/pieces": (b"HT", b"TP/1.1 4", b"01 No\\r", b"\\n\\r\\n"), "/endless": (b"HTTP/1.1 4",), "/flood": ()}.get(path, (b"HTTP/1.1 401 No\\r\\n\\r\\n",)):
            self.wfile.write(piece)
            time.sleep(0.5 * (path == "/pieces") + 30 * (path == "/endless"))
        for _ in range(400 * (path == "/flood")):
            self.wfile.write(b"x" * 100_000)
            time.sleep(0.1)
class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address, request_queue_size = True, 64
Server(("0.0.0.0", 80), Answer).serve_forever()
""".replace("\\\\", "\\")


def test_a_question_to_a_login_gets_its_answer_and_leaves_nothing_behind() -> None:
    # arrange: the shell of the proxy's own image beside the login, under a first process that collects no dead ones, as Traefik
    name = f"si1408ask{uuid.uuid4().hex[:6]}"
    many = 'for _ in $(seq 10); do (for _ in $(seq 40); do sh -c "$0" sh 80 "GET / HTTP/1.1" 2>&1; done) & done; wait'
    for image in (PYTHON, carrierproxy.IMAGE):
        load(image)

    def ask(path: str) -> str:
        return docker("exec", f"{name}-asks", "sh", "-c", carrierproxy._FIRST_LINE, "sh", "80", f"GET {path} HTTP/1.1").strip()

    try:
        docker("run", "-d", "--name", name, PYTHON, "python", "-u", "-c", ANSWERS)
        docker("run", "-d", "--name", f"{name}-asks", "--network", f"container:{name}", "--ulimit", "fsize=20000000",
               "--entrypoint", "sleep", carrierproxy.IMAGE, "300")
        assert carrierproxy._until(lambda: "401" in ask("/"), 60)

        # act: many at once, so that the shell's two halves do not always run in the same order
        said = docker("exec", f"{name}-asks", "sh", "-c", many, carrierproxy._FIRST_LINE).splitlines()
        late, pieces = ask("/late"), ask("/pieces")
        began = time.monotonic()
        endless, took = ask("/endless"), time.monotonic() - began
        began = time.monotonic()
        flood, stopped = ask("/flood"), time.monotonic() - began
        left = docker("exec", f"{name}-asks", "sh", "-c", "cat /proc/[0-9]*/stat 2>/dev/null | grep -c '(nc)'; ls /tmp | wc -l; "
                      "ls -d /core* 2>/dev/null | wc -l; true").split()
    finally:
        docker("rm", "-f", name, f"{name}-asks")

    # assert
    assert len(said) == 400 and {line.strip() for line in said} == {"HTTP/1.1 401 No"}
    assert (late, pieces) == ("HTTP/1.1 401 No", "HTTP/1.1 401 No")
    assert endless == "HTTP/1.1 4" and 9 < took < 20
    assert set(flood) == {"x"} and len(flood) < 20_000 and stopped < 5, "the container's own limit ends it after 20 s"
    assert left == ["0", "0", "0"], "dead processes, files, and the core of one that was ended at its limit"
