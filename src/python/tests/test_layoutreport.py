"""Unit tests for simplon.tasks.layoutreport (si#936, si#1366, si#1482): the survey of a repository's files against the
directory template, the report that states it, and the gate that is red for it. AAA throughout; `survey` gets its files as
a set, and `listing` and `report` run a real git over tmp_path."""
import subprocess

import pytest

from simplon.manifest import context, layout
from simplon.manifest.context import ProductContext
from simplon.tasks import layoutreport


def _write(root, *files):
    for name in files:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("x", encoding="utf-8")


def _survey(root, *files, lay=layout.Layout(), output="build", reports="tests/reports", block=""):
    """The survey of a tree that holds `files`."""
    _write(root, *files)
    return layoutreport.survey(root, set(files), lay, output, reports, product="demo", block=block)


def _lines(findings, state):
    return [(f.path, f.files) for f in findings if f.state == state]


def _paths(findings, state):
    return [f.path for f in findings if f.state == state]


def _declared(**section):
    return layout.declared({"layout": section})


def test_a_conformant_tree_reports_only_conformant(tmp_path):
    """`src/<technology>/<project>` and the two suites need no declaration."""
    # act
    found = _survey(tmp_path, "src/README.md", "src/java/netctl/A.java", "src/python/sidecar/a.py", "tests/README.md",
                    "tests/acceptance/a.feature", "tests/system/b.py", lay=layout.Layout(template=1))

    # assert
    assert [(f.path, f.state) for f in found] == [("src/java/netctl", "conformant"),
                                                  ("src/python/sidecar", "conformant")]


# --- components -------------------------------------------------------------------------------------------------

def test_a_component_is_the_topmost_folder_with_a_build_file(tmp_path):
    """At any depth, one line each, and nothing for the folders between."""
    # act
    found = _survey(tmp_path, "src/java/shop/orders/pom.xml", "src/java/shop/orders/domain/pom.xml",
                    "src/java/shop/orders/domain/src/A.java", "src/java/shop/stock/build.gradle.kts",
                    "src/java/shop/README.md", "src/java/README.md", "src/java/loose/A.java")

    # assert
    assert _paths(found, "conformant") == ["src/java/loose", "src/java/shop/orders", "src/java/shop/stock"]
    assert _paths(found, "undeclared") == []


@pytest.mark.parametrize("files, component", [
    (("src/site/hugo.yaml", "src/site/content/a/b.md"), "src/site"),
    (("src/typescript/web/package.json", "src/typescript/web/src/a.ts"), "src/typescript/web"),
    (("src/docker/base/Dockerfile.arm64", "src/docker/base/entry.sh"), "src/docker/base"),
    (("src/dotnet/app/App.csproj", "src/dotnet/app/x/A.cs"), "src/dotnet/app"),
    (("src/markdown/notes.md",), "src/markdown"),
])
def test_a_technologys_own_folder_or_the_first_below_it_is_one_component(tmp_path, files, component):
    # act
    found = _survey(tmp_path, *files)

    # assert
    assert [(f.path, f.state) for f in found] == [(component, "conformant")]


@pytest.mark.parametrize("build_file", [
    "src/python/shop/tests/requirements.txt", "src/python/shop/pkg/docker/requirements.txt", "src/python/shop/pkg/setup.py"])
def test_a_build_file_in_the_tests_or_the_packaging_marks_the_component_they_belong_to(tmp_path, build_file):
    found = _survey(tmp_path, "src/python/shop/price.py", build_file)
    assert [(f.path, f.state) for f in found] == [("src/python/shop", "conformant")]


def test_a_component_may_be_called_tests(tmp_path):
    found = _survey(tmp_path, "src/python/tests/requirements.txt", "src/python/tests/a/b.py")
    assert _paths(found, "conformant") == ["src/python/tests"]


