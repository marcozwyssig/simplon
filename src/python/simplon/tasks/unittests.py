"""`test:suite` with `paths:`: run a product's own test directories in a venv the kernel provisions (si#859, D7). It was
this command until si#450.

IN THE KERNEL'S IMAGE, AND NOT WITH THIS MACHINE'S PYTHON (si#848, Marco 2026-12-31). The venv is made and the suite run in
containers of one image (`tasks.suiteimage`), so a Python somebody replaced here changes nothing. `image: host` is the way out, for a
suite that needs this machine. Without docker the run is red and says so: the same command never means two environments.

WHY THIS IS THE KERNEL'S. Running pytest over a set of directories in a venv built from a requirements
file needs no product knowledge. Measured on 2026-11-25 (the table is on si#859): cleon and asbundle each
carried the same two hand-written CI lines for it, netctl the multi-root form, and cleon-firn a suite
nothing ran. Which roots, which requirements and which configuration are the product's DATA, so they
arrive as parameters and nothing here names a product.

THE VENV IS KEYED ON THE REQUIREMENTS' CONTENT. A venv cached on nothing keeps whatever it was first
given, and `pip install -r` on top of it only ever adds: a package the file dropped stays importable, and
the suite goes on passing against a dependency the product no longer declares. That is this repository's
recurring defect (a stale cached result read as a current one), so the venv carries a stamp of what it
was built from and is rebuilt from scratch when the stamp differs. The stamp covers the requirements file
AND every file it pulls in with `-r` or `-c`, because a pin that moved one include down is the same
change. It lives INSIDE the venv and is written only after every install succeeded, so a venv
`ensure_venv` had to rebuild, or one a failed pip left half-built, carries no stamp and is never taken for
a finished one.

THE VENV LIVES IN THE KERNEL'S CACHE (si#1069), not in the product tree: `<cache root>/<product>/venvs/unit/
<requirements path>-<checkout>-<digest>`, under the root `simplon.adapters.cachedir` resolves for the directory caches
(si#865), made as the caller. Not beside the requirements file, which is where a suite of `suites:` has its
venv: a product's unit requirements are typically its orchestrator's `requirements.txt` (cleon, asbundle,
cleon-firn), and the `.venv` beside that file is the LAUNCHER'S own venv, which a rebuild would wipe. And no
longer under `build/`, where it was until si#1069: the gates that run before it in one CI job run gradle
in a container as root on the bind-mounted workspace, so `build/` was root's by the time this command ran
and the runner's uid could not create the venv there (netctl CI run 48416361419). No container mounts
`venvs/`: a `dir:` cache entry is always `<name>-<instance>`, and this level has no dash.

THE NAME CARRIES THE CHECKOUT AND THE DIGEST, and the stamp stays. `<checkout>` is a hash of the product
root and the digest is of the content (`_digest`), so a changed requirements file gets a directory of its
own, and two checkouts or worktrees of one product never rebuild or prune each other's venv. One made in an image is
`image@...` with the image in its digest (si#848). The stamp still
decides finished from half-built.

A LOCK PER VENV, because the cache is shared where `build/` was not: two runs of one checkout (or of two
checkouts on the container route, where the root inside is the same) would both see no stamp, and both
wipe and pip into one directory. `<venv>.lock` is held EXCLUSIVE around check, build and stamp, then
SHARED until the suite has finished, so a venv in use is never pruned under it.

OLD DIGESTS ARE PRUNED after a new stamp: every sibling with this checkout's prefix whose lock can be
taken at once is removed, lock file included; one held by a running suite is skipped and goes next time.
A checkout that is gone leaves its last venv behind; removing `<cache root>/<product>/venvs` reclaims it,
and is safe when no suite is running from it.

pytest IS ADDED ONLY WHEN THE REQUIREMENTS DID NOT BRING IT, AND UNPINNED (Marco, 2026-11-25), and the run
says so in one line. A product that pins pytest gets exactly that pin. One that does not gets the release
of the day the venv was built, and keeps it: off CI the stamp freezes the venv until the requirements change.

ON A CI RUN EVERY JOB BUILDS THE VENV FRESH, so an unpinned fallback pytest is the current release in
every CI job, and that is intended (Marco, 2026-11-25, reaffirmed 2026-12-10). Under `build/` the checkout
emptied it; in the cache nothing does, so the run refuses the stamp itself when `CI` or `GITHUB_ACTIONS`
is `true` (`hostinstall.ci_variable`, the predicate `support install` already asks). It rebuilds on EVERY
this command of the job, not once per job: telling "this job built it" would need the run's and the job's
id in the stamp, and `GITHUB_RUN_ID`/`GITHUB_JOB` do not cross into the launcher's container (only `CI`
does), so a second step with the same requirements pays one more build rather than trust a guess. The
rebuild happens under the venv's lock, like any other.

A ROOT WITH NO TESTS IS RED (si#859, merged from #674). pytest exits 5 when it collected nothing, and a
gate that read that as anything but a failure would be green precisely because the suite it guards is
gone. With several roots that is not enough: `pytest a b` with `b` empty exits 0, so each root is
collected on its own first.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import shlex
import shutil
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

from simplon.adapters import cachedir, hostinstall, pyvenv
from simplon.kernel import log, verdict
from simplon.kernel.run import Result, run as _run
from simplon.manifest import context
from simplon.tasks import runreport, suiteimage

#: The seconds a this command run may take when the command names no `timeout`. A run that hangs is
#: neither green nor red, so there is always a limit; this one is generous because it bounds a product's
#: WHOLE unit suite in one pytest run, not one test. Venv provisioning is not inside it.
UNIT_TIMEOUT = 1800

COORDINATE = "test:suite"

#: The level under `<cache root>/<product>` holding the unit venvs, one per requirements file and content.
VENVS = Path("venvs") / "unit"

#: How many hex digits of the digest name a venv: enough that two contents do not meet, short enough for
#: a path that ends up in every launcher's shebang.
KEY_DIGITS = 16

#: How many hex digits of the product root's hash name the checkout a venv belongs to.
CHECKOUT_DIGITS = 8

#: The file inside a venv recording what it was built from (see the module docstring).
STAMP = "simplon-unit-requirements.sha256"

#: pytest's own exit code for "no tests were collected" (si#1165: one table of pytest's codes, in the kernel).
NO_TESTS_COLLECTED = verdict.PYTEST_NO_TESTS

#: The pip requirements-file options that pull another file in, each relative to the including file.
_INCLUDES = ("-r", "--requirement", "-c", "--constraint")

_FORM = "`with: { paths: [<dir>, ...], requirements: <file> }`"


def _inside(root: Path, value: str, name: str, where: str = COORDINATE) -> Path:
    """`value` under the product root, or a refusal: every parameter here is relative to the root."""
    path = (root / value).resolve()
    if Path(value).is_absolute() or not path.is_relative_to(root.resolve()):
        raise context.TaskRefused(f"{where}: `{name}` names {value}, which is not under the product root "
                                  f"{root}; write it relative to the root{f', as in {_FORM}' if where == COORDINATE else ''}")
    return path


def _roots(root: Path, paths: object) -> list[str]:
    """The test roots as written, after refusing a shape or a directory pytest could only misreport.

    A path that does not exist is refused HERE, before any venv is built: pytest would otherwise exit 4
    ("file or directory not found") or 5, and the message would blame the collection for a typo.
    """
    if isinstance(paths, str) or not isinstance(paths, Sequence):
        raise context.TaskRefused(f"test:suite: `paths` must be a list of directories relative to the product "
                                  f"root, got {paths!r}; write {_FORM}")
    if not paths:
        raise context.TaskRefused(f"test:suite: no `paths` were given, so there is no suite to run; "
                                  f"write {_FORM}")
    if not all(isinstance(each, str) and each for each in paths):
        raise context.TaskRefused(f"test:suite: every entry of `paths` must be a directory name, got {paths!r}")
    missing = [each for each in paths if not _inside(root, each, "paths").is_dir()]
    if missing:
        raise context.TaskRefused(f"test:suite: {', '.join(missing)} is not a directory under {root}; nothing "
                                  f"was run. Fix the entry in `paths`, or remove it")
    return list(paths)


def product_file(root: Path, value: str, name: str, where: str = COORDINATE) -> Path:
    path = _inside(root, value, name, where)
    if not path.is_file():
        raise context.TaskRefused(f"{where}: the `{name}` file {value} does not exist under {root}; "
                                  f"nothing was run")
    return path


def _timeout(timeout: object) -> int:
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0:
        raise context.TaskRefused(f"test:suite: `timeout: {timeout}` is no limit, and a run without one has no "
                                  f"verdict; give `timeout:` in seconds, greater than 0, or leave it out "
                                  f"for {UNIT_TIMEOUT}")
    return timeout


def _included(path: Path) -> list[Path]:
    """The files `path` pulls in with `-r`/`-c` (both spellings, `=` or a space), relative to `path`."""
    found: list[Path] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            continue
        for i, word in enumerate(words):
            option, eq, value = word.partition("=")
            if option in _INCLUDES and eq:
                found.append(path.parent / value)
            elif word in _INCLUDES and i + 1 < len(words):
                found.append(path.parent / words[i + 1])
            elif word[:2] in ("-r", "-c") and len(word) > 2 and not word.startswith("--"):
                found.append(path.parent / word[2:])
    return found


def _digest(requirements: Path) -> str:
    """What the venv is built from: the requirements file and every file it includes, recursively.

    An include that does not exist is hashed as its name alone; pip then refuses it, quoted, and no stamp
    is written, so the digest never has to be right about a venv that was not built.
    """
    digest = hashlib.sha256()
    seen: set[Path] = set()
    pending = [requirements]
    while pending:
        path = pending.pop(0).resolve()
        if path in seen:
            continue
        seen.add(path)
        digest.update(str(path).encode() + b"\0")
        if path.is_file():
            digest.update(path.read_bytes() + b"\0")
            pending.extend(_included(path))
    return digest.hexdigest()


def _stamp(venv: Path) -> str:
    try:
        return (venv / STAMP).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _install(pip: str, args: list[str], what: str, where: str, run: Callable[[list[str]], Result]) -> bool:
    """pip install `args`; False after quoting pip, because only pip knows which line it could not meet."""
    installed = run([pip, "install", "-q", "--disable-pip-version-check", *args])
    if installed.ok:
        return True
    said = (installed.err or installed.out).rstrip() or "(pip wrote nothing at all)"
    log.error(f"{where}: {what} did not install (pip rc {installed.rc}); nothing else was run, so "
              f"nothing it might have reported would be about the product:\n{said}")
    return False


@contextlib.contextmanager
def _locked(venv: Path) -> Iterator[int]:
    """Hold `<venv>.lock` exclusively; the descriptor is handed out so the caller can share it later.

    `_prune` removes the lock file of a venv it removes, and a run that was waiting on that file would
    then hold a lock nobody else opens; so once the lock is taken the path must still name that file, or
    it is opened again.
    """
    import fcntl  # POSIX only, as the venv layout `pyvenv` builds is
    path = f"{venv}.lock"
    while True:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            same = os.stat(path).st_ino == os.fstat(fd).st_ino
        except FileNotFoundError:
            same = False
        if same:
            break
        os.close(fd)
    try:
        yield fd
    finally:
        os.close(fd)


def _prune(venv: Path, prefix: str, where: str) -> None:
    """Remove this checkout's other venvs for the same requirements file, skipping any a run holds."""
    import fcntl
    for other in sorted(venv.parent.iterdir()):
        if other == venv or not other.name.startswith(prefix) or other.suffix == ".lock" or not other.is_dir():
            continue
        lock = f"{other}.lock"
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                log.info(f"{where}: {other.name} is in use by another run; it is pruned next time")
                continue
            shutil.rmtree(other, ignore_errors=True)
            os.unlink(lock)
        finally:
            os.close(fd)


