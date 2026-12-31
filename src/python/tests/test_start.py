"""The making of a new product out of an image's files (si#1461): the folder it happens in, the commands that finish it, and what the
person's folder holds afterwards, or does not. The new product's commands are staged here, and so is firn's answer; `test_start_e2e.py`
runs both. AAA throughout."""
import hashlib
import io
import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

import starterimage
from simplon.adapters import modelstart
from simplon.cli import start
from simplon.kernel.run import Result
from simplon.manifest.startchoices import StartRefused

LIBRARY = b"a wheel"
MANIFEST = f"""product: ledger
words: 2
layout: {{ template: 1 }}
commands:
  note: {{ impl: "orchestrator.note:write", help: "Write the note", unattended: true }}
ci:
  build:
    tasks:
      library: {{ command: "build:fetch", produces: {{ file: library }}, help: "Fetch the library" }}
      note: {{ command: note, help: "Write the note" }}
artifacts:
  library: {{ kind: file, path: build/library/library.whl, url: "https://library.invalid/library.whl", sha256: "{hashlib.sha256(LIBRARY).hexdigest()}" }}
"""
FILES = {"README.md": b"# Kassenbuch\n", ".gitignore": b"/scratch/\n", "src/firn/delivery/ledger.firn": b"package product.ledger\n",
         "src/text/title.txt": "Kassenb\u00fcch\n".encode()}
FINISH = ("build library", "build note")
COMMANDS = ["support launchers", *FINISH, "support completion", "support claude md", "support github workflows"]


