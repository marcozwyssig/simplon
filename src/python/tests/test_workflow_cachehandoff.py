"""si#1389: files crossing between the jobs of a run through the Actions cache, and si#1384: what starts from an empty
workspace. AAA; the scripts are run for real, with a directory standing in for GitHub's cache. What only GitHub can show
(that the action finds an entry again from another machine) is in the design document, not claimed here."""
import dataclasses
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import textwrap
import time

import pytest
import yaml

from simplon.manifest import artifactsection, catalogue as catalogue_mod, load as manifest_mod
from simplon.tasks import cachehandoff, cipipeline, workflowgen

from test_release_hosted import _ACROSS, _rendered as _files
from test_release_nightly import _ONE, _PRODUCT
from test_workflow_handoff import ARTIFACTS, LOADED, SPLIT, _steps

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

RUN = "4711"


def _picked(body=SPLIT, key="ci"):
    return next(w for w in workflowgen.parse(yaml.safe_load(textwrap.dedent(body))) if w.key == key)


def _text(body=SPLIT, cached=True, key="ci"):
    return workflowgen.render(dataclasses.replace(_picked(body, key), cached=cached), manifest=LOADED, product="demo",
                              source="demo.yaml", artifacts=ARTIFACTS)


class Runner:
    """Just enough of a runner to run one job's hand-off steps: expressions this file knows, PATH, outputs, a cache.

    The two cache steps run the tar command actions/cache@v4 runs on Linux, as its own bundle printed it (2026-12-27),
    and like the action a restore whose tar fails is green and no hit."""

    def __init__(self, tmp, name, cache, needs=None, attempt="1"):
        self.ws, self.temp = tmp / name / "ws", tmp / name / "temp"
        self.ws.mkdir(parents=True)
        self.temp.mkdir()
        self.tools = tmp / "machine" / "tools"
        self.cache, self.needs, self.attempt = cache, needs or {}, attempt
        self.steps, self.path, self.said, self.summary = {}, os.environ["PATH"], "", ""

    def value(self, text):
        def one(found):
            said = found[1].strip()
            if match := re.fullmatch(r"steps\.([\w-]+)\.outputs\.([\w-]+)", said):
                return self.steps.get(match[1], {}).get(match[2], "")
            if match := re.fullmatch(r"needs\.([\w-]+)\.outputs\.([\w-]+)", said):
                return self.needs.get(match[1], {}).get(match[2], "")
            return {"runner.tool_cache": str(self.tools), "github.run_id": RUN, "github.run_attempt": self.attempt, "github.token": "t"}[said]
        return re.sub(r"\$\{\{(.*?)\}\}", one, text)

    def run(self, step):
        """The step's exit code."""
        got, given = {}, {k: self.value(str(v)) for k, v in {**step.get("env", {}), **step.get("with", {})}.items()}
        rc = 0
        if uses := step.get("uses"):
            entry = self.cache / hashlib.sha256((given["key"] + "\n" + given["path"]).encode()).hexdigest()
            env = {**os.environ, "PATH": self.path}
            member = os.path.relpath(self.ws / given["path"], self.ws)
            if uses == cachehandoff.SAVE_ACTION:
                subprocess.run(["tar", "--posix", "-cf", str(entry), "-P", "-C", str(self.ws), member,
                                "--use-compress-program", "zstdmt"], env=env, check=True)
            else:
                hit = entry.exists()
                if hit and given.get("lookup-only") != "True":
                    done = subprocess.run(["tar", "-xf", str(entry), "-P", "-C", str(self.ws),
                                           "--use-compress-program", "unzstd"], env=env, capture_output=True, text=True)
                    hit, self.said = done.returncode == 0, self.said + done.stderr
                got["cache-hit"] = "true" if hit else ""
        else:
            files = {name: self.temp / f"_{name}" for name in ("GITHUB_OUTPUT", "GITHUB_PATH", "GITHUB_STEP_SUMMARY")}
            for file in files.values():
                file.write_text("")
            done = subprocess.run(
                ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=self.ws,
                env={**os.environ, **{k: str(v) for k, v in files.items()}, "GITHUB_WORKSPACE": str(self.ws),
                     "RUNNER_TEMP": str(self.temp), "RUNNER_TOOL_CACHE": str(self.tools), "GITHUB_RUN_ID": RUN, "GITHUB_JOB": "test", "PATH": self.path,
                     "GITHUB_REPOSITORY": "o/r", **given}, capture_output=True, text=True)
            rc, self.said = done.returncode, self.said + done.stdout + done.stderr
            got = dict(line.split("=", 1) for line in files["GITHUB_OUTPUT"].read_text().splitlines())
            self.summary += files["GITHUB_STEP_SUMMARY"].read_text()
            for line in files["GITHUB_PATH"].read_text().splitlines():
                self.path = f"{line}:{self.path}"
            for file in files.values():
                file.unlink()
        self.steps[step.get("id", "")] = got
        return rc

    def all(self, steps):
        """Runs until a step is red, and says how many ran and whether the last was green."""
        for at, step in enumerate(steps, 1):
            if self.run(step):
                return at, False
        return len(steps), True


@pytest.fixture
def zstd(tmp_path, monkeypatch):
    """A `zstd` that says its version and changes no byte: this machine has none."""
    where = tmp_path / "bin"
    where.mkdir()
    for name in ("zstd", "zstdmt", "unzstd"):
        (where / name).write_text('#!/bin/sh\ncase "$*" in *--version*) echo v1.5.7;; *) exec cat;; esac\n')
        (where / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{where}:{os.environ['PATH']}")


@pytest.fixture
def cache(tmp_path):
    (tmp_path / "cache").mkdir()
    return tmp_path / "cache"


def _parts():
    doc = yaml.safe_load(_text())
    return doc, _steps(doc, "test")[3:7], _steps(doc, "release")[1:5]


def _sent(tmp_path, cache, name="producer", attempt="1", body='{"rc": 0}\n'):
    """A producing job that handed its file on; its outputs as the consuming job reads them."""
    doc, send, _ = _parts()
    job = Runner(tmp_path, name, cache, attempt=attempt)
    made = job.ws / "build" / "test" / "app.json"
    made.parent.mkdir(parents=True)
    made.write_text(body)
    made.chmod(0o755)
    assert job.all(send) == (4, True), job.said
    return job, {"test": {k: job.value(v) for k, v in doc["jobs"]["test"]["outputs"].items()}}


def test_the_producing_job_packs_saves_asks_and_hands_on():
    # act
    doc, send, _ = _parts()

    # assert: the same path and the same key in both cache steps, and no artifact action left
    save, ask = send[1], send[2]
    assert [step.get("uses") for step in send] == [None, cachehandoff.SAVE_ACTION, cachehandoff.RESTORE_ACTION, None]
    assert ask["with"] == {**save["with"], "lookup-only": True}
    assert save["with"] == {
        "path": ".simplon-handoff/app-checked.tar", "enableCrossOsArchive": True,
        "key": "simplon-handoff/${{ github.run_id }}/ci/${{ github.run_attempt }}/app-checked"}
    assert doc["jobs"]["test"]["outputs"] == {
        "handoff-app-checked": "${{ steps.handoff-app-checked-sent.outputs.handed }}"}
    assert "upload-artifact" not in str(doc) and "download-artifact" not in str(doc)


def test_the_consuming_job_takes_the_key_and_the_digest_from_the_producing_job():
    # act
    doc, _, take = _parts()

    # assert
    assert doc["jobs"]["release"]["needs"] == "test"
    assert take[0]["env"]["HANDED"] == "${{ needs.test.outputs.handoff-app-checked }}"
    assert [step.get("uses") for step in take] == [None, None, cachehandoff.RESTORE_ACTION, None]
    assert take[2]["with"] == {"path": ".simplon-handoff/app-checked.tar", "enableCrossOsArchive": True,
                               "key": "${{ steps.handoff-test-app-checked-asked.outputs.key }}"}


def test_without_the_setting_the_workflow_says_nothing_of_the_cache():
    # act / assert
    text = _text(cached=False)
    assert "simplon-handoff/" not in text and cachehandoff.CLEANUP_JOB not in text and "upload-artifact" in text


def test_the_path_and_its_mode_arrive_and_nothing_stays_in_either_checkout(tmp_path, cache, zstd):
    # arrange
    producer, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs)

    # act
    done = consumer.all(_parts()[2])

    # assert
    assert done == (4, True), consumer.said
    got = consumer.ws / "build" / "test" / "app.json"
    assert got.read_text() == '{"rc": 0}\n' and got.stat().st_mode & 0o777 == 0o755
    assert not (producer.ws / ".simplon-handoff").exists() and not (consumer.ws / ".simplon-handoff").exists()
    assert re.search(r"`app-checked`: \d+ bytes, sha256 `[0-9a-f]{64}`, from `test`", producer.summary)


