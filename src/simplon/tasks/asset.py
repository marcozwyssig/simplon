"""`release:asset` - attach declared FILES to a GitHub release.

THE OTHER HALF OF `release:artifact`. That one publishes a directory to a registry, where a consuming
BUILD pulls it with its own token; this one attaches files to a release, where a PERSON downloads them
from a page. Same act, different reader, and the choice between them is the product's to make - a
private repository can offer both, a public one has to decide what its licence lets it hand out.

ONE WAY TO TALK TO A RELEASE (si#685). This used to run `gh release create` (with no time limit) and `gh
release upload --clobber`, with gh's own token store, beside the release coordinates' PyGithub adapter. Now it
goes through `adapters.github` like them: one token reader (`githubpackages.token()`), one timeout
(`github.TIMEOUT_S`), and the three answers - found, absent, `Unanswered` - kept apart. `gh` is no longer
needed to attach a file.

THE MECHANICS gh gave are kept, written against the adapter:
- the release is the one the tag names, draft or published: a draft an earlier step (`release:github-draft`)
  made is attached to, and so is the published release matrix cells share (cleon, asbundle). Two releases
  for the tag are refused, because which one was meant is not the kernel's to guess;
- none at all is created, published, with the entry's `title:` and `notes:`, as `gh release create` did.
  Cells race for that create; one that loses it (GitHub's 422 `already_exists`) reads the winner's;
- unless the entry says `draft: true` (Marco on #1227): then only the one draft is attached to, nothing is
  created and a published release is never touched, so a missing draft is red and never a release published
  before the build;
- an asset of the same name is replaced (`--clobber`): deleted, then uploaded.

EACH FILE GETS A `.sha256` BESIDE IT (si#685), in the form `sha256sum -c` reads, as `release:github-attach`
writes it. And nothing is reported attached until it is READ BACK: the release's asset list, after the
uploads, names every file and sidecar with the size and GitHub's own sha256 digest this run expected. So the
three outcomes stay apart: attached and read back is 0; a declared source that matched no file is 1, never an
empty success; a refused, unanswered or mismatched upload is 1, naming what the release holds.

PER-OS BINARIES. One entry serves every runner of a matrix: `asset_name:` (and `source:`) may say `{tag}`,
`{os}`, `{arch}` and `{exe}`, which this host fills in - `linux`/`darwin`/`windows`, `amd64`/`arm64`, and
`.exe` on Windows only - so `firn-{tag}-{os}-{arch}{exe}` is `firn-v1.2.0-windows-amd64.exe` on a Windows
x64 runner. Without `asset_name:` a file keeps its own name, as with gh.

WHAT IT DOES NOT DO: decide the version, name the files, or say which repository they belong to when the
product has not. Those are the product's, and they arrive through the manifest's `assets:` section.
"""
from __future__ import annotations

import hashlib
import os
import platform
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import requests
from github import GithubException
from github.GitRelease import GitRelease
from github.Requester import Requester
from github.Repository import Repository

from simplon.adapters import checksum, github, githubpackages
from simplon.kernel import log
from simplon.manifest import artifactsection, context, outputs
from simplon.tasks import binary, gitops
from simplon.tasks.githubrelease import _KEPT_NAME

SECTION = "assets"
COORDINATE = "release:asset"

#: si#1286: the commit release.yml's cells build, set there alone (`releasecells`), under the prefix the launcher
#: forwards into its container. Unset, GitHub cuts the tag of a release this task
#: creates where it always did, at the default branch's tip.
COMMIT_ENV = "DELIVERY_RELEASE_COMMIT"

_HOST_WORDS = ("{os}", "{arch}", "{exe}")

#: The rate an upload is granted on top of `github.TIMEOUT_S`, so its time limit grows with the file. The limit is
#: requests' read timeout: measured (si#685, a local server reading 1 MB slowly against a 2 s limit), it is not a
#: bound on the whole transfer but starts once the last bytes are in the socket's buffer, and an answer slower
#: than that is a ReadTimeout. With the 30 s every question gets, a large binary whose answer is slow would be cut
#: off AFTER its same-named predecessor was deleted. 256 KiB/s is an assumed floor, not a measured GitHub rate.
UPLOAD_BYTES_PER_S = 256 * 1024


@dataclass(frozen=True)
class _File:
    """One file this run attaches: where it is, the name it goes by, its digest and size."""
    path: Path
    name: str
    sha256: str
    size: int

    @property
    def sidecar(self) -> bytes:
        """What `sha256sum -c` reads: the hash, two spaces, the name the file is published under."""
        return f"{self.sha256}  {self.name}\n".encode()


