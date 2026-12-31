"""A local stand-in for the part of the GitHub REST API the release coordinates speak (si#486).

Real HTTP on 127.0.0.1, so PyGithub really runs: a mock of PyGithub would test our assumption about it,
not its behaviour. One repository, `o/n`, and only the routes the adapters call:

    GET   /repos/o/n                         the repository (404 when `state["repo"]` is None)
    GET   /repos/o/n/releases/tags/<tag>     PUBLISHED releases only, as GitHub answers it
    GET   /repos/o/n/releases?per_page&page  every release, drafts included, paged
    POST  /repos/o/n/releases                create
    PATCH /repos/o/n/releases/<id>           update
    GET   /repos/o/n/releases/<id>/assets    the release's assets, paged
    POST  /uploads/repos/o/n/releases/<id>/assets?name=
                                             upload the raw body as an asset (si#553): `upload_url` on every
                                             release points here in GitHub's URI-template form; the answer
                                             carries `digest: "sha256:<hex>"` as real GitHub does (measured
                                             2026-10-28), and a taken name is 422 with `errors: [{resource:
                                             ReleaseAsset, code: already_exists, field: name}]`
    GET   /repos/o/n/releases/assets/<id>    one asset (si#685): PyGithub asks it to complete a listed asset
                                             whose answer lacked an attribute, `digest` among them; asked for
                                             `application/octet-stream` with `state["storage"]` set, 302 to that
                                             url (si#1057), as GitHub was measured to answer (si#900)
    DELETE /repos/o/n/releases/assets/<id>   delete an asset
    GET   /repos/o/n/actions/workflows/<file>[/runs]
                                             the workflow, and `state["runs"]` filtered by event and head_sha (si#1321)
    POST  /repos/o/n/actions/workflows/<file>/dispatches   with `state["origin"]`, a bare repository, the run is listed too
                                             start it on a ref (si#1190): 204, kept in `state["dispatched"]` as (file, ref)
    GET   /repos/o/n/pulls?state&head&base   `state["pulls"]`, those that match, newest first; POST opens one (422 when one is open for
                                             the head, as GitHub answers), PATCH /pulls/<n> changes title and body
    POST  /repos/o/n/branches/<b>/rename     rename `b` to the body's `new_name` (si#1020): 201, 404, 422;
                                             see `_rename`
    GET, PUT /repos/o/n/actions/permissions/fork-pr-contributor-approval
                                             `state["fork_approval"]` (si#1465)
    POST  /repos/o/n/check-runs              create a check run (si#1112): 201 with the body, an `id` and an
                                             `html_url`, kept in `state["check_runs"]`; 422 without `name` or
                                             `head_sha`, as GitHub answers a body missing a required field
    GET   /users/<owner>/packages/container/<name>
                                             a container package (si#1127): `state["packages"]` maps
                                             "<owner>/<name>" to the body GitHub answers; any other is 404
                                             "Package not found." - measured 2026-12-14, the answer both for
                                             a package that does not exist and for one this token cannot read
    GET   /repos/o/n/contents/<path>?ref=<r> a file (base64 `content`, blob `sha`), or a JSON list when
                                             `path` is a directory of stored paths; `r` is a branch
                                             (default `main`) or a commit sha a PUT answered; 404 for a
                                             missing file, branch or commit (si#535)
    PUT   /repos/o/n/contents/<path>         create or update on `branch`: 404 for an unknown branch (the
                                             stand-in's assumption, not measured against real GitHub; the
                                             adapter refuses on any error status either way),
                                             409 when `sha` is not the stored blob's, 422 when the file
                                             exists and no `sha` was sent; answers the new commit's sha

`state["files"]` holds `{(branch, path): bytes}` and `state["branches"]` the branches that exist;
`state["commits"]` maps each commit sha a PUT answered to that branch's files at that commit.
`state["race"]`, when set to bytes, is written to the file by "another writer" just before the next PUT
is handled, so the PUT's sha is stale; `state["corrupt_readback"]` makes a GET by commit sha answer
different bytes than were stored, and `state["fail_readback"]` (a status) makes it fail.
`state["large"]` names the kinds of ref, `"branch"` and/or `"commit"`, at which a file answers as one over
1 MB does: `encoding: "none"`, `content` empty.
`state["assets"]` lists the uploaded assets (each with its `release_id`) and `state["asset_bytes"]` maps
an asset id to the bytes uploaded; `state["asset_digest"]` is what an upload's answer says about the content:
`"real"` (default) the sha256 GitHub computes, `"none"` no `digest` key at all (an API that does not send one),
`"wrong"` a digest of other bytes.
A create of a PUBLISHED release for a tag a published release already carries is 422 `already_exists`
(si#685; the stand-in's assumption, NOT measured: measuring it publishes a release and creates a tag).
`state["rival"]`, when True, makes "another matrix cell" create the published release for the tag just
before the next create is handled, so that create loses the race.
`state["upload_delay"]` is how many seconds an upload waits, after its body arrived, before it answers (si#685).
`state["uploads"]` is what the server does with each upload in turn, then as always (si#1441): "head" and "body" trickle an
answer that never ends, "silent" gives none, "stop" stops reading the file, "cut" closes in the middle of it, "late" stores the
file and gives no answer, "half" answers 502 and leaves the empty asset with the state `starter` that GitHub's documentation names,
"after" gives no answer and stores the file only when the next upload has begun, a number is that status, and a url a 301 to it.
`state["uploads_at"]` is the base of `upload_url` where it is another host than the API's, as on github.com.
`state["fail"]` forces a status for a `(method, path prefix)`; `state["keep_draft"]` makes a PATCH answer
200 while leaving `draft` as it was (a proxy, a race); `state["force_public"]` makes a PATCH answer with the release public whatever was asked;
`state["secrets"]` lists the names of the repository's Actions secrets (si#1251; never values);
`state["requests"]` records every call as (method, path, body) and `state["auth"]` the Authorization header of
each, at the same index.
"""
from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

