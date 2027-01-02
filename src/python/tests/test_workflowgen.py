"""Unit tests for simplon.tasks.workflowgen (si#40): the manifest's SECOND output.

WHAT IS ACTUALLY WORTH ASSERTING HERE, because "the generator wrote a file" is not it. si#40 names two
traps and both are measured in this module rather than described:

  * YAML 1.1 READS `on:` AS A BOOLEAN, on BOTH sides. A manifest author writing the trigger the natural
    way hands the parser a mapping keyed by `True` - that one bit the very first run of this module
    against simplon's own manifest - and a renderer that dumped a document back out would write `true:`,
    which GitHub does not read as a trigger at all. So there is a test for each direction, and the
    emitting one reads the raw TEXT: a parsed document cannot tell `on:` from `true:`, because both land
    on the same key, so a test that only parsed would pass while the file was dead.

  * A WORKFLOW NOBODY CAN RUN IS WORTH NOTHING. `render` parses its own output back and refuses anything
    GitHub would not execute. The tests below drive that from the inside (`validate` against each broken
    shape) rather than trusting it to be exercised by the good cases.

AND THE JOIN, which is the whole reason this exists rather than a YAML template: a step says
`command: test all` and it is resolved against the loaded manifest. A workflow can no longer name a
command that does not exist, which is the property agile-cockpit's five hand-typed command lines have
never had.

AAA throughout.
"""
import re
import textwrap

import pytest
import yaml

from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest.context import TaskRefused
from simplon.model import workflowschema
from simplon.tasks import workflowgen
from simplon.manifest import load as manifest_mod

import ownmanifest
from conftest import ROOT

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

#: A throwaway product whose command tree is real enough to resolve against. `stamp` under `support.git`
#: rather than one of the catalogue's own git verbs, for the reason test_tasks_tasks.py gives: the
#: catalogue PLACES commit/push there, and a second body under a placed name is refused by design.
_MANIFEST = """
words: 2
commands:
  stamp: { impl: "simplon.test_impls:nullary", help: "Stamp the tree." }
  suite: { impl: "simplon.test_impls:nullary", help: "Run every test." }

ci:
  test:
    tasks:
      all: { command: suite, level: system, type: functional }
support:
  groups:
    git:
      tasks:
        stamp: { command: "stamp" }
"""


@pytest.fixture(scope="module")
def manifest():
    """The fixture product's manifest, loaded the way the CLI loads it."""
    return manifest_mod.load(_MANIFEST, catalogue=catalogue_mod.load())


def _section(body: str) -> dict:
    """A raw manifest carrying just a `workflows:` section, parsed the way `manifest_data()` parses one.

    Through `yaml.safe_load` deliberately, and it is not a convenience: writing the declarations as
    Python dicts would hand the parser a `"on"` key it never sees in real life, and the whole first half
    of this module is about what YAML actually produces for that word.
    """
    return yaml.safe_load(textwrap.dedent(body))


def _reaps(step: dict) -> bool:
    """si#756's and si#991's steps, which every generated job starts with; `test_workflow_reap.py` and
    `test_workflow_reclaim.py` hold them, so a test about the product's own steps looks past them."""
    return step.get("name") in workflowgen.KERNEL_STEP_NAMES


def _render(manifest, body: str, key: str = "ci") -> str:
    workflows = workflowgen.parse(_section(body))
    picked = next(w for w in workflows if w.key == key)
    return workflowgen.render(picked, manifest=manifest, product="sample", source="sample.yaml",
                              artifacts={})  # si#344 C.4: none declared; a kernel command that binds a port would otherwise read the context


_MINIMAL = """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        permissions: { contents: read }
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - command: test all
    """


# --- trap 1, reading: YAML 1.1 puts a bare `on:` under the boolean key --------------------------------


def test_a_bare_on_key_in_the_manifest_is_read_as_the_trigger(manifest):
    """THE trap, on the input side, and it is not hypothetical: it broke the first run of this generator
    against simplon's own manifest.

    `yaml.safe_load("on: [push]")` returns a mapping keyed by `True`, so a parser looking for the string
    `"on"` finds nothing and reports a manifest with a perfectly good trigger as declaring none. The
    author must be able to write the trigger exactly as it is written in a workflow file.
    """
    # Arrange: prove the premise rather than assume it - this is the fact the rest of the test rests on
    raw = _section(_MINIMAL)
    assert True in raw["workflows"]["ci"], "PyYAML stopped reading `on` as a boolean; retire this test"
    assert "on" not in raw["workflows"]["ci"]

    # Act
    workflows = workflowgen.parse(raw)

    # Assert
    assert workflows[0].on == ["push"]


def test_a_quoted_on_key_is_read_as_the_trigger_too(manifest):
    """The other spelling, because an author who knows about the trap writes `"on":` to dodge it and must
    not be punished for knowing."""
    # Arrange / Act
    workflows = workflowgen.parse(_section("""
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        "on": [push]
        jobs:
          build: { runs-on: ubuntu-latest, steps: [{ command: test all }] }
    """))

    # Assert
    assert workflows[0].on == ["push"]


def test_declaring_the_trigger_under_both_spellings_is_refused():
    """Two keys carrying one meaning, with only PyYAML's ordering deciding which wins. Refused rather
    than resolved: a declaration whose meaning depends on a detail nobody should have to know is worse
    than one that does not load."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="declares the trigger twice"):
        workflowgen.parse(_section("""
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            "on": [pull_request]
            jobs:
              build: { runs-on: ubuntu-latest, steps: [{ command: test all }] }
        """))


# --- trap 1, writing: the rendered file must say `on:` and not `true:` -------------------------------


def test_the_rendered_trigger_is_spelled_on_and_not_true(manifest):
    """THE trap on the output side, asserted against the raw TEXT because nothing else can see it.

    `yaml.safe_dump({True: ...})` writes `true:`, and GitHub reads that as a job-less document with a
    key it does not know - the workflow never runs. Parsed back, `true:` and `on:` land on the SAME key,
    so a test that only inspected the document would be green over a dead file. That is precisely the
    shape si#40 warns about: not finding something in a section you never had, and reading the miss as
    an answer.
    """
    # Arrange / Act
    text = _render(manifest, _MINIMAL)

    # Assert
    assert "\non:\n" in text, f"the trigger is not spelled `on:` in the rendered text:\n{text}"
    assert "\ntrue:" not in text
    assert "\n'on':" not in text


def test_the_rendered_trigger_reads_back_under_the_boolean_key(manifest):
    """And the other half: what was written really is a trigger once GitHub's parser has it."""
    # Arrange
    text = _render(manifest, _MINIMAL)

    # Act
    doc = yaml.safe_load(text)

    # Assert
    assert workflowgen.trigger_of(doc) == ["push"]


# --- trap 2: what came out has to be a workflow, not merely a file -----------------------------------


def test_the_rendered_workflow_is_something_github_would_run(manifest):
    """The cheap half of "does this actually work", answered at generation time for nothing: it parses,
    it has a name, it has a trigger, and every job has a runner and at least one step."""
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, _MINIMAL))

    # Assert
    assert doc["name"] == "ci"
    assert doc["jobs"]["build"]["runs-on"] == "ubuntu-latest"
    assert doc["jobs"]["build"]["steps"]


@pytest.mark.parametrize("text, complaint", [
    ("[]", "not a mapping"),
    ("name: ''\non: [push]\njobs: { a: { runs-on: x, steps: [{run: y}] } }", "no `name:`"),
    ("name: ci\njobs: { a: { runs-on: x, steps: [{run: y}] } }", "no `on:` trigger"),
    ("name: ci\non:\njobs: { a: { runs-on: x, steps: [{run: y}] } }", "trigger is empty"),
    ("name: ci\non: [push]\njobs: {}", "declares no jobs"),
    ("name: ci\non: [push]\njobs: { a: { steps: [{run: y}] } }", "has no `runs-on`"),
    ("name: ci\non: [push]\njobs: { a: { runs-on: x, steps: [] } }", "has no steps"),
    ("name: ci\non: [push]\njobs: { a: [1, 2] }", "is not a mapping"),
    ("name: ci\non: [push\njobs: {}", "not valid YAML"),
])
def test_validate_refuses_a_document_that_is_not_a_runnable_workflow(text, complaint):
    """Driven from the inside, one broken shape at a time. Left to be exercised only by the good cases,
    a validator's branches are code nothing has ever run."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match=complaint):
        workflowgen.validate(text, where="under test")


def test_an_empty_trigger_is_told_apart_from_an_absent_one():
    """`on:` with nothing under it parses to None under the boolean key - present, and worth nothing.

    Two messages rather than one, and the distinction is this repository's oldest rule applied to its
    own diagnostics: "the key is missing" and "the key is there and says nothing" are different
    situations, they have different fixes, and a check that reported them identically would send
    somebody looking in the wrong place.
    """
    # Arrange
    jobs = "jobs: { a: { runs-on: x, steps: [{run: y}] } }"

    # Act / Assert
    with pytest.raises(ValueError, match="carries no `on:` trigger"):
        workflowgen.validate(f"name: ci\n{jobs}", where="under test")
    with pytest.raises(ValueError, match="`on:` trigger is empty"):
        workflowgen.validate(f"name: ci\non:\n{jobs}", where="under test")


# --- the join: a step names a command the manifest actually declares ---------------------------------


def test_a_command_step_becomes_the_launcher_line_a_developer_types(manifest):
    """THE point of the whole module. The workflow says `test all`; what is written is the command a
    human runs in a checkout, so there is one route to the verdict rather than two."""
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, _MINIMAL))

    # Assert
    assert [step["run"] for step in doc["jobs"]["build"]["steps"] if "run" in step and not _reaps(step)] == \
        ["exec ./sample.sh test all"]


def test_a_nested_group_is_addressed_by_its_path(manifest):
    """`support.git stamp` is typed `sample support git stamp`, so that is what is written. Using the
    dotted path would put a string in the file that nobody can run."""
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - command: support git stamp
    """))

    # Assert
    assert doc["jobs"]["build"]["steps"][-1]["run"] == "exec ./sample.sh support git stamp"


def test_a_command_the_manifest_does_not_declare_stops_generation(manifest):
    """The property agile-cockpit's five hand-typed command lines have never had. A renamed command
    breaks generation here, loudly, instead of leaving a workflow calling something that is gone and
    finding out on a runner."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="names no command in group 'test'"):
        _render(manifest, """
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            jobs:
              build: { runs-on: ubuntu-latest, steps: [{ command: test unit }] }
        """)


def test_the_refusal_names_what_the_group_does_hold(manifest):
    """A refusal that only says no makes somebody go and read the manifest; one that lists the members
    answers the question it raised."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="it holds: all"):
        workflowgen.resolve_command(manifest, "test unit", where="under test")


def test_a_command_naming_an_unknown_group_is_refused(manifest):
    """And the groups it could have meant are listed for the same reason."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="names group 'deploy', which this manifest does not declare"):
        workflowgen.resolve_command(manifest, "deploy all", where="under test")


def test_a_one_word_command_is_refused(manifest):
    """A command is a group and a name. One token could only be guessed at, and the guess would be
    written into a file nobody re-reads."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="must name a group and a command"):
        workflowgen.resolve_command(manifest, "all", where="under test")


# --- what the kernel contributes, and what it carries through ----------------------------------------


def test_every_job_gets_the_full_history_without_asking_for_it(manifest):
    """si#3's invariant, emitted rather than declared.

    `tests/test_version_source.py` asserts this over the whole workflows directory precisely because a
    NEW workflow gets actions/checkout's default and the default is wrong here. Making it the
    generator's makes a workflow written next year inherit the rule rather than depend on somebody
    remembering it.
    """
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, _MINIMAL))

    # Assert
    checkout = doc["jobs"]["build"]["steps"][len(workflowgen.PRE_CHECKOUT_NAMES)]
    assert checkout["uses"].startswith("actions/checkout")
    assert checkout["with"]["fetch-depth"] == 0


def test_every_job_checks_out_without_leaving_the_token_in_git_config(manifest):
    """si#622: actions/checkout persists the job's token in `.git/config` unless told not to, and there
    every step of the job, build and tests included, can read it. si#507 turned it off for the derived
    release job; every generated checkout now does, and says why where the flag stands."""
    # Arrange / Act
    text = _render(manifest, _MINIMAL)
    doc = yaml.safe_load(text)

    # Assert
    checkout = doc["jobs"]["build"]["steps"][len(workflowgen.PRE_CHECKOUT_NAMES)]
    assert checkout["uses"].startswith("actions/checkout")
    assert checkout["with"]["persist-credentials"] is False
    assert "# si#622: the job's token is not left in .git/config" in text


def test_the_reason_for_the_full_history_is_written_into_the_file(manifest):
    """The setting moved into the generator; its justification had to move with it.

    It used to sit in simplon's own ci.yml as a hand-written comment. A reader who opens the generated
    file and finds `fetch-depth: 0` with nowhere to learn why is exactly the loss si#40 says a generator
    must not cause - so the kernel's prose is emitted with the kernel's setting.
    """
    # Arrange / Act
    text = _render(manifest, _MINIMAL)

    # Assert
    assert "# The full history" in text
    assert "carries no tags" in text


def test_the_kernels_prose_carries_no_product_specific_reason(manifest):
    """It is written into EVERY product's workflows, so it may only say what is true in every product.

    The first draft named setuptools-scm and PyPI - simplon's own story - which would have put a
    justification into agile-cockpit's repository that does not apply to it: a second source for
    something that was never true there. What is left is the part that holds everywhere. A product with
    a sharper reason states it in the job's own `note:`, and simplon does.
    """
    # Arrange / Act
    text = _render(manifest, _MINIMAL)

    # Assert
    for product_specific in ("setuptools-scm", "PyPI", "si#3", "wheel"):
        assert product_specific not in workflowgen.CHECKOUT_NOTE, product_specific
    assert "actions/checkout defaults to a shallow clone" in text


def test_a_job_may_decline_the_checkout(manifest):
    """An escape hatch that is visible in the manifest, and therefore arguable. A job needing something
    else says so; it does not get it by a default nobody wrote down."""
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runs-on: ubuntu-latest
            checkout: false
            steps:
              - uses: actions/checkout@v4
                with: { fetch-depth: 1 }
    """))

    # Assert
    own = [step for step in doc["jobs"]["build"]["steps"] if not _reaps(step)]
    assert [step["uses"] for step in own] == ["actions/checkout@v4"]
    assert own[0]["with"]["fetch-depth"] == 1


def test_the_interpreter_version_stays_a_string(manifest):
    """`3.12` unquoted is the NUMBER 3.12, and setup-python would be handed 3.1 - a real Python that is
    not the one anybody meant. The dumper decides the quoting, so this holds the outcome rather than the
    mechanism."""
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        permissions: { contents: read }
        jobs:
          build:
            runs-on: ubuntu-latest
            python: "3.12"
            steps: [{ command: test all }]
    """)

    # Assert
    assert yaml.safe_load(text)["jobs"]["build"]["steps"][len(workflowgen.PRE_CHECKOUT_NAMES) + 1]["with"]["python-version"] == "3.12"
    assert "python-version: '3.12'" in text


def test_a_job_that_declares_no_python_gets_no_opinion_about_one(manifest):
    """The kernel contributes an interpreter where one was asked for and nowhere else. A default here
    would be simplon's Python imposed on every product."""
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, _MINIMAL))

    # Assert
    assert not [s for s in doc["jobs"]["build"]["steps"] if "setup-python" in str(s.get("uses", ""))]


def test_the_product_keys_the_kernel_does_not_understand_are_carried_through(manifest):
    """Permissions, environments, `needs:`, concurrency, `if:` - the release and Pages shapes are made
    of these, and they are the PRODUCT's.

    Carried rather than enumerated: a kernel that listed the job keys it allows would be the gatekeeper
    of GitHub's schema, and would be wrong the week GitHub adds one.
    """
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, """
    words: 2
    workflows:
      release:
        exception: "a test fixture"
        on: { push: { tags: ["v*"] } }
        jobs:
          publish:
            runs-on: ubuntu-latest
            environment: pypi
            permissions: { id-token: write }
            steps: [{ command: test all }]
          docs:
            needs: publish
            runs-on: ubuntu-latest
            environment: { name: github-pages, url: "${{ steps.deployment.outputs.page_url }}" }
            permissions: { pages: write, id-token: write }
            concurrency: { group: pages, cancel-in-progress: false }
            steps:
              - uses: actions/upload-pages-artifact@v3
                with: { path: build/website }
    """, key="release"))

    # Assert
    assert workflowgen.trigger_of(doc) == {"push": {"tags": ["v*"]}}
    assert doc["jobs"]["publish"]["permissions"] == {"id-token": "write"}
    assert doc["jobs"]["publish"]["environment"] == "pypi"
    assert doc["jobs"]["docs"]["needs"] == "publish"
    assert doc["jobs"]["docs"]["concurrency"] == {"group": "pages", "cancel-in-progress": False}
    assert doc["jobs"]["docs"]["environment"]["url"] == "${{ steps.deployment.outputs.page_url }}"


