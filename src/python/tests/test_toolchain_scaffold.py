"""si#95: writing a language's ready-made configuration into a product's manifest.

WHY SCAFFOLDED AND NOT RESOLVED AT RUN TIME. A profile read at run time would let a kernel release change
how a product builds - the same class as an unpinned image, one level up. Written into the manifest, the
product owns what it runs from then on, and the kernel's table is a starting point rather than a
dependency.

AAA; the name states the behaviour under test.
"""
from difflib import SequenceMatcher

import pytest
import yaml

from simplon.cli import bootstrap
from simplon.manifest import catalogue, context
from simplon.manifest import load as manifest_mod
from simplon.tasks import toolchain


@pytest.fixture
def manifest(tmp_path, monkeypatch):
    """A product manifest with an empty build group, and the seam pointed at it."""
    path = tmp_path / "product.yaml"
    path.write_text("product: demo\nwords: 2\nci:\n  build:\n    tasks: {}\n", encoding="utf-8")
    monkeypatch.setattr(toolchain, "_manifest_path", lambda: path)
    return path


def test_scaffolding_writes_the_expanded_form_into_the_manifest(manifest):
    # arrange / act
    rc = toolchain.scaffold("cpp", version="19")

    # assert: the product reads its own build in its own file, which is what makes reviewing it possible
    data = yaml.safe_load(manifest.read_text())
    compile_cmd = data["ci"]["build"]["tasks"]["compile"]
    assert rc == 0
    assert compile_cmd["command"] == "toolchain:run"
    assert compile_cmd["with"]["image"] == "silkeh/clang:19"
    assert compile_cmd["with"]["argv"][0] == "cmake"


def test_scaffolding_twice_changes_nothing_the_second_time(manifest):
    # arrange
    toolchain.scaffold("cpp", version="19")
    once = manifest.read_text()

    # act
    toolchain.scaffold("cpp", version="19")

    # assert: idempotent, so a product can re-run it after a kernel bump without fear
    assert manifest.read_text() == once


def test_a_hand_edited_command_is_never_clobbered(manifest, capsys):
    # arrange: a scaffolder that silently overwrites an edited build is worse than no scaffolder
    data = yaml.safe_load(manifest.read_text())
    data["ci"]["build"]["tasks"]["compile"] = {
        "command": "toolchain:run", "with": {"image": "gcc:14", "argv": ["make"]}}
    manifest.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    # act
    toolchain.scaffold("cpp", version="19")

    # assert: the edit survives, the reader is TOLD which command was left alone, and the rest still lands
    after = yaml.safe_load(manifest.read_text())
    commands = after["ci"]["build"]["tasks"]
    assert commands["compile"]["with"]["image"] == "gcc:14"
    assert "unit" in commands
    assert "compile" in capsys.readouterr().out


def test_an_unknown_language_is_refused_before_anything_is_written(manifest, monkeypatch):
    # arrange
    monkeypatch.setattr(toolchain.log, "die",
                        lambda m, *a, **k: (_ for _ in ()).throw(RuntimeError(m)))
    before = manifest.read_text()

    # act / assert
    with pytest.raises(RuntimeError):
        toolchain.scaffold("cobol", "1")
    assert manifest.read_text() == before


def test_the_version_is_a_parameter_a_command_can_actually_carry(manifest):
    # arrange: `simplon.manifest.signatures.bindable` DROPS a VAR_KEYWORD parameter, so a `**params` body was
    # handed nothing at all - the loader accepted `with: { version: ... }` and discarded it, and every
    # language then raised `KeyError: 'version'` on the profile's first line (si#105)
    from simplon.manifest import signatures

    # act
    names = [p.name for p in signatures.bindable(toolchain.scaffold)]

    # assert: what the CLI can carry is exactly what the body declares
    assert names == ["language", "version"]


