"""A command's `env: pass:` - variables forwarded BY NAME into the kernel's container (si#467), and from there
to that command's `toolchain:run` line only (si#492).

Asked by firn (firn#1041): `release publish-extension` needs `VSCE_PAT`, the name `vsce` reads, and the
container route forwarded a fixed list that did not carry it. Decided by Marco 2026-10-16 (si#467 comment
6224039695): the list is declared in the manifest, rendered into both launchers by `simplon init`, forwarded
by name only, exported back as `DELIVERY_ENV_PASS` so the kernel can refuse a stale launcher, and forwarded
by name on `toolchain:run` lines too. si#492 (Marco, 2026-11-11) moved the list onto the command: the launcher
forwards the UNION of every command's list, and `launcher: env: pass:` is refused by name. That the names
reach only the declaring command's `toolchain:run` line is driven through the CLI in `test_toolchain_cli.py`.

DRIVEN WHERE IT CAN BE: the `.sh` launcher is run against a fake `docker` that records its argv (the harness
of `test_launch_container.py`), so "never a value" is asserted on the line a shell really assembled, not on
the template's text. The `.cmd` is held as text, for the reason that module gives: there is no Windows here.

AAA; the name states the behaviour under test.
"""
import os
import subprocess
import sys

import pytest

import scaffolds
from conftest import ROOT
from simplon.cli import bootstrap
from simplon.manifest import launcherenv, load as manifest
from simplon.tasks import toolchain
from test_launch_container import _product, _run
from test_launcher_venv_interpreter import _product as venv_product

SECRET = "s3cret-value-that-must-not-appear"

#: si#1170: what the scaffold's own `release tag` derives (the App token and the release job's decision).
SCAFFOLD = "GH_APP_TOKEN RELEASE_TAG_TOKEN"


def _declare(root, build="", check=""):
    """The scaffold's `build` and `check` commands, each with the `env: pass:` list given (none when empty)."""
    path = root / "democtl.yaml"
    text = path.read_text(encoding="utf-8")
    for command, names, more in (("build", build, ""), ("check", check, ", level: system, type: functional")):
        if names:
            anchor = f"{command}: {{ command: {command}{more} }}"
            assert text.count(anchor) == 1, anchor
            text = text.replace(anchor, f"{command}: {{ command: {command}{more}, env: {{ pass: [{names}] }} }}")
    path.write_text(text, encoding="utf-8")


def _declaring(tmp_path):
    """A scaffolded product whose `build` passes VSCE_PAT and whose `check` passes a name nobody sets, so the
    launcher forwards the union of two commands' lists; launchers re-rendered."""
    root = _product(tmp_path)
    _declare(root, build="VSCE_PAT", check="NOT_SET_ANYWHERE")
    assert bootstrap.main(["init", "democtl", "--dir", str(root), "--launchers-only"]) == 0
    return root


def _env_without(*names):
    return {k: v for k, v in os.environ.items() if k not in names}


# --- the launcher: by name, never a value, unset stays unset ------------------------------------------


def test_a_declared_name_crosses_by_name_and_its_value_is_on_no_docker_line(tmp_path):
    # arrange
    root = _declaring(tmp_path)

    # act
    done = _run(root, "support", "doctor", env={"VSCE_PAT": SECRET})

    # assert: the kernel's line carries the name, and no docker line carries the value
    assert done.returncode == 0, done.stderr
    assert done.docker
    assert " -e VSCE_PAT " in f" {done.docker[-1]} "
    for line in done.docker:
        assert SECRET not in line
    assert SECRET not in done.stdout + done.stderr


def test_a_declared_name_never_reaches_the_install_or_the_check_container(tmp_path):
    """si#757: the dependency install resolves third-party packages (and may build an sdist), and the check
    runs on the same line. Neither needs a command's secret, so neither container is handed the name."""
    # arrange
    root = _declaring(tmp_path)

    # act
    done = _run(root, "support", "doctor", env={"VSCE_PAT": SECRET})

    # assert: the install and the check ran, and only the kernel's own line names VSCE_PAT
    assert done.returncode == 0, done.stderr
    assert len(done.docker) == 3, done.docker
    install, check, kernel = done.docker
    assert "pip install --user" in install
    assert "python -I -c" in check
    assert "python -u -m" in kernel
    for line in (install, check):
        assert " -e VSCE_PAT " not in f" {line} ", line
    assert " -e VSCE_PAT " in f" {kernel} "


