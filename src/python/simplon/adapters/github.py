"""The GitHub REST API for a product's own repository, over PyGithub (si#486).

THREE ANSWERS, NOT TWO. Every question here has a found, an absent and an UNANSWERED outcome, and the
third is an exception (`Unanswered`) carrying the reason, never a None a caller could read as "absent".
That is the house defect in its plainest form: a release coordinate that took "could not ask" for "there
is no release" would draft over, or publish past, a release it never saw.

A 404 MEANS SOMETHING ONLY ONCE THE REPOSITORY HAS ANSWERED. GitHub answers 404 for a repository the
token cannot see, a misspelled one and a wrong API host alike - the same status as "no such release". So
`repository()` asks for the repository itself first, and a 404 on a release lookup is trusted only after
that answered 200.

WHERE THE REPOSITORY AND THE API ARE, decided by Marco on 2026-10-17. `GITHUB_REPOSITORY` and
`GITHUB_API_URL`, which Actions sets for every job, win when they are set; the launcher forwards both on
the container route too (si#1156). Otherwise both are read off origin's URL: the path names the
repository, and a `github.com` host means `https://api.github.com`.

THE TOKEN GOES TO GITHUB AND NOWHERE ELSE - `githubpackages`' own rule, and the reason the origin route
stops at github.com. A GitHub Enterprise origin would map to `https://<host>/api/v3`, but the token here
is a github.com one (`gh auth token` answers for github.com), and a host read out of a checkout's remote is
a host the checkout chose: a clone whose origin names any machine would have that machine handed the
token. So an Enterprise host is named by the person, in `GITHUB_API_URL` (Actions on GHES sets it), and
an origin that is not github.com is refused rather than followed. Measured by the commit security review
of si#486, which narrowed Marco's "derive it from origin" by its Enterprise half.

THE TOKEN is `githubpackages.token()`, the kernel's one token story: `GITHUB_TOKEN`, then `gh auth token`
(which answers `GH_TOKEN` on the container route, where the launcher forwards it and `gh` has no login).
Never an argument, never a file.

NO SILENT RETRIES. PyGithub retries a 5xx by default; here `retry=None`, so one question is one request
and an answer that did not come says so at once rather than after a minute of backoff.

AN UPLOAD HAS A CONNECTION OF ITS OWN (si#1441). Measured on PyGithub 2.10.0, and the same in the source of 2.11.0: the `timeout` of
the client holds for the API's host alone. For any other host, and GitHub's uploads go to `uploads.github.com`, PyGithub opens a
connection without a time limit, so a server that fell silent there held a release job for four hours. And where the limit does hold,
it is one for each wait: an answer that trickles never meets it. So `upload` hands PyGithub the connection, with a limit
for each wait and one for the whole (`End`). Connecting has `TIMEOUT_S` for each address, whatever the size. LIMIT: the lookup of the
host's name is the system's and in neither.
"""
from __future__ import annotations

import json
import math
import os
import re
import socket
import time
from pathlib import Path
from typing import Any, Literal, NamedTuple
from urllib.parse import quote, urlsplit

import requests
from github import Auth, Github, GithubException, UnknownObjectException
from github.GitRelease import GitRelease
from github.GitReleaseAsset import GitReleaseAsset
from github.Repository import Repository
from github.Requester import HTTPRequestsConnectionClass, HTTPSRequestsConnectionClass, Requester

from simplon.adapters import askagain, githubpackages
from simplon.adapters.fetch import human_bytes
from simplon.adapters.wholelimit import End
from simplon.kernel import limits, log

#: How long one call may take. The calls are small; a hung connection must not hold the runner.
TIMEOUT_S = 30

#: What an upload is granted for each wait on top of `TIMEOUT_S` (si#685): GitHub answers when it has the whole file, and the last bytes
#: are in the socket's buffer long before. An assumed floor, not a measured rate of GitHub's.
UPLOAD_BYTES_PER_S = 256 * 1024

#: The slowest line an upload as a whole is given time for (si#1441), in bytes per second, on top of `TIMEOUT_S`: half a megabit, as for
#: a NuGet push. Chosen: the real uploads took about a minute each, at sizes up to 54 MB, which gets 14 minutes.
SLOWEST = limits.SLOWEST_UPLOAD

