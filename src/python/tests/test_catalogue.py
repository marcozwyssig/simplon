"""Unit tests for the task catalogue (simplon.manifest.catalogue, netctl#1437) and the `import:` expansion it
feeds (simplon.manifest.load).

The catalogue is the coordinate space between the platform and a product: `<namespace>:<name>` resolves
to whatever module currently holds the body, so a body can move inside the kernel without breaking a
product manifest. Every rejection here exists because its silent form is worse than a loud failure - a
typo that offers nothing, an override matching no import, a coordinate with no namespace to own it.

AAA throughout, including the negative cases.
"""
import re
import textwrap
from pathlib import Path

import pytest

from simplon.manifest import catalogue
from simplon.manifest import load as manifest
from simplon.manifest import signatures
from simplon.manifest import testlevels
from simplon.manifest import treeform
from simplon.manifest import yamlkeys
from simplon.model import work
import ownmanifest
from conftest import ROOT

_CATALOGUE = """
commands:
  vcs:commit: { impl: "simplon.test_impls:no_context", help: "Commit." }
  vcs:push:   { impl: "simplon.test_impls:nullary",    help: "Push." }
  test:suite:  { impl: "simplon.test_impls:gradle",     help: "Run a suite.", passthrough_args: true }
"""


# --- resolving a coordinate ---------------------------------------------------------------------------

def test_a_coordinate_resolves_to_the_declaration_it_names():
    # arrange
    cat = catalogue.loads(_CATALOGUE)

    # act
    spec = cat.resolve("vcs:commit")

    # assert
    assert spec["impl"] == "simplon.test_impls:no_context"


def test_importing_a_namespace_pulls_every_task_in_it_and_nothing_from_a_neighbour():
    # arrange
    cat = catalogue.loads(_CATALOGUE)

    # act
    names = sorted(cat.namespace("vcs"))

    # assert
    assert names == ["commit", "push"]


def test_a_moved_body_keeps_the_coordinate_stable():
    # arrange: the whole point of the indirection - the product names the coordinate, never the module
    before = catalogue.loads(_CATALOGUE)
    after = catalogue.loads(_CATALOGUE.replace("simplon.test_impls:no_context",
                                               "simplon.test_impls:nullary"))

    # act / assert
    assert set(before.commands) == set(after.commands)
    assert before.resolve("vcs:commit")["impl"] != after.resolve("vcs:commit")["impl"]


def test_an_unknown_coordinate_in_a_known_namespace_names_what_the_namespace_does_offer():
    # arrange
    cat = catalogue.loads(_CATALOGUE)

    # act / assert
    with pytest.raises(ValueError) as exc:
        cat.resolve("vcs:comit")
    assert "commit" in str(exc.value) and "push" in str(exc.value)


def test_an_unknown_namespace_is_rejected_rather_than_returning_an_empty_map():
    # arrange: an `import:` typo would otherwise offer nothing at all, and read at the point of use as if
    # the platform simply had no such tasks
    cat = catalogue.loads(_CATALOGUE)

    # act / assert
    with pytest.raises(ValueError, match="vsc"):
        cat.namespace("vsc")


# --- what a catalogue may declare ----------------------------------------------------------------------

@pytest.mark.parametrize("key", ["commit", "a:b:c", ":commit", "vcs:"])
def test_a_task_that_is_not_a_namespace_qualified_coordinate_is_rejected(key):
    # arrange: a bare `commit:` has no coordinate space, so two namespaces could not both offer one and a
    # product could not say which it meant
    text = f'words: 2\ncommands:\n  "{key}": {{ impl: "a:b", help: "x" }}\n'

    # act / assert
    with pytest.raises(ValueError, match="coordinate"):
        catalogue.loads(text)


def test_a_catalogue_task_without_an_impl_names_its_generated_class():
    # arrange: since si#400 4c a coordinate's body lives in its generated class, so an entry writing no
    # `impl:` is the ordinary form, not an empty one - it resolves to that class's body
    text = 'words: 2\ncommands:\n  vcs:commit: { help: "Commit." }\n'

    # act
    impl = catalogue.loads(text).commands["vcs:commit"]["impl"]

    # assert
    assert impl == "simplon.tasks.vcs_commit:VcsCommit"


def test_a_catalogue_task_with_an_empty_impl_is_rejected():
    # arrange: an `impl:` written empty names no body at all
    text = 'words: 2\ncommands:\n  vcs:commit: { impl: "", help: "Commit." }\n'

    # act / assert
    with pytest.raises(ValueError, match="impl"):
        catalogue.loads(text)


def test_a_coordinate_written_twice_in_the_catalogue_is_refused_rather_than_the_first_lost():
    # arrange: si#670 item 5. `yaml.safe_load` kept the SECOND `vcs:commit` and dropped the first without
    # a word - the defect `yamlkeys` exists for, in the one YAML the kernel writes itself
    text = _CATALOGUE + '  vcs:commit: { impl: "simplon.test_impls:nullary", help: "Again." }\n'

    # act / assert
    with pytest.raises(yamlkeys.DuplicateKeyError, match="vcs:commit"):
        catalogue.loads(text)


def test_a_catalogue_that_is_not_a_mapping_is_named_rather_than_an_attribute_error():
    # arrange: a list at the top - `.get` on it was an AttributeError traceback before si#670
    text = "- vcs:commit\n"

    # act / assert
    with pytest.raises(ValueError, match="a catalogue is a mapping"):
        catalogue.loads(text)


def test_a_catalogue_file_with_a_coordinate_written_twice_is_refused(tmp_path):
    # arrange: the file path reads the text a second time for its own `impl:` check; it refuses the same way
    path = tmp_path / "catalogue.yaml"
    path.write_text("words: 2\ncommands:\n  vcs:commit: { help: Commit. }\n  vcs:commit: { help: Again. }\n",
                    encoding="utf-8")

    # act / assert
    with pytest.raises(yamlkeys.DuplicateKeyError, match="vcs:commit"):
        catalogue.load(path)