@pytest.mark.parametrize("level, detail", [
    ("integration", None), ("system", None), ("acceptance", None),
    ("unit", "expected beside the component, in src/<technology>/<component>/tests"),
    ("component", "expected beside the component, in src/<technology>/<component>/tests"),
    ("smoke", "not one of acceptance, system, integration")])
def test_the_tests_of_each_level_have_one_place(tmp_path, level, detail):
    found = _survey(tmp_path, f"tests/{level}/test_a.py")
    assert [(f.path, f.detail) for f in found] == ([(f"tests/{level}", detail)] if detail else [])


def test_a_firn_project_at_the_root_owns_the_whole_of_src_firn(tmp_path):
    """Its model folders are not components of their own, and without it each `firn.toml` is one."""
    # arrange
    files = ("src/firn/model/a.firn", "src/firn/doc/b.firn", "src/firn/delivery/firn.toml")

    # act / assert
    assert _paths(_survey(tmp_path, "firn.toml", *files), "conformant") == ["src/firn"]
    assert _paths(_survey(tmp_path, *files), "conformant") == ["src/firn/delivery", "src/firn/doc", "src/firn/model"]


# --- declared ---------------------------------------------------------------------------------------------------

# --- inside an AsciiDoc document (si#1396) -----------------------------------------------------------------------

_ONE = ("src/adoc/arc42/arc42.adoc", "src/adoc/arc42/01_introduction/introduction.adoc", "src/adoc/arc42/images/a.png",
        "src/adoc/arc42/diagrams/a.puml")
_TWO = tuple(f"src/adoc/guide/{language}/{name}" for language in ("de", "en")
             for name in ("guide.adoc", "01_start/start.adoc", "images/a.png")) + ("src/adoc/guide/diagrams/a.puml",)


def test_a_document_in_one_language_and_one_in_two_follow_the_template(tmp_path):
    # act: what firn generates may nest deeper inside a chapter
    found = _survey(tmp_path, *_ONE, *_TWO, "src/adoc/arc42/05_blocks/shop/orders/orders.adoc", "src/adoc/adr/0001-x.adoc")

    # assert
    assert [(f.path, f.state) for f in found] == [
        (path, "conformant") for path in ("src/adoc/adr", "src/adoc/arc42", "src/adoc/guide")]


@pytest.mark.parametrize("tree, extra, path, files, expected", [
    (_ONE, ["introduction/a.adoc", "introduction/b.adoc"], "introduction", 2, "src/adoc/arc42/<nn>_introduction/"),
    (_ONE, ["other.adoc"], "other.adoc", 1, "src/adoc/arc42/<nn>_other/"),
    (_ONE, ["logo.svg"], "logo.svg", 1, "src/adoc/arc42/images/"),
    (_ONE, ["pics/a.png", "pics/b.jpg"], "pics", 2, "src/adoc/arc42/images/"),
    (_ONE, ["flow.puml"], "flow.puml", 1, "src/adoc/arc42/diagrams/"),
    (_ONE, ["plantuml/a.puml"], "plantuml", 1, "src/adoc/arc42/diagrams/"),
    (_ONE, ["data/a.csv"], "data", 1, "in a chapter"),
    (_TWO, ["images/b.png"], "images", 1, "src/adoc/guide/<language>/images/"),
    (_TWO, ["02_more/a.adoc"], "02_more", 1, "src/adoc/guide/<language>/02_more/"),
    (_TWO, ["guide.adoc"], "guide.adoc", 1, "src/adoc/guide/<language>/guide.adoc"),
    (_TWO, ["de/diagrams/b.puml"], "de/diagrams", 1, "src/adoc/guide/diagrams/"),
    (_TWO, ["en/more/a.adoc"], "en/more", 1, "src/adoc/guide/en/<nn>_more/"),
])
def test_what_deviates_inside_a_document_is_named_with_its_place(tmp_path, tree, extra, path, files, expected):
    # arrange
    document = "/".join(tree[0].split("/")[:3])

    # act
    found = _survey(tmp_path, *tree, *(f"{document}/{name}" for name in extra))

    # assert
    assert _lines(found, "undeclared") == [(f"{document}/{path}", files)]
    assert expected in next(f.detail for f in found if f.state == "undeclared")
    assert document not in _paths(found, "conformant")


