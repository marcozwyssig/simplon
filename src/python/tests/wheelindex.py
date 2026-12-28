"""A package index of small wheels on this machine, for tests that let a real pip install (si#1403). Over http and on
localhost, which pip takes without being told to trust it; over https with a certificate, for the network's package server."""
from __future__ import annotations

import hashlib
import http.server
import io
import ssl
import threading
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def wheel(name: str, version: str, code: str = "", needs: "tuple[str, ...]" = (), tag: str = "py3-none-any",
          files: "dict[str, str] | None" = None) -> "tuple[str, bytes]":
    """(file name, bytes) of a wheel with one module `name`, or with `files`."""
    module, packed = name.replace("-", "_"), io.BytesIO()
    info = f"{module}-{version}.dist-info"
    with zipfile.ZipFile(packed, "w") as archive:
        for path, text in {**(files or {f"{module}.py": code}),
                           f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
                                               + "".join(f"Requires-Dist: {need}\n" for need in needs),
                           f"{info}/WHEEL": f"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: {tag}\n"}.items():
            archive.writestr(zipfile.ZipInfo(path), text)
        archive.writestr(zipfile.ZipInfo(f"{info}/RECORD"), "")
    return f"{module}-{version}-{tag}.whl", packed.getvalue()


class Index:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.sent: dict[str, bytes] = {}   # other bytes than the list promises
        self.sums = True
        self.down = False
        self.pages: dict[str, bytes] = {}  # what a list answers instead of its own
        self.asked: list[str] = []
        self.url = ""

    def add(self, *args: object, **more: object) -> str:
        name, content = wheel(*args, **more)  # type: ignore[arg-type]
        self.files[name] = content
        return hashlib.sha256(content).hexdigest()

    def answer(self, path: str) -> "tuple[int, bytes]":
        if self.down:
            return 503, b""
        last = path.rstrip("/").rpartition("/")[2]
        if "/simple/" not in path:
            return (200, self.sent.get(last, self.files[last])) if last in self.files else (404, b"")
        if last in self.pages:
            return 200, self.pages[last]
        mine = {name: content for name, content in self.files.items()
                if name.partition("-")[0].replace("_", "-").lower() == last}
        rows = (f'<a href="/files/{name}{"#sha256=" + hashlib.sha256(content).hexdigest() if self.sums else ""}">{name}</a>'
                for name, content in mine.items())
        return (200, "".join(rows).encode()) if mine else (404, b"")


@contextmanager
def serving(certificate: "Path | None" = None) -> Iterator[Index]:
    index = Index()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            index.asked.append(self.path)
            code, body = index.answer(self.path)
            self.send_response(code)
            self.send_header("Content-Type", "text/html" if "/simple/" in self.path else "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if certificate is not None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    index.url = f"http{'s' if certificate else ''}://localhost:{server.server_port}/simple"
    try:
        yield index
    finally:
        server.shutdown()
        server.server_close()
