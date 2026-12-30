"""What `simplon init` asks at a terminal (si#1461). The terminal is staged: what a person types is a text, and the image, GitHub and the
new product's commands are those of `test_start_command.py`. `test_start_e2e.py` has a real terminal. AAA throughout."""
import io
import json
import subprocess

import pytest

from simplon.adapters import github
from simplon.cli import bootstrap, start, startdialog
from test_start import FILES, commands  # noqa: F401 - the fixture
from test_start_command import ANSWERS, IMAGE, image  # noqa: F401 - the fixture

NAMED = "registry.example/cleon-firn@sha256:" + "a" * 64


@pytest.fixture
def types(image, monkeypatch):  # noqa: F811 - the fixture of the other module
    """`types("a", "b")` answers with these lines and then ends its input; `types.left()` is what nobody read."""
    held = {}

    def lines(*said):
        held["stdin"] = io.StringIO("".join(f"{each}\n" for each in said))
        monkeypatch.setattr("sys.stdin", held["stdin"])
    lines.left = lambda: held["stdin"].read()
    lines.image = image
    monkeypatch.setattr(startdialog, "at_a_terminal", lambda: True)
    return lines


@pytest.fixture
def named(monkeypatch):
    """simplon as it will be once it names an image."""
    monkeypatch.setattr(start, "APPLICATION", start.APPLICATION._replace(image=NAMED))


def _changed(image, change) -> None:  # noqa: F811
    document = json.loads(image.choices)
    change(document)
    image.choices = json.dumps(document)


def _init(*args: str) -> int:
    return bootstrap.main(["init", *args])


def _firn(types) -> str:
    return next(each[1] for each in types.image.asked if each[0] == "run")


# ---- the questions of an image ----------------------------------------------------------------------------------


def test_it_asks_in_order_and_gives_the_same_as_the_options(types, tmp_path, capsys):
    # act
    types("Kassenbuch", "2", "acme", "")
    rc = _init("my-ledger", "--start", IMAGE)

    # assert
    said = capsys.readouterr()
    assert rc == 0 and types.left() == ""
    assert said.out.startswith(
        "Title people read [My Ledger]: How people sign in\n  1  Office 365 (Entra)\n  2  GitLab groups\nChoose [2]: "
        "GitHub account of the repository: \nA stand-in application\n  title = Kassenbuch, login = gitlab, owner = acme\nMake it? [Y/n] ")
    asked = _firn(types)
    types.image.asked.clear()
    assert _init("my-ledger", "--dir", "again", "--start", IMAGE, *ANSWERS) == 0 and _firn(types) == asked
    assert "Make it?" not in capsys.readouterr().out, "nothing was asked, so there is nothing to confirm"


def test_enter_takes_what_stands_in_brackets(types, tmp_path, capsys):
    # arrange
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "git@github.com:acme/ledger.git"], check=True)

    # act
    types("", "", "", "")

    # assert
    assert _init("my-ledger", "--dir", ".", "--start", IMAGE) == 0
    assert "title = My Ledger, login = gitlab, owner = acme" in capsys.readouterr().out


def test_a_question_without_a_default_has_none_and_enter_is_no_answer(types, capsys):
    # arrange
    _changed(types.image, lambda d: d["combinations"][0]["questions"][1].pop("default"))

    # act
    types("", "", "gitlab", "", "acme", "")
    rc = _init("ledger", "--start", IMAGE)

    # assert
    said = capsys.readouterr().out
    assert rc == 0 and types.left() == "" and "Choose: " in said and "Choose [" not in said
    assert said.count("this has to be answered") == 2


def test_a_name_the_rule_of_a_text_forbids_is_not_suggested(types, capsys):
    # arrange
    _changed(types.image, lambda d: d["combinations"][0]["questions"][0]["text"].update(longest=3))

    # act
    types("Led", "", "acme", "")

    # assert
    assert _init("ledger", "--start", IMAGE) == 0 and "Title people read: " in capsys.readouterr().out


def test_a_wrong_answer_is_asked_again_with_the_reason(types, capsys):
    # act
    types("a{b", "a\x1b[2Jb", "Kassenbuch", "3", "okta", "1", "a b", "acme", "maybe", "Y")
    rc = _init("ledger", "--start", IMAGE)

    # assert
    said = capsys.readouterr().out
    assert rc == 0 and types.left() == ""
    for reason in ("'a{b' has to be a text of at most 60 characters", "'a\\x1b[2Jb' holds a line break or another control character",
                   "'3' is not a number from 1 to 2", "'okta' is not a number from 1 to 2", "'a b' is no account on GitHub",
                   "'maybe' is neither y nor n"):
        assert reason in said
    assert "\x1b" not in said and "title = Kassenbuch, login = entra, owner = acme" in said