def test_a_single_language_has_no_language_folder(tmp_path):
    found = _survey(tmp_path, "src/adoc/guide/de/guide.adoc", "src/adoc/guide/de/01_start/start.adoc",
                    "src/adoc/guide/diagrams/a.puml")
    assert _lines(found, "undeclared") == [("src/adoc/guide/de", 2)]
    assert "one language" in next(f.detail for f in found if f.state == "undeclared")


def test_a_document_without_its_entry_says_so_once(tmp_path):
    # act
    found = _survey(tmp_path, "src/adoc/arc42/01_a/a.adoc", "src/adoc/guide/de/guide.adoc", "src/adoc/guide/en/01_a/a.adoc")

    # assert
    assert _lines(found, "undeclared") == [("src/adoc/arc42/arc42.adoc", 0), ("src/adoc/guide/en/guide.adoc", 0)]


@pytest.mark.parametrize("name, expected", [
    ("manual.adoc", "src/adoc/manual/manual.adoc"), ("theme/pdf.yml", "no AsciiDoc document"),
    ("adr/drafts/x.adoc", "src/adoc/adr/*.adoc"), ("adr/x.png", "src/adoc/adr/*.adoc")])
def test_what_is_no_document_below_src_adoc_is_named(tmp_path, name, expected):
    found = _survey(tmp_path, *_ONE, "src/adoc/adr/0001-x.adoc", f"src/adoc/{name}")
    [line] = [f for f in found if f.state == "undeclared"]
    assert f"src/adoc/{name}".startswith(line.path) and line.files == 1 and expected in line.detail


def test_a_deviation_inside_a_document_can_be_declared(tmp_path):
    # arrange: a chapter folder without a number, and an entry under another name
    lay = _declared(projects={"adoc/arc42/introduction": "src/adoc/arc42/intro",
                              "adoc/arc42/arc42.adoc": "src/adoc/arc42/index.adoc"})

    # act
    found = _survey(tmp_path, "src/adoc/arc42/index.adoc", "src/adoc/arc42/intro/a.adoc", "src/adoc/arc42/02_b/b.adoc", lay=lay)

    # assert
    assert _paths(found, "undeclared") == []
    assert _paths(found, "declared") == ["src/adoc/arc42/index.adoc", "src/adoc/arc42/intro"]
    assert _paths(found, "conformant") == ["src/adoc/arc42"]


def _undeclared(tmp_path, *files):
    return {f.path.removeprefix("src/adoc/"): (f.files, f.detail)
            for f in _survey(tmp_path, *(f"src/adoc/{name}" for name in files)) if f.state == "undeclared"}


@pytest.mark.parametrize("name", ["index", "main", "manual"])
@pytest.mark.parametrize("files, at, entry", [
    (["hb/{}.adoc"], "hb/{}.adoc", "hb/hb.adoc"),
    (["hb/{}.adoc", "hb/01_a/a.adoc"], "hb/{}.adoc", "hb/hb.adoc"),
    (["hb/de/{}.adoc"], "hb/de/{}.adoc", "hb/hb.adoc"),
    (["hb/de/hb.adoc", "hb/en/{}.adoc", "hb/en/01_a/a.adoc"], "hb/en/{}.adoc", "hb/en/hb.adoc"),
    (["hb/de/hb.adoc", "hb/en/{}.adoc"], "hb/en/{}.adoc", "hb/en/hb.adoc"),
], ids=["alone", "with-chapters", "one-language", "two-languages", "two-languages-alone"])
def test_an_entry_under_another_name_is_sent_to_the_entrys_place(tmp_path, name, files, at, entry):
    said = _undeclared(tmp_path, *(f.format(name) for f in files))
    assert said == {at.format(name): (1, f"expected at src/adoc/{entry}")}