def test_a_verbatim_step_keeps_a_multi_line_script_intact(manifest):
    """The half of a real release workflow the kernel has no business modelling: a shell script that
    reports something. Dumped as declared, newlines and all."""
    # Arrange
    script = "set -euo pipefail\nif ! git fetch origin; then\n  echo stale\nfi\nexit 0\n"

    # Act
    doc = yaml.safe_load(_render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - name: Is this tag on main? (report only)
                run: |
                  set -euo pipefail
                  if ! git fetch origin; then
                    echo stale
                  fi
                  exit 0
    """))

    # Assert
    step = doc["jobs"]["build"]["steps"][-1]
    assert step["name"] == "Is this tag on main? (report only)"
    assert step["run"] == script


def test_the_declared_order_of_a_trigger_survives(manifest):
    """`sort_keys=False`, and it is not cosmetic: re-sorting would make the generated file disagree with
    the declaration it came from, for no reason, in a diff somebody has to read."""
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on:
          push: { branches: [main] }
          pull_request: null
        jobs:
          build: { runs-on: ubuntu-latest, steps: [{ command: test all }] }
    """)

    # Assert
    assert text.index("push:") < text.index("pull_request:")


# --- the comments, which are the whole answer to "what happens to hand-written prose" ------------------


def test_prose_is_carried_at_every_level_it_can_be_declared(manifest):
    """si#40's second hard question, answered by carrying rather than by an escape hatch.

    A generator that dropped this would make the files worse than the hand-written ones it replaced -
    simplon's own release workflow is roughly two-thirds reasoning, and agile-cockpit's nightly carries
    measured values in its comments. So `note:` is allowed on the workflow, on a job and on a step, and
    lands as a comment in that position.
    """
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        note: |
          why this workflow exists
        on: [push]
        jobs:
          build:
            note: |
              why this job exists
            runs-on: ubuntu-latest
            steps:
              - note: |
                  measured at 16m03s
                command: test all
    """)

    # Assert
    assert "# why this workflow exists" in text
    assert "  # why this job exists" in text
    assert "      # measured at 16m03s" in text
    # and it is still a workflow afterwards
    assert yaml.safe_load(text)["jobs"]["build"]["steps"][-1]["run"] == "exec ./sample.sh test all"


def test_a_paragraph_break_inside_a_note_survives_as_one(manifest):
    """A blank line becomes a bare `#`. Collapsing it would run two paragraphs of reasoning together,
    which is how carried prose quietly becomes unreadable prose."""
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        note: |
          first paragraph

          second paragraph
        on: [push]
        jobs:
          build: { runs-on: ubuntu-latest, steps: [{ command: test all }] }
    """)

    # Assert
    assert "# first paragraph\n#\n# second paragraph" in text


def test_the_step_a_note_belongs_to_is_the_one_it_sits_above(manifest):
    """Position is the whole of what a comment means. A note rendered above the wrong step would be
    worse than no note, because it would be believed."""
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - command: test all
              - note: about the second one
                command: support git stamp
    """)

    # Assert
    assert "# about the second one\n      - run: exec ./sample.sh support git stamp" in text


# --- a product's OWN workflow, which si#40 calls the actual requirement -------------------------------


def test_a_product_may_declare_a_workflow_the_kernel_knows_nothing_about(manifest):
    """ACCEPTANCE 3, and the reason this is a mechanism rather than three canned templates.

    A generator that only knew CI, release and Pages would be a dead end for the first product with a
    fourth - and agile-cockpit already has one, a nightly system run. Nothing in this module names a
    workflow kind, so a nightly is not a special case: it is a declaration like any other, with a
    schedule for a trigger and a step the kernel has never heard of beside one it resolves.
    """
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      nightly:
        exception: "a test fixture"
        note: |
          The full system gate, measured at 16m03s. No `push` trigger, deliberately: it is too long to
          sit in front of a pull request, and a gate people learn to skip is worse than no gate.
        on:
          schedule:
            - cron: "0 2 * * *"
          workflow_dispatch: null
        jobs:
          system:
            runs-on: ubuntu-latest
            timeout-minutes: 45
            python: "3.12"
            steps:
              - command: test all
              - name: Publish the report
                if: always()
                uses: actions/upload-artifact@v4
                with: { name: allure, path: build/allure-report }
    """, key="nightly")
    doc = yaml.safe_load(text)

    # Assert: the trigger is the product's, the timeout is the product's, and the command is the join
    assert set(workflowgen.trigger_of(doc)) == {"schedule", "workflow_dispatch"}
    assert workflowgen.trigger_of(doc)["schedule"] == [{"cron": "0 2 * * *"}]
    assert doc["jobs"]["system"]["timeout-minutes"] == 45
    assert "exec ./sample.sh test all" in [s.get("run") for s in doc["jobs"]["system"]["steps"]]
    assert doc["jobs"]["system"]["steps"][-1]["if"] == "always()"
    # and the measured reasoning is still in the file
    assert "16m03s" in text


def test_the_generator_carries_no_list_of_workflow_kinds():
    """The same requirement from the other side, and the one that would rot silently.

    "CI, release and Pages" appearing anywhere in this module as a set of known names would mean the
    fourth case works by accident today and breaks the first time somebody adds a branch for the three.
    """
    # Arrange
    source = (ROOT / "src" / "python" / "simplon" / "tasks" / "workflowgen.py").read_text(encoding="utf-8")

    # Act: the code, without the prose that legitimately discusses those words
    # si#490, si#862: `RELEASE_KEY = "release"` and `RELEASE_JOB = "release"` name the `workflows:` key whose
    # entry adds jobs to the derived release.yml (its retired keys are refused there) and the job the release
    # derives. Those two definitions are the only lines exempted, so every other comparison against a workflow
    # NAME goes through the constant, where a reader finds it, and a literal one would still be caught.
    code = "\n".join(line for line in source.splitlines()
                     if not line.lstrip().startswith("#")
                     and line not in ('RELEASE_KEY = "release"', 'RELEASE_JOB = "release"'))
    code = code.split('"""')[0] + '"""'.join(code.split('"""')[2:])

    # Assert
    for special in ('"ci"', "'ci'", '"release"', "'release'", '"pages"', "'pages'"):
        assert special not in code, f"{special} is a workflow kind the generator special-cases"


# --- refusals over the declaration -------------------------------------------------------------------


def test_a_product_with_no_workflows_section_declares_none():
    """si#858: an absent section declares no workflow, and that is all `parse` says about it. It is no longer
    "nothing to generate": `cipipeline.workflows` derives ci.yml for such a product, so the empty answer is
    the declared half only, and the derived half is asserted in test_cipipeline.py."""
    # Arrange / Act / Assert
    assert workflowgen.parse({}) == ()


def test_an_empty_workflows_section_is_refused():
    """`workflows:` with nothing under it is somebody halfway through a thought, not a statement that
    this product has none."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="non-empty mapping"):
        workflowgen.parse({"workflows": {}})


@pytest.mark.parametrize("path, complaint", [
    ("ci.yml", "must be under '.github/workflows/'"),
    ("build/ci.yml", "must be under '.github/workflows/'"),
    ("/etc/ci.yml", "must be relative to the product root"),
    (".github/workflows/../../ci.yml", "must be relative to the product root"),
    (".github/workflows/ci.txt", "must end in .yml or .yaml"),
])
def test_a_workflow_must_land_where_github_reads(path, complaint):
    """A workflow written anywhere else is a file nobody runs, which is the whole failure this module is
    about - so it is refused at declaration time rather than produced and wondered at."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match=complaint):
        workflowgen.parse({"workflows": {"ci": {"path": path, "on": ["push"],
                                                "jobs": {"a": {"runs-on": "x",
                                                               "steps": [{"run": "y"}]}}}}})


def test_two_workflows_may_not_write_one_file():
    """Last-one-wins would be silent twice over: the loser is never produced, and the directory scan
    still finds the file and calls it managed."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="both declare"):
        workflowgen.parse(_section("""
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            path: .github/workflows/build.yml
            on: [push]
            jobs: { a: { runs-on: x, steps: [{ run: y }] } }
          build:
            exception: "a test fixture"
            on: [push]
            jobs: { a: { runs-on: x, steps: [{ run: y }] } }
        """))


def test_a_workflow_declaring_no_trigger_gets_the_ci_default(manifest):
    """si#787: a workflow of jobs that writes no `on:` runs on a pull request, on a push to the default
    branch, and by hand - and NOT on a push to every branch. `push` unrestricted beside `pull_request` is
    what made every push to a PR branch run the whole CI twice (measured on simplon's #774: two runs for
    one head). The trigger reads back under the boolean key, so it is a trigger GitHub sees, not text."""
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        jobs:
          build: { runs-on: x, steps: [{ command: test all }] }
    """)

    # Assert
    assert yaml.safe_load(text)[True] == {"pull_request": None,
                                          "push": {"branches": ["main", "release/v*"]},  # si#1170
                                          "workflow_dispatch": None}


def test_a_declared_trigger_is_kept_over_the_ci_default():
    """The default fills an absence; it does not overwrite a statement."""
    # Arrange / Act
    workflows = workflowgen.parse(_section(_MINIMAL))

    # Assert
    assert workflows[0].on == ["push"]


def test_a_rollout_declaring_no_trigger_gets_no_ci_default():
    """The CI default is for a workflow that CHECKS. A rollout deploys, and a rollout started by every
    pull request would deploy code nobody has reviewed - so `parse` leaves its trigger empty. si#786:
    beside a derived release the derivation gives it `workflow_dispatch`, and without one it is refused
    there (`test_releasepipeline.py`), because only the derivation knows whether a release exists."""
    # Arrange
    body = _section(_ROLLOUT_SECTION)
    del body["workflows"]["rollout"][True]

    # Act
    (rollout,) = workflowgen.parse(body)

    # Assert
    assert rollout.on is None and not rollout.declared_on


def test_a_job_declaring_no_runner_is_refused():
    """The runner image is product data, and the kernel has no default worth imposing - `ubuntu-latest`
    would be simplon's choice made on somebody else's behalf, invisibly."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="declares no `runs-on:`"):
        workflowgen.parse(_section("""
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            jobs: { a: { steps: [{ run: y }] } }
        """))


@pytest.mark.parametrize("steps, complaint", [
    ("[]", "must be a non-empty list"),
    ("[{ command: test all, uses: actions/checkout@v4 }]", "already gives this step its body"),
    ("[{ command: test all, run: pytest -q }]", "already gives this step its body"),
    ("[{ note: nothing else }]", "neither `command:` nor a verbatim"),
    ("[{ name: a step with no body }]", "needs `uses:` or `run:`"),
    ("['a bare string']", "must be a mapping"),
])
def test_a_step_must_be_one_thing_or_the_other(steps, complaint):
    """`command:` IS the step. A step carrying both would have a meaning that depends on which key the
    renderer happens to read first, which is exactly the kind of thing nobody discovers by reading."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match=complaint):
        workflowgen.parse(_section(f"""
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            jobs: {{ a: {{ runs-on: x, steps: {steps} }} }}
        """))


def test_a_non_boolean_checkout_is_refused():
    """`checkout: "no"` is a truthy string, and would silently keep the checkout it was written to
    remove."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="`checkout:` is true or false"):
        workflowgen.parse(_section("""
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            jobs: { a: { runs-on: x, checkout: "no", steps: [{ run: y }] } }
        """))


# --- the declared decline ----------------------------------------------------------------------------


def test_a_workflow_may_declare_itself_hand_written():
    """si#40's other half, and an explained possibility rather than an emergency exit. Some files really
    are hand-work; the honest thing is to say so where the manifest can see it."""
    # Arrange / Act
    workflows = workflowgen.parse(_section("""
    words: 2
    workflows:
      release:
        exception: two shell scripts and a great deal of reasoning
    """))

    # Assert
    assert not workflows[0].generated
    assert workflows[0].path == ".github/workflows/release.yml"
    assert "reasoning" in workflows[0].exception


def test_a_decline_must_say_why():
    """A decline with no reason is indistinguishable from an oversight the day somebody reads it - which
    is the day it matters, because that is when they decide whether it still holds."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="must say why"):
        workflowgen.parse(_section("""
        words: 2
        workflows:
          release:
            exception: ""
        """))


