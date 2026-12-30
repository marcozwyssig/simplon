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
from simplon.cli import bootstrap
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
    for name in ("git", "grep", "head", "tail", "mktemp", "rm", "id", "cat", "touch"):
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

    def wheel(version):
        (tmp_path / "dist").mkdir()
        monkeypatch.setattr(installer.homebrewformula, "the_wheel", lambda dist: dist / "w.whl")
        monkeypatch.setattr(installer.homebrewformula, "wheel_meta", lambda path: SimpleNamespace(
            version=version, sha256="a" * 64, filename="w.whl"))
    return SimpleNamespace(root=tmp_path, wheel=wheel,
                           build=lambda: installer.build(wheel="dist", image="oci", shell="a", powershell="b"))


def _record(root: Path, text: str) -> None:
    (root / "image").mkdir()
    (root / "image" / "kernel.digests.json").write_text(text, encoding="utf-8")


def test_a_release_names_its_image_by_the_digest_the_build_recorded(product):
    # arrange
    product.wheel("1.2.3")
    _record(product.root, json.dumps({"index": f"sha256:{'b' * 64}", "platforms": {}}))

    # act
    product.build()

    # assert
    for script in SCRIPTS:
        text = (product.root / script).read_text(encoding="ascii")
        assert f"'ghcr.io/marcozwyssig/simplon:v1.2.3@sha256:{'b' * 64}'" in text and "NOT in this build" not in text


@pytest.mark.parametrize("record", [None, "{}", '{"index": "sha256:12"}'])
def test_a_release_without_a_digest_gets_no_installer(product, record):
    product.wheel("1.2.3")
    if record:
        _record(product.root, record)

    with pytest.raises(TaskRefused, match="digest"):
        product.build()
    assert not (product.root / "install.sh").exists()


def test_a_build_that_is_no_release_says_that_its_image_is_not_held_to_a_digest(product):
    product.wheel("1.2.3.post1.dev0+g1")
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


def test_a_place_that_cannot_be_written_is_a_sentence_and_not_a_traceback(tmp_path, capsys):
    # arrange: a file where the directory would go, which holds for root too
    (tmp_path / "file").write_text("", encoding="utf-8")

    # act
    rc = bootstrap.main(["init", "myctl", "--dir", str(tmp_path / "file" / "sub")])

    # assert
    assert rc == 2 and "cannot write the skeleton under" in capsys.readouterr().err