def _host() -> tuple[str, str] | None:
    """(`{os}`, `{arch}`) for this host, or None for one no asset name has a word for. The words are
    `binary.host_platform()`'s, the kernel's one host mapping (si#447): firn's spelling (`firn-<tag>-darwin-arm64`,
    `firn-<tag>-windows-amd64.exe`; firn#1133, #1134), which `adapters.firnrelease` reads back."""
    said = binary.host_platform()
    if said is None:
        return None
    os_name, _, arch = said.partition("/")
    return os_name, arch


def _declared(document: Mapping[str, Any], name: str) -> dict:
    ctx = context.current()
    section = (document.get(SECTION) or {})
    if name not in section:
        raise ValueError(
            f"no asset '{name}' in {ctx.manifest_path.name}'s `{SECTION}:` section; declared are: "
            f"{', '.join(sorted(section)) or '(none)'}")
    return dict(section[name])


def _to_publish(document: Mapping[str, Any], name: str, tag: str) -> tuple[dict, str]:
    """`release:asset`'s manifest half, decided with nothing running (si#928): the entry and its tag."""
    spec, ctx = _declared(document, name), context.current()
    given = artifactsection.tag_from(spec.get("tag"), spec.get("tag_from"),
                                     f"{ctx.manifest_path.name}: '{SECTION}.{name}'")
    resolved = tag or spec.get("tag", "") or (artifactsection.read_tag(given, ctx.root) if given is not None else "")
    if not resolved:
        raise ValueError(
            f"asset '{name}' has no tag: declare `tag:` in the `{SECTION}:` section for a constant one, "
            f"or `tag_from: {{ file:, key: }}` or --tag for a version that is only known after a build")
    if not isinstance(spec.get("draft", False), bool):
        raise ValueError(
            f"asset '{name}': `draft:` is true or false, not {spec['draft']!r}. `draft: true` attaches only to the one "
            f"draft release `release:github-draft` made; without it a missing release is created, published")
    return spec, resolved


def _expand(text: str, tag: str, host: tuple[str, str] | None) -> str:
    """`text` with `{tag}` and, when `host` is known, `{os}`, `{arch}` and `{exe}` filled in."""
    text = text.replace("{tag}", tag)
    if host is None:
        return text
    return (text.replace("{os}", host[0]).replace("{arch}", host[1])
            .replace("{exe}", ".exe" if host[0] == "windows" else ""))


def _planned(document: Mapping[str, Any], name: str, tag: str, root: Path,
             host: tuple[str, str] | None) -> tuple[dict, str, list[_File] | None]:
    """The entry, its tag, and the files `name` attaches for it on this host - or None for the files after saying
    why not, before GitHub is asked, so a refusal here leaves the release as it was. Handed the DOCUMENT, so the
    refusal census walks it (si#928)."""
    spec, tag = _to_publish(document, name, tag)
    source, template = str(spec.get("source", "")), str(spec.get("asset_name", "") or "")
    if host is None and any(word in source + template for word in _HOST_WORDS):
        log.error(f"asset '{name}' names its file by the host ({', '.join(_HOST_WORDS)}), and this host "
                  f"({platform.system()} {platform.machine()}) is none of {sorted(binary.SYSTEMS)} x "
                  f"{sorted(binary.ARCHES)}: nothing was uploaded")
        return spec, tag, None
    pattern = _expand(source, tag, host)
    if PurePosixPath(pattern).is_absolute() or PureWindowsPath(pattern).anchor:
        log.error(f"asset '{name}': `source: {source}` is absolute, and a source is a glob relative to the product "
                  f"root ({root}): write it from there, e.g. `build/native/tool`")
        return spec, tag, None
    files = sorted(p for p in root.glob(pattern) if p.is_file()) if pattern else []
    if not files:
        log.error(f"nothing to publish for asset '{name}': `source: {source}` matches no file under the product "
                  f"root. The assets are built by the product, not by this task; a declared file that is not "
                  f"there is red, never an empty success")
        return spec, tag, None
    planned = [_File(f, _expand(template, tag, host) if template else f.name, checksum.sha256_of(f),
                     f.stat().st_size) for f in files]
    problems = [f"'{p.name}' (from {p.path.relative_to(root)}) is a name GitHub would store differently: "
                f"empty, a leading `.`, or a character outside A-Z a-z 0-9 _ . + @ - (rename it in `asset_name:`)"
                for p in planned if not _KEPT_NAME.fullmatch(p.name)]
    owners: dict[str, list[str]] = {}
    for p in planned:
        owners.setdefault(p.name, []).append(str(p.path.relative_to(root)))
        owners.setdefault(f"{p.name}.sha256", []).append(f"{p.path.relative_to(root)} (its sidecar)")
    problems += [f"{' and '.join(who)} would all be attached as {asset}: one would replace the other"
                 for asset, who in owners.items() if len(who) > 1]
    if problems:
        log.error(f"{COORDINATE} refused '{name}' for {tag}, so nothing was uploaded:\n  " + "\n  ".join(problems))
        return spec, tag, None
    return spec, tag, planned


