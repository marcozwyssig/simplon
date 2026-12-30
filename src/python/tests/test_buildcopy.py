"""si#1311: a container build in a job that can publish runs in a throwaway copy of the product tree.

AAA; the name states the behaviour under test. The container is a stand-in here: a function that is handed the
directory the real `docker run` line mounts, and writes there. What a real build does in a real container is
`test_maven_pack_e2e.py`'s.
"""
import os
import posixpath
import subprocess
import types
from pathlib import Path

import pytest
import yaml

from simplon.adapters import docker
from simplon.kernel.run import Result
from simplon.manifest import artifactsection, catalogue as catalogue_mod, context
from simplon.manifest import load as manifest_mod
from simplon.manifest.context import ProductContext
from simplon.tasks import buildcopy, firnaggregate, maven, nuget, toolchain, vsix, workflowgen

IMAGE = "busybox:1.36"
TEXT = """
product: demo
words: 2
artifacts:
  out: { kind: directory, path: build/out }
  img: { kind: image, registry: ghcr.io/o, repository: app, dockerfile: Dockerfile, context: . }
ci:
  build:
    tasks:
      made: { command: "toolchain:run", produces: { out: out }, with: { image: "busybox:1.36", argv: [make] } }
      bare: { command: "toolchain:run", with: { image: "busybox:1.36", argv: [make] } }
      pathless: { command: "toolchain:run", produces: { out: img }, with: { image: "busybox:1.36", argv: [make] } }
"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    """A product tree with a file earlier steps wrote and git would not know, and no copy asked for."""
    root = tmp_path / "product"
    root.mkdir()
    subprocess.run(["git", "init", "-q", "--template=", "."], cwd=root, check=True)
    (root / ".git" / "hooks").mkdir(exist_ok=True)
    (root / "src").mkdir()
    (root / "src" / "main").write_text("source", encoding="utf-8")
    (root / "demo.sh").write_text("the tree's own", encoding="utf-8")
    (root / "demo.sh").chmod(0o755)
    (root / "build" / "earlier").mkdir(parents=True)
    (root / "build" / "earlier" / "input").write_text("input", encoding="utf-8")
    (root / "demo.yaml").write_text(TEXT, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, root / "demo.yaml"))
    monkeypatch.delenv(buildcopy.ENV, raising=False)
    return root


@pytest.fixture
def container(monkeypatch):
    """`container(work, rc)`: every `docker run` from here on calls `work(mounted directory)`; the lines are returned."""
    lines = []

    def install(work, rc=0):
        def run(argv, name="", **_):
            lines.append(argv)
            work(Path(argv[argv.index("-v") + 1].rsplit(":", 1)[0]))
            return Result(rc, "", "")
        monkeypatch.setattr(docker, "run_container", run)
        monkeypatch.setattr(docker, "ensure_docker", lambda *a, **k: None)
        for module in (maven, nuget):
            monkeypatch.setattr(module, "stream", lambda argv, **k: run(argv).rc)
        return lines
    return install


def _run(command):
    return toolchain.run_toolchain(types.SimpleNamespace(command_path=f"./demo.sh build {command}"),
                                   image=IMAGE, argv=["make"])


def _busy(tree):
    """A build that writes its output, and three places it did not declare."""
    (tree / "build" / "out").mkdir(parents=True, exist_ok=True)
    (tree / "build" / "out" / "made").write_text((tree / "build" / "earlier" / "input").read_text(), encoding="utf-8")
    (tree / "build" / "out" / "made").chmod(0o750)
    (tree / "demo.sh").write_text("changed", encoding="utf-8")
    (tree / ".git" / "hooks" / "new").write_text("changed", encoding="utf-8")
    (tree / "src" / "new").write_text("changed", encoding="utf-8")


def _copies(root):
    return list((root / "build").glob("build-copy*"))


def test_only_the_declared_output_comes_back_from_the_copy(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    lines = container(_busy)

    # act
    rc = _run("made")

    # assert: the output with its mode, an earlier step's file having been there to read, and the rest as it was
    assert rc == 0
    made = product / "build" / "out" / "made"
    assert made.read_text(encoding="utf-8") == "input" and made.stat().st_mode & 0o777 == 0o750
    assert (product / "demo.sh").read_text(encoding="utf-8") == "the tree's own"
    assert list((product / ".git" / "hooks").iterdir()) == [] and not (product / "src" / "new").exists()
    # and the copy is gone, having been mounted where the tree is mounted elsewhere
    assert _copies(product) == []
    (mounted,) = [line[line.index("-v") + 1] for line in lines]
    assert mounted.startswith(f"{product}/build/{buildcopy.DIRECTORY}/") and mounted.endswith("/tree:/work")


def test_without_the_switch_the_build_writes_into_the_tree_as_before(product, container):
    # arrange
    lines = container(_busy)

    # act: a command that declares nothing is no fault there either
    assert _run("made") == 0 and _run("bare") == 0

    # assert
    assert (product / "demo.sh").read_text(encoding="utf-8") == "changed"
    assert {line[line.index("-v") + 1] for line in lines} == {f"{product}:/work"} and _copies(product) == []


@pytest.mark.parametrize("command", ["bare", "pathless"])
def test_a_command_with_no_output_that_could_come_back_does_not_start(product, container, monkeypatch, capfd, command):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    lines = container(_busy)

    # act
    rc = _run(command)

    # assert
    said = capfd.readouterr()
    assert rc == 1 and lines == [] and "declares no output" in said.out + said.err


@pytest.mark.parametrize("before", [None, "an empty directory", "an earlier build's output"])
def test_a_green_run_that_left_a_declared_output_out_is_red_and_names_it(product, container, monkeypatch, capfd, before):
    # arrange: what is there already is no output of this run
    monkeypatch.setenv(buildcopy.ENV, "1")
    if before:
        (product / "build" / "out").mkdir()
    if before == "an earlier build's output":
        (product / "build" / "out" / "old").write_text("old", encoding="utf-8")
    container(lambda tree: None)

    # act
    rc = _run("made")

    # assert
    said = capfd.readouterr()
    assert rc == 1 and "wrote nothing at build/out" in said.out + said.err


def _track(root, *names):
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("committed", encoding="utf-8")
    subprocess.run(["git", "add", "-f", "--", *names], cwd=root, check=True)


def test_files_git_tracks_at_the_output_path_are_there_for_the_build_and_afterwards(product, container, monkeypatch):
    # arrange: two tracked files beside what an earlier build left, one name of each kind in one directory
    monkeypatch.setenv(buildcopy.ENV, "1")
    _track(product, "build/out/README.md", "build/out/deep/a[1]")
    (product / "build" / "out" / "deep" / "old").write_text("old", encoding="utf-8")
    (product / "build" / "out" / "gone").mkdir()
    seen = []

    def work(tree):
        seen.extend(sorted(p.relative_to(tree / "build" / "out").as_posix()
                           for p in (tree / "build" / "out").rglob("*") if p.is_file()))
        _busy(tree)
    container(work)

    # act
    rc = _run("made")

    # assert
    out = product / "build" / "out"
    assert rc == 0 and seen == ["README.md", "deep/a[1]"]
    assert (out / "README.md").read_text(encoding="utf-8") == "committed" and (out / "deep" / "a[1]").is_file()
    assert (out / "made").is_file() and not (out / "deep" / "old").exists() and not (out / "gone").exists()


@pytest.mark.parametrize("written, rc", [(None, 1), ("committed", 0)])
def test_a_run_that_touched_no_tracked_output_is_red_and_one_that_wrote_the_same_is_not(product, container,
                                                                                      monkeypatch, written, rc):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    _track(product, "build/out/README.md")

    def work(tree):
        if written:
            (tree / "build" / "out" / "README.md").write_text(written, encoding="utf-8")
    container(work)

    # act / assert
    assert _run("made") == rc
    assert (product / "build" / "out" / "README.md").read_text(encoding="utf-8") == "committed"


def test_a_git_that_cannot_say_what_it_tracks_stops_the_build(product, container, monkeypatch, capfd):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    _track(product, "build/out/README.md")
    (product / ".git" / "index").write_bytes(b"broken")
    lines = container(_busy)

    # act / assert
    assert _run("made") == 1 and lines == []
    assert "git could not say which files it tracks" in capfd.readouterr().err
    assert (product / "build" / "out" / "README.md").is_file() and _copies(product) == []


def test_a_red_run_keeps_its_code_and_what_it_wrote_as_output_comes_back(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    container(_busy, rc=3)

    # act / assert
    assert _run("made") == 3
    assert (product / "build" / "out" / "made").is_file() and _copies(product) == []


def _links(name, target):
    def work(tree):
        _busy(tree)
        os.symlink(target, tree / name)
    return work


def _out_is_a_link(tree):
    _busy(tree)
    os.rename(tree / "build" / "out", tree / "elsewhere")
    os.symlink("../elsewhere", tree / "build" / "out")


def _a_pipe(tree):
    _busy(tree)
    os.mkfifo(tree / "build" / "out" / "pipe")


@pytest.mark.parametrize("work, said", [
    (_links("build/out/up", "../../demo.sh"), "holds the link build/out/up"),
    (_links("build/out/abs", "/work/build/out/made"), "holds the link build/out/abs"),
    (_links("build/out/nowhere", "../later"), "holds the link build/out/nowhere"),
    (_out_is_a_link, "leads through a link, build/out"),
    (_a_pipe, "is no file, directory or link"),
])
def test_an_output_that_reaches_out_of_itself_does_not_come_back(product, container, monkeypatch, capfd, work, said):
    # arrange: an earlier build's output is in the tree
    monkeypatch.setenv(buildcopy.ENV, "1")
    (product / "build" / "out").mkdir()
    (product / "build" / "out" / "before").write_text("before", encoding="utf-8")
    container(work)

    # act
    rc = _run("made")

    # assert: red, named, and the output that was there untouched
    heard = capfd.readouterr()
    assert rc == 1 and said in heard.out + heard.err
    assert [p.name for p in (product / "build" / "out").iterdir()] == ["before"]
    assert _copies(product) == []


def test_a_tree_directory_a_command_mounts_elsewhere_is_the_copys(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    lines = container(_busy)

    # act
    rc = toolchain.run_toolchain(types.SimpleNamespace(command_path="./demo.sh build made"), image=IMAGE,
                                 argv=["make"], mounts=["src:/work/laid/over"])

    # assert: both mounts come from one copy, and no line names the tree itself
    assert rc == 0
    sources = [line.rsplit(":", 1)[0] for line in (lines[0][i + 1] for i, word in enumerate(lines[0]) if word == "-v")]
    assert len(sources) == 2 and all(f"/build/{buildcopy.DIRECTORY}/" in source for source in sources), sources


def test_a_file_that_comes_back_runs_as_whoever_starts_it(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")

    def work(tree):
        _busy(tree)
        (tree / "build" / "out" / "made").chmod(0o6755)
    container(work)

    # act / assert
    assert _run("made") == 0 and (product / "build" / "out" / "made").stat().st_mode & 0o7777 == 0o755


def test_a_read_only_output_comes_back_read_only_and_can_be_replaced(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")

    def work(tree):
        _busy(tree)
        (tree / "build" / "out").chmod(0o555)
    container(work)

    # act / assert: twice, the second time over the first one's
    assert _run("made") == 0 and _run("made") == 0
    assert (product / "build" / "out").stat().st_mode & 0o777 == 0o555 and _copies(product) == []
    (product / "build" / "out").chmod(0o755)


def test_a_failed_move_is_said_and_not_a_traceback(product, container, monkeypatch, capfd):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    container(_busy)
    monkeypatch.setattr(buildcopy.shutil, "move", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left")))

    # act
    rc = _run("made")

    # assert
    said = capfd.readouterr()
    assert rc == 1 and "could not be brought back" in said.err and "No space left" in said.err
    assert _copies(product) == []


def test_a_file_name_does_not_start_a_line_of_its_own(product, container, monkeypatch, capfd):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    container(_links("build/out/a\n::notice::b", "/"))

    # act
    rc = _run("made")

    # assert
    said = capfd.readouterr()
    assert rc == 1 and "a\\n::notice::b" in said.err
    assert not [line for line in (said.out + said.err).splitlines() if line.startswith("::")]


def test_a_link_inside_the_output_comes_back_as_the_link_it_is(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    container(_links("build/out/again", "made"))

    # act / assert
    assert _run("made") == 0
    assert os.readlink(product / "build" / "out" / "again") == "made"


def test_an_interrupted_build_leaves_neither_its_copy_nor_its_output(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")

    def interrupted(tree):
        _busy(tree)
        raise KeyboardInterrupt
    container(interrupted)

    # act / assert
    with pytest.raises(KeyboardInterrupt):
        _run("made")
    assert _copies(product) == [] and not (product / "build" / "out").exists()


def test_a_directory_the_build_made_read_only_is_removed_with_the_copy(product, container, monkeypatch):
    # arrange: the shape of a module cache
    monkeypatch.setenv(buildcopy.ENV, "1")

    def work(tree):
        _busy(tree)
        (tree / "cache" / "module").mkdir(parents=True)
        (tree / "cache" / "module" / "a").write_text("a", encoding="utf-8")
        (tree / "cache" / "module").chmod(0o555)
        (tree / "cache").chmod(0o555)
    container(work)

    # act / assert
    assert _run("made") == 0 and _copies(product) == []


def test_a_copy_another_run_left_behind_is_not_copied_again(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    left = product / "build" / buildcopy.DIRECTORY / "old" / "tree"
    left.mkdir(parents=True)
    seen = []
    container(lambda tree: (seen.append((tree / "build" / buildcopy.DIRECTORY).exists()), _busy(tree)))

    # act / assert: and it is not this run's to remove
    assert _run("made") == 0
    assert seen == [False] and left.is_dir()


def test_a_socket_in_the_tree_is_left_out_and_an_unreadable_tree_is_red(product, container, monkeypatch, capfd):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    os.mkfifo(product / "pipe")
    lines = container(_busy)

    # act / assert: the pipe is no reason to fail
    assert _run("made") == 0 and len(lines) == 1

    # arrange / act / assert: a file that cannot be copied is, before anything is started
    monkeypatch.setattr(buildcopy.shutil, "copytree", lambda *a, **k: (_ for _ in ()).throw(
        buildcopy.shutil.Error([("src/main", "x", "Permission denied")])))
    assert _run("made") == 1 and len(lines) == 1
    said = capfd.readouterr()
    assert "could not be copied: src/main: x: Permission denied" in said.out + said.err and _copies(product) == []


def test_an_output_path_that_covers_what_later_steps_run_is_refused(product, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")

    # act / assert
    with pytest.raises(ValueError, match="'build' covers what later steps"):
        with buildcopy.tree("build x", ["build"]):
            pass


@pytest.mark.parametrize("returns", [["build/out", "build/out/sub"], ["build/out/sub", "build/out"],
                                     ["build/out", "build/out"]])
def test_outputs_that_overlap_are_refused_before_anything_runs(product, monkeypatch, returns):
    monkeypatch.setenv(buildcopy.ENV, "1")
    with pytest.raises(ValueError, match="overlap"):
        with buildcopy.tree("build x", returns):
            pass


@pytest.mark.parametrize("path", ["made", "made/build-copy", "made/build-copy/x"])
def test_an_output_that_covers_the_copies_is_refused(product, monkeypatch, path):
    """The output root is the product's to name (`output:`), and the copies lie below it."""
    monkeypatch.setenv(buildcopy.ENV, "1")
    (product / "demo.yaml").write_text("output: made\n" + TEXT, encoding="utf-8")
    with pytest.raises(ValueError, match="where the throwaway copies of the tree lie"):
        with buildcopy.tree("build x", [path]):
            pass


