"""si#345: each toolchain of the kernel's table, in its real image, as a user the image does not know.

What a tool loaded stays in the home the kernel gives the container: the second run has no network and needs none. For Java that
takes `GRADLE_USER_HOME`, and uid 1000 is the case for it: the gradle image knows that uid, so a JVM run as it does not look at
`HOME` (si#325).

AAA throughout.
"""
import os
import shutil
import types
from pathlib import Path

import pytest

from conftest import docker_is_usable
from simplon.manifest import context
from simplon.tasks import profiles, toolchain

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run a toolchain in")

JAVA = {"settings.gradle": 'rootProject.name = "demo"\n',
        "build.gradle": "plugins { id 'java' }\nrepositories { mavenCentral() }\n"
                        "dependencies { implementation 'org.apache.commons:commons-lang3:3.17.0' }\n",
        "src/main/java/Demo.java": "import org.apache.commons.lang3.StringUtils;\n\n"
                                   "class Demo { String twice(String s) { return StringUtils.repeat(s, 2); } }\n"}
DOTNET = {"Demo.csproj": '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup>'
                         '<ItemGroup><PackageReference Include="Newtonsoft.Json" Version="13.0.3" /></ItemGroup></Project>\n',
          "Demo.cs": "public class Demo { public string Json() => Newtonsoft.Json.JsonConvert.SerializeObject(1); }\n"}
NODE = {"package.json": '{"name": "demo", "version": "1.0.0", "dependencies": {"is-number": "7.0.0"}}\n'}
PYTHON = {"pyproject.toml": '[project]\nname = "demo"\nversion = "1"\nrequires-python = ">=3.14"\ndependencies = ["six==1.17.0"]\n'}
CPP = {"CMakeLists.txt": "cmake_minimum_required(VERSION 3.25)\nproject(demo CXX)\nadd_executable(demo demo.cpp)\n",
       "demo.cpp": "int main() { return 0; }\n"}

#: The files, the line, what it makes, and where under the home its packages lie ("" for a tool that loads none).
PRODUCTS = {
    "java": (JAVA, ["gradle", "compileJava", "--no-daemon", "--console=plain"], "build/classes", ".gradle/caches"),
    "dotnet": (DOTNET, ["dotnet", "build"], "obj", ".nuget/packages/newtonsoft.json"),
    "node": (NODE, ["npm", "install", "--no-audit", "--no-fund"], "node_modules/is-number", ".npm/_cacache"),
    "python": (PYTHON, ["uv", "run", "python", "-c", "import six"], "build/cache/venv/build-compile", ".cache/uv"),
    "cpp": (CPP, ["sh", "-c", "cmake -S . -B build/cpp && cmake --build build/cpp"], "build/cpp/demo", ""),
}

#: A test that is not root can only run a container as itself and read what came out.
UIDS = [1000, 12345] if os.name != "nt" and os.getuid() == 0 else [os.getuid()]


def _product(root: Path, files: dict[str, str], uid: int, monkeypatch) -> None:
    """A product tree of `uid`'s, the output root and its home included, and the kernel running its containers as `uid`."""
    for name, text in {**files, "demo.yaml": "product: demo\nwords: 2\n"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", root, root / "demo.yaml"))
    if uid == os.getuid():
        return
    toolchain.outputs.ensure_home()
    for path in (root, *root.rglob("*")):
        os.chown(path, uid, uid)
    monkeypatch.setattr(toolchain.docker, "user_args", lambda: ["--user", f"{uid}:{uid}"])
    monkeypatch.setattr(toolchain.docker, "ownership_fault", lambda tops, root: "")


def _run(name: str, argv: list[str], network: str | None = None) -> int:
    return toolchain.run_toolchain(types.SimpleNamespace(command_path="build compile"), toolchain=name, argv=argv,
                                   network=network)


@needs_docker
@pytest.mark.parametrize("name, uid", [(name, uid) for name in PRODUCTS for uid in (UIDS if name == "java" else UIDS[-1:])])
def test_what_a_toolchain_loaded_is_there_for_the_next_run_without_a_network(tmp_path, monkeypatch, capfd, name, uid):
    # arrange
    files, argv, made, state = PRODUCTS[name]
    _product(tmp_path, files, uid, monkeypatch)

    # act
    first = _run(name, argv)
    shutil.rmtree(tmp_path / made) if (tmp_path / made).is_dir() else (tmp_path / made).unlink()
    second = _run(name, argv, network="none")

    # assert
    assert (first, second) == (0, 0), "".join(capfd.readouterr())
    assert (tmp_path / made).exists()
    assert (tmp_path / "build" / "home" / state).is_dir()
    assert {path.lstat().st_uid for path in (tmp_path / "build").rglob("*")} == {uid}


@needs_docker
@pytest.mark.parametrize("returned, expected", [("str(1)", [0, 0, 0]), ("1", [0, 1, 1])])
def test_the_scaffolded_python_commands_run_in_the_kernels_python_image(tmp_path, monkeypatch, capfd, returned, expected):
    """They were measured in Docker's own python image; the kernel's has uv in it as well (si#345)."""
    # arrange
    _product(tmp_path, {"demo/__init__.py": f"def one() -> str:\n    return {returned}\n",
                        "tests/test_demo.py": "import demo\n\n\ndef test_one() -> None:\n    assert demo.one() == '1'\n"},
             UIDS[-1], monkeypatch)
    commands = profiles.profile("python").commands

    # act
    rcs = [toolchain.run_toolchain(types.SimpleNamespace(command_path=f"build {name}"), toolchain="python", **commands[name])
           for name in ("deps", "unit", "analyse")]

    # assert
    assert rcs == expected, "".join(capfd.readouterr())
