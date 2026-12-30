"""A product's manifest out of its firn model: firn's image, run once per process tree (si#1333, si#456).

`ProductContext.manifest_text()` asks `text` here when the product writes its manifest as a model. The model,
and the metamodel and template this kernel ships (`manifest.modelfiles`), go into the container on stdin as one tar;
the manifest comes back on stdout. Nothing is mounted, so no path is translated and the venv and the container
route are the same call.

ONCE PER TREE. A plan starts one command per step, and each reads the manifest. The first process writes the
result below the output root, under a name no other run has, and exports `RESULT_ENV`: product, root, path and
sha256. A child of the same product in the same checkout reads that file and refuses it when the checksum
differs. Another product, or another checkout, starts its own. When the file is gone (a `clean` step), the child
runs firn again and holds the answer to the same checksum, so one run never works with two manifests. The process
that wrote the file removes it when it ends, stopped or not; after a SIGKILL it stays, and no later run reads it.

NOTHING FALLS BACK. A start that fails is refused with its own message (`context.ManifestUnreadable`), and the
same refusal answers every later question of this process.

WHAT FIRN SAYS ABOUT A MODEL IT ACCEPTS, a warning above all, goes to stderr and changes no exit code (si#1346).
Everything but firn's own tally is shown, not only what looks like a warning, so another firn's wording cannot hide
one. `SAID_ENV` tells the children what was shown, so a child that runs firn again repeats nothing.

A JOB ON GITHUB'S macOS OR WINDOWS CANNOT RUN THE IMAGE (si#456, si#1458), so another job of its run hands the manifest on:
`for_another_job` writes it, with the commit and the digests of what it was made from, and the generated workflow gives
the job `RESULT_ENV` with that file's place and sha256 (`from_job`). Each start there compares all of them with its own
checkout and its own kernel (`_from_a_job`). Whatever differs or is missing is refused, and firn is never started instead.

A TEST SUITE hands a ready result over with `hand_over`, by the same variable and checksum, and starts no firn.
"""
from __future__ import annotations

import atexit
import base64
import hashlib
import io
import json
import os
import re
import shutil
import signal
import sys
import tarfile
import tempfile
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import NoReturn

import yaml

from simplon.adapters import docker, hostpath, pins
from simplon.kernel import limits
from simplon.kernel.run import Result, run
from simplon.manifest import context, modelfiles, modelwords, outputs, treeform

#: The firn every product starts with: the version this kernel's own model is built and checked with
#: (`src/firn/delivery/simplon.firn`; `test_modelstart` holds the two together). A product names another in
#: `context.IMAGE_PIN`.
FIRN_IMAGE = pins.image("firn")

#: What a parent hands its children: JSON with `product`, `root` (the host's side), `path` below it, `sha256`.
RESULT_ENV = "DELIVERY_MODEL_RESULT"

#: Where the manifest of another job of the run lies (`for_another_job`). Below `build/` whatever the product's `output:`
#: is, because that is read from the manifest, and in a folder that ignores itself in git: a tree with a new file in it
#: would stamp a build as changed.
HANDED_DIR = "build/firn/handed"
HANDED_FILE = f"{HANDED_DIR}/manifest.json"

#: The digest of what this process tree has shown of firn's words about an accepted model.
SAID_ENV = "DELIVERY_MODEL_SAID"

#: Where the result lies, below the product's output root.
RESULT_DIR = "run"

#: Codes of the script below. firn's own code arrives as `_FIRN + code`, apart from docker's 125 to 127.
_NOT_UNPACKED, _NO_OUTPUT, _FIRN = 98, 99, 100
_SCRIPT = (f'mkdir /tmp/w && cd /tmp/w && base64 -d | tar x || exit {_NOT_UNPACKED}; '
           f'/firn gen >&2; rc=$?; [ $rc = 0 ] || exit $(({_FIRN} + rc)); '
           f'cat "$1" || exit {_NO_OUTPUT}')

#: docker's words for a registry nobody answered for, measured with docker 29.10.2 (`no such host`, `connection
#: refused`), and Go's for the other ways a connection fails.
_OFFLINE = re.compile(r"no such host|connection refused|network is unreachable|no route to host|i/o timeout|"
                      r"TLS handshake timeout|context deadline exceeded|Client\.Timeout|"
                      r"[Tt]emporary failure in name resolution|server misbehaving")
