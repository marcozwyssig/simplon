"""`simplon init --start` as a person types it (si#1461): its options, the order in which it refuses, and what it says. The image, GitHub and
the new product's commands are staged; `test_start_e2e.py` has the real ones. AAA throughout."""
import os
import re
import subprocess

import pytest

import starterimage
from simplon.adapters import github, githubpackages, startimage
from simplon.cli import bootstrap, start
from simplon.kernel import secrets
from simplon.kernel.run import Result
from simplon.manifest.startchoices import Need
from test_start import FILES, LIBRARY, commands  # noqa: F401 - the fixture

IMAGE = "registry.example/starter:1"
ANSWERS = ("--answer", "title=Kassenbuch", "--answer", "login=gitlab", "--answer", "owner=acme")


class Image:
    """What was asked of the image and of GitHub, in order."""

    def __init__(self) -> None:
        self.asked: list = []
        self.sees = True
        self.choices = (starterimage.STARTER / "choices.json").read_text(encoding="utf-8")


@pytest.fixture
def image(commands, monkeypatch, tmp_path):  # noqa: F811 - the fixture of the other module
    staged = Image()

    def other(repository, token, api=""):
        staged.asked.append(("github", repository, token))
        if not staged.sees:
            raise github.Unanswered(f"404 for the repository {repository}")

    def login():
        staged.asked.append(("login",))
        return "t0ken-of-gh"
    monkeypatch.setattr(startimage, "get_ready", lambda name: staged.asked.append(("ready", name)))
    monkeypatch.setattr(startimage, "choices", lambda name: staged.choices)
    monkeypatch.setattr(startimage, "product", lambda name, answers, product: staged.asked.append(("run", answers)) or FILES)
    monkeypatch.setattr(github, "other", other)
    monkeypatch.setattr(githubpackages, "token", login)
    monkeypatch.setattr(secrets, "_values", {})
    monkeypatch.setattr(bootstrap, "released_pin", lambda version: "0.101.0")
    monkeypatch.setenv("LIBRARY_TOKEN", "")
    monkeypatch.chdir(tmp_path)
    staged.commands = commands
    return staged


def _init(*args: str) -> int:
    return bootstrap.main(["init", *args])


# ---- it works -----------------------------------------------------------------------------------------------


def test_a_product_is_made_and_the_end_says_how_to_go_on(image, tmp_path, capsys):
    # act
    rc = _init("ledger", "--start", IMAGE, *ANSWERS)

    # assert
    said = capsys.readouterr()
    target = tmp_path / "ledger"
    assert rc == 0 and (target / "ledger.sh").is_file()
    assert said.out == (
        f"Made 'ledger' under {target}: staged, not committed.\n"
        f"The same again: simplon init ledger --start {IMAGE} --answer title=Kassenbuch --answer login=gitlab --answer owner=acme\n"
        'In every new shell: export LIBRARY_TOKEN="$(gh auth token)"\n'
        f"Type next:  cd {target} && git commit -m \"New product\" && ./ledger.sh help\n")
    assert f"{IMAGE} is not an image simplon names" in said.err and "LIBRARY_TOKEN is not set, so your GitHub login is taken" in said.err
    assert "t0ken-of-gh" not in said.out + said.err
    assert [each[0] for each in image.asked] == ["ready", "login", "github", "run"]
    assert dict(image.commands.calls)["build library"]["LIBRARY_TOKEN"] == "t0ken-of-gh"
    assert f'image = "{IMAGE}"' in image.asked[-1][1] and 'title = "Kassenbuch"' in image.asked[-1][1]