def test_a_failed_job_run_again_alone_still_finds_the_file_of_the_first_attempt(tmp_path, cache, zstd):
    # arrange: attempt 1 produced; attempt 2 runs only the consumer, with attempt 1's outputs
    _, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs, attempt="2")

    # act / assert
    assert consumer.all(_parts()[2]) == (4, True), consumer.said


def test_a_producer_run_again_hands_on_what_it_built_last(tmp_path, cache, zstd):
    # arrange: an entry cannot be written twice, so the second attempt writes one of its own
    _sent(tmp_path, cache)
    _, needs = _sent(tmp_path, cache, name="again", attempt="2", body="second\n")
    consumer = Runner(tmp_path, "consumer", cache, needs, attempt="2")

    # act
    consumer.all(_parts()[2])

    # assert
    assert (consumer.ws / "build" / "test" / "app.json").read_text() == "second\n"


def test_an_entry_the_cache_did_not_take_is_red_in_the_producing_job(tmp_path, cache, zstd):
    # arrange: actions/cache/save warns and stays green when it saved nothing
    doc, send, _ = _parts()
    job = Runner(tmp_path, "producer", cache)
    (job.ws / "build" / "test").mkdir(parents=True)
    (job.ws / "build" / "test" / "app.json").write_text("x")

    # act
    done = job.all([send[0], send[2], send[3]])

    # assert
    assert done == (3, False)
    assert "::error::the hand-off app-checked is not in the Actions cache after the step that saves it" in job.said
    assert job.steps["handoff-app-checked-sent"] == {}


def test_a_path_the_producer_did_not_write_is_red(tmp_path, cache, zstd):
    # act
    job = Runner(tmp_path, "producer", cache)

    # assert
    assert job.all(_parts()[1]) == (1, False) and "build/test/app.json" in job.said


def test_an_entry_that_is_gone_is_red_and_says_what_helps(tmp_path, cache, zstd):
    # arrange
    _, needs = _sent(tmp_path, cache)
    for entry in cache.iterdir():
        entry.unlink()
    consumer = Runner(tmp_path, "consumer", cache, needs)

    # act / assert
    assert consumer.all(_parts()[2]) == (4, False)
    assert "::error::the hand-off app-checked from test is not in the Actions cache any more" in consumer.said
    assert "Re-run the job test alone" in consumer.said
    assert "has published already, do not re-run" in consumer.said and "Release the next version instead" in consumer.said


def _packed(entry, members):
    """`entry` written anew, holding `members`: a name with its bytes, or a `TarInfo` as it stands."""
    with tarfile.open(entry, "w", format=tarfile.PAX_FORMAT) as made:
        for member in members:
            info, body = (member, b"") if isinstance(member, tarfile.TarInfo) else (tarfile.TarInfo(member[0]), member[1])
            info.size = len(body)
            made.addfile(info, io.BytesIO(body))


def _link(name, to, kind=tarfile.SYMTYPE):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, to
    return info


def _directory(name):
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE
    return info


def _tree(where):
    return sorted(str(path.relative_to(where)) for path in where.rglob("*"))


HELD = ".simplon-handoff/app-checked.tar"


@pytest.mark.parametrize("held", [
    lambda body: [(HELD, body), ("more.txt", b"x")],
    lambda body: [("more.txt", b"x"), (HELD, body)],
    lambda body: [(HELD, body), (HELD, body)],
    lambda body: [(HELD, body), ("long/" * 60 + "more.txt", b"x")],
    lambda body: [_directory(".simplon-handoff"), (HELD, body)],
    lambda body: [("./" + HELD, body)],
    lambda body: [("app-checked.tar", body)],
    lambda body: [_link(HELD, "more.txt")],
    lambda body: [("more.txt", body), _link(HELD, "more.txt", tarfile.LNKTYPE)],
    lambda body: [_link(HELD, "more.txt", tarfile.LNKTYPE)],
    lambda body: [],
], ids=["second", "first", "twice", "long", "directory", "dot", "other", "link", "hard-link-to",
        "hard-link", "empty"])
def test_an_entry_that_is_not_exactly_the_one_file_is_red_and_nothing_of_it_is_written(tmp_path, cache, zstd, held):
    # arrange
    _, needs = _sent(tmp_path, cache)
    (entry,) = cache.iterdir()
    with tarfile.open(entry) as made:
        body = made.extractfile(HELD).read()
    _packed(entry, held(body))
    consumer = Runner(tmp_path, "consumer", cache, needs)

    # act
    done = consumer.all(_parts()[2])

    # assert
    assert done == (4, False)
    assert "::error::the hand-off app-checked from test is not exactly the one file" in consumer.said
    assert _tree(consumer.ws) == []
    assert not list(tmp_path.rglob("more.txt"))


@pytest.mark.parametrize("behind", ["archive", "bytes"])
def test_an_entry_with_something_behind_the_archives_end_is_red(tmp_path, cache, zstd, behind):
    # arrange
    _, needs = _sent(tmp_path, cache)
    (entry,) = cache.iterdir()
    _packed(tmp_path / "second.tar", [("more.txt", b"x")])
    entry.write_bytes(entry.read_bytes() + ((tmp_path / "second.tar").read_bytes() if behind == "archive" else b"x" * 512))
    consumer = Runner(tmp_path, "consumer", cache, needs)

    # act / assert
    assert consumer.all(_parts()[2]) == (4, False)
    assert "is not exactly the one file" in consumer.said and _tree(consumer.ws) == []


def test_a_different_file_is_red_and_does_not_reach_the_checkout(tmp_path, cache, zstd):
    # arrange
    _, needs = _sent(tmp_path, cache)
    (entry,) = cache.iterdir()
    _packed(entry, [(HELD, b"another")])
    consumer = Runner(tmp_path, "consumer", cache, needs)

    # act / assert
    assert consumer.all(_parts()[2]) == (4, False)
    assert "is not what that job handed on: sha256 " in consumer.said
    assert _tree(consumer.ws) == []


def test_an_entry_that_cannot_be_read_is_red(tmp_path, cache, zstd):
    # arrange
    _, needs = _sent(tmp_path, cache)
    (entry,) = cache.iterdir()
    entry.write_bytes(entry.read_bytes()[:700])
    consumer = Runner(tmp_path, "consumer", cache, needs)

    # act / assert
    assert consumer.all(_parts()[2]) == (4, False) and "::error::the hand-off app-checked" in consumer.said
    assert _tree(consumer.ws) == []


