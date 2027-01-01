"""The choices of an image that starts products, and the answers as firn reads them (si#1461). Pure text; what firn makes of
the answers is `test_startimage_e2e.py`. AAA throughout."""
import copy
import json

import pytest

from conftest import FIXTURES
from simplon.manifest import startchoices
from simplon.manifest.startchoices import StartRefused

TEXT = (FIXTURES / "starter" / "choices.json").read_text(encoding="utf-8")
WHOLE = json.loads(TEXT)
GIVEN = {"title": "Kassenbuch", "login": "gitlab", "owner": "acme"}


def _changed(change) -> str:
    document = copy.deepcopy(WHOLE)
    change(document)
    return json.dumps(document)


def _answered(given=GIVEN, replaced=None, text=TEXT, product="ledger"):
    return startchoices.answered(startchoices.read(text), product=product, image="starter:1", given=given, replaced=replaced or {})


def _two(document) -> None:
    second = copy.deepcopy(document["combinations"][0])
    second["name"] = "service"
    document["combinations"].append(second)


def test_the_choices_are_read_whole():
    # act
    choices = startchoices.read(TEXT)

    # assert
    web, = choices.combinations
    assert (choices.type, choices.oldest, web.name, web.finish) == ("starter.NewProduct", "0.100.0", "web", ("build library", "build note"))
    title, login = web.questions
    assert (title.longest, title.without, title.values) == (60, ("{", "}"), ())
    assert [each.write for each in login.values] == ["starter.Entra", "starter.GitLab"]
    assert (title.default, login.default) == (None, "gitlab")
    assert web.needs[0].env == "LIBRARY_TOKEN" and web.needs[0].artifacts == ("library",)


@pytest.mark.parametrize("change, says", [
    (lambda d: d.update(seam=2, later={}), "the form 2 of the choices and this simplon knows 1: take a newer simplon"),
    (lambda d: d.update(seam=0), "at seam: it is 0"),
    (lambda d: d.update(seam=True), "at seam: it is True"),
    (lambda d: d.pop("seam"), "at seam: it is None"),
    (lambda d: d.update(colour="red"), "at the file: this simplon does not know 'colour' in the form 1"),
    (lambda d: d["combinations"][0].update(hint="x"), r"at combinations\[0\]: this simplon does not know 'hint'"),
    (lambda d: d["combinations"][0]["questions"][0].update(default="x"), r"questions\[0\].default: it goes with `values`"),
    (lambda d: d["combinations"][0]["questions"][1].update(default="okta"), r"questions\[1\].default: 'okta' is none of entra, gitlab"),
    (lambda d: d["combinations"][0]["questions"][1].update(default=None), r"questions\[1\].default: None is none of entra, gitlab"),
    (lambda d: d["combinations"][0]["questions"][0]["text"].update(shortest=1), r"questions\[0\].text: this simplon does not know"),
    (lambda d: d["combinations"][0]["questions"][1]["values"][0].update(x=1), r"values\[0\]: this simplon does not know 'x'"),
    (lambda d: d["combinations"][0]["needs"][0].update(host="x"), r"needs\[0\]: this simplon does not know 'host'"),
    (lambda d: d["simplon"].pop("tested"), "at simplon: it lacks tested"),
    (lambda d: d["simplon"].update({"from": "new"}), "at simplon.from: 'new' is not of the form"),
    (lambda d: d.update(combinations=[]), "at combinations: there is none"),
    (lambda d: d["combinations"].append(d["combinations"][0]), "at combinations: web is named more than once"),
    (lambda d: d["combinations"][0]["questions"][1].update(values=[]), r"questions\[1\].values: there is none"),
    (lambda d: d["combinations"][0]["questions"][1].update(text={}), "one of `text` and `values`"),
    (lambda d: d["combinations"][0]["questions"][0].update(name="owner"), "owner is named more than once"),
    (lambda d: d["combinations"][0]["replaceable"].append("title"), "title is named more than once"),
    (lambda d: d["combinations"][0].update(label="\x1b[2Ja title"), "holds a control character"),
    (lambda d: d["combinations"][0]["questions"][0].update(label="two\nlines"), "holds a control character"),
    (lambda d: d["combinations"][0]["questions"][0]["text"].update(longest="60"), "text.longest: it is '60'"),
    (lambda d: d.update(type="starter.X {"), "at type: 'starter.X {' is not of the form"),
])
def test_choices_simplon_does_not_understand_are_refused_with_their_place(change, says):
    with pytest.raises(StartRefused, match=says):
        startchoices.read(_changed(change))


@pytest.mark.parametrize("text, says", [
    ("{", "it is no JSON"), ("[]", "at seam"), ('{"seam": 1, "seam": 1}', "the key 'seam' stands twice"), ("[" * 100000, "at the file"),
])
def test_a_file_that_is_no_choices_at_all_is_refused(text, says):
    with pytest.raises(StartRefused, match=says):
        startchoices.read(text)


def test_the_answers_are_a_model_of_the_images_class():
    # act
    answers = _answered()

    # assert
    assert answers.firn == ('package answers\n\nAnswers typeOf starter.NewProduct {\n  product = "ledger"\n  owner = "acme"\n'
                            '  image = "starter:1"\n  combination = "web"\n  title = "Kassenbuch"\n  login = starter.GitLab\n}\n')
    assert answers.given == GIVEN and answers.combination.name == "web"


