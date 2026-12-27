"""si#877: an environment whose backend the PRODUCT registers may declare `required:`/`optional:`/`secret:`
without `stack:`, and the kernel enforces and redacts them as it does for Portainer.

Measured 2026-11-24 by agile-cockpit on simplon 0.50.0: its own `backend: local` starts a container that
needs `SECRET_KEY`, and `dev: { backend: local, required: [SECRET_KEY], secret: [SECRET_KEY] }` was refused
at load with "no deployment for those values to be given to". The product backend IS that deployment; the
loader could not know it, so the product kept `REQUIRED = ("SECRET_KEY",)` in its own code and lost the
declaration, the redaction and the argv refusal (si#833) for the one value it needs.

AAA; the name states the behaviour under test.
"""
import pytest

from simplon.adapters import backend
from simplon.kernel import secrets
from simplon.manifest import context, deployment, environments
from simplon.tasks import deploy

#: agile-cockpit's environment, as it wanted to write it (si#877).
_DEV = {"backend": "local", "required": ["SECRET_KEY"], "secret": ["SECRET_KEY"]}


def _document(dev: dict) -> dict:
    return {"cd": {"environments": {"dev": dev}, "default": "dev"}}


# --- the load: refused only where the kernel ships the backend ---------------------------------------


def test_a_product_backend_may_declare_its_values_without_a_stack():
    # act
    env = environments.parse_data(_document(_DEV)).environments["dev"]

    # assert
    assert (env.required, env.secret, env.stack) == (("SECRET_KEY",), ("SECRET_KEY",), "")


@pytest.mark.parametrize("shipped", environments.STACK_ONLY_BACKENDS)
def test_a_backend_the_kernel_ships_still_has_nowhere_to_give_them(shipped):
    # arrange: neither of the kernel's backends hands a declared value to anything but a stack
    document = _document({**_DEV, "backend": shipped})

    # act / assert
    with pytest.raises(ValueError) as refused:
        environments.parse_data(document)

    assert "no deployment for those values to be given to" in str(refused.value)
    assert f"`{shipped}`" in str(refused.value)


def test_the_kernels_backend_names_are_the_ones_its_deploy_commands_ship(monkeypatch):
    """ONE SOURCE: the load refuses on the names `deploy:up` really resolves when the product registers
    nothing. A backend the kernel starts shipping and the loader does not know would let a stack-less
    declaration through to a backend that ignores it."""
    # arrange
    monkeypatch.setattr(backend, "_REGISTERED", {})

    # act / assert
    assert set(deploy.drivable_backends()) == set(environments.KERNEL_BACKENDS)


# --- the run: the launcher keeps them, the kernel refuses a missing one before the backend --------------


def test_a_deploy_keeps_and_redacts_what_a_product_backend_declares():
    # act
    roles = deploy.variable_roles(_document(_DEV), "deploy:up")

    # assert
    assert roles == {"SECRET_KEY": secrets.SECRET}


def test_a_destroy_keeps_none_of_them():
    # act / assert: a destroy is given no values, as for Portainer
    assert deploy.variable_roles(_document(_DEV), "deploy:down") == {}


class _Recorder:
    name = "local"

    def __init__(self) -> None:
        self.deployed: list[str] = []

    def deploy(self, env, version) -> int:
        self.deployed.append(env.name)
        return 0

    def destroy(self, env) -> int:
        return 0

    def status(self, env) -> str:
        return ""


@pytest.fixture
def product(monkeypatch, tmp_path):
    recorder = _Recorder()
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: _document(_DEV))
    monkeypatch.setattr(deployment, "declared",
                        lambda: deployment.Source("deploy", "app", "ghcr.io/o", "app"))
    monkeypatch.setattr(deployment, "resolve",
                        lambda *args, **kwargs: deployment.Version("1.0.0", "1.0.0", False))
    monkeypatch.setattr(backend, "_REGISTERED", {"local": recorder})
    monkeypatch.setenv(context.ENVIRONMENT_ENV, "dev")
    return recorder


def test_a_missing_required_value_is_refused_by_name_before_the_backend_runs(product, monkeypatch):
    # arrange
    monkeypatch.delenv("SECRET_KEY", raising=False)

    # act / assert
    with pytest.raises(ValueError) as refused:
        deploy.up("1.0.0")

    assert "SECRET_KEY" in str(refused.value)
    assert product.deployed == []


def test_a_present_value_reaches_the_backend_and_is_registered_secret(product, monkeypatch):
    # arrange
    monkeypatch.setenv("SECRET_KEY", "k-877-canary")
    secrets.reset()

    # act
    rc = deploy.up("1.0.0")

    # assert
    assert (rc, product.deployed) == (0, ["dev"])
    assert secrets.redact("key k-877-canary") == "key ***"
    with pytest.raises(ValueError):
        secrets.check_argv(["docker", "run", "-e", "SECRET_KEY=k-877-canary"])
    secrets.reset()


def test_a_missing_value_is_refused_before_the_registry_is_asked(product, monkeypatch):
    # arrange: a registry that must not be reached (si#1149)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    asked: list[str] = []
    monkeypatch.setattr(deployment, "resolve", lambda *args, **kwargs: asked.append("registry"))

    # act: a refusal of its own kind, which the CLI prints without a traceback
    with pytest.raises(context.TaskRefused) as refused:
        deploy.up("1.0.0")

    # assert
    assert "SECRET_KEY" in str(refused.value) and asked == []