@pytest.mark.parametrize("name", ["DEMOCTL_TOKEN", "DELIVERY_TOKEN", "GH_TOKEN"])
def test_a_declared_name_the_launcher_forwards_anyway_is_on_the_kernels_line_alone(tmp_path, name):
    """si#757, completed: the declaration decides where a name goes, whichever namespace it is written in."""
    # arrange
    root = _product(tmp_path)
    _declare(root, build=name)
    assert bootstrap.main(["init", "democtl", "--dir", str(root), "--launchers-only"]) == 0

    # act
    done = _run(root, "support", "doctor", env={name: SECRET, "DEMOCTL_OTHER": "x"})

    # assert: once, on the third line; an undeclared name of the product's own is on all three, as before
    assert done.returncode == 0, done.stderr
    assert [f" {line} ".count(f" -e {name} ") for line in done.docker] == [0, 0, 1], done.docker
    assert [f" {line} ".count(" -e DEMOCTL_OTHER ") for line in done.docker] == [1, 1, 1], done.docker


def test_the_venv_routes_install_runs_without_the_declared_names_and_the_kernel_with_them(tmp_path):
    """The same rule where there is no container, for a name bash cannot hold as a variable too (si#824)."""
    # arrange: a whole venv whose pip records the names it was started with, and a kernel that does the same
    venv = venv_product(tmp_path)
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True, timeout=300)
    record = "import os, pathlib\npathlib.Path({!r}).write_text(' '.join(os.environ))\n"
    (venv / "bin" / "pip").write_text(f"#!{venv}/bin/python\n" + record.format(str(tmp_path / "pip.names")))
    (venv / "bin" / "pip").chmod(0o755)
    (venv.parent / "orchestrator" / "__main__.py").write_text(record.format(str(tmp_path / "kernel.names")))
    (tmp_path / "demo.sh").write_text(bootstrap._render_launcher(
        "demo", "launch.sh.j2", "deploy/orchestrator", ("DEMO_TOKEN", "my-haus_PASSWORD"), module="orchestrator"))
    declared = {"DEMO_TOKEN", "my-haus_PASSWORD"}
    env = {**_env_without("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"), "DELIVERY_ROUTE": "venv", "DEMO_OTHER": "x",
           **dict.fromkeys(declared, SECRET)}

    # act
    done = subprocess.run(["bash", str(tmp_path / "demo.sh")], capture_output=True, text=True, env=env, timeout=300)

    # assert
    assert done.returncode == 0, done.stderr
    install, kernel = (set((tmp_path / f"{who}.names").read_text().split()) for who in ("pip", "kernel"))
    assert "DEMO_OTHER" in install and not declared & install
    assert declared <= kernel


def test_a_declared_name_the_host_does_not_set_is_not_forwarded_at_all(tmp_path):
    # arrange
    root = _declaring(tmp_path)

    # act
    done = _run(root, "support", "doctor")

    # assert: no `-e NOT_SET_ANYWHERE`, so the container has no such variable rather than an empty one
    assert done.returncode == 0, done.stderr
    assert not any(" -e NOT_SET_ANYWHERE " in f" {line} " for line in done.docker), done.docker


def test_the_launcher_exports_the_list_it_was_rendered_with(tmp_path):
    # arrange
    root = _declaring(tmp_path)

    # act
    done = _run(root, "support", "doctor", env={"DELIVERY_ENV_PASS": "FORGED"})

    # assert: the names, as rendered; a host value of the variable is not what crosses
    last = done.docker[-1]
    assert f"-e DELIVERY_ENV_PASS=VSCE_PAT NOT_SET_ANYWHERE {SCAFFOLD}" in last
    assert "FORGED" not in last


