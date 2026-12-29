"""A TLS server on this machine whose certificate nobody vouches for: what an upload must refuse to talk to (si#1441, si#1446)."""
from __future__ import annotations

import contextlib
import http.server
import ssl
import threading
from collections.abc import Iterator
from pathlib import Path

from test_fetch import _certificate


@contextlib.contextmanager
def serve(directory: Path, status: int, answer: bytes) -> Iterator[tuple[int, str, list[tuple[str, str]]]]:
    """The port at `localhost`, the certificate's path for whoever is to trust it, and the requests that arrived."""
    certificate, key = _certificate(directory)
    seen: list[tuple[str, str]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _any(self) -> None:
            if self.headers.get("Transfer-Encoding") == "chunked":
                while size := int(self.rfile.readline(), 16):
                    self.rfile.read(size + 2)
                self.rfile.readline()
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append((self.command, self.path))
            self.send_response(status)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        do_GET = do_POST = do_PUT = _any    # noqa: N815

        def log_message(self, *_: object) -> None:
            pass

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)

    class Server(http.server.ThreadingHTTPServer):
        def finish_request(self, request, client_address) -> None:     # the handshake in the connection's own thread
            try:
                with context.wrap_socket(request, server_side=True) as secured:
                    super().finish_request(secured, client_address)
            except (ssl.SSLError, OSError):
                pass

    httpd = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        yield httpd.server_port, str(certificate), seen
    finally:
        httpd.shutdown()
        httpd.server_close()
