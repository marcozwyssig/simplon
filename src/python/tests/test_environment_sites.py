"""si#1419: `sites:` writes several environments at once. Each site is an environment `<environment>-<site>` with the
environment's keys, where a key it states itself stands instead. AAA; the name states the behaviour."""
import copy
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from simplon import cli
from simplon.manifest import context, environments, load
from simplon.tasks import completiongen, deploy, env as env_cmd, workflowgen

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
    ({False: {}}, {}, "environment 'prod': the name False of a site or of the environment is no text"),
    ({1.1: {}}, {}, "environment 'prod': the name 1.1 of a site or of the environment is no text"),
])
def test_sites_that_say_nothing_or_two_things_are_refused(sites, others, said):
    with pytest.raises(ValueError) as refused:
        environments.parse_data(_document(sites, **others))
    assert said in str(refused.value)


def test_an_environment_with_sites_whose_name_is_no_text_is_refused():
    # act / assert: bare `on:` is True in YAML
    with pytest.raises(ValueError, match=r"environment 'True': the name True .* is no text .*quote it"):
        environments.parse_data({"cd": {"default": "True-a", "environments": {True: {"backend": "x", "sites": {"a": {}}}}}})


def test_a_wrong_key_is_named_where_it_stands():
    # arrange
    common, own, no_text = _document({"a": {}}), _document({"a": {"carier": "x"}}), _document({"a": {1: "x"}})
    common["cd"]["environments"]["prod"]["carier"] = "x"
    # act
    with pytest.raises(ValueError) as at_the_environment:
        environments.parse_data(common)
    with pytest.raises(ValueError) as at_the_site:
        environments.parse_data(own)
    with pytest.raises(ValueError, match="environment 'prod-a': does not take 1 "):
        environments.parse_data(no_text)
    # assert: only an environment takes `sites:`
    assert "environment 'prod': does not take carier" in str(at_the_environment.value)
    assert "and `sites:`" in str(at_the_environment.value) and "`sites:`" not in str(at_the_site.value)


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


def _resolved(argv, provider=None, groups=()):
    return cli.resolve_environment(argv, provider or _provider(), groups)


def test_a_group_of_the_same_name_is_the_group(product, monkeypatch):
    # arrange: an environment `test` with sites beside the group `test`
    document = _document({"a": {}}, test={"backend": "x", "sites": {"a": {}}})
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: document)
    provider = environments.Provider("DEPOT_ENV", shim="./depot.sh", valid_backends=("x",))
    # act / assert: the group with no environment named, and refused where no group has the name
    assert _resolved(["depot", "test", "unit"], provider, {"test"}) == "dev"
    with pytest.raises(SystemExit):
        _resolved(["depot", "test", "unit"], provider)


@pytest.mark.parametrize("argv", [["app"], ["app", "dev", "up"], ["app", "build"], ["app", "what", "up"]])
def test_a_provider_without_a_product_is_asked_and_nothing_else(monkeypatch, argv):
    # arrange: a product's own test of its provider registers no product
    monkeypatch.setattr(context, "_current", None)
    for name in (context.ENVIRONMENT_ENV, "APP_ENV"):
        monkeypatch.delenv(name, raising=False)
    stub = SimpleNamespace(ENV_VAR="APP_ENV", names=lambda: ("dev",), default=lambda: "dev")
    # act / assert
    assert _resolved(argv, stub, {"build"}) == "dev"


def test_a_line_without_an_unknown_word_reads_no_manifest(monkeypatch):
    # arrange
    def read(self):
        raise AssertionError("the manifest was read")
    monkeypatch.setattr(context, "_current", context.ProductContext("app", Path("/"), Path("/app.yaml")))
    monkeypatch.setattr(context.ProductContext, "manifest_data", read)
    for name in (context.ENVIRONMENT_ENV, "APP_ENV"):
        monkeypatch.delenv(name, raising=False)
    stub = SimpleNamespace(ENV_VAR="APP_ENV", names=lambda: ("dev",), default=lambda: "dev")
    # act / assert
    assert [_resolved(argv, stub, {"build"}) for argv in (["app"], ["app", "build"], ["app", "dev", "up"])] == ["dev"] * 3


def test_a_rollout_to_the_environment_hears_its_sites():
    # arrange
    document = copy.deepcopy(SITES)
    document["workflows"]["rollout"]["flow"] = [{"to": "prod"}]
    # act / assert
    with pytest.raises(ValueError, match="'prod' has sites, and a command runs on one of them: prod-north, prod-south"):
        workflowgen._rollout(workflowgen.parse(document)[0], document, None)


# --- what a site loses by stating a key itself ---------------------------------------------------------------------

NAME = {"host": "shop.example.org", "port": 8080}
LOGIN = {**NAME, "login": {"path": "/login"}}


@pytest.mark.parametrize("common, own, said", [
    ({"required": ["KEY", "WORD"], "secret": ["KEY", "WORD"]}, {"secret": ["KEY"]}, ("no longer secret: WORD",)),
    ({"optional": ["WORD"], "secret": ["WORD"]}, {"secret": []}, ("no longer secret: WORD",)),
    ({"required": ["KEY", "WORD"], "secret": ["WORD"]}, {"required": ["KEY"], "secret": []}, ()),
    ({"required": ["WORD"], "secret": ["WORD"]}, {"carrier": "box"}, ()),
    ({"proxy": LOGIN}, {"proxy": {"host": "b.example.org", "port": 8080}}, ("without the login of prod",)),
    ({"proxy": {**NAME, "networks": ["10.0.0.0/24"]}}, {"proxy": NAME}, ("without the networks of prod",)),
    ({"proxy": {**NAME, "networks": ["10.0.0.0/24"]}}, {"proxy": {**NAME, "networks": ["10.1.0.0/24"]}}, ()),
    ({"proxy": {**NAME, "https": True}}, {"proxy": NAME}, ("without the HTTPS of prod",)),
    ({"proxy": {"host": "shop.example.org", "https_port": 8443}}, {"proxy": NAME}, ("without the HTTPS of prod",)),
    ({"proxy": {**NAME, "https": True}}, {"proxy": {"host": "b.example.org", "https_port": 8443}}, ()),
    ({"required": ["WORD "], "secret": [" WORD"]}, {"secret": ["WORD"]}, ()),
    ({"required": ["WORD "], "secret": [" WORD"]}, {"secret": []}, ("no longer secret: WORD",)),
    ({"proxy": LOGIN}, {"proxy": {**LOGIN, "host": "b.example.org"}}, ()),
    ({"proxy": LOGIN}, {"proxy": None}, ()),
    ({"proxy": LOGIN}, {}, ()),
])
def test_what_fell_away_at_a_site_is_named(common, own, said):
    # arrange
    document = {"cd": {"environments": {"prod": {"backend": "x", **common, "sites": {"a": own}}}}}
    # act / assert
    assert environments.fell_away(document) == ({"prod-a": said} if said else {})


def test_the_listing_says_what_fell_away(product, monkeypatch, capsys):
    # arrange
    document = copy.deepcopy(SITES)
    document["cd"]["environments"]["prod"]["sites"]["north"]["secret"] = []
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: document)
    # act
    env_cmd.environments()
    # assert
    line, = (one for one in capsys.readouterr().out.splitlines() if "prod-north" in one)
    assert line.endswith("(site of prod, states itself: carrier box-north, secret; no longer secret: DEPOT_PASSWORD)")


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
        load.load("product: d\nwords: 2\ncd:\n  site: { a: 1 }\n  deploy:\n    tasks:\n      up: { command: \"deploy:up\" }\n")
