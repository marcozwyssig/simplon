"""si#1219: `support model migrate` against the real firn image - the manifest comes back the same, or nothing is
written.

Each manifest is a product of its own in `tmp_path`, so stage, mount and start directory are a product's. AAA
throughout.
"""
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import ownmanifest
from conftest import ROOT, docker_is_usable
from firnrun import firn_result, said
from simplon.cli import bootstrap
from simplon.manifest import catalogue, context, deliverymodel, environments, load, modelfiles, modelschema, yamlkeys
from simplon.model import artifactschema
from simplon.tasks import modelmigrate
from realmanifests import say_levels
from test_deliverymodel import SHAPES as UNTOLD

#: Every shape, and its tests say their level and type (si#450), one of them as lists: a manifest that does not is refused.
SHAPES = UNTOLD
for _was, _keys in (("      unit: { ", "level: unit, type: functional, "),
                    ("      pack: { command: check, ", "level: [integration, system], type: [functional, portability], "),
                    ('    - { name: "ci/deep", ', "level: system, type: functional, ")):
    assert SHAPES.count(_was) == 1, _was
    SHAPES = SHAPES.replace(_was, _was + _keys)

needs_docker = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run firn in")


#: Two small products: one whose artifact is a website, and one called `Product`, which hides the class of that name, so
#: that it is written in full and needs one import less.
_COMMAND = """ci:
  build:
    tasks:
      pack: { command: pack }
commands:
  pack: { impl: "simplon.cli.placeholder:build", help: "Pack" }
"""
SMALL = {
    "web": f"product: web\nwords: 2\nartifacts:\n  page: {{ kind: site, path: build/site }}\n{_COMMAND}",
    "Product": "product: Product\nwords: 2\n" + _COMMAND,
}


def _product(monkeypatch, root: Path, name: str, text: str) -> Path:
    monkeypatch.setattr(context, "_current", None)
    manifest = root / f"{name}.yaml"
    manifest.write_text(text, encoding="utf-8")
    context.set_current(context.ProductContext(name=name, root=root, manifest_path=manifest))
    return manifest


def _migrate() -> int:
    return modelmigrate.migrate(SimpleNamespace(command_path="support model migrate"))


def _project(root: Path, model: str) -> Path:
    """A firn project of the kernel's files and `model`, as a start puts it together."""
    for path, content in {**modelfiles.kernel_files().files, f"{modelfiles.PROJECT_DIR}/demo.firn": model.encode()}.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(content)
    return root


def _generated(root: Path, model: str) -> str:
    result = firn_result(_project(root, model), "gen")
    assert result.rc == 0, said(result)
    return (root / modelfiles.OUTPUT).read_text(encoding="utf-8")


@needs_docker
@pytest.mark.parametrize("name", ["simplon", "shapes", *SMALL])
def test_a_manifest_becomes_a_model_that_gives_it_back(tmp_path, monkeypatch, name):
    # arrange
    text = {"shapes": SHAPES, **SMALL}.get(name) or say_levels(ownmanifest.FROZEN)
    source = _product(monkeypatch, tmp_path, name, text)

    # act
    rc = _migrate()

    # assert: the YAML is gone, and what a start would do with the model gives the same manifest
    model = tmp_path / "src" / "firn" / "delivery" / f"{name}.firn"
    assert rc == 0 and not source.exists()
    assert model.with_name("firn.toml").read_text(encoding="utf-8") == modelfiles.EDITOR_PROJECT
    opened = firn_result(tmp_path, "validate", cwd=modelfiles.PROJECT_DIR)       # as the editor opens it, at once
    assert opened.rc == 0, said(opened)
    # short names (si#1363), and no import that firn warns about at every start
    written = model.read_text(encoding="utf-8")
    if name == "Product":
        assert re.findall(r" typeOf (simplon\.\S+)", written) == ["simplon.manifest.Product"]
    else:
        assert f"{name} typeOf Product {{" in written and " typeOf simplon." not in written
    assert "warning" not in said(opened)
    assert model_comment_count(model) == len(deliverymodel.yaml_comments(text))
    again = _generated(tmp_path / "start", model.read_text(encoding="utf-8"))
    old, new = (deliverymodel.written_out(yaml.load(t, Loader=yamlkeys.UniqueKeyLoader)) for t in (text, again))
    assert deliverymodel.difference(old, new, deliverymodel.export(text, old, catalogue.load()).ordered) == ""
    assert load.load(again, catalogue=catalogue.load()) == load.load(text, catalogue=catalogue.load())
    # a model in full names, as every kernel before wrote it, gives the same bytes
    full = deliverymodel.export(text, old, catalogue.load()).text
    assert "import " not in full.split("{")[0] and _generated(tmp_path / "full", full) == again
    # the same model gives the same bytes, in a project built anew
    assert _generated(tmp_path / "second", model.read_text(encoding="utf-8")) == again
    # and it is in firn's canonical form
    checked = firn_result(tmp_path / "second", "fmt", "--check")
    assert checked.rc == 0, said(checked)