def publish(name: str = "", tag: str = "") -> int:
    """Attach the files `name` declares, each with its `.sha256`, to the release for `tag`, and read them back."""
    if not name:
        raise ValueError(f"which asset? pin one with `with: {{ name: ... }}` from the `{SECTION}:` "
                         f"section, or pass --name")
    ctx = context.current()
    spec, resolved, plan = _planned(ctx.manifest_data(), name, tag, ctx.root, _host())
    if plan is None:
        return 1
    try:
        release = _release(_repository(str(spec.get("repository", "") or "")), resolved, spec)
        if release is None:
            return 1
        return _attached(release, resolved, plan)
    except github.Unanswered as unanswered:
        log.error(f"nothing was attached to {resolved}: {unanswered}")
        return 1


def _repository(declared: str) -> Repository:
    """The declared `repository:` (`owner/name`), else the product's own, as the release coordinates read it."""
    if not declared:
        gitops.configure(context.current().root)
        return github.repository(gitops.origin_url())
    try:
        token = githubpackages.token()
    except githubpackages.PackageError as missing:
        raise github.Unanswered(str(missing)) from None
    return github.other(declared, token)


def _release(repo: Repository, tag: str, spec: Mapping[str, Any]) -> GitRelease | None:
    """The one release for `tag`, draft or published; created published when there is none. With `draft: true`
    only the one draft, never created and never a published one. None after saying why none may be used."""
    found = github.releases_for(repo, tag)
    if spec.get("draft") is True:
        return _the_draft(found, tag)
    if len(found) > 1:
        log.error(f"{len(found)} releases carry the tag {tag}: {', '.join(r.html_url for r in found)}. "
                  f"Nothing was attached; which one was meant is not the kernel's to guess")
        return None
    if found:
        return found[0]
    # si#1286: in a release per platform nothing cut the tag, so GitHub cuts it with the release: on the commit the
    # cells built, not on the default branch's tip, which may have moved since. Of this repository alone: another one
    # does not hold that commit.
    commit, here = os.environ.get(COMMIT_ENV, ""), os.environ.get("GITHUB_REPOSITORY", "")
    declared = str(spec.get("repository", "") or "") or here
    own: dict[str, Any] = {"target_commitish": commit} if commit and declared.lower() == here.lower() else {}
    try:
        made = repo.create_git_release(tag, name=str(spec.get("title", "") or tag),
                                       message=str(spec.get("notes", "") or ""), draft=False, **own)
        log.info(f"created the release {tag} ({made.html_url})")
        return made
    except GithubException as refused:
        if refused.status != 422:
            log.error(f"GitHub refused to create the release {tag}, so nothing was attached: {github.said(refused)}")
            return None
        # Another cell's create won the race. The tag lookup answers a PUBLISHED release at once, where the
        # list lags a create by seconds (measured, test_githubattach_e2e.py).
        winner = github.published(repo, tag)
        if winner is None:
            log.error(f"GitHub refused to create the release {tag} ({github.said(refused)}), and no published "
                      f"release {tag} is there to attach to: nothing was attached")
            return None
        return winner
    except requests.exceptions.RequestException as unreachable:
        raise github.Unanswered(f"could not create the release {tag}: {unreachable}") from None


def _the_draft(found: list[GitRelease], tag: str) -> GitRelease | None:
    """`draft: true` (Marco on #1227): the one draft for `tag`, or None after saying what was found instead. A
    published release is never touched, and nothing is created: a missing draft (or a listing that lags behind
    `release:github-draft`, measured in si#553) is red, never a release published before the build."""
    drafts = [r for r in found if r.draft]
    public = [r for r in found if not r.draft]
    if public:
        log.error(f"`draft: true`, and {tag} has "
                  + ("only a published release" if not drafts else "a published release beside its draft")
                  + f" ({public[0].html_url}): a published release is never touched, so nothing was attached")
        return None
    if not drafts:
        log.error(f"`draft: true`, and {tag} has no release at all, so nothing was attached and nothing was created: "
                  f"`release:github-draft` makes the draft before the build (a draft made seconds ago may not be "
                  f"listed yet; a re-run finds it)")
        return None
    if len(drafts) > 1:
        log.error(f"{len(drafts)} draft releases carry the tag {tag}: {', '.join(r.html_url for r in drafts)}. "
                  f"Nothing was attached; which one was meant is not the kernel's to guess")
        return None
    return drafts[0]


