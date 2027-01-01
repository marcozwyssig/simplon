"""Docker CLI gate + opt-in static bootstrap (netctl#477, kernel-extracted netctl#649).

Every docker-consuming command funnels through ensure_docker(): with docker on PATH it is a no-op;
without it, it dies naming the fixes - UNLESS DELIVERY_DOCKER_BOOTSTRAP=1, which fetches the pinned
STATIC docker CLI (client binary only, never the engine, no root needed) into <root>/build/tools/bin
and prepends it to this process' PATH. Built for ephemeral CI runner containers running
docker-outside-of-docker: the host mounts /var/run/docker.sock, the container only needs the client.

The bootstrap is an explicit opt-in flag ON PURPOSE (default off): host mutations belong in the
product's `install` command, which provisions the full engine on a real host. A product's ci.yml sets
the flag for its self-hosted runner, where the socket-mount shape is intended.

Product-agnostic: the repo root and the product name (for the install hint) come from the registered
`simplon.manifest.context`, so a product reuses this gate unchanged - "gleiche Maschine, anderer Katalog". Two do
today, and the pair is measured rather than assumed (#51): netctl (`orchestrator.lab`,
`orchestrator.tooling`) and asbundle (`orchestrator.container`).
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import signal
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from simplon.manifest import context
from simplon.adapters import fetch
from simplon.adapters import host as host_mod
from simplon.kernel import limits, log
from simplon.adapters import tools
from simplon.kernel.run import Result, run

# Pinned static-CLI release (download.docker.com/linux/static/stable); bump the version AND the digests
# together, deliberately.
DOCKER_CLI_VERSION = "29.6.1"
# platform.machine() spellings -> docker's static-download arch directory names.
_ARCHES = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}
# The sha256 of each pinned bundle (si#668). Source: measured, by downloading docker-29.6.1.tgz from
# download.docker.com/linux/static/stable/<arch>/ on 2026-11-17. Docker publishes no checksum file
# beside the static bundles (`<bundle>.sha256` answers 404), so the measurement is the only source.
_STATIC_CLI_SHA256 = {
    "x86_64": "b0df4a43a98d7ecb708acbdb5a34a3416e13b6e39bcbbdf296f51f0f3442b29f",
    "aarch64": "917a4bb83565bcacb38c430f08daae8b59db3256331ac23f22394f0542509881",
}

# Docker's engine install script, PINNED (si#668). This used to be `curl -fsSL https://get.docker.com
# | sh`: unpinned, unchecked, and outside fetch's https-only redirect rule. get.docker.com serves
# install.sh from the head of docker/docker-install; this is the same file at one commit, checked against
# its sha256 before it runs, and run as a file rather than from a pipe. Measured 2026-11-17: the file
# served by get.docker.com and the raw file at this commit differ in one line only, SCRIPT_COMMIT_SHA,
# which the served copy has filled in and the raw copy leaves as a placeholder; the script only prints
# it. Source of the digest: measured, by downloading ENGINE_INSTALL_URL on 2026-11-17. Bump the commit
# and the digest together, deliberately.
ENGINE_INSTALL_COMMIT = "8ad27bd3ac871feabe62f1d926c4067800c1732f"  # 2026-11-06
ENGINE_INSTALL_SHA256 = "77f623a9f23857ebc45a50e37696fc406e3a60bda4ef17399444f792ecf8895d"
ENGINE_INSTALL_URL = (f"https://raw.githubusercontent.com/docker/docker-install/{ENGINE_INSTALL_COMMIT}"
                      f"/install.sh")
# Kernel-namespaced opt-in toggle (the DELIVERY_* namespace, netctl#592); a product's ci.yml sets it.
DOCKER_BOOTSTRAP_ENV = "DELIVERY_DOCKER_BOOTSTRAP"


def bootstrap_enabled() -> bool:
    """True iff the operator opted into the static-CLI bootstrap (DELIVERY_DOCKER_BOOTSTRAP=1)."""
    return os.environ.get(DOCKER_BOOTSTRAP_ENV, "0") == "1"


def static_cli_url(machine: str, version: str = DOCKER_CLI_VERSION) -> str:
    """The pinned static-bundle URL for a platform.machine() string. Pure (unit-tested); dies on an
    architecture docker does not publish static binaries for."""
    arch = _ARCHES.get(machine.lower())
    if arch is None:
        log.die(f"docker bootstrap: no static docker CLI for architecture '{machine}'")
    return f"https://download.docker.com/linux/static/stable/{arch}/docker-{version}.tgz"


def static_cli_sha256(machine: str) -> str:
    """The pinned sha256 of the static bundle for a platform.machine() string. Pure; dies like
    `static_cli_url` on an architecture docker does not publish static binaries for."""
    arch = _ARCHES.get(machine.lower())
    if arch is None:
        log.die(f"docker bootstrap: no static docker CLI for architecture '{machine}'")
    return _STATIC_CLI_SHA256[arch]


def run_engine_installer(*, sudo: bool) -> Result:
    """Run Docker's pinned engine install script (`sudo -E sh <script>` when `sudo`), and return its result.

    Raises `fetch.DownloadError`, having run nothing, when the script cannot be fetched or is not the
    pinned file. The caller says what that means for its own command.
    """
    with tempfile.TemporaryDirectory() as scratch:
        script = Path(scratch) / "install.sh"
        fetch.download(ENGINE_INSTALL_URL, script, label="Docker install.sh", sha256=ENGINE_INSTALL_SHA256)
        return run([*(["sudo", "-E"] if sudo else []), "sh", str(script)], capture=False)


def tools_bin() -> Path:
    """Product-owned tool directory the bootstrap installs into (wiped by `clean` with build/).

    The convention itself lives in simplon.adapters.tools, shared with the oras gate: two bootstraps answering
    "where does a fetched binary go" separately is one of them drifting later.
    """
    return tools.bin_dir()


def _fetch_static_cli(dest: Path) -> None:
    """Download the pinned bundle and extract ONLY the client binary to dest (the bundle also carries
    the engine binaries, which are useless in a container and stay out of the tool dir)."""
    machine = platform.machine()
    url = static_cli_url(machine)
    log.info(f"docker missing; fetching the static docker CLI {DOCKER_CLI_VERSION} "
             f"(client only, no root; the daemon must come from the host's socket)")
    dest.parent.mkdir(parents=True, exist_ok=True)
    bundle = dest.parent / "docker.tgz"
    try:
        fetch.download(url, bundle, label=f"docker CLI {DOCKER_CLI_VERSION}",
                       sha256=static_cli_sha256(machine))
    except fetch.DownloadError as exc:
        log.die(f"docker bootstrap: {exc}")
    try:
        with tarfile.open(bundle) as tar:
            member = tar.getmember("docker/docker")
            member.name = dest.name
            tar.extract(member, dest.parent)
    finally:
        bundle.unlink(missing_ok=True)
    dest.chmod(0o755)


def _daemon_reachable() -> bool:
    """One cheap `docker version` probe; separated for unit-testability.

    AN OSError IS "NOT REACHABLE" AND NOT A TRACEBACK, which cost a measurement to find. On a CI runner
    (ghr-8, 2026-09-16) a file named `docker` sat on PATH that `shutil.which` accepted - it checks the
    permission bits - and that the kernel could not execute: `PermissionError: [Errno 13] Permission
    denied: 'docker'`, the signature of a binary on a `noexec` mount. Every caller here is asking a
    yes/no question, and the honest answer to "can I reach the daemon" on such a host is no.

    Letting it propagate was worse than useless: it came out of `ensure_docker`, the one function in
    this module whose entire purpose is to die naming the fixes, as a bare traceback naming none of
    them. A third state that crashes the function that exists to classify states is this repository's
    recurring defect wearing the module's own clothes. Since si#653 `run` returns such a start as a
    Result with `not_started`, whose `ok` is false, so the catch this needed is gone.
    """
    return run(["docker", "version"]).ok


def reachable() -> bool:
    """Whether the client reaches a daemon, for a caller that puts the diagnosis in its own words (si#1333)."""
    return _daemon_reachable()


def _sudo_prefix() -> list | None:
    """The privilege prefix for host mutations: [] when already root, ["sudo", "-n"] when
    passwordless sudo answers, None when this process has no way to escalate."""
    if os.getuid() == 0:
        return []
    if run(["sudo", "-n", "true"]).ok:
        return ["sudo", "-n"]
    return None


def _invoking_user() -> str:
    """The account this process runs as - the one a docker group membership has to name."""
    import pwd
    return pwd.getpwuid(os.getuid()).pw_name


def _join_docker_group(pfx: list) -> None:
    """Put the invoking user in the `docker` group, which is what OWNS the socket (root:docker 660).

    This is the DURABLE half of docker access, and si#87 moved it here from the failure path. It belongs
    to the install for two reasons. The install is the one moment privilege is known to be present and
    the state is being created from scratch; and `get.docker.com` creates the group but puts nobody in
    it, so without this step a fresh host has an EMPTY docker group and every non-root caller is locked
    out. Measured on three CI hosts: `getent group docker` -> `docker:x:991:`.

    root is skipped deliberately: it reaches the socket by being root, and the group exists precisely
    for those who are not.
    """
    run([*pfx, "groupadd", "-f", "docker"])
    user = _invoking_user()
    if user == "root":
        return
    run([*pfx, "usermod", "-aG", "docker", user])
    log.info(f"added {user} to the docker group; a LONG-LIVED service (a CI runner agent) must be "
             "restarted before it takes effect - a process inherits its groups at start")


def _install_engine(pfx: list) -> None:
    """Install the docker ENGINE via Docker's pinned install script (#488; si#668 pinned it and stopped
    piping it into a shell), enable+start the service, and establish the group
    membership that makes the socket reachable afterwards (si#87). Needs root/sudo.

    A STEP THAT FAILS IS SAID, not swallowed (si#1141). The caller falls back to the static client when no
    `docker` came out of this, and the daemon question after it is answered by a probe; without these
    warnings the run would end on "no daemon reachable" and never say that the install script or the
    service start was where it went wrong."""
    log.info("docker missing; installing the engine with Docker's pinned install script "
             "(root/sudo available)")
    try:
        installed = run_engine_installer(sudo=bool(pfx))
    except fetch.DownloadError as exc:
        log.die(f"docker bootstrap: {exc} Nothing was run.")
    if not installed.ok:
        # Still started and joined below: a script can fail after the packages went in, and a group join or a
        # service start on a host without the engine fails harmlessly and says so.
        log.warn(f"docker bootstrap: Docker's install script failed (rc {installed.rc}; its output is above), "
                 "so the engine may not be installed")
    started = run([*pfx, "systemctl", "enable", "--now", "docker"])
    if not started.ok:
        log.warn(f"docker bootstrap: the engine is installed, but `systemctl enable --now docker` failed "
                 f"(rc {started.rc}): {(started.err or started.out or '').strip() or 'no output'}. A host "
                 "without systemd (a container) has to start dockerd itself")
    _join_docker_group(pfx)


def _grant_socket_access(pfx: list) -> None:
    """Make the socket usable by THIS process, which cannot change its own groups any more (#488).

    A BRIDGE, not the fix - si#87 corrected the emphasis, because the emphasis was doing damage. The
    durable half is the group membership, established at install time by `_join_docker_group`; the ACL
    below (chmod 666 where setfacl is missing) only covers the running process, and the socket is
    recreated with default modes on the next daemon restart. Because the ACL works INSTANTLY, it used to
    hide the fact that the membership had not reached a long-lived caller at all: three CI hosts ran
    green for months on a permissive socket left behind by an earlier run, then failed at three
    unrelated moments when their daemons restarted.

    The membership is (re)established here too, so a host whose engine predates si#87 still gets it.
    """
    sock = _chmod_target()
    if sock is None:
        return
    resolved = _socket_path()
    # The same socket may be spelled two ways (/var/run is a link to /run on most Linux hosts), and a
    # rootful host must not lose its grant over the spelling: compare where the paths really lead.
    if resolved is not None and os.path.realpath(resolved) != os.path.realpath(sock):
        log.warn(f"the active docker context names {resolved}; simplon opens up only the system socket "
                 f"({sock}) or an explicit DOCKER_HOST, so it changes nothing on {resolved} (si#564)")
        return
    _join_docker_group(pfx)
    if not run([*pfx, "setfacl", "--modify", f"user:{os.getuid()}:rw", str(sock)]).ok:
        log.warn(f"setfacl unavailable; falling back to chmod 666 on {sock}")
        run([*pfx, "chmod", "666", str(sock)])


def bootstrap_here() -> bool:
    """True iff the bootstrap may act on this host: the flag is set and the host is Linux, the one system
    the engine install script and the static client are for."""
    return bootstrap_enabled() and platform.system() == "Linux"


def way_out() -> str:
    """The way out for a host with no docker and no bootstrap to bring it: the flag unset, or set on a host the
    bootstrap does not serve (si#1141: the flag's own advice must not be given to a host that set it)."""
    name = context.current().name
    if bootstrap_enabled():
        return (f"{DOCKER_BOOTSTRAP_ENV}=1 is set, but {name} provisions docker itself on Linux only and this "
                f"host is {platform.system()}: install docker, or Colima on macOS")
    return (f"./{name}.sh install provisions it; on a CI runner set {DOCKER_BOOTSTRAP_ENV}=1 to let {name} "
            "provision docker itself")


def ensure_docker() -> None:
    """The gate every docker-consuming command calls instead of a bare which() check. Without the
    bootstrap flag: no-op when docker is on PATH, die naming the fixes otherwise (unchanged for dev
    hosts - on macOS the daemon may legitimately come up later via colima). With
    DELIVERY_DOCKER_BOOTSTRAP=1 on Linux the gate makes docker WORK end to end (#477/#488): `provide_client`,
    then verify the daemon and self-fix what privileges allow (start the service, grant socket access)."""
    bootstrap = bootstrap_here()
    if shutil.which("docker") and not bootstrap:
        return
    if not bootstrap:
        log.die(f"missing required tool: docker ({way_out()})")
    provide_client()
    # Bootstrap mode verifies the daemon end to end and self-fixes what privileges allow.
    if _daemon_reachable():
        return
    pfx = _sudo_prefix()
    if pfx is not None:
        run([*pfx, "systemctl", "enable", "--now", "docker"])
        sock = _socket_path()
        if sock is not None and sock.exists() and not os.access(sock, os.W_OK):
            _grant_socket_access(pfx)
        if _daemon_reachable():
            return
    log.die(unreachable())


def provide_client() -> None:
    """The CLIENT half of the bootstrap (DELIVERY_DOCKER_BOOTSTRAP=1 on Linux; the caller asks `bootstrap_here`):
    when no `docker` is on PATH, install the engine with root/sudo, else fetch the static client. A no-op when
    docker is there; dies naming why when no client could be had.

    IT DOES NOT TOUCH DAEMON ACCESS, and `runner:docker-preflight` (si#1141) calls this half alone for that
    reason: Marco decided 2026-12-13, after the review measured that the whole gate - `systemctl`, `groupadd`,
    `usermod`, `setfacl` - turned the preflight green on a socket that refused the runner's process, which is
    exactly the si#623/si#87 class the preflight exists to show. The self-fix stays in `ensure_docker`, for the
    steps after it."""
    if shutil.which("docker"):
        return
    pfx = _sudo_prefix()
    if pfx is not None:
        _install_engine(pfx)
    else:
        log.info("docker bootstrap: no root and no passwordless sudo here, so the engine cannot be "
                 "installed; the static client is all this host can be given")
    if not shutil.which("docker"):
        # Unprivileged (or the engine install failed): the static CLIENT still enables the
        # docker-outside-of-docker shape where a daemon socket is provided by the host.
        cli = tools_bin() / "docker"
        if not cli.is_file():
            _fetch_static_cli(cli)
        tools.prepend_to_path(cli.parent)
    if shutil.which("docker") is None:
        log.die("docker bootstrap failed: no usable docker CLI after engine install / static fetch")


def unreachable() -> str:
    """The daemon-unreachable diagnosis, naming the exact socket gap: `ensure_docker`'s die, and
    `run_container`'s when the client could not reach the daemon (si#625)."""
    name = context.current().name
    return (f"docker CLI present but no daemon is reachable (socket: {_socket_state()}). Install the "
            f"engine (./{name}.sh install / get.docker.com, or give the runner user NOPASSWD sudo so "
            f"{name} can), or on a container runner mount the host socket: "
            "-v /var/run/docker.sock:/var/run/docker.sock (plus --group-add its gid)")


#: A docker tag: what may follow the ':' in an image reference. Used to reject the EMPTY tag ('hugo:',
#: 'hugo::'), which reads as pinned to a careless eye and is not.
_TAG_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}\Z")
#: A content digest ('sha256:<hex>'): the strongest pin there is.
_DIGEST_RE = re.compile(r"[A-Za-z0-9]+(?:[.+_-][A-Za-z0-9]+)*:[A-Fa-f0-9]{32,}\Z")