def test_several_loose_texts_without_an_entry_get_no_chapter_and_the_entry_is_missed(tmp_path):
    # arrange: attributes that documents share
    said = _undeclared(tmp_path, "shared/attributes.adoc", "shared/versions.adoc")

    # assert
    assert set(said) == {"shared/attributes.adoc", "shared/versions.adoc", "shared/shared.adoc"}
    assert said["shared/shared.adoc"][0] == 0 and "<nn>_" not in str(said)


@pytest.mark.parametrize("folder", ["ui", "db", "it"])
def test_a_two_letter_folder_that_is_no_language_is_a_chapter(tmp_path, folder):
    # `it` is Italian too, and holds nothing that says so
    said = _undeclared(tmp_path, "hb/hb.adoc", f"hb/{folder}/parts.adoc", f"hb/{folder}/more.adoc")
    assert said == {f"hb/{folder}": (2, f"expected in src/adoc/hb/<nn>_{folder}/")}


def test_a_second_language_beside_a_document_without_a_folder_makes_the_first_one_move(tmp_path):
    said = _undeclared(tmp_path, "hb/hb.adoc", "hb/en/hb.adoc")
    assert said == {"hb/hb.adoc": (1, "expected at src/adoc/hb/<language>/hb.adoc")}


@pytest.mark.parametrize("files", [["de/hb/hb.adoc"], ["de/hb/hb.adoc", "en/hb/hb.adoc"], ["de/hb/01_a/a.adoc"]])
def test_a_tree_by_language_first_is_sent_to_the_document_first(tmp_path, files):
    said = _undeclared(tmp_path, *files)
    assert set(said) == {"/".join(f.split("/")[:2]) for f in files}
    for path, (count, detail) in said.items():
        assert count == 1 and f"src/adoc/hb/{path[:2]}/" in detail, detail


def test_a_document_whose_name_is_a_language_code_is_a_document(tmp_path):
    assert _undeclared(tmp_path, "io/io.adoc", "io/01_a/a.adoc") == {}


@pytest.mark.parametrize("folder", ["hb/adr", "gd/de/adr", "de/adr"])
def test_decisions_inside_a_document_are_sent_to_their_own_folder(tmp_path, folder):
    said = _undeclared(tmp_path, "hb/hb.adoc", "gd/de/gd.adoc", "gd/en/gd.adoc", "de/xy/xy.adoc", f"{folder}/0001-x.adoc")
    assert said[folder] == (1, "expected in src/adoc/adr/, one decision per file")


def test_a_language_folder_that_is_declared_still_counts_as_one(tmp_path):
    found = _survey(tmp_path, *_TWO, lay=_declared(projects={"adoc/guide/english": "src/adoc/guide/en"}))
    assert _paths(found, "undeclared") == []


def test_a_product_declared_path_by_path_has_no_undeclared(tmp_path):
    # arrange
    lay = _declared(tests="test", projects={"java/netctl": "src/netctl", "python/sidecar": "src/sidecar"},
                    project_tests={"java/netctl": "src/netctl/test", "python/sidecar": "src/sidecar/test"})

    # act
    found = _survey(tmp_path, "src/netctl/src/java/A.java", "src/netctl/test/B.java", "src/sidecar/test/c.py",
                    "test/system/d.py", lay=lay)

    # assert
    assert _lines(found, "undeclared") == []
    assert ("test", 1) in _lines(found, "declared") and ("src/netctl", 2) in _lines(found, "declared")


def test_an_undeclared_component_dir_is_reported_with_its_files(tmp_path):
    """A `src/<x>` that is neither a technology nor declared is the work left, and what a declaration beside it does
    not cover is too."""
    # act
    found = _survey(tmp_path, "src/netctl/src/A.java", "src/netctl/README.md", "src/netctl/test/B.java", "src/java/ok/C.java",
                    "src/firn.toml", lay=_declared(project_tests={"java/netctl": "src/netctl/test"}))

    # assert
    assert _lines(found, "undeclared") == [("src/firn.toml", 1), ("src/netctl", 2)]


