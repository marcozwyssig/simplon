"""The image a product's Python tests run in (si#848): `test:suite` with `paths:`, and `test:typecheck-python` with `requirements:`.

WHICH IMAGE. The kernel's own published one, `pins.IMAGES["simplon"]`: Python, git and the docker client. It is the image of the
release BEFORE this kernel, by its digest, the one `deploy/image/image.pin` names in the kernel's checkout (`repin.sh` moves both).
An image is published after the package, so the image of this very version is not there while a release runs, nor for an unreleased
checkout; this one always is, and it is the same one on every machine. The suite imports nothing of it: the venv stands apart.

AT THEIR OWN PATHS. The product and the kernel's venvs are mounted where they are on this side. So the venv, the JUnit file, a
results directory and a `docker run -v` of the suite name the same place inside and outside, and the files are the caller's
(`--user`). On the launcher's container route "here" is the kernel's container, and `hostpath.translate` gives the daemon its paths.

TWO KINDS OF CONTAINER. `install` has a network and pip's settings, and no token. `run` has the network the task names, `none`
without one, so that a name resolved elsewhere is no answer, and the variables and the docker socket the suite had on this machine.

WHAT DOES NOT CROSS: this machine's programs and libraries, its home and its pip.conf. A suite that needs them says `image: host`. A
test may pass or skip for want of one, so what this side can see missing is a warning (`warn_of_what_stays`).
"""
from __future__ import annotations

import contextlib
import getpass
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from simplon.adapters import docker, host, hostpath, pins
from simplon.kernel import limits, log
from simplon.kernel.run import Result, run
from simplon.manifest import context, launcherenv, testlevels
from simplon.model.work import Task
from simplon.tasks import gitops

HOST = testlevels.HOST
WAY_OUT = "To run it with this machine's python3 instead, write `image: host` in the task's `with:`"

#: What only this side can use: places that are not mounted, and what `Box._environment` sets itself.
_STAYS = frozenset({"DELIVERY_DIST_CACHE", "DELIVERY_REGISTRY_CONFIG", hostpath.ESTATES_MOUNT_ENV, hostpath.ESTATES_HOST_ENV,
                    hostpath.HOST_ROOT_ENV, hostpath.MOUNT_ROOT_ENV, hostpath.CACHE_MOUNT_ENV, hostpath.CACHE_HOST_ENV,
                    "DELIVERY_ROUTE"})
