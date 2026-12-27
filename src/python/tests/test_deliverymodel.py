"""si#1219: a manifest as its delivery model - what is written where, what is refused, and that no comment is lost.

Without firn: these hold the exporter, the comparison and the files a start hands to firn. That firn makes the same
manifest of the model is `test_modelmigrate_e2e.py`. AAA throughout.
"""
import re
from pathlib import Path

import pytest
import yaml

import ownmanifest
import realmanifests
from simplon.manifest import catalogue, deliverymodel, modelfiles, modelschema, yamlkeys
from simplon.manifest.deliverymodel import difference, model_comments, yaml_comments
from simplon.manifest.manifestmodel import ModelExportError
from simplon.model import artifactschema
from simplon.tasks.migrate import migrate_text
from test_manifestmodel_e2e import NAMES

SHAPES = (Path(__file__).parent / "fixtures" / "delivery" / "shapes.yaml").read_text(encoding="utf-8")
HEAD = "product: demo\n"


def _export(text: str) -> deliverymodel.Exported:
    document = deliverymodel.written_out(yaml.load(text, Loader=yamlkeys.UniqueKeyLoader))
    return deliverymodel.export(text, document, catalogue.load())


def _body(text: str) -> str:
    """The model without its indentation, so an assertion names a line and not a depth."""
    return "\n".join(line.strip() for line in _export(HEAD + text).text.splitlines())


# --- what is written ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["simplon-v0.80.0", "shapes", *NAMES])
def test_every_manifest_in_the_repository_is_exported_with_every_comment(name):
    # arrange
    if name in NAMES:
        text = realmanifests.answer_release_rule(name, migrate_text(realmanifests.text(name)).text)
    else:
        text = SHAPES if name == "shapes" else ownmanifest.FROZEN.read_text(encoding="utf-8")

    # act
    exported = _export(text)

    # assert
    assert exported.comments == len(yaml_comments(text))
    assert sorted(model_comments(exported.text)) == sorted(comment.text for comment in yaml_comments(text))


def test_a_key_the_m2_knows_is_a_property_and_any_other_an_entry():
    body = _body("suites:\n  gates: [{ name: unit, suite: tests/unit, made_up: 3 }]\n")

    assert 'gates unit {\nsuite = "tests/unit"\nentry made_up {\nnumber = 3\n}\n}' in body


def test_the_layout_version_is_a_number_in_the_model():
    # arrange / act: as a text it reached the kernel as `"1"`, which is no version it knows (si#1366)
    body = _body("layout: { template: 1 }\n")

    # assert
    assert "layout {\ntemplate = 1\n}" in body


def test_a_value_of_another_shape_than_its_property_is_an_entry():
    # arrange: `args` is a flag in the M2, and the loader is who judges what a manifest may say
    body = _body('suites:\n  gates: [{ name: unit, args: "yes" }]\n')

    assert 'entry args {\ntext = "yes"\n}' in body and "args = " not in body


def test_a_text_of_two_lines_is_an_entry_where_the_property_holds_one_line():
    body = _body('suites:\n  gates: [{ name: unit, suite: "a\\nb" }]\n')

    assert 'entry suite {\ntext = "a\\nb"\n}' in body and "\nsuite = " not in body


def test_the_trigger_of_a_workflow_is_on_whether_it_is_quoted_or_not():
    # arrange: the bare word is the flag True to YAML 1.1, and the kernel reads both
    bare, quoted = (_body(f"workflows: {{ ci: {{ {key}: push }} }}\n") for key in ("on", '"on"'))

    # act / assert
    assert bare == quoted and "entry ci {\non = \"push\"" in bare


def test_an_artifact_is_of_the_class_of_its_kind_and_its_keys_are_properties():
    # arrange: the four shapes a kind's key has - text, texts, table, untyped (si#647)
    body = _body("artifacts:\n  checked: { kind: test-result }\n  app: { kind: image, tag: v1, platforms: [a, b], "
                 "build_args: { X: 1 }, name: n }\n  tool: { kind: file, token_from: TOOLS_TOKEN }\n")

    # assert
    assert "artifacts checked typeOf simplon.vocabulary.TestResult {\n}" in body
    assert ('artifacts app typeOf simplon.vocabulary.Image {\ntag = "v1"\nplatforms = "a", "b"\n'
            'build_args X {\nnumber = 1\n}\nname {\ntext = "n"\n}\n}') in body
    assert 'artifacts tool typeOf simplon.vocabulary.File {\ntoken_from = "TOOLS_TOKEN"\n}' in body    # si#1057
    assert "kind" not in body