def pinned_image(image: str, where: str, *, hint: str = "") -> str:
    """Refuse an image reference that does not name a version, and hand back the reference when it does.

    THE RULE. A build that renders something different depending on when it ran is not a build. An
    untagged reference means ':latest', and ':latest' means the same command runs something else
    tomorrow - so an untagged reference, an empty tag ('hugo:', 'hugo::', which read as pinned to a
    careless eye) and the literal 'latest' are all refused. A tag or a digest passes; a digest is the
    strongest form of the same statement.

    WHY IT LIVES HERE, in the module about running containers, rather than beside any one caller
    (si#47). It started in `tasks.site`, where it refused a PRODUCT's manifest image with a paragraph of
    reasons - while the kernel itself handed docker two references that would not have survived it, and
    `tasks.docs` demanded only that a tag be DECLARED, letting `doctoolchain_version: latest` through.
    A rule the kernel argues for and does not keep is a rule the next reader believes less, whatever the
    risk of the particular image. So there is now one gate and every image goes through it: the two the
    manifest declares (`site:` image, `doctoolchain_version`) and the ones the kernel names ITSELF, which
    are validated where they are declared, at import. That is the shape si#34 used for coordinate
    placement - the check runs over the MERGED tree, so the catalogue's own placements are held to it too.

    The registry is split off by docker's OWN rule, which needs BOTH halves: a first component is a host
    when it carries a '.' or a ':' AND a '/' follows it, or when it is 'localhost'. That is what keeps a
    private registry with a port (`registry.example:5000/hugo:0.148.2`) from being read as a tagged image
    - and, just as important, what keeps `my.image:1.0` from being read as a registry. Without a slash
    there is no registry, dot or no dot; docker reads such a reference as an image with a tag, and so does
    this. `registry.example:5000` alone therefore passes as image `registry.example` tag `5000`, which is
    what docker itself would do with it: nothing here can tell that port from a version without guessing,
    and guessing costs valid references.

    `hint` is the caller's, because the caller knows what the reader has to EDIT. A manifest key that
    holds a whole reference wants the default; one that holds a bare tag - `doctoolchain_version` - does
    not, and telling its author to write 'hugomods/hugo:exts-0.148.2' into it would be a message that
    sends them the wrong way with total confidence.
    """
    hint = hint or "pin it as '<image>:<tag>' (e.g. 'hugomods/hugo:exts-0.148.2'), or by digest"
    name, at, digest = image.partition("@")
    if at:
        if not name or not _DIGEST_RE.match(digest):
            raise ValueError(f"{where}: 'image' carries a broken digest in '{image}'; {hint}")
        return image
    parts = image.split("/")
    # A registry needs a '/' after it - `len(parts) > 1` IS that condition, and it is the half that stops
    # `my.image:1.0` from being mistaken for a host.
    registry = len(parts) > 1 and ("." in parts[0] or ":" in parts[0] or parts[0] == "localhost")
    remainder = "/".join(parts[1:]) if registry else image
    repo, colon, tag = remainder.rpartition(":")
    if not colon:
        raise ValueError(f"{where}: 'image' must pin a version ('<image>:<tag>'), got '{image}' "
                         f"- an untagged image means ':latest', which moves under the build; {hint}")
    if not repo or not _TAG_RE.match(tag):
        raise ValueError(f"{where}: 'image' has no usable tag in '{image}'; {hint}")
    if tag == "latest":
        raise ValueError(f"{where}: 'image' must pin a version, not the moving tag 'latest' "
                         f"(got '{image}') - a build whose output depends on when it ran is not a "
                         f"build; {hint}")
    return image