def _left(job):
    """What the steps left of an entry, which can be larger than a gigabyte."""
    return sorted({path.name for path in (job.temp / "simplon-whole").iterdir()} - {"zstd", "unzstd"}
                  | {path.name for path in job.temp.glob("simplon-received-*")} | {
                      path.name for path in job.temp.glob("simplon-unpack.*")})


@pytest.mark.parametrize("held", ["the file", "another", "more", "unreadable"])
def test_nothing_of_an_entry_stays_on_the_disk(tmp_path, cache, zstd, held):
    # arrange
    _, needs = _sent(tmp_path, cache)
    (entry,) = cache.iterdir()
    if held == "unreadable":
        entry.write_bytes(entry.read_bytes()[:700])
    elif held != "the file":
        _packed(entry, [(HELD, b"another"), *([("more.txt", b"x")] if held == "more" else [])])
    consumer = Runner(tmp_path, "consumer", cache, needs)

    # act
    done = consumer.all(_parts()[2])

    # assert
    assert done == (4, held == "the file") and _left(consumer) == []


def test_an_archive_the_unpacking_refuses_does_not_stay_either(tmp_path, cache, zstd):
    # arrange: the file is the one handed on, and the declared path is not in it
    _, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs)
    steps = _parts()[2]
    steps[3]["env"]["HANDOFF_PATH"] = "build/other"

    # act / assert
    assert consumer.all(steps) == (4, False) and "it holds no build/other" in consumer.said
    assert _left(consumer) == []


def test_an_entry_larger_than_what_was_handed_on_is_red(tmp_path, cache, zstd):
    # arrange
    _, needs = _sent(tmp_path, cache)
    (entry,) = cache.iterdir()
    _packed(entry, [(HELD, b"\0" * 5_000_000)])
    consumer = Runner(tmp_path, "consumer", cache, needs)

    # act / assert
    assert consumer.all(_parts()[2]) == (4, False)
    assert re.search(r"::error::the hand-off app-checked from test cannot be read, .* larger than the 10240 bytes", consumer.said)


def test_a_fetch_that_broke_off_says_so_and_leaves_nothing(tmp_path, cache, zstd):
    # arrange: the disk was full while the entry was kept, and the action is green without a hit
    _, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs)
    look_up, check, _, take = _parts()[2]
    consumer.all([look_up, check])
    (consumer.temp / "simplon-whole" / "entry.part").write_text("half")

    # act / assert
    assert consumer.run(take) != 0
    assert "::error::the hand-off app-checked from test was found, and its fetch broke off" in consumer.said
    assert _left(consumer) == []


def test_a_whole_entry_without_a_hit_is_not_called_broken_off(tmp_path, cache, zstd):
    # arrange
    _, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs)
    look_up, check, _, take = _parts()[2]
    consumer.all([look_up, check])
    (consumer.temp / "simplon-whole" / "entry").write_text("whole")

    # act / assert
    assert consumer.run(take) != 0 and "broke off" not in consumer.said
    assert "is not in the Actions cache any more" in consumer.said and "Re-run the job " in consumer.said
    assert _left(consumer) == []


def test_a_check_that_breaks_off_leaves_the_real_zstd(tmp_path, cache, zstd):
    # arrange: no directory for the small archive
    _, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs)
    look_up, check, *_ = _parts()[2]
    consumer.run(look_up)
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "mktemp").write_text("#!/bin/sh\nexit 1\n")
    (broken / "mktemp").chmod(0o755)
    consumer.path = f"{broken}:{consumer.path}"

    # act / assert
    assert consumer.run(check) != 0 and _left(consumer) == []


def test_the_step_after_a_fetch_runs_however_the_fetch_ended():
    # act
    made = [each.body for each in cachehandoff.receive("app", "build/app", job="test", unpack="")]

    # assert: it is what switches the kept entry off
    assert [step.get("if") for step in made[:3]] == [None] * 3
    assert made[3]["if"] == "${{ always() && steps.handoff-test-app-kept.outcome == 'success' }}"


@pytest.mark.parametrize("side", [1, 2])
def test_a_zstd_the_action_does_not_see_on_windows_is_red(tmp_path, cache, zstd, side):
    # arrange: a `zstd` without the ending
    _, needs = _sent(tmp_path, cache)
    job = Runner(tmp_path, "windows", cache, needs)
    step = _parts()[side][0]
    step["env"]["RUNNER_OS"] = "Windows"

    # act / assert
    assert job.run(step) != 0
    assert "::error::the hand-off app-checked needs zstd on this Windows machine" in job.said


def test_the_fetch_does_not_run_when_the_cache_action_would_unpack_the_entry_itself(tmp_path, cache, zstd):
    # arrange: another program of that name comes first on PATH after the look-up
    _, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs)
    look_up, *others = _parts()[2]
    assert consumer.run(look_up) == 0
    consumer.path = f"{tmp_path / 'bin'}:{consumer.path}"

    # act / assert
    assert consumer.all(others) == (1, False)
    assert "::error::the hand-off app-checked from test is not fetched" in consumer.said
    assert _tree(consumer.ws) == []


def test_an_entry_the_action_unpacked_itself_is_red(tmp_path, cache, zstd):
    # arrange
    _, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs)
    look_up, check, fetch, take = _parts()[2]
    assert consumer.all([look_up, check]) == (2, True)
    consumer.path = f"{tmp_path / 'bin'}:{consumer.path}"

    # act / assert
    assert consumer.all([fetch, take]) == (2, False)
    assert "was not kept whole" in consumer.said


def test_the_products_own_unzstd_is_what_it_was_after_the_look_up(tmp_path, cache, zstd):
    # arrange
    _, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs)
    consumer.all(_parts()[2])

    # act
    out = subprocess.run(["unzstd"], input="abc", env={"PATH": consumer.path}, capture_output=True, text=True)

    # assert
    assert out.stdout == "abc", out.stderr


def test_a_condition_does_not_let_the_fetch_run_after_a_red_check():
    # act
    made = [each.body for each in cachehandoff.receive("app", "build/app", job="test", unpack="",
                                                       condition="${{ always() || failure() }}")]

    # assert
    assert [step.get("if") for step in made] == [
        "${{ always() || failure() }}",
        "${{ (always() || failure()) && steps.handoff-test-app-asked.outcome == 'success' }}",
        "${{ (always() || failure()) && steps.handoff-test-app-kept.outcome == 'success' }}",
        "${{ always() && steps.handoff-test-app-kept.outcome == 'success' }}"]


def test_two_hand_offs_in_one_job_each_arrive(tmp_path, cache, zstd):
    # arrange
    _, needs = _sent(tmp_path, cache)
    consumer = Runner(tmp_path, "consumer", cache, needs)

    # act / assert: the second look-up finds the first one's program on PATH
    for _ in range(2):
        shutil.rmtree(consumer.temp / "simplon-received-test-app-checked", ignore_errors=True)
        assert consumer.all(_parts()[2]) == (4, True), consumer.said


KEY = f"simplon-handoff/{RUN}/ci/1/app-checked"


@pytest.mark.parametrize("handed", ["", "simplon-handoff/1/ci/1/app-checked " + "a" * 64 + " 5", f"{KEY} short 5",
                                    f"{KEY} {'a' * 64}", f"{KEY} {'a' * 63}- 5", f"{KEY} {'a' * 64} -5",
                                    f"{KEY} {'a' * 64} 05", f"{KEY} {'a' * 64} 5 6"])
def test_an_output_that_names_no_archive_of_this_run_is_red(tmp_path, cache, zstd, handed):
    # act
    consumer = Runner(tmp_path, "consumer", cache, {"test": {"handoff-app-checked": handed}})

    # assert
    assert consumer.all(_parts()[2]) == (1, False)
    assert "was not handed on by the job test" in consumer.said