#: What `firn gen` says when nothing is wrong, measured with v0.27.1, v0.30.0 and v0.32.0: its count of the files it wrote.
_TALLY = re.compile(r"^\d+ output files?: .*$", re.MULTILINE)
_NO_SUCH_TAG = re.compile(r": not found\s*$|manifest unknown", re.MULTILINE)


class ModelWrong(context.ManifestUnreadable):
    """firn read the model and refused it, as against a start that did not come that far."""


_Key = tuple[str, str]
_lock = threading.RLock()
_texts: dict[_Key, str] = {}
_refusals: dict[_Key, str] = {}
#: The files this process wrote and removes, with its pid: a forked child removes nothing.
_written: list[tuple[int, Path]] = []


def image(root: Path) -> str:
    """The firn image a start of the product at `root` runs. Reads files only."""
    pin = root / context.IMAGE_PIN
    old = root / modelfiles.OLD_PROJECT_DIR / pin.name
    if old.exists():
        # passed over, the start would run the kernel's firn in place of the one the product names (si#1365)
        raise context.ManifestUnreadable(f"simplon: {old} is read no more; move it to {context.IMAGE_PIN}")
    if not pin.exists():
        return FIRN_IMAGE
    named = context.first_reference(str(pin))
    hint = f"write one line, e.g. '{FIRN_IMAGE}', or delete the file for the kernel's own"
    if not named:
        raise context.ManifestUnreadable(f"simplon: {pin} names no image; {hint}")
    try:
        return docker.pinned_image(named, str(pin), hint=hint)
    except ValueError as unpinned:
        raise context.ManifestUnreadable(f"simplon: {unpinned}") from None


def text(product: str, root: Path) -> str:
    """The manifest of `product` at `root`: this process' own answer, its parent's, or firn's."""
    key = (product, str(root))
    with _lock:
        if key in _refusals:
            raise context.ManifestUnreadable(_refusals[key])
        if key not in _texts:
            try:
                handed = _handed(product, root)
                _texts[key] = _started(product, root) if handed is None else handed
            except context.ManifestUnreadable as refused:
                _refusals[key] = str(refused)
                raise
        return _texts[key]


def hand_over(product: str, root: Path, manifest: str) -> None:
    """Make `manifest` the result of this process tree for `product` at `root`: this process answers with it,
    and the children it starts read it from the file. What a start does with firn's answer, and what a test does
    with a ready one. The file goes when this process ends."""
    data = manifest.encode("utf-8")
    try:
        output = outputs.declared(yaml.safe_load(manifest))
    except (AttributeError, ValueError, yaml.YAMLError):
        output = outputs.DEFAULT          # what is wrong with the manifest is the loader's to say, not this file's
    directory = root / output / RESULT_DIR
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix=f"{product}.", suffix=".yaml", dir=directory)
        with os.fdopen(handle, "wb") as stream:
            _written.append((os.getpid(), Path(name)))
            _remove_at_the_end()
            stream.write(data)
    except OSError as failed:
        print(f"simplon: the manifest of this run could not be written below {directory} ({failed}), so every "
              f"command it starts runs firn again", file=sys.stderr)
    else:
        os.environ[RESULT_ENV] = json.dumps({
            "product": product, "root": _host_side(root), "path": Path(name).relative_to(root).as_posix(),
            "sha256": hashlib.sha256(data).hexdigest()})
    _texts[(product, str(root))] = manifest


def _digest(files: Mapping[str, bytes]) -> str:
    """One sha256 over `files` and their paths. A Windows checkout has CRLF where the others have LF, and firn reads the
    same model from both."""
    whole = hashlib.sha256()
    for path, data in sorted(files.items()):
        for part in (path.encode("utf-8"), data.replace(b"\r\n", b"\n")):
            whole.update(hashlib.sha256(part).digest())
    return whole.hexdigest()


def _made_from(product: str, root: Path) -> dict[str, str]:
    """What the manifest of the checkout at `root` depends on: its commit, the model, this kernel's own files, firn.
    git is asked here and not through `tasks.gitops.git`, which sits above the adapters (`test_gitops` names this call)."""
    commit = run(["git", "-c", "safe.directory=*", "-C", str(root), "rev-parse", "HEAD"], timeout=limits.FIRN_START,
                 terminal=False)
    if not commit.ok:
        _refuse(f"which commit {root} is at is not known, and the manifest of {product} goes from one job to another "
                f"with its commit. git says: {(commit.err or '').strip()}")
    try:
        return {"commit": commit.out.strip(), "model": _digest(modelfiles.model_files(root)),
                "kernel": _digest(modelfiles.kernel_files().files), "firn": image(root)}
    except OSError as failed:
        _refuse(f"cannot read the model of {product}: {failed}")
    except context.ManifestUnreadable:
        raise
    except RuntimeError as missing:
        _refuse(str(missing))


