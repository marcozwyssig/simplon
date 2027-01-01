"""What `release:github-publish` adds to the draft right before it publishes it (si#1476): the PDFs `build:documents`
rendered, each as a file of its own, and the Allure report of the release's own run. Each name holds the version.

WHY AT THE PUBLISH. A published release may be immutable, so nothing can be added later, and `release:github-attach` deletes every asset
it did not upload itself. So the last moment before the publish is the one place, and a re-run starts from a draft again.

THE PDFs NEED NO WORD: a product that has `build:documents` has them on its release, and `documents: false` says no. One that cannot be
attached stops the publish: the release stays a draft and a re-run puts it right.

THE REPORT STOPS NOTHING, except where one of an earlier attempt may be on the draft and cannot be taken off: the draft then stays. It holds what the tests printed, and the redaction knows registered secrets only. So it goes onto the release of
a private repository by itself, and onto any other one only with `report: true`. A visibility nobody could find out is not private.
The derived release.yml makes it (`releasepipeline`); where there is none, the run says so and the release goes out without it.

These are files GitHub serves as data. No sidecar: GitHub shows each asset's sha256 itself.
"""
from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

import requests
from github import GithubException
from github.GitRelease import GitRelease
from github.Repository import Repository

from simplon.adapters import checksum, github
from simplon.kernel import log
from simplon.manifest import context
from simplon.model.work import Task
from simplon.tasks import docs, runreport

DOCUMENTS = "build:documents"
#: The title of the warning on the run's page.
NO_REPORT = "The release carries no test report"


class File(NamedTuple):
    path: Path
    name: str


def report_name(tag: str) -> str:
    return _kept(f"allure-report-{tag}") + ".html"


def _kept(name: str) -> str:
    """`name` in the characters GitHub keeps of an asset's name (`githubrelease._KEPT_NAME`)."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_+@.-]+", "-", plain).lstrip(".-")


def _this_runs(path: Path) -> bool:
    """Whether this run made `path`. A job of a workflow starts from a fresh checkout; elsewhere an older render may lie there."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return True
    _, since = runreport.run_of()
    return since is not None and path.stat().st_mtime >= since


def _own(data: Mapping[str, Any], tag: str) -> dict[str, str]:
    """The files the product attaches itself, `release:github-attach`'s: the name of each as an asset -> its path."""
    section = data.get("artifacts")
    return {str(body["asset_name"]).replace("{tag}", tag): str(body.get("path"))
            for body in (section.values() if isinstance(section, Mapping) else ())
            if isinstance(body, Mapping) and body.get("asset_name")}


def documents(data: Mapping[str, Any], tag: str) -> list[File]:
    """The PDFs to attach. None of the product's own: a file `artifacts:` gives an `asset_name:` is `release:github-attach`'s, with
    its evidence. Two whose names become the same one are numbered, in the order of their paths."""
    ctx = context.current()
    if not any(isinstance(spec, Task) and spec.command == DOCUMENTS
               for members in ctx.manifest().tasks.values() for spec in members.values()):
        return []
    shown = docs.output_dir(data) / "pdf"
    found = sorted(path for path in (ctx.root / shown).rglob("*.pdf") if path.is_file() and not path.is_symlink())
    fresh = [path for path in found if _this_runs(path)]
    if not fresh:
        why = (f"the PDFs under {shown}/ are not of this run" if found else f"there is no PDF under {shown}/")
        log.warn(f"{tag} gets no documents: {why}. `{DOCUMENTS}` makes them in the same run, before the publish")
        runreport.warn_on_the_page("The release carries no documents", f"{tag}: {why}.")
        return []
    own = _own(data, tag)
    paths = {ctx.root / path for path in own.values()}
    out: dict[str, File] = {}
    for path in fresh:
        stem = "-".join(path.relative_to(ctx.root / shown).with_suffix("").parts)
        name = next(name for name in (_kept(f"{stem}{n}-{tag}") + ".pdf" for n in ("", *(f"-{n}" for n in range(2, 2 + len(fresh)))))
                    if name not in out)
        if path in paths or name in own:
            log.info(f"{path.relative_to(ctx.root)} is attached by the product's own `asset_name:`, and not a second time")
        else:
            out[name] = File(path, name)
    return list(out.values())