def test_the_shipped_catalogue_parses_and_offers_the_namespaces_netctl_imports():
    # arrange / act: the real file, not a fixture - a catalogue that does not parse is a broken product
    cat = catalogue.load()

    # assert
    # `release` joined them with `release:artifact` (publishing a directory as an OCI artifact): the
    # mechanics are the same in every product, only the registry, package, directory and media type differ.
    # `build` is the newest namespace (#31): `build:image` produces a product's container image and
    # `release:image` publishes it, so the two halves of "this product ships a container" sit in the two
    # groups the five verbs put them in rather than in one command with a flag.
    # `toolchain` is the newest (si#95): a FAMILY rather than a placement, because a containerised
    # toolchain is needed by `build` AND by `test` - ctest, dotnet test and gradle test all belong under
    # the latter, which `build:toolchain` would have forbidden.
    # `deploy` is the newest (si#235), and it is the last of the six groups to get one: until it did,
    # `deploy` was the only group the catalogue contributed nothing to, and 32 deploy commands across
    # five products each said which version they were rolling out by not saying it. What the two tasks
    # add is that half - resolve a version, prove it exists, hand it on - while the rollout itself stays
    # the product's, through the backend it registers.
    assert cat.namespaces() == ["build", "deploy", "monitor", "release", "runner", "support", "tasks", "test",
                                "toolchain", "vcs"]
    assert sorted(cat.namespace("vcs")) == ["auth-scopes", "clean", "commit", "maven-pin", "prune-branches", "push",
                                            "submodules"]
    # `support:install` provisions the host tooling the kernel cannot work without (oras), and
    # `vcs:auth-scopes` the gh token's package scopes - the two halves of "this machine can publish".
    assert "install" in cat.namespace("support")
    # `docs` is the newest (netctl#1280): the render is a kernel mechanism, its pinned image tag is the
    # product's data, so the coordinate lives here and the version stays in the product manifest. `site`
    # (#2) is the second SHAPE of that same capability, not a second category: docToolchain renders a
    # product's architecture documentation (HTML + PDF, for people working ON the system), hugo builds its
    # product WEBSITE (HTML only, for people working WITH it). Both are mechanism; where the sources live,
    # where the output goes, which theme and which base URL are the product's data, in its manifest.
    # `reference` (#2) is the third, and the only one that renders nothing a human wrote: it reads the
    # product's own assembled command line and writes it out as Markdown, so the page cannot fall behind
    # the CLI. Mechanism again - the output PATH is the product's datum and arrives as a parameter.
    # `acceptance` (si#204) is the fourth, and the second that renders nothing a human wrote for it: it
    # reads the product's own `.feature` files and writes the document of what is VERIFIED beside the one
    # saying what can be TYPED. Mechanism again - where the scenarios are and where the page goes are the
    # product's data and arrive as parameters.
    # `docs:` was their namespace until si#1422; they build something, so they stand with `build:` below.
    # The container image, #31's whole subject. Neither half is PLACED (the assertion below walks the
    # tree and would catch it): both read an `images:` section naming the registry, the repository, the
    # Dockerfile and the build context, so a command declared in the catalogue's own `build:` group would
    # die on its first line in every product that ships no image.
    # `cmake-files` and `dotnet-solution` (si#102) are the newest, and they are the second half of si#95:
    # `toolchain:run` runs a pinned compiler over a product tree, these two write the files that compiler
    # reads. Declared and not placed by the same bar as `image` - a product written in neither language
    # has no tree they could read - and neither takes a parameter, because the root and the product name
    # come from the ProductContext and the one thing a directory cannot show is read from the product's
    # own `build: targets:` section.
    # `conan-cache`, `nuget-config` and `nuget-restore` (si#127/si#128) are the newest, and all three are
    # the CONSUMING half of a publishing pair: a package nobody can resolve has not been handed over. Two
    # of them exist as coordinates rather than as `toolchain:run` commands for a reason a product cannot
    # work around - a toolchain command's environment is what the manifest names and nothing else
    # (si#105), and a token is exactly what a manifest may not name.
    # `fetch` (si#343): a checksummed download a build context can be handed, so a Dockerfile never
    # downloads it itself. `model` (si#400 4b) is the newest: `firn gen` over a product's firn project,
    # refusing what firn only warns about. `homebrew-formula` (si#536) renders a Homebrew formula from a wheel.
    # `image-file` (si#552) copies one platform's file out of an image. `vsix-pack` (si#549) packages a VS
    # Code extension in the pinned node image. `homebrew-binary-formula` (si#1268) renders one for a native binary
    # from its release asset.
    # `editor-binary` (si#930) builds the firn editor's product binary over the aggregate project. `compile` (si#447)
    # takes the toolchains pinned by url and sha256 too since si#1233, which retired `native` (si#686). `msi` (si#547)
    # builds a Windows installer for one binary with the pinned WiX 3.14. `choco-pack` (si#530) packs a Chocolatey
    # package around that installer. `m2-library` (si#1272) writes the kernel's metamodel as a firn library jar.
    assert sorted(cat.namespace("build")) == ["acceptance-page", "choco-pack", "cli-reference", "cmake-files", "compile",
                                              "conan-cache", "documents", "dotnet-solution", "editor-binary", "fetch",
                                              "homebrew-binary-formula", "homebrew-formula", "image", "image-file", "library", "m2-library", "maven-pack", "model", "model-binary", "model-decorate", "model-projects",
                                              "msi", "nuget-config", "nuget-pack", "nuget-restore", "site", "vsix-pack"]
    # `release:tag` (#32) is the newest, and the odd one out in its own namespace: `artifact` and `image`
    # publish what a build produced and both read a manifest section, while `tag` publishes NOTHING - it
    # cuts the name the release is made under and pushes it, which is what makes the workflows run at
    # all. It reads no product data, which is why it is also PLACED (the assertion below walks for that).
    # `release:asset` is the newest, and it pairs with `artifact` rather than adding a category: both
    # publish what a build produced, one to a registry a pipeline pulls from and one to a page a person
    # downloads from. A product may declare either, both or neither.
    # `conan` and `nuget` (si#128/si#127) are the newest, and they are two different answers to one
    # question. NuGet is a registry GitHub actually serves, so `release:nuget` publishes to it. There is
    # no Conan registry in GitHub Packages at all, so `release:conan` is a TRANSPORT over the OCI
    # artifact `release:artifact` already knows how to move - an exact tag pulled and restored, with no
    # remote resolution.
    # si#329 added `maven`, the THIRD answer to that same question, and it lands on nuget's side rather
    # than conan's: GitHub does serve a Maven registry, so there is somewhere to publish to and a
    # transport would have been the weaker shape. What it adds beyond nuget is the read-back, because a
    # `gradle publish` with no publication configured exits 0 having uploaded nothing.
    # `open-vsx` (si#549) publishes a checked VS Code extension to Open VSX and reads the version back.
    # `pypi` and `pin-pr` (si#916) moved simplon's hand-written publish and pin steps into the kernel.
    assert sorted(cat.namespace("release")) == ["artifact", "asset", "check", "conan", "github-attach",
                                               "github-draft", "github-publish", "github-unpublished", "homebrew-tap", "image",
                                               "library", "maven", "notes", "nuget", "open-vsx", "pin-pr", "pypi", "tag"]