@needs_docker
def test_a_firn_without_short_names_still_migrates(tmp_path, monkeypatch):
    """`fmt` before firn v0.30.0 takes every import away and writes the names in full; the model is as good."""
    # arrange
    _product(monkeypatch, tmp_path, "shapes", SHAPES)

    # act
    rc = modelmigrate.migrate(SimpleNamespace(command_path="support model migrate"),
                              image="ghcr.io/marcozwyssig/firn:v0.29.0")

    # assert
    written = (tmp_path / modelfiles.PROJECT_DIR / "shapes.firn").read_text(encoding="utf-8")
    assert rc == 0 and "shapes typeOf simplon.manifest.Product {" in written and "\nimport " not in written


def model_comment_count(model: Path) -> int:
    return len(deliverymodel.model_comments(model.read_text(encoding="utf-8")))


@needs_docker
@pytest.mark.parametrize("old, new, reason", [
    ('path = "build/dist"', 'path = "build/other"', "first at artifacts.dist.path: 'build/dist' in the YAML"),
    ("// above an element", "", "comments and the model"),
    ("number = 42", "number = 42\n    flag = true", "E025"),
])
def test_a_model_that_says_something_else_is_named_and_nothing_is_written(tmp_path, monkeypatch, capfd, old, new,
                                                                          reason):
    # arrange: an exporter that gets one thing wrong
    source = _product(monkeypatch, tmp_path, "shapes", SHAPES)
    export = deliverymodel.export

    def wrong(*args):
        right = export(*args)
        assert right.text.count(old) == 1
        return right._replace(text=right.text.replace(old, new))

    monkeypatch.setattr(deliverymodel, "export", wrong)

    # act
    rc = _migrate()

    # assert
    out = "".join(capfd.readouterr())
    assert rc == 1 and reason in out and "nothing written" in out
    assert source.read_text(encoding="utf-8") == SHAPES and not (tmp_path / "src").exists()


@needs_docker
def test_two_elements_in_another_order_are_a_difference(tmp_path, monkeypatch, capfd):
    # arrange
    source = _product(monkeypatch, tmp_path, "shapes", SHAPES)
    export = deliverymodel.export

    def swapped(*args):
        right = export(*args)
        unit = re.search(r"    runs unit \{\n(?:      .*\n)*    \}\n", right.text).group()
        last = '      suite = "tests/deep"\n    }\n'
        return right._replace(text=right.text.replace(unit, "").replace(last, last + unit))

    monkeypatch.setattr(deliverymodel, "export", swapped)

    # act
    rc = _migrate()

    # assert
    assert rc == 1 and "first at suites.runs[0]" in "".join(capfd.readouterr()) and source.exists()


def test_a_product_with_a_model_is_not_migrated_again(tmp_path, monkeypatch, capfd):
    # arrange
    source = _product(monkeypatch, tmp_path, "shapes", SHAPES)
    model = tmp_path / "src" / "firn" / "delivery" / "part.firn"
    model.parent.mkdir(parents=True)
    model.write_text("package product.shapes\n")

    # act / assert
    assert _migrate() == 1
    assert "already has a model" in "".join(capfd.readouterr())
    assert source.exists() and model.read_text() == "package product.shapes\n"


