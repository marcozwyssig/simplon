"""`test:suite` and `test:typecheck-python` in an image (si#848, si#323): what is decided before any container starts.

What a container then does is `test_suite_image_e2e.py`'s."""
from __future__ import annotations

import fcntl
import os
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import ROOT
from simplon.adapters import docker, pins
from simplon.manifest import context, testlevels
from simplon.model.work import CiVariant, Task
from simplon.tasks import suiteimage, typecheck, unittests, workflowgen


@pytest.fixture
def product(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "product"
    (root / "t").mkdir(parents=True)
    (root / "t" / "test_it.py").write_text("def test_it():\n    pass\n", encoding="utf-8")
    (root / "r.txt").write_text("", encoding="utf-8")
    (root / "mypy.ini").write_text("[mypy]\n", encoding="utf-8")
    (root / "demo-shop.yaml").write_text("""words: 2
ci:
  test:
    tasks:
      price: { command: "test:suite", level: unit, type: functional, with: { paths: [t], requirements: r.txt }, ci: { env: { LAB_URL: "x" } } }
""", encoding="utf-8")
    monkeypatch.setenv("DELIVERY_DIR_CACHE", str(tmp_path / "caches"))
    monkeypatch.setattr(context, "_current", context.ProductContext("demo-shop", root, root / "demo-shop.yaml"))
    monkeypatch.delenv(docker.DOCKER_BOOTSTRAP_ENV, raising=False)
    return root


def _task(command: str, ci: CiVariant = CiVariant(), **given: object) -> Task:
    return Task(command=command, with_=given, ci=ci)


# --- which image -----------------------------------------------------------------------------------------------------


def test_the_image_without_image_is_the_one_image_pin_names():
    """It is there for an unreleased kernel and while a release runs: `repin.sh` moves both after the push."""
    # act
    named = suiteimage.reference("", "", "test:suite")

    # assert
    assert named.partition("@")[0] == context.first_reference(str(ROOT / context.LAUNCHERS_IMAGE_PIN))
    assert named.partition("@")[2] in (ROOT / context.LAUNCHERS_IMAGE_PIN).read_text(encoding="utf-8")


@pytest.mark.parametrize(("image", "network", "said"), [
    ("python", "", "`image: host`"), ("python:latest", "", "`image: host`"), ("host", "bridge", "starts none")])
def test_an_image_without_a_version_and_a_network_for_no_container_are_refused(product, image, network, said):
    # act / assert: before a venv is built
    with pytest.raises(context.TaskRefused, match=said):
        unittests.run(paths=["t"], requirements="r.txt", image=image, network=network)
    assert not (product.parent / "caches").exists()


@pytest.mark.parametrize("there", [False, True], ids=["no docker on PATH", "no daemon"])
def test_without_docker_the_run_is_red_and_names_the_way_out(product, monkeypatch, capfd, tmp_path, there):
    # arrange: a client that reaches nothing, or none; python3 is there either way
    tools = tmp_path / "tools"
    tools.mkdir()
    if there:
        (tools / "docker").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (tools / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", str(tools))

    # act
    rc = unittests.run(paths=["t"], requirements="r.txt")

    # assert: no venv of this machine instead
    said = capfd.readouterr().err
    assert rc == 1 and "`image: host`" in said and ("no daemon" if there else "no docker on PATH") in said, said
    assert not list((product.parent / "caches").rglob("bin"))


def test_another_image_gets_another_venv_and_none_of_them_is_this_machines(product, monkeypatch):
    """The image under a name may change: what counts is which one it is today."""
    # arrange
    made: list[str] = []
    monkeypatch.setattr(unittests, "_build", lambda venv, *_: made.append(venv.name))
    for found in ("sha256:a", "sha256:a", "sha256:b"):
        monkeypatch.setattr(suiteimage, "image_id", lambda image, where, found=found: found)

        # act
        unittests.run(paths=["t"], requirements="r.txt", image="demo:1")
    unittests.run(paths=["t"], requirements="r.txt", image="host")

    # assert
    first, again, other, host = made
    assert first == again != other
    assert first.startswith("image@r.txt-") and other.startswith("image@r.txt-") and host.startswith("r.txt-")


# --- what the container gets -----------------------------------------------------------------------------------------


@pytest.fixture
def lines(product, monkeypatch) -> list[list[str]]:
    """The `docker run` lines of a `Box`, none of them run."""
    from simplon.kernel.run import Result
    monkeypatch.setattr(docker, "machine_memory", lambda: 0)
    got: list[list[str]] = []
    monkeypatch.setattr(docker, "run_container", lambda line, name, **_: got.append(line) or Result(0, "", ""))
    return got


def _box(product: Path) -> suiteimage.Box:
    return suiteimage.Box("test:suite", "demo:1", "demo-shop", product, product.parent / "venvs", product.parent / "venvs/run-1", "none")


def test_the_suite_gets_what_it_had_and_no_value_is_on_the_line(product, monkeypatch, lines):
    # arrange
    for name, value in {"DEMO_SHOP_URL": "a-value", "DELIVERY_RUN": "a-value", "PYTEST_ADDOPTS": "a-value", "GH_TOKEN": "a-value",
                        "LAB_URL": "a-value", "DELIVERY_DIST_CACHE": "a-value", "SOMETHING_ELSE": "a-value"}.items():
        monkeypatch.setenv(name, value)

    # act
    _box(product).run(["/v/bin/python", "-m", "pytest"])

    # assert
    (line,) = lines
    given = [line[at + 1] for at, word in enumerate(line) if word == "-e"]
    assert {"DEMO_SHOP_URL", "DELIVERY_RUN", "PYTEST_ADDOPTS", "GH_TOKEN", "LAB_URL"} <= set(given)
    assert not {"DELIVERY_DIST_CACHE", "SOMETHING_ELSE"} & set(given) and not [word for word in line if "a-value" in word]
    assert "DELIVERY_ROUTE=inside" in given
    assert line[line.index("--network") + 1] == "none"
    assert line[-5:] == ["--entrypoint", "/v/bin/python", "demo:1", "-m", "pytest"]


def test_the_install_gets_a_network_and_pips_settings_and_neither_a_token_nor_docker(product, monkeypatch, lines):
    # arrange
    monkeypatch.setenv("PIP_INDEX_URL", "https://packages.example.org/simple")
    monkeypatch.setenv("PIP_CONFIG_FILE", "/home/somebody/pip.conf")
    monkeypatch.setenv("PIP_CONSTRAINT", str(product / "c.txt"))
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.org:3128")
    monkeypatch.setenv("GH_TOKEN", "a-value")

    # act
    _box(product).install(["/v/bin/pip", "install", "x"])

    # assert
    (line,) = lines
    assert "--network" not in line and {"PIP_INDEX_URL", "PIP_CONSTRAINT", "HTTPS_PROXY"} <= set(line)
    assert not {"PIP_CONFIG_FILE", "GH_TOKEN", "--group-add"} & set(line) and not [word for word in line if "docker.sock" in word]


def test_what_only_this_machine_has_is_a_warning_since_the_run_may_be_green_without_it(product, monkeypatch, capfd, tmp_path):
    # arrange
    home = tmp_path / "home"
    (home / ".config/pip").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    (home / ".config/pip/pip.conf").write_text("[global]\nbreak-system-packages = true\n", encoding="utf-8")
    monkeypatch.setattr(suiteimage, "_PIP_CONF", ("~/.pip/pip.conf", "~/.config/pip/pip.conf"))    # not this machine's own in /etc
    for name in [name for name in os.environ if name.startswith("PIP_")] + ["PYTEST_ADDOPTS", "DOCKER_HOST"]:
        monkeypatch.delenv(name, raising=False)

    # act
    _box(product).warn_of_what_stays(["-k", "a", f"--junit-xml={product}/build/x.xml"])
    silent = "".join(capfd.readouterr())
    (home / ".config/pip/pip.conf").write_text("[global]\nindex-url = https://packages.example.org/simple\n", encoding="utf-8")
    monkeypatch.setenv("PIP_CONSTRAINT", "/somewhere/c.txt")
    monkeypatch.setenv("DOCKER_HOST", "unix:///run/user/1000/docker.sock")
    _box(product).warn_of_what_stays(["--junit-xml=/tmp/x.xml"])
    said = "".join(capfd.readouterr())

    # assert
    assert "pip.conf" not in silent and "outside the product" not in silent and "DOCKER_HOST" not in silent
    assert "PIP_CONSTRAINT" in said and "~/.config/pip/pip.conf" in said and "--junit-xml=/tmp/x.xml" in said and "DOCKER_HOST" in said


def test_a_type_check_gets_no_docker(product, monkeypatch, lines):
    monkeypatch.setattr(suiteimage, "_socket", lambda: ["-v", "the-socket"])
    _box(product).run(["x"])
    replace(_box(product), docker=False).run(["x"])
    assert ["the-socket" in line for line in lines] == [True, False]


def test_a_container_that_did_not_start_ends_the_command_with_that_cause_alone(product, monkeypatch, capfd):
    from simplon.kernel.run import Result
    monkeypatch.setattr(docker, "machine_memory", lambda: 0)
    monkeypatch.setattr(docker, "run_container", lambda line, name, **_: Result(125, "", "network nosuchnet not found"))
    with pytest.raises(SystemExit):
        _box(product).run(["/v/bin/python", "-m", "pytest"])
    assert "network nosuchnet not found" in capfd.readouterr().err


def test_what_a_killed_run_left_goes_with_the_next_one_and_a_running_one_keeps_its_own(tmp_path):
    # arrange
    left, held = tmp_path / "run-left", tmp_path / "run-held"
    (left / "home").mkdir(parents=True)
    held.mkdir()
    lock = os.open(held, os.O_RDONLY)
    fcntl.flock(lock, fcntl.LOCK_SH)

    # act
    try:
        with suiteimage.scratch(tmp_path) as made:
            during = {path.name for path in tmp_path.iterdir()}
    finally:
        os.close(lock)

    # assert
    assert during == {"run-held", made.name}
    assert not made.exists()


# --- what the manifest may say ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("spec", "expected"), [
    (_task("test:suite", paths=["t"], requirements="r"), True),
    (_task("test:suite", paths=["t"], requirements="r", image="host"), False),
    (_task("test:suite", name="shop"), False),
    (_task("test:typecheck-python"), False),
    (_task("test:typecheck-python", requirements="r"), True),
    (_task("test:typecheck-python", requirements="r", image="host"), False),
    (_task("toolchain:run", image="demo:1"), True),
])
def test_a_job_looks_for_docker_first_where_python_runs_in_an_image(spec, expected):
    """`toolchain:run` names its image, as before."""
    # arrange
    class Nothing:
        asks_for_the_probe = False

    # act / assert
    assert workflowgen.needs_docker(Nothing(), [spec]) is expected  # type: ignore[arg-type]