#: The three spellings of Docker Hub a manifest may carry. The CLI stores the Hub credential under none
#: of them - see `has_stored_login`.
_HUB_HOSTS: frozenset = frozenset({"docker.io", "index.docker.io", "registry-1.docker.io"})


def _hostname(value: str) -> str:
    """docker's own ConvertToHostname, which is how the CLI compares a registry against a config key:
    drop the scheme, keep everything up to the first '/'. Pure.

    Both sides need it because both sides are written by different hands. A manifest says `docker.io`
    or `registry.example.com:5000`; the config file may carry `https://index.docker.io/v1/` (what the
    CLI writes for the Hub) or a bare host (what it writes for everything else).
    """
    bare = value.removeprefix("https://").removeprefix("http://")
    name = bare.split("/", 1)[0].lower()
    return "index.docker.io" if name in _HUB_HOSTS else name


def has_stored_login(host: str) -> bool:
    """Whether the docker CLI already holds a credential for `host` - asked BEFORE a push to a registry
    this kernel mints no token for (si#200).

    WHY IT IS ASKED AT ALL. `simplon.tasks.image` logs in for GitHub Packages and for nothing else, and
    `githubpackages.is_github_packages` is the reason: a GitHub token must not be handed to whatever host
    a YAML file names. So for every other registry - Docker Hub included - the credential is the one the
    operator stored with `docker login`, and the kernel's whole contribution is to notice that there is
    none. Without this the release attempts the push and the operator reads docker's own answer, `denied:
    requested access to the resource is denied`, which names no host, no account and no fix. A refusal
    that names the registry it was about to push to and the one command that authorises it is worth the
    thirty lines.

    WHAT IS ASKED, AND WHAT CANNOT BE. `$DOCKER_CONFIG/config.json`, else `~/.docker/config.json`, which
    is the only file the CLI reads. Three answers count as a credential, and only the first is a secret:

      * an entry under `auths` - what a plain `docker login` writes;
      * an entry under `credHelpers` for this host - the secret is in the helper, and the file names it;
      * a global `credsStore`, where every credential lives in a helper and the file says nothing about
        WHICH hosts it holds. That is unknowable from here, so it counts as yes: a check that refused on
        a guess would stop a working publish, which is worse than the message it was meant to improve.

    A file that cannot be parsed is the same kind of silence and gets the same answer. A file that is not
    there at all is not silence: the CLI reads no other, so there is nowhere a credential could be.

    DOCKER HUB IS THE CASE THAT MAKES THE NORMALISATION LOAD-BEARING. `docker login docker.io` does not
    store `docker.io`; it stores docker's IndexServer constant, `https://index.docker.io/v1/`, so a check
    comparing host names would answer no for the one registry si#200 exists to push to. This could not be
    measured on the machine that wrote it - there is no Hub account here (the pushes were measured against
    a local `registry:2`, which stores the plain `localhost:5000`) - so it is taken from docker's own
    constant rather than from an observation, and `_hostname` folds all three Hub spellings onto it.
    """
    root = os.environ.get("DOCKER_CONFIG") or (Path.home() / ".docker")
    path = Path(root) / "config.json"
    if not path.is_file():
        return False
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    if not isinstance(config, dict):
        return True
    if config.get("credsStore"):
        return True
    wanted = _hostname(host)
    for section in ("auths", "credHelpers"):
        stored = config.get(section)
        if isinstance(stored, dict) and any(_hostname(str(key)) == wanted for key in stored):
            return True
    return False


