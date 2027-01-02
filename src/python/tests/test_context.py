"""Unit tests for the ProductContext bootstrap convention (netctl#592 Train B): a product hands its ROOT
+ manifest to the kernel through this seam, DELIVERY_* env vars override the derived defaults, and the
kernel reads it back without ever naming a product. AAA throughout; goal-stating names, incl. negatives.
"""
import pytest

from simplon.manifest import context
from simplon.manifest.context import ProductContext

_SAMPLE_MANIFEST = """product: sample
words: 2
artifacts:
  web: { kind: image, local: "sample:local" }
commands:
  lint: { impl: "sample.cli:lint", help: "Lint the thing." }

ci:
  test:
    tasks:
      lint: { command: "lint", level: system, type: functional }
"""


def test_resolve_uses_the_product_defaults_when_no_env_override(monkeypatch, tmp_path):
    # arrange: neither DELIVERY_* var set
    monkeypatch.delenv(context.ROOT_ENV, raising=False)
    monkeypatch.delenv(context.MANIFEST_ENV, raising=False)
    root = tmp_path / "repo"
    manifest_path = root / "product.yaml"

    # act
    ctx = ProductContext.resolve("sample", root, manifest_path)

    # assert: the product-derived values pass through byte-identical
    assert ctx == ProductContext(name="sample", root=root, manifest_path=manifest_path)


def test_resolve_lets_delivery_env_vars_override_root_and_manifest(monkeypatch, tmp_path):
    # arrange: both DELIVERY_* overrides point elsewhere (a relocated checkout / fixture tree)
    override_root = tmp_path / "relocated"
    override_manifest = tmp_path / "other.yaml"
    monkeypatch.setenv(context.ROOT_ENV, str(override_root))
    monkeypatch.setenv(context.MANIFEST_ENV, str(override_manifest))

    # act
    ctx = ProductContext.resolve("sample", tmp_path / "derived", tmp_path / "derived.yaml")

    # assert: the env overrides win over the product-derived defaults
    assert ctx.root == override_root
    assert ctx.manifest_path == override_manifest


def test_manifest_data_reads_the_raw_product_sections(tmp_path):
    # arrange: a manifest carrying product build-data the CLI engine ignores
    manifest_path = tmp_path / "product.yaml"
    manifest_path.write_text(_SAMPLE_MANIFEST, encoding="utf-8")
    ctx = ProductContext("sample", tmp_path, manifest_path)

    # act
    data = ctx.manifest_data()

    # assert: the raw sections are available for the product's own paths adapter
    assert data["product"] == "sample"
    assert data["artifacts"]["web"]["local"] == "sample:local"


def test_manifest_parses_and_validates_the_command_taxonomy(tmp_path):
    # arrange: the same manifest, now consumed as the validated command manifest
    manifest_path = tmp_path / "product.yaml"
    manifest_path.write_text(_SAMPLE_MANIFEST, encoding="utf-8")
    ctx = ProductContext("sample", tmp_path, manifest_path)

    # act
    mf = ctx.manifest()

    # assert: the CLI engine gets the parsed taxonomy - the product's own command, plus the baseline
    # commands the kernel's catalogue places in every product (`ctx.manifest()` always passes it, which
    # is exactly what makes the loop the platform's rather than each manifest's)
    assert mf.groups["test"] == ("report", "layout", "lint")
    assert mf.spec_for("test", "lint").help == "Lint the thing."
    assert mf.groups["support.git"][0] == "commit"


def test_manifest_names_the_file_when_the_document_does_not_parse(tmp_path):
    # arrange: a manifest that stopped parsing - the file `load` is handed the TEXT of (si#222)
    manifest_path = tmp_path / "swi.yaml"
    manifest_path.write_text("00# the header comment\n\nproduct: swi\nwords: 2\n", encoding="utf-8")
    ctx = ProductContext("swi", tmp_path, manifest_path)

    # act / assert: the file is named, which the text alone cannot say - all every other command is
    # gone at this point, so there is no `--help` left to consult
    with pytest.raises(ValueError) as caught:
        ctx.manifest()
    assert str(manifest_path) in str(caught.value)
    assert "line 3, column 8" in str(caught.value)