def for_another_job(product: str, root: Path) -> Path:
    """Write the manifest of `product` for a job of the same run whose machine cannot run firn."""
    path = root / HANDED_FILE
    body = {"product": product, **_made_from(product, root), "manifest": text(product, root)}
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.parent / ".gitignore").write_text("*\n", encoding="utf-8", newline="\n")
    path.write_text(json.dumps(body), encoding="utf-8", newline="\n")
    return path


def from_job(product: str, job: str, sha256: str) -> str:
    """The `RESULT_ENV` of a job that takes the manifest from `job`; `sha256` is what `job` says of `HANDED_FILE`."""
    return json.dumps({"product": product, "job": job, "path": HANDED_FILE, "sha256": sha256})


def _from_a_job(product: str, root: Path, job: str, path: str, expected: str) -> str:
    """The manifest the job `job` of this run handed on, once it is the one of this checkout and this kernel."""
    way = f"This job takes it from the job '{job}' of its run: run that one again, and this one after it"
    try:
        data = (root / path).read_bytes()
    except FileNotFoundError:
        _refuse(f"the manifest of {product} is not at {root / path}. {way}")
    except OSError as failed:
        _refuse(f"cannot read the manifest of {product}: {failed}. {way}")
    got = hashlib.sha256(data).hexdigest()
    if got != expected:
        _refuse(f"{root / path} is not the manifest the job '{job}' made: its sha256 is {got}, and that job says "
                f"{expected or 'none'}. {way}")
    try:
        said = json.loads(data)
        manifest = said["manifest"]
    except (ValueError, KeyError, TypeError):
        manifest = None
    if not isinstance(manifest, str):
        _refuse(f"{root / path} is what the job '{job}' made and is not the form a manifest is handed on in: a JSON object with "
                f"the text under `manifest`. That is a defect of simplon. {way}")
    here = {"product": product, **_made_from(product, root)}
    called = {"product": "product", "commit": "commit", "model": "model (a digest of its files)",
              "kernel": "simplon (a digest of its metamodel)", "firn": "firn"}
    for key, mine in here.items():
        if said.get(key) != mine:
            _refuse(f"the manifest of {product} from the job '{job}' was made from another {called[key]}: "
                    f"{said.get(key)}, and here it is {mine}. {way}")
    return manifest


def _host_side(root: Path) -> str:
    """`root` as the host names it, so a parent on the venv route and a child in the kernel's container agree."""
    host, mount = hostpath.declared_mount()
    if host and mount:
        try:
            return (Path(host) / root.relative_to(mount)).as_posix()
        except ValueError:
            pass
    return Path(os.path.realpath(root)).as_posix()


def _handed(product: str, root: Path) -> str | None:
    """The result the parent handed on, or None when there is none for this product and checkout."""
    raw = os.environ.get(RESULT_ENV, "").strip()
    if not raw:
        return None
    try:
        said = json.loads(raw)
        origin = "job" if "job" in said else "root"
        named, where, path, expected = (str(said[key]) for key in ("product", origin, "path", "sha256"))
    except (ValueError, KeyError, TypeError):
        _refuse(f"{RESULT_ENV} is set and is not what a kernel hands its children; unset it")
    if origin == "job":
        return _from_a_job(product, root, where, path, expected) if named == product else None
    if (named, where) != (product, _host_side(root)):
        return None
    try:
        data = (root / path).read_bytes()
    except FileNotFoundError:
        again = _started(product, root)
        got = hashlib.sha256(again.encode("utf-8")).hexdigest()
        if got != expected:
            _refuse(f"the model of {product} changed while this run was going on, and the manifest the run began "
                    f"with is gone from {root / path} (sha256 {expected}, now {got}). Start the command again")
        return again
    except OSError as failed:
        _refuse(f"cannot read the manifest this run began with: {failed}")
    got = hashlib.sha256(data).hexdigest()
    if got != expected:
        _refuse(f"{root / path} is not the manifest this run began with: its sha256 is {got}, and the command that "
                f"started this one wrote {expected}. Start the command again")
    return data.decode("utf-8")