def test_a_decline_may_not_also_declare_the_workflow():
    """Two readings of one entry, and no way to tell which the author meant."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="cannot also declare"):
        workflowgen.parse(_section("""
        words: 2
        workflows:
          release:
            exception: hand-written
            name: release
            on: [push]
        """))


@pytest.mark.parametrize("body, written", [
    ("on: [push]\n  jobs: { a: { runs-on: x, steps: [{ run: y }] } }", "`jobs:` and `on:`"),
    ("jobs: { a: { runs-on: x, steps: [{ run: y }] } }", "`jobs:`"),
    ("on: [push]", "`on:`"),
], ids=["jobs-and-on", "jobs", "on"])
def test_an_entry_that_writes_its_own_workflow_without_an_exception_is_refused(body, written):
    """si#864, spec 6.3: the kernel derives the workflows, and an entry that writes jobs or a trigger is a counted
    Exception or nothing. The message names both ways out, so the fix never needs this source."""
    # act / assert: a TaskRefused (si#1166), so the launcher prints it as the diagnosis alone
    with pytest.raises(TaskRefused) as refused:
        workflowgen.parse(_section(f"words: 2\nworkflows:\n ci:\n  {body}\n"))
    said = str(refused.value)
    assert f"workflow 'ci': writes {written} and is no Exception (si#864)" in said
    assert 'exception: "<why>"' in said and "so the kernel derives the file" in said


def test_an_exception_with_jobs_is_rendered_as_written_and_counted(manifest):
    """si#864: `exception:` beside jobs is not a decline - the jobs render as before, and the reason is the
    Exception the verb reports and `exceptions` counts."""
    # arrange
    workflows = workflowgen.parse(_section("""
    words: 2
    workflows:
      ci:
        exception: the lab gate is no datum yet (si#1)
        on: [push]
        jobs: { a: { runs-on: x, steps: [{ command: test all }] } }
      release:
        note: shapes the derived release
    """))

    # act
    text = workflowgen.render(workflows[0], manifest=manifest, product="sample", source="sample.yaml", artifacts={})
    counted = workflowgen.exceptions(workflows)

    # assert
    assert workflows[0].generated and "exec ./sample.sh test all" in text
    assert counted == (workflowschema.WorkflowException(path=".github/workflows/ci.yml",
                                                        reason="the lab gate is no datum yet (si#1)"),)


@pytest.mark.parametrize("value", ['"because"', "{ reason: x }", "''"], ids=["with-reason", "mapping", "empty"])
def test_the_retired_handwritten_is_refused_by_name_with_or_without_a_reason(value):
    """si#864: `handwritten:` folds into `exception:`, and the old word fails loudly - never read as an alias,
    even beside a perfectly good reason."""
    # act / assert
    # si#1166: a TaskRefused, so the launcher prints it as the diagnosis alone and not inside a traceback
    with pytest.raises(TaskRefused, match=r"`handwritten:` is retired \(si#864\).*write `exception: "):
        workflowgen.parse(_section(f"words: 2\nworkflows:\n release:\n  handwritten: {value}\n"))


@pytest.mark.parametrize("value", ['""', "'   '", "~"], ids=["empty", "blank", "null"])
def test_an_empty_exception_is_refused(value):
    """An Exception with no reason reads as accounted for and says nothing - the reason is what decays."""
    # act / assert
    with pytest.raises(ValueError, match="`exception:` must say why no datum expresses this workflow yet"):
        workflowgen.parse(_section(f"words: 2\nworkflows:\n ci:\n  exception: {value}\n  jobs: {{ a: {{ runs-on: x }} }}\n"))


@pytest.mark.parametrize("value, kind", [("true", "bool"), ("[a]", "list"), ("42", "int")],
                         ids=["boolean", "list", "number"])
def test_an_exception_that_is_no_string_is_refused_as_no_sentence(value, kind):
    """si#864 review F3: `exception: true` is no reason, and the message says what it got instead of "empty"."""
    # act / assert
    with pytest.raises(ValueError, match=f"`exception:` must be a sentence saying why .* got {kind}$"):
        workflowgen.parse(_section(f"words: 2\nworkflows:\n ci:\n  exception: {value}\n  jobs: {{ a: {{ runs-on: x }} }}\n"))


@pytest.mark.parametrize("extra, named", [
    ("jbos: { a: { runs-on: x, steps: [{ run: y }] } }", "`jbos:`"),
    ("permissions: { id-token: write }", "`permissions:`"),
    ("runner: foo", "`runner:`"),
    ("on: [push]", "`on:`"),
    ("note: ours", "`note:`"),
], ids=["misspelt-jobs", "permissions", "runner", "on", "note"])
def test_a_declining_exception_refuses_every_key_nothing_would_read(extra, named):
    """si#864 review F1: an `exception:` without `jobs:` declines the file, so a key beside it - a typo of
    `jobs:` above all - would be dropped without a word, and under `release` would switch release.yml off."""
    # act / assert
    with pytest.raises(ValueError, match=f"so it cannot also declare {re.escape(named)}, which nothing would read"):
        workflowgen.parse(_section(f"words: 2\nworkflows:\n publish:\n  exception: ours\n  {extra}\n"))


def test_a_declining_exception_may_name_its_path():
    # act
    (declined,) = workflowgen.parse(_section(
        "words: 2\nworkflows:\n release:\n  exception: ours\n  path: .github/workflows/rel.yml\n"))

    # assert
    assert not declined.generated and declined.path == ".github/workflows/rel.yml"


def test_rendering_a_hand_written_workflow_is_refused(manifest):
    """Nothing to render, said out loud. A caller that reached here would otherwise get an empty file
    written over somebody's work."""
    # Arrange
    workflows = workflowgen.parse(_section("""
    words: 2
    workflows:
      release:
        exception: hand-written on purpose
    """))

    # Act / Assert
    with pytest.raises(ValueError, match="is an Exception the kernel does not generate"):
        workflowgen.render(workflows[0], manifest=manifest, product="sample", source="sample.yaml")


# --- write and check ---------------------------------------------------------------------------------


@pytest.fixture
def tree(tmp_path):
    """A product root with an empty workflows directory."""
    (tmp_path / workflowgen.DIRECTORY).mkdir(parents=True)
    return tmp_path


def _parse_minimal():
    return workflowgen.parse(_section(_MINIMAL))


def test_write_produces_a_file_and_says_it_changed(manifest, tree):
    # Arrange
    workflows = _parse_minimal()

    # Act
    changed = workflowgen.write(workflows, tree, manifest=manifest, product="sample",
                                source="sample.yaml")

    # Assert
    assert changed == (".github/workflows/ci.yml",)
    assert (tree / ".github/workflows/ci.yml").exists()


def test_writing_twice_changes_nothing_the_second_time(manifest, tree):
    """Deterministic output, asserted as the thing that matters: a generator whose bytes moved on every
    run would make `--check` red forever and would be turned off within a week."""
    # Arrange
    workflows = _parse_minimal()
    workflowgen.write(workflows, tree, manifest=manifest, product="sample", source="sample.yaml")

    # Act
    changed = workflowgen.write(workflows, tree, manifest=manifest, product="sample",
                                source="sample.yaml")

    # Assert
    assert changed == ()


def test_check_is_green_when_the_file_agrees(manifest, tree):
    # Arrange
    workflows = _parse_minimal()
    workflowgen.write(workflows, tree, manifest=manifest, product="sample", source="sample.yaml")

    # Act
    report = workflowgen.check(workflows, tree, manifest=manifest, product="sample",
                               source="sample.yaml")

    # Assert
    assert report.ok
    assert report.agreed == (".github/workflows/ci.yml",)
    assert report.drifted == ()


def test_a_hand_edited_workflow_makes_check_red_and_shows_the_difference(manifest, tree):
    """SEEN RED, which is acceptance 5 and the reason any of this is worth building.

    A workflow that has drifted from its manifest is invisible today: it runs, it goes green, and it
    tests whatever it happens to say. Here the property is broken on purpose and the check is watched
    failing - with a diff naming the line, not merely a verdict.
    """
    # Arrange
    workflows = _parse_minimal()
    workflowgen.write(workflows, tree, manifest=manifest, product="sample", source="sample.yaml")
    target = tree / ".github/workflows/ci.yml"
    target.write_text(target.read_text(encoding="utf-8").replace("exec ./sample.sh test all", "pytest -q"),
                      encoding="utf-8")

    # Act
    report = workflowgen.check(workflows, tree, manifest=manifest, product="sample",
                               source="sample.yaml")

    # Assert
    assert not report.ok
    assert [d.path for d in report.drifted] == [".github/workflows/ci.yml"]
    assert "-      - run: pytest -q" in report.drifted[0].diff
    assert "+      - run: exec ./sample.sh test all" in report.drifted[0].diff


def test_a_workflow_that_was_never_generated_is_drift_and_not_an_error(manifest, tree):
    """A fresh checkout has to be TOLD what to run. Raising there would read as a broken gate rather
    than as the ordinary thing it is - the same call `simplon.tasks.taskgen.check` makes."""
    # Arrange
    workflows = _parse_minimal()

    # Act
    report = workflowgen.check(workflows, tree, manifest=manifest, product="sample",
                               source="sample.yaml")

    # Assert
    assert not report.ok
    assert report.drifted[0].path == ".github/workflows/ci.yml"


def test_a_file_nobody_declares_is_reported(manifest, tree):
    """THE check si#40 was raised for. agile-cockpit kept three assertions pointed at a `.gitlab-ci.yml`
    nothing had executed for months, and they passed the whole time - because from the directory, an
    unmanaged file looks exactly like a maintained one."""
    # Arrange
    workflows = _parse_minimal()
    workflowgen.write(workflows, tree, manifest=manifest, product="sample", source="sample.yaml")
    (tree / ".github/workflows/legacy.yml").write_text("name: legacy\n", encoding="utf-8")

    # Act
    report = workflowgen.check(workflows, tree, manifest=manifest, product="sample",
                               source="sample.yaml")

    # Assert
    assert report.unmanaged == (".github/workflows/legacy.yml",)
    assert not report.ok, "an unmanaged workflow must count against the check, or nothing changes"


def test_both_extensions_are_scanned(manifest, tree):
    """GitHub reads `.yaml` exactly as it reads `.yml`, so a scan that globbed one of them would leave
    the other unmanaged AND unreported - the same blind spot one file extension over that
    tests/test_version_source.py names."""
    # Arrange
    workflows = _parse_minimal()
    (tree / ".github/workflows/legacy.yaml").write_text("name: legacy\n", encoding="utf-8")

    # Act
    found = workflowgen.unmanaged(workflows, tree)

    # Assert
    assert found == (".github/workflows/legacy.yaml",)


def test_a_declared_hand_written_file_is_not_unmanaged(manifest, tree):
    """The one line that moves a file out of the reported bucket. That is what makes `exception:` an
    answer rather than a hole: it costs a sentence and it is visible in the manifest."""
    # Arrange
    (tree / ".github/workflows/release.yml").write_text("name: release\n", encoding="utf-8")
    workflows = workflowgen.parse(_section("""
    words: 2
    workflows:
      release:
        exception: two shell scripts and a great deal of reasoning
    """))

    # Act
    report = workflowgen.check(workflows, tree, manifest=manifest, product="sample",
                               source="sample.yaml")

    # Assert
    assert report.unmanaged == ()
    assert report.declined == (".github/workflows/release.yml",)
    assert report.ok


def test_a_hand_written_workflow_is_never_written_to(manifest, tree):
    """The manifest declared the file somebody's own; a generator that wrote to it anyway would have
    made the declaration a lie."""
    # Arrange
    target = tree / ".github/workflows/release.yml"
    target.write_text("name: release\n", encoding="utf-8")
    workflows = workflowgen.parse(_section("""
    words: 2
    workflows:
      release:
        exception: hand-written on purpose
    """))

    # Act
    changed = workflowgen.write(workflows, tree, manifest=manifest, product="sample",
                                source="sample.yaml")

    # Assert
    assert changed == ()
    assert target.read_text(encoding="utf-8") == "name: release\n"


def test_a_missing_workflows_directory_is_not_a_complaint(manifest, tmp_path):
    """A product may legitimately declare only hand-written workflows it has not written yet, and that
    is not this scan's complaint to make."""
    # Arrange / Act / Assert
    assert workflowgen.unmanaged(_parse_minimal(), tmp_path) == ()


# --- what the workflow LEVEL carries, which was silently dropped (review B1) --------------------------
#
# The defect and its measurement: `_workflow` read six keys and threw the rest away without a word, so a
# product's `permissions:`, `concurrency:`, `defaults:` or `env:` vanished between the manifest and the
# file - and `--check` stayed green, because neither side had them. Across the sixteen real workflows of
# the six products, eleven carry at least one: `permissions:` in ten, `concurrency:` in three,
# `defaults:` in two.
#
# The three levels now agree, and the disagreement is what exposed this: a job already carried its
# unknown keys, a step already refused what it could not place, and only the workflow level was silent.


@pytest.mark.parametrize("key, value", [
    ("permissions", {"contents": "read", "packages": "write"}),
    ("concurrency", {"group": "ci-${{ github.ref }}", "cancel-in-progress": True}),
    ("defaults", {"run": {"shell": "bash"}}),
    ("env", {"TZ": "UTC"}),
    ("run-name", "nightly by @${{ github.actor }}"),
])
def test_a_workflow_level_key_the_kernel_does_not_know_is_carried(manifest, key, value):
    """Carried, not dropped and not refused.

    Refusing is diagnosis and would cost nothing in the abstract; here it would make eleven of sixteen
    real workflows inexpressible for no gain, because the kernel has no opinion about any of these keys
    and never needs one.
    """
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, f"""
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        {key}: {workflowgen._scalar(value)}
        jobs:
          build: {{ runs-on: ubuntu-latest, steps: [{{ command: test all }}] }}
    """))

    # Assert
    assert doc[key] == value


def test_the_shell_default_that_keeps_a_pipeline_honest_survives(manifest):
    """THE case that made this a severe defect rather than a tidiness one.

    agile-cockpit's nightly declares `defaults: run: shell: bash`, and it is there so that
    `<product>.sh test system | tee run.log` does not report the exit code of `tee` instead of the suite's.
    Its own comment calls losing it "the same road to 'green though nothing ran' as a `|| true`, only
    quieter". Adopting a generator that dropped it would have restored that defect silently - and
    `--check` would have agreed, because neither side would have carried the key.
    """
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, """
    words: 2
    workflows:
      nightly:
        exception: "a test fixture"
        on: { schedule: [{ cron: "0 2 * * *" }] }
        defaults:
          run:
            shell: bash
        jobs:
          system: { runs-on: ubuntu-latest, steps: [{ command: test all }] }
    """, key="nightly"))

    # Assert
    assert doc["defaults"] == {"run": {"shell": "bash"}}


def test_the_workflow_level_keys_sit_between_the_trigger_and_the_jobs(manifest):
    """Where GitHub's own documentation puts them, and in the order the manifest declared them."""
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        permissions: { contents: read }
        concurrency: { group: ci }
        jobs:
          build: { runs-on: ubuntu-latest, steps: [{ command: test all }] }
    """)

    # Assert
    assert text.index("\non:") < text.index("\npermissions:") < text.index("\nconcurrency:") \
        < text.index("\njobs:")


def test_the_trigger_is_not_mistaken_for_a_carried_key(manifest):
    """The boolean key `True` must be recognised as the trigger and NOT swept into the carried keys - it
    would then be emitted a second time, as `true:`, beside the `on:` that already holds it."""
    # Arrange / Act
    workflows = workflowgen.parse(_section(_MINIMAL))

    # Assert
    assert workflows[0].extras == {"permissions": {"contents": "read"}}
    assert "\ntrue:" not in _render(manifest, _MINIMAL)


# --- what a COMMAND step may carry beside its command (review B3) -------------------------------------
#
# Measured: of the 41 command-invoking steps in the six products' real workflows, 34 carry `name:`, `if:`
# or `env:`. A `command:` that refused those would have forced five out of six of them back into a
# verbatim `run:` line - the hand-typed, unchecked string this module exists to abolish. Two of the five
# lines si#40 quotes as its own evidence carry `if: always()`.


@pytest.mark.parametrize("key, value", [
    ("name", "Run every test"),
    ("if", "github.ref == 'refs/heads/main'"),
    ("env", {"CI": "1"}),
    ("continue-on-error", True),
    ("timeout-minutes", 45),
    ("working-directory", "sub"),
    ("id", "suite"),
])
def test_a_command_step_carries_the_modifiers_a_real_workflow_needs(manifest, key, value):
    """The command is the step's BODY, not the whole step."""
    # Arrange / Act
    doc = yaml.safe_load(_render(manifest, f"""
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - command: test all
                {key}: {workflowgen._scalar(value)}
    """))

    # Assert
    step = doc["jobs"]["build"]["steps"][-1]
    assert step[key] == value
    assert step["run"] == "exec ./sample.sh test all", "the command is still resolved and still the body"


def test_a_named_command_step_puts_the_name_first(manifest):
    """GitHub's own ordering, and the order the author wrote. A `name:` after the `run:` reads as an
    afterthought in every diff it appears in."""
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - name: Run every test
                command: test all
    """)

    # Assert
    assert "- name: Run every test\n        run: exec ./sample.sh test all" in text


def test_a_command_step_with_no_name_shows_the_command_itself(manifest):
    """A DECISION, not an omission, and it is the one si#40's fourth quality goal ("what is happening")
    turns on.

    A step with no `name:` is displayed by the Actions UI as its `run:` line, and that line is
    `exec ./sample.sh test all` - the string a developer types in a checkout (si#666 adds the `exec`), the most useful
    thing that could stand there. Inventing a name would be the kernel putting words in the product's
    mouth for no gain, and a product that wants different words says `name:` and gets exactly those.
    """
    # Arrange / Act
    step = yaml.safe_load(_render(manifest, _MINIMAL))["jobs"]["build"]["steps"][-1]

    # Assert
    assert "name" not in step
    assert step["run"] == "exec ./sample.sh test all"


# --- si#666: the launcher is the step's process, so a cancel reaches the kernel ---------------------------


def _launcher_run(manifest, *, workflow_defaults: str = "", job_defaults: str = "", step_shell: str = "") -> str:
    """The `run:` of the one command step in a workflow whose shell is declared at the given levels."""
    text = _render(manifest, f"""
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        {workflow_defaults}
        jobs:
          build:
            runs-on: ubuntu-latest
            {job_defaults}
            steps:
              - command: test all
                {step_shell}
    """)
    return yaml.safe_load(text)["jobs"]["build"]["steps"][-1]["run"]


def test_a_command_step_execs_the_launcher(manifest):
    """si#666. actions/runner cancels a step by signalling the step shell's pid alone (ProcessInvoker.cs:
    SIGINT, 7.5 s, SIGTERM, 2.5 s, kill). With a plain `./sample.sh ...` line that pid is bash, which
    waits out its foreground child on SIGINT and dies alone on SIGTERM, so the kernel and its pytest are
    orphaned. `exec` makes the launcher - which itself execs the kernel's python - the signalled pid. The
    generated line is one command and nothing follows it in the same `run:`, so nothing is skipped."""
    # Arrange / Act
    run = _launcher_run(manifest)

    # Assert
    assert run == "exec ./sample.sh test all"


@pytest.mark.parametrize("level", ["workflow", "job", "step"])
@pytest.mark.parametrize("shell", ["bash", "sh", "bash --noprofile --norc -eo pipefail {0}"])
def test_a_declared_posix_shell_still_execs(manifest, level, shell):
    """`exec` is a POSIX shell builtin: bash and sh, in any form GitHub accepts, take it."""
    # Arrange
    declared = {"workflow": dict(workflow_defaults=f"defaults: {{ run: {{ shell: '{shell}' }} }}"),
                "job": dict(job_defaults=f"defaults: {{ run: {{ shell: '{shell}' }} }}"),
                "step": dict(step_shell=f"shell: '{shell}'")}[level]

    # Act
    run = _launcher_run(manifest, **declared)

    # Assert
    assert run == "exec ./sample.sh test all"


@pytest.mark.parametrize("level", ["workflow", "job", "step"])
@pytest.mark.parametrize("shell", ["pwsh", "powershell", "cmd", "python", "${{ matrix.shell }}"])
def test_a_shell_that_may_not_know_exec_gets_the_plain_line(manifest, level, shell):
    """Under pwsh, cmd or python `exec` is not the builtin it is in bash, and an expression cannot be read
    at generation time. There the line stays what it was, rather than a step that fails on the runner."""
    # Arrange
    declared = {"workflow": dict(workflow_defaults=f"defaults: {{ run: {{ shell: '{shell}' }} }}"),
                "job": dict(job_defaults=f"defaults: {{ run: {{ shell: '{shell}' }} }}"),
                "step": dict(step_shell=f"shell: '{shell}'")}[level]

    # Act
    run = _launcher_run(manifest, **declared)

    # Assert
    assert run == "./sample.sh test all"


def test_the_nearest_declared_shell_decides(manifest):
    """GitHub's own precedence: a step's `shell:` over the job's `defaults`, the job's over the workflow's."""
    # Arrange / Act
    bash_step_in_pwsh_job = _launcher_run(manifest, job_defaults="defaults: { run: { shell: pwsh } }",
                                          step_shell="shell: bash")
    bash_job_in_pwsh_workflow = _launcher_run(manifest, workflow_defaults="defaults: { run: { shell: pwsh } }",
                                              job_defaults="defaults: { run: { shell: bash } }")
    pwsh_step_in_bash_job = _launcher_run(manifest, job_defaults="defaults: { run: { shell: bash } }",
                                          step_shell="shell: pwsh")

    # Assert
    assert bash_step_in_pwsh_job == "exec ./sample.sh test all"
    assert bash_job_in_pwsh_workflow == "exec ./sample.sh test all"
    assert pwsh_step_in_bash_job == "./sample.sh test all"


