"""`release:github-unpublished`, `release:github-draft`, `release:github-attach` and `release:github-publish` (si#486, part of si#463; the attach is si#553).

ONE COORDINATE PER MOMENT OF A RELEASE STARTED FROM GITHUB ACTIONS (Marco, si#463 D1):

  `unpublished`  before anything is built: does the tag have a PUBLISHED GitHub Release? A draft or none
                 is green, because that is an unfinished release, and a re-run may finish it. A published one is red,
                 because a published release is never overwritten. A question the API did not answer is red too:
                 nothing is released on an unanswered question.
  `draft`        before the build: a DRAFT release for the tag, with the `release-notes` artifact as its
                 body. A draft is not public and needs no tag on origin. A draft an earlier run left is
                 reused and its body replaced, so a failed run leaves at most one draft and the next run
                 picks it up.
  `attach`       after the build: the tested files and directories (a directory as a reproducible tar.gz,
                 si#1195), and a `.sha256` sidecar for each, become the assets of the draft; every other asset
                 on it is deleted. Its own moment because the files exist only
                 after the build (si#463 D) and its ports (files, evidence, the release-assets it produces)
                 are nobody else's. Every refusal that needs no GitHub comes first (`_planned`).
  `publish`      after the image push: the draft becomes the published release. Refused unless origin
                 carries the tag, because publishing a release whose tag does not exist makes GitHub create
                 that tag at the default branch's head - a tag nobody validated. Right before, the draft gets the
                 product's documents and the run's test report (si#1476, `releasefiles`).

One coordinate each, not one with a `--step`, because the ports differ per moment (only `draft` reads the
notes, only `attach` reads files, only `publish` produces the release) and a port cannot depend on a parameter.

firn built these three as a product module (`orchestrator/ghrelease.py`, firn#1040) and is not merging it:
this is that module, moved where every product reaches it. The differences are deliberate.
- No `vX.Y.Z` check: the pattern is the dispatch flow's (`release:check`, si#487), and a product whose release
  tags are build stamps uses these as they are.
- The draft points at `gitops.head_commit()`, not `GITHUB_SHA`. That is the same commit in a dispatch run, and also
  right by hand.
- "Origin carries the tag" is `gitops.remote_tag_commit`, the tri-state `release:tag` already asks,
  so the phrase has one meaning in the kernel.

PyGithub's `update_release` DEFAULTS `draft` TO FALSE. A reuse that rewrote the body without saying
`draft=True` would publish the draft before the build. So every update here names `draft` explicitly.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from github import GithubException
from github.GitRelease import GitRelease
from github.Repository import Repository

from simplon.adapters import checksum, github, treearchive
from simplon.kernel import log
from simplon.manifest import artifactsection, bound, context, outputs
from simplon.manifest import results as results_mod
from simplon.manifest.layout import validate_relative_dir
from simplon.model import artifactschema
from simplon.tasks import gitops, release, releasefiles

ARTIFACTS = "artifacts"
ENTRY = artifactschema.Release_notesEntry
ATTACH_COORDINATE = "release:github-attach"

#: What GitHub keeps of an asset name as it is (measured, si#553 Command 0). Any other ASCII character is stored as
#: `.`, a non-ASCII one or a leading `.` earns a `default.` prefix, so the URL the release would name is wrong.
_KEPT_NAME = re.compile(r"^[A-Za-z0-9_+@-][A-Za-z0-9_.+@-]*$")


def unpublished(tag: str = "") -> int:
    """0 when `tag` has no PUBLISHED GitHub Release (a draft or none); 1 when it has, or GitHub did not say."""
    name = _tag(tag)
    try:
        found = github.published(_repository(), name)
    except github.Unanswered as unanswered:
        log.error(f"could not tell whether {name} is published: {unanswered}. Nothing is released on a "
                  f"question that was not answered")
        return 1
    if found is not None:
        log.error(f"{name} is a published release ({found.html_url}); a published release is never "
                  f"overwritten. Choose the next version")
        return 1
    log.ok(f"{name} has no published release, so this is an unfinished release and may finish")
    return 0


def draft(name: str = "", tag: str = "", dry_run: bool = False) -> int:
    """Create, or reuse, the DRAFT release for `tag` with the `release-notes` artifact `name` as its body.

    `dry_run` (si#1251): every check and every question to GitHub, then what it would create or reuse; nothing is
    written."""
    version = _tag(tag)
    body = _notes(name)
    if body is None:
        return 1
    try:
        repo = _repository()
        usable, found = _one_draft(repo, version)
        if not usable:
            return 1
        if dry_run:
            notes = _notes_entry(context.current().manifest_data(), name).path
            lines = len(body.splitlines())
            would = (f"reuse the draft release {version} an earlier run left ({found.html_url})" if found is not None
                     else f"create the draft release {version}")
            log.ok(f"dry run: would {would} at {gitops.head_commit()}, with {notes} ({lines} line{'' if lines == 1 else 's'}) as its body; "
                   f"nothing was created or changed")
            return 0
        if found is not None:
            # `prerelease` is passed back as it is: PyGithub sends False for it otherwise, and a draft somebody
            # marked as a pre-release by hand would become a full release (si#486's final review)
            # The target is this run's commit, as on a created draft: GitHub keeps the old one unless told (si#1358).
            made = found.update_release(name=version, message=body, draft=True, prerelease=found.prerelease,
                                        target_commitish=gitops.head_commit())
            said = f"reused the draft release {version} an earlier run left, with this run's notes"
        else:
            made = repo.create_git_release(version, name=version, message=body, draft=True,
                                           target_commitish=gitops.head_commit())
            said = f"created the draft release {version}; it is published after the image is"
    except github.Unanswered as unanswered:
        log.error(f"no draft release for {version}: {unanswered}")
        return 1
    except GithubException as refused:
        log.error(f"GitHub refused the draft release for {version}: {github.said(refused)}")
        return 1
    except requests.exceptions.RequestException as unreachable:
        log.error(f"GitHub could not be reached for the draft release {version}: {unreachable}")
        return 1
    # THE ANSWER, NOT THE STATUS, as `publish` asks it: a release GitHub reports public before the build is
    # the one outcome this step exists to prevent, and it must not be logged as a draft.
    if not made.draft:
        log.error(f"GitHub answered the draft release for {version} as not a draft ({made.html_url}): it is "
                  f"public before anything was built. Check it by hand")
        return 1
    log.ok(said)
    return 0


@dataclass(frozen=True)
class _Upload:
    """One file `attach` puts on the draft: its entry, where it is, and the name and digest it goes by. For a
    directory, `path` is the archive packed from it and `relative` the directory's own path, the reference its
    `test:directory` record names (si#1195)."""
    entry: str
    path: Path
    relative: str
    name: str
    sha256: str
    archive: bool = False


def attach(tag: str = "", assets: str = "", dry_run: bool = False) -> int:
    """Attach the tested files bound to `files` and the tested directories bound to `directories` (each packed as a
    reproducible tar.gz, si#1195), and a `.sha256` sidecar for each, to the DRAFT release for `tag`, and write what
    was attached to the `release-assets` artifact `assets` (si#553).

    Every refusal that needs no GitHub is `_planned`'s and comes first. Then: the one draft (a published
    release is never touched), each file and then its sidecar (an asset of that name from an earlier run is
    deleted first, because GitHub refuses a taken name), GitHub's own digest read back and compared with the
    local one, and every asset this run did not upload deleted, each named in the log. The record is written
    last, so a record on disk is always the account of a draft that was checked.

    A failure after the first upload leaves a half-attached draft, which is the normal state of a failed
    release step: the message names what is on the draft and that a re-run replaces it. `attach` never calls
    `update_release`, so it cannot publish.

    `dry_run` (si#1251): every refusal and every question to GitHub, then each asset it would upload and each it
    would delete; nothing is uploaded or deleted, and the record is neither written nor removed. A rehearsal makes
    no draft, so a missing one is said as the draft step's to make, not refused."""
    version = _tag(tag)
    record_path = _record_path(context.current().manifest_data(), assets)
    # A record from an earlier run says "attached"; this run has not yet, and may refuse below, so it is not
    # left standing. Needs no GitHub, so no request precedes a refusal. A rehearsal attaches nothing and leaves the
    # record of the last real attach as it is (si#1251).
    if not dry_run:
        record_path.unlink(missing_ok=True)
    plan = _planned(context.current().manifest_data(), version)
    if plan is None or not _tested(plan):
        return 1
    try:
        owner = _public_repository()
        repo = _repository()
        usable, release = _one_draft(repo, version)
        if not usable:
            return 1
        if dry_run:
            return _rehearsed_attach(release, version, plan)
        if release is None:
            log.error(f"there is no draft release for {version} to attach to: `release:github-draft` makes "
                      f"it, before the build")
            return 1
        return _attached(release, version, plan, owner, record_path)
    except github.Unanswered as unanswered:
        log.error(f"nothing was attached to {version}: {unanswered}")
        return 1


def _rehearsed_attach(release: GitRelease | None, tag: str, plan: list[_Upload]) -> int:
    """si#1251: what `attach` would do to `release` (None: no draft yet), said and not done."""
    names = [f"{u.name} (sha256:{u.sha256}) and {u.name}.sha256" for u in plan]
    if release is None:
        log.info(f"dry run: there is no draft release for {tag} yet; `release:github-draft` makes it before this "
                 f"step on a real run, and a rehearsal makes none")
        stale: list[str] = []
        taken: set[str] = set()
    else:
        on_draft = {a.name for a in github.assets(release)}
        kept = {u.name for u in plan} | {f"{u.name}.sha256" for u in plan}
        taken = on_draft & kept
        stale = sorted(on_draft - kept)
    log.ok(f"dry run: would attach to the draft {tag}"
           + (f" ({release.html_url})" if release is not None else "") + ":\n  " + "\n  ".join(names)
           + (f"\n  replacing the earlier {', '.join(sorted(taken))}" if taken else "")
           + "".join(f"\n  and would delete {name}: this run would not upload it" for name in stale)
           + "\nnothing was uploaded or deleted")
    return 0


def _notes_entry(document: Mapping[str, Any], name: str) -> artifactschema.Release_notesEntry:
    """The `release-notes` entry `name`: the manifest half of `_notes`, which the refusal census walks
    (si#928). Whether its file holds notes is decided on disk, by `_notes`."""
    if not name:
        raise ValueError(f"which artifact? pin the release notes with `consumes:` from the `{ARTIFACTS}:` "
                         f"section, or pass --name")
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if name not in section:
        raise ValueError(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section; "
                         f"declared are: {', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, ENTRY, ctx.manifest_path.name, "release:github-draft")


def _public_repository() -> str:
    """`owner/name` as the adapter reads it (environment first, origin for the rest), for the URLs a record
    names."""
    gitops.configure(context.current().root)
    return github.where(gitops.origin_url())[0]


def _record_path(document: Mapping[str, Any], name: str) -> Path:
    """The absolute path of the `release-assets` entry `name`, refused by name when it is not one, as
    `results.path_of` does for a `test-result`. Handed the DOCUMENT, so the refusal census walks it (si#928)."""
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    if not name:
        raise ValueError(f"which artifact does {ATTACH_COORDINATE} record what it attached in? bind a "
                         f"`release-assets` artifact with `produces: {{ release-assets: <artifact> }}`")
    body = section.get(name) if isinstance(section, dict) else None
    if not isinstance(body, dict):
        raise ValueError(f"no artifact '{name}' in {ctx.manifest_path.name}'s `{ARTIFACTS}:` section")
    kind = str(body.get("kind", ""))
    if not artifactsection.is_a(kind, "release-assets"):
        raise ValueError(f"artifact '{name}' is a `{kind}`, not a `release-assets`: {ATTACH_COORDINATE} "
                         f"writes only to a `release-assets` artifact")
    if not body.get("path"):
        raise ValueError(f"release-assets '{name}' declares no `path:`: it is the file {ATTACH_COORDINATE} "
                         f"writes what it attached to")
    return ctx.root / str(body["path"])


def _sidecar(upload: _Upload) -> bytes:
    """What `sha256sum -c` reads: the hash, two spaces, the name the file is published under."""
    return f"{upload.sha256}  {upload.name}\n".encode()


def _attached(release: GitRelease, tag: str, plan: list[_Upload], owner: str, record_path: Path) -> int:
    """Put `plan` on `release` and write the record, or return 1 after saying what the draft holds."""
    staging = outputs.root() / "release-assets"
    staging.mkdir(parents=True, exist_ok=True)
    wanted: list[tuple[str, Path, str]] = []   # (published name, local path, local sha256)
    for upload in plan:
        side = staging / f"{upload.name}.sha256"
        content = _sidecar(upload)
        side.write_bytes(content)
        wanted += [(upload.name, upload.path, upload.sha256),
                   (f"{upload.name}.sha256", side, hashlib.sha256(content).hexdigest())]
    doing = ""
    touched = False   # a delete or an upload was sent: until then the draft is as this run found it
    on_draft: list[str] = []   # what this run has put there, for every failure below
    api_urls: dict[str, str] = {}   # si#1268: each uploaded asset's API URL, which serves it while still a draft

    def now() -> str:
        """What the draft holds, as GitHub lists it now; what this run put there when it cannot be asked."""
        if not touched:
            return f"nothing on the draft {tag} was changed; a re-run of {ATTACH_COORDINATE} starts again"
        try:
            holds = f"the draft {tag} holds {', '.join(sorted(a.name for a in github.assets(release))) or 'no assets'}"
        except (github.Unanswered, GithubException):
            holds = (f"this run had uploaded {', '.join(on_draft) or 'nothing'} when it stopped (the draft could "
                     f"not be listed to say more; an asset of an earlier run may be gone or still there)")
        return f"{holds}. It is not publishable as it is, and a re-run of {ATTACH_COORDINATE} puts it right"

    try:
        existing = {a.name: a for a in github.assets(release)}
        for name, path, digest in wanted:
            if name in existing:
                doing, touched = f"to delete the earlier {name}", True
                github.delete(existing.pop(name))
            doing, touched = f"the upload of {name}", True
            made = github.attach(release, path, name, digest)
            on_draft.append(name)
            api_urls[name] = made.url
            if made.digest != "sha256:" + digest:
                log.error(f"GitHub stored {name} with "
                          + (f"another digest, {made.digest}" if made.digest else "no digest")
                          + f", and the file is sha256:{digest}: it is not certain these are the bytes that "
                            f"were tested. {now()}")
                return 1
        kept = {name for name, _, _ in wanted}
        doing = "to list the assets of the draft"
        for stray in [a for a in github.assets(release) if a.name not in kept]:
            doing = f"to delete {stray.name}"
            github.delete(stray)
            log.warn(f"deleted the asset {stray.name} from the draft {tag}: this run did not upload it, so "
                     f"nothing says it was tested")
    except github.Unanswered as unanswered:
        log.error(f"{unanswered}. {now()}")
        return 1
    except GithubException as refused:
        log.error(f"GitHub refused {doing or 'to list the assets of the draft'}: {github.said(refused)}. {now()}")
        return 1
    base = f"https://github.com/{owner}/releases/download/{tag}/"
    record = {"tag": tag, "assets": [
        {"name": u.name, "url_after_publish": base + u.name, "api_url": api_urls[u.name], "sha256": u.sha256,
         "sidecar": {"name": f"{u.name}.sha256", "url_after_publish": base + f"{u.name}.sha256",
                     "sha256": hashlib.sha256(_sidecar(u)).hexdigest()}} for u in plan]}
    record_path.parent.mkdir(parents=True, exist_ok=True)
    record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    packed = sum(u.archive for u in plan)
    files = len(plan) - packed
    what = " and ".join(f"{n} {word}{'' if n == 1 else 's'}" for n, word in ((files, "file"), (packed, "directory archive"))
                        if n)
    log.ok(f"attached {what} and their sidecars to the draft {tag} ({release.html_url}), checked "
           f"against GitHub's digests; the URLs in {record_path.name} are public only after publishing")
    return 0


def _planned(document: Mapping[str, Any], tag: str) -> list[_Upload] | None:
    """What `attach` would put on the draft, or None after saying why not, before GitHub was asked.

    Every refusal names the entry, what is wrong and the way out. Nothing is read from GitHub: a file that is
    not the tested one, or whose name GitHub would rewrite, costs a draft's assets once uploaded. Handed the
    DOCUMENT, so the refusal census walks it (si#928); the evidence (`_tested`) is asked by the caller, because
    it is decided on the bound records on disk, not on the manifest."""
    files, directories = bound.names("files") or (), bound.names("directories") or ()
    if not files and not directories:
        log.error(f"{ATTACH_COORDINATE} is bound to no files and no directories, so there is nothing to attach: "
                  f"bind the files to attach with `consumes: {{ files: [...] }}`, a directory or built site with "
                  f"`consumes: {{ directories: [...] }}`")
        return None
    ctx = context.current()
    section = document.get(ARTIFACTS) or {}
    source = ctx.manifest_path.name
    planned: list[_Upload] = []
    problems: list[str] = []
    for port, name in [("files", n) for n in files] + [("directories", n) for n in directories]:
        if name not in section:
            raise ValueError(f"{source}: no artifact '{name}' in the `{ARTIFACTS}:` section; declared are: "
                             f"{', '.join(sorted(str(k) for k in section)) or '(none)'}")
        entry: artifactschema.FileEntry | artifactschema.DirectoryEntry = (
            artifactsection.entry(section, name, artifactschema.FileEntry, source, ATTACH_COORDINATE, port=port)
            if port == "files" else
            artifactsection.entry(section, name, artifactschema.DirectoryEntry, source, ATTACH_COORDINATE, port=port))
        if not entry.asset_name:
            example = "tool-{tag}-linux-amd64" if port == "files" else "product-{tag}-site.tar.gz"
            problems.append(f"'{name}' has no `asset_name`: give the name it is attached under, e.g. "
                            f"`asset_name: {example}`")
            continue
        asset = entry.asset_name.replace("{tag}", tag)
        if not _KEPT_NAME.fullmatch(asset):
            problems.append(f"'{name}': the asset name '{asset}' is empty, starts with `.` or has a character "
                            f"outside A-Z a-z 0-9 _ . + @ -, and GitHub would store another name (other ASCII "
                            f"becomes `.`, non-ASCII and a leading dot get a `default.` prefix), so the "
                            f"`release-assets` URL would be wrong: rename it in `asset_name`")
            continue
        relative = validate_relative_dir(entry.path or "", f"{source}: '{ARTIFACTS}.{name}': 'path'",
                                         "give the file's path under the product root, e.g. 'build/tool'",
                                         inside="the product root")
        path = ctx.root / relative
        if port == "directories":
            if not path.is_dir():
                problems.append(f"'{name}' has no directory at {relative}: run the command that produces it first")
                continue
            archive = outputs.root() / "release-assets" / asset
            try:
                planned.append(_Upload(name, archive, relative, asset, treearchive.pack(path, archive), archive=True))
            except (treearchive.NotPackable, OSError) as unpacked:
                problems.append(f"'{name}': {relative} could not be packed: {unpacked}")
            continue
        if not path.is_file():
            problems.append(f"'{name}' has nothing at {relative}: run the command that produces it first")
            continue
        planned.append(_Upload(name, path, relative, asset, checksum.sha256_of(path)))
    # every name a run puts on the draft: each file's own and its sidecar's, so `tool` beside `tool.sha256`
    # (whose sidecar would overwrite the second file) is refused with the rest
    by_name: dict[str, list[tuple[str, str]]] = {}
    for upload in planned:
        by_name.setdefault(upload.name, []).append((upload.entry, repr(upload.entry)))
        by_name.setdefault(f"{upload.name}.sha256", []).append((upload.entry, f"{upload.entry!r} (its sidecar)"))
    reported: set[tuple[str, ...]] = set()   # a twice-named file collides again on its sidecar: say it once
    for asset, owners in by_name.items():
        entries = tuple(entry for entry, _ in owners)
        if len(owners) > 1 and entries not in reported:
            reported.add(entries)
            problems.append(f"{' and '.join(said for _, said in owners)} both expand to the asset name {asset}: one would "
                            f"replace the other; make their `asset_name` differ")
    if problems:
        log.error(f"{ATTACH_COORDINATE} refused for {tag}, so no asset was uploaded or deleted:\n  "
                  + "\n  ".join(problems))
        return None
    return planned


def _tested(planned: list[_Upload]) -> bool:
    """True when the bound evidence names every file by its product-relative path with the digest it has now,
    else False after saying which does not (`results.untested`, the one rule every release applies)."""
    return not results_mod.refused_untested(
        ATTACH_COORDINATE, [(upload.relative, {"sha256:" + upload.sha256}) for upload in planned],
        "no asset was uploaded or deleted; run test:file on each file and test:directory on each directory with "
        "its result bound to `evidence`, then attach")


def publish(tag: str = "", dry_run: bool = False, documents: bool = True, report: "bool | None" = None) -> int:
    """Publish the draft release for `tag`, which origin must already carry.

    Before that it gets the PDFs of `build:documents`, unless `documents` is false, and the run's test report: by itself in a
    private repository, in any other one only where `report` is true (si#1476, `releasefiles`).

    `dry_run` (si#1251): every question, then what it would publish and whether it would mark it "Latest"; nothing
    is changed. A rehearsal pushes no tag and makes no draft, so a missing one is said as its step's to make."""
    version = _tag(tag)
    at = gitops.remote_tag_commit(version)
    if at is None:
        log.error(f"could not ask origin for the tag {version}, so nothing was published: publishing a tag "
                  f"origin may not carry would make GitHub create it")
        return 1
    if not at and dry_run:
        log.info(f"dry run: origin has no tag {version} yet; `release:tag` pushes it before this step on a real "
                 f"run, and a rehearsal pushes none")
    elif not at:
        log.error(f"origin has no tag {version}, and publishing would create it at the default branch's "
                  f"head: nothing was published. `release:tag` pushes it")
        return 1
    # si#1193: GitHub marks a newly published release "Latest" unless told otherwise, so an older line's patch would
    # take the mark from the newest line. Only the newest release is marked; the decision is the release job's. A tag
    # that is no release version (`v2.0.0-rc1`) has no line, and GitHub's own rule stays.
    latest: bool | None = None
    if release.VERSION.fullmatch(version):
        latest = release.newest(version, dry_run=dry_run)
        if latest is None:
            log.error(f"{version} was not published: whether it may be marked \"Latest\" has no answer; it stays a "
                      f"draft")
            return 1
        if not latest:
            log.info(f"{version} is published without the \"Latest\" mark: only the newest line publishes latest "
                     f"(si#1193)")
    marked = {} if latest is None else {"make_latest": "true" if latest else "false"}
    try:
        repo = _repository()
        usable, found = _one_draft(repo, version, publishing=True)
        if not usable or not releasefiles.carried(repo, found, version, with_documents=documents, with_report=report,
                                                  dry_run=dry_run):
            return 1
        if dry_run:
            mark = ("" if latest is None else " and mark it \"Latest\"" if latest else
                    " without the \"Latest\" mark")
            if found is None:
                log.info(f"dry run: there is no draft release for {version} yet; `release:github-draft` makes it "
                         f"before the build on a real run, and a rehearsal makes none")
            log.ok(f"dry run: would publish the draft release {version}"
                   + (f" ({found.html_url})" if found is not None else "") + f"{mark}; nothing was changed")
            return 0
        if found is None:
            log.error(f"there is no draft release for {version} to publish: `release:github-draft` makes it, "
                      f"before the build")
            return 1
        done = found.update_release(name=found.name or version, message=found.body or "", draft=False,
                                    prerelease=found.prerelease, tag_name=version, **marked)
    except github.Unanswered as unanswered:
        log.error(f"{version} was not published: {unanswered}")
        return 1
    except (GithubException, requests.exceptions.RequestException) as refused:
        why = github.said(refused) if isinstance(refused, GithubException) else str(refused)
        log.error(f"GitHub refused to publish {version}: {why}; it stays a draft, and a re-run publishes it")
        return 1
    if done.draft:
        log.error(f"GitHub answered the publish of {version} but the release is still a draft "
                  f"({done.html_url}); it stays a draft, and a re-run publishes it")
        return 1
    log.ok(f"published the GitHub Release {version}: {done.html_url}")
    return 0


def _tag(tag: str) -> str:
    """The tag, stripped, or a ValueError before anything is asked."""
    name = tag.strip()
    if not name:
        raise ValueError("which release? pass the tag exactly as it exists or will exist (e.g. v1.4.0)")
    if not gitops.valid_tag_name(name):
        raise ValueError(f"'{tag}' is not a tag git would accept (`git check-ref-format`)")
    return name


def _repository() -> Repository:
    gitops.configure(context.current().root)
    return github.repository(gitops.origin_url())


def _one_draft(repo: Repository, tag: str, *, publishing: bool = False) -> tuple[bool, GitRelease | None]:
    """(True, the one draft for `tag` or None when there is none), or (False, None) after saying why the
    matches may not be used.

    A published release among the matches wins, so it is never modified. Two drafts are refused, naming each:
    which one this run meant is not the kernel's to guess."""
    matches = github.releases_for(repo, tag)
    public = [r for r in matches if not r.draft]
    if public:
        if publishing:
            log.error(f"{tag} is already published ({public[0].html_url}); nothing was changed")
        else:
            log.error(f"{tag} is already a published release ({public[0].html_url}); it is never "
                      f"overwritten, so no draft was made")
        return False, None
    if len(matches) > 1:
        log.error(f"{len(matches)} draft releases carry the tag {tag}: "
                  f"{', '.join(r.html_url for r in matches)}. Delete all but one; which this run meant is "
                  f"not the kernel's to guess")
        return False, None
    return True, (matches[0] if matches else None)


def _notes(name: str) -> str | None:
    """The text of the `release-notes` artifact `name`, or None after saying why there is none."""
    ctx = context.current()
    entry = _notes_entry(ctx.manifest_data(), name)
    path = ctx.root / str(entry.path)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if not text.strip():
        log.error(f"{entry.path} holds no notes: run `release:notes` for this tag in this checkout first")
        return None
    return text