def report(repo: Repository, tag: str, asked: "bool | None") -> "tuple[File | None, bool]":
    """The report to attach, or None after saying why not; and whether one of an earlier attempt has to go from the draft.

    Silent where nobody asked and the workflow made none: a release by hand, a product with no tests."""
    if asked is None and not os.environ.get(runreport.RELEASE_ENV):
        return None, False
    if asked is False:
        return None, True
    if not asked:
        try:
            seen = repo.visibility or ""
        except (GithubException, requests.exceptions.RequestException):
            seen = ""
        if seen != "private":
            what = f"this repository is {seen}" if seen else "GitHub did not say whether this repository is private, which counts as public"
            log.info(f"{tag} gets no test report: {what}, and a report holds what the tests printed. `with: {{ report: true }}` on "
                     f"the command of `release:github-publish` attaches it all the same")
            return None, True
    path = runreport.for_the_release()
    if not path.is_file():
        why = "none was made in this run. The step that makes it, in the derived release.yml, says why"
        log.warn(f"{tag} gets no test report: {why}")
        runreport.warn_on_the_page(NO_REPORT, f"{tag}: {why}.")
        return None, True
    return File(path, report_name(tag)), False


def _put(release: GitRelease, file: File) -> None:
    """`file` on the draft, once: the same bytes stay, other ones of that name are replaced."""
    digest = checksum.sha256_of(file.path)
    for there in github.assets(release):
        if there.name == file.name:
            if there.state == "uploaded" and there.digest == f"sha256:{digest}":
                log.ok(f"{file.name} is on the draft already, with the same sha256")
                return
            github.delete(there)
    made = github.attach(release, file.path, file.name, digest)
    if made.digest != f"sha256:{digest}":
        raise github.Unanswered(f"GitHub stored {file.name} with {made.digest or 'no digest'}, and the file is sha256:{digest}")


def _without(release: GitRelease, name: str) -> None:
    for there in github.assets(release):
        if there.name == name:
            github.delete(there)
            log.info(f"took {name} of an earlier attempt off the draft")


def _tried(what: str, do: Any, *args: Any) -> str:
    """"" when `do` went through, else the sentence that says why it did not."""
    try:
        do(*args)
    except github.Unanswered as unanswered:
        return f"{what}: {unanswered}"
    except GithubException as refused:
        return f"{what}: {github.said(refused)}"
    except (requests.exceptions.RequestException, OSError) as lost:
        return f"{what}: {lost}"
    return ""


def carried(repo: Repository, release: "GitRelease | None", tag: str, *, with_documents: bool, with_report: "bool | None",
            dry_run: bool) -> bool:
    """Put the documents and the report on the draft `release`. False, after saying why, where it must not be published as it is."""
    pdfs = documents(context.current().manifest_data(), tag) if with_documents else []
    html, leftover = report(repo, tag, with_report)
    if (html or leftover) and report_name(tag) in _own(context.current().manifest_data(), tag):
        log.info(f"{report_name(tag)} is attached by the product's own `asset_name:`, and simplon leaves that one alone")
        html, leftover = None, False
    if dry_run:
        for file in (*pdfs, *((html,) if html else ())):
            log.ok(f"dry run: would attach {file.path.relative_to(context.current().root)} as {file.name}")
        return True
    if release is None:
        return True     # the publish says it
    for file in pdfs:
        failed = _tried(f"{file.name} could not be attached", _put, release, file)
        if failed:
            log.error(f"{failed}. {tag} was not published: it stays a draft, and a re-run attaches what is missing")
            return False
    failed = _tried(f"{html.name} could not be attached", _put, release, html) if html else ""
    if leftover or failed:
        gone = _tried(f"{report_name(tag)} of an earlier attempt could not be taken off the draft", _without, release, report_name(tag))
        if gone:
            log.error(f"{gone}. {tag} was not published: it stays a draft, and a re-run tries again")
            return False
    if failed:
        log.warn(f"{failed}. {tag} goes out without its test report")
        runreport.warn_on_the_page(NO_REPORT, f"{tag}: {failed}.")
    return True