def test_a_command_step_may_not_carry_a_second_body(manifest):
    """`uses:` or a `run:` of its own beside the command. Which one won would depend on the order the
    renderer reads keys in, and nobody discovers that by reading."""
    # Arrange / Act / Assert
    for second in ("uses: actions/checkout@v4", "run: pytest -q"):
        with pytest.raises(ValueError, match="already gives this step its body"):
            workflowgen.parse(_section(f"""
            words: 2
            workflows:
              ci:
                exception: "a test fixture"
                on: [push]
                jobs:
                  build:
                    runs-on: ubuntu-latest
                    steps:
                      - command: test all
                        {second}
            """))


def test_a_conditional_command_step_is_still_resolved_against_the_manifest(manifest):
    """The modifiers must not become a way past the join. A step carrying `if:` is checked exactly as a
    bare one is - otherwise the 83% of real steps that carry one would be the 83% nothing verifies."""
    # Arrange / Act / Assert
    with pytest.raises(ValueError, match="names no command in group 'test'"):
        _render(manifest, """
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            jobs:
              build:
                runs-on: ubuntu-latest
                steps:
                  - command: test unit
                    if: always()
        """)


# --- a multi-line script keeps its shape (review B7) --------------------------------------------------


def test_a_multi_line_script_is_written_as_a_literal_block(manifest):
    """Faithful in VALUE was not enough.

    PyYAML's default renders a shell script as one quoted scalar with `\\n` escapes. The value survives -
    but the point of committing a generated workflow is that it stays greppable and diffable, and a
    reviewer looking for `merge-base` cannot see where it sits in a single quoted line, while a one-line
    change rewrites the whole scalar in the diff.
    """
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        permissions: { contents: read }
        jobs:
          build:
            runs-on: ubuntu-latest
            steps:
              - name: Is this tag on main? (report only)
                run: |
                  set -euo pipefail
                  git merge-base --is-ancestor "$GITHUB_SHA" refs/remotes/origin/main
                  exit 0
    """)

    # Assert
    assert "run: |" in text, f"the script was not written as a literal block:\n{text}"
    assert "\n          set -euo pipefail\n" in text
    assert "\\n" not in text, "the script was escaped into a quoted scalar"
    # and the value is unchanged
    step = yaml.safe_load(text)["jobs"]["build"]["steps"][-1]
    assert step["run"].splitlines()[0] == "set -euo pipefail"
    assert step["run"].endswith("exit 0\n")


def test_a_single_line_run_stays_a_plain_scalar(manifest):
    """Only a multi-line value becomes a block. Turning every string into one would be noise, and
    `run: echo hi` reads better as itself."""
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build: { runs-on: ubuntu-latest, steps: [{ run: echo hi }] }
    """)

    # Assert
    assert "- run: echo hi" in text


# --- a name with no file behind it (review B2) --------------------------------------------------------


def test_a_hand_written_declaration_whose_file_is_gone_is_red(manifest, tree):
    """THE MIRROR IMAGE of the unmanaged file, and it fails the same way - by looking accounted for.

    Instead of a file nobody names, a name behind which nothing stands: a rename, a deletion "for now",
    a path typed with one letter wrong. Before this, `--check` reported it as a hand-written workflow and
    returned 0, which is precisely the dead `.gitlab-ci.yml` shape seen from the other side.
    """
    # Arrange: declared hand-written, and the file is not there
    workflows = workflowgen.parse(_section("""
    words: 2
    workflows:
      release:
        exception: two shell scripts and a great deal of reasoning
    """))

    # Act
    report = workflowgen.check(workflows, tree, manifest=manifest, product="sample",
                               source="sample.yaml")

    # Assert
    assert report.absent == (".github/workflows/release.yml",)
    assert report.declined == (), "a declaration with no file is not a hand-written workflow"
    assert not report.ok


def test_a_hand_written_declaration_whose_file_exists_stays_green(manifest, tree):
    """The pair, so the assertion above is about the file's absence and not about the decline itself."""
    # Arrange
    (tree / ".github/workflows/release.yml").write_text("name: release\n", encoding="utf-8")
    workflows = workflowgen.parse(_section("""
    words: 2
    workflows:
      release:
        exception: two shell scripts and a great deal of reasoning
    """))

    # Act
    report = workflowgen.check(workflows, tree, manifest=manifest, product="sample",
                               source="sample.yaml")

    # Assert
    assert report.absent == ()
    assert report.declined == (".github/workflows/release.yml",)
    assert report.ok


# --- the fourth case, taken from a real file rather than built to fit --------------------------------


