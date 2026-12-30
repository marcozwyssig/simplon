"""si#672: what a `toolchain:run` command need not do again, and what has to be there before it runs.

Docker stands in as a function over the mounted tree, the way `test_buildcopy` does it; `test_uptodate_e2e` runs real containers."""
from __future__ import annotations

import types
from pathlib import Path

import pytest

from simplon.adapters import docker
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import buildcopy, toolchain, uptodate

IMAGE = "busybox:1.36"
TEXT = """
product: demo
words: 2
artifacts:
  out: { kind: file, path: gen/out }
  gate: { kind: image, local: "demo-gate:1", dockerfile: Dockerfile, context: . }
ci:
  build:
    tasks:
      made: { command: "toolchain:run", produces: { out: out }, with: { image: "busybox:1.36", argv: [make] } }
      bare: { command: "toolchain:run", with: { image: "busybox:1.36", argv: [make] } }
      gate-image: { command: "build:image", with: { name: gate } }
"""
PREPARE = {"argv": ["npm", "ci"], "inputs": ["package-lock.json"], "makes": ["node_modules"]}


@pytest.fixture
def product(tmp_path, monkeypatch):
    root = tmp_path / "product"
    (root / "src").mkdir(parents=True)
    (root / "src" / "main").write_text("source", encoding="utf-8")
    (root / "package-lock.json").write_text("{}", encoding="utf-8")
    (root / "demo.yaml").write_text(TEXT, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, root / "demo.yaml"))
    monkeypatch.delenv(buildcopy.ENV, raising=False)
    return root


@pytest.fixture
def daemon(monkeypatch):
    """What ran, by its first word, and the images the daemon has."""
    it = types.SimpleNamespace(ran=[], images={IMAGE: "sha256:1"}, rc=0, writes=True)

    def container(argv, name="", **_):
        tree = Path(argv[argv.index("-v") + 1].rsplit(":", 1)[0]) if "-v" in argv else None
        word = argv[argv.index(IMAGE) + 1] if IMAGE in argv else argv[-1]
        it.ran.append(word)
        if tree is not None and it.writes and it.rc == 0:
            if word == "npm":
                (tree / "node_modules").mkdir(exist_ok=True)
            else:
                (tree / "gen").mkdir(exist_ok=True)
                (tree / "gen" / "out").write_text("made", encoding="utf-8")
        return Result(it.rc, "", "")

    monkeypatch.setattr(docker, "run_container", container)
    monkeypatch.setattr(docker, "user_args", lambda: [])
    monkeypatch.setattr(uptodate, "run", lambda argv, **_: Result(0 if argv[-1] in it.images else 1,
                                                                  it.images.get(argv[-1], ""), ""))
    return it


def _run(command="made", **more):
    return toolchain.run_toolchain(types.SimpleNamespace(command_path=f"./demo.sh build {command}"),
                                   **{"image": IMAGE, "argv": ["make"], **more})


def test_a_second_run_with_the_same_inputs_runs_nothing_and_says_so(product, daemon, capsys):
    # act
    rcs = [_run(inputs=["src"]), _run(inputs=["src"])]

    # assert
    assert rcs == [0, 0] and daemon.ran == ["make"]
    assert "up to date, nothing was run: gen/out" in "".join(capsys.readouterr())


@pytest.mark.parametrize("change", ["content", "new", "gone", "moved", "output", "image", "line", "extra", "executable"])
def test_whatever_decides_the_output_makes_it_run_again(product, daemon, change):
    # arrange
    (product / "src" / "other").write_text("x", encoding="utf-8")
    _run(inputs=["src"])
    more = {}

    # act
    if change == "content":
        (product / "src" / "main").write_text("sourcE", encoding="utf-8")
    elif change == "new":
        (product / "src" / "new").write_text("", encoding="utf-8")
    elif change == "gone":
        (product / "src" / "other").unlink()
    elif change == "moved":
        (product / "src" / "other").rename(product / "src" / "another")
    elif change == "output":
        (product / "gen" / "out").unlink()
    elif change == "image":
        daemon.images[IMAGE] = "sha256:2"
    elif change == "line":
        more = {"argv": ["make", "all"]}
    elif change == "extra":
        more = {"extra": ["--more"]}
    elif change == "executable":
        (product / "src" / "main").chmod(0o755)
    rc = _run(inputs=["src"], **more)

    # assert
    assert rc == 0 and daemon.ran == ["make", "make"]


def test_a_red_run_is_not_up_to_date_although_an_earlier_output_is_there(product, daemon):
    # arrange: green, then red with other sources, then the first sources again
    _run(inputs=["src"])
    (product / "src" / "main").write_text("broken", encoding="utf-8")
    daemon.rc = 2
    red = _run(inputs=["src"])
    (product / "src" / "main").write_text("source", encoding="utf-8")
    daemon.rc = 0

    # act
    rc = _run(inputs=["src"])

    # assert: the red run may have left half an output
    assert (red, rc) == (2, 0) and len(daemon.ran) == 3


