"""An upload to a GitHub release that gets no answer (si#1441): a limit for it as a whole, one more try, and a line for each file.

A real server on this machine and the real PyGithub; both places that upload go through it. THE LIMIT: what GitHub leaves behind of an
upload that broke off is its documentation's word (an empty asset with the state `starter`), not measured there."""
from __future__ import annotations

import hashlib
import io
import os
import re
import socket
import sys
import threading
import time

import pytest
from github import Auth, Github, GithubException
from github.GitRelease import GitRelease
from github.GitReleaseAsset import GitReleaseAsset

import githubstandin
import selfsigned
from simplon.adapters import github

RELEASE = 7
NAME = "tool-linux"
BODY = b"the tested bytes\n"
OURS = hashlib.sha256(BODY).hexdigest()


@pytest.fixture
def api(monkeypatch):
    """The stand-in, with every time scaled down: a question 1 s, an upload as a whole 2 s, no pause before the second try."""
    shared = githubstandin.state()
    shared["releases"].append(githubstandin.release(RELEASE, "v1", draft=True))
    base, stop = githubstandin.serve(shared)
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token-1441")
    monkeypatch.setenv("GITHUB_API_URL", base)
    monkeypatch.setenv("GITHUB_REPOSITORY", githubstandin.REPO)
    monkeypatch.setattr(github, "TIMEOUT_S", 1)
    monkeypatch.setattr(github, "SLOWEST", len(BODY))
    monkeypatch.setattr(github.askagain, "PAUSES", (0.0,))
    yield shared
    shared["held"] = False
    stop()


@pytest.fixture
def path(tmp_path):
    (tmp_path / "f").write_bytes(BODY)
    return tmp_path / "f"


def _release():
    return github.releases_for(github.repository(), "v1")[0]


def _attach(path):
    return github.attach(_release(), path, NAME, hashlib.sha256(path.read_bytes()).hexdigest())


def _names(monkeypatch, upload_host: str) -> str:
    """The API at `api.github.test` and the uploads at `upload_host`, both the stand-in. The base of the uploads."""
    port = os.environ["GITHUB_API_URL"].rpartition(":")[2]
    known = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: known(
        "127.0.0.1" if str(host).endswith("github.test") else host, *a, **k))
    monkeypatch.setenv("GITHUB_API_URL", f"http://api.github.test:{port}")
    return f"http://{upload_host}:{port}"


def _uploads(api) -> int:
    return sum(method == "POST" and asked.startswith("/uploads/") for method, asked, _ in api["requests"])


def _deleted(api) -> int:
    return sum(method == "DELETE" for method, _, _ in api["requests"])


def _held(api) -> list:
    return [(a["name"], a["state"], api["asset_bytes"][a["id"]]) for a in api["assets"]]


# --- the limit --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("does", ["head", "body", "silent", "stop"])
def test_an_upload_that_does_not_end_is_cut_off_and_sent_once_more(api, path, monkeypatch, capsys, does):
    # arrange: "stop" needs more than the sockets' buffers hold
    if does == "stop":
        path.write_bytes(BODY * 1_000_000)
        monkeypatch.setattr(github, "SLOWEST", len(BODY) * 1_000_000)
    api["uploads"] = [does]
    began = time.monotonic()

    # act
    made = _attach(path)

    # assert
    said = capsys.readouterr().out
    assert time.monotonic() - began < 15
    assert made.name == NAME and _uploads(api) == 2 and _held(api) == [(NAME, "uploaded", path.read_bytes())]
    assert f"sending {NAME} once more" in said


def test_an_upload_that_never_ends_is_red_after_the_second_try_and_names_the_file(api, path):
    # arrange
    api["uploads"] = ["head", "body"]
    began = time.monotonic()

    # act
    with pytest.raises(github.Unanswered, match=rf"could not upload {NAME}.*not finished within 2 s"):
        _attach(path)

    # assert
    assert _uploads(api) == 2 and _held(api) == [] and time.monotonic() - began < 15


@pytest.mark.parametrize("does", ["silent", "head"])
def test_an_upload_host_of_its_own_has_the_limit_too(api, path, monkeypatch, does):
    """si#1441's cause: PyGithub gives the connection to another host than the API's no time limit at all, and GitHub's upload host
    is `uploads.github.com`."""
    # arrange: both names lead to the stand-in
    api["uploads_at"] = _names(monkeypatch, "uploads.github.test")
    api["uploads"] = [does]
    began = time.monotonic()

    # act
    _attach(path)

    # assert
    assert _uploads(api) == 2 and _held(api) == [(NAME, "uploaded", BODY)] and time.monotonic() - began < 15