def provision(product: str, root: Path, requirements: Path, held: contextlib.ExitStack, *, image: str,
              network: str = "none", where: str = COORDINATE, docker: bool = True, pytest_args: Sequence[str] = ()) -> tuple[str, Callable[..., Result]] | None:
    """The interpreter of a venv holding exactly `requirements` (plus pytest), and what runs a line with it: a container of
    `image` (`suiteimage.reference`), or this machine. None after saying why. What the run needs stays in `held`."""
    home, fault = cachedir.prepare(cachedir.root() / product / VENVS.parts[0], where, cachedir.root())
    if home is None:
        log.error(f"{fault} The unit venv lives there; nothing was run.")
        return None
    if image == suiteimage.HOST:
        python = _venv(root, requirements, home, held, where)
        return None if python is None else (python, _run)
    made_of = suiteimage.image_id(image, where)
    if not made_of:
        return None
    box = suiteimage.Box(where, image, product, root, home, held.enter_context(suiteimage.scratch(home)), network, docker)
    box.warn_of_what_stays(list(pytest_args))
    python = _venv(root, requirements, home, held, where, box, made_of)
    return None if python is None else (python, box.run)


def _venv(root: Path, requirements: Path, home: Path, held: contextlib.ExitStack, where: str,
          box: suiteimage.Box | None = None, made_of: str = "") -> str | None:
    """The interpreter of the venv below `home`, made in `box` or on this machine. A venv of an image has a name of its own, with
    the image in its digest: its interpreter is the image's, and neither kind removes the other's.

    The venv's lock stays in `held`, shared, for as long as the caller keeps it open: the suite's run."""
    import fcntl
    rel = requirements.relative_to(root.resolve())
    digest = _digest(requirements)
    if box is not None:
        digest = hashlib.sha256(f"{digest} {made_of}".encode()).hexdigest()
    checkout = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:CHECKOUT_DIGITS]
    prefix = f"{'image@' if box is not None else ''}{'--'.join(rel.parts)}-{checkout}-"
    venv = home / VENVS.parts[1] / f"{prefix}{digest[:KEY_DIGITS]}"
    venv.parent.mkdir(mode=0o700, exist_ok=True)
    lock = held.enter_context(_locked(venv))
    built = _build(venv, rel, requirements, digest, where, box)
    if built is None:
        return None
    if built:
        _prune(venv, prefix, where)
    fcntl.flock(lock, fcntl.LOCK_SH)
    if _stamp(venv) != digest:
        # flock converts by releasing first, so in that instant another run of this checkout could prune
        # the venv. Asked again rather than assumed.
        log.error(f"{where}: the venv for {rel} was removed by another run while this one took it over; "
                  f"nothing was run. Run this again")
        return None
    return str(venv / "bin" / "python")


