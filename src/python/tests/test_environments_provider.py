"""Unit tests for simplon.manifest.environments.Provider - the stateful environments seam every adopting product
used to carry as a scaffolded copy. The precedence and the group/environment collision are what these
pin down, because that is where the copies had already drifted apart. AAA throughout.
"""
import pytest

from simplon.manifest import context, environments
from simplon.manifest.environments import Provider

_MANIFEST = """product: sample
words: 2
commands:
  test: { impl: "sample.cli:test", help: "Run the suite." }
  up: { impl: "sample.cli:up", help: "Bring it up." }

ci:
  test:
    tasks:
      test: { command: "test", level: system, type: functional }
cd:
  default: prod
  environments:
    dev:  { backend: local, description: "Local." }
    test: { backend: local, description: "Trial." }
    prod: { backend: local, description: "Live." }
  deploy:
    tasks:
      up: { command: "up" }
"""

_NO_ENVIRONMENTS = """product: sample
words: 2
commands:
  lint: { impl: "sample.cli:lint", help: "Lint it." }

ci:
  code:
    tasks:
      lint: { command: "lint" }
"""


@pytest.fixture
def provider(monkeypatch, tmp_path):
    manifest = tmp_path / "sample.yaml"
    manifest.write_text(_MANIFEST)
    context.set_current(context.ProductContext(name="sample", root=tmp_path, manifest_path=manifest))
    monkeypatch.delenv("SAMPLE_ENV", raising=False)
    return Provider("SAMPLE_ENV", shim="./sample.sh")


def test_the_matrix_is_read_out_of_the_products_manifest(provider):
    # arrange: the fixture registered a manifest carrying three environments

    names = provider.names()

    assert names == ["dev", "test", "prod"]


def test_without_the_variable_the_manifest_default_is_the_target(provider):
    # arrange: the fixture cleared SAMPLE_ENV

    target = provider.default()

    assert target == "prod"


def test_the_exported_variable_selects_an_environment_the_cli_token_cannot_reach(provider, monkeypatch):
    # arrange: `test` is also a GROUP, so `./sample.sh test ...` runs the suite, not the instance
    monkeypatch.setenv("SAMPLE_ENV", "test")

    target = provider.default()

    assert target == "test"


def test_an_unknown_variable_value_falls_back_to_the_manifest_default(provider, monkeypatch):
    # arrange: a typo, or a variable left over from another product
    monkeypatch.setenv("SAMPLE_ENV", "staging")

    target = provider.default()

    assert target == "prod", "an unknown name must not become a target no command can act on"


def test_the_selected_target_and_the_active_environment_are_the_same_one(provider, monkeypatch):
    # arrange: the exact case the scaffolded copies disagreed on
    monkeypatch.setenv("SAMPLE_ENV", "dev")

    selected, active = provider.default(), provider.current()

    assert active.name == selected == "dev", (
        "default() drives the CLI's env-first selection and current() drives the commands; two answers "
        "means the CLI targets one environment while the command acts on another")


def test_a_manifest_without_environments_still_yields_a_runnable_local_one(monkeypatch, tmp_path):
    # arrange: a product that has not reached deployment yet
    manifest = tmp_path / "sample.yaml"
    manifest.write_text(_NO_ENVIRONMENTS)
    context.set_current(context.ProductContext(name="sample", root=tmp_path, manifest_path=manifest))
    monkeypatch.delenv("SAMPLE_ENV", raising=False)

    provider = Provider("SAMPLE_ENV", shim="./sample.sh")

    assert provider.names() == ["dev"]
    assert provider.is_local() is True


def test_an_environment_whose_backend_the_product_implements_passes_the_gate(provider):
    # arrange: every environment in the fixture manifest is local

    provider.require_backend()

    assert provider.is_local() is True


def test_an_environment_on_an_unimplemented_backend_dies_rather_than_mis_running(provider):
    # arrange: the product implements `local`, the caller demands a backend nothing declares

    with pytest.raises(SystemExit):
        provider.require_backend("cloud")


def test_a_hint_for_an_environment_shadowed_by_a_group_uses_the_variable(provider):
    # arrange: `test` names both an environment and a command group

    hint = provider.command_hint("test", "deploy down")

    assert hint == "SAMPLE_ENV=test ./sample.sh deploy down", (
        "the plain token form would run the GROUP, so an operator following this hint would tear down "
        "nothing and believe they had")


def test_a_hint_for_an_unshadowed_environment_uses_the_plain_token(provider):
    # arrange: `prod` collides with no group

    hint = provider.command_hint("prod", "deploy down")

    assert hint == "./sample.sh prod deploy down"


