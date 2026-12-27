"""si#657: every way a Proxmox answer can go wrong reaches the caller as `ProxmoxError`.

The callers in `tasks/carrier.py` catch `ProxmoxError` and nothing else, so anything else that leaves
`_get` is a traceback where a sentence was owed. Each case runs against a real local listener rather
than a stub: the defect lives in what urllib does NOT wrap, and a stub only knows what it was told.
"""
from __future__ import annotations

import http.server
import io
import json
import socket
import ssl
import subprocess
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from simplon.tasks import proxmoxapi


@contextmanager
def _serve(handler: type[http.server.BaseHTTPRequestHandler]) -> Iterator[str]:
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _answering(body: bytes, content_length: int | None = None) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(body) if content_length is None else content_length))
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def log_message(self, *args: object) -> None:
            pass

    return Handler


@pytest.fixture
def silent(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A listener that accepts the connection and never answers - a hung API or a proxy holding on.

    The test cannot hang: `_TIMEOUT_S` is the socket timeout urllib applies to the read as well.
    """
    monkeypatch.setattr(proxmoxapi, "_TIMEOUT_S", 1.0)
    held: list[socket.socket] = []
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)

        def accept() -> None:
            try:
                held.append(listener.accept()[0])
            except OSError:
                pass

        threading.Thread(target=accept, daemon=True).start()
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    for connection in held:
        connection.close()


def _refusal(endpoint: str) -> str:
    with pytest.raises(proxmoxapi.ProxmoxError) as caught:
        proxmoxapi.storages(endpoint, "tok", "pve-2", insecure=False)
    return str(caught.value)


def test_an_endpoint_that_never_answers_is_a_proxmox_error(silent):
    message = _refusal(silent)

    assert silent in message and "/nodes/pve-2/storage" in message
    assert "did not answer within 1.0s" in message


@pytest.mark.parametrize(("body", "what"), [
    (b"<html>please log in</html>", "not JSON"),
    (b"\xff\xfe\x00", "not JSON"),
    (b"[1, 2]", "not a JSON object"),
])
def test_an_answer_that_is_not_the_api_is_a_proxmox_error(body, what):
    with _serve(_answering(body)) as endpoint:
        message = _refusal(endpoint)

        assert endpoint in message and "/nodes/pve-2/storage" in message
        assert what in message and "/api2/json" in message


def test_an_answer_cut_short_is_a_proxmox_error():
    with _serve(_answering(b'{"da', content_length=100)) as endpoint:
        message = _refusal(endpoint)

        assert endpoint in message and "/nodes/pve-2/storage" in message
        assert "IncompleteRead" in message


def test_a_good_answer_still_reads():
    body = b'{"data": [{"storage": "local", "content": "rootdir,images", "enabled": 1, "active": 1}]}'
    with _serve(_answering(body)) as endpoint:
        assert proxmoxapi.storages(endpoint, "tok", "pve-2", insecure=False) == [
            proxmoxapi.Storage("local", ("rootdir", "images"), True, True)]


# --- si#1410: the authority a manifest names, and the keys Proxmox made ----------------------------------

@pytest.fixture(scope="module")
def authority(tmp_path_factory) -> dict[str, Path]:
    """Two authorities and a server certificate the first one signed. `ca` has no key usage, as the one Proxmox makes for
    itself, and a strict check refuses that."""
    where = tmp_path_factory.mktemp("authority")

    def openssl(*args: str) -> None:
        subprocess.run(["openssl", *args], cwd=where, check=True, capture_output=True, timeout=60)

    for name in ("ca", "other"):
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", f"{name}.key", "-out", f"{name}.pem",
                "-days", "2", "-subj", f"/CN={name}")
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "server.key", "-out", "server.csr", "-subj", "/CN=pve")
    (where / "names").write_text("subjectAltName=IP:127.0.0.1\n", encoding="utf-8")
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "2",
            "-extfile", "names", "-out", "server.pem")
    return {name: where / f"{name}.pem" for name in ("ca", "other", "server")} | {"key": where / "server.key"}


def test_a_certificate_for_another_name_points_at_the_endpoint_and_not_at_the_authority(authority):
    with _over_tls(authority, b'{"data": []}') as endpoint:
        with pytest.raises(proxmoxapi.ProxmoxError, match="`endpoint:`") as caught:
            proxmoxapi.storages(endpoint.replace("127.0.0.1", "localhost"), "tok", "pve-2", insecure=False,
                                ca=str(authority["ca"]))

    assert "`ca_file:`" not in str(caught.value)


@contextmanager
def _over_tls(authority: dict[str, Path], body: bytes) -> Iterator[str]:
    server = http.server.HTTPServer(("127.0.0.1", 0), _answering(body))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(authority["server"], authority["key"])
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server.handle_error = lambda *_: None  # type: ignore[method-assign]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"https://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_a_server_the_named_authority_signed_is_accepted_and_another_one_is_refused(authority):
    with _over_tls(authority, b'{"data": []}') as endpoint:
        assert proxmoxapi.storages(endpoint, "tok", "pve-2", insecure=False, ca=str(authority["ca"])) == []

        for ca in (str(authority["other"]), ""):
            with pytest.raises(proxmoxapi.ProxmoxError, match="`ca_file:`"):
                proxmoxapi.storages(endpoint, "tok", "pve-2", insecure=False, ca=ca)


def test_a_file_that_holds_no_certificate_is_no_authority(tmp_path, authority):
    (tmp_path / "text").write_text("nothing", encoding="utf-8")

    assert proxmoxapi.no_authority(str(authority["ca"])) == ""
    assert proxmoxapi.no_authority(str(tmp_path / "text"))
    assert proxmoxapi.no_authority(str(tmp_path / "missing"))


LOG = [{"n": 1, "t": "extracting archive"},
       {"n": 2, "t": "Creating SSH host key 'ssh_host_ed25519_key' - this may take some time ..."},
       {"n": 3, "t": "done: SHA256:" + "a" * 43 + " root@lab"}, {"n": 4, "t": "TASK OK"}]


@pytest.mark.parametrize(("tasks", "expected"), [
    ([{"upid": "UPID:old:", "starttime": 1}, {"upid": "UPID:new:", "starttime": 2}], {"SHA256:" + "a" * 43}),
    ([], set()),
])
def test_the_keys_proxmox_made_are_read_from_the_log_of_the_last_creation(monkeypatch, tasks, expected):
    asked: list[str] = []
    monkeypatch.setattr(proxmoxapi, "_get", lambda endpoint, token, path, **kw: (
        asked.append(path) or (LOG if "/log" in path else tasks)))

    found = proxmoxapi.created_keys("https://pve.example.org:8006", "tok", "n", 100, insecure=False)

    assert found == expected
    assert "vmid=100" in asked[0] and "typefilter=vzcreate" in asked[0]
    if tasks:
        assert "UPID%3Anew%3A" in asked[1], "the older container of the same number is not this one"


@pytest.mark.parametrize("refused", ["/tasks?", "/log"])
def test_a_log_the_token_may_not_see_is_no_log_and_a_server_that_fails_is_an_error(monkeypatch, refused):
    code = 403

    def urlopen(request, **_kw):
        if refused in request.full_url:
            raise urllib.error.HTTPError(request.full_url, code, "no", None, None)  # type: ignore[arg-type]
        return io.BytesIO(json.dumps({"data": [{"upid": "UPID:x:", "starttime": 1}]}).encode())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    assert proxmoxapi.created_keys("https://pve.example.org", "tok", "n", 100, insecure=False) == frozenset()
    code = 503
    with pytest.raises(proxmoxapi.ProxmoxError, match="503"):
        proxmoxapi.created_keys("https://pve.example.org", "tok", "n", 100, insecure=False)


def test_containers_of_a_name_are_found_on_every_node_the_token_sees(monkeypatch):
    answers: dict = {"/cluster/resources?type=vm": [
        {"type": "lxc", "vmid": 107, "node": "other", "name": "lab"},
        {"type": "lxc", "vmid": 99, "node": "n", "name": "lab"},
        {"type": "qemu", "vmid": 108, "node": "n", "name": "lab"},
        {"type": "lxc", "vmid": 109, "node": "n", "name": "another"}],
        "/nodes/n/lxc": [{"vmid": "100", "name": "lab"}]}

    def get(endpoint, token, path, **kw):
        if isinstance(answers[path], Exception):
            raise answers[path]
        return answers[path]
    monkeypatch.setattr(proxmoxapi, "_get", get)

    def named():
        return proxmoxapi.named("https://pve.example.org", "tok", "n", "lab", insecure=False)

    assert named() == [(100, "n"), (107, "other")], "99 was deleted: the node's own list no longer names it"
    answers["/cluster/resources?type=vm"] = proxmoxapi.ProxmoxError("403")
    assert named() == [(100, "n")]
    answers["/nodes/n/lxc"] = None
    with pytest.raises(proxmoxapi.ProxmoxError):
        named()


# --- si#1409: the firewall ------------------------------------------------------------------------------

def test_the_firewall_of_a_container_is_read_with_its_interfaces_switch(monkeypatch):
    answers = {"/nodes/n/lxc/100/firewall/options": {"enable": 1, "policy_in": "DROP"},
               "/nodes/n/lxc/100/firewall/rules": [{"pos": 0, "dport": "22"}],
               "/nodes/n/lxc/100/config": {"net0": "name=eth0,bridge=vmbr0,firewall=1,type=veth"},
               "/cluster/firewall/options": {}}
    monkeypatch.setattr(proxmoxapi, "_get", lambda endpoint, token, path, **kw: answers[path])

    found = proxmoxapi.firewall("https://pve.example.org", "tok", "n", 100, insecure=False)
    answers["/nodes/n/lxc/100/config"] = {"net0": "name=eth0,bridge=vmbr0,type=veth", "nesting": "firewall=1"}
    without = proxmoxapi.firewall("https://pve.example.org", "tok", "n", 100, insecure=False)

    assert found.in_force and found.options["policy_in"] == "DROP" and found.rules[0]["dport"] == "22"
    assert without.interfaces == {"net0": False} and not without.in_force
    answers["/nodes/n/lxc/100/config"] = {"net0": "name=eth0,firewall=1", "net1": "name=eth1,bridge=vmbr1"}
    second = proxmoxapi.firewall("https://pve.example.org", "tok", "n", 100, insecure=False)
    assert second.interfaces == {"net0": True, "net1": False} and second.in_force
    assert proxmoxapi.datacenter_firewall("https://pve.example.org", "tok", insecure=False) is False


def test_an_answer_that_is_no_firewall_is_not_read_as_one_without_rules(monkeypatch):
    monkeypatch.setattr(proxmoxapi, "_get", lambda *a, **k: None)

    with pytest.raises(proxmoxapi.ProxmoxError):
        proxmoxapi.firewall("https://pve.example.org", "tok", "n", 100, insecure=False)
    with pytest.raises(proxmoxapi.ProxmoxError):
        proxmoxapi.datacenter_firewall("https://pve.example.org", "tok", insecure=False)
