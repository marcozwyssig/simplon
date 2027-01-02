"""Unit tests for simplon.tasks.docs (netctl#1280): the docToolchain render, driven purely by the
manifest's `documents:` and the product root, read through simplon.manifest.context - no product import.

The docker invocation is stubbed, so these assert the DECISIONS (what is asked for, what is refused)
rather than that docker works; `test_documents_e2e.py` renders. AAA throughout.
"""
import os
from pathlib import Path

import pytest

from simplon.manifest import context
from simplon.adapters import docker
from simplon.kernel import log
from simplon.manifest.context import ProductContext
from simplon.kernel.run import Result
from simplon.tasks import docs as docs_cmd

from conftest import lifecycle_name


#: One document, which each test's product has.
WANTED = {"documents": {"source": "docs", "files": {"a.adoc": {"formats": ["html"]}}}}


def _register(monkeypatch, tmp_path, data):
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "docs" / "a.adoc").write_text("= A\n", encoding="utf-8")
    ctx = ProductContext("sample", tmp_path, tmp_path / "sample.yaml")
    monkeypatch.setattr(context, "_current", ctx)
    monkeypatch.setattr(ProductContext, "manifest_data", lambda self: data)
    monkeypatch.setattr(docker, "ensure_docker", lambda: None)
    return ctx


def _stub_run(monkeypatch, rc=0, seen=None):
    def fake(argv, **kwargs):
        if seen is not None:
            seen.append(argv)
        return Result(rc=rc, out="", err="")
    monkeypatch.setattr(docs_cmd, "run", fake)


def _html(root):
    """A rendered artefact where the command looks for one."""
    out = root / docs_cmd.OUTPUT_DIR / "html5"
    out.mkdir(parents=True)
    (out / "a.html").write_text("<html></html>", encoding="utf-8")
    (root / "build" / "documents.log").write_text("", encoding="utf-8")


# --- where the render lands (si#936) ----------------------------------------------------------------------


def test_a_templated_product_renders_docs_under_output_docs():
    """The template marker moves the docs tree to `<output>/docs`."""
    # arrange / act
    out = docs_cmd.output_dir({"layout": {"template": 1}})

    # assert
    assert out == Path("build/docs"), f"expected build/docs, got {out}"


def test_an_untemplated_product_renders_docs_under_the_toolchain_default():
    """Without the marker the path is byte-identical to before."""
    # arrange / act
    out = docs_cmd.output_dir({})

    # assert
    assert out == Path("build/docToolchain"), f"expected build/docToolchain, got {out}"


# --- what is asked for (si#1499) -------------------------------------------------------------------------


def test_the_container_gets_the_configuration_of_the_documents_the_manifest_names(monkeypatch, tmp_path):
    # arrange
    data = {"documents": {"source": "docs", "files": {"a.adoc": None, "it's.adoc": {"formats": "pdf"}}}, "layout": {"template": 1}}
    _register(monkeypatch, tmp_path, data)
    (tmp_path / "docs" / "it's.adoc").write_text("= B\n", encoding="utf-8")
    seen = []
    _stub_run(monkeypatch, rc=1, seen=seen)

    # act
    with pytest.raises(SystemExit):
        docs_cmd.render()

    # assert
    argv = seen[0]
    handed = next(each for each in argv if each.startswith("DOCUMENTS="))
    assert docs_cmd.IMAGE in argv and "--platform" not in argv and f"{tmp_path}:/project" in argv
    assert "outputPath = 'build/docs'\ninputPath = 'docs'\n" in handed
    assert "[file: 'a.adoc', formats: ['html', 'pdf']],\n    [file: 'it\\'s.adoc', formats: ['pdf']]," in handed
    assert "generateHTML generatePDF -PmainConfigFile=build/documents.groovy" in argv[-1]


def test_only_the_formats_somebody_wants_are_generated(monkeypatch, tmp_path):
    # arrange
    _register(monkeypatch, tmp_path, {**WANTED})
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    rc = docs_cmd.render()

    # assert
    assert rc == 0 and "generateHTML" in seen[0][-1] and "generatePDF" not in seen[0][-1]