REPO = "o/n"


def state(**overrides: Any) -> dict:
    """A fresh state: a visible repository with no releases."""
    fresh: dict[str, Any] = {"repo": {"full_name": REPO}, "releases": [], "fail": {}, "requests": [],
                             "auth": [], "keep_draft": False,
                             "files": {}, "branches": {"main"}, "commits": {}, "race": None,
                             "corrupt_readback": False, "fail_readback": None, "large": set(), "assets": [], "asset_bytes": {}, "asset_digest": "real",
                             "check_runs": [], "pulls": [], "dispatched": [], "packages": {}, "rival": False, "upload_delay": 0.0,
                             "uploads": [], "uploads_at": "", "pending": None}
    fresh.update(overrides)
    return fresh


def release(rid: int, tag: str, *, draft: bool, body: str = "", name: str = "") -> dict:
    return {"id": rid, "tag_name": tag, "draft": draft, "body": body, "name": name or tag}


def blob_sha(content: bytes) -> str:
    """Git's blob sha, as GitHub names a file's content."""
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def serve(shared: dict) -> tuple[str, Callable[[], None]]:
    """Start the stand-in over `shared`; returns (base url, stop)."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args: object) -> None:   # quiet: pytest captures, the noise helps nobody
            pass

        def _send(self, status: int, payload: object) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _base(self) -> str:
            return f"http://{self.headers['Host']}"

        def _dressed(self, rel: dict) -> dict:
            base = self._base()
            # `prerelease` always, as GitHub sends it: without it PyGithub completes the object with a GET of
            # the release's own url, which is a request the real API never needs
            return {"prerelease": False, **rel, "url": f"{base}/repos/{REPO}/releases/{rel['id']}",
                    # A draft's page is not under its tag, as on GitHub: `releases/tag/untagged-<hash>`.
                    "upload_url": f"{shared['uploads_at'] or base}/uploads/repos/{REPO}/releases/{rel['id']}/assets{{?name,label}}",
                    "html_url": f"https://github.example/{REPO}/releases/tag/"
                                + (f"untagged-{rel['id']}" if rel["draft"] else rel["tag_name"])}

        def _handle(self, method: str) -> None:
            split = urlsplit(self.path)
            path = split.path
            length = int(self.headers.get("Content-Length") or 0)
            does = shared["uploads"].pop(0) if path.startswith("/uploads/") and shared["uploads"] else ""
            if does in ("stop", "cut"):
                shared["requests"].append((method, path, self.rfile.read(length // 2)))
                shared["auth"].append(self.headers.get("Authorization"))
                self._no_answer(does)
                return
            raw = self.rfile.read(length) if length else b""
            uploading = method == "POST" and split.path.startswith(f"/uploads/repos/{REPO}/releases/")
            body = raw if uploading else (json.loads(raw or b"null") if length else None)
            shared["requests"].append((method, path, body))
            shared["auth"].append(self.headers.get("Authorization"))   # parallel to "requests", same index
            for (m, prefix), status in shared["fail"].items():
                if m == method and path.startswith(prefix):
                    self._send(status, {"message": f"forced {status}"})
                    return
            if uploading:
                if shared["pending"] is not None:
                    self._store(*shared["pending"])
                    shared["pending"] = None
                target = (int(path.split("/")[-2]), parse_qs(split.query).get("name", [""])[0], raw)
                if isinstance(does, str) and does.startswith("http"):
                    self.send_response(301)
                    self.send_header("Location", does)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                elif isinstance(does, int):
                    self._send(does, {"message": f"scripted {does}"})
                elif does == "half":
                    self._store(target[0], target[1], b"", state="starter")
                    self._send(502, {"message": "Bad Gateway"})
                elif does:
                    if does == "late":
                        self._store(*target)
                    if does == "after":
                        shared["pending"] = target
                    self._no_answer(does)
                else:
                    self._upload(split.path, parse_qs(split.query), raw)
                return
            if method == "GET" and path.startswith("/users/") and "/packages/container/" in path:
                owner, _, name = path[len("/users/"):].partition("/packages/container/")
                found = shared["packages"].get(f"{owner}/{unquote(name)}")
                self._send(200 if found is not None else 404, found if found is not None else
                           {"message": "Package not found.", "status": "404"})
                return
            repo_path = f"/repos/{REPO}"
            if not path.startswith(repo_path) or shared["repo"] is None:
                self._send(404, {"message": "Not Found"})
                return
            rest = path[len(repo_path):]
            releases = shared["releases"]
            if method == "GET" and rest == "":
                self._send(200, {**shared["repo"], "url": f"{self._base()}{repo_path}", "id": 1})
            elif method == "GET" and rest.startswith("/releases/tags/"):
                tag = unquote(rest[len("/releases/tags/"):])
                found = [r for r in releases if r["tag_name"] == tag and not r["draft"]]
                if found:
                    self._send(200, self._dressed(found[0]))
                else:
                    self._send(404, {"message": "Not Found"})
            elif method == "GET" and rest == "/releases":
                query = parse_qs(split.query)
                per_page = int(query.get("per_page", ["30"])[0])
                page = int(query.get("page", ["1"])[0])
                chunk = releases[(page - 1) * per_page:page * per_page]
                self._send(200, [self._dressed(r) for r in chunk])
            elif method == "POST" and rest == "/releases":
                assert isinstance(body, dict)
                if shared["rival"]:
                    shared["rival"] = False
                    releases.append(release(max([r["id"] for r in releases], default=0) + 1, body["tag_name"],
                                            draft=False))
                if not body.get("draft") and any(r["tag_name"] == body["tag_name"] and not r["draft"]
                                                 for r in releases):
                    self._send(422, {"message": "Validation Failed", "errors": [
                        {"resource": "Release", "code": "already_exists", "field": "tag_name"}]})
                    return
                made = release(max([r["id"] for r in releases], default=0) + 1, body["tag_name"],
                               draft=bool(body.get("draft")), body=body.get("body", ""),
                               name=body.get("name", ""))
                made["target_commitish"] = body.get("target_commitish", "")
                releases.append(made)
                self._send(201, self._dressed(made))
            elif method == "GET" and rest.startswith("/releases/") and rest.endswith("/assets"):
                rid = int(rest[len("/releases/"):-len("/assets")])
                query = parse_qs(split.query)
                per_page = int(query.get("per_page", ["30"])[0])
                page = int(query.get("page", ["1"])[0])
                mine = [a for a in shared["assets"] if a["release_id"] == rid]
                self._send(200, [self._asset(a) for a in mine[(page - 1) * per_page:page * per_page]])
            elif method == "GET" and rest.startswith("/releases/assets/"):
                aid = int(rest[len("/releases/assets/"):])
                stored = next((a for a in shared["assets"] if a["id"] == aid), None)
                if stored and shared.get("storage") and self.headers.get("Accept") == "application/octet-stream":
                    self.send_response(302)
                    self.send_header("Location", shared["storage"])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._send(200 if stored else 404, self._asset(stored) if stored else {"message": "Not Found"})
            elif method == "DELETE" and rest.startswith("/releases/assets/"):
                aid = int(rest[len("/releases/assets/"):])
                if not any(a["id"] == aid for a in shared["assets"]):
                    self._send(404, {"message": "Not Found"})
                    return
                shared["assets"][:] = [a for a in shared["assets"] if a["id"] != aid]
                shared["asset_bytes"].pop(aid, None)
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif method == "POST" and rest.startswith("/actions/workflows/") and rest.endswith("/dispatches"):
                assert isinstance(body, dict)
                shared["dispatched"].append((rest.split("/")[3], body["ref"]))
                if shared.get("origin"):    # a bare repository: the run GitHub starts, on the commit the ref names there
                    sha = subprocess.run(["git", "-C", str(shared["origin"]), "rev-parse", body["ref"]], check=True,
                                         capture_output=True, text=True).stdout.strip()
                    shared.setdefault("runs", []).append({"id": len(shared["dispatched"]), "event": "workflow_dispatch",
                                                          "head_sha": sha, "head_branch": body["ref"]})
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif rest == "/pulls" or rest.startswith("/pulls/"):
                self._pulls(method, rest, parse_qs(split.query), body)
            elif method == "GET" and rest.startswith("/actions/workflows/"):
                asked = {k: v[0] for k, v in parse_qs(split.query).items()}
                name, _, listing = rest[len("/actions/workflows/"):].partition("/")
                if not listing:
                    self._send(200, {"id": 1, "path": f".github/workflows/{name}", "url": f"{self._base()}{path}"})
                    return
                runs = [r for r in shared.get("runs", []) if all(
                    r.get(key) == asked[key] for key in ("event", "head_sha", "head_branch") if key in asked)]
                self._send(200, {"total_count": len(runs), "workflow_runs": runs})
            elif method == "GET" and rest == "/actions/secrets":
                names = shared.get("secrets", [])
                self._send(200, {"total_count": len(names), "secrets": [
                    {"name": n, "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}
                    for n in names]})
            elif method == "GET" and rest.startswith("/contents/"):
                self._contents_get(unquote(rest[len("/contents/"):]), parse_qs(split.query))
            elif method == "PUT" and rest.startswith("/contents/"):
                assert isinstance(body, dict)
                self._contents_put(unquote(rest[len("/contents/"):]), body)
            elif method == "POST" and rest == "/check-runs":
                assert isinstance(body, dict)
                if not body.get("name") or not body.get("head_sha"):
                    self._send(422, {"message": "Invalid request.", "errors": ["name and head_sha are required"]})
                    return
                made = {**body, "id": len(shared["check_runs"]) + 1,
                        "html_url": f"https://github.example/{REPO}/runs/{len(shared['check_runs']) + 1}"}
                shared["check_runs"].append(made)
                self._send(201, made)
            elif rest == "/actions/permissions/fork-pr-contributor-approval" and method in ("GET", "PUT"):
                if method == "PUT":
                    shared["fork_approval"] = body["approval_policy"]
                    self.send_response(204)
                    self.end_headers()
                else:
                    self._send(200, {"approval_policy": shared["fork_approval"]})
            elif method == "POST" and rest.startswith("/branches/") and rest.endswith("/rename"):
                assert isinstance(body, dict)
                self._rename(unquote(rest[len("/branches/"):-len("/rename")]), body["new_name"])
            elif method == "PATCH" and rest.startswith("/releases/"):
                rid = int(rest[len("/releases/"):])
                target = next((r for r in releases if r["id"] == rid), None)
                if target is None:
                    self._send(404, {"message": "Not Found"})
                    return
                assert isinstance(body, dict)
                for key in ("body", "name", "tag_name", "prerelease", "target_commitish"):
                    if key in body:
                        target[key] = body[key]
                if "draft" in body and not shared["keep_draft"]:
                    target["draft"] = bool(body["draft"])
                if shared.get("force_public"):
                    target["draft"] = False
                self._send(200, self._dressed(target))
            else:
                self._send(404, {"message": "Not Found"})

        def _pulls(self, method: str, rest: str, query: dict, body: Any) -> None:
            pulls = shared["pulls"]
            if method == "GET" and rest == "/pulls":
                asked = {key: values[0] for key, values in query.items() if key in ("state", "head", "base")}
                self._send(200, [self._pull(p) for p in reversed(pulls) if all(p[key] == value for key, value in asked.items())]
                           if query.get("page", ["1"])[0] == "1" else [])
            elif method == "POST" and rest == "/pulls":
                head = f"{REPO.split('/')[0]}:{body['head']}"
                if any(p["head"] == head and p["state"] == "open" for p in pulls):
                    self._send(422, {"message": "Validation Failed"})
                    return
                number = len(pulls) + 1
                pulls.append({**body, "head": head, "state": "open", "number": number, "merged_at": None,
                              "url": f"{self._base()}/repos/{REPO}/pulls/{number}",
                              "html_url": f"https://github.example/{REPO}/pull/{number}"})
                self._send(201, self._pull(pulls[-1]))
            elif method == "PATCH":
                found = pulls[int(rest.rsplit("/", 1)[1]) - 1]
                found.update({key: body[key] for key in ("title", "body") if key in body})
                self._send(200, self._pull(found))
            else:
                self._send(404, {"message": "Not Found"})

        def _pull(self, pull: dict) -> dict:
            return {key: value for key, value in pull.items() if key not in ("head", "base")}

        def _rename(self, branch: str, new_name: str) -> None:
            """si#1020, as the REST page documents it: 201 with the Get-a-branch schema (`name`, `commit`,
            `protected`, `_links`); the page shows no example body, so the fields are its schema's names.
            With `state["bare"]` set, the rename happens in that bare repository, the way GitHub's would,
            so a clone of it sees what a clone of the real one would. 404 for a branch that is not there,
            422 when the new name is taken (the page says only "Validation failed"); both the stand-in's
            reading, not measured against GitHub."""
            if branch not in shared["branches"]:
                self._send(404, {"message": "Branch not found"})
                return
            if new_name in shared["branches"]:
                self._send(422, {"message": "Validation Failed"})
                return
            shared["branches"] = (shared["branches"] - {branch}) | {new_name}
            if shared["repo"].get("default_branch") == branch:
                shared["repo"]["default_branch"] = new_name
            if shared.get("bare"):
                bare = str(shared["bare"])
                subprocess.run(["git", "-C", bare, "branch", "-m", branch, new_name], check=True)
                subprocess.run(["git", "-C", bare, "symbolic-ref", "HEAD", f"refs/heads/{new_name}"], check=True)
            base = self._base()
            self._send(201, {"name": new_name, "commit": {"sha": "0" * 40, "url": f"{base}/commits/x"},
                             "protected": False,
                             "_links": {"self": f"{base}/repos/{REPO}/branches/{new_name}",
                                        "html": f"https://github.example/{REPO}/tree/{new_name}"}})

        def _asset(self, stored: dict) -> dict:
            made = {k: v for k, v in stored.items() if k != "release_id"}
            made["url"] = f"{self._base()}/repos/{REPO}/releases/assets/{stored['id']}"
            return made

        def _no_answer(self, does: str) -> None:
            """Until the client goes: nothing, or an answer that trickles. "cut" goes first."""
            self.close_connection = True
            began = time.monotonic()
            try:
                if does in ("head", "body"):
                    self.wfile.write(b"HTTP/1.1 201 Created\r\n" + (b"Content-Length: 9999\r\n\r\n" if does == "body" else b"X-More: "))
                    while time.monotonic() - began < 30:
                        self.wfile.write(b" ")
                        time.sleep(0.1)
                elif does == "stop":
                    while time.monotonic() - began < 30 and shared.get("held", True):
                        time.sleep(0.1)
                elif does != "cut":
                    self.connection.settimeout(30)
                    self.connection.recv(1)
            except OSError:
                pass

        def _store(self, rid: int, name: str, content: bytes, state: str = "uploaded") -> dict:
            aid = max([a["id"] for a in shared["assets"]], default=100) + 1
            made: dict[str, Any] = {"id": aid, "release_id": rid, "name": name, "size": len(content),
                                    "state": state, "content_type": self.headers.get("Content-Type", ""),
                                    "browser_download_url": f"https://github.example/{REPO}/releases/download/x/{name}"}
            if shared["asset_digest"] == "real" and state == "uploaded":
                made["digest"] = "sha256:" + hashlib.sha256(content).hexdigest()
            elif shared["asset_digest"] == "wrong":
                made["digest"] = "sha256:" + hashlib.sha256(content + b"other").hexdigest()
            shared["assets"].append(made)
            shared["asset_bytes"][aid] = content
            return made

        def _upload(self, path: str, query: dict, content: bytes) -> None:
            if shared["upload_delay"]:
                time.sleep(shared["upload_delay"])   # GitHub taking its time to answer after the body arrived
            rid = int(path[len(f"/uploads/repos/{REPO}/releases/"):-len("/assets")])
            name = query.get("name", [""])[0]
            if not any(r["id"] == rid for r in shared["releases"]):
                self._send(404, {"message": "Not Found"})
                return
            if any(a["release_id"] == rid and a["name"] == name for a in shared["assets"]):
                self._send(422, {"message": "Validation Failed", "errors": [
                    {"resource": "ReleaseAsset", "code": "already_exists", "field": "name"}]})
                return
            self._send(201, self._asset(self._store(rid, name, content)))

        def _files_at(self, ref: str) -> dict[str, bytes] | None:
            if ref in shared["branches"]:
                return {p: c for (b, p), c in shared["files"].items() if b == ref}
            if ref in shared["commits"]:
                at = dict(shared["commits"][ref])
                if shared["corrupt_readback"]:
                    at = {p: c + b"corrupted" for p, c in at.items()}
                return at
            return None

        def _file(self, path: str, content: bytes) -> dict:
            return {"type": "file", "encoding": "base64", "size": len(content), "name": path.rsplit("/", 1)[-1],
                    "path": path, "sha": blob_sha(content), "content": base64.b64encode(content).decode("ascii"),
                    "url": f"{self._base()}/repos/{REPO}/contents/{path}"}

        def _contents_get(self, path: str, query: dict) -> None:
            ref = query.get("ref", ["main"])[0]
            kind = "commit" if ref in shared["commits"] else "branch"
            files = self._files_at(ref)
            if kind == "commit" and shared["fail_readback"]:
                self._send(shared["fail_readback"], {"message": f"forced {shared['fail_readback']}"})
            elif files is None:
                self._send(404, {"message": "No commit found for the ref"})
            elif path in files and kind in shared["large"]:
                self._send(200, {**self._file(path, files[path]), "encoding": "none", "content": "",
                                 "size": 2 * 1024 * 1024})
            elif path in files:
                self._send(200, self._file(path, files[path]))
            elif below := sorted(p for p in files if not path or p.startswith(path.rstrip("/") + "/")):
                self._send(200, [{**self._file(p, files[p]), "content": None} for p in below])
            else:
                self._send(404, {"message": "Not Found"})

        def _contents_put(self, path: str, body: dict) -> None:
            branch = body.get("branch", "main")
            if branch not in shared["branches"]:
                self._send(404, {"message": f"Branch {branch} not found"})
                return
            if shared["race"] is not None:                # one other writer, once
                shared["files"][(branch, path)], shared["race"] = shared["race"], None
            stored = shared["files"].get((branch, path))
            if stored is not None and "sha" not in body:
                self._send(422, {"message": "Invalid request.\n\n\"sha\" wasn't supplied."})
                return
            if body.get("sha") is not None and (stored is None or body["sha"] != blob_sha(stored)):
                self._send(409, {"message": f"{path} does not match {body['sha']}"})
                return
            content = base64.b64decode(body["content"])
            shared["files"][(branch, path)] = content
            commit = hashlib.sha1(b"commit %d" % len(shared["commits"]) + content).hexdigest()
            shared["commits"][commit] = {p: c for (b, p), c in shared["files"].items() if b == branch}
            self._send(201 if stored is None else 200,
                       {"commit": {"sha": commit, "message": body.get("message", "")},
                        "content": self._file(path, content)})

        def do_GET(self) -> None:                         # noqa: N802 - BaseHTTPRequestHandler's name
            self._handle("GET")

        def do_POST(self) -> None:                        # noqa: N802
            self._handle("POST")

        def do_PATCH(self) -> None:                       # noqa: N802
            self._handle("PATCH")

        def do_DELETE(self) -> None:                      # noqa: N802
            self._handle("DELETE")

        def do_PUT(self) -> None:                         # noqa: N802
            self._handle("PUT")

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def stop() -> None:
        httpd.shutdown()
        httpd.server_close()

    return f"http://127.0.0.1:{httpd.server_address[1]}", stop
