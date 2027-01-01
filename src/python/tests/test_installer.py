"""The one-line installer (si#1458) without network and docker: what it is rendered from, that a part of it does nothing, and
what it says before it loads anything. The runs that install are in test_installer_e2e.py. AAA throughout."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import simplon
import typed
from simplon.adapters import pypi
from simplon.cli import bootstrap
from simplon.kernel.run import Result
from simplon.manifest.context import TaskRefused

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "python" / "orchestrator"))
from orchestrator import installer  # noqa: E402 - the product's own module, only reachable from here

SITE = ROOT / "src" / "site"
LINES = yaml.safe_load((SITE / "data" / "install.yaml").read_text(encoding="utf-8"))
URL = "https://marcozwyssig.github.io/simplon/"
SCRIPTS = ("install.sh", "install.ps1")


def _render(script: str, **other: str) -> str:
    return installer.render(script, **{"version": "1.2.3", "sha256": "a" * 64, "image": "example.invalid/k:v1.2.3",
                                       "url": URL, **other})


@pytest.fixture
def machine(tmp_path):
    """A PATH with the few tools the script uses and no python3 or docker, and a way to run the script on it."""
    tools = tmp_path / "bin"
    tools.mkdir()
    for name in ("git", "grep", "head", "tail", "mktemp", "rm", "id", "cat", "touch", "sed"):
        (tools / name).symlink_to(str(shutil.which(name)))
    repo = tmp_path / "myctl"
    repo.mkdir()

    def run(text, *args, shell="sh", cwd=repo):
        return subprocess.run([str(shutil.which(shell)), "-s", "--", *args], input=text, cwd=cwd, capture_output=True, text=True,
                              timeout=60, env={"PATH": str(tools), "HOME": str(tmp_path), "TMPDIR": str(tmp_path)})
    run.repo, run.tools = repo, tools
    return run


#: A python3 of 2020: it says so, and it runs what it is given with that version.
OLD_PYTHON = f"""[ "$1" = -V ] && {{ echo Python 3.9.6; exit; }}
exec "{sys.executable}" -c 'import sys; sys.version_info = (3, 9, 6); exec(sys.argv[1])' "$3\""""


