"""`build:fetch` - download a declared file, check its sha256, and leave it under the product root (si#343).

WHY THIS IS THE KERNEL'S. firn's toolchain image needs Gradle, a 130 MB archive from outside its signed
package repository, and Marco decided on firn#547 that simplon downloads and stores it, in a place git
ignores, and the image build takes it from there. A Dockerfile that downloads it itself (firn#770's `FROM
scratch` + `ADD --checksum`) caches well - measured 4.5 s against 29 s - but cannot build offline, and
fetches it again after every builder-cache prune. `simplon.adapters.fetch.download` and
`simplon.adapters.checksum.sha256_of` already did both halves as library functions; what was missing is a
coordinate a manifest can name without a command body of its own, which firn's adr/0008 rules out.

WHAT A PRODUCT STATES, ONCE. A `kind: file` entry in `artifacts:` carries the `url`, its `sha256` and the
`path` the file lives at. An image whose `contexts:` names the entry gets the file's directory as a
`--build-context` under the entry's name (`tasks.image`), so the path is written in one place and the
Dockerfile reads `--mount=type=bind,from=<name>,source=/<file name>`.

THE VERSION MAY LIVE ELSEWHERE, AND THEN IT IS READ, NOT RESTATED. `version_from: {file, key}` names a TOML
file under the product root and a dotted key in it (firn: `gradle/libs.versions.toml`, `versions.gradle`),
and `{version}` in the url is replaced by that value. The sha256 cannot follow a version - it is the
statement about one particular archive - so a moved version with an old sha256 fails closed, and the message
names both, rather than downloading something nobody checked.

THE URL IS PART OF "ALREADY THERE" (si#493). The sha256 alone cannot see a moved version: the old archive
still matches the old sha256 while the url now names another file, and this module answered "nothing to
fetch" and built the old archive under the new version. So every file this command leaves - under `path` and
in the download cache - carries a record beside it, `<file>.url`, naming the url its bytes were verified
against, and a file counts as there only when its sha256 AND its record match the declaration. Otherwise
the url is fetched and the checksum rules on what it serves now: a moved version with an old sha256 fails
there, and a mirror move serving the same bytes passes. A file with no record (one an earlier kernel left,
or one put there by hand) is not a match - it costs one download, where trusting it is the defect.
BuildKit's layer key does not see the record: a `--build-context` directory gaining `gradle.zip.url` beside
a bind-mounted `gradle.zip` left the layer CACHED (measured 2026-11-11, buildx 0.38.1), and changing the
archive itself rebuilt it.

"NOTHING TO DO" AND "FAILED" ARE TWO ANSWERS. A file that is already there with the declared checksum and
url is rc 0 and says so; a download that fails, or arrives with another checksum, is rc 1 and leaves NOTHING under
`path` - the bytes land beside it under a staging name and are renamed into place only once they match.
A file under `path` with the wrong checksum (the previous version's archive) is replaced, and the run says
that too.

A DOWNLOAD CACHE, OUTSIDE THE TREE (si#600). The file under `path` is gone after every `clean`, every
fresh checkout and every CI job, and each of those fetched the archive again. firn bridged it with a
cache of its own (`FIRN_DIST_CACHE`, firn#1240); Marco decided on si#600 that the kernel carries one for
every product, with no manifest key. It lives at `DELIVERY_DIST_CACHE` (`off` turns it off), else
`$RUNNER_TOOL_CACHE/simplon/dist` on a CI runner, else `${XDG_CACHE_HOME:-$HOME/.cache}/simplon/dist`,
keyed `<sha256>/<file name>` - the checksum is the key because it is the one statement about the bytes.
A hit is copied beside `path`, verified AGAIN on the copy, and renamed into place; a miss downloads as
before and then copies the verified file into the cache under a unique `.partial` name. EVERY CACHE
FAULT IS A WARNING AND A MISS, never the verdict: an unreadable entry, a wrong checksum in the cache (it
is removed and replaced), a cache that cannot be written. Only the fetch decides the exit code, and the
four outcomes are four different lines - "from the download cache", "fetched ...; stored in the download
cache", "fetched ...; cache not written: <reason>", "fetched ...; the download cache is off". The
launcher mounts the host's cache into the kernel's container on the container route, at a fixed path
it names through the same variable.

A HOSTED RUNNER STARTS EMPTY, SO CI CARRIES THE CACHE ACROSS RUNS (si#1265). On a GitHub-hosted platform cell
`$RUNNER_TOOL_CACHE` is empty on every run, so the cache above never hit there, and one stalled GraalVM transfer
turned a host cell red (firn run 50295149501). Marco chose a cache keyed by the pinned sha256 over a retry:
a derived job on a platform cell restores `<cache>/<sha256>/` with actions/cache before its leaves and saves it
after them (`workflowgen.dist_cache_steps`), keyed by the sha256 and a hash of the url, the file name and the
mirrors, so a key that hits names an entry `_restore` takes. An entry
that holds anything but the expected files is not taken, with a warning (`cachehandoff.restore_download`); a restored entry is still checked like any other hit, on the copy. A job on
another GitHub-hosted kind (`github-ubuntu`) starts empty too and is not cached: reopened by a stalled download
turning one red. A cold cache still
downloads, and a failure says the url and the seconds it took. Since si#1444 a source that gives no answer is asked again
by `fetch.download`, which the choice of a cache over a retry had left out: one lost connection turned three runs red in one
night. REJECTED still: a longer read timeout here. Reopened by the cache
measured missing on runs where it should hit (eviction after seven days unused, or the repository's size limit).

A SECOND SOURCE IS DECLARED, NOT GUESSED (si#1299). `mirrors:` lists where the same file is fetched when `url` does
not deliver; `url` is asked first, then the mirrors in the order written. Only the last of them is asked again when it gives no
answer (si#1444): before that the next source is the better question, and a silent one costs its time limit and not minutes.
  - NOT DELIVERED GOES ON, OTHER BYTES STOP. Every `DownloadError` (a 404, another HTTP error, no connection, a stall,
    a truncated body) asks the next source, but one this machine caused (a full disk, no permission) is red at once:
    another source could not be written either. A file that arrives with another sha256 ends the run red, mirrors left or
    not: an outage says nothing about the bytes, other content under a declared url does, and it is the one signal
    that a version moved without its sha256 (si#493) or that an asset was replaced. REJECTED: going on with a warning,
    because the run would be green over that finding. Reopened by a host that answers a pruned file with a 200 page.
  - EVERY SOURCE FOLLOWS THE VERSION. With `version_from:` each mirror writes `{version}` as `url` does. One that did
    not would deliver the old archive, matching the old sha256, for a moved version whose `url` is still a 404: the
    si#493 defect through another door.
  - THE RECORD NAMES THE SOURCE THAT DELIVERED, and a file counts as there when its record names ANY declared source,
    so a mirror's file is a hit next time. The host cell's cache key hashes the mirrors too, for the reason it hashes
    the url: a key that hits must name an entry `_restore` takes.
  - A MIRROR STEPPING IN IS A WARNING, on the run that downloads. A later hit asks nobody, so it only names the source.

THE PRODUCT'S OWN RELEASE MAY BE A MIRROR, AND ONLY `build:fetch` MAY READ IT (si#1299, Marco 2026-12-23). A mirror
that is a release asset of the product's own repository is read with the run's token; no other source gets it, `url`
included.
  - THE MANIFEST WRITES THE BROWSER URL, THE BODY ASKS THE API. Measured 2026-12-23 on netctl's private release
    `vyos-2026.12.22-0014`: the browser url answers 404 with a valid token too, and the asset's API url answers 302 to
    object storage. The token goes to the API unredirected (`fetch.download(headers=...)`), never to the storage.
  - "OWN" IS `GITHUB_REPOSITORY`, else origin's: `adapters.github.where`, which every release question asks. Where the
    two disagree the variable wins, because the run's token is that repository's. On github.com only.
  - THE `toolchains:` READERS GET NONE (`without_token`): they run the product's build in the same step, and a
    credential of the host's is not theirs either (si#1309). A file `build:fetch` left in place or in the cache is a hit
    for them.
  - NO TOKEN IS NOT "GONE". Such a mirror is then asked without one, which serves a public repository, and a 404 is
    reported with why no token was sent, because GitHub answers 404 for a private asset that is there. So is a 404 for a
    github.com url that is not quite an asset's (`www.`, a query, `latest`), with the form that is.
The step's token is derived by the loader for an entry with such a mirror (`artifactsection.mirrored_on_github`), not
declared in the catalogue. REJECTED: `token: github` on the command, which would hand it to every fetch of a public file.

THE RELEASE OF ANOTHER REPOSITORY IS READ WITH A SECRET THE ENTRY NAMES (si#1057, asked for by netctl and firn).
`token_from: TOOLS_TOKEN` is the name of an environment variable, never the token, and it is for `url:` alone.
  - IT GOES THE WAY A COMMAND'S `env: pass:` NAME GOES: the loader adds it to the command that fetches the entry
    (`load._reads_its_secret`) and to no other, so the derived step gets it from the secret of the same name, the release
    job checks it before the cut, and the launcher carries it. By hand it is in the environment.
  - THE TOKEN GOES TO api.github.com, WHATEVER `GITHUB_API_URL` SAYS, for the repository `url:` names, and to that API's
    asset url unredirected. No mirror gets it, one in the same repository included: a mirror keeps the rule above.
  - THE READERS ABOVE THAT GET NO TOKEN GET NONE HERE EITHER (`without_token`).
  - NOT SET IS NOT "GONE": the url is then asked without a token, which serves a public repository, and a 404 names the
    variable and what the token must be allowed to read. With a token, the repository is asked first, so "the token
    does not see it" and "no such release" or "no such asset" are two answers. Between "it does not exist" and "it
    may not be seen" GitHub does not tell, and the message says both.
NOT MEASURED: a private asset of another repository on github.com. The tests read one from a local HTTP stand-in.
REJECTED (Marco, 2026-12-25): a `SHA256SUMS` file beside the asset as the source of the checksum. The sha256 stays pinned in
the manifest, where a change to it is reviewed. Reopens when a product has to pin so many files of one release that one
pinned checksum of the list itself would be the smaller manifest.
"""
from __future__ import annotations