def test_a_parent_projects_value_covers_all_children(tmp_path):
    # act
    found = _survey(tmp_path, "src/a/x", "src/b/c/y", lay=_declared(projects={"java/all": "src"}))

    # assert
    assert [tuple(f) for f in found] == [("src", "declared", "src/java/all", 2)]


def test_a_project_may_be_one_file(tmp_path):
    # act
    found = _survey(tmp_path, "CHANGELOG.md", lay=_declared(projects={"markdown/changelog": "CHANGELOG.md"}))

    # assert
    assert [tuple(f) for f in found] == [("CHANGELOG.md", "declared", "src/markdown/changelog", 1)]


def test_a_declared_path_that_is_missing_is_reported(tmp_path):
    # act
    found = _survey(tmp_path, lay=_declared(projects={"java/netctl": "src/gone"}))

    # assert
    assert ("src/gone", "undeclared", "declared but missing", 0) in found
    assert ("src/gone", "declared", "src/java/netctl", 0) in found


def test_a_declared_output_that_is_not_built_yet_is_not_undeclared(tmp_path):
    """Build output legitimately does not exist in a fresh checkout; a missing source dir does not get that excuse."""
    # act
    found = _survey(tmp_path, lay=_declared(outputs={"java/netctl": "build/java/netctl"}, projects={"python/x": "src/x"}))

    # assert
    assert ("build/java/netctl", "declared", "not built yet", 0) in found
    assert _paths(found, "undeclared") == ["src/x"]


def test_the_block_the_launcher_names_is_declared_once(tmp_path):
    """Nobody writes it a second time in `layout:`; where the template has it, it is a component like any other."""
    # act
    old = _survey(tmp_path, "deploy/orchestrator/requirements.txt", "deploy/other/x", block="deploy/orchestrator")
    new = _survey(tmp_path, "src/python/orchestrator/requirements.txt", block="src/python/orchestrator")

    # assert
    assert _lines(old, "declared") == [("deploy/orchestrator", 1)] and _lines(old, "undeclared") == [("deploy/other", 1)]
    assert [(f.path, f.state) for f in new] == [("src/python/orchestrator", "conformant")]


# --- the tests directory ----------------------------------------------------------------------------------------

def test_project_tests_below_the_tests_directory_are_declared_once(tmp_path):
    """It was reported as declared and as undeclared in one run."""
    # act
    found = _survey(tmp_path, "tests/unit/a.py", "tests/other/b.py", lay=_declared(project_tests={"python/x": "tests/unit"}))

    # assert
    assert _lines(found, "declared") == [("tests/unit", 1)]
    assert _lines(found, "undeclared") == [("tests/other", 1)]


def test_a_declared_reports_dir_in_the_tests_dir_is_declared(tmp_path):
    # act
    found = _survey(tmp_path, "test/system/a", "test/reports/r.xml", lay=_declared(template=1, tests="test"),
                    reports="test/reports")

    # assert
    assert _paths(found, "undeclared") == []
    assert ("test/reports", "declared", "reports", 1) in found


def test_a_stray_reports_dir_in_a_templated_product_is_undeclared(tmp_path):
    """The template writes reports to build/reports, so `tests/reports` there is leftover."""
    # act
    found = _survey(tmp_path, "tests/reports/r.xml", lay=layout.Layout(template=1), reports="build/reports")

    # assert
    assert _paths(found, "undeclared") == ["tests/reports"]


# --- outside src and tests --------------------------------------------------------------------------------------

def test_a_folder_outside_is_one_line_with_its_count(tmp_path):
    # act
    found = _survey(tmp_path, "docs/adr/1.md", "docs/adr/old/2.md", "docs/index.md", "wsgi.py", "tests/system/x")

    # assert
    assert _lines(found, "undeclared") == [("docs", 1), ("docs/adr", 2), ("wsgi.py", 1)]
    assert found[1].detail == "outside src, tests and the root list"