def test_the_same_again_is_one_line_a_shell_reads_back(image, tmp_path, capsys, monkeypatch):
    # arrange: a variable that is set is taken, and nobody has to be told about it
    (tmp_path / "my wheel.whl").write_bytes(LIBRARY)
    (tmp_path / "answers").write_text("login=entra\r\n\ntitle=It's = \"new\"\n", encoding="utf-8")
    monkeypatch.setenv("LIBRARY_TOKEN", "mine")
    args = ("ledger", "--dir", ".", "--start", IMAGE)

    # act
    rc = _init(*args, "--answers", "answers", "--answer", "owner=acme", "--replace", "libraryVersion=0.13.0.dev1")

    # assert
    said = capsys.readouterr()
    assert rc == 0 and "gh auth token" not in said.out and "Type next:  git commit" in said.out
    again = start.shlex.split(re.search("The same again: simplon init (.*)", said.out)[1])
    assert again == [*args, "--answer", "title=It's = \"new\"", "--answer", "login=entra", "--answer", "owner=acme",
                     "--replace", "libraryVersion=0.13.0.dev1"]
    assert "this combination was not tried: libraryVersion = 0.13.0.dev1" in said.err
    assert ("github", "acme/library", "mine") in image.asked and 'libraryVersion = "0.13.0.dev1"' in image.asked[-1][1]


def test_a_package_from_this_machine_needs_no_token(image, tmp_path):
    # arrange
    (tmp_path / "local.whl").write_bytes(LIBRARY)

    # act / assert
    assert _init("ledger", "--start", IMAGE, *ANSWERS, "--package", "library=local.whl") == 0
    assert [each[0] for each in image.asked] == ["ready", "run"]


def test_the_product_that_has_test_ci_is_told_to_run_it(tmp_path):
    assert start._told("ledger", tmp_path, start.Options(IMAGE), {}, (), start.Made([], frozenset({"test ci"}))).endswith("./ledger.sh test ci")


def test_the_questions_are_printed_and_nothing_else_happens(image, tmp_path, capsys):
    # act: no product and no repository to read one from
    rc = _init("--start", IMAGE, "--questions")

    # assert
    said = capsys.readouterr().out
    assert rc == 0 and "login: How people sign in" in said and "login=gitlab: GitLab groups" in said
    assert image.asked == [("ready", IMAGE)] and list(tmp_path.iterdir()) == []


def test_a_simplon_newer_than_the_image_was_tried_with_says_so(image, monkeypatch, capsys):
    # arrange
    monkeypatch.setattr(bootstrap, "released_pin", lambda version: "0.102.0")

    # act / assert
    assert _init("ledger", "--start", IMAGE, *ANSWERS) == 0
    assert "was tried with simplon 0.101.0, and this is 0.102.0" in capsys.readouterr().err


# ---- a repository whose product is replaced (si#1461) ----------------------------------------------------------


OLD = {".gitignore": "/build/\n.venv/\n*.log\n", "ledger.sh": "old\n", "ledger.yaml": "product: ledger\n", "README.md": "old\n",
       "src/python/orchestrator/requirements.txt": "old\n", "src/text/title.txt": "old\n"}
LEFT = {"build/library/library.whl": "old", "build/firn/delivery/m2/model/simplon/a.firn": "package a", "ledger.log": "old",
        "src/python/orchestrator/.venv/bin/python": "old", ".pytest_cache/README.md": "old", "src/text/.cache/title.txt": "old"}


@pytest.fixture
def old(image, tmp_path):
    """A repository with a product on `main`, and what git does not track of it. The image is not asked yet."""
    def git(*args: str) -> str:
        who = {f"GIT_{role}_{what}": "t@example.invalid" for role in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
        return subprocess.run(["git", *args], cwd=tmp_path, env={**os.environ, **who}, capture_output=True, text=True, check=True).stdout
    for rel, text in OLD.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "old")
    for rel, text in LEFT.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    return git


def _emptied(git) -> None:
    git("switch", "-q", "-c", "new")
    git("rm", "-r", "-q", ".")
    git("commit", "-q", "-m", "the old files go")


def test_a_new_product_on_a_branch_that_deleted_the_old_one_is_staged_beside_its_leftovers(image, old, tmp_path):
    # arrange
    _emptied(old)
    before = old("rev-parse", "main", "new")

    # act
    rc = _init("ledger", "--dir", ".", "--start", IMAGE, *ANSWERS)

    # assert
    staged = set(old("diff", "--cached", "--name-only").split())
    assert rc == 0 and {"ledger.sh", "README.md", ".gitignore", "src/firn/delivery/ledger.firn"} < staged and not staged & set(LEFT)
    assert {rel: (tmp_path / rel).read_text(encoding="utf-8") for rel in LEFT} == LEFT
    assert (tmp_path / "README.md").read_bytes() == FILES["README.md"]
    assert old("rev-parse", "main", "new") == before and old("merge-base", "main", "HEAD") == old("rev-parse", "main")
    assert old("symbolic-ref", "--short", "HEAD") == "new\n"