def test_what_an_option_answers_is_not_asked(types, capsys):
    # act
    types("1", "")
    rc = _init("ledger", "--start", IMAGE, "--answer", "owner=acme", "--answer", "title=T")

    # assert
    said = capsys.readouterr().out
    assert rc == 0 and types.left() == "" and "Title people read" not in said and "title = T, login = entra, owner = acme" in said


def test_a_wrong_option_is_said_before_anybody_is_asked(types, capsys):
    # act
    types()

    # assert
    assert _init("ledger", "--start", IMAGE, "--answer", "login=okta") == 2
    said = capsys.readouterr()
    assert "login: 'okta' is none of" in said.err and said.out == "" and types.image.asked == [("ready", IMAGE)]


def test_where_there_are_two_applications_it_asks_which_first(types, capsys):
    # arrange
    _changed(types.image, lambda d: d["combinations"].append({**d["combinations"][0], "name": "service", "label": "A service"}))

    # act
    types("2", "", "", "acme", "")
    rc = _init("ledger", "--start", IMAGE)

    # assert
    said = capsys.readouterr().out
    assert rc == 0 and said.startswith("Which application?\n  1  A stand-in application\n  2  A service\nChoose: Title people read")
    assert "--answer combination=service" in said and "\nA service\n  title = " in said and 'combination = "service"' in _firn(types)


def test_a_missing_access_is_said_before_the_first_question(types, capsys):
    # arrange
    types.image.sees = False

    # act
    types()

    # assert
    assert _init("ledger", "--start", IMAGE) == 2
    said = capsys.readouterr()
    assert "LIBRARY_TOKEN has to be a GitHub token that can read acme/library" in said.err and said.out == ""


def test_the_access_is_asked_for_once(types):
    # act
    types("", "", "acme", "")

    # assert
    assert _init("ledger", "--start", IMAGE) == 0
    assert [each[0] for each in types.image.asked] == ["ready", "login", "github", "run"]


def test_no_makes_nothing(types, tmp_path, capsys):
    # act
    types("", "", "acme", "n")

    # assert
    assert _init("ledger", "--start", IMAGE) == 2
    assert capsys.readouterr().err.endswith("not made, as you say\nNothing was written.\n") and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("said, where", [
    ((), "Title people read [Ledger]"), (("", ""), "GitHub account of the repository"), (("", "", "acme"), "Make it? [Y/n]"),
])
def test_the_end_of_the_input_stops_and_leaves_nothing(types, tmp_path, capsys, said, where):
    # act
    types(*said)

    # assert
    assert _init("ledger", "--start", IMAGE) == 130
    assert capsys.readouterr().err.endswith(f"simplon init: stopped at: the question {where!r}\nNothing was written.\n")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("args", [("--start", IMAGE), ()])
def test_a_ctrl_c_at_a_question_stops_and_leaves_nothing(types, named, tmp_path, capsys, monkeypatch, args):
    # arrange
    class Stopped(io.StringIO):
        def readline(self, *_):
            raise KeyboardInterrupt
    monkeypatch.setattr("sys.stdin", Stopped())

    # act / assert
    assert _init("ledger", *args) == 130
    assert "stopped at: the question" in capsys.readouterr().err and list(tmp_path.iterdir()) == []


# ---- what it shall be ---------------------------------------------------------------------------------------------


EMPTY = "What shall it be?\n  1  an empty product: launchers, a manifest and the folders\n  2  an application made with cleon-firn"


def test_as_long_as_no_image_is_named_a_plain_init_asks_nothing(types, tmp_path, capsys):
    # act
    types()
    rc = _init("ledger")

    # assert
    said = capsys.readouterr()
    assert start.APPLICATION.image == "" and rc == 0 and "What shall it be" not in said.out and "ask" not in said.err
    assert (tmp_path / "ledger" / "ledger.yaml").is_file() and types.image.asked == []


def test_enter_gives_the_empty_product_as_without_a_question(types, named, tmp_path, capsys, monkeypatch):
    # act
    types("")
    rc = _init("ledger", "--dir", "asked")
    assert capsys.readouterr().out.startswith(EMPTY) and rc == 0 and types.left() == ""
    with monkeypatch.context() as patched:
        patched.setattr(startdialog, "at_a_terminal", lambda: False)
        _init("ledger", "--dir", "not")

    # assert
    def files(root):
        return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    assert files(tmp_path / "asked") == files(tmp_path / "not") and types.image.asked == []


def test_an_application_goes_on_with_the_named_image(types, named, tmp_path, capsys):
    # act
    types("2", "", "", "acme", "")
    rc = _init("ledger")

    # assert
    said = capsys.readouterr()
    assert rc == 0 and types.image.asked[0] == ("ready", NAMED) and f'image = "{NAMED}"' in _firn(types)
    assert "simplon init ledger --start cleon-firn --answer title=Ledger" in said.out and "somebody you trust" not in said.err