#: Pages of 100 read looking for a release by tag. A DRAFT is not reachable through the tag lookup (it
#: answers published releases only), so the list is read; ten pages is a thousand releases, and a
#: repository with more is told so rather than answered "none".
PAGES = 10
PER_PAGE = 100

_ORIGIN = re.compile(r"^(?:[a-z+]+://)?(?:[^@/]+@)?(?P<host>[^/:]+)[:/](?P<path>[^/]+/[^/]+?)(?:\.git)?/?$")


class Unanswered(Exception):
    """GitHub did not answer the question; `str()` is the whole reason, fit to show a person."""


def locate(origin: str) -> tuple[str, str] | None:
    """(`owner/name`, API base) out of an origin URL on github.com, or None for any other origin - an
    Enterprise host included, which only `GITHUB_API_URL` may name (see the module docstring)."""
    found = _ORIGIN.match(origin.strip())
    if not found or found["host"].lower() != "github.com":
        return None
    return found["path"], "https://api.github.com"


def where(origin: str = "") -> tuple[str, str]:
    """(`owner/name`, API base): the environment first, the `origin` URL for what it leaves out. The caller
    reads origin (`gitops.origin_url()`), because an adapter sits below the commands and asks no git."""
    name = os.environ.get("GITHUB_REPOSITORY", "").strip()
    api = os.environ.get("GITHUB_API_URL", "").strip().rstrip("/")
    if name and api:
        return name, api
    located = locate(origin)
    if located is None:
        raise Unanswered(
            f"no GitHub repository to ask: GITHUB_REPOSITORY and GITHUB_API_URL are "
            f"{'set' if name else 'not set'} / {'set' if api else 'not set'}, and origin is "
            f"{'not a github.com URL' if origin else 'not set'} - a GitHub Enterprise is named by "
            f"GITHUB_API_URL, never read off a remote. The Release workflow sets both; by hand, export them - "
            f"the launcher forwards both on the container route too (si#1156)")
    return name or located[0], api or located[1]


def repository(origin: str = "") -> Repository:
    """The product's repository, ASKED for - so that a later 404 means what it says."""
    name, api = where(origin)
    try:
        token = githubpackages.token()
    except githubpackages.PackageError as missing:
        raise Unanswered(str(missing)) from None
    return _asked(name, api, token, "(GITHUB_TOKEN, else `gh auth token`)", "so no release question can be answered")


def other(name: str, token: str, api: str = "") -> Repository:
    """Another repository, `owner/name`, ASKED for with the token given (si#535): the same client, the same
    three answers. The API is `api` where the caller knows whose the token is (si#1057), else `GITHUB_API_URL`, else
    github.com's. A token of whitespace is no token."""
    token = token.strip()
    if not token:
        raise Unanswered(f"no token for {name}: none was given, so GitHub was not asked. Export the token "
                         f"that can see {name}")
    api = api or os.environ.get("GITHUB_API_URL", "").strip().rstrip("/") or "https://api.github.com"
    return _asked(name, api, token, "(the one given)", "so nothing in it can be read or written")


def _asked(name: str, api: str, token: str, seen_by: str, then: str) -> Repository:
    """The one place a client is built and the repository asked for; `seen_by` names the token in a 404 and
    `then` says what that 404 stops, which only the caller knows (si#544)."""
    client = Github(auth=Auth.Token(token), base_url=api, timeout=TIMEOUT_S, retry=None, per_page=PER_PAGE,
                    lazy=False)
    try:
        # NOT lazy (PyGithub 2.x's default, and measured: `get_repo` issues the GET itself), which is the
        # whole point - the repository has to answer before a 404 below can be believed.
        repo = client.get_repo(name)
    except UnknownObjectException:
        raise Unanswered(
            f"{api} answers 404 for the repository {name}: it does not exist there, or the token "
            f"{seen_by} cannot see it - {then}") from None
    except GithubException as refused:
        raise Unanswered(f"{api} refused the repository {name}: {said(refused)}") from None
    except requests.exceptions.RequestException as unreachable:
        raise Unanswered(f"could not reach {api}: {unreachable}") from None
    return repo