def _build(venv: Path, rel: Path, requirements: Path, digest: str, where: str, box: suiteimage.Box | None) -> bool | None:
    """Under the venv's exclusive lock: False when it was reused, True when built and stamped, None after
    saying why it could not be."""
    ci = hostinstall.ci_variable(os.environ)
    if ci and _stamp(venv) == digest:
        log.info(f"{where}: {ci}=true, so the venv for {rel} is built fresh, as in every CI job")
    if ci or _stamp(venv) != digest:
        # Ignoring errors is safe: a tree that survives is rebuilt or refused by `ensure_venv` (it dies when
        # it cannot), and a leftover stamp in it would still differ from `digest`, so nothing stale is reused.
        shutil.rmtree(venv, ignore_errors=True)
    if box is None:
        pyvenv.ensure_venv(venv)
    python, pip = str(venv / "bin" / "python"), str(venv / "bin" / "pip")
    if _stamp(venv) == digest:
        log.info(f"{where}: venv for {rel} reused ({venv}, requirements unchanged)")
        return False
    log.info(f"{where}: building the venv for {rel} in {venv}{f' with {box.image}' if box is not None else ''}")
    if box is not None and not (made := box.install(["python3", "-m", "venv", "--clear", str(venv)])).ok:
        log.error(f"{where}: {box.image} made no venv (rc {made.rc}), and nothing was run. It needs a python3 with venv and pip:\n"
                  f"{(made.err or made.out).rstrip()}\n{suiteimage.WAY_OUT}")
        return None
    install = _run if box is None else box.install
    if not _install(pip, ["-r", str(requirements)], f"the requirements in {rel}", where, install):
        return None
    if not install([python, "-c", "import pytest"]).ok:
        log.info(f"{where}: {rel} does not bring pytest, so the kernel added pytest (unpinned)")
        if not _install(pip, ["pytest"], "pytest", where, install):
            return None
    (venv / STAMP).write_text(digest + "\n", encoding="utf-8")
    return True