def test_the_token_goes_to_no_upload_host_outside_the_apis_domain(api, path, monkeypatch):
    # arrange: a name that ends like the API's and is another domain
    api["uploads_at"] = _names(monkeypatch, "uploads.notgithub.test")

    # act
    with pytest.raises(github.Unanswered, match="which is not of api.github.test"):
        _attach(path)

    # assert
    assert _uploads(api) == 0


def test_the_limit_grows_with_the_file(monkeypatch):
    monkeypatch.setattr(github, "SLOWEST", 1000)

    assert github.upload_limit(0) == github.TIMEOUT_S and github.upload_limit(54_000) == github.TIMEOUT_S + 54


# --- the second try ---------------------------------------------------------------------------------------


def test_a_file_that_github_stored_without_an_answer_is_not_sent_again(api, path, capsys):
    # arrange
    api["uploads"] = ["late"]

    # act
    made = _attach(path)

    # assert
    assert made.digest == f"sha256:{OURS}" and _uploads(api) == 1 and _deleted(api) == 0
    assert "is on the release complete, with this file's sha256" in capsys.readouterr().out


@pytest.mark.parametrize("does, deleted", [("cut", 0), ("half", 1), (503, 0), (429, 0)])
def test_a_half_asset_is_deleted_and_the_file_sent_again(api, path, capsys, does, deleted):
    # arrange
    api["uploads"] = [does]

    # act
    _attach(path)

    # assert
    assert _uploads(api) == 2 and _deleted(api) == deleted and _held(api) == [(NAME, "uploaded", BODY)]
    assert ("deleting the unfinished" in capsys.readouterr().out) == bool(deleted)


def test_a_foreign_file_of_the_name_is_deleted_and_ours_sent(api, path, capsys):
    # arrange: another run's, which GitHub answers with 422 already_exists
    api["assets"].append({"id": 50, "release_id": RELEASE, "name": NAME, "size": len(BODY), "state": "uploaded", "digest": "sha256:00"})
    api["asset_bytes"][50] = BODY.upper()

    # act
    _attach(path)

    # assert
    assert _uploads(api) == 2 and _held(api) == [(NAME, "uploaded", BODY)]
    assert "already_exists" in capsys.readouterr().out


def test_a_file_stored_only_after_the_second_try_began_is_done(api, path):
    # arrange
    api["uploads"] = ["after"]

    # act
    made = _attach(path)

    # assert: the second try got `already_exists`, and what is there is ours
    assert made.digest == f"sha256:{OURS}" and _uploads(api) == 2 and _deleted(api) == 0


@pytest.mark.parametrize("status", [401, 403, 404, 422])
def test_a_refusal_is_not_tried_again(api, path, status):
    # arrange
    api["uploads"] = [status]

    # act
    with pytest.raises(GithubException) as refused:
        _attach(path)

    # assert
    assert refused.value.status == status and _uploads(api) == 1


def test_a_draft_that_cannot_be_listed_after_a_lost_upload_says_both(api, path):
    # arrange
    release = _release()
    api["uploads"] = ["silent"]
    api["fail"][("GET", f"/repos/{githubstandin.REPO}/releases/{RELEASE}/assets")] = 500

    # act
    with pytest.raises(github.Unanswered) as lost:
        github.attach(release, path, NAME, OURS)

    # assert
    assert f"could not upload {NAME}" in str(lost.value) and "could not list" in str(lost.value) and _uploads(api) == 1


# --- the lines --------------------------------------------------------------------------------------------


def test_the_line_before_an_upload_is_out_while_it_runs_and_one_with_the_seconds_follows(api, path, monkeypatch):
    # arrange: a stdout that is a pipe, so what is not flushed is not out; looked at when the upload is on its way
    out = []

    class Pipe(io.RawIOBase):
        def writable(self):
            return True

        def write(self, data):
            out.append(bytes(data).decode())
            return len(data)

    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BufferedWriter(Pipe()), encoding="utf-8"))
    seen = []
    known = github.upload

    def upload(*args):
        seen.append("".join(out))
        return known(*args)
    monkeypatch.setattr(github, "upload", upload)

    # act
    _attach(path)

    # assert
    assert f"uploading {NAME} ({len(BODY)} B)" in seen[0]
    assert re.search(rf"uploaded {NAME} \({len(BODY)} B\) in \d+ s", "".join(out))


# --- listing and deleting (si#1446) -----------------------------------------------------------------------