def _tool(tools: Path, name: str, body: str) -> None:
    (tools / name).unlink(missing_ok=True)
    (tools / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    (tools / name).chmod(0o755)


# --- one source for the line ------------------------------------------------------------------------------


@pytest.mark.parametrize("page", ["_index.md", "how/getting-started.md"])
def test_the_pages_show_the_line_from_its_one_source(page):
    assert "{{< install >}}" in (SITE / "content" / page).read_text(encoding="utf-8")


@pytest.mark.parametrize("script, key", [("install.sh", "shell"), ("install.ps1", "powershell")])
def test_the_readme_and_the_script_itself_show_the_same_line(script, key):
    line = LINES[key]
    assert URL + script in line
    assert f"\n    {line}\n" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"\n#   {line}\n" in _render(script)


@pytest.mark.parametrize("form", ["curl -fsSL {url}install.sh | sh -s -- myctl --dir .",
                                  "& ([scriptblock]::Create((irm {url}install.ps1))) myctl --dir ."])
def test_the_form_with_options_is_the_same_on_the_page_and_in_the_script(form):
    line = form.format(url=URL)
    assert line in (SITE / "content/how/getting-started.md").read_text(encoding="utf-8")
    assert any(line in _render(script) for script in SCRIPTS)


# --- what the scripts are ---------------------------------------------------------------------------------


@pytest.mark.parametrize("script", SCRIPTS)
def test_a_script_is_plain_ascii_that_an_old_powershell_reads_too(script):
    text = _render(script)
    assert text.isascii() and "\r" not in text


@pytest.mark.parametrize("script", SCRIPTS)
def test_a_script_takes_no_other_rights_and_no_policy(script):
    code = "\n".join(line for line in _render(script).splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"sudo|runas|Set-ExecutionPolicy|apt-get", code, re.IGNORECASE)


def test_the_powershell_script_never_ends_the_shell_it_runs_in():
    code = re.sub(r"sys\.exit", "", _render("install.ps1"))
    assert not re.search(r"^\s*exit\b|[{;]\s*exit\b", code, re.MULTILINE)


@pytest.mark.parametrize("shell", [name for name in ("sh", "bash", "dash", "zsh") if shutil.which(name)])
def test_a_script_that_arrived_only_in_part_does_nothing(machine, shell):
    # arrange: git is the first thing the script starts, and here it leaves a mark
    _tool(machine.tools, "git", f'touch "{machine.repo}/started"; exit 1')
    text = _render("install.sh")
    whole = len(text.rstrip("\n"))

    # act: every length near the end, where a cut could leave a call, and a sample of the rest
    for length in [*range(0, whole - 80, 211), *range(whole - 80, whole)]:
        done = machine(text[:length], shell=shell)

        # assert
        assert not (machine.repo / "started").exists(), f"the first {length} of {whole} characters started something"
        assert "simplon:" not in done.stderr

    # assert: the mark is one the whole script leaves
    machine(text, shell=shell)
    assert (machine.repo / "started").exists()


# --- what it says before it loads anything ----------------------------------------------------------------


def test_outside_a_repository_it_says_so_and_writes_nothing(machine):
    done = machine(_render("install.sh"))
    assert done.returncode == 1
    assert f"{machine.repo} is not in a git repository. Nothing was written." in done.stderr
    assert "git init myctl && cd myctl" in done.stderr and "python3" not in done.stderr, "and it stops there"
    assert not list(machine.repo.iterdir())


def test_without_git_it_says_how_to_get_it(machine):
    (machine.tools / "git").unlink()
    done = machine(_render("install.sh"))
    assert done.returncode == 1 and "git is missing. Nothing was written." in done.stderr


def test_a_product_that_is_there_is_named_with_what_to_type(machine):
    # arrange
    subprocess.run(["git", "init", "-q"], cwd=machine.repo, check=True)
    bootstrap.write("myctl", machine.repo)
    before = {path: path.read_bytes() for path in machine.repo.rglob("*") if path.is_file()}

    # act
    done = machine(_render("install.sh"))

    # assert
    assert done.returncode == 1
    assert "there is a simplon product here already" in done.stderr and "./myctl.sh help" in done.stderr
    assert {path: path.read_bytes() for path in machine.repo.rglob("*") if path.is_file()} == before


@pytest.mark.parametrize("python, docker, said", [
    (None, None, ("python3 is not on PATH", "docker is not on PATH")),
    (OLD_PYTHON, 'echo "no daemon there" >&2; exit 1',
     ("python3 is Python 3.9.6, and simplon needs 3.11 or newer", "docker does not answer: no daemon there")),
])
def test_with_neither_python_nor_docker_it_says_why_and_how_to_get_one(machine, python, docker, said):
    # arrange
    subprocess.run(["git", "init", "-q"], cwd=machine.repo, check=True)
    for name, body in (("python3", python), ("docker", docker)):
        if body:
            _tool(machine.tools, name, body)

    # act
    done = machine(_render("install.sh"))

    # assert
    assert done.returncode == 1 and all(each in done.stderr for each in said)
    assert "apt install python3" in done.stderr and "Nothing was written" in done.stderr
    assert [path.name for path in machine.repo.iterdir()] == [".git"]


def test_a_python_that_is_too_old_is_left_for_docker_and_the_launcher_is_told_too(machine):
    # arrange
    subprocess.run(["git", "init", "-q"], cwd=machine.repo, check=True)
    _tool(machine.tools, "python3", OLD_PYTHON)
    _tool(machine.tools, "docker", f'[ "$1" = version ] || printf "%s\\n" "$@" > "{machine.repo}/asked"')

    # act
    done = machine(_render("install.sh"), "myctl", "--dir", ".")

    # assert
    asked = (machine.repo / "asked").read_text(encoding="utf-8").splitlines()
    assert done.returncode == 0
    assert asked[-7:] == ["example.invalid/k:v1.2.3", "simplon", "init", "--image-pin=example.invalid/k:v1.2.3", "myctl", "--dir", "."]
    assert "export DELIVERY_ROUTE=container" in done.stderr


def _docker(machine, body: str) -> None:
    """A docker that answers, and does `body` when it is asked to run."""
    subprocess.run(["git", "init", "-q"], cwd=machine.repo, check=True)
    _tool(machine.tools, "docker", f'case $1 in version) ;; image) exit "${{NO_IMAGE:-0}}" ;; run) {body} ;; esac')


@pytest.mark.parametrize("args", [["myctl", "--launchers-only"], ["myctl", "--estate", "example.invalid/x"], ["myctl", "--estate"]])
def test_an_option_that_writes_no_product_goes_to_docker_without_an_image_pin(machine, args):
    _docker(machine, f'printf "%s\\n" "$@" > "{machine.repo}/asked"')
    done = machine(_render("install.sh"), *args)
    assert done.returncode == 0, done.stderr
    assert (machine.repo / "asked").read_text(encoding="utf-8").splitlines()[-len(args) - 3:] == [
        "example.invalid/k:v1.2.3", "simplon", "init", *args]


def test_what_docker_wrote_somewhere_else_is_no_success(machine):
    _docker(machine, f"echo \"Scaffolded 'myctl' under {machine.repo}/sub\"")
    done = machine(_render("install.sh"))
    assert done.returncode == 1 and f"{machine.repo}/sub/myctl.sh is not here" in done.stderr


@pytest.mark.parametrize("missing", [True, False])
def test_a_release_that_is_going_on_is_only_named_when_the_image_is_missing(machine, missing):
    _docker(machine, "exit 125")
    text = _render("install.sh")
    done = machine(f"export NO_IMAGE=1\n{text}" if missing else text)
    assert done.returncode == 1 and "Nothing was written" in done.stderr
    assert ("being released right now" in done.stderr) is missing
    assert ("does not share this folder" in done.stderr) is not missing


def test_a_linked_worktree_on_the_docker_way_is_told_to_name_the_product(machine):
    # arrange
    _docker(machine, "exit 3")
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@example.invalid"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "a"], cwd=machine.repo, check=True)
    tree = machine.repo.parent / "tree"
    subprocess.run([*git, "worktree", "add", "-q", str(tree)], cwd=machine.repo, check=True)

    # act
    done, named = machine(_render("install.sh"), cwd=tree), machine(_render("install.sh"), "myctl", "--dir", ".", cwd=tree)

    # assert
    assert done.returncode == 1 and "linked worktree or a submodule" in done.stderr and "-- myctl --dir ." in done.stderr
    assert "linked worktree" not in named.stderr, "and with a name it goes on"


def test_a_repository_of_somebody_else_is_not_answered_with_git_init(machine):
    _tool(machine.tools, "git", "echo \"fatal: detected dubious ownership in repository at '/r'\n"
                                "\tgit config --global --add safe.directory /r\" >&2; exit 128")
    done = machine(_render("install.sh"))
    assert done.returncode == 1 and "belongs to somebody else. Nothing was written." in done.stderr
    assert "--add safe.directory /r" in done.stderr and "git init" not in done.stderr


# --- --ask and --start (si#1461) ----------------------------------------------------------------------------


@pytest.mark.parametrize("args", [["--ask"], ["myctl", "--dir", ".", "--ask", "--start", "x:1"]])
def test_ask_without_a_terminal_is_refused_before_anything_is_looked_for(machine, args):
    # act: git is not even asked
    (machine.tools / "git").unlink()
    done = machine(_render("install.sh"), *args)

    # assert
    assert done.returncode == 1 and "--ask needs a terminal to ask at, and there is none here. Nothing was written." in done.stderr
    assert "git" not in done.stderr


@pytest.mark.parametrize("args", [["--start", "x:1"], ["--start=x:1", "--answer", "a=b"]])
def test_an_application_on_a_machine_without_python_says_what_is_needed(machine, args):
    # arrange
    _docker(machine, f'touch "{machine.repo}/ran"')

    # act
    done = machine(_render("install.sh"), "myctl", "--dir", ".", *args)

    # assert
    assert done.returncode == 1 and not (machine.repo / "ran").exists()
    assert "Python 3.11 or newer is needed on this machine for --start. Nothing was written." in done.stderr
    assert "python3 is not on PATH" in done.stderr


@pytest.mark.parametrize("args, says", [
    (["--ask"], "Python 3.11 or newer is needed on this machine for --ask."),
    (["myctl", "--start", "x:1", "--ask"], "Python 3.11 or newer is needed on this machine for --start and --ask."),
])
def test_ask_on_a_machine_without_python_says_what_is_needed(machine, tmp_path, args, says):
    # arrange: a terminal, and the script in a file, since the terminal is stdin here
    _docker(machine, f'touch "{machine.repo}/ran"')
    script = tmp_path / "install.sh"
    script.write_text(_render("install.sh"), encoding="ascii")

    # act
    rc, said = typed.at_a_terminal([str(shutil.which("sh")), str(script), *args], machine.repo, {"PATH": str(machine.tools), "HOME": str(tmp_path)}, [])

    # assert
    assert rc == 1 and says in said and not (machine.repo / "ran").exists(), said


def test_both_ways_hand_init_the_checksum_of_simplon(machine):
    """So that the new product has its lock without a question to PyPI, which the docker way could not ask (si#1459)."""
    named = f"simplon==1.2.3 --hash=sha256:{'a' * 64}"
    _docker(machine, 'printf "word: %s\\n" "$@"')
    done = machine(_render("install.sh"), "myctl", "--dir", ".")
    assert f"word: SIMPLON_WHEEL={named}\n" in done.stdout, done.stdout + done.stderr
    shell, power = map(_render, SCRIPTS)
    assert 'export SIMPLON_WHEEL="simplon==$version --hash=sha256:$sha256"' in shell
    assert power.count("SIMPLON_WHEEL") == 4, "for docker, for python, and as it was before"


# --- the lock and the command -----------------------------------------------------------------------------


def test_the_install_lock_holds_what_simplon_runs_on_and_no_tool_of_its_own_build():
    # arrange
    names = set(re.findall(r"^([a-z0-9._-]+)==", (ROOT / installer.INSTALL_LOCK).read_text(encoding="utf-8"), re.MULTILINE))

    # assert: a direct need, one behind an extra, one only Windows takes; and no test tool
    assert {"typer", "linkify-it-py", "colorama"} <= names
    assert not {"mypy", "pytest", "setuptools", "allure-pytest"} & names


def test_a_package_the_full_lock_does_not_name_is_not_invented():
    text = installer.runtime_lock("click==1 \\\n    --hash=sha256:aa\nmypy==2 \\\n    --hash=sha256:bb\n")
    assert text.endswith("--only-binary :all:\n\nclick==1 \\\n    --hash=sha256:aa\n")


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product with the artifacts `build` reads and writes, and a wheel of the version a test names."""
    class Context:
        root = tmp_path

        @staticmethod
        def manifest_data():
            return {"artifacts": {"dist": {"path": "dist"}, "oci": {"path": "image"}, "a": {"path": "install.sh"},
                                  "b": {"path": "install.ps1"}}, "site": {}}
    monkeypatch.setattr(installer.context, "current", lambda: Context)
    monkeypatch.setattr(installer.site, "declared", lambda data, root: SimpleNamespace(base_url=URL))

    monkeypatch.delenv("RELEASE_VERSION", raising=False)
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    world = SimpleNamespace(pypi={"w.whl": "a" * 64}, ghcr=Result(1, "", "Error: example: not found\n"))

    def files(name, version, uploaded=False):
        world.patient = uploaded
        if isinstance(world.pypi, Exception):
            raise world.pypi
        return tuple(pypi.File(name, "", sha256, "bdist_wheel") for name, sha256 in world.pypi.items())
    monkeypatch.setattr(installer.pypi, "files", files)
    monkeypatch.setattr(installer.githubpackages, "require_oras", lambda: None)
    monkeypatch.setattr(installer, "run", lambda argv, **limits: world.ghcr)

    def wheel(version, release="", dry_run=None):
        if release:
            monkeypatch.setenv("RELEASE_VERSION", release)
        if dry_run is not None:
            (tmp_path / "event.json").write_text(json.dumps({"inputs": {"dry_run": dry_run}}), encoding="utf-8")
            monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
        (tmp_path / "dist").mkdir()
        monkeypatch.setattr(installer.homebrewformula, "the_wheel", lambda dist: dist / "w.whl")
        monkeypatch.setattr(installer.homebrewformula, "wheel_meta", lambda path: SimpleNamespace(
            version=version, sha256="a" * 64, filename="w.whl"))
    return SimpleNamespace(root=tmp_path, wheel=wheel, world=world,
                           build=lambda: installer.build(wheel="dist", image="oci", shell="a", powershell="b"))


def _record(root: Path, text: str) -> None:
    (root / "image").mkdir()
    (root / "image" / "kernel.digests.json").write_text(text, encoding="utf-8")


def test_a_release_names_its_image_by_the_digest_the_build_recorded(product):
    # arrange
    product.wheel("1.2.3", "v1.2.3")
    _record(product.root, json.dumps({"index": f"sha256:{'b' * 64}", "platforms": {}}))
    product.world.ghcr = Result(0, json.dumps({"digest": f"sha256:{'b' * 64}"}), "")

    # act
    product.build()

    # assert
    for script in SCRIPTS:
        text = (product.root / script).read_text(encoding="ascii")
        assert f"'ghcr.io/marcozwyssig/simplon:v1.2.3@sha256:{'b' * 64}'" in text and "NOT in this build" not in text


@pytest.mark.parametrize("record", [None, "{}", '{"index": "sha256:12"}'])
def test_a_release_without_a_digest_gets_no_installer(product, record):
    product.wheel("1.2.3", "v1.2.3")
    if record:
        _record(product.root, record)

    with pytest.raises(TaskRefused, match="digest"):
        product.build()
    assert not (product.root / "install.sh").exists()


DIGEST = f"sha256:{'b' * 64}"


@pytest.mark.parametrize("version, dry_run, world, said", [
    ("1.2.3", False, {"pypi": {"w.whl": "c" * 64}}, "PyPI has w.whl with sha256 ccc"),
    ("1.2.3", True, {"pypi": {"w.whl": "c" * 64}}, "PyPI has w.whl with sha256 ccc"),
    ("1.2.3", False, {"pypi": pypi.NotListed("gone")}, "a wheel PyPI has to have"),
    ("1.2.3", None, {"pypi": pypi.NotListed("gone")}, "a wheel PyPI has to have"),
    ("1.2.3", True, {"pypi": pypi.PyPIError("no answer")}, "is not known: no answer"),
    ("1.2.3", False, {"ghcr": Result(0, json.dumps({"digest": f"sha256:{'d' * 64}"}), "")}, "is sha256:ddd.* already"),
    ("1.2.3", False, {"ghcr": Result(1, "", "Error: denied\n")}, "is not known: Error: denied"),
    ("1.2.3", False, {}, "an image that has to be there, and ghcr.io/marcozwyssig/simplon:v1.2.3 is not"),
    ("1.2.4", False, {}, "is not of the release v1.2.3"),
])
def test_a_release_whose_files_are_not_what_the_world_gets_changes_no_installer(product, version, dry_run, world, said):
    # arrange
    product.wheel(version, "v1.2.3", dry_run)
    _record(product.root, json.dumps({"index": DIGEST}))
    vars(product.world).update(world)

    # act
    with pytest.raises(TaskRefused, match=said):
        product.build()

    # assert
    assert not (product.root / "install.sh").exists()


@pytest.mark.parametrize("dry_run, world", [
    (True, {}),
    (True, {"pypi": pypi.NotListed("not there yet")}),
    ("true", {"pypi": pypi.NotListed("not there yet")}),
    (False, {"ghcr": Result(0, json.dumps({"digest": DIGEST}), "")}),
])
def test_a_release_whose_files_are_the_worlds_or_a_dry_run_before_them_gets_its_installer(product, dry_run, world):
    product.wheel("1.2.3", "v1.2.3", dry_run)
    _record(product.root, json.dumps({"index": DIGEST}))
    vars(product.world).update(world)
    product.build()
    assert (product.root / "install.sh").is_file()
    assert product.world.patient is (dry_run is False)      # a dry run uploaded nothing to wait for


@pytest.mark.parametrize("version", ["1.2.3.post1.dev0+g1", "1.2.3"])
def test_a_build_that_is_no_release_says_that_its_image_is_not_held_to_a_digest(product, version):
    product.wheel(version)
    product.build()
    assert all("NOT in this build" in (product.root / script).read_text(encoding="ascii") for script in SCRIPTS)


def test_without_a_wheel_the_installer_is_refused_and_an_old_one_is_gone(product, tmp_path):
    # arrange
    (tmp_path / "install.sh").write_text("old", encoding="utf-8")

    # act
    with pytest.raises(TaskRefused, match="build wheel"):
        product.build()

    # assert
    assert not (tmp_path / "install.sh").exists()


@pytest.mark.parametrize("line, launcher, said", [
    ("true", "echo myctl", ""),
    ("exit 3", "echo myctl", "the line failed (rc=3)"),
    ("touch $TMPDIR/left", "echo myctl", "the line left left in the temporary folder"),
    ("true", "exit 4", "the launcher failed (rc=4)"),
    ("true", "echo", "the launcher ran and named no myctl"),
])
def test_the_line_on_this_machine_is_only_green_when_the_launcher_ran(tmp_path, line, launcher, said):
    write = f"printf '#!/bin/sh\\n{launcher}\\n' > myctl.sh; chmod +x myctl.sh; {line}"
    failed = installer._tried(["sh", "-c", write], tmp_path / "w\u00f6rk", "http://127.0.0.1:9/")
    assert failed.startswith(said) and bool(failed) == bool(said)


REFUSED = "echo '--ask needs a terminal' >&2; exit 1"


@pytest.mark.parametrize("without, with_one, said", [
    (REFUSED, "read x; echo 'What shall it be?'; touch myctl.sh", ""),
    ("touch myctl.sh", "true", "without a terminal it was not refused"), ("exit 1", "true", "without a terminal it was not refused"),
    ("touch left; " + REFUSED, "true", "without a terminal it was not refused"),
    (REFUSED, "echo 'What shall it be?'", "at a terminal it made no product"), (REFUSED, "touch myctl.sh", "at a terminal it made no product"),
    (REFUSED, "echo 'What shall it be?'; touch myctl.sh; exit 3", "at a terminal it made no product"),
])
def test_the_line_with_ask_is_only_green_when_it_was_refused_and_had_a_terminal(tmp_path, without, with_one, said):
    line = f"if [ -t 1 ] && (: </dev/tty); then {with_one}; else {without}; fi"
    failed = installer._asked(["sh", "-c", line], tmp_path / "w\u00f6rk", "http://127.0.0.1:9/")
    assert failed.startswith(said) and bool(failed) == bool(said)


@pytest.mark.parametrize("tried, asked, rc", [("", "", 0), ("the line failed", "", 1), ("", "it was not refused", 1)])
def test_the_command_says_what_the_line_did(product, monkeypatch, tried, asked, rc):
    product.wheel("1.2.3")
    (product.root / "dist" / "w.whl").write_bytes(b"")
    monkeypatch.setattr(installer, "_tried", lambda *args: tried)
    monkeypatch.setattr(installer, "_asked", lambda *args: asked)
    assert installer.check(wheel="dist") == rc


def test_windows_is_asked_with_both_powershells(monkeypatch):
    monkeypatch.setattr(installer.os, "name", "nt")
    shells, asking = installer._shells("{load} http://x/{name} | {into}"), installer._asking("http://x/")
    monkeypatch.undo()
    assert {name: argv[-1] for name, argv in shells.items()} == dict.fromkeys(
        ("powershell", "pwsh"), "irm http://x/install.ps1 | iex")
    assert {name: argv[-1] for name, argv in asking.items()} == dict.fromkeys(
        ("powershell", "pwsh"), "& ([scriptblock]::Create((irm http://x/install.ps1))) myctl --dir . --ask")
    assert not [argv for argv in asking.values() if "-NonInteractive" in argv]


# --- `simplon init`, which the installer calls ------------------------------------------------------------


PINNED_IMAGE = f"ghcr.io/marcozwyssig/simplon:v{bootstrap.released_pin(simplon.__version__)}"


@pytest.mark.parametrize("image", [PINNED_IMAGE, f"{PINNED_IMAGE}@sha256:{'c' * 64}"])
def test_image_pin_writes_the_image_it_is_given(tmp_path, capsys, image):
    # act
    assert bootstrap.main(["init", "myctl", "--dir", str(tmp_path), f"--image-pin={image}"]) == 0

    # assert
    lines = (tmp_path / "deploy/image/image.pin").read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if not line.startswith("#")] == [image]
    assert capsys.readouterr().out.rstrip().endswith("help"), "the last line is the command to type next"


@pytest.mark.parametrize("image", ["ghcr.io/marcozwyssig/simplon:v0.0.1", "ghcr.io/marcozwyssig/simplon",
                                   f"{PINNED_IMAGE}@sha256:12", f"{PINNED_IMAGE}\nmore"])
def test_an_image_of_another_version_or_a_broken_reference_is_refused(tmp_path, capsys, image):
    assert bootstrap.main(["init", "myctl", "--dir", str(tmp_path), f"--image-pin={image}"]) != 0
    assert "is no image of simplon" in capsys.readouterr().err and not list(tmp_path.iterdir())


def test_without_image_pin_there_is_none(tmp_path):
    bootstrap.main(["init", "myctl", "--dir", str(tmp_path)])
    assert not (tmp_path / "deploy").exists()


@pytest.mark.parametrize("other", [["--launchers-only"], ["--estate", "example.invalid/x"]])
def test_image_pin_is_refused_where_nothing_would_write_it(tmp_path, other):
    with pytest.raises(SystemExit) as refused:
        bootstrap.main(["init", "myctl", "--dir", str(tmp_path), f"--image-pin={PINNED_IMAGE}", *other])
    assert refused.value.code == 2 and not list(tmp_path.iterdir())


@pytest.mark.parametrize("stopped", [OSError(28, "No space left on device"), KeyboardInterrupt()])
@pytest.mark.parametrize("after", [0, 3, 8, "ignore"])
def test_a_disk_that_fills_up_or_a_ctrl_c_leaves_the_tree_as_it_was(tmp_path, monkeypatch, capsys, stopped, after):
    # arrange: a repository with files of its own, and a write that stops in the middle of one
    (tmp_path / ".gitignore").write_text("mine\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "own.txt").write_text("mine", encoding="utf-8")
    before = {path: path.is_file() and path.read_bytes() for path in tmp_path.rglob("*")}
    whole, count = Path.write_text, iter(range(100))

    def write_text(self, data, *args, **kwargs):
        if next(count) == after:
            whole(self, data[:5], encoding="utf-8")
            raise stopped
        return whole(self, data, *args, **kwargs)

    def ignore(path, block):
        with path.open("a", encoding="utf-8") as handle:
            handle.write(block[:5])
        raise stopped
    monkeypatch.setattr(Path, "write_text", write_text)
    if after == "ignore":
        monkeypatch.setattr(bootstrap, "apply_ignore_block", ignore)

    # act
    argv = ["init", "myctl", "--dir", str(tmp_path)]
    if isinstance(stopped, OSError):
        assert bootstrap.main(argv) == 2
        assert "No space left on device. Nothing of it stays" in capsys.readouterr().err
    else:
        with pytest.raises(KeyboardInterrupt):
            bootstrap.main(argv)

    # assert
    assert {path: path.is_file() and path.read_bytes() for path in tmp_path.rglob("*")} == before


def test_what_cannot_be_removed_again_is_named(tmp_path, monkeypatch, capsys):
    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    def kept(self, missing_ok=False):
        raise OSError(30, "Read-only file system", str(self))
    monkeypatch.setattr(Path, "write_text", full)
    monkeypatch.setattr(Path, "unlink", kept)
    assert bootstrap.main(["init", "myctl", "--dir", str(tmp_path)]) == 2
    assert "could not be removed again: [Errno 30] Read-only file system" in capsys.readouterr().err


def test_a_place_that_cannot_be_written_is_a_sentence_and_not_a_traceback(tmp_path, capsys):
    # arrange: a file where the directory would go, which holds for root too
    (tmp_path / "file").write_text("", encoding="utf-8")

    # act
    rc = bootstrap.main(["init", "myctl", "--dir", str(tmp_path / "file" / "sub")])

    # assert
    assert rc == 2 and "cannot write the skeleton under" in capsys.readouterr().err
