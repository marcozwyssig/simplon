"""`build:nuget-pack`, `test:nuget`, `release:nuget`, `build:nuget-config`, `build:nuget-restore` - hand a .NET library over, and take one (si#127, si#344 C.3).

WHY ALL THREE ARE THE KERNEL'S, AND WHY THEY ARE ONE MODULE. si#102 landed a uniform build that
compiles a .NET solution in a container and runs the assembly; what it could not do was hand the result
to anybody. Publishing is `dotnet pack` and one upload, consuming is a source declaration and a
credential, and neither is a product's own business: they are the same eight lines wherever a product
publishes, and the one place a token can be got wrong. What stays the product's is DATA - which registry,
which project, which tag - and all of it arrives through the manifest's `artifacts:` section, the
neighbour `release:artifact` already reads (design section 2: the cluster adds no top-level section).

PUBLISHING ALONE IS HALF A FEATURE, which is si#127's own decision and the reason `build:nuget-config`
and `build:nuget-restore` are here rather than in a ticket after this one. A package nobody can resolve
has not been handed over.

PACKING AND PUSHING ARE TWO COMMANDS SINCE si#344 C.3, and the reason is the release rule rather than
tidiness: a release consumes the results of the tests on what it publishes, and a package that first
existed inside its own push could not be tested by anybody. `pack` writes `*.<version>.nupkg` into the
entry's `path:`; `push` pushes exactly that file. A pack that exits 0 and wrote no package for its version
is a failed step - "nothing to do" passing for "packed" is the defect this repository hunts.

WHERE THE TOKEN GOES, AND THE THREE MEASUREMENTS THAT DECIDE IT. Driven on 2026-09-09 against a real
authenticated NuGet v3 feed (BaGet behind an nginx basic-auth proxy - the shape GitHub Packages
authenticates in: an Authorization header), in the .NET 9 SDK image:

  - `dotnet nuget push --source <url> --api-key <key>` against an authenticated feed answers
    `Unable to load the service index ... 401 (Unauthorized)`. **An api key is not a credential.**
  - A `packageSourceCredentials` entry whose `ClearTextPassword` is the literal text `%VARNAME%` is
    EXPANDED from the environment, on Linux, and authenticated both a push and a restore. **This is the
    fact the whole design rests on:** the generated `nuget.config` holds a variable NAME, so it is a file
    a repository can carry, and si#127's one security requirement ("it must not land in a generated
    nuget.config that someone commits") is met by construction rather than by a warning in a doc.
  - The `<apikeys>` section cannot hold a key on Linux at all: `error: Encryption is not supported on
    non-Windows platforms.` So an api key cannot be moved out of argv by putting it in the config, and a
    design that tried would have failed on every host this kernel runs on. Named here so the next reader
    does not spend the measurement again.
  - `dotnet nuget push --source <named source>` with NO `--api-key` pushed successfully to that feed when the
    source carried credentials. The feed read the whole package before it answered 401, which is why this
    looked like proof for any feed and was none (HOW A PACKAGE IS SENT, below).

The token reaches the container of a pack, a test and a restore through `docker run --env-file`, a 0600 file in a temp directory removed
in a `finally` - not `-e GITHUB_TOKEN=<value>`, because that IS argv, readable in `docker inspect` and in
the host's /proc. `githubpackages` states the same rule for `oras login` and `docker login`, where the
answer is stdin; here the answer is a file, because docker offers no stdin for an environment.

HOW A PACKAGE IS SENT (si#1340): BY THE KERNEL, IN ONE `PUT` THAT CARRIES THE CREDENTIAL. No container and no command
line. Until then `dotnet nuget push` sent it, and firn's 20 MB package got no answer from GitHub Packages for 300 s.
Measured 2026-12-23 with SDK 9.0 against a local feed that asks for authorization:

  - `dotnet`'s first `PUT` carries the whole package and no credential, although the source has one: it is sent only
    after a 401. A feed that reads the package and then answers 401 works. One that answers 401 at once without
    reading, or not at all, held the push to its time limit, with 1.6 KB as with 20 MB.
  - With `--api-key` every variant worked, but that is the token on a command line, so it is no way out.
  - This module's `PUT` is accepted by all of them, with 20 MB (`tests/test_nuget_push.py`).

The form is NuGet's own: `multipart/form-data`, whose first part is the package, to the `PackagePublish/2.0.0` address
of the service index (learn.microsoft.com/nuget/api/package-publish-resource). The credential is the user and token of
the generated `nuget.config`, as Basic: GitHub documents a push with exactly those, and its feed answers a request
without one `401`, `www-authenticate: Basic realm="GitHub Package Registry"` (measured 2026-12-23, no token sent).
The length is sent, not `Transfer-Encoding: chunked` as `dotnet` does: a GitHub engineer named chunked pushes as the
cause of failing ones (github.com/orgs/community/discussions/24915), and `curl -X PUT -u user:token -F package=@file`
is what users there report to work (github.com/NuGet/Home/issues/8580).

WHAT IS NOT PROVEN: a push to GitHub's own endpoint. That firn's hang was the missing credential is a conclusion from
its log, and that GitHub takes this `PUT` rests on the two reports above. Only a real release measures it, and the
time a new version needs to appear there (`READ_BACK_WAITS`) as well.

TWO FACTS INHERITED FROM si#102, both of which cost a measurement there:

  - `dotnet` under `docker.user_args()` needs a writable home. As an unmapped uid it dies on `/.dotnet`
    denied and as uid 0 it passes, which is why it had to be measured rather than reasoned about. It got
    one through `DOTNET_CLI_HOME` until si#325: since si#319 the kernel hands every container a home under
    the output directory, and `dotnet` reads `$HOME` first. Measured 2026-10-15, sdk:9.0: as uid 4242
    with only `HOME` set, `dotnet pack` is rc 0 and the package cache sits under that home; with neither,
    it crashes in `ConfigureDotNetForFirstTimeUse`; as root it reads `$HOME` too. So the second variable
    was a second source for one fact, and it is gone.
  - The target framework must match the SDK image. `net8.0` BUILDS in a 9.0 image and then refuses to
    run with rc 150. This module cannot check that - it is a property of the product's `.csproj` - but
    the docs page says it, because the failure names neither.

WHAT A PUSH IS HELD TO (si#1315, Marco 2026-12-23). Until then `release:nuget` pushed every package of the version
it found, with `--skip-duplicate`: measured against a local BaGet, other bytes under a version the feed already had
answered 409 and exit code 0, so a release was green and the old package stayed. Now:

  - TO THE TEST RECORD BY sha256 (`results.refused_untested`), and any other package in the folder is refused.
  - TO THE FEED BY CONTENT (`differences`), because a pack is not reproducible byte for byte: two packs of one source,
    by `dotnet pack` and by `choco pack`, differ in the random name of the `.psmdcp`, in `_rels/.rels`, which names it,
    and in the zip times. The same content is done, other content is red, a missing package is pushed.
  - A 409 IS RED, and the feed is asked again after the push (`_read_back`, si#1340): a version it does not serve with
    the tested content is not published.

Measured against nuget.pkg.github.com on 2026-12-23: a GET of `download/<id>/<version>/<id>.<version>.nupkg` with a
Bearer token answers 302 and then the file, 404 where there is none, 401 without a valid token; HEAD is 405. A 404
SAYS NOTHING ABOUT THE TOKEN: an invalid one got 404 too, for a package that is not there. So a search follows it,
`query?q=&take=1`, which answered an invalid token with 401 and a valid one with 200, no match included. UNMEASURED: what
it answers a valid token without `read:packages`. GitHub adds no signature.
nuget.org adds a `.signature.p7s`; `_github_registry` lets this command push to GitHub Packages alone, so that entry
gets no exception here and counts like any other. Reopens when a foreign feed is allowed.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import lzma
import os
import re
import shutil
import stat
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import zipfile
import zlib
from collections.abc import Iterator, Mapping, Sequence
from typing import Any, NamedTuple
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import quoteattr

from simplon.manifest import artifactsection, context, outputs
from simplon.manifest import results as results_mod
from simplon.model import artifactschema
from simplon.adapters import askagain, docker, githubpackages, hostpath, wholelimit
from simplon.kernel import limits, log, secrets
from simplon.kernel.run import stream
from simplon.tasks import buildcopy

#: The manifest section this module reads. `artifacts:` rather than a new top-level key, per design
#: section 2: a registry, a package and a scope are the same three facts whatever the ecosystem, and a
#: section is cheap to add and expensive to remove.
SECTION = "artifacts"

#: The kind this module reads, by three readers: `build:nuget-config`, `build:nuget-restore` and
#: `release:nuget` (si#344 B2). Its keys, their shapes and what each reader needs are the generated schema's.
ENTRY = artifactschema.NugetEntry

#: The file NuGet reads, at the product root. NuGet walks up from the project directory, so one file at
#: the root serves every project in the tree - which is what makes a single generated file honest.
CONFIG_NAME = "nuget.config"

#: The environment variable the generated config refers to, and the one the token is written into when a
#: container is started. `githubpackages.token()` reads the same name first, so a caller who exported one
#: sees it used rather than a second one invented beside it.
TOKEN_VAR = "GITHUB_TOKEN"

#: The default name the generated config gives GitHub's feed. A manifest may choose another with
#: `source_name:`; both halves read the same key, so the push and the restore cannot disagree.
DEFAULT_SOURCE = "github"

#: What a source name may be. It becomes an XML ELEMENT NAME in `packageSourceCredentials`, not an
#: attribute value, so escaping is not available to it: a space or a bracket produces a file NuGet
#: cannot parse, and the error a reader gets then is about XML rather than about the key they typed.
#: The pattern is XML's own NCName narrowed to ASCII, which is every name anybody would actually write.
SOURCE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")


def _declared(document: Mapping[str, Any], name: str, coordinate: str) -> artifactschema.NugetEntry:
    """The `artifacts:` entry `name` names, or a refusal listing the ones that exist.

    The wording and the shape are `simplon.tasks.artifact`'s, deliberately: a product reading two
    refusals from two publishing commands should read the same sentence twice. Handed the DOCUMENT, so the
    refusal census walks it and every front below (si#928).
    """
    if not name:
        raise ValueError(f"which artifact? pin one with `with: {{ name: ... }}` from the `{SECTION}:` "
                         f"section, or pass --name")
    ctx = context.current()
    section = (document.get(SECTION) or {})
    if name not in section:
        raise ValueError(
            f"no artifact '{name}' in {ctx.manifest_path.name}'s `{SECTION}:` section; declared are: "
            f"{', '.join(sorted(section)) or '(none)'}")
    return artifactsection.entry(section, name, ENTRY, ctx.manifest_path.name, coordinate)


def _without_a_scheme(registry: str) -> str:
    """`registry` with its trailing slashes gone, refusing a scheme by name. Pure.

    CALLED FROM THE CHECK AND FROM THE URL, and the order is the whole reason it exists as a function:
    `_github_registry` runs FIRST, and `githubpackages.registry_host` splits on `/` - so without this,
    `https://nuget.pkg.github.com/owner` was refused as "not GitHub Packages" (the host it read was
    `https:`), which is a message about the wrong thing entirely and sends the reader to the wrong key.
    """
    bare = registry.strip("/")
    if "://" in bare:
        raise ValueError(
            f"registry '{registry}' carries a scheme: write it the way every other `registry:` in a "
            f"manifest is written, without the scheme - `{bare.split('://', 1)[-1]}`. The credential "
            f"check reads this value as a host, and a scheme makes it read `{bare.split(':', 1)[0]}:` "
            f"as one")
    return bare


def index_url(registry: str) -> str:
    """`nuget.pkg.github.com/owner` -> `https://nuget.pkg.github.com/owner/index.json`. Pure.

    DERIVED rather than declared, so `registry:` is one fact read by two things: this URL, and
    `githubpackages.is_github_packages`, which decides whether the credential may go there at all. A
    second key holding the URL would be the copy that drifts, and the drift would send a token to
    whatever the copy said.

    A SCHEME IS REFUSED rather than dropped, and that is a correction: dropping it here left the two
    functions disagreeing about what a registry string is. `githubpackages.registry_host` splits on `/`
    and reads `https:` as the host, so `_github_registry` - which runs FIRST - already refused
    `https://nuget.pkg.github.com/owner` as "not GitHub Packages", a message about the wrong thing
    entirely. One spelling for `registry:` across the kernel, and a refusal that names the key.
    """
    bare = _without_a_scheme(registry)
    if "/" not in bare:
        raise ValueError(
            f"registry '{registry}' names no owner: GitHub's NuGet feed is per account, so the value has "
            f"to be `{bare}/<owner>`. Without the owner the index URL is a 404 that says nothing about "
            f"the manifest")
    return f"https://{bare}/index.json"


def owner(registry: str) -> str:
    """The account a feed belongs to: `owner` out of `nuget.pkg.github.com/owner`. Pure.

    Called only after `index_url` has ruled on the same string, which is what makes the index safe.
    """
    return registry.strip("/").split("/", 1)[1]


def config_text(source_name: str, url: str, user: str) -> str:
    """The whole `nuget.config`, as text. Pure, and it renders a VARIABLE NAME rather than a secret.

    `<clear />` first, and it is the line with the most consequence in the file: without it, a source
    configured machine-wide joins the restore and two machines resolve the same reference differently.
    A generated file exists to close exactly that, so it starts by discarding what it did not write.

    nuget.org is then named explicitly, because clearing it is not the intent - a product's own
    dependencies still come from there, and leaving them to an inherited config would be the same
    defect one level down.
    """
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!-- Written by `build:nuget-config`. Edits are overwritten; change the manifest's\n"
        f"     `{SECTION}:` section instead. It holds NO credential: {TOKEN_VAR} is read from the\n"
        "     environment when NuGet reads this file, so this is a file a repository may carry. -->\n"
        "<configuration>\n"
        "  <packageSources>\n"
        "    <clear />\n"
        '    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />\n'
        f"    <add key={quoteattr(source_name)} value={quoteattr(url)} />\n"
        "  </packageSources>\n"
        "  <packageSourceCredentials>\n"
        f"    <{source_name}>\n"
        f"      <add key=\"Username\" value={quoteattr(user)} />\n"
        f'      <add key="ClearTextPassword" value="%{TOKEN_VAR}%" />\n'
        f"    </{source_name}>\n"
        "  </packageSourceCredentials>\n"
        "</configuration>\n")


def _source_name(spec: artifactschema.NugetEntry, name: str) -> str:
    """The name the config gives the feed, refused unless it can be an XML element.

    Read here rather than in three command bodies, because a name the publish accepted and the config
    rejected would be a transport whose two ends do not meet - `--source github` against a file that
    never declared one.
    """
    chosen = spec.source_name or DEFAULT_SOURCE
    if not SOURCE_NAME.fullmatch(chosen):
        raise ValueError(
            f"artifact '{name}' declares `source_name: {chosen!r}`, which cannot be an XML element "
            f"name. It becomes one in the generated {CONFIG_NAME}, so it has to start with a letter or "
            f"an underscore and carry only letters, digits, `_`, `-` and `.`")
    return chosen


def _github_registry(spec: artifactschema.NugetEntry, name: str) -> str:
    """The registry, refused unless it is GitHub's own.

    The generated block writes `%GITHUB_TOKEN%`, so a config for somebody else's host would instruct
    every build in the tree to send a GitHub PAT there - the exact failure `is_github_packages` exists
    to prevent, one level removed from the login it usually guards. A product publishing elsewhere writes
    its own config; the kernel does not generate one it cannot vouch for.
    """
    registry = spec.registry or ""  # every nuget reader NEEDS it
    _without_a_scheme(registry)
    if not githubpackages.is_github_packages(registry):
        raise ValueError(
            f"artifact '{name}' names registry '{registry}', which is not GitHub Packages "
            f"({', '.join(sorted(githubpackages.GITHUB_PACKAGE_HOSTS))}). This command writes a credential "
            f"block referring to %{TOKEN_VAR}%, and pointing that at another host would tell every build "
            f"in the tree to send a GitHub token there")
    return registry


def _to_configure(document: Mapping[str, Any], name: str) -> tuple[str, str, str]:
    """`build:nuget-config`'s manifest half, decided with nothing running (si#928): the registry, the
    source name and the index URL."""
    spec = _declared(document, name, "build:nuget-config")
    registry = _github_registry(spec, name)
    source_name = _source_name(spec, name)
    return registry, source_name, index_url(registry)


def config(name: str = "") -> int:
    """Write the product's `nuget.config` from the artefact `name` declares.

    The file is COMMITTED, which is the whole point of the variable reference: the source a build resolves
    against is reviewable in the repository, and the credential is not in it.
    """
    registry, source_name, url = _to_configure(context.current().manifest_data(), name)

    root = context.current().root
    target = root / CONFIG_NAME
    target.write_text(config_text(source_name, url, owner(registry)), encoding="utf-8")
    log.ok(f"wrote {CONFIG_NAME} naming '{source_name}' -> {url} "
           f"(the credential is %{TOKEN_VAR}%, read from the environment, never from this file)")
    return 0


# --- publishing ---------------------------------------------------------------------------------------

#: The container's view of the product tree. `/work`, the same mount point `toolchain:run` uses, so a
#: path printed by one command means the same thing in the other.
WORKDIR = "/work"

#: What every dotnet line sets besides its home: no telemetry and no first-run banner in a build log.
DOTNET_ENV = {"DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"}


@contextmanager
def _env_file(token: str) -> Iterator[Path]:
    """A 0600 file holding `GITHUB_TOKEN=<token>`, gone by the time this returns.

    WHY A FILE AND NOT `-e NAME=VALUE`. `docker run -e GITHUB_TOKEN=ghp_...` puts the credential in the
    docker CLI's own argv, which `ps` shows to every user on the machine and `docker inspect` keeps in
    the container's config for as long as it exists. `githubpackages` states the rule for `oras login`
    and `docker login`, where the answer is stdin; docker offers no stdin for an environment, so the
    answer here is a file that only its owner can read and that does not outlive the call.

    `delete=False` plus a `finally`, rather than an open handle: docker has to open the path itself, and
    on a crashed run the deletion still has to happen - which is the case the `finally` is for.
    """
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".env", delete=False)
    path = Path(handle.name)
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        handle.write(f"{TOKEN_VAR}={token}\n")
        handle.close()
        yield path
    finally:
        handle.close()
        path.unlink(missing_ok=True)


def docker_argv(image: str, root: Path, env_file: Path | None, argv: list[str],
                lifecycle: Sequence[str] = (), env: Mapping[str, str] | None = None) -> list[str]:
    """The container line for one invocation - dotnet's here, gradle's in `tasks/maven`.
    PURE: it assembles, it runs nothing. `env_file` is the credential file, or None for a line that gets no
    credential: gradle's, whose container runs the product's build code (si#1309).

    Pure for the reason `toolchain.docker_argv` is pure: the decisions here - whose uid, which mount,
    where dotnet may write, how the credential arrives - are exactly what a test should be able to read
    without a docker daemon in the room.

    NOT `toolchain.docker_argv`, and that is a decision rather than a missed reuse. That function takes a
    `Toolchain` built out of a manifest `with:` block, whose environment is "the environment the manifest
    names, and nothing else - no implicit inheritance from the caller"; a secret is precisely what a
    manifest may not name, so it has no `--env-file`. Widening it would put a credential into the one
    shape si#105 wrote to keep declarations reviewable.

    ONE LINE FOR BOTH ECOSYSTEMS (si#670). `release:maven` used to carry a copy of this function that
    differed only in its `-e` flags; the uid, the mount, the workdir and the credential file are the
    decisions that must not drift between them, so the line is one and each caller hands in what its
    tool needs in `env`.

    `lifecycle` is `docker.lifecycle()`'s flags (si#412), handed in by the caller because the name in
    them is fresh per call - choosing it here would make the line impure. `env` is handed in for the same
    reason: dotnet's carries si#319's home in container coordinates (`outputs.home_in_container`).
    """
    return ["docker", "run", "--rm", *lifecycle,
            *docker.user_args(),
            "-v", f"{hostpath.translate(root)}:{WORKDIR}", "-w", WORKDIR,
            *(("--env-file", str(env_file)) if env_file is not None else ()),
            *(flag for name, value in (env or {}).items() for flag in ("-e", f"{name}={value}")),
            image, *argv]


def _contained(image: str, root: Path, env_file: Path, argv: list[str]) -> int:
    """Stream one dotnet line in a container that is named, labelled `simplon.run=<product>`, and
    removed if this run is interrupted (si#412) - `docker.stopped_on_interrupt` says why the client
    dying is not enough. One helper for `pack` and `restore`.
    """
    container, lifecycle = docker.lifecycle()
    with docker.stopped_on_interrupt(container):
        return stream(docker_argv(image, root, env_file, argv, lifecycle,
                                  env={"HOME": outputs.home_in_container(WORKDIR), **DOTNET_ENV}))


def pack_argv(project: str, version: str, out: str) -> list[str]:
    """`dotnet pack`, with the version the tag names, into `out` (relative to the product root). Pure.

    `-p:PackageVersion=` rather than an edit to the .csproj: the version is a property of the RELEASE,
    and a number checked into a project file is a number two people can pick at once - the argument
    `release:tag` is built on, one level down.
    """
    return ["dotnet", "pack", project, "-c", "Release", "-o", f"{WORKDIR}/{out}",
            f"-p:PackageVersion={version}"]


def packed(directory: Path, version: str) -> list[Path]:
    """The packages `dotnet pack` wrote for exactly `version` (`<id>.<version>.nupkg`), sorted. Pure."""
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.glob(f"*.{version}.nupkg") if p.is_file())


def _inside_the_output_root(root: Path, relative: str, name: str) -> Path:
    """`root/relative`, refused unless it lies strictly inside the output root - this command deletes in it."""
    target = (root / relative).resolve()
    top = outputs.root().resolve()
    if target == top or not target.is_relative_to(top):
        raise ValueError(
            f"artifact '{name}' declares `path: {relative}`, which is not inside the output root ({top}): "
            f"a pack empties its path first, so it may only be a directory the kernel owns")
    return target


def _version(spec: artifactschema.NugetEntry, name: str, tag: str) -> str:
    """The version `build:nuget-pack` packs and `release:nuget` pushes, one answer for both (si#530).

    A `--tag` IS A RELEASE TAG: `vX.Y.Z` packs and pushes `X.Y.Z`, by `vsix.release_version`, the mapping
    `build:maven-pack` and `release:maven` use since si#1216. Before si#530 the tag went through verbatim, so a
    release (`--tag "$RELEASE_VERSION"`, `vX.Y.Z`) asked dotnet for the package version `v1.2.3` and looked for
    `*.v1.2.3.nupkg`, which no pack writes. Anything else given as a tag is refused rather than passed on: a
    version pushed to a feed cannot be taken back. A `tag:` declared on the entry is the product's own constant
    and stays as written.
    """
    if tag:
        # Imported here: `tasks.vsix` imports this module's `_inside_the_output_root` at its top.
        from simplon.tasks.vsix import release_version
        return release_version(tag, f"artifact '{name}'")
    resolved = spec.tag or ""
    if not resolved:
        raise ValueError(
            f"artifact '{name}' has no tag: declare `tag:` in the `{SECTION}:` section for a constant "
            f"one, or pass --tag for a version that is only known after a build")
    return resolved


def _to_pack(document: Mapping[str, Any], name: str,
             tag: str) -> tuple[artifactschema.NugetEntry, str, str, Path]:
    """`build:nuget-pack`'s manifest half, decided with nothing running (si#928): the entry, the pinned SDK
    image, the version and the output directory, which has to lie inside the output root."""
    spec = _declared(document, name, "build:nuget-pack")
    pinned = docker.pinned_image(spec.image or "", f"artifact '{name}'",
                                 hint="a published package names the SDK it was built with")
    resolved = _version(spec, name, tag)
    return spec, pinned, resolved, _inside_the_output_root(context.current().root, spec.path or "", name)


def pack(name: str = "", tag: str = "") -> int:
    """Pack the project `name` declares into its `path:`, as the version the tag names (si#344 C.3)."""
    spec, pinned, resolved, target = _to_pack(context.current().manifest_data(), name, tag)
    project, out = spec.project or "", spec.path or ""
    root = context.current().root
    if not (root / project).is_file():
        raise ValueError(f"nothing to pack: {project} does not exist under the product root. the "
                         f"project is the product's, not this command's")

    docker.ensure_docker()
    # si#319: the tree this container writes must be the CALLER'S, not merely writable.
    fault = docker.ownership_fault([outputs.root()], root)
    if fault:
        log.error(fault)
        raise ValueError(fault)
    target.mkdir(parents=True, exist_ok=True)
    for pattern in ("*.nupkg", "*.snupkg"):      # si#1315: a push refuses a symbol package beside the one it pushes
        for old in target.glob(pattern):
            old.unlink()
    outputs.ensure_home()

    with _env_file(githubpackages.token()) as env_file:
        log.info(f"packing {project} as {resolved} into {out}")
        # si#1311: in a job that can publish, in a throwaway copy of the tree.
        with buildcopy.tree("build:nuget-pack", [out]) as tree:
            rc = _contained(pinned, tree.root(), env_file, pack_argv(project, resolved, out))
            if rc == 0:
                tree.bring_back()
    if rc != 0:
        log.error(f"dotnet pack {project} failed (rc={rc}; see output above)")
        return rc
    if not packed(target, resolved):
        log.error(f"dotnet pack {project} exited 0 and wrote no package for {resolved} under {out} - "
                  f"a pack that made nothing is not a pack")
        return 1
    log.ok(f"packed {', '.join(p.name for p in packed(target, resolved))} into {out}")
    return 0


def _to_push(document: Mapping[str, Any], name: str,
             tag: str) -> tuple[str, str, str]:
    """`release:nuget`'s manifest half, decided with nothing running (si#928): the registry, the `path:` and the
    version. No image and no source name: no container and no `nuget.config` take part in a push (si#1340)."""
    spec = _declared(document, name, PUSH_COORDINATE)
    return _github_registry(spec, name), spec.path or "", _version(spec, name, tag)


#: The coordinates of the push and of the test whose record it reads.
PUSH_COORDINATE = "release:nuget"
TEST_COORDINATE = "test:nuget"

#: The parts of a package every pack writes anew: the relation file, which names the core properties file, the content
#: types, and the core properties file itself, whose name is random and whose content is compared under a fixed one.
NOT_COMPARED = frozenset({"_rels/.rels", "[Content_Types].xml"})
CORE_PROPERTIES = "package/services/metadata/core-properties/"


def contents(data: bytes) -> dict[str, tuple[str, ...]] | None:
    """What the package `data` holds, entry name -> the sha256 of each entry of that name, without what a second pack
    of the same source writes differently (`NOT_COMPARED`, the core properties file's name, zip times and order). None
    when it is no readable zip archive. Pure."""
    found: dict[str, tuple[str, ...]] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for entry in archive.infolist():
                name = entry.filename
                if name in NOT_COMPARED:
                    continue
                if name.startswith(CORE_PROPERTIES) and name.endswith(".psmdcp"):
                    name = f"{CORE_PROPERTIES}*.psmdcp"
                found[name] = (*found.get(name, ()), hashlib.sha256(archive.read(entry)).hexdigest())
    except (zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, NotImplementedError, RuntimeError, OSError):
        return None
    return found


def differences(tested: Mapping[str, object], there: Mapping[str, object]) -> list[str]:
    """Each entry in which the package on the feed (`there`) is not the tested one; [] for the same content. Pure."""
    return [f"{name}: " + ("only in the tested package" if name not in there else
                           "only in the feed's package" if name not in tested else "other bytes")
            for name in sorted({*tested, *there}) if tested.get(name) != there.get(name)]


#: The package type `dotnet pack` writes for a project with `PackAsTool`.
TOOL_TYPE = "DotnetTool"


class Package(NamedTuple):
    """One packed file, read once: what is compared with the record and with the feed is this reading."""
    reference: str
    data: bytes
    #: `contents(data)`; empty where `problem` is set.
    entries: Mapping[str, tuple[str, ...]]
    id: str
    dependencies: tuple[str, ...]
    #: Whether its nuspec calls it a .NET tool (`PackAsTool`), which no project can reference.
    tool: bool
    #: Why it is no package for its file name, or "".
    problem: str

    @property
    def sha256(self) -> str:
        return "sha256:" + hashlib.sha256(self.data).hexdigest()


def _local(tag: str) -> str:
    """An XML tag without its namespace; a nuspec's differs from one schema year to the next. Pure."""
    return tag.rsplit("}", 1)[-1]


def read_package(reference: str, data: bytes, version: str) -> Package:
    """The package `data`, with the id and the dependencies its own nuspec names. The id is READ and not cut out of
    the file name, where `Foo.2.1.0.0.nupkg` could be `Foo.2` at `1.0.0` as well as `Foo` at `2.1.0.0`. Pure."""
    def refused(why: str) -> Package:
        return Package(reference, data, {}, "", (), False, why)

    entries = contents(data)
    if entries is None:
        return refused("it is no readable zip archive")
    nuspecs = [name for name in entries if "/" not in name and name.lower().endswith(".nuspec")]
    if len(nuspecs) != 1:
        return refused(f"it holds {len(nuspecs)} .nuspec files at its root, not one")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            root = ElementTree.fromstring(archive.read(nuspecs[0]))
    except ElementTree.ParseError as unreadable:
        return refused(f"{nuspecs[0]} is not readable XML: {unreadable}")
    metadata = next((each for each in root if _local(each.tag) == "metadata"), None)
    id_ = next(((each.text or "").strip() for each in (metadata if metadata is not None else ())
                if _local(each.tag) == "id"), "")
    name = Path(reference).name
    if not id_ or name.lower() != f"{id_}.{version}.nupkg".lower():
        return refused(f"{nuspecs[0]} names the id {id_!r}, and {name} is not that id at {version}")
    dependencies = tuple(sorted({str(each.get("id")) for each in root.iter()
                                 if _local(each.tag) == "dependency" and each.get("id")}))
    tool = any(_local(each.tag) == "packageType" and each.get("name") == TOOL_TYPE for each in root.iter())
    return Package(reference, data, entries, id_, dependencies, tool, "")


def _packed_only(where: str, directory: Path, version: str, relative: str) -> list[Path] | None:
    """The packages of `version` in `directory`, or None, said, when another package lies beside them (si#1315): one of
    another version was not packed by this run, and GitHub's feed has no place for a `.snupkg`."""
    found = packed(directory, version)
    others = sorted(p.name for p in directory.iterdir()
                    if p.name.lower().endswith((".nupkg", ".snupkg")) and p not in found) if directory.is_dir() else []
    if others:
        log.error(f"{where}: {relative} holds {', '.join(others)} beside the package of {version}, and only a tested "
                  f"package is published. Pack again, which empties the folder first; a symbol package (.snupkg) that "
                  f"comes back is the project's `IncludeSymbols`, which GitHub's feed has no place for")
        return None
    return found


def package_url(registry: str, id_: str, version: str) -> str:
    """Where GitHub's feed serves the file of one package version; both names are lower case there. Pure."""
    (id_, version) = (quote(id_.lower()), quote(version.lower()))
    return f"https://{_without_a_scheme(registry)}/download/{id_}/{version}/{id_}.{version}.nupkg"


def search_url(registry: str) -> str:
    """The smallest question to GitHub's feed that an invalid token does not get past: 401. Pure."""
    return f"https://{_without_a_scheme(registry)}/query?q=&take=1"


#: What the feed says about one package: it holds the tested content, other content or none; the token may not read
#: it; or it gave no answer that settles the question.
SAME = "same"
DIFFERENT = "different"
ABSENT = "absent"
MAY_NOT_READ = "may-not-read"
UNKNOWN = "unknown"


def on_feed(registry: str, package: Package, version: str, token: str,
            patience: askagain.Patience | None = None) -> tuple[str, str]:
    """What the feed holds for `package`, as one of the five states above, and what to say about it. With `patience` a question
    without an answer is asked again (si#1434); `_read_back` has waits of its own and asks once."""
    # Imported here: `tasks.maven` imports this module at its top. Its `_get` keeps the token off the redirect.
    from simplon.tasks.maven import _get

    def ask(url: str, what: str) -> tuple[int, bytes, str]:
        if patience is not None:
            return patience.ask(what, lambda: _get(url, token))
        once = _get(url, token)
        return once[0], once[1], once.said or (f"HTTP {once.status}" if once.status else "no answer")

    status, there, answered = ask(package_url(registry, package.id, version), package.reference)
    if status == 404:
        # Only an answer if the feed knows the token: an invalid one gets 404 here as well (the module head).
        status, _, answered = ask(search_url(registry), "a search")
        if 200 <= status < 300:
            return ABSENT, ""
        said = f"404 for the package, and {answered} to a search with the same token"
        return (MAY_NOT_READ if status in (401, 403) else UNKNOWN), said
    if status in (401, 403):
        return MAY_NOT_READ, f"HTTP {status}"
    if not 200 <= status < 300:
        return UNKNOWN, answered
    held = contents(there)
    if held is None:
        return UNKNOWN, f"HTTP {status} with {len(there)} bytes that are no package"
    differs = differences(package.entries, held)
    return (DIFFERENT, "\n    ".join(differs)) if differs else (SAME, "")


#: The service index's name for the address a package is pushed to.
PUBLISH_TYPE = "PackagePublish/2.0.0"

#: The seconds the feed may take without a sign of life: to take the next piece of the package, and to answer after the
#: last one. Chosen, not measured.
SILENCE = 120.0

#: The slowest line a push is given time for, in bytes per second (half a megabit), on top of `SILENCE`. Chosen.
SLOWEST = limits.SLOWEST_UPLOAD

#: The seconds an answer may take that a feed gave, or did not, before it stopped taking the package.
LATE_ANSWER = 10.0

#: The seconds before each repeat of the question whether a pushed version is there. Chosen, not measured.
READ_BACK_WAITS = (2, 4, 8, 16, 30)


def publish_address(index: bytes, registry: str) -> tuple[str, str]:
    """`(the address packages are pushed to, "")` out of the feed's service `index`, or `("", why there is none)`.

    THE TOKEN FOLLOWS THIS ADDRESS, so one that is not https on the registry's own host is no answer, whoever wrote it.
    The slash at its end is what NuGet's client adds (measured). Pure."""
    try:
        resources = json.loads(index)["resources"]
        found = next((str(each["@id"]) for each in resources
                      if PUBLISH_TYPE in (each["@type"] if isinstance(each["@type"], list) else [each["@type"]])), "")
        address = urlsplit(found)
    except (ValueError, KeyError, TypeError) as unreadable:
        return "", f"its service index is not readable ({type(unreadable).__name__})"
    if not found:
        return "", f"its service index names no {PUBLISH_TYPE} address"
    host = githubpackages.registry_host(registry).lower()
    if address.scheme != "https" or address.netloc.lower() not in (host, f"{host}:443"):
        return "", (f"its service index names {address.scheme}://{address.hostname} for a push, and the token goes to "
                    f"https://{host} only")
    return address._replace(path=address.path.rstrip("/") + "/", fragment="").geturl(), ""


def _publish_address(registry: str, token: str) -> tuple[str, str]:
    """`publish_address` of the feed `registry` names, asked now."""
    from simplon.tasks.maven import _get        # as in `on_feed`
    patience = askagain.Patience()
    status, index, _ = patience.ask("the feed's service index", lambda: _get(index_url(registry), token))
    if 200 <= status < 300:
        return publish_address(index, registry)
    advice = "\n" + githubpackages.scope_advice() if status in (401, 403) else ""
    return "", f"its service index answered {f'HTTP {status}' if status else 'nothing'}{patience.tried}{advice}"


class _Upload(http.client.HTTPSConnection):
    """A connection that still reads the answer of a feed that stopped taking the package: the status says why it did,
    and a plain connection reports the broken upload instead."""
    reached = False
    broken: OSError | None = None

    def connect(self) -> None:
        super().connect()
        self.reached = True

    def request(self, *args: Any, **kwargs: Any) -> None:
        try:
            super().request(*args, **kwargs)
        except OSError as broken:
            if not self.reached:
                raise
            self.broken = broken
            self.sock.settimeout(LATE_ANSWER)

    def getresponse(self) -> http.client.HTTPResponse:
        try:
            return super().getresponse()
        except (OSError, http.client.HTTPException):
            if self.broken is not None:
                raise self.broken from None
            raise


class _UploadHandler(urllib.request.HTTPSHandler):
    def __init__(self, end: wholelimit.End) -> None:
        super().__init__()
        self._end = end

    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        def connection(*args: Any, **kwargs: Any) -> _Upload:
            made: Any = _Upload(*args, **kwargs)
            made._create_connection = self._end.connect
            return made
        return self.do_open(connection, req)


def push_limit(size: int) -> float:
    """The seconds the upload of `size` bytes may take. Pure."""
    return SILENCE + size / SLOWEST


def _pieces(parts: Sequence[bytes]) -> Iterator[bytes]:
    """`parts` in small pieces, so that nothing holds the package a second time."""
    for part in parts:
        for start in range(0, len(part), SLOWEST):
            yield part[start:start + SLOWEST]


def _in_short(answer: http.client.HTTPResponse | urllib.error.HTTPError) -> str:
    """What the feed said beside its status, on one line: GitHub's `X-NuGet-Warning`, else the start of the body."""
    said = answer.headers.get("X-NuGet-Warning") or ""
    if not said:
        try:
            said = answer.read(2000).decode("utf-8", "replace")
        except (OSError, http.client.HTTPException):
            said = ""
    return secrets.redact(" ".join(said.split()))[:300]


def _put_package(address: str, data: bytes, user: str, token: str) -> tuple[int, str]:
    """Send the package `data` in one `PUT` with the credential: the feed's status and what it said, or 0 and why there
    was no answer. A redirect is not followed: its 3xx is the answer (urllib repeats no `PUT`)."""
    credential = base64.b64encode(f"{user}:{token}".encode()).decode("ascii")
    secrets.register(TOKEN_VAR, credential)     # the token in another spelling, which a feed's answer might repeat
    boundary = uuid.uuid4().hex
    parts = [(f"--{boundary}\r\nContent-Disposition: form-data; name=\"package\"; filename=\"package.nupkg\"\r\n"
              "Content-Type: application/octet-stream\r\n\r\n").encode("ascii"), data, f"\r\n--{boundary}--\r\n".encode("ascii")]
    request = urllib.request.Request(address, data=_pieces(parts), method="PUT")
    request.add_unredirected_header("Authorization", f"Basic {credential}")
    request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    request.add_header("Content-Length", str(sum(map(len, parts))))
    began = time.monotonic()
    with wholelimit.End(push_limit(len(data))) as end:
        late = f"the upload was not finished within {push_limit(len(data)):.0f} s"
        try:
            with urllib.request.build_opener(_UploadHandler(end)).open(request, timeout=SILENCE) as answer:
                said = _in_short(answer)
                return (0, late) if end.over else (int(answer.status), said)
        except urllib.error.HTTPError as refused:
            return int(refused.code), _in_short(refused)
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as lost:
            reason = lost.reason if isinstance(lost, urllib.error.URLError) else lost
            why = late if end.over else f"{type(reason).__name__}: {reason}"
            return 0, secrets.redact(f"after {time.monotonic() - began:.0f} s: {why}")


def _not_taken(feed: str, package: Package, status: int, said: str) -> str:
    """Why `package` was not published, and what to do about it. Pure but for the advice's look at the environment."""
    if not status:
        return (f"{feed} gave no answer to the upload of {package.reference} ({len(package.data)} bytes), {said}\n"
                f"Whether it arrived is not known. Run it again: a version that is there with the tested content is done")
    refused = f"{feed} did not take {package.reference}: HTTP {status}{f' ({said})' if said else ''}\n"
    if status == 409:
        return refused + ("It holds this version already, and a published version is not replaced. Run it again with a "
                          "token that may read the feed, and the same content is done; for other content cut a new version")
    if status in (401, 403):
        return refused + "The usual cause is a token without the package scopes:\n" + githubpackages.scope_advice()
    if 300 <= status < 400:
        return refused + "That is a redirect, and neither the package nor the token is sent to another address"
    return refused + "Nothing was published. The feed's answer above is all it said"


def _read_back(registry: str, package: Package, version: str, token: str) -> tuple[str, str]:
    """`on_feed` after the push, asked again while the feed does not have the version yet or gives no answer."""
    for wait in (0, *READ_BACK_WAITS):
        time.sleep(wait)
        state, said = on_feed(registry, package, version, token)
        if state not in (ABSENT, UNKNOWN):
            break
    return state, said


def _publish(registry: str, address: str, package: Package, version: str, token: str) -> int:
    """Send one package and hold the feed to it. The exit code: 0 only when the feed serves the tested content, or took
    the package and the token may not look."""
    feed = index_url(registry)
    log.info(f"pushing {package.reference} ({len(package.data)} bytes) to {address}")
    status, said = _put_package(address, package.data, owner(registry), token)
    if not 200 <= status < 300:
        log.error(_not_taken(feed, package, status, said))
        return 1
    state, said = _read_back(registry, package, version, token)
    if state == SAME:
        log.ok(f"{feed} holds {package.reference} with the tested content")
        return 0
    if state == MAY_NOT_READ:
        log.warn(f"{feed} took {package.reference} (HTTP {status}), but the token may not read it back, so what it holds "
                 f"is not verified: {said}\n" + githubpackages.scope_advice())
        return 0
    if state == DIFFERENT:
        log.error(f"{feed} took {package.reference} (HTTP {status}) and serves other content than the tested package:\n"
                  f"    {said}")
        return 1
    log.error(f"{feed} took {package.reference} (HTTP {status}), and {sum(READ_BACK_WAITS)} s later it "
              + ("does not serve that version" if state == ABSENT else f"gives no answer about it: {said}")
              + ". Run it again: a version that is there with the tested content is done")
    return 1


def push(name: str = "", tag: str = "", dry_run: bool = False) -> int:
    """Push the package packed for this version to the GitHub feed `name` names, held to its test and to the feed
    (si#1315, the module head).

    ONLY TESTED BYTES: every package in the folder must be one the bound record ran, by path and sha256, before the
    token is asked for; one of another version, or a `.snupkg`, is refused.

    A RE-RUN IS DONE WHERE THE FEED HOLDS THE SAME CONTENT, and red, naming the entries, where it holds other content.
    A feed that gives no answer is red and nothing is pushed. A token that may not read (401, 403) is not a version
    that is taken (si#330): the real run warns and pushes, and a taken version is then the feed's 409, red.

    ONE FEED: what is asked and what is pushed to are both `registry:`'s; the committed `nuget.config` is not read.

    `dry_run`: everything but the push, the question for the push address included. 401 and 403 are RED here, because a
    rehearsal that cannot tell what the real run would meet is none (si#1284). It cannot rehearse the write.
    """
    registry, out, resolved = _to_push(context.current().manifest_data(), name, tag)
    feed = index_url(registry)
    root = context.current().root
    found = _packed_only(PUSH_COORDINATE, (root / out).resolve(), resolved, out)
    if found is None:
        return 1
    if not found:
        raise ValueError(f"nothing packed for {resolved} under {out}: run `build:nuget-pack` first")
    packages = [read_package(p.relative_to(root.resolve()).as_posix(), p.read_bytes(), resolved) for p in found]
    if results_mod.refused_untested(
            PUSH_COORDINATE, [(package.reference, {package.sha256}) for package in packages],
            f"run {TEST_COORDINATE} on this package (test:choco for a Chocolatey one) with its result bound to "
            f"`evidence`, then release"):
        return 1
    broken = [f"{package.reference}: {package.problem}" for package in packages if package.problem]
    if broken:
        log.error("nothing was pushed:\n  " + "\n  ".join(broken))
        return 1

    token = githubpackages.token()
    patience = askagain.Patience()
    asked = []
    for package in packages:
        asked.append((package, *on_feed(registry, package, resolved, token, patience)))
        if asked[-1][1] == UNKNOWN:     # nothing is pushed then, and asking a feed that is down for the rest takes minutes each
            break
    differ = [f"{package.reference}\n    {said}" for package, state, said in asked if state == DIFFERENT]
    if differ:
        log.error(f"{feed} already holds {resolved} with other content than the tested package, so nothing was "
                  f"pushed:\n  " + "\n  ".join(differ)
                  + "\nA published version is not replaced: cut a new version, or delete that one on GitHub first. Two "
                    "packs of one commit have the same content only if the build writes no time or random value into it")
        return 1
    unknown = [f"{package.reference}: {said}" for package, state, said in asked if state == UNKNOWN]
    if unknown:
        log.error(f"{feed} did not say whether it already holds {resolved}, so nothing was pushed; run it again:\n  "
                  + "\n  ".join(unknown)
                  + (f"\nNot asked about after that: {len(packages) - len(asked)} more" if len(packages) > len(asked) else ""))
        return 1
    unread = [f"{package.reference}: {said}" for package, state, said in asked if state == MAY_NOT_READ]
    if unread and dry_run:
        log.error(f"the token may not read {feed}, so this rehearsal cannot tell what the release would meet there:\n  "
                  + "\n  ".join(unread) + "\n" + githubpackages.scope_advice())
        return 1
    if unread:
        log.warn(f"the token may not read {feed}, so whether it already holds {resolved} is not known:\n  "
                 + "\n  ".join(unread) + "\nPushing: the feed refuses a version that is taken")
    there = [package.reference for package, state, _ in asked if state == SAME]
    missing = [package for package, state, _ in asked if state != SAME]
    if there:
        log.info(f"{feed} already holds {', '.join(there)} with the tested content")
    if not missing:
        log.ok(f"{resolved} is already at {feed} with the tested content: nothing to push")
        return 0
    address, problem = _publish_address(registry, token)
    if problem:
        log.error(f"{feed} does not say where a package is pushed to, so nothing was pushed: {problem}")
        return 1
    if dry_run:
        log.ok(f"dry run: would push {', '.join(package.reference for package in missing)} to {address}, the tested bytes, "
               f"and push nothing. The write itself is not rehearsed: whether the token may write there only the push shows")
        return 0

    for package in missing:
        if _publish(registry, address, package, resolved, token) != 0:
            return 1
    log.ok(f"published {resolved} to {feed}")
    return 0


# --- test:nuget (si#1315) -------------------------------------------------------------------------------
#
# The smallest thing a consumer does: an all but empty project references the package, restores it and builds. IN A DIRECTORY
# OF ITS OWN, and that directory is all the container sees, so no `Directory.Build.props`, `global.json` or package
# cache of the product can decide the result.
#
# THE PACKAGE COMES FROM ITS FILE. A folder with a copy of the tested bytes is the one source mapped to its id, so a
# feed that already holds this version cannot stand in for it, and the restored file's sha256 is read back.
#
# THE PROJECT'S ONE LINE NAMES THE PACKAGE (`extern alias`). MSBuild leaves a reference out that is no readable assembly
# and goes on, so a project without that line built green against a package of garbage (measured 2026-12-23, SDK
# 9.0.321). With it the compiler answers CS0430. One readable assembly per package is enough for that line.
# The package keeps its place in the global namespace too (`global,`): source a package compiles into its consumer names
# the package's types there, and failed with CS0400 without it (measured).
#
# DEPENDENCIES NEED THEIR FEEDS. Without any, both steps run with `--network none` and no token. With one the folder
# does not hold, the restore gets the network and the product's own `nuget.config` (nuget.org where there is none),
# the sources `build:nuget-pack` resolved it from, and the token if that file names it. A first restore runs no code
# of a package. The build can, through a package's `build/*.targets`, and it always runs without network and token.
#
# WHAT IT DOES NOT SAY: nothing of the library is called, and the project targets the SDK image's own framework only,
# so a package for Windows or for a newer framework than the image is red here. A .NET tool is not covered: no project
# references one, and a command of the product's own can install and run it and write the record.

#: The seconds each step may run when the command names none.
DEFAULT_TIMEOUT = 600

#: Where the consumer project lives, under the output root, one directory per entry.
WORK = "nuget-test"

#: The empty project, and the name of the folder source it reads the package from.
CONSUMER = "simplon-consumer"
TESTED_SOURCE = "simplon-tested"

#: The compiler's warning for an analyzer it cannot load, an error here: it is all an analyzer package gives.
UNLOADABLE_ANALYZER = "CS8034"

#: NuGet's warning for a package that has nothing for the project's framework and is restored for .NET Framework.
OTHER_FRAMEWORK = "NU1701"

#: The default feed: what NuGet reads where no config clears it.
NUGET_ORG = "nuget.org"
NUGET_ORG_CONFIG = (f'<configuration><packageSources><clear /><add key="{NUGET_ORG}" '
                    'value="https://api.nuget.org/v3/index.json" /></packageSources></configuration>\n')


def alias(index: int) -> str:
    """The name the project knows the package at `index` by. Pure."""
    return f"tested{index}"


def consumer_project(packages: Sequence[Package], version: str) -> str:
    """The empty project: the SDK image's own framework, and exactly `version` of each package. Pure."""
    references = "".join(f'    <PackageReference Include={quoteattr(p.id)} Version="[{version}]" '
                         f'Aliases="global,{alias(i)}" />\n' for i, p in enumerate(packages))
    return ('<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
            "    <TargetFramework>net$(BundledNETCoreAppTargetFrameworkVersion)</TargetFramework>\n"
            f"    <WarningsAsErrors>$(WarningsAsErrors);{UNLOADABLE_ANALYZER}</WarningsAsErrors>\n"
            f"  </PropertyGroup>\n  <ItemGroup>\n{references}  </ItemGroup>\n</Project>\n")


def consumer_config(ids: Sequence[str], outer: str) -> str:
    """The `nuget.config` beside the project. `outer` is the text of the one above it, whose sources serve every id
    but the tested ones, or "" for no other source at all. ValueError when `outer` is no XML. Pure."""
    clear, mapping = "    <clear />\n", ""
    if outer:
        clear = ""
        try:
            document = ElementTree.fromstring(outer)
        except ElementTree.ParseError as unreadable:
            raise ValueError(f"{CONFIG_NAME} is not readable XML: {unreadable}") from None
        sources = document.find("packageSources")
        listed = list(sources) if sources is not None else []
        if document.find("packageSourceMapping") is None:       # the product's own mapping stands as it is
            names = [str(each.get("key")) for each in listed if each.tag == "add" and each.get("key")]
            if not any(each.tag == "clear" for each in listed) and NUGET_ORG not in names:
                names.append(NUGET_ORG)
            mapping = "".join(f'    <packageSource key={quoteattr(each)}><package pattern="*" /></packageSource>\n'
                              for each in names)
    tested = "".join(f"<package pattern={quoteattr(each)} />" for each in ids)
    return (f'<configuration>\n  <packageSources>\n{clear}    <add key="{TESTED_SOURCE}" value="../source" />\n'
            f'  </packageSources>\n  <packageSourceMapping>\n    <packageSource key="{TESTED_SOURCE}">{tested}'
            f"</packageSource>\n{mapping}  </packageSourceMapping>\n</configuration>\n")


def has_assembly(assets: Mapping[str, Any], id_: str, version: str) -> bool:
    """Whether the package gives the compiler an assembly; NuGet's placeholder `_._` is none. Pure."""
    return any(file.lower().endswith(".dll") for target in (assets.get("targets") or {}).values()
               for key, body in target.items() if key.lower() == f"{id_}/{version}".lower()
               for file in body.get("compile") or ())


def supplied(assets: Mapping[str, Any], id_: str, version: str) -> list[str]:
    """What the package gave the project, as `project.assets.json` lists it (`compile`, `build`, `dependencies`, ...);
    [] for a package that gave it nothing. Pure."""
    wanted = f"{id_}/{version}".lower()
    kinds = {kind for target in (assets.get("targets") or {}).values() for key, body in target.items()
             if key.lower() == wanted for kind, value in body.items() if kind != "type" and value}
    files = [file for key, body in (assets.get("libraries") or {}).items() if key.lower() == wanted
             for file in body.get("files") or ()]
    return sorted(kinds | ({"analyzers"} if any(file.startswith("analyzers/") for file in files) else set()))


def _step(where: str, step: str, pinned: str, work: Path, argv: list[str], timeout: int, env_file: Path | None,
          network: bool) -> str:
    """Run one dotnet line with `work` as the container's whole view; "" when green, else why not."""
    container, lifecycle = docker.lifecycle()
    line = docker_argv(pinned, work, env_file, argv, [*lifecycle, *(() if network else ("--network", "none"))],
                       env={"HOME": f"{WORKDIR}/home", "NUGET_PACKAGES": f"{WORKDIR}/packages", **DOTNET_ENV})
    log.info(f"{where}: {step}{'' if network else ', without network'}")
    result = docker.run_container(line, container, timeout=timeout)
    if result.timed_out:
        return f"the {step} did not finish within {timeout} s"
    return f"the {step} failed (rc={result.rc}; see output above)" if result.rc != 0 else ""


def _consumed(where: str, pinned: str, work: Path, packages: Sequence[Package], version: str, timeout: int) -> str:
    """Restore and build the empty project against `packages`; "" when both are green and used these very files,
    else why not."""
    tools = [package.id for package in packages if package.tool]
    if tools:
        return (f"{', '.join(tools)} is a .NET tool (`PackAsTool`), which no project can reference, and {TEST_COORDINATE} "
                f"does not cover one. Install and run it in a command of your own that writes this record: `verdict`, and "
                f"per package a run with its `reference` (the path) and `id` (`sha256:...`)")
    root = context.current().root
    ids = [package.id for package in packages]
    known = {each.lower() for each in ids}
    outside = sorted({each for package in packages for each in package.dependencies if each.lower() not in known})
    outer = ""
    if outside:
        config_file = root / CONFIG_NAME
        outer = config_file.read_text(encoding="utf-8-sig") if config_file.is_file() else NUGET_ORG_CONFIG
        log.info(f"{where}: depends on {', '.join(outside)}, resolved from "
                 f"{CONFIG_NAME if config_file.is_file() else NUGET_ORG}")
    try:
        inner = consumer_config(ids, outer)
    except ValueError as unreadable:
        return str(unreadable)
    for directory in ("source", "consumer", "home"):
        (work / directory).mkdir(parents=True)
    for package in packages:
        (work / "source" / Path(package.reference).name).write_bytes(package.data)
    if outer:
        (work / CONFIG_NAME).write_text(outer, encoding="utf-8")
    (work / "consumer" / CONFIG_NAME).write_text(inner, encoding="utf-8")
    project = f"consumer/{CONSUMER}.csproj"
    (work / project).write_text(consumer_project(packages, version), encoding="utf-8")

    restore_line = ["dotnet", "restore", project]
    if f"%{TOKEN_VAR}%" in outer:
        with _env_file(githubpackages.token()) as env_file:
            failed = _step(where, "restore", pinned, work, restore_line, timeout, env_file, True)
    else:
        failed = _step(where, "restore", pinned, work, restore_line, timeout, None, bool(outside))
    if failed:
        return failed
    assets = json.loads((work / "consumer" / "obj" / "project.assets.json").read_text(encoding="utf-8"))
    uses = ""
    for index, package in enumerate(packages):
        (low, number) = (package.id.lower(), version.lower())
        restored = work / "packages" / low / number / f"{low}.{number}.nupkg"
        if not restored.is_file() or restored.read_bytes() != package.data:
            return f"the restore did not take {package.id} {version} from the packed file"
        if any(each.get("code") == OTHER_FRAMEWORK and str(each.get("libraryId")).lower() == low
               for each in assets.get("logs") or ()):
            return (f"{package.id} {version} has nothing for the image's framework: NuGet restored it for .NET Framework "
                    f"({OTHER_FRAMEWORK}; see output above)")
        gave = supplied(assets, package.id, version)
        if not gave:
            return (f"{package.id} gives a project nothing: no assembly, no build file, no analyzer and no dependency "
                    f"for the image's framework")
        log.info(f"{where}: {package.id} {version} gives the project {', '.join(gave)}")
        if has_assembly(assets, package.id, version):
            uses += f"extern alias {alias(index)};\n"
    (work / "consumer" / "Uses.cs").write_text(uses, encoding="utf-8")
    return _step(where, "build", pinned, work, ["dotnet", "build", project, "--no-restore", "-c", "Release"],
                 timeout, None, False)


def _to_check(document: Mapping[str, Any], name: str, tag: str) -> tuple[str, str, str]:
    """`test:nuget`'s manifest half, decided with nothing running (si#928): the pinned SDK image, the version, by the
    reader the pack and the push use, and the `path:`."""
    spec = _declared(document, name, TEST_COORDINATE)
    pinned = docker.pinned_image(spec.image or "", f"artifact '{name}'",
                                 hint="a published package names the SDK it was built with")
    return pinned, _version(spec, name, tag), spec.path or ""


def check(name: str = "", tag: str = "", timeout: int = DEFAULT_TIMEOUT, results: str = "") -> int:
    """Build an empty project against the package packed for this version and write the verdict to `results` (si#1315).

    THE RECORD names each package's path and the sha256 of the bytes the project was built against, which
    `release:nuget` holds its push to. Written red too, so a red run says why. An earlier run's record is removed
    first, and a refused setup writes none."""
    record = results_mod.path_of(results) if results else None
    if record is not None:
        record.unlink(missing_ok=True)
    where = f"{TEST_COORDINATE} '{name}'"
    pinned, version, relative = _to_check(context.current().manifest_data(), name, tag)
    if timeout <= 0:
        log.error(f"{where}: `timeout: {timeout}` is no limit; give seconds greater than 0, or leave it out for "
                  f"{DEFAULT_TIMEOUT}")
        return 1
    root = context.current().root
    found = _packed_only(where, (root / relative).resolve(), version, relative)
    if found is None:
        return 1
    if not found:
        raise ValueError(f"nothing packed for {version} under {relative}: run `build:nuget-pack` first")
    docker.ensure_docker()
    # si#319: the tree the containers write must be the CALLER'S, not merely writable.
    fault = docker.ownership_fault([outputs.root()], root)
    if fault:
        log.error(fault)
        raise ValueError(fault)
    packages = [read_package(p.relative_to(root.resolve()).as_posix(), p.read_bytes(), version) for p in found]
    problem = "; ".join(f"{package.reference}: {package.problem}" for package in packages if package.problem)
    if not problem:
        work = outputs.root() / WORK / name
        if work.exists():
            shutil.rmtree(work)
        problem = _consumed(where, pinned, work, packages, version, timeout)
    verdict = 1 if problem else 0
    if record is not None:
        record.parent.mkdir(parents=True, exist_ok=True)
        # Redacted: `problem` carries names from the product's package.
        record.write_text(secrets.redact(json.dumps({
            "nuget": name, "verdict": verdict, "image": pinned,
            "runs": [{"reference": package.reference, "id": package.sha256, "package": package.id, "version": version,
                      "verdict": verdict, "problem": problem} for package in packages]}, indent=2) + "\n"),
            encoding="utf-8")
    if problem:
        log.error(f"{where}: {problem}")
    else:
        log.ok(f"{where}: an empty project restored and built against {', '.join(p.reference for p in packages)}")
    return verdict


# --- consuming ----------------------------------------------------------------------------------------

def _for_container(document: Mapping[str, Any], name: str, coordinate: str) -> tuple[str, str, str]:
    """The three things a restore's container needs: registry, pinned image, project. A missing one is
    refused by `_declared`, from what the coordinate NEEDS (si#344 B2)."""
    spec = _declared(document, name, coordinate)
    registry = _github_registry(spec, name)
    image, project = spec.image or "", spec.project or ""
    pinned = docker.pinned_image(image, f"artifact '{name}'",
                                 hint="a published package names the SDK it was built with")
    return registry, pinned, project


def _config_or_refuse(root: Path, source_name: str) -> None:
    """The generated config has to be there, and the message names the command that writes it.

    Without it there is no source called `<source_name>` and no credential to reach it with, and what
    NuGet says instead is that a package could not be found - a sentence about the package, in a failure
    about the configuration.
    """
    if not (root / CONFIG_NAME).is_file():
        raise ValueError(
            f"no {CONFIG_NAME} at the product root, so there is no source called '{source_name}' and no "
            f"credential to reach it with. Write one first: `build:nuget-config`")


def _to_restore(document: Mapping[str, Any], name: str) -> tuple[str, str, str, str]:
    """`build:nuget-restore`'s manifest half, decided with nothing running (si#928)."""
    registry, pinned, project = _for_container(document, name, "build:nuget-restore")
    return registry, pinned, project, _source_name(_declared(document, name, "build:nuget-restore"), name)


def restore(name: str = "") -> int:
    """Restore the project `name` declares, with the credential the container needs.

    A COORDINATE OF ITS OWN rather than a `toolchain:run` command, and the reason is si#105's rule
    rather than a preference: a toolchain command's environment is what the manifest names and nothing
    else, and a token is exactly what a manifest may not name. So the consuming half of si#127 needs a
    runner that can put a secret into a container, and a product cannot declare one.
    """
    registry, pinned, project, source_name = _to_restore(context.current().manifest_data(), name)

    root = context.current().root
    _config_or_refuse(root, source_name)
    if not (root / project).is_file():
        raise ValueError(f"nothing to restore: {project} does not exist under the product root")

    docker.ensure_docker()
    # si#319: the tree this container writes must be the CALLER'S, not merely writable - the home below
    # is inside it, so a home an earlier root run left behind is refused here rather than by dotnet.
    fault = docker.ownership_fault([outputs.root()], root)
    if fault:
        log.error(fault)
        raise ValueError(fault)

    outputs.ensure_home()

    with _env_file(githubpackages.token()) as env_file:
        log.info(f"restoring {project} against {index_url(registry)}")
        rc = _contained(pinned, root, env_file, ["dotnet", "restore", project])

    if rc != 0:
        log.error(f"dotnet restore {project} failed (rc={rc}; see output above)\n"
                  "if the feed refused it rather than the network, the usual cause is a token without "
                  "the package scopes - `read:packages` is the one a CONSUMER needs:\n"
                  + githubpackages.scope_advice())
        return rc

    log.ok(f"restored {project} from {index_url(registry)}")
    return 0
