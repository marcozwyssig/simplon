"""What an image that starts products lets a person choose, and the answers as the model it generates from (si#1461).

The image carries `choices.json`: the combinations its maintainers have tried, and what each asks. `read` takes it strictly, because
a key passed over is a question nobody asks. Hence the number `seam`: an image that needs a new key raises it, and a simplon
that does not know the number says so instead of guessing. `answered` holds a person's answers against it and
gives them back as `answers.firn`, one resource of the image's own class, so firn refuses whatever is still wrong.

Text in, text out: nothing here starts a container or asks a person.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import NamedTuple, NoReturn

#: The form of `choices.json` and of the answers this simplon knows.
SEAM = 1

#: The answers every combination takes. The command gives the first two; a person gives the others.
GIVEN = ("product", "image")
ASKED = ("owner", "combination")

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_RESOURCE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z][A-Za-z0-9_-]*)*")
_VARIABLE = re.compile(r"[A-Z_][A-Z0-9_]*")
_REPOSITORY = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
_OWNER = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
_VERSION = re.compile(r"(\d+(?:\.\d+)*)((?:a|b|rc)\d+)?")
#: Control characters, half characters, and the two line breaks that are neither.
_UNSHOWN = ("Cc", "Cs", "Zl", "Zp")


class StartRefused(ValueError):
    """A product is not started, and nothing was written; the message says why, for a person."""


class Value(NamedTuple):
    name: str
    label: str
    write: str


class Question(NamedTuple):
    """`values` to choose from, or a text when there are none. `default` is the value a dialog suggests; it never answers for a person."""

    name: str
    label: str
    values: tuple[Value, ...] = ()
    longest: int | None = None
    without: tuple[str, ...] = ()
    default: str | None = None


class Need(NamedTuple):
    env: str
    repository: str
    artifacts: tuple[str, ...]
    why: str


class Combination(NamedTuple):
    name: str
    label: str
    questions: tuple[Question, ...]
    replaceable: tuple[str, ...]
    needs: tuple[Need, ...]
    finish: tuple[str, ...]


class Choices(NamedTuple):
    oldest: str
    tested: str
    type: str
    combinations: tuple[Combination, ...]


class Answers(NamedTuple):
    """`given` is what the same command needs to come to the same product, `firn` the text of `answers.firn`."""

    combination: Combination
    given: Mapping[str, str]
    firn: str


def unshown(text: str) -> bool:
    """Whether `text` holds a character that is a line break, moves the cursor or is none at all."""
    return any(unicodedata.category(each) in _UNSHOWN for each in text)


# --- choices.json --------------------------------------------------------------------------------------------------


def read(text: str) -> Choices:
    """`choices.json`. What is wrong with it is the image's to mend, so the message names the place in the file."""
    try:
        document = json.loads(text, object_pairs_hook=_once)
    except ValueError as broken:
        _broken("the file", f"it is no JSON ({broken})")
    except RecursionError:
        _broken("the file", "it is nested too deep")
    seam = document.get("seam") if isinstance(document, dict) else None
    if type(seam) is not int or seam < 1:
        _broken("seam", f"it is {seam!r}, not a number from 1 on")
    if seam > SEAM:
        raise StartRefused(f"the image has the form {seam} of the choices and this simplon knows {SEAM}: take a newer simplon")
    whole = _object(document, "the file", ("seam", "simplon", "type", "combinations"))
    versions = _object(whole["simplon"], "simplon", ("from", "tested"))
    combinations = tuple(_combination(each, f"combinations[{at}]") for at, each in enumerate(_list(whole["combinations"], "combinations")))
    if not combinations:
        _broken("combinations", "there is none")
    _distinct((each.name for each in combinations), "combinations")
    return Choices(_matching(versions["from"], "simplon.from", _VERSION), _matching(versions["tested"], "simplon.tested", _VERSION),
                   _matching(whole["type"], "type", _RESOURCE), combinations)


def _once(pairs: list[tuple[str, object]]) -> dict[str, object]:
    found = dict(pairs)
    if len(found) != len(pairs):
        names = [name for name, _ in pairs]
        raise ValueError(f"the key {next(name for name in names if names.count(name) > 1)!r} stands twice in one object")
    return found


def _broken(where: str, what: str) -> NoReturn:
    raise StartRefused(f"the image's choices.json is not usable, at {where}: {what}. That is for its maintainers to mend")


def _object(value: object, where: str, needed: Iterable[str], other: Iterable[str] = ()) -> dict[str, object]:
    if not isinstance(value, dict):
        _broken(where, "it is no object")
    if missing := [key for key in needed if key not in value]:
        _broken(where, f"it lacks {', '.join(missing)}")
    if unknown := sorted(set(value) - {*needed, *other}):
        _broken(where, f"this simplon does not know {', '.join(map(repr, unknown))} in the form {SEAM}")
    return value