def test_a_failure_there_leaves_the_leftovers_and_nothing_else(image, old, tmp_path):
    # arrange
    _emptied(old)
    image.commands.does["build note"] = lambda folder: Result(1, "", "")

    # act / assert
    assert _init("ledger", "--dir", ".", "--start", IMAGE, *ANSWERS) == 2
    assert {rel: data.decode() for rel, data in starterimage.files(tmp_path).items()} == LEFT and old("diff", "--cached", "--name-only") == ""


@pytest.mark.parametrize("rel", ["src/text/title.txt", "deploy/build-note"])
def test_a_leftover_where_the_new_product_writes_is_refused_by_name(image, old, tmp_path, capsys, rel):
    # arrange
    _emptied(old)
    (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / rel).write_text("mine", encoding="utf-8")

    # act / assert
    assert _init("ledger", "--dir", ".", "--start", IMAGE, *ANSWERS) == 2
    assert f"already under {tmp_path}: {rel}. Move them aside" in capsys.readouterr().err
    assert (tmp_path / rel).read_text(encoding="utf-8") == "mine" and old("diff", "--cached", "--name-only") == ""


def test_on_main_the_old_product_is_named_before_docker_is_asked(image, old, capsys):
    assert _init("ledger", "--dir", ".", "--start", IMAGE, *ANSWERS) == 2
    assert "is a product already: it has ledger.sh, ledger.yaml. " in capsys.readouterr().err
    assert image.asked == [] and old("status", "--porcelain", "--untracked-files=no") == ""


# ---- it does not ------------------------------------------------------------------------------------------------


def test_every_missing_answer_is_named_at_once_with_its_values(image, tmp_path, capsys):
    # act
    rc = _init("ledger", "--start", IMAGE, "--answer", "owner=acme")

    # assert
    said = capsys.readouterr().err
    assert rc == 2 and "title is missing: Title people read" in said
    assert "login is missing: How people sign in, one of entra (Office 365 (Entra)), gitlab (GitLab groups)" in said
    assert said.endswith("Nothing was written.\n")
    assert image.asked == [("ready", IMAGE)] and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("args, says", [
    (("--answer", "login"), "--answer: 'login' is not NAME=VALUE"),
    (("--answer", "=x"), "--answer: '=x' is not NAME=VALUE"),
    (("--answer", "login=entra", "--answer", "login=gitlab"), "--answer: login is given twice"),
    (("--answers", "gone"), "--answers: gone cannot be read"),
    (("--answers", "answers", "--answer", "login=entra"), "login is answered by --answer and in answers"),
    (("--package", "library=gone.whl"), "--package: gone.whl is no file"),
    (("--package", "library="), "--package: . is no file"),
])
def test_an_option_nobody_can_read_is_refused_before_docker_is_asked(image, tmp_path, capsys, args, says):
    # arrange
    (tmp_path / "answers").write_text("login=gitlab\n", encoding="utf-8")

    # act / assert
    assert _init("ledger", "--start", IMAGE, *args) == 2
    assert says in capsys.readouterr().err and image.asked == [] and [each.name for each in tmp_path.iterdir()] == ["answers"]


@pytest.mark.parametrize("name, says", [
    ("cleon-firn", "does not know which image of cleon-firn to take: give one, --start <registry>/<repository>:<version>"),
    ("--privileged", "--start: --privileged is no image"), ("", "must pin a version"),
    ("registry.example/starter", "must pin a version"), ("registry.example/starter:latest", "moving tag 'latest'"),
])
@pytest.mark.parametrize("asks", [(), ("--questions",)])
def test_an_image_that_is_none_is_refused_before_docker_is_asked(image, capsys, name, says, asks):
    assert _init("ledger", f"--start={name}", *asks) == 2
    assert says in capsys.readouterr().err and image.asked == []