def published(repo: Repository, tag: str) -> GitRelease | None:
    """The PUBLISHED release for `tag`, or None when there is none (a draft, or nothing)."""
    try:
        return repo.get_release(tag)
    except UnknownObjectException:
        return None
    except GithubException as refused:
        raise Unanswered(f"could not ask whether {tag} is published: {said(refused)}") from None
    except requests.exceptions.RequestException as unreachable:
        raise Unanswered(f"could not ask whether {tag} is published: {unreachable}") from None


class CiVerdict(NamedTuple):
    """What a commit's push runs of one workflow on one branch add up to: `green` (any run succeeded),
    `running` (none did, one is not finished), `red` (all finished, none succeeded), `none` (no run exists).
    `url` and `conclusion` belong to the run that decides, empty for `none`."""
    state: Literal["green", "red", "running", "none"]
    url: str
    conclusion: str


#: si#899 (Marco, 2026-12-12): the events whose runs of ci.yml on the default branch speak for a commit. `push` for a
#: commit pushed by a person; `workflow_dispatch` for one merged by an auto-merge workflow, which merges with the run's
#: token (that push starts no workflow) and then dispatches ci.yml on the base (si#874, netctl#964). Measured on
#: netctl main: commits 8a98dade and 5ab5316a carry a green dispatch run and no push run.
CI_EVENTS: tuple[str, ...] = ("push", "workflow_dispatch")
#: The workflow file whose green run speaks for a commit (si#789), by name, whoever writes it.
CI_WORKFLOW = "ci.yml"


def main_ci_verdict(sha: str, branch: str, workflow: str = CI_WORKFLOW, origin: str = "") -> CiVerdict:
    """The verdict on `sha` from `workflow`'s runs on `branch` started by one of `CI_EVENTS` (si#789, si#899). Every
    run asked for is one whose head is `sha`: a run of another commit never speaks for this one. The runs list
    reports each run with its NEWEST attempt's status and conclusion, so a re-run that went green replaces the red
    it reran. A read that failed is Unanswered, never `none`: "could not ask" is not "no run"."""
    repo = repository(origin)
    runs = []
    try:
        for event in CI_EVENTS:
            runs += list(repo.get_workflow(workflow).get_runs(head_sha=sha, branch=branch, event=event))
    except GithubException as refused:
        raise Unanswered(f"could not read the {workflow} runs for {sha}: {said(refused)}") from None
    except requests.exceptions.RequestException as unreachable:
        raise Unanswered(f"could not read the {workflow} runs for {sha}: {unreachable}") from None
    for run in runs:
        if run.status == "completed" and run.conclusion == "success":
            return CiVerdict("green", run.html_url, "success")
    for run in runs:
        if run.status != "completed":
            return CiVerdict("running", run.html_url, run.status or "")
    if runs:
        return CiVerdict("red", runs[0].html_url, runs[0].conclusion or "")
    return CiVerdict("none", "", "")


def releases_for(repo: Repository, tag: str) -> list[GitRelease]:
    """Every release, draft or published, whose tag is `tag` - read off the list, PAGES pages at most."""
    found: list[GitRelease] = []
    try:
        listing = repo.get_releases()
        for page in range(PAGES):
            chunk = listing.get_page(page)
            found += [r for r in chunk if r.tag_name == tag]
            if len(chunk) < PER_PAGE:
                return found
    except GithubException as refused:
        raise Unanswered(f"could not list the releases: {said(refused)}") from None
    except requests.exceptions.RequestException as unreachable:
        raise Unanswered(f"could not list the releases: {unreachable}") from None
    raise Unanswered(f"the repository has more than {PAGES * PER_PAGE} releases, and the search for {tag} "
                     f"stops there rather than answer 'none' about the rest")