def _tools(tmp_path, *more):
    """A PATH with what the scripts call and neither zstd nor docker."""
    where = tmp_path / "tools"
    where.mkdir()
    for name in ("bash", "sh", "tr", "cut", "sha256sum", "timeout", "rm", "mkdir", "tar", "wc", "chmod", "cat", *more):
        (where / name).symlink_to(shutil.which(name))
    return where


def test_a_machine_with_neither_zstd_nor_docker_is_red_and_names_zstd(tmp_path, cache):
    # arrange
    job = Runner(tmp_path, "producer", cache)
    job.path = str(_tools(tmp_path))

    # act / assert
    assert job.all(_parts()[1]) == (1, False)
    assert "::error::the hand-off app-checked needs zstd" in job.said and "no docker to run it with" in job.said


def test_a_machine_without_zstd_runs_it_through_docker_for_the_rest_of_the_job(tmp_path, cache):
    # arrange: a docker that says what it was asked for
    tools = _tools(tmp_path)
    (tools / "docker").write_text(f'#!/bin/sh\necho "$*" >> {tmp_path}/asked\ncase "$1" in image) exit 1;; esac\n')
    (tools / "docker").chmod(0o755)
    job = Runner(tmp_path, "producer", cache)
    job.path = str(tools)
    (job.ws / "build" / "test").mkdir(parents=True)
    (job.ws / "build" / "test" / "app.json").write_text("x")

    # act
    rc = job.run(_parts()[1][0])
    subprocess.run(["zstdmt", "a b"], env={"PATH": job.path}, check=True)
    subprocess.run(["unzstd"], env={"PATH": job.path}, check=True)

    # assert: pulled by digest, and nothing of the machine is given to the container
    image = cachehandoff.ZSTD_IMAGE
    assert rc == 0, job.said
    assert "@sha256:" in image
    assert (tmp_path / "asked").read_text().splitlines() == [
        f"image inspect {image}", f"pull --quiet {image}", f"run --rm -i --network none {image} zstd --version",
        f"run --rm -i --network none {image} zstd -T0 a b", f"run --rm -i --network none {image} zstd -d"]


def _consumer_without_zstd(tmp_path, cache, *, docker):
    _, needs = _sent(tmp_path, cache)
    tools = _tools(tmp_path, "mktemp", "find", "readlink", "dirname", "mv", "head", "ls")
    if docker:
        (tools / "docker").write_text('#!/bin/sh\ncase "$*" in *--version*) echo v1.5.7;; run*) exec cat;; esac\n')
        (tools / "docker").chmod(0o755)
    job = Runner(tmp_path, "consumer", cache, needs)
    job.path = str(tools)
    return job


def test_a_consuming_job_without_zstd_needs_docker_on_the_runners_own_path(tmp_path, cache, zstd):
    """The look-up stands before the launcher has fetched anything, a docker client included."""
    # arrange
    job = _consumer_without_zstd(tmp_path, cache, docker=False)

    # act / assert
    assert job.all(_parts()[2]) == (1, False)
    assert "::error::the hand-off app-checked needs zstd" in job.said
    assert "docker on the runner's own PATH" in job.said and "DELIVERY_DOCKER_BOOTSTRAP" in job.said


def test_a_consuming_job_without_zstd_takes_the_file_with_docker(tmp_path, cache, zstd):
    # arrange
    job = _consumer_without_zstd(tmp_path, cache, docker=True)

    # act / assert
    assert job.all(_parts()[2]) == (4, True), job.said
    assert (job.ws / "build" / "test" / "app.json").is_file() and "simplon-zstd" in job.path


@pytest.mark.parametrize("side", ["producer", "consumer"])
def test_windows_without_zstd_is_red_at_once_and_says_so(tmp_path, cache, zstd, side):
    """The action looks a program up there by its Windows ending, so the wrappers would not be found."""
    # arrange: docker is there and does not help
    job = _consumer_without_zstd(tmp_path, cache, docker=True)
    step = _parts()[1 if side == "producer" else 2][0]
    step["env"]["RUNNER_OS"] = "Windows"

    # act / assert
    assert job.run(step) != 0
    assert "::error::the hand-off app-checked needs zstd on this Windows machine" in job.said


def test_an_image_that_cannot_be_pulled_is_red_and_names_zstd(tmp_path, cache):
    # arrange
    tools = _tools(tmp_path)
    (tools / "docker").write_text("#!/bin/sh\nexit 1\n")
    (tools / "docker").chmod(0o755)
    job = Runner(tmp_path, "producer", cache)
    job.path = str(tools)

    # act / assert
    assert job.all(_parts()[1]) == (1, False)
    assert "::error::the hand-off app-checked needs zstd, and docker could not pull" in job.said


def test_the_last_job_removes_the_entries_of_a_green_run_only():
    # act
    jobs = yaml.safe_load(_text())["jobs"]

    # assert: it waits for every other job, holds one scope, and checks nothing out
    last = jobs[cachehandoff.CLEANUP_JOB]
    assert list(jobs)[-1] == cachehandoff.CLEANUP_JOB and last["needs"] == ["test", "release"]
    assert last["permissions"] == {"actions": "write"}
    assert last["runs-on"] == "ubuntu-latest" and len(last["steps"]) == 1


def test_the_entries_stay_when_a_job_ended_cancelled_in_a_run_that_was_not():
    """A job's own `timeout-minutes:` or a displaced concurrency group ends it `cancelled` while the run goes on:
    `failure()` and `cancelled()` are both false then, and a re-run of that job still needs the entries."""
    # act
    last = yaml.safe_load(_text())["jobs"][cachehandoff.CLEANUP_JOB]

    # assert: asked of every job's own result
    assert last["if"] == ("${{ !cancelled() && !contains(needs.*.result, 'failure') "
                          "&& !contains(needs.*.result, 'cancelled') }}")


def _held(**more):
    """What the last job asks once `more` is among the jobs of `SPLIT`, or changes one of them."""
    body = yaml.safe_load(SPLIT)
    jobs = body["workflows"]["ci"]["jobs"]
    for name, said in more.items():
        jobs[name] = {**jobs.get(name, {"runs-on": "ubuntu-latest", "steps": [{"run": "true"}]}), **said}
    last = yaml.safe_load(_text(yaml.safe_dump(body, sort_keys=False)))["jobs"][cachehandoff.CLEANUP_JOB]
    return last["needs"], last["if"]


def test_a_job_that_only_reports_does_not_keep_the_entries():
    """si#1471: GitHub never started one, its budget being used up, and the entries of a good release stayed."""
    # act
    needs, asked = _held(says={"continue-on-error": True})

    # assert: still waited for, because it may read what crosses
    assert needs == ["test", "release", "says"]
    assert asked == ("${{ !cancelled() && needs.test.result != 'failure' && needs.test.result != 'cancelled' "
                     "&& needs.release.result != 'failure' && needs.release.result != 'cancelled' }}")


@pytest.mark.parametrize("more", [
    {"release": {"continue-on-error": True}},
    {"says": {"continue-on-error": True}, "after": {"needs": ["says"]}},
    {"says": {"continue-on-error": "${{ github.ref != 'x' }}"}}],
    ids=["it takes an entry", "another job waits for it", "only the run knows"])
def test_every_other_job_still_keeps_them_for_a_re_run(more):
    assert _held(**more)[1] == cachehandoff.CLEANUP_IF


def test_the_last_job_is_never_the_runs_verdict_however_it_ends():
    # act / assert: a machine that is lost, or a limit that is reached, says nothing about the run
    assert yaml.safe_load(_text())["jobs"][cachehandoff.CLEANUP_JOB]["continue-on-error"] is True