def test_an_output_among_the_inputs_does_not_make_it_run_for_ever(product, daemon):
    # arrange
    (product / "gen").mkdir()

    # act
    _run(inputs=["src", "gen", "demo.yaml"])
    _run(inputs=["src", "gen", "demo.yaml"])

    # assert
    assert daemon.ran == ["make"]


@pytest.mark.parametrize(("command", "more", "said"), [
    ("bare", {"inputs": ["src"]}, "declares none"),
    ("made", {"inputs": ["nowhere"]}, "'nowhere' is not there"),
    ("made", {"inputs": "src"}, "must be a list of paths"),
    ("made", {"inputs": ["/etc"]}, "must be relative"),
    ("made", {"prepare": {"argv": ["x"]}}, "takes exactly `argv:`, `inputs:`, `makes:`"),
    ("made", {"prepare": {**PREPARE, "argv": "npm ci"}}, "must be a list of words"),
    ("made", {"tools": "npm"}, "must be a list of program names"),
])
def test_a_broken_declaration_is_refused_before_anything_runs(product, daemon, capsys, command, more, said):
    # act
    rc = _run(command, **more)

    # assert
    assert rc == 1 and daemon.ran == [] and said in "".join(capsys.readouterr())


def test_a_declared_output_that_is_not_there_is_red_in_every_run(product, daemon, capsys):
    # arrange
    daemon.writes = False

    # act
    rc = _run()

    # assert
    assert rc == 1 and "exited 0 and wrote nothing at gen/out" in "".join(capsys.readouterr())


def test_several_commands_prepare_one_directory_once(product, daemon):
    # act
    rcs = [_run("bare", prepare=PREPARE), _run("made", prepare=PREPARE)]

    # assert
    assert rcs == [0, 0] and daemon.ran == ["npm", "make", "make"]


def test_what_is_prepared_is_made_again_when_its_input_changes_and_when_it_changes_back(product, daemon):
    # arrange: two commands with different contents in between; a record per command would call the last one up to date
    lock = product / "package-lock.json"
    _run("bare", prepare=PREPARE)
    lock.write_text("{1}", encoding="utf-8")
    _run("made", prepare=PREPARE)
    lock.write_text("{}", encoding="utf-8")

    # act
    _run("bare", prepare=PREPARE)

    # assert
    assert daemon.ran.count("npm") == 3


@pytest.mark.parametrize(("rc", "writes", "said"), [(3, True, "the command itself did not run"),
                                                     (0, False, "made nothing at node_modules")])
def test_a_preparation_that_fails_stops_the_command(product, daemon, capsys, rc, writes, said):
    # arrange
    daemon.rc, daemon.writes = rc, writes

    # act
    got = _run("bare", prepare=PREPARE)

    # assert
    assert got == 1 and daemon.ran == ["npm"] and said in "".join(capsys.readouterr())


def test_a_job_that_can_publish_skips_nothing_and_keeps_no_record(product, daemon, monkeypatch):
    # arrange: everything is up to date in the tree
    _run(inputs=["src"], prepare=PREPARE)
    kept = {path: path.read_text() for path in (product / "build" / uptodate.DIRECTORY).glob("*") if path.suffix != ".lock"}
    monkeypatch.setenv(buildcopy.ENV, buildcopy.ON)
    daemon.ran.clear()

    # act
    rc = _run(inputs=["src"], prepare=PREPARE)

    # assert
    assert rc == 0 and daemon.ran == ["npm", "make"] and len(kept) == 2
    assert {path: path.read_text() for path in kept} == kept


def test_an_image_only_this_machine_builds_is_refused_with_the_command_that_builds_it(product, daemon, capsys):
    # act
    rc = _run("bare", image="demo-gate:1")

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1 and daemon.ran == []
    assert "demo-gate:1 is not on this machine" in said and "`./demo.sh build gate-image`" in said


def test_an_image_without_a_needed_program_is_refused_by_name(product, daemon, monkeypatch, capsys):
    # arrange
    monkeypatch.setattr(docker, "run_container", lambda argv, name, **_: Result(0, "npm\n", ""))

    # act
    rc = _run("bare", tools=["npm", "sh"])

    # assert
    assert rc == 1 and f"{IMAGE} has no npm" in "".join(capsys.readouterr())


