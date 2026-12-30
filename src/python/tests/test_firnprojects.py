"""si#692: `build:model-projects` and `test:model-projects`, one firn run over every project of the workspace. Docker is
replaced here; test_firnprojects_e2e.py runs the real firn."""
from __future__ import annotations

import types

import pytest
import typer

from simplon import cli
from simplon.kernel.run import Result
from simplon.manifest import catalogue, context, load
from simplon.manifest.context import ProductContext
from simplon.tasks import firngen, firnprojects

CTX = types.SimpleNamespace(command_path="p test projects")
FIRN, BUILDER = "ghcr.io/marcozwyssig/firn:v0.32.0", "ghcr.io/marcozwyssig/firn-builder:v0.28.1"
BOTH = pytest.mark.parametrize("task", [firnprojects.build, firnprojects.check])


#: firn's last line of `gen` (measured on v0.28.1, v0.30.0 and v0.32.0); the other steps' logs are read for warnings only.
CLEAN = ("1 output file: 1 written, 0 unchanged, 0 up to date; 0 deleted, 0 kept; 0 not overwritten, 0 not written, "
         "0 not deleted; 1 template run\n")


@pytest.fixture
def ran(tmp_path, monkeypatch):
    monkeypatch.setattr(context, "_current", ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(firnprojects.hostpath, "translate", str)
    (tmp_path / "firn-workspace.toml").write_text('projects = ["a", "b"]\n')
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    box = types.SimpleNamespace(root=tmp_path, calls=[], result=Result(0, "", ""),
                                logs=dict.fromkeys(("binary", "validate", "verify", "gen", "fmt"), CLEAN))
    monkeypatch.setattr(firnprojects.toolchain, "invocation",
                        lambda where, **kw: box.calls.append(kw) or (["docker", "run"], "name"))

    def run_container(argv, name, *, capture, timeout):
        box.calls[-1].update(capture=capture, timeout=timeout)
        for step, text in box.logs.items():
            for folder in ("a", "b"):
                log = tmp_path / folder / f"build/firn/projects/{step}.log"
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text(text if folder == "b" else CLEAN)
        return box.result
    monkeypatch.setattr(firnprojects.docker, "run_container", run_container)
    return box


@BOTH
def test_the_steps_run_once_over_the_workspace_at_the_root_offline_and_unbuffered(ran, task):
    assert task(CTX, image=FIRN, steps=["verify", "fmt"], jobs=2) == 0
    (call,) = ran.calls
    assert call["argv"] == ["projects", "run", "verify", "fmt", "--jobs", "2"]
    assert (call["workdir"], call["cwd"], call["network"]) == (str(ran.root), None, "none")
    assert (call["capture"], call["timeout"]) == (False, firngen.FIRN_TIMEOUT)


@pytest.mark.parametrize("image, entrypoint", [
    (FIRN, ""), (BUILDER, "firn"), (f"{BUILDER}@sha256:ab", "firn"), ("localhost:5000/firn-builder", "firn"),
    ("localhost:5000/firn", "")])
def test_firn_builder_names_no_entrypoint_so_the_task_does(ran, image, entrypoint):
    firnprojects.check(CTX, image=image, steps=["validate"])
    assert ran.calls[0]["entrypoint"] == entrypoint


@pytest.mark.parametrize("rc, named", [(8, "PROJECT_FAILED"), (3, "E529"), (2, "v0.17.0"), (125, "docker's")])
@BOTH
def test_every_red_passes_through_and_is_named(ran, capsys, task, rc, named):
    ran.result = Result(rc, "", "")
    assert task(CTX, image=FIRN, steps=["validate"]) == rc
    assert named in capsys.readouterr().err


@BOTH
@pytest.mark.parametrize("given, said", [
    ({"steps": None}, "names no step"), ({"steps": []}, "names no step"), ({"steps": ["validate", "nope"]}, "'nope' is no step"),
    ({"steps": ["validate"], "jobs": -1}, "is no bound"), ({"steps": ["validate"], "timeout": 0}, "is no limit")])
def test_what_says_nothing_is_red_before_anything_runs(ran, capsys, task, given, said):
    assert task(CTX, image=FIRN, **given) == 1
    assert ran.calls == [] and said in capsys.readouterr().err


def test_a_test_does_not_write_what_it_judges(ran, capsys):
    assert firnprojects.check(CTX, image=FIRN, steps=["gen", "verify"]) == 1
    assert ran.calls == [] and "place `build:model-projects`" in capsys.readouterr().err
    assert firnprojects.build(CTX, image=FIRN, steps=["gen"]) == 0


def test_a_binary_step_that_would_build_nothing_is_red_and_one_that_builds_something_runs(ran, capsys):
    assert firnprojects.build(CTX, image=BUILDER, steps=["binary", "gen"]) == 1
    assert ran.calls == [] and "would build nothing" in capsys.readouterr().err
    (ran.root / "a/build.gradle.kts").write_text("")
    assert firnprojects.build(CTX, image=BUILDER, steps=["binary", "gen"]) == 0


def test_without_a_workspace_file_firn_says_so(ran):
    # E529, rc 3: the kernel does not decide it a second time
    (ran.root / "firn-workspace.toml").unlink()
    ran.result = Result(3, "", "")
    assert firnprojects.build(CTX, image=BUILDER, steps=["binary"]) == 3


def test_a_run_past_its_limit_has_no_verdict(ran, capsys):
    ran.result = Result(-9, "", "", timed_out=True)
    assert firnprojects.check(CTX, image=FIRN, steps=["validate"], timeout=7) == 1
    err = capsys.readouterr().err
    assert "did not finish within 7 s" in err and "firn exited" not in err


# --- what firn passes and `build:model` does not ---------------------------------------------------------------------

W105 = "warning[W105]: the templates entry 'Nope' of target 'out' matches no template; nothing runs for it\n  --> firn.toml:7:19\n"
NOTHING = CLEAN.replace("1 output file: 1 written", "0 output files: 0 written")


@pytest.mark.parametrize("log, rc, said", [
    (W105 + CLEAN, 1, "names no template"),
    (CLEAN.replace("0 kept", "1 kept") + "warning[W301]: no template produces 'out/one.py' any more\n", 4, "W301"),
    (CLEAN.replace("0 kept", "1 kept"), 4, "kept 1 file"),
    ("warning[W300]: a region at the end\n" + CLEAN, 4, "W300"),
    (NOTHING, 1, "generated nothing"),
    ("something else\n", 1, "cannot be read"),
], ids=["W105", "W301", "kept-alone", "W300", "no-file", "no-count"])
def test_a_gen_firn_passes_and_build_model_refuses_is_red_by_project(ran, capsys, log, rc, said):
    ran.logs["gen"] = log
    assert firnprojects.build(CTX, image=FIRN, steps=["gen"]) == rc
    err = capsys.readouterr().err
    assert said in err and "b: gen" in err and "a: gen" not in err, err


def test_a_project_that_selects_no_template_is_green(ran):
    ran.logs["gen"] = NOTHING.replace("1 template run", "0 templates run")
    assert firnprojects.build(CTX, image=FIRN, steps=["gen"]) == 0


@pytest.mark.parametrize("step", ["validate", "verify", "fmt"])
def test_a_templates_entry_that_matches_nothing_is_red_in_a_check_too(ran, capsys, step):
    ran.logs[step] = W105
    assert firnprojects.check(CTX, image=FIRN, steps=[step]) == 1
    assert f"b: {step}" in capsys.readouterr().err


def test_a_log_that_is_not_there_is_red_and_an_earlier_runs_is_not_read(ran, capsys):
    # arrange: a run before this one left the logs
    assert firnprojects.check(CTX, image=FIRN, steps=["validate"]) == 0
    ran.logs = {}

    # act / assert
    assert firnprojects.check(CTX, image=FIRN, steps=["validate"]) == 1
    assert "cannot be read" in capsys.readouterr().err


@pytest.mark.parametrize("task", ["test:model-projects", "build:model-projects"])
def test_a_step_written_as_a_text_is_refused_before_a_command_runs_with_the_list_to_write(task):
    # the kernel's one rule for a list (si#1347), held where every start puts the command line together
    area = task.partition(":")[0]
    text = (f'product: p\nwords: 2\nci: {{ {area}: {{ tasks: {{ every: {{ command: "{task}", '
            'with: { image: "x:1", steps: verify } } } } }\n')
    loaded = load.load(text, catalogue=catalogue.load())
    with pytest.raises(ValueError, match=rf"{area} every.*takes a list there - write `steps: \[verify\]`"):
        cli.assemble(typer.Typer(), loaded, product="p", step_context=lambda *a, **k: None)