@pytest.mark.parametrize("hangs, said", [("actions/caches -f", "::warning::the hand-offs of this run stay"),
                                         ("DELETE", "::warning::the hand-off with the cache id 11 stays")])
def test_a_question_to_github_that_hangs_ends_in_the_warning(tmp_path, cache, hangs, said):
    # arrange: a gh that never answers one of the two, and the limit of a minute made short
    tools = _tools(tmp_path, "sleep")
    (tools / "gh").write_text(f'#!/bin/sh\ncase "$*" in *"{hangs}"*) exec sleep 20;; esac\necho 11\n')
    (tools / "gh").chmod(0o755)
    job = Runner(tmp_path, "last", cache)
    job.path = str(tools)
    step = yaml.safe_load(_text())["jobs"][cachehandoff.CLEANUP_JOB]["steps"][0]
    step["run"] = step["run"].replace("timeout 60 ", "timeout 1 ")

    # act
    begun = time.monotonic()
    rc = job.run(step)

    # assert
    assert rc == 0 and said in job.said and time.monotonic() - begun < 15


@pytest.mark.parametrize("list_rc, delete_rc, said", [
    (0, 0, "removed 2 hand-offs"), (0, 1, "::warning::the hand-off with the cache id 11 stays"),
    (1, 0, "::warning::the hand-offs of this run stay")])
def test_removing_the_entries_is_never_the_runs_verdict(tmp_path, cache, list_rc, delete_rc, said):
    # arrange
    tools = _tools(tmp_path)
    (tools / "gh").write_text(f'#!/bin/sh\necho "$*" >> {tmp_path}/asked\n'
                              f'case "$*" in *DELETE*) exit {delete_rc};; esac\necho 11; echo 12; exit {list_rc}\n')
    (tools / "gh").chmod(0o755)
    job = Runner(tmp_path, "last", cache)
    job.path = str(tools)

    # act
    rc = job.run(yaml.safe_load(_text())["jobs"][cachehandoff.CLEANUP_JOB]["steps"][0])

    # assert: it asks for this file's entries of this run and no others
    assert rc == 0 and said in job.said
    assert f"key=simplon-handoff/{RUN}/ci/" in (tmp_path / "asked").read_text()


def test_a_workflow_that_hands_nothing_on_gets_no_last_job():
    # arrange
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

    # act / assert
    assert _text(body) == _text(body, cached=False)


def test_a_job_of_the_last_jobs_name_stops_generation():
    # act / assert
    with pytest.raises(ValueError, match="has a job 'handoff-cleanup'"):
        _text(SPLIT.replace("      release:", "      handoff-cleanup:"))


@pytest.mark.parametrize("name", ["app+checked", "app@checked", "app$HOME", "app[1]", "ä-checked", "app'checked"])
def test_an_odd_name_crosses(tmp_path, cache, zstd, name):
    # arrange
    where = {"artifact": name, "path": "build/x y.json"}
    producer = Runner(tmp_path, "producer", cache)
    (producer.ws / "build").mkdir()
    (producer.ws / "build" / "x y.json").write_text("x")
    (output, handed), = cachehandoff.outputs(name).items()

    # act
    sent = producer.all([each.body for each in cachehandoff.send(**where, workflow="ci")])
    consumer = Runner(tmp_path, "consumer", cache, {"test": {output: producer.value(handed)}})
    taken = consumer.all([each.body for each in cachehandoff.receive(**where, job="test", unpack=workflowgen.UNPACK_SCRIPT)])

    # assert
    assert sent == (4, True) and taken == (4, True), producer.said + consumer.said
    assert re.fullmatch(r"[A-Za-z0-9_-]+", output)
    assert (consumer.ws / "build" / "x y.json").read_text() == "x"


def test_two_names_never_share_an_output():
    # act / assert
    assert len({cachehandoff.output(name) for name in ("a b", "a+b", "a_b", "a.b")}) == 4


def test_the_cells_of_a_matrix_job_hand_on_under_a_name_each():
    # act
    out = cachehandoff.outputs("app", ("linux-x64", "macos-arm64"))
    made = cachehandoff.send("app", "build/app", workflow="ci", cell="${{ matrix.cell }}")

    # assert: the cells share one set of outputs, so each fills only its own
    assert out == {
        f"handoff-app_{cell}-{hashlib.sha256(f'app@{cell}'.encode()).hexdigest()[:8]}":
            f"${{{{ matrix.cell == '{cell}' && steps.handoff-app-sent.outputs.handed || '' }}}}"
        for cell in ("linux-x64", "macos-arm64")}
    assert str(made[1].body["with"]["key"]).endswith("/app@${{ matrix.cell }}")


def test_a_tolerant_handoff_with_nothing_to_hand_on_warns_and_stops(tmp_path, cache, zstd):
    """The test results: a job that never reached its tests has none, and that is said by the report, not here."""
    # arrange
    steps = [each.body for each in cachehandoff.send("results", "build/levels", workflow="ci", tolerant=True)]
    job = Runner(tmp_path, "producer", cache)

    # act
    rc = job.run(steps[0])

    # assert: green with a warning, and the steps after it are skipped by their `if:`
    assert rc == 0 and "::warning::the hand-off results has nothing to hand on" in job.said
    assert job.steps["handoff-results-pack"] == {}
    assert all(step["continue-on-error"] is True for step in steps)
    assert all("handoff-results-pack.outputs.sha256 != ''" in step["if"] for step in steps[1:])


# --- the toolchain download cache (si#1265) ------------------------------------------------------------------------

ZIP = b"a toolchain"
SHA = hashlib.sha256(ZIP).hexdigest()
URL = "https://x/j.zip"


def _downloads():
    """The steps before a host job's leaves, and the one after them."""
    declared = {"jdk": artifactsection.Declared("file", False, "build/dist/j.zip", (), SHA, URL)}
    before, after = workflowgen.dist_cache_steps(["jdk"], declared)
    return [step.verbatim for step in before], [step.verbatim for step in after]


def _fetched(job):
    """What `build:fetch` leaves in the download cache."""
    held = job.tools / "simplon" / "dist" / SHA
    held.mkdir(parents=True)
    (held / "j.zip").write_bytes(ZIP)
    (held / "j.zip.url").write_text(URL + "\n")


def _under(at):
    return [_directory(at), (f"{at}/j.zip", ZIP), (f"{at}/j.zip.url", b"u")]


def _saved(tmp_path, cache):
    """The entry an earlier run saved, and the names it holds."""
    first = Runner(tmp_path, "first", cache)
    before, after = _downloads()
    assert first.all(before) == (len(before), True), first.said
    assert first.run(after[0]) == 0  # nothing fetched, nothing to save, and nothing said
    assert first.steps[after[0]["id"]] == {} and "::" not in first.said and first.steps[before[2]["id"]]["cache-hit"] == ""
    _fetched(first)
    assert first.all(after) == (2, True), first.said
    shutil.rmtree(first.tools)  # the next machine starts without it, under the same path
    (entry,) = cache.iterdir()
    with tarfile.open(entry) as made:
        return entry, made.getnames()


def test_a_download_an_earlier_run_saved_is_in_the_download_cache_again(tmp_path, cache, zstd):
    # arrange
    _saved(tmp_path, cache)
    second = Runner(tmp_path, "second", cache)

    # act
    done = second.all(_downloads()[0])

    # assert
    assert done == (4, True) and "::" not in second.said, second.said
    held = second.tools / "simplon" / "dist" / SHA
    assert _tree(second.tools / "simplon" / "dist") == [SHA, f"{SHA}/j.zip", f"{SHA}/j.zip.url"]
    assert (held / "j.zip").read_bytes() == ZIP and (held / "j.zip.url").read_text() == URL + "\n"