def test_an_unplaced_coordinate_reaches_the_generated_reference_and_a_placed_one_does_not():
    """#31 acceptance 1's second half. The reference is an OUTPUT, and a coordinate no product places
    reaches it through the closing "platform tasks this product has not placed" section - so the proof is
    the kernel's OWN manifest read against the kernel's own catalogue, not a fixture.

    IT USED TO NAME THE IMAGE PAIR, and si#200 took that example away by placing both of them here. The
    pair is still in the test, on the other side of the assertion: `unplaced` has to stop offering a
    coordinate the moment the product places it, or the reference would advertise a command the reader
    can already run. The NuGet pair replaces it as the unplaced example for a reason that will not expire
    - simplon is not a .NET product and will never publish a package to a NuGet feed."""
    from simplon.tasks import cliref

    root = ROOT
    cat = catalogue.load()
    mf = manifest.load(ownmanifest.TEXT, catalogue=cat)

    # act
    offered = dict(cliref.unplaced(mf, cat))

    # assert
    assert "build:nuget-config" in offered and "release:nuget" in offered
    assert "nuget.config" in offered["build:nuget-config"]
    assert "NuGet feed" in offered["release:nuget"]
    assert "build:image" not in offered and "release:image" not in offered


# --- placing a catalogue coordinate ---------------------------------------------------------------------
#
# `import:` + a coordinate-keyed `commands:` entry was how a product reached the catalogue while manifests
# were flat. Both are gone with the flat form (si#33): a command names a coordinate directly with
# `command: "<namespace>:<name>"` and the merge does the rest, so the tests below are about the ONE
# remaining way in. What was tested about `import:` itself went with it; what was tested about the RULES
# (an unknown coordinate is loud, an override keeps the catalogue's body, a command has one declaration)
# is here, restated against the mechanism that survived.

def _loaded(text):
    return manifest.load(text, catalogue=catalogue.loads(_CATALOGUE))


def test_an_imported_task_lands_in_the_group_its_namespace_names():
    # arrange: a product places a task without restating anything else about it
    text = """
words: 2
ci:
  vcs:
    tasks:
      commit: { command: "vcs:commit" }
      push: { command: "vcs:push" }
"""

    # act
    mf = _loaded(text)

    # assert
    assert mf.groups == {"vcs": ("commit", "push")}
    assert mf.spec_for("vcs", "commit").impl == "simplon.test_impls:no_context"


def test_an_imported_task_can_be_placed_into_a_group_of_the_products_choosing():
    # arrange: netctl wants the vcs verbs under `git`
    text = """
words: 2
ci:
  git:
    tasks:
      commit: { command: "vcs:commit" }
"""

    # act / assert
    assert _loaded(text).groups == {"git": ("commit",)}


def test_an_override_wins_over_the_catalogues_own_declaration():
    # arrange: an entry without `impl:` defines nothing and overrides what the catalogue declared
    text = """
words: 2
suites: { runs: [{ name: gate, suite: tests/system, junit: s.xml, results: clear }] }
ci:
  test:
    tasks:
      gate: { command: "test:suite", level: system, type: functional, help: "SYSTEM gate." }
"""

    # act
    spec = _loaded(text).spec_for("test", "gate")

    # assert: the product's wording, the catalogue's body and its other flags
    assert spec.help == "SYSTEM gate."
    assert spec.impl == "simplon.test_impls:gradle"
    assert spec.passthrough_args is True


def test_an_override_that_resolves_to_no_imported_coordinate_is_rejected():
    # arrange: a silent no-op here is exactly the failure `impl:` already has - a command that quietly
    # is not there
    text = """
words: 2
ci:
  git:
    tasks:
      comit: { command: "vcs:comit" }
"""

    # act / assert
    with pytest.raises(ValueError, match="comit"):
        _loaded(text)


def test_a_coordinate_from_a_namespace_the_catalogue_does_not_carry_is_rejected():
    # arrange: the catalogue IS the coordinate space, so a name it never declared is a typo - and a typo
    # that loads clean is a command that quietly is not there
    text = """
words: 2
ci:
  build:
    tasks:
      site: { command: "build:site" }
"""

    # act / assert
    with pytest.raises(ValueError, match="build:site"):
        _loaded(text)


def test_a_products_own_definition_needs_no_catalogue_and_keeps_its_key_as_the_command_name():
    # arrange
    text = """
words: 2
commands:
  disk-guard: { impl: "simplon.test_impls:nullary", help: "Guard the disk." }

support:
  tasks:
    disk-guard: { command: "disk-guard" }
"""

    # act
    mf = manifest.load(text)

    # assert
    assert mf.groups == {"support": ("disk-guard",)}