#: What the suite had from this process beside what the launcher forwards: where the product's own code is, and pytest's options.
_CROSSES = frozenset({"PYTHONPATH", "PYTEST_ADDOPTS"})
#: How the install reaches the network from here, as pip on this machine did.
_PROXIES = tuple(each for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY") for each in (name, name.lower()))
#: Where pip on this machine keeps settings that hold for every install, such as a package index.
_PIP_CONF = ("/etc/pip.conf", "~/.pip/pip.conf", "~/.config/pip/pip.conf")
#: What such a file says that changes what is installed or from where. GitHub's own machines have one that need not.
_PIP_SOURCES = re.compile(r"^\s*(index-url|extra-index-url|no-index|find-links|constraint|pre|trusted-host|proxy|cert|client-cert)\s*[=:]", re.M)


def reference(image: str, network: str, where: str) -> str:
    """The image `image:` names, the kernel's for none, `HOST` for no container; or a refusal."""
    if image == HOST:
        if network:
            raise context.TaskRefused(f"{where}: `network: {network}` says what a container reaches, and `image: host` starts none; "
                                      f"leave one of the two out")
        return HOST
    if not image:
        return pins.image("simplon")
    try:
        return docker.pinned_image(image, where, hint="pin it as '<image>:<tag>' or by digest, or write `image: host` for this "
                                                      "machine's python3")
    except ValueError as refused:
        raise context.TaskRefused(str(refused)) from refused


def image_id(image: str, where: str) -> str:
    """The id of `image` on this machine, pulled when it is not there; "" after saying why there is none. The id and not the
    name decides which venv fits, since a product builds its own image again under one name."""
    fault = ""
    if docker.bootstrap_here():
        try:
            docker.ensure_docker()
        except SystemExit:
            log.error(f"{where} runs in the image {image}. {WAY_OUT}")
            raise
    elif shutil.which("docker") is None:
        fault = f"there is no docker on PATH ({docker.way_out()})"
    elif not docker.reachable():
        fault = docker.unreachable()
    if fault:
        log.error(f"{where} runs in the image {image}, and {fault}. Nothing was run. {WAY_OUT}")
        return ""
    asked = ["docker", "image", "inspect", "--format", "{{.Id}}", image]
    found = run(asked)
    if not found.ok:
        log.info(f"{where}: pulling {image}")
        pulled = run(["docker", "pull", "--quiet", image], timeout=limits.DOCKER_PULL, terminal=False)
        if not pulled.ok:
            log.error(f"{where}: {image} could not be pulled, and nothing was run:\n"
                      f"{docker.refused_pull(pulled.err, image) or pulled.err.strip()}\n{WAY_OUT}")
            return ""
        found = run(asked)
    if not found.ok:
        log.error(f"{where}: docker does not say which image {image} is, and nothing was run:\n{found.err.strip()}")
    return found.out.strip() if found.ok else ""


@contextlib.contextmanager
def scratch(home: Path) -> Iterator[Path]:
    """A directory of one run under `home`, with the container's HOME and TMPDIR, removed at its end. Under `home` because a path
    the suite hands to a container of its own has to be one the daemon knows, and not under `build/`, which may be another
    user's (si#1069). What a killed run left goes with the next one: nobody holds its lock any more."""
    import fcntl  # POSIX only, as `unittests`
    level = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(level, fcntl.LOCK_EX)
        for left in home.glob("run-*"):
            with contextlib.suppress(OSError):
                fd = os.open(left, os.O_RDONLY)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    shutil.rmtree(left, ignore_errors=True)
                finally:
                    os.close(fd)
        made = Path(tempfile.mkdtemp(prefix="run-", dir=home))
        hold = os.open(made, os.O_RDONLY)
        fcntl.flock(hold, fcntl.LOCK_SH)
    finally:
        os.close(level)
    try:
        (made / "home").mkdir()
        (made / "tmp").mkdir()
        yield made
    finally:
        os.close(hold)
        shutil.rmtree(made, ignore_errors=True)


@dataclass(frozen=True)
class Box:
    """The containers of one run."""

    where: str
    image: str
    product: str
    root: Path
    home: Path      # the kernel's venvs of this product
    scratch: Path
    network: str
    #: Whether what it runs gets docker's socket: a suite does, a type check has no use for it.
    docker: bool = True

    def install(self, argv: list[str]) -> Result:
        """`argv` with a network, for pip: its settings from the environment but those that name a file only this machine has,
        the proxies, and a cache."""
        settings = [name for name, value in os.environ.items() if name in _PROXIES or name.startswith("PIP_") and self._there(value)]
        return self._run(argv, network="", options=[*_by_name(settings), "-e", f"PIP_CACHE_DIR={self.home / 'pip'}"])

    def run(self, argv: list[str], *, capture: bool = True, cwd: str | None = None, timeout: float | None = None) -> Result:
        return self._run(argv, network=self.network, options=[*self._environment(), *(_socket() if self.docker else [])], capture=capture, cwd=cwd, timeout=timeout)

    def _run(self, argv: list[str], *, network: str, options: list[str], capture: bool = True, cwd: str | None = None,
             timeout: float | None = None) -> Result:
        name, flags = docker.lifecycle(self.product)
        done = docker.run_container(
            ["docker", "run", "--rm", *(["--network", network] if network else []), *flags, *docker.user_args(), *self._mounts(),
             "-w", cwd or str(self.root), "-e", f"HOME={self.scratch / 'home'}", "-e", f"TMPDIR={self.scratch / 'tmp'}",
             "-e", "PYTHONUNBUFFERED=1", *options, "--entrypoint", argv[0], self.image, *argv[1:]],
            name, capture=capture, timeout=timeout)
        if done.rc == 125 and not done.timed_out:
            # Ends the command: to its callers 125 would be pytest's or mypy's own answer.
            log.die(f"{self.where}: docker started no container of {self.image}, so nothing was run{': ' + done.err.strip() if done.err else ''}")
        return done

    def _there(self, value: str) -> bool:
        """Whether the container has the file `value` names; any value that is no absolute path is as good there as here."""
        return not value.startswith("/") or any(Path(value).is_relative_to(place) for place in self._places())

    def warn_of_what_stays(self, pytest_args: list[str]) -> None:
        """Name what this machine has, the container does not, and nothing else would report: the run could be green without it."""
        pip = [name for name, value in sorted(os.environ.items()) if name.startswith("PIP_") and not self._there(value)
               and name != "PIP_CACHE_DIR"]
        for each in _PIP_CONF:
            with contextlib.suppress(FileNotFoundError, NotADirectoryError, PermissionError):     # pip reads none of these either
                if _PIP_SOURCES.search(Path(each).expanduser().read_text(encoding="utf-8", errors="replace")):
                    pip.append(each)
        if pip:
            log.warn(f"{self.where}: the install in {self.image} does not read {', '.join(pip)}, so it may take other packages or "
                     f"versions than pip on this machine. Put the file into the product, or set what it says as PIP_* variables. {WAY_OUT}")
        away = [word for word in (*pytest_args, *os.environ.get("PYTEST_ADDOPTS", "").split())
                if not self._there(word.partition("=")[2] if word.startswith("-") else word)]
        if away:
            log.warn(f"{self.where}: {', '.join(away)} names a place outside the product, which the container has not from this machine. "
                     f"What is written there is gone after the run; name a path in the product")
        if self.docker and os.environ.get("DOCKER_HOST"):
            log.warn(f"{self.where}: DOCKER_HOST is set, and the tests get docker through {host.DEFAULT_SOCKET} only, so one that needs "
                     f"docker may fail or skip. {WAY_OUT}")

    def _places(self) -> tuple[Path, ...]:
        return self.root, self.root.resolve(), self.home

    def _mounts(self) -> list[str]:
        # The root under both of its names where a link leads to it: pytest gets the one, pip the other.
        places = {str(path): "" for path in self._places()}
        if (self.root / ".git").is_file():
            # A linked worktree: its history is in the main checkout's `.git`.
            asked = gitops.git(self.root, "rev-parse", "--path-format=absolute", "--git-common-dir")
            if asked.ok and not Path(asked.out.strip()).is_relative_to(self.root.resolve()):
                places[asked.out.strip()] = ":ro"
        return [word for path, mode in places.items() for word in ("-v", f"{hostpath.translate(path)}:{path}{mode}")]

    def _environment(self) -> list[str]:
        """What the launcher's container route forwards too, what the task passes, and what a suite sets in its `ci: env:`. By name, so no value is in a command line.

        The kernel's own variables tell one the suite starts where its paths are for the daemon, as the launcher tells this one. A
        launcher the suite starts stays in the container (`inside`), since on the venv route it would rebuild this machine's venv there. It
        then runs the image's simplon and not the product's, so a suite that starts its launcher needs `image: host`."""
        passed = launcherenv.running()
        names = [name for name in os.environ if name not in _STAYS and (
            name in passed or name in _CROSSES or name in _set_in_ci() or name.startswith(launcherenv.LAUNCHER_PREFIX)
            or launcherenv.forwarded_anyway(name, self.product))]
        said = {"USER": _user(), "LOGNAME": _user(), "DELIVERY_ROUTE": "inside",
                hostpath.HOST_ROOT_ENV: hostpath.translate(self.root), hostpath.MOUNT_ROOT_ENV: str(self.root),
                hostpath.CACHE_HOST_ENV: hostpath.translate(self.scratch), hostpath.CACHE_MOUNT_ENV: str(self.scratch)}
        return [*_by_name(names), *(word for name, value in said.items() for word in ("-e", f"{name}={value}"))]


def _set_in_ci() -> set[str]:
    """The names any `test:suite` of the manifest sets in `ci: env:`: a test that reads one skips without it, and that is green."""
    return {name for members in context.current().manifest().tasks.values() for spec in members.values()
            if isinstance(spec, Task) and spec.command == testlevels.SUITE for name in spec.ci.env}


def _by_name(names: list[str]) -> list[str]:
    return [word for name in sorted(names) for word in ("-e", name)]


def _user() -> str:
    """The caller's name: the image has no entry for this uid, and `getpass.getuser` reads the variable first."""
    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return "simplon"


def _socket() -> list[str]:
    """docker's socket with its group, as the launcher's container route gives it, where this process may use it."""
    path = Path(host.DEFAULT_SOCKET)
    try:
        found = path.stat()
    except OSError:
        return []
    if not stat.S_ISSOCK(found.st_mode) or not os.access(path, os.R_OK | os.W_OK):
        return []
    return ["-v", f"{path}:{path}", "--group-add", str(found.st_gid)]
