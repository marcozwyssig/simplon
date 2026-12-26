"""si#880: `backend: docker` - the kernel's own backend for one container of the product's image, driven by
the environment's `container:` data, so a product with one server image writes no backend.

agile-cockpit's `orchestrator/local_backend.py` (agile-cockpit#175, 130 lines) is the measured original; each
of its six behaviours has a case here, plus the load (`container:`) and the name: `docker`, not `local`
(decision F7), so `Provider.is_local` and the dev-servers guard do not take a docker environment for the local
tree. The keys an environment takes are `test_environment_keys.py`'s.

No Docker: `run` and the health gate are the seams. The real container is `test_dockercontainer_e2e.py`'s.
AAA; the name states the behaviour under test.
"""
import pytest

from simplon.adapters import backend, hostpath, instancerecord
from simplon.kernel import secrets
from simplon.kernel.run import Result
from simplon.manifest import context, deployment, environments
from simplon.manifest.deployment import Version
from simplon.tasks import deploy, devservers, dockercontainer


@pytest.fixture(autouse=True)
def _a_product_to_record(tmp_path, monkeypatch):
    """`up` writes the record of what runs (si#1015), so there is a product with a manifest it can read."""
    (tmp_path / "p.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))

#: The environment the ticket writes for agile-cockpit, on the kernel's backend.
_DOCKER_ENV = {"backend": "docker", "required": ["SECRET_KEY"], "secret": ["SECRET_KEY"],
               "container": {"name": "agile-cockpit", "ports": ["5000:5000"], "volumes": ["cockpit-data:/data"],
                             "health_budget_s": 120}}
_BUILT = Version(selector="local", tag="", builds=True)
_PUBLISHED = Version(selector="1.4.0", tag="1.4.0", builds=False)
_REF = "ghcr.io/o/app:latest"
#: agile-cockpit's Dockerfile HEALTHCHECK: start-period 10 s, interval 30 s, retries 3 - a floor of 100 s.
_HEALTHCHECK = '{"Test":["CMD-SHELL","true"],"Interval":30000000000,"StartPeriod":10000000000,"Retries":3}'


def _document(env: dict, name: str = "local") -> dict:
    return {"cd": {"environments": {name: env}, "default": name}}


def _env(**overrides) -> environments.Environment:
    return environments.parse_data(_document({**_DOCKER_ENV, **overrides})).environments["local"]


# --- the load ---------------------------------------------------------------------------------------


def test_the_container_block_is_read_into_the_environment():
    # act
    env = _env()

    # assert
    assert env.container == environments.Container(
        name="agile-cockpit", ports=("5000:5000",), volumes=("cockpit-data:/data",), health_budget_s=120)


def test_the_kernels_docker_backend_may_declare_values_without_a_stack():
    # act: the kernel's `docker` hands them to its container, so it is exempt from si#877's refusal
    env = _env()

    # assert
    assert (env.required, env.secret, env.stack) == (("SECRET_KEY",), ("SECRET_KEY",), "")


def test_an_unknown_container_key_is_refused():
    # act / assert
    with pytest.raises(ValueError) as refused:
        _env(container={"name": "cc", "health_budget_s": 5, "volume": ["d:/data"]})

    assert "`container:` does not take volume" in str(refused.value)


def test_a_port_yaml_has_already_turned_into_a_number_is_refused():
    # act / assert: `22:22` unquoted is 1342 by the time it arrives
    with pytest.raises(ValueError) as refused:
        _env(container={"name": "cc", "health_budget_s": 5, "ports": [1342]})

    assert "must be quoted" in str(refused.value)


@pytest.mark.parametrize("budget", [0, -1, "120", True])
def test_a_budget_that_is_not_a_whole_number_above_zero_is_refused(budget):
    # act / assert
    with pytest.raises(ValueError) as refused:
        _env(container={"name": "cc", "health_budget_s": budget})

    assert "health_budget_s" in str(refused.value)


# "c": docker 29.10.1 answers `docker create --name c` with "name must be at least 2 characters" (measured
# 2026-12-09), so a one-character name would pass the load and fail at `docker run`
@pytest.mark.parametrize("name", ["", "c", "-c", "my app"])
def test_a_name_docker_would_not_take_is_refused(name):
    # act / assert
    with pytest.raises(ValueError) as refused:
        _env(container={"name": name, "health_budget_s": 5})

    assert "docker container name" in str(refused.value)


# --- the name `docker`: the kernel ships it, a product's own wins, `local` keeps its meaning ----------------


def test_the_kernel_ships_a_docker_backend(monkeypatch):
    # arrange
    monkeypatch.setattr(backend, "_REGISTERED", {})

    # act
    shipped = deploy.drivable_backends()[environments.DOCKER]

    # assert
    assert isinstance(shipped, dockercontainer.DockerContainerBackend)


def test_the_kernel_ships_no_local_backend(monkeypatch):
    # arrange: a product that registers no `local` must not silently get a `docker run` under it (F7)
    monkeypatch.setattr(backend, "_REGISTERED", {})

    # act / assert
    assert environments.LOCAL not in deploy.drivable_backends()


def test_a_product_registration_of_docker_still_wins(monkeypatch):
    # arrange
    own = object()
    monkeypatch.setattr(backend, "_REGISTERED", {"docker": own})

    # act / assert
    assert deploy.drivable_backends()["docker"] is own


def _select(monkeypatch, tmp_path, document: dict, name: str) -> None:
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: document)
    monkeypatch.setenv(context.ENVIRONMENT_ENV, name)