def assets(release: GitRelease) -> list[GitReleaseAsset]:
    """Every asset on `release`, as the API lists them (si#553). A failed read is Unanswered, never an empty
    list: an attach that took "could not ask" for "no assets" would upload over, or fail to clear, what it
    never saw."""
    what = f"could not list the assets of release {release.id}"
    found: list[GitReleaseAsset] = []
    try:
        while True:
            headers, page = _whole(release.requester, "GET", f"{release.url}/assets", what,
                                   {"per_page": PER_PAGE, "page": len(found) // PER_PAGE + 1})
            if not isinstance(page, list):
                raise Unanswered(f"{what}: the answer is no list")
            # `completed`: PyGithub would ask for what an answer left out, with a question of its own, whenever it is read.
            found += [GitReleaseAsset(release.requester, headers, each, completed=True) for each in page]
            if len(page) < PER_PAGE:
                return found
    except GithubException as refused:
        raise Unanswered(f"{what}: {said(refused)}") from None


def _whole(requester: Requester, verb: str, url: str, what: str, parameters: "dict[str, Any] | None" = None) -> "tuple[dict[str, Any], Any]":
    """One question that ends within `TIMEOUT_S` as a whole (si#1446): the headers and the JSON of the answer. A refusal is the
    GithubException, no answer is Unanswered, which starts with `what`."""
    with End(TIMEOUT_S) as end:
        connection = _connection(requester, url, TIMEOUT_S, end)
        try:
            status, headers, output = requester.requestJson(verb, url, parameters=parameters, cnx=connection)
        except (requests.exceptions.RequestException, OSError) as lost:
            raise Unanswered(f"{what}: " + (f"not finished within {TIMEOUT_S:g} s" if end.over else str(lost))) from None
        finally:
            connection.close()
        if end.over:
            raise Unanswered(f"{what}: not finished within {TIMEOUT_S:g} s")
    try:
        answer = json.loads(output) if output else None
    except ValueError:
        answer = {"message": output[:200]}
    if status >= 400:
        raise requester.createException(status, headers, answer if isinstance(answer, dict) else {})
    if not 200 <= status < 300:
        raise Unanswered(f"{what}: the answer is HTTP {status}")
    return headers, answer


def secret_names(repo: Repository) -> set[str]:
    """The names of `repo`'s Actions secrets, never their values (si#1251: whether the GitHub App that cuts the tag is
    set up). GitHub answers only a token that may administer the repository's secrets; any failure is Unanswered,
    never an empty set: "could not ask" is not "none set"."""
    try:
        return {secret.name for secret in repo.get_secrets()}
    except GithubException as refused:
        raise Unanswered(f"could not list the Actions secrets of {repo.full_name}: {said(refused)}") from None
    except requests.exceptions.RequestException as unreachable:
        raise Unanswered(f"could not list the Actions secrets of {repo.full_name}: {unreachable}") from None


class _Watched(requests.adapters.HTTPAdapter):
    """Connections that end with `end`, through a proxy too."""

    def __init__(self, end: End) -> None:
        super().__init__()
        self._end = end

    def get_connection_with_tls_context(self, *args: Any, **kwargs: Any) -> Any:
        pool, end = super().get_connection_with_tls_context(*args, **kwargs), self._end
        known: Any = pool.ConnectionCls

        class Connection(known):
            def _new_conn(self) -> socket.socket:
                sock: socket.socket = super()._new_conn()
                end.watch(sock)
                return sock

        pool.ConnectionCls = Connection
        return pool

    def send(self, *args: Any, **kwargs: Any) -> requests.Response:
        """A 301 ends here: PyGithub follows one with a body it has closed, or raises a RuntimeError. The urls are of GitHub's own answers."""
        answer = super().send(*args, **kwargs)
        if answer.status_code == 301:
            raise requests.exceptions.RequestException("the answer is HTTP 301, a redirect, which is not followed")
        return answer


def upload_limit(size: int) -> float:
    """The seconds the upload of `size` bytes may take as a whole."""
    return TIMEOUT_S + size / SLOWEST


def _connection(requester: Requester, url: str, wait: float, end: End) -> "HTTPRequestsConnectionClass | HTTPSRequestsConnectionClass":
    """The connection to the host of `url`, with a limit of `wait` seconds for each wait and `TIMEOUT_S` to connect. The token goes with
    it, so the host is the API's or one beside it (`api.github.com`, `uploads.github.com`), with the API's scheme and port, which PyGithub
    asks for a connection it opens itself."""
    api, to = urlsplit(requester.base_url), urlsplit(url)
    host, own = to.hostname or "", api.hostname or ""
    beside = host == own or host.endswith("." + own.removeprefix("api."))
    usual = {"https": 443, "http": 80}.get(api.scheme)
    if not beside or to.scheme != api.scheme or (to.port or usual) != (api.port or usual):
        raise Unanswered(f"{api.netloc} names {to.scheme}://{to.netloc}, which is not of {api.netloc}, so neither the token nor a file is sent there")
    kind = HTTPSRequestsConnectionClass if to.scheme == "https" else HTTPRequestsConnectionClass
    each: Any = (TIMEOUT_S, math.ceil(wait))        # `requests`' pair: to connect, and to wait for the answer
    connection = kind(host, to.port, timeout=each, verify=requester.kwargs["verify"])
    connection.session.mount(f"{to.scheme}://", _Watched(end))
    return connection


def upload(release: GitRelease, path: Path, name: str) -> GitReleaseAsset:
    """Upload the file at `path` to `release` as the asset `name`, content type `application/octet-stream`
    (si#553), once and within `upload_limit`. A taken name is GitHub's own HTTP 422 `already_exists`, a GithubException the
    caller sees as it is; only a transport failure is Unanswered. `attach` is what a command calls."""
    size = path.stat().st_size
    with End(upload_limit(size)) as end:
        connection = _connection(release.requester, release.upload_url, TIMEOUT_S + size / UPLOAD_BYTES_PER_S, end)
        try:
            status, headers, output = release.requester.requestBlob(
                "POST", release.upload_url.split("{?")[0], parameters={"label": "", "name": name},
                headers={"Content-Type": "application/octet-stream"}, input=str(path), cnx=connection)
        except (requests.exceptions.RequestException, OSError) as lost:
            why = f"not finished within {upload_limit(size):.0f} s" if end.over else str(lost)
            raise Unanswered(f"could not upload {name} to release {release.id}: {why}") from None
        finally:
            connection.close()
    try:
        said_ = json.loads(output)
    except ValueError:
        said_ = None
    answer: dict[str, Any] = said_ if isinstance(said_, dict) else {"message": output[:200]}
    if status >= 400:
        raise release.requester.createException(status, headers, answer)
    if status != 201 or said_ is not answer:
        raise Unanswered(f"could not upload {name} to release {release.id}: the answer is HTTP {status} and names no asset")
    return GitReleaseAsset(release.requester, headers, answer, completed=True)


def _taken(refused: GithubException) -> bool:
    """Whether GitHub refused the upload because the release holds an asset of that name."""
    errors = refused.data.get("errors") if isinstance(refused.data, dict) else None
    return refused.status == 422 and any(isinstance(each, dict) and each.get("code") == "already_exists" for each in errors or [])


def _unclear(there: "GitReleaseAsset | None", size: int) -> str:
    """Why nobody can say yet whether the asset `there` is a file of `size` bytes, or ""."""
    if there is None or there.state in ("starter", "open"):
        return ""
    if there.state != "uploaded":
        return f"the release holds {there.name} with the state {there.state!r}"
    return f"GitHub names no digest for the {there.name} on the release" if there.size == size and not there.digest else ""


def attach(release: GitRelease, path: Path, name: str, sha256: str) -> GitReleaseAsset:
    """`upload`, with a line before and after it, and once more when it got no answer (si#1441).

    WHAT THE RELEASE HOLDS DECIDES, because no answer does not say that nothing was stored: a complete asset with the file's
    sha256 is done; a half one (GitHub leaves an empty asset with the state `starter`) or a foreign one is deleted, and the file sent again.
    NOT KNOWN IS NOT FOREIGN: a complete asset of the file's size for which GitHub names no digest, or a state nobody knows, is looked at
    again after each of `askagain.PAUSES`, and then the upload is red with nothing deleted.
    The same for a 429, 502, 503 or 504 and for a name that is taken. Any other refusal is the GithubException it is, at once."""
    size = path.stat().st_size
    what = f"{name} ({human_bytes(size)})"
    for last in (False, True):
        log.info(f"uploading {what}, which may take {upload_limit(size):.0f} s")
        began = time.monotonic()
        failure: "Unanswered | GithubException"
        try:
            made = upload(release, path, name)
            log.ok(f"uploaded {what} in {time.monotonic() - began:.0f} s")
            return made
        except Unanswered as lost:
            failure, why = lost, str(lost)
        except GithubException as refused:
            if refused.status not in askagain.AGAIN and not _taken(refused):
                raise
            failure, why = refused, f"GitHub answered the upload of {name} with {said(refused)}"
        log.warn(f"{why}, after {time.monotonic() - began:.0f} s; looking at what the release holds")
        for pause in askagain.PAUSES:
            time.sleep(pause)      # what arrived may still be on its way into the release
            try:
                there = next((each for each in assets(release) if each.name == name), None)
            except Unanswered as unread:
                raise Unanswered(f"{why}; and then {unread}") from None
            whole = there is not None and there.state == "uploaded"
            unclear = _unclear(there, size)
            if not unclear:
                break
        else:
            raise Unanswered(f"{why}; and then {unclear}, so whether that is this file is not "
                             f"known and nothing was deleted")
        if there is not None and whole and there.size == size and there.digest == f"sha256:{sha256}":
            log.ok(f"{what} is on the release complete, with this file's sha256")
            return there
        if last:
            raise failure
        if there is not None:
            log.warn(f"deleting the {'other' if whole else 'unfinished'} {name} on the release ({human_bytes(there.size)})")
            try:
                delete(there)
            except UnknownObjectException:      # GitHub's 404: gone already
                pass
        log.warn(f"sending {name} once more")
    raise AssertionError("the second try returns or raises")


def delete(asset: GitReleaseAsset) -> None:
    """Delete `asset` from its release (si#553). A transport failure is Unanswered; a refusal is the
    GithubException, as for `upload`."""
    _whole(asset.requester, "DELETE", asset.url, f"could not delete asset {asset.name}")


def rename_branch(repo: Repository, branch: str, new_name: str) -> None:
    """`POST /repos/{owner}/{repo}/branches/{branch}/rename` (si#1020), which GitHub answers 201 Created.

    NOT PyGithub's `Repository.rename_branch`: it asks with `requestJson`, which raises on no status, and
    returns `status == 201`, so a 403 and a 422 both come back as a bare False with GitHub's words dropped
    (measured on PyGithub 2.10 against the stand-in). `requestJsonAndCheck` is the call its other methods
    make, and it raises the GithubException a refusal is. A refusal (403, 404, 422) is that exception as it
    is, as for `upload`, because which refusal it was decides what the caller says; a transport failure is
    Unanswered."""
    try:
        repo.requester.requestJsonAndCheck("POST", f"{repo.url}/branches/{quote(branch, safe='')}/rename",
                                           input={"new_name": new_name})
    except requests.exceptions.RequestException as unreachable:
        raise Unanswered(f"could not ask GitHub to rename {branch}: {unreachable}") from None


def fork_approval(repo: Repository, wanted: str = "") -> str:
    """Whose pull requests from outside wait for a maintainer before a workflow runs (si#1465), GitHub's `approval_policy`;
    `wanted` sets it first. It belongs to the administration of a repository, which no `permissions:` key of a workflow
    gives, so a run's own token is refused. Every refusal is Unanswered with GitHub's words."""
    url = f"{repo.url}/actions/permissions/fork-pr-contributor-approval"
    try:
        if wanted:
            repo.requester.requestJsonAndCheck("PUT", url, input={"approval_policy": wanted})
        _, answer = repo.requester.requestJsonAndCheck("GET", url)
    except GithubException as refused:
        raise Unanswered(f"GitHub refused the setting on pull requests from outside: {said(refused)}") from None
    except requests.exceptions.RequestException as unreachable:
        raise Unanswered(f"could not ask for the setting on pull requests from outside: {unreachable}") from None
    policy = answer.get("approval_policy") if isinstance(answer, dict) else None
    if not isinstance(policy, str) or not policy:
        raise Unanswered("GitHub's answer on pull requests from outside names no approval_policy")
    return policy


def check_run(repo: Repository, name: str, head_sha: str, conclusion: str, title: str, summary: str,
              text: str) -> str:
    """`POST /repos/{owner}/{repo}/check-runs` (si#1112): one completed check run named `name` on `head_sha`, with
    its `output`; answers the check run's `html_url`. A refusal (a token without `checks: write`, a sha GitHub does
    not know) is Unanswered with GitHub's words, as is a transport failure: either way the verdict did not reach the
    pull request."""
    try:
        made = repo.create_check_run(name=name, head_sha=head_sha, status="completed", conclusion=conclusion,
                                     output={"title": title, "summary": summary, "text": text})
    except GithubException as refused:
        raise Unanswered(f"GitHub refused the check run {name!r} on {head_sha}: {said(refused)}") from None
    except requests.exceptions.RequestException as unreachable:
        raise Unanswered(f"could not write the check run {name!r}: {unreachable}") from None
    return made.html_url or ""


class Package(NamedTuple):
    """A container package on ghcr.io as GitHub's packages API answers it (si#1127). `repository` is the full name
    of the repository it is linked to, None when the answer names none - which GitHub answers both for a package
    linked to nothing and for one linked to a repository the token cannot see (measured 2026-12-14: ghcr.io's
    `firn` package, linked to the private marcozwyssig/firn, read with simplon's GITHUB_TOKEN). None therefore
    means "not a repository this token sees", never "not linked"."""
    visibility: Literal["private", "public"]
    repository: str | None
    html_url: str


def container_package(owner: str, name: str, api: str) -> Package:
    """`GET /users/{owner}/packages/container/{name}` (si#1127), with the kernel's token.

    `/users/` and not `/orgs/`: measured 2026-12-14, the users route answers for an organisation's package too
    (ghcr.io/super-linter/super-linter), while the orgs route answers 404 for a user's. A 404 is Unanswered, never
    "no package": GitHub gives it for a package that does not exist and for one this token may not read alike
    (measured with simplon's GITHUB_TOKEN against cleon-firn and agile-cockpit), and the caller asks only about a
    package it has just pushed. So is an answer without a visibility this kernel can compare."""
    try:
        token = githubpackages.token()
    except githubpackages.PackageError as missing:
        raise Unanswered(str(missing)) from None
    url = f"{api.rstrip('/')}/users/{quote(owner, safe='')}/packages/container/{quote(name, safe='')}"
    try:
        answer = requests.get(url, timeout=TIMEOUT_S, headers={"Authorization": f"Bearer {token}",
                                                                "Accept": "application/vnd.github+json"})
    except requests.exceptions.RequestException as unreachable:
        raise Unanswered(f"could not reach {api}: {unreachable}") from None
    try:
        data = answer.json()
    except ValueError:
        data = None
    if answer.status_code == 404:
        raise Unanswered(
            f"{api} answers 404 for the container package {owner}/{name}: it does not exist, or the token "
            f"(GITHUB_TOKEN, else `gh auth token`) may not read it - in a workflow the package has to grant this "
            f"repository access (Package settings, Manage Actions access); by hand the token needs read:packages")
    if answer.status_code != 200:
        message = data.get("message") if isinstance(data, dict) else None
        raise Unanswered(f"{api} refused the container package {owner}/{name}: HTTP {answer.status_code}, "
                         f"{message or answer.text.strip() or 'no message'}")
    visibility = data.get("visibility") if isinstance(data, dict) else None
    if visibility not in ("private", "public"):
        raise Unanswered(f"{api} answered for the container package {owner}/{name} without a visibility of "
                         f"private or public ({visibility!r}), so nothing about it can be compared")
    linked = data.get("repository")
    full_name = linked.get("full_name") if isinstance(linked, dict) else None
    return Package(visibility, str(full_name) if full_name else None, str(data.get("html_url") or ""))


def said(refused: GithubException) -> str:
    """HTTP status and GitHub's own words, `message` and `errors`, out of a refusal."""
    data = refused.data if isinstance(refused.data, dict) else {}
    message = data.get("message") or str(refused.data or "") or "no message"
    errors = data.get("errors")
    return f"HTTP {refused.status}, {message}" + (f" {errors}" if errors else "")