import os
import shutil
import stat
import time
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

from simplon.adapters import checksum, githubpackages
from simplon.adapters import fetch as transfer
from simplon.manifest import artifactsection, context
from simplon.model import artifactschema
from simplon.manifest.layout import validate_relative_dir
from simplon.kernel import log, secrets
from simplon.tasks import gitops

#: The manifest section this command reads.
SECTION = "artifacts"

#: The kind this command reads; its keys, their shapes and what `build:fetch` needs are the generated schema's.
ENTRY = artifactschema.FileEntry

#: What `url` writes where the version read through `version_from` goes.
VERSION = "{version}"

#: The two keys `version_from:` takes.
VERSION_FROM_KEYS = ("file", "key")

#: The suffix the bytes carry until their checksum is known, after a random part (`fetch.unique_file`).
STAGING = ".unverified"

#: The suffix of the record beside a fetched file and beside a cache entry: the url its bytes were
#: verified against (si#493).
SOURCE = ".url"

#: The variable naming the download cache directory, and the value that turns the cache off (si#600).
CACHE_ENV = "DELIVERY_DIST_CACHE"
CACHE_OFF = "off"


@dataclass(frozen=True)
class File:
    """A declared `kind: file` entry, validated: `path` relative to the product root, `sha256` lower case."""

    path: str
    url: str
    sha256: str
    version_file: str = ""
    version_key: str = ""
    #: si#1299: the urls asked, in order, when `url` does not deliver.
    mirrors: tuple[str, ...] = ()
    #: si#1057: the name of the secret `url` is read with, "" for none.
    token_from: str = ""
    #: si#1371: whether the file is left executable for everybody who may read it.
    executable: bool = False

    def sources(self, version: str = "") -> tuple[str, ...]:
        """Every url the file is fetched from, in the order they are asked, with `version` where they write it."""
        return tuple(each.replace(VERSION, version) if version else each for each in (self.url, *self.mirrors))