def test_a_definition_keyed_by_a_coordinate_is_rejected():
    # arrange: a coordinate is what the CATALOGUE assigns; a product minting one would make two sources
    # of the same namespace
    text = """
words: 2
commands:
  vcs:disk-guard:
    impl: "simplon.test_impls:nullary"
    help: "Guard the disk."
    group: support
"""

    # act / assert
    with pytest.raises(ValueError, match="coordinate"):
        manifest.load(text)


def test_imported_tasks_are_validated_by_every_rule_a_declared_command_is():
    # arrange: expansion happens BEFORE validation, which is the point of expanding there - an imported
    # command with no help is as broken as a declared one with no help
    text = """
words: 2
ci:
  git:
    tasks:
      commit: { command: "vcs:commit", help: "" }
"""

    # act / assert
    with pytest.raises(ValueError, match="help"):
        _loaded(text)


def test_a_manifest_with_neither_section_is_untouched_by_the_expansion():
    # arrange: this is what lets a product adopt the mechanism one command at a time
    text = """
words: 2
commands:
  commit: { impl: "simplon.test_impls:no_context", help: "Commit." }

ci:
  git:
    tasks:
      commit: { command: "commit" }
"""

    # act / assert
    assert manifest.load(text).groups == {"git": ("commit",)}


def test_naming_a_coordinate_without_a_catalogue_is_a_manifest_error_not_an_attribute_error():
    # arrange: the expansion used to reach `catalogue.namespace(...)` on None and die deep inside itself,
    # which reads as a broken loader rather than as the caller mistake it is. The colon is what says
    # "the platform's", so with no platform passed in there is nothing that could answer.
    text = """
words: 2
support:
  groups:
    git:
      tasks:
        commit: { command: "vcs:commit" }
"""

    # act / assert
    with pytest.raises(ValueError, match="platform catalogue"):
        manifest.load(text)


def test_a_products_own_body_left_behind_by_a_coordinate_placement_is_named():
    """The loss si#53 pinned as a characterisation, now NAMED (si#81).

    THE HISTORY, because the assertion below is the third state of this test and the middle one is the
    interesting one. Until si#53 this was a load error: `check_every_task_is_used` refused a `commands:`
    entry no command instantiated. si#53 struck that rule - it was the one expression rule the kernel
    did not apply to itself, and it forbade a product what the kernel does throughout its own catalogue:
    treating a catalogue as an OFFER. The case below is what the deletion cost, and it was pinned here
    as a characterisation of the SILENCE rather than deleted with the rule.

    si#81 is the narrower diagnosis: the product's own body stands beside a command OF THE SAME NAME
    that runs the catalogue's `vcs:commit`, so the name is taken and the body written here is dead in
    the tree. That is a half-finished move, never an offer - and the offer stays legal, which is the
    assertion in `test_a_declared_task_no_command_places_is_accepted` and in the sibling below.
    """
    # arrange: the product's own `commit` beside a command that places the catalogue's `vcs:commit`
    text = """
words: 2
commands:
  commit: { impl: "simplon.test_impls:nullary", help: "The product's own commit." }

ci:
  git:
    tasks:
      commit: { command: "vcs:commit" }
"""

    # act / assert: it is refused, and the message names the dead body rather than only the rule
    with pytest.raises(ValueError) as exc:
        _loaded(text)
    assert "command 'commit' is declared under `commands:` and instantiated by no task" in str(exc.value)
    assert "simplon.test_impls:nullary" in str(exc.value)
    assert "simplon.test_impls:no_context" in str(exc.value)


def test_a_products_own_definition_landing_on_an_existing_groups_entry_is_named():
    """The same loss, seen from the other side: two product tasks, one command, and the one the command
    does not name used to be dropped without a word. Named by the same diagnosis (si#81)."""
    # arrange
    text = """
words: 2
commands:
  disk-guard: { impl: "simplon.test_impls:nullary", help: "Guard the disk." }
  support-disk-guard:
    impl: "simplon.test_impls:no_context"
    help: "Guard it differently."

support:
  tasks:
    disk-guard: { command: "support-disk-guard" }
"""

    # act / assert
    with pytest.raises(ValueError) as exc:
        manifest.load(text)
    assert "command 'disk-guard' is declared under `commands:` and instantiated by no task" in str(exc.value)
    assert "simplon.test_impls:nullary" in str(exc.value)


def test_a_declared_task_whose_name_no_command_took_is_an_offer_and_still_loads():
    """The other half of si#81, and the half that decides whether the rule is narrow or merely renamed.

    An unplaced task whose name NOTHING has taken is exactly what si#53 made legal, and the diagnosis
    above must not reach it. Stated here, next to the two cases it borders on, because a refusal is only
    as narrow as the assertion that holds its edge - `test_a_declared_task_no_command_places_is_accepted`
    holds the same edge without a catalogue, and a rule broad enough to catch an offer has to break both.
    """
    # arrange: `push` is declared and placed nowhere; no command anywhere is called `push`
    text = """
words: 2
commands:
  commit: { impl: "simplon.test_impls:nullary", help: "The product's own commit." }
  push: { impl: "simplon.test_impls:no_context", help: "Declared and not placed - an offer." }

ci:
  git:
    tasks:
      commit: { command: "commit" }
"""

    # act
    loaded = _loaded(text)

    # assert: it loads, the placed task runs the product's body, and the offer simply is not a command
    assert loaded.groups == {"git": ("commit",)}
    assert loaded.tasks["git"]["commit"].impl == "simplon.test_impls:nullary"
    assert "push" not in loaded.tasks["git"]


# --- the catalogue owns the tree's SHAPE (netctl#1444, spec step 7) -------------------------------------