@pytest.mark.parametrize("entry", ["tag: 3", "platforms: []", "build_args: {}", "platfroms: [a]"])
def test_what_no_property_of_the_kind_holds_as_written_is_an_entry(entry):
    # arrange: the loader is who refuses a key, and the model has to give the same document back
    assert f"entry {entry.partition(':')[0]} {{" in _body(f"artifacts: {{ app: {{ kind: image, {entry} }} }}\n")


def test_the_kinds_of_the_model_are_the_kinds_of_the_catalogue():
    # act / assert: both generated, from the same classes, by two templates
    assert list(modelschema.KINDS) == list(catalogue.load().kinds)
    for kind, cls in modelschema.KINDS.items():
        shapes = {name: shape for name, shape in artifactschema.validate(kind, {"kind": kind}).SHAPES.items()
                  if name != "kind"}
        said = {"text": "text", "texts": "texts", "map": "table", "flag": "flag", "one": "untyped"}
        assert {field.key: said[field.shape] for field in modelschema.RECORDS[cls].fields} == shapes


def test_a_section_may_be_a_scalar():
    assert 'output {\ntext = "build"\n}' in _body("output: build\n")


def test_two_things_of_one_name_under_the_product_are_two_resources_with_one_key():
    # arrange
    text = HEAD + "ci:\n  release:\n    commands:\n      out: { help: x, task: go }\nrelease: { url: u }\n"

    # act
    body = "\n".join(line.strip() for line in _export(text).text.splitlines())

    # assert: the group keeps the name, because references to its commands spell it
    assert "ci release {" in body
    assert 'data data-release {\nkey = "release"\n' in body


def test_a_name_firn_cannot_spell_keeps_its_original_in_key():
    assert 'data theme {\nentry a_b {\nkey = "a/b"\n' in _body('theme: { "a/b": 1, "a b": 2 }\n')
    assert 'entry entry-a_b {\nkey = "a b"\n' in _body('theme: { "a/b": 1, "a b": 2 }\n')
    assert 'entry _ {\nkey = ""\n' in _body('theme: { "": 1 }\n')


PLAN = """ci:
  build:
    commands:
      pack: {{ task: a, help: x }}
      note: {{ task: b, help: x }}
      all: {{ help: x, depends_on: {plan} }}
  test:
    commands:
      pack: {{ task: c, help: x }}
"""


@pytest.mark.parametrize("plan", ["[note]", "[build pack, note]"])
def test_a_plan_spelled_as_the_template_spells_it_is_references(plan):
    assert "depends_on = product.demo.demo.build" in _body(PLAN.format(plan=plan))


@pytest.mark.parametrize("plan", ["[build note]", "[gone]", "[build note, note]"])
def test_a_plan_spelled_otherwise_stays_texts_as_a_whole(plan):
    # arrange: references to the same commands would come back as `note`, another document
    body = _body(PLAN.format(plan=plan))

    assert "entry depends_on {\ntexts = " in body and "depends_on = " not in body


def _ports(produces: str) -> str:
    return _body(f"artifacts: {{ dist: {{ kind: file }}, log: {{ kind: file }} }}\n"
                 f"ci: {{ build: {{ commands: {{ go: {{ help: x, task: a, produces: {produces} }} }} }} }}\n")


@pytest.mark.parametrize("produces", ["{ file: dist }", "{ file: [dist, log] }", "{ evidence: [dist] }"])
def test_a_port_bound_as_the_template_writes_it_is_an_output(produces):
    assert "artifact = product.demo.demo.dist" in _ports(produces)


@pytest.mark.parametrize("produces", ["{ file: [dist] }", "{ evidence: dist }", "{ file: gone }"])
def test_a_port_bound_otherwise_stays_an_entry(produces):
    body = _ports(produces)

    assert "entry produces {" in body and "artifact = " not in body


# --- comments -------------------------------------------------------------------------------------------------

def test_a_comment_goes_above_the_entry_it_stood_at():
    body = _body("theme:\n  # own line\n  colour: blue  # behind\n  size: 3\n")

    assert "// own line\n// behind\nentry colour {" in body


def test_a_comment_between_the_elements_of_a_list_stays_between_them():
    assert '//first\ntexts = "a"\n// second\ntexts = "b", "c"' in _body(
        "theme:\n  - a  #first\n  # second\n  - b\n  - c\n")