def _list(value: object, where: str) -> list[object]:
    if not isinstance(value, list):
        _broken(where, "it is no list")
    return value


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _broken(where, f"it is {value!r}, not a text")
    if unshown(value):
        _broken(where, f"{value!r} holds a control character")
    return value


def _matching(value: object, where: str, form: re.Pattern[str]) -> str:
    text = _text(value, where)
    if not form.fullmatch(text):
        _broken(where, f"{text!r} is not of the form it has to have")
    return text


def _matching_all(value: object, where: str, form: re.Pattern[str]) -> tuple[str, ...]:
    return tuple(_matching(each, f"{where}[{at}]", form) for at, each in enumerate(_list(value, where)))


def _distinct(names: Iterable[str], where: str) -> None:
    seen = list(names)
    if twice := sorted({name for name in seen if seen.count(name) > 1}):
        _broken(where, f"{', '.join(twice)} is named more than once")


def _combination(value: object, where: str) -> Combination:
    body = _object(value, where, ("name", "label", "questions"), ("replaceable", "needs", "finish"))
    questions = tuple(_question(each, f"{where}.questions[{at}]") for at, each in enumerate(_list(body["questions"], f"{where}.questions")))
    replaceable = _matching_all(body.get("replaceable", []), f"{where}.replaceable", _NAME)
    # The commands themselves are looked up in the product, once it is there.
    finish = tuple(_text(each, f"{where}.finish[{at}]") for at, each in enumerate(_list(body.get("finish", []), f"{where}.finish")))
    needs = tuple(_need(each, f"{where}.needs[{at}]") for at, each in enumerate(_list(body.get("needs", []), f"{where}.needs")))
    _distinct([*GIVEN, *ASKED, *(each.name for each in questions), *replaceable], where)
    return Combination(_matching(body["name"], f"{where}.name", _NAME), _text(body["label"], f"{where}.label"), questions, replaceable,
                       needs, finish)


def _question(value: object, where: str) -> Question:
    body = _object(value, where, ("name", "label"), ("text", "values", "default"))
    name, label = _matching(body["name"], f"{where}.name", _NAME), _text(body["label"], f"{where}.label")
    if ("text" in body) == ("values" in body):
        _broken(where, "it has to have one of `text` and `values`")
    if "values" in body:
        values = []
        for at, each in enumerate(_list(body["values"], f"{where}.values")):
            here = f"{where}.values[{at}]"
            one = _object(each, here, ("name", "label", "write"))
            values.append(Value(_matching(one["name"], f"{here}.name", _NAME), _text(one["label"], f"{here}.label"),
                                _text(one["write"], f"{here}.write")))
        if not values:
            _broken(f"{where}.values", "there is none")
        _distinct((each.name for each in values), f"{where}.values")
        default = next((each.name for each in values if each.name == body.get("default")), None)
        if "default" in body and default is None:
            _broken(f"{where}.default", f"{body['default']!r} is none of {', '.join(each.name for each in values)}")
        return Question(name, label, tuple(values), default=default)
    if "default" in body:
        _broken(f"{where}.default", "it goes with `values`")
    rule = _object(body["text"], f"{where}.text", (), ("longest", "without"))
    longest = rule.get("longest")
    if "longest" in rule and (type(longest) is not int or longest < 1):
        _broken(f"{where}.text.longest", f"it is {longest!r}, not a number from 1 on")
    without = _list(rule.get("without", []), f"{where}.text.without")
    if any(not isinstance(each, str) or not each for each in without):
        _broken(f"{where}.text.without", f"{without!r} is no list of texts")
    return Question(name, label, (), longest if isinstance(longest, int) else None, tuple(map(str, without)))


def _need(value: object, where: str) -> Need:
    body = _object(value, where, ("env", "repository", "artifacts", "why"))
    return Need(_matching(body["env"], f"{where}.env", _VARIABLE), _matching(body["repository"], f"{where}.repository", _REPOSITORY),
                _matching_all(body["artifacts"], f"{where}.artifacts", _NAME), _text(body["why"], f"{where}.why"))


# --- the version ----------------------------------------------------------------------------------------------------


def _order(version: str) -> tuple[list[int], bool, str]:
    """A version to compare by: 1.0 is 1.0.0, and a candidate comes before what it is one of."""
    found = _VERSION.match(version)
    assert found is not None                    # `released_pin` and `read` hand on nothing else
    numbers = [int(each) for each in found[1].split(".")]
    while numbers and not numbers[-1]:
        numbers.pop()
    return numbers, not found[2], found[2] or ""


def held_against(choices: Choices, version: str) -> str:
    """`version`, the simplon the new product will pin, against what the image was tried with: refused when it is too old, and
    a sentence to show when it is newer, "" when there is nothing to say."""
    if _order(version) < _order(choices.oldest):
        raise StartRefused(f"the image needs simplon {choices.oldest} or newer, and a product made here would run {version}: take "
                           f"simplon {choices.tested}")
    if _order(version) > _order(choices.tested):
        return f"the image was tried with simplon {choices.tested}, and this is {version}: what does not fit ends the run"
    return ""