@pytest.fixture
def scaffolded(tmp_path, monkeypatch):
    """The manifest `simplon init` really writes - comments, flow style and all - with the seam on it.

    The starter manifest rather than a hand-made fixture, because si#110 was measured on that exact file:
    42 comment lines at column 0, 66 counting the indented ones, and none of them left afterwards.
    """
    path = tmp_path / "cppdemo.yaml"
    path.write_text(bootstrap.manifest_yaml("cppdemo"), encoding="utf-8")
    monkeypatch.setattr(toolchain, "_manifest_path", lambda: path)
    return path


def _comments(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.lstrip().startswith("#")]


def test_every_comment_in_the_manifest_survives_the_scaffolding(scaffolded):
    # arrange: the argument FOR scaffolding is that the product then reads its own build in its own
    # file, and a manifest emptied of its explanations is not a file anybody reads (si#110)
    before = _comments(scaffolded.read_text(encoding="utf-8"))
    assert len(before) > 40, "the fixture has to carry comments, or this test proves nothing"

    # act
    toolchain.scaffold("cpp", version="19")

    # assert
    assert _comments(scaffolded.read_text(encoding="utf-8")) == before


def test_the_scaffolder_only_inserts_and_never_rewrites_a_line(scaffolded):
    # arrange: a round trip through safe_dump also expands every `{ command: x }` flow mapping, so the diff
    # of a scaffolded manifest is the whole file and a review of it says nothing
    before = scaffolded.read_text(encoding="utf-8").splitlines()

    # act
    toolchain.scaffold("cpp", version="19")

    # assert: every opcode is an insertion; nothing that was there was replaced, moved or deleted
    after = scaffolded.read_text(encoding="utf-8").splitlines()
    tags = {op[0] for op in SequenceMatcher(a=before, b=after, autojunk=False).get_opcodes()}
    assert tags <= {"equal", "insert"}


def test_the_spliced_block_still_loads_and_assembles(scaffolded):
    # arrange / act
    toolchain.scaffold("cpp", version="19")

    # assert: through the loader a real product goes through, catalogue and all
    mf = manifest_mod.load(scaffolded.read_text(encoding="utf-8"), catalogue=catalogue.load())
    assert {"configure", "compile", "unit", "analyse"} <= set(mf.groups["build"])
    assert mf.tasks["build"]["compile"].impl == "simplon.tasks.toolchain_run:ToolchainRun"   # si#400 4c


@pytest.mark.parametrize("language, version", [("cpp", "19"), ("java", "25"), ("dotnet", "9.0"), ("python", "3.12")])
def test_the_tests_of_a_scaffolded_language_say_their_level_and_type(scaffolded, monkeypatch, language, version):
    # `python` asks the launcher where the block is
    monkeypatch.setattr(context, "_current", context.ProductContext("cppdemo", scaffolded.parent, scaffolded))
    toolchain.scaffold(language, version=version)
    unit = manifest_mod.load(scaffolded.read_text(encoding="utf-8"), catalogue=catalogue.load()).tasks["build"]["unit"]
    assert (unit.level, unit.type) == (("unit",), ("functional",))


def test_the_lines_for_a_firn_model_say_the_level_of_the_tests_too(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, tmp_path / "src/firn/delivery/demo.firn"))
    with pytest.raises(SystemExit):
        toolchain._refuse_a_model("cpp", tmp_path / "demo.firn", "", {"build": {
            "unit": {"command": "toolchain:run", "level": "unit", "type": "functional", "with": {"image": "x:1", "argv": ["ctest"]}}}})
    printed = capsys.readouterr().out
    assert 'level = "unit"' in printed and 'type = "functional"' in printed


def test_a_shape_the_splice_cannot_place_is_refused_with_the_block_to_paste(tmp_path, monkeypatch,
                                                                            capsys):
    # arrange: `ci:` in flow style - legal YAML, and no line for the splice to insert after
    path = tmp_path / "product.yaml"
    path.write_text("product: demo\nwords: 2\nci: { build: { tasks: {} } }\n", encoding="utf-8")
    monkeypatch.setattr(toolchain, "_manifest_path", lambda: path)
    monkeypatch.setattr(toolchain.log, "die",
                        lambda m, *a, **k: (_ for _ in ()).throw(RuntimeError(m)))
    before = path.read_text(encoding="utf-8")

    # act / assert: a diagnosis, not a corrupted file
    with pytest.raises(RuntimeError):
        toolchain.scaffold("cpp", version="19")
    assert path.read_text(encoding="utf-8") == before
    assert "toolchain:run" in capsys.readouterr().out