def _refuse_malformed(url: str, where: str) -> None:
    """A url nothing can be asked at, refused here, where the entry is known: `urlsplit` names neither."""
    try:
        parts = urlsplit(url)
        _ = parts.port      # read for its refusal: a port that is no number is found out here and not before
        fault = "it has no host" if parts.scheme.lower() in transfer.ALLOWED_SCHEMES and not parts.hostname else ""
    except ValueError as raised:
        fault = str(raised)
    if fault:
        raise ValueError(f"{where}: {url!r} is a malformed url ({fault}) - write it as the browser shows it")


def _mirrors(section: Mapping[str, object], name: str, url: str, where: str) -> tuple[str, ...]:
    """The entry's `mirrors:` (si#1299), read as WRITTEN: the schema has ruled on the shape and drops a repeated item,
    and a repeated source is what is judged here."""
    body = section[name]
    written = body.get("mirrors") if isinstance(body, Mapping) else None
    if written is None:
        return ()
    mirrors = tuple(str(each).strip() for each in written)
    for each in mirrors:
        _refuse_malformed(each, where)
    if not mirrors:
        raise ValueError(f"{where}: `mirrors:` is an empty list, so nothing stands in for the url - name a second "
                         f"source, or delete the key")
    repeated = sorted({each for each in mirrors if mirrors.count(each) > 1})
    if repeated:
        raise ValueError(f"{where}: `mirrors:` names {', '.join(repeated)} more than once - write each mirror once")
    if url in mirrors:
        raise ValueError(f"{where}: `mirrors:` names the entry's own `url:` again ({url}), which would be a retry, and "
                         f"the last source is already asked again (si#1444) - name another source, or delete it")
    # `fetch.download` refuses it anyway, but only on the day `url` is gone, which is when the mirror is needed.
    cleartext = [each for each in mirrors if urlsplit(each).scheme.lower() not in transfer.ALLOWED_SCHEMES]
    if cleartext:
        raise ValueError(f"{where}: `mirrors:` names {', '.join(cleartext)}, and only "
                         f"{'/'.join(sorted(transfer.ALLOWED_SCHEMES))} is fetched, so it could never stand in - "
                         f"give its https url")
    return mirrors