def test_the_provider_exposes_what_the_cli_seam_reads_off_it(provider):
    # arrange: simplon.cli.EnvironmentProvider is structural, so the attributes ARE the contract

    seam = (provider.ENV_VAR, provider.LOCAL)

    assert seam == ("SAMPLE_ENV", environments.LOCAL)


_TWO_BACKENDS = """product: sample
words: 2
commands:
  up: { impl: "sample.cli:up", help: "Bring it up." }

ci:
  code:
    tasks:
      up: { command: "up" }
cd:
  default: dev
  environments:
    dev:  { backend: local, description: "Local." }
    prod: { backend: cloud, description: "Live." }
"""


class _Backend:
    """A structural `simplon.adapters.backend.Backend`: the Provider only asks which instance an
    environment resolves to, never drives one."""

    def __init__(self, name: str) -> None:
        self.name = name

    def deploy(self, env, version) -> int:
        raise NotImplementedError

    def destroy(self, env) -> int:
        raise NotImplementedError

    def status(self, env) -> str:
        raise NotImplementedError


@pytest.fixture
def two_backends(monkeypatch, tmp_path):
    manifest = tmp_path / "sample.yaml"
    manifest.write_text(_TWO_BACKENDS)
    context.set_current(context.ProductContext(name="sample", root=tmp_path, manifest_path=manifest))
    monkeypatch.delenv("SAMPLE_ENV", raising=False)


def test_the_gate_rules_on_the_named_environment_not_the_active_one(two_backends, capsys):
    # arrange: the active environment is the local `dev`; the CLI asks about `prod` before it has
    # published the variable (netctl#1912), so the gate must not read the active one
    provider = Provider("SAMPLE_ENV", shim="./sample.sh", valid_backends=("local", "cloud"))

    with pytest.raises(SystemExit):
        provider.require_backend(name="prod")

    assert "environment 'prod' needs backend 'local', has 'cloud'" in capsys.readouterr().err


def test_a_named_local_environment_passes_the_gate_while_the_active_one_is_not(two_backends, monkeypatch):
    # arrange: the active environment is the cloud `prod`
    monkeypatch.setenv("SAMPLE_ENV", "prod")
    provider = Provider("SAMPLE_ENV", shim="./sample.sh", valid_backends=("local", "cloud"))

    provider.require_backend(name="dev")

    assert provider.current().name == "prod", "the gate passed on the NAMED environment, not the active one"


def test_a_named_environment_the_matrix_does_not_carry_dies_rather_than_passing(two_backends, capsys):
    # arrange: a typo. Passing it would read "nothing to check" as "checked and fine"
    provider = Provider("SAMPLE_ENV", shim="./sample.sh", valid_backends=("local", "cloud"))

    with pytest.raises(SystemExit):
        provider.require_backend(name="staging")

    err = capsys.readouterr().err
    assert "environment 'staging' is not in the matrix" in err
    assert "dev, prod" in err


def test_with_a_backend_registry_the_valid_backends_are_its_keys(two_backends):
    # arrange: netctl derives its valid backends from its registry, so a new backend is one entry
    provider = Provider("SAMPLE_ENV", shim="./sample.sh",
                        backends={"local": _Backend("local"), "cloud": _Backend("cloud")})

    names = provider.names()

    assert names == ["dev", "prod"]


def test_with_a_backend_registry_is_local_asks_which_instance_the_environment_resolves_to(two_backends):
    # arrange: one implementation registered under two tags. A string comparison says `cloud` is not
    # local; the instance it resolves to is the local one, and that is what decides
    local = _Backend("local")
    provider = Provider("SAMPLE_ENV", shim="./sample.sh", backends={"local": local, "cloud": local})

    verdict = (provider.is_local("dev"), provider.is_local("prod"))

    assert verdict == (True, True)


def test_with_a_backend_registry_a_backend_nobody_implements_is_refused_not_called_remote(two_backends):
    # arrange: the matrix allows `cloud`, the registry implements only `local`. "Not local" would send a
    # caller down the remote path of a backend that does not exist
    provider = Provider("SAMPLE_ENV", shim="./sample.sh", valid_backends=("local", "cloud"),
                        backends={"local": _Backend("local")})

    with pytest.raises(ValueError, match="no backend registered for 'cloud'"):
        provider.is_local("prod")


def test_without_a_backend_registry_is_local_compares_the_backend_tag(two_backends):
    # arrange: the kernel's own callers (tasks.devservers) have no registry to resolve against
    provider = Provider("SAMPLE_ENV", shim="./sample.sh", valid_backends=("local", "cloud"))

    verdict = (provider.is_local("dev"), provider.is_local("prod"))

    assert verdict == (True, False)
