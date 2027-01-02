"""si#344 C.4: what the generated workflow says when an artifact crosses a job boundary (spec C.6).

AAA; the name states the behaviour under test. The tar lines are run for real: they are what crosses, and a
claim about them that was never executed is not yet a claim.
"""
import io
import os
import stat
import subprocess
import tarfile
import textwrap

import pytest
import yaml

from simplon.manifest import artifactsection, catalogue as catalogue_mod, load as manifest_mod
from simplon.tasks import cipipeline, workflowgen, workflows

import ownmanifest
from conftest import ROOT

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

TEXT = """
product: demo
words: 2
artifacts:
  app: { kind: image, registry: ghcr.io/o, repository: app, dockerfile: Dockerfile, context: . }
  app-checked: { kind: test-result, path: build/test/app.json }
ci:
  build:
    tasks:
      image: { command: "build:image", produces: { image: app } }
  test:
    tasks:
      image: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked } }
  release:
    tasks:
      push-image: { command: "release:image", consumes: { image: app, evidence: [app-checked] } }
"""

LOADED = manifest_mod.load(TEXT, catalogue=catalogue_mod.load(), manifest_path="demo.yaml")
ARTIFACTS = artifactsection.declared(yaml.safe_load(TEXT))

SPLIT = """
workflows:
  ci:
    exception: "a test fixture"
    on: [push]
    jobs:
      test:
        runs-on: ubuntu-latest
        steps:
          - command: build image
          - command: test image
      release:
        runs-on: ubuntu-latest
        steps:
          - command: build image
          - command: release push-image
"""


def _render(body, key="ci"):
    picked = next(w for w in workflowgen.parse(yaml.safe_load(textwrap.dedent(body))) if w.key == key)
    return workflowgen.render(picked, manifest=LOADED, product="demo", source="demo.yaml", artifacts=ARTIFACTS)


def _steps(doc, job):
    """The job's steps after si#756's reap, which every generated job starts with (`test_workflow_reap.py`)."""
    return [step for step in doc["jobs"][job]["steps"] if step.get("name") not in workflowgen.KERNEL_STEP_NAMES]


def test_the_producing_job_archives_and_uploads_after_its_producing_step():
    # act
    doc = yaml.safe_load(_render(SPLIT))

    # assert: checkout, build image, test image, tar, upload
    steps = _steps(doc, "test")
    assert steps[2]["run"] == "exec ./demo.sh test image"
    assert steps[3]["run"] == 'tar -cf "${{ runner.temp }}/simplon-handoff-app-checked.tar" build/test/app.json'
    assert steps[4] == {"uses": workflowgen.UPLOAD_ACTION,
                        "with": {"name": "app-checked",
                                 "path": "${{ runner.temp }}/simplon-handoff-app-checked.tar",
                                 "if-no-files-found": "error",
                                 "retention-days": workflowgen.HANDOFF_RETENTION_DAYS, "overwrite": True}}


@pytest.mark.parametrize("first, second, crosses", [
    ("${{ !inputs.dry_run }}", None, "${{ !inputs.dry_run }}"),
    ("${{ inputs.dry_run }}", None, "${{ inputs.dry_run }}"),
    ("${{ inputs.dry_run }}", "${{ !inputs.dry_run }}", None),      # one of the two always produces it
    ("${{ !inputs.dry_run }}", "", None),                           # a step that always runs produces it too
    ("${{ steps.newest.outputs.newest == 'true' }}", None, None),   # no other job can evaluate it
])
def test_a_handoff_runs_when_its_producer_does(first, second, crosses):
    # arrange (si#1300)
    def step(when):
        return {"command": "test image", **({"if": when} if when else {})}
    body = yaml.safe_load(SPLIT)
    body["workflows"]["ci"]["jobs"]["test"]["steps"][1:] = [step(first), *([] if second is None else [step(second)])]
    picked = next(w for w in workflowgen.parse(body) if w.key == "ci")

    # act
    jobs = yaml.safe_load(workflowgen.render(picked, manifest=LOADED, product="demo", source="demo.yaml",
                                             artifacts=ARTIFACTS))["jobs"]

    # assert: the archive, the upload, the download and the unpacking, all four alike
    crossing = [s for job in ("test", "release") for s in jobs[job]["steps"]
                if "simplon-handoff-app-checked" in str(s) or (s.get("with") or {}).get("name") == "app-checked"]
    assert len(crossing) == 4 and {s.get("if") for s in crossing} == {crosses}