@pytest.mark.parametrize("data, config, says", [
    ({}, False, "names no documents"),
    ({**WANTED, "doctoolchain_version": "v3.5.0"}, False, "`doctoolchain_version:` is gone (si#1499)"),
    ({**WANTED}, True, "docToolchainConfig.groovy is not read any more (si#1499)"),
    ({"documents": {"source": "docs", "files": {"gone.adoc": {}}}}, False, "names what is not there: docs/gone.adoc"),
], ids=["none", "version", "config", "gone"])
def test_what_cannot_be_rendered_says_what_to_write_and_starts_nothing(monkeypatch, tmp_path, capsys, data, config, says):
    # arrange
    _register(monkeypatch, tmp_path, data)
    seen = []
    _stub_run(monkeypatch, seen=seen)
    if config:
        (tmp_path / "docToolchainConfig.groovy").write_text("inputPath = 'docs'\n", encoding="utf-8")

    # act
    with pytest.raises(SystemExit):
        docs_cmd.render()

    # assert
    assert says in "".join(capsys.readouterr()) and seen == []


def test_a_diagram_that_did_not_render_is_red_once_with_its_document_and_line(monkeypatch, tmp_path, capsys):
    # arrange: what docToolchain 3.5.0 logs, for HTML and again for PDF, and ends 0
    _register(monkeypatch, tmp_path, {**WANTED})
    _stub_run(monkeypatch, rc=0)
    _html(tmp_path)
    (tmp_path / "build" / "documents.log").write_text(2 * (
        "Converting /project/docs/guide/a.adoc\n"
        "Failed to generate image: d2 failed: err: failed to compile -: -:2:1: connection missing destination\n"
        "SEVERE: a.adoc: line 16: Failed to generate image: d2 failed: err: failed to compile\n"), encoding="utf-8")

    # act
    with pytest.raises(SystemExit):
        docs_cmd.render()

    # assert
    said = "".join(capsys.readouterr())
    assert said.count("docs/guide/a.adoc:16: d2 failed") == 1 and "1 diagram(s) were not rendered" in said


def test_a_diagram_that_did_not_render_is_red_where_the_log_says_no_place(monkeypatch, tmp_path, capsys):
    # arrange
    _register(monkeypatch, tmp_path, {**WANTED})
    _stub_run(monkeypatch, rc=0)
    _html(tmp_path)
    (tmp_path / "build" / "documents.log").write_text("Failed to generate image: d2 failed: err\n", encoding="utf-8")

    # act
    with pytest.raises(SystemExit):
        docs_cmd.render()

    # assert
    assert "Failed to generate image: d2 failed: err" in "".join(capsys.readouterr())


# --- which uid the container runs as (si#78) -------------------------------------------------------------


#: A uid that is not root and not this machine's, used wherever a test needs A caller rather than THE
#: caller. Any value does; what matters is that the test states it.
CALLER = (4242, 4242)


def _as(monkeypatch, uid: int, gid: int, unwritable=()) -> None:
    """Pin WHO this process is and WHAT it may write, for the duration of one test.

    si#261. These two facts used to arrive from the machine, and three checks in this file were therefore
    decided by it: `docker.user_args` reads `os.getuid()`, and `_unwritable` asks `os.access(..., W_OK)`
    with the real uid. Run as root the second answers "yes" to everything, so the blocked branch was
    unreachable and the caller branch always produced `0:0` - and the assertion `"0:0" not in argv` was
    really `os.getuid() != 0`, an assertion about the machine wearing the costume of one about the code.

    They were green on `ubuntu-latest` and red on every developer machine that runs as root, which was
    carried for months as a footnote. Moving CI to a self-hosted runner - an LXC where the job is root -
    made the footnote a failure and took away the one environment in which they could pass.

    THE POINT IS NOT THAT THEY NOW PASS AS ROOT. It is that both cases are assertable on either machine:
    a non-root caller gets its own uid, a root caller gets root, and the blocked branch is reached
    because the test says the tree is blocked rather than because the machine happens to agree.

    `conftest.py`'s `_this_suite_runs_as_if_on_a_host` does exactly this for two other ambient facts, and
    for the same stated reason: a unit test of an argv builder must not depend on the machine it runs on.
    """
    monkeypatch.setattr(os, "getuid", lambda: uid)
    monkeypatch.setattr(os, "getgid", lambda: gid)
    # si#319 added a SECOND question beside writability - does the caller own it - and this helper has to
    # pin that one too, for the reason it pins the first: the tree on disk belongs to whoever runs the
    # suite, while `uid` above says the caller is somebody else, so the real answer would be "owned by
    # nobody here" in every test and the blocked branch would be reached because of the machine again.
    # The declaration is `unwritable`: what this test says the caller cannot use, it cannot use.
    monkeypatch.setattr(docs_cmd.docker, "not_owned", lambda tops: list(unwritable or []))
    if unwritable:
        refused = {str(path) for path in unwritable}
        real = os.access

        def access(path, mode, **kwargs):
            # DELEGATES for everything else, so the pin is a statement about these paths and not a
            # second, cruder filesystem that the rest of the test would then be running against.
            if mode == os.W_OK and str(path) in refused:
                return False
            return real(path, mode, **kwargs)

        monkeypatch.setattr(os, "access", access)


