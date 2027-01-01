"""si#1285: `build:compile` with cmake and dotnet, in the kernel's real images, and the file it wrote run where neither is.

The sources go through the kernel's own generators first (`build:cmake-files`, `build:dotnet-solution`), so the two halves are
measured together. The file runs in a plain Debian: a file that only starts beside its .dll, or that wants the image it was
compiled in, is red there and nowhere else. This host's architecture only.

AAA throughout.
"""
import subprocess
from pathlib import Path

import pytest
import yaml

from conftest import docker_is_usable
from simplon.adapters import docker
from simplon.manifest import context
from simplon.tasks import buildcopy, buildfiles, hostnative

HERE = hostnative.host_platform()
needs_docker = pytest.mark.skipif(not docker_is_usable() or HERE not in hostnative.RIDS,
                                  reason="no docker daemon here to compile in, or a host the kernel compiles nothing for")

PLAIN = "debian:13-slim"
CMAKE, DOTNET = "build/src/demo/demo", "build/publish/Demo"


def _product(root: Path, monkeypatch, path: str, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    (root / "demo.yaml").write_text(yaml.safe_dump({
        "product": "demo", "words": 2, "build": {"targets": {}},
        "artifacts": {"demo": {"kind": "binary", "path": path, "platform": HERE}}}), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", root, root / "demo.yaml"))


def _cpp(root: Path, monkeypatch) -> None:
    _product(root, monkeypatch, CMAKE, {
        "src/demo/main.cpp": '#include <iostream>\n\nint main() { std::cout << "demo " << 2 + 3 << "\\n"; }\n'})
    assert buildfiles.cmake() == 0


def _dotnet(root: Path, monkeypatch) -> None:
    # A culture: that is what asks the system for ICU, which a plain image has not got and .NET does not bring.
    _product(root, monkeypatch, DOTNET, {
        "src/Demo/Program.cs": "using System;\nusing System.Globalization;\n\n"
                               'Console.WriteLine("demo " + (2 + 3).ToString("N0", CultureInfo.InvariantCulture));\n'})
    assert buildfiles.dotnet() == 0


def _runs(root: Path, path: str) -> subprocess.CompletedProcess[str]:
    """The one file, alone, in an image with no compiler and no .NET."""
    return subprocess.run(["docker", "run", "--rm", "-v", f"{root / path}:/demo:ro", PLAIN, "/demo"],
                          capture_output=True, text=True, timeout=300)


@needs_docker
@pytest.mark.parametrize("tool, product, path, target, args", [
    ("cmake", _cpp, CMAKE, "demo", []),
    ("dotnet", _dotnet, DOTNET, "src/Demo/Demo.csproj", ["-p:InvariantGlobalization=true"])])
def test_the_compiled_file_runs_where_its_toolchain_is_not(tmp_path, monkeypatch, capfd, tool, product, path, target, args):
    # arrange
    product(tmp_path, monkeypatch)

    # act
    first = hostnative.build("demo", tool=tool, target=target, args=args)
    again = hostnative.build("demo", tool=tool, target=target, args=args)
    ran = _runs(tmp_path, path)

    # assert
    assert (first, again) == (0, 0), "".join(capfd.readouterr())
    assert (ran.returncode, ran.stdout) == (0, "demo 5\n"), ran.stderr


@needs_docker
def test_args_reach_the_configure_step_and_win(tmp_path, monkeypatch, capfd):
    # arrange
    _cpp(tmp_path, monkeypatch)

    # act
    rc = hostnative.build("demo", tool="cmake", target="demo", args=["-DCMAKE_BUILD_TYPE=Release", "-DSAID={tag}"], tag="v1.2.3")

    # assert
    cache = (tmp_path / "build" / "CMakeCache.txt").read_text(encoding="utf-8")
    assert rc == 0, "".join(capfd.readouterr())
    assert "CMAKE_BUILD_TYPE:STRING=Release\n" in cache and "=v1.2.3\n" in cache


@needs_docker
def test_a_compile_that_fails_leaves_no_file_of_an_earlier_run(tmp_path, monkeypatch, capfd):
    # arrange
    _cpp(tmp_path, monkeypatch)
    assert hostnative.build("demo", tool="cmake", target="demo") == 0
    (tmp_path / "src/demo/main.cpp").write_text("int main() { return nothing; }\n", encoding="utf-8")

    # act
    rc = hostnative.build("demo", tool="cmake", target="demo")

    # assert
    assert rc == 1
    assert "nothing" in "".join(capfd.readouterr())
    assert not (tmp_path / CMAKE).exists()


@needs_docker
def test_a_compile_past_its_limit_is_red_and_its_container_is_gone(tmp_path, monkeypatch, capfd):
    # arrange
    _cpp(tmp_path, monkeypatch)
    (tmp_path / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.25)\nproject(demo NONE)\n"
                                             "execute_process(COMMAND sleep 120)\n", encoding="utf-8")
    names: list[str] = []
    real = docker.run_container
    monkeypatch.setattr(docker, "run_container", lambda argv, name, **kw: names.append(name) or real(argv, name, **kw))

    # act
    rc = hostnative.build("demo", tool="cmake", target="demo", timeout=5)

    # assert
    there = subprocess.run(["docker", "ps", "-a", "-q", "--filter", f"name={names[0]}"], capture_output=True, text=True)
    assert rc == 1 and "did not finish" in "".join(capfd.readouterr())
    assert (there.returncode, there.stdout) == (0, "")


@needs_docker
def test_in_a_job_that_can_publish_only_the_binary_comes_back(tmp_path, monkeypatch, capfd):
    # arrange
    _cpp(tmp_path, monkeypatch)
    monkeypatch.setenv(buildcopy.ENV, "1")

    # act
    rc = hostnative.build("demo", tool="cmake", target="demo")

    # assert
    assert rc == 0, "".join(capfd.readouterr())
    assert _runs(tmp_path, CMAKE).stdout == "demo 5\n"
    assert not (tmp_path / "build" / "CMakeCache.txt").exists()
