"""The three keys a manifest says its commands with, in one place (si#1422).

`catalogue.yaml` and every product manifest write a body once, and a group of the command tree holds what runs it. The
constants are named for what a key DOES, because the words themselves are about to change places (si#1422): `tasks` and
`commands` swap, and `task` becomes `command`. Every reader and writer of a raw document takes them from here;
`src/python/tests/test_manifest_words.py` names the modules that write one of the words themselves, each with its reason.

`simplon manifest migrate` keeps its own copies: it reads forms that no longer change. It imports nothing.
"""
from __future__ import annotations

#: At the top level of a manifest and of the catalogue: the bodies on offer, each declared once.
BODIES = "tasks"
#: In a group of the command tree: what the group holds, by the word a person types.
MEMBERS = "commands"
#: On a member of a group: the name or coordinate of the body it runs.
RUNS = "task"