def test_a_handoff_outlives_a_single_job_rerun():
    """si#944: one kernel value for every hand-off, long enough that a red job rerun days later still finds what it
    takes. A day meant a red `homebrew-tap` or `image` job could only be rerun by rebuilding the whole run."""
    # act
    doc = yaml.safe_load(_render(SPLIT))

    # assert
    (upload,) = [step for step in _steps(doc, "test") if step.get("uses") == workflowgen.UPLOAD_ACTION]
    assert upload["with"]["retention-days"] == 7


@pytest.mark.parametrize("dry_run, kept", [
    ({"type": "boolean"}, "${{ inputs.dry_run && 1 || 7 }}"),
    ({"type": "string"}, 7),        # the text `false` is true to GitHub, so a real run would lose its archives
    (None, 7)])
def test_a_dry_runs_handoff_is_kept_one_day(dry_run, kept):
    """si#1382: nothing of a rehearsal is finished later, and its archives fill the account's quota like a release's."""
    # arrange
    body = yaml.safe_load(SPLIT)
    body["workflows"]["ci"].pop(True)  # YAML 1.1 reads the bare `on:` as a boolean
    body["workflows"]["ci"]["on"] = {"workflow_dispatch": {"inputs": {"dry_run": dry_run} if dry_run else {}}}
    picked = next(w for w in workflowgen.parse(body) if w.key == "ci")

    # act
    doc = yaml.safe_load(workflowgen.render(picked, manifest=LOADED, product="demo", source="demo.yaml",
                                            artifacts=ARTIFACTS))

    # assert
    (upload,) = [step for step in _steps(doc, "test") if step.get("uses") == workflowgen.UPLOAD_ACTION]
    assert upload["with"]["retention-days"] == kept


def test_the_consuming_job_needs_the_producer_and_downloads_before_its_first_step():
    """si#789: before the job's first step, not its first consuming one - a verbatim step reads a handed-over file
    too, and the hand-off cannot see which (simplon's `publish` checks and uploads `dist` before any command
    consumes it)."""
    # act
    doc = yaml.safe_load(_render(SPLIT))

    # assert: checkout, download, untar, build image, push
    job = doc["jobs"]["release"]
    assert job["needs"] == "test"
    steps = _steps(doc, "release")
    assert steps[1] == {"uses": workflowgen.DOWNLOAD_ACTION,
                        "with": {"name": "app-checked", "path": "${{ runner.temp }}/simplon-received-app-checked"}}
    assert steps[2] == {"name": "Take app-checked into the checkout", "shell": "bash",
                        "env": {"HANDOFF_FROM": "simplon-received-app-checked",
                                "HANDOFF_ARCHIVE": "simplon-handoff-app-checked.tar",
                                "HANDOFF_PATH": "build/test/app.json"},
                        "run": workflowgen.UNPACK_SCRIPT + "\n"}
    assert steps[3]["run"] == "exec ./demo.sh build image"
    assert steps[4]["run"] == "exec ./demo.sh release push-image"


def test_the_file_says_why_the_kernel_wrote_the_handoff_steps():
    # act
    text = _render(SPLIT)

    # assert
    assert "upload-artifact drops file permissions" in text


def test_a_declared_needs_is_kept_first_and_not_repeated():
    # arrange: `release` already waits for a `lint` job of its own, and for `test`
    body = SPLIT.replace("      release:\n        runs-on: ubuntu-latest\n",
                         "      release:\n        runs-on: ubuntu-latest\n        needs: [lint, test]\n") + """\
      lint:
        runs-on: ubuntu-latest
        steps:
          - run: echo lint
"""

    # act
    doc = yaml.safe_load(_render(body))

    # assert
    assert doc["jobs"]["release"]["needs"] == ["lint", "test"]


def test_a_declared_needs_string_becomes_a_list_when_the_handoff_adds_a_job():
    # arrange
    body = SPLIT.replace("      release:\n        runs-on: ubuntu-latest\n",
                         "      release:\n        runs-on: ubuntu-latest\n        needs: lint\n") + """\
      lint:
        runs-on: ubuntu-latest
        steps:
          - run: echo lint
"""

    # act
    doc = yaml.safe_load(_render(body))

    # assert
    assert doc["jobs"]["release"]["needs"] == ["lint", "test"]