def _patient(release: GitRelease, size: int) -> GitRelease:
    """`release` on a client whose time limit is `github.TIMEOUT_S` plus `size` at `UPLOAD_BYTES_PER_S`: the same
    token, host and no-retry setting, only a longer wait. PyGithub has no per-call timeout; a requester is built
    from the release's own `kwargs`, so nothing else about the client differs."""
    limit = github.TIMEOUT_S + size / UPLOAD_BYTES_PER_S
    requester = Requester(**{**release.requester.kwargs, "timeout": limit})
    # Only what an upload reads. Not `raw_data`: a listed release is not complete, and reading it would ask GitHub
    # for the whole release once more.
    return GitRelease(requester, {}, {"id": release.id, "url": release.url, "upload_url": release.upload_url},
                      completed=True)


def _attached(release: GitRelease, tag: str, plan: list[_File]) -> int:
    """Upload each file and its sidecar (replacing one of the same name), then read every one back.

    A same-named asset is DELETED BEFORE the upload, because GitHub refuses a taken name (422). So an upload that
    fails after the delete leaves the release without that asset, and the message says so: a re-run uploads it
    again, since its plan comes from the files on disk and not from what the release holds."""
    staging = outputs.root() / "release-asset"
    staging.mkdir(parents=True, exist_ok=True)
    wanted: list[tuple[str, Path, str, int]] = []   # (asset name, local path, sha256, size)
    for f in plan:
        side = staging / f"{f.name}.sha256"
        side.write_bytes(f.sidecar)
        wanted += [(f.name, f.path, f.sha256, f.size),
                   (side.name, side, hashlib.sha256(f.sidecar).hexdigest(), len(f.sidecar))]
    names = ", ".join(n for n, _, _, _ in wanted)
    doing = "to list the assets of the release"
    try:
        existing = {a.name: a for a in github.assets(release)}
        for asset, path, _, size in wanted:
            if asset in existing:
                doing = f"to delete the earlier {asset}"
                github.delete(existing.pop(asset))
            doing = f"the upload of {asset}"
            log.info(f"uploading {asset} ({size} bytes) to the release {tag}")
            github.upload(_patient(release, size), path, asset)
        doing = "to list the assets of the release for the read-back"
        held = {a.name: a for a in github.assets(release)}
        wrong: list[str] = []
        undigested: list[str] = []
        for asset, _, digest, size in wanted:
            doing = f"to read back {asset}"
            there = held.get(asset)
            if there is None:
                wrong.append(f"{asset} is not listed")
                continue
            if not there.digest:
                undigested.append(asset)
            if there.size != size or there.digest != "sha256:" + digest:
                wrong.append(f"{asset} is listed with {there.size} bytes and {there.digest or 'no digest'}, and "
                             f"this run uploaded {size} bytes with sha256:{digest}")
    except github.Unanswered as unanswered:
        log.error(f"{unanswered}. Not everything of {names} is on {tag} as checked (a same-named asset is deleted "
                  f"before its upload, so it may be missing now); a re-run uploads it again")
        return 1
    except GithubException as refused:
        log.error(f"GitHub refused {doing}: {github.said(refused)}. Not everything of {names} is on {tag} as "
                  f"checked (a same-named asset is deleted before its upload, so it may be missing now); a re-run "
                  f"uploads it again")
        return 1
    except requests.exceptions.RequestException as unreachable:   # a listed asset completing itself
        log.error(f"GitHub could not be reached {doing}: {unreachable}. Not everything of {names} is on {tag} "
                  f"as checked; a re-run replaces it")
        return 1
    if wrong:
        log.error(f"the read-back of {tag} does not show what was uploaded, so it is not certain these are the "
                  f"bytes that were built: " + "; ".join(wrong) + ". "
                  + (f"GitHub sent no digest for {', '.join(undigested)}: a re-run helps only if GitHub had not yet "
                     f"computed it. An API that never sends one (an older GitHub Enterprise, named by GITHUB_API_URL) "
                     f"stays red on every run, because nothing else proves these are the built bytes"
                     if undigested else "A re-run replaces them"))
        return 1
    log.ok(f"attached {len(plan)} file{'' if len(plan) == 1 else 's'} and their .sha256 to the release {tag} "
           f"({release.html_url}), read back by name, size and GitHub's sha256 digest")
    return 0