_GROUPS_MANIFEST = "product: sample\nwords: 2\ngroups:\n  test:\n    tasks:\n      lint: { command: lint, level: system, type: functional }\n"


def test_the_cut_message_names_the_launchers_real_paths(monkeypatch, tmp_path):
    """si#344: the loader is handed text and writes `<orch-dir>` and `<kernel image>`; the product's load
    is where the launcher's exports are, so the commands a person copies are the ones that run here."""
    # arrange
    (tmp_path / "image.pin").write_text("# pin\nghcr.io/marcozwyssig/simplon:v0.28.0\n", encoding="utf-8")
    monkeypatch.setenv("LAUNCH_ORCH_DIR", str(tmp_path / "deploy" / "orchestrator"))
    monkeypatch.setenv("LAUNCH_IMAGE_PIN", str(tmp_path / "image.pin"))
    path = tmp_path / "sample.yaml"
    path.write_text(_GROUPS_MANIFEST, encoding="utf-8")

    # act
    with pytest.raises(ValueError) as caught:
        ProductContext("sample", tmp_path, path).manifest()

    # assert: every path relative to the product root the two commands are run from
    message = str(caught.value)
    assert "  venv:      deploy/orchestrator/.venv/bin/simplon manifest migrate sample.yaml\n" in message
    assert "-w /src ghcr.io/marcozwyssig/simplon:v0.28.0 simplon manifest migrate sample.yaml" in message
    # and the subject still names the file the reader has open
    assert message.startswith(f"{path} declares `groups:`")
    # and the cause is not printed twice: the loader's own wording is replaced, not chained
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_a_path_with_no_relative_spelling_leaves_the_placeholder_and_the_cut_message(monkeypatch, tmp_path):
    # arrange: `os.path.relpath` raises across Windows drives; that must not replace the cut's refusal
    monkeypatch.setenv("LAUNCH_ORCH_DIR", str(tmp_path / "deploy" / "orchestrator"))
    monkeypatch.delenv("LAUNCH_IMAGE_PIN", raising=False)

    def no_relative_path(path, start=None):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(context.os.path, "relpath", no_relative_path)
    path = tmp_path / "sample.yaml"
    path.write_text(_GROUPS_MANIFEST, encoding="utf-8")

    # act
    with pytest.raises(ValueError) as caught:
        ProductContext("sample", tmp_path, path).manifest()

    # assert: still the cut, the placeholder left, and the manifest named as the loader named it
    message = str(caught.value)
    assert "declares `groups:`, which si#344 replaced" in message
    assert f"<orch-dir>/.venv/bin/simplon manifest migrate {path}\n" in message


def test_a_placeholder_with_nothing_to_fill_it_is_left_rather_than_emptied(monkeypatch, tmp_path):
    # arrange: no launcher exports (a kernel driven directly), and a pin that names a missing file
    monkeypatch.delenv("LAUNCH_ORCH_DIR", raising=False)
    monkeypatch.setenv("LAUNCH_IMAGE_PIN", str(tmp_path / "absent.pin"))
    path = tmp_path / "sample.yaml"
    path.write_text(_GROUPS_MANIFEST, encoding="utf-8")

    # act
    with pytest.raises(ValueError) as caught:
        ProductContext("sample", tmp_path, path).manifest()

    # assert
    message = str(caught.value)
    assert "<orch-dir>/.venv/bin/simplon manifest migrate sample.yaml" in message
    assert "-w /src <kernel image> simplon manifest migrate" in message