def test_a_product_may_declare_the_nightly_agile_cockpit_actually_has(manifest):
    """ACCEPTANCE 3, rebuilt from the real workflow instead of from what the mechanism happened to allow.

    The first version of this test was written after the mechanism and quietly avoided everything the
    mechanism could not do: it had no `permissions:`, no `defaults:`, no `concurrency:`, and its
    `if: always()` had been moved off the command step onto a verbatim one, where it was already legal.
    That is a proof built to pass. This one carries all four, because agile-cockpit's nightly does - and
    every one of them was broken until the review found it.
    """
    # Arrange / Act
    text = _render(manifest, """
    words: 2
    workflows:
      nightly:
        exception: "a test fixture"
        note: |
          The full system gate, measured at 16m03s. No `push` trigger, deliberately: it is too long to
          sit in front of a pull request, and a gate people learn to skip is worse than no gate.
        on:
          schedule:
            - cron: "0 2 * * *"
          workflow_dispatch: null
        permissions:
          contents: read
        defaults:
          run:
            shell: bash
        concurrency:
          group: nightly
          cancel-in-progress: false
        jobs:
          system:
            runs-on: ubuntu-latest
            timeout-minutes: 45
            python: "3.12"
            steps:
              - note: |
                  `pipefail` is why `defaults.run.shell` is declared above: piping into `tee` would
                  otherwise report tee's exit code and the run would be green though nothing passed.
                name: The system gate
                command: test all
              - name: Publish the report
                if: always()
                command: test all
              - uses: actions/upload-artifact@v4
                if: always()
                with: { name: allure, path: build/allure-report }
    """, key="nightly")
    doc = yaml.safe_load(text)

    # Assert: the four things that were silently dropped or refused before the review
    assert doc["permissions"] == {"contents": "read"}
    assert doc["defaults"] == {"run": {"shell": "bash"}}
    assert doc["concurrency"] == {"group": "nightly", "cancel-in-progress": False}
    by_name = {s.get("name"): s for s in doc["jobs"]["system"]["steps"]}
    assert by_name["Publish the report"]["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"
    assert by_name["Publish the report"]["run"] == "exec ./sample.sh test all"

    # and the rest of the shape it really has
    assert set(workflowgen.trigger_of(doc)) == {"schedule", "workflow_dispatch"}
    assert doc["jobs"]["system"]["timeout-minutes"] == 45
    assert by_name["The system gate"]["run"] == "exec ./sample.sh test all"
    assert "16m03s" in text and "pipefail" in text


def test_the_three_levels_agree_about_a_key_they_do_not_know():
    """The rule the review's finding came from: a workflow and a job CARRY what the kernel cannot read,
    a step REFUSES what it cannot place. Two behaviours, deliberately, and neither of them is silence.

    A step is different on purpose - it has exactly one body, so an unplaceable key there is a step that
    would do nothing. A workflow and a job are containers, and GitHub keeps adding keys to both.
    """
    # Arrange
    carried = """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        some-future-key: value
        jobs:
          build:
            runs-on: ubuntu-latest
            another-future-key: value
            steps: [{ command: test all }]
    """

    # Act
    workflows = workflowgen.parse(_section(carried))

    # Assert: both containers kept it
    assert workflows[0].extras == {"some-future-key": "value"}
    assert workflows[0].jobs[0].extras == {"another-future-key": "value"}
    # and the step refuses, loudly, rather than dropping it
    with pytest.raises(ValueError, match="needs `uses:` or `run:`"):
        workflowgen.parse(_section("""
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            jobs:
              build: { runs-on: ubuntu-latest, steps: [{ some-future-key: value }] }
        """))


# --- si#266: `runs-on` carries a type, and `str()` threw it away --------------------------------------

_LABEL_LIST = """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runs-on: [self-hosted, windows, vmware]
            steps:
              - command: test all
    """


def test_a_list_of_labels_is_rendered_as_a_list_and_not_as_one_label_with_that_text(manifest):
    """si#266, SEEN RED. `str(runs_on)` turned `[self-hosted, windows, vmware]` into the single label
    `"['self-hosted', 'windows', 'vmware']"` - valid YAML, valid GitHub syntax, and it selects a runner
    whose one label is that literal text. The job then queues for ever with no error anywhere: the
    workflow generates, commits, reviews and runs, and nothing says a word.

    A list is the DOCUMENTED way to select a self-hosted runner, because one label is rarely enough once
    an account has more than one machine. This is read back through YAML rather than by string match, so
    a rendering that merely looks right cannot pass.
    """
    # arrange + act
    rendered = _render(manifest, _LABEL_LIST)

    # assert: the list survived as a list, with the labels intact
    parsed = yaml.safe_load(rendered)
    assert parsed["jobs"]["build"]["runs-on"] == ["self-hosted", "windows", "vmware"]
    assert "['self-hosted'" not in rendered, "the list was coerced to its Python repr"


def test_a_single_label_is_still_a_plain_string(manifest):
    """The assurance the repair must not spend: every manifest in this family writes one label, and one
    label has to stay a scalar rather than become a list of one."""
    # arrange + act
    rendered = _render(manifest, _MINIMAL)

    # assert
    assert yaml.safe_load(rendered)["jobs"]["build"]["runs-on"] == "ubuntu-latest"


def test_githubs_group_and_labels_mapping_survives_too(manifest):
    """GitHub documents three shapes for `runs-on:` and refusing one of them would be an expression rule
    bought for nothing - the renderer already handles it, because `_scalar` delegates to `yaml.safe_dump`
    rather than guessing."""
    # arrange + act
    rendered = _render(manifest, _LABEL_LIST.replace(
        "runs-on: [self-hosted, windows, vmware]",
        "runs-on: { group: my-runners, labels: [self-hosted, x64] }"))

    # assert
    assert yaml.safe_load(rendered)["jobs"]["build"]["runs-on"] == {
        "group": "my-runners", "labels": ["self-hosted", "x64"]}


@pytest.mark.parametrize("value, complaint", [
    ("[self-hosted, 7]", "is a list of runner LABELS"),
    ("3.12", "is a label, a list of labels, or GitHub's"),
    ("true", "is a label, a list of labels, or GitHub's"),
])
def test_a_value_github_has_no_reading_for_is_refused_instead_of_coerced(value, complaint):
    """Diagnosis, not an expression rule: none of these is a runner label in any reading GitHub has, and
    the old behaviour was to coerce it and emit a label no runner can carry."""
    # arrange
    section = _section(_LABEL_LIST.replace("[self-hosted, windows, vmware]", value))

    # act
    with pytest.raises(ValueError) as refused:
        workflowgen.parse(section)

    # assert
    assert complaint in str(refused.value), str(refused.value)


def test_an_absent_runs_on_is_still_refused_by_its_own_name():
    """The refusal that was already there, moved into `_runs_on` with the rest and still saying the same
    thing - the runner image is the product's choice and the kernel has no default worth imposing."""
    # arrange
    section = _section(_LABEL_LIST.replace("            runs-on: [self-hosted, windows, vmware]\n", ""))

    # act
    with pytest.raises(ValueError) as refused:
        workflowgen.parse(section)

    # assert
    assert "declares no `runs-on:`" in str(refused.value)


# --- si#267: a pipeline derived from the command tree -------------------------------------------------
#
# The ticket's complaint is that the generator SERIALISES: a product writes every step, so every product
# writes a different pipeline and five of seven wrote theirs by hand. What is asserted below is the
# opposite property - that a job which says only where its steps come from gets a working file - plus
# the three states of the bit that makes it possible, because the middle one is the whole point.

#: A product whose `test` group carries all three cases at once: a leaf a machine may run, a leaf that
#: needs a person (the catalogue's own `test:walk`, so the flag is read through the real coordinate and
#: not through a fixture's idea of it), and an aggregate over them.
_DERIVE_MANIFEST = """
words: 2
commands:
  suite:   { impl: "simplon.test_impls:nullary", help: "Run every test.", unattended: true }
  wheel:   { impl: "simplon.test_impls:nullary", help: "Build the wheel.", unattended: true }
  ask:     { impl: "simplon.test_impls:nullary", help: "Ask somebody." }

ci:
  build:
    tasks:
      wheel: { command: wheel }
  test:
    tasks:
      suite: { command: suite, level: system, type: functional }
      walk:  { command: "test:walk" }
      all:   { depends_on: [suite], help: "Every gate." }
"""

_DERIVED = """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          gate:
            runs-on: ubuntu-latest
            steps:
              - derive: [build, test]
    """


@pytest.fixture(scope="module")
def derive_manifest():
    return manifest_mod.load(_DERIVE_MANIFEST, catalogue=catalogue_mod.load())


def test_a_derived_job_runs_every_leaf_a_machine_may_run_in_the_manifests_own_order(no_placed_report, derive_manifest):
    derived = workflowgen.derive(derive_manifest, ["build", "test"], where="w")

    assert [step.command for step in derived.steps] == ["build wheel", "test suite"]


def test_a_derived_job_leaves_out_the_leaf_that_needs_a_person(derive_manifest):
    derived = workflowgen.derive(derive_manifest, ["test"], where="w")

    assert "test walk" not in [step.command for step in derived.steps]


def test_the_generated_file_says_why_the_attended_leaf_is_missing(derive_manifest):
    # A reader standing in the workflow wondering where `test walk` went will not go looking in the
    # kernel's source. si#40's own rule, one level on: a generator that drops something silently has
    # deleted the reason somebody would need.
    text = _render(derive_manifest, _DERIVED)

    assert "test walk" in text
    assert "unattended: false" in text
    assert "needs a person" in text


def test_an_aggregate_is_not_derived_into_a_step(derive_manifest):
    # `test all` plans `test suite`, and a GitHub job stops at its first red step - so emitting the
    # aggregate would collapse its members' verdicts into one and lose the order they were written in.
    derived = workflowgen.derive(derive_manifest, ["test"], where="w")

    assert "test all" not in [step.command for step in derived.steps]


def test_a_derived_step_is_rendered_through_the_products_launcher(derive_manifest):
    text = _render(derive_manifest, _DERIVED)

    assert "run: exec ./sample.sh build wheel" in text
    assert "run: exec ./sample.sh test suite" in text


def test_a_derived_workflow_is_something_github_would_run(no_placed_report, derive_manifest):
    doc = yaml.safe_load(_render(derive_manifest, _DERIVED))

    assert [step["run"] for step in doc["jobs"]["gate"]["steps"] if "run" in step and not _reaps(step)] == [
        "exec ./sample.sh build wheel", "exec ./sample.sh test suite"]


def test_a_leaf_that_says_nothing_about_running_unwatched_is_refused_by_name():
    # THE THIRD STATE, and the reason this ticket needed a bit rather than a heuristic. Neither reading
    # of an unset flag is safe: false drops a gate and the pipeline is green for the wrong reason, true
    # puts a command that wants a person on a runner.
    quiet = manifest_mod.load(
        _DERIVE_MANIFEST.replace('      all:   { depends_on: [suite], help: "Every gate." }',
                                 '      ask:   { command: ask, level: system, type: functional, help: "Ask." }'),
        catalogue=catalogue_mod.load())

    with pytest.raises(ValueError) as exc:
        workflowgen.derive(quiet, ["test"], where="w")

    assert "test ask" in str(exc.value)
    assert "unattended" in str(exc.value)


def test_a_derived_step_cannot_also_be_a_step_of_its_own():
    """Two bodies in one step, which is the refusal `command:` beside `uses:` already carries. Note what
    is NOT refused: a derived step and a hand-written one in the same `steps:` list. That composition is
    the reason the derivation is a step at all - a job-level `derive:` would have had to forbid it, and
    forbidding it costs a product the whole file."""
    with pytest.raises(ValueError) as exc:
        workflowgen.parse(_section("""
            words: 2
            workflows:
              ci:
                exception: "a test fixture"
                on: [push]
                jobs:
                  gate:
                    runs-on: ubuntu-latest
                    steps:
                      - derive: [test]
                        command: test suite
            """))

    assert "derive" in str(exc.value)
    assert "command" in str(exc.value)


def test_a_derived_block_sits_beside_a_products_own_steps_in_the_order_it_wrote_them(no_placed_report, derive_manifest):
    """THE SHAPE si#267 ends with, and the reason the derivation is a step. Five of seven products in
    this family hand-write their CI because the generator could not express what is genuinely theirs -
    a Check Run reporter, a submodule checkout. Here the derived pipeline and that thing stand side by
    side, and where the seam falls is the product's decision, not the kernel's."""
    text = _render(derive_manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          gate:
            runs-on: ubuntu-latest
            steps:
              - uses: some/setup@v1
              - derive: [test]
              - run: echo done
    """)
    doc = yaml.safe_load(text)

    assert [sorted(step)[0] for step in doc["jobs"]["gate"]["steps"] if not _reaps(step)] == [
        "uses", "uses", "run", "run"]
    assert doc["jobs"]["gate"]["steps"][-1] == {"run": "echo done"}


def test_deriving_from_a_group_the_manifest_does_not_declare_names_the_ones_it_has(derive_manifest):
    with pytest.raises(ValueError) as exc:
        workflowgen.derive(derive_manifest, ["deploy"], where="w")

    assert "deploy" in str(exc.value)
    assert "test" in str(exc.value)


def test_one_group_may_be_named_as_a_string(derive_manifest):
    text = _render(derive_manifest, _DERIVED.replace("derive: [build, test]", "derive: test"))

    assert "run: exec ./sample.sh test suite" in text
    assert "build wheel" not in text


@pytest.mark.parametrize("value", ["derive: 7", "derive: []", "derive: [3]"])
def test_a_derive_that_does_not_name_groups_is_refused(value):
    with pytest.raises(ValueError) as exc:
        workflowgen.parse(_section(f"""
            words: 2
            workflows:
              ci:
                exception: "a test fixture"
                on: [push]
                jobs:
                  gate:
                    runs-on: ubuntu-latest
                    steps:
                      - {value}
            """))

    assert "derive" in str(exc.value)


def test_a_group_whose_every_leaf_needs_a_person_is_refused_rather_than_rendered_empty():
    # The recurring defect, at this seam: a job with no steps is a green tick over nothing, and green
    # over nothing is indistinguishable from green over everything in the Actions UI.
    only_attended = manifest_mod.load("""
words: 2
commands:
  suite: { impl: "simplon.test_impls:nullary", help: "x", unattended: true }
ci:
  test:
    tasks:
      walk: { command: "test:walk" }
""", catalogue=catalogue_mod.load())

    with pytest.raises(ValueError) as exc:
        workflowgen.derive(only_attended, ["test"], where="w")

    assert "no step at all" in str(exc.value)


# --- a rollout: the environment says WHAT, the flow says in which ORDER --------------------------------
#
# The owner's shape (2026-09-19): two questions, two places. `deploys:` in the matrix is what an
# environment receives; `flow:` on a workflow is the order environments are reached and which stage a
# person releases. Neither knows the other until the generator puts them together, which is what keeps
# the version out of the flow and the order out of the matrix.

_ROLLOUT_PRODUCT = """
words: 2
commands:
  gate: { impl: "simplon.test_impls:nullary", help: "Gate.", unattended: true }
ci:
  test:
    tasks:
      gate: { command: gate, level: system, type: functional }
cd:
  deploy:
    tasks:
      up: { command: "deploy:up" }
"""

_ROLLOUT_SECTION = """
    words: 2
    carriers:
      hausportainer: { portainer: { url_from: PORTAINER } }
    cd:
      default: test
      environments:
        test: { backend: portainer, carrier: hausportainer, stack: app-test,
                repository: { url: github.com/me/app }, deploys: latest }
        prod: { backend: portainer, carrier: hausportainer, stack: app-prod,
                repository: { url: github.com/me/app }, deploys: "1.4.0" }
    workflows:
      rollout:
        exception: "a test fixture"
        on: { release: { types: [published] } }
        runner: { kind: github-ubuntu }
        flow:
          - to: test
          - to: prod
            approval: true
    """


@pytest.fixture(scope="module")
def rollout_manifest():
    return manifest_mod.load(_ROLLOUT_PRODUCT, catalogue=catalogue_mod.load())


def _rolled(manifest, body: str = _ROLLOUT_SECTION) -> str:
    data = _section(body)
    picked = next(w for w in workflowgen.parse(data) if w.key == "rollout")
    return workflowgen.render(picked, manifest=manifest, product="app", source="app.yaml",
                              environments=data)


def test_a_stage_becomes_a_job_that_deploys_what_its_environment_declares(rollout_manifest):
    """THE TWO HALVES MEETING. `flow:` named `test` and `prod`; the matrix said `latest` and `1.4.0`.
    Neither declaration carries the other's answer."""
    doc = yaml.safe_load(_rolled(rollout_manifest))

    runs = {name: [s["run"] for s in job["steps"] if s.get("run", "").startswith("exec ")]
            for name, job in doc["jobs"].items()}

    # si#1495: `latest` on a release's tag is that release, so it goes through `env:`
    assert runs == {"deploy-test": ['exec ./app.sh deploy up --version "$ROLLOUT_VERSION"'],
                    "deploy-prod": ["exec ./app.sh deploy up --version 1.4.0"]}


def test_the_stages_are_chained_rather_than_merely_ordered_in_the_file(rollout_manifest):
    """GitHub runs jobs in PARALLEL unless told otherwise. A rollout whose order lived only in the
    emitted order would reach production and staging at the same time and look correct in the file."""
    doc = yaml.safe_load(_rolled(rollout_manifest))

    assert doc["jobs"]["deploy-prod"]["needs"] == "deploy-test"
    assert "needs" not in doc["jobs"]["deploy-test"]


def test_a_stage_that_needs_a_person_carries_githubs_own_environment(rollout_manifest):
    """`approval: true` gates nothing here - it names GitHub's environment, which is where an account
    configures required reviewers, wait timers and the secrets that stage may see. Who may approve is an
    account setting and has no business in a manifest, which is also the only place it can be changed
    without a commit."""
    doc = yaml.safe_load(_rolled(rollout_manifest))

    assert doc["jobs"]["deploy-prod"]["environment"] == "prod"
    assert "environment" not in doc["jobs"]["deploy-test"]


def test_each_job_names_the_environment_it_deploys_to(rollout_manifest):
    doc = yaml.safe_load(_rolled(rollout_manifest))

    envs = {name: [s["env"] for s in job["steps"] if "env" in s][-1] for name, job in doc["jobs"].items()}

    assert envs["deploy-test"]["DELIVERY_ENVIRONMENT"] == "test"
    assert envs["deploy-prod"]["DELIVERY_ENVIRONMENT"] == "prod"


def test_the_version_is_a_literal_and_never_an_interpolated_input(rollout_manifest):
    """A version declared in the matrix is written out, and one typed for a stage by hand travels through `env:`
    (si#1469, `test_rollout_stages.py`), since the job holds deployment credentials. Nothing the kernel emits may contain a GitHub
    expression in a `run:` line."""
    text = _rolled(rollout_manifest)

    for line in text.splitlines():
        if line.strip().startswith("run:"):
            assert "${{" not in line, f"the kernel emitted an expression into a run line: {line}"


def test_a_rollout_is_something_github_would_run(rollout_manifest):
    doc = yaml.safe_load(_rolled(rollout_manifest))

    assert sorted(doc["jobs"]) == ["deploy-prod", "deploy-test"]
    for job in doc["jobs"].values():
        assert job["runs-on"] == "ubuntu-latest"
        assert job["steps"]


def test_a_stage_naming_no_declared_environment_is_refused(rollout_manifest):
    with pytest.raises(ValueError) as exc:
        _rolled(rollout_manifest, _ROLLOUT_SECTION.replace("- to: prod", "- to: staging"))

    assert "staging" in str(exc.value)
    assert "test" in str(exc.value)


def test_an_environment_that_does_not_say_what_it_receives_is_never_deployed_on_its_own(rollout_manifest):
    """The two halves again, from the missing side: the flow said prod is a stage, the matrix said nothing about
    what prod gets, and the kernel will not pick a version on a product's behalf: a person does (si#1469)."""
    doc = yaml.safe_load(_rolled(rollout_manifest, _ROLLOUT_SECTION.replace('deploys: "1.4.0"', 'description: prod')))

    assert doc["jobs"]["deploy-prod"]["if"] == "${{ inputs.environment == 'prod' }}"


def test_a_products_own_job_stands_beside_the_rollout(rollout_manifest):
    """NOT REFUSED, and si#267 is why. A product wanting the rollout plus a notification job of its own
    is saying something the kernel can honour; forbidding it sends them back to writing the whole file.
    The generated names are stable, so the product's job hangs `needs:` on one."""
    doc = yaml.safe_load(_rolled(rollout_manifest, _ROLLOUT_SECTION + """
        jobs:
          announce:
            runs-on: ubuntu-latest
            needs: deploy-prod
            steps:
              - run: echo done
    """))

    assert sorted(doc["jobs"]) == ["announce", "deploy-prod", "deploy-test"]
    assert doc["jobs"]["announce"]["needs"] == "deploy-prod"


@pytest.mark.parametrize("bad, fragment", [
    ("flow: 7", "ORDERED list"),
    ("flow: []", "ORDERED list"),
    ("flow: [{ approval: true }]", "declares no `to:`"),
    ("flow: [{ to: test }, { to: test }]", "a second time"),
    ("flow: [{ to: test, approval: yes-please }]", "true or false"),
    ("flow: [{ to: test, version: latest }]", "which a stage does not take"),
])
def test_a_flow_that_does_not_describe_a_rollout_is_refused(bad, fragment):
    """The last one is the pair that matters: `version:` on a stage reads as entirely plausible and is
    the one key a stage may not take, because the environment already answers it."""
    with pytest.raises(ValueError) as exc:
        workflowgen.parse(_section(_ROLLOUT_SECTION.replace(
            "flow:\n          - to: test\n          - to: prod\n            approval: true", bad)))

    assert fragment in str(exc.value)


def test_a_parameter_the_command_does_not_declare_is_refused(rollout_manifest):
    """si#40's join, one level in: a workflow may only run a command the manifest declares, and now it
    may only hand that command a parameter the command declares."""
    with pytest.raises(ValueError) as exc:
        workflowgen.render(
            workflowgen.Workflow(key="w", path=".github/workflows/w.yml", on=["push"],
                                 jobs=(workflowgen.Job(
                                     name="j", runs_on="ubuntu-latest",
                                     steps=(workflowgen.Step(command="deploy up",
                                                             params={"relase": "1.4.0"}),)),)),
            manifest=rollout_manifest, product="app", source="app.yaml")

    assert "relase" in str(exc.value)
    assert "version" in str(exc.value)


# --- si#327: the disk steps a machine with a PERSISTENT disk needs, and no other ------------------------
# A GitHub-hosted runner is destroyed after every job, so nothing it leaves behind can hurt the next one.
# A self-hosted runner is the same machine tomorrow, and this account's own CI died of exactly that: 64 GB
# of images and build cache in a 64 GB refquota, reported to the pipeline as
# `E: You don't have enough free space in /var/cache/apt/archives/` inside a docker build.
#
# So the steps are a consequence of the KIND of machine, which is what `simplon.manifest.runners` carries once for
# everybody - the same seam `setup_python` and the docker bootstrap already sit on. A product declaring a
# self-hosted kind gets them without asking; a product that writes `runs-on:` itself gets nothing, because
# that spelling says "the machine is mine" and the kernel has no table entry to reason from.

#: A product that wrote the two in-job coordinates itself, as every product had to before the kernel placed them
#: (si#1437; `test_runner_placement.py` holds the product that writes neither).
_WITH_DISK_COMMANDS = """
words: 2
commands:
  suite: { impl: "simplon.test_impls:nullary", help: "Run every test." }

ci:
  test:
    tasks:
      all: { command: suite, level: system, type: functional }
support:
  groups:
    runner:
      tasks:
        disk-preflight: { command: "runner:disk-preflight" }
        disk-cleanup: { command: "runner:disk-cleanup" }
"""

_SELF_HOSTED = """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runner: { kind: self-hosted-debian, labels: ghr-8 }
            steps:
              - command: test all
"""


@pytest.fixture(scope="module")
def disk_manifest():
    """A product that placed the two disk coordinates."""
    return manifest_mod.load(_WITH_DISK_COMMANDS, catalogue=catalogue_mod.load())


def test_a_self_hosted_job_is_given_a_disk_preflight_before_its_own_first_step(disk_manifest):
    # arrange / act
    doc = yaml.safe_load(_render(disk_manifest, _SELF_HOSTED))
    runs = [s.get("run") for s in doc["jobs"]["build"]["steps"] if "run" in s and not _reaps(s)]

    # assert: FIRST of the runs, so a machine that cannot finish the job says so in one second rather
    # than eight minutes into a docker build
    assert runs[0] == "exec ./sample.sh support runner disk-preflight"
    assert runs[1] == "exec ./sample.sh test all"


def test_the_cleanup_step_runs_whatever_the_job_decided_and_cannot_turn_it_red(disk_manifest):
    # arrange / act
    steps = yaml.safe_load(_render(disk_manifest, _SELF_HOSTED))["jobs"]["build"]["steps"]

    # assert: last, `always()`, and explicitly not fatal - giving the disk back is not a verdict about
    # the product's code, so it must not be able to fail a run that passed
    last = steps[-1]
    assert last["run"] == "exec ./sample.sh support runner disk-cleanup"
    assert last["if"] == "${{ always() && steps.prepare_checkout.outcome == 'success' }}"
    assert last["continue-on-error"] is True


def test_a_github_hosted_job_gets_no_disk_steps(disk_manifest):
    # arrange: the machine is destroyed after the job, so nothing it leaves can hurt anybody
    doc = yaml.safe_load(_render(disk_manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runner: github-ubuntu
            steps:
              - command: test all
    """))

    # act
    runs = [s.get("run") for s in doc["jobs"]["build"]["steps"] if "run" in s and not _reaps(s)]

    # assert: exactly the product's own step and nothing added
    assert runs == ["exec ./sample.sh test all"]


def _job_note(out: str, job: str) -> str:
    """The comment block the renderer writes right above `job:`, as one line of prose."""
    lines = out.splitlines()
    at = lines.index(f"  {job}:")
    note = []
    while lines[at - 1].startswith("  #"):
        at -= 1
        note.insert(0, lines[at].removeprefix("  #").strip())
    return " ".join(note)


@pytest.mark.parametrize("pin", ["", '"3.14"'], ids=["unpinned", "pinned"])
def test_a_github_hosted_jobs_note_names_setup_python_only_where_a_step_runs_it(disk_manifest, pin):
    # arrange: si#997 - the kind's note announced `actions/setup-python` above jobs that have no such step
    python = f"\n            python: {pin}" if pin else ""
    out = _render(disk_manifest, f"""
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runner: github-ubuntu{python}
            steps:
              - command: test all
    """)

    # act
    note = _job_note(out, "build")
    steps = [s for s in yaml.safe_load(out)["jobs"]["build"]["steps"] if "setup-python" in str(s.get("uses", ""))]

    # assert: the note reads against the steps
    assert ("setup-python" in note) == bool(steps), note
    assert ("puts Python 3.14 here" in note) if pin else ("runner's own python3" in note), note


def test_a_job_that_names_its_own_machine_gets_no_disk_steps(disk_manifest):
    # arrange: `runs-on:` is the spelling that says "the machine is mine". There is no kind, so there is
    # no table entry, so the kernel has nothing to reason from - and this is the documented way out for a
    # self-hosted product that does not want the kernel's opinion.
    doc = yaml.safe_load(_render(disk_manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runs-on: [self-hosted, Linux]
            steps:
              - command: test all
    """))

    # act
    runs = [s.get("run") for s in doc["jobs"]["build"]["steps"] if "run" in s and not _reaps(s)]

    # assert
    assert runs == ["exec ./sample.sh test all"]


def test_a_product_that_put_its_own_body_under_the_kernels_name_is_told_so_in_the_generated_file():
    # arrange: the kernel places both commands (si#1437), and this product replaced one on purpose. The kernel will
    # not write a step calling a command that does something else, and it will not silently drop the protection either.
    # It says so, in the file, where the reader is standing.
    manifest = manifest_mod.load(_WITH_DISK_COMMANDS.replace(
        'disk-cleanup: { command: "runner:disk-cleanup" }', "disk-cleanup: { command: suite, override: true }"),
        catalogue=catalogue_mod.load())
    text = _render(manifest, _SELF_HOSTED)
    doc = yaml.safe_load(text)

    # act
    runs = [s.get("run") for s in doc["jobs"]["build"]["steps"] if "run" in s and not _reaps(s)]

    # assert: only the missing one is named
    assert runs == ["exec ./sample.sh test all"]
    assert "runner:disk-cleanup" in text
    assert "runner:disk-preflight" not in text


def test_the_note_about_the_disk_steps_says_which_machine_it_is_about(disk_manifest):
    # arrange / act: a reader who finds two steps nobody wrote in the manifest must not have to find the
    # kernel to learn why they are there
    text = _render(disk_manifest, _SELF_HOSTED)

    # assert
    assert "self-hosted" in text
    assert "disk" in text.lower()


# --- si#623: the docker probe, the first step of a self-hosted job -------------------------------------------


@pytest.fixture(scope="module")
def docker_manifest():
    """A product that placed the disk coordinates and the docker probe."""
    return manifest_mod.load(_WITH_DISK_COMMANDS + '        docker-preflight: { command: "runner:docker-preflight" }\n',
                             catalogue=catalogue_mod.load())


def test_a_self_hosted_job_probes_docker_before_anything_else(docker_manifest):
    # arrange / act
    doc = yaml.safe_load(_render(docker_manifest, _SELF_HOSTED))
    runs = [s.get("run") for s in doc["jobs"]["build"]["steps"] if "run" in s and not _reaps(s)]

    # assert: FIRST, ahead of the disk preflight - on ghr-8 that one was green while docker was refused
    assert runs[:3] == ["exec ./sample.sh support runner docker-preflight", "exec ./sample.sh support runner disk-preflight",
                        "exec ./sample.sh test all"]


def test_a_github_hosted_job_gets_no_docker_probe(docker_manifest):
    # arrange: a machine this account does not operate and that no runner update of ours can break
    doc = yaml.safe_load(_render(docker_manifest, """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runner: github-ubuntu
            steps:
              - command: test all
    """))

    # act
    runs = [s.get("run") for s in doc["jobs"]["build"]["steps"] if "run" in s and not _reaps(s)]

    # assert
    assert runs == ["exec ./sample.sh test all"]


def test_a_product_that_put_its_own_body_under_the_probes_name_keeps_its_disk_steps_and_is_told():
    # arrange / act: the kernel places the probe too (si#1437), and this product replaced it on purpose
    manifest = manifest_mod.load(_WITH_DISK_COMMANDS + "        docker-probe: { command: suite, override: true }\n",
                                 catalogue=catalogue_mod.load())
    text = _render(manifest, _SELF_HOSTED)
    runs = [s.get("run") for s in yaml.safe_load(text)["jobs"]["build"]["steps"] if "run" in s and not _reaps(s)]

    # assert
    assert runs[0] == "exec ./sample.sh support runner disk-preflight"
    assert 'command: "runner:docker-preflight"' in text


# --- a manifest step's params: (si#368) ------------------------------------------------------------------


@pytest.fixture(scope="module")
def kernel_manifest():
    """simplon's own manifest: its `build image` declares a `platform` parameter to pass."""
    return ownmanifest.loaded()


_PARAMS = """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          build:
            runner: github-ubuntu
            steps:
              - command: build image
                params: {{ {param}: linux/amd64 }}
"""


def test_a_manifest_steps_params_become_the_commands_flags_and_not_a_github_step_key(kernel_manifest):
    """si#368: `params:` fell through as a step key GitHub does not have, so the command ran without it."""
    # act
    text = _render(kernel_manifest, _PARAMS.format(param="platform"))

    # assert
    assert "run: exec ./sample.sh build image --platform linux/amd64" in text
    assert "params:" not in text


def test_a_manifest_step_naming_a_parameter_the_command_lacks_is_refused(kernel_manifest):
    # act / assert
    with pytest.raises(ValueError, match="platfrom"):
        _render(kernel_manifest, _PARAMS.format(param="platfrom"))


# --- si#471: a parameter renders the way the CLI reads it ----------------------------------------------
# The generator decided positional versus option from the manifest's `params:` alone, while the CLI
# decides from the body's signature through `signatures.shape`. `release:tag`'s `tag` is required in the
# body and declares no `argument: true`, so the CLI read a positional and the generator wrote `--tag`: a
# usage error on a runner, three minutes into a job, with the manifest looking correct.


_RELEASE_TAG = """
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          cut:
            runner: github-ubuntu
            steps:
              - command: release notes
                params: { tag: v9.9.9 }
              - command: release tag
                params: { tag: v9.9.9 }
"""


_FLAG = """
words: 2
commands:
  aim:
    impl: "simplon.test_impls:aim_with_a_flag"
    help: "Aim."
ci:
  test:
    tasks:
      aim: { command: aim, level: system, type: functional }
"""


@pytest.mark.parametrize("value, rendered", [("true", "test aim --dry-run"), ("false", "test aim"),
                                             ("True", "test aim --dry-run")])
def test_a_bool_parameter_renders_as_the_flag_the_cli_reads(value, rendered):
    """si#789: a body's `dry_run: bool` is a FLAG on the command line, so `--dry-run true` would be a usage error
    on the runner. `true` writes the flag, `false` leaves it out. Checked by feeding the line to the command the
    CLI itself binds."""
    import shlex

    import typer
    from typer.main import get_command

    from simplon import cli

    # arrange
    loaded = manifest_mod.load(_FLAG, catalogue=catalogue_mod.load())
    spec = loaded.tasks["test"]["aim"]
    app = typer.Typer(add_completion=False)
    app.command("leaf")(cli._bound(manifest_mod.resolve_impl(spec), spec, where="argv"))

    # act
    line = workflowgen._parameters(loaded, "test", "aim", {"dry_run": value}, where="argv")
    ctx = get_command(app).make_context("leaf", shlex.split(line))

    # assert
    assert f"test aim{line}" == rendered
    assert ctx.params["dry_run"] is (value.lower() == "true")


def test_a_bool_parameter_given_anything_but_true_or_false_is_refused():
    # arrange
    loaded = manifest_mod.load(_FLAG, catalogue=catalogue_mod.load())

    # act / assert
    with pytest.raises(ValueError, match="reads `dry_run` as a flag: give it true or false, not 'yes'"):
        workflowgen._parameters(loaded, "test", "aim", {"dry_run": "yes"}, where="argv")


def test_false_for_a_flag_that_defaults_to_true_is_refused_rather_than_dropped():
    """Review of si#789: `test:image`'s body (`image.smoke`) takes `user: bool = True`, and the CLI offers `--user`
    and no `--no-user` (measured on the Typer app `cli._bound` builds). Omitting the flag would run the step with
    `user=True`, green - the opposite of what the step said. Refused, naming the step, the parameter and its
    default; `true` still renders the flag."""
    import types

    from simplon.model.work import ParamPresentation, Task

    # arrange: the real catalogue coordinate, so the real body's signature decides
    entry = catalogue_mod.load().commands["test:image"]
    spec = Task(impl=entry["impl"], command="test:image",
                       params={k: ParamPresentation(**(v or {})) for k, v in entry["params"].items()})
    placed = types.SimpleNamespace(tasks={"test": {"image": spec}})

    # act / assert
    with pytest.raises(ValueError) as refused:
        workflowgen._parameters(placed, "test", "image", {"user": "false"}, where="workflow 'ci', job 'j', step 3")
    assert str(refused.value) == (
        "workflow 'ci', job 'j', step 3: `test image` reads `user` as a flag that defaults to true and has no "
        "`--no-user`, so `false` cannot be said on its command line - leaving the flag out would run it with "
        "`user` true. Drop the parameter, or bind it with `with:` where the body reads it")
    assert workflowgen._parameters(placed, "test", "image", {"user": "true"}, where="x") == " --user"


@pytest.mark.parametrize("impl, value, rendered", [
    ("aim_with_a_flag_on_by_default", "false", "test aim --no-dry-run"),
    ("aim_with_a_flag_on_by_default", "true", "test aim --dry-run"),
    ("aim_with_a_required_flag", "false", "test aim -- false"),
    ("aim_with_a_required_flag", "true", "test aim -- true"),
])
def test_a_bool_parameter_says_false_the_way_the_cli_reads_it(impl, value, rendered):
    """si#681: `false` is refused only where the command line cannot say it. A bool flag `params:` does not
    describe keeps the `--no-<name>` Typer derives for it, so `false` against a true default renders that; a bool
    the body takes WITHOUT a default is a positional, not a flag, so `false` is its value. Both used to be refused
    with a message claiming the opposite. Checked by feeding the line to the command the CLI itself binds."""
    import shlex

    import typer
    from typer.main import get_command

    from simplon import cli

    # arrange
    loaded = manifest_mod.load(_FLAG.replace("aim_with_a_flag", impl), catalogue=catalogue_mod.load())
    spec = loaded.tasks["test"]["aim"]
    app = typer.Typer(add_completion=False)
    app.command("leaf")(cli._bound(manifest_mod.resolve_impl(spec), spec, where="argv"))

    # act
    line = workflowgen._parameters(loaded, "test", "aim", {"dry_run": value}, where="argv")
    ctx = get_command(app).make_context("leaf", shlex.split(line))

    # assert
    assert f"test aim{line}" == rendered
    assert ctx.params["dry_run"] is (value == "true")


def test_simplons_own_release_tag_step_renders_the_tag_as_the_positional_the_cli_reads(kernel_manifest):
    # act
    text = _render(kernel_manifest, _RELEASE_TAG)

    # assert
    assert "run: exec ./sample.sh release tag -- v9.9.9" in text
    # and the neighbour that keeps the option form, because its body gives `tag` a default
    assert "run: exec ./sample.sh release notes --tag v9.9.9" in text


_POSITIONAL_AND_OPTION = """
words: 2
commands:
  aim:
    impl: "simplon.test_impls:target_and_mode"
    help: "Aim."
    params: { target: { help: "what to aim at" }, mode: { help: "how" } }
ci:
  test:
    tasks:
      aim: { command: aim, level: system, type: functional }
"""


def test_a_required_parameter_is_a_positional_and_a_defaulted_one_an_option():
    # arrange
    loaded = manifest_mod.load(_POSITIONAL_AND_OPTION, catalogue=catalogue_mod.load())

    # act
    text = _render(loaded, """
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            on: [push]
            jobs:
              j:
                runs-on: ubuntu-latest
                steps:
                  - command: test aim
                    params: { mode: slow, target: moon }
        """)

    # assert
    assert "run: exec ./sample.sh test aim --mode slow -- moon" in text


def _cli_reads_positionally(spec) -> dict[str, bool]:
    """Each parameter of the leaf `spec` -> whether the LIVE CLI reads it as a positional, read off the
    Click command the kernel's own binding (`cli._bound`, what `assemble` registers) builds rather than
    recomputed - so it is the CLI's answer, not a second copy of the decision under test."""
    import click
    import typer
    from typer.main import get_command

    from simplon import cli

    app = typer.Typer(add_completion=False)
    app.command("leaf")(cli._bound(manifest_mod.resolve_impl(spec), spec, where="sweep"))
    return {p.name: isinstance(p, click.Argument) for p in get_command(app).params if p.name}


def _catalogue_leaves():
    """Every catalogue coordinate that declares `params:`, as the leaf a product placing it would get."""
    from simplon.model.work import ParamPresentation, Task

    for coordinate, entry in sorted(catalogue_mod.load().commands.items()):
        if entry.get("params"):
            yield coordinate, Task(
                impl=entry["impl"], command=coordinate,
                params={k: ParamPresentation(**(v or {})) for k, v in entry["params"].items()})


def test_the_sweep_reaches_release_tag():
    """Guards the sweep below against passing over nothing: the coordinate si#471 was found on is in it."""
    assert "release:tag" in dict(_catalogue_leaves())


@pytest.mark.parametrize("coordinate, spec", [pytest.param(c, s, id=c) for c, s in _catalogue_leaves()])
def test_every_catalogue_parameter_renders_the_way_the_cli_reads_it(coordinate, spec):
    """The sweep si#471 asks for: every parameter of every catalogue coordinate a step may hand a value
    to renders, through the generator, as the form the bound CLI command reads it in."""
    import types

    from simplon.manifest import signatures, testlevels
    from simplon.model import work

    placed = types.SimpleNamespace(tasks={"g": {"leaf": spec}})
    reads = _cli_reads_positionally(spec)
    # si#789: a bool is a flag, handed `true` rather than a value
    flags = {p.name for p in signatures.bindable(work.body_of(spec, where="sweep"))
             if signatures.is_flag(p)}
    # si#450: the options of the form a `test:suite` task does not have are on no command line
    assert set(spec.params) - set(reads) == set(testlevels.left_out(spec))
    for key in reads:
        value = "true" if key in flags else "x"
        rendered = workflowgen._parameters(placed, "g", "leaf", {key: value}, where="sweep")
        assert (rendered == f" -- {value}") is reads[key], \
            f"{coordinate} `{key}`: the generator wrote {rendered!r}, the CLI reads " \
            f"{'a positional' if reads[key] else 'an option'}"


def test_the_synthetic_body_renders_the_way_the_cli_reads_it():
    loaded = manifest_mod.load(_POSITIONAL_AND_OPTION, catalogue=catalogue_mod.load())
    spec = loaded.tasks["test"]["aim"]
    reads = _cli_reads_positionally(spec)

    assert reads == {"target": True, "mode": False}
    for key in spec.params:
        rendered = workflowgen._parameters(loaded, "test", "aim", {key: "x"}, where="sweep")
        assert (rendered == " -- x") is reads[key]


@pytest.mark.parametrize("value", ["-x", "--help", "--mode=fast"])
def test_a_positional_value_that_looks_like_an_option_still_reaches_the_positional(value):
    """A positional rendered bare after the options is read by Click as an OPTION when its value starts
    with `-`: `test aim -x` is a usage error, `test aim --help` prints help and exits 0 - a green step that
    did nothing. `cli.leaf_arguments` (si#433) ends the options with `--` for this reason, and so does the
    generator. Checked by feeding the rendered line to the command the CLI itself binds."""
    import shlex

    import typer
    from typer.main import get_command

    from simplon import cli

    # arrange
    loaded = manifest_mod.load(_POSITIONAL_AND_OPTION, catalogue=catalogue_mod.load())
    spec = loaded.tasks["test"]["aim"]
    app = typer.Typer(add_completion=False)
    app.command("leaf")(cli._bound(manifest_mod.resolve_impl(spec), spec, where="argv"))

    # act
    rendered = workflowgen._parameters(loaded, "test", "aim", {"mode": "slow", "target": value}, where="argv")
    ctx = get_command(app).make_context("leaf", shlex.split(rendered))

    # assert
    assert rendered == f" --mode slow -- {shlex.quote(value)}"
    assert ctx.params == {"target": value, "mode": "slow"}


# --- si#488: a dispatch input reaches a command through the environment, never interpolated ----------------
# `params: { tag: { env: RELEASE_VERSION } }` renders as `"$RELEASE_VERSION"`: GitHub expands nothing into
# the script, the shell expands the variable, and the value stays one argument whatever it holds. A plain
# `$RELEASE_VERSION` value is shlex-quoted into `'$RELEASE_VERSION'` and does NOT expand (measured on si#463).

def _env_steps(step: str, job_env: str = "", workflow_env: str = "") -> str:
    return f"""
    words: 2
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
{workflow_env}        jobs:
          build:
            runner: github-ubuntu
{job_env}            steps:
{step}"""


_JOB_ENV = "            env: { RELEASE_VERSION: '${{ inputs.version }}' }\n"
# `release tag` consumes the notes, so its producer runs first in the same job (rule 5, si#344 C.4)
_NOTES = "              - command: release notes\n                params: { tag: v0.0.1 }\n"


def test_an_env_value_renders_as_a_double_quoted_variable_after_the_positional_separator(kernel_manifest):
    # act
    text = _render(kernel_manifest, _env_steps(
        _NOTES + "              - command: release tag\n                params: { tag: { env: RELEASE_VERSION } }\n",
        job_env=_JOB_ENV))

    # assert
    assert 'run: exec ./sample.sh release tag -- "$RELEASE_VERSION"' in text
    run_lines = [line for line in text.splitlines() if "run:" in line]
    assert not any("${{" in line for line in run_lines), run_lines


def test_an_env_value_as_an_option_reads_the_steps_own_env(kernel_manifest):
    text = _render(kernel_manifest, _env_steps(
        "              - command: build image\n                env: { PLATFORM: linux/arm64 }\n"
        "                params: { platform: { env: PLATFORM } }\n"))
    assert 'run: exec ./sample.sh build image --platform "$PLATFORM"' in text


def test_an_env_value_may_be_set_at_the_workflow_level_or_by_github(kernel_manifest):
    workflow_env = "        env: { PLATFORM: linux/amd64 }\n"
    text = _render(kernel_manifest, _env_steps(
        "              - command: build image\n                params: { platform: { env: PLATFORM } }\n",
        workflow_env=workflow_env))
    assert '--platform "$PLATFORM"' in text
    text = _render(kernel_manifest, _env_steps(
        _NOTES + "              - command: release tag\n                params: { tag: { env: GITHUB_REF_NAME } }\n"))
    assert '-- "$GITHUB_REF_NAME"' in text


def test_the_rendered_value_stays_one_argument_in_a_real_shell(kernel_manifest):
    # arrange: the line exactly as rendered, with the launcher replaced by printf so the shell's own
    # word-splitting is what is measured
    import subprocess
    text = _render(kernel_manifest, _env_steps(
        _NOTES + "              - command: release tag\n                params: { tag: { env: RELEASE_VERSION } }\n",
        job_env=_JOB_ENV))
    line = next(l for l in text.splitlines() if "run: exec ./sample.sh release tag" in l)
    tail = line.split("run: exec ./sample.sh release tag", 1)[1]

    # act
    out = subprocess.run(["bash", "-c", "printf '<%s>\\n'" + tail], capture_output=True, text=True,
                         env={"RELEASE_VERSION": "v1.2.3; rm -rf / $(touch pwned)"}, check=True).stdout

    # assert: `--` and the whole value, unsplit and unexecuted
    assert out.splitlines() == ["<-->", "<v1.2.3; rm -rf / $(touch pwned)>"]


@pytest.mark.parametrize("name", ["HOME", "PATH", "SET_BY_THE_RUNNER", "WRITTEN_TO_GITHUB_ENV"])
def test_an_env_value_no_env_of_the_workflow_sets_is_guarded_not_refused(kernel_manifest, name):
    """si#1024: the generator cannot prove a variable unset - HOME and PATH are set on every runner, a
    self-hosted runner brings its own environment, and an earlier step may write `$GITHUB_ENV` - so it refuses
    none of them. The value is guarded instead: the shell, which can prove absence, stops the step."""
    # act
    tail = _tag_line(kernel_manifest, name)

    # assert
    assert tail == f' -- "${{{name}?{workflowgen.UNSET_NOTE}}}"'


def _tag_line(kernel_manifest, name: str) -> str:
    """The `release tag` step's argument tail as the runner reads it, for a `{ env: name }` no `env:` sets. Read
    through YAML: the emitter folds a long `run:` line, which changes nothing the runner sees."""
    doc = yaml.safe_load(_render(kernel_manifest, _env_steps(
        _NOTES + f"              - command: release tag\n                params: {{ tag: {{ env: {name} }} }}\n")))
    run = next(step["run"] for step in doc["jobs"]["build"]["steps"]
               if str(step.get("run", "")).startswith("exec ./sample.sh release tag"))
    return run.split("exec ./sample.sh release tag", 1)[1]


def test_an_unset_env_value_stops_the_step_in_a_real_shell_and_says_why(kernel_manifest):
    # arrange
    import subprocess
    tail = _tag_line(kernel_manifest, "NOWHERE_SET")

    # act: the line under GitHub's own `bash -e`, with the launcher replaced by printf
    ran = subprocess.run(["bash", "-e", "-c", "printf '<%s>\\n'" + tail], capture_output=True, text=True, env={})

    # assert: red, naming the variable, and the command never ran
    assert ran.returncode != 0
    assert "NOWHERE_SET: " + workflowgen.UNSET_NOTE in ran.stderr
    assert ran.stdout == ""


@pytest.mark.parametrize("shell", ["pwsh", "cmd", "python {0}", "zsh {0}"])
def test_an_env_value_no_env_sets_is_refused_on_a_step_whose_shell_cannot_carry_the_guard(kernel_manifest, shell):
    """si#1024 review: the guard is POSIX `${NAME?...}`; in pwsh it is braced-variable syntax and would pass an
    empty value green. So an unseen name on such a step is refused, naming the shell and the way out. zsh stays
    refused: it would likely read `${NAME?...}` as POSIX shells do, but that was not measured (no zsh here)."""
    with pytest.raises(ValueError, match=re.escape(f"`params: tag` reads $NOWHERE_SET, which no `env:` of this step, "
                                                   f"its job or the workflow sets, and the step runs in `shell: {shell}`")):
        _render(kernel_manifest, _env_steps(
            _NOTES + f"              - command: release tag\n                shell: {shell}\n"
                     "                params: { tag: { env: NOWHERE_SET } }\n"))


@pytest.mark.parametrize("shell", ["pwsh", "bash", "sh", "/bin/bash -e {0}", "/usr/bin/sh"])
def test_an_env_value_an_env_sets_renders_in_any_shell_and_an_unseen_one_in_bash_or_sh(kernel_manifest, shell):
    """PINS TODAY'S OUTPUT, not its correctness, for a seen name: under pwsh `"$NAME"` reads a pwsh variable, not
    `$env:NAME` (pre-existing, a follow-up of si#1024). An unseen name is guarded under bash and sh, by the
    basename of the shell's program, so `/bin/bash -e {0}` counts as bash."""
    # act: a seen name under any shell
    text = _render(kernel_manifest, _env_steps(
        _NOTES + f"              - command: release tag\n                shell: {shell}\n"
                 "                params: { tag: { env: RELEASE_VERSION } }\n", job_env=_JOB_ENV))

    # assert
    assert '-- "$RELEASE_VERSION"' in text
    if shell != "pwsh":
        guarded = _render(kernel_manifest, _env_steps(
            _NOTES + f"              - command: release tag\n                shell: {shell}\n"
                     "                params: { tag: { env: NOWHERE_SET } }\n"))
        assert f'"${{NOWHERE_SET?{workflowgen.UNSET_NOTE}}}"' in guarded.replace("\n          ", " ")


@pytest.mark.parametrize("value", ["v1.2.3; rm -rf / $(touch pwned)", ""])
def test_a_guarded_env_value_the_runner_sets_reaches_the_command_as_one_argument(kernel_manifest, value):
    """Set is all the guard asks: a value the runner set, even an empty one, passes through as it did."""
    # arrange
    import subprocess
    tail = _tag_line(kernel_manifest, "SET_BY_THE_RUNNER")

    # act
    out = subprocess.run(["bash", "-e", "-c", "printf '<%s>\\n'" + tail], capture_output=True, text=True,
                         env={"SET_BY_THE_RUNNER": value}, check=True).stdout

    # assert
    assert out.splitlines() == ["<-->", f"<{value}>"]


@pytest.mark.parametrize("value, words", [
    ("{ env: 'RELEASE-VERSION' }", "is not an environment variable name"),
    ("{ env: '' }", "is not an environment variable name"),
    ("[v1, v2]", "must be a scalar or `{ env: NAME }`"),
    ("{ env: RELEASE_VERSION, default: v1 }", "must be a scalar or `{ env: NAME }`"),
    ("{ value: v1 }", "must be a scalar or `{ env: NAME }`"),
])
def test_a_value_that_is_not_a_scalar_or_a_variable_name_is_refused(kernel_manifest, value, words):
    with pytest.raises(ValueError, match=re.escape(words)):
        _render(kernel_manifest, _env_steps(
            _NOTES + f"              - command: release tag\n                params: {{ tag: {value} }}\n",
            job_env=_JOB_ENV))


# --- si#490, si#862: the dispatch release, derived from the ReleaseTask ----------------------------------

def _release_derived(extra: str = "") -> "workflowgen.Workflow":
    """si#862: the release workflow as `cipipeline.workflows` hands it to the renderer, derived through the model,
    with `extra` written into the `workflows: release:` entry."""
    return _release_workflow(workflows=_RELEASE_WORKFLOWS + textwrap.indent(textwrap.dedent(extra), "    "))


def test_release_derives_the_dispatch_trigger():
    """D2 (si#463): a release is started by dispatch only, with the version typed and a dry run by default."""
    assert _release_derived().on == {"workflow_dispatch": {"inputs": {
        "version": {"description": "The version to release, exactly as its tag will be: vX.Y.Z",
                    "required": True, "type": "string"},
        "dry_run": {"description": "Rehearse: build and check everything, publish nothing",
                    "required": True, "type": "boolean", "default": True},
        # si#1170
        "commit": {"description": "The commit to release (its sha); empty: the newest commit with a green ci.yml "
                                  "run on the default branch for vX.Y.0, on release/vX.Y for a patch",
                   "required": False, "type": "string"}}}}


def test_release_derives_permissions_and_concurrency():
    """si#719: the workflow default the kernel derives is `contents: read`; the write scopes are the job's."""
    parsed = _release_derived()
    assert list(parsed.extras)[:2] == ["permissions", "concurrency"]
    assert parsed.extras["permissions"] == {"contents": "read"}
    assert parsed.extras["concurrency"] == {"group": "${{ github.workflow }}-${{ inputs.version }}",
                                            "cancel-in-progress": False}
    assert parsed.release == "release all"


def test_a_product_permission_beside_release_is_the_workflow_default():
    """si#719: the product's `permissions:` is the default of every job without its own block, as written."""
    parsed = _release_derived("permissions: { id-token: write }\n")
    assert parsed.extras["permissions"] == {"id-token": "write"}


@pytest.mark.parametrize("scope", ["contents", "packages"])
def test_a_workflow_default_below_what_the_release_needs_is_no_longer_refused(scope):
    """si#719: the refusal guarded the workflow-level grant; the release job now carries its own."""
    parsed = _release_derived(f"permissions: {{ {scope}: read }}\n")
    assert parsed.extras["permissions"] == {scope: "read"}


def _with_workflow_permissions(permissions: str) -> str:
    return _RELEASE_WORKFLOWS.replace("  release:\n", f"  release:\n    permissions: {permissions}\n", 1)


def test_write_scopes_sit_on_the_release_job_only():
    """si#719: a generated release workflow grants write only to the derived job; a product job without
    its own block gets the workflow default, which is read."""
    doc = yaml.safe_load(_release_text())
    assert doc["permissions"] == {"contents": "read"}
    assert doc["jobs"]["release"]["permissions"] == {"contents": "write", "packages": "write", "actions": "read"}
    assert "permissions" not in doc["jobs"]["announce"]


def test_a_lower_workflow_default_leaves_the_release_job_its_write_scopes():
    doc = yaml.safe_load(_release_text(workflows=_with_workflow_permissions("{ contents: read }")))
    assert doc["permissions"] == {"contents": "read"}
    assert doc["jobs"]["release"]["permissions"] == {"contents": "write", "packages": "write", "actions": "read"}


def test_a_scope_the_product_adds_reaches_the_release_job_too():
    """si#490 Task 2's case, kept: a scope a product declares on the release entry (simplon's PyPI publish
    once needed `id-token: write` there) still reaches the release job, whose own block replaces the
    workflow's."""
    doc = yaml.safe_load(_release_text(workflows=_with_workflow_permissions("{ id-token: write }")))
    assert doc["jobs"]["release"]["permissions"] == {"id-token": "write", "contents": "write",
                                                     "packages": "write", "actions": "read"}


def test_the_derived_release_job_has_the_default_time_limit_not_githubs():
    """si#720: with no `ci: { timeout_minutes: }` the derived job carries the kernel's default, not GitHub's 360."""
    job = yaml.safe_load(_release_text())["jobs"]["release"]
    assert job["timeout-minutes"] == workflowgen.RELEASE_TIMEOUT_MINUTES
    assert 0 < workflowgen.RELEASE_TIMEOUT_MINUTES < 360


def test_timeout_minutes_on_the_release_aggregate_renders_onto_the_derived_job():
    """si#720, si#862: the key is the product's, on the ReleaseTask; it reaches the derived job and not the
    workflow."""
    doc = yaml.safe_load(_release_text(_release_ci("{ timeout_minutes: 45 }")))
    assert doc["jobs"]["release"]["timeout-minutes"] == 45
    assert "timeout_minutes" not in doc and "timeout-minutes" not in doc


def test_a_product_job_may_stand_beside_the_release():
    parsed = _release_derived()
    assert [job.name for job in parsed.jobs] == ["release", "announce"]


def test_a_workflow_without_release_is_not_given_the_release_trigger():
    """si#787 gave a jobs-only workflow without `on:` a trigger; it is not the release's dispatch with a
    version, which only the ReleaseTask derives."""
    # Arrange / Act
    parsed = workflowgen.parse(_section("""
        words: 2
        workflows:
          ci:
            exception: "a test fixture"
            jobs: { a: { runs-on: x, steps: [{ run: y }] } }
        """))[0]

    # Assert
    assert parsed.on != _release_derived().on


# --- si#490 Task 3: the derived release job ---------------------------------------------------------------

_RELEASE_PRODUCT = """
product: app
words: 2
artifacts:
  app: { kind: image, registry: ghcr.io/o, repository: app, dockerfile: Dockerfile, context: . }
  app-checked: { kind: test-result, path: build/test/app.json }
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-gh: { kind: github-release }
  app-release: { kind: release }
ci:
  build:
    tasks:
      build-image: { command: "build:image", produces: { image: app }, with: { tag: "" } }
  test:
    tasks:
      test-image: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked },
                    with: { tag: "" } }
  release:
    tasks:
      check: { command: "release:check" }
      unpublished: { command: "release:github-unpublished" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      draft: { command: "release:github-draft", consumes: { release-notes: app-notes } }
      publish: { command: "release:image", consumes: { image: app, evidence: [app-checked] } }
      tag: { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
      gh-publish: { command: "release:github-publish", produces: { github-release: app-gh } }
      all:
        depends_on: [check, unpublished, notes, draft, build-image, test-image, publish, tag, gh-publish]
        passes: [tag]
        produces: { release: app-release }
        stop_on_failure: true
        help: "The release."
"""

#: si#862: the release entry adds a job beside the derived one; it names no aggregate and no machine.
_RELEASE_WORKFLOWS = """
words: 2
workflows:
  release:
    exception: "a test fixture"
    jobs:
      announce:
        runs-on: ubuntu-latest
        needs: release
        steps: [{ run: echo released }]
"""


def _release_ci(ci: str, product: str = _RELEASE_PRODUCT) -> str:
    """The fixture product with `ci:` on its release aggregate (si#862: machine, emulation, time limit)."""
    return product.replace("        stop_on_failure: true\n", f"        stop_on_failure: true\n        ci: {ci}\n", 1)


def _release_workflow(product: str = _RELEASE_PRODUCT, workflows: str = _RELEASE_WORKFLOWS) -> "workflowgen.Workflow":
    """si#862: the release workflow derived through the model, as `cipipeline.workflows` derives it."""
    from simplon.tasks import releasepipeline
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = {**yaml.safe_load(product), **_section(workflows)}
    entry = next((w for w in workflowgen.parse(data) if w.key == workflowgen.RELEASE_KEY), None)
    return releasepipeline.to_workflow(releasepipeline.derive(loaded, data, entry), loaded, data, entry, product="app")


def _release_text(product: str = _RELEASE_PRODUCT, workflows: str = _RELEASE_WORKFLOWS) -> str:
    from simplon.manifest import artifactsection
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = {**yaml.safe_load(product), **_section(workflows)}
    return workflowgen.render(_release_workflow(product, workflows), manifest=loaded, product="app",
                              source="app.yaml", artifacts=artifactsection.declared(data))


def _release_steps(text: str) -> list[dict]:
    return [step for step in yaml.safe_load(text)["jobs"]["release"]["steps"] if not _reaps(step)]


def _runs(text: str) -> list[str]:
    found: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "run":
                    found.append(str(value))
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
    walk(yaml.safe_load(text))
    return found


def test_release_workflow_matches_its_golden():
    golden = ROOT / "src" / "python" / "tests" / "fixtures" / "workflows" / "release.golden.yml"
    assert _release_text() == golden.read_text(encoding="utf-8")


def test_release_workflow_parses_as_yaml():
    doc = yaml.safe_load(_release_text())
    # YAML 1.1 reads the bare word `on` as a boolean: the trigger is under True, which is what GitHub reads.
    assert "workflow_dispatch" in doc[True], "the trigger must land under the key YAML 1.1 gives `on:`"
    assert list(doc["jobs"]) == ["release", "announce"]
    assert doc["jobs"]["release"]["env"]["RELEASE_VERSION"] == "${{ inputs.version }}"


def test_no_dispatch_input_inside_a_run_script():
    assert not [run for run in _runs(_release_text()) if "${{ inputs." in run]


def test_release_workflow_passes_actionlint(tmp_path):
    import shutil
    import subprocess
    if shutil.which("actionlint") is None:
        pytest.skip("actionlint is not on PATH")
    target = tmp_path / ".github" / "workflows" / "release.yml"
    target.parent.mkdir(parents=True)
    target.write_text(_release_text(), encoding="utf-8")
    done = subprocess.run(["actionlint", str(target)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def _leaf_steps(text: str) -> dict[str, dict]:
    """The command steps by the command they run (`exec ./app.sh release tag ...` -> `release tag`)."""
    return {" ".join(step["run"].split()[2:4]): step for step in _release_steps(text)
            if str(step.get("run", "")).startswith("exec ./app.sh ")}


def test_a_dry_run_skips_exactly_the_publishing_leaves():
    steps = _leaf_steps(_release_text())
    skipped = {name for name, step in steps.items() if step.get("if") == "${{ !inputs.dry_run }}"}
    assert skipped == {"release draft", "release publish", "release tag", "release gh-publish"}
    assert _release_steps(_release_text())[-1]["if"] == "${{ inputs.dry_run }}"


def test_only_token_leaves_see_the_token():
    steps = _leaf_steps(_release_text())
    tokened = {name for name, step in steps.items() if "GITHUB_TOKEN" in (step.get("env") or {})}
    # si#507: `check` and `tag` talk to origin with git, and the release checkout persists no credential.
    # si#1235: `build:image` logs in to ghcr.io for the build alone when its Dockerfile names it.
    assert tokened == {"release check", "release unpublished", "release draft", "release tag", "release publish",
                       "release gh-publish", "build build-image"}
    assert "GITHUB_TOKEN" not in yaml.safe_load(_release_text())["jobs"]["release"]["env"]


def test_the_version_goes_to_the_leaves_that_take_it_unpinned():
    steps = _leaf_steps(_release_text())
    assert steps["release tag"]["run"].endswith('"$RELEASE_VERSION"')
    assert '--tag "$RELEASE_VERSION"' in steps["release notes"]["run"]
    assert "RELEASE_VERSION" not in steps["build build-image"]["run"]  # pinned with `with:`


#: si#509: the fixture product with a `test:report` leaf and the `suites:` section it reads, its reports
#: directory moved off the layout's default so the upload path is seen to come from the manifest.
_REPORTING_PRODUCT = (_RELEASE_PRODUCT
                      .replace("                    with: { tag: \"\" } }\n",
                               "                    with: { tag: \"\" } }\n"
                               "      report: { command: \"test:report\" }\n")
                      .replace("publish, tag, gh-publish]", "publish, tag, gh-publish, report]")
                      + "suites:\n  reports: build/reports\n  runs:\n    - { name: unit, command: test test-image,"
                        " results: clear }\n")


def test_every_derived_release_job_ends_with_the_kernels_archive(tmp_path, monkeypatch):
    """si#509 option B (Marco, 2026-11-11): the product's `test:report` leaf and the upload, last, both
    under `if: always()`, the upload's path read from the manifest's `suites: reports:`."""
    # arrange
    from simplon.manifest import context
    (tmp_path / "app.yaml").write_text(_REPORTING_PRODUCT, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("app", tmp_path, tmp_path / "app.yaml"))

    # act
    report, upload = _release_steps(_release_text(_REPORTING_PRODUCT))[-2:]

    # assert
    assert report == {"if": "${{ always() && steps.prepare_checkout.outcome == 'success' }}", "run": "exec ./app.sh test report"}
    assert upload == {"uses": workflowgen.UPLOAD_ACTION, "id": "upload_report", "if": "always()", "continue-on-error": True,
                      "with": {"name": "allure-report", "path": "build/reports/*.html",
                               "if-no-files-found": "error", "retention-days": 90}}


def test_a_release_that_runs_a_test_reports_it_though_the_aggregate_names_no_report(tmp_path, monkeypatch):
    """si#450: every derived workflow that runs a test ends with one report, and the product writes nothing for it."""
    # arrange
    from simplon.manifest import context
    product = _REPORTING_PRODUCT.replace("publish, tag, gh-publish, report]", "publish, tag, gh-publish]")
    (tmp_path / "app.yaml").write_text(product, encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("app", tmp_path, tmp_path / "app.yaml"))

    # act
    steps = _release_steps(_release_text(product))

    # assert
    assert [step.get("run") or step.get("uses") for step in steps[-2:]] == ["exec ./app.sh test report", workflowgen.UPLOAD_ACTION]


def test_a_product_with_no_report_leaf_is_told_its_release_archives_nothing():
    """No `test:report` leaf, nothing to render an archive with: no upload of nothing, and the job's comment
    says why and how to get one."""
    # act
    text = _release_text()

    # assert
    assert workflowgen.UPLOAD_ACTION not in text
    assert "no command instantiates `test:report`, so this job archives no test results" in " ".join(
        line.strip("# ") for line in text.splitlines())


def test_without_a_notes_leaf_the_tail_prints_only_its_line():
    product = (_RELEASE_PRODUCT.replace("[check, unpublished, notes, draft,", "[check, unpublished,")
               .replace('      draft: { command: "release:github-draft", consumes: { release-notes: app-notes } }\n', "")
               .replace("tag: { command: \"release:tag\", consumes: { release-notes: app-notes }, ",
                        "tag: { command: \"release:tag\", "))
    tail = _release_steps(_release_text(product))[-1]["run"]
    assert "cat" not in tail and "nothing published" in tail


def test_a_release_aggregate_that_passes_no_tag_is_refused():
    with pytest.raises(ValueError, match="the version would reach no command"):
        _release_text(_RELEASE_PRODUCT.replace("        passes: [tag]\n", ""))


def _index(steps: list[dict], *, run_prefix: str = "", name: str = "") -> int:
    return next(i for i, step in enumerate(steps)
                if (run_prefix and str(step.get("run", "")).startswith(run_prefix)) or (name and step.get("name") == name))


def test_the_check_runs_before_the_cut():
    """si#487: the check speaks before the cut and the stamp, so a malformed version or another version tag at
    HEAD is refused with the check's message, not the shell's. It publishes nothing, so a dry run runs it too."""
    # arrange
    steps = _release_steps(_release_text())

    # act
    check = _index(steps, run_prefix="exec ./app.sh release check")
    cut = _index(steps, name="Cut the tag in this checkout")

    # assert
    assert check < cut
    assert "if" not in steps[check]
    assert steps[check]["run"] == 'exec ./app.sh release check -- "$RELEASE_VERSION"'


def test_without_the_check_first_the_cut_still_comes_first(monkeypatch):
    """The lift is of `release:check` only, not of whatever member happens to come first. Since si#862 the load
    holds every ReleaseTask to start with the check (`ports._check_release_first`), so the rule is switched
    off here to reach the derivation's own branch."""
    # arrange
    from simplon.manifest import ports
    monkeypatch.setattr(ports, "_check_release_first", lambda *_: None)
    product = (_RELEASE_PRODUCT.replace('      check: { command: "release:check" }\n', "")
               .replace("depends_on: [check, unpublished,", "depends_on: [unpublished,"))

    # act
    steps = [step for step in _release_steps(_release_text(product))
             if not str(step.get("uses", "")).startswith("actions/checkout")]

    # assert: after the App question (si#1170 decision 8), the commit is fixed (si#1170), whether the version is the
    # newest decided (si#1193: this product publishes a GitHub Release) and the token-less provisioning (si#718),
    # which run no member
    assert [step.get("id") for step in steps[:4]] == ["app-prefix", "app", "commit", "newest"]
    assert steps[4].get("name") == "Provision the launcher before any step holds a token"
    assert steps[5].get("name") == "Cut the tag in this checkout"


def test_a_leaf_that_cannot_run_unattended_is_refused():
    product = _RELEASE_PRODUCT.replace('unpublished: { command: "release:github-unpublished" }',
                                       'unpublished: { command: "release:github-unpublished", unattended: false }')
    with pytest.raises(ValueError, match="cannot run in the release job unattended"):
        _release_text(product)


def _cut_and_stamp(text: str) -> list[str]:
    named = {step.get("name"): step for step in _release_steps(text)}
    return [named["Cut the tag in this checkout"]["run"], named["The build will be stamped with the version"]["run"]]


@pytest.mark.parametrize("case", ["fresh", "rerun", "unequal", "hostile", "moved"])
def test_the_cut_and_the_stamp_run_in_bash(tmp_path, case):
    """Review Focus 1 and 4: a re-run after the tag push must reach `release:tag` (a plain `git tag` fails
    with rc 128 on the fetched tag), and a hostile version is one quoted argument that git refuses."""
    import subprocess
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "f").write_text("1")
    subprocess.run([*git, "add", "f"], check=True)
    subprocess.run([*git, "commit", "-qm", "one"], check=True)
    version = "v1.0.0; touch pwned" if case == "hostile" else "v1.0.0"
    if case == "rerun":
        subprocess.run([*git, "tag", "v1.0.0"], check=True)
    if case == "unequal":
        (repo / "f").write_text("dirty")
    if case == "moved":
        # Final review of si#490, Important 1: the version is already released at the first commit, and a
        # new dispatch runs at a second one. Deleting the fetched tag would let the image be pushed under a
        # taken version before `release:tag` refuses; the cut refuses first, on a dry run too.
        subprocess.run([*git, "tag", "v1.0.0"], check=True)
        (repo / "f").write_text("2")
        subprocess.run([*git, "commit", "-qam", "two"], check=True)
    rcs = []
    for script in _cut_and_stamp(_release_text()):
        done = subprocess.run(["bash", "-e", "-c", script], cwd=repo, capture_output=True, text=True,
                              env={"PATH": "/usr/bin:/bin", "RELEASE_VERSION": version, "HOME": str(tmp_path)})
        rcs.append((done.returncode, done.stdout + done.stderr))
        if done.returncode:
            break
    if case in ("fresh", "rerun"):
        assert [rc for rc, _ in rcs] == [0, 0], rcs
    elif case == "unequal":
        assert rcs[-1][0] == 1 and "::error::the build would be stamped" in rcs[-1][1], rcs
    elif case == "moved":
        assert len(rcs) == 1 and rcs[0][0] == 1 and "already exists at" in rcs[0][1], rcs
    else:
        assert rcs[-1][0] != 0, rcs
        assert not (repo / "pwned").exists() and not (tmp_path / "pwned").exists()


def test_a_passed_parameter_the_dispatch_cannot_fill_is_refused():
    """Review Focus 3, as it turned out (ruling of si#490 Task 3): a dispatch carries the version only, so
    a second passed parameter would reach its leaves empty - or, handed the version, wrong."""
    product = _RELEASE_PRODUCT.replace("        passes: [tag]\n", "        passes: [tag, name]\n")
    with pytest.raises(ValueError, match="passes name, and a dispatch carries only the version"):
        _release_text(product)


def test_a_leaf_whose_body_takes_tag_gets_the_version_as_the_cli_hands_it():
    """Final review of si#490, Important 3: the takers are read off the BODY's signature, as
    `cli.receivers` reads them - not off `params:`, a presentation a product task may leave out. Before,
    `release all --tag v1` handed `ship` the version and the workflow ran it with none, green."""
    product = (_RELEASE_PRODUCT.replace("ci:\n", 'commands:\n  ship: { impl: "simplon.test_impls:pinned_rc", help: "Ship.", '
                                        "unattended: true }\nci:\n", 1)
               .replace("      all:\n", "      ship: { command: ship }\n      all:\n")
               .replace("tag, gh-publish]", "tag, ship, gh-publish]"))
    assert _leaf_steps(_release_text(product))["release ship"]["run"].endswith('"$RELEASE_VERSION"')


def test_a_release_job_on_a_self_hosted_runner_keeps_the_runners_disk_steps():
    """Final review of si#490, Important 4: the release job builds images, which is si#327's case, and the
    runner's disk preflight - or the comment saying why it is not placed - must not be dropped."""
    text = _release_text(_release_ci("{ runner: { kind: self-hosted-debian, labels: ghr-8 } }"))
    job = text[text.index("\n  release:"):text.index("\n  announce:")]
    assert "si#327" in job


# --- si#718: the launcher is provisioned in a step that holds no token -------------------------------------

_SUPPORT_PROBES = """support:
  groups:
    runner:
      tasks:
        docker-preflight: { command: "runner:docker-preflight" }
        disk-preflight: { command: "runner:disk-preflight" }
        disk-cleanup: { command: "runner:disk-cleanup" }
"""


@pytest.mark.parametrize("runner, product", [
    ("{ kind: github-ubuntu }", _RELEASE_PRODUCT),
    ("{ kind: self-hosted-debian, labels: ghr-8 }", _RELEASE_PRODUCT),
    ("{ kind: self-hosted-debian, labels: ghr-8 }", _RELEASE_PRODUCT + _SUPPORT_PROBES),
], ids=["github-ubuntu", "self-hosted-debian", "self-hosted-debian-with-probes"])
def test_the_first_launcher_step_of_the_release_job_holds_no_token(runner, product):
    """si#718: the first launcher call bootstraps the venv - a pip install from PyPI - so it must not run
    beside the run's GITHUB_TOKEN. On github-ubuntu that call used to be `release check`, a `token: github`
    step."""
    # act
    steps = _release_steps(_release_text(product=_release_ci(f"{{ runner: {runner} }}", product)))

    # assert
    launching = [s for s in steps if "./app.sh" in str(s.get("run", ""))]
    assert launching, "the release job runs the launcher"
    first = launching[0]
    assert "GITHUB_TOKEN" not in yaml.safe_dump(first) and "secrets." not in yaml.safe_dump(first)
    assert any("token" in str(s.get("env", "")).lower() for s in steps[steps.index(first) + 1:])


# --- si#570: `ci: emulates:` - the derived release job registers emulation before anything runs ---------

def test_a_release_that_emulates_registers_those_platforms_first():
    """The v0.37.0 dry run went red on a linux/arm64 e2e in the derived job's `test suite`: "Exec format
    error" on ubuntu-latest, and the derived job took no product step that could register an emulator."""
    from simplon.adapters.labhost import BINFMT_IMAGE

    steps = _release_steps(_release_text(_release_ci("{ emulates: [linux/arm64, linux/arm/v7] }")))
    first = next(i for i, step in enumerate(steps) if "uses" in step or "run" in step
                 if not str(step.get("uses", "")).startswith("actions/checkout@"))
    step = steps[first]
    assert step["uses"] == workflowgen.QEMU_ACTION
    assert len(step["uses"].split("@", 1)[1]) == 40, "pinned by commit sha"
    assert step["with"] == {"image": BINFMT_IMAGE, "platforms": "linux/arm64,linux/arm/v7"}
    assert [s for s in steps if s.get("uses") == workflowgen.QEMU_ACTION] == [step]


def test_a_release_that_emulates_nothing_registers_nothing():
    steps = _release_steps(_release_text())
    assert not [s for s in steps if str(s.get("uses", "")).startswith("docker/setup-qemu-action@")]


def test_emulates_on_a_kind_that_cannot_register_is_refused_naming_the_way_out():
    """#722, si#863: on an LXC runner `tonistiigi/binfmt --install` is refused with `permission denied`
    (si#358), so the release job would fail in its first step. Diagnosis at generation, not at run time."""
    product = _release_ci("{ emulates: [linux/arm64] }",
                          _RELEASE_PRODUCT + "runner: { kind: self-hosted-container, labels: ghr-8 }\n")

    with pytest.raises(ValueError) as refused:
        _release_workflow(product)

    said = str(refused.value)
    assert "release aggregate 'release all'" in said and "self-hosted-container" in said and "#722" in said, said
    assert "runner kind `self-hosted-container` cannot register emulation" in said, said
    assert "register it once on the machine itself" in said and "si#358" in said, said
    assert "`runner:arm64`" in said and "drop `emulates:`" in said, said
    assert "a runner kind that can" in said, said


def test_a_release_on_a_kind_that_cannot_emulate_and_emulates_nothing_is_not_refused():
    """The refusal is about `emulates:`, not the machine: a release on an LXC runner that registers
    nothing derives as before."""
    release = _release_workflow(_RELEASE_PRODUCT + "runner: { kind: self-hosted-container, labels: ghr-8 }\n")

    (job,) = [job for job in release.jobs if job.name == "release"]
    assert job.runner.kind == "self-hosted-container" and job.runs_on == "ghr-8"


def test_an_aggregate_step_lists_a_leaf_its_plan_names_by_its_group_path():
    # arrange: si#580 - `toolchain` is owned by `build` and `support`, and `all` depends on build's by its
    # group path, so the plan word is `build toolchain` and no member is called that
    text = """
words: 2
commands:
  t: { impl: "m:t", help: "Build the toolchain image." }
  p: { impl: "m:p", help: "Pin the toolchain." }
ci:
  build:
    tasks:
      toolchain: { command: t }
      all: { help: "All.", depends_on: ["build toolchain"] }
support:
  tasks:
    toolchain: { command: p }
"""
    mf = manifest_mod.load(text)

    # act
    leaves = workflowgen._leaves(mf, workflowgen.Step(command="build all"), "workflow 'w'")

    # assert: the leaf is build's, spelt as the step that runs it would spell it
    assert leaves == (("build toolchain", mf.spec_for("build", "toolchain")),)


def test_the_emulation_step_has_one_shape_for_the_release_and_the_derived_ci():
    """si#860 final review item 11: the release (si#570) and the derived CI register emulation through one
    function, so the action, the binfmt pin and the key order cannot drift apart; only the id differs."""
    from simplon.adapters.labhost import BINFMT_IMAGE

    bare = workflowgen.emulation_step(["linux/arm64", "linux/arm/v7"])
    named = workflowgen.emulation_step(["linux/arm64"], step_id="prepare_emulation")

    assert bare.verbatim is not None and named.verbatim is not None
    assert list(bare.verbatim) == ["name", "uses", "with"]
    assert bare.verbatim == {"name": "Register emulation for linux/arm64, linux/arm/v7",
                             "uses": workflowgen.QEMU_ACTION,
                             "with": {"image": BINFMT_IMAGE, "platforms": "linux/arm64,linux/arm/v7"}}
    assert list(named.verbatim) == ["name", "id", "uses", "with"]
    assert named.verbatim["id"] == "prepare_emulation"
