"""The three keys a manifest says its commands with, in one place (si#1422).

`catalogue.yaml` and every product manifest write a body once, and a group of the command tree holds what runs it. The
constants are named for what a key DOES, because the words themselves are about to change places (si#1422): `tasks` and
`commands` swap, and `task` becomes `command`. Every line of Python that reads or writes a key of a raw
document takes it from here; `src/python/tests/test_manifest_words.py` names each place that writes one of the words
itself, with the reason.

These spell the keys and do not take them from here, so a change of the words has to visit them:
  - `templates/delivery/manifest.firnt`, generated from `src/firn/templates/writer.firnt`: what a firn model is
    written as. Its `yamlKey` maps the model's names to these words.
  - `manifest/modelschema.py`, generated from the same model: the names of its properties.
  - the starter manifest in `manifest/starter.py`, a text with the keys inside it.
  - `tasks/migrate.py`, which reads forms that no longer change.
And the messages: they print the keys inside a sentence, where no test looks for them.

This module imports nothing.
"""
from __future__ import annotations

#: At the top level of a manifest and of the catalogue: the bodies on offer, each declared once.
BODIES = "tasks"
#: In a group of the command tree: what the group holds, by the word a person types.
MEMBERS = "commands"
#: On a member of a group: the name or coordinate of the body it runs.
RUNS = "task"
