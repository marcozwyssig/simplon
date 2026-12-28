"""si#1419: `sites:` writes several environments at once. Each site is an environment `<environment>-<site>` with the
environment's keys, where a key it states itself stands instead. AAA; the name states the behaviour."""
import copy
from pathlib import Path

import pytest
import yaml

from simplon import cli
from simplon.manifest import context, environments, load
from simplon.tasks import completiongen, deploy, env as env_cmd

FIXTURES = Path(__file__).parent / "fixtures"
FLAT, SITES = (yaml.safe_load((FIXTURES / name).read_text(encoding="utf-8")) for name in ("sites-flat.yaml", "sites.yaml"))


def _document(sites: object, **others: object) -> dict:
    prod = {"backend": "x", "required": ["A", "B"], "sites": sites}
    return {"cd": {"default": "dev", "environments": {"dev": {"backend": "x"}, "prod": prod, **others}}}


@pytest.fixture
def product(tmp_path, monkeypatch):
    """The product `sites.yaml` describes, with no variable of this machine naming an environment."""
    manifest = tmp_path / "depot.yaml"
    manifest.write_text((FIXTURES / "sites.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("depot", tmp_path, manifest))
    for name in (context.ENVIRONMENT_ENV, "DEPOT_ENV"):
        monkeypatch.delenv(name, raising=False)


def _provider() -> environments.Provider:
    return environments.Provider("DEPOT_ENV", shim="./depot.sh", valid_backends=("devcontainer", "portainer"))


# --- what a site is ------------------------------------------------------------------------------------------------

def test_sites_are_the_environments_somebody_wrote_out_before():
    # act / assert: every key, not only the ones a site states
    assert environments.parse_data(SITES) == environments.parse_data(FLAT)
    assert completiongen.environments_of(SITES) == completiongen.environments_of(FLAT) == ("dev", "prod-north", "prod-south")
    assert deploy.variable_roles(SITES, "deploy:up") == deploy.variable_roles(FLAT, "deploy:up")


def test_what_a_site_states_replaces_the_environments_value_as_a_whole():
    # act
    envs = environments.parse_data(_document({"a": {"required": ["C"]}, "b": None})).environments
    # assert
    assert envs["prod-a"].required == ("C",) and envs["prod-b"].required == ("A", "B")


def test_reading_the_matrix_leaves_the_document_as_it_was():
    # arrange
    document = _document({"a": {"carrier": ""}})
    before = copy.deepcopy(document)
    # act
    environments.matrix_section(document)
    # assert
    assert document == before


def test_a_matrix_without_sites_is_handed_on_untouched():
    # arrange
    document = {"cd": {"environments": {"dev": {"backend": "x"}}, "default": "dev"}}
    # act / assert
    assert environments.matrix_section(document)["environments"] is document["cd"]["environments"]


@pytest.mark.parametrize("sites, others, said", [
    ({}, {}, "environment 'prod': `sites:` must be a mapping of at least one site"),
    (["a"], {}, "environment 'prod': `sites:` must be a mapping of at least one site"),
    (None, {}, "environment 'prod': `sites:` must be a mapping of at least one site"),
    ({"a": "box"}, {}, "environment 'prod': site 'a' must be a mapping of the keys it states itself"),
    ({"a": {"sites": {"b": {}}}}, {}, "environment 'prod': site 'a' has `sites:` of its own"),
    ({"a": {}}, {"prod-a": {"backend": "x"}}, "'prod-a' is both"),
    ({"a-b": {}}, {"prod-a": {"backend": "x", "sites": {"b": {}}}}, "'prod-a-b' is both"),
    ({"a": {"carier": "x"}}, {}, "environment 'prod-a': does not take carier"),
])
def test_sites_that_say_nothing_or_two_things_are_refused(sites, others, said):
    with pytest.raises(ValueError) as refused:
        environments.parse_data(_document(sites, **others))
    assert said in str(refused.value)


def test_a_misspelt_sites_hears_the_right_word():
    with pytest.raises(ValueError, match=r"does not take site - an environment takes .*sites"):
        environments.parse_data({"cd": {"default": "e", "environments": {"e": {"backend": "x", "site": {}}}}})


# --- an environment with sites is no place to run in ---------------------------------------------------------------

def _refused(capsys, argv: list[str]) -> str:
    with pytest.raises(SystemExit) as ended:
        cli.resolve_environment(argv, _provider(), context.current().manifest().taxonomy().groups)
    assert ended.value.code == 1
    return " ".join(capsys.readouterr().err.split())


def test_the_environment_alone_is_refused_with_its_sites(product, monkeypatch, capsys):
    # act / assert: on the line, and in either variable
    said = "'prod' has sites, and a command runs on one of them: prod-north, prod-south"
    assert said in _refused(capsys, ["depot", "prod", "deploy", "up"])
    monkeypatch.setenv(context.ENVIRONMENT_ENV, "prod")
    assert said in _refused(capsys, ["depot", "deploy", "up"])
    monkeypatch.delenv(context.ENVIRONMENT_ENV)
    monkeypatch.setenv("DEPOT_ENV", "prod")
    assert said in _refused(capsys, ["depot", "deploy", "up"])


def test_one_site_is_refused_like_several():
    # act / assert: so a second site breaks no script
    with pytest.raises(ValueError, match=r"'prod' has sites, and a command runs on one of them: prod-a"):
        environments.parse_data({"cd": {**_document({"a": {}})["cd"], "default": "prod"}})


def test_a_site_is_named_like_any_environment(product):
    argv = ["depot", "prod-south", "deploy", "up"]
    assert cli.resolve_environment(argv, _provider(), context.current().manifest().taxonomy().groups) == "prod-south"


def test_the_listing_says_which_keys_a_site_states_itself(product, capsys):
    # act
    assert env_cmd.environments() == 0
    # assert
    lines = [line.rstrip() for line in capsys.readouterr().out.splitlines()][-3:]
    assert lines == [
        "  * dev         devcontainer This checkout.",
        "    prod-north  portainer Production. (site of prod, states itself: carrier box-north)",
        "    prod-south  portainer The one that waits. (site of prod, states itself: carrier box-south, deploys v1.3.0, "
        "description)"]


# --- the word that is gone -----------------------------------------------------------------------------------------

def test_the_reserved_cd_site_names_sites():
    with pytest.raises(ValueError, match=r"`cd: site:`, which is gone .*`sites:`"):
        load.load("product: d\ncd:\n  site: { a: 1 }\n  deploy:\n    commands:\n      up: { task: \"deploy:up\" }\n")
