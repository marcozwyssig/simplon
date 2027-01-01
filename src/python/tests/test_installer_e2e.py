"""The one-line installer (si#1458) on machines that have next to nothing: a wheel of this tree on a server on this machine, the
script loaded from there by the line the website shows, in containers of Debian, Alpine and Microsoft's PowerShell. What simplon
needs comes from PyPI. AAA throughout.

NOT PROVEN HERE: Windows, Windows PowerShell 5.1 and macOS. Nothing here runs them."""
from __future__ import annotations

import http.server
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
import zipfile
from functools import partial
from pathlib import Path

import pytest

import packageindex
import starterimage
import typed
from conftest import docker_is_usable
import simplon
from simplon.adapters import pyvenv
from simplon.cli import bootstrap
from simplon.manifest import context
from simplon.tasks import homebrewformula

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src" / "python" / "orchestrator"))
from orchestrator import installer  # noqa: E402 - the product's own module, only reachable from here

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker answers here")

RUN = f"si1458-{uuid.uuid4().hex[:8]}"
APT = "RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git curl ca-certificates"
MACHINES = {
    "debian-python": f"FROM debian:13-slim\n{APT} python3 zsh >/dev/null\n",
    "debian-nothing": f"FROM debian:13-slim\n{APT} >/dev/null\n",
    "alpine-python": "FROM alpine:3.22\nRUN apk add -q git curl bash python3\n",
    "alpine-docker": "FROM docker:29-cli\nRUN apk add -q git curl bash\n",
    "powershell": f"FROM mcr.microsoft.com/powershell:7.5-debian-12\n{APT} python3-venv >/dev/null\n"
                  "COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker\n",
}


class Served:
    """What the server gives out: a directory, which a test may add to."""

    def __init__(self, directory: Path, url: str) -> None:
        self.directory, self.url = directory, url


@pytest.fixture(scope="module")
def images():
    """Builds a machine once, when the first test asks for it."""
    built: dict[str, str] = {}

    def image(name: str, dockerfile: str = "", directory: "Path | None" = None, version: str = "latest") -> str:
        if name not in built:
            tag = f"{RUN}-{name}:{version}"
            cmd = ["docker", "build", "-q", "-t", tag, "-f", "-", str(directory or Path(__file__).parent / "generated")]
            # A package server that stops answering held one build for ten minutes; it takes seconds. So: asked again.
            for last in (False, False, True):
                try:
                    subprocess.run(cmd, input=dockerfile or MACHINES[name], text=True, check=True, capture_output=True, timeout=200)
                    break
                except subprocess.TimeoutExpired:
                    if last:
                        raise
            built[name] = tag
        return built[name]
    yield image
    if built:
        subprocess.run(["docker", "rmi", "-f", *built.values()], capture_output=True, timeout=120)


