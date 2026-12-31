"""A stand-in of the Proxmox API that holds one LXC container and its firewall: what Pulumi's provider asks for them (si#1473).

It keeps what it is sent and hands it back in the shape Proxmox has. WHAT IT DOES NOT KNOW IT REFUSES with 501 and writes down
in `unknown`, so a new question of the provider is a red test and not an invented answer.
"""
from __future__ import annotations

import contextlib
import http.server
import json
import re
import ssl
import threading
import urllib.parse
from collections.abc import Iterator
from pathlib import Path

from test_fetch import _certificate

VMID = 100
TASK = "UPID:pve:00000001:00000001:00000001:vz{}:100:root@pam!t:"


class Proxmox:
    """The container, or None as long as nobody made one, and the requests that arrived."""

    def __init__(self) -> None:
        self.config: dict[str, str] | None = None
        self.rules: list[dict[str, str]] = []
        self.options: dict[str, str] = {}
        self.asked: list[tuple[str, str]] = []
        self.unknown: list[tuple[str, str]] = []

    def writes(self) -> list[tuple[str, str]]:
        return [(verb, path) for verb, path in self.asked if verb != "GET"]

    def answer(self, verb: str, path: str, sent: dict[str, str]) -> tuple[int, object]:
        own = f"/nodes/pve/lxc/{VMID}"
        if (verb, path) == ("GET", "/version"):
            return 200, {"version": "9.1.1", "release": "9.1", "repoid": "0"}
        if (verb, path) == ("GET", "/cluster/nextid"):
            return 200, str(VMID)
        if verb == "GET" and re.fullmatch(r"/nodes/pve/tasks/[^/]+/status", path):
            return 200, {"status": "stopped", "exitstatus": "OK", "upid": path.split("/")[4], "node": "pve", "type": "vz"}
        if (verb, path) == ("POST", "/nodes/pve/lxc"):
            self.config = _kept(sent)
            return 200, TASK.format("create")
        if not path.startswith(own):
            return 501, None
        if self.config is None:
            return 500, None
        rest = path.removeprefix(own)
        if (verb, rest) == ("GET", "/config"):
            return 200, _numbered(self.config)
        if (verb, rest) == ("GET", "/status/current"):
            return 200, {"status": "running", "vmid": VMID, "name": self.config["hostname"], "uptime": 60, "type": "lxc"}
        if (verb, rest) == ("POST", "/status/reboot"):
            return 200, TASK.format("reboot")
        if (verb, rest) == ("GET", "/interfaces"):
            return 200, [{"name": "eth0", "hardware-address": "bc:24:11:00:00:01",
                          "ip-addresses": [{"ip-address": "192.0.2.10", "ip-address-type": "inet", "prefix": "24"}]}]
        if (verb, rest) == ("PUT", "/config"):
            self.config.update(sent)
            return 200, None
        if (verb, rest) == ("GET", "/firewall/rules"):
            return 200, [{**rule, "enable": int(rule["enable"]), "pos": at} for at, rule in enumerate(self.rules)]
        if (verb, rest) == ("POST", "/firewall/rules"):
            self.rules.insert(0, sent)      # Proxmox puts a new rule on top
            return 200, None
        if verb == "GET" and (match := re.fullmatch(r"/firewall/rules/(\d+)", rest)):
            rule = self.rules[int(match[1])]
            return 200, {**rule, "enable": int(rule["enable"]), "pos": match[1]}      # a number in the list, a text here
        if (verb, rest) == ("GET", "/firewall/options"):
            return 200, _numbered(self.options)
        if (verb, rest) == ("PUT", "/firewall/options"):
            self.options.update(sent)
            return 200, None
        return 501, None


def _numbered(kept: dict[str, str]) -> dict[str, object]:
    return {key: int(value) if value.isdigit() else value for key, value in kept.items()}


def _kept(sent: dict[str, str]) -> dict[str, str]:
    """What Proxmox shows of a container it was told to make: the template is gone, the disk has a volume, the interface an address."""
    kept = {key: value for key, value in sent.items()
            if key not in ("vmid", "ostemplate", "start", "ssh-public-keys", "storage")}
    # the provider names no disk of 4 GB, which is what Proxmox makes unasked
    storage, _, size = sent.get("rootfs", f"{sent['storage']}:4").removeprefix("volume=").partition(":")
    kept["rootfs"] = f"{storage}:subvol-{VMID}-disk-0,size={size}G"
    kept["net0"] = f"{sent['net0']},hwaddr=BC:24:11:00:00:01,type=veth"
    kept["description"] = f"{sent['description']}\n"      # kept as lines of the file, and each comes back with its end
    return kept


@contextlib.contextmanager
def serve(directory: Path, proxmox: Proxmox) -> Iterator[tuple[str, Path]]:
    """The endpoint on this machine, and the certificate of its authority."""
    certificate, key = _certificate(directory)
    lock = threading.Lock()

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _any(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path).removeprefix("/api2/json")
            sent = json.loads(body) if body.startswith("{") else dict(urllib.parse.parse_qsl(body))
            with lock:
                status, data = proxmox.answer(self.command, path, sent)
                proxmox.asked.append((self.command, path))
                if status == 501:
                    proxmox.unknown.append((self.command, path))
            answer = json.dumps({"data": data}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        do_GET = do_POST = do_PUT = do_DELETE = _any    # noqa: N815

        def log_message(self, *_: object) -> None:
            pass

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)

    class Server(http.server.ThreadingHTTPServer):
        def finish_request(self, request, client_address) -> None:     # the handshake in the connection's own thread
            with contextlib.suppress(ssl.SSLError, OSError), context.wrap_socket(request, server_side=True) as secured:
                super().finish_request(secured, client_address)

    httpd = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        yield f"https://localhost:{httpd.server_port}", certificate
    finally:
        httpd.shutdown()
        httpd.server_close()