def test_a_workflow_with_no_edge_across_jobs_renders_as_it_did():
    # arrange: one job runs the whole chain
    body = """
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          all:
            runs-on: ubuntu-latest
            steps:
              - command: build image
              - command: test image
              - command: release push-image
    """

    # act
    text = _render(body)

    # assert
    assert "upload-artifact" not in text and "download-artifact" not in text
    assert "needs" not in yaml.safe_load(text)["jobs"]["all"]


def test_an_aggregate_step_hands_over_what_its_leaves_produce():
    # arrange: an aggregate over the test leaf, run in the test job
    text = TEXT.replace("  test:\n    tasks:\n",
                        "  test:\n    tasks:\n      all: { depends_on: [check], help: \"Every test.\" }\n"
                        ).replace("      image: { command: \"test:image\"", "      check: { command: \"test:image\"")
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="demo.yaml")
    body = SPLIT.replace("- command: test image", "- command: test all")
    picked = next(w for w in workflowgen.parse(yaml.safe_load(textwrap.dedent(body))) if w.key == "ci")

    # act
    doc = yaml.safe_load(workflowgen.render(picked, manifest=loaded, product="demo", source="demo.yaml",
                                            artifacts=artifactsection.declared(yaml.safe_load(text))))

    # assert
    assert _steps(doc, "test")[4]["with"]["name"] == "app-checked"


def test_a_refusal_stops_generation_and_names_the_workflow():
    # arrange: the release job runs the push and nothing writes its evidence
    body = """
    workflows:
      release:
        exception: "a test fixture"
        on: [push]
        jobs:
          image:
            runs-on: ubuntu-latest
            steps:
              - command: build image
              - command: release push-image
    """

    # act / assert
    with pytest.raises(ValueError, match="workflow 'release', job 'image': 'release push-image' consumes "
                                         "'app-checked', and no job in this workflow produces it"):
        _render(body, key="release")


def test_simplons_own_ci_renders_byte_identical_and_hands_over_only_the_wheel(monkeypatch):
    """The derived ci.yml hands one of the product's artifacts across jobs and nothing else: the wheel, from the job `ci`
    to the Python cell of `test wheel` (si#1119, which retired the canary that existed for it, si#639) and to the cells of
    `test installer`, which take the manifest too (si#1458). Another hand-off appearing here would be a job split nobody
    decided."""
    # arrange: with the tests the kernel places, which this file's other tests leave out
    monkeypatch.undo()
    loaded = ownmanifest.loaded()
    data = ownmanifest.document()
    assembled = {w.key: w for w in workflows.assemble(loaded, data, product="simplon", root=ROOT,
                                                      start_image=ownmanifest.START_IMAGE)}

    # act
    rendered = workflowgen.render(assembled["ci"], manifest=loaded, product="simplon", source=ownmanifest.PATH.name,
                                  artifacts=artifactsection.declared(data), reports=workflowgen.report_dir(data))

    # assert
    assert rendered == (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    # the wheel's, the allure report's, the test results of the job `ci`, of the three jobs a Python version has and of the
    # installer's cells for that report (si#1368, si#450), and the manifest for those cells (si#1458): nothing is kept for a
    # release to promote (si#789)
    assert rendered.count("actions/upload-artifact@") == 8
    assert rendered.count("actions/download-artifact@") == 4


def _lines(doc):
    """The tar lines the generator wrote, with `${{ runner.temp }}` replaced the way the runner replaces it."""
    pack = _steps(doc, "test")[3]["run"]
    return pack, _steps(doc, "release")[2]


def _download(step, temp):
    """What the download leaves: the one file the upload took, in the directory the step is given."""
    into = temp / step["env"]["HANDOFF_FROM"]
    into.mkdir()
    (temp / step["env"]["HANDOFF_ARCHIVE"]).rename(into / step["env"]["HANDOFF_ARCHIVE"])


def _sh(line, cwd, temp):
    """A `run:` line as the runner runs it, or a step with `shell: bash` and an `env:`."""
    step = line if isinstance(line, dict) else {"run": line}
    return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c",
                           step["run"].replace("${{ runner.temp }}", str(temp))], cwd=cwd,
                          env={**os.environ, "RUNNER_TEMP": str(temp), **step.get("env", {})},
                          capture_output=True, text=True)