def declared(section: Mapping[str, object], name: str, source: str) -> File:
    """The file `name` declares, validated LOUDLY - everything that can be judged without the product tree."""
    if name not in section:
        raise ValueError(f"{source}: no artifact '{name}' in the `{SECTION}:` section; declared are: "
                         f"{', '.join(sorted(str(k) for k in section)) or '(none)'}")
    entry = artifactsection.entry(section, name, ENTRY, source, "build:fetch")
    where = f"{source}: '{SECTION}.{name}'"
    # `or ""` is for the type checker: `build:fetch` NEEDS all three, and `entry` refused the entry otherwise.
    path = validate_relative_dir(entry.path or "", f"{where}: 'path'",
                                 "give the file's path under the product root, e.g. 'build/dist/gradle.zip'",
                                 inside="the product root")
    sha256 = (entry.sha256 or "").strip().lower()
    if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
        raise ValueError(f"{where}: 'sha256' is {entry.sha256!r}, not 64 hexadecimal characters - give the "
                         f"checksum the publisher states for this exact file")
    url = (entry.url or "").strip()
    _refuse_malformed(url, where)
    mirrors = _mirrors(section, name, url, where)
    token_from = artifactsection.token_from(entry.token_from, entry.url, where)
    version_from = entry.version_from
    if version_from is None:
        versioned = [each for each in (url, *mirrors) if VERSION in each]
        if versioned:
            raise ValueError(f"{where}: the url {versioned[0]} writes {VERSION} and the entry declares no "
                             f"`version_from:` - name the TOML file and key the version is read from, or write the "
                             f"version into the url")
        return File(path, url, sha256, mirrors=mirrors, token_from=token_from, executable=bool(entry.executable))
    unknown = sorted(set(version_from) - set(VERSION_FROM_KEYS))
    missing = [key for key in VERSION_FROM_KEYS if not str(version_from.get(key, "")).strip()]
    if unknown or missing:
        raise ValueError(f"{where}: `version_from:` takes exactly {{ file: <TOML file>, key: <dotted key> }}"
                         + (f"; it declares {', '.join(unknown)}" if unknown else "")
                         + (f"; it lacks {', '.join(missing)}" if missing else ""))
    if VERSION not in url:
        raise ValueError(f"{where}: `version_from:` reads a version and the url does not write {VERSION}, so "
                         f"the version would reach nothing - put {VERSION} where the url names it")
    unversioned = [each for each in mirrors if VERSION not in each]
    if unversioned:
        raise ValueError(f"{where}: `version_from:` reads a version and the mirror {unversioned[0]} does not write "
                         f"{VERSION}, so it would deliver the old file for a moved version - put {VERSION} where "
                         f"the mirror names it")
    version_file = validate_relative_dir(version_from["file"], f"{where}: 'version_from.file'",
                                         "give the TOML file's path under the product root",
                                         inside="the product root")
    return File(path, url, sha256, version_file, version_from["key"].strip(), mirrors, token_from, bool(entry.executable))


def _from_document(document: Mapping[str, object], name: str, source: str) -> File:
    """`declared` on the document's `artifacts:` section - handed the DOCUMENT, so the refusal census walks
    into `declared` (si#928)."""
    section = document.get(SECTION)
    return declared(section if isinstance(section, Mapping) else {}, name, source)


