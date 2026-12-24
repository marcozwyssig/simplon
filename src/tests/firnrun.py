"""Run the pinned firn image over a firn project, the way `toolchain:run` would (si#371)."""
from pathlib import Path

from simplon.adapters import modelstart
from simplon.kernel.run import Result, run
from simplon.tasks import toolchain

#: The firn simplon's own gates run (si#645). Not restated here, so the suite cannot test a firn the gates no longer
#: run: `test_modelstart` holds the kernel's constant and every firn pin of simplon's manifest together.
FIRN_IMAGE: str = modelstart.FIRN_IMAGE


def firn_rc(project: Path, *argv: str, cwd: str = "", image: str = FIRN_IMAGE) -> tuple[int, str]:
    """(rc, stdout) of `firn <argv>` started in `project/<cwd>`, as the caller, with no network. `image` is
    the pinned firn unless a test needs another release's report."""
    result = firn_result(project, *argv, cwd=cwd, image=image)
    return result.rc, result.out


def firn_result(project: Path, *argv: str, cwd: str = "", image: str = FIRN_IMAGE) -> Result:
    """The whole outcome of `firn <argv>`, for a test whose failure message must say what firn said: firn
    writes its refusals that are not diagnostics (E107 no firn.toml, E500 a bad argument) and docker its own
    errors to stderr, so stdout alone reads as an empty message (CI on #768)."""
    body = {"image": image, "workdir": "/workspace", "argv": list(argv)}
    if cwd:
        body["cwd"] = cwd
    cfg = toolchain.declared(body, where="firn")
    line = toolchain.docker_argv(cfg, root=project, product="firn-test", instance="", extra=[],
                                 network="none")
    return run(line, capture=True)


def said(result: Result) -> str:
    """What firn (or docker) said, both streams: the message for an `assert rc == 0`."""
    return f"stdout:\n{result.out}\nstderr:\n{result.err}"
