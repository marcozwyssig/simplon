"""si#345: `toolchain:` names a language of the kernel's table, which brings the image and what it needs.

AAA; the name states the behaviour under test.
"""
import pytest
import yaml
from typer.testing import CliRunner

from simplon.adapters import docker, pins
from simplon.manifest import context
from simplon.tasks import profiles, toolchain
from test_toolchain_cli import _MANIFEST, _OTHER, _app, _write, docker_lines, product  # noqa: F401  the fixtures

NAMES = ("cpp", "dotnet", "java", "node", "python")


def _compile(**with_) -> str:
    """The `compile` command with these `with:` keys, two levels deep as `_MANIFEST` wants it."""
    lines = yaml.safe_dump({"compile": {"command": "toolchain:run", "with": with_}}, sort_keys=False).splitlines()
    return "".join(f"      {line}\n" for line in lines)


def _env(line: list[str], name: str) -> list[str]:
    return [word.partition("=")[2] for word in line if word.startswith(f"{name}=")]


@pytest.mark.parametrize("name", NAMES)
def test_a_name_runs_the_kernels_pinned_image(product, docker_lines, name):  # noqa: F811
    # arrange
    _write(product, _compile(toolchain=name, argv=["tool"]))

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert
    assert result.exit_code == 0, result.output
    assert docker_lines[0][-2:] == [pins.IMAGES[name], "tool"]
    assert "@sha256:" in pins.IMAGES[name]


def test_java_gets_its_gradle_home_in_the_containers_home_and_only_java_does(product, docker_lines):  # noqa: F811
    """A JVM takes its home from the passwd entry of its uid, so `HOME` alone does not reach it (si#325)."""
    # act
    for name in NAMES:
        _write(product, _compile(toolchain=name, workdir="/src", argv=["tool"]))
        assert CliRunner().invoke(_app(product), ["build", "compile"]).exit_code == 0

    # assert
    assert [_env(line, "GRADLE_USER_HOME") for line in docker_lines] == [
        ["/src/build/home/.gradle"] if name == "java" else [] for name in NAMES]


def test_the_manifests_own_image_and_env_win_and_the_rest_of_the_settings_stays(product, docker_lines):  # noqa: F811
    # arrange
    _write(product, _compile(toolchain="java", image="example.org/own-java:25", env={"A": "b"}, argv=["gradle"]))
    assert CliRunner().invoke(_app(product), ["build", "compile"]).exit_code == 0
    _write(product, _compile(toolchain="java", env={"GRADLE_USER_HOME": "/mine"}, argv=["gradle"]))

    # act
    assert CliRunner().invoke(_app(product), ["build", "compile"]).exit_code == 0

    # assert
    own, moved = docker_lines
    assert own[-2:] == ["example.org/own-java:25", "gradle"]
    assert _env(own, "GRADLE_USER_HOME") == ["/work/build/home/.gradle"] and _env(own, "A") == ["b"]
    assert _env(moved, "GRADLE_USER_HOME") == ["/mine"]


def test_an_unknown_name_is_refused_with_the_names_there_are_and_nothing_runs(product, docker_lines):  # noqa: F811
    # arrange
    _write(product, _compile(toolchain="jave", argv=["gradle"]))

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert
    assert result.exit_code == 1 and docker_lines == []
    assert "no toolchain 'jave'" in result.output and ", ".join(NAMES) in result.output


def test_neither_a_name_nor_an_image_is_refused_naming_both(product, docker_lines):  # noqa: F811
    # arrange
    _write(product, _compile(argv=["gradle"]))

    # act
    result = CliRunner().invoke(_app(product), ["build", "compile"])

    # assert
    assert result.exit_code == 1 and docker_lines == []
    assert "`toolchain:`" in result.output and "`image:`" in result.output


def test_another_image_behind_the_name_makes_the_output_out_of_date(product, docker_lines, monkeypatch):  # noqa: F811
    """A kernel bump can move the image: what an earlier one made is not up to date then (si#672)."""
    # arrange
    root = product.parent
    (root / "src").mkdir()
    text = _MANIFEST.replace("{commands}", _compile(toolchain="java", argv=["gradle"], inputs=["src"]).replace(
        "        command: toolchain:run\n", "        command: toolchain:run\n        produces: { out: jar }\n"))
    product.write_text(text + "artifacts:\n  jar: { kind: file, path: build/out.jar }\n", encoding="utf-8")
    (root / "build").mkdir()
    (root / "build" / "out.jar").write_text("x")
    monkeypatch.setattr(toolchain.uptodate, "_image_id", lambda image: "sha256:same")
    runs = []
    for image in (pins.IMAGES["java"], pins.IMAGES["java"], "gradle:10.0.0-jdk25"):
        monkeypatch.setattr(pins, "IMAGES", {**pins.IMAGES, "java": image})

        # act
        result = CliRunner().invoke(_app(product), ["build", "compile"], prog_name=context.launcher("demo"))
        assert result.exit_code == 0, result.output
        runs.append(len(docker_lines))

    # assert
    assert runs == [1, 1, 2]


# --- the scaffold --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["cpp", "dotnet", "java", "python"])
def test_a_language_scaffolded_without_a_version_names_the_toolchain_and_no_image(product, docker_lines,  # noqa: F811
                                                                                  language):
    # arrange
    _write(product, _OTHER)

    # act
    result = CliRunner().invoke(_app(product), ["support", "toolchain", language])

    # assert
    assert result.exit_code == 0, result.output
    written = {name: task["with"] for name, task in
               yaml.safe_load(product.read_text())["ci"]["build"]["tasks"].items() if name != "smoke"}
    assert written and all(body["toolchain"] == language and "image" not in body for body in written.values())
    first = next(iter(written))
    assert CliRunner().invoke(_app(product), ["build", first]).exit_code == 0
    assert pins.IMAGES[language] in docker_lines[0]


def test_a_version_is_the_products_own_pin_beside_the_name(product):  # noqa: F811
    # arrange
    _write(product, _OTHER)

    # act
    assert CliRunner().invoke(_app(product), ["support", "toolchain", "java", "21"]).exit_code == 0

    # assert
    body = yaml.safe_load(product.read_text())["ci"]["build"]["tasks"]["compile"]["with"]
    assert (body["toolchain"], body["image"]) == ("java", "gradle:9.7.1-jdk21")


@pytest.mark.parametrize("language, version, image", [
    ("cpp", "19", "silkeh/clang:19"), ("dotnet", "9.0", "mcr.microsoft.com/dotnet/sdk:9.0"),
    ("python", "3.12", "ghcr.io/astral-sh/uv:0.14.0-python3.12-trixie-slim")])
def test_the_image_of_a_version_is_read_off_the_kernels_own_pin(language, version, image):
    # act / assert
    assert profiles.profile(language, version=version).image == image
    assert docker.pinned_image(image, language) == image


def test_no_language_writes_a_proto_command_any_more():
    """si#345: no product ran it, and its image was for one platform and from 2023."""
    # act / assert
    assert [name for name, prof in profiles.PROFILES.items() if "proto" in prof.commands] == []