@pytest.mark.parametrize("pin, version, image", [
    ("ghcr.io/x/pinned:v1\n", "0.100.0", "ghcr.io/x/pinned:v1"),
    ("", "0.100.0", "ghcr.io/marcozwyssig/simplon:v0.100.0"),       # the product pins none: this simplon's own
    ("", "0.100.0+dirty", "<kernel image>"),                         # and none was published for a checkout
])
def test_without_a_launcher_the_paths_are_read_from_the_products_files(monkeypatch, tmp_path, pin, version, image):
    """`simplon manifest migrate` and `simplon init --launchers-only` run without one, and print the same way out."""
    # arrange
    monkeypatch.delenv("LAUNCH_ORCH_DIR", raising=False)
    monkeypatch.delenv("LAUNCH_IMAGE_PIN", raising=False)
    monkeypatch.setattr(context.simplon, "__version__", version)
    (tmp_path / "other.sh").write_text("echo LAUNCH_ORCH_DIR\n", encoding="utf-8")
    (tmp_path / "sample.sh").write_text('ROOT=x\nLAUNCH_ORCH_DIR="$ROOT/deploy/orchestrator"\n', encoding="utf-8")
    if pin:
        (tmp_path / "deploy/image").mkdir(parents=True)
        (tmp_path / "deploy/image/image.pin").write_text(pin, encoding="utf-8")
    # act
    said = ProductContext("sample", tmp_path, tmp_path / "sample.yaml").with_the_launchers_paths(context._treeform.MIGRATE_MODEL)
    # assert
    assert "  venv:      deploy/orchestrator/.venv/bin/simplon manifest migrate\n" in said
    assert said.endswith(f"{image} simplon manifest migrate")


def test_manifest_data_fails_loudly_on_a_missing_file(tmp_path):
    # arrange: a manifest path that does not exist
    ctx = ProductContext("sample", tmp_path, tmp_path / "absent.yaml")

    # act / assert: a clear RuntimeError, never a bare traceback deep in a command
    with pytest.raises(RuntimeError, match="cannot read manifest"):
        ctx.manifest_data()


def test_current_raises_until_a_context_is_registered(monkeypatch):
    # arrange: no context registered in this process
    monkeypatch.setattr(context, "_current", None)

    # act / assert: current() refuses loudly rather than returning a silent None
    with pytest.raises(RuntimeError, match="no ProductContext registered"):
        context.current()


def test_set_current_registers_and_returns_the_context(monkeypatch, tmp_path):
    # arrange
    monkeypatch.setattr(context, "_current", None)
    ctx = ProductContext("sample", tmp_path, tmp_path / "product.yaml")

    # act
    returned = context.set_current(ctx)

    # assert: the same context is registered and handed back for the adapter's one-liner
    assert returned is ctx
    assert context.current() is ctx


_IMPORT_TIME_LOAD = """
import sys
from pathlib import Path
from simplon.manifest import context
ctx = context.set_current(context.ProductContext("sample", Path(sys.argv[1]).parent, Path(sys.argv[1])))
{body}
"""


def _run_a_product_import(tmp_path, body: str):
    """A product's composition root in miniature: register the context the way `paths.py` does, then do
    at module level what the scaffolded `cli.py` does (`_MANIFEST = paths.CONTEXT.manifest()`) - in a
    process of its own, because what is under test is what Python prints when nothing catches it."""
    import subprocess
    import sys

    return subprocess.run([sys.executable, "-c", _IMPORT_TIME_LOAD.format(body=body),
                           str(tmp_path / "sample.yaml")], capture_output=True, text=True, check=False)


def test_a_manifest_refused_at_import_prints_the_diagnosis_without_a_traceback(tmp_path):
    """si#405: the refusal is raised while the product's `cli.py` imports, so no `main` is there to catch
    it; the traceback above it says nothing the diagnosis does not, and buries the line to act on."""
    # arrange
    (tmp_path / "sample.yaml").write_text(_GROUPS_MANIFEST, encoding="utf-8")

    # act
    done = _run_a_product_import(tmp_path, "_MANIFEST = ctx.manifest()")

    # assert: the diagnosis alone, and still a failure - a refused manifest is not "nothing to do"
    assert done.returncode == 1
    assert "Traceback" not in done.stderr
    assert done.stderr.startswith(f"{tmp_path / 'sample.yaml'} declares `groups:`, which si#344 replaced")


def test_every_manifest_diagnosis_at_import_drops_the_traceback_not_only_the_cut(tmp_path):
    # arrange: a manifest that does not parse - a diagnosis that is not the si#344 cut
    (tmp_path / "sample.yaml").write_text("00# the header comment\n\nproduct: sample\nwords: 2\n", encoding="utf-8")

    # act
    done = _run_a_product_import(tmp_path, "_MANIFEST = ctx.manifest()")

    # assert
    assert done.returncode == 1
    assert "Traceback" not in done.stderr
    assert "line 3, column 8" in done.stderr


