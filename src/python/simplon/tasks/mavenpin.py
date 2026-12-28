"""`vcs:maven-pin` (si#1190): a pull request that moves a consumer's pin on a library to the newest version released.

THE CONSUMER DECLARES WHAT IT PINS, and a library knows no consumer. The pin is one line of `[versions]` in
`gradle/libs.versions.toml`, and which libraries it stands for is read from the same file: every `[libraries]` entry whose
`version.ref` names it. The pull request changes that one line and no other byte.

THE NEWEST RELEASED VERSION is the highest X.Y.Z that the registry lists for ALL of them, so a release that is only half up
is not taken. A snapshot or a pre-release is none, and a pin is never moved down.

THE REGISTRY IS GITHUB'S, the one `release:maven` publishes to, asked directly with the run's token: the network's Nexus has
no proxy for it (`nexusclient.PROBES`).
"""
from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import requests
from github import GithubException

from simplon.adapters import github, githubpackages
from simplon.kernel import log
from simplon.manifest import context
from simplon.manifest.context import TaskRefused
from simplon.tasks import changepr, gitops, maven, workflowgen

CATALOG = "gradle/libs.versions.toml"
BASE = workflowgen.DEFAULT_BRANCH
WORKFLOW = "ci.yml"
_RELEASED = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


class Pinned(NamedTuple):
    version: str
    #: (group, module) of each library that takes its version from the pin.
    modules: tuple[tuple[str, str], ...]


def bump(pin: str = "", registry: str = "", dry_run: bool = False) -> int:
    """Open or update the pull request `pin/<pin>` that moves the pin to the newest released version. 0, also when nothing
    has to be done, which it says; 1 after saying why."""
    root = context.current().root
    try:
        if dry_run:
            pinned, version = _versions(root, pin, registry)
            log.ok(f"dry run, on this checkout: {_compared(pin, pinned, version)}; nothing was changed")
            return 0
        with changepr.worktree(root, f"pin/{pin}", BASE) as tree:
            return _proposed(root, tree, pin, registry)
    except (TaskRefused, github.Unanswered, GithubException, requests.exceptions.RequestException) as failure:
        log.error(f"'{pin}' was not brought up to date: {failure}")
        return 1


def _versions(tree: Path, pin: str, registry: str) -> tuple[Pinned, str]:
    """What the catalog in `tree` pins, and the newest released version."""
    path = tree / CATALOG
    if not path.is_file():
        raise TaskRefused(f"there is no {CATALOG}")
    pinned = read(path.read_bytes(), pin)
    return pinned, newest(registry, pinned.modules)


def _compared(pin: str, pinned: Pinned, version: str) -> str:
    return f"{pin} is pinned to {pinned.version}, and the newest released version is {version}"


def _proposed(root: Path, tree: Path, pin: str, registry: str) -> int:
    """One run, made to be repeated: it asks for each part of the proposal and does what is missing, so what a failed run
    left undone is done by the next one."""
    pinned, version = _versions(tree, pin, registry)
    branch, compared, said = f"pin/{pin}", _compared(pin, pinned, version), f"Pin {pin} {version}"
    repo = github.repository(gitops.origin_url())
    asked = {"head": f"{repo.full_name.split('/', 1)[0]}:{branch}", "base": BASE}
    pull = next(iter(repo.get_pulls(state="open", **asked)), None)
    if _number(version) <= _number(pinned.version):
        if pull is None:
            log.ok(f"{compared}, so no pull request")
        else:
            log.warn(f"{compared}; {pull.html_url} is still open and out of date, so close it")
            changepr.summary(f"- **{pin}**: {pull.html_url} is still open and out of date.")
        return 0
    if pull is None:
        closed = next(iter(repo.get_pulls(state="closed", **asked)), None)
        if closed is not None and closed.merged_at is None and _names(closed, version):
            log.ok(f"{compared}; {closed.html_url} proposed this and was closed without merging, so it is not proposed "
                   f"again. Reopen it if you want it after all")
            changepr.summary(f"- **{pin}**: {closed.html_url} proposed {version} and was closed without merging.")
            return 0
    path = tree / CATALOG
    path.write_bytes(moved(path.read_bytes(), pin, pinned.version, version))
    why = (", ".join(f"`{group}:{module}`" for group, module in pinned.modules) + f": {pinned.version}{_to(version)} the "
           f"newest version in {registry}, seen by run {changepr.run_id()}. The next run may write this branch anew: commit "
           f"nothing to it.")
    changepr.commit(tree, f"chore: pin {pin} {version}", why)
    done = []
    head = _standing(root, tree, branch) if pull is not None else ""
    if not head:
        changepr.push(branch)
        head = gitops.git(tree, "rev-parse", "HEAD").out.strip()
        done.append("pushed")
    if done or next(iter(repo.get_workflow(WORKFLOW).get_runs(head_sha=head)), None) is None:
        changepr.dispatch(repo, WORKFLOW, branch)
        done.append(f"{WORKFLOW} dispatched")
    if pull is None:
        try:
            pull = repo.create_pull(base=BASE, head=branch, title=said, body=why)
        except (GithubException, requests.exceptions.RequestException) as failure:
            raise TaskRefused(changepr.not_opened(repo, BASE, branch, failure)) from None
        done.append("opened")
    elif pull.title != said or not _names(pull, version):
        pull.edit(title=said, body=why)
        done.append("title and text changed")
    log.ok(f"{pull.html_url} {'already ' if not done else ''}proposes this: {said}"
           + (f" ({', '.join(done)})" if done else "; nothing was pushed"))
    changepr.summary(f"- **{pin}**: {pull.html_url}, {said}.")
    return 0


