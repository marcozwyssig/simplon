"""The pass that says a manifest in the words of si#1422 (`simplon.tasks.migratewords`)."""
from __future__ import annotations

import re

import pytest
import yaml

from simplon.manifest import yamlwords
from simplon.tasks import migratewords
from simplon.tasks.migratewords import Swap, Unjudged, swap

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


#: As 0.100.0 leaves a manifest, and as this kernel reads it (si#450).
LAST = """product: demo
words: 2
ci:
  test:
    tasks:
      # test:gate runs it
      system: { command: "test:gate", with: { name: system } }
      other:
        command: test:gate   # kept
suites:   # `gates:` in a comment
  reports: out
  gates:
    - { name: system, level: system, type: functional, suite: tests/system }
"""
NOW = LAST.replace('command: "test:gate"', 'command: "test:suite"').replace("command: test:gate", "command: test:suite").replace(
    "\n  gates:", "\n  runs:")


def test_a_manifest_of_the_last_release_gets_the_two_names_of_si450():
    done = swap(LAST)
    assert done.text == NOW != LAST
    assert done.moved == ("suites: gates: -> runs:", "test:gate -> test:suite on 2 entries")
    assert done.checks == ("comments that name a command by its old name are as they were, on the new line(s) 6",)
    assert swap(NOW) == Swap(NOW)


def test_one_run_makes_of_a_manifest_in_the_old_words_what_two_would():
    before = LAST.replace("words: 2\n", "").replace("    tasks:", "    commands:").replace("command:", "task:")
    done = swap(before)
    assert yaml.safe_load(done.text) == yaml.safe_load(NOW)
    assert done.text == NOW and "task: -> command: on 2 entries" in done.moved


def test_gates_and_runs_side_by_side_are_not_judged():
    with pytest.raises(Unjudged, match=r"`suites: gates:` \(line 12\) and `suites: runs:`"):
        swap(LAST + "  runs: []\n")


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
    ("product: d\nwords: true\n", r"says `words: True`, which is no whole number"),
    ("product: d\nwords: '2'\n", r"says `words: '2'`, which is no whole number. Write `words: 2`"),
    ('product: d\n"t\\x61sks": {}\n', r"line 2 writes `tasks` with an escape"),
    ('product: d\nci: {build: {"c\\x6fmmands": {}}}\n', r"line 2 writes `commands` with an escape"),
    ('product: d\nwords: 2\nci: {build: {tasks: {a: {command: "docs\\x3asite"}}}}\n', r"line 3 writes `docs:site` with an escape"),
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
    """Read back word by word: the same lines but for the three keys, the moved coordinates and the key line."""
    from simplon.tasks.migrate import areas_text

    text = areas_text(realmanifests.text(path.stem)).text
    done = swap(text)
    back = [line for line in done.text.split("\n") if line != "words: 2"]
    before = text.split("\n")
    assert len(back) == len(before)
    changed = [(old, new) for old, new in zip(before, back) if old != new]
    for moved, to in yamlwords.COORDINATES.items():
        changed = [(re.sub(rf"(task: [\"']?){moved}\b", rf"\g<1>{to}", old), new) for old, new in changed]
    assert changed.count(("  gates:", "  runs:")) == int("suites" in yaml.safe_load(text))
    changed.remove(("  gates:", "  runs:")) if "suites" in yaml.safe_load(text) else None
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
        kept = kept.replace("\n  gates:", "\n  runs:")
        with pytest.raises(ValueError, match="says `words: 2` and writes|is called `[a-z:-]+` since si#(?:1422|450)"):
            treeform.check_words({"words": 2, **yaml.safe_load(kept)}, None)
    assert len(places) > 10


@pytest.mark.parametrize("path", sorted(realmanifests.FIXTURES.glob("*.yaml")), ids=lambda path: path.stem)
def test_a_frozen_manifest_is_current_after_one_run(path):
    from simplon.tasks.migrate import migrate_text

    once = migrate_text(realmanifests.text(path.stem))
    assert once.status == "migrated"
    twice = migrate_text(once.text)
    assert (twice.status, twice.text) == ("current", once.text)


# --- the coordinates `docs:` had (si#1422) -------------------------------------------------------------------------

DOCS = """\
product: demo
words: 2
commands:
  own: { impl: "a.b:c", help: "docs:site stays" }   # docs:site stays
ci:
  build:
    tasks:
      site: { command: 'docs:site' }
      ref:
        command: &r "docs:reference"  # why
      again: { command: *r }
      page: { command: docs:acceptance }
      own: { command: own, with: { command: docs:render } }
"""


def test_the_coordinates_change_in_a_manifest_that_has_the_new_words_already():
    # act
    done = swap(DOCS)
    # assert: the quoting, the anchor and the alias stay; a value that is no command does too
    assert done.text == (DOCS.replace("'docs:site'", "'build:site'").replace('"docs:reference"', '"build:cli-reference"')
                         .replace("docs:acceptance", "build:acceptance-page"))
    assert "docs:reference -> build:cli-reference on 1 entry" in done.moved
    assert swap(done.text) == Swap(done.text)


def test_a_manifest_in_the_old_words_is_moved_in_one_run():
    old = ("product: demo\ntasks:\n  own: { impl: \"a.b:c\", help: \"X.\" }\nci:\n  build:\n    commands:\n"
           "      docs: { task: docs:render }\n      own: { task: own }\n")
    done = swap(old)
    assert yaml.safe_load(done.text)["ci"]["build"]["tasks"] == {"docs": {"command": "build:documents"},
                                                                 "own": {"command": "own"}}
    assert swap(done.text) == Swap(done.text)


