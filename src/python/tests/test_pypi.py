"""adapters.pypi against a real local server: the adapter takes `index=`, nothing is mocked (si#536)."""
import json
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from simplon.adapters import pypi

RELEASE = {
    "urls": [
        {"filename": "simplon-1.0-py3-none-any.whl", "url": "https://files.example/simplon-1.0-py3-none-any.whl",
         "digests": {"sha256": "aa" * 32}, "packagetype": "bdist_wheel"},
        {"filename": "simplon-1.0.tar.gz", "url": "https://files.example/simplon-1.0.tar.gz",
         "digests": {"sha256": "bb" * 32}, "packagetype": "sdist"},
    ]
}

ROUTES = {
    "/pypi/simplon/1.0/json": (200, json.dumps(RELEASE)),
    "/pypi/broken/1.0/json": (500, "boom"),
    "/pypi/nourls/1.0/json": (200, json.dumps({"info": {}})),
    "/pypi/garbage/1.0/json": (200, "not json"),
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/pypi/slow/1.0/json":
            time.sleep(1.5)
        if self.path == "/pypi/hangup/1.0/json":
            self.close_connection = True          # no status line: the client sees RemoteDisconnected
            return
        status, body = ROUTES.get(self.path, (404, "not found"))
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def index():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_files_lists_wheel_and_sdist(index):
    got = pypi.files("simplon", "1.0", index=index)
    assert got == (
        pypi.File("simplon-1.0-py3-none-any.whl", "https://files.example/simplon-1.0-py3-none-any.whl",
                  "aa" * 32, "bdist_wheel"),
        pypi.File("simplon-1.0.tar.gz", "https://files.example/simplon-1.0.tar.gz", "bb" * 32, "sdist"),
    )


def test_an_unlisted_version_says_not_listed(index):
    with pytest.raises(pypi.PyPIError, match=r"simplon 9\.9 is not listed on .*rerun"):
        pypi.files("simplon", "9.9", index=index)


def test_a_500_is_an_error_not_an_empty_list(index):
    with pytest.raises(pypi.PyPIError, match="500"):
        pypi.files("broken", "1.0", index=index)


def test_a_body_without_urls_is_an_error(index):
    with pytest.raises(pypi.PyPIError, match="urls"):
        pypi.files("nourls", "1.0", index=index)


def test_a_body_that_is_not_json_is_an_error(index):
    with pytest.raises(pypi.PyPIError, match="JSON"):
        pypi.files("garbage", "1.0", index=index)


def test_a_timeout_names_the_limit(index):
    with pytest.raises(pypi.PyPIError, match=r"0\.2"):
        pypi.files("slow", "1.0", index=index, timeout=0.2)


def test_a_connection_closed_without_an_answer_is_an_error(index):
    # urllib wraps OSError only around sending the request; a server that hangs up before the status line
    # raises http.client.RemoteDisconnected from reading the response
    with pytest.raises(pypi.PyPIError, match=r"hangup/1\.0/json.*rerun"):
        pypi.files("hangup", "1.0", index=index)


def test_a_version_that_was_just_uploaded_is_waited_for_and_no_other(index, monkeypatch, capsys):
    # arrange: listed at the third question
    asked = []

    def late(name, version, *_):
        asked.append(name)
        if len(asked) < 3:
            raise pypi.NotListed("not yet")
        return ()
    monkeypatch.setattr(pypi, "_files", late)

    # act / assert
    assert pypi.files("simplon", "1.0", index=index, uploaded=True) == () and len(asked) == 3
    said = capsys.readouterr()
    assert (said.out + said.err).count(f"waiting for {index} to list simplon 1.0, which was just uploaded") == 2
    asked.clear()
    with pytest.raises(pypi.NotListed):
        pypi.files("simplon", "1.0", index=index)
    assert len(asked) == 1


def test_the_wait_for_an_upload_ends(index, monkeypatch):
    slept = []
    monkeypatch.setattr(pypi, "LAG_PAUSE", 20.0)
    monkeypatch.setattr(pypi.time, "sleep", slept.append)
    with pytest.raises(pypi.NotListed, match="is not listed on"):
        pypi.files("simplon", "9.9", index=index, uploaded=True)
    assert sum(slept) == 300


def test_once_does_not_ask_again(monkeypatch):
    # arrange
    asked = []

    def silent(url, timeout):
        asked.append(url)
        raise urllib.error.URLError(ConnectionRefusedError("refused"))
    monkeypatch.setattr(pypi.urllib.request, "urlopen", silent)

    # act / assert
    with pytest.raises(pypi.PyPIError, match="refused"):
        pypi.files("simplon", "1.0", once=True)
    assert len(asked) == 1