def test_the_handoff_lines_restore_the_path_and_its_mode(tmp_path):
    # arrange: the producing job's checkout holds the result, executable, under its relative path
    pack, unpack = _lines(yaml.safe_load(_render(SPLIT)))
    producer, consumer, temp = tmp_path / "producer", tmp_path / "consumer", tmp_path / "temp"
    for d in (producer, consumer, temp):
        d.mkdir()
    made = producer / "build" / "test" / "app.json"
    made.parent.mkdir(parents=True)
    made.write_text('{"rc": 0}\n', encoding="utf-8")
    made.chmod(0o755)

    # act: pack in the producer, unpack in a fresh consumer checkout
    packed = _sh(pack, producer, temp)
    _download(unpack, temp)
    unpacked = _sh(unpack, consumer, temp)

    # assert
    assert packed.returncode == 0 and unpacked.returncode == 0, packed.stderr + unpacked.stderr
    got = consumer / "build" / "test" / "app.json"
    assert got.read_text(encoding="utf-8") == '{"rc": 0}\n'
    assert stat.S_IMODE(os.stat(got).st_mode) == 0o755


def test_the_handoff_lines_fail_on_a_path_that_was_not_written(tmp_path):
    # arrange: the producer exited 0 and wrote nothing
    pack, _ = _lines(yaml.safe_load(_render(SPLIT)))
    temp = tmp_path / "temp"
    temp.mkdir()

    # act
    packed = _sh(pack, tmp_path, temp)

    # assert
    assert packed.returncode != 0
    assert "build/test/app.json" in packed.stderr


def test_a_job_level_if_on_the_producer_alone_stops_generation():
    # arrange: the test job (the producer) runs only on main; the release job has no `if:`
    body = SPLIT.replace("      test:\n        runs-on", "      test:\n        if: github.ref == 'refs/heads/main'\n        runs-on")

    # act / assert
    with pytest.raises(ValueError, match=r"runs only `if: github.ref == 'refs/heads/main'`, and job 'release' does not"):
        _render(body)


def _render_named(name):
    """`SPLIT` rendered with the handed-over artifact named `name` (YAML-quoted, so any name is one)."""
    import json
    text = TEXT.replace("app-checked", json.dumps(name))
    loaded = manifest_mod.load(text, catalogue=catalogue_mod.load(), manifest_path="demo.yaml")
    picked = next(w for w in workflowgen.parse(yaml.safe_load(textwrap.dedent(SPLIT))) if w.key == "ci")
    return yaml.safe_load(workflowgen.render(picked, manifest=loaded, product="demo", source="demo.yaml",
                                             artifacts=artifactsection.declared(yaml.safe_load(text))))


#: si#1024: names upload-artifact takes that a shell or a glob would not read as written: `$` and a backtick
#: expand inside double quotes, and upload-artifact's `path:` is a glob (@actions/glob, minimatch with `noext`,
#: `nobrace`, `nonegate`, `nocomment` - so `[1]` is a character class, `+(` and `@(` are not patterns).
_ODD_NAMES = ["app+checked", "app@checked", "app checked", "app$HOME", "app`id`", "app[1]", "app'checked", "ä-checked"]


@pytest.mark.parametrize("name", _ODD_NAMES)
def test_an_odd_name_crosses_under_its_own_name_through_an_archive_no_shell_or_glob_reads_into(name):
    # act
    doc = _render_named(name)

    # assert: the artifact keeps the manifest's name; the archive the upload globs for is the one tar writes, and
    # its file name holds nothing a glob or a double-quoted shell word reads as more than itself
    pack, upload = _steps(doc, "test")[3:5]
    download, unpack = _steps(doc, "release")[1:3]
    assert upload["with"]["name"] == name and download["with"]["name"] == name
    archive = upload["with"]["path"]
    assert pack["run"].startswith(f'tar -cf "{archive}" ') 
    filename = archive.removeprefix("${{ runner.temp }}/")
    received = download["with"]["path"].removeprefix("${{ runner.temp }}/")
    assert not set(received) & set('$`"\\[]*?!{}/'), received
    assert unpack["env"]["HANDOFF_FROM"] == received != filename
    assert unpack["env"]["HANDOFF_ARCHIVE"] == filename and unpack["run"] == workflowgen.UNPACK_SCRIPT + "\n"
    assert not set(filename) & set('$`"\\[]*?!{}'), filename