_SHAPED = """
taxonomy:
  ci:
    transparent: true
    groups:
      build:   { help: "Produce the artefacts." }
  cd:
    transparent: true
    env_first: true
    groups:
      deploy:  { help: "Put them somewhere." }
  support:
    help: "Host upkeep."
    groups:
      git: { help: "Version control." }
commands:
  vcs:push: { impl: "simplon.test_impls:nullary", help: "Push." }
"""


def test_a_product_contributes_members_to_a_group_the_catalogue_shapes():
    # arrange: THE point of the catalogue owning the loop. The product's bare `groups:` key carries the
    # group's MEMBERS; it is not a second declaration of the group, and treating it as one made "the
    # platform owns the tree" unimplementable.
    text = """
words: 2
commands:
  compile: { impl: "simplon.test_impls:nullary", help: "Compile." }

ci:
  build:
    tasks:
      compile: { command: "compile" }
"""

    # act
    mf = manifest.load(text, catalogue=catalogue.loads(_SHAPED))

    # assert
    assert mf.tree["build"].tasks == ("compile",)
    assert mf.groups["build"] == ("compile",)


def test_a_product_may_not_shape_the_tree_at_all_once_the_catalogue_does():
    # arrange: the `taxonomy:` block is the loophole in the lock below - a product that may declare its
    # own shape can declare any group and then satisfy a check that asks "is it in SOME taxonomy". So
    # once the catalogue shapes the loop, the product's block is refused outright rather than merged.
    # This case used to be allowed as a "contradiction" only when the two files named the SAME group.
    text = """
words: 2
taxonomy:
  build: { help: "The product's own idea of build." }
commands:
  compile: { impl: "simplon.test_impls:nullary", help: "Compile." }

ci:
  build:
    tasks:
      compile: { command: "compile" }
"""

    # act / assert
    with pytest.raises(ValueError, match="taxonomy"):
        manifest.load(text, catalogue=catalogue.loads(_SHAPED))


def test_env_gating_comes_with_the_shape_so_the_product_need_not_restate_it():
    # arrange: env-first is part of a group's shape, so a product contributing members to `deploy` must
    # not have to list it in `env_groups:` as well - that would be the shape stated twice, in two files.
    text = """
words: 2
commands:
  up: { impl: "simplon.test_impls:nullary", help: "Bring it up." }

cd:
  deploy:
    tasks:
      up: { command: "up" }
"""

    # act
    mf = manifest.load(text, catalogue=catalogue.loads(_SHAPED))

    # assert
    assert mf.tree["deploy"].env_first is True
    assert mf.taxonomy().group_requires_env("deploy") is True


def test_a_group_the_catalogue_does_not_declare_is_rejected(): 
    # arrange: the lock (netctl#1462). A product used to be able to invent a top-level group out of thin
    # air, which left the catalogue owning a group's SHAPE but not its EXISTENCE - and that is most of
    # the value gone. The point of hoisting the taxonomy onto the platform is that every *ctl product
    # runs the SAME loop under the SAME group names, so the general tasks sit in the same place
    # everywhere. A product that can put `lint` next to `test` has the drift back.
    text = """
words: 2
commands:
  thing: { impl: "simplon.test_impls:nullary", help: "Do the thing." }

ci:
  bespoke:
    tasks:
      thing: { command: "thing" }
"""

    # act / assert: the message has to name the way out, because "not allowed" alone leaves an author
    # with a legitimate new group nowhere to go - the way out is the catalogue's `groups:`, where every
    # product gets it.
    with pytest.raises(ValueError, match="bespoke") as exc:
        manifest.load(text, catalogue=catalogue.loads(_SHAPED))
    assert "`groups:`" in str(exc.value)


def test_a_product_adds_a_task_the_catalogue_never_heard_of_to_a_platform_group():
    # arrange: the freedom the lock must NOT touch. Groups are fixed; TASKS are the product's own. This
    # command exists in no catalogue at all - it is netctl's `wireguard-guard` case, a product-specific
    # body in a platform group.
    text = """
words: 2
commands:
  something-only-this-product-has:
    impl: "simplon.test_impls:nullary"
    help: "Very specific."

ci:
  build:
    tasks:
      something-only-this-product-has: { command: "something-only-this-product-has" }
"""

    # act
    mf = manifest.load(text, catalogue=catalogue.loads(_SHAPED))

    # assert
    assert mf.tree["build"].tasks == ("something-only-this-product-has",)


def test_a_nested_group_the_catalogue_declares_is_reachable_by_its_dotted_path():
    # arrange: the lock is on TOP-LEVEL keys; a dotted key names members of a node the catalogue already
    # built, and has always been validated against the tree separately. Asserted here so a future
    # tightening of the lock cannot quietly take `support.git` with it.
    text = """
words: 2
commands:
  push: { impl: "simplon.test_impls:nullary", help: "Push." }

support:
  groups:
    git:
      tasks:
        push: { command: "push" }
"""

    # act
    mf = manifest.load(text, catalogue=catalogue.loads(_SHAPED))

    # assert
    assert mf.tree["support"].groups["git"].tasks == ("push",)


def test_without_a_catalogue_taxonomy_a_product_still_owns_its_own_tree():
    # arrange: the lock is conditional on the catalogue actually shaping something. A product on a
    # catalogue that offers only tasks - and every pure-parse fixture, which loads with no catalogue at
    # all - keeps the freedom it has today, which is what lets a product adopt the shape in its own time.
    tasks_only = """
words: 2
commands:
  vcs:push: { impl: "simplon.test_impls:nullary", help: "Push." }
"""
    text = """
words: 2
commands:
  thing: { impl: "simplon.test_impls:nullary", help: "Do the thing." }

ci:
  bespoke:
    tasks:
      thing: { command: "thing" }
"""

    # act
    mf = manifest.load(text, catalogue=catalogue.loads(tasks_only))

    # assert
    assert sorted(mf.tree) == ["bespoke"]


def test_a_catalogue_taxonomy_that_is_not_a_mapping_is_rejected():
    # arrange: a list here would silently shape nothing at all
    with pytest.raises(ValueError, match="taxonomy"):
        catalogue.loads("taxonomy: [build, test]\ncommands: {}\n")


