"""A scaffolded product, driven the way its launcher drives it, and the package a product may have of its own.

Its own module because two test modules carried the same subprocess call, and si#671 changed what it runs.
"""
import os
import subprocess
import sys
from pathlib import Path

import simplon
from simplon.tasks import launchers

#: The kernel under test, as a PYTHONPATH entry.
KERNEL = str(Path(simplon.__file__).resolve().parents[1])

#: What `simplon init` wrote before si#671, cut to what makes a package an entry point: products still carry it.
PACKAGE = {
    "__init__.py": "",
    "__main__.py": "from .cli import main\n\nif __name__ == \"__main__\":\n    main()\n",
    "cli.py": '''from pathlib import Path

import typer

from simplon import cli
from simplon.kernel.product import StepFactoryContext
from simplon.manifest import context
from simplon.manifest.environments import LOCAL, Provider

CONTEXT = context.bootstrap("@@NAME@@", Path(__file__).resolve().parent)
app = typer.Typer(add_completion=False, no_args_is_help=True, help="The own package of @@NAME@@.")
_MANIFEST = CONTEXT.manifest()
cli.assemble(app, _MANIFEST, product=CONTEXT.name,
             step_context=StepFactoryContext.for_shim(CONTEXT.name, CONTEXT.root / "@@NAME@@.sh", _MANIFEST))


def main() -> None:
    cli.main(app=app, context=CONTEXT, aliases={"compile": "build"},
             environments=Provider("@@VAR@@", shim="./@@NAME@@.sh", valid_backends=(LOCAL,)))
''',
}


def own_package(root: Path, name: str, orch_dir: str, *, templated: bool = True) -> Path:
    """Give the product at `root` an entry package of its own; the package's directory."""
    package = root / launchers.pkg_dir_for(orch_dir, templated)
    package.mkdir(parents=True, exist_ok=True)
    for rel, text in PACKAGE.items():
        (package / rel).write_text(text.replace("@@NAME@@", name).replace("@@VAR@@", launchers.env_var_name(name)),
                                   encoding="utf-8")
    return package


def run(root: Path, name: str, argv: list[str], *, orch_dir: str = launchers.DEFAULT_ORCH_DIR,
        module: str = launchers.KERNEL_ENTRY, code: str | None = None,
        env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """`python -m <module> <argv>` (or `python -c <code>`) in a SUBPROCESS, with the environment both launchers
    export, so the context the entry point registers never leaks into the test process. PYTHONSAFEPATH keeps the
    current directory off sys.path."""
    block = root / orch_dir
    environ = {**os.environ, "PYTHONSAFEPATH": "1", "COLUMNS": "100",
               "LAUNCH_PRODUCT": name, "LAUNCH_ROOT": str(root), "LAUNCH_ORCH_DIR": str(block), "LAUNCH_MODULE": module,
               "PYTHONPATH": os.pathsep.join([KERNEL, str(block)]),
               **(env or {})}
    args = [sys.executable, "-c", code] if code is not None else [sys.executable, "-m", module, *argv]
    return subprocess.run(args, cwd=root, env=environ, capture_output=True, text=True, timeout=120)


def bodies(root: Path, name: str, *, orch_dir: str = launchers.DEFAULT_ORCH_DIR, head: str = "", **code: str) -> Path:
    """Bodies of the product's own for its scaffolded commands: `bodies(root, "fooctl", build="    return 0\\n")`
    writes them into `<block>/bodies.py` and names them in the manifest, as a product does. `head` is that
    module's top level."""
    manifest = root / f"{name}.yaml"
    text = manifest.read_text(encoding="utf-8")
    for task in code:
        placeholder = f'"simplon.cli.placeholder:{task}"'
        assert text.count(placeholder) == 1, f"the starter manifest no longer names {placeholder} once"
        text = text.replace(placeholder, f'"bodies:{task}"')
    manifest.write_text(text, encoding="utf-8")
    module = root / orch_dir / "bodies.py"
    module.write_text(head + "".join(f"\n\ndef {task}():\n{body}" for task, body in code.items()), encoding="utf-8")
    return module