def test_a_comment_deeper_than_what_follows_closes_the_block_before():
    # arrange: `# tail` belongs to `colour:`'s mapping, not to `size:`
    body = _body("theme:\n  colour:\n    dark: 1\n    # tail\n  size: 3\n")

    assert "number = 1\n}\n// tail\n}\nentry size {" in body


def test_a_hash_inside_a_text_is_no_comment():
    text = 'a: "x # y"  # one\nb: |\n  # text\n  more\n# two\nc: x#y\nd: >-\n  z # w\n'

    assert [comment.text for comment in yaml_comments(text)] == [" one", " two"]


def test_two_slashes_inside_a_text_are_no_comment_of_the_model():
    assert model_comments('a = "http://x" // one\nb = """// no\n// no"""\n// two\nc = "\\"// no"\n') == [" one", " two"]


def test_a_lost_comment_is_refused(monkeypatch):
    # arrange: a renderer that drops what stands above an entry
    monkeypatch.setattr(deliverymodel._Render, "say", lambda self, comments, indent: None)

    # act / assert
    with pytest.raises(ModelExportError, match="1 comment lines have no place in the model, the first `# gone`"):
        _export(HEAD + "# gone\ntheme: 1\n")


# --- what is refused, by name ---------------------------------------------------------------------------------

@pytest.mark.parametrize("text, said", [
    ("theme: { size: 1.5 }\n", r"theme\.size: a float has no shape"),
    ("theme: { day: 2026-12-23 }\n", r"theme\.day: a date has no shape"),
    ("theme: { on: 1 }\n", r"theme: the key True is no text"),
    ("1: x\n", r"top-level key 1 is no text"),
    ('theme: ["a\\u0007"]\n', r"theme\[0\]: the text holds a control character"),
    ("cd: { site: { a: 1 } }\n", r"cd\.site: the model has no place"),
    ("ci: { build: 3 }\n", r"ci\.build: is neither a group"),
    ("ci: { trigger: [push] }\n", r"ci\.trigger: is not of the shape"),
    ("artifacts: { app: { kind: imag } }\n", r"artifacts\.app\.kind: 'imag' is no artifact kind"),
    ("artifacts: { app: { path: x } }\n", r"artifacts\.app\.kind: None is no artifact kind"),
    ("ci: { prepare: [gone] }\n", r"ci\.prepare: names a command"),
])
def test_what_the_model_cannot_say_is_refused_with_its_path(text, said):
    with pytest.raises(ModelExportError, match=said):
        _export(HEAD + text)


def test_a_manifest_without_a_product_is_refused():
    with pytest.raises(ModelExportError, match="no `product:`"):
        _export("theme: 1\n")


# --- the comparison ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("old, new, said", [
    ({"a": {"b": 1}}, {"a": {"b": True}}, "a.b: int in the YAML, bool from the model"),
    ({"a": {"b": 1}}, {"a": {}}, "a.b: only in the YAML"),
    ({"a": {}}, {"a": {"b": 1}}, "a.b: only from the model"),
    ({"a": [1, 2]}, {"a": [2, 1]}, "a[0]: 1 in the YAML, 2 from the model"),
    ({"a": [1]}, {"a": [1, 2]}, "a: 1 elements in the YAML, 2 from the model"),
    ({"a": None}, {"a": {}}, "a: NoneType in the YAML, dict from the model"),
    ({"a": 1}, {"a": 1}, ""),
])
def test_the_first_difference_is_named_by_its_path(old, new, said):
    assert difference(old, new, {}) == said


def test_the_order_counts_where_it_is_the_authors_and_nowhere_else():
    # arrange
    old, new = {"with": {"a": 1, "b": 2}}, {"with": {"b": 2, "a": 1}}

    # act / assert
    assert difference(old, new, {}) == ""
    assert difference(old, new, {("with",): ("a", "b")}) == "with: the order of its keys"


# --- the files of a start -----------------------------------------------------------------------------------

def test_the_kernels_files_are_sorted_and_name_no_product_and_no_version():
    # act
    kernel = modelfiles.kernel_files()

    # assert
    assert list(kernel.files) == sorted(kernel.files)
    assert {"firn.toml", "m2/firn.toml", "templates/manifest.firnt"} < set(kernel.files)
    assert {path.split("/")[3] for path in kernel.files if path.startswith("m2/model/")} == set(modelfiles.M2_PACKAGES)
    assert kernel == modelfiles.kernel_files() and kernel.output == "out/manifest.yaml"
    assert 'version = "0"' in kernel.files["m2/firn.toml"].decode()


