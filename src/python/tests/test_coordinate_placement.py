"""Placement or family: what a coordinate's namespace says about where it may be placed (si#34).

THE RULE, decided in the ticket: a coordinate that starts with one of the PLATFORM'S OWN GROUP NAMES
belongs in exactly that group; any other namespace is a FAMILY, and the product places it where it likes.

NOT "phase or family", and the difference is the owner's call: five of the platform's groups are the
phases of the delivery loop - build, test, release, deploy, monitor - and `support` is the group that
SUPPORTS those five rather than a sixth phase. The rule still covers it, because `support:install` would
otherwise be the one placed coordinate nothing governed, so the rule is stated over GROUPS and "phase"
keeps meaning the five things it means in getting-started.md and in `bootstrap`.

Two axes survive it, which is the whole reason this rule was chosen over the two cheaper ones. `toolchain:run`
sits under `build` for a compiler and under `test` for its test runner; `build:image` sits under
`build`, always. What the rule removes is the third state - a namespace that reads like a group and is
placed somewhere else - because that is the only case where a reader cannot tell which of the two axes a
name is on.

WHY THIS FILE HOLDS BOTH HALVES, and why neither alone would do. The rule was measured against both of
today's manifests BEFORE it was written and found 0 violations in each, so a check that runs over them
and stays green proves only that it breaks nothing. That is worth having and it is not the rule working.
So every green here is paired: the rejection is seen RED with its message read, and the passes carry the
count of placements the rule actually ruled on - because a check that ruled on nothing returns exactly
like a check that ruled on twenty, and only one of those is evidence.

AAA throughout.
"""
import textwrap

import pytest
import yaml

from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.manifest import treeform

import ownmanifest
import sitepages

#: The platform's own top-level groups, spelled out rather than read back out of the catalogue: a test
#: that derived the set from the same file it then asserts the set of would hold nothing.
PLATFORM_GROUPS = frozenset({"build", "test", "release", "deploy", "monitor", "support"})

#: The five of them that are PHASES of the delivery loop. `support` is deliberately absent - it is the
#: group that supports the five, not a sixth of them - and this split is what the wording of the rule,
#: the refusal and the website all have to keep straight.
PHASES = frozenset({"build", "test", "release", "deploy", "monitor"})

#: The area each phase stands in (si#344), spelled out for the same reason as `PLATFORM_GROUPS`. The
#: refusal names the place the manifest WRITES a group - `ci: build:` - and that place needs the area.
AREAS = {"build": "ci", "test": "ci", "release": "ci", "deploy": "cd", "monitor": "cd"}


def test_the_catalogue_still_declares_exactly_the_six_groups_the_rule_is_written_against():
    """The rule's set is the catalogue's first VISIBLE level of groups, so a seventh group added without a
    thought for this rule must show up here rather than silently widen it."""
    # arrange / act: the rule's set is the first VISIBLE level, not the top-level keys (si#344)
    groups = treeform.platform_groups(catalogue_mod.load().groups)

    # assert
    assert groups == PLATFORM_GROUPS


def test_build_image_under_ci_test_is_still_refused_through_the_transparent_level():
    # arrange
    text = textwrap.dedent("""\
        product: demo
        words: 2
        ci:
          test:
            tasks:
              image: { command: "build:image", with: { name: kernel } }
    """)

    # act / assert
    with pytest.raises(ValueError, match="'build:image' belongs under"):
        manifest_mod.load(text, catalogue=catalogue_mod.load())


def test_the_old_first_segment_comparison_would_have_let_it_through():
    """The failure si#344 measured, shown rather than asserted away: compared against the catalogue's
    TOP-LEVEL keys, `build:image` is a family and the misplacement loads green."""
    # arrange
    flat = {"test": {"image": {"command": "build:image"}}}

    # act
    ruled = treeform.check_coordinate_placement(flat, frozenset(catalogue_mod.load().groups))

    # assert: nothing refused, nothing ruled on - the rule silently stopped applying
    assert ruled == 0