def test_the_root_list_is_no_finding(tmp_path):
    # act
    found = _survey(tmp_path, "demo.sh", "demo.cmd", "demo.yaml", ".github/workflows/ci.yml", "settings.gradle.kts",
                    "gradle/wrapper/gradle-wrapper.jar", "gradlew.bat", "deploy/completions/demo.bash",
                    "deploy/image/image.pin", "deploy/carriers/demo/state.json")

    # assert
    assert found == []


@pytest.mark.parametrize("path", ["other.sh", "sub/README.md", "deploy/image/Dockerfile", ".github", "settings.gradle.d/x",
                                  ".env.example"])
def test_a_path_that_only_resembles_a_root_entry_is_outside(tmp_path, path):
    # act / assert
    assert [f.state for f in _survey(tmp_path, path)] == ["undeclared"]


def test_a_languages_build_stands_in_the_build_root(tmp_path):
    # act
    found = _survey(tmp_path, "kernel/settings.gradle", "kernel/gradle/libs.toml", "build.gradle",
                    lay=_declared(build_root="kernel"))

    # assert
    assert _lines(found, "undeclared") == [("build.gradle", 1)]


# --- the files are git's -----------------------------------------------------------------------------------------

@pytest.fixture
def checkout(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def test_git_says_which_files_there_are(checkout):
    """Ignored output is no file, a file not yet added is one, and one that moved counts where it is now."""
    # arrange
    _write(checkout, "docs/moved.md", "docs/with \"quotes\" and ä.md", "build/out.bin")
    (checkout / ".gitignore").write_text("build/\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(checkout), "add", "-A"], check=True)
    (checkout / "src").mkdir()
    (checkout / "docs/moved.md").rename(checkout / "src/moved.md")

    # act
    listed = layoutreport.listing(checkout, "tests")

    # assert
    assert listed.files == {".gitignore", "docs/with \"quotes\" and ä.md", "src/moved.md"} and listed.partial == ""


def test_a_product_its_outer_repository_ignores_is_not_an_empty_tree(checkout):
    # arrange
    _write(checkout, "inner/src/stray/x")
    (checkout / ".gitignore").write_text("inner/\n", encoding="utf-8")

    # act
    listed = layoutreport.listing(checkout / "inner", "tests")

    # assert
    assert listed == ({"src/stray/x"}, "git lists no file here")


def _run_report(monkeypatch, tmp_path, data, command=layoutreport.report):
    ctx = ProductContext("sample", tmp_path, tmp_path / "sample.yaml")
    monkeypatch.setattr(context, "_current", ctx)
    monkeypatch.setattr(ProductContext, "manifest_data", lambda self: data)
    return command()


def test_a_failed_git_is_not_zero_undeclared(monkeypatch, checkout, capsys):
    # arrange
    _write(checkout, "docs/x.md")
    (checkout / ".git" / "HEAD").write_text("broken", encoding="utf-8")

    # act
    rc = _run_report(monkeypatch, checkout, {})

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1 and "undeclared (" not in said and "not a git repository" in said


def test_a_tree_without_a_checkout_says_what_was_not_looked_at(monkeypatch, tmp_path, capsys):
    # arrange
    _write(tmp_path, "docs/x.md", "src/python/a/a.py")

    # act
    rc = _run_report(monkeypatch, tmp_path, {})

    # assert
    assert rc == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "1 conformant, 0 declared, 0 undeclared (0 files) in src and tests; the rest was not looked at, "
        "this is no git checkout")


def test_the_last_line_is_the_number_of_files_left(monkeypatch, checkout, capsys):
    # arrange
    _write(checkout, "docs/adr/1.md", "docs/adr/2.md", "wsgi.py", "lib/orch/requirements.txt")
    (checkout / "sample.sh").write_text('LAUNCH_ORCH_DIR="$ROOT/lib/orch"\n', encoding="utf-8")

    # act
    rc = _run_report(monkeypatch, checkout, {})

    # assert
    out = capsys.readouterr().out.splitlines()
    assert rc == 0, "a report, whatever it finds"
    assert "  undeclared  docs/adr  (outside src, tests and the root list, 2 files)" in out
    assert "  declared    lib/orch  (src/python/orchestrator, by the launcher, 1 file)" in out
    assert out[-1] == "0 conformant, 1 declared, 2 undeclared (3 files)"


def test_report_without_suites_uses_the_templated_reports_default(monkeypatch, tmp_path, capsys):
    """No `suites:` section: a templated product's reports are `<output>/reports`, so `tests/reports` is a stray."""
    # arrange
    _write(tmp_path, "tests/reports/r.xml")

    # act
    rc = _run_report(monkeypatch, tmp_path, {"layout": {"template": 1}})

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert "undeclared  tests/reports" in out, f"the stray must be reported: {out}"


def test_report_honours_an_explicit_suites_reports(monkeypatch, tmp_path, capsys):
    """A valid `suites.reports` is the reports dir the survey accepts."""
    # arrange
    _write(tmp_path, "qa/out/r.xml")
    data = {"layout": {"template": 1, "tests": "qa"},
            "suites": {"reports": "qa/out", "runs": [{"name": "unit", "suite": "x", "junit": "u.xml"}]}}

    # act
    rc = _run_report(monkeypatch, tmp_path, data)

    # assert
    out = capsys.readouterr().out
    assert rc == 0
    assert "declared    qa/out  (reports, 1 file)" in out, f"qa/out must be declared: {out}"
    assert "undeclared" not in out.replace("0 undeclared", ""), out


def test_report_warns_on_malformed_suites_and_still_honours_the_explicit_reports(monkeypatch, tmp_path, capsys):
    """A malformed `suites:` is said out loud, not swallowed, and an explicit `reports` string still counts."""
    # arrange
    _write(tmp_path, "qa/out/r.xml")
    data = {"layout": {"template": 1, "tests": "qa"},
            "suites": {"reports": "qa/out", "runs": [{"name": "unit", "suite": "x"}]}}

    # act
    rc = _run_report(monkeypatch, tmp_path, data)

    # assert
    out = capsys.readouterr().out
    assert rc == 0, "a report exits 0 on a readable manifest"
    assert "junit" in out, f"the refusal text must be surfaced as a warning: {out}"
    assert "declared    qa/out  (reports, 1 file)" in out, f"qa/out must still be honoured: {out}"


def _run_check(monkeypatch, root, data, *, add=True):
    if add:
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    return _run_report(monkeypatch, root, data, layoutreport.check)


#: One deviation of each sort: a folder outside, a single file, a component beside the technologies, a stray suite, a
#: folder no technology owns, and a part of a document in the wrong place.
_DEVIATING = ("docs/adr/1.md", "docs/index.md", "CHANGELOG.md", "src/shop/pom.xml", "src/shop/src/main/A.java",
              "tests/unit/test_a.py", "assets/logo.bin", "src/adoc/guide/guide.adoc", "src/adoc/guide/notes/a.adoc")


def test_the_gate_is_red_for_an_undeclared_file_and_names_the_place_and_the_line(monkeypatch, checkout, capsys):
    """si#1482: red, with the folder, where it belongs, and what declares it where it is."""
    # arrange
    _write(checkout, *_DEVIATING, "src/python/a/a.py")

    # act
    rc = _run_check(monkeypatch, checkout, {})

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1
    assert "tests/unit (1 file): expected beside the component, in src/<technology>/<component>/tests" in said
    assert "docs/adr (1 file): outside src, tests and the root list" in said and "src/python/a" not in said
    for line in ("markdown/docs: docs", "adoc/guide/notes: src/adoc/guide/notes", "markdown/CHANGELOG.md: CHANGELOG.md", "java/shop: src/shop",
                 "<technology>/assets: assets"):
        assert f"\n    {line}\n" in said


def test_the_lines_the_gate_writes_make_it_green(monkeypatch, checkout, capsys):
    """The way out is true: pasted into the manifest, with the one placeholder filled in, they declare every file."""
    # arrange
    import yaml
    _write(checkout, *_DEVIATING)
    assert _run_check(monkeypatch, checkout, {}) == 1
    out = capsys.readouterr().out
    section = yaml.safe_load(out[out.index("layout:\n"):].replace("<technology>", "shell"))

    # act
    rc = _run_check(monkeypatch, checkout, section)

    # assert
    assert rc == 0, "".join(capsys.readouterr())


@pytest.mark.parametrize("data", [{}, {"layout": {"template": 1}}])
def test_a_product_is_held_to_the_template_with_and_without_the_marker(monkeypatch, checkout, data):
    # arrange
    _write(checkout, "docs/x.md", "README.md")

    # act
    red = _run_check(monkeypatch, checkout, data)
    (checkout / "src/markdown").mkdir(parents=True)
    (checkout / "docs").rename(checkout / "src/markdown/docs")
    green = _run_check(monkeypatch, checkout, data)

    # assert
    assert (red, green) == (1, 0)


def test_a_declared_path_that_is_gone_is_red_and_no_line_is_proposed_for_it(monkeypatch, checkout, capsys):
    # arrange
    _write(checkout, "README.md")

    # act
    rc = _run_check(monkeypatch, checkout, {"layout": {"projects": {"java/old": "old"}}})

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1 and "old: declared but missing" in said and "projects:" not in said


def test_a_file_git_does_not_track_is_named_and_not_red(monkeypatch, checkout, capsys):
    """A build that leaves a file lying about does not change the verdict; a file about to be added is announced."""
    # arrange
    _write(checkout, "README.md")
    subprocess.run(["git", "-C", str(checkout), "add", "-A"], check=True)
    _write(checkout, "docs/new.md")

    # act
    rc = _run_check(monkeypatch, checkout, {}, add=False)

    # assert
    assert rc == 0 and "docs is not tracked by git yet" in "".join(capsys.readouterr())


@pytest.mark.parametrize("broken", ["no checkout", "git fails", "nothing tracked"])
def test_a_tree_the_gate_could_not_read_is_red(monkeypatch, tmp_path, capsys, broken):
    """Never "0 undeclared": where git does not say what the product's files are there is no verdict."""
    # arrange
    _write(tmp_path, "src/python/a/a.py")
    if broken != "no checkout":
        subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    if broken == "git fails":
        (tmp_path / ".git" / "HEAD").write_text("broken", encoding="utf-8")

    # act
    rc = _run_check(monkeypatch, tmp_path, {}, add=False)

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1 and "is where the template" not in said


def test_one_line_covers_a_folder_only_where_nothing_in_it_has_its_place(monkeypatch, checkout, capsys):
    """`deploy/image/image.pin` is on the root list, so a line for `deploy` would declare it away."""
    # arrange
    _write(checkout, "plugins/a/x.md", "plugins/b/x.md", "deploy/image/image.pin", "deploy/lab/a.sh", "deploy/env/b.sh")

    # act
    _run_check(monkeypatch, checkout, {})

    # assert
    out = capsys.readouterr().out
    assert out[out.index("projects:"):].split() == ["projects:", "shell/deploy/env:", "deploy/env", "shell/deploy/lab:",
                                                    "deploy/lab", "markdown/plugins:", "plugins"]


def test_a_product_with_a_firn_manifest_gets_the_lines_as_its_model_writes_them(monkeypatch, checkout, capsys):
    # arrange
    _write(checkout, "docs/a.md")
    monkeypatch.setattr(ProductContext, "from_model", lambda self: True)

    # act
    _run_check(monkeypatch, checkout, {})

    # assert
    out = capsys.readouterr().out
    assert 'key = "markdown/docs"\n      text = "docs"' in out and "layout typeOf Layout {" in out and "projects:" not in out