def test_a_kernel_without_its_m2_says_where_it_looked(tmp_path, monkeypatch):
    monkeypatch.setattr(modelfiles, "m2_source", lambda: tmp_path)

    with pytest.raises(RuntimeError, match=f"no M2 package catalogue at {tmp_path}"):
        modelfiles.kernel_files()


def test_a_product_has_a_model_when_a_firn_file_is_there_and_not_for_a_folder(tmp_path):
    # arrange
    folder = tmp_path / "src" / "firn" / "delivery" / "parts"
    assert modelfiles.model_files(tmp_path) == {}
    folder.mkdir(parents=True)
    (folder / "notes.txt").write_text("x")
    assert modelfiles.model_files(tmp_path) == {}

    # act
    (folder / "b.firn").write_text("b")
    (folder.parent / "a.firn").write_text("a")

    # assert
    assert modelfiles.model_files(tmp_path) == {
        "src/firn/delivery/a.firn": b"a", "src/firn/delivery/parts/b.firn": b"b"}


def test_the_stage_holds_the_kernels_metamodel_and_nothing_older(tmp_path):
    # arrange
    staged = tmp_path / "build" / "firn" / "delivery"
    (staged / "m2").mkdir(parents=True)
    (staged / "m2" / "old.firn").write_text("of an earlier kernel")

    # act
    modelfiles.stage(tmp_path)

    # assert: whole, ignored by git wherever the product's own .gitignore ends, and nothing outside it
    wanted = {path: content for path, content in modelfiles.kernel_files().files.items() if path.startswith("m2/")}
    assert {path.relative_to(staged).as_posix(): path.read_bytes() for path in staged.rglob("*") if path.is_file()} \
        == {**wanted, ".gitignore": b"*\n"}
    assert [path.name for path in tmp_path.iterdir()] == ["build"]


def test_a_second_stage_writes_nothing(tmp_path):
    modelfiles.stage(tmp_path)
    before = {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*")}
    modelfiles.stage(tmp_path)
    assert {path: path.stat().st_mtime_ns for path in tmp_path.rglob("*")} == before


def test_the_editors_project_points_at_what_a_start_stages():
    import os
    import tomllib

    project = tomllib.loads(modelfiles.EDITOR_PROJECT)
    path, = (entry["path"] for entry in project["dependencies"].values())
    assert os.path.normpath(os.path.join(modelfiles.PROJECT_DIR, path)) == f"{modelfiles.STAGED}/m2"
    assert set(project["dependencies"]) == {modelfiles.M2_PROJECT} and "target" not in project


def test_simplons_own_model_has_the_editors_project_a_migration_writes():
    root = Path(__file__).resolve().parents[3]
    assert (root / modelfiles.PROJECT_DIR / "firn.toml").read_text(encoding="utf-8") == modelfiles.EDITOR_PROJECT


# --- short names (si#1363) -----------------------------------------------------------------------------------------

def test_a_model_imports_the_kernels_packages_it_names_and_no_other():
    # arrange: one package is named only in a comment and one only in a text
    model = ('// what simplon.layout.blueprint is for\npackage product.demo\n\ndemo typeOf simplon.manifest.Product {\n'
             '  ci build typeOf simplon.pipeline.Group {\n    help = "see simplon.catalogue.build_image"\n  }\n}\n')

    # act
    out = deliverymodel.with_imports(model)

    # assert: nothing else changes, and a second call finds nothing to add
    added = "\nimport simplon.manifest.*\nimport simplon.pipeline.*"
    assert out == model.replace("package product.demo", f"package product.demo{added}")
    assert deliverymodel.with_imports(out) == out


def test_no_further_name_stands_in_two_packages_a_model_imports():
    """A short name two imported packages hold is an error in firn. `fmt` writes the two below in full, so no model has
    them short; one more would turn a product red with a kernel bump that has written it short until then."""
    declared: dict[str, set[str]] = {}
    for path, content in modelfiles.kernel_files().files.items():
        package = Path(path).parent.name
        if path.endswith(".firn") and package in deliverymodel.IMPORTABLE:
            for name in re.findall(r"^(?:enum )?([A-Za-z_][\w-]*)[^\n=]*\{", content.decode(), re.MULTILINE):
                declared.setdefault(name, set()).add(package)

    assert len(declared) > 100 and {"Product", "TaskCommand", "Image", "build_image"} <= set(declared)
    assert {name for name, packages in declared.items() if len(packages) > 1} == {"Deploy", "Site"}