@pytest.fixture(scope="module")
def served(tmp_path_factory, images):
    site = tmp_path_factory.mktemp("site")
    index = site / "simple" / "simplon"
    index.mkdir(parents=True)
    source = tmp_path_factory.mktemp("source") / "simplon"
    # A clone of what is here, so that a build leaves nothing in the checkout and takes what is not committed yet, too.
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(ROOT), str(source)], check=True, timeout=120)
    shutil.copytree(ROOT / "src" / "python" / "simplon", source / "src/python/simplon", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "_version.py"))
    for name in ("pyproject.toml", "setup.py"):
        shutil.copy2(ROOT / name, source / name)
    # As a release: the wheel, the pin in the product and the tag of the image are one version.
    subprocess.run([sys.executable, "-m", "build", "--wheel", "--outdir", str(index), str(source)], check=True, timeout=600,
                   capture_output=True, env={**os.environ, "SETUPTOOLS_SCM_PRETEND_VERSION": bootstrap.released_pin(simplon.__version__)})
    wheel = homebrewformula.wheel_meta(homebrewformula.the_wheel(index))
    def listed(directory: Path, held: "homebrewformula.WheelMeta") -> None:
        """A page with the checksum, as PyPI's has it."""
        link = f'<a href="{held.filename}#sha256={held.sha256}">{held.filename}</a>'
        (directory / "index.html").write_text(link, encoding="utf-8")
    listed(index, wheel)
    # The published image of the last release, with this tree's simplon in it: the release builds the real one.
    version = f"v{wheel.version}"
    released = f"{context.KERNEL_REPOSITORY}:{version}"

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(packageindex.Index, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"

    def write(prefix: str = "", **other: str) -> None:
        for script in ("install.sh", "install.ps1"):
            text = installer.render(script, **{"version": wheel.version, "sha256": wheel.sha256, "url": url,
                                               "image": f"{RUN}-kernel:{version}", **other})
            (site / f"{prefix}{script}").write_text(text, encoding="ascii")
    write()
    write("wrong-", sha256="0" * 64)
    write("wrongpip-", pip_sha256="0" * 64)
    write("wrongimage-", image=f"{released}@sha256:{'0' * 64}")
    # The same simplon, but it names other bytes for one package it needs.
    other = site / "other" / "simplon"
    other.mkdir(parents=True)
    broken = other / Path(homebrewformula.the_wheel(index)).name
    with zipfile.ZipFile(homebrewformula.the_wheel(index)) as old, zipfile.ZipFile(broken, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "simplon/install.lock":
                head, typer, rest = re.split(r"(?m)^(?=typer==|typing-extensions==)", data.decode(), maxsplit=2)
                data = (head + re.sub("sha256:[0-9a-f]{64}", "sha256:" + "0" * 64, typer) + rest).encode()
            new.writestr(name, data)
    listed(other, homebrewformula.wheel_meta(broken))
    write("wrongpackage-", sha256=homebrewformula.wheel_meta(broken).sha256)
    found = Served(site, url)
    found.kernel = lambda: images("kernel", f"FROM {released}\nUSER root\nCOPY *.whl /tmp/w/\n"
                                            "RUN pip install -q --no-deps --force-reinstall --root-user-action=ignore /tmp/w/*.whl\n",
                                  index, version)
    yield found
    server.shutdown()


@pytest.fixture
def on(images, served):
    """Runs one command line on one machine, without a terminal; LINE is what the website shows."""
    def run(machine: str, command: str, *docker: str, script: str = "install.sh") -> "subprocess.CompletedProcess[str]":
        shell = ["pwsh", "-NoProfile", "-NonInteractive", "-c"] if machine == "powershell" else ["sh", "-c"]
        return subprocess.run(
            ["docker", "run", "--rm", "--init", "--network", "host", "-e", f"PIP_INDEX_URL={served.url}simple/",
             "-e", f"LINE=curl -fsSL {served.url}{script}",
             "-e", f"URL={served.url}", "-e", "LANG=C.UTF-8", *docker, images(machine), *shell, command],
            capture_output=True, text=True, errors="replace", timeout=600)
    return run


# A repository with a space and an umlaut in its path, whose remote names the product, and the check that nothing stayed.
NEW = 'mkdir "/my wörk" && cd "/my wörk" && git init -q && git remote add origin https://example.invalid/myctl.git'
LEFT = '[ -z "$(ls -A /tmp)" ] && [ ! -e ~/.cache ] && echo nothing left'


@pytest.mark.parametrize("machine, shell", [("debian-python", "sh"), ("debian-python", "zsh"), ("alpine-python", "sh")])
def test_with_python_alone_the_line_sets_up_a_product_whose_launcher_runs(on, machine, shell):
    done = on(machine, f'{NEW} && $LINE | {shell}; echo "rc=$?"; {LEFT}; git status --short; ./myctl.sh help')

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Type next:  ./myctl.sh help\nrc=0\n" in done.stdout
    assert "\nnothing left\n" in done.stdout
    assert "?? myctl.sh" in done.stdout and "deploy/" not in done.stdout
    assert "Usage: ./myctl.sh [OPTIONS] COMMAND" in done.stdout
    assert "?? src/" in done.stdout and "by version" not in done.stdout + done.stderr


def test_without_any_pip_the_first_run_takes_the_pinned_one_and_installs_by_checksum(on):
    done = on("debian-python", f'{NEW} && $LINE | sh && rm "$(command -v apt-get)" && ./myctl.sh help; echo "rc=$?"; '
                               'ls -A src/python/orchestrator/.venv; src/python/orchestrator/.venv/bin/pip --version')

    assert "\nrc=0\n" in done.stdout and "loading a pinned pip" in done.stderr, done.stdout + done.stderr
    assert "\n.deps-hashed\n" in done.stdout and ".whl" not in done.stdout
    assert f"\npip {pyvenv.PIP_WHEEL.split('-')[1]} " in done.stdout


def _on_the_daemons_machine(tmp_path: Path, name: str) -> tuple[Path, list[str]]:
    repo = tmp_path / name
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    socket = os.stat("/var/run/docker.sock").st_gid
    return repo, ["-v", "/var/run/docker.sock:/var/run/docker.sock", "-v", f"{tmp_path}:{tmp_path}", "-w", str(repo),
                  "--user", f"{os.getuid()}:{os.getgid()}", "--group-add", str(socket), "-e", "HOME=/tmp",
                  "-e", "DELIVERY_DIST_CACHE=off", "-e", f"DELIVERY_DIR_CACHE={tmp_path}/caches"]


def test_a_colon_and_a_comma_in_the_path_are_no_words_to_docker(on, served, tmp_path):
    served.kernel()
    repo, here = _on_the_daemons_machine(tmp_path, "a: b,c")
    done = on("alpine-docker", "$LINE | sh -s -- myctl --dir .", *here)
    assert done.returncode == 0, done.stderr
    assert (repo / "myctl.sh").is_file()


@pytest.mark.parametrize("machine, line", [
    ("alpine-docker", "$LINE | sh -s -- myctl --dir ."),
    ("powershell", "$env:DELIVERY_ROUTE = 'container'; & ([scriptblock]::Create((irm $env:URL/install.ps1))) myctl --dir ."),
])
@pytest.mark.parametrize("there", [True, False])
def test_a_docker_that_does_not_see_this_folder_is_no_success(on, served, tmp_path, machine, line, there):
    # arrange: the repository is in the container only, as in one with the socket of a docker elsewhere
    served.kernel()
    path = tmp_path / "elsewhere"
    if there:
        path.mkdir()

    # act
    done = on(machine, f"mkdir -p {path}; cd {path}; git init -q .; {line}", "-v", "/var/run/docker.sock:/var/run/docker.sock")

    # assert
    said = done.stdout + done.stderr
    assert done.returncode == 1, said
    assert ("myctl.sh is not here" if there else "does not share this folder") in said
    assert path.exists() is there, "and docker made no folder of that name"


def test_powershell_on_a_console_of_another_code_page_takes_the_very_folder(on, served, tmp_path):
    # arrange
    served.kernel()
    repo, here = _on_the_daemons_machine(tmp_path, "my wörk")

    # act
    done = on("powershell", "[Console]::OutputEncoding = [Text.Encoding]::GetEncoding(28591); $env:DELIVERY_ROUTE = 'container'; "
              "& ([scriptblock]::Create((irm $env:URL/install.ps1))) myctl --dir .; \"page: $([Console]::OutputEncoding.CodePage)\"", *here)

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert (repo / "myctl.sh").is_file() and [each.name for each in tmp_path.iterdir()] == ["my wörk"]
    assert "page: 28591" in done.stdout


@pytest.mark.parametrize("machine", ["debian-python", "alpine-python"])
def test_the_settings_a_person_has_for_pip_send_nothing_elsewhere(on, machine):
    # act: each one by itself, in a repository of its own
    each = "mkdir /r$n; cd /r$n; git init -q; $LINE | env PIP_$set sh -s -- myctl --dir . >/dev/null && test -f myctl.sh && echo ok $set"
    done = on(machine, f"n=0; for set in TARGET=/t PREFIX=/t ROOT=/t USER=1; do n=$((n+1)); {each}; done; ls -d /t /root/.local; ls -A /tmp")

    # assert
    assert done.stdout == "ok TARGET=/t\nok PREFIX=/t\nok ROOT=/t\nok USER=1\n", done.stdout + done.stderr


def test_the_settings_a_person_has_for_pip_send_nothing_elsewhere_in_powershell_either(on):
    done = on("powershell", "mkdir /r | Out-Null; cd /r; git init -q; $env:PIP_TARGET = '/t'; "
              "& ([scriptblock]::Create((irm $env:URL/install.ps1))) myctl --dir .; \"there: $(Test-Path myctl.sh) $(Test-Path /t)\"")
    assert "there: True False\n" in done.stdout, done.stdout + done.stderr


def test_a_temporary_folder_that_runs_no_program_is_said_with_what_helps(on):
    done = on("debian-python", f'{NEW} && $LINE | sh; echo "rc=$?"; ls -A; ls -A /tmp; export TMPDIR="$HOME"; $LINE | sh; echo "rc=$?"',
              "--tmpfs", "/tmp:noexec")
    assert done.stdout.startswith("rc=1\n.git\n") and done.stdout.endswith("rc=0\n"), done.stdout + done.stderr
    assert 'export TMPDIR="$HOME"' in done.stderr


def test_with_docker_alone_the_line_sets_up_a_product_whose_launcher_runs(on, served, tmp_path):
    # arrange: the daemon is this machine's, so the repository has to stand at one path here and there
    served.kernel()
    repo, here = _on_the_daemons_machine(tmp_path, "my wörk")

    # act
    outside = on("alpine-docker", "$LINE | sh -s -- myctl --dir /elsewhere", *here)
    done = on("alpine-docker", '$LINE | sh -s -- myctl --dir . ; echo "rc=$?"; ./myctl.sh help', *here)

    # assert: what would have been written in the container only is refused, and not reported as done
    assert outside.returncode == 1 and "cannot write the skeleton under /elsewhere" in outside.stderr
    assert done.returncode == 0, done.stdout + done.stderr
    assert "python3 is not on PATH, so simplon" in done.stderr
    assert f"Scaffolded 'myctl' under {repo}" in done.stdout and "Type next:  ./myctl.sh help\nrc=0\n" in done.stdout
    assert (repo / "deploy/image/image.pin").is_file() and (repo / "myctl.sh").stat().st_uid == os.getuid()
    assert "Usage: ./myctl.sh [OPTIONS] COMMAND" in done.stdout


def test_an_image_that_is_not_there_yet_is_said_and_nothing_is_written(on, served, tmp_path):
    # arrange
    text = (served.directory / "install.sh").read_text(encoding="ascii")
    (served.directory / "early.sh").write_text(re.sub("(?m)^image=.*", "image=127.0.0.1:9/simplon:v0", text), encoding="ascii")
    here = ["-v", "/var/run/docker.sock:/var/run/docker.sock"]

    # act
    done = on("alpine-docker", f'{NEW} && $LINE | sh; echo "rc=$?"; ls -A', *here, script="early.sh")

    # assert
    assert done.stdout == "rc=1\n.git\n"
    assert "simplon is being released right now" in done.stderr


def test_with_neither_it_names_both(on):
    done = on("debian-nothing", f'{NEW} && $LINE | sh; echo "rc=$?"; ls -A')

    assert done.stdout == "rc=1\n.git\n"
    assert "python3 is not on PATH" in done.stderr and "docker is not on PATH" in done.stderr


def test_another_checksum_installs_nothing(on):
    done = on("debian-python", f'{NEW} && $LINE | sh; echo "rc=$?"; ls -A; ls -A /tmp', script="wrong-install.sh")

    assert done.stdout == "rc=1\n.git\n"
    assert "DO NOT MATCH THE HASHES" in done.stderr and "Nothing was written." in done.stderr


def test_another_pip_than_the_named_one_is_not_run(on):
    done = on("debian-python", f'{NEW} && $LINE | sh; echo "rc=$?"; ls -A; ls -A /tmp', script="wrongpip-install.sh")

    assert done.stdout == "rc=1\n.git\n"
    assert "py3-none-any.whl has another checksum than 000" in done.stderr and "Nothing was written." in done.stderr


@pytest.mark.parametrize("machine", ["debian-python", "alpine-python"])
def test_a_package_simplon_needs_with_another_checksum_stops_it(on, served, machine):
    done = on(machine, f'{NEW} && $LINE | sh; echo "rc=$?"; ls -A; ls -A /tmp', "-e", f"PIP_INDEX_URL={served.url}other/",
              script="wrongpackage-install.sh")

    assert done.stdout == "rc=1\n.git\n"
    assert "DO NOT MATCH THE HASHES" in done.stderr and "typer" in done.stderr and "Nothing was written." in done.stderr


def test_an_image_with_another_digest_than_the_named_one_is_not_run(on):
    done = on("alpine-docker", f'{NEW} && $LINE | sh; echo "rc=$?"; ls -A', "-v", "/var/run/docker.sock:/var/run/docker.sock",
              script="wrongimage-install.sh")

    assert done.stdout == "rc=1\n.git\n"
    assert "docker could not run ghcr.io/" in done.stderr and "Nothing was written." in done.stderr


def test_a_file_in_the_way_stops_it_and_stays(on):
    done = on("alpine-python", f'{NEW} && echo mine > myctl.yaml && $LINE | sh; echo "rc=$?"; ls -A; cat myctl.yaml')

    assert done.stdout == "rc=1\n.git\nmyctl.yaml\nmine\n"
    assert "refusing to overwrite, nothing was written" in done.stderr and "myctl.yaml" in done.stderr


@pytest.mark.parametrize("signal, rc", [("INT", 130), ("TERM", 143), ("HUP", 129)])
def test_a_run_that_is_stopped_leaves_nothing(on, signal, rc):
    # act: as the terminal does it, to the whole process group of the script, while pip has folders of its own
    done = on("debian-python", f"{NEW} && $LINE > /install.sh && exec bash -c '"
              "set -m; sh /install.sh & p=$!; until ls -d /tmp/pip-[a-z]* /tmp/*/pip-[a-z]* 2>/dev/null | grep -q .; do "
              "kill -0 $p 2>/dev/null || { wait $p; echo ended before pip had a folder: $?; exit; }; sleep 0.05; done; "
              f"kill -{signal} -$p; wait $p; echo rc=$?; ls -A; ls -A /tmp'")

    assert done.stdout == f"rc={rc}\n.git\n", done.stderr


def test_powershell_sets_up_a_product_whose_launcher_runs(on):
    done = on("powershell", "mkdir '/my wörk' | Out-Null; cd '/my wörk'; git init -q; "
              "& ([scriptblock]::Create((irm $env:URL/install.ps1))) myctl --dir .; \"left: $(@(Get-ChildItem /tmp -Filter simplon-*).Count)\"; ./myctl.sh help")

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Type next:  ./myctl.sh help" in done.stdout and "left: 0\n" in done.stdout
    assert "Usage: ./myctl.sh [OPTIONS] COMMAND" in done.stdout


def test_powershell_fails_for_a_caller_and_leaves_the_shell_open(on):
    done = on("powershell", "mkdir /myctl | Out-Null; cd /myctl; git init -q; "
              "try { irm $env:URL/wrong-install.ps1 | iex } catch { \"caught: $_\" }; 'still here'; (Get-ChildItem -Force).Name; cd /; "
              "irm $env:URL/install.ps1 | iex; 'not reached'")

    assert "caught: simplon: simplon " in done.stdout and "was not installed" in done.stdout
    assert "still here\n.git\n" in done.stdout and "is not in a git repository. Nothing was written." in done.stdout
    assert done.returncode == 1 and "not reached" not in done.stdout


def test_a_powershell_script_that_arrived_only_in_part_does_nothing(on, served):
    # arrange: every length near the end, where a cut could leave a call, and a sample of the rest
    text = (served.directory / "install.ps1").read_text(encoding="ascii")
    whole = len(text.rstrip("\n"))
    lengths = [*range(0, whole - 60, 397), *range(whole - 60, whole)]

    # act: git is the first thing the script starts, and here it leaves a mark
    done = on("powershell", "function git { 'STARTED' | Out-Host; $global:LASTEXITCODE = 1 }; $all = irm $env:URL/install.ps1; "
              f"foreach ($n in {','.join(map(str, lengths))}) {{ try {{ $all.Substring(0, $n) | iex }} catch {{ }} }}; 'whole'; "
              "try { $all | iex } catch { \"caught: $_\" }", "-w", "/")

    # assert
    before, _, after = done.stdout.partition("whole\n")
    assert "simplon:" not in before and "STARTED" not in before, before
    assert "caught: simplon: " in after


# --- --ask (si#1461) ---------------------------------------------------------------------------------------


@pytest.fixture
def at(images, served):
    """`on` at a terminal, with somebody who types."""
    def run(machine: str, command: str, talk: "list[tuple[str, str | None]]", *docker: str) -> "tuple[int, str]":
        shell = ["pwsh", "-NoProfile", "-c"] if machine == "powershell" else ["sh", "-c"]
        return typed.at_a_terminal(
            ["docker", "run", "--rm", "--init", "-it", "--network", "host", "-e", f"PIP_INDEX_URL={served.url}simple/",
             "-e", f"LINE=curl -fsSL {served.url}install.sh",
             "-e", f"URL={served.url}", "-e", "LANG=C.UTF-8", "-e", "TERM=dumb", *docker, images(machine), *shell, command],
            Path("/"), dict(os.environ), talk)
    return run


@pytest.mark.parametrize("machine, line", [
    ("debian-python", "$LINE | sh -s -- myctl --dir . --ask"), ("alpine-python", "$LINE | sh -s -- myctl --dir . --ask"),
    ("powershell", "& ([scriptblock]::Create((irm $env:URL/install.ps1))) myctl --dir . --ask"),
])
def test_ask_brings_the_terminal_to_init_though_the_script_came_through_the_pipe(at, machine, line):
    # act: Enter takes the empty product
    rc, said = at(machine, f"mkdir /myctl; cd /myctl; git init -q; {line}", [("Choose [1]: ", "")])

    # assert
    assert rc == 0, said
    assert "What shall it be?" in said and "Type next:  ./myctl.sh help" in said


def test_powershell_refuses_ask_without_a_terminal_and_start_without_python(on):
    done = on("powershell", "mkdir /myctl | Out-Null; cd /myctl; git init -q; $all = [scriptblock]::Create((irm $env:URL/install.ps1)); "
              "try { & $all --ask } catch { \"caught: $_\" }; $env:DELIVERY_ROUTE = 'container'; function docker { $global:LASTEXITCODE = 0 }; "
              "try { & $all myctl --start x:1 } catch { \"caught: $_\" }; (Get-ChildItem -Force).Name",
              "-v", "/var/run/docker.sock:/var/run/docker.sock")
    assert "caught: simplon: --ask needs a terminal to ask at, and there is none here. Nothing was written." in done.stdout, done.stdout
    assert "caught: simplon: Python 3.11 or newer is needed on this machine for --start. Nothing was written." in done.stdout
    assert done.stdout.endswith("\n.git\n")


@pytest.fixture(scope="module")
def starter():
    def change(choices):
        choices["simplon"]["from"] = "0.1.0"
        choices["combinations"][0].update(needs=[], finish=["build note"])
    with starterimage.built(change) as tag:
        yield tag


def _line_at_a_terminal(at, served, tmp_path: Path, machine: str, line: str, talk) -> "tuple[int, str, Path]":
    """`line` in a new repository, on this machine or in a container that uses this machine's docker."""
    repo, here = _on_the_daemons_machine(tmp_path, "my w\u00f6rk")
    if machine != "host":
        return *at(machine, line, talk, *here), repo
    env = {name: value for name, value in os.environ.items() if not name.startswith(("DELIVERY_", "LAUNCH_", "GIT_", "PYTHON"))}
    env |= {"PIP_INDEX_URL": f"{served.url}simple/"}
    return *typed.at_a_terminal(["sh", "-c", line], repo, env, talk), repo


TALK = [("Title people read [Myctl]: ", "Kasse"), ("Choose [2]: ", "1"), ("GitHub account of the repository: ", "acme"), ("Make it? [Y/n] ", "")]


@pytest.mark.parametrize("machine, line", [
    ("host", "curl -fsSL {url}install.sh | sh -s -- myctl --dir . --start {image} --ask"),
    ("powershell", "& ([scriptblock]::Create((irm {url}install.ps1))) myctl --dir . --start {image} --ask"),
])
def test_the_line_asks_and_makes_an_application(at, served, starter, tmp_path, machine, line):
    # act
    rc, said, repo = _line_at_a_terminal(at, served, tmp_path, machine, line.format(url=served.url, image=starter), TALK)

    # assert
    assert rc == 0, said
    assert "title = Kasse, login = entra, owner = acme" in said and "Made 'myctl' under" in said
    assert (repo / "src/text/title.txt").read_text(encoding="utf-8") == "Kasse\n" and (repo / "myctl.sh").is_file()


@pytest.mark.parametrize("machine, line", [
    ("host", "curl -fsSL {url}install.sh | sh -s -- myctl --dir . --start {image}"),
    ("powershell", "& ([scriptblock]::Create((irm {url}install.ps1))) myctl --dir . --start {image}"),
])
def test_without_ask_the_line_asks_nothing_at_a_terminal_either(at, served, starter, tmp_path, machine, line):
    # act
    rc, said, repo = _line_at_a_terminal(at, served, tmp_path, machine, line.format(url=served.url, image=starter), [])

    # assert: what is missing is named, as without a terminal
    assert rc == 1 and "title is missing: Title people read" in said and "Make it?" not in said, said
    assert [each.name for each in repo.iterdir()] == [".git"]