@pytest.fixture
def trickling(monkeypatch):
    """A release whose API trickles a header for ever."""
    listener = socket.create_server(("127.0.0.1", 0))

    def answer(conn) -> None:
        try:
            conn.recv(65536)
            conn.sendall(b"HTTP/1.1 200 OK\r\nX-More: ")
            for _ in range(600):
                conn.sendall(b" ")
                time.sleep(0.05)
        except OSError:
            pass

    def accept() -> None:
        while True:
            try:
                threading.Thread(target=answer, args=(listener.accept()[0],), daemon=True).start()
            except OSError:
                return
    threading.Thread(target=accept, daemon=True).start()
    monkeypatch.setattr(github, "TIMEOUT_S", 1)
    base = f"http://127.0.0.1:{listener.getsockname()[1]}"
    client = Github(auth=Auth.Token("t"), base_url=base, timeout=1, retry=None)
    yield client.requester, base
    listener.close()


@pytest.mark.parametrize("ask, said", [
    (lambda requester, base: github.assets(GitRelease(requester, {}, {"id": 7, "url": f"{base}/r/7"}, completed=True)), "could not list the assets of release 7"),
    (lambda requester, base: github.delete(GitReleaseAsset(requester, {}, {"name": "f", "url": f"{base}/a/1"}, completed=True)), "could not delete asset f"),
])
def test_listing_and_deleting_end_when_the_answer_trickles(trickling, ask, said):
    # act: in a thread, because without the limit it does not end
    ended: list = []

    def go() -> None:
        try:
            ask(*trickling)
        except github.Unanswered as lost:
            ended.append(str(lost))
    working = threading.Thread(target=go, daemon=True)
    working.start()
    working.join(8)

    # assert
    assert ended == [f"{said}: not finished within 1 s"]


def test_a_release_with_more_assets_than_a_page_is_listed_whole(api):
    # arrange: one page exactly full, and one more
    api["assets"] += [{"id": n, "release_id": RELEASE, "name": f"a{n}", "size": 1, "state": "uploaded", "digest": "sha256:0"} for n in range(101)]

    # act
    names = [each.name for each in github.assets(_release())]

    # assert
    assert names == [f"a{n}" for n in range(101)]


# --- what the review of si#1441 found ---------------------------------------------------------------------


def _listed(api) -> int:
    return sum(method == "GET" and asked.endswith(f"/releases/{RELEASE}/assets") for method, asked, _ in api["requests"])


def test_a_whole_asset_without_a_digest_is_looked_at_again_and_never_deleted(api, path, monkeypatch):
    # arrange: ours, stored without an answer, and GitHub names no digest: not known is not foreign
    monkeypatch.setattr(github.askagain, "PAUSES", (0.0, 0.0, 0.0))
    api["asset_digest"] = "none"
    api["uploads"] = ["late"]

    # act
    with pytest.raises(github.Unanswered, match=f"could not upload {NAME}.*names no digest.*nothing was deleted"):
        _attach(path)

    # assert
    assert _listed(api) == 3 and _deleted(api) == 0 and _uploads(api) == 1 and _held(api) == [(NAME, "uploaded", BODY)]


def test_a_digest_that_comes_later_decides(api, path, monkeypatch):
    # arrange
    monkeypatch.setattr(github.askagain, "PAUSES", (0.0, 0.0, 0.0))
    api["asset_digest"] = "none"
    api["uploads"] = ["late"]
    known = github.assets

    def assets(release):
        if _listed(api) == 2:
            api["assets"][0]["digest"] = f"sha256:{OURS}"
        return known(release)
    monkeypatch.setattr(github, "assets", assets)

    # act
    made = _attach(path)

    # assert
    assert made.digest == f"sha256:{OURS}" and _uploads(api) == 1 and _deleted(api) == 0


def test_an_asset_in_a_state_nobody_knows_is_not_deleted(api, path):
    # arrange
    api["assets"].append({"id": 50, "release_id": RELEASE, "name": NAME, "size": 3, "state": "scanning"})
    api["asset_bytes"][50] = b"abc"

    # act
    with pytest.raises(github.Unanswered, match="'scanning'"):
        _attach(path)

    # assert
    assert _deleted(api) == 0


def test_a_half_asset_that_is_gone_before_the_delete_is_no_failure(api, path, monkeypatch):
    # arrange: GitHub clears it away between the look and the delete, which it answers with 404
    api["uploads"] = ["half"]
    known = github.delete

    def delete(asset):
        api["assets"].clear()
        known(asset)
    monkeypatch.setattr(github, "delete", delete)

    # act
    _attach(path)

    # assert
    assert _deleted(api) == 1 and _uploads(api) == 2 and _held(api) == [(NAME, "uploaded", BODY)]