def not_owned(tops: Iterable[Path]) -> list[Path]:
    """Every existing entry under `tops` that the caller does not OWN, first one first (si#319).

    OWNERSHIP AND NOT WRITABILITY, and the difference is the whole reason this exists. si#78 asked
    `os.access(W_OK)` - can this process write here - which is the right question for a tool that only
    reads and writes files. It is the wrong one for a tool that calls `chmod`, which POSIX allows only to
    a file's owner: a directory at mode 777 belonging to somebody else is writable by everyone and
    chmod-able by no-one else. Measured as a non-owner against exactly such a directory: `os.access`
    True, writing a file fine, `chmod 700` -> `PermissionError [Errno 1] Operation not permitted`. That
    sentence is what a consumer's gradle died on, one `chmod` into its daemon registry, in a tree si#78's
    check would have called clean.

    WALKS rather than stats the tops, for si#78's own reason: after a root run and a `--user` run the
    mixture is real - the top belongs to the caller and something under it belongs to root - and a
    shallow look calls that tree fine.

    ASKS THE LINK, NOT WHAT IT POINTS AT (si#1068). A unit test's venv was built under `build/` on the
    host, and its `bin/python` links to the host interpreter, which root owns. `stat` followed that link
    and reported root, so every containerised gate after the unit tests in one job refused a tree the caller
    owned entirely. The link is the caller's to remove; its target is not in the tree. `lstat` also sees
    a link that somebody else left pointing nowhere, which `stat` could not look at and passed over.
    A TOP is the exception and is followed: it is a bind source, docker resolves a linked one, and the
    target is what the container writes into.

    Empty on a host with no uid concept: the mount carries no ownership to get wrong there, which is the
    same reason `user_args` hands over nothing.
    """
    if not hasattr(os, "getuid"):
        return []
    mine = os.getuid()
    found: list[Path] = []
    for top in tops:
        if not top.exists():
            continue
        for path in (top, *sorted(top.rglob("*"))):
            try:
                if (path.stat() if path == top else path.lstat()).st_uid != mine:
                    found.append(path)
            except OSError:
                # A path that cannot be stat'ed at all is somebody else's problem to report: this
                # function answers about ownership, and "I could not look" is not an ownership fact.
                continue
    return found


def ownership_fault(tops: Iterable[Path], root: Path) -> str:
    """The sentence to print when a containerised run must not start, or '' when the tree is the
    caller's (si#319).

    ONE MESSAGE IN ONE PLACE, for the reason `user_args` gives about itself: a convention restated in
    five command bodies is a convention that drifts in one of them. It names the count, the first offender
    and the way out, because "permission denied" is what the tool would have said and that is the message
    this one exists to replace.
    """
    spoiled = not_owned(tops)
    if not spoiled:
        return ""
    who = f"uid {os.getuid()}" if hasattr(os, "getuid") else "this user"
    first = spoiled[0]
    shown = first.relative_to(root) if first.is_relative_to(root) else first
    return (f"{len(spoiled)} entr{'y' if len(spoiled) == 1 else 'ies'} under "
            f"{', '.join(sorted({str(top.relative_to(root)) if top.is_relative_to(root) else str(top) for top in tops}))}"
            f"/ are not owned by {who} - first: {shown}. An earlier container that ran without --user "
            f"left them, and a tool that chmods its own state (gradle does, on every run) dies there "
            f"with \"Operation not permitted\" however writable they look. Remove that tree - it is a "
            f"build output, and it takes a root shell - then run this again.")


def user_args() -> list[str]:
    """``--user uid:gid`` for a container that WRITES into a bind-mounted directory, and an empty list
    on a host with no uid concept (Windows, where the mount carries no ownership to get wrong).

    THE RULE, LEARNED TWICE. A bind mount hands the container the host's inodes, so whatever uid the
    image happens to run as is the uid that ends up owning the output. Both directions hurt, and both
    have been measured rather than assumed:

      - an image running as a NON-ROOT uid that is not the caller's cannot create anything in the
        mounted directory at all. `frankescobar/allure-docker-service` runs as uid 1000 against a host
        uid of 5015237, and allure died with `java.nio.file.AccessDeniedException` (#6, fixed in 0.1.7);
      - an image running as ROOT succeeds and leaves ROOT-OWNED files behind, which the caller then
        cannot delete. Measured with `hugomods/hugo` (its default user is uid 0): the run wrote
        `build/website/index.html` as `0:0`, the caller's `rm -rf build` came back `Permission denied`,
        and even the SOURCE tree kept a root-owned `.hugo_build.lock` - enough to make the next run fail
        with `failed to acquire a build lock` even when that one passed `--user` correctly.

    Running the container AS THE CALLER is the fix that leaves the mount as it is: the files it writes
    are the ones the caller can read, wipe and archive afterwards. It lives here rather than beside
    either caller because a convention restated in two modules is a convention that drifts in one of
    them - the same reason `tools.bin_dir` exists.
    """
    if not hasattr(os, "getuid"):        # Windows: no uid mapping to hand over
        return []
    return ["--user", f"{os.getuid()}:{os.getgid()}"]