def test_a_docker_environment_is_not_local(monkeypatch, tmp_path):
    # arrange
    document = _document(_DOCKER_ENV)
    _select(monkeypatch, tmp_path, document, "local")
    provider = environments.Provider(context.ENVIRONMENT_ENV, shim="p",
                                     valid_backends=environments.declared_backends(document))

    # act / assert: `local` is the local tree and data, which a container of a built image is not
    assert provider.is_local("local") is False


def test_the_dev_servers_guard_refuses_a_docker_environment(monkeypatch, tmp_path):
    # arrange
    document = _document(_DOCKER_ENV)
    _select(monkeypatch, tmp_path, document, "local")

    # act / assert
    with pytest.raises(context.TaskRefused) as refused:
        devservers._refuse_unless_local(document, "deploy:dev-servers")

    assert "has backend 'docker'" in str(refused.value)


# --- the run --------------------------------------------------------------------------------------------


class _Docker:
    """`dockercontainer.run`: answers by the docker verb, records every argv and the env it was handed."""

    def __init__(self, **answers: Result) -> None:
        self.answers = {"image": Result(0, _HEALTHCHECK, ""), "run": Result(0, "abc123\n", ""),
                        "pull": Result(0, "", ""), **answers}
        self.calls: list[tuple[list[str], dict]] = []

    def __call__(self, argv, **kwargs) -> Result:
        self.calls.append((argv, kwargs.get("env") or {}))
        return self.answers[argv[1]]

    def verbs(self) -> list[str]:
        return [argv[1] for argv, _ in self.calls]


