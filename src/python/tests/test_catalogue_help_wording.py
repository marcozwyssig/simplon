"""The kernel's own help wording follows si#1188's rules 1 and 2 (Marco, 2026-12-14).

A command line in a group's listing is ONE line: at most `LIMIT` characters, starting with a verb, with no
trailing period; and it carries no ticket reference, no CAPITALS for emphasis ("THIS host") and none of the
internal terms in `INTERNAL`. Options and details go to the command's own `--help`: a catalogue task writes
them as `details` in tasks.firn, which catalogue.yaml carries as the second paragraph of `help`, and the
listing shows the first paragraph only. So the first paragraph is what is held here, for every catalogue task
and every catalogue group.

WHAT IS NOT HELD, on purpose: a product's own `help:` texts - its commands, its groups, its root intro. They
are the product's wording, and holding them to these rules would be a new expression rule over every product
manifest, which si#1188 ruled out. Only the kernel's catalogue (src/python/simplon/catalogue.yaml, generated from
src/firn/model/simplon/catalogue/) is read.

The verb test is a list, not a grammar: `VERBS` names the first words the catalogue uses. A new task that
starts with a real verb not on it adds the verb; one that starts with a noun ("firn helpers") is the case the
list exists to catch.
"""
from __future__ import annotations

import re

import pytest

from simplon.manifest import catalogue

LIMIT = 60

VERBS = frozenset({
    "Add", "Attach", "Audit", "Bring", "Build", "Check", "Commit", "Copy", "Create", "Cut", "Delete", "Deploy",
    "Download", "Fetch", "Format", "Generate", "Give", "Grant", "Initialise", "Install", "List", "Maintain", "Make",
    "Measure", "Merge", "Migrate", "Move", "Open", "Pack", "Package", "Print", "Produce", "Prune", "Publish", "Pull",
    "Push", "Put", "Re-render", "Regenerate", "Remove", "Rename", "Render", "Replace", "Restore", "Rewrite", "Run", "Set",
    "Show", "Stage", "Start", "Stop", "Type-check", "Upload", "Validate", "Verify", "Walk", "Watch", "Work",
    "Write", "Cap", "Drive",
})

#: Words a reader outside the kernel does not know, or that say why rather than what.
INTERNAL = ("M2", "verdict", "census", "idempotent")

#: All-capital words that are names, not emphasis.
ACRONYMS = frozenset({
    "CI", "CLI", "GHCR", "HEAD", "HTML", "JSON", "LAN", "LXC", "OCI", "PDF", "SDK", "VM", "CLAUDE.md", "VS", "VSX",
})

_TICKET = re.compile(r"\b[a-z-]*#\d+")


def summary(text: str) -> str:
    """The first paragraph of a help text: what a group's listing shows."""
    return " ".join(str(text).strip().split("\n\n", 1)[0].split())


def problems(text: str) -> list[str]:
    """Every way one help text's first paragraph breaks rules 1 and 2, empty when it keeps them."""
    line = summary(text)
    out: list[str] = []
    if len(line) > LIMIT:
        out.append(f"is {len(line)} characters, more than {LIMIT}")
    first = line.split(" ", 1)[0].rstrip(",;:") if line else ""
    if first not in VERBS:
        out.append(f"starts with {first!r}, which is not a verb on VERBS")
    if line.endswith("."):
        out.append("ends with a period")
    if _TICKET.search(line):
        out.append(f"names a ticket ({_TICKET.search(line).group(0)})")
    shouted = [w for w in re.findall(r"[A-Za-z][A-Za-z.]*", line)
               if len(w) > 1 and w.isupper() and w not in ACRONYMS]
    if shouted:
        out.append(f"writes {', '.join(shouted)} in capitals")
    internal = [term for term in INTERNAL if re.search(rf"\b{re.escape(term)}\b", line, re.IGNORECASE)]
    if internal:
        out.append(f"uses the internal term(s) {', '.join(internal)}")
    return out


def _groups(tree: dict, prefix: str = ""):
    for name, node in (tree or {}).items():
        path = f"{prefix} {name}".strip()
        yield path, str((node or {}).get("help", ""))
        yield from _groups((node or {}).get("groups") or {}, path)


_CATALOGUE = catalogue.load()
_TEXTS = [(f"task {key}", str(spec.get("help", ""))) for key, spec in _CATALOGUE.commands.items()] + \
         [(f"group {path}", text) for path, text in _groups(_CATALOGUE.groups)]


def test_the_catalogue_has_texts_to_hold():
    # A walk that found nothing would pass every rule below; it has to have found the catalogue.
    assert len(_CATALOGUE.commands) > 50 and sum(1 for name, _ in _TEXTS if name.startswith("group ")) > 5


@pytest.mark.parametrize(("where", "text"), _TEXTS, ids=[where for where, _ in _TEXTS])
def test_every_catalogue_help_line_keeps_rules_1_and_2(where, text):
    found = problems(text)
    assert not found, f"{where}: {summary(text)!r} " + "; ".join(found) + \
        " (si#1188: details go into `details` in tasks.firn, which only the command's own --help shows)"


@pytest.mark.parametrize(("planted", "expected"), [
    ("Check that THIS host can build linux/arm64", "capitals"),
    ("Cut the release tag at HEAD and push it (si#1170)", "ticket"),
    ("Validate the manifest against the M2 simplon ships", "internal"),
    ("Record the verdict", "not a verb"),
    ("firn helpers", "not a verb"),
    ("Produce the artefacts.", "period"),
    ("Install the host tooling the kernel needs, then every plugin the manifest names", "characters"),
])
def test_a_planted_bad_line_is_caught(planted, expected):
    # The rules seen red (si#1188): each planted line breaks exactly the rule it is named for.
    assert any(expected in found for found in problems(planted)), problems(planted)


def test_details_are_not_held_and_reach_the_commands_own_help_only():
    # The second paragraph is free text for `--help`: a long detail with a period and a flag is fine.
    assert problems("Rename origin's default branch to main\n\nOnly checks, unless --force. Needs admin rights.") == []