def test_the_named_image_goes_by_its_name_as_an_option(types, named, capsys):
    # act
    types()

    # assert
    assert _init("ledger", "--start", "cleon-firn", *ANSWERS) == 0
    assert types.image.asked[0] == ("ready", NAMED) and "somebody you trust" not in capsys.readouterr().err


@pytest.mark.parametrize("args", [("--force",), ("--orch-dir", "orchestrator"), ("--image-pin", "ghcr.io/x/y:v0.101.0")])
def test_an_option_of_the_empty_product_answers_the_question(types, named, capsys, args):
    # act
    types()

    # assert
    assert _init("ledger", *args) == 0 and "What shall it be" not in capsys.readouterr().out


def test_where_a_product_is_there_nobody_is_asked(types, named, tmp_path, capsys):
    # arrange
    (tmp_path / "ledger.sh").write_text("mine", encoding="utf-8")
    types()

    # act / assert
    assert _init("ledger", "--dir", ".") == 2
    said = capsys.readouterr()
    assert said.out == "" and "refusing to overwrite" in said.err


@pytest.mark.parametrize("args", [(), ("--ask",), ("--start", IMAGE)])
def test_inside_a_repository_it_is_refused_before_the_first_question(types, named, tmp_path, capsys, args):
    # arrange
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)

    # act
    types("1")
    rc = _init("ledger", *args)

    # assert
    said = capsys.readouterr()
    assert rc == 2 and f"{tmp_path / 'ledger'} is inside the git repository {tmp_path}, " in said.err and said.out == ""
    assert types.left() == "1\n" and types.image.asked == [] and [path.name for path in tmp_path.iterdir()] == [".git"]


@pytest.mark.parametrize("is_named", [True, False])
def test_a_plain_init_that_asks_nothing_makes_the_empty_product_inside_a_repository(types, tmp_path, monkeypatch, is_named):
    # arrange
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    types()
    if is_named:
        monkeypatch.setattr(start, "APPLICATION", start.APPLICATION._replace(image=NAMED))
        monkeypatch.setattr(startdialog, "at_a_terminal", lambda: False)

    # act / assert: it makes no repository, so the one around it holds the product
    assert _init("ledger") == 0 and not (tmp_path / "ledger" / ".git").exists()


def test_without_a_terminal_a_plain_init_asks_nothing_though_an_image_is_named(types, named, tmp_path, capsys, monkeypatch):
    # arrange
    types()
    monkeypatch.setattr(startdialog, "at_a_terminal", lambda: False)

    # act / assert
    assert _init("ledger") == 0 and "What shall it be" not in capsys.readouterr().out and types.image.asked == []


# ---- --ask ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("args", [(), ("--start", IMAGE)])
def test_ask_without_a_terminal_is_refused(types, named, tmp_path, capsys, monkeypatch, args):
    # arrange
    types()
    monkeypatch.setattr(startdialog, "at_a_terminal", lambda: False)

    # act / assert
    assert _init("ledger", "--ask", *args) == 2
    assert "--ask needs a terminal to ask at, and there is none here. Nothing was written." in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [] and types.image.asked == []


def test_ask_says_when_there_is_nothing_to_ask(types, capsys):
    # act
    types()

    # assert
    assert _init("ledger", "--ask") == 0
    assert "there is nothing to ask, since this simplon names no application yet: it makes the empty product" in capsys.readouterr().err


def test_ask_asks_what_a_plain_init_asks(types, named, capsys):
    # act
    types("1")

    # assert
    assert _init("ledger", "--ask") == 0 and capsys.readouterr().out.startswith(EMPTY)


@pytest.mark.parametrize("args", [("--force",), ("--orch-dir", "x"), ("--launchers-only",), ("--estate",), ("--image-pin", "a:1")])
def test_ask_does_not_go_with_an_option_that_leaves_nothing_to_ask(types, capsys, args):
    # act
    with pytest.raises(SystemExit) as ended:
        _init("ledger", "--ask", *args)

    # assert
    assert ended.value.code == 2 and f"not with --ask, since there is nothing to ask: {args[0]}" in capsys.readouterr().err


@pytest.mark.parametrize("stdin, stdout, is_one", [(True, True, True), (True, False, False), (False, True, False), (None, True, False)])
def test_a_terminal_is_one_to_read_and_to_write(monkeypatch, stdin, stdout, is_one):
    # arrange
    class Stream:
        def __init__(self, tty):
            self.isatty = lambda: tty

    # act
    with monkeypatch.context() as patched:
        patched.setattr("sys.stdin", None if stdin is None else Stream(stdin))
        patched.setattr("sys.stdout", Stream(stdout))
        found = startdialog.at_a_terminal()

    # assert
    assert found is is_one


def test_an_origin_elsewhere_suggests_no_owner(tmp_path):
    # arrange
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "https://gitlab.example/acme/x.git"], check=True)

    # act / assert
    assert start._owner_of(tmp_path / "new") == "" and github.locate("https://github.com/acme/x") == ("acme/x", "https://api.github.com")
