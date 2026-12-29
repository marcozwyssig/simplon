"""A time limit for a request as a whole, where the kernel opens the connection itself (si#1441, si#1446).

The limits of `urllib` and `requests` are limits for each wait. Measured: against a server whose answer trickles, an upload to a GitHub
release, a Maven file and a NuGet package were all still waiting long after their limit. A tool that uploads (`oras`, `docker`, `ovsx`) is a process,
and its limit is `run`'s `timeout=`.
"""
from __future__ import annotations

import http.client
import socket
import threading
import urllib.request
from typing import Any


class End:
    """The end of one request as a whole. The limit `requests` takes is one for each wait, so an answer of one byte every few seconds never
    meets it, in the headers either, where nobody but the socket can be asked. So at the end the socket is shut down, and whoever
    waits on it gets an error."""

    def __init__(self, seconds: float) -> None:
        self.over = False
        self._watched: list[socket.socket] = []
        self._lock = threading.Lock()
        self._timer = threading.Timer(seconds, self._now)
        self._timer.daemon = True

    def __enter__(self) -> "End":
        self._timer.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._timer.cancel()
        with self._lock:
            for watched in self._watched:
                watched.close()
            self._watched.clear()

    def allow(self, seconds: float) -> None:
        """`seconds` from now on instead of what is left: once the size of an answer is known, its time is."""
        with self._lock:
            self._timer.cancel()
            self._timer = threading.Timer(seconds, self._now)
            self._timer.daemon = True
            if not self.over:
                self._timer.start()

    def watch(self, sock: socket.socket) -> None:
        """Hold a second handle on the connection: TLS takes the first one over, and a shutdown reaches both."""
        with self._lock:
            if self.over:
                raise TimeoutError("the time for the whole request is over")
            self._watched.append(sock.dup())

    def connect(self, *args: Any, **kwargs: Any) -> socket.socket:
        """`socket.create_connection`, watched."""
        sock = socket.create_connection(*args, **kwargs)
        try:
            self.watch(sock)
        except BaseException:
            sock.close()
            raise
        return sock

    def _now(self) -> None:
        with self._lock:
            self.over = True
            for watched in self._watched:
                try:
                    watched.shutdown(socket.SHUT_RDWR)
                except OSError:     # closed by the other side already
                    pass


def opener(end: End) -> urllib.request.OpenerDirector:
    """urllib's opener with connections that end with `end`, through a proxy too."""
    def watched(kind: Any) -> Any:
        def connection(*args: Any, **kwargs: Any) -> Any:
            made = kind(*args, **kwargs)
            made._create_connection = end.connect
            return made
        return connection

    class Http(urllib.request.HTTPHandler):
        def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
            return self.do_open(watched(http.client.HTTPConnection), req)

    class Https(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
            return self.do_open(watched(http.client.HTTPSConnection), req)

    return urllib.request.build_opener(Http, Https)