def test_a_manifest_the_kernel_refuses_is_not_migrated(tmp_path, monkeypatch, capfd):
    source = _product(monkeypatch, tmp_path, "shapes", SHAPES.replace("command: pack\n", "command: gone\n"))

    assert _migrate() == 1
    assert "gone" in "".join(capfd.readouterr()) and source.exists() and not (tmp_path / "src").exists()


# --- a value has one shape ------------------------------------------------------------------------------------

DEMO = "package product.demo\n\ndemo typeOf simplon.manifest.Product {{\n  data theme {{\n{body}\n  }}\n}}\n"


@needs_docker
@pytest.mark.parametrize("body, name", [
    ('entry size { text = "a" number = 1 }', "theme.size"),
    ('entry size { text = "" flag = false }', "theme.size"),
    ('entry size { entry a { number = 1 } texts = "a" }', "theme.size"),
    ('entry size { }', "theme.size"),
    ('item { text = "a" number = 1 }', "theme"),
    ('entry deep { item { entry size { flag = false empty = simplon.pipeline.Empty.map } } }', "size"),
    ('text = "a" number = 1', "theme"),
])
def test_a_value_with_two_shapes_or_none_is_refused_by_name(tmp_path, body, name):
    # act
    result = firn_result(_project(tmp_path, DEMO.format(body=body)), "gen")

    # assert: E025, with the resource and its line, and no manifest
    out = result.out + result.err
    assert result.rc == 1 and "E025" in out and name in out and "--> src/firn/delivery/demo.firn:" in out, said(result)
    assert not (tmp_path / modelfiles.OUTPUT).exists()


@needs_docker
@pytest.mark.parametrize("shape", ['text = ""', "flag = false", "number = 0", "empty = simplon.pipeline.Empty.null"])
def test_a_value_that_counts_as_nothing_is_one_shape(tmp_path, shape):
    # arrange: the near miss of the check above - firn reads each of these as false in a condition
    text = _generated(tmp_path, DEMO.format(body=f"entry size {{ {shape} }}"))

    assert "size" in yaml.safe_load(text)["theme"]


# --- an artifact is of its kind (si#647) ----------------------------------------------------------------------

#: A value of each shape the schema gives a key, as a manifest writes it.
OF_SHAPE = {"text": "x", "texts": ["a", "b"], "table": {"a": "b", "c.d": 1}, "flag": True, "untyped": ["thing", 1]}


@needs_docker
def test_every_key_of_every_kind_goes_through_the_model(tmp_path):
    # arrange: one artifact per kind with all of its keys, so a kind or a key the template forgets is a difference here
    artifacts = {kind: {"kind": kind, **{key: OF_SHAPE[shape] for key, shape in schema.SHAPES.items() if key != "kind"}}
                 for kind in artifactschema.REFINES for schema in (artifactschema.validate(kind, {"kind": kind}),)}
    text = yaml.safe_dump({"product": "demo", "words": 2, "artifacts": artifacts}, sort_keys=False)

    # act
    exported = deliverymodel.export(text, yaml.safe_load(text), catalogue.load())
    again = yaml.safe_load(_generated(tmp_path, exported.text))

    # assert: and none of it needed an `entry`, which firn would not have checked
    assert len(artifacts) == len(modelschema.KINDS) and "    entry " not in exported.text
    assert deliverymodel.difference(yaml.safe_load(text), again, exported.ordered) == ""


KINDS_DEMO = """package product.demo

demo typeOf simplon.manifest.Product {
  artifacts app typeOf simplon.vocabulary.Image {
    dockerfile = "Dockerfile"
    platforms = "a", "b"
  }
  artifacts notes typeOf simplon.vocabulary.File {}
  artifacts formula typeOf simplon.vocabulary.HomebrewFormula {}
  commands pack {
    input file { accepts = simplon.vocabulary.File }
    output image { accepts = simplon.vocabulary.Image }
  }
  ci build {
    run pack {
      command = product.demo.demo.pack
      input file { artifact = product.demo.demo.formula }
      output image { artifact = product.demo.demo.app }
    }
    run image {
      command = simplon.catalogue.build_image
      output image { artifact = product.demo.demo.app }
    }
  }
}
"""