def test_the_literal_block_representer_moves_nothing_that_was_already_scaffolded():
    """si#240 taught the dumper to write a multi-line value as `|` instead of a folded single-quoted
    scalar, because the OpenAPI export program is unreadable in the other form - and a manifest a product
    cannot read is a scaffolder that has missed its own point.

    The claim that goes with it is that the change cannot move an EARLIER command's block, and the claim
    is checkable rather than plausible: the representer only fires on a string containing a newline, and
    the export program is the first value in the whole table that has one. Put a newline into a second
    profile value and this goes red, which is the right moment to look at the diff.
    """
    # arrange
    from simplon.tasks import profiles

    # act: every scalar any profile ships, including the ones nested in `env:`
    multiline = []
    for language, prof in profiles.PROFILES.items():
        for command, body in prof.commands.items():
            values = [body.get("workdir"), body.get("image"), *(body.get("argv") or [])]
            values += list((body.get("env") or {}).values())
            multiline += [f"{language}:{command}" for value in values
                          if isinstance(value, str) and "\n" in value]

    # assert
    assert multiline == ["python:spec"], (
        f"exactly one profile value is multi-line, and the representer exists for it: {multiline}")


@pytest.fixture
def two_phases(tmp_path, monkeypatch):
    """A manifest with a build AND a test group, which is what a profile with a test command needs."""
    path = tmp_path / "product.yaml"
    path.write_text("product: demo\nwords: 2\n"
                    "ci:\n"
                    "  # where things are made\n"
                    "  build:\n"
                    "    tasks:\n"
                    "      wheel: { command: \"python:wheel\" }\n"
                    "  # where things are checked\n"
                    "  test:\n"
                    "    tasks: {}\n", encoding="utf-8")
    monkeypatch.setattr(toolchain, "_manifest_path", lambda: path)
    return path


def test_firn_check_lands_under_test_and_gen_under_build(two_phases):
    # arrange / act (si#371)
    rc = toolchain.scaffold("firn", version="0.2.0")

    # assert: `./<product>.sh test model` and `./<product>.sh build model`
    data = yaml.safe_load(two_phases.read_text())
    assert rc == 0
    check = data["ci"]["test"]["tasks"]["model"]
    gen = data["ci"]["build"]["tasks"]["model"]
    assert check == {"command": "test:model", "with": {"image": "ghcr.io/marcozwyssig/firn:v0.2.0", "network": "none"}}
    assert gen == {"command": "build:model", "with": {"image": "ghcr.io/marcozwyssig/firn:v0.2.0", "network": "none"}}
    assert data["ci"]["test"]["tasks"]["model-format"]["command"] == "test:model-format"
    assert data["ci"]["build"]["tasks"]["wheel"] == {"command": "python:wheel"}


def test_the_report_names_each_firn_command_with_its_phase(two_phases, capsys):
    # arrange / act: two commands called `model`, so the bare name would say `test model, model`
    toolchain.scaffold("firn", version="0.2.0")

    # assert
    assert ("wrote 6 command(s) - test model, build model, test model-format, test model-output, test manifest-model, "
            "support firn editor"
            in capsys.readouterr().out)