@pytest.mark.parametrize("held", [
    lambda at: [_directory(at), (f"{at}/j.zip", ZIP), (f"{at}/j.zip.url", b"u"), (f"{at}/more.txt", b"x")],
    lambda at: [_directory(at), (f"{at}/j.zip", ZIP), (f"{at}/j.zip.url", b"u"), ("more.txt", b"x")],
    lambda at: [("more.txt", b"x"), _directory(at), (f"{at}/j.zip", ZIP), (f"{at}/j.zip.url", b"u")],
    lambda at: [_directory(at), (f"{at}/j.zip", ZIP), (f"{at}/j.zip", ZIP), (f"{at}/j.zip.url", b"u")],
    lambda at: [_directory(at), (f"{at}/j.zip", ZIP)],
    lambda at: [_directory("other"), ("other/j.zip", ZIP), ("other/j.zip.url", b"u")],
    lambda at: _under(f"other/simplon/dist/{SHA}"),
    lambda at: _under(f"-second/simplon/dist/{SHA}"),
    lambda at: [],
], ids=["beside", "last", "first", "twice", "no-record", "other", "other-parent", "dash", "empty"])
def test_a_download_entry_with_other_names_is_not_taken_and_says_so(tmp_path, cache, zstd, held):
    # arrange
    entry, names = _saved(tmp_path, cache)
    _packed(entry, held(names[0]))
    second = Runner(tmp_path, "second", cache)
    steps = _downloads()[0]

    # act
    done = second.all(steps)

    # assert: a warning and no verdict, and the file is downloaded as from an empty cache
    assert done == (4, False) and all(step["continue-on-error"] is True for step in steps)
    assert "::warning::the download cache for jdk does not hold exactly the expected files" in second.said
    assert "::error::" not in second.said
    assert not second.tools.exists() and not list(second.ws.parent.rglob("more.txt"))
    assert _left(second) == []


@pytest.mark.parametrize("ws, tools, said", [
    ("/a/work/r/r", "/a/tools", "../../../tools/"), ("/a/r", "/opt/tools", "../../opt/tools/"),
    ("/a/r", "/a/r/tools", "tools/"), ("D:\\a\\r\\r", "C:\\tools\\windows", "C:/tools/windows/"),
    ("D:\\a\\r\\r", "D:\\tools", "../../../tools/")])
def test_the_name_of_the_directory_is_computed_as_the_action_computes_it(ws, tools, said):
    """The right column is what node's `path.relative` gives, which the action names a path with (asked 2026-12-27)."""
    # arrange
    script = cachehandoff.DOWNLOAD_TAKE_SCRIPT
    script = script[script.index('from="${GITHUB_WORKSPACE%/}"'):script.index("held=")] + 'printf "%s" "$at"'

    # act
    out = subprocess.run(["bash", "-eu", "-c", script], capture_output=True, text=True, env={
        "PATH": os.environ["PATH"], "GITHUB_WORKSPACE": ws, "RUNNER_TOOL_CACHE": tools, "SHA256": "s",
        "RUNNER_OS": "Windows" if ":" in ws else "Linux"})

    # assert
    assert out.stdout == f"{said}simplon/dist/s", out.stderr


def test_a_download_entry_over_the_ceiling_is_not_taken(tmp_path, cache, zstd):
    # arrange
    _saved(tmp_path, cache)
    second = Runner(tmp_path, "second", cache)
    steps = _downloads()[0]
    steps[3]["run"] = steps[3]["run"].replace(str(cachehandoff.DOWNLOAD_MOST), "5")

    # act / assert
    assert second.all(steps) == (4, False) and "or is larger than 5 bytes" in second.said
    assert "Delete the entry" not in second.said
    assert not second.tools.exists() and _left(second) == []


def test_a_download_whose_fetch_broke_off_says_so(tmp_path, cache, zstd):
    # arrange
    job = Runner(tmp_path, "first", cache)
    ready, check, _, take = _downloads()[0]
    job.all([ready, check])
    (job.temp / "simplon-whole" / "entry.part").write_text("half")

    # act / assert
    assert job.run(take) != 0
    assert "::warning::the download cache for jdk was found, and its fetch broke off" in job.said and _left(job) == []


def test_a_machine_that_would_not_keep_the_entry_restores_none_and_saves_none(tmp_path, cache):
    # arrange: no zstd
    job = Runner(tmp_path, "first", cache)
    job.path = str(_tools(tmp_path))
    before, after = _downloads()

    # act
    done = job.all(before)

    # assert
    assert done == (1, False) and "::warning::the download cache for jdk needs zstd" in job.said
    ready, kept, restore, take = [step["id"] for step in before]
    assert before[1]["if"] == f"${{{{ steps.{ready}.outcome == 'success' }}}}"
    assert before[2]["if"] == f"${{{{ steps.{kept}.outcome == 'success' }}}}"
    assert before[3]["if"] == f"${{{{ always() && steps.{kept}.outcome == 'success' }}}}"
    assert after[0]["if"] == (f"${{{{ always() && steps.{kept}.outcome == 'success' "
                              f"&& steps.{restore}.outputs.cache-hit != 'true' }}}}")
    assert after[1]["if"] == f"${{{{ always() && steps.{after[0]['id']}.outputs.save == 'yes' }}}}"


@pytest.mark.parametrize("change, said", [
    (lambda held, step: step.update(run=step["run"].replace(str(cachehandoff.DOWNLOAD_MOST), "5")),
     "is not saved: j.zip is larger than 5 bytes"),
    (lambda held, step: (held / "j.zip.abc.partial").write_text("half"), "is not saved: its directory holds other files"),
    (lambda held, step: (held / "j.zip.url").unlink(), "is not saved: its directory holds other files")])
def test_a_download_no_run_would_take_is_not_saved(tmp_path, cache, zstd, change, said):
    """Its entry would be refused in every run, and stay in the way."""
    # arrange
    job = Runner(tmp_path, "first", cache)
    look, _ = _downloads()[1]
    _fetched(job)
    change(job.tools / "simplon" / "dist" / SHA, look)

    # act
    rc = job.run(look)

    # assert: said, and no verdict
    assert rc != 0 and job.steps[look["id"]] == {} and look["continue-on-error"] is True
    assert f"::warning::the download cache for jdk {said}" in job.said


def test_a_download_kept_whole_without_a_hit_is_said(tmp_path, cache, zstd):
    # arrange
    job = Runner(tmp_path, "first", cache)
    ready, check, _, take = _downloads()[0]
    job.all([ready, check])
    (job.temp / "simplon-whole" / "entry").write_text("whole")

    # act / assert
    assert job.run(take) != 0 and _left(job) == []
    assert "::warning::the download cache for jdk is no hit" in job.said and "broke off" not in job.said


def test_the_real_zstd_is_back_after_a_miss(tmp_path, cache, zstd):
    # arrange
    job = Runner(tmp_path, "first", cache)
    job.all(_downloads()[0])

    # act
    out = subprocess.run(["unzstd"], input="abc", env={"PATH": job.path}, capture_output=True, text=True)

    # assert
    assert out.stdout == "abc", out.stderr