def _placed_tasks(groups: dict) -> set[str]:
    """Every coordinate placed anywhere in a group tree, however deeply nested - `commands` at THIS level
    plus whatever `groups` nests below it."""
    placed: set[str] = set()
    for node in groups.values():
        placed |= {spec["command"] for spec in (node.get("tasks") or {}).values()}
        placed |= _placed_tasks(node.get("groups") or {})
    return placed


def test_the_shipped_catalogue_places_the_general_commands_and_nothing_that_needs_product_data():
    # arrange: the real catalogue.yaml, not a fixture - this is the assertion that the platform's own
    # data obeys the rule the platform enforces
    cat = catalogue.load()

    # act: walk the WHOLE tree, not just support.git and tasks - the mistake this guards against would
    # realistically place a product-data task under a group this narrower walk never inspected (e.g.
    # `test:suite` under `test:`), and a two-branch walk would stay green while that happened
    git = cat.groups["support"]["groups"]["git"]["tasks"]
    tasks = cat.groups["support"]["groups"]["tasks"]["tasks"]
    placed = _placed_tasks(cat.groups)

    # assert
    assert set(git) == {"commit", "push", "prune-branches", "clean", "auth-scopes"}
    assert set(tasks) == {"catalogue", "generate"}
    # `support:install` and `vcs:auth-scopes` are placed for the same reason the git verbs are: both
    # read nothing from a product manifest - one drives the tool gates, the other the gh token.
    # `release:tag` is NOT here, and that is the placement rule doing its work (#39). Placing a command
    # gives it to every product that adopts the manifest's tree form, and it cannot be declined - so what
    # is placed has to be useful in EVERY product, not merely harmless in most. `release:tag` publishes:
    # it cuts a tag and pushes it, the damage of a misfire is public and irreversible, and a product with
    # no tag-triggered workflow has nothing waiting for it. It stays OFFERED; a product that releases by
    # tag declares it in one line, which is what simplon itself does.
    #
    # The old rationale, kept because it is still true of the ones that remain: the first PHASE command to
    # tag, the repo root and the remote's default branch are all it reads, so unlike its two neighbours
    # in the `release` namespace it cannot die on its first line in a product that declared nothing.
    #
    # `support:completion` joins them (si#58), and by the same test rather than by exception: it reads no
    # manifest section - the command tree it writes out is the one every manifest already has - it
    # publishes nothing and it touches only the product's own root. What settles it is what the thing IS:
    # a completion that has to be asked for is a completion nobody has, because the way somebody would
    # discover it is by pressing TAB, and that is precisely what does not work yet. `tasks:generate` is
    # the standing precedent for the write - placed, and writing a generated file at a kernel-chosen path.
    # `support:migrate` (si#344) joins by the same test: it reads no section a product might lack, it
    # publishes nothing and it touches only the product's own manifest.
    # `support:model` (si#346) joins by the same test: it reads the manifest every product has, validated
    # by the loader that already ran, publishes nothing and writes one file under the output root.
    # `support:claude-plugins` (si#525) joins once it needed no section: without the `claude` toolchain
    # it says Claude support is off and exits 0, and with it simplon's default is the whole declaration.
    # `support:claude-md` joins by the same argument: off without the toolchain, and it writes only the
    # product's own CLAUDE.md and .claude/settings.json.
    # `support:toolchain` (si#550) joins by the same bar: si#525 gave every product a `toolchains:` list,
    # and this is the command that adds to it. It writes only the product's own manifest.
    # `vcs:clean` (si#714) joins beside the other git verbs: it needs nothing but the repository root, and
    # without `--force` it only lists.
    # `support:launchers` (si#690) beside `support:completion`: it reads only the product's own launchers.
    # `support:workflows` (si#867) is the ONE placed coordinate that does not meet this bar: without a
    # `workflows:` section it refuses, naming the section. Marco placed it anyway (2026-11-22), because a
    # product that has to name a command to get its workflows is a product doing something (si#788 spec,
    # section 9), and si#858 turns the missing section into the derived case.
    # `vcs:submodules` was here until si#1387: most products have no submodule, and a command for nothing.
    # `support:firn-editor` (si#930) was here until si#1061: a product without firn had a command for nothing.
    # `runner:disk-preflight` and `runner:disk-cleanup` (si#1437): a generated job on a machine that outlives it calls
    # both, and they need no privilege and no product data. The docker probe beside them the same way, in the jobs of a
    # product whose CI names an image.
    # `test:report` (si#450) has product data to need, a test, and the loader takes it back where there is none
    # (`test_placed_report.py`).
    # `test:layout` (si#1482): every product's tree is held to the directory template, with no data but the tree.
    assert placed == {"test:report", "test:layout", "runner:disk-preflight", "runner:disk-cleanup", "runner:docker-preflight", "vcs:commit", "vcs:push", "vcs:prune-branches", "vcs:clean",
                      "vcs:auth-scopes", "support:install", "support:completion", "support:migrate",
                      "support:model", "support:model-show", "support:model-migrate",
                      "support:claude-plugins", "support:claude-md", "support:toolchain",
                      "support:workflows", "support:sources", "support:layout", "support:launchers",
                      "tasks:catalogue", "tasks:generate"}
    # `release` is DECLARED and holds nothing. The group exists so a product can place its own release
    # commands into it - the rule that a coordinate opening with a phase name belongs to that phase is
    # unchanged - but the kernel places none of its own there (#39): a command that publishes has to be
    # asked for, not handed out.
    release = cat.groups["ci"]["groups"]["release"]
    assert "commands" not in release
    assert release["help"]