@pytest.mark.parametrize("support,kept", [
    ("", None),
    ("support:\n  tasks:\n    install: { command: \"support:install\" }  # the host\n", None),
    ("support:\n  groups:\n    runner:\n      tasks:\n        arm64: { command: \"runner:arm64\" }\n\n# the site\n"
     "site: { output: x }\n", None),
    ("support:\n    groups:\n        firn:\n            tasks:\n                fmt: { command: \"support:firn-fmt\" }\n",
     None),
    ("support:\n  groups:\n    firn:\n      tasks:\n        editor: { command: mine }\n", {"command": "mine"}),
], ids=["no-support", "commands-only", "another-shelf", "the-shelf-at-another-indent", "its-own-editor"])
def test_the_firn_scaffold_places_the_editor_command_wherever_the_manifest_stands(two_phases, support, kept):
    """si#1061: the catalogue no longer places `support:firn-editor`, so the profile writes it, with the keys the
    manifest lacks on the way down, no image (the task takes none), and every other line as it was."""
    # arrange
    two_phases.write_text(two_phases.read_text() + support)
    before = two_phases.read_text()

    # act
    rc = toolchain.scaffold("firn", version="0.28.1")

    # assert
    after = two_phases.read_text()
    data = yaml.safe_load(after)
    assert rc == 0
    assert data["support"]["groups"]["firn"]["tasks"]["editor"] == (kept or {"command": "support:firn-editor"})
    left = iter(after.splitlines())
    assert all(line in left for line in before.splitlines() if line != "    tasks: {}")
    was = yaml.safe_load(before).get("support") or {}
    assert data["support"].get("tasks") == was.get("tasks")
    assert {*(was.get("groups") or {}), "firn"} == set(data["support"]["groups"])


def test_a_support_section_in_flow_style_is_refused_with_the_lines_and_nothing_written(two_phases, capsys):
    # arrange
    two_phases.write_text(two_phases.read_text() + "support: { tasks: {} }\n")
    before = two_phases.read_text()

    # act
    with pytest.raises(SystemExit):
        toolchain.scaffold("firn", version="0.28.1")

    # assert
    got = capsys.readouterr()
    assert two_phases.read_text() == before
    assert "Paste this under `support: groups: firn: tasks:`" in got.out + got.err
    assert "command: support:firn-editor" in got.out


def test_the_firn_scaffold_places_the_manifest_check(two_phases, capsys):
    # arrange / act (si#522): the export check is a catalogue task of its own, not a `toolchain:run`
    rc = toolchain.scaffold("firn", version="0.2.0")

    # assert
    data = yaml.safe_load(two_phases.read_text())
    assert rc == 0
    assert data["ci"]["test"]["tasks"]["manifest-model"] == {
        "command": "test:manifest-model", "with": {"image": "ghcr.io/marcozwyssig/firn:v0.2.0"}}
    assert "test manifest-model" in capsys.readouterr().out


def test_a_second_scaffold_adds_only_the_manifest_check(two_phases, capsys):
    # arrange: a product scaffolded before si#522 has `test model` and `build model` and nothing else
    toolchain.scaffold("firn", version="0.2.0")
    data = yaml.safe_load(two_phases.read_text())
    before = (data["ci"]["test"]["tasks"]["model"], data["ci"]["build"]["tasks"]["model"])
    text = two_phases.read_text()
    start = text.index("      manifest-model:")
    end = text.index("\n", text.index("image:", start)) + 1
    two_phases.write_text(text[:start] + text[end:])
    assert "manifest-model" not in two_phases.read_text()
    capsys.readouterr()

    # act
    toolchain.scaffold("firn", version="0.2.0")

    # assert
    data = yaml.safe_load(two_phases.read_text())
    assert (data["ci"]["test"]["tasks"]["model"], data["ci"]["build"]["tasks"]["model"]) == before
    assert data["ci"]["test"]["tasks"]["manifest-model"]["command"] == "test:manifest-model"
    out = capsys.readouterr().out
    assert "wrote 1 command(s) - test manifest-model" in out and "kept your own 'test model'" in out