def put_in_place(document: Mapping[str, object], name: str, file: Path, root: Path, source: str) -> None:
    """Take the local `file` for the one `name` declares (si#1461), so that `build:fetch` finds it under its path with the record of
    its url and asks nobody. ValueError when its sha256 is not the declared one: the product would fetch another file."""
    spec = _from_document(document, name, source)
    version = version_of(spec, root, f"{source}: '{SECTION}.{name}'") if spec.version_file else ""
    dest = root / spec.path
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(file, dest)
    found = checksum.sha256_of(dest)
    if found != spec.sha256:
        raise ValueError(f"{file} has the sha256 {found}, and '{SECTION}.{name}' declares {spec.sha256}")
    _record(dest, spec.sources(version)[0])


def version_of(spec: File, root: Path, where: str) -> str:
    """The version `version_from` names, read out of the product tree."""
    toml = root / spec.version_file
    try:
        document: object = tomllib.loads(toml.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"{where}: `version_from.file` is {spec.version_file}, and no file under the product "
                         f"root answers to it") from None
    except tomllib.TOMLDecodeError as fault:
        raise ValueError(f"{where}: {spec.version_file} is not TOML ({fault})") from None
    for part in spec.version_key.split("."):
        if not isinstance(document, Mapping) or part not in document:
            raise ValueError(f"{where}: {spec.version_file} has no key '{spec.version_key}'")
        document = document[part]
    if not isinstance(document, str) or not document.strip():
        raise ValueError(f"{where}: '{spec.version_key}' in {spec.version_file} is {document!r}, not a version "
                         f"written as text")
    return document.strip()


def cache_dir(environ: Mapping[str, str] | None = None) -> Path | None:
    """The download cache directory the environment names, or None when it says `off` (si#600).

    The chain is the launcher's too (`launch.sh.j2` resolves the host side with the same four names), so
    the two cannot pick different directories for one caller.
    """
    env = os.environ if environ is None else environ
    named = env.get(CACHE_ENV, "").strip()
    if named == CACHE_OFF:
        return None
    if named:
        return Path(named)
    runner = env.get("RUNNER_TOOL_CACHE", "").strip()
    if runner:
        return Path(runner) / "simplon" / "dist"
    base = env.get("XDG_CACHE_HOME", "").strip() or str(Path(env.get("HOME", "").strip() or Path.home()) / ".cache")
    return Path(base) / "simplon" / "dist"


def _source(path: Path) -> Path:
    """Where the url `path`'s bytes were verified against is recorded (si#493)."""
    return path.with_name(path.name + SOURCE)


def _fetched_from(path: Path) -> str:
    """The url recorded beside `path`, or "" when there is no readable record - which matches no url."""
    try:
        return _source(path).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


def _other(recorded: str) -> str:
    """A record that names none of the declared urls, for a message. Never its text: the file may come out of a cache."""
    return "another url" if recorded else "no recorded url"


def _either(sources: tuple[str, ...]) -> str:
    return " or ".join(sources)


def _record(path: Path, url: str) -> None:
    _source(path).write_text(f"{url}\n", encoding="utf-8")


def _restore(cached: Path, spec: File, dest: Path, sources: tuple[str, ...]) -> tuple[bool, str]:
    """Put the cached copy under `path` if it is the declared file: (True, ""), or (False, what the cache held), with
    a warning where that is a fault. A cache entry recorded for a url that is none of `sources`, or for none, is a miss
    and no fault (si#493). si#1265: the second half is what a failed download says the cache held, so "empty" is never
    said of a cache whose entry was refused."""
    if not cached.is_file():
        return False, f"the download cache held nothing at {cached}"
    recorded = _fetched_from(cached)
    if recorded not in sources:
        log.info(f"the download cache holds {cached} for {_other(recorded)}, "
                 f"not {_either(sources)}; the url is fetched so the checksum rules on what it serves now")
        return False, f"the download cache held {cached} for {_other(recorded)}, not this url"
    copy: Path | None = None
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        # The mode a plain `open()` gives, as `transfer.download` gives a fetched file (si#497): BuildKit's
        # layer cache key includes the file mode (firn, si#600), so a restore and a download must not
        # differ, and neither may be 0600 - another uid sharing the checkout builds the image from it.
        handle, copy = transfer.unique_file(dest.parent, f"{dest.name}.", ".cached")
        os.close(handle)
        shutil.copyfile(cached, copy)
        # Verified on the COPY, not on the cache: the bytes that are renamed into place are the bytes
        # that were checked, whatever happens to the cache entry in between.
        found = checksum.sha256_of(copy)
        if found != spec.sha256:
            copy.unlink(missing_ok=True)
            log.warn(f"the download cache holds {cached} with sha256 {found}, not the declared "
                     f"{spec.sha256}; it is removed and the file is fetched instead")
            cached.unlink(missing_ok=True)
            return False, f"the download cache held {cached} with sha256 {found}, not the declared one; it was removed"
        os.replace(copy, dest)
        _record(dest, recorded)
    except OSError as fault:
        if copy is not None:
            copy.unlink(missing_ok=True)
        log.warn(f"the download cache entry {cached} could not be read ({fault}); the file is fetched instead")
        return False, f"the download cache entry {cached} could not be read ({type(fault).__name__}: {fault})"
    log.ok(f"{spec.path} restored from the download cache {cached}, fetched there from {recorded}; sha256 verified, "
           f"nothing downloaded")
    return True, ""


