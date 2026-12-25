"""si#1135 F4: on the container route the launcher mounts the job's ghcr.io login, and nothing else of a docker
config, at the kernel container's ~/.docker.

Inside, HOME is /tmp and no DOCKER_CONFIG crosses, so the kernel's own docker client pulled a private pinned
toolchain image anonymously and was refused. A derived workflow's registry login step writes a config for that
container alone and names its directory in DELIVERY_REGISTRY_CONFIG; the launcher mounts it, on the kernel's line
alone.

Driven against a fake `docker` that records its argv (the harness of `test_launch_container.py`), so the
assertions are on the line a shell really assembled. A stub: what the real docker client inside then does with
the mounted config is the first CI run's to show.

AAA; the name states the behaviour under test.
"""
import pytest

from test_launch_container import _product, _run

VAR = "DELIVERY_REGISTRY_CONFIG"


def _login_dir(tmp_path):
    login = tmp_path / "temp" / "docker-config-container"
    login.mkdir(parents=True)
    (login / "config.json").write_text('{"auths":{"ghcr.io":{"auth":"eDp5"}}}\n', encoding="utf-8")
    return login


def test_the_jobs_login_is_mounted_at_the_containers_docker_config_on_the_kernels_line_alone(tmp_path):
    # arrange: the requirements are newer than the stamp, so the dependency install runs too
    root = _product(tmp_path / "p")
    login = _login_dir(tmp_path)

    # act
    done = _run(root, "support", "doctor", env={VAR: str(login)})

    # assert
    assert done.returncode == 0, done.stderr
    kernel = f" {done.docker[-1]} "
    assert f" -v {login}:/tmp/.docker " in kernel
    assert f" -e {VAR}" not in kernel and f"{VAR}=" not in kernel
    assert len(done.docker) > 1, done.docker
    assert all(str(login) not in line for line in done.docker[:-1])


def test_a_relative_directory_is_mounted_by_its_absolute_path(tmp_path):
    # arrange
    root = _product(tmp_path / "p")
    (root / "login").mkdir()

    # act
    done = _run(root, "support", "doctor", env={VAR: "login"})

    # assert
    assert f" -v {root / 'login'}:/tmp/.docker " in f" {done.docker[-1]} "


def test_unset_nothing_is_mounted_and_the_inside_pulls_as_before(tmp_path):
    # arrange: a developer's machine, whose own ~/.docker never crosses
    root = _product(tmp_path / "p")

    # act
    done = _run(root, "support", "doctor", env={VAR: ""})

    # assert
    assert done.returncode == 0, done.stderr
    assert all("/tmp/.docker" not in line for line in done.docker)


@pytest.mark.parametrize("value", ["missing", "with:colon"])
def test_a_value_that_cannot_be_mounted_is_said_and_mounts_nothing(tmp_path, value):
    # arrange
    root = _product(tmp_path / "p")
    said = str(tmp_path / value)
    if value == "with:colon":
        (tmp_path / value).mkdir()

    # act
    done = _run(root, "support", "doctor", env={VAR: said})

    # assert
    assert done.returncode == 0, done.stderr
    assert all("/tmp/.docker" not in line and said not in line for line in done.docker)
    assert f"{VAR}={said} is not a directory this launcher can mount" in done.stderr