def test_support_is_a_group_the_rule_covers_and_not_a_sixth_phase():
    """The owner's decision, held where it can break. `support` carries a placement exactly like the
    five - `support:install` under `test` is a violation - and it is still not a phase, which is why no
    message and no page may count six of those."""
    # arrange / act / assert: covered by the rule
    with pytest.raises(ValueError):
        treeform.check_coordinate_placement({"test": {"install": {"command": "support:install"}}},
                                            PLATFORM_GROUPS)

    # assert: and not one of the loop's phases
    assert "support" not in PHASES
    assert PHASES < PLATFORM_GROUPS


# --- the rejection ------------------------------------------------------------------------------------


def test_a_group_named_coordinate_placed_in_another_group_is_rejected():
    # arrange: `build:image` is a placement, not a family - it says `build` and means it
    flat = {"test": {"image": {"command": "build:image"}}}

    # act / assert
    with pytest.raises(ValueError, match="one of the platform's own group names"):
        treeform.check_coordinate_placement(flat, PLATFORM_GROUPS)


def test_the_rejection_names_both_coordinates_the_allowed_group_and_the_way_out():
    """The repository's error form: a refusal that names only the offence leaves the reader to guess the
    fix. This one carries the placement it found, the coordinate that forbids it, the group it does
    belong in, the place to write it, and what is typed after that."""
    # arrange
    flat = {"test": {"image": {"command": "build:image"}}}

    # act
    with pytest.raises(ValueError) as caught:
        treeform.check_coordinate_placement(flat, PLATFORM_GROUPS, areas=AREAS)
    message = str(caught.value)

    # assert: both coordinates - the placement in the tree, and the one in the catalogue
    assert "'test image'" in message
    assert "'build:image'" in message
    # the allowed group, named where the manifest writes it (si#344)
    assert "`ci: build:`" in message
    # and the way out, with the word a person types after it
    assert "Move the task to `ci: build: tasks: image:`" in message
    assert "typed `build image` and no longer `test image`" in message
    # the group set itself, so "does my namespace name one?" is answerable from the message alone -
    # and the enumeration carries the difference rather than flattening six groups into six phases
    assert "build, deploy, monitor, release, support, test" in message
    assert "the phases of the delivery loop, plus the group that supports them" in message
    assert "The phases are" not in message


def test_the_rejection_never_calls_support_a_phase():
    """The contradiction this correction removes: a user who read getting-started.md learned five
    phases, so a refusal listing six would teach them a vocabulary the rest of the site does not use."""
    # arrange: the one coordinate that would make the mistake visible
    flat = {"test": {"install": {"command": "support:install"}}}

    # act
    with pytest.raises(ValueError) as caught:
        treeform.check_coordinate_placement(flat, PLATFORM_GROUPS)
    message = str(caught.value)

    # assert: it is named as a group, never as a phase
    assert "'support' is one of the platform's own group names" in message
    assert "'support' is a phase" not in message


def test_the_rejection_spells_a_nested_group_the_way_the_manifest_does():
    """The tree is dotted; the CLI and every manifest are spaced. `support.git` appears in no file the
    reader can edit, so the message must not send them looking for it."""
    # arrange
    flat = {"support.git": {"image": {"command": "build:image"}}}

    # act
    with pytest.raises(ValueError) as caught:
        treeform.check_coordinate_placement(flat, PLATFORM_GROUPS)
    message = str(caught.value)

    # assert
    assert "task 'support git image'" in message
    assert "under 'support git'" in message
    assert "support.git" not in message