class Commands:
    """The new product's commands: `does` is what one of them does in its folder, and each writes a file as a real one would."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.does = {}

    def __call__(self, argv, *, cwd, env, inherit, input_text, timeout, terminal):
        command, folder = " ".join(argv[1:]), Path(cwd)
        assert Path(argv[0]).parent == folder and inherit is False and input_text == "" and timeout == start.STEP
        self.calls.append((command, dict(env)))
        (folder / "build").mkdir(exist_ok=True)
        (folder / "build" / "log").write_text(command, encoding="utf-8")
        (folder / "deploy" / command.replace(" ", "-")).parent.mkdir(exist_ok=True)
        (folder / "deploy" / command.replace(" ", "-")).write_text("made\n", encoding="utf-8")
        return self.does.get(command, lambda folder: Result(0, "", ""))(folder) or Result(0, "", "")


@pytest.fixture
def commands(monkeypatch):
    staged = Commands()
    monkeypatch.setattr(start, "run", staged)
    monkeypatch.setenv(modelstart.RESULT_ENV, "")
    monkeypatch.setenv(modelstart.SAID_ENV, "")
    monkeypatch.setattr(modelstart, "remove_at_the_end", lambda: None)
    monkeypatch.setattr(modelstart, "_written", [])
    monkeypatch.setattr(modelstart, "_generated", lambda product, root: (MANIFEST, ""))
    return staged


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def _make(target: Path, files=None, **more) -> "list[str]":
    return start.make("ledger", target, FILES if files is None else files, **{"finish": FINISH, **more}).files


def _refusal(target: Path, files=None, **more) -> str:
    with pytest.raises(StartRefused) as refused:
        _make(target, files, **more)
    return str(refused.value)


# ---- what is there afterwards --------------------------------------------------------------------------


def test_the_whole_product_is_there_and_staged_and_nothing_else(commands, tmp_path, capsys):
    # arrange
    target = tmp_path / "new" / "ledger"

    # act
    made = _make(target)

    # assert: what git ignores stays behind, and so does the folder of the run
    files = starterimage.files(target)
    assert sorted(files) == sorted(made) == sorted(_git(target, "diff", "--cached", "--name-only").split())
    assert {"ledger.sh", "ledger.cmd", "src/python/orchestrator/requirements.txt", "src/text/title.txt", "deploy/build-note"} < set(files)
    assert "ledger.yaml" not in files and not [path for path in files if path.startswith("build/")]
    assert files["src/text/title.txt"] == FILES["src/text/title.txt"]
    assert sorted(path.name for path in target.iterdir()) == [".git", ".gitignore", "README.md", "deploy", "ledger.cmd", "ledger.sh", "src", "tests"]
    assert (target / "ledger.sh").stat().st_mode & 0o777 == 0o755 and not (target / "README.md").stat().st_mode & 0o111
    assert _git(target, "symbolic-ref", "HEAD") == "refs/heads/main\n"
    assert [line.split()[-1] for line in capsys.readouterr().err.splitlines()] == ["ok"] * (len(COMMANDS) + 3)


def test_the_commands_run_in_order_between_simplons_own(commands, tmp_path):
    # act
    _make(tmp_path / "ledger")

    # assert
    assert [command for command, _ in commands.calls] == COMMANDS


def test_the_commands_do_not_see_what_belongs_to_the_caller(commands, tmp_path, monkeypatch):
    # arrange
    for name in ("LAUNCH_ROOT", "LAUNCH_PRODUCT", "DELIVERY_ROUTE", "DELIVERY_MODEL_RESULT", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV",
                 "SIMPLON_PLUGIN_STEP", "GIT_LITERAL_PATHSPECS", "LEDGER_ENV"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("PIP_INDEX_URL", "https://index.invalid/")
    monkeypatch.setenv("DELIVERY_DOCKER_BOOTSTRAP", "1")

    # act
    _make(tmp_path / "ledger", variables={"LIBRARY_TOKEN": "t"})

    # assert: what the product's own commands need is not simplon's to see
    seen = dict(commands.calls)
    assert [command for command in COMMANDS if "LIBRARY_TOKEN" in seen[command]] == list(FINISH)
    env = seen["build note"]
    assert start.STEP >= 600, "a command that loads images takes minutes"
    assert not [name for name in env if name.startswith(("LAUNCH_", "DELIVERY_")) and name not in start.MACHINE
                or name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "SIMPLON_PLUGIN_STEP", "GIT_LITERAL_PATHSPECS", "LEDGER_ENV")]
    assert env["DELIVERY_DOCKER_BOOTSTRAP"] == "1", "what a person sets for the machine stays"
    assert env["PIP_INDEX_URL"] == "https://index.invalid/" and env["LIBRARY_TOKEN"] == "t" and env["PATH"] == os.environ["PATH"]


def test_a_repository_that_is_there_is_used_and_its_ignore_file_extended(commands, tmp_path):
    # arrange
    _git(tmp_path, "init", "-q", "-b", "trunk")
    (tmp_path / ".gitignore").write_bytes(b"# mine\n*.cmd")
    (tmp_path / "mine.txt").write_text("mine", encoding="utf-8")

    # act
    _make(tmp_path)

    # assert: what the person ignores of the product is staged all the same, and what is the person's is not
    ignore = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert ignore.startswith("# mine\n*.cmd") and "\n/scratch/\n" in ignore and "\n# --- written by simplon ---\n" in ignore
    staged = _git(tmp_path, "diff", "--cached", "--name-only").split()
    assert "ledger.cmd" in staged and ".gitignore" in staged and "mine.txt" not in staged
    assert _git(tmp_path, "symbolic-ref", "HEAD") == "refs/heads/trunk\n"


def test_a_file_simplon_would_write_for_an_empty_product_is_the_images(commands, tmp_path):
    # act
    _make(tmp_path / "ledger", {**FILES, "src/README.md": b"mine\n"})

    # assert
    assert (tmp_path / "ledger" / "src" / "README.md").read_bytes() == b"mine\n"


def test_an_ignore_file_of_this_machine_takes_nothing_away(commands, tmp_path, monkeypatch):
    # arrange
    (tmp_path / "global").write_text("*.txt\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.excludesFile")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(tmp_path / "global"))

    # act / assert
    assert "src/text/title.txt" in _make(tmp_path / "ledger")


def test_a_template_of_this_machine_takes_nothing_away(commands, tmp_path, monkeypatch):
    # arrange
    (tmp_path / "template" / "info").mkdir(parents=True)
    (tmp_path / "template" / "info" / "exclude").write_text("*.cmd\nbuild-note\n", encoding="utf-8")
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(tmp_path / "template"))

    # act / assert
    assert {"ledger.cmd", "deploy/build-note"} < set(_make(tmp_path / "ledger"))


def test_what_a_person_sets_for_the_machine_reaches_the_commands(commands, tmp_path, monkeypatch):
    # arrange
    settings = {"DELIVERY_NEXUS_URL": "https://packages.invalid", "DELIVERY_REGISTRY_CONFIG": "/r", "DELIVERY_DIST_CACHE": "off",
                "DELIVERY_DIR_CACHE": "/c", "DELIVERY_DOCKER_BOOTSTRAP": "1", "DELIVERY_FIRN_DEPENDENCIES": "show"}
    for name, value in {**settings, "DELIVERY_ESTATE": "other", "DELIVERY_ENV_PASS": "X", "DELIVERY_HOST_ROOT": "/h"}.items():
        monkeypatch.setenv(name, value)

    # act
    _make(tmp_path / "ledger")

    # assert
    for _, env in commands.calls:
        assert {name: value for name, value in env.items() if name.startswith("DELIVERY_")} == settings


def test_the_variables_of_a_git_hook_do_not_lead_to_another_repository(commands, tmp_path, monkeypatch):
    # arrange
    _git(tmp_path, "init", "-q", "other")

    # act
    with monkeypatch.context() as hook:
        hook.setenv("GIT_DIR", str(tmp_path / "other" / ".git"))
        hook.setenv("GIT_INDEX_FILE", str(tmp_path / "other" / ".git" / "index"))
        made = _make(tmp_path / "ledger")

    # assert
    assert _git(tmp_path / "other", "ls-files") == "" and sorted(_git(tmp_path / "ledger", "ls-files").split()) == sorted(made)


@pytest.mark.skipif(os.name != "posix", reason="Windows holds neither")
def test_a_link_stays_a_link_and_a_name_git_reads_as_a_pattern_is_a_name(commands, tmp_path):
    # arrange
    def note(folder):
        (folder / "link").symlink_to("README.md")
        (folder / ":(top)x").write_text("", encoding="utf-8")
    commands.does["build note"] = note

    # act
    made = _make(tmp_path / "ledger")

    # assert
    assert {"link", ":(top)x"} < set(made) and os.readlink(tmp_path / "ledger" / "link") == "README.md"
    assert ":(top)x" in _git(tmp_path / "ledger", "ls-files").splitlines()


@pytest.mark.skipif(os.name != "posix", reason="Windows has no such modes")
def test_another_user_may_read_the_folder_a_command_runs_in(commands, tmp_path):
    # arrange
    modes = []
    commands.does["build note"] = lambda folder: modes.extend(stat.S_IMODE(each.stat().st_mode) for each in (folder, folder.parent))

    # act
    before = os.umask(0o077)
    try:
        _make(tmp_path / "ledger")
    finally:
        os.umask(before)

    # assert
    assert modes == [0o755, 0o755]


# ---- what is refused ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("there, named", [
    ("README.md", "README.md"), ("src/text", "src/text"), ("src", "src"),
])
def test_a_file_in_the_way_is_named_before_anything_runs(commands, tmp_path, there, named):
    # arrange
    (tmp_path / there).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / there).write_text("mine", encoding="utf-8")
    before = starterimage.files(tmp_path)

    # act
    said = _refusal(tmp_path)

    # assert
    assert f"already under {tmp_path}: {named}. Move them aside" in said
    assert commands.calls == [] and starterimage.files(tmp_path) == before


@pytest.mark.skipif(os.name != "posix", reason="a link needs a right on Windows")
def test_a_link_in_place_of_a_folder_is_named_before_anything_runs(commands, tmp_path):
    # arrange
    target = tmp_path / "ledger"
    target.mkdir()
    (tmp_path / "elsewhere").mkdir()
    (target / "src").symlink_to(tmp_path / "elsewhere")

    # act / assert
    assert f"already under {target}: src. Move them aside" in _refusal(target)
    assert commands.calls == [] and list((tmp_path / "elsewhere").iterdir()) == []


def test_a_link_that_leads_nowhere_is_in_the_way_too(commands, tmp_path):
    # arrange
    (tmp_path / "README.md").symlink_to(tmp_path / "gone")

    # act / assert
    assert "README.md" in _refusal(tmp_path) and commands.calls == []


def test_a_file_only_a_command_writes_is_in_the_way_too(commands, tmp_path):
    # arrange
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "build-note").write_text("mine", encoding="utf-8")

    # act
    said = _refusal(tmp_path)

    # assert
    assert "deploy/build-note" in said and starterimage.files(tmp_path) == {"deploy/build-note": b"mine"}


def test_an_ignore_file_nobody_can_read_is_refused_at_once(commands, tmp_path):
    # arrange
    (tmp_path / ".gitignore").write_bytes("*.txt\n".encode("utf-16"))

    # act / assert
    assert ".gitignore has to be extended and cannot be read" in _refusal(tmp_path) and commands.calls == []


@pytest.mark.parametrize("there", ["ledger.sh", "ledger.cmd", "ledger.yaml", "src/firn/delivery/other.firn"])
def test_a_product_that_is_there_is_named(tmp_path, there):
    # arrange
    (tmp_path / there).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / there).write_text("", encoding="utf-8")

    # act / assert
    with pytest.raises(StartRefused, match=f"is a product already: it has {there}"):
        start.refuse_a_product("ledger", tmp_path)


@pytest.mark.parametrize("command", ["build desk", "build", "support github"])
def test_a_command_the_product_does_not_have_is_refused_before_one_runs(commands, tmp_path, command):
    assert f"has no command '{command}', and the image finishes it with that" in _refusal(tmp_path / "ledger", finish=[command])
    assert commands.calls == [] and not (tmp_path / "ledger").exists()


def test_a_file_the_products_own_ignore_file_leaves_out_is_named(commands, tmp_path):
    assert "the .gitignore of the new product leaves out what belongs to it: scratch/x" in _refusal(
        tmp_path / "ledger", {**FILES, "scratch/x": b""})
    assert not (tmp_path / "ledger").exists()


def test_a_file_simplon_or_a_command_wrote_and_the_ignore_file_leaves_out_is_named(commands, tmp_path):
    # arrange
    def workflows(folder):
        for rel in (".github/workflows/ci.yml", "deploy/completions/ledger.bash", "src/python/orchestrator/requirements.lock", "scratch/log"):
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_text("", encoding="utf-8")
    commands.does["support github workflows"] = workflows
    ignore = b"*.sh\n*.lock\n/src/python/orchestrator/requirements.txt\n.github/\ncompletions/\n/scratch/\n"

    # act
    said = _refusal(tmp_path / "ledger", {**FILES, ".gitignore": ignore})

    # assert
    assert said.endswith("leaves out what belongs to it: .github/workflows/ci.yml, deploy/completions/ledger.bash, ledger.sh, "
                         "src/python/orchestrator/requirements.lock, src/python/orchestrator/requirements.txt")
    assert not (tmp_path / "ledger").exists()


# ---- the run ends before its end ------------------------------------------------------------------------------


def _fails(folder: Path) -> Result:
    return Result(3, "it began\n", "\n".join(f"line {n}" for n in range(100)))


@pytest.mark.parametrize("command", COMMANDS)
def test_a_command_that_fails_leaves_the_folder_as_it_was_and_is_named(commands, tmp_path, command):
    # arrange
    (tmp_path / "mine.txt").write_text("mine", encoding="utf-8")
    commands.does[command] = _fails

    # act
    said = _refusal(tmp_path)

    # assert
    assert said.startswith(f"{command} failed: exit code 3, and it said last:\nit began\n") and said.endswith("line 98\nline 99")
    assert "line 50" not in said
    assert [path.name for path in tmp_path.iterdir()] == ["mine.txt"]


def test_a_target_that_was_not_there_is_not_there_after_a_failure(commands, tmp_path):
    # arrange
    commands.does["build note"] = _fails

    # act
    _refusal(tmp_path / "a" / "ledger")

    # assert
    assert list(tmp_path.iterdir()) == []


def test_a_ctrl_c_leaves_nothing_and_says_where_it_came(commands, tmp_path):
    # arrange
    def stopped(folder):
        raise KeyboardInterrupt
    commands.does["build note"] = stopped

    # act
    with pytest.raises(KeyboardInterrupt) as stop:
        _make(tmp_path / "ledger")

    # assert
    assert stop.value.__notes__ == ["build note"] and list(tmp_path.iterdir()) == []


def test_a_stop_as_soon_as_the_name_of_a_step_can_be_read_names_it(monkeypatch):
    # arrange: a signal that comes while the name is still being written
    class Read(io.StringIO):
        def write(self, text):
            super().write(text)
            if "build note" in text:
                raise KeyboardInterrupt
            return len(text)
    said = Read()
    monkeypatch.setattr(sys, "stderr", said)

    # act
    with pytest.raises(KeyboardInterrupt) as stop, start._step("build note"):
        raise AssertionError("the step does not begin")

    # assert
    assert stop.value.__notes__ == ["build note"] and said.getvalue().split() == ["simplon:", "build", "note", "stopped"]


@pytest.mark.skipif(os.name != "posix", reason="Windows ends a process without a signal")
@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP, signal.SIGKILL])
def test_a_signal_ends_the_run_and_the_git_of_the_person_goes_on(tmp_path, signum):
    # arrange: a process of its own, in the middle of a command that takes long
    target = tmp_path / "mine"
    _git(tmp_path, "init", "-q", str(target))
    (target / "mine.txt").write_text("", encoding="utf-8")
    script = ("import os, sys, test_start as t; from pathlib import Path\n"
              "from simplon.adapters import modelstart; from simplon.cli import start; from simplon.kernel.run import run\n"
              "staged = t.Commands(); staged.does['build note'] = lambda folder: run(['sh', '-c', 'echo $$ > ' + sys.argv[2] + '; exec sleep 60'], "
              "terminal=False)\n"
              "modelstart._generated = lambda product, root: (t.MANIFEST, ''); start.run = staged\n"
              "t._make(Path(sys.argv[1]))\n")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path), modelstart.RESULT_ENV: "", modelstart.SAID_ENV: ""}
    process = subprocess.Popen([sys.executable, "-c", script, str(target), str(tmp_path / "pid")], env=env, stderr=subprocess.PIPE, text=True)
    limit = time.monotonic() + 60
    while not (tmp_path / "pid").exists() or not (tmp_path / "pid").read_text().strip():
        assert process.poll() is None and time.monotonic() < limit, process.stderr.read()
        time.sleep(0.05)
    sleeper = int((tmp_path / "pid").read_text())

    # act
    process.send_signal(signum)
    process.communicate(timeout=30)

    # assert: a killed one leaves its folder, which git does not see
    left = [path.name for path in target.iterdir() if path.name not in (".git", "mine.txt")]
    assert process.returncode == -signum and len(left) == (signum == signal.SIGKILL)
    _git(target, "add", "--all")
    assert _git(target, "ls-files") == "mine.txt\n"
    if signum == signal.SIGKILL:
        os.kill(sleeper, signal.SIGKILL)
    else:
        with pytest.raises(ProcessLookupError):
            os.kill(sleeper, 0)


@pytest.mark.parametrize("mine", ["", "mine.txt\n"])
def test_a_ctrl_c_after_the_staging_takes_it_back(commands, tmp_path, monkeypatch, mine):
    # arrange
    _git(tmp_path, "init", "-q")
    (tmp_path / "mine.txt").write_text("", encoding="utf-8")
    if mine:
        _git(tmp_path, "add", "mine.txt")
    real = start._git

    def staged(root, *args):
        said = real(root, *args)
        if "--force" in args:
            raise KeyboardInterrupt
        return said

    # act
    with monkeypatch.context() as patched:
        patched.setattr(start, "_git", staged)
        with pytest.raises(KeyboardInterrupt):
            _make(tmp_path)

    # assert
    assert _git(tmp_path, "ls-files") == mine and sorted(path.name for path in tmp_path.iterdir()) == [".git", "mine.txt"]


@pytest.mark.parametrize("stop", [OSError(28, "No space left on device"), KeyboardInterrupt()])
def test_a_copy_that_does_not_get_to_its_end_is_taken_back(commands, tmp_path, monkeypatch, stop):
    # arrange
    (tmp_path / ".gitignore").write_text("# mine\n", encoding="utf-8")
    real, copied = start.shutil.copy, []

    def full(source, dest, **more):
        if len(copied) == 9:
            raise stop
        copied.append(dest)
        return real(source, dest, **more)

    # act
    with monkeypatch.context() as patched:
        patched.setattr(start.shutil, "copy", full)
        with pytest.raises((StartRefused, KeyboardInterrupt)):
            _make(tmp_path)

    # assert
    assert len(copied) == 9 and [path.name for path in tmp_path.iterdir()] == [".gitignore"]
    assert (tmp_path / ".gitignore").read_text(encoding="utf-8") == "# mine\n"


@pytest.mark.parametrize("mine", [False, True])
def test_a_git_that_refuses_the_files_takes_everything_back(commands, tmp_path, mine):
    # arrange: git's index is locked, by another git or because a new repository comes with one
    template = tmp_path / "template"
    template.mkdir()
    target = tmp_path / "ledger"
    if mine:
        _git(tmp_path, "init", "-q", str(target))
        (target / ".git" / "index.lock").write_text("", encoding="utf-8")

    def lock(folder):
        if not mine:
            (template / "index.lock").write_text("", encoding="utf-8")
            os.environ["GIT_TEMPLATE_DIR"] = str(template)
    commands.does["support github workflows"] = lock

    # act
    try:
        said = _refusal(target)
    finally:
        os.environ.pop("GIT_TEMPLATE_DIR", None)

    # assert
    assert "into your folder failed: git says:" in said and "index.lock" in said
    assert [path.name for path in target.iterdir()] == [".git"] if mine else not target.exists()


def test_a_folder_a_killed_run_left_is_found(tmp_path):
    # arrange
    (tmp_path / ".simplon-init-ab12").mkdir()

    # act / assert
    assert start.left_behind(tmp_path) == [tmp_path / ".simplon-init-ab12"] and start.left_behind(tmp_path / "gone") == []


# ---- a package from this machine -------------------------------------------------------------------------------


def test_a_package_of_this_machine_lies_where_the_product_fetches_it_with_its_record(commands, tmp_path):
    # arrange
    (tmp_path / "local.whl").write_bytes(LIBRARY)
    seen = {}

    def look(folder):
        seen.update({path.name: path.read_bytes() for path in (folder / "build" / "library").iterdir()})
    commands.does["support launchers"] = look

    # act
    _make(tmp_path / "ledger", packages={"library": tmp_path / "local.whl"})

    # assert
    assert seen == {"library.whl": LIBRARY, "library.whl.url": b"https://library.invalid/library.whl\n"}
    assert not (tmp_path / "ledger" / "build").exists()


def test_the_record_of_a_package_has_the_version_its_url_reads_elsewhere(commands, tmp_path, monkeypatch):
    # arrange
    (tmp_path / "local.whl").write_bytes(LIBRARY)
    manifest = MANIFEST.replace("/library.whl\"", "/{version}/library.whl\", version_from: { file: versions.toml, key: library }")
    monkeypatch.setattr(modelstart, "_generated", lambda product, root: (manifest, ""))
    seen = []
    commands.does["support launchers"] = lambda folder: seen.append((folder / "build/library/library.whl.url").read_text(encoding="utf-8"))

    # act
    _make(tmp_path / "ledger", {**FILES, "versions.toml": b'library = "1.4"\n'}, packages={"library": tmp_path / "local.whl"})

    # assert
    assert seen == ["https://library.invalid/1.4/library.whl\n"]


@pytest.mark.parametrize("artifact, data, says", [
    ("library", b"another wheel", "package library failed: .*local.whl has the sha256 .*, and 'artifacts.library' declares"),
    ("desk", LIBRARY, "package desk failed: the new product: no artifact 'desk'.*declared are: library"),
])
def test_a_package_that_does_not_fit_is_refused_before_a_command_runs(commands, tmp_path, artifact, data, says):
    # arrange
    (tmp_path / "local.whl").write_bytes(data)

    # act / assert
    with pytest.raises(StartRefused, match=says):
        _make(tmp_path / "ledger", packages={artifact: tmp_path / "local.whl"})
    assert commands.calls == [] and not (tmp_path / "ledger").exists()