@pytest.fixture
def docker_host(monkeypatch, tmp_path):
    fake = _Docker()
    gated: list = []
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(dockercontainer, "run", fake)
    monkeypatch.setattr(dockercontainer.docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(dockercontainer.image, "present_locally", lambda ref: True)
    monkeypatch.setattr(dockercontainer, "_reference", lambda version: _REF)
    monkeypatch.setattr(dockercontainer.healthgate, "settle", lambda spec: gated.append(spec) or 0)
    monkeypatch.setenv("SECRET_KEY", "k-880-canary")
    fake.gated = gated
    yield fake
    secrets.reset()


def test_up_runs_the_declared_container_and_passes_the_value_by_name(docker_host):
    # act
    rc = dockercontainer.DockerContainerBackend().deploy(_env(), _BUILT)

    # assert: the argv names the variable, the child's environment carries the value
    assert rc == 0
    argv, env = docker_host.calls[-1]
    labels = dict(word.split("=", 1) for flag, word in zip(argv, argv[1:]) if flag == "--label")
    record = instancerecord.from_labels(labels)
    assert record is not None and (record.key, record.backend, record.version) == ("p/local", "docker", "local")
    assert argv == ["docker", "run", "-d", "--pull", "never", "--name", "agile-cockpit",
                    *instancerecord.label_args(record), "-p", "5000:5000",
                    "-v", "cockpit-data:/data", "-e", "SECRET_KEY", _REF]
    assert env == {"SECRET_KEY": "k-880-canary"}
    assert "k-880-canary" not in " ".join(argv)


def test_a_named_volume_goes_to_docker_as_written(monkeypatch, tmp_path):
    # arrange: the container route is declared, and a named volume is no path on any side
    monkeypatch.setenv(hostpath.HOST_ROOT_ENV, "/home/marco/proj")
    monkeypatch.setenv(hostpath.MOUNT_ROOT_ENV, str(tmp_path))

    # act / assert
    assert dockercontainer.volume_argv("cockpit-data:/data", tmp_path) == "cockpit-data:/data"


def test_a_bind_source_is_moved_onto_the_host_on_the_container_route(monkeypatch, tmp_path):
    # arrange: the kernel runs in its container with the tree mounted from the host
    monkeypatch.setenv(hostpath.HOST_ROOT_ENV, "/home/marco/proj")
    monkeypatch.setenv(hostpath.MOUNT_ROOT_ENV, str(tmp_path))

    # act
    argv = dockercontainer.volume_argv("./data:/data:ro", tmp_path)

    # assert: the daemon resolves the source against the host, so it must be the host's path
    assert argv == "/home/marco/proj/data:/data:ro"


def test_up_waits_for_the_health_gate_with_the_declared_budget(docker_host):
    # act
    dockercontainer.DockerContainerBackend().deploy(_env(), _BUILT)

    # assert
    [spec] = docker_host.gated
    assert (spec.subjects, spec.budget_s) == (("agile-cockpit",), 120)


def test_up_returns_the_gates_verdict(docker_host, monkeypatch):
    # arrange
    monkeypatch.setattr(dockercontainer.healthgate, "settle", lambda spec: 1)

    # act / assert
    assert dockercontainer.DockerContainerBackend().deploy(_env(), _BUILT) == 1


def test_a_failed_docker_run_is_its_rc_and_the_gate_does_not_run(docker_host):
    # arrange: a second `up` while the container exists - docker's rc 125
    docker_host.answers["run"] = Result(125, "", "Conflict. The container name is already in use")

    # act
    rc = dockercontainer.DockerContainerBackend().deploy(_env(), _BUILT)

    # assert
    assert rc == 125
    assert docker_host.gated == []


def test_a_budget_under_the_images_healthcheck_floor_is_refused_before_docker_run(docker_host):
    # act / assert: the floor is 10 + 3 x 30 = 100
    with pytest.raises(context.TaskRefused) as refused:
        dockercontainer.DockerContainerBackend().deploy(
            _env(container={**_DOCKER_ENV["container"], "health_budget_s": 99}), _BUILT)

    assert "floor of 100s" in str(refused.value)
    assert "run" not in docker_host.verbs()


def test_a_budget_on_the_floor_is_taken(docker_host):
    # act
    rc = dockercontainer.DockerContainerBackend().deploy(
        _env(container={**_DOCKER_ENV["container"], "health_budget_s": 100}), _BUILT)

    # assert
    assert rc == 0


def test_an_absent_budget_is_read_as_absent():
    # act
    env = _env(container={"name": "cc"})

    # assert: not 0, which the gate would read as "disabled"
    assert env.container is not None and env.container.health_budget_s is None


def test_an_absent_budget_is_the_images_healthcheck_floor(docker_host):
    # arrange: no `health_budget_s:` (decided 2026-12-09); the floor is 10 + 3 x 30
    container = {key: value for key, value in _DOCKER_ENV["container"].items() if key != "health_budget_s"}

    # act
    rc = dockercontainer.DockerContainerBackend().deploy(_env(container=container), _BUILT)

    # assert
    assert rc == 0
    assert [spec.budget_s for spec in docker_host.gated] == [100]


@pytest.mark.parametrize("inspected", ["null", '{"Test":["NONE"]}'])
def test_an_absent_budget_and_no_healthcheck_is_still_refused(docker_host, inspected):
    # arrange: there is no floor to default to
    docker_host.answers["image"] = Result(0, inspected + "\n", "")
    container = {key: value for key, value in _DOCKER_ENV["container"].items() if key != "health_budget_s"}

    # act / assert
    with pytest.raises(context.TaskRefused) as refused:
        dockercontainer.DockerContainerBackend().deploy(_env(container=container), _BUILT)

    assert "declares no HEALTHCHECK" in str(refused.value)
    assert "run" not in docker_host.verbs()


@pytest.mark.parametrize("inspected", ["null", '{"Test":["NONE"]}'])
def test_an_image_without_a_healthcheck_is_refused_before_docker_run(docker_host, inspected):
    # arrange
    docker_host.answers["image"] = Result(0, inspected + "\n", "")

    # act / assert
    with pytest.raises(context.TaskRefused) as refused:
        dockercontainer.DockerContainerBackend().deploy(_env(), _BUILT)

    assert "declares no HEALTHCHECK" in str(refused.value)
    assert "run" not in docker_host.verbs()


@pytest.mark.parametrize("inspected", [
    Result(1, "", "Error response from daemon: No such image: ghcr.io/o/app:latest"),
    Result(-9, "", "", timed_out=True),
], ids=["answered-no", "timed-out"])
def test_an_image_whose_healthcheck_could_not_be_read_is_refused_before_docker_run(docker_host, inspected):
    # arrange: "could not ask" is neither a floor nor "no HEALTHCHECK" - and never a pass
    docker_host.answers["image"] = inspected

    # act / assert
    with pytest.raises(context.TaskRefused) as refused:
        dockercontainer.DockerContainerBackend().deploy(_env(), _BUILT)

    assert "could not be inspected for its HEALTHCHECK" in str(refused.value)
    assert "run" not in docker_host.verbs()
    assert docker_host.gated == []


def test_the_floor_uses_dockers_defaults_where_the_dockerfile_left_them_out(docker_host):
    # arrange: `HEALTHCHECK CMD true` inspects as the test alone (measured, docker 29.10.1)
    docker_host.answers["image"] = Result(0, '{"Test":["CMD-SHELL","true"]}\n', "")

    # act / assert: 0 + 3 x 30
    assert dockercontainer.healthcheck_floor(_REF) == 90


def test_local_refuses_an_image_the_build_did_not_make_rather_than_pulling_it(docker_host, monkeypatch):
    # arrange
    monkeypatch.setattr(dockercontainer.image, "present_locally", lambda ref: False)

    # act / assert
    with pytest.raises(context.TaskRefused) as refused:
        dockercontainer.DockerContainerBackend().deploy(_env(), _BUILT)

    assert _REF in str(refused.value)
    assert docker_host.calls == []


def test_a_published_version_is_pulled_before_it_is_inspected(docker_host):
    # act
    dockercontainer.DockerContainerBackend().deploy(_env(), _PUBLISHED)

    # assert
    assert docker_host.verbs() == ["pull", "image", "run"]


def test_a_failed_pull_starts_nothing(docker_host):
    # arrange
    docker_host.answers["pull"] = Result(1, "", "manifest unknown")

    # act
    rc = dockercontainer.DockerContainerBackend().deploy(_env(), _PUBLISHED)

    # assert
    assert rc == 1
    assert docker_host.verbs() == ["pull"]


def test_an_environment_with_no_container_is_refused_naming_both_ways_out(docker_host):
    # arrange
    env = environments.parse_data(_document({"backend": "docker"})).environments["local"]

    # act / assert
    with pytest.raises(context.TaskRefused) as refused:
        dockercontainer.DockerContainerBackend().deploy(env, _BUILT)

    assert "declares no `container:`" in str(refused.value)
    assert "register the product's own `docker`" in str(refused.value)
    assert docker_host.calls == []


def test_a_missing_required_value_starts_nothing(monkeypatch, tmp_path, docker_host):
    # arrange: `deploy:up` refuses it by name before the backend runs (si#877)
    monkeypatch.delenv("SECRET_KEY")
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: _document(_DOCKER_ENV))
    monkeypatch.setattr(deployment, "declared", lambda: deployment.Source("artifacts", "app", "ghcr.io/o", "app"))
    monkeypatch.setattr(backend, "_REGISTERED", {})
    monkeypatch.setenv(context.ENVIRONMENT_ENV, "local")

    # act / assert
    with pytest.raises(ValueError) as refused:
        deploy.up("local")

    assert "SECRET_KEY" in str(refused.value)
    assert docker_host.calls == []