def test_without_the_section_the_boundary_is_what_it_was(tmp_path):
    # arrange: the scaffold declares nothing
    root = _product(tmp_path)

    # act
    done = _run(root, "support", "doctor", env={"VSCE_PAT": SECRET})

    # assert: nothing crosses that the fixed list does not name, and the export says only what the scaffold's own
    # `release tag` derives (si#1170)
    last = done.docker[-1]
    assert "VSCE_PAT" not in last
    assert f"-e DELIVERY_ENV_PASS={SCAFFOLD} " in last


def test_launchers_only_renders_the_manifests_list_into_both_launchers(tmp_path):
    # arrange / act
    root = _declaring(tmp_path)

    # assert
    assert f'LAUNCH_ENV_PASS="VSCE_PAT NOT_SET_ANYWHERE {SCAFFOLD}"' in (root / "democtl.sh").read_text(encoding="utf-8")
    cmd = (root / "democtl.cmd").read_text(encoding="utf-8")
    assert f'set "LAUNCH_ENV_PASS=VSCE_PAT NOT_SET_ANYWHERE {SCAFFOLD}"' in cmd


def test_the_batch_launcher_forwards_the_list_by_name_and_exports_it(tmp_path):
    # arrange
    cmd = bootstrap._render_launcher("democtl", "launch.cmd.j2", "deploy/provision/orchestrator",
                                     ("VSCE_PAT",))

    # assert: through `:pass`, which passes `-e NAME` only for a defined name and only on the kernel's own
    # line (si#757: never the install's or the check's), and the export
    assert "for %%N in (%LAUNCH_ENV_PASS%) do call :pass %%N" in cmd
    assert 'set "DOCKER_PASS=%DOCKER_PASS% -e %~1"' in cmd
    runs = [line.strip() for line in cmd.splitlines() if line.strip().startswith("docker run ")]
    assert len(runs) == 5, runs   # does the lock fit, install, check, stamp, kernel
    assert [line for line in runs if "%DOCKER_PASS%" in line] == [runs[-1]]
    assert "python -u -m" in runs[-1]
    assert '-e "DELIVERY_ENV_PASS=%LAUNCH_ENV_PASS%"' in cmd
    assert 'if /i "%~1"=="DELIVERY_ENV_PASS" goto :eof' in cmd
    # a declared name in one of the namespaces is left to `:pass`, before `:forward` puts it on every line
    forward = cmd.split("\n:forward\n")[1].split("\n:pass\n")[0]
    left = 'for %%P in (%LAUNCH_ENV_PASS%) do if /i "%~1"=="%%P" goto :eof'
    assert left in forward and forward.index(left) < forward.index('set "DOCKER_ENV=')


def test_the_batch_launchers_venv_install_runs_without_the_declared_names():
    """Text only, as the rest of the `.cmd`: there is no Windows here to run it on."""
    cmd = bootstrap._render_launcher("democtl", "launch.cmd.j2", "deploy/provision/orchestrator", ("VSCE_PAT",))

    lines = [line.strip() for line in cmd.split("\n:venv_ready\n")[1].splitlines()]
    at = next(i for i, line in enumerate(lines) if "-m pip install" in line)

    assert lines[at - 2:at] == ["setlocal", 'for %%N in (%LAUNCH_ENV_PASS%) do set "%%N="']
    assert "endlocal" in lines[at + 1:]


def test_a_broken_section_stops_launchers_only_with_the_loaders_sentence(tmp_path, capsys):
    # arrange
    root = _product(tmp_path)
    _declare(root, build="HOME")
    before = (root / "democtl.sh").read_text(encoding="utf-8")

    # act
    rc = bootstrap.main(["init", "democtl", "--dir", str(root), "--launchers-only"])

    # assert
    assert rc == 2
    assert "names HOME, which the launcher sets on the kernel's container itself" in capsys.readouterr().err
    assert (root / "democtl.sh").read_text(encoding="utf-8") == before


# --- the kernel: a stale launcher is red on the container route, and only there ----------------------


