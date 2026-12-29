"""The pass that says a manifest in the words of si#1422 (`simplon.tasks.migratewords`)."""
from __future__ import annotations

import re

import pytest
import yaml

from simplon.tasks import migratewords
from simplon.tasks.migratewords import Unjudged, swap

import realmanifests

OLD = '''# the head: `commands:` and task: stay in a comment
product: demo   # its name

tasks:
  "own":   { impl: "demo.own:run", help: "run the task: of commands:" }   # kept
ci:
  prepare: { commands: 3, task: x }
  build:
    help: Build.
    commands:
      # a word about it
      wheel: { task: "build:wheel" , with: { task: "a", commands: [b] } }
      'odd':
        "task":  'own'
        help: |
          task: build
          commands: none
    groups:
      deep: {commands: {one: {task: own}}}
cd:
  environments: { dev: { commands: 1, task: 2 } }
  deploy:
    commands: { up: { task: "deploy:up", with: &w { a: 1 } } }
support:
  commands:
    all: { help: x, depends_on: [wheel] }
  groups:
    git:
      commands: { log: { task: "own", with: *w } }
site: { commands: mine, tasks: mine, task: mine }
suites:
  unit: { gates: [ { command: "test unit" } ] }'''

NEW = '''# the head: `commands:` and task: stay in a comment
product: demo   # its name
words: 2

commands:
  "own":   { impl: "demo.own:run", help: "run the task: of commands:" }   # kept
ci:
  prepare: { commands: 3, task: x }
  build:
    help: Build.
    tasks:
      # a word about it
      wheel: { command: "build:wheel" , with: { task: "a", commands: [b] } }
      'odd':
        "command":  'own'
        help: |
          task: build
          commands: none
    groups:
      deep: {tasks: {one: {command: own}}}
cd:
  environments: { dev: { commands: 1, task: 2 } }
  deploy:
    tasks: { up: { command: "deploy:up", with: &w { a: 1 } } }
support:
  tasks:
    all: { help: x, depends_on: [wheel] }
  groups:
    git:
      tasks: { log: { command: "own", with: *w } }
site: { commands: mine, tasks: mine, task: mine }
suites:
  unit: { gates: [ { command: "test unit" } ] }'''


def test_only_the_words_at_their_places_change_and_the_key_is_added():
    done = swap(OLD)
    assert done.text == NEW, "no newline at the end either"
    assert done.moved == (
        "words: 2 added", "tasks: -> commands:", "ci: build: commands: -> tasks:",
        "ci: build: groups: deep: commands: -> tasks:", "cd: deploy: commands: -> tasks:",
        "support: commands: -> tasks:", "support: groups: git: commands: -> tasks:",
        "task: -> command: on 5 entries")
    assert done.checks == ("comments that name a key are as they were, on the new line(s) 1",)


def test_a_second_run_changes_nothing():
    assert swap(NEW) == migratewords.Swap(NEW)


@pytest.mark.parametrize("newline", ["\r\n", "\n"])
def test_the_line_endings_stay(newline):
    assert swap(OLD.replace("\n", newline)).text == NEW.replace("\n", newline)


@pytest.mark.parametrize("old, new", [
    ("{product: demo, tasks: {a: {impl: 'x:y'}}}", "{words: 2, product: demo, commands: {a: {impl: 'x:y'}}}"),
    ("tasks: {}\nproduct: demo\n", "commands: {}\nproduct: demo\nwords: 2\n"),
    ("tasks: {}\n", "words: 2\ncommands: {}\n"),
    ("  product: demo\n  tasks:\n", "  product: demo\n  words: 2\n  commands:\n"),
    ("x: &n demo\nproduct: *n\n", "words: 2\nx: &n demo\nproduct: *n\n"),
    ("product: demo", "product: demo\nwords: 2"),
    ("\ufeffproduct: demo\ntasks: {}\n", "\ufeffproduct: demo\nwords: 2\ncommands: {}\n"),
    ("---\nproduct: demo\ntasks: {}\n...\n", "---\nproduct: demo\nwords: 2\ncommands: {}\n...\n"),
    ("product: demo\nci: {build: {tasks: {a: {command: x}}}}\n",
     "product: demo\nwords: 2\nci: {build: {tasks: {a: {command: x}}}}\n"),
], ids=["flow", "product-last", "no-product", "indented", "alias", "one-line", "bom", "markers", "only-the-key"])
def test_where_the_key_goes(old, new):
    assert swap(old).text == new