def _store(dest: Path, cached: Path, url: str) -> str:
    """Copy the verified file into the cache; the reason it could not be, or "" when it was."""
    partial: Path | None = None
    try:
        cached.parent.mkdir(parents=True, exist_ok=True)
        # The umask's mode, as the restore and the download give (si#669): `mkstemp` would make the entry
        # 0600 whatever the umask, and another uid sharing the cache could not read it back.
        handle, partial = transfer.unique_file(cached.parent, f"{cached.name}.", ".partial")
        os.close(handle)
        shutil.copyfile(dest, partial)
        os.replace(partial, cached)
        _record(cached, url)
    except OSError as fault:
        if partial is not None:
            partial.unlink(missing_ok=True)
        return str(fault)
    return ""


#: Asked for a release asset a token is for: (the token, ""), or ("", why there is none). It is handed the name of the
#: secret and the repository it is for (si#1057); no name asks for the run's token, for the product's own repository.
Credential = Callable[[str, str], tuple[str, str]]

GITHUB_API = "https://api.github.com"


def _may_read(repository: str) -> str:
    """What a named token must be allowed to do, said the same whether it is missing or refused."""
    return (f"which must be allowed to read the contents of {repository} (fine-grained: `Contents: read-only` on it; "
            f"classic: `repo`)")


def _credential(variable: str, repository: str) -> tuple[str, str]:
    """The token in `variable`, or, without one, the run's token, or `gh`'s by hand (`githubpackages.token`)."""
    if variable:
        token = secrets.read(variable).strip()
        actions = os.environ.get(secrets.ACTIONS_ENV) == "true"
        return token, "" if token else (
            f"{variable} is not set. `token_from:` names it for the token, {_may_read(repository)}"
            + (f". Store it as this repository's Actions secret {variable}; a pull request from a fork or by Dependabot "
               f"is handed none" if actions else ""))
    try:
        return githubpackages.token(), ""
    except githubpackages.PackageError as missing:
        return "", str(missing)


def fetch(name: str = "") -> int:
    """Leave the file `name` declares under its `path`, with its declared sha256.

    `name` is normally pinned per command with `with: { name: ... }`, the shape `build:image` uses.
    """
    return _fetch(name, _credential)


def without_token(name: str, reader: str) -> int:
    """`fetch` for `reader`, a command that runs the product's own build in the same step: no token is read for it, not
    even one the host has (si#1309)."""
    why = (f"`{reader}` runs the product's build in the same step, so it reads no token. Run `build:fetch` for "
           f"'{name}' before it in the same job, or have the download cache hold the file")
    return _fetch(name, lambda variable, repository: ("", why))


def _fetch(name: str, credential: Credential) -> int:
    if not name:
        raise ValueError(f"which file? pin one with `with: {{ name: ... }}` from the `{SECTION}:` section, or "
                         f"pass --name")
    ctx = context.current()
    source = ctx.manifest_path.name
    spec = _from_document(ctx.manifest_data(), name, source)
    rc = _delivered(name, spec, f"{source}: '{SECTION}.{name}'", ctx.root, credential)
    return rc or _made_executable(name, ctx.root / spec.path) if spec.executable else rc