def _started(product: str, root: Path) -> str:
    """firn's answer, handed on to the children of this process, and its warnings, shown. The metamodel for the editor
    is put in place first: a model that is wrong is when a person opens it."""
    try:
        modelfiles.stage(root)
    except RuntimeError:
        pass                              # the kernel lacks its own files: `_generated` refuses the start with that
    except OSError as failed:
        print(f"simplon: the metamodel for firn's editor could not be written below {root / modelfiles.STAGED} "
              f"({failed}); this run does not need it", file=sys.stderr)
    manifest, said = _generated(product, root)
    _show(product, root, said)
    hand_over(product, root, manifest)
    return manifest


def generated(product: str, root: Path) -> str:
    """The manifest firn makes of the model at `root`, for a reader of ANOTHER product's model (the workflow
    census): nothing is handed on, and what firn says about a model it accepts is not this run's to show."""
    return _generated(product, root)[0]


def _show(product: str, root: Path, said: str) -> None:
    """What firn said about a model it accepted, on stderr and once per process tree."""
    remark = _TALLY.sub("", said).strip()
    if not remark:
        return
    digest = hashlib.sha256(f"{product}\n{_host_side(root)}\n{remark}".encode("utf-8")).hexdigest()
    if os.environ.get(SAID_ENV) == digest:
        return
    os.environ[SAID_ENV] = digest
    print(f"simplon: firn accepts the model of {product} and says (paths are below {root}):\n{remark}",
          file=sys.stderr)