def _socket_path() -> Path | None:
    """The unix socket the docker CLI will talk to: DOCKER_HOST's unix path when set, else the active
    context's (si#564: a rootless daemon's, say), else the default socket; None for a non-unix DOCKER_HOST
    or context (tcp/ssh - nothing local to inspect). The one resolution is `host.docker_socket_path`."""
    found = None if os.environ.get("DOCKER_HOST") else host_mod.context_endpoint()
    path = host_mod.docker_socket_path(darwin=False, endpoint=found.endpoint if found else None)
    return Path(path) if path else None


def _chmod_target() -> Path | None:
    """The socket `_grant_socket_access` may open up under sudo: the system daemon's socket, or the path an
    operator named in a unix:// DOCKER_HOST. Never a socket named only by the active context (si#564) - a
    rootless or forwarded daemon's, under a user's home or runtime dir - which nobody asked to be made
    world-writable. None for a non-unix DOCKER_HOST."""
    explicit = os.environ.get("DOCKER_HOST", "")
    if explicit:
        return Path(explicit.removeprefix("unix://")) if explicit.startswith("unix://") else None
    return Path(host_mod.DEFAULT_SOCKET)


def _socket_state() -> str:
    """Name the exact docker-socket gap for the daemon-unreachable die: not mounted at all, mounted
    but not writable by this uid (the --group-add gap), or writable yet dead."""
    path = _socket_path()
    if path is None:
        if os.environ.get("DOCKER_HOST"):
            return f"DOCKER_HOST={os.environ['DOCKER_HOST']} (non-unix, cannot inspect)"
        found = host_mod.context_endpoint()
        return (f"the active docker context {found.name!r} at {found.endpoint} (non-unix, cannot inspect)"
                if found else "no local socket (non-unix endpoint, cannot inspect)")
    if not path.exists():
        return f"{path} NOT MOUNTED"
    if not os.access(path, os.W_OK):
        # BOTH SHAPES, because the cure differs and si#360 measured the wrong one being named: a runner
        # straight on the host lost the docker group on a reboot, and was told about `--group-add`.
        return (f"{path} mounted but NOT WRITABLE by uid {os.getuid()}: on a host runner, put its user in "
                f"the docker group - sudo <product>.sh support runner privileges <user> - and RESTART the runner "
                f"service, because a group is inherited at process start; on a container runner, missing "
                f"--group-add with the socket's gid")
    return f"{path} mounted and writable, but the daemon did not answer"


def socket_access_report() -> list[str]:
    """The facts a refused docker socket is diagnosed from, one per line, the way out last (si#623).

    Who this process is (uid, gid, groups), what the socket is (uid, gid, mode), which gids the kernel
    container was handed with `--group-add`, and the cure. Measured on ghr-8 on 2026-11-11: after a runner
    update the daemon answered `permission denied` and nothing said which of these four had moved, so the
    run spent thirty steps on symptoms.

    THE GROUP-ADD GIDS ARE READ, NOT REPEATED. Inside the kernel container (`DELIVERY_ROUTE=inside`) the
    launcher ran it with `--user uid:gid --group-add <socket gid>`, so every supplementary group that is not
    the primary one is what `--group-add` actually left - the fact, rather than the launcher's intention.
    On the host route nothing was group-added, and the line says so instead of staying silent.
    """
    uid, gid = os.getuid(), os.getgid()
    groups = sorted({gid, *os.getgroups()})
    lines = [f"this process: {_user_name(uid)} uid {uid}, gid {gid}, groups {', '.join(map(str, groups))}"]
    inside = os.environ.get("DELIVERY_ROUTE") == "inside"
    added = [g for g in groups if g != gid]
    lines.append(f"--group-add: {', '.join(map(str, added)) or 'none'} (the kernel container's supplementary "
                 "groups)" if inside else
                 "--group-add: none - the kernel runs on the host (venv route), as the runner's own user")
    path = _socket_path()
    if path is None or not path.exists():
        lines.append(f"way out: the socket is {_socket_state()}")
        return lines
    found = path.stat()
    mode = found.st_mode & 0o7777
    lines.append(f"socket: {path} uid {found.st_uid}, gid {found.st_gid}, mode {mode:04o}")
    if uid in (0, found.st_uid) or os.access(path, os.W_OK):
        lines.append(f"way out: the ids allow this process to write the socket ({_socket_state()}); look at "
                     "the daemon (`journalctl -u docker`) and at anything between this process and it")
    elif mode & 0o060 != 0o060:
        lines.append(f"way out: the socket's mode {mode:04o} gives its group no read-write, so no group "
                     "membership and no --group-add can reach it; restore 0660 (`SocketMode=` of "
                     "docker.socket) and restart docker")
    elif found.st_gid not in groups:
        where = ("the launcher stats the host's socket and passes its gid, so the socket mounted here is not "
                 "the one it saw, or its gid changed since" if inside else
                 "put the runner's user in that group")
        lines.append(f"way out: the socket's gid {found.st_gid} is not among this process's groups - {where}; "
                     f"{_socket_state()}")
    else:
        lines.append(f"way out: uid, groups and mode allow access, yet the socket refuses; {_socket_state()}")
    return lines


def _user_name(uid: int) -> str:
    """The account name for `uid`, or a placeholder: the kernel image has no passwd entry for a runner."""
    import pwd
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return "(no passwd entry here)"


#: The label every container the kernel starts through `run_container` carries, valued with the product.
#: A NAME finds one container; this finds every one a product left behind (si#409).
RUN_LABEL = "simplon.run"

#: The label carrying the instance id, set only when the caller resolved one - see `lifecycle_args`.
INSTANCE_LABEL = "simplon.instance"

#: How long removing an abandoned container may take before the unwind gives up on it. `docker rm -f`
#: is a SIGKILL and a removal, so this is generous; it runs on the exception path and after a timeout.
_REMOVE_GRACE = 30.0


def container_name(product: str) -> str:
    """A container name unique to ONE invocation: `simplon-<product>-<12 hex>` (si#409).

    Chosen by the kernel and not by docker, because the whole point is that the kernel can name the
    container it has to stop without asking the daemon which one it was - by the time it needs to, the
    client that knew may already be dead. The product is folded to the characters docker accepts in a
    name, so a product name never turns a run into `invalid container name`.
    """
    safe = re.sub(r"[^a-zA-Z0-9_.-]", "-", product) or "run"
    return f"simplon-{safe}-{uuid.uuid4().hex[:12]}"


#: What docker answered `machine_memory`, kept for the process; None while it has not.
_memory: int | None = None
_memory_lock = threading.Lock()
#: Whether this process has said that docker gave no answer in time.
_memory_said = False
#: How long docker may take to say it: it takes 40 ms, and steps side by side wait for the one that asks.
_MEMORY_LIMIT = 5.0
#: How long a docker that took longer is left alone, and `time.monotonic()` when it is asked again.
_MEMORY_PAUSE = 60.0
_memory_again = 0.0


