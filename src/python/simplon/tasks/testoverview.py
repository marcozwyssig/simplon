"""The page in front of a run's test report (si#450): every level of test, and what is known of each.

ALLURE SHOWS WHAT RAN, by the test's own names. It cannot show a level nobody has a test of, cannot sort by level and type,
and cannot say that one test stands for two levels. This page can: always the five levels, in their order, each with its
tests by type, and for a level without a result the reason. It links into the Allure report for everything else.

THREE PLACES, ONE TABLE (`levels`): an HTML file beside the Allure file (`html`), the page of the workflow run
(`markdown`), and the terminal, where `runreport` says the same.

A TEST WITH SEVERAL LEVELS OR TYPES stands under each of them and says so, and the totals count it once.
"""
from __future__ import annotations

import base64
import html as markup
import json
import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, NamedTuple

from simplon.manifest import testlevels

if TYPE_CHECKING:
    from simplon.tasks.runreport import Entry

STARTED, PASSED, FAILED, NOT_RUN = "started", "passed", "failed", "not-run"
_WORDS = {PASSED: "passed", FAILED: "FAILED", STARTED: "NO RESULT", NOT_RUN: "NOT RUN"}
NO_TEST = "this product has no test of this level"
HEAD = ("Type", "Test object", "Result", "Tests", "Time")


class Line(NamedTuple):
    """What the report says about one test: its name there, how it ended, and the sentence; whose hand-in it was, the tests
    in it (None: it has none to count, or not `whole`: a file of it holds tests that cannot be counted), how many are red, the seconds it took (None: not known), and the name of its group
    in the Allure report."""

    heading: str
    state: str
    said: str
    slug: str = ""
    cases: "int | None" = None
    red: int = 0
    seconds: "float | None" = None
    group: str = ""
    whole: bool = True
    advisory: bool = False      # its red decides nothing, which a page beside a green run has to say


class Row(NamedTuple):
    """A test at one place of the table. `beside`: the other levels and types it stands under."""

    type: str
    line: Line
    beside: tuple[str, ...]


class Level(NamedTuple):
    """One level: its tests with a word on how they ended, and a sentence for each reason others did not run."""

    name: str
    rows: tuple[Row, ...]
    without: tuple[str, ...]


def levels(lines: Sequence[Line], entries: "Sequence[Entry]") -> tuple[Level, ...]:
    """The five levels. Those of a test are its entry's, so a line of no entry stands under none (`_loose`)."""
    of = {entry.slug: entry for entry in entries}
    out: list[Level] = []
    for level in testlevels.LEVELS:
        rows: list[Row] = []
        idle: dict[str, list[str]] = {}
        for line in lines:
            entry = of.get(line.slug)
            if entry is None or level not in entry.level:
                continue
            if line.state == NOT_RUN:
                idle.setdefault(line.said, []).append(line.heading)
                continue
            for kind in entry.type:
                rows.append(Row(kind, line, (*(each for each in entry.level if each != level),
                                             *(each for each in entry.type if each != kind))))
        rows.sort(key=lambda row: testlevels.TYPES.index(row.type) if row.type in testlevels.TYPES else len(testlevels.TYPES))
        without = tuple(f"{_WORDS[NOT_RUN]}, {why}: {', '.join(names)}" for why, names in idle.items())
        out.append(Level(level, tuple(rows), without or (() if rows else (NO_TEST,))))
    return tuple(out)


def _loose(lines: Sequence[Line], entries: "Sequence[Entry]") -> list[Line]:
    """Results of a test the manifest does not declare: they are said, not dropped."""
    known = {entry.slug for entry in entries}
    return [line for line in lines if line.slug not in known]


def total(lines: Sequence[Line]) -> str:
    """Each test once, whatever number of levels it stands under."""
    ran = [line for line in lines if line.state in (PASSED, FAILED)]
    tests, red = sum(line.cases or 0 for line in ran), sum(line.red for line in ran)
    ends = (("passed", PASSED, None), ("FAILED", FAILED, False), ("FAILED (advisory)", FAILED, True))
    count = {word: sum(line.state == state and advisory in (None, line.advisory) for line in ran) for word, state, advisory in ends}
    said = ", ".join(f"{number} {word}" for word, number in count.items() if number)
    lost = sum(line.state == STARTED for line in lines)
    return (f"{len(ran)} test object{'' if len(ran) == 1 else 's'} ran{f' ({said})' if said else ''}, "
            f"{f'{lost} left NO RESULT, ' if lost else ''}"
            f"{'' if all(line.whole for line in ran) else 'at least '}{tests} test{'' if tests == 1 else 's'} in them, {red} of those red")


def _time(seconds: "float | None") -> str:
    if seconds is None:
        return "not known"
    whole = round(seconds)
    return f"{seconds:.1f} s" if seconds < 10 else f"{whole} s" if whole < 60 else f"{whole // 60} min {whole % 60} s"


def _tests(line: Line) -> str:
    return "not known" if line.cases is None and (line.state != PASSED or not line.whole) else "one check" if line.cases is None else \
        f"{line.cases}{f', {line.red} red' if line.red else ''}"