def _kernel(root, env):
    """The scaffolded product's CLI, in THIS worktree's kernel, as the launcher's `inside` branch runs it."""
    return scaffolds.run(root, "democtl", ["--help"], env={
        **{name: "" for name in ("DELIVERY_ENV_PASS", "DELIVERY_ROUTE")},
        # a launcher of this kernel's: its fixed names agree (si#1156)
        launcherenv.FORWARDED_EXPORTED: " ".join(launcherenv.FORWARDED), **env})


def test_a_launcher_rendered_before_the_list_changed_is_refused_on_the_container_route(tmp_path):
    # arrange: the manifest gained a name the launcher was never rendered with
    root = _declaring(tmp_path)

    # act
    done = _kernel(root, {"DELIVERY_ROUTE": "inside", "DELIVERY_ENV_PASS": "VSCE_PAT"})

    # assert
    assert done.returncode != 0
    assert "does not forward NOT_SET_ANYWHERE" in done.stderr
    assert "simplon init --dir . --launchers-only" in done.stderr


def test_a_launcher_from_before_the_section_existed_is_refused_once_the_manifest_declares_one(tmp_path):
    # arrange: an old launcher exports nothing at all
    root = _declaring(tmp_path)

    # act
    done = _kernel(root, {"DELIVERY_ROUTE": "inside"})

    # assert
    assert done.returncode != 0
    assert "does not forward VSCE_PAT, NOT_SET_ANYWHERE" in done.stderr


def test_a_launcher_that_agrees_with_the_manifest_runs(tmp_path):
    # arrange
    root = _declaring(tmp_path)

    # act
    done = _kernel(root, {"DELIVERY_ROUTE": "inside", "DELIVERY_ENV_PASS": f"VSCE_PAT NOT_SET_ANYWHERE {SCAFFOLD}"})

    # assert
    assert done.returncode == 0, done.stderr


def test_the_venv_route_is_not_compared(tmp_path):
    # arrange: there is no container on the venv route, so no launcher copy to be stale
    root = _declaring(tmp_path)

    # act
    done = _kernel(root, {})

    # assert
    assert done.returncode == 0, done.stderr


def test_a_fresh_scaffold_runs_on_the_container_route(tmp_path):
    """si#1170: the starter manifest's `release tag` derives names, so `simplon init` renders them into the launchers
    it writes (`bootstrap.starter_env_pass`); with an empty list a fresh product would be refused by its own check."""
    # arrange
    root = _product(tmp_path)
    (line,) = [line for line in (root / "democtl.sh").read_text(encoding="utf-8").splitlines()
               if line.startswith("LAUNCH_ENV_PASS=")]

    # act
    done = _kernel(root, {"DELIVERY_ROUTE": "inside", "DELIVERY_ENV_PASS": line.split("=", 1)[1].strip('"')})

    # assert
    assert done.returncode == 0, done.stderr
    assert line == f'LAUNCH_ENV_PASS="{SCAFFOLD}"'


def test_a_launcher_from_before_the_derived_names_is_refused_with_the_way_out(tmp_path):
    """si#1170: what every product with a `release tag` meets after the kernel bump on the container route, until it
    re-renders its launchers - stated rather than a token lost at the container boundary."""
    # arrange
    root = _product(tmp_path)

    # act
    done = _kernel(root, {"DELIVERY_ROUTE": "inside"})

    # assert
    said = " ".join((done.stdout + done.stderr).split())
    assert done.returncode == 1
    assert "does not forward GH_APP_TOKEN, RELEASE_TAG_TOKEN" in said
    # the sentence names where derived names come from, `release:tag` and `release:open-vsx` among them, and the one
    # way out the kernel documents
    assert "`release:tag`" in said and "`release:open-vsx`" in said
    assert f"`{launcherenv.FIX}`" in said


def test_the_stale_sentence_names_a_name_still_forwarded_after_it_left_the_manifest():
    # act
    said = launcherenv.stale_launcher(("A",), {"DELIVERY_ENV_PASS": "A OLD"}, "./x.sh")

    # assert
    assert said is not None
    assert "still forwards OLD" in said


# --- toolchain:run: the same names, by name ----------------------------------------------------------