@pytest.mark.parametrize("spec", [_task("test:suite", CiVariant(python=("3.13", "3.14")), paths=["t"], requirements="r"),
                                  _task("test:typecheck-python", CiVariant(python=("3.14",)), requirements="r")])
def test_a_cell_per_python_version_needs_this_machines_python(spec):
    # act / assert
    with pytest.raises(ValueError, match="image: host"):
        testlevels.check_form(spec, "demo", ())
    testlevels.check_form(Task(command=spec.command, with_={**spec.with_, "image": "host"}, ci=spec.ci), "demo", ())


# --- the type gate ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("given", "said"), [
    ({"python": ".venv/bin/python", "requirements": "r.txt"}, "two interpreters"), ({"image": "demo:1"}, "none of this product's dependencies")])
def test_the_type_gate_refuses_two_interpreters_and_an_image_alone(product, given, said):
    # act / assert
    with pytest.raises(ValueError, match=said):
        typecheck.check(**given)


def test_the_type_gate_names_itself_where_the_requirements_are_not_there(product):
    # act / assert
    with pytest.raises(context.TaskRefused, match="^test:typecheck-python: the `requirements` file gone.txt"):
        typecheck.check(requirements="gone.txt")


def test_the_image_moves_with_image_pin(tmp_path):
    """One command after a release moves both names of the image."""
    # arrange
    import subprocess
    pin, module = tmp_path / "image.pin", tmp_path / "pins.py"
    pin.write_text((ROOT / context.LAUNCHERS_IMAGE_PIN).read_text(encoding="utf-8"), encoding="utf-8")
    before = Path(pins.__file__).read_text(encoding="utf-8")
    module.write_text(before, encoding="utf-8")
    digest = "sha256:" + "a" * 64

    # act
    done = subprocess.run(["bash", str(ROOT / "src/shell/image/repin.sh"), "ghcr.io/marcozwyssig/simplon:v9.9.9", digest, str(pin), str(module)],
                          capture_output=True, text=True)

    # assert
    assert done.returncode == 0, done.stderr
    assert module.read_text(encoding="utf-8") == before.replace(pins.IMAGES["simplon"], f"ghcr.io/marcozwyssig/simplon:v9.9.9@{digest}")
    assert context.first_reference(str(pin)) == "ghcr.io/marcozwyssig/simplon:v9.9.9"