def test_each_script_stands_once_in_a_file_and_every_step_runs_it():
    """GitHub starts no run for a file over 500 KB, and a job takes one file after another."""
    # arrange: three jobs that take the same file
    take = SPLIT[SPLIT.index("      release:"):]
    body = SPLIT + take.replace("      release:", "      second:") + take.replace("      release:", "      third:")

    # act
    text = _text(body)
    jobs = yaml.safe_load(text)["jobs"]

    # assert: the text once, under a name, and the same script in every job when the file is read
    for name, script in (("handoff-look-up", cachehandoff.ASK_SCRIPT), ("handoff-check", cachehandoff.KEPT_SCRIPT),
                         ("handoff-take", cachehandoff.TAKE_SCRIPT)):
        assert text.count(f"run: &{name} |\n") == 1 and text.count(f"run: *{name}\n") == 2
        assert sum(str(step.get("run", "")).startswith(script) for job in jobs.values() for step in job["steps"]) == 3
    assert "&handoff-pack" not in text  # one step runs it, so it needs no name


@pytest.mark.parametrize("name", ["mine", "handoff-take", "handoff-look-up"])
@pytest.mark.parametrize("bodies", [["echo one"], ["echo one", "echo two"], ["echo one", "echo one"]])
def test_a_script_of_the_product_that_writes_a_workflow_stays_as_it_is(name, bodies):
    # arrange: at every depth a line of the kernel's own can stand at, in a script and in a value of `env:`
    writes = "".join(f"cat > w{at}-{deep}.yml <<'EOF'\n{' ' * deep}run: &{name} |\n{' ' * deep}  {body}\nEOF\n"
                     for at, body in enumerate(bodies) for deep in range(9))
    data = yaml.safe_load(SPLIT)
    ci = data["workflows"]["ci"]
    ci["env"] = {"TEXT": writes}
    for job in ci["jobs"].values():
        job["steps"].append({"name": "Write a workflow", "run": writes})

    # act
    read = yaml.safe_load(_text(yaml.safe_dump(data)))

    # assert
    assert read["env"]["TEXT"] == writes
    assert [step["run"] for job in read["jobs"].values() for step in job["steps"]
            if step.get("name") == "Write a workflow"] == [writes] * 2


def test_a_script_of_the_product_that_begins_like_one_of_the_kernels_keeps_its_end():
    # arrange
    longer = cachehandoff.ASK_SCRIPT + "echo more\n"
    data = yaml.safe_load(SPLIT)
    for job in data["workflows"]["ci"]["jobs"].values():
        job["steps"].append({"name": "Mine", "run": longer})

    # act
    steps = [step for job in yaml.safe_load(_text(yaml.safe_dump(data)))["jobs"].values() for step in job["steps"]]

    # assert
    assert [step["run"] for step in steps if step.get("name") == "Mine"] == [longer] * 2
    assert sum(step.get("run") == cachehandoff.ASK_SCRIPT for step in steps) == 1


def test_a_file_github_would_not_start_is_refused_with_its_size(monkeypatch):
    # arrange
    size = len(_text().encode())
    monkeypatch.setattr(workflowgen, "MAX_BYTES", size)
    assert _text()
    monkeypatch.setattr(workflowgen, "MAX_BYTES", size - 1)

    # act / assert
    with pytest.raises(ValueError, match=rf"(?s)workflow 'ci' is {size:,} bytes.*no job.*{size - 1:,}.*cadence"):
        _text()


LONG = "test-native-windows"
PASSES = "simplon-advisory-test-native-windows-firn-windows-amd64-acceptance"


def _ids(made):
    return [step.body["id"] for step in made if "id" in step.body]


@pytest.mark.parametrize("ahead", ["", "x" * 120])
def test_no_step_id_is_longer_than_github_takes_and_each_reference_names_one(ahead):
    # arrange: the names a product had when GitHub refused its file over an id of 100 characters (si#1411)
    names = [f"{ahead}{PASSES}", f"{ahead}{PASSES}-two"]

    # act
    sides = [[*cachehandoff.send(name, "build/x", workflow="release"),
              *cachehandoff.receive(name, "build/x", job=LONG, unpack=workflowgen.UNPACK_SCRIPT)] for name in names]

    # assert
    ids = [each for made in sides for each in _ids(made)]
    assert len(set(ids)) == len(ids) and max(map(len, ids)) <= workflowgen.MAX_ID
    for made in sides:
        read = re.findall(r"steps\.([\w-]+)\.", json.dumps([step.body for step in made]))
        assert read and set(read) <= set(_ids(made))
    for name, made in zip(names, sides):
        assert set(re.findall(r"steps\.([\w-]+)\.", json.dumps(cachehandoff.outputs(name)))) <= set(_ids(made))


def test_an_id_that_fits_is_the_one_it_was():
    # act
    ids = _ids(cachehandoff.receive("app-linux", "build/x", job="build", unpack=workflowgen.UNPACK_SCRIPT))
    # assert
    assert "handoff-build-app-linux-asked" in ids


def test_the_ids_of_long_command_lines_fit_and_stay_apart():
    # arrange
    lines = ["test " + "very-long-name " * 9 + end for end in ("one", "two")]
    # act
    ids = cipipeline._leaf_ids([*lines, "test unit"])
    # assert
    assert len(set(ids.values())) == 3 and max(map(len, ids.values())) <= workflowgen.MAX_ID
    assert ids["test unit"] == "leaf_test_unit"


@pytest.mark.parametrize("where", ["job", "step"])
def test_an_id_github_would_not_take_is_refused_with_its_length(where):
    # arrange
    def document(length):
        name = "j" * length
        return {"jobs": {name if where == "job" else "build": {"steps": [{"id": name} if where == "step" else {}]}}}
    workflowgen._ids_fit(document(99), "workflow 'ci'")

    # act / assert
    with pytest.raises(ValueError, match="workflow 'ci'.*j{100}.*100 characters.*no job.*99"):
        workflowgen._ids_fit(document(100), "workflow 'ci'")


def test_a_workflow_with_a_job_name_github_would_not_take_is_not_rendered():
    # arrange
    data = yaml.safe_load(SPLIT)
    jobs = data["workflows"]["ci"]["jobs"]
    last = list(jobs)[-1]
    jobs["j" * 100] = jobs.pop(last)

    # act / assert
    with pytest.raises(ValueError, match="100 characters"):
        _text(yaml.safe_dump(data, sort_keys=False))


def test_the_cache_action_is_pinned_by_commit_with_its_version_beside_it():
    """The check before a fetch is written against what this one version calls."""
    # act
    lines = [line.strip().removeprefix("- ") for line in _text().splitlines() if "uses: actions/cache/" in line]

    # assert: and the download cache uses the same two
    assert (workflowgen.CACHE_RESTORE_ACTION, workflowgen.CACHE_SAVE_ACTION) == (
        cachehandoff.RESTORE_ACTION, cachehandoff.SAVE_ACTION)
    assert {line.split("@")[0] for line in lines} == {"uses: actions/cache/restore", "uses: actions/cache/save"}
    assert all(re.fullmatch(r"uses: actions/cache/(save|restore)@[0-9a-f]{40} # v\d+\.\d+\.\d+", line) for line in lines), lines


# --- the derived files ---------------------------------------------------------------------------------------------

_UNIT_ON_TWO = """
product: app
words: 2
ci:
  test:
    tasks:
      unit: { command: "test:suite", level: unit, type: functional, with: { paths: [t], requirements: r.txt, image: host }, unattended: true, ci: { python: ["3.12", "3.13"] } }
      report: { command: "test:report" }
"""


def _cached(text, tmp_path):
    return _files(text + "\nhandoffs: cache\n", tmp_path)


