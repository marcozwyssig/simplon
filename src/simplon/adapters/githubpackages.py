"""Moving a plain FILE in and out of a GitHub Packages registry as an OCI artifact, with `oras`.

WHY A LIBRARY AND NOT A PRODUCT'S BUSINESS. Two products arrived at the same twelve lines within a day
of each other - asbundle publishing its Eclipse bundles, cleon pulling one and republishing a bigger
one - and got them subtly differently: one told the caller how to fix a missing package scope, the other
did not. The mechanics are the same everywhere; only the NAMING is a product's own. So this owns the
mechanics and knows nothing about tags, media types or hosts.

WHY ORAS AND NOT A CONTAINER IMAGE. A container image carries a filesystem for one platform. A macOS or
Windows archive cannot live in a Linux image, and a consumer of one should not need docker to unpack a
zip. `oras` pushes an arbitrary file as an OCI artifact, which a registry stores and serves like any
other package - so one registry holds every platform's archive, distinguished by tag.

THE TOKEN. `GITHUB_TOKEN` from the environment. Actions does NOT put it there by itself: a workflow
passes `secrets.GITHUB_TOKEN` in a step's `env:`, which is what a derived release does for every task
declaring `token: github` (si#490, measured: before it, firn and simplon wrote that line by hand). Locally, someone already logged in with `gh` should not have
to mint and export a second credential, so `gh auth token` is the fallback. What `gh` does NOT grant is
the package scopes - `gh auth login` asks for gist, read:org, repo and workflow - so the very first
local publish fails with `denied: permission_denied: read_package` and points at the package rather than
at the token. Every failure here says the command that fixes it.

WHAT ELSE READS THAT TOKEN. `simplon.tasks.image` publishes CONTAINER images, which are the shape this
module deliberately does not push - but they go to the same registry with the same credential, so the
docker client's login lives here too (`docker_login`) rather than growing a second token story beside
this one. `docker_login`'s own docstring says why there are two logins rather than one, and it is not
the store: measured, the two clients share `~/.docker/config.json`.

WHERE THE TOKEN MAY GO. To GitHub, and to nowhere else - `is_github_packages` is the check, and every
caller that reads a registry out of a product manifest owes it.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Sequence

from simplon.kernel import limits, log, run, secrets
from simplon.adapters import oras
from simplon.manifest.context import TaskRefused

# The scopes `gh auth login` does not request, and every package operation needs.
PACKAGE_SCOPES: tuple = ("read:packages", "write:packages")

# The scopes a READ needs (si#1235, si#1276): a build resolving its base image, a copy out of a published one.
READ_SCOPES: tuple = ("read:packages",)

# The hosts that ARE GitHub Packages, and therefore the only ones this module's credential may be sent
# to. A set rather than one string since si#127, because GitHub does not serve every package kind from
# one name: OCI artifacts and container images live on ghcr.io, NuGet packages on nuget.pkg.github.com.
# One credential reaches both, so the check WIDENS by a row rather than a caller opting out of it - and
# an opt-out is exactly the second token story this module exists to prevent.
GITHUB_PACKAGE_HOSTS: frozenset = frozenset({"ghcr.io", "nuget.pkg.github.com",
                                             "maven.pkg.github.com"})


class PackageError(TaskRefused):
    """A package operation failed. The message is written to be acted on, not just read.

    A `TaskRefused` (si#697), so a task body it leaves reaches the terminal as its message alone, rc 1.
    As a RuntimeError every one of them - no token, a registry refusal, a failed push - arrived at the
    foot of a traceback, measured through `build maven-pack` and `build nuget-pack` on a host with
    neither GITHUB_TOKEN nor `gh`. No caller caught it as a RuntimeError or a ValueError: every one
    names PackageError, so moving the base changes no caller's meaning.
    """


class LoginTimedOut(PackageError):
    """A login that did not finish within `limits.REGISTRY_LOGIN` (si#773): no credential was refused, so a
    caller that names a refusal tells this one apart (si#1235)."""


def scope_advice(scopes: Sequence[str] = PACKAGE_SCOPES) -> str:
    """The one command that grants a `gh` token the package permissions - or, inside GitHub Actions, what
    applies there instead.

    IN A WORKFLOW THE COMMAND IS THE WRONG CURE (si#361). The token there is the job's GITHUB_TOKEN, whose
    scopes `gh auth refresh` cannot touch; measured on firn's first publish, refused with
    `denied: permission_denied: read_package` because the package already existed without Actions access
    for the repository. One string still serves every publish path, so the branch lives here.

    A READ (`scopes` without `write:packages`, si#1235) needs `packages: read` and the role Read, and is told so.
    """
    if os.getenv("GITHUB_ACTIONS", "").strip().lower() == "true":
        level, role = ("write", "Write") if "write:packages" in scopes else ("read", "Read")
        return ("in a workflow the token is the job's GITHUB_TOKEN, and `gh auth refresh` cannot change it. "
                f"The job needs `permissions: packages: {level}`, and a package that already exists has to "
                "grant THIS repository access: the package's Package settings -> Manage Actions access -> "
                f"add the repository with role {role}")
    return ("`gh auth login` does not request package permissions. Run:\n"
            f"    gh auth refresh -h github.com -s {','.join(scopes)}")


def token() -> str:
    """The GitHub token: the environment first, then `gh`.

    NEVER from a config file. A token committed to one leaked into a product repository's history once,
    and the fix was to leave no field a secret could be written into.

    A host without `gh` is the same answer as a `gh` without a login, a PackageError (si#656): `run` raised
    OSError for a missing binary, and that reached every caller but adapters.github as a traceback. Since
    si#653 `run` returns it as `not_started`, which is read here.
    """
    from_env = secrets.read("GITHUB_TOKEN").strip()
    if from_env:
        return from_env

    result = run.run(["gh", "auth", "token"], capture=True, timeout=limits.GH, terminal=False)
    if result.not_started:
        raise PackageError(
            f"no GitHub token: GITHUB_TOKEN is not set and `gh` could not be run ({result.not_started}). "
            "Either export GITHUB_TOKEN, or install gh and run `gh auth login`. In GitHub Actions, pass "
            "`secrets.GITHUB_TOKEN` in the step's `env:` - Actions sets it for no step on its own.")
    if result.rc == 0 and result.out.strip():
        log.info("using the token from `gh auth token` (GITHUB_TOKEN is not set)")
        secrets.register("GITHUB_TOKEN", result.out.strip())     # si#839: no env variable, so `read` never saw it
        return result.out.strip()

    raise PackageError(
        "no GitHub token: GITHUB_TOKEN is not set and `gh auth token` did not provide one. "
        "Either export a token or run `gh auth login`. In GitHub Actions, pass `secrets.GITHUB_TOKEN` in the "
        "step's `env:` - Actions sets it for no step on its own.")


def require_oras() -> None:
    """oras, PROVIDED rather than merely demanded - see simplon.adapters.oras for how.

    This used to raise "oras is not on PATH" with an install instruction, which is a correct message and
    a stopped build: the tool is one every package operation in the family needs, and no host ships it.
    The gate installs it (package manager first, pinned release as the fallback) and only fails when
    even that could not produce one. The failure is translated into this module's own error type,
    because PackageError is the contract every caller here catches on.
    """
    try:
        oras.ensure_oras()
    except oras.OrasError as failure:
        raise PackageError(str(failure)) from failure


def reference(registry: str, repository: str, tag: str) -> str:
    """`ghcr.io/owner/repo:tag`, with no doubled or missing slash. Pure."""
    return f"{registry.rstrip('/')}/{repository.strip('/')}:{tag}"


def registry_host(registry: str) -> str:
    """The host to log in to: `ghcr.io` out of `ghcr.io/owner`. Pure."""
    return registry.split("/")[0]


def is_github_packages(registry: str) -> bool:
    """Whether `registry` is GitHub's own, and therefore the only kind of host this module's credential
    may be sent to. Pure.

    Asked because `registry:` is a MANIFEST KEY. Without this, a product writing
    `registry: registry.example.com/team` would have a GitHub PAT minted and handed to a third party, and
    the resulting 401 answered with `gh auth refresh` - advice that means nothing there. This module's
    own head records a token that leaked into a repository's history; posting one to whatever host a YAML
    file happens to name is the same mistake by a longer route.

    Membership, never a prefix or a suffix: `ghcr.io.evil.example` and `nuget.pkg.github.com.evil.example`
    are hosts somebody else owns, and either test would hand them the token.
    """
    return registry_host(registry).lower() in GITHUB_PACKAGE_HOSTS


def _login(command: Sequence[str], registry: str, username: str, *, secret: str = "",
           scopes: Sequence[str] = PACKAGE_SCOPES) -> None:
    """Hand `command` (`oras login`, `docker login`, ...) this module's credential and check the rc.

    The token goes over STDIN, never as an argv element: argv is world-readable in /proc.

    `username` is ignored by GHCR when the password is a token, but both clients require one; the actor
    is used when the environment names it so a CI log shows who pushed.

    ONE BODY FOR TWO CLIENTS, which is this module's whole argument applied to itself: the twelve lines
    that mint the token, pick the host, feed stdin and translate a failure are the same for either, and
    a second copy is the copy that would stop naming `gh auth refresh` the day somebody edited only one
    of them. What differs is the executable, and that is all the caller passes.

    `secret` is a token the caller already holds (si#1235: `gh auth token` is then not run twice), and
    `scopes` the package scopes a refusal's advice names.

    UNDER THE LOGIN LIMIT, AND NEEDING NO TERMINAL (si#773). A registry that accepts and never answers
    held the run for as long as the client chose. A login past `limits.REGISTRY_LOGIN` is a timeout and
    says so, without the scope advice: no credential was refused. Neither client reads the terminal with
    `--password-stdin`, measured on a real pty through `run(..., terminal=False)` against ghcr.io: oras
    and docker each answered `denied` within 0.4 s with a wrong token and rc 0 with a valid one.
    """
    host = registry_host(registry)
    user = username or os.getenv("GITHUB_ACTOR") or os.getenv("GITHUB_USERNAME") or "x"

    result = run.run([*command, host, "-u", user, "--password-stdin"],
                     capture=True, input_text=secret or token(), timeout=limits.REGISTRY_LOGIN, terminal=False)
    if result.timed_out:
        raise LoginTimedOut(f"{' '.join(command)} to {host} did not finish: {result.err}")
    if result.rc != 0:
        raise PackageError(f"{' '.join(command)} to {host} failed: {result.err or result.out}\n"
                           + scope_advice(scopes))


#: The keys of a docker config that hold or route credentials. A scoped config carries none of them over:
#: a `credsStore` or `credHelpers` entry would send the scoped login to a store OUTSIDE the scope.
_CREDENTIAL_KEYS = ("auths", "credsStore", "credHelpers")


@contextmanager
def scoped_credentials() -> Iterator[Path]:
    """A docker config that lives exactly as long as the block: every login inside it lands there (si#443).

    WHY. A release logged in with the job's GITHUB_TOKEN into the runner's OWN config - `$DOCKER_CONFIG`,
    else `~/.docker` - and never out. The token expires with the job, and GHCR answers a pull that carries
    a credential it rejects with `error from registry: denied` instead of falling back to anonymous. So
    one release left every later job on that runner unable to pull a PUBLIC image (firn, ghr-7). Measured:
    a stale ghcr.io auth in a throwaway config turns `docker pull ghcr.io/marcozwyssig/simplon:v0.30.0`
    into exactly that error, and an empty config pulls it.

    A SCOPE AND NOT A `docker logout`, because a logout also removes a login the operator made themselves.
    The scope points `DOCKER_CONFIG` at a temporary directory, which every client this module drives
    reads: docker, and oras 1.3.4, measured against a local `registry:2` with htpasswd - its login was
    written to the scoped file, `~/.docker` was untouched, and a push without the scope was refused.

    The caller's own settings come along (proxies, plugin directories), and its credentials do not. Its
    `cli-plugins` directory is added to `cliPluginsExtraDirs`, because that directory is found through
    the config directory and a plugin installed per user (buildx) would otherwise vanish for the block.
    The environment is restored and the directory removed on every way out, a failure included.

    THE CALLER'S BUILDX BUILDERS COME ALONG TOO (si#1235). buildx keeps its builder instances under
    `$DOCKER_CONFIG/buildx` unless `BUILDX_CONFIG` says otherwise, so inside a bare scope `docker buildx bake
    --builder simplon` answered `no builder "simplon" found` (measured, buildx 0.39.1). `BUILDX_CONFIG` is pointed
    at the caller's own buildx directory for the block, unless the caller set it already (to a non-empty value). That directory holds
    builder instances and no credential: a bake reads its registry login from `DOCKER_CONFIG`, measured by an
    anonymous bake of a private ghcr.io `FROM` answering 401 with the same `BUILDX_CONFIG`.
    """
    previous = os.environ.get("DOCKER_CONFIG")
    previous_buildx = os.environ.get("BUILDX_CONFIG")
    derive_buildx = not previous_buildx      # si#1235: an empty BUILDX_CONFIG is unset to buildx too
    original = Path(previous) if previous else Path.home() / ".docker"
    try:
        config = json.loads((original / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config = {}
    kept = {key: value for key, value in (config if isinstance(config, dict) else {}).items()
            if key not in _CREDENTIAL_KEYS}
    if (original / "cli-plugins").is_dir():
        kept["cliPluginsExtraDirs"] = [*kept.get("cliPluginsExtraDirs", []), str(original / "cli-plugins")]
    scratch = Path(tempfile.mkdtemp(prefix="simplon-docker-config-"))
    try:
        (scratch / "config.json").write_text(json.dumps(kept, indent=2) + "\n", encoding="utf-8")
        os.environ["DOCKER_CONFIG"] = str(scratch)
        if derive_buildx:
            os.environ["BUILDX_CONFIG"] = str(original / "buildx")
        yield scratch
    finally:
        if previous is None:
            os.environ.pop("DOCKER_CONFIG", None)
        else:
            os.environ["DOCKER_CONFIG"] = previous
        if derive_buildx:
            if previous_buildx is None:
                os.environ.pop("BUILDX_CONFIG", None)
            else:
                os.environ["BUILDX_CONFIG"] = previous_buildx
        shutil.rmtree(scratch, ignore_errors=True)


def login(registry: str, *, username: str = "") -> None:
    """Log in to the registry that `registry` names, for ORAS - the artifact side of this module."""
    require_oras()
    _login(["oras", "login"], registry, username)


def docker_login(registry: str, *, username: str = "", secret: str = "",
                 scopes: Sequence[str] = PACKAGE_SCOPES) -> None:
    """Log in to the registry that `registry` names, for the DOCKER client.

    WHY A SECOND LOGIN, STATED FROM A MEASUREMENT RATHER THAN FROM THE OBVIOUS GUESS. The obvious guess
    is that the two clients keep separate credential stores. They do not: oras 1.3.4 writes into
    `~/.docker/config.json`, and a `docker push` after nothing but an `oras login` succeeds - measured
    against a local `registry:2` with htpasswd, where the same push without any login answers `no basic
    auth credentials`. So `login()` would in fact have worked, and this exists for two other reasons.

    First, THE CLIENT THAT PUBLISHES IS THE CLIENT THAT AUTHENTICATES. `docker push` is what puts the
    image in the registry, and a release step whose only credential line said "oras login to ghcr.io
    failed" would name a tool the operator never asked for and cannot see in the command they ran.

    Second, the shared file is oras's DEFAULT, which is oras's business and not a promise to this kernel:
    it is a property of a pinned version and of a host with no credential helper configured, and an image
    publish that silently depended on it would break with a 401 naming the wrong tool the day either
    changes.

    What the two DO share is everything this module exists for - where the token comes from, that it
    never touches argv, and that a rejection names `gh auth refresh -h github.com -s read:packages,
    write:packages` - which is why they share a body and only the executable differs.

    The caller gates docker's presence (`simplon.adapters.docker.ensure_docker`) and checks that the registry is
    GitHub's (`is_github_packages`) before handing a GitHub token to it; this reports what the client
    said, it decides neither.
    """
    _login(["docker", "login"], registry, username, secret=secret, scopes=scopes)


def push(reference_: str, file_path: str, media_type: str) -> None:
    """Push one file as an OCI artifact.

    Run from the file's OWN directory, because oras records the path it is GIVEN as the artifact's
    name: pushing an absolute path bakes the builder's directory layout into the manifest, and a
    consumer then pulls a file named after someone else's machine.
    """
    require_oras()
    directory, filename = os.path.split(os.path.abspath(file_path))
    if not os.path.isfile(file_path):
        raise PackageError(f"nothing to push: {file_path} does not exist")

    log.info(f"pushing {filename} to {reference_}")
    rc = run.stream(["oras", "push", reference_, f"{filename}:{media_type}"], cwd=directory)
    if rc != 0:
        raise PackageError(f"oras push {reference_} failed (rc={rc})\n" + scope_advice())


def pull(reference_: str, destination: str) -> None:
    """Pull an artifact into `destination`, which must already exist."""
    require_oras()
    log.info(f"pulling {reference_}")
    rc = run.stream(["oras", "pull", reference_, "-o", destination])
    if rc != 0:
        raise PackageError(f"oras pull {reference_} failed (rc={rc})\n" + scope_advice())


def tags(registry: str, repository: str) -> list:
    """Every tag in a package repository.

    A failure here has TWO causes that need different fixes, so the message names both: a token without
    the package scopes, or a package that has not granted the calling repository access. GHCR does not
    grant that across repositories in one account automatically, and only the first cause is guessable
    from the error text.
    """
    require_oras()
    result = run.run(["oras", "repo", "tags", f"{registry.rstrip('/')}/{repository.strip('/')}"],
                     capture=True, timeout=limits.ORAS, terminal=False)
    if result.rc != 0:
        raise PackageError(
            f"could not list tags of {repository}: {result.err or result.out}\n"
            + scope_advice() + "\n"
            "If the scopes are right, the package has to grant this repository read access - GHCR "
            "does not do that across repositories in one account automatically.")
    return result.out.split()


# --- a DIRECTORY as an artifact ---------------------------------------------------------------------
#
# `push` and `pull` move a FILE, which is the registry's own shape. What products actually publish is
# usually a DIRECTORY - a p2 update site, a rendered website, a folder of jars - so each of them zipped
# it first, pulled and unzipped on the way back, and answered "which of these files is the archive"
# themselves. That is the same six lines in every product and one place they can each get subtly
# different, which is the argument this module was created with.


def push_directory(reference_: str, directory: Path | str, media_type: str,
                   *, archive_dir: Path | None = None, archive_name: str = "") -> Path:
    """Zip `directory` and push the archive as an OCI artifact; returns the archive that was pushed.

    THE NAME IS THE PUBLISHER'S TO CHOOSE, because the name is what a consumer sees after pulling. The
    default is the directory's own - `site/` becomes `site.zip` - which is honest for a directory whose
    name says what it holds and useless for one called `build-out/site`, where it says only where the
    publisher happened to build it. `archive_name` lets the product say what the thing IS; `.zip` is
    added if it is not already there, so a manifest may spell it either way.
    """
    source = Path(directory)
    if not source.is_dir():
        raise PackageError(f"nothing to publish: {source} is not a directory")
    target_dir = Path(archive_dir) if archive_dir else source.parent
    target_dir.mkdir(parents=True, exist_ok=True)
    chosen = archive_name or source.name
    archive = target_dir / (chosen if chosen.endswith(".zip") else f"{chosen}.zip")
    # Rebuilt every time: the archive IS the directory, and a stale one would publish one version's
    # number over another version's content.
    archive.unlink(missing_ok=True)
    shutil.make_archive(str(archive)[: -len(".zip")], "zip", source)
    push(reference_, str(archive), media_type)
    return archive


def fetch_directory(reference_: str, destination: Path | str) -> Path:
    """Pull an artifact published with `push_directory` and unpack it into `destination`.

    The pulled archive's name is the publisher's business, not the consumer's, so this finds it rather
    than making the caller guess: exactly one zip is expected, and anything else is said out loud.
    """
    target = Path(destination)
    target.mkdir(parents=True, exist_ok=True)
    scratch = target / ".pull"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    try:
        pull(reference_, str(scratch))
        archives = sorted(scratch.glob("*.zip"))
        if len(archives) != 1:
            raise PackageError(
                f"expected exactly one archive in {reference_}, found "
                f"{[a.name for a in archives] or 'none'}")
        with zipfile.ZipFile(archives[0]) as content:
            content.extractall(target)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return target