def _made_executable(name: str, dest: Path) -> int:
    """Let everybody who may read `dest` run it (si#1371): after a download, a cache hit and a file already in place alike.
    The cache entry keeps the plain mode. On Windows the suffix decides what runs, and `chmod` changes nothing there."""
    mode = stat.S_IMODE(dest.stat().st_mode)
    wanted = mode | (mode & 0o444) >> 2
    if os.name == "nt" or mode == wanted:
        return 0
    try:
        dest.chmod(wanted)
    except OSError as fault:
        log.error(f"{name}: {dest} is there, and this user may not make it executable ({fault}) - delete it and run this "
                  f"again")
        return 1
    log.info(f"{dest.name} is made executable (`executable: true`)")
    return 0


def _delivered(name: str, spec: File, where: str, root: Path, credential: Credential) -> int:
    """The file under its path with its sha256: already there, out of the cache, or downloaded."""
    version = version_of(spec, root, where) if spec.version_file else ""
    sources = spec.sources(version)
    dest = root / spec.path
    if dest.is_file():
        recorded = _fetched_from(dest)
        if checksum.sha256_of(dest) != spec.sha256:
            log.info(f"{spec.path} is there with another sha256 - an older download, or another file; it is "
                     f"replaced")
        elif recorded in sources:
            log.ok(f"{spec.path} is already there with the declared sha256 from {recorded}; nothing to fetch")
            return 0
        else:
            log.info(f"{spec.path} has the declared sha256 and was verified against "
                     f"{_other(recorded)}, not {_either(sources)}; the url is fetched so the checksum "
                     f"rules on what it serves now")
    cache = cache_dir()
    cached = cache / spec.sha256 / dest.name if cache is not None else None
    held = f"the download cache is off ({CACHE_ENV}={CACHE_OFF})"
    if cached is not None:
        restored, held = _restore(cached, spec, dest, sources)
        if restored:
            return 0
    # si#670: a name of its own, so two runs fetching the same file never hash or rename each other's bytes.
    dest.parent.mkdir(parents=True, exist_ok=True)
    handle, staged = transfer.unique_file(dest.parent, f"{dest.name}.", STAGING)
    os.close(handle)
    try:
        return _verified(name, spec, sources, version, dest, staged, cached, held, credential)
    finally:
        staged.unlink(missing_ok=True)


def _not_ours(asset: artifactsection.ReleaseAsset) -> str:
    """Why `asset` is not in the product's own repository, "" when it is."""
    from simplon.adapters import github  # lazy: it imports the GitHub client, which only such a mirror needs
    try:
        own, api = github.where(gitops.origin_url())
    except github.Unanswered as unknown:
        return f"whether {asset.repository} is this product's repository is unknown ({unknown})"
    if api != GITHUB_API:
        return f"this run's GitHub is {api}, not github.com's"
    if own.lower() != asset.repository.lower():
        return f"this product's repository is {own}, not {asset.repository}"
    return ""


def _with_its_token(url: str, staged: Path, label: str, credential: Credential, variable: str = "",
                    *, repeat: bool = True) -> None:
    """Download `url`: the entry's own with the token in `variable` (si#1057), or a mirror, with the run's token where it
    is a release asset of the product's own repository. `DownloadError` and nothing else, as `fetch.download`."""
    asset = artifactsection.release_asset(url)
    token, why = "", ""
    if asset is not None:
        why = "" if variable else _not_ours(asset)
        if not why:
            token, why = credential(variable, asset.repository)
        if token:
            _asset_with(token, asset, url, staged, label, f"\n  asked with the token in {variable}, "
                        f"{_may_read(asset.repository)}" if variable else "", repeat=repeat)
            return
    elif _on_github(url):
        why = (f"only a release asset is read with one, and its url is {artifactsection.RELEASE_ASSET_FORM}, with that "
               f"host, no query and no `latest`")
    try:
        transfer.download(url, staged, label=label, repeat=repeat)
    except transfer.DownloadError as failure:
        # Only a 404 is what GitHub answers for something private that is there; a stall or a 503 says its own.
        cause = failure.__cause__
        if not why or not isinstance(cause, HTTPError) or cause.code != 404:
            raise
        raise transfer.DownloadError(f"{failure}\n  asked without a token, and GitHub answers 404 for what is there in "
                                     f"a private repository too: {why}") from failure


def _on_github(url: str) -> bool:
    """Whether `url` is on github.com or a host below it (`www.`, `api.`), as a near miss of an asset's url is."""
    host = (urlsplit(url).hostname or "").rstrip(".")
    return host == "github.com" or host.endswith(".github.com")