@pytest.mark.parametrize("to", ["http://127.0.0.1/elsewhere", "https://elsewhere.test/x"])
def test_a_redirect_of_an_upload_is_red_and_not_followed(api, path, to):
    # arrange: PyGithub follows the first with a file it has closed, and raises a RuntimeError for the second
    api["uploads"] = [to, to]

    # act
    with pytest.raises(github.Unanswered, match=f"could not upload {NAME}.*HTTP 301"):
        _attach(path)

    # assert
    assert _held(api) == [] and not any(asked == "/elsewhere" for _, asked, _ in api["requests"])


def test_an_upload_that_is_answered_with_another_success_than_201_is_not_taken_for_one(api, path):
    api["uploads"] = [200]

    with pytest.raises(github.Unanswered, match="HTTP 200 and names no asset"):
        github.upload(_release(), path, NAME)


def test_a_delete_that_is_answered_with_a_redirect_is_no_delete(api, path):
    # arrange
    api["assets"].append({"id": 50, "release_id": RELEASE, "name": NAME, "size": 1, "state": "uploaded", "digest": "sha256:00"})
    held = github.assets(_release())[0]
    api["fail"][("DELETE", "/")] = 302

    # act, assert
    with pytest.raises(github.Unanswered, match=f"could not delete asset {NAME}.*HTTP 302"):
        github.delete(held)


@pytest.mark.parametrize("base, to", [
    ("https://api.github.test", "http://uploads.github.test/x{?name}"),
    ("https://api.github.test", "https://uploads.github.test:8443/x{?name}"),
    ("https://github.test:8443/api/v3", "https://github.test/api/uploads/x{?name}"),
])
def test_the_token_goes_to_no_other_scheme_or_port(monkeypatch, path, base, to):
    # arrange: nothing may be asked at all
    asked: list = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: asked.append(host) or (_ for _ in ()).throw(OSError("asked")))
    client = Github(auth=Auth.Token("t"), base_url=base, retry=None)

    # act
    with pytest.raises(github.Unanswered, match="so neither the token nor a file is sent there"):
        github.upload(GitRelease(client.requester, {}, {"id": 7, "upload_url": to}, completed=True), path, NAME)

    # assert
    assert asked == []


def test_an_upload_host_with_a_certificate_nobody_vouches_for_gets_nothing(tmp_path, path, monkeypatch):
    # arrange
    for name in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        monkeypatch.delenv(name, raising=False)
    with selfsigned.serve(tmp_path, 201, b'{"id": 1, "name": "tool-linux"}') as (port, certificate, seen):
        base = f"https://localhost:{port}"
        client = Github(auth=Auth.Token("t"), base_url=base, retry=None)
        release = GitRelease(client.requester, {}, {"id": 7, "upload_url": f"{base}/x{{?name}}"}, completed=True)

        # act
        with pytest.raises(github.Unanswered, match="(?i)certificate"):
            github.upload(release, path, NAME)
        untrusted = list(seen)
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", certificate)
        made = github.upload(release, path, NAME)

    # assert: the same server gets the file once its certificate is trusted, so it was the check
    assert untrusted == [] and made.name == NAME and len(seen) == 1


def test_connecting_has_a_limit_of_its_own_that_does_not_grow_with_the_file(path, monkeypatch):
    # arrange: a listener whose queue is full, so a further connection is never made; the limits of a big file
    monkeypatch.setattr(github, "TIMEOUT_S", 1)
    monkeypatch.setattr(github, "UPLOAD_BYTES_PER_S", 1)
    monkeypatch.setattr(github, "SLOWEST", 1)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(0)
    waiting = []
    for _ in range(4):
        one = socket.socket()
        one.setblocking(False)
        one.connect_ex(listener.getsockname())
        waiting.append(one)
    base = f"http://127.0.0.1:{listener.getsockname()[1]}"
    client = Github(auth=Auth.Token("t"), base_url=base, retry=None)
    began = time.monotonic()

    # act
    with pytest.raises(github.Unanswered):
        github.upload(GitRelease(client.requester, {}, {"id": 7, "upload_url": f"{base}/x"}, completed=True), path, NAME)

    # assert
    assert time.monotonic() - began < 6
    for one in (*waiting, listener):
        one.close()


def test_an_upload_answered_with_201_and_no_asset_is_not_taken_for_one(tmp_path, path, monkeypatch):
    with selfsigned.serve(tmp_path, 201, b"[]") as (port, certificate, _):
        monkeypatch.setenv("REQUESTS_CA_BUNDLE", certificate)
        base = f"https://localhost:{port}"
        client = Github(auth=Auth.Token("t"), base_url=base, retry=None)

        with pytest.raises(github.Unanswered, match="HTTP 201 and names no asset"):
            github.upload(GitRelease(client.requester, {}, {"id": 7, "upload_url": f"{base}/x"}, completed=True), path, NAME)