def _to(version: str) -> str:
    return f" -> {version},"


def _names(pull: Any, version: str) -> bool:
    """Whether the text of `pull` proposes `version`; its title is somebody's to change."""
    return _to(version) in (pull.body or "")


def _standing(root: Path, tree: Path, branch: str) -> str:
    """The commit of origin's `branch` when merging it into main as it is now gives exactly the files in `tree`, else "".
    So main may move on without a push and a CI run each time, and a branch that conflicts or holds more is made anew."""
    if not gitops.git(root, "fetch", "--quiet", "origin", f"refs/heads/{branch}", remote=True).ok:
        return ""
    head = gitops.git(root, "rev-parse", "FETCH_HEAD").out.strip()
    merged = gitops.git(root, "merge-tree", "--write-tree", f"origin/{BASE}", head)
    wanted = gitops.git(tree, "rev-parse", "HEAD^{tree}")
    return head if merged.ok and wanted.ok and merged.out.strip() == wanted.out.strip() else ""


def _number(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def read(catalog: bytes, pin: str) -> Pinned:
    """The version `pin` holds in the catalog, and the libraries that take theirs from it."""
    data = _parsed(catalog)
    versions, libraries = data.get("versions"), data.get("libraries")
    held = versions.get(pin) if isinstance(versions, Mapping) else None
    if held is None:
        raise TaskRefused(f"`[versions]` in {CATALOG} has no '{pin}'")
    if not isinstance(held, str) or not _RELEASED.fullmatch(held):
        raise TaskRefused(f"'{pin}' in {CATALOG} is {held!r}, and only a version X.Y.Z is moved")
    modules = []
    for library in libraries.values() if isinstance(libraries, Mapping) else ():
        version = library.get("version") if isinstance(library, Mapping) else None
        if isinstance(version, Mapping) and version.get("ref") == pin:
            group, _, module = str(library.get("module") or f"{library.get('group')}:{library.get('name')}").partition(":")
            modules.append((group, module))
    if not modules:
        raise TaskRefused(f"no `[libraries]` entry in {CATALOG} has `version.ref = \"{pin}\"`, so nothing says which library "
                          f"it pins")
    return Pinned(held, tuple(dict.fromkeys(modules)))


def _parsed(catalog: bytes) -> dict[str, object]:
    try:
        return tomllib.loads(catalog.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as broken:       # a key written twice is one of these
        raise TaskRefused(f"{CATALOG} cannot be read: {broken}") from None


def newest(registry: str, modules: Sequence[tuple[str, str]]) -> str:
    """The highest X.Y.Z the registry lists for every one of `modules`."""
    token = githubpackages.token()
    lists = [{version for version in maven.published(registry, group, module, token) if _RELEASED.fullmatch(version)}
             for group, module in modules]
    common = set.intersection(*lists)
    if not common:
        raise TaskRefused(f"{registry} lists no released version X.Y.Z of " + ", ".join(":".join(one) for one in modules))
    return max(common, key=_number)


def moved(catalog: bytes, pin: str, old: str, new: str) -> bytes:
    """`catalog` with the version of `pin` replaced and every other byte as it was. Which line that is, is proven and not
    guessed: the result has to read as the same catalog with this one version changed."""
    wanted = _parsed(catalog)
    wanted["versions"] = {**wanted["versions"], pin: new}                  # type: ignore[dict-item]  # `read` has seen it
    line = re.compile(rb"^[ \t]*[\"']?" + re.escape(pin.encode()) + rb"[\"']?[ \t]*=[ \t]*[\"'](" + re.escape(old.encode())
                      + rb")[\"']", re.MULTILINE)
    for found in line.finditer(catalog):
        made = catalog[:found.start(1)] + new.encode() + catalog[found.end(1):]
        if repr(tomllib.loads(made.decode("utf-8"))) == repr(wanted):     # as text: a `nan` equals no other
            return made
    raise TaskRefused(f"{CATALOG} does not hold '{pin}' on a line of its own; write it as `{pin} = \"{old}\"` below `[versions]`")