@needs_docker
def test_a_port_takes_the_kind_it_accepts_and_every_kind_below_it(tmp_path):
    assert yaml.safe_load(_generated(tmp_path, KINDS_DEMO))["ci"]["build"]["tasks"]["pack"]["consumes"] == {
        "file": "formula"}


@needs_docker
@pytest.mark.parametrize("right, wrong, code, said_", [
    ("dockerfile =", "dockerfil =", "E200", "'dockerfil'"),                                  # a misspelt key
    ('platforms = "a", "b"', 'platforms { text = "a" }', "E204", "StringLiteral"),           # a mapping for a list
    ('dockerfile = "Dockerfile"', 'dockerfile = "a", "b"', "E004", "Image.dockerfile"),      # a list for a text
    ('dockerfile = "Dockerfile"', 'build_args = "a"', "E009", "build_args"),                 # a text for a mapping
    ("notes typeOf simplon.vocabulary.File {}", "notes {}", "E202", "product.demo.demo.notes"),       # no kind
    ("vocabulary.File {}", "vocabulary.Fil {}", "E200", "simplon.vocabulary.Fil"),           # a kind there is none of
    ("accepts = simplon.vocabulary.Image", "accepts = simplon.pipeline.CommandBase", "E003", "ArtifactKind"),
    ("artifact = product.demo.demo.formula", "artifact = product.demo.demo.app", "E025",
     "port 'file' of 'product.demo.demo.build.pack' takes the kind File, and 'app' is of the kind Image"),
    ("build_image\n      output image { artifact = product.demo.demo.app }",
     "build_image\n      output image { artifact = product.demo.demo.notes }", "E025",
     "port 'image' of 'product.demo.demo.build.image' takes the kind Image, and 'notes' is of the kind File"),
])
def test_an_artifact_that_does_not_fit_its_kind_is_refused_with_its_line(tmp_path, right, wrong, code, said_):
    # arrange
    assert KINDS_DEMO.count(right) == 1
    model = KINDS_DEMO.replace(right, wrong)
    at = {number for number, (a, b) in enumerate(zip(KINDS_DEMO.splitlines(), model.splitlines()), start=1) if a != b}
    # firn names the owner's line first where a property has too many values, and the values' own after it
    line, = at

    # act
    result = firn_result(_project(tmp_path, model), "gen")

    # assert
    out = result.out + result.err
    assert result.rc == 1 and f"[{code}]" in out and said_ in out, said(result)
    assert f"--> src/firn/delivery/demo.firn:{line}:" in out, said(result)
    assert not (tmp_path / modelfiles.OUTPUT).exists()


@needs_docker
def test_a_port_is_one_name_and_a_list_for_evidence_or_several(tmp_path):
    # arrange
    two = "product.demo.demo.a, product.demo.demo.b"
    model = (f"package product.demo\n\ndemo typeOf simplon.manifest.Product {{\n  artifacts a typeOf simplon.vocabulary.File {{}}\n"
             f"  artifacts b typeOf simplon.vocabulary.File {{}}\n"
             f"  ci build {{ run go {{ output one {{ artifact = product.demo.demo.a }} output two {{ artifact = {two} }}\n"
             f"    output evidence {{ artifact = product.demo.demo.b }} }} }}\n}}\n")

    # act
    command = yaml.safe_load(_generated(tmp_path, model))["ci"]["build"]["tasks"]["go"]

    # assert
    assert command == {"produces": {"one": "a", "two": ["a", "b"], "evidence": ["b"]}}


@needs_docker
def test_the_template_writes_two_shapes_as_one_key_twice(tmp_path):
    # arrange: a firn without the check above, which is what an older M2 would be
    pipeline = "m2/model/simplon/pipeline/pipeline.firn"
    project = _project(tmp_path, DEMO.format(body='entry size { text = "a" number = 1 }'))
    checked = (project / pipeline).read_text()
    level = "firn.core.validation.InconsistencyType."
    without = checked.replace(f"{level}Error", f"{level}Warning")
    assert without != checked
    (project / pipeline).write_text(without)

    # act
    result = firn_result(project, "gen")

    # assert: the loader's own refusal, by name
    assert result.rc == 0, said(result)
    with pytest.raises(yamlkeys.DuplicateKeyError, match="`size:` a second time"):
        yaml.load((project / modelfiles.OUTPUT).read_text(), Loader=yamlkeys.UniqueKeyLoader)