def test_scaffolding_into_two_phases_only_inserts(two_phases):
    # arrange
    before = two_phases.read_text().splitlines()

    # act
    toolchain.scaffold("firn", version="0.2.0")

    # assert: every original line survives, in order - comments included. The one exception is the
    # splice's own documented edit: `tasks: {}` loses its `{}`, because block entries cannot follow it
    after = two_phases.read_text().splitlines()
    before = [line.replace("tasks: {}", "tasks:") for line in before]
    matcher = SequenceMatcher(a=before, b=after, autojunk=False)
    assert all(tag == "insert" for tag, *_ in matcher.get_opcodes() if tag != "equal")


def test_a_kept_command_in_one_phase_does_not_stop_the_other(two_phases, capsys):
    # arrange: the product already has its own `test model`
    text = two_phases.read_text().replace("  test:\n    tasks: {}\n",
                                          "  test:\n    tasks:\n      model: { command: mine }\n")
    two_phases.write_text(text)

    # act
    toolchain.scaffold("firn", version="0.2.0")

    # assert: never clobbers, and still writes what is missing
    data = yaml.safe_load(two_phases.read_text())
    assert data["ci"]["test"]["tasks"]["model"] == {"command": "mine"}
    assert data["ci"]["build"]["tasks"]["model"]["command"] == "build:model"
    assert "test model" in capsys.readouterr().out


def test_a_missing_phase_group_is_refused_and_nothing_is_written(manifest, monkeypatch, capsys):
    # arrange: the `manifest` fixture has `build:` and no `test:`
    monkeypatch.setattr(toolchain.log, "die",
                        lambda m, *a, **k: (_ for _ in ()).throw(RuntimeError(m)))
    before = manifest.read_text()

    # act / assert: all or nothing - `build model` is not written without its `test model`
    with pytest.raises(RuntimeError):
        toolchain.scaffold("firn", version="0.2.0")
    assert manifest.read_text() == before
    out = capsys.readouterr().out
    assert "ci: test: tasks:" in out and "command: test:model" in out


@pytest.mark.parametrize("text", [
    "product: demo\nwords: 2\nci:\n# the build phase\n  build:\n    tasks: {}\n",
    "product: demo\nwords: 2\nci:\n  build:\n# what it runs\n    tasks: {}\n",
])
def test_a_column_0_comment_inside_ci_does_not_end_it(tmp_path, monkeypatch, text):
    # arrange: si#670 item 11 - firn writes column-0 banners inside a section (si#406); migrate reads one
    # as the next key's, and the splice read it as the end of `ci:` and refused a manifest it could place
    path = tmp_path / "product.yaml"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(toolchain, "_manifest_path", lambda: path)

    # act
    rc = toolchain.scaffold("cpp", version="19")

    # assert: placed, and the banner is still where it was written
    after = path.read_text(encoding="utf-8").replace("toolchains: [cpp]\n", "")
    assert rc == 0
    assert "compile" in yaml.safe_load(after)["ci"]["build"]["tasks"]
    assert after.startswith(text.replace(" {}", ""))


def test_a_comment_between_commands_keeps_the_command_below_it(tmp_path, monkeypatch):
    # arrange: si#670 item 11 - the new commands go after the last one, not between `a:` and the column-0
    # comment that introduces `b:`
    text = ("product: demo\nwords: 2\nci:\n  build:\n    tasks:\n      a: { command: wheel }\n# b is next\n"
            "      b: { command: wheel }\n")
    path = tmp_path / "product.yaml"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(toolchain, "_manifest_path", lambda: path)

    # act
    toolchain.scaffold("cpp", version="19")

    # assert
    assert path.read_text(encoding="utf-8").replace("toolchains: [cpp]\n", "").startswith(text)


# --- si#525: every toolchain is named in `toolchains:`, the host ones too --------------------------

def test_host_toolchain_adds_only_the_list_entry(manifest, capsys):
    # arrange
    before = manifest.read_text()

    # act
    rc = toolchain.scaffold("claude")

    # assert: one line, below `product:`, and every other byte as it was
    after = manifest.read_text()
    assert rc == 0
    assert after == before.replace("product: demo\nwords: 2\n", "product: demo\nwords: 2\ntoolchains: [claude]\n")
    assert "claude: added to toolchains" in capsys.readouterr().out


