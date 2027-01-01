"""si#1450: the rule of test_firnscreen.py for `firn projects run`, the logs it writes, and the Gradle build of a product's own
firn. The shapes are measured on firn v0.32.0 and firn-builder v0.28.1; SECRET stands wherever a library is quoted."""
import types

import pytest

from simplon.kernel.run import Result
from simplon.manifest import modelfiles
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import firngen, firnprojects, firnscreen

LIB, CTX = "../../opt/lib/model/l.firn", types.SimpleNamespace(command_path="x")
THEIRS = f"error[E200]: cannot resolve 'SECRET'\n --> {LIB}:5:33\n  |\n5 |   range = SECRET\n  |           ^^^^^^ SECRET\n  |\n"
OURS = "error[E200]: cannot resolve 'Nope'\n --> model/a.firn:4:22\n  |\n4 | x = Nope\n  |     ^^^^\n  |\n"
#: firn shows the last 20 lines of a log, so the first ones may belong to a diagnostic whose head is cut off.
CUT = "  |\n5 |   range = SECRET\n  |           ^^^^^^ SECRET\n  |\n"


def _tail(text):
    return "".join(f"    | {line}" for line in text.splitlines(keepends=True))


def _failed(folder, text, step="validate"):
    return (f"FAILED   {folder}  E530: {step} with firn exited 1 (MODEL_ERROR); log: {folder}/build/firn/projects/{step}.log\n"
            + _tail(text))


END = "skipped  c  E531: not run, because its dependency b did not pass\n2 projects: 0 passed, 1 failed, 1 skipped, in 0.0 s (jobs 4, from the cores)\n"