@pytest.mark.parametrize("name", _ODD_NAMES)
def test_an_odd_names_handoff_lines_restore_the_path_in_a_real_shell(tmp_path, name):
    # arrange
    pack, unpack = _lines(_render_named(name))
    producer, consumer, temp = tmp_path / "producer", tmp_path / "consumer", tmp_path / "temp"
    for d in (producer, consumer, temp):
        d.mkdir()
    made = producer / "build" / "test" / "app.json"
    made.parent.mkdir(parents=True)
    made.write_text('{"rc": 0}\n', encoding="utf-8")

    # act
    packed = _sh(pack, producer, temp)
    _download(unpack, temp)
    unpacked = _sh(unpack, consumer, temp)

    # assert: one archive, the one both lines name, and the path restored
    assert packed.returncode == 0 and unpacked.returncode == 0, packed.stderr + unpacked.stderr
    assert len(list(temp.iterdir())) == 1
    assert (consumer / "build" / "test" / "app.json").read_text(encoding="utf-8") == '{"rc": 0}\n'


def test_a_name_of_letters_digits_and_dot_underscore_hyphen_keeps_its_archive_name():
    """si#1024: the archive's file name is the artifact's name wherever that name was safe before, so no
    workflow generated before the narrowing changes a byte."""
    # act
    doc = _render_named("App_1.checked-x")

    # assert
    assert _steps(doc, "test")[4]["with"]["path"] == "${{ runner.temp }}/simplon-handoff-App_1.checked-x.tar"


# --- what the consuming job takes in (si#1311) ---------------------------------------------------------


def _consumer(tmp_path):
    """A consuming checkout with a launcher of its own, and the runner's temp directory."""
    consumer, temp = tmp_path / "consumer", tmp_path / "temp"
    (consumer / ".git" / "hooks").mkdir(parents=True)
    temp.mkdir()
    (consumer / "demo.sh").write_text("the checkout's own\n", encoding="utf-8")
    return consumer, temp


def _step(path):
    return {"run": workflowgen.UNPACK_SCRIPT,
            "env": {"HANDOFF_FROM": "in", "HANDOFF_ARCHIVE": "a.tar", "HANDOFF_PATH": path}}


def _take(tmp_path, members, path="dist", mode=0o755):
    """Run the generated step over an archive of `members` - (name, text) or (name, link target, type) - for an
    artifact declared at `path`. Returns the finished process and the consumer checkout."""
    consumer, temp = _consumer(tmp_path)
    (temp / "in").mkdir()
    with tarfile.open(temp / "in" / "a.tar", "w") as archive:
        for name, value, *kind in members:
            info = tarfile.TarInfo(name)
            if kind:
                info.type, info.linkname = kind[0], value
                archive.addfile(info)
            else:
                info.size, info.mode = len(value), mode
                archive.addfile(info, io.BytesIO(value.encode()))
    done = _sh(_step(path), consumer, temp)
    assert sorted(p.name for p in temp.iterdir()) == ["in"], "the scratch directory was left behind"
    return done, consumer


def test_only_the_declared_path_comes_out_of_an_archive(tmp_path):
    # act: the archive also holds a file where the checkout has one, and one below .git
    done, consumer = _take(tmp_path, [("dist/a.whl", "wheel"), ("demo.sh", "another"), (".git/hooks/x", "another")])

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert (consumer / "dist" / "a.whl").read_text(encoding="utf-8") == "wheel"
    assert (consumer / "demo.sh").read_text(encoding="utf-8") == "the checkout's own\n"
    assert list((consumer / ".git" / "hooks").iterdir()) == []


@pytest.mark.parametrize("members, said", [
    ([("dist", ".", tarfile.SYMTYPE), ("dist/demo.sh", "another")], "leads through a link, dist"),
    ([("dist/a", "x"), ("dist/up", "..", tarfile.SYMTYPE)], "the link dist/up leads out of dist"),
    ([("dist/a", "x"), ("dist/l", "../demo.sh", tarfile.SYMTYPE)], "the link dist/l leads out of dist"),
    ([("dist/a", "x"), ("dist/l", "/etc/hostname", tarfile.SYMTYPE)], "the link dist/l leads out of dist"),
    ([("dist/a", "x"), ("dist/p", "", tarfile.FIFOTYPE)], "no file, directory or link: dist/p"),
    ([("other/a", "x")], "it holds no dist"),
])
def test_an_archive_that_reaches_past_the_declared_path_is_refused(tmp_path, members, said):
    # act
    done, consumer = _take(tmp_path, members)

    # assert: red, said why, and the checkout as it was
    assert done.returncode == 1 and said in done.stdout, done.stdout + done.stderr
    assert (consumer / "demo.sh").read_text(encoding="utf-8") == "the checkout's own\n"
    assert not (consumer / "dist").exists()