def test_an_exception_that_is_not_a_manifest_refusal_keeps_its_traceback(tmp_path):
    # arrange: the hook a registered context installs must not swallow a real defect's traceback
    (tmp_path / "sample.yaml").write_text(_SAMPLE_MANIFEST, encoding="utf-8")

    # act
    done = _run_a_product_import(tmp_path, "ctx.manifest()\nraise ValueError('a defect, not a diagnosis')")

    # assert
    assert done.returncode == 1
    assert "Traceback" in done.stderr
    assert "ValueError: a defect, not a diagnosis" in done.stderr


def test_a_duplicate_key_read_raw_at_import_prints_the_diagnosis_without_a_traceback(tmp_path):
    # arrange: si#927 - biz-cockpit's `environments.py` reads `manifest_data()` at module level, before its
    # `cli.py` loads the manifest, so a key written twice reached the hook as a RuntimeError and got a traceback
    (tmp_path / "sample.yaml").write_text(
        "product: sample\nwords: 2\nservers:\n  web:\n    env: {}\n    env: {}\n", encoding="utf-8")

    # act
    done = _run_a_product_import(tmp_path, "_DATA = ctx.manifest_data()")

    # assert: the diagnosis alone, naming the key and both lines, and still a failure
    assert done.returncode == 1
    assert "Traceback" not in done.stderr, done.stderr
    assert done.stderr.startswith(f"simplon: cannot read manifest {tmp_path / 'sample.yaml'}"), done.stderr
    assert "found `env:` a second time (first on line 5)" in done.stderr, done.stderr
    assert "line 6, column 5" in done.stderr, done.stderr


def test_a_manifest_unreadable_raw_is_still_a_runtime_error_to_a_caller(tmp_path):
    # arrange: every caller that catches `manifest_data()`'s RuntimeError keeps catching it, and none that
    # catches a body's ValueError starts to (labinstance reads a ValueError as "invalid", this as "unknown")
    path = tmp_path / "sample.yaml"
    path.write_text("product: sample\nwords: 2\nproduct: sample\n", encoding="utf-8")

    # act
    with pytest.raises(RuntimeError) as caught:
        ProductContext("sample", tmp_path, path).manifest_data()

    # assert
    assert not isinstance(caught.value, ValueError)


def test_a_manifest_refusal_is_still_a_value_error_to_a_caller(tmp_path):
    # arrange: every caller and test that catches the load's ValueError keeps catching it
    path = tmp_path / "sample.yaml"
    path.write_text(_GROUPS_MANIFEST, encoding="utf-8")

    # act
    with pytest.raises(context.ManifestRefused) as caught:
        ProductContext("sample", tmp_path, path).manifest()

    # assert
    assert isinstance(caught.value, ValueError)


_ASSEMBLE_AT_IMPORT = (
    "import typer\n"
    "from simplon import cli as simplon_cli\n"
    "simplon_cli.assemble(typer.Typer(), ctx.manifest(), product='sample')")


@pytest.mark.parametrize("pin, said", [
    ("{ bootstrap: true }", "pins bootstrap: True, a bool"),           # si#578's type check
    ('{ bootstrapp: "true" }', "name parameter(s) the impl does not take: bootstrapp"),
])
def test_a_manifest_refused_while_the_cli_is_assembled_prints_the_diagnosis_without_a_traceback(
        tmp_path, pin, said):
    # arrange: si#585 - cleon-firn on 0.39.0 got si#578's refusal as 18 lines of traceback, because
    # assembly runs at import in every scaffolded cli.py and its refusals bypassed the load's hook
    (tmp_path / "sample.yaml").write_text(
        "words: 2\nci:\n  build:\n    tasks:\n"
        f"      binary: {{ command: \"build:model-binary\", with: {pin}, help: \"b\" }}\n", encoding="utf-8")

    # act
    done = _run_a_product_import(tmp_path, _ASSEMBLE_AT_IMPORT)

    # assert: the diagnosis alone, and still a failure
    assert done.returncode == 1
    assert "Traceback" not in done.stderr, done.stderr
    assert said in done.stderr, done.stderr