@pytest.fixture
def product(tmp_path, monkeypatch):
    """`a` builds on /opt/lib of the image, `b` on nothing."""
    for name, more in (("a", '[dependencies]\nlib = { path = "/opt/lib" }\n'), ("b", "")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "firn.toml").write_text(f'name = "{name}"\n{more}')
        (tmp_path / name / "build.gradle").write_text("")
    (tmp_path / "firn-workspace.toml").write_text('projects = ["a", "b"]\n')
    monkeypatch.setattr(context, "_current", ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(firngen.hostpath, "translate", str)
    monkeypatch.setattr(firngen.toolchain, "invocation", lambda *a, **k: (["docker", "run"], "name"))
    for name in ("CI", "GITHUB_ACTIONS", firnscreen.SHOW_ENV):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def _says(monkeypatch, product, rc=8, out="", err="", logs=()):
    """docker as it is: what a run does not capture goes to the terminal."""
    seen = []

    def run_container(argv, name, *, capture=False, timeout=None, shown=None):
        seen.append(capture)
        for folder, step, text in logs:
            log = product / folder / f"build/firn/projects/{step}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(text)
        if capture:
            return Result(rc, out, err)
        print(out + err, end="")
        return Result(rc, "", "")
    monkeypatch.setattr(firngen.docker, "run_container", run_container)
    return seen


@pytest.mark.parametrize("ci", [True, False])
@pytest.mark.parametrize("said", [
    _failed("a", THEIRS), _failed("a", CUT + OURS), _failed("a", "Exception: SECRET\n\tat x.y(SECRET)\n"),
    _failed("a", "> Task :compileJava FAILED\n/opt/lib/A.java:2: error: SECRET\n  SECRET\n  ^\n  symbol: SECRET\n", "binary"),
    "FAILED   a  E107: ../../opt/lib/firn.toml:9:20: SECRET\n", "Exception in thread main: SECRET\n", THEIRS])
@pytest.mark.parametrize("stream", ["out", "err"])
def test_no_library_is_quoted_by_a_run_over_all_projects(product, monkeypatch, capfd, said, stream, ci):
    if ci:
        monkeypatch.setenv("CI", "true")
        monkeypatch.setenv(firnscreen.SHOW_ENV, firnscreen.SHOW)
    _says(monkeypatch, product, **{stream: said + END})
    assert firnprojects.check(CTX, image="i", steps=["validate"]) == 8
    shown = "".join(capfd.readouterr())
    assert "SECRET" not in shown and "not shown" in shown
    assert END in shown


def test_what_is_ours_stays_whole(product, monkeypatch, capfd):
    """Each project's paths are its own: `model/a.firn` is relative to the project."""
    out = _failed("b", OURS) + _failed("a", OURS) + END
    _says(monkeypatch, product, out=out)
    firnprojects.check(CTX, image="i", steps=["validate"])
    shown = capfd.readouterr()
    assert shown.out.endswith(out) and "not shown" not in shown.err


def test_a_log_is_left_without_the_librarys_text_and_is_still_ruled_on(product, monkeypatch):
    """A kept file (W301) is red after the log was cleaned, and the log of a project without such a library is as firn wrote it."""
    kept = THEIRS.replace("error[E200]", "warning[W301]")
    _says(monkeypatch, product, rc=0, logs=[("a", "validate", kept + OURS), ("b", "validate", CUT)])
    assert firnprojects.check(CTX, image="i", steps=["validate"]) == firngen.log_fault(kept, gen=False)[0] != 0
    log = (product / "a/build/firn/projects/validate.log").read_text()
    assert "SECRET" not in log and OURS in log and "warning[W301]" in log
    assert (product / "b/build/firn/projects/validate.log").read_text() == CUT


def test_a_log_is_cleaned_when_the_run_breaks_off(product, monkeypatch):
    def run_container(*a, **k):
        log = product / "a/build/firn/projects/validate.log"
        log.parent.mkdir(parents=True)
        log.write_text(THEIRS)
        raise SystemExit(1)
    monkeypatch.setattr(firngen.docker, "run_container", run_container)
    with pytest.raises(SystemExit):
        firnprojects.check(CTX, image="i", steps=["validate"])
    assert "SECRET" not in (product / "a/build/firn/projects/validate.log").read_text()


JAVAC = "{0}:2: error: cannot find symbol\nclass A {{ int a = {1}; }}\n                  ^\n  symbol:   variable {1}\n  location: class A\n1 error\n"
FAILURE = ("\nFAILURE: Build failed with an exception.\n\n* What went wrong:\nExecution failed for task ':compileJava' (registered "
           "by plugin class 'x').\n> Compilation failed; see the compiler output below.\n")


def test_a_gradle_build_shows_gradles_lines_and_our_java(product, monkeypatch, capfd):
    ours = JAVAC.format(f"{product}/a/src/A.java", "nope")
    out = "> Task :compileJava FAILED\n\n1 actionable task: 1 executed\n"
    _says(monkeypatch, product, rc=1, out=out + "SECRET\n" + THEIRS,
          err=ours + JAVAC.format("/opt/lib/B.java", "SECRET") + FAILURE + "> SECRET went wrong\n\nBUILD FAILED in 4s\n")
    assert firngen.model_binary(CTX, image="i", cwd="a") == 1
    shown = capfd.readouterr()
    assert "SECRET" not in shown.out + shown.err and "not shown" in shown.err + shown.out
    assert out in shown.out and ours in shown.err and FAILURE in shown.err and "BUILD FAILED in 4s" in shown.err


@pytest.mark.parametrize("env, folder", [({}, "b"), ({firnscreen.SHOW_ENV: firnscreen.SHOW}, "a")])
def test_without_such_a_library_and_where_a_person_asks_it_is_shown_as_it_runs(product, monkeypatch, env, folder):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    if folder == "b":
        (product / "a" / "firn.toml").write_text('name = "a"\n')
    seen = _says(monkeypatch, product, rc=1, out=THEIRS)
    firnprojects.check(CTX, image="i", steps=["validate"])
    firngen.model_binary(CTX, image="i", cwd=folder)
    assert seen == [False, False]


def test_the_runs_that_need_no_screen_read_no_library_outside(tmp_path):
    """The kernel's metamodel, which `build:m2-library`, `test:manifest-model`, `support:model-migrate` and the read of a
    delivery model put beside the product's own files, depends on nothing."""
    for name, data in modelfiles.kernel_files().files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(data)
    projects = [at.parent for at in tmp_path.rglob("firn.toml")]
    assert projects
    assert [str(at) for at in projects if firnscreen.builds_on_outside(tmp_path, str(at.relative_to(tmp_path)))] == []