def test_language_adds_commands_and_the_list_entry(manifest, monkeypatch):
    # arrange: `python` asks the launcher where the block is
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", manifest.parent, manifest))

    # act
    toolchain.scaffold("python", version="3.12")

    # assert
    data = yaml.safe_load(manifest.read_text())
    assert data["toolchains"] == ["python"]
    assert data["ci"]["build"]["tasks"], "the language's commands are still written"


def test_second_run_changes_nothing(manifest, capsys):
    # arrange
    toolchain.scaffold("claude")
    once = manifest.read_text()

    # act
    toolchain.scaffold("claude")

    # assert
    assert manifest.read_text() == once
    assert "already in toolchains" in capsys.readouterr().out


def test_appends_to_an_existing_flow_list(manifest):
    # arrange
    manifest.write_text("product: demo\nwords: 2\ntoolchains: [python]  # what we build with\nci:\n  build:\n"
                        "    tasks: {}\n", encoding="utf-8")

    # act
    toolchain.scaffold("gh")

    # assert: the comment survives, because the splice touches the brackets only
    assert "toolchains: [python, gh]  # what we build with\n" in manifest.read_text()


def test_a_block_list_is_appended_in_block_style(manifest):
    # arrange
    manifest.write_text("product: demo\nwords: 2\ntoolchains:\n  - python\nci:\n  build:\n    tasks: {}\n",
                        encoding="utf-8")

    # act
    toolchain.scaffold("gh")

    # assert
    assert "toolchains:\n  - python\n  - gh\nci:\n" in manifest.read_text()


def test_a_block_list_at_the_keys_own_column_is_a_list_and_is_appended(manifest):
    # arrange: PyYAML's dump style - the items stand at the key's column, which YAML reads as its value
    # (si#662: the splice said "has no list under it" for a list that was there)
    manifest.write_text("product: demo\nwords: 2\ntoolchains:\n- python\nci:\n  build:\n    tasks: {}\n",
                        encoding="utf-8")

    # act
    toolchain.scaffold("gh")

    # assert: the new item at the column the list is written at, every other byte as it was
    assert manifest.read_text() == "product: demo\nwords: 2\ntoolchains:\n- python\n- gh\nci:\n  build:\n    tasks: {}\n"


def test_a_comment_between_items_does_not_end_the_list(manifest):
    # arrange: migrate's block rule reads past a comment inside the block, so the item goes after the LAST
    manifest.write_text("product: demo\nwords: 2\ntoolchains:\n  - python\n  # agents\n  - claude\nci:\n  build:\n"
                        "    tasks: {}\n", encoding="utf-8")

    # act
    toolchain.scaffold("gh")

    # assert
    assert "toolchains:\n  - python\n  # agents\n  - claude\n  - gh\nci:\n" in manifest.read_text()


def test_a_toolchains_key_with_no_list_under_it_is_still_refused(manifest, capsys):
    # arrange: the diagnosis stands where it is true - `toolchains:` with nothing under it is null
    text = "product: demo\nwords: 2\ntoolchains:\nci:\n  build:\n    tasks: {}\n"
    manifest.write_text(text, encoding="utf-8")

    # act / assert
    with pytest.raises(SystemExit):
        toolchain.scaffold("gh")
    assert manifest.read_text() == text
    assert "'toolchains:' has no list under it" in capsys.readouterr().err


def test_a_shape_the_splice_cannot_read_is_refused_and_nothing_is_written(manifest):
    # arrange
    text = "product: demo\nwords: 2\ntoolchains: !!python/tuple [python]\nci:\n  build:\n    tasks: {}\n"
    manifest.write_text(text, encoding="utf-8")

    # act / assert
    with pytest.raises(SystemExit):
        toolchain.scaffold("gh")
    assert manifest.read_text() == text


def test_image_toolchain_without_version_is_refused(manifest, capsys):
    # act / assert
    with pytest.raises(SystemExit):
        toolchain.scaffold("python")
    assert "python needs a version" in capsys.readouterr().err