def _aside(said: str) -> None:
    """A word about the run on STDERR: a container may be started before a command prints, and `manifest show`'s stdout is the YAML."""
    print(f"simplon: {said}", file=sys.stderr, flush=True)


def machine_memory() -> int:
    """The bytes a kernel-started container may use, or 0 for no limit (si#1428).

    Docker's machine may itself be a container (LXC). It then has less memory than its host, and a docker container on it is shown the
    host's: 96 GB on a machine of 12. Java then takes a quarter of that for its heap.

    DOCKER'S OWN `MemTotal` IS THE NUMBER: it is what the machine the daemon runs on has, so it stays right for a kernel in a container on
    the daemon's socket, where `/proc/meminfo` shows the host's too. The cgroup does not say it (`memory.max` is `max` there).

    `sysconf` asks Linux itself, past the file LXC puts in place of `/proc/meminfo`. When it knows of more memory than docker's machine
    has, a container would be shown more; when both are equal (an ordinary machine, a CI runner), nothing is set. The comparison means
    something only on one and the same Linux, so a docker on another one (Docker Desktop's VM, a remote docker) gets no limit.

    Docker is asked once per process, by one thread. ONLY AN ANSWER IS KEPT: a question that failed is no "nothing to limit", so the next
    container asks again. A docker that is not there is the run's own to name; one that is too slow is said here, once, and asked
    again after `_MEMORY_PAUSE`, so that not every container waits for it."""
    global _memory, _memory_again, _memory_said
    if sys.platform != "linux":
        return 0
    with _memory_lock:
        if _memory is not None:
            return _memory
        if time.monotonic() < _memory_again:
            return 0
        asked = run(["docker", "info", "--format", "{{.MemTotal}} {{.MemoryLimit}} {{.KernelVersion}}"], timeout=_MEMORY_LIMIT)
        if asked.timed_out:
            _memory_again = time.monotonic() + _MEMORY_PAUSE
        if asked.timed_out and not _memory_said:
            _memory_said = True
            _aside(f"docker did not say within {_MEMORY_LIMIT:g} s how much memory its machine has, so a container is started without a "
                   f"memory limit; it is asked again after {_MEMORY_PAUSE:g} s")
        if not asked.ok:
            return 0
        has, can, kernel = (*asked.out.split(), "", "", "")[:3]
        sees = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        _memory = int(has) if has.isdecimal() and int(has) < sees and kernel == platform.release() else 0
        if _memory and can != "true":
            _aside(f"docker cannot limit a container's memory here, so a container sees more than the {_memory // 2**20} MiB docker's "
                   f"machine has; give a Java tool its own `-Xmx`")
            _memory = 0
        return _memory


def lifecycle_args(name: str, product: str, instance: str = "") -> list[str]:
    """The `docker run` flags that make a kernel-started container STOPPABLE and FINDABLE (si#409).

    `--init` puts docker's init as PID 1, so a SIGINT or SIGTERM that does reach the container (the
    docker client forwards both when it receives them itself, as on a Ctrl-C at a terminal) reaches the
    tool. Without it PID 1 is the tool, and Linux drops a signal PID 1 installed no handler for.

    `--name` is what `run_container` stops on the way out. An empty `name` adds none: a caller that only
    READS the line (every `docker_argv` test) has no container to stop, and a name invented here would
    make two otherwise identical lines differ.

    The label is for the case no handler sees. SIGKILL cannot be caught, so a client killed that way
    leaves its container running however careful the unwind is; `docker ps --filter
    label=simplon.run=<product>` is what still finds it. The instance joins as a second label only when
    the caller resolved one - `toolchain:run` resolves it only for a cache volume (si#105), and inventing
    it here would refuse every fresh product on an `instance:` section it does not have.

    `--memory` is `machine_memory`'s, where it has one (si#1428). `--memory-swap -1` leaves swap as it is without a limit: alone,
    `--memory` limits it too, and a docker that cannot count swap warns at every start.
    """
    memory = machine_memory()
    return ["--init",
            *(["--memory", str(memory), "--memory-swap", "-1"] if memory else []),
            *(["--name", name] if name else []),
            "--label", f"{RUN_LABEL}={product}",
            *(["--label", f"{INSTANCE_LABEL}={instance}"] if instance else [])]


class _Terminated(BaseException):
    """SIGTERM, turned into an exception for the length of one `stopped_on_interrupt` so the unwind runs."""


def lifecycle(product: str | None = None, instance: str = "") -> tuple[str, list[str]]:
    """`(name, flags)` for ONE kernel-started container: a fresh `container_name` and the
    `lifecycle_args` that carry it (si#412). The name is what `stopped_on_interrupt` is then handed.

    `product` defaults to the registered product context's name, because every catalogue command runs inside
    one and the label is only worth having if it is the name a product filters by
    (`--filter label=simplon.run=<product>`). A caller with NO context - `allure.render_report` is handed a
    directory and nothing else, on purpose - gets an EMPTY value rather than a refusal: the container
    still carries the `simplon.run` key, which `--filter label=simplon.run` finds, and inventing a product
    name here would label it as somebody else's.
    """
    if product is None:
        try:
            product = context.current().name
        except RuntimeError:
            product = ""
    name = container_name(product)
    return name, lifecycle_args(name, product, instance)


def run_container(argv: list[str], name: str, *, capture: bool = False, timeout: float | None = None,
                  shown: Callable[[Result], str] = lambda result: result.err) -> Result:
    """`run(argv)` for a `docker run` line whose container is called `name`, inside
    `stopped_on_interrupt(name)` - see that for why (si#409). Returns the real Result.

    A RED RC IS ONLY THE TOOL'S IF THE DAEMON ANSWERED (si#625). A client that cannot reach the daemon
    exits 1, not 125 - measured on docker 29.9.3 against a socket the uid may not open and against one that
    is not there; 125 is what it says when the daemon answers with an error. So rc 1 alone cannot tell "the
    container never started" from a tool's own 1, and `build:model` named it firn's MODEL_ERROR (CI run
    42979640016). The rc does not carry the difference, so the daemon is asked: one `docker version` after
    a red run, none after a green one, and an unreachable daemon dies with `ensure_docker`'s diagnosis
    instead of handing the caller an rc that is not the tool's. What the client said is printed first, and it may
    hold the tool's own words when the daemon went away during the run: `shown` answers what of it a log may hold.

    A RUN PAST `timeout` IS STOPPED BY NAME (si#976): `run` kills only the client and returns `timed_out`
    (si#653), which would leave the container running, so it is removed here with `remove(name)` and the
    Result comes back with `timed_out` set. A removal that fails is said here, the container named with the
    command that removes it by hand: only this layer knows the name and whether the removal took. Its rc is the killed client's, not the tool's, and the caller
    names the limit instead of reading it as an exit code."""
    with stopped_on_interrupt(name):
        result = run(argv, capture=capture, timeout=timeout)
    if result.timed_out:
        if not remove(name):
            log.error(f"container {name} ran past its {timeout:g} s limit and could not be removed; it may "
                      f"still be running: remove it by hand with `docker rm -f {name}`")
        return result
    if result.rc != 0 and not _daemon_reachable():
        if said := shown(result):
            print(said, file=sys.stderr, end="")
        log.die(unreachable())
    if result.rc != 0 and (refused := refused_pull(result.err or "") if capture else _streamed_refusal(argv, result)):
        log.error(refused)
    return result