def test_a_toolchain_line_forwards_each_passed_name_by_name():
    # arrange
    cfg = toolchain.Toolchain(image="alpine:3.20", argv=["true"], env={"MODE": "ci"})

    # act
    line = toolchain.docker_argv(cfg, root=ROOT, product="democtl", instance="", extra=[],
                                 passes=("VSCE_PAT",))

    # assert: `-e VSCE_PAT` as two argv elements, no `VSCE_PAT=` anywhere, before the manifest's own env
    at = line.index("VSCE_PAT")
    assert line[at - 1] == "-e"
    assert not any(arg.startswith("VSCE_PAT=") for arg in line)
    assert at < line.index("MODE=ci")


def test_a_toolchain_line_without_passes_is_unchanged():
    # arrange
    cfg = toolchain.Toolchain(image="alpine:3.20", argv=["true"])

    # act / assert
    assert (toolchain.docker_argv(cfg, root=ROOT, product="democtl", instance="", extra=[])
            == toolchain.docker_argv(cfg, root=ROOT, product="democtl", instance="", extra=[], passes=()))


# --- the loader: what a command's `env:` may say ---------------------------------------------------------

_BASE = """\
product: democtl
words: 2
commands:
  x: { impl: "m:f", help: x }
ci:
  build:
    tasks:
      x: { command: x{env} }
      y: { command: x }
      both: { help: both, depends_on: [x, y]{aggregate_env} }
"""


def _doc(env="", aggregate_env=""):
    return _BASE.replace("{env}", env).replace("{aggregate_env}", aggregate_env)


@pytest.mark.parametrize(("env", "said"), [
    (", env: [VSCE_PAT]", "task 'build x': `env:` must be a mapping"),
    (", env: { pas: [VSCE_PAT] }", "task 'build x': `env:` does not take pas"),
    (", env: { pass: VSCE_PAT }", "task 'build x': `env: pass:` must be a list of variable names"),
    (", env: { pass: [VSCE-PAT] }", "names 'VSCE-PAT', which is not an environment variable name"),
    (", env: { pass: [PYTHONPATH] }", "names PYTHONPATH, which the launcher sets"),
    (", env: { pass: [LAUNCH_ANYTHING] }", "names LAUNCH_ANYTHING, which the launcher sets"),
    (", env: { pass: [DELIVERY_ROUTE] }", "names DELIVERY_ROUTE, which the launcher sets"),
])
def test_the_loader_refuses_an_env_that_would_forward_nothing_or_break_the_container(env, said):
    # act / assert
    with pytest.raises(ValueError, match=None) as caught:
        manifest.load(_doc(env=env))
    assert said in str(caught.value)


def test_the_retired_launcher_section_is_refused_with_the_way_out():
    # act / assert: si#492 - one form, not two (#33); the old one fails loudly rather than forwarding
    with pytest.raises(ValueError) as caught:
        manifest.load(_doc() + "launcher:\n  env:\n    pass: [VSCE_PAT]\n")
    said = str(caught.value)
    assert "the 'launcher' section is gone (si#492)" in said
    assert "`env: { pass: [NAME, ...] }` on each command" in said


def test_the_launchers_list_is_the_union_of_the_task_commands_lists(tmp_path):
    # arrange: two commands, one name shared
    import yaml
    doc = yaml.safe_load(_doc(env=", env: { pass: [VSCE_PAT, SHARED] }").replace(
        "y: { command: x }", "y: { command: x, env: { pass: [SHARED, OTHER] } }"))

    # act / assert: in the order written, each name once
    assert launcherenv.declared(doc, derive=lambda task: ()) == ("VSCE_PAT", "SHARED", "OTHER")


def test_each_member_of_an_aggregate_keeps_its_own_list():
    # arrange: si#492 Q3 C - members x (VSCE_PAT) and y (none) under one aggregate
    text = _doc(env=", env: { pass: [VSCE_PAT] }")

    # act
    loaded = manifest.load(text)

    # assert: no member gains a sibling's names, and the aggregate carries none
    build = loaded.tasks["build"]
    assert build["x"].env_pass == ("VSCE_PAT",)
    assert build["y"].env_pass == ()
    assert not hasattr(build["both"], "env_pass")


