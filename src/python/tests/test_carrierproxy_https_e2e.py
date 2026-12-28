"""The shared proxy's own HTTPS against a REAL Portainer, a real Traefik and Pebble (si#1408).

What stands behind the names are small servers of this process on 127.0.0.1, where a stack publishes its ports, so a test sees
exactly what the proxy hands on.

LIMITS: Let's Encrypt itself, a real DNS provider with a real token, and a renewal are not measured. Cloudflare is asked with a token
of nobody's, so its answer is measured and a written entry is not. The ports are high free ones and never 80 and 443.

AAA throughout. The steps share one proxy and run in file order.
"""
from __future__ import annotations

import http.client
import http.server
import json
import socket
import ssl
import subprocess
import threading
import time
import uuid
from contextlib import closing

import pytest

from acmelab import PEBBLE, TEST_DNS, Zone, authority, machine, with_the_test_authority
from conftest import docker_is_usable
from freeport import free
from portainerlab import docker, load, running_portainer
from simplon.adapters import carrierproxy, portainer
from simplon.adapters.carrierproxy import Route
from simplon.manifest.environments import Login
from simplon.model.carrierspec import Certificates

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run Portainer on")

HOST = "app.example.org"
CURL = "curlimages/curl:8.17.0"


class Backend(http.server.BaseHTTPRequestHandler):
    """Says who it is and what reached it. `/slow` answers late, and a body is read to its end."""

    protocol_version = "HTTP/1.1"

    def _answer(self) -> None:
        size = 0
        if self.headers.get("Transfer-Encoding") == "chunked":
            while length := int(self.rfile.readline(), 16):
                size += len(self.rfile.read(length))
                self.rfile.readline()
            self.rfile.readline()
        else:
            size = len(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        if self.path.startswith("/slow"):
            time.sleep(35)
        said = json.dumps({"name": self.server.name, "path": self.path, "size": size,  # type: ignore[attr-defined]
                           "headers": [[key.lower(), value] for key, value in self.headers.items()]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(said)))
        self.send_header("Set-Cookie", "__Host-session=a; Path=/; Secure; HttpOnly; SameSite=Lax")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(said)

    do_GET = do_POST = do_HEAD = do_OPTIONS = _answer  # noqa: N815

    def log_message(self, *_: object) -> None:
        pass


class Guarded(Backend):
    """A back end with the login of the product: `/api/auth/check` says who may pass, by the cookie, and keeps what it was asked."""

    asked: "list[tuple[str, dict[str, str]]]" = []

    def _answer(self) -> None:
        if self.path == "/api/auth/bearer":
            good = self.headers.get("Authorization") == "Bearer of-the-caller" and self.headers.get("Cookie") == "session=good"
            self.send_response(204 if good else 401)
            self.send_header("Authorization", "Bearer of-the-login")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        if self.path != "/api/auth/check":
            return super()._answer()
        headers = {key.lower(): value for key, value in self.headers.items()}
        self.asked.append((self.command, headers))
        page = headers.get("sec-fetch-dest") == "document"
        if "session=good" in headers.get("cookie", ""):
            self.send_response(204)
            self.send_header("X-Auth-User", "somebody")
        elif page:
            self.send_response(302)
            self.send_header("Location", "/oauth2/start?rd=%2Fa%3Fb")
            self.send_header("Set-Cookie", "__Host-csrf=1; Path=/; Secure")
        else:
            self.send_response(401)
        said = b"" if page or "session=good" in headers.get("cookie", "") else b"sign in first"
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    do_GET = do_POST = do_HEAD = do_OPTIONS = _answer  # noqa: N815


def serving(name: str, handler: type = Backend) -> "http.server.ThreadingHTTPServer":
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.name = name  # type: ignore[attr-defined]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    mark = uuid.uuid4().hex[:6]
    stack, root = f"si1408proxy{mark}", tmp_path_factory.mktemp("proxy")
    for image in (carrierproxy.IMAGE, PEBBLE, TEST_DNS, CURL):
        load(image)
    app = serving("app")
    with pytest.MonkeyPatch.context() as patched, authority(mark, root) as (acme, provider, _), \
            running_portainer(f"si1408-e2e-{mark}", [stack]) as (url, token, endpoint):
        patched.setattr(carrierproxy, "STACK", stack)
        for constant in ("HTTP_PORT", "HTTPS_PORT", "API_PORT"):
            patched.setattr(carrierproxy, constant, free())
        for side in ("AUTHORITY", "STAGING_AUTHORITY"):
            patched.setattr(carrierproxy, side, f"https://pebble:{acme}/dir")
        patched.setattr(carrierproxy, "compose", with_the_test_authority(carrierproxy.compose, root))
        patched.setenv("HTTPREQ_ENDPOINT", provider)
        patched.setenv("CF_DNS_API_TOKEN", "a-token-of-nobody")
        yield (portainer.PortainerTarget(url=url, token=token, endpoint_id=endpoint, stack_name=stack),
               Route(HOST, "p", "prod", "app-prod", app.server_port, certified=True), root / "root.pem")
    app.shutdown()


#: The provider of the tests. It waits a few seconds, so that the wait can be seen.
OURS = Certificates("httpreq", ("HTTPREQ_ENDPOINT",), wait=4)


def ask(lab, method: str = "GET", path: str = "/", headers: "dict[str, str] | None" = None, body=None, *,
        host: str = HOST, plain: bool = False, seconds: float = 60) -> "tuple[int, dict[str, str], str]":
    """One request over the wire: the status, the answer's headers and its body. HTTPS is checked against Pebble's root."""
    port = carrierproxy.HTTP_PORT if plain else carrierproxy.HTTPS_PORT
    line = http.client.HTTPConnection("127.0.0.1", port, timeout=seconds)
    if not plain:
        known = ssl.create_default_context(cafile=str(lab[2]))
        line.sock = known.wrap_socket(socket.create_connection(("127.0.0.1", port), timeout=seconds), server_hostname=host)
    with closing(line):
        line.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for key, value in {"Host": host, **(headers or {})}.items():
            line.putheader(key, value)
        line.endheaders()
        for piece in body or ():
            line.send(piece)
        answer = line.getresponse()
        return answer.status, {key.lower(): value for key, value in answer.getheaders()}, answer.read().decode()


def reached(said: str) -> "dict[str, list[str]]":
    """The headers that reached the product."""
    found: dict[str, list[str]] = {}
    for key, value in json.loads(said)["headers"]:
        found.setdefault(key, []).append(value)
    return found


@pytest.mark.parametrize(("asked", "answer", "step"), [
    (Certificates("nobody", wait=0), 200, "Traefik knows no provider of that name"),
    (Certificates("cloudflare", wait=0), 200, "the provider needs other variables"),
    (Certificates("cloudflare", ("CF_DNS_API_TOKEN",), wait=0), 200, "the zone could not be read"),
    (OURS._replace(wait=0), 403, "the entry could not be written into the DNS zone"),
])
def test_without_a_certificate_the_step_is_named_and_the_name_leads_nowhere(lab, monkeypatch, asked, answer, step) -> None:
    # arrange
    proxy, route, _ = lab
    monkeypatch.setattr(Zone, "answer", answer)
    carrierproxy.install(proxy, asked)

    # act
    with pytest.raises(carrierproxy.ProxyError) as failed:
        carrierproxy.register(proxy, route)

    # assert: no page, neither over HTTPS nor, as a way out, over HTTP
    assert step in str(failed.value) and HOST in str(failed.value) and "a-token-of-nobody" not in str(failed.value)
    assert carrierproxy.files(proxy, carrierproxy._running(proxy)) == {}
    assert ask(lab, plain=True)[0] == 404
    with pytest.raises(ssl.SSLError):
        ask(lab)


def test_a_name_gets_its_certificate_after_the_declared_wait(lab) -> None:
    # arrange
    proxy, route, _ = lab
    carrierproxy.install(proxy, OURS)

    # act
    started = time.monotonic()
    carrierproxy.check(proxy, route)
    carrierproxy.register(proxy, route)
    took = time.monotonic() - started

    # assert: `ask` checks the certificate and the name against the authority
    status, _, said = ask(lab)
    assert status == 200 and json.loads(said)["name"] == "app" and took >= OURS.wait
    line, well = carrierproxy.standing(proxy, route)
    assert well and "certificate until 20" in line and line.startswith(f"https://{HOST} -> ")


def test_the_certificate_that_is_shown_is_the_one_that_is_told(lab) -> None:
    # arrange
    proxy, _, root = lab
    known = ssl.create_default_context(cafile=str(root))

    # act
    with known.wrap_socket(socket.create_connection(("127.0.0.1", carrierproxy.HTTPS_PORT)), server_hostname=HOST) as line:
        ends = ssl.cert_time_to_seconds(line.getpeercert()["notAfter"])
    kept = carrierproxy.certificate(proxy, carrierproxy._running(proxy), HOST)

    # assert
    assert kept.ends is not None and kept.ends.timestamp() == ends


def test_a_new_proxy_and_one_of_a_product_that_declares_nothing_keep_it(lab) -> None:
    # arrange
    proxy, route, _ = lab
    before = carrierproxy.certificate(proxy, carrierproxy._running(proxy), HOST)
    first = carrierproxy._running(proxy)

    # act: another document makes another container, and the last is what a product with `proxy: {}` runs
    carrierproxy.install(proxy, OURS._replace(wait=5))
    carrierproxy.install(proxy, OURS)
    carrierproxy.install(proxy)

    # assert
    assert carrierproxy._running(proxy) != first and carrierproxy.arranged(proxy) == OURS
    assert carrierproxy.certificate(proxy, carrierproxy._running(proxy), HOST) == before
    assert carrierproxy._until(lambda: carrierproxy.standing(proxy, route)[1], 30) and ask(lab)[0] == 200


def test_http_is_sent_on_and_nothing_a_browser_would_remember(lab) -> None:
    # act
    got = {method: ask(lab, method, "/a?b=1", plain=True) for method in ("GET", "POST")}

    # assert: a permanent one, or HSTS, would outlive a version without HTTPS
    assert {method: status for method, (status, _, _) in got.items()} == {"GET": 302, "POST": 307}
    assert {headers["location"] for _, headers, _ in got.values()} == {f"https://{HOST}:{carrierproxy.HTTPS_PORT}/a?b=1"}
    assert "strict-transport-security" not in ask(lab)[1]


def test_another_name_gets_no_page_and_no_certificate_of_this_one(lab) -> None:
    # act / assert
    with pytest.raises(ssl.SSLError):
        ask(lab, host="other.example.org")
    assert ask(lab, host="other.example.org", plain=True)[0] == 404


def test_host_origin_and_cookies_pass_unchanged(lab) -> None:
    # act
    _, headers, said = ask(lab, headers={"Origin": "https://elsewhere.example", "Cookie": "__Host-session=a",
                                         "X-Forwarded-For": "10.9.9.9", "X-Forwarded-Proto": "http"})
    came = reached(said)

    # assert: and what the caller says about itself is replaced by what the proxy saw
    assert came["host"] == [HOST] and came["origin"] == ["https://elsewhere.example"] and came["cookie"] == ["__Host-session=a"]
    assert headers["set-cookie"] == "__Host-session=a; Path=/; Secure; HttpOnly; SameSite=Lax"
    assert came["x-forwarded-for"] == ["127.0.0.1"] and came["x-forwarded-proto"] == ["https"]


def test_what_a_caller_says_about_the_way_here_is_replaced_and_nothing_else(lab) -> None:
    # arrange: the list the documentation gives
    way = [f"X-Forwarded-{one}" for one in ("Proto", "Host", "Port", "Server", "Method", "Uri", "Prefix", "Tls-Client-Cert",
                                            "Tls-Client-Cert-Info")] + ["X-Real-Ip"]
    other = ["X-Forwarded-User", "Forwarded", "X-Original-Url"]

    # act
    came = reached(ask(lab, headers={**dict.fromkeys([*way, *(one.replace("-", "_") for one in way), *other], "evil"),
                                     "X-Forwarded-For": "10.9.9.9"})[2])

    # assert
    assert {key for key, value in came.items() if "evil" in value} == {one.lower() for one in other}
    assert came["x-forwarded-for"] == ["127.0.0.1"]


def test_http_2_is_spoken_and_http_3_is_not_offered(lab) -> None:
    # arrange
    known = ssl.create_default_context(cafile=str(lab[2]))
    known.set_alpn_protocols(["h2", "http/1.1"])

    # act
    with known.wrap_socket(socket.create_connection(("127.0.0.1", carrierproxy.HTTPS_PORT)), server_hostname=HOST) as line:
        spoken = line.selected_alpn_protocol()
    with closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as probe:
        probe.bind(("0.0.0.0", carrierproxy.HTTPS_PORT))  # taken, if the proxy listened there

    # assert
    assert spoken == "h2" and "alt-svc" not in ask(lab)[1]


def test_a_path_leads_to_its_port_and_the_longest_one_wins(lab) -> None:
    # arrange
    proxy, route, _ = lab
    api, docs = serving("api"), serving("docs")
    parted = route._replace(paths=(("/api", api.server_port), ("/api/docs", docs.server_port)))

    # act
    carrierproxy.register(proxy, parted)
    said = {path: json.loads(ask(lab, path=path)[2]) for path in (
        "/", "/apis", "/API", "/api", "/api/a%20b?c=/api/docs", "/api/docs", "/api/docs/x", "/api/docsx")}
    carrierproxy.register(proxy, route)

    # assert
    assert {path: one["name"] for path, one in said.items()} == {
        "/": "app", "/apis": "app", "/API": "app", "/api": "api", "/api/a%20b?c=/api/docs": "api", "/api/docs": "docs",
        "/api/docs/x": "docs", "/api/docsx": "api"}
    assert [path for path, one in said.items() if one["path"] != path] == []


@pytest.fixture(scope="module")
def guarded(lab):
    """The name with a front end, a back end and its login, as a product without a proxy of its own has them."""
    proxy, route, _ = lab
    back = serving("back", Guarded)
    asked = route._replace(paths=(("/api", back.server_port), ("/oauth2", back.server_port)),
                           login=Login("/api/auth/check", ("/oauth2", "/health"), ("X-Auth-User",)))
    carrierproxy.register(proxy, asked)
    yield asked, back
    carrierproxy.register(proxy, route)


GOOD = {"Cookie": "session=good"}


def test_who_is_signed_in_passes_and_the_login_is_asked_as_a_get(lab, guarded) -> None:
    # arrange
    Guarded.asked.clear()

    # act
    status, _, said = ask(lab, "POST", "/api/x?y=1&z=%2F", {
        **GOOD, "Sec-Fetch-Dest": "empty", "Content-Length": "5", "X-Forwarded-Method": "GET", "X-Forwarded-Uri": "/oauth2/x",
        "X-Forwarded-Host": "evil.example"}, [b"hello"])

    # assert: what the caller says about the request does not reach the login, and the product gets the body
    ((method, came),) = Guarded.asked
    assert status == 200 and json.loads(said)["name"] == "back" and json.loads(said)["size"] == 5
    assert method == "GET" and came["cookie"] == GOOD["Cookie"] and came["sec-fetch-dest"] == "empty"
    assert (came["x-forwarded-method"], came["x-forwarded-uri"]) == ("POST", "/api/x?y=1&z=%2F")
    assert came["x-forwarded-host"] == HOST and came["x-forwarded-proto"] == "https"
    behind = reached(said)
    assert not {"evil.example", "/oauth2/x"} & {value for values in behind.values() for value in values}


def test_any_other_answer_of_the_login_goes_to_the_browser_as_it_is(lab, guarded) -> None:
    # act
    page = ask(lab, path="/", headers={"Sec-Fetch-Dest": "document"})
    call = ask(lab, path="/api/x")

    # assert: the relative address stays one
    assert (page[0], page[1]["location"], page[1]["set-cookie"]) == (
        302, "/oauth2/start?rd=%2Fa%3Fb", "__Host-csrf=1; Path=/; Secure")
    assert (call[0], call[2]) == (401, "sign in first")


def test_a_path_without_a_login_leads_to_its_own_port(lab, guarded) -> None:
    # arrange
    Guarded.asked.clear()

    # act
    said = {path: json.loads(ask(lab, path=path)[2])["name"] for path in (
        "/oauth2/callback?code=1", "/oauth2", "/oauth2/a%20b", "/health")}

    # assert
    assert said == {"/oauth2/callback?code=1": "back", "/oauth2": "back", "/oauth2/a%20b": "back", "/health": "app"}
    assert Guarded.asked == []


@pytest.mark.parametrize("path", [
    "/oauth2x", "/OAUTH2", "/oauth2/../api/x", "/oauth2/%2e%2e/api/x", "/oauth2/..%2fapi/x", "/oauth2/%2e%2e%2fapi/x",
    "/oauth2/..;/api/x", "/oauth2/..\\api/x", "/oauth2/..%5capi/x", "/oauth2/%252e%252e/api/x", "//oauth2/../api/x",
    "/health/../../api/x", "/oauth2%2f..%2fapi", "/./oauth2/./../api",
    "/oauth2/%c0%ae%c0%ae/api/x", "/oauth2/%09../api/x", "/oauth2/..%00/api/x", "/oauth2/%c3%a9"])
def test_no_way_of_writing_a_path_gets_past_the_login(lab, guarded, path) -> None:
    # act / assert
    assert ask(lab, path=path)[0] in (400, 401)


@pytest.mark.parametrize("header", ["X-Auth-User", "x-auth-user", "X_Auth_User", "X-Auth_User", "X_AUTH-USER"])
def test_nobody_says_who_they_are_but_the_login(lab, guarded, header) -> None:
    # act: signed in, and on a path without a login
    behind = [reached(ask(lab, path=path, headers={**GOOD, header: "admin"})[2]) for path in ("/", "/oauth2/x")]

    # assert
    assert [{key: value for key, value in one.items() if key.replace("_", "-") == "x-auth-user"} for one in behind] == [
        {"x-auth-user": ["somebody"]}, {}]


def test_nothing_that_tells_who_asks_comes_from_the_caller(lab, guarded) -> None:
    # arrange
    names = [name for one in carrierproxy.IDENTITY for name in {one, one.replace("-", "_")}]

    # act
    Guarded.asked.clear()
    behind = [reached(ask(lab, path=path, headers={**GOOD, **dict.fromkeys(names, "admin")})[2]) for path in ("/", "/oauth2/x")]

    # assert
    assert not [key for one in [*behind, {key: [value] for key, value in Guarded.asked[0][1].items()}]
                for key, value in one.items() if "admin" in value]


def test_a_login_that_sets_authorization_or_the_cookies_still_gets_those_of_the_caller(lab, guarded) -> None:
    # arrange
    proxy, _, _ = lab
    asked, _ = guarded
    assert asked.login is not None
    carrierproxy.register(proxy, asked._replace(login=asked.login._replace(
        path="/api/auth/bearer", headers=("Authorization", "Cookie"))))
    mine = {**GOOD, "Authorization": "Bearer of-the-caller"}

    # act
    behind, opened = (reached(ask(lab, path=path, headers=mine)[2]) for path in ("/", "/oauth2/x"))
    refused = ask(lab, headers={**GOOD, "Authorization": "Bearer other"})[0]
    carrierproxy.register(proxy, asked)

    # assert: the product hears the login only, and on an open path nobody
    assert behind["authorization"] == ["Bearer of-the-login"] and "cookie" not in behind and refused == 401
    assert not {"authorization", "cookie"} & set(opened)


def test_an_address_that_says_yes_to_everybody_shuts_the_name(lab, guarded) -> None:
    # arrange: a wrong path, which the front end answers like every other one
    proxy, _, _ = lab
    asked, _ = guarded
    assert asked.login is not None
    wrong = asked._replace(login=asked.login._replace(path="/auth/chekc"))

    # act
    with pytest.raises(carrierproxy.ProxyError, match="says yes to somebody who has not signed in"):
        carrierproxy.register(proxy, wrong)
    got = [ask(lab, path=path, headers=GOOD)[0] for path in ("/", "/oauth2/x", "/health")]
    line, well = carrierproxy.standing(proxy, wrong)
    carrierproxy.register(proxy, asked)

    # assert: and the right one opens it again
    assert got == [403, 403, 403] and not well and "SHUT, nobody passes" in line
    assert ask(lab, headers=GOOD)[0] == 200


def test_a_name_whose_login_does_not_answer_stays_shut(lab, guarded, monkeypatch) -> None:
    # arrange
    monkeypatch.setattr(carrierproxy, "LOGIN_S", 1.0)
    proxy, _, _ = lab
    asked, _ = guarded
    silent = asked._replace(paths=(("/api/auth", free()), *asked.paths))

    # act: and once more by a product that says its login may be off
    with pytest.raises(carrierproxy.ProxyError, match="does not answer .*It was asked for 1s; the next `deploy:up` asks again"):
        carrierproxy.register(proxy, silent)
    shut = [ask(lab, path=path, headers=GOOD)[0] for path in ("/", "/health")]
    assert silent.login is not None
    carrierproxy.register(proxy, silent._replace(login=silent.login._replace(may_be_off=True)))
    closed, opened = ask(lab, headers=GOOD), ask(lab, path="/health", headers=GOOD)
    carrierproxy.register(proxy, asked)

    # assert
    assert shut == [403, 403]
    assert closed[0] >= 500 and "app" not in closed[2] and opened[0] == 200


def test_a_request_that_takes_longer_than_a_minute_and_a_late_answer_arrive(lab, guarded) -> None:
    # arrange: Traefik's own limit for reading a request is 60 s
    def dripping():
        for _ in range(14):
            yield b"5\r\nhello\r\n"
            time.sleep(5)
        yield b"0\r\n\r\n"

    # act
    status, _, said = ask(lab, "POST", "/slow", {**GOOD, "Transfer-Encoding": "chunked"}, dripping(), seconds=120)

    # assert
    assert status == 200 and json.loads(said)["size"] == 70


def test_a_big_upload_arrives(lab, guarded) -> None:
    # act
    piece = b"x" * (1 << 20)
    status, _, said = ask(lab, "POST", "/", {**GOOD, "Content-Length": str(300 << 20)}, (piece for _ in range(300)), seconds=120)

    # assert
    assert status == 200 and json.loads(said)["size"] == 300 << 20


def test_a_container_reaches_the_public_name_of_its_own_carrier(lab) -> None:
    # arrange: the name leads to the machine's address in the network, as its DNS entry does, and not every client gets in
    proxy, route, _ = lab
    carrierproxy.register(proxy, route._replace(networks=("192.0.2.0/24",)))
    url = f"https://{HOST}:{carrierproxy.HTTPS_PORT}/health"

    # act
    asked = subprocess.run(["docker", "run", "--rm", "--add-host", f"{HOST}:{machine()}", "-v", f"{lab[2]}:/root.pem:ro", CURL,
                            "-sS", "-m", "20", "--cacert", "/root.pem", "-w", "%{http_code}", "-o", "/dev/null", url],
                           capture_output=True, text=True, timeout=90)
    carrierproxy.register(proxy, route)

    # assert: turned away by its address, and with a certificate that was checked before that
    assert (asked.stdout, asked.returncode) == ("403", 0), asked.stderr


@pytest.mark.parametrize("login", [None, Login("/check")])
def test_a_new_name_without_a_certificate_leaves_the_old_one_unless_that_lets_in_more(lab, monkeypatch, login) -> None:
    # arrange
    proxy, route, _ = lab
    carrierproxy.register(proxy, route)
    monkeypatch.setattr(carrierproxy, "_login_says", lambda *_: 401)
    monkeypatch.setattr(Zone, "answer", 403)
    renamed = route._replace(host="new.example.org", login=login)

    # act
    with pytest.raises(carrierproxy.ProxyError) as failed:
        carrierproxy.register(proxy, renamed)

    # assert
    if login is None:
        assert f"The name before, https://{HOST}, goes on as it was" in str(failed.value) and ask(lab)[0] == 200
    else:
        assert "goes on" not in str(failed.value)
        assert ask(lab)[0] == 404
    monkeypatch.undo()
    carrierproxy.register(proxy, route)


def test_the_old_name_serves_until_the_new_one_has_its_certificate(lab) -> None:
    # arrange
    proxy, route, _ = lab
    renamed = route._replace(host="next.example.org")
    ended, seen = threading.Event(), []

    def watch() -> None:
        while not ended.is_set():
            before = ask(lab)[0]
            seen.append((before, 200 if before == 200 else ask(lab, host="next.example.org")[0]))
            time.sleep(0.2)
    watcher = threading.Thread(target=watch)
    watcher.start()
    time.sleep(1)

    # act
    carrierproxy.register(proxy, renamed)
    ended.set()
    watcher.join()
    served = ask(lab, host="next.example.org")[0]

    # assert: whenever the old name was gone, the new one served
    assert served == 200 and len(seen) > 10 and seen[0][0] == 200 and {after for _, after in seen} == {200}, seen
    assert carrierproxy._until(lambda: carrierproxy.claimed(carrierproxy.files(proxy, carrierproxy._running(proxy))[route.file]) == renamed, 5)
    assert ask(lab)[0] == 404
    carrierproxy.register(proxy, route)


def test_a_value_with_a_dollar_arrives(lab, monkeypatch) -> None:
    # arrange
    proxy, _, _ = lab
    provider = portainer.stack_env(portainer.find_stack(proxy))["HTTPREQ_ENDPOINT"]
    monkeypatch.setenv("HTTPREQ_ENDPOINT", "http://a$b$$c/${HOME}'\"#")

    # act
    carrierproxy.install(proxy, OURS)
    env = json.loads(docker("inspect", carrierproxy._running(proxy)))[0]["Config"]["Env"]
    monkeypatch.setenv("HTTPREQ_ENDPOINT", provider)
    carrierproxy.install(proxy, OURS)

    # assert
    assert "HTTPREQ_ENDPOINT=http://a$b$$c/${HOME}'\"#" in env


def test_what_the_provider_is_told_is_in_no_document_route_or_log(lab) -> None:
    # arrange
    proxy, _, _ = lab
    container = carrierproxy._running(proxy)
    told = portainer.stack_env(portainer.find_stack(proxy))["HTTPREQ_ENDPOINT"]

    # act
    seen = [portainer.stack_text(proxy) or "", docker("logs", container), *carrierproxy.files(proxy, container).values()]

    # assert
    assert told.startswith("http://") and not [text for text in seen if told in text]