def _empty_roots(python: str, execute: Callable[..., Result], root: Path, config_args: list[str], roots: list[str],
                 timeout: int) -> list[str]:
    """The roots that collect no test on their own (pytest exit 5), each asked separately.

    Only asked when there are several: with one root the run's own exit 5 says the same, for free. A root
    whose collection fails for another reason is not called empty; the run reports that error itself.
    """
    if len(roots) < 2:
        return []
    return [each for each in roots
            if execute([python, "-m", "pytest", "--collect-only", "-q", *config_args, each],
                    cwd=str(root), timeout=timeout).rc == NO_TESTS_COLLECTED]


def run(paths: Sequence[str] = (), requirements: str = "", config: str = "",
        timeout: int = UNIT_TIMEOUT, extra: Sequence[str] = (), image: str = "", network: str = "") -> int:
    """Run the product's pytest suite over `paths` in a venv built from `requirements`.

    All three paths are relative to the product root, and pytest runs FROM the root, so a conftest that
    puts the product's own sources on `sys.path` (cleon, asbundle, cleon-firn) resolves as it does in their
    CI. `timeout` bounds the pytest run in seconds. `extra` reaches pytest as it is. `image` and `network` are
    `suiteimage.reference`'s: the kernel's image and no network without them.
    """
    product = context.current()
    root = product.root
    roots = _roots(root, paths)
    if not requirements:
        raise context.TaskRefused(f"test:suite: no `requirements` file was named, so there is nothing to build "
                                  f"the venv from; write {_FORM}")
    requirements_path = product_file(root, requirements, "requirements")
    config_args = ["-c", str(product_file(root, config, "config"))] if config else []
    limit = _timeout(timeout)
    image = suiteimage.reference(image, network, COORDINATE)

    with contextlib.ExitStack() as held:
        ready = provision(product.name, root, requirements_path, held, image=image, network=network or "none", pytest_args=extra)
        return 1 if ready is None else _suite(*ready, root, roots, config_args, limit, list(extra))