@needs_docker
def test_the_pages_example_is_a_manifest(tmp_path):
    # arrange
    page = (ROOT / "src" / "site" / "content" / "how" / "manifest.md").read_text(encoding="utf-8")
    model = re.search(r"^```firn\n(package product\.myctl\n.*?)^```$", page, re.MULTILINE | re.DOTALL).group(1)

    # act
    manifest = load.load(_generated(tmp_path, model), catalogue=catalogue.load())

    # assert
    assert manifest.spec_by_name("wheel").command == "pack" and manifest.plan_for("all", group="build") == ("wheel",)


@needs_docker
def test_the_pages_sites_say_the_same_in_both_forms(tmp_path):
    # arrange
    page = (ROOT / "src" / "site" / "content" / "how" / "manifest.md").read_text(encoding="utf-8")
    text = re.search(r"^```yaml\n(product: shop\n.*?)^```$", page, re.MULTILINE | re.DOTALL).group(1)
    model = re.search(r"^```firn\n(package product\.shop\n.*?)^```$", page, re.MULTILINE | re.DOTALL).group(1)

    # act
    generated = _generated(tmp_path, model)

    # assert
    assert yaml.safe_load(generated) == yaml.safe_load(text)
    known = environments.parse_data(yaml.safe_load(text)).environments
    assert list(known) == ["dev", "prod-a", "prod-b"] and known["prod-b"].deploys == "v1.3.0"
    assert load.load(generated, catalogue=catalogue.load()) == load.load(text, catalogue=catalogue.load())


@needs_docker
@pytest.mark.parametrize("product, said", [("toolshop", {"compile": ("toolchain", "java")}),
                                           ("nativeshop", {"tool": ("tool", "cmake"), "app": ("tool", "dotnet")})])
def test_the_pages_toolchains_say_the_same_in_both_forms(tmp_path, product, said):
    # arrange
    page = (ROOT / "src" / "site" / "content" / "how" / "manifest.md").read_text(encoding="utf-8")
    text = re.search(rf"^```yaml\n(product: {product}\n.*?)^```$", page, re.MULTILINE | re.DOTALL).group(1)
    model = re.search(rf"^```firn\n(package product\.{product}\n.*?)^```$", page, re.MULTILINE | re.DOTALL).group(1)

    # act
    generated = load.load(_generated(tmp_path, model), catalogue=catalogue.load())

    # assert
    assert generated == load.load(text, catalogue=catalogue.load())
    for task, (key, value) in said.items():
        assert generated.spec_by_name(task).with_[key] == value


# --- the scaffold's words -------------------------------------------------------------------------------------

def test_a_paragraph_of_the_scaffold_is_listed_until_somebody_changes_it():
    # arrange
    scaffold = bootstrap.manifest_yaml("demo")
    model = deliverymodel.export(scaffold, yaml.safe_load(scaffold), catalogue.load()).text

    # act
    listed = modelmigrate.scaffold_paragraphs(model, "demo")
    first = listed[0]
    lines = model.splitlines()
    lines[first.first - 1] += " and our own word"
    changed = modelmigrate.scaffold_paragraphs("\n".join(lines), "demo")

    # assert
    assert len(listed) > 5 and "demo delivery manifest" in first.text
    assert all(line.lstrip().startswith("//") for line in lines[first.first - 1:first.last])
    assert first.text not in {paragraph.text for paragraph in changed} and len(changed) == len(listed) - 1


@needs_docker
def test_a_fresh_scaffold_migrates_and_lists_its_words(tmp_path, monkeypatch, capfd):
    # arrange
    _product(monkeypatch, tmp_path, "demo", bootstrap.manifest_yaml("demo"))

    # act
    rc = _migrate()

    # assert
    out = "".join(capfd.readouterr())
    assert rc == 0 and "still the text of `simplon init`" in out
    assert re.search(r"src/firn/delivery/demo\.firn:\d+-\d+  demo delivery manifest", out)