def _packed(files: Mapping[str, bytes]) -> str:
    """The project as firn reads it, a tar in base64, because `run` hands on text."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as tar:
        for name, data in sorted(files.items()):
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return base64.b64encode(packed.getvalue()).decode("ascii")


def _generated(product: str, root: Path) -> tuple[str, str]:
    """`_rendered` for the model as it stands in the checkout, with the kernel's files beside it: the kernel's own, and
    never the copy `modelfiles.stage` made."""
    try:
        return _rendered(product, root, modelfiles.kernel_files(), modelfiles.model_files(root))
    except OSError as failed:
        _refuse(f"cannot read the model of {product}: {failed}")
    except context.ManifestUnreadable:
        raise
    except RuntimeError as missing:
        _refuse(f"the model of {product} cannot be read: {missing}")


def rendered(product: str, root: Path, kernel: modelfiles.KernelFiles, model: Mapping[str, bytes]) -> str:
    """The manifest firn makes of a `model` that need not be the one on disk, with a `kernel` that need not be today's
    (si#1422): nothing is handed on and nothing is shown. `ModelWrong` when firn refuses the model."""
    return _rendered(product, root, kernel, model)[0]


def _rendered(product: str, root: Path, kernel: modelfiles.KernelFiles, files: Mapping[str, bytes]) -> tuple[str, str]:
    """Run firn on the model: the manifest, and what firn said beside it. Four things can be wrong, and each has
    its own message: the docker client and its daemon, the image, the model, and a firn that does not answer."""
    firn = image(root)
    model = root / modelfiles.PROJECT_DIR
    project, output = _packed({**kernel.files, **files}), kernel.output
    if docker.bootstrap_here():
        docker.ensure_docker()
    if shutil.which("docker") is None:
        _refuse(f"docker is missing, and every command of {product} needs it to read the model "
                f"below {model}. Install docker, or Colima on macOS; on a CI runner "
                f"{docker.DOCKER_BOOTSTRAP_ENV}=1 lets the kernel bring it")
    result = _run_firn(product, firn, project, output)
    if result.rc == 125 and not result.timed_out and docker.reachable() and not _present(firn):
        _pull(firn, root)
        result = _run_firn(product, firn, project, output)
    said = (result.err or "").strip()
    if result.ok and result.out.strip():
        return result.out, said
    if result.timed_out:
        _refuse(f"firn gave no answer after {limits.FIRN_START:g} s and was stopped ({firn}, reading the model of "
                f"{product})")
    if result.not_started:
        _refuse(f"docker could not be started: {result.not_started}")
    if result.rc == _FIRN + 1:
        if old := _old_words(product, root, kernel, files, said):
            raise ModelWrong(f"simplon: {old}")
        raise ModelWrong(f"simplon: the model of {product} is wrong (paths are below {root}):\n{said}")
    if (result.rc < _NOT_UNPACKED or result.rc == 125) and not docker.reachable():
        state = "running, but this user may not use it" if "permission denied" in said else "installed but not running"
        _refuse(f"docker is {state}, and every command of {product} needs it to read the model. "
                f"docker says: {said}")
    if result.ok or result.rc == _NO_OUTPUT:
        _refuse(f"firn read the model of {product} and wrote no manifest: "
                f"{model} holds no simplon.manifest.Product. firn says:\n{said}")
    ended = f"firn ended with exit code {result.rc - _FIRN}" if _FIRN < result.rc < 125 \
        else f"the container of firn ended with exit code {result.rc}"
    _refuse(f"{ended} on the model of {product} ({firn}):\n{said}")


def _old_words(product: str, root: Path, kernel: modelfiles.KernelFiles, files: Mapping[str, bytes],
               said: str) -> str:
    """What is said of a model that is still in the words of an earlier release: firn's first error alone, and the way out
    last. firn names each word it cannot resolve, some hundred lines that one command answers."""
    old = modelwords.first_old(files) if kernel == modelfiles.kernel_files() else ""
    if not old:
        return ""
    how = context.ProductContext(product, root, root / modelfiles.PROJECT_DIR).with_the_launchers_paths(
        treeform.MIGRATE_MODEL)
    return (f"the model of {product} is written in the words of an earlier simplon, first on {old}\n"
            f"firn's first error of it: {_first_error(said)}\n{how}")


def _first_error(said: str) -> str:
    errors = [found.start() for found in re.finditer(r"^.*\berror\b", said, re.MULTILINE)]
    return said[errors[0]:errors[1] if len(errors) > 1 else None].strip() if errors else said.split("\n\n")[0]


def _run_firn(product: str, firn: str, project: str, output: str) -> Result:
    """One run. `--pull never`: the pull is a step of its own, with a message and a limit of its own."""
    name, flags = docker.lifecycle(product)
    argv = ["docker", "run", "--rm", "-i", "--pull", "never", "--network", "none", *flags,
            "--entrypoint", "/bin/sh", firn, "-c", _SCRIPT, "sh", output]
    with docker.stopped_on_interrupt(name):
        result = run(argv, input_text=project, timeout=limits.FIRN_START, terminal=False)
    if result.timed_out:
        docker.remove(name)               # the limit ended the client; the container is stopped by its name
    return result


def _present(firn: str) -> bool:
    return run(["docker", "image", "inspect", firn], timeout=limits.FIRN_START).ok


def _pull(firn: str, root: Path) -> None:
    print(f"simplon: pulling {firn}, which reads the model; once per machine", file=sys.stderr)
    pulled = run(["docker", "pull", "--quiet", firn], timeout=limits.FIRN_PULL, terminal=False)
    if pulled.ok:
        return
    said = (pulled.err or "").strip()
    if missing := docker.missing_helper(firn):
        _refuse(missing)
    if refused := docker.refused_pull(said, firn):
        _refuse(refused)
    if _NO_SUCH_TAG.search(said):
        pin = root / context.IMAGE_PIN
        where = f"the pin is in {pin}" if pin.exists() else "this version of simplon names it"
        _refuse(f"{firn} does not exist; {where}")
    if pulled.timed_out or _OFFLINE.search(said):
        _refuse(f"{firn} is not on this machine and its registry is not reachable; the first start needs the "
                f"network. docker says: {said}")
    _refuse(f"{firn} could not be pulled. docker says: {said}")


def _refuse(message: str) -> NoReturn:
    raise context.ManifestUnreadable(f"simplon: {message}")


def _remove_written() -> None:
    for pid, path in _written:
        if pid == os.getpid():
            try:
                path.unlink(missing_ok=True)
            except OSError as failed:
                print(f"simplon: could not remove {path}: {failed}", file=sys.stderr)


_armed = False


def _remove_at_the_end() -> None:
    """Have the file removed when this process ends: at its exit, and on a stop signal whose default action would
    end it without one. A signal somebody else handles is left to them, and so is one from another thread."""
    global _armed
    if _armed:
        return
    _armed = True
    atexit.register(_remove_written)
    if threading.current_thread() is not threading.main_thread():
        return
    for signum in (getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)):
        if signal.getsignal(signum) == signal.SIG_DFL:
            signal.signal(signum, _end)


def _end(signum: int, frame: object) -> None:
    """Remove the file and end by the same signal, so a stopped run still looks stopped."""
    _remove_written()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


#: `docker.stopped_on_interrupt` removes its container first and then hands the signal back to this one.
_end.ends_the_process = True  # type: ignore[attr-defined]