# --- down and status ----------------------------------------------------------------------------------


@pytest.mark.parametrize("answer", [Result(0, "agile-cockpit\n", ""), Result(0, "", ""),
                                    Result(1, "", "Error response from daemon: No such container: agile-cockpit")])
def test_down_is_rc_0_whether_it_removed_the_container_or_there_was_none(docker_host, answer):
    # arrange
    docker_host.answers["rm"] = answer

    # act / assert
    assert dockercontainer.DockerContainerBackend().destroy(_env()) == 0


def test_down_says_which_of_the_two_it_was(docker_host, capsys):
    # arrange
    backend_ = dockercontainer.DockerContainerBackend()

    # act
    docker_host.answers["rm"] = Result(0, "agile-cockpit\n", "")
    backend_.destroy(_env())
    docker_host.answers["rm"] = Result(0, "", "")
    backend_.destroy(_env())

    # assert
    said = capsys.readouterr()
    text = said.out + said.err
    assert "container agile-cockpit removed" in text
    assert "nothing to remove" in text


def test_down_hands_any_other_docker_error_back_as_its_rc(docker_host):
    # arrange
    docker_host.answers["rm"] = Result(1, "", "permission denied while trying to connect to the docker daemon")

    # act / assert
    assert dockercontainer.DockerContainerBackend().destroy(_env()) == 1