@pytest.mark.parametrize("value", ["0", "true", "yes"])
def test_a_mistyped_switch_is_refused_and_not_read_as_off(product, monkeypatch, value):
    monkeypatch.setenv(buildcopy.ENV, value)
    with pytest.raises(ValueError, match=f"{buildcopy.ENV} is '{value}'"):
        buildcopy.wanted()


# --- the tasks that name their own output -------------------------------------------------------------------


def _packs(product, entry):
    data = {"product": "demo", "words": 2, "artifacts": {"it": entry}}
    (product / "demo.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def test_a_maven_pack_brings_its_staging_directory_back_and_nothing_else(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    _packs(product, {"kind": "maven", "registry": "maven.pkg.github.com/o/r", "image": "gradle:9.7.1-jdk21",
                     "group": "g", "modules": ["core"], "path": "build/maven"})

    def gradle(tree):
        assert (tree / maven.GRADLE_HOME / maven.INIT_SCRIPT).is_file(), "the init script is not in the copy"
        at = tree / "build" / "maven" / "g" / "core" / "1.2.3"
        at.mkdir(parents=True)
        for ending in ("jar", "pom"):
            (at / f"core-1.2.3.{ending}").write_text("x", encoding="utf-8")
        (tree / "demo.sh").write_text("changed", encoding="utf-8")
    container(gradle)

    # act / assert
    assert maven.pack("it", tag="v1.2.3") == 0
    assert (product / "build" / "maven" / "g" / "core" / "1.2.3" / "core-1.2.3.jar").is_file()
    assert (product / "demo.sh").read_text(encoding="utf-8") == "the tree's own" and _copies(product) == []