#: How long `docker image inspect` may take in `_streamed_refusal`: it asks the local daemon and nothing else.
_LOCAL_LIMIT = 30.0

#: The `docker run` options that take no value, which is what `_run_image` needs to find the image among the rest.
_BARE_RUN_FLAGS = frozenset({"--rm", "--init", "-i", "-t", "-it", "-ti", "-d", "--interactive", "--tty", "--detach",
                             "--privileged", "--read-only", "--no-healthcheck", "--oom-kill-disable", "-P",
                             "--publish-all", "--sig-proxy", "--disable-content-trust"})


def _run_image(argv: list[str]) -> str:
    """The image a `docker run` line names, or "" when the line is not one this can read: the first word after
    `run` that is neither an option nor an option's value. An option is bare (`_BARE_RUN_FLAGS`), carries its value
    after `=`, or takes the next word."""
    if argv[:2] != ["docker", "run"]:
        return ""
    words = iter(argv[2:])
    for word in words:
        if word == "--":
            return next(words, "")
        if not word.startswith("-"):
            return word
        if word not in _BARE_RUN_FLAGS and "=" not in word:
            next(words, None)
    return ""


def _streamed_refusal(argv: list[str], result: Result) -> str:
    """`refused_pull` for a run that streamed its stderr, so `result.err` is empty (si#1130, review F1).

    docker says 125 when the daemon answered with an error, a refused pull among them, so only a 125 is looked at.
    An image this machine already holds was not pulled, so nothing was refused. Otherwise the registry is asked for
    the image's manifest alone, captured: `docker manifest inspect` downloads no layer (review round 3: a second
    `docker pull` would fetch the whole image again after a pull that died of a full disk, and leave it behind), and
    asks with the same client credentials the run's pull used. Only its auth refusal is read; a missing tag, a
    network error or a readable manifest says nothing here, and the run's own words already stood on the terminal.
    Measured 2026-12-12 with docker 29.10.2 against the private `ghcr.io/marcozwyssig/firn:v0.20.0`, rc 1 each:
    anonymously `Get "https://ghcr.io/v2/marcozwyssig/firn/manifests/v0.20.0": unauthorized`; with a bogus stored
    login the same with `denied: denied`; a missing tag `no such manifest: <image>`. (`docker buildx imagetools
    inspect` names neither word, only `401 Unauthorized` and `403 Forbidden` of its token request.)"""
    if result.rc != 125 or result.timed_out or not (image := _run_image(argv)):
        return ""
    if run(["docker", "image", "inspect", image], capture=True, timeout=_LOCAL_LIMIT).ok:
        return ""
    if missing := missing_helper(image):
        return missing
    asked = run(["docker", "manifest", "inspect", image], capture=True, timeout=limits.REGISTRY_LOGIN, terminal=False)
    return "" if asked.ok else refused_pull(asked.err, image)


def missing_helper(image: str) -> str:
    """What to do when the credential helper the client's config names for `image`'s host is not on PATH, or "".

    si#1135 (round-3 review, item 2): a step that drops the helper from PATH (`sudo` with secure_path) makes `docker
    pull` fail with `executable file not found`, while `docker manifest inspect` falls back to an anonymous read and
    says `unauthorized` - so `_streamed_refusal` named the package's Actions access instead of the helper. The helper
    docker asks is `credHelpers[<host>]`, else the global `credsStore` (`has_stored_login` reads the same file); one
    whose `docker-credential-<name>` PATH does not hold is named here, with the config that names it. A file that is
    not there or does not parse names no helper, and is left to the registry's answer."""
    root = os.environ.get("DOCKER_CONFIG") or (Path.home() / ".docker")
    path = Path(root) / "config.json"
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(config, dict):
        return ""
    host = _hostname(image)
    helpers = config.get("credHelpers")
    named = next((str(name) for key, name in helpers.items() if _hostname(str(key)) == host), "") \
        if isinstance(helpers, dict) else ""
    name = named or str(config.get("credsStore") or "")
    if not name or shutil.which(f"docker-credential-{name}"):
        return ""
    return (f"the docker config {path} hands the login for {host} to the credential helper "
            f"`docker-credential-{name}`, which is not on this step's PATH, so the pull of {image} had no credential "
            f"(docker itself says `executable file not found`). A step that resets PATH (`sudo` with secure_path, an "
            f"`env -i`) loses it: run the step without that, or put the helper's directory back on PATH")


#: What `docker run` says when the registry refuses the pull of an image it does not hold (si#1130), measured
#: 2026-12-12 with docker 29 against the private `ghcr.io/marcozwyssig/firn:v0.20.0`, rc 125 both times:
#: anonymously `Unable to find image '<image>' locally` then `docker: Error response from daemon: error from
#: registry: unauthorized`; with a stored ghcr.io login whose token is invalid the same with `denied` (si#443).
#: `docker manifest inspect`'s words for the same two (`_streamed_refusal`) end `/manifests/<ref>": unauthorized`.
_NOT_LOCAL = re.compile(r"Unable to find image '([^']+)' locally")
_REFUSED = re.compile(r"(?:error from registry|/manifests/[^\s\"]+\"): (unauthorized|denied)")


def refused_pull(err: str, image: str = "") -> str:
    """What to do about a `docker run` whose pull the registry refused, or "" when `err` says no such thing.

    `image` is for words that do not name it, a `docker pull`'s (`_streamed_refusal`); without it the image is the
    one `docker run` said it could not find locally.

    docker names neither the image nor a way out after `unauthorized`, and a bare `unauthorized` was all CI run
    48960642782 said, 22 times. For an image on a GitHub package host the way out is the package's Actions access
    and the run's token, or a login on this machine; for any other host, a login to that host."""
    found, refused = _NOT_LOCAL.search(err), _REFUSED.search(err)
    name = image or (found.group(1) if found else "")
    if not name or refused is None:
        return ""
    host = _hostname(name)
    said = f"{host} refused the pull of {name} ({refused.group(1)})"
    if host != "ghcr.io":
        return f"{said}: log in to it first, `docker login {host}`"
    return (f"{said}. If the image is private and you were given no access to it, every command that does not run it still "
            f"works here, and a maintainer runs this one. A stored ghcr.io login whose token expired is refused the same way: `docker logout ghcr.io`. "
            f"In GitHub Actions: the package must let this repository read it (the package's Package settings, "
            f"Manage Actions access, the repository with role Read), and the job needs `packages: read` and a login "
            f"to ghcr.io with the run's token before the pull. The workflows simplon derives do both where the "
            f"manifest pins an image on ghcr.io: ci.yml and the gate and cadence files log a job in whose "
            f"commands name such an image in `with: image:` or say `ci: {{ registry: true }}`, and the shell launcher's container route hands that login to the kernel's "
            f"container - the batch launcher's (Windows) mounts nothing, so its container pulls anonymously "
            f"(si#1130, si#1135); release.yml and pages.yml pull, before a job's commands run, exactly the pinned "
            f"images those commands name, and keep no login, so an image such a job pulls without naming it is "
            f"refused there. A workflow or job the manifest declares itself under `workflows:` has to log in "
            f"itself. On this "
            f"machine: `gh auth refresh -h github.com -s read:packages`, then "
            f"`gh auth token | docker login ghcr.io -u <you> --password-stdin`")


