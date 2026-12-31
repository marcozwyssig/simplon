"""The page of the levels and types of a test (si#283, si#450), read back against the code: what it teaches is what the
kernel takes. AAA throughout.
"""
import re

import pytest

import sitepages
from simplon.manifest import testlevels
from simplon.tasks import testrun

PAGE = sitepages.chapter("test-levels.md")


def _text() -> str:
    return PAGE.read_text(encoding="utf-8")


# --- the set --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("words", testlevels.ALLOWED.values(), ids=testlevels.ALLOWED)
def test_the_page_names_every_word_a_test_may_say(words):
    for word in words:
        assert re.search(rf"^\|[^|]*`{word}`[^|]*\|", _text(), re.MULTILINE), f"`{word}` has no row in the page's tables"


def test_the_page_names_every_command_that_is_no_test():
    text = _text()
    assert all(f"`{command}`" in text[text.index("**What is a test:**"):] for command in testlevels.NO_TESTS)


# --- a name says nothing ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["delivery", "acceptance-ui"])
def test_a_gate_is_read_in_silence_whatever_its_name_says(name, capsys):
    """si#1427: `suites:` is read many times in one command, and the warning that stood here was 55 of 93 lines of one."""
    gate = testrun._gate({"name": name, "suite": "deploy/tests", "junit": "x.xml"}, "suites.runs[1]")
    said = capsys.readouterr()

    assert gate.name == name and said.out + said.err == ""


# --- si#290: what a gate assures, read back against the code ------------------------------------------


def test_the_page_names_every_verdict_a_gate_can_carry():
    """THE ANSWER si#290 ASKED FOR, held against the enum rather than against a memory of it.

    Four of eight products in this family declare no `suites: runs:`, and the one that was asked said
    nobody had ever named the benefit - *"Arbeit ohne erkennbaren Gewinn"*. The benefit is that a gate has
    five verdicts where an aggregate step has two, and the three extra ones are exactly the "nothing to
    do" cases this project separates from "failed".

    A number or a list typed into that page would be wrong on the first day nobody checks it, which is
    this repository's oldest lesson about documents. So the page is read back against `Verdict`."""
    from simplon.kernel.verdict import Verdict

    text = _text()

    for member in Verdict:
        assert member.name in text, (
            f"`{member.name}` is a verdict a gate can carry and the page does not name it - a product "
            f"reading it to decide whether gates are worth declaring would be told less than the truth")

    # AND EACH OF THE THREE EXTRA ONES IS EXPLAINED, not merely listed. The first draft of this test
    # asserted presence alone and stayed green when `KILLED` was struck from the table, because the name
    # still stood in the code block above it. A page that lists a verdict and does not say what it means
    # answers none of the question this chapter exists for.
    for name in ("SETUP_FAILED", "NOT_RUN", "KILLED"):
        assert f"| `{name}` |" in text, (
            f"`{name}` is listed but has no row saying what it means - listing it is not naming the "
            f"benefit, which is what si#290 asked for")


def test_the_page_says_an_aggregate_carries_only_two_of_them():
    """The comparison is the point, not the list. Without it the five verdicts read as trivia rather than
    as the reason to declare a section."""
    text = _text()

    assert "aggregate" in text
    assert "PASSED   FAILED" in text or "PASSED` or `FAILED" in text