def _junit(root: Path, config_args: list[str]) -> list[str]:
    """`--junit-xml=` into the hand-in of the run's report (si#1368), which every pytest can write without a plugin.

    Not where the product's own configuration already asks for one: the command line wins, so its file would no longer
    be written. The report then finds that file."""
    configured = [*(root / each for each in config_args[1:]),
                  *(root / name for name in ("pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg"))]
    said = os.environ.get("PYTEST_ADDOPTS", "") + "".join(
        path.read_text(encoding="utf-8", errors="replace") for path in configured if path.is_file())
    junit = None if "--junit" in said else runreport.junit_file()
    return [f"--junit-xml={junit}"] if junit else []


def _suite(python: str, execute: Callable[..., Result], root: Path, roots: list[str], config_args: list[str], limit: int,
           extra: list[str]) -> int:
    """Run the suite with what `provision` made."""
    empty = _empty_roots(python, execute, root, config_args, roots, limit)
    if empty:
        log.error(f"test:suite: pytest collected no tests in {', '.join(empty)}; a root with no tests is red, "
                  f"not green. Point `paths` at the directories that hold the tests, or remove the entry")
        return 1
    result = execute([python, "-m", "pytest", *config_args, *_junit(root, config_args), *roots, *extra], capture=False,
                     cwd=str(root), timeout=limit)
    if result.timed_out:
        log.error(f"test:suite: the suite in {', '.join(roots)} did not finish within its timeout of {limit} s "
                  f"and was stopped; it has no verdict. Find the test that hangs, or raise `timeout:`")
        return 1
    if result.rc == NO_TESTS_COLLECTED:
        log.error(f"test:suite: pytest collected no tests in {', '.join(roots)} (exit {result.rc}); an empty "
                  f"suite is red, not green. Point `paths` at the directories that hold the tests")
        return result.rc
    if result.rc not in (0, verdict.PYTEST_FAILED):
        # si#1165: every red code but a failing test's (5 is named above) says what it means; a bare rc would
        # read as a red suite.
        stage, said = verdict.pytest_meaning(result.rc)
        log.error(f"test:suite: {stage} (exit {result.rc}) in {', '.join(roots)}: {said}")
    if result.rc == 0 and (looked := verdict.looks_only(extra)):
        log.info(f"test:suite: `{looked}` ran no test ({', '.join(roots)}), so this says nothing about the product")
    elif result.rc == 0:
        log.ok(f"test:suite passed ({', '.join(roots)})")
    return result.rc