def test_the_shipped_gate_task_documents_name_while_every_real_instantiation_pins_it():
    # arrange: catalogue.yaml's `test:suite` declares `params: { name: ... }` to document the option for a
    # caller that leaves it unpinned, while netctl's two real commands each pin `name` with `with:`. The
    # question this proves an answer to (netctl#1469 vocabulary review, item F5): `treeform.resolve` only
    # rejects a COMMAND's OWN `params:` for a key it also pins - never the TEMPLATE's - so a task
    # documents a parameter once and every pinning instance still resolves clean.
    cat = catalogue.load()
    text = """
words: 2
suites:
  runs:
    - { name: system, level: system, suite: tests/system, junit: s.xml, results: clear }
    - { name: acceptance-dataplane, level: acceptance, suite: tests/acceptance, junit: a.xml, results: clear }
ci:
  test:
    tasks:
      system:              { command: "test:suite", type: functional, with: { name: system } }
      acceptance-dataplane: { command: "test:suite", type: functional, with: { name: acceptance-dataplane } }
"""

    # act
    mf = manifest.load(text, catalogue=cat, validate_with=True)

    # assert: both resolve, each keeps its own pin, and `name` renders as a stray option for neither
    system = mf.spec_for("test", "system")
    dataplane = mf.spec_for("test", "acceptance-dataplane")
    # (si#447: the template's `binary` port parameter is documented too and pinned by neither, so it stays; what only a suite
    # over directories takes is not offered, si#450)
    assert system.with_ == {"name": "system"} and set(system.params) - set(testlevels.left_out(system)) == {"binary"}
    assert dataplane.with_ == {"name": "acceptance-dataplane"} and "name" not in dataplane.params


def test_the_shipped_catalogue_declares_the_whole_ci_cd_loop():
    # arrange
    cat = catalogue.load()

    # act: the groups as the command line sees them, the transparent `ci`/`cd` folded away (si#344)
    visible = treeform.elide_transparent(cat.groups)[0]

    # assert: the shape every *ctl product inherits, and the two env-first groups - env-first because
    # they stand under `cd`, which says it once for both
    assert set(visible) == {"build", "test", "release", "deploy", "monitor", "support"}
    assert set(visible["support"]["groups"]) == {"git", "tasks", "manifest", "model", "claude", "github", "firn",
                                                  "runner"}
    assert visible["deploy"]["env_first"] is True
    assert visible["monitor"]["env_first"] is True


# --- the kernel's command tree (netctl#1469) -----------------------------------------------------------

def test_the_catalogue_carries_the_command_tree_it_declares():
    # arrange: a catalogue that declares a group with a command in it
    text = """
    words: 2
    commands:
      vcs:commit: { impl: simplon.tasks.vcs:commit, help: "commit." }
    groups:
      support:
        help: "Host tooling."
        groups:
          git:
            help: "Version-control helpers."
            tasks:
              commit: { command: "vcs:commit" }
    """

    # act
    cat = catalogue.loads(textwrap.dedent(text))

    # assert
    assert cat.groups["support"]["groups"]["git"]["tasks"]["commit"] == {"command": "vcs:commit"}


def test_a_catalogue_without_a_groups_block_carries_an_empty_tree():
    # arrange: the shape every catalogue had before netctl#1469
    text = 'words: 2\ncommands:\n  vcs:commit: { impl: simplon.tasks.vcs:commit, help: "commit." }\n'

    # act
    cat = catalogue.loads(text)

    # assert
    assert cat.groups == {}


def test_a_groups_block_that_is_not_a_mapping_is_rejected():
    # arrange
    text = 'words: 2\ncommands:\n  vcs:commit: { impl: a:b, help: "h." }\ngroups: [build, test]\n'

    # act / assert
    with pytest.raises(ValueError, match="catalogue 'groups' must be a mapping"):
        catalogue.loads(text)


def test_a_product_still_cannot_invent_a_group_after_the_tree_moved():
    # arrange: the netctl#1462 lock, now reading the tree instead of the deleted `taxonomy:` block. Not
    # a hypothetical - Plan 1 Task 7 removed the block the lock used to read.
    cat = catalogue.loads(textwrap.dedent("""
        words: 2
        commands:
          vcs:push: { impl: simplon.tasks.vcs:push, help: "push it." }
        groups:
          ci:
            transparent: true
            groups:
              build: { help: "Produce the artefacts." }
    """))
    text = textwrap.dedent("""
        product: demo
        words: 2
        commands:
          yeehaw: { impl: "demo.cli:yeehaw", help: "ride." }

        ci:
          wildwest:
            tasks:
              yeehaw: { command: "yeehaw" }
    """)

    # act / assert
    with pytest.raises(ValueError,
                       match="`ci: wildwest:` names a group the platform's tree does not declare"):
        manifest.load(text, catalogue=cat)


# --- si#267: the catalogue says what a machine may run unwatched --------------------------------------


def test_every_catalogue_task_says_whether_a_machine_may_run_it_unwatched():
    """The census argument, applied to a bit instead of to a count.

    A derivation that reads this flag is only as good as the population that carries it, and a task
    added without one would not fail here - it would fail in a product's pipeline, months later, as a
    refusal naming a coordinate whose owner has moved on. The flag is declared in the catalogue rather
    than by each product precisely so that it is declared ONCE, and this test is what keeps "once" from
    becoming "once, for the ones somebody remembered".
    """
    cat = catalogue.load()

    silent = sorted(name for name, spec in cat.commands.items() if spec.get("unattended") is None)

    assert not silent, (f"these catalogue tasks do not say whether a pipeline may run them with nobody "
                        f"watching: {', '.join(silent)}. Declare `unattended:` on each - true if it "
                        f"runs to a verdict on its own, false if it needs a person")