def test_the_rejection_reaches_a_product_through_the_loader():
    """The check has to be ON the load path, not merely importable: si#33 moved every product onto
    `treeform.merge`, and a rule wired anywhere else would hold over nothing a product actually runs."""
    # arrange: a catalogue with a real group-named coordinate, and a manifest that misfiles it
    catalogue = catalogue_mod.loads(textwrap.dedent("""
        commands:
          build:image: { impl: "simplon.tasks.image:build", help: "Build the image." }
        groups:
          ci:
            transparent: true
            groups:
              build:   { help: "Produce the artefacts." }
              test:    { help: "Verify them." }
              release: { help: "Publish them." }
    """))
    text = textwrap.dedent("""
        product: demo
        words: 2
        ci:
          test:
            tasks:
              image: { command: "build:image" }
    """)

    # act / assert
    with pytest.raises(ValueError, match=r"'test image' places the coordinate 'build:image'"):
        manifest_mod.load(text, catalogue=catalogue)


def test_a_runner_task_under_test_is_refused_naming_its_shelf():
    """si#1194 (Marco 2026-12-15): `runner:*` is bound to the nested group `support runner`. Before, `runner` was
    a family, this loaded, and a derived job finding the task by body picked whichever group came first."""
    # arrange: the real catalogue, which declares `support runner`
    text = textwrap.dedent("""
        product: demo
        words: 2
        ci:
          test:
            tasks:
              preflight: { command: "runner:disk-preflight" }
    """)

    # act / assert: the message names the shelf the way the manifest writes it
    with pytest.raises(ValueError, match=r"'test preflight' places the coordinate 'runner:disk-preflight' "
                                         r"under 'test'.*Move the task to "
                                         r"`support: groups: runner: tasks: preflight:`"):
        manifest_mod.load(text, catalogue=catalogue_mod.load())


def test_a_runner_task_on_its_shelf_is_ruled_on():
    # arrange
    flat = {"support.runner": {"disk-preflight": {"command": "runner:disk-preflight"}}}

    # act
    ruled = treeform.check_coordinate_placement(flat, PLATFORM_GROUPS, shelves=treeform.namespace_shelves(
        catalogue_mod.load().groups))

    # assert: ruled on, not merely not rejected
    assert ruled == 1


def test_every_namespace_shelf_is_a_group_the_catalogue_declares():
    # arrange / act: a shelf the catalogue lost would quietly turn its namespace back into a family
    shelves = treeform.namespace_shelves(catalogue_mod.load().groups)

    # assert
    assert shelves == treeform.NAMESPACE_SHELVES and shelves


def test_the_same_coordinate_under_its_own_group_loads():
    """The other half of the pair above: the rejection is about the PLACEMENT, so the identical
    manifest with the command moved must load, or the rule would be a ban rather than a rule."""
    # arrange
    catalogue = catalogue_mod.loads(textwrap.dedent("""
        commands:
          build:image: { impl: "simplon.tasks.image:build", help: "Build the image." }
        groups:
          ci:
            transparent: true
            groups:
              build:   { help: "Produce the artefacts." }
              test:    { help: "Verify them." }
    """))
    text = textwrap.dedent("""
        product: demo
        words: 2
        ci:
          build:
            tasks:
              image: { command: "build:image" }
    """)

    # act
    mf = manifest_mod.load(text, catalogue=catalogue)

    # assert
    assert mf.tasks["build"]["image"].impl == "simplon.tasks.image:build"


# --- the two axes, which the rule exists to keep -------------------------------------------------------


def test_one_family_coordinate_placed_in_two_different_groups_passes():
    """The capability the two rejected alternatives would have cost. `toolchain:run` is a family: it says
    what the task IS and nothing about where it runs, so two products may file it differently and this
    check must have no opinion about either."""
    # arrange: the same coordinate, two groups - as it would look across two products
    under_build = {"build": {"compile": {"command": "toolchain:run"}}}
    under_test = {"test": {"unit": {"command": "toolchain:run"}}}

    # act
    ruled_build = treeform.check_coordinate_placement(under_build, PLATFORM_GROUPS)
    ruled_test = treeform.check_coordinate_placement(under_test, PLATFORM_GROUPS)

    # assert: neither is rejected, and the count says the rule ruled on NEITHER - a family is outside it
    assert (ruled_build, ruled_test) == (0, 0)