def test_the_launchers_union_leaves_an_aggregates_env_out():
    # arrange: the raw union is read before any load (`simplon init --launchers-only`), so it must not count
    # what the loader refuses below
    import yaml
    text = _doc(env=", env: { pass: [VSCE_PAT] }", aggregate_env=", env: { pass: [AGGREGATE_ONLY] }")

    # act / assert
    assert launcherenv.declared(yaml.safe_load(text), derive=lambda task: ()) == ("VSCE_PAT",)


def test_an_env_on_an_aggregate_is_refused_and_points_at_the_members():
    # arrange: si#492, decided by Marco 2026-11-11 - an aggregate runs no `toolchain:run` line, so the names
    # would reach nothing; diagnosis
    text = _doc(aggregate_env=", env: { pass: [VSCE_PAT] }")

    # act / assert
    with pytest.raises(ValueError) as caught:
        manifest.load(text)
    said = str(caught.value)
    assert "aggregate 'build both' declares `env:`" in said
    assert "on the member commands" in said


def test_names_the_launcher_already_forwards_are_accepted_quietly():
    # act
    names = launcherenv.of_command({"pass": ["GH_TOKEN", "DEMOCTL_X", "DELIVERY_OTHER"]}, "build x")

    # assert
    assert names == ("GH_TOKEN", "DEMOCTL_X", "DELIVERY_OTHER")


def test_the_refused_names_are_read_off_the_launchers_and_not_typed_here():
    # assert: every `-e NAME=` the container line writes, in both templates
    sets = launcherenv.launcher_sets()
    for name in ("DELIVERY_ROUTE", "DELIVERY_HOST_ROOT", "DELIVERY_MOUNT_ROOT", "DELIVERY_ENV_PASS",
                 "PYTHONPATH", "PYTHONUSERBASE", "HOME", "LAUNCH_PRODUCT", "LAUNCH_IMAGE_PIN"):
        assert name in sets


# --- si#1156: the fixed names are fingerprinted too ----------------------------------------------------


def _current(names: str = "A") -> dict[str, str]:
    """The environment a launcher rendered by this kernel hands the kernel's container."""
    return {"DELIVERY_ENV_PASS": names, launcherenv.FORWARDED_EXPORTED: " ".join(launcherenv.FORWARDED)}


def test_a_launcher_rendered_with_the_current_fixed_names_is_not_stale():
    # act / assert
    assert launcherenv.stale_launcher(("A",), _current(), "./x.sh") is None


def test_a_launcher_from_before_the_fixed_names_were_exported_is_stale_and_says_which_it_drops():
    """si#1156. A launcher rendered before the runner's GITHUB_* names joined the fixed list forwards the
    same `env: pass:` union and still drops them; without this, `release:tag` read an Actions run as one
    started by hand and nothing said the launcher was the cause."""
    # act
    said = launcherenv.stale_launcher(("A",), {"DELIVERY_ENV_PASS": "A"}, "./x.sh")

    # assert
    assert said is not None
    assert "GITHUB_REF" in said and "GITHUB_ACTOR" in said
    assert launcherenv.FIX in said


def test_a_launcher_whose_fixed_names_differ_names_what_it_still_forwards():
    # arrange
    environ = {**_current(), launcherenv.FORWARDED_EXPORTED: " ".join((*launcherenv.FORWARDED, "RETIRED_NAME"))}

    # act
    said = launcherenv.stale_launcher(("A",), environ, "./x.sh")

    # assert
    assert said is not None and "RETIRED_NAME" in said


def test_both_rendered_launchers_export_the_fixed_names_they_forward():
    """The fingerprint is rendered from the same placeholder the forwarding is, in both templates."""
    from simplon.cli import bootstrap
    expected = " ".join(launcherenv.FORWARDED)
    for template in ("launch.sh.j2", "launch.cmd.j2"):
        # act
        text = bootstrap._render_launcher("foo-ctl", template, "deploy/orchestrator")

        # assert
        assert f'-e "{launcherenv.FORWARDED_EXPORTED}={expected}"' in text, template
    assert launcherenv.FORWARDED_EXPORTED in launcherenv.launcher_sets()