def _asset_with(token: str, asset: artifactsection.ReleaseAsset, url: str, staged: Path, label: str,
                asked: str = "", *, repeat: bool = True) -> None:
    """Download `asset`, which `url` names, through its API url, reading only. `asked` ends each answer of the API's."""
    from simplon.adapters import github  # lazy, as in `_not_ours`
    try:
        release = github.published(github.other(asset.repository, token, GITHUB_API), asset.tag)
        held = github.assets(release) if release is not None else []
    except github.Unanswered as unanswered:
        raise transfer.DownloadError(f"could not download {url}: {unanswered}{asked}") from unanswered
    if release is None:
        raise transfer.DownloadError(f"could not download {url}: the token sees {asset.repository}, and it has no "
                                     f"published release {asset.tag}{asked}")
    found = next((each for each in held if each.name == asset.name), None)
    if found is None:
        carried = ", ".join(sorted(each.name for each in held)) or "nothing"
        raise transfer.DownloadError(f"could not download {url}: release {asset.tag} of {asset.repository} carries no "
                                     f"{asset.name} (it carries {carried}){asked}")
    # The token is for this repository on this API: one that was renamed or moved is written anew, not followed.
    if not found.url.lower().startswith(f"{GITHUB_API}/repos/{asset.repository}/".lower()):
        raise transfer.DownloadError(f"could not download {url}: GitHub names {found.url} for it, which is not "
                                     f"{asset.repository} on its API, so no token is sent there")
    try:
        transfer.download(found.url, staged, label=label, repeat=repeat,
                          headers={"Accept": "application/octet-stream", "Authorization": f"token {token}"})
    except transfer.LocalFault:
        raise
    except transfer.DownloadError as failure:
        raise transfer.DownloadError(f"could not download {url}: {failure}") from failure


def _verified(name: str, spec: File, sources: tuple[str, ...], version: str, dest: Path, staged: Path,
              cached: Path | None, held: str, credential: Credential) -> int:
    """Download into `staged` from the first of `sources` that delivers, and move it to `dest` only when its sha256 is
    the declared one. `held` is what the download cache held instead (`_restore`), said when no source delivers."""
    failures: list[str] = []
    for at, url in enumerate(sources):
        started = time.monotonic()
        last = at + 1 == len(sources)
        try:
            if at == 0 and not spec.token_from:
                transfer.download(url, staged, label=dest.name, repeat=last)
            else:
                _with_its_token(url, staged, dest.name, credential, "" if at else spec.token_from, repeat=last)
            break
        except (transfer.LocalFault, OSError) as fault:
            # A plain OSError is this machine's too: `download` creates its file before it asks anybody.
            log.error(f"{name}: {fault}\n  this machine could not write the file, which is no fault of {url}, so no "
                      f"other source is asked and nothing was stored")
            return 1
        except transfer.DownloadError as failure:
            # si#1265: the time and what the cache held as well as the url, so a stall reads as one.
            failures.append(f"{failure}\n  given up after {time.monotonic() - started:.1f} s")
            if not last:
                log.warn(f"{name}: {failures[-1]}; asking the next declared source, {sources[at + 1]}")
    else:
        none = f"none of the {len(sources)} declared sources delivered it\n  " if len(sources) > 1 else ""
        log.error(f"{name}: {none}" + "\n  ".join(failures) + f"; {held}")
        return 1
    found = checksum.sha256_of(staged)
    if found != spec.sha256:
        unasked = sources[len(failures) + 1:]
        log.error(f"{name}: {url} sent a file with sha256 {found}, and `{SECTION}.{name}.sha256` declares "
                  f"{spec.sha256}. Nothing was stored."
                  + (f"\n  the url's version {version} is read from '{spec.version_key}' in "
                     f"{spec.version_file}: a new version needs the sha256 of its own file" if version else "")
                  + (f"\n  not asked: {', '.join(unasked)} - a mirror stands in for a source that does not deliver, "
                     f"not for one that sends another file" if unasked else ""))
        return 1
    os.replace(staged, dest)
    _record(dest, url)
    if failures:
        log.warn(f"{name}: the mirror {url} stepped in, because {' and '.join(sources[:len(failures)])} did "
                 f"not deliver (above); check whether `{SECTION}.{name}.url` still exists")
    fetched = f"fetched {spec.path} from {url}; sha256 verified"
    if cached is None:
        log.ok(f"{fetched}; the download cache is off ({CACHE_ENV}={CACHE_OFF})")
        return 0
    reason = _store(dest, cached, url)
    if reason:
        log.warn(f"{fetched}; cache not written: {reason}")
    else:
        log.ok(f"{fetched}; stored in the download cache {cached}")
    return 0