@pytest.mark.parametrize(("answer", "said"), [
    (Result(0, "running healthy\n", ""), "running healthy"),
    (Result(1, "", "Error: No such object: agile-cockpit"), "absent"),
    (Result(1, "", "Cannot connect to the Docker daemon"), "unknown (docker could not be asked"),
])
def test_status_tells_absent_from_could_not_ask(docker_host, answer, said):
    # arrange
    docker_host.answers["container"] = answer

    # act
    status = dockercontainer.DockerContainerBackend().status(_env())

    # assert
    assert said in status


# --- the image reference --------------------------------------------------------------------------------


def test_local_starts_what_build_image_tags_and_a_tag_starts_the_published_reference(monkeypatch, tmp_path):
    # arrange: agile-cockpit's entry, with its constant `tag: latest`
    document = {"artifacts": {"app": {"kind": "image", "registry": "ghcr.io/o", "repository": "app",
                                      "dockerfile": "Dockerfile", "context": ".", "tag": "dev"}}}
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: document)
    monkeypatch.setattr(deployment, "declared", lambda: deployment.Source("artifacts", "app", "ghcr.io/o", "app"))

    # act / assert
    assert dockercontainer._reference(_BUILT) == "ghcr.io/o/app:dev"
    assert dockercontainer._reference(_PUBLISHED) == "ghcr.io/o/app:1.4.0"
