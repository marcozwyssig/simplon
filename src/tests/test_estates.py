"""si#883 a-c: `cd: estates:` names a product's estates, `--estate` picks one per run, CI names one literally.

The estate's content is opaque to the kernel: what is tested is the name -> file resolution, the flag taken
off the command line after an env-first group, the refusal of a deployment that names none on a manifest
that declares estates, and the literal a derived run line carries, read from the `estate:` next to an
environment's `deploys:` (si#883 F9). A manifest without `cd: estates:` is held unchanged in each.
"""
import textwrap

import pytest
import yaml

from simplon import cli
from simplon.adapters import estates
from simplon.manifest import catalogue as catalogue_mod, context
from simplon.manifest import load as manifest_mod
from simplon.manifest.clitaxonomy import CommandTaxonomy, TaxonomyNode
from simplon.manifest.context import ProductContext
from simplon.tasks import deploy, workflowgen

_SECTION = {"env_var": "SAMPLE_ESTATES", "paths": {"lab": "estates/lab.yml", "acme": "acme/estate.yml"}}


def _cd(section=_SECTION, **cd) -> dict:
    return {"cd": {"estates": section, **cd}}


@pytest.fixture(autouse=True)
def _no_ambient_estate(monkeypatch):
    for name in ("SAMPLE_ESTATES", estates.ESTATE_ENV, estates.ESTATE_FILE_ENV):
        monkeypatch.delenv(name, raising=False)


def _register(monkeypatch, tmp_path, data):
    ctx = ProductContext("sample", tmp_path, tmp_path / "sample.yaml")
    monkeypatch.setattr(context, "_current", ctx)
    monkeypatch.setattr(ProductContext, "manifest_data", lambda self: data)
    return ctx


def _file(base, relative):
    path = base / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("opaque: true\n", encoding="utf-8")
    return path


# --- the section --------------------------------------------------------------------------------------

@pytest.mark.parametrize("document", [{}, {"cd": {"default": "dev"}}, {"estates": _SECTION}])
def test_a_manifest_without_the_section_under_cd_declares_no_estates(document):
    assert estates.declared(document) is None


def test_the_section_reads_its_keys():
    assert estates.declared(_cd()) == estates.EstateSpec("SAMPLE_ESTATES", _SECTION["paths"])


@pytest.mark.parametrize("section, fragment", [
    ("lab", "'cd: estates' must be a mapping"),
    ({"env_var": "E"}, "'cd: estates: paths' must map at least one"),
    ({"env_var": "E", "paths": {}}, "'cd: estates: paths' must map at least one"),
    ({"env_var": "E", "paths": {"lab": ""}}, "'cd: estates: paths: lab' must be a file path"),
])
def test_a_declared_section_that_cannot_resolve_an_estate_is_refused_by_name(section, fragment):
    with pytest.raises(ValueError, match=fragment):
        estates.declared(_cd(section))


def test_the_operator_directory_may_be_left_out_of_the_section(tmp_path):
    lab = _file(tmp_path, "x")
    spec = estates.declared(_cd({"paths": {"lab": "x"}}))

    assert spec is not None and spec.env_var == ""
    assert estates.resolve("lab", spec, tmp_path, {"": str(tmp_path / "nowhere")}) == lab.resolve()


def test_the_loader_reads_the_section_as_data_and_not_as_a_group():
    text = textwrap.dedent("""
        cd:
          estates: { paths: { lab: estates/lab.yml } }
          deploy:
            commands:
              up: { task: "deploy:up" }
        """)

    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load())

    assert "estates" not in loaded.groups


# --- the estate CI deploys: next to `deploys:` ---------------------------------------------------------

def test_the_ci_estate_is_the_environments_own():
    document = _cd(environments={"test": {"backend": "local", "deploys": "latest", "estate": "acme"}})

    assert estates.ci_estate(document, estates.declared(document), "test") == "acme"


def test_an_environment_naming_an_undeclared_estate_is_refused():
    document = _cd(environments={"test": {"backend": "local", "estate": "nope"}})

    with pytest.raises(ValueError, match="`estate: nope` is not declared in `cd: estates: paths`"):
        estates.ci_estate(document, estates.declared(document), "test")


def test_the_default_environment_is_the_one_a_line_without_an_env_names():
    document = _cd(default="dev", environments={"dev": {"backend": "local", "estate": "lab"}})

    assert estates.ci_estate(document, estates.declared(document), None) == "lab"


# --- name -> file -------------------------------------------------------------------------------------

def test_a_relative_path_is_read_from_the_products_root_when_no_operator_directory_is_named(tmp_path):
    lab = _file(tmp_path, "estates/lab.yml")

    assert estates.resolve("lab", estates.declared(_cd()), tmp_path, {}) == lab.resolve()


