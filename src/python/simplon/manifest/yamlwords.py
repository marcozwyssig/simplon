"""The three keys a manifest says its commands with, in one place (si#1422).

`catalogue.yaml` and every product manifest write a body once, and a group of the command tree holds what runs it. The
constants are named for what a key DOES, because the words themselves changed places (si#1422): `tasks` and
`commands` swapped, and `task` became `command`. So a manifest says which words it is in (`KEY`), and one that does not
is not read: under the other words each of the two lists would be taken for the other. Every line of Python that reads or writes a key of a raw
document takes it from here; `src/python/tests/test_manifest_words.py` names each place that writes one of the words
itself, with the reason.

These spell the keys and do not take them from here, so a change of the words has to visit them:
  - `templates/delivery/manifest.firnt`, generated from `src/firn/templates/writer.firnt`: what a firn model is
    written as. It prints the model's own names, and the key line.
  - `manifest/modelschema.py`, generated from the same model: the names of its properties.
  - the starter manifest in `manifest/starter.py`, a text with the keys inside it.
  - `tasks/migrate.py` and `tasks/migratewords.py`, which read forms that no longer change.
A message that prints a key takes it from here too.

This module imports nothing.
"""
from __future__ import annotations

#: At the top level of a manifest: the words it is written in, and the only value this kernel reads (si#1422).
KEY = "words"
VERSION = 2
#: At the top level of a manifest and of the catalogue: the bodies on offer, each declared once.
BODIES = "commands"
#: In a group of the command tree: what the group holds, by the word a person types.
MEMBERS = "tasks"
#: On a member of a group: the name or coordinate of the body it runs.
RUNS = "command"

#: What the three were before si#1422, for the refusal of a manifest that still says them.
OLD_BODIES = "tasks"
OLD_MEMBERS = "commands"
OLD_RUNS = "task"

#: The coordinates that moved, old -> new. `docs:` named no group (si#1422); four of the five build something and the fifth
#: measures repositories. `test:gate` runs a suite, and a gate holds criteria and runs nothing, and
#: `test:unit` was named after a level the tests in it need not have (both si#450). No alias: the old
#: name is refused with the new one, and the migration writes it.
COORDINATES = {
    "docs:site": "build:site", "docs:reference": "build:cli-reference", "docs:acceptance": "build:acceptance-page",
    "docs:render": "build:documents", "docs:workflows-census": "support:workflows-census",
    "test:gate": "test:suite", "test:unit": "test:suite",
}
#: The ticket a coordinate moved with, where it is not si#1422.
MOVED_WITH = {"test:gate": "si#450", "test:unit": "si#450"}

#: The list of `suites:`, and its name before si#450.
SUITES = "suites"
SUITE_RUNS = "runs"
OLD_SUITE_RUNS = "gates"