def test_a_group_named_coordinate_under_its_own_group_is_ruled_on_rather_than_merely_not_rejected():
    """The count is the difference between "the rule agreed" and "the rule never looked"."""
    # arrange
    flat = {"build": {"image": {"command": "build:image"}}}

    # act
    ruled = treeform.check_coordinate_placement(flat, PLATFORM_GROUPS)

    # assert
    assert ruled == 1


def test_a_group_named_coordinate_in_a_subgroup_of_its_group_passes():
    """Only the first path segment decides. `support git` is still `support`, so a coordinate filed one
    shelf deeper inside its own group runs in the group it names."""
    # arrange
    flat = {"support.git": {"install": {"command": "support:install"}}}

    # act
    ruled = treeform.check_coordinate_placement(flat, PLATFORM_GROUPS)

    # assert
    assert ruled == 1


def test_a_bare_task_name_is_outside_the_rule_entirely():
    """A name without a colon is this manifest's own task, not a coordinate - there is no namespace to
    read, and a product's `wheel` under any group it likes is none of this rule's business."""
    # arrange
    flat = {"test": {"wheel": {"command": "wheel"}, "all": {"depends_on": ["wheel"]}}}

    # act
    ruled = treeform.check_coordinate_placement(flat, PLATFORM_GROUPS)

    # assert
    assert ruled == 0


def test_with_no_catalogue_there_are_no_groups_and_every_namespace_is_a_family():
    """"Which names carry a placement" is the platform's statement. A loader handed no catalogue has no
    platform, so `build:image` under `test` is not a violation there - it is a coordinate that resolves
    to nothing, which `resolve` reports in its own words rather than this rule pre-empting it."""
    # arrange
    flat = {"test": {"image": {"command": "build:image"}}}

    # act
    ruled = treeform.check_coordinate_placement(flat, frozenset())

    # assert
    assert ruled == 0


# --- both of today's manifests, and what their green is worth -----------------------------------------
#
# Measured BEFORE the rule was written: 0 violations in each. So these two are the "it describes rather
# than breaks" half of the acceptance, and each carries the count of what the rule actually weighed -
# without it, a manifest that had drifted to families throughout would keep this file green while the
# rule held over nothing.


def _placements(text: str) -> dict:
    """A manifest's flat member map, built the way `manifest.load` builds it: the product's tree merged
    onto the catalogue's, so the platform's OWN placed commands are counted too."""
    catalogue = catalogue_mod.load()
    data = yaml.safe_load(text) or {}
    # The ci / cd / support sections as one tree the catalogue's `ci`/`cd` merge onto (si#344), and the
    # transparent level folded away after the merge - exactly as `load` does it. `phases` is what the
    # catalogue declares under each transparent area, read off it the way `load` reads it.
    phases = {area: tuple((node.get("groups") or {}).keys())
              for area, node in catalogue.groups.items() if node.get("transparent")}
    tree = treeform.tree_from_areas(data, phases)
    merged = treeform.merge(catalogue.groups, tree,
                            product_commands=dict(data.get("commands") or {}),
                            catalogue_commands=catalogue.commands, locked=True)
    return treeform.lower(treeform.elide_transparent(merged)[0])[1]


def test_the_rule_holds_over_this_repositorys_own_manifest():
    # arrange
    text = ownmanifest.TEXT

    # act
    ruled = treeform.check_coordinate_placement(_placements(text), PLATFORM_GROUPS)

    # assert: green, AND the green is worth something - simplon places `test:typecheck-python` under
    # `test`, `release:tag` under `release` and the catalogue's own `support:install` under `support`,
    # so a run that ruled on fewer than three of them agreed with nothing. The third of those is the
    # KERNEL's own placement, reached because `_placements` merges: the rule holds over the catalogue's
    # tree, not only over what a product wrote.
    assert ruled >= 3


