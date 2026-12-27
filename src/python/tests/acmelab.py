"""A certificate authority for the tests (si#1408): Pebble, Let's Encrypt's own test server, with a DNS server beside it and a DNS
provider that writes into it. What it cannot show: Let's Encrypt itself, a real provider with a real token, and a renewal."""
from __future__ import annotations

import http.server
import json
import socket
import ssl
import subprocess
import threading
import time
import urllib.request
from contextlib import closing, contextmanager
from pathlib import Path

import yaml

from portainerlab import docker
from simplon.model.carrierspec import Certificates

PEBBLE = "ghcr.io/letsencrypt/pebble:2@sha256:0c81f05db371f436c97fb894bd6d2ab8fc9c8e2ce40f8bef8a8e15941bcd75ef"
TEST_DNS = "ghcr.io/letsencrypt/pebble-challtestsrv:2@sha256:0152c8cb506e2ecba2900ed47d23932e27e3e6575a7d2c8ef93c7719ee3dea4c"


def free() -> int:
    with closing(socket.socket()) as probe:
        probe.bind(("0.0.0.0", 0))
        return int(probe.getsockname()[1])


def machine() -> str:
    """This machine's address as a container sees it; nothing is sent."""
    with closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as probe:
        probe.connect(("192.0.2.1", 9))
        return str(probe.getsockname()[0])


class Zone:
    """What the DNS provider of the test does with an entry: `answer` other than 200 refuses it."""

    answer = 200


@contextmanager
def authority(mark: str, root: Path):
    """Pebble with its DNS server: (its port, the address of the provider, the root of its certificates)."""
    network, port, roots, manage = f"si1408-acme-{mark}", free(), free(), free()

    class Provider(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            said = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if Zone.answer == 200:
                path, body = ("set-txt", {"host": said["fqdn"], "value": said["value"]}) if self.path == "/present" else (
                    "clear-txt", {"host": said["fqdn"]})
                urllib.request.urlopen(f"http://127.0.0.1:{manage}/{path}", json.dumps(body).encode(), timeout=10).close()
            self.send_response(Zone.answer)
            self.end_headers()

        def log_message(self, *_):
            pass

    provider = http.server.ThreadingHTTPServer(("0.0.0.0", 0), Provider)
    threading.Thread(target=provider.serve_forever, daemon=True).start()
    names = [f"si1408-dns-{mark}", f"si1408-pebble-{mark}"]
    docker("network", "create", network)
    try:
        docker("run", "-d", "--name", names[0], "--network", network, "-p", f"127.0.0.1:{manage}:8055", TEST_DNS)
        docker("create", "--name", names[1], "--network", network, "-e", "PEBBLE_VA_NOSLEEP=1", "-p", f"{port}:14000",
               "-p", f"127.0.0.1:{roots}:15000", PEBBLE, "-dnsserver", f"{names[0]}:8053")
        # Pebble takes one of its profiles by chance, and the other one's certificates end within a week
        docker("cp", f"{names[1]}:/test/config/pebble-config.json", str(root / "pebble.json"))
        settings = json.loads((root / "pebble.json").read_text())
        settings["pebble"]["profiles"] = {"default": settings["pebble"]["profiles"]["default"]}
        (root / "pebble.json").write_text(json.dumps(settings), encoding="utf-8")
        docker("cp", str(root / "pebble.json"), f"{names[1]}:/test/config/pebble-config.json")
        docker("start", names[1])
        docker("cp", f"{names[1]}:/test/certs/pebble.minica.pem", str(root / "pebble.pem"))
        known = ssl._create_unverified_context()
        deadline = time.monotonic() + 60
        while True:
            try:
                with urllib.request.urlopen(f"https://127.0.0.1:{roots}/roots/0", timeout=5, context=known) as answer:
                    (root / "root.pem").write_bytes(answer.read())
                break
            except OSError:
                assert time.monotonic() < deadline, "Pebble did not answer"
                time.sleep(1)
        yield port, f"http://{machine()}:{provider.server_port}", root
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", *names], capture_output=True, timeout=60)
        subprocess.run(["docker", "network", "rm", network], capture_output=True, timeout=60)
        provider.shutdown()
        provider.server_close()


def with_the_test_authority(real, root: Path):
    """The proxy's document, and what a real one does not need: where Pebble is, and that Traefik trusts it."""
    def compose(certificates: "Certificates | None" = None) -> str:
        first, _, rest = real(certificates).partition("\n") if certificates is not None else ("", "", real(certificates))
        if certificates is None:
            return rest
        document = yaml.safe_load(rest)
        proxy = document["services"]["proxy"]
        proxy["extra_hosts"] = [f"pebble:{machine()}"]
        proxy["command"].append("--certificatesresolvers.public.acme.cacertificates=/pebble.pem")
        proxy["configs"] = [{"source": "pebble", "target": "/pebble.pem"}]
        document["configs"] = {"pebble": {"content": (root / "pebble.pem").read_text()}}
        return f"{first}\n{yaml.safe_dump(document, sort_keys=False)}"
    return compose