@pytest.mark.parametrize("old, new", yamlwords.COORDINATES.items())
def test_an_old_coordinate_is_refused_with_its_new_name(old, new):
    from simplon.manifest import catalogue, load

    assert new in catalogue.load().commands and old not in catalogue.load().commands
    text = f"product: demo\nwords: 2\nci:\n  build:\n    tasks:\n      x: {{ command: \"{old}\" }}\n"
    with pytest.raises(ValueError) as refused:
        load.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    said = str(refused.value)
    assert f"demo.yaml runs `{old}` in `ci: build: tasks: x:`, and that command is called `{new}` since {yamlwords.MOVED_WITH.get(old, 'si#1422')}" in said
    assert "simplon manifest migrate demo.yaml" in said


def test_the_old_name_of_the_list_in_suites_is_refused_with_the_new_one():
    from simplon.manifest import catalogue, load

    with pytest.raises(ValueError, match="(?s)^demo.yaml writes `suites: gates:`, .*`suites: runs:` since si#450.*simplon manifest migrate demo.yaml"):
        load.load(LAST.replace("test:gate", "test:suite"), catalogue=catalogue.load(), manifest_path="demo.yaml")


@pytest.mark.parametrize("area, group, name, old, to, typed", [
    ("", "support", "site", "docs:site", "`ci: build: tasks: site:`", "`build site` and no longer `support site`"),
    ("cd", "deploy", "pages", "docs:render", "`ci: build: tasks: pages:`", "`build pages` and no longer `deploy pages`"),
    ("ci", "test", "census", "docs:workflows-census", "`support: tasks: census:`",
     "`support census` and no longer `test census`"),
])
def test_a_task_the_new_name_does_not_allow_there_is_named_and_not_moved(area, group, name, old, to, typed):
    from simplon.manifest import catalogue, load

    inner = f"{group}:\n  tasks:\n    {name}: {{ command: \"{old}\" }}\n"
    body = f"{area}:\n" + "".join(f"  {line}\n" for line in inner.splitlines()) if area else inner
    done = swap("product: demo\nwords: 2\n" + body)
    # assert: the name is new, the place is the old one, and the message says where to
    assert done.text == "product: demo\nwords: 2\n" + body.replace(old, yamlwords.COORDINATES[old])
    (said,) = done.checks
    assert f"Move the task to {to}" in said and typed in said and "`depends_on:`" in said
    # and the loader says the same way out
    with pytest.raises(ValueError) as refused:
        load.load(done.text, catalogue=catalogue.load(), manifest_path="demo.yaml")
    assert f"Move the task to {to}" in str(refused.value) and typed in str(refused.value)
    # and what the place costs, and the way to stay
    assert ("`unattended: false`" in said) == ("ci: build:" in to) and "with the kernel's body" in said


def _stays(said: str, stem: str, task: str) -> str:
    entry = re.search(r"`commands: (\w+: \{.*?\})`, and", said)[1]
    return f"product: demo\nwords: 2\nartifacts:\n  web: {{ kind: site, path: build/web }}\ncommands:\n  {entry}\n{stem}{task}"


@pytest.mark.parametrize("bound", ["", ", produces: { site: web }"])
def test_a_site_that_stays_loads_with_the_kernels_body_and_its_binding(bound):
    from simplon.manifest import catalogue, load, treeform

    stem = "support:\n  tasks:\n"
    (said,) = treeform.misplaced(yaml.safe_load(f"{stem}    site: {{ command: 'build:site'{bound} }}\n")).values()
    assert "in every derived CI run" in said and "for `build:site` alone" in said
    loaded = load.load(_stays(said, stem, f"    site: {{ command: site{bound} }}\n"), catalogue=catalogue.load(), manifest_path="d.yaml")
    task = loaded.tasks["support"]["site"]
    assert task.impl == "simplon.tasks.site:build" and bool(task.produces) == bool(bound)


def test_a_page_bound_to_a_path_is_not_offered_the_way_that_does_not_work():
    from simplon.manifest import treeform

    (said,) = treeform.misplaced(yaml.safe_load(
        "support:\n  tasks:\n    page: { command: 'build:cli-reference', produces: { page: p } }\n")).values()
    assert "Move the task" in said and "the kernel's body" not in said


@pytest.mark.parametrize("words", ["", "words: 2\n"])
def test_a_comment_that_names_an_old_coordinate_is_listed(words):
    done = swap(f"product: demo\n{words}# docs:site is ours\nci:\n  build:\n    {'tasks' if words else 'commands'}:\n"
                f"      x: {{ {'command' if words else 'task'}: docs:site }}\n")
    assert any("a command by its old name" in each and each.endswith(f"line(s) {2 + 1}") for each in done.checks)


def test_the_way_out_for_the_census_in_a_derived_workflow_loads():
    from simplon.manifest import catalogue, load, treeform

    data = {"ci": {"test": {"tasks": {"census": {"command": "support:workflows-census"}}}}}
    (said,) = treeform.misplaced(data).values()
    entry = re.search(r"`(commands: census: \{.*\})`", said)[1]
    impl = re.search(r'impl: "([^"]+)"', entry)[1]
    assert entry.startswith("commands: census: {") and "unattended: true, publishes: false" in entry
    loaded = load.load(f"product: demo\nwords: 2\n{entry.replace('commands: census:', 'commands: { census:')} }}\nci:\n  test:\n"
                       "    tasks:\n      census: { command: census, level: system, type: functional, token: app, with: { owner: o, output: f }, "
                       "ci: { cadence: nightly } }\n", catalogue=catalogue.load(), manifest_path="demo.yaml")
    assert loaded.tasks["test"]["census"].impl == impl