def test_a_product_that_is_there_is_refused_before_docker_is_asked(image, tmp_path, capsys):
    # arrange
    (tmp_path / "ledger.sh").write_text("", encoding="utf-8")

    # act / assert
    assert _init("ledger", "--dir", ".", "--start", IMAGE, *ANSWERS) == 2
    assert "is a product already: it has ledger.sh" in capsys.readouterr().err and image.asked == []


@pytest.mark.parametrize("rel", sorted(rel for rel in bootstrap.render("ledger", orch_dir=bootstrap.TEMPLATE_ORCH_DIR)
                                       if rel not in (".gitignore", "ledger.yaml")))
def test_a_file_simplon_writes_itself_is_in_the_way_before_docker_is_asked(image, tmp_path, capsys, rel):
    # arrange
    (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / rel).write_text("mine", encoding="utf-8")

    # act / assert
    assert _init("ledger", "--dir", ".", "--start", IMAGE, *ANSWERS) == 2
    assert rel in capsys.readouterr().err and image.asked == [] and image.commands.calls == []


@pytest.mark.parametrize("kept", ["old.sh", "old.cmd"])
def test_a_product_of_another_name_is_recognised_by_its_launcher(image, tmp_path, capsys, kept):
    # arrange: a script that is no launcher is not one
    (tmp_path / "tool.sh").write_text("echo LAUNCH_PRODUCT=\n", encoding="utf-8")
    (tmp_path / kept).write_text(bootstrap.render("old", orch_dir=bootstrap.TEMPLATE_ORCH_DIR)[kept], encoding="utf-8")

    # act / assert
    assert _init("ledger", "--dir", ".", "--start", IMAGE, *ANSWERS) == 2
    assert f"{tmp_path} is a product already: it has {kept}. " in capsys.readouterr().err and image.asked == []


@pytest.mark.parametrize("args, folder", [((), "ledger"), (("--dir", "a/b"), "a/b"), (("--dir", "there"), "there")])
def test_a_folder_inside_a_repository_is_refused_before_docker_is_asked(image, tmp_path, capsys, args, folder):
    # arrange
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "there").mkdir()

    # act / assert
    assert _init("ledger", *args, "--start", IMAGE, *ANSWERS) == 2
    said = capsys.readouterr().err
    assert f"{tmp_path / folder} is inside the git repository {tmp_path}, " in said
    assert "Start outside of it, or name another folder with --dir\nNothing was written." in said
    assert image.asked == [] and sorted(path.name for path in tmp_path.iterdir()) == [".git", "there"]


def test_a_repository_git_does_not_answer_for_is_no_free_place(image, tmp_path, capsys):
    # arrange
    (tmp_path / ".git").write_text("gitdir: nowhere\n", encoding="utf-8")

    # act / assert
    assert _init("ledger", "--start", IMAGE, *ANSWERS) == 2 and image.asked == []


def test_a_need_without_an_artifact_is_asked_for_whatever_packages_are_given(image, tmp_path):
    # act
    found = start.access([Need("LIBRARY_TOKEN", "acme/library", (), "it reads the issues")], {"library": tmp_path / "local.whl"})

    # assert
    assert found == {"LIBRARY_TOKEN": "t0ken-of-gh"} and image.asked == [("login",), ("github", "acme/library", "t0ken-of-gh")]


def test_a_target_that_is_a_file_is_refused(image, tmp_path, capsys):
    # arrange
    (tmp_path / "ledger").write_text("mine", encoding="utf-8")

    # act / assert
    assert _init("ledger", "--start", IMAGE, *ANSWERS) == 2
    assert "File exists" in capsys.readouterr().err and (tmp_path / "ledger").read_text(encoding="utf-8") == "mine"


@pytest.mark.parametrize("args, says", [
    (("--force",), "not with --start, which makes a whole new product: --force"), (("--orch-dir", "x"), "--orch-dir"),
    (("--launchers-only",), "--launchers-only"), (("--estate",), "--estate"), (("--image-pin", "a:1"), "--image-pin"),
])
def test_an_option_of_the_empty_product_does_not_go_with_start(image, tmp_path, capsys, args, says):
    # act
    with pytest.raises(SystemExit) as ended:
        _init("ledger", "--start", IMAGE, *args)

    # assert
    assert ended.value.code == 2 and says in capsys.readouterr().err and image.asked == [] and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("args", [("--answer", "a=b"), ("--answers", "f"), ("--questions",), ("--replace", "a=b"), ("--package", "a=b")])
