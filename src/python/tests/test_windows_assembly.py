"""si#1263: a CLI assembles on a host without the Unix-only modules, which is what Windows is.

`assemble` resolves every leaf's impl when the CLI is built, so one task module that imports `pwd` at
module level stops EVERY command on Windows, not only its own: firn's `build native-windows` died there on
simplon 0.70.0 (`simplon.tasks.build_image_file` -> `imagefile` -> `import pwd`) before any task ran.

WHY BLOCKED MODULES AND NOT A WINDOWS RUNNER. The suite runs on Linux, so the Unix-only modules are
blocked the way Python itself spells "not here": `sys.modules[name] = None` makes `import name` raise
ImportError. Each check runs in a child interpreter, because a module this suite already imported is
cached with its `pwd` reference and would hide the defect, and because blocking in this process would
reach every other test. This holds the IMPORT half only: what a task does on Windows once it runs is the
real run's to show (the ticket's last point), and a blocked import cannot stand in for it.
It blocks MODULES, not attributes: a module-level `os.getuid()` or `signal.SIGKILL`, which exist on Linux
and not on Windows, stays green here. None exists today (checked by reading, 2026-12-18); one added later
is the real Windows run's to catch.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import simplon
from simplon.cli import bootstrap

from conftest import ROOT

#: The modules the CPython standard library has on Unix and not on Windows, which a kernel module might
#: reach for: the ticket's list.
UNIX_ONLY = ("pwd", "grp", "fcntl", "termios", "resource", "pty", "tty")

#: Where `simplon` is imported from in this run, so the child sees the same kernel and not an installed one.
KERNEL_SRC = Path(simplon.__file__).resolve().parents[1]

_BLOCK = f"import sys\nfor _name in {UNIX_ONLY!r}:\n    sys.modules[_name] = None\n"


def _run_blocked(code: str, *, cwd: Path, pythonpath: list[Path]) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(p) for p in [KERNEL_SRC, *pythonpath]))
    return subprocess.run([sys.executable, "-c", _BLOCK + code], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=300)


def test_every_kernel_module_imports_without_the_unix_only_modules():
    """A new module-level `import pwd` anywhere in the kernel turns this red, naming the module."""
    code = textwrap.dedent("""\
        import importlib, pkgutil, simplon
        names = [info.name for info in pkgutil.walk_packages(simplon.__path__, "simplon.")]
        failed = []
        for name in names:
            try:
                importlib.import_module(name)
            except ImportError as exc:
                failed.append(f"{name}: {exc}")
        print(len(names))
        print("\\n".join(failed))
        sys.exit(1 if failed else 0)
    """)
    done = _run_blocked(code, cwd=ROOT, pythonpath=[])
    assert done.returncode == 0, f"modules that import a Unix-only module at import time:\n{done.stdout}{done.stderr}"
    # The walk reached the kernel: tasks and adapters are where the ticket's imports lived.
    assert int(done.stdout.split()[0]) > 100, done.stdout


def test_the_kernels_own_cli_assembles_without_the_unix_only_modules():
    """simplon's own composition root places `support runner privileges`, whose module imported `pwd`."""
    done = _run_blocked("import orchestrator.cli\nprint(len(orchestrator.cli.app.registered_groups))",
                        cwd=ROOT, pythonpath=[ROOT / "src" / "python" / "orchestrator"])
    assert done.returncode == 0, done.stderr
    assert int(done.stdout.strip()) > 0, done.stdout


#: firn's shape where it met the defect, cut down to the leaves that reach host and platform task modules:
#: the image file the release copies out (`build:image-file`, the module of the ticket's traceback), the
#: native Windows build and its check on the host (`build:compile`, `test:host-file`), and the CI-host
#: preparation (`runner:privileges`, the other module-level `import pwd`).
_BUILD = """\
build: { command: build }
binary-amd64:
  command: "build:image-file"
  consumes: { image: demo }
  produces: { file: demo-linux-amd64 }
  with: { inside: /demo, source: local }
native-windows:
  command: "build:compile"
  produces: { binary: demo-windows-amd64 }
  with: { tool: gradle, target: ":cli:nativeCompile", timeout: 3600 }
  ci: { cadence: manual, platforms: [windows-x64] }
"""
_TEST = """\
check: { command: check, level: system, type: functional }
native-windows-version:
  command: "test:host-file"
  level: system
  consumes: { file: demo-windows-amd64 }
  produces: { test-result: demo-windows-amd64-version }
  with: { argv: "--version", expect: "demo", timeout: 60 }
"""
_SUPPORT = """\
  groups:
    runner:
      tasks:
        privileges: { command: "runner:privileges" }
"""
_ARTIFACTS = """\
artifacts:
  demo:
    kind: image
    registry: ghcr.io
    repository: example/demo
    dockerfile: Dockerfile
    context: .
    platforms: [linux/amd64]
  demo-linux-amd64:
    kind: file
    path: build/files/demo-linux-amd64
    platform: linux/amd64
  demo-windows-amd64:
    kind: binary
    path: build/native/demo.exe
    platform: windows/amd64
  demo-windows-amd64-version: { kind: test-result, path: build/test/demo-windows-amd64-version.json }
"""


def _product(target: Path) -> Path:
    """A scaffolded product whose manifest places the leaves above; its orchestrator directory."""
    bootstrap.write("demo", target)
    manifest = target / "demo.yaml"
    text = manifest.read_text()
    for anchor, replacement in (("      build: { command: build }\n", textwrap.indent(_BUILD, "      ")),
                                ("      check: { command: check, level: system, type: functional }\n", textwrap.indent(_TEST, "      ")),
                                ('    install: { command: "support:install" }\n',
                                 '    install: { command: "support:install" }\n' + _SUPPORT)):
        assert text.count(anchor) == 1, f"the scaffold no longer carries {anchor.strip()!r} once"
        text = text.replace(anchor, replacement)
    manifest.write_text(text + "\n" + _ARTIFACTS)
    return target / bootstrap.DEFAULT_ORCH_DIR


def test_a_product_cli_with_host_and_platform_tasks_assembles_without_the_unix_only_modules(tmp_path):
    orch = _product(tmp_path)
    probe = ("import os\n"
             f"os.environ.update(LAUNCH_PRODUCT='demo', LAUNCH_ROOT={str(tmp_path)!r})\n"
             "from simplon.cli import product\n"
             "ctx = product.product_context()\n"
             "product.app_for(ctx)\n"
             "mf = ctx.manifest()\n"
             "print([getattr(mf.spec_for(g, n), 'impl', '') for g, names in mf.groups.items() for n in names])\n")
    done = _run_blocked(probe, cwd=tmp_path, pythonpath=[orch])
    assert done.returncode == 0, done.stderr
    for module in ("build_image_file", "build_compile", "test_host_file", "runner_privileges"):
        assert f"simplon.tasks.{module}:" in done.stdout, f"{module} was not placed, so this proves nothing about it"