# --- the answers ----------------------------------------------------------------------------------------------------


def combination_of(choices: Choices, given: Mapping[str, str]) -> Combination | None:
    """The one `given` names, or the only one there is; None when it has to be said."""
    if "combination" not in given:
        return choices.combinations[0] if len(choices.combinations) == 1 else None
    return next((each for each in choices.combinations if each.name == given["combination"]), None)


def answered(choices: Choices, *, product: str, image: str, given: Mapping[str, str], replaced: Mapping[str, str]) -> Answers:
    """The answers as firn reads them. Everything that is wrong or missing is said at once, and nothing is guessed."""
    chosen = combination_of(choices, given)
    if chosen is None:
        wrong = _offered("combination", choices.combinations, given)
        # What else is asked depends on it.
        raise StartRefused("\n".join([wrong, *([] if "owner" in given else [_owner_missing()])]))
    questions = {each.name: each for each in chosen.questions}
    wrong_ones = [f"there is no question {name!r}; asked are {', '.join([*questions, *ASKED])}" for name in given
                  if name not in questions and name not in ASKED]
    if "owner" not in given:
        wrong_ones.append(_owner_missing())
    elif not _OWNER.fullmatch(given["owner"]):
        wrong_ones.append(f"owner: {given['owner']!r} is no account on GitHub: letters, digits and hyphens")
    written = {"product": quoted(product), "owner": quoted(given.get("owner", "")), "image": quoted(image),
               "combination": quoted(chosen.name)}
    for question in chosen.questions:
        said = given.get(question.name)
        if question.values:
            value = next((each for each in question.values if each.name == said), None)
            if value is None:
                wrong_ones.append(_offered(question.name, question.values, given, question.label))
            else:
                written[question.name] = value.write
        elif said is None:
            wrong_ones.append(f"{question.name} is missing: {question.label}, a text{_rule(question)}")
        elif fault := _fault(question, said):
            wrong_ones.append(f"{question.name}: {said!r} {fault}")
        else:
            written[question.name] = quoted(said)
    for name, said in replaced.items():
        if name not in chosen.replaceable:
            wrong_ones.append(f"--replace {name}: nothing would read it; {chosen.name} lets "
                              f"{', '.join(chosen.replaceable) or 'nothing'} be replaced")
        elif not said.strip() or unshown(said):
            wrong_ones.append(f"--replace {name}: {said!r} is empty or holds a control character")
        else:
            written[name] = quoted(said)
    if wrong_ones:
        raise StartRefused("\n".join(wrong_ones))
    body = "".join(f"  {name} = {value}\n" for name, value in written.items())
    order = [*(["combination"] if len(choices.combinations) > 1 else []), *questions, "owner"]
    return Answers(chosen, {name: chosen.name if name == "combination" else given[name] for name in order},
                   f"package answers\n\nAnswers typeOf {choices.type} {{\n{body}}}\n")


def quoted(text: str) -> str:
    """`text` as a firn string. A control character has no place in it: `answered` has refused it."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _owner_missing() -> str:
    return "owner is missing: the GitHub account of the repository, a text"


def _offered(name: str, values: Iterable[Value | Combination], given: Mapping[str, str], label: str = "") -> str:
    offered = ", ".join(f"{each.name} ({each.label})" for each in values)
    if name in given:
        return f"{name}: {given[name]!r} is none of {offered}"
    return f"{name} is missing{f': {label}' if label else ''}, one of {offered}"


def _rule(question: Question) -> str:
    said = [f"of at most {question.longest} characters"] if question.longest else []
    if question.without:
        said.append(f"without {' '.join(map(repr, question.without))}")
    return f" {' and '.join(said)}" if said else ""


def _fault(question: Question, said: str) -> str:
    """What is wrong with a text, "" when nothing is. A control character is refused whatever the question says."""
    if not said.strip():
        return "is empty"
    if unshown(said):
        return "holds a line break or another control character"
    if question.longest is not None and len(said) > question.longest or any(each in said for each in question.without):
        return f"has to be a text{_rule(question)}"
    return ""


def shown(choices: Choices) -> str:
    """The questions and their values, for a person who writes the command."""
    lines = []
    for each in choices.combinations:
        lines.append(f"combination={each.name}: {each.label}")
        for question in each.questions:
            lines.append(f"  {question.name}: {question.label}" + ("" if question.values else f", a text{_rule(question)}"))
            lines += [f"    {question.name}={value.name}: {value.label}{' (the default)' if value.name == question.default else ''}"
                      for value in question.values]
        lines.append("  owner: the GitHub account of the repository, a text")
        if each.replaceable:
            lines.append(f"  --replace takes {', '.join(each.replaceable)}")
    return "\n".join(lines)