def test_the_operator_directory_is_where_a_relative_path_is_read_from(tmp_path):
    operator = tmp_path / "operator"
    acme = _file(operator, "acme/estate.yml")

    found = estates.resolve("acme", estates.declared(_cd()), tmp_path / "product",
                            {"SAMPLE_ESTATES": str(operator)})

    assert found == acme.resolve()


def test_an_absolute_path_stays_as_it_is(tmp_path):
    there = _file(tmp_path, "elsewhere/x.yml")
    spec = estates.declared(_cd({"env_var": "E", "paths": {"x": str(there)}}))

    assert estates.resolve("x", spec, tmp_path / "root", {"E": str(tmp_path / "op")}) == there.resolve()


def test_an_undeclared_name_is_refused_with_the_declared_ones(tmp_path):
    with pytest.raises(context.TaskRefused, match="estate 'nope' is not declared.*acme, lab"):
        estates.resolve("nope", estates.declared(_cd()), tmp_path, {})


def test_a_name_whose_file_is_not_there_is_refused_naming_the_file_and_the_directory(tmp_path):
    with pytest.raises(context.TaskRefused) as refused:
        estates.resolve("acme", estates.declared(_cd()), tmp_path, {"SAMPLE_ESTATES": str(tmp_path / "op")})

    assert f"{tmp_path / 'op' / 'acme' / 'estate.yml'}, which is not a file" in str(refused.value)
    assert f"SAMPLE_ESTATES={tmp_path / 'op'}" in str(refused.value)


# --- what a deploy task reads -------------------------------------------------------------------------

def test_a_task_reading_the_estate_gets_the_file_the_run_named(monkeypatch, tmp_path):
    _register(monkeypatch, tmp_path, _cd())
    lab = _file(tmp_path, "estates/lab.yml")
    monkeypatch.setenv(estates.ESTATE_ENV, "lab")

    assert estates.current() == lab.resolve()


def test_a_run_that_names_no_estate_is_refused_where_the_manifest_declares_them(monkeypatch, tmp_path):
    _register(monkeypatch, tmp_path, _cd())

    with pytest.raises(context.TaskRefused, match="named none: give --estate after the group.*acme, lab"):
        estates.current()


def test_a_task_reading_an_estate_on_a_manifest_without_any_is_refused(monkeypatch, tmp_path):
    _register(monkeypatch, tmp_path, {})
    monkeypatch.setenv(estates.ESTATE_ENV, "lab")

    with pytest.raises(context.TaskRefused, match="declares no 'cd: estates:'"):
        estates.current()


def test_the_kernels_deployment_has_no_estate_on_a_manifest_without_the_section(monkeypatch, tmp_path):
    _register(monkeypatch, tmp_path, {})

    assert deploy._estate() is None


def test_the_kernels_deployment_refuses_when_the_manifest_declares_estates_and_none_is_named(
        monkeypatch, tmp_path):
    _register(monkeypatch, tmp_path, _cd())

    with pytest.raises(context.TaskRefused, match="named none"):
        deploy._estate()


# --- the flag, after an env-first group ---------------------------------------------------------------

_TAXONOMY = CommandTaxonomy({"deploy": ("up", "down"), "build": ("build", "diff")}, frozenset({"deploy"}))


@pytest.mark.parametrize("argv", [
    ["sample", "deploy", "--estate", "lab", "up"],
    ["sample", "deploy", "--estate=lab", "up"],
])
def test_the_flag_after_an_env_first_group_is_taken_off_the_line_and_exported(monkeypatch, tmp_path, argv):
    ctx = _register(monkeypatch, tmp_path, _cd())
    lab = _file(tmp_path, "estates/lab.yml")
    environ: dict[str, str] = {}

    named = cli.consume_estate(argv, _TAXONOMY, ctx, environ)

    assert named == "lab"
    assert argv == ["sample", "deploy", "up"]
    assert environ == {estates.ESTATE_ENV: "lab", estates.ESTATE_FILE_ENV: str(lab.resolve())}


def test_the_flag_after_a_nested_env_first_group_is_taken_too(monkeypatch, tmp_path):
    tree = {"deploy": TaxonomyNode(name="deploy", commands=("up",), env_first=True,
                                   groups={"rescue": TaxonomyNode(name="rescue", commands=("now",))})}
    ctx = _register(monkeypatch, tmp_path, _cd())
    _file(tmp_path, "estates/lab.yml")
    argv = ["sample", "deploy", "rescue", "--estate", "lab", "now"]

    cli.consume_estate(argv, CommandTaxonomy.from_tree(tree), ctx, {})

    assert argv == ["sample", "deploy", "rescue", "now"]


def test_a_line_without_the_flag_is_left_alone_and_reads_no_manifest(monkeypatch, tmp_path):
    ctx = _register(monkeypatch, tmp_path, None)   # a manifest read would hand back None and fail
    argv = ["sample", "deploy", "up"]
    environ: dict[str, str] = {}

    assert cli.consume_estate(argv, _TAXONOMY, ctx, environ) is None
    assert argv == ["sample", "deploy", "up"] and environ == {}