def _result(line: Line) -> str:
    return _WORDS[line.state] + (" (advisory)" if line.advisory and line.state in (FAILED, STARTED) else "") + ("" if line.state == PASSED else f": {line.said}")


def _again(row: Row) -> str:
    return f"the same test as under {', '.join(row.beside)}; counted once" if row.beside else ""


def markdown(lines: Sequence[Line], entries: "Sequence[Entry]") -> str:
    """The table for the page of a workflow run, which cannot link into a file of the run's archive."""
    def cell(text: str) -> str:
        return text.replace("|", "/").replace("\n", " ")

    out = ["## Tests", "", f"| Level | {' | '.join(HEAD)} |", "|---" * (len(HEAD) + 1) + "|"]
    for level in levels(lines, entries):
        name = f"**{level.name}**"
        for row in level.rows:
            again = f" ({_again(row)})" if row.beside else ""
            said = (row.type, f"{row.line.heading}{again}", _result(row.line), _tests(row.line), _time(row.line.seconds))
            out.append(f"| {name} | {' | '.join(map(cell, said))} |")
            name = ""
        for why in level.without:
            out.append(f"| {name} | | | {cell(why)} | | |")
            name = ""
    for line in _loose(lines, entries):
        out.append(f"| | | {cell(line.heading)} | {cell(_result(line))} | {_tests(line)} | {_time(line.seconds)} |")
    return "\n".join([*out, "", f"{total(lines)}.", ""]) + "\n"


_STYLE = """body{font:15px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:70rem;padding:0 1rem;color:#1c1c1c;background:#fff}
table{border-collapse:collapse;width:100%}th,td{text-align:left;vertical-align:top;padding:.4rem .7rem;border-bottom:1px solid #ddd}
tr.level th{background:#f1f3f5;font-size:1.05rem}td.why{color:#555}small{color:#555;display:block}
.passed{color:#176b2c}.failed{color:#a11616;font-weight:600}.started{color:#8a5200;font-weight:600}
@media(prefers-color-scheme:dark){body{color:#e6e6e6;background:#16181b}th,td{border-color:#3a3d42}tr.level th{background:#24272c}
small,td.why{color:#a8a8a8}.passed{color:#6fcf87}.failed{color:#ff8a8a}.started{color:#f0b45a}a{color:#8ab4f8}}"""


def html(lines: Sequence[Line], entries: "Sequence[Entry]", *, title: str, allure: str = "",
         groups: "Mapping[str, str] | None" = None) -> str:
    """The page as one file. `allure` is the name of the Allure file beside it, "" for none, and `groups` the id each of its
    groups has there: a test links to its own, and where the id is not known to the file as a whole."""
    say = markup.escape
    uids = groups or {}

    def named(line: Line) -> str:
        if not allure:
            return say(line.heading)
        uid = uids.get(line.group, "")
        return f'<a href="{say(allure)}{f"#suites/{say(uid)}" if uid else ""}">{say(line.heading)}</a>'

    def row(kind: str, line: Line, again: str) -> str:
        return (f"<tr><td>{say(kind)}</td><td>{named(line)}{f'<small>{say(again)}</small>' if again else ''}</td>"
                f'<td class="{line.state}">{say(_result(line))}</td><td>{say(_tests(line))}</td>'
                f"<td>{say(_time(line.seconds))}</td></tr>")

    body: list[str] = []
    for level in levels(lines, entries):
        body.append(f'<tr class="level"><th colspan="{len(HEAD)}">{level.name}</th></tr>')
        body += [row(each.type, each.line, _again(each)) for each in level.rows]
        body += [f'<tr><td class="why" colspan="{len(HEAD)}">{say(why)}</td></tr>' for why in level.without]
    if loose := _loose(lines, entries):
        body.append(f'<tr class="level"><th colspan="{len(HEAD)}">no test of the manifest</th></tr>')
        body += [row("", line, "") for line in loose]
    head = "".join(f"<th>{name}</th>" for name in HEAD)
    more = f'<p><a href="{say(allure)}">Every test by its name</a></p>' if allure else \
        "<p>There is no Allure report beside this page: nothing here could render one, or it failed.</p>"
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>{say(title)}</title><style>{_STYLE}</style>'
            f"</head>\n<body><h1>{say(title)}</h1><p>{say(total(lines))}.</p>{more}\n<table><thead><tr>{head}</tr></thead>\n<tbody>\n"
            + "\n".join(body) + "\n</tbody></table></body></html>\n")


_SUITES = re.compile(r"d\('data/suites\.json','([^']*)'\)")


def groups_of(report: str) -> dict[str, str]:
    """The id of each group in the text of a single-file Allure report, by its name; empty for a text that has none, and the
    page then links to the file."""
    found = _SUITES.search(report)
    if found is None:
        return {}
    try:
        tree = json.loads(base64.b64decode(found.group(1)))
        return {str(child["name"]): str(child["uid"]) for child in tree["children"]}
    except (ValueError, KeyError, TypeError):
        return {}