def image_not_loaded(result: Result) -> bool:
    """Whether a captured `docker run` ended because its image is not here and could not be fetched (si#1415).

    docker says 125 for every error of the daemon, a refused mount among them, so the first line of a pull has to be
    there as well, and the line that ends a good one must not be."""
    return result.rc == 125 and _NOT_LOCAL.search(result.err) is not None and "Status: Downloaded" not in result.err


def _say_out_of_memory(name: str, started: float) -> None:
    """Say that a process in the container `name` was ended because memory ran out (si#1428), where the kernel set a limit.

    ASKED OF DOCKER'S EVENTS and not read off the exit code: 137 is every SIGKILL, and a tool whose child was ended exits with a code of
    its own. The container is gone by now (`--rm`), and the events stay. Linux counts the machine's own memory running out the same way,
    so the sentence names the limit and claims no more.

    DOCKER MISSES ITS OWN `oom` when the container ends with the victim: 7 of 40 runs, measured, and asking later finds none either. Its
    `die` with a 137 is there, so that one is named with memory as a possible reason and not as the reason; a docker that was told to kill
    the container recorded a `kill`, and nothing is said. It can still stay unsaid: docker keeps
    its last 256 events only, and may not answer."""
    limit = _memory
    if not limit:
        return
    asked = run(["docker", "events", "--since", f"{started:.3f}", "--until", f"{time.time():.3f}", "--filter", f"container={name}",
                 "--filter", "event=oom", "--filter", "event=kill", "--filter", "event=die", "--format", '{{.Action}} {{index .Actor.Attributes "exitCode"}}'],
                timeout=_LOCAL_LIMIT)
    events = [line.split() for line in asked.out.splitlines()] if asked.ok else []
    if ["oom"] in events:
        what = f"Linux ended a process in the container {name} because memory ran out."
    elif ["die", "137"] in events and ["kill"] not in events:
        what = f"the container {name} ended with 137, usually a SIGKILL, and docker gives no reason. Memory may have run out."
    else:
        return
    _aside(f"{what} The container may use {limit // 2**20} MiB, what docker's machine has. Give the tool less "
           f"(Java: `-Xmx`), run less beside it, or give the machine more")


@contextmanager
def stopped_on_interrupt(name: str) -> Iterator[None]:
    """STOP the container called `name` if this process is interrupted while the block runs (si#409).

    A context manager rather than only `run_container` (si#412), because the sites that start a container
    start their line in different ways - `stream`, a captured `run`, `run(..., capture=False)` - and each
    keeps its own call; what they share is this unwind around it.

    WHY THE CLIENT DYING IS NOT ENOUGH. The docker CLI is a client: killing it detaches it from the
    container and stops nothing. firn measured it on simplon 0.30.0 (firn#965) - SIGINT, SIGTERM and
    SIGKILL each sent to bash, python and the client, and a `gradle check` container ran on to its own
    exit 22 s after it started. Re-measured here on 2026-10-13, with `alpine:3.20 sleep 30` started
    through `run(..., capture=False)` and the PYTHON process signalled 2.5 s in: the container was alive
    2 s after SIGINT, after SIGTERM and after SIGKILL. `--init` alone changed none of the three, because
    on SIGINT `subprocess.run` SIGKILLs the client 0.25 s later, and on SIGTERM python dies leaving the
    client behind - the container is never sent anything at all.

    So the kernel stops it by the name it chose: on KeyboardInterrupt, on SIGTERM, on ANY exception
    while the client runs, `docker rm -f <name>` (which kills and removes in one call; `--rm` would have
    removed it anyway), and then the interruption carries on. THE REAL RC IS KEPT: a KeyboardInterrupt
    is re-raised, and SIGTERM is handed back to the default action after the cleanup, so the process
    still dies BY SIGTERM (rc -15 / 143) rather than reporting some exit code of this module's choosing.
    A run that is cancelled must look cancelled - stopping the work is the fix, not hiding the cancel.

    SIGTERM is caught only when the process had the DEFAULT disposition and this is the main thread,
    the only place `signal.signal` may be called, or a handler that tidies up and then ends the process by the
    same signal (`ends_the_process`, `modelstart`'s, si#1333), which gets the signal back after the removal. A process that installed its own handler (or ignores
    the signal) keeps it: whatever exception that handler raises still unwinds through here.

    WHAT THIS CANNOT DO: SIGKILL. No process sees its own SIGKILL, so the container outlives a client
    killed that way, exactly as before. What changed for that case is that it is FINDABLE - the labels
    `lifecycle_args` sets (`simplon.run=<product>`) are how a product or the next run finds and removes
    it. There is also a narrow race the name cannot close: a client interrupted before the daemon has
    created the container gets `No such container` from the removal, and the daemon may create it a
    moment later. The label is the answer there too.
    """
    def _terminate(signum: int, frame: object) -> None:
        raise _Terminated()

    previous = signal.getsignal(signal.SIGTERM) if hasattr(signal, "SIGTERM") else None
    catch_term = (threading.current_thread() is threading.main_thread()
                  and hasattr(signal, "SIGTERM")
                  and (previous == signal.SIG_DFL or getattr(previous, "ends_the_process", False)))
    if catch_term:
        signal.signal(signal.SIGTERM, _terminate)
    started = time.time()
    try:
        yield
        _say_out_of_memory(name, started)
    except BaseException as abandoned:
        remove(name)
        if isinstance(abandoned, _Terminated):
            signal.signal(signal.SIGTERM, previous)
            catch_term = False
            os.kill(os.getpid(), signal.SIGTERM)
        raise
    finally:
        if catch_term:
            signal.signal(signal.SIGTERM, previous)


def remove(name: str) -> bool:
    """Kill and remove the container called `name`, ignoring "no such container" - the unwind's half.
    True when it is gone; False, said, when it may still be there.

    PUBLIC for the other half (si#653): a `run` past its timeout comes back as a Result with `timed_out`,
    not as an exception, so it no longer unwinds through `stopped_on_interrupt`, and the client `run`
    killed stopped nothing (see there). A caller that ran a container with a timeout calls this itself.

    A NON-ZERO RC IS A FAILURE, NOT "NO SUCH CONTAINER" (si#976): `docker rm -f` of a name the daemon
    does not know exits 0 (measured, 2026-12-07), so a red rc is a container that may still be running,
    and it is said with docker's own words rather than dropped.
    """
    try:
        removed = run(["docker", "rm", "-f", name], timeout=_REMOVE_GRACE)
    except Exception as error:          # the unwind must not replace the interruption it is unwinding
        log.warn(f"could not remove container {name}: {error}")
        return False
    if removed.timed_out or removed.not_started or removed.rc != 0:
        log.warn(f"could not remove container {name}: "
                 + (removed.not_started
                    or (f"`docker rm -f` gave no answer within {_REMOVE_GRACE:g} s" if removed.timed_out
                        else removed.err.strip() or f"`docker rm -f` exited {removed.rc}")))
        return False
    return True