def test_the_flag_after_an_agnostic_group_is_left_to_click(monkeypatch, tmp_path):
    ctx = _register(monkeypatch, tmp_path, _cd())
    argv = ["sample", "build", "--estate", "lab", "diff"]

    assert cli.consume_estate(argv, _TAXONOMY, ctx, {}) is None
    assert argv == ["sample", "build", "--estate", "lab", "diff"]


def test_the_flag_on_a_manifest_without_estates_is_refused(monkeypatch, tmp_path):
    ctx = _register(monkeypatch, tmp_path, {})

    with pytest.raises(context.TaskRefused, match="declares no 'cd: estates:'"):
        cli.consume_estate(["sample", "deploy", "--estate", "lab", "up"], _TAXONOMY, ctx, {})


def test_an_undeclared_name_on_the_line_is_refused_and_nothing_is_exported(monkeypatch, tmp_path):
    ctx = _register(monkeypatch, tmp_path, _cd())
    environ: dict[str, str] = {}

    with pytest.raises(context.TaskRefused, match="estate 'nope' is not declared"):
        cli.consume_estate(["sample", "deploy", "--estate", "nope", "up"], _TAXONOMY, ctx, environ)

    assert environ == {}


@pytest.mark.parametrize("argv", [["sample", "deploy", "--estate"], ["sample", "deploy", "--estate", "--help"]])
def test_the_flag_without_a_name_is_refused(monkeypatch, tmp_path, argv):
    ctx = _register(monkeypatch, tmp_path, _cd())

    with pytest.raises(context.TaskRefused, match="needs an estate name"):
        cli.consume_estate(argv, _TAXONOMY, ctx, {})


# --- the literal in a derived run line ----------------------------------------------------------------

_PRODUCT = """
tasks:
  gate: { impl: "simplon.test_impls:nullary", help: "Gate.", unattended: true }
ci:
  test:
    commands:
      gate: { task: gate }
cd:
  deploy:
    commands:
      up: { task: "deploy:up" }
"""

_WORKFLOWS = """
workflows:
  ci:
    exception: "a test fixture"
    on: [push]
    jobs:
      lab:
        runs-on: ubuntu-latest
        steps:
          - command: test gate
          - command: deploy up
          - command: deploy up
            env: { DELIVERY_ENVIRONMENT: prod }
"""

_MATRIX = {"default": "dev",
           "environments": {"dev": {"backend": "local", "estate": "lab"},
                            "prod": {"backend": "local", "deploys": "1.4.0", "estate": "acme"}}}


@pytest.fixture(scope="module")
def product_manifest():
    return manifest_mod.load(_PRODUCT, catalogue=catalogue_mod.load())


def _runs(manifest, cd: dict) -> list[str]:
    data = {**yaml.safe_load(textwrap.dedent(_WORKFLOWS)), "cd": cd}
    picked = next(w for w in workflowgen.parse(data) if w.key == "ci")
    text = workflowgen.render(picked, manifest=manifest, product="sample", source="sample.yaml",
                              environments=data, artifacts={})
    return [step["run"] for step in yaml.safe_load(text)["jobs"]["lab"]["steps"]
            if "run" in step and "sample.sh" in step["run"]]


def test_a_derived_env_first_run_line_names_its_environments_estate_as_a_literal(product_manifest):
    runs = _runs(product_manifest, {"estates": _SECTION, **_MATRIX})

    assert runs == ["exec ./sample.sh test gate", "exec ./sample.sh deploy --estate lab up",
                    "exec ./sample.sh deploy --estate acme up"]


def test_a_manifest_without_estates_derives_the_run_lines_it_always_did(product_manifest):
    runs = _runs(product_manifest, _MATRIX)

    assert runs == ["exec ./sample.sh test gate", "exec ./sample.sh deploy up", "exec ./sample.sh deploy up"]


def test_an_environment_naming_no_estate_gets_no_option_and_its_deploy_refuses_on_the_runner(product_manifest):
    matrix = {"default": "dev", "environments": {"dev": {"backend": "local"},
                                                 "prod": {"backend": "local", "estate": "acme"}}}

    runs = _runs(product_manifest, {"estates": _SECTION, **matrix})

    assert runs == ["exec ./sample.sh test gate", "exec ./sample.sh deploy up",
                    "exec ./sample.sh deploy --estate acme up"]


def test_an_undeclared_ci_estate_is_refused_where_the_line_is_written(product_manifest):
    matrix = {"default": "dev", "environments": {"dev": {"backend": "local", "estate": "nope"}}}

    with pytest.raises(ValueError, match="step 2: `deploy up`: environment 'dev': `estate: nope` is not declared"):
        _runs(product_manifest, {"estates": _SECTION, **matrix})