def test_the_test_results_of_every_job_and_cell_reach_the_report(tmp_path, cache, zstd):
    # arrange
    jobs = _cached(_UNIT_ON_TWO, tmp_path / "root")["ci.yml"]["jobs"]
    cells, = [name for name in jobs if name not in ("ci", "test-report", cachehandoff.CLEANUP_JOB)]
    needs = {}
    for name, value in (("ci", ""), (cells, "3.12"), (cells, "3.13")):
        runner = Runner(tmp_path, f"{name}{value}", cache)
        told = runner.value
        runner.value = lambda text, told=told, value=value: told(text.replace("${{ matrix.python }}", value))
        made = runner.ws / "build" / "reports" / "levels" / "test-unit"
        made.mkdir(parents=True)
        (made / "level.json").write_text(name + value)
        steps = [step for step in jobs[name]["steps"] if "simplon-handoff" in str(step)]
        assert runner.all(steps) == (4, True), runner.said
        for output, said in jobs[name]["outputs"].items():
            if output.startswith("handoff-"):
                if value and f"'{value}'" not in said:
                    continue
                needs.setdefault(name, {})[output] = runner.steps[re.search(r"steps\.([\w-]+)", said)[1]]["handed"]

    # act
    report = Runner(tmp_path, "report", cache, needs)
    taken = report.all([step for step in jobs["test-report"]["steps"] if "simplon-handoff" in str(step)
                        or "handoff-" in str(step)])

    # assert: each into a directory of its own, where `test:report` looks for them at any depth
    assert taken == (12, True), report.said
    got = (report.ws / "build" / "reports" / "jobs").rglob("level.json")
    assert sorted(file.read_text() for file in got) == ["ci", f"{cells}3.12", f"{cells}3.13"]


def test_a_missing_test_result_is_a_warning_and_the_report_is_still_made(tmp_path):
    # act
    jobs = _cached(_UNIT_ON_TWO, tmp_path)["ci.yml"]["jobs"]
    taking = [step for step in jobs["test-report"]["steps"] if re.search(r"needs\.|-kept\.", str(step.get("if")))]

    # assert
    assert len(taking) == 12 and all(step["continue-on-error"] is True for step in taking)
    # and one whose check was red is not fetched, though the job goes on
    checked = [re.findall(r"-(asked|kept)\.outcome == 'success' }}$", step["if"]) for step in taking]
    assert checked == 3 * [[], ["asked"], ["kept"], ["kept"]]


def test_the_advisory_records_reach_the_comparison_where_it_reads_them(tmp_path, cache, zstd):
    # arrange
    jobs = _cached(_ACROSS, tmp_path / "root")["release.yml"]["jobs"]
    needs = {}
    for name in ("test-native-macos", "test-native-windows"):
        steps = [step for step in jobs[name]["steps"] if "simplon-advisory-" in str(step)]
        runner = Runner(tmp_path, name, cache)
        file = runner.ws / steps[0]["env"]["HANDOFF_PATH"]
        file.parent.mkdir(parents=True)
        file.write_text(name)
        assert runner.all(steps) == (4, True), runner.said
        needs[name] = {key: runner.value(said) for key, said in jobs[name]["outputs"].items() if "advisory" in key}
    compare = jobs["advisory-across-cells"]["steps"]

    # act
    last = Runner(tmp_path, "compare", cache, needs)
    assert last.all(compare[:-1]) == (8, True), last.said

    # assert
    (group,) = yaml.safe_load(compare[-1]["env"]["COMPARE"])["groups"]
    assert [(last.ws / cell["dir"] / cell["record"]).read_text() for cell in group["cells"]] == [
        "test-native-macos", "test-native-windows"]


def test_no_derived_file_uses_the_artifact_storage_but_for_what_a_person_downloads(tmp_path):
    # act
    files = _cached(_ACROSS, tmp_path)
    left = {str(step["with"]["name"]) for file in files.values() for job in file["jobs"].values()
            for step in job.get("steps", []) if "upload-artifact@" in str(step.get("uses"))}

    # assert
    assert not any("simplon" in name or name.startswith("app") for name in left), left
    last = files["release.yml"]["jobs"][cachehandoff.CLEANUP_JOB]
    assert "advisory-across-cells" in last["needs"] and "advisory-across-cells" not in last["if"]
    assert "needs.release.result != 'failure'" in last["if"]


def test_the_release_grants_a_nightly_it_calls_what_its_last_job_asks_for(tmp_path):
    # act: GitHub refuses the whole run when a called file's job asks for more than its caller grants
    jobs = _cached(_PRODUCT.replace("NIGHTLIES\n", _ONE), tmp_path)["release.yml"]["jobs"]

    # assert
    called = [job for job in jobs.values() if "uses" in job]
    assert called and all(job["permissions"]["actions"] == "write" for job in called)


# --- si#1384 -----------------------------------------------------------------------------------------------------

READS = SPLIT.replace("    on: [push]\n", "    on: [push]\n    permissions: { contents: read }\n")
#: The job that builds and tests, without the one that publishes what it hands on.
TESTS = READS[:READS.index("      release:")]


def _emptied(text):
    return {job for job, body in yaml.safe_load(text)["jobs"].items()
            if workflowgen.EMPTY_NAME in [step.get("name") for step in body["steps"]]}


def test_the_job_that_fixes_the_releases_commit_starts_empty(tmp_path):
    """Every job of the release checks out the commit this one names."""
    # act
    jobs = _files(_ACROSS, tmp_path)["release.yml"]["jobs"]
    names = [step.get("name") or step.get("uses") for step in jobs["commit"]["steps"]]

    # assert: what another user left is given back first, or it could not be removed; and no container is looked for
    assert names[:3] == [workflowgen.RECLAIM_NAME, workflowgen.EMPTY_NAME, workflowgen.CHECKOUT_ACTION]
    assert "Ask whether a GitHub App cuts the tag" in names[3:]


def test_a_job_that_mints_an_app_token_and_starts_no_container_starts_empty_when_it_checks_out():
    # arrange
    minted = workflowgen.Step(verbatim={"uses": workflowgen.APP_TOKEN_ACTION})
    job = workflowgen.Job(name="one", runs_on="ghr-1", steps=(minted,), reap=False, prepared=True,
                          extras={"permissions": {"contents": "read"}})

    def names(each):
        workflow = workflowgen.Workflow(key="ci", path=".github/workflows/ci.yml", name="ci", on=["push"], jobs=(each,))
        text = workflowgen.render(workflow, manifest=LOADED, product="demo", source="demo.yaml", artifacts=ARTIFACTS)
        return [step.get("name") or step.get("uses") for step in yaml.safe_load(text)["jobs"]["one"]["steps"]]

    # act / assert: and one that checks nothing out has no workspace to empty
    assert names(job)[:3] == [workflowgen.RECLAIM_NAME, workflowgen.EMPTY_NAME, workflowgen.CHECKOUT_ACTION]
    assert names(dataclasses.replace(job, checkout=False)) == [workflowgen.APP_TOKEN_ACTION]


@pytest.mark.parametrize("cached", [False, True])
def test_a_job_that_builds_what_a_publishing_job_takes_starts_empty(cached):
    # act: no token here may write, and `release push-image` publishes with a credential of its own
    text = _text(READS, cached=cached)

    # assert: and the file says which of the two reasons it is
    assert _emptied(text) == {"test", "release"}
    assert text.count("a job that can publish takes files or its commit from this one") == 1


def test_a_job_nobody_publishes_from_keeps_its_workspace():
    # act / assert
    assert _emptied(_text(TESTS, cached=False)) == set()


def test_a_job_that_hands_a_pages_site_on_starts_empty():
    # arrange: the site crosses through GitHub's own pair, which the hand-off does not see
    body = TESTS + """\
      docs:
        runs-on: ubuntu-latest
        steps:
          - uses: actions/upload-pages-artifact@v3
"""

    # act / assert
    assert _emptied(_text(body, cached=False)) == {"docs"}