def test_a_product_scaffolded_before_si568_keeps_its_lines_and_gains_the_format_check(two_phases, capsys):
    """si#568: the scaffold never overwrites, so a product with `toolchain:run` lines for firn keeps them
    and gets only what it lacks; the written manifest still loads."""
    # arrange: the shape `support toolchain firn` wrote before si#568
    text = two_phases.read_text()
    old = ("      model:\n        command: toolchain:run\n        with:\n          image: ghcr.io/marcozwyssig/firn:v0.2.0\n"
           "          workdir: /workspace\n          network: none\n          argv:\n          - {argv}\n")
    text = text.replace("      wheel: { command: \"python:wheel\" }\n",
                        "      wheel: { command: \"python:wheel\" }\n" + old.format(argv="gen"))
    text = text.replace("    tasks: {}\n", "    tasks:\n" + old.format(argv="validate"))
    two_phases.write_text(text)
    capsys.readouterr()

    # act
    rc = toolchain.scaffold("firn", version="0.2.0")

    # assert
    data = yaml.safe_load(two_phases.read_text())
    assert rc == 0
    assert data["ci"]["build"]["tasks"]["model"]["command"] == "toolchain:run"
    assert data["ci"]["test"]["tasks"]["model"]["command"] == "toolchain:run"
    assert data["ci"]["test"]["tasks"]["model-format"]["command"] == "test:model-format"
    out = capsys.readouterr().out
    assert "kept your own 'test model'" in out and "test model-format" in out


# --- si#921 final review: a version given to a host toolchain is refused, never dropped --------------

def test_a_version_for_node_is_refused_pointing_at_the_manifest_key(manifest, capsys):
    # arrange: Node's version is the manifest's `node: { version: }`; the command used to drop it silently
    before = manifest.read_text()

    # act
    with pytest.raises(SystemExit) as stopped:
        toolchain.scaffold("node", version="22.11.0")

    # assert: red, nothing written, and the message names the line to write
    assert stopped.value.code == 1
    assert manifest.read_text() == before
    assert 'node: { version: "22.11.0" }' in capsys.readouterr().err


@pytest.mark.parametrize("language", ["claude", "gh", "brew", "uv"])
def test_a_version_for_another_host_toolchain_is_refused(manifest, capsys, language):
    # arrange
    before = manifest.read_text()

    # act
    with pytest.raises(SystemExit):
        toolchain.scaffold(language, version="1")

    # assert
    assert manifest.read_text() == before
    err = capsys.readouterr().err
    assert language in err and "takes no version" in err


def test_the_command_help_names_every_toolchain_and_every_host_one_as_versionless():
    # arrange: the help is a second source for the toolchain table, and it had drifted (uv, node missing)
    from simplon.tasks import profiles
    params = catalogue.load().resolve("support:toolchain")["params"]

    # act
    languages = [word.strip() for word in params["language"]["help"].split("|")]

    # assert
    assert sorted(languages) == list(profiles.known_toolchains())
    for host in profiles.HOST_TOOLCHAINS:
        assert host in params["version"]["help"]
    assert "node:" in params["version"]["help"]


@pytest.mark.parametrize("extra, block", [((), "src/python/orchestrator"),
                                          (("--orch-dir", "deploy/orchestrator"), "deploy/orchestrator")])
def test_the_python_type_check_excludes_the_block_the_launcher_names(tmp_path, monkeypatch, extra, block):
    """si#1366: it excluded the old default, which a new product does not have, so its type check was red over the
    kernel's own imports."""
    # arrange
    assert bootstrap.main(["init", "demo", "--dir", str(tmp_path), *extra]) == 0
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))

    # act
    rc = toolchain.scaffold("python", version="3.12")

    # assert
    argv = yaml.safe_load((tmp_path / "demo.yaml").read_text())["ci"]["build"]["tasks"]["analyse"]["with"]["argv"]
    assert rc == 0 and argv[argv.index("--exclude") + 1] == f"^{block}/"