def test_this_repositorys_own_manifest_still_loads_with_the_rule_on_the_load_path():
    """The rule costs simplon no rename, which is only true if the real loader still reads the real
    file."""
    # arrange
    text = ownmanifest.TEXT

    # act
    mf = manifest_mod.load(text, catalogue=catalogue_mod.load())

    # assert: the two-axis case is the one to name - a family coordinate filed under `build`
    assert mf.tasks["build"]["site"].impl


#: agile-cockpit's placements, reproduced here because the manifest itself lives in another repository
#: and this public kernel cannot read it. Every command that carries a COORDINATE is copied verbatim -
#: which is the whole of what this rule reads - and the product-local bodies behind its bare `command:`
#: names are stubbed, since the rule never looks at them.
AGILE_COCKPIT = textwrap.dedent("""
    product: agile-cockpit
    words: 2
    commands:
      serve: { impl: "orchestrator.cli:serve", help: "Serve it." }
      up:    { impl: "orchestrator.cli:up",    help: "Bring it up." }
      down:  { impl: "orchestrator.cli:down",  help: "Take it down." }
    ci:
      build:
        tasks:
          build: { command: "build:image", with: { name: app } }
      test:
        tasks:
          typecheck-python: { command: "test:typecheck-python" }
          unit:   { command: "test:suite", level: unit, type: functional, with: { name: unit } }
          system: { command: "test:suite", level: system, type: functional, with: { name: system } }
          report: { command: "test:report" }
          image:  { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked } }
      release:
        tasks:
          image: { command: "release:image", consumes: { image: app, evidence: [app-checked] } }
    cd:
      deploy:
        tasks:
          up:   { command: up }
          down: { command: down }
          all:  { help: "Build and start.", depends_on: [build, up], stop_on_failure: true }
    support:
      tasks:
        serve: { command: serve }
      groups:
        git:
          tasks:
            commit: {}
            push: {}
            prune-branches: {}
    # si#344 C.2: the image both commands bind, as the real manifest declares it - rule 3 holds a binding
    # to a declared artifact at load
    artifacts:
      app: { kind: image, registry: ghcr.io/marcozwyssig, repository: agile-cockpit,
             dockerfile: deploy/Dockerfile, context: ".", tag: latest }
      # si#344 C.3 rule 6: the release consumes a result about the image it publishes. The real manifest
      # does not yet (RELEASE_RULE_BILL), so this copy is agile-cockpit as it would answer the rule.
      app-checked: { kind: test-result, path: build/test/app.json }
    suites:
      runs:
        - { name: unit, suite: tests/unit, results: clear, junit: unit.xml }
        - { name: system, suite: tests/system, results: append, junit: system.xml }
""")


def test_the_rule_holds_over_the_agile_cockpit_manifest():
    # act
    ruled = treeform.check_coordinate_placement(_placements(AGILE_COCKPIT), PLATFORM_GROUPS)

    # assert: seven group-named placements - `build:image`, four under `test`, `release:image` and the
    # catalogue's `support:install`. The count is the point: agile-cockpit is the manifest that leans on
    # group namespaces hardest, so it is the one whose green says most.
    assert ruled >= 7


def test_the_agile_cockpit_manifest_still_loads_with_the_rule_on_the_load_path():
    # act
    mf = manifest_mod.load(AGILE_COCKPIT, catalogue=catalogue_mod.load())

    # assert
    assert mf.tasks["build"]["build"].impl
    assert mf.tasks["release"]["image"].impl


# --- the website quotes the refusal, so the website is held to it --------------------------------------


#: The chapter that states the rule, and the heading whose block quote reproduces the load error.
CHAPTER = sitepages.chapter("task-and-command.md")
REFUSAL_HEADING = "### The refusal"


