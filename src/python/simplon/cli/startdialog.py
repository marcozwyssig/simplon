"""The questions `simplon init` asks a person at a terminal (si#1461).

WHAT TO ASK COMES FROM THE IMAGE (`startchoices`); how it is asked is here, and nothing else: no container, no file. An answer that
does not fit is asked for again with its reason, in the words the options are refused with. Enter takes what stands in brackets,
and where nothing does there is nothing to take.

A CTRL-C AND THE END OF THE INPUT ARE ONE ANSWER, "stop": both leave as a KeyboardInterrupt that names the question.
"""
from __future__ import annotations

import functools
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence

from simplon.manifest import startchoices
from simplon.manifest.startchoices import Choices, Combination, Question


def at_a_terminal() -> bool:
    """Whether somebody can read a question here and answer it."""
    return all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout))


def is_an_application(label: str) -> bool:
    """The first question: the empty product, which Enter takes, or the application `label` describes."""
    return _chosen("What shall it be?", [("empty", "an empty product: launchers, a manifest and the folders"), ("application", label)],
                   "empty") == "application"


def combination(choices: Choices) -> str:
    return _chosen("Which application?", [(each.name, each.label) for each in choices.combinations], None)


def answers(questions: Iterable[Question], suggested: Mapping[str, str]) -> dict[str, str]:
    """An answer to each of `questions`. `suggested` has what Enter takes for a text, by the question's name, or by "" for
    every other one."""
    found = {}
    for question in questions:
        if question.values:
            found[question.name] = _chosen(question.label, [(each.name, each.label) for each in question.values], question.default)
            continue
        default = suggested.get(question.name, suggested.get("", ""))
        if startchoices.fault(question, default):
            default = ""
        found[question.name] = _said(f"{question.label}{f' [{default}]' if default else ''}: ", default,
                                     functools.partial(startchoices.fault, question))
    return found


def is_wanted(chosen: Combination, given: Mapping[str, str]) -> bool:
    """The last question, below what was answered."""
    asked = [each.name for each in (*chosen.questions, startchoices.OWNER)]
    print(f"\n{chosen.label}\n  {', '.join(f'{name} = {given[name]}' for name in asked)}")
    return _said("Make it? [Y/n] ", "y", lambda said: "" if said.lower() in ("y", "yes", "n", "no") else "is neither y nor n").lower().startswith("y")


def _chosen(label: str, values: Sequence[tuple[str, str]], default: str | None) -> str:
    """One of `values`, name and label each, by its number or its name."""
    print(label)
    for number, (_, each) in enumerate(values, 1):
        print(f"  {number}  {each}")
    by_word = {word: name for number, (name, _) in enumerate(values, 1) for word in (name, str(number))}
    preset = next((str(number) for number, (name, _) in enumerate(values, 1) if name == default), "")
    said = _said(f"Choose{f' [{preset}]' if preset else ''}: ", preset,
                 lambda said: "" if said in by_word else f"is not a number from 1 to {len(values)}")
    return by_word[said]


def _said(prompt: str, default: str, fault: Callable[[str], str]) -> str:
    """What a person types, once `fault` has nothing against it. Read from stdin itself, since `input` writes its prompt to stderr."""
    while True:
        try:
            print(prompt, end="", flush=True)       # in here: whoever reads the question may stop at once
            line = sys.stdin.readline()
        except UnicodeDecodeError:
            print("  that is no text in this terminal's encoding")
            continue
        except KeyboardInterrupt as stopped:
            stopped.add_note(_asked(prompt))
            raise
        if not line:
            ended = KeyboardInterrupt()
            ended.add_note(_asked(prompt))
            raise ended
        said = line.strip() or default
        if not said:
            print("  this has to be answered")
        elif why := fault(said):
            print(f"  {said!r} {why}")
        else:
            return said


def _asked(prompt: str) -> str:
    return f"the question {prompt.strip().rstrip(':')!r}"