def test_a_refusal_is_one_line_whatever_a_name_in_the_archive_holds(tmp_path):
    # act: the runner reads every line that starts with `::` as a command to itself
    done, _ = _take(tmp_path, [("dist/a", "x"), ("dist/l\n::notice::said by the archive", "..", tarfile.SYMTYPE)])

    # assert
    assert done.returncode == 1
    assert [line for line in done.stdout.splitlines() if line.startswith("::")] == done.stdout.splitlines()[-1:]


def test_links_that_stay_inside_the_declared_directory_cross(tmp_path):
    # act: to a file through a directory of its own, to a directory, and to nothing yet
    done, consumer = _take(tmp_path, [("dist/sub/a", "x"), ("dist/l", "sub/../sub/a", tarfile.SYMTYPE),
                                      ("dist/d", "sub", tarfile.SYMTYPE), ("dist/n", "later", tarfile.SYMTYPE)])

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert (consumer / "dist" / "l").read_text(encoding="utf-8") == "x"
    assert os.readlink(consumer / "dist" / "d") == "sub" and os.readlink(consumer / "dist" / "n") == "later"


def test_what_is_taken_in_merges_into_a_directory_that_is_there_and_replaces_a_file(tmp_path):
    # arrange
    consumer, temp = _consumer(tmp_path)
    (consumer / "dist").mkdir()
    (consumer / "dist" / "kept").write_text("kept", encoding="utf-8")
    (consumer / "dist" / "a").write_text("before", encoding="utf-8")
    producer = tmp_path / "producer"
    (producer / "dist").mkdir(parents=True)
    (producer / "dist" / "a").write_text("after", encoding="utf-8")
    (temp / "in").mkdir()
    subprocess.run(["tar", "-cf", str(temp / "in" / "a.tar"), "dist"], cwd=producer, check=True)

    # act
    done = _sh(_step("dist"), consumer, temp)

    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    assert {p.name: p.read_text(encoding="utf-8") for p in (consumer / "dist").iterdir()} == {"kept": "kept", "a": "after"}


def test_a_file_taken_in_runs_as_whoever_starts_it(tmp_path):
    # act: setuid and setgid beside an executable mode
    done, consumer = _take(tmp_path, [("dist/a", "x")], mode=0o6755)

    # assert
    assert done.returncode == 0 and (consumer / "dist" / "a").stat().st_mode & 0o7777 == 0o755


def _more(where):
    (where / "b").write_text("x", encoding="utf-8")


def _nested(where):
    (where / "d").mkdir()


def _none(where):
    (where / "a.tar").unlink()


def _linked(where):
    (where / "a.tar").rename(where.parent / "elsewhere")
    (where / "a.tar").symlink_to("../elsewhere")


@pytest.mark.parametrize("change, said", [(_more, "more than that one file"), (_nested, "more than that one file"),
                                          (_none, "no such file"), (_linked, "no such file")])
def test_a_download_that_is_not_the_one_expected_archive_is_refused(tmp_path, change, said):
    # arrange
    consumer, temp = _consumer(tmp_path)
    (temp / "in").mkdir()
    (tmp_path / "dist").mkdir()
    subprocess.run(["tar", "-cf", str(temp / "in" / "a.tar"), "dist"], cwd=tmp_path, check=True)
    change(temp / "in")

    # act
    done = _sh(_step("dist"), consumer, temp)

    # assert
    assert done.returncode == 1 and said in done.stdout and not (consumer / "dist").exists()


def test_every_artifact_is_downloaded_into_a_directory_of_its_own():
    """si#1311: at v8.0.2. Read another version's bundle before this line is changed."""
    assert workflowgen.DOWNLOAD_ACTION == "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"
    seen = 0
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            fetched = [step for step in job.get("steps", ())
                       if str(step.get("uses", "")).startswith("actions/download-artifact@")]
            seen += len(fetched)
            where = [step["with"]["path"] for step in fetched]
            assert all(step["uses"] == workflowgen.DOWNLOAD_ACTION for step in fetched), f"{path.name}: {name}"
            assert len(set(where)) == len(where) and all(
                "/" in each.removeprefix("${{ runner.temp }}") for each in where), f"{path.name}: {name}"
    assert seen


def test_every_job_that_takes_an_artifact_in_does_it_through_the_one_step():
    """No generated workflow of this repository unpacks an archive in any other line."""
    seen = 0
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
            for step in job.get("steps", ()):
                if "tar -xf" in step.get("run", ""):
                    seen += 1
                    assert step["run"] == workflowgen.UNPACK_SCRIPT + "\n" and step["shell"] == "bash", f"{path.name}: {name}"
    assert seen