def test_a_nuget_pack_brings_its_package_back_and_nothing_else(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    monkeypatch.setattr(nuget.githubpackages, "token", lambda *a, **k: "placeholder")
    (product / "src" / "it.csproj").write_text("<Project/>", encoding="utf-8")
    _packs(product, {"kind": "nuget", "registry": "nuget.pkg.github.com/o", "source_name": "gh",
                     "image": "mcr.microsoft.com/dotnet/sdk:9.0", "project": "src/it.csproj", "path": "build/nuget"})

    def dotnet(tree):
        (tree / "build" / "nuget" / "It.1.2.3.nupkg").write_text("x", encoding="utf-8")
        (tree / "src" / "obj").mkdir()
    container(dotnet)

    # act / assert
    assert nuget.pack("it", tag="v1.2.3") == 0
    assert [p.name for p in (product / "build" / "nuget").iterdir()] == ["It.1.2.3.nupkg"]
    assert not (product / "src" / "obj").exists() and _copies(product) == []


def test_the_editor_binary_is_built_at_the_roots_own_path_and_its_directory_comes_back(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    (product / "editor").mkdir()
    (product / "editor" / "firn.toml").write_text("", encoding="utf-8")

    def firn(tree):
        at = tree / posixpath.dirname(firnaggregate.BINARY)
        at.mkdir(parents=True)
        (at / "firn").write_text("binary", encoding="utf-8")
        (at / "lsp.args").write_text("args", encoding="utf-8")
        (tree / "editor" / "elsewhere").write_text("x", encoding="utf-8")
    lines = container(firn)

    # act
    rc = firnaggregate.build(types.SimpleNamespace(command_path="./demo.sh build editor"),
                             image="ghcr.io/marcozwyssig/firn-builder:v0.28.1")

    # assert: `lsp.args` holds absolute paths, so the container sees the root's path and not the copy's
    assert rc == 0
    assert (product / firnaggregate.BINARY).is_file() and (product / firnaggregate.ARGUMENTS).is_file()
    assert not (product / "editor" / "elsewhere").exists()
    (line,) = lines
    assert line[line.index("-v") + 1].endswith(f"/tree:{product}") and line[line.index("-w") + 1] == str(product)


def test_an_editor_build_that_wrote_nothing_is_red_beside_an_earlier_binary(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    (product / posixpath.dirname(firnaggregate.BINARY)).mkdir(parents=True)
    (product / "editor" / "firn.toml").write_text("", encoding="utf-8")
    (product / firnaggregate.BINARY).write_text("old", encoding="utf-8")
    container(lambda tree: None)

    # act / assert
    assert firnaggregate.build(types.SimpleNamespace(command_path="./demo.sh build editor"),
                               image="ghcr.io/marcozwyssig/firn-builder:v0.28.1") == 1


def test_an_extension_is_installed_and_packed_in_one_copy(product, container, monkeypatch):
    # arrange
    monkeypatch.setenv(buildcopy.ENV, "1")
    (product / "ext").mkdir()
    (product / "ext" / "package.json").write_text('{"name": "e", "publisher": "p", "version": "0.0.0"}', encoding="utf-8")
    _packs(product, {"kind": "vsix", "path": "build/e.vsix", "extension": "ext", "image": "node:22.21.1"})

    def node(tree):
        if (tree / "ext" / "node_modules").exists():
            (tree / "build" / "e.vsix").write_text("package", encoding="utf-8")
            return
        (tree / "ext" / "node_modules" / ".bin").mkdir(parents=True)
        (tree / "ext" / "node_modules" / ".bin" / "vsce").write_text("", encoding="utf-8")
    lines = container(node)

    # act / assert
    assert vsix.pack("it", tag="v1.2.3") == 0
    assert (product / "build" / "e.vsix").read_text(encoding="utf-8") == "package"
    assert not (product / "ext" / "node_modules").exists() and _copies(product) == []
    assert len(lines) == 2 and len({line[line.index("-v") + 1] for line in lines}) == 1


# --- the workflow that switches it on -----------------------------------------------------------------------


def _render(command, permissions, env=""):
    text = f"""
workflows:
  ci:
    exception: "a test fixture"
    on: [push]
    jobs:
      one:
        runs-on: ubuntu-latest
        permissions: {{ {permissions} }}
        {env}
        steps:
          - command: build {command}
"""
    loaded = manifest_mod.load(TEXT, catalogue=catalogue_mod.load(), manifest_path="demo.yaml")
    rendered = workflowgen.render(workflowgen.parse(yaml.safe_load(text))[0], manifest=loaded, product="demo",
                                  source="demo.yaml", artifacts=artifactsection.declared(yaml.safe_load(TEXT)))
    return yaml.safe_load(rendered)["jobs"]["one"]


def test_a_job_that_can_publish_switches_the_copy_on_and_no_other_does():
    # act / assert: a product's own value for the name does not switch it off
    assert _render("made", "contents: write", 'env: { DELIVERY_BUILD_COPY: "", MINE: a }')["env"] == {
        "DELIVERY_BUILD_COPY": "1", "MINE": "a"}
    assert "env" not in _render("made", "contents: read")


def test_a_job_that_can_publish_switches_it_on_with_no_command_of_its_own_named():
    """A verbatim step may run the launcher too, and nothing reads what it runs."""
    text = """
workflows:
  ci:
    exception: "a test fixture"
    on: [push]
    jobs:
      one: { runs-on: ubuntu-latest, permissions: { contents: write }, steps: [{ run: ./demo.sh build made }] }
"""
    loaded = manifest_mod.load(TEXT, catalogue=catalogue_mod.load(), manifest_path="demo.yaml")
    job = yaml.safe_load(workflowgen.render(workflowgen.parse(yaml.safe_load(text))[0], manifest=loaded, product="demo",
                                            source="demo.yaml", artifacts={}))["jobs"]["one"]
    assert job["env"] == {"DELIVERY_BUILD_COPY": "1"}


@pytest.mark.parametrize("command", ["bare", "pathless"])
def test_a_build_that_declares_no_output_is_refused_in_a_job_that_can_publish_alone(command):
    # act / assert
    with pytest.raises(ValueError, match=f"workflow 'ci', job 'one': 'build {command}' declares no output"):
        _render(command, "contents: write")
    assert _render(command, "contents: read")["steps"]