def test_what_the_preparation_reads_is_an_input_too_and_what_it_makes_is_none(product, daemon):
    # arrange: the inputs hold the directory the preparation makes
    prepare = {**PREPARE, "makes": ["src/node_modules"]}
    (product / "src" / "node_modules").mkdir()
    _run(inputs=["src"], prepare=prepare)
    (product / "src" / "node_modules" / "installed").write_text("x", encoding="utf-8")

    # act
    _run(inputs=["src"], prepare=prepare)
    unchanged = list(daemon.ran)
    (product / "package-lock.json").write_text("{1}", encoding="utf-8")
    _run(inputs=["src"], prepare=prepare)

    # assert
    assert unchanged == ["npm", "make"] and daemon.ran == ["npm", "make", "npm", "make"]


def _link(at: Path, to: str) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.symlink_to(to)


@pytest.mark.parametrize(("links", "changed", "inputs"), [
    ({"src/shared": "../lib"}, "lib/deep/a", ["src"]), ({"src/one": "../lib/deep/a"}, "lib/deep/a", ["src"]),
    ({"src/first": "second", "src/second": "../lib"}, "lib/deep/a", ["src"]), ({"entry": "lib"}, "lib/deep/a", ["entry"]),
    ({"src/back": "..", "lib/again": "../src"}, "lib/deep/a", ["src"]), ({"src/away": "../../outside.txt"}, "../outside.txt", ["src"]),
])
def test_a_change_behind_a_link_makes_it_run_again(product, daemon, links, changed, inputs):
    # arrange
    (product / "lib" / "deep").mkdir(parents=True)
    (product / "lib" / "deep" / "a").write_text("1", encoding="utf-8")
    (product.parent / "outside.txt").write_text("1", encoding="utf-8")
    for at, to in links.items():
        _link(product / at, to)

    # act
    first = [_run(inputs=inputs), _run(inputs=inputs)]
    before = len(daemon.ran)
    (product / changed).write_text("2", encoding="utf-8")
    again = _run(inputs=inputs)

    # assert
    assert first == [0, 0] and before == 1 and again == 0 and len(daemon.ran) == 2


def test_a_link_that_leads_nowhere_or_in_a_circle_ends(product, daemon):
    # arrange
    for at, to in {"src/none": "gone", "src/round": "round", "src/self": "."}.items():
        _link(product / at, to)

    # act / assert
    assert [_run(inputs=["src"]), _run(inputs=["src"])] == [0, 0] and daemon.ran == ["make"]


@pytest.mark.parametrize("to", ["../gen/out", "../build", "../build/deep", "../.git"])
def test_a_link_into_what_is_built_is_refused_among_the_inputs_and_followed_as_one(product, daemon, capsys, to):
    # arrange
    for name in ("build/deep", ".git", "gen"):
        (product / name).mkdir(parents=True)
    (product / "build" / "deep" / "a").write_text("1", encoding="utf-8")
    (product / "gen" / "out").write_text("made", encoding="utf-8")
    _link(product / "src" / "made", to)

    # act
    among = _run(inputs=["src"])
    ran = list(daemon.ran)
    named = [_run(inputs=["src/made"]), _run(inputs=["src/made"])]
    (product / "build" / "deep" / "a").write_text("2", encoding="utf-8")
    changed = _run(inputs=["src/made"])

    # assert
    assert among == 1 and ran == [] and "src/made, which leads to what is built here" in "".join(capsys.readouterr())
    assert named == [0, 0] and changed == 0 and len(daemon.ran) == (2 if "build" in to else 1)


def test_an_input_nobody_can_say_the_content_of_is_refused_by_name(product, daemon, monkeypatch, capsys):
    # arrange: a directory outside of the product, and a file this user may not read
    (product.parent / "outside").mkdir()
    _link(product / "src" / "away", "../../outside")
    linked = _run(inputs=["src"])
    (product / "src" / "away").unlink()

    def denied(self):
        raise PermissionError(13, "Permission denied", str(self))
    monkeypatch.setattr(Path, "read_bytes", denied)
    unreadable = _run(inputs=["src"])

    # act / assert
    said = "".join(capsys.readouterr())
    assert (linked, unreadable) == (1, 1) and daemon.ran == []
    assert "src/away" in said and "outside of the product" in said and "Permission denied" in said


def test_a_command_without_inputs_that_writes_the_same_output_ends_what_was_known_of_it(product, daemon):
    # arrange
    _run(inputs=["src"])

    # act
    _run(argv=["other"])
    _run(inputs=["src"])

    # assert
    assert daemon.ran == ["make", "other", "make"]


def test_an_image_with_a_registry_too_is_not_said_to_be_in_none(product, daemon, capsys):
    # arrange
    (product / "demo.yaml").write_text(TEXT.replace('local: "demo-gate:1"', 'local: "demo-gate:1", registry: ghcr.io, repository: a/b'),
                                       encoding="utf-8")

    # act
    rc = _run(image="demo-gate:1")

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1 and "is not on this machine" in said and "build gate-image" in said and "registry" not in said