def _blocked(path):
    """A directory the render must treat as unwritable. Created for real - `_unwritable` walks, and a
    path that is not there is skipped before its mode is ever consulted - and named to `_as`, which is
    what makes the answer the same on a root machine and a non-root one."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_render_runs_the_container_as_the_caller_when_the_tree_is_the_callers(monkeypatch, tmp_path):
    # arrange: WHO the caller is, said here rather than inherited (si#261) - the assertion below is about
    # the container matching the caller, and on a root machine "the caller" and "root" are the same value
    _as(monkeypatch, *CALLER)
    # the ordinary case - a product whose own build runs `--user`, so nothing under the tree is
    # root-owned. `--user 0:0` here is what made `build docs` followed by `build jar` rc 1 with
    # `Cannot create directory '/work/.gradle/8.14.3/fileHashes'` (si#78)
    _register(monkeypatch, tmp_path, {**WANTED})
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert: the caller's own uid, and specifically NOT root - the second half is the assertion, because
    # a fix that merely stopped SAYING 0:0 while still running as root would pass the first
    argv = seen[0]
    assert argv[argv.index("--user") + 1] == f"{CALLER[0]}:{CALLER[1]}", (
        "the container has to run as the caller, and the caller is the one this test named")
    assert "0:0" not in argv, "a tree the caller owns must not send the render to root"


def test_a_caller_who_IS_root_gets_a_container_that_runs_as_root(monkeypatch, tmp_path):
    """The case that could never be written before, and it is the one this machine has.

    `docker.user_args` runs the container AS THE CALLER. When the caller is root, root is the right
    answer - the mount is root's, and handing the container some other uid would hit the very
    AccessDeniedException the module head measured. What was wrong was never this behaviour; it was that
    three checks asserted `"0:0" not in argv` while reading the uid out of the process, so on a root
    machine they were asserting that the machine was not the machine.

    Stating the caller separates the two questions. "Does the container match the caller" is about the
    code and is asserted here. "Is this caller root" is about the machine and is no longer asserted at
    all.
    """
    # arrange
    _as(monkeypatch, 0, 0)
    _register(monkeypatch, tmp_path, {**WANTED})
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert
    argv = seen[0]
    assert argv[argv.index("--user") + 1] == "0:0"


def test_the_warning_names_the_caller_that_cannot_write_rather_than_whoever_ran_the_suite(
        monkeypatch, tmp_path, capsys):
    """The other half of the same ambient read. The sentence says "cannot be written by uid N", and N
    came from `os.getuid()` - so the message a person sees depended on who ran the test rather than on
    who the render decided it was."""
    # arrange
    _register(monkeypatch, tmp_path, {**WANTED})
    _as(monkeypatch, *CALLER, unwritable=[_blocked(tmp_path / docs_cmd.GRADLE_STATE / "8.1.1")])
    _stub_run(monkeypatch, rc=0)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert
    assert f"uid {CALLER[0]}" in capsys.readouterr().out


def test_render_leaves_nothing_the_caller_cannot_delete_when_it_ran_as_the_caller(monkeypatch, tmp_path):
    # arrange: the same run, asserted from the consumer's side. `docker.user_args` is the kernel's one
    # rule about a container writing into a bind mount, and this render used to be its only exception
    _register(monkeypatch, tmp_path, {**WANTED})
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert
    assert [a for a in seen[0] if a == "--user"] == ["--user"]
    assert docker.user_args() == ["--user", seen[0][seen[0].index("--user") + 1]]


def test_render_falls_back_to_root_when_the_tree_it_must_write_is_not_writable(monkeypatch, tmp_path):
    # arrange: netctl's case, unchanged - its `gradle_argv` passes no `--user`, so its containerised gradle
    # runs as root and leaves `.gradle/` root-owned. Measured against docToolchain v3.5.0: the same render
    # as the caller dies with `Could not update /project/.gradle/8.1.1/fileChanges/last-build.bin`, as root
    # it is rc 0
    _register(monkeypatch, tmp_path, {**WANTED})
    # si#261, and this one PASSED AS ROOT FOR THE WRONG REASON: `os.access` answers yes to root whatever
    # the mode, so the fallback never fired and `0:0` came out because the CALLER was root. The assertion
    # was right and the path to it was not. Stated, it is the fallback that produces root - on any machine.
    _as(monkeypatch, *CALLER, unwritable=[_blocked(tmp_path / docs_cmd.GRADLE_STATE)])
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert
    argv = seen[0]
    assert argv[argv.index("--user") + 1] == "0:0"


def test_render_falls_back_to_root_for_an_unwritable_directory_below_the_tree(monkeypatch, tmp_path):
    # arrange: the MIXED tree, which is the one a real checkout carries after one root render and one
    # `--user` build: `.gradle/` belongs to the caller, `.gradle/8.1.1/` below it belongs to root. A check
    # that stats only the two tops calls this writable and hands the render a uid that dies on its first
    # bookkeeping write
    _register(monkeypatch, tmp_path, {**WANTED})
    # si#261: the same ambient read, one level deeper - and the walk is the point of this test, so the
    # unwritable entry has to be the deep one and nothing above it.
    _as(monkeypatch, *CALLER,
        unwritable=[_blocked(tmp_path / docs_cmd.GRADLE_STATE / "8.1.1" / "fileHashes")])
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert
    argv = seen[0]
    assert argv[argv.index("--user") + 1] == "0:0"


def test_a_venv_link_to_a_root_owned_interpreter_is_not_unusable(monkeypatch, tmp_path):
    """si#1068: `test:suite` over directories builds its venv under `build/`, and `bin/python` links to the host's
    interpreter, which root owns. Measured as uid 1001 against `/usr/bin/python3.13`:
    `os.access(link, W_OK)` is False (it asks about the TARGET), `os.access(link, W_OK,
    follow_symlinks=False)` is True. The link is the caller's to replace or remove; the interpreter is not
    in the tree at all. A render after `test:suite` over directories in one job took the first answer and ran as root.

    The pin below is that measurement, not a guess: run as root, `os.access` says yes to everything and
    the case would be unreachable (si#261)."""
    # arrange: a tree the caller owns, holding a link whose target it cannot write
    link = tmp_path / "build" / "venvs" / "unit" / "req.txt" / "bin" / "python"
    link.parent.mkdir(parents=True)
    target = tmp_path / "interp" / "python3"
    target.parent.mkdir()
    target.touch()
    link.symlink_to(target)
    real = os.access

    def access(path, mode, *, follow_symlinks=True, **kwargs):
        if mode == os.W_OK and follow_symlinks and os.path.realpath(path) == os.path.realpath(target):
            return False
        return real(path, mode, follow_symlinks=follow_symlinks, **kwargs)

    monkeypatch.setattr(os, "access", access)
    assert not os.access(link, os.W_OK)          # the pin answers like the measured runner

    # act / assert
    assert docs_cmd._unusable(tmp_path) == []


def test_a_written_top_that_is_a_link_is_judged_by_where_it_points(monkeypatch, tmp_path):
    """The other side of si#1068: `build` is a bind source, docker resolves a linked bind source, and the
    render writes into the target. A link to a directory the caller cannot write must still decide the
    render's uid, even though links BELOW the tops are not asked."""
    # arrange: `build` is the caller's link to a directory the caller cannot write
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    top = tmp_path / "build"
    top.symlink_to(elsewhere, target_is_directory=True)
    real = os.access

    def access(path, mode, *, follow_symlinks=True, **kwargs):
        if mode == os.W_OK and follow_symlinks and os.path.realpath(path) == os.path.realpath(elsewhere):
            return False
        return real(path, mode, follow_symlinks=follow_symlinks, **kwargs)

    monkeypatch.setattr(os, "access", access)

    # act / assert
    assert top in docs_cmd._unusable(tmp_path)


def _ownership_follows_the_tops(monkeypatch, blocked):
    """`_as` answers `not_owned` for ANY tops; these two tests are about WHICH tops are asked, so the
    answer is restricted to the blocked paths that sit under a top actually handed over."""
    def not_owned(tops):
        tops = list(tops)
        return [b for b in blocked if any(b == t or t in b.parents for t in tops)]
    monkeypatch.setattr(docs_cmd.docker, "not_owned", not_owned)


def test_a_templated_render_inspects_the_output_tree_it_writes(monkeypatch, tmp_path):
    # arrange: a templated product with `output: dist` writes `dist/docs`; an unwritable `dist/` must decide
    # the uid even though `build/` is fine
    _register(monkeypatch, tmp_path, {**WANTED, "output": "dist",
                                      "layout": {"template": 1}})
    _as(monkeypatch, *CALLER, unwritable=[_blocked(tmp_path / "dist")])
    _ownership_follows_the_tops(monkeypatch, [tmp_path / "dist"])
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    out = tmp_path / "dist" / "docs" / "html5"
    out.mkdir(parents=True, exist_ok=True)
    (out / "a.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "dist" / "documents.log").write_text("", encoding="utf-8")

    # act
    docs_cmd.render()

    # assert
    argv = seen[0]
    assert argv[argv.index("--user") + 1] == "0:0", "a blocked dist/ must force root for a templated product"


def test_an_untemplated_render_ignores_a_blocked_output_dir_it_does_not_write(monkeypatch, tmp_path):
    # arrange: the twin - without the marker the render writes build/docToolchain whatever `output:` says
    _register(monkeypatch, tmp_path, {**WANTED, "output": "dist"})
    _as(monkeypatch, *CALLER, unwritable=[_blocked(tmp_path / "dist")])
    _ownership_follows_the_tops(monkeypatch, [tmp_path / "dist"])
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert
    assert "0:0" not in seen[0], "an untemplated render must keep inspecting build/ only"


def test_render_says_which_path_forced_it_to_run_as_root(monkeypatch, tmp_path, capsys):
    # arrange: the half si#78 asked for independently of the uid decision - a render that leaves a tree the
    # product's own build cannot write should say so, instead of letting gradle say it two commands later
    _register(monkeypatch, tmp_path, {**WANTED})
    # si#261: the tree is unwritable because this test says so. Permission bits alone said nothing to a
    # root caller, so this branch was unreachable on exactly the machines where it matters most.
    _as(monkeypatch, *CALLER, unwritable=[_blocked(tmp_path / docs_cmd.GRADLE_STATE / "8.1.1")])
    _stub_run(monkeypatch, rc=0)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert: the offending path, the consequence in the words gradle will use, and the way out
    said = capsys.readouterr().out
    assert str(docs_cmd.GRADLE_STATE / "8.1.1") in said
    assert "root-owned" in said
    assert "Cannot create directory" in said
    assert "root shell" in said


def test_render_does_not_run_as_root_merely_because_the_written_paths_exist(monkeypatch, tmp_path):
    # arrange: existence is not the question - ownership is. A check keyed on "has this tree been built
    # before" would send every second run back to root and rebuild the defect
    _as(monkeypatch, *CALLER)
    _register(monkeypatch, tmp_path, {**WANTED})
    for rel in docs_cmd.WRITTEN_PATHS:
        (tmp_path / rel / "deep" / "deeper").mkdir(parents=True)
        (tmp_path / rel / "deep" / "a-file").write_text("x", encoding="utf-8")
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert
    assert "0:0" not in seen[0]


def test_render_names_the_uid_it_ran_as_when_the_container_fails(monkeypatch, tmp_path, capsys):
    # arrange: with two branches, WHICH one ran is part of the cause - a permission message from the
    # caller branch means something entirely different from one out of the root branch
    _register(monkeypatch, tmp_path, {**WANTED})
    _stub_run(monkeypatch, rc=1)

    # act
    with pytest.raises(SystemExit):
        docs_cmd.render()

    # assert
    assert f"as {os.getuid()}:{os.getgid()}" in capsys.readouterr().err


# --- the two failures ------------------------------------------------------------------------------------


def test_render_dies_when_the_container_reports_a_failure(monkeypatch, tmp_path):
    # arrange
    _register(monkeypatch, tmp_path, {**WANTED})
    _stub_run(monkeypatch, rc=1)

    # act / assert
    with pytest.raises(SystemExit):
        docs_cmd.render()


def test_render_dies_when_a_green_run_produced_no_html(monkeypatch, tmp_path):
    # arrange: docToolchain reports a config naming a missing file as a WARNING, so a stale path after a
    # directory move exits 0 with an empty tree (netctl#548) - the case this check exists for
    _register(monkeypatch, tmp_path, {**WANTED})
    _stub_run(monkeypatch, rc=0)

    # act / assert
    with pytest.raises(SystemExit):
        docs_cmd.render()


def test_render_falls_back_to_root_when_the_tree_is_writable_but_not_the_callers(monkeypatch, tmp_path):
    """si#319: si#78's question was `os.access(W_OK)` - CAN I WRITE HERE - and that is the wrong one for a
    tool that chmods. gradle sets mode 700 on its own daemon directory every run, and POSIX allows chmod
    only to the owner, so a directory at 777 belonging to somebody else is writable by everyone and
    chmod-able by no-one else. Measured as a non-owner: `os.access` True, writing a file fine,
    `chmod 700` -> `Operation not permitted`, which is where a consumer's build died.

    So this tree - fully writable, wholly somebody else's - used to get the caller's uid and a render that
    dies one bookkeeping write in. It now takes the same root fallback an unwritable tree does.
    """
    # arrange: everything writable, nothing ours
    _register(monkeypatch, tmp_path, {**WANTED})
    (tmp_path / docs_cmd.GRADLE_STATE / "8.1.1").mkdir(parents=True)
    monkeypatch.setattr(docs_cmd.docker.os, "getuid",
                        lambda: (tmp_path / docs_cmd.GRADLE_STATE).stat().st_uid + 1)
    seen = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert
    argv = seen[0]
    assert argv[argv.index("--user") + 1] == "0:0"


# --- si#412: the render container is named, labelled, and removed on interrupt --------------------------

def _interrupting(seen: list):
    """A `run` that records the line and is interrupted while the client runs."""
    def fake(argv, **kwargs):
        seen.append(list(argv))
        raise KeyboardInterrupt
    return fake


def test_the_render_container_is_named_and_labelled(monkeypatch, tmp_path):
    # arrange
    _register(monkeypatch, tmp_path, {**WANTED})
    seen: list = []
    _stub_run(monkeypatch, rc=0, seen=seen)
    _html(tmp_path)

    # act
    docs_cmd.render()

    # assert
    lifecycle_name(seen[0], "sample")


def test_an_interrupted_render_removes_the_container_it_named(monkeypatch, tmp_path, removals):
    # arrange
    _register(monkeypatch, tmp_path, {**WANTED})
    seen: list = []
    monkeypatch.setattr(docs_cmd, "run", _interrupting(seen))

    # act
    with pytest.raises(KeyboardInterrupt):
        docs_cmd.render()

    # assert
    assert removals == [lifecycle_name(seen[0], "sample")]