def test_the_catalogue_tasks_that_need_a_person_are_the_walk_and_the_dev_servers():
    """The measurement behind si#267's flag, pinned rather than described.

    Every catalogue body was walked transitively for a construct that asks a person - input(), getpass,
    a typer or click prompt - and exactly one reaches any: the acceptance walk. That ratio is the case for
    a DERIVATION: a kernel that had to be told about each command individually would be a template with
    holes, which is the shape the ticket rejected. If this set moves, the derivation's premise has moved
    with it.

    si#921 moved it by one, for the other half of the flag's question: `deploy:dev-servers` asks nothing,
    but it never runs to a verdict on its own - it serves until somebody presses Ctrl-C - so a pipeline
    that ran it would hang.
    """
    cat = catalogue.load()

    attended = sorted(name for name, spec in cat.commands.items() if spec.get("unattended") is False)

    assert attended == ["deploy:dev-servers", "test:walk"]


# --- si#1120: a `params:` entry and the body's signature say the same names -----------------------------

# Parameters left without an entry on purpose: coordinate -> (parameters, reason).
UNDOCUMENTED = {
    "toolchain:run": ({"argv", "caches", "env", "image", "workdir"},
                      "they define the command and are pinned in its `with:`; help would offer them as options"),
}


def _placed_params(groups: dict, coordinate: str) -> list[set[str]]:
    """The `params:` names of each placement of `coordinate` in the catalogue's own tree."""
    found = []
    for node in groups.values():
        found += [set(spec.get("params") or {}) for spec in (node.get("tasks") or {}).values()
                  if spec["command"] == coordinate]
        found += _placed_params(node.get("groups") or {}, coordinate)
    return found


def test_every_catalogue_param_names_a_body_parameter_and_every_body_parameter_has_an_entry():
    """An entry is presentation only, so one that names nothing loses its help text and nothing else says so.
    `signatures.bindable` leaves out what the kernel supplies (the context) and `*args`/`**kwargs`.
    An entry counts on the task, or on every placement the catalogue itself makes."""
    cat = catalogue.load()
    unknown, missing = {}, {}

    for coordinate, spec in cat.commands.items():
        # The class's `run`, as the CLI resolves it: `impl` names a Task class, whose own signature is empty.
        body = work.command_class(spec["impl"], coordinate, where=coordinate)().run
        takes = {param.name for param in signatures.bindable(body)}
        own, placed = set(spec.get("params") or {}), _placed_params(cat.groups, coordinate)
        if stray := own.union(*placed) - takes:
            unknown[coordinate] = stray
        if bare := takes - own - (set.intersection(*placed) if placed else set()):
            missing[coordinate] = bare

    assert not unknown, f"`params:` entries that name no parameter of the task's body: {unknown}"
    exempt = {coordinate: names for coordinate, (names, _) in UNDOCUMENTED.items()}
    assert missing == exempt, (
        "body parameters without a `params:` entry (left) are not the ones UNDOCUMENTED names (right): add the help "
        "in src/firn/model/simplon/catalogue/tasks.firn, or delete the exemption that is no longer needed")


def test_the_kernels_catalogue_offers_the_model_kinds_each_reaching_artifact():
    # arrange / act
    kinds = catalogue.load().kinds

    # assert: one root, and every refines chain ends there (spec B.2)
    assert [k for k, parent in kinds.items() if not parent] == ["artifact"]
    for kind in kinds:
        seen, at = set(), kind
        while kinds[at]:
            assert at not in seen
            seen.add(at)
            at = kinds[at]
        assert at == "artifact"
    assert kinds["site"] == "directory" and kinds["test-result"] == "artifact"


def test_a_catalogue_without_kinds_still_loads_with_none():
    # arrange: every stub catalogue the suite builds through loads() carries no kinds
    text = "words: 2\ncommands:\n  a:b: { impl: m:f }\n"

    # act / assert
    assert catalogue.loads(text).kinds == {}


@pytest.mark.parametrize("text, fragment", [
    ("kinds:\ncommands:\n  a:b: { impl: m:f }\n", "'kinds' is declared but empty"),
    ("kinds: [image]\ncommands:\n  a:b: { impl: m:f }\n", "'kinds' must be a mapping"),
    ("kinds:\n  artifact: {}\n  image: { refines: nope }\ncommands:\n  a:b: { impl: m:f }\n",
     "kind 'image' refines 'nope', which the catalogue does not declare"),
    ("kinds:\n  artifact: {}\n  image: { refines: [artifact, artifact] }\ncommands:\n  a:b: { impl: m:f }\n",
     "kind 'image' must refine exactly one kind"),
    ("kinds:\n  a: { refines: b }\n  b: { refines: a }\ncommands:\n  a:b: { impl: m:f }\n",
     "refines in a circle"),
    ("kinds:\n  artifact: {}\n  other: {}\ncommands:\n  a:b: { impl: m:f }\n",
     "exactly one root kind"),
    # A kind's declaration is a mapping; a scalar or a list crashed with AttributeError (B1 final review).
    ("kinds:\n  artifact: foo\ncommands:\n  a:b: { impl: m:f }\n",
     "catalogue kind 'artifact' must be a mapping, got 'foo'"),
    ("kinds:\n  artifact: [refines, x]\ncommands:\n  a:b: { impl: m:f }\n",
     "catalogue kind 'artifact' must be a mapping, got ['refines', 'x']"),
])
def test_a_broken_kinds_section_is_refused_with_the_place(text, fragment):
    # act / assert
    with pytest.raises(ValueError, match=re.escape(fragment)):
        catalogue.loads(text)


def test_a_catalogue_file_that_lost_its_tasks_is_refused(tmp_path):
    # arrange: what firn v0.1.0 leaves when a region marker goes missing (measured 2026-10-12)
    path = tmp_path / "catalogue.yaml"
    path.write_text("kinds:\n  artifact: {}\n", encoding="utf-8")

    # act / assert: before, this loaded as a catalogue offering nothing
    with pytest.raises(ValueError, match="declares no commands") as err:
        catalogue.load(path)
    assert str(path) in str(err.value)


def test_a_group_only_text_through_loads_still_loads_with_no_tasks():
    # arrange: the refusal guards the shipped FILE; group-only stubs built through loads() are legitimate
    text = "kinds:\n  artifact: {}\n"

    # act / assert
    assert catalogue.loads(text).commands == {}