def test_a_name_the_generated_model_lacks_prints_the_bootstrap_order_without_a_traceback(tmp_path):
    # arrange: si#919 - code reading a name firn generates (`artifactschema.VERIFIED_AGAINST_EVIDENCE`) was
    # written before `build model` ran, so every `./simplon.sh` command, `build model` too, died at import in
    # an AttributeError traceback. A generated module without a name the load reads is that state.
    (tmp_path / "sample.yaml").write_text(_SAMPLE_MANIFEST, encoding="utf-8")

    # act
    done = _run_a_product_import(
        tmp_path, "from simplon.model import artifactschema\ndel artifactschema.validate\n_MANIFEST = ctx.manifest()")

    # assert: one line naming the missing name, its module and the way out, and still a failure
    assert done.returncode == 1
    assert "Traceback" not in done.stderr, done.stderr
    assert done.stderr.count("\n") == 1, done.stderr
    assert "`validate`" in done.stderr and "simplon.model.artifactschema" in done.stderr, done.stderr
    assert "`./simplon.sh build model`" in done.stderr, done.stderr


def test_a_name_imported_from_a_generated_module_that_lacks_it_is_the_same_diagnosis(monkeypatch, tmp_path):
    # arrange: `from simplon.model.artifactschema import X` during the load is the ImportError spelling
    path = tmp_path / "sample.yaml"
    path.write_text(_SAMPLE_MANIFEST, encoding="utf-8")

    def a_load_that_imports_a_name_not_generated_yet():
        from simplon.model.artifactschema import NOT_GENERATED_YET  # type: ignore[attr-defined]
        return NOT_GENERATED_YET

    from simplon.manifest import catalogue
    monkeypatch.setattr(catalogue, "load", a_load_that_imports_a_name_not_generated_yet)

    # act
    with pytest.raises(context.ManifestRefused) as caught:
        ProductContext("sample", tmp_path, path).manifest()

    # assert
    assert "`NOT_GENERATED_YET`" in str(caught.value) and "simplon.model.artifactschema" in str(caught.value)


def test_a_name_a_hand_written_model_module_lacks_is_a_defect_and_keeps_its_exception(monkeypatch, tmp_path):
    # arrange: `simplon.model.carrierspec` is written by hand, not by firn - `build model` cannot add its names,
    # so pointing at it would be a fake way out
    path = tmp_path / "sample.yaml"
    path.write_text(_SAMPLE_MANIFEST, encoding="utf-8")

    def a_load_with_a_defect():
        from simplon.model import carrierspec
        return carrierspec.NOT_THERE  # type: ignore[attr-defined]

    from simplon.manifest import catalogue
    monkeypatch.setattr(catalogue, "load", a_load_with_a_defect)

    # act / assert: the AttributeError itself, so the excepthook leaves its traceback
    with pytest.raises(AttributeError):
        ProductContext("sample", tmp_path, path).manifest()


def test_a_model_module_whose_source_is_not_text_is_not_called_generated_and_keeps_its_exception(monkeypatch, tmp_path):
    # arrange: the `# GENERATED` probe reads the module's file; a file that is not UTF-8 text (a sourceless
    # `.pyc`) must not replace the load's own exception with a decode error raised inside the handler
    path = tmp_path / "sample.yaml"
    path.write_text(_SAMPLE_MANIFEST, encoding="utf-8")
    binary = tmp_path / "artifactschema.pyc"
    binary.write_bytes(b"\xff\xfe\x00\x81\x82\n")
    from simplon.model import artifactschema
    monkeypatch.setattr(artifactschema, "__file__", str(binary))

    def a_load_that_reads_a_name_not_there():
        return artifactschema.NOT_THERE  # type: ignore[attr-defined]

    from simplon.manifest import catalogue
    monkeypatch.setattr(catalogue, "load", a_load_that_reads_a_name_not_there)

    # act / assert: the AttributeError itself, not a UnicodeDecodeError
    with pytest.raises(AttributeError):
        ProductContext("sample", tmp_path, path).manifest()