def _quoted_refusal() -> str:
    """The block quote under "The refusal", unwrapped back into one line.

    The page reproduces a real load error, which is two sources for one string and therefore something
    that drifts - the first draft of this section quoted it with a full stop the real message does not
    have. Reading it back out and comparing beats proofreading it.
    """
    lines = CHAPTER.read_text(encoding="utf-8").split("\n")
    start = lines.index(REFUSAL_HEADING)
    quoted = []
    for line in lines[start:]:
        if line.startswith("> "):
            quoted.append(line[2:].strip())
        elif quoted:
            break
    return " ".join(" ".join(quoted).replace("`", "").split())


def test_the_website_quotes_the_refusal_word_for_word():
    # arrange: the very placement the page uses as its example
    flat = {"test": {"image": {"command": "build:image"}}}

    # act
    with pytest.raises(ValueError) as caught:
        treeform.check_coordinate_placement(flat, PLATFORM_GROUPS, areas=AREAS)
    real = " ".join(str(caught.value).replace("`", "").split())

    # assert: not "close enough" - the page shows a reader what they will see, so a full stop the
    # loader does not print is a small lie in the one place a reader checks their own output against
    assert _quoted_refusal() == real


#: The count si#34 ruled on over simplon.yaml with the pre-si#344 kernel (commit d7b4fcd), measured on
#: 2026-10-11 with the spy below on a worktree of that commit: a typed constant, because the number is a
#: fact about a past kernel that nothing live can recompute.
PLACEMENTS_BEFORE_THE_TRANSPARENT_LEVEL = 17


def test_the_kernels_own_manifest_rules_on_as_many_placements_as_before_the_transparent_level():
    """si#344, spec A.3: the count si#34 rules on over simplon.yaml must not drop when `ci`/`cd` became a
    tree level. A drop means the rule stopped applying to something. The one addition is
    `support:migrate`, the catalogue's own placement under `support` (the `support.manifest` subgroup), and
    since si#346 `support:model` beside it; since si#344 C.3 simplon places `test:image` itself, to test its
    own image, and `release:notes` for its release; since si#400 4b `build model-gen` runs `build:model`;
    since si#525 the catalogue places `support:claude-plugins` (which simplon declared itself before, so it
    is no net change) and `support:claude-md`; since si#522 simplon places `test:manifest-model` on itself;
    since si#537 simplon places `build:homebrew-formula`, `test:homebrew-formula` and `release:homebrew-tap`
    on itself; since si#550 the catalogue places `support:toolchain`; since si#487 simplon places
    `release:check` on itself; since si#568 simplon's own `test model` runs `test:model`; since si#623 simplon places
    `support:ci-docker-preflight` on itself; since si#873 the catalogue places `support:sources`, since si#936 `support:layout`, since si#690 `support:launchers`, and since si#930 `support:firn-editor` (simplon itself since si#1061);
    since si#916 simplon places `test:wheel`, `release:pypi` and `release:pin-pr` on itself
    (17 + 21 = 38). si#1194 moved the six `support:ci-*` to `runner:*` and bound the `runner` namespace to the
    nested group `support runner` (`treeform.NAMESPACE_SHELVES`), so the rule still rules on all six, now
    against that shelf (38). Since si#1272 simplon places `build:m2-library`, `build:maven-pack`, `test:maven` and
    `release:maven`, and the catalogue `support:model-show` (si#1333) and `support:model-migrate` (si#1219).
    Since si#1399 simplon places `support:pins` on itself, and since si#1418 `build:model` and `test:model-verify` a second
    time each, for its architecture, and `build:model-decorate`. Since si#1422 the four `docs:` tasks it places are
    `build:` and `support:` ones, so the rule holds them too. Since si#1465 simplon places `support:fork-approval` on
    itself, and since si#1482 the catalogue places `test:layout`."""
    # arrange
    calls = []
    original = treeform.check_coordinate_placement

    def spy(*args, **kwargs):
        calls.append(original(*args, **kwargs))
        return calls[-1]

    # act
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(treeform, "check_coordinate_placement", spy)
        ownmanifest.loaded()

    # assert
    assert calls == [PLACEMENTS_BEFORE_THE_TRANSPARENT_LEVEL + 38]