def test_a_quote_and_a_backslash_are_escaped_and_nothing_else_is():
    assert startchoices.quoted('a "b" \\n $x ü') == r'"a \"b\" \\n $x ü"'


def test_every_missing_answer_is_named_at_once_with_its_values():
    # act
    with pytest.raises(StartRefused) as refused:
        _answered({})

    # assert: a text has its rule, and no default is taken for an answer
    assert str(refused.value).splitlines() == [
        "title is missing: Title people read, a text of at most 60 characters and without '{' '}'",
        "login is missing: How people sign in, one of entra (Office 365 (Entra)), gitlab (GitLab groups)",
        "owner is missing: GitHub account of the repository, a text"]


def test_the_combination_is_asked_for_only_where_there_are_two():
    # act
    with pytest.raises(StartRefused) as refused:
        _answered({}, text=_changed(_two))
    chosen = _answered({**GIVEN, "combination": "service"}, text=_changed(_two))

    # assert
    assert str(refused.value).splitlines()[0] == ("combination is missing, one of web (A stand-in application), "
                                                  "service (A stand-in application)")
    assert "owner is missing" in str(refused.value)
    assert chosen.combination.name == "service" and '  combination = "service"\n' in chosen.firn
    assert chosen.given["combination"] == "service"


@pytest.mark.parametrize("given, says", [
    ({"login": "okta"}, r"login: 'okta' is none of entra \(Office 365 \(Entra\)\), gitlab \(GitLab groups\)"),
    ({"colour": "red"}, "there is no question 'colour'; asked are title, login, owner, combination"),
    ({"product": "x"}, "there is no question 'product'"),
    ({"image": "x"}, "there is no question 'image'"),
    ({"combination": "desk"}, "combination: 'desk' is none of web"),
    ({"owner": "a b"}, "owner: 'a b' is no account"),
    ({"owner": ""}, "owner: '' is no account"),
    ({"title": "x" * 61}, "title: .* has to be a text of at most 60 characters and without"),
    ({"title": "a{b"}, "title: 'a{b' has to be a text"),
    ({"title": " "}, "title: ' ' is empty"),
    # none of these is in the question's `without`
    ({"title": "a\nb"}, r"title: 'a\\nb' holds a line break or another control character"),
    ({"title": "a\x1b[2J"}, "title: .* control character"),
    ({"title": "a\u2028b"}, "title: .* control character"),
    ({"title": "a\udcffb"}, "title: .* control character"),
])
def test_a_wrong_answer_is_refused_with_the_name_of_the_question(given, says):
    with pytest.raises(StartRefused, match=says):
        _answered({**GIVEN, **given})


def test_a_replaced_version_reaches_the_model():
    assert '  libraryVersion = "0.13.0.dev1"\n' in _answered(replaced={"libraryVersion": "0.13.0.dev1"}).firn


@pytest.mark.parametrize("replaced, says", [
    ({"title": "x"}, "--replace title: nothing would read it; web lets libraryVersion, librarySha256 be replaced"),
    ({"libraryVersion": "1\n2"}, "--replace libraryVersion: .* control character"),
    ({"libraryVersion": ""}, "--replace libraryVersion: '' is empty"),
])
def test_what_nothing_would_read_is_not_replaced(replaced, says):
    with pytest.raises(StartRefused, match=says):
        _answered(replaced=replaced)


@pytest.mark.parametrize("version, fits", [
    ("0.99.9", False), ("0.100.0rc1", False), ("0.100.0", True), ("0.100", True), ("0.100.0.post1", True), ("0.101.0", True), ("1.0", True),
])
def test_a_simplon_older_than_the_image_needs_is_refused(version, fits):
    # arrange
    choices = startchoices.read(TEXT)

    # act / assert
    if fits:
        startchoices.held_against(choices, version)
    else:
        with pytest.raises(StartRefused, match=f"needs simplon 0.100.0 or newer, .* would run {version}: take simplon 0.101.0"):
            startchoices.held_against(choices, version)


def test_a_version_nobody_writes_is_no_version():
    with pytest.raises(StartRefused):
        startchoices.read(TEXT.replace("0.100.0", "9" * 5000))


def test_what_somebody_else_says_does_not_move_the_cursor_or_turn_the_line():
    assert startchoices.printable("a\tü\r\nb\x1b[2J\r\u202ec\x07") == "a\tü\nb\\x1b[2J\\r\\u202ec\\x07"
    assert startchoices.unshown("x\u202eevil") and startchoices.unshown("\u2067") and not startchoices.unshown("Kassenbüch")


def test_a_simplon_newer_than_the_image_was_tried_with_is_said_and_goes_on():
    # arrange
    choices = startchoices.read(TEXT)

    # act / assert
    assert startchoices.held_against(choices, "0.101.0") == ""
    assert "tried with simplon 0.101.0, and this is the newer 0.102.0" in startchoices.held_against(choices, "0.102.0")


def test_the_questions_are_shown_as_a_person_types_the_answers():
    assert startchoices.shown(startchoices.read(TEXT)).splitlines() == [
        "combination=web: A stand-in application",
        "  title: Title people read, a text of at most 60 characters and without '{' '}'",
        "  login: How people sign in",
        "    login=entra: Office 365 (Entra)",
        "    login=gitlab: GitLab groups (the default)",
        "  owner: GitHub account of the repository, a text",
        "  --replace takes libraryVersion, librarySha256"]