def test_an_option_of_start_does_not_go_without_it(tmp_path, monkeypatch, capsys, args):
    # arrange
    monkeypatch.chdir(tmp_path)

    # act
    with pytest.raises(SystemExit) as ended:
        _init("ledger", *args)

    # assert
    assert ended.value.code == 2 and f"only with --start: {args[0]}\n" in capsys.readouterr().err and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("given", ["mine", ""])
def test_a_token_that_does_not_see_the_repository_is_said_before_the_run(image, tmp_path, capsys, monkeypatch, given):
    # arrange
    monkeypatch.setenv("LIBRARY_TOKEN", given)
    image.sees = False

    # act
    rc = _init("ledger", "--start", IMAGE, *ANSWERS)

    # assert
    said = capsys.readouterr().err
    assert rc == 2 and ("LIBRARY_TOKEN has to be a GitHub token that can read acme/library: the package the product stands on. "
                        "404 for the repository acme/library") in said
    assert "run" not in [each[0] for each in image.asked] and list(tmp_path.iterdir()) == []


def test_no_token_at_all_names_the_variable(image, capsys, monkeypatch):
    # arrange
    def none():
        raise githubpackages.PackageError("no GitHub token: run `gh auth login`")
    monkeypatch.setattr(githubpackages, "token", none)

    # act / assert
    assert _init("ledger", "--start", IMAGE, *ANSWERS) == 2
    said = capsys.readouterr().err
    assert "LIBRARY_TOKEN has to be a GitHub token that can read acme/library" in said and "gh auth login" in said


def test_a_folder_of_a_killed_run_is_named_and_left(image, tmp_path, capsys):
    # arrange
    (tmp_path / ".simplon-init-ab12").mkdir()

    # act / assert
    assert _init("ledger", "--dir", ".", "--start", IMAGE, *ANSWERS) == 0
    assert ".simplon-init-ab12 is of another run: delete it" in capsys.readouterr().err and (tmp_path / ".simplon-init-ab12").is_dir()


def test_a_ctrl_c_ends_with_its_code_and_names_the_step(image, tmp_path, capsys):
    # arrange
    def stopped(folder):
        raise KeyboardInterrupt
    image.commands.does["build note"] = stopped

    # act / assert
    assert _init("ledger", "--start", IMAGE, *ANSWERS) == 130
    assert capsys.readouterr().err.endswith("simplon init: stopped at: build note\nNothing was written.\n") and list(tmp_path.iterdir()) == []


def test_what_could_not_be_taken_back_is_not_called_nothing(image, tmp_path, capsys, monkeypatch):
    # arrange: the copy ends in the middle, and what it wrote does not go away
    real, copied = start.shutil.copy, []

    def full(source, dest, **more):
        if copied:
            raise OSError(28, "No space left on device")
        copied.append(dest)
        return real(source, dest, **more)

    def stays(path, missing_ok=False):
        raise OSError(30, "Read-only file system")

    # act
    with monkeypatch.context() as patched:
        patched.setattr(start.shutil, "copy", full)
        patched.setattr(start.Path, "unlink", stays)
        rc = _init("ledger", "--start", IMAGE, *ANSWERS)

    # assert
    said = capsys.readouterr().err
    assert rc == 2 and "into your folder failed: [Errno 28]" in said and "and this could not be removed again: [Errno 30]" in said
    assert "Nothing was written" not in said


def test_a_failed_command_hides_the_token(image, capsys):
    # arrange
    image.commands.does["build library"] = lambda folder: Result(1, "", "401 for t0ken-of-gh")

    # act / assert
    assert _init("ledger", "--start", IMAGE, *ANSWERS) == 2
    said = capsys.readouterr().err
    assert "build library failed: exit code 1" in said and "401 for" in said and "t0ken-of-gh" not in said