def test_an_anchored_command_is_changed_once_and_a_merged_key_with_it():
    done = swap("product: demo\nx-base: &b { task: own }\nci:\n  build: &g\n    commands: &c\n"
                "      a: { <<: *b, help: x }\n  test:\n    commands: *c\n  release: *g\n")
    assert done.text == ("product: demo\nwords: 2\nx-base: &b { command: own }\nci:\n  build: &g\n    tasks: &c\n"
                         "      a: { <<: *b, help: x }\n  test:\n    tasks: *c\n  release: *g\n")
    assert done.checks == ("x-base: is one mapping with a command (an anchor), so its key changed too",)


@pytest.mark.parametrize("text, reason", [
    ("product: d\ntasks: {}\nci:\n  build:\n    tasks: {}\n", r"both words: `tasks:` \(line 2\).*`ci: build: tasks:` \(line 5\)"),
    ("product: d\nci: {build: {commands: {a: {task: x, command: y}}}}\n", r"both words.*`ci: build: commands: a: command:`"),
    ("product: d\nwords: 2\ntasks: {}\n", r"says `words: 2` and still writes `tasks:` \(line 3\), which is `commands:`"),
    ("product: d\nwords: 2\nsupport: {tasks: {a: {task: x}}}\n", r"still writes `support: tasks: a: task:`"),
    ("product: d\nwords: 3\n", r"says `words: 3`.*needs another version of simplon"),
    ("product: d\nwords: true\n", r"says `words: True`"),
    ("product: d\ncommands: {}\n", r"`commands:` at the top level \(line 2\)"),
    ("product: d\nci: &a\n  build: *a\n", "an anchor in it holds itself"),
])
def test_what_it_cannot_judge_it_says(text, reason):
    with pytest.raises(Unjudged, match=reason):
        swap(text)


def test_a_text_that_would_say_something_else_is_not_handed_out(monkeypatch):
    monkeypatch.setitem(migratewords._TOP, "tasks", "comands")
    real = migratewords._expected
    monkeypatch.setattr(migratewords, "_expected", lambda data: {
        ("commands" if key == "comands" else key): held for key, held in real(data).items()})
    with pytest.raises(Unjudged, match="does not say the same manifest, first at `the top level`"):
        swap("product: d\ntasks: {}\n")


@pytest.mark.parametrize("path", sorted(realmanifests.FIXTURES.glob("*.yaml")), ids=lambda path: path.stem)
def test_the_frozen_manifests_change_in_the_words_alone(path):
    """Read back word by word: the same lines but for the three keys and the key line."""
    from simplon.tasks.migrate import areas_text

    text = areas_text(realmanifests.text(path.stem)).text
    done = swap(text)
    back = [line for line in done.text.split("\n") if line != "words: 2"]
    before = text.split("\n")
    assert len(back) == len(before)
    changed = [(old, new) for old, new in zip(before, back) if old != new]
    assert changed and all(re.sub(r"\b(tasks|commands|command|task)\b", "_", old)
                           == re.sub(r"\b(tasks|commands|command|task)\b", "_", new) for old, new in changed)
    assert yaml.safe_load(done.text)["words"] == 2


@pytest.mark.parametrize("path", sorted(realmanifests.FIXTURES.glob("*.yaml")), ids=lambda path: path.stem)
def test_every_word_that_stays_old_is_refused(path):
    """One at a time, so a place the check does not reach is found: there the task, or the command it names, would vanish
    without a word."""
    from simplon.manifest import treeform, yamlkeys
    from simplon.tasks.migrate import areas_text

    text = areas_text(realmanifests.text(path.stem)).text
    places = migratewords._found(yaml.compose(text))
    treeform.check_words(yamlkeys.load(swap(text).text), None)
    for left in places:
        kept = text
        for one in sorted(places, key=lambda place: place.node.start_mark.index, reverse=True):
            if one is not left:
                start, end = one.node.start_mark.index, one.node.end_mark.index
                kept = kept[:start] + one.becomes + kept[end:]
        with pytest.raises(ValueError, match="says `words: 2` and writes"):
            treeform.check_words({"words": 2, **yaml.safe_load(kept)}, None)
    assert len(places) > 10


@pytest.mark.parametrize("path", sorted(realmanifests.FIXTURES.glob("*.yaml")), ids=lambda path: path.stem)
def test_a_frozen_manifest_is_current_after_one_run(path):
    from simplon.tasks.migrate import migrate_text

    once = migrate_text(realmanifests.text(path.stem))
    assert once.status == "migrated"
    twice = migrate_text(once.text)
    assert (twice.status, twice.text) == ("current", once.text)
