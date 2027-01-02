"""The load-time refusals, counted and sorted by what they cost a product (si#48).

WHY THIS EXISTS. The owner's objection is not about any one rule, it is about the SUM: "we must be
careful not to build so many rules into Simplon that flexibility is restricted too far." Every refusal
in the kernel had a measured cause when it landed. Nobody had ever added them up, and nothing went red
when one more arrived. This module is the thing that goes red.

WHAT IT IS NOT. It changes no refusal and judges none of them individually. It is a census: every
load-time refusal a product manifest can trip, sorted into the kinds `CLAUDE.md` names, with the count
per kind published on the website and derived from here.

WHY THE POPULATION IS DERIVED AND NOT LISTED, AND WHAT IT COST TO LEARN THAT TWICE. The mechanism was
always meant to be: a refusal added tomorrow is in the population the moment it is written, has no entry
in `CENSUS`, and `test_every_load_time_refusal_is_classified` goes red naming it. What was NOT derived was
which modules to look in. That was a tuple of three paths, typed.

    si#48's opening number, 61, was `grep -c 'raise ValueError'` over the loader's two modules, and six
    of those are not refusals a product trips: five are methods on `Manifest`/`PlanNode` that run when a
    plan is built or a command is run, and one is `_validation_message`'s funnel, which re-raises what
    the model already raised.

    si#61 found the error the other way round: the population was two modules and there were three. The
    `suites:` section is refused in `tasks/testrun.py`, on the manifest's content alone, before any tool -
    sixteen refusals outside a census whose whole job is that the sum cannot grow quietly. The repair was
    to add a third path to the tuple.

    si#53 stopped repairing the list and derived it. The definition is in the block on `LOADER_ENTRY`
    below; the short form is that a manifest enters this kernel at two seams and the population is
    everything raised on the way from either of them to a decision, with no tool consulted in between
    (since si#1010 the walk also starts where a workflow or a task module is generated, `GENERATION_ENTRIES`).
    That found SIX more modules: `nexusproxy`, `tasks/claudeplugins.py`, `tasks/image.py`,
    `tasks/site.py`, `workflowgen`, and `docker.pinned_image` reached from `site.declared`.

The derivation is trusted because it agrees with numbers other people measured by hand: `treeform.py`
exactly, `manifest.py` exactly once the funnel is dropped, and `testrun.declared`'s closure is exactly
si#61's sixteen. A walk that reproduces three independent hand counts and then finds six more modules is
measuring something; one that only found more would be guessing.

The `NOT_LOAD_TIME` class list this docstring used to describe is GONE and its absence is the evidence:
`Manifest`, `PlanNode` and `Suites` still have methods that raise, and no rule has to remember to exclude
them, because nothing reaches them from either seam. One exclusion is left, a refusal that says an earlier
one again (next paragraph), and `test_a_refusal_that_only_says_an_earlier_one_again_is_not_counted` names them.

A REFUSAL RAISED IN AN `except` IS ONE OF TWO THINGS, TOLD APART BY A RULE AND NOT BY A LIST (si#1303). It SAYS
AGAIN what was already refused when the handler catches a refusal and the `try` can raise one (`_says_again`):
that refusal has its own site, so the second saying is not counted. Everything else is a DIAGNOSIS OF ITS OWN
that starts from a foreign exception (`int()`, `re.compile`, a YAML parser), and it stands where any refusal
stands: in the population when the walk reaches it, in class B when its `try` is decided on a `with:` value
alone, in neither when a tool, the disk or the network raised (a run-time verdict). Until si#1303 the first
kind was one typed name, the funnel's, which missed `cipipeline._reports` (testrun's refusal with the asker's
name in front, counted twice), and class B dropped every `except`, which hid `denylist`'s unreadable `allow`.
KNOWN LIMIT: the rule reads the types and the calls, not which statement of a `try` raised, so a `try` that
holds both `int(x)` and a kernel refusal under one `except ValueError` counts as said again. Nor does it compare
the type raised with the type caught, and it follows calls transitively, so any refusal anywhere below the `try`
is enough. In the population `test_a_refusal_that_only_says_an_earlier_one_again_is_not_counted` watches this: it
names every dropped site. ON THE `with:` SIDE NOTHING WATCHES IT: a diagnosis lost there is merely not printed.
"Has its own site" means the first saying is written somewhere in the kernel, not that this census counts it: it
may be a run-time verdict, or stand in a module class B does not follow into.
TWO SHAPES IT DOES NOT SEE: `raise _helper(x)`, where the helper RETURNS the exception (no refusal type is named at
the raise, in an `except` or out of one), and a `with:` refusal raised in a helper the handler CALLS (it is judged
in the helper, where no `except` is around it).

si#1313 ADDED A FOURTH STARTING POINT, A RAW VALUE CARRIED ON A FIELD (`_carried`). `environments.parse_data` keeps
`servers:` as written on `Environment.servers`, and `devservers.parse_servers` rules on it later, in a function no
seam hands the document to: fifteen refusals outside the count. The rule: a field typed `object` or `Any` says
that nobody has read its value yet, so whoever is handed `x.<field>` is the one that reads it.
What it does not see: a field with a TYPE (`Environment.carrier`, `.container`) was read when it was built, and a task
body that later refuses because it is empty or absent (`portainer._target_for`,
`dockercontainer._container`, `deploy._portainer_target`, `carrier._token`, `image._release_archive`) is not counted, nor is one that tests the raw field itself (`devservers.dev_servers` on
an environment without `servers:`). Following those needs the type of every receiver, so the gap
stays (Marco, 2026-12-23). It reopens when a new refusal joins it unnoticed.
A refusal whose condition reads `os.environ` is the environment's and not the manifest's, so it is left out
(`_asks_the_environment`): the dev servers' refusal of the container route.

NOT COUNTED BY RULING, and named so nobody adds it back: `workflowgen._refuse_foreign_files` (si#858), the
refusal to overwrite a file at the derived ci.yml's path that this kernel did not generate. It is decided by
a file on disk, not by the manifest, so it is not a manifest decision with no tool consulted; the walk does
not reach `workflowgen.write` or `check` from either seam or from `render` (it is one call above it), and a key
for it would match nothing. Beside it, for
the same reason, `automerge.read_declined` (si#874): a hand-written trigger workflow's `name:` and `on:`, read
from its file under the product root (no file, a file outside the root, no workflow, no `name:`).
`workflows.assemble` (src/python/simplon/tasks/workflows.py) hands it in as a reader, so the walk from
`cipipeline.workflows` does not reach it;
`test_refusals_decided_on_disk_are_outside_the_population` holds that.

WHAT THE WALK CANNOT DO, said here rather than left to be discovered. A function that fetches the manifest
document and then reads it ITSELF, rather than handing it to a function, is one the walk cannot enter: the
reading and whatever follows are one body, and no static rule separates them. Which modules hold such a
function is COMPUTED (`_inline_readers`), and each is named in `READS_INLINE` with the reason - EXACTLY, so a
new one, or an entry that outlived its reading, turns `test_every_module_that_reads_the_manifest_is_accounted_for`
red. The population is derived; the handling of what it cannot walk is declared. That is the same division the
census makes everywhere else. This paragraph used to give their number, and it was stale the day si#928
measured it: a count about a set belongs to the code that computes the set.

si#928 MOVED THE TASK FRONTS INTO THE WALK (class A). Most of those inline readers were the front of a task
body - `ctx.manifest_data().get("artifacts")`, then the refusals about what it found - and none of their
refusals was counted. Each now hands the document to a named reader (`tasks.nuget._to_pack`,
`tasks.env._declared`, `adapters.tracker._destination`, the `artifactsection` shape), and the walk reaches
it; no message changed. Two widenings of the walk came with it, both measured to add nothing to the
population as it stood: a refusal is also `log.die(message)` and `log.error(message)` followed by a return
that is not `return 0` (`_own_raises`), because a reader refuses the way its module does; and a raise counts
for every kernel class that IS a ValueError (`_refusal_types`), because `TaskRefused` is one by design.
Two more changed what the walk sees. A hand-off through a local bound to the document
(`document = ctx.manifest_data()`, then `f(document)`) is a hand-off (`_handoffs_in`): it found `carrier`'s
two narrowings, reached from `tasks.deploy`. And "reads inline" is asked per FUNCTION, not per module: a
module that held one entry point used to be excused whole, which hid `tasks.image._archive_directory`.
What that still cannot see: a function that fetches the document, hands it on, and refuses on what came
BACK. si#928 found one, `tasks.workflowgen._rollout` (a stage naming no environment of the matrix `parse_data`
returned), and left it for its own ticket; si#1010 reaches it from the other side, because `render` calls it.

si#1010 ADDED A THIRD STARTING POINT, `GENERATION_ENTRIES` (`workflowgen.render`, `taskgen.render`). A workflow
and a product's task modules are rendered from the validated Manifest, which no seam hands on as the document,
so everything decided while rendering - the artifact hand-off, a step's `params:` against its command, the App
token step, the read-back, a command name with no Python identifier - stood outside the count. The callers of
the `render`s are computed (`_generation_callers`) and add only the foreign-file refusal above. Every
generator fed by the manifest is an entry (Marco, 2026-12-09).

CLASS B IS OUTSIDE THE POPULATION BY RULE. A task body takes its `with:` and `params:` values as arguments,
and a refusal decided on one of them is decided on the command's own declaration when the command runs. It
is not counted - and it is not dropped quietly either: `_decided_on_a_with_value` computes the set and
`test_refusals_decided_on_a_with_value_are_excluded_by_rule` prints it with its size (run it with `-s`).
Two expression-rule candidates si#928's measurement named sit in it, so they are weighed here, not in
CENSUS: homebrew's `shape: binary` (a shape this kernel does not build yet - no formula would be rendered,
so it would be a diagnosis), and a toolchain mount that covers the workdir (it hides the product tree the
command exists to run in, so a diagnosis too; it is decided inside `toolchain`, a module the derivation
does not follow into). Reopens if a `with:` value comes to be validated at load, through the task's
signature: then these are load-time refusals and belong in CENSUS.

ONE CLASS B EXPRESSION RULE IS WEIGHED HERE BY DECISION (si#1262, Marco 2026-12-19). `build:editor-binary`
runs `firn projects run binary --only editor`, and a firn older than v0.27.1 rejects `--only` with rc 2, the
rc of E535 too, so `tasks.firnaggregate.only_refusal` decides on the `image:` tag before a run, the way
`pin_refusal` decides the editor gate's (which holds a placed builder to the same floor): older than v0.27.1
is a diagnosis (the build would fail), and an image that is not `ghcr.io/marcozwyssig/firn-builder:vX.Y.Z`
(only a digest, another repository, a tag such as `latest`) is refused as "cannot tell" - an EXPRESSION
RULE, since such an image may carry `--only` and would have built. Its reach, measured over every reachable
manifest on 2026-12-19: zero violations; cleon-firn's manifest is the only one that places the task, at
`firn-builder:v0.28.1` (firn's own manifest builds its editor with its own `--only editor` step and does
not place the task). It is not in the printed class B set: its `if why:` reads a helper's answer, which
`_reads_only_handed` does not vouch for. `WEIGHED_OUTSIDE` holds the record and
`test_the_with_value_expression_rules_weighed_outside_the_walk_still_refuse` holds it to the code. Reopens
when a product places `build:editor-binary` with a digest-only or non-firn-builder image.

THE THREE KINDS, AND WHY ONLY TWO OF THEM PARTITION. `CLAUDE.md` names diagnosis, self-binding and
expression rule. Those are not three buckets of refusal sites, and its own examples say so: si#34 is
listed under BOTH self-binding and expression rule, and si#47 - the other self-binding example - is
an image pin in a task body - which si#53 measured to BE a load-time refusal after all, decided on a
manifest string with nothing running, so that half of the old reading is simply wrong. Self-binding is a
statement about a rule's REACH, not about what kind of thing it is. So the census partitions the sites into the two
kinds that do partition, by one question:

    would the refused manifest have produced a WORKING product, just a different one?

    yes -> EXPRESSION RULE. The product could have said this and meant it. This is the kind that costs
           flexibility, and the only kind that needs justifying.
    no  -> DIAGNOSIS. The declaration was broken, inert, or rendered nowhere. Refusing it takes nothing
           away, and without it the failure would be silent - which is the defect this repository
           spends most of its time hunting.

and then records, for each expression rule only, the third kind as its REACH: whether the kernel is
held to it too (`REACH_MERGED`), whether it is a statement about the seam between platform and product
where "the kernel too" means nothing (`REACH_SEAM`), or whether the kernel deliberately exempted itself
(`REACH_KERNEL_EXEMPT`).

THERE IS NO SELF-EXEMPTION LEFT, AND SINCE si#83 THAT IS MEASURED RATHER THAN LABELLED. There was one -
`check_every_task_is_used` - and si#53 struck it. The number si#48 published for it, 14 of the kernel's own
22 catalogue tasks, does NOT survive si#83: the rule's signature was `(flat, product_tasks)` and the loader
called it with exactly that, so the catalogue's coordinates were never handed to it and the exemption was
measured over a set the rule had never looked at. Right count, wrong population, for the fourth time in this
repository. `test_no_expression_rule_exempts_the_kernel_from_itself` still holds the zero over REACH, and
the block above `test_every_merged_reach_expression_rule_ruled_on_the_kernels_own_declarations` is what now
holds REACH itself against a run of the loader.

RED WHEN THERE IS NOTHING. Every helper here raises rather than returning an empty result for a missing
module, a missing heading or a missing table, and every count assertion is paired with the number of
things it ruled on - a census that classified nothing would otherwise pass exactly like one that
classified fifty-five.

AAA throughout.
"""
import ast
import builtins
import copy
import functools
import re
from typing import NamedTuple

import pytest

from simplon.manifest import catalogue as catalogue_mod

import ownmanifest
import sitepages
from conftest import ROOT

#: WHERE THE POPULATION COMES FROM, AND WHY IT IS NO LONGER A LIST (si#53, out of si#61).
#:
#: This used to be three module paths, typed. si#61 found what that costs: `tasks/testrun.py` was not on
#: the list, so sixteen refusals sat outside a census whose whole purpose is that the sum cannot grow
#: quietly. A list is only right for as long as somebody remembers it, and that assumption had already
#: broken once. So the population is DERIVED, and this is the definition it is derived from:
#:
#:     A LOAD-TIME REFUSAL IS ONE RAISED ON THE WAY FROM THE MANIFEST TO A DECISION, WITH NO TOOL
#:     CONSULTED IN BETWEEN.
#:
#: The manifest enters the kernel at exactly two seams, and both are in the source rather than in
#: anybody's memory:
#:
#:   1. `manifest.load(text)` - the document as TEXT, parsed into a command tree. Everything the loader
#:      reaches from there is load-path by construction.
#:   2. `ProductContext.manifest_data()` - the parsed DOCUMENT, handed to whatever reads a section of it.
#:      Every function the kernel calls with that value is a manifest reader, and `_document_entries`
#:      finds them by reading the call sites.
#:
#: From those two the walk follows calls - module-local by name, cross-module by `module.function`, and
#: into a Pydantic model's validators where one is constructed, because that is how `_ManifestModel`'s
#: rules actually run - and collects every `raise ValueError` it can reach. THAT is the population.
#:
#: WHAT THIS FOUND, and it is si#61's lesson repeating at a larger size: the list was short by six more
#: modules. `docker.pinned_image` (reached from `site.declared`), `nexusproxy`, `tasks/claudeplugins.py`,
#: `tasks/docs.py`, `tasks/image.py`, `tasks/site.py` and `workflowgen` refuse a product manifest on its
#: content alone, before any tool is consulted, exactly as `testrun.declared` does - and the sentence
#: this block used to open with ("everything else in the kernel refuses at RUN time - a task that cannot
#: reach its tool, an image without a pin") named one of them as the counter-example. The image pin is
#: decided on a manifest string with no docker running. It was never run time.
LOADER_ENTRY = ("manifest.load", "load")

#: THE THIRD PLACE THE WALK STARTS: where a workflow, or a task module, is generated (si#1010).
#:
#: A workflow is rendered from the loaded Manifest and the sections already read, and what `render` refuses
#: is decided on that manifest with no tool consulted - the definition above, word for word. But neither seam
#: reaches it: `support github workflows` hands the validated Manifest to `workflowgen.write`/`check`, not
#: the document, so the walk from `manifest_data()` stopped at `assemble` and never entered the rendering.
#: Measured on PR #1008: `handoff.plan` refused nine ways and the census had no site in `handoff` at all,
#: and that PR added a tenth the census could not see - si#61's shape, at the generation step.
#:
#: The same holds for the other generator fed by the validated Manifest, `taskgen.render`, which writes a
#: product's task modules: its refusals (a command name with no Python identifier, a value with no literal,
#: two commands rendering one function) are decided on the manifest with nothing running, and no seam reaches
#: them. Decision (Marco, 2026-12-09, on si#1010): every generator fed by the manifest is an entry.
#:
#: Why the `render`s and not their callers. `write`, `check` and `lost_support` call them, and the task bodies
#: call those; they are the OTHER generation entries, and they are computed rather than listed
#: (`_generation_callers`). Walked, they add exactly the refusals decided on a file on disk -
#: `_refuse_foreign_files`, NOT COUNTED BY RULING in the module docstring - and nothing else;
#: `test_the_callers_of_the_generation_entries_add_only_refusals_decided_on_disk` holds that, so a manifest
#: refusal written in one of them goes red there instead of staying outside the count.
GENERATION_ENTRIES = (("tasks.workflowgen", "render"), ("tasks.taskgen", "render"))

#: The accessor a product's manifest DOCUMENT leaves `simplon.manifest.context` through. Read off the call sites
#: rather than assumed: a rename here changes the entry points and `test_the_walk_finds_refusals_at_both
#: _seams` goes red rather than quietly finding none.
DOCUMENT_ACCESSOR = "manifest_data"

#: The kernel's own path walk from a document to a data section, `context.section(...)` (si#175), and it
#: is named here because the walk would otherwise MISREAD it in both directions.
#:
#: It is handed the document, so `_document_entries` would take it for a reader and make it an entry
#: point - and it refuses nothing, so the closure from it collects no refusal at all while the sentences
#: its callers raise stay outside the population. And a module that reads its section through it hands
#: the document to a function, so `_inline_readers` would call that module COVERED BY THE CALLEE and stop
#: listing it - which is si#61's defect exactly: nine modules that refuse a product's manifest, dropping
#: out of a census whose only job is that the sum cannot grow quietly, on a refactor that changed no
#: refusal at all.
#:
#: So the accessor is neither. A module that reads a section through it is still an INLINE reader, its
#: refusals are still its own, and `test_the_section_walk_is_an_accessor_and_not_a_reader` holds both
#: halves rather than leaving them to be noticed.
SECTION_ACCESSOR = ("manifest.context", "section")

SRC = ROOT / "src" / "python" / "simplon"

#: The chapter that publishes the counts.
CHAPTER = sitepages.chapter("rules.md")

#: Modules that read the manifest document INLINE - `ctx.manifest_data().get(SECTION)` in the middle of a
#: task body - rather than handing it to a function of their own. The walk cannot separate the reading
#: from the running there: the enclosing function IS the task, so a closure from it reaches the tool and
#: the census would swell with refusals that are not about a manifest at all (measured: taking the
#: enclosing functions as entry points brings the population from 128 sites to 162, `docker.ensure_docker`
#: among them).
#:
#: THE LIST IS THE CLASSIFICATION, NOT THE POPULATION, which is the same division the census itself
#: makes. Which modules read the document is COMPUTED; what to do about one that cannot be walked is
#: declared here, with its reason, and `test_every_module_that_reads_the_manifest_is_accounted_for` goes
#: red the day a new one appears. That is the property si#61 asked for: a manifest reader cannot join the
#: kernel quietly, whether or not the walk can follow it.
READS_INLINE = {
    "manifest.results": "`before` reads `artifacts:` through `_section` at RUN time, around a body the dispatcher "
                        "is calling, to snapshot the test results the body produces (si#344 C.3); it refuses "
                        "nothing, and `held`'s refusal is decided on the files the body wrote. `path_of` hands "
                        "the document to `_test_result`, which the walk follows (si#928)",
    "adapters.labinstance": "`declared_id()` reads the `instance:` section only to tell `not declared` from a "
                            "refusal in a status header, and returns a string either way - it refuses nothing. "
                            "`spec` hands the document to `_spec`, which is walked (si#928)",
    "cli.library": "`main` reads the environments' names for the first word of the line, and hands the document of a "
                   "library, which `build:library` ruled on, to `launcherenv.declared`, `environments.parse_data` and "
                   "`adapters.library`. What it refuses is decided on `estate.yaml` and the command line (si#1149)",
    "tasks.manifestmodel": "`_load()` fetches the document with `ctx.manifest_data()` only to hand it, "
                           "with the already-validated Manifest, to `manifestmodel.export` - the "
                           "validation is `ctx.manifest()`, which IS the walked seam, and the export's "
                           "own refusals (`ModelExportError`) are raised at run time, after the load, "
                           "and are caught, with RuntimeError from an unreadable document, into rc 1 (si#346)",
}

#: Functions that hand the manifest document OUT through their return value, each with why the reads it reaches
#: in the caller may stay unwalked. The walk follows the document into callees, never back out to a caller
#: (the blind spot named below `_reader_functions`), so every such helper is a door the census does not see
#: through; `test_every_helper_that_returns_the_document_is_named` computes them and holds this set EXACTLY.
RETURNS_THE_DOCUMENT: dict[tuple[str, str], str] = {
    ("tasks.manifestmodel", "_load"): "its caller hands the document, with the validated Manifest, to "
                                      "`manifestmodel.export`, whose refusals are run time (READS_INLINE above)",
    ("tasks.firneditor", "_pinned"): "si#900: the document is walked INTO `_pinned` (the pin, and a command's "
                                     "`with: cwd:`); what `editor` then hands it to is `workspace_gate`, whose "
                                     "refusals are decided on disk (a project folder, `firn-workspace.toml`) or "
                                     "come after the runtime gate consulted docker or the release, and git",
}


#: Modules that use ANOTHER module's manifest reader without calling the accessor themselves (si#331).
#:
#: `tasks/maven.py` first imported `_declared` from `tasks/nuget`, refused on what it returned, and every
#: check stayed green: both populations are derived from who CALLS `manifest_data()`, and a module that
#: borrows a reader calls it nowhere. Measured again on main after si#399: with maven's entries removed and
#: the import put back, `test_refusal_census.py` and `test_manifest_top_level.py` were 280 passed.
#:
#: So a module that names a reader function of another module - called, or handed on as a reference - is
#: a reader too, and it is accounted for here with the reason it decides nothing on what it borrows, or
#: it reads the section itself and joins READS_INLINE. EXACTLY, so an entry outliving its use goes red.
#: What this cannot see, said rather than discovered: a manifest value passed in as an ARGUMENT by a
#: caller that read it, rather than fetched through a borrowed function.
BORROWS_A_READER = {
    "adapters.carrierproxy": "hands the proxy's own compose document to `portainer.deploy`; its refusals are decided on "
                             "the carrier's containers and route files, and the manifest's `proxy:` is ruled on in "
                             "`environments._proxy` (si#1338)",
    "tasks.packageserver": "asks `outputs` where its generated files go; it refuses nothing, and what the product's own "
                           "settings of npm, Maven and NuGet hold only decides whether a tool loads from the internet (si#1054)",
    "tasks.monitor": "asks `deploy._environment` which environment and `instancerecord.find` what runs there; it rules on "
                     "what docker or Portainer answered, never on the manifest (si#1015)",
    "tasks.dockerdisk": "asks `nexusproxy.config_if_declared` for the cache volume's name; every refusal on the "
                        "`nexus:` section is `nexusproxy.declared`'s, and this task prints it (si#1055)",
    "tasks.plantuml": "`check` asks `outputs` where to stage the diagrams and `toolchain.invocation` for the docker line "
                      "(si#1328); this module rules on the .puml and .adoc files, on PlantUML's report and on the "
                      "images it wrote, never on the manifest",
    "tasks.firnprojects": "asks `firneditor.listed` which folders `firn-workspace.toml` lists and "
                          "`toolchain.invocation` for the docker line (si#692); it rules on its `steps:` and on files on "
                          "disk, never on the manifest",
    "tasks.junitsummary": "`summary` asks `testrun.config()` for the validated `suites:` section, which "
                          "testrun reads and refuses on itself; this module rules on the junit files on disk, "
                          "never on the manifest (si#679); its one refusal, an empty `not_started` mark, is "
                          "decided on a `with:` value and is class B (si#1052)",
    "tasks.imageprovenance": "asks `image._declared_for` for the image, whose refusals are `image`'s; it rules on the "
                             "labels docker answers with and on git, and its one refusal, no `revision`, is decided on "
                             "a `with:` value and is class B (si#675)",
    "tasks.nexus": "`nexus` is a thin task over `nexusproxy.dispatch`, which reads the `nexus:` section "
                   "itself and is the module the census accounts for; this module raises nothing",
    "tasks.releasepipeline": "`_to_job` hands `workflowgen._release_archive` the `suites: reports:` directory it "
                             "reads off the data it is handed (`workflowgen.report_dir`), so the archive never falls "
                             "back to the registered context; this module rules on the release aggregate, never on "
                             "what the archive reads (si#862)",
    "tasks.walk": "`file_tickets` asks `tracker.declared()` where to file, after a person has answered; a "
                  "missing `tracker:` section is reported by tracker itself with `log.error` and a None, "
                  "and none of this module's raises decides on the destination (si#206)",
}

DIAGNOSIS = "diagnosis"
EXPRESSION = "expression rule"

REACH_MERGED = "the kernel is held to it too"
REACH_SEAM = "a statement about the platform/product seam"
REACH_KERNEL_EXEMPT = "the kernel exempts itself"


# --- the census ----------------------------------------------------------------------------------------
#
# One entry per load-time refusal, keyed by its enclosing function and a fragment of its own message.
# Keyed that way rather than by line number because a line number is stale on the next edit, and rather
# than by an ordinal because a reordering would silently reclassify. The fragment is a SECOND SOURCE for
# the message, which this repository pins rather than trusts: `test_every_census_key_names_exactly_one
# _refusal` fails if a message is reworded past its key, so the key cannot come to describe a refusal
# that is no longer there.

CENSUS: dict[tuple[str, str, str], str] = {
    # --- carrierspec.py (si#5) -----------------------------------------------------------------------
    # Eight, and SEVEN of them diagnosis: a carrier with no node names no host, one with no `url_from:`
    # says nothing about where its URL and token are read from, a `kind:` that is neither lxc nor vm
    # names a thing Proxmox cannot make, and a block that is a string rather than a mapping describes
    # no carrier at all. None of those manifests deploys anywhere.
    #
    # THE EIGHTH IS AN EXPRESSION RULE AND IS COUNTED AS ONE, which is worth spelling out because the
    # temptation is to file it under diagnosis and be done. `_block` refuses a key the block does not
    # take, and CLAUDE.md's sorting question decides it: would the refused manifest have produced a
    # WORKING product, merely a different one? For a typo - `endpint: 2` - no: the value is dropped and
    # the deployment silently goes to endpoint 1, which is a broken product and diagnosis. But for the
    # case the rule was actually written for - a `token:` typed into the file - YES: the token is
    # ignored, the real one arrives from the environment as designed, and the product works. One refusal
    # fires on both populations and the census takes one answer, so it takes the honest one, the one
    # that costs flexibility.
    #
    # The three questions, answered:
    #   - does it forbid something a product might legitimately want? No product declares a carrier at
    #     all today - all eight environments of all six reachable products are `backend: local` - so
    #     there is no manifest to bill. That is a zero over an empty set and is said as one.
    #   - diagnosis or expression rule? Expression, for the reason above.
    #   - would deleting be cheaper than guarding? No, and this is the one place in this file where the
    #     answer is not "yes by default". `credentials.py` records the measured cause: a product
    #     repository leaked a token out of a committed YAML file, and the fix was to leave no field one
    #     could be written into. A parser that ignored what it did not recognise puts that field back.
    # si#267: a KIND of CI machine, carried by the kernel once for everybody. Eight diagnosis and two
    # expression rules, and the split is worth stating because the eight look like more than they are:
    # a kind the table does not carry, a label that is not a string, a `runner:` that is a number -
    # none of those describes a machine any workflow could run on, so the refused manifest had no
    # working meaning. The `python:` one is diagnosis for the same reason and it is the least obvious:
    # `actions/setup-python` carries no Debian archive at all, so the pin does not produce a DIFFERENT
    # working workflow, it produces one whose second step says "not found for this operating system".
    # si#314: `output:` is joined onto the product root and then handed to a clean. A value that is not a
    # string had no working meaning, so refusing it takes nothing away - and the path rules underneath
    # (absolute, `..`, backslash) are `layout.validate_relative_dir`'s, counted where they live.
    ("outputs", "declared", "must be a relative directory"): DIAGNOSIS,
    ("runners", "resolve", "`{KEY}:` takes"): DIAGNOSIS,
    ("runners", "resolve", "names a kind of machine"): DIAGNOSIS,
    ("runners", "resolve", "is not a runner kind this kernel knows"): DIAGNOSIS,
    ("runners", "resolve", "carries no label of its own"): DIAGNOSIS,
    ("runners", "_labels", "is a list of runner LABELS"): DIAGNOSIS,
    ("runners", "_labels", "is a label or a list of labels"): DIAGNOSIS,
    ("workflowgen", "refuse_a_pin_it_cannot_honour", "cannot be handed an interpreter"): DIAGNOSIS,
    # si#997: the product runner's `python:`, a string as `ci: python:` is (3.10 unquoted reads as 3.1). No
    # working meaning: the pin would name another interpreter than the one written.
    ("cipipeline", "_python", "a version is a non-empty string"): DIAGNOSIS,
    ("workflowgen", "_with_runner_env", "is a mapping of name -> value"): DIAGNOSIS,
    # si#488: a `params:` value is a scalar or `{ env: NAME }`. A list or another mapping used to reach the
    # command as its Python text, so neither refusal costs a working product anything
    ("work", "param_value", "is not an environment variable name"): DIAGNOSIS,
    ("work", "param_value", "must be a scalar or"): DIAGNOSIS,
    # THE TWO THAT COST SOMETHING, and both cost the same thing: a manifest that said a fact twice.
    # Either would have produced a WORKING file - one of the two values wins and the workflow runs -
    # which is exactly the test CLAUDE.md sets, so they are expression rules and they owe the three
    # questions.
    #
    # `runner:` beside `runs-on:`: no product says this today, because `runner:` is new in 0.16.0.
    # What a product does instead is say one of them, and which one is not a taste: `runs-on:` when the
    # machine has nothing to teach anybody, a kind when it does.
    #
    # The env clash is the one with a real cost, and it is named rather than waved at: a product whose
    # self-hosted Debian machine ALREADY has docker would legitimately want `DELIVERY_DOCKER_BOOTSTRAP:
    # "0"` beside the kind. It cannot. What it does instead is in the refusal - name the labels with
    # `runs-on:` and set the environment itself, which is exactly what it did before this table existed
    # and costs it nothing it had - or ask for a kind that describes its machine, which is the answer
    # the catalogue already gives to the same question about tasks: add it once, for everybody.
    # The one manifest that DID set that variable is this kernel's own, and it now gets it from the
    # kind instead - the generated `ci.yml` is byte-identical across that change but for the line
    # the kind added explaining itself. No claim is made about the other five manifests: they are
    # not reachable from this test, and a count about a set nobody looked at is this repository's
    # fourth-time mistake.
    ("workflowgen", "_machine", "declares both"): EXPRESSION,
    ("workflowgen", "_with_runner_env", "already sets"): EXPRESSION,

    ("carrierspec", "declared", "must be a mapping of name -> carrier"): DIAGNOSIS,
    ("carrierspec", "_carrier", "must be a mapping, not"): DIAGNOSIS,
    # si#280, and it is worth reading beside the count rather than as part of it. This entry ADDS a
    # refusal while the set of refused manifests SHRINKS: a carrier naming only `portainer:` used to
    # fall into "so no host is named" two lines down, and is now the legal way to name a Portainer
    # somebody else built. What is refused instead is the carrier that describes neither half, which
    # states nothing at all - each absence is a statement on its own, both at once are not.
    ("carrierspec", "_carrier", "declares neither `proxmox:` nor `portainer:`"): DIAGNOSIS,
    ("carrierspec", "_carrier", "so no host is named"): DIAGNOSIS,
    # si#1423: `vm` among them. It never worked: an LXC was made, and the message called it a VM.
    ("carrierspec", "_carrier", "makes no virtual machine"): DIAGNOSIS,
    ("carrierspec", "_carrier", "so nothing says where the URL and the token are read from"): DIAGNOSIS,
    # si#1410: one of the two is never read, and which one the author meant decides whether anybody checks Proxmox.
    ("carrierspec", "_proxmox", "`insecure: true` and a `ca_file:`"): DIAGNOSIS,
    # si#1409: a rule nothing could be let in by. Two are expression rules: a misspelt key would open more than was meant,
    # and a carrier shut at 9443 would work where Portainer is reached some other way (owner: the machine that runs
    # `deploy carrier` must not lock itself out). At 22 nothing could be installed.
    ("carrierspec", "_firewall", "must be a list of rules"): DIAGNOSIS,
    ("carrierspec", "_firewall", "does not take"): EXPRESSION,
    ("carrierspec", "_firewall", "`ports:` must be a list of numbers"): DIAGNOSIS,
    ("carrierspec", "_firewall", "names no `from:`"): DIAGNOSIS,
    ("carrierspec", "_firewall", "is no network ("): DIAGNOSIS,
    ("carrierspec", "_firewall", "is no network Proxmox knows"): DIAGNOSIS,
    ("carrierspec", "_carrier", "lets nobody in at port"): EXPRESSION,
    ("carrierspec", "_carrier", "must be a number, got"): DIAGNOSIS,
    ("carrierspec", "_block", "so nothing says"): DIAGNOSIS,
    # si#1338: the proxy is a stack in the carrier's Portainer, so without one nothing could set it up.
    ("carrierspec", "_carrier", "declares a `proxy:` and no `portainer:`"): DIAGNOSIS,
    # si#1393: the same for the package server, and then what a server could not be set up with. Two are expression
    # rules: a misspelt key would leave a wrong word unread, and an upstream with a login would work, and show everybody
    # in the network what that login may see.
    ("carrierspec", "_carrier", "declares a `nexus:` and no `portainer:`"): DIAGNOSIS,
    ("carrierspec", "_nexus", "declares no `host:`"): DIAGNOSIS,
    ("carrierspec", "_nexus", "nobody makes a certificate for that"): DIAGNOSIS,
    # si#1408: reached over HTTPS alone, so without a proxy that gets certificates nobody would reach it.
    ("carrierspec", "_carrier", "declares a `nexus:` and no `proxy: certificates:`"): DIAGNOSIS,
    ("carrierspec", "_certificates", "does not take"): EXPRESSION,
    ("carrierspec", "_certificates", "must be a mapping with a `dns_provider:`"): DIAGNOSIS,
    ("carrierspec", "_certificates", "`dns_provider:` must be the name"): DIAGNOSIS,
    ("carrierspec", "_certificates", "`dns_variables:` must be a list"): DIAGNOSIS,
    ("carrierspec", "_certificates", "`staging:` must be true or false"): DIAGNOSIS,
    ("carrierspec", "_certificates", "`wait:` must be a whole number of seconds"): DIAGNOSIS,
    ("carrierspec", "_nexus", "declares no `port:`"): DIAGNOSIS,
    ("carrierspec", "_nexus", "a number from 1 to 65535"): DIAGNOSIS,
    ("carrierspec", "_nexus", "declares no `keep_days:`"): DIAGNOSIS,
    ("carrierspec", "_nexus", "a whole number of days, at least 1"): DIAGNOSIS,
    ("carrierspec", "_nexus", "declares no `password_from:`"): DIAGNOSIS,
    ("carrierspec", "_nexus", "`repositories:` must be a list of"): DIAGNOSIS,
    ("carrierspec", "_nexus", "twice; the kernel's own are"): DIAGNOSIS,
    ("carrierspec", "_nexus_repository", "does not take"): EXPRESSION,
    ("carrierspec", "_nexus_repository", "names no `{key}:`"): DIAGNOSIS,
    ("carrierspec", "_nexus_repository", "is no name Nexus accepts"): DIAGNOSIS,
    ("carrierspec", "_nexus_repository", "does not know how to create it"): DIAGNOSIS,
    ("carrierspec", "_nexus_repository", "is no http address"): DIAGNOSIS,
    ("carrierspec", "_nexus_repository", "carries a login"): EXPRESSION,
    ("carrierspec", "_block", "must be a mapping, not"): DIAGNOSIS,
    ("carrierspec", "_block", "does not take"): EXPRESSION,

    # si#5's second half: the CONFIGURATION a carrier states (owner, 2026-09-14 - "die Konfiguration
    # muss im manifest stehen"). Three more, all diagnosis, and every one of them refuses a manifest
    # that could not have produced a working carrier: a size that is not a number or is zero describes
    # a container Proxmox will not create, and an `insecure:` that is a STRING is the nastiest of the
    # three - `"no"` is truthy, so without the refusal a manifest meaning "verify TLS" would have
    # turned verification off and deployed happily.
    #
    # ONE RULE WAS WRITTEN HERE AND STRUCK BEFORE IT SHIPPED: that `token_from:` be upper case. A
    # lower-case environment variable is legal, so the refused manifest would have WORKED - which makes
    # it an expression rule, and an expression rule with no measured cause is what si#53 struck
    # `check_every_task_is_used` for. It is documented as a convention instead.
    ("carrierspec", "_positive", "must be a number, got"): DIAGNOSIS,
    ("carrierspec", "_positive", "must be greater than zero"): DIAGNOSIS,
    # ONE ENTRY, NOT TWO, AND THE MOVE IS WHY. si#5's third slice gave `portainer:` an `insecure:` of its
    # own - measured, not symmetrical: the Portainer `deploy carrier` installs answers on 9443 with a
    # certificate it made for itself, and a verifying request to the real carrier failed with
    # CERTIFICATE_VERIFY_FAILED while the same request with verification off answered 200. Rather than
    # write the refusal a second time it moved into `_insecure`, which both halves call - so the census
    # key moved with it and the count did not grow. A refusal shared by two callers is one rule.
    ("carrierspec", "_insecure", "must be true or false"): DIAGNOSIS,
    ("carrierspec", "_carrier", "from_estate:` must be true or false"): DIAGNOSIS,     # si#1149
    # si#781: the `runner:` half. Six diagnosis and one expression rule.
    #
    # Diagnosis: a runner with no `repository:` or no `token_from:` cannot register anywhere; a repository
    # written as a URL or with a third segment registers at `https://github.com/https://...`; a label that
    # is not a string is no label. The `runner:` with no `proxmox:` is the least obvious and still
    # diagnosis: the rest of such a carrier works, but the half it is refused for states a runner and no
    # command could ever install one - `deploy carrier` refuses a carrier with no machine by name - so
    # what the manifest SAYS could not have been produced.
    #
    # THE EXPRESSION RULE is a bare owner. `config.sh --url https://github.com/<org>` registers an
    # organisation runner, so the refused manifest would have worked, merely differently. The questions:
    #   - does it forbid something a product might legitimately want? Yes, an organisation-wide runner.
    #     What it does instead today is what every runner this account has does: #338 measured all eight
    #     (ghr-1..8) through `repos/<repo>/actions/runners`, every one registered on a repository.
    #   - would deleting be cheaper than guarding? Deleting it means claiming organisation registration
    #     works through a key named `repository:` - unmeasured, and presence is not capability.
    #   - what does a violation cost? Nothing to bill: no reachable manifest declares a `runner:` (the
    #     half is new), so the population is empty and is said to be.
    ("carrierspec", "_carrier", "declares a `runner:` and no `proxmox:`"): DIAGNOSIS,
    ("carrierspec", "_runner", "declares no `repository:`"): DIAGNOSIS,
    ("carrierspec", "_runner", "which is not an owner/name pair"): DIAGNOSIS,
    ("carrierspec", "_runner", "names an owner and no repository"): EXPRESSION,
    ("carrierspec", "_runner", "declares no `token_from:`"): DIAGNOSIS,
    # si#815: a repository outside GitHub's own characters (an owner is letters, digits and `-`, a name
    # adds `.` and `_`). Diagnosis: no such repository exists, so the runner registers nowhere. It came
    # with a security finding - the value reached the play as a template - but the template is closed by
    # the `!unsafe` vars file, not by this rule, so the rule claims only what it is: a broken repository.
    # The labels, the carrier name and the `token_from:` prefix got NO rule, for the same reason. (si#820
    # then gave the name and the prefixes one, for what the vars file does not reach - see below.)
    ("carrierspec", "_runner", "GitHub would not accept"): DIAGNOSIS,
    # si#820: the carrier name and a prefix a play reads. Two diagnosis, and no expression rule.
    #
    # Measured 2026-11-21, each tool given the same names: Proxmox's `dns-name` format
    # (pve-common `pve_verify_dns_name`, copied into bpg's provider as `HostnameValidator`), Pulumi's
    # `stack init` in the pinned pulumi image, and `ansible-inventory` over the line `_ansible` writes, in
    # the pinned ansible image. Ansible and Pulumi took every name Proxmox took; what they refused or
    # misread (`c ansible_port=2222` read as host `c` with a port, `haus[1:2]` as two hosts, `;` run as a
    # command in the `bash -c` line) Proxmox refuses too.
    #
    # DIAGNOSIS, `_name`: a carrier with `proxmox:` whose name Proxmox refuses as a hostname. The name IS
    # the container's hostname, so no such carrier could be made.
    # DIAGNOSIS, `_readable_prefix`: a `runner: token_from:`, or a `portainer: url_from:` on a carrier the
    # kernel makes, with whitespace in it. Docker forwards `MY HAUS_PASSWORD` whole and the play's
    # `lookup('env', ...)` splits its term and reads nothing: the runner play stopped, the Portainer play
    # wrote an empty admin password. Applied only where a play reads the prefix - a Portainer somebody
    # else built is read in Python, which takes the name - so it refuses no manifest that worked. `-` is
    # not refused: `my-haus` was measured to reach the play whole.
    #
    # AN EXPRESSION RULE WAS BUILT AND STRUCK (owner, 2026-11-21): every carrier name lower-case letters,
    # digits and `-`. Proxmox, Pulumi and Ansible all took `Haus`, `HAUS` and `haus.lan`, and a carrier
    # with no `proxmox:` reaches none of them, so it refused names that would have worked; deleting it
    # leaves the diagnosis, which alone keeps the name a name in the inventory and the shell. It bought
    # one form, not safety. What reopens it: a reader of the name that refuses or misreads a name Proxmox
    # accepts. Measured 2026-11-21 over all eight reachable manifests through the GitHub API: one declares
    # `carriers:` (biz-cockpit), its one carrier is `hausportainer`, and neither rule refuses it.
    ("carrierspec", "_name", "is not a hostname Proxmox accepts"): DIAGNOSIS,
    ("carrierspec", "_readable_prefix", "a prefix with whitespace in it is never read"): DIAGNOSIS,
    ("carrierspec", "_labels", "is not a label"): DIAGNOSIS,
    ("carrierspec", "_labels", "is a label or a list of labels"): DIAGNOSIS,

    # --- environments.py, the repository block (si#5 slice 3) ---------------------------------------
    # The `repository:` block Portainer clones from. Two diagnosis and one expression rule, and the split
    # is the same one `carrierspec._block` records because it is the same rule one section along.
    #
    # Diagnosis: a `repository:` that is a string rather than a mapping carries no `compose:` and names
    # no file, and a block with no `url:` names nothing to clone. Neither manifest deploys anything.
    #
    # THE UNKNOWN-KEY REFUSAL IS THE EXPRESSION RULE, for the reason `_block`'s entry gives at length: a
    # `password:` typed into this block would be IGNORED and the deployment would work, because the
    # credential arrives from the environment as designed. That is a working product from a refused
    # manifest, which is the sorting question's yes. The three questions:
    #   - does it forbid something a product might legitimately want? No product declares a repository
    #     today; the one consumer that is preparing to (biz-cockpit#263) asked for MORE strictness here,
    #     not less. Zero over a set of one, and said as one.
    #   - would deleting be cheaper than guarding? No: what is guarded is a secret in a committed file,
    #     which is the thing that already happened once in this family and the reason `credentials.py`
    #     exists.
    #   - what would the fix cost a product that violated it? One line - the key moves out of the file
    #     and into an exported variable, which is where it has to be for the clone to work at all.
    ("environments", "_repository", "must be a mapping with a"): DIAGNOSIS,
    ("environments", "_repository", "declares no `url:`"): DIAGNOSIS,
    ("environments", "_repository", "does not take"): EXPRESSION,

    # --- environments.py, the values a deployment must be given (si#5, from biz-cockpit#263) ---------
    # Four. Three diagnosis and one expression rule, and the interesting one is which is which.
    #
    # Diagnosis: a `required:` that is not a list names no variables; an entry that is empty or carries an
    # `=` names no variable either - `TOGGL_API_TOKEN=4c2b9f` would be looked up as a variable of that
    # whole name, nothing would ever set it, and every deployment would refuse. And `required:` with no
    # `stack:` has no deployment for the values to be given to. None of those manifests deploys.
    #
    # THE FOURTH IS AN EXPRESSION RULE AND IT WAS TEMPTING TO FILE AS DIAGNOSIS. Naming SIMPLON_VERSION in
    # `required:` is refused - and CLAUDE.md's sorting question says what that costs: would the refused
    # manifest have produced a WORKING product, merely a different one? Yes. The kernel's value wins over
    # the operator's, so the deployment runs, the right version goes out, and the exported value is simply
    # ignored. A working deployment from a refused manifest is an expression rule, and it is billed as one
    # rather than dressed up as a broken manifest.
    #
    # The three questions, answered:
    #   - does it forbid something a product might legitimately want? Only this: exporting SIMPLON_VERSION
    #     and having it reach the stack. That is wanting `--version` to mean something other than what the
    #     command printed, which no product has asked for and one has asked AGAINST (biz-cockpit#263 asked
    #     for MORE refusals on empty values, not fewer).
    #   - would deleting be cheaper than guarding? No - what is deleted would be the guarantee that the
    #     version the command names is the version deployed, which is why the variable exists at all.
    #   - what would the fix cost a product that violated it? One line removed from the list. The value it
    #     was exporting is what `--version` takes.
    #
    # THE FIFTH ARRIVED FROM THE CONSUMER, and it is why there are two lists rather than one. A name in
    # BOTH `required:` and `optional:` says a value must be there and may be absent. Diagnosis: the
    # manifest states two things about one variable, and a kernel that ranked them would be deciding
    # silently which half of the document to believe.
    #
    # ONE VALIDATOR FOR BOTH LISTS, so the four rules above are four and not eight. The difference between
    # the lists is read at deployment time - one must have a value, the other may not - and nothing about
    # what a manifest may WRITE differs between them.
    ("environments", "_names", "must be a list of variable NAMES"): DIAGNOSIS,
    ("environments", "_names", "is not one"): DIAGNOSIS,
    ("environments", "_names", "may not name"): EXPRESSION,
    ("environments", "parse_data", "stand(s) in both"): DIAGNOSIS,
    # si#877: filed as a diagnosis and, for every backend, it was not one. agile-cockpit's own `backend:
    # local` needs `SECRET_KEY`; refused, it kept the name in its code and lost the redaction. A product
    # backend IS a deployment the values are given to, so the refusal now holds only on the backends the
    # kernel ships (`environments.KERNEL_BACKENDS`), which hand them to a stack and nothing else - there the
    # declaration is inert, and that is a diagnosis. Measured 2026-12-07 over all ten reachable manifests:
    # only biz-cockpit declares `required:`/`optional:`, on two portainer environments, both with `stack:`;
    # none registers a backend under a kernel-shipped name, so no product backend is still refused.
    ("environments", "parse_data", "no deployment for those values to be given to"): DIAGNOSIS,
    # si#833: a name under `secret:` that is in neither list is never read by the deployment, so there is no
    # value to keep out of the output - the declaration is inert, the typo it most likely is goes unseen.
    # Diagnosis. `secret:` itself goes through `_names`, so its shape refusals are the four above.
    ("environments", "parse_data", "in neither `required:` nor `optional:`"): DIAGNOSIS,
    # si#1149, `build:library`. Diagnosis: a name nothing declares, and a manifest with no deployment to pack.
    ("library", "_folder", "no artifact"): DIAGNOSIS,
    ("library", "_cut", "`environments:` names"): DIAGNOSIS,
    ("library", "_cut", "`commands:` names"): DIAGNOSIS,
    ("library", "_cut", "so the library could deploy nothing"): DIAGNOSIS,
    ("library", "_cut", "is client, which installs"): DIAGNOSIS,
    # Three expression rules, all decided by Marco on 2026-12-27: each manifest deploys from its checkout, and could
    # from a library. The backends: a first version covers the kernel's own that reach a target from anywhere.
    # `proxy:`: its host is an address of one estate, and no value of an estate is packed. `compose:`: a repository
    # Portainer clones is a second source beside the library's file, and needs a credential the estate would hold.
    ("library", "_environment", "and a library deploys through"): EXPRESSION,
    ("library", "_environment", "is an address of one estate"): EXPRESSION,
    ("library", "_environment", "brings its compose file along"): EXPRESSION,
    # si#1149: a place of one machine in a library would be used on every other estate's machine too
    ("library", "_environment", "`directories:` names"): EXPRESSION,
    ("library", "_places", "publishes a port on"): EXPRESSION,
    ("library", "_places", "mounts"): EXPRESSION,
    ("releasepipeline", "_refuse_a_library_before_its_image", "the library deploys the image that one publishes"): DIAGNOSIS,
    # si#1149, three diagnoses around `compose:`: no path at all, two sources for one deployment, and a document on a
    # backend the kernel ships that sends none (or a stack without a name).
    ("environments", "_compose", "it is the path of the compose file below the product root"): DIAGNOSIS,
    ("environments", "parse_data", "strike one of them"): DIAGNOSIS,
    ("environments", "parse_data", "backend sends a compose file"): DIAGNOSIS,
    # si#881: the kernel's `dev-servers` backend runs the environment's `servers:` and nothing else, so one
    # without them has nothing to start; and on another backend the kernel ships nothing reads them - inert,
    # as `required:` without a stack is above. Both diagnoses. Measured 2026-12-08 over the ten reachable
    # manifests: none declares `servers:` on an environment or a `dev-servers` backend, so both refuse
    # nothing that exists; a product backend is handed `servers:` and not refused.
    ("environments", "parse_data", "runs the `servers:` it declares, and it declares none"): DIAGNOSIS,
    ("environments", "parse_data", "backend runs servers, so nothing would start them"): DIAGNOSIS,

    # --- devservers.py, the `servers:` of an environment (si#881/si#921), counted since si#1313 ----------------
    # Fifteen. Twelve diagnosis and three expression rules; none is new, `Environment.servers` carried them past
    # the walk. Diagnosis: a value nothing can be started from (no mapping, no server, no `argv:`, a port that is
    # none), a `ready:` nothing can ask, two servers on one port, and an `env:` that names nothing, no value, or
    # one name with a value AND passed through - two answers of which the fixed one would win without a word, as a
    # name in both `required:` and `optional:` is.
    ("devservers", "parse_servers", "`servers:` must be a mapping"): DIAGNOSIS,
    ("devservers", "parse_servers", "needs at least one server"): DIAGNOSIS,
    ("devservers", "parse_servers", "two servers cannot listen on one port"): DIAGNOSIS,
    ("devservers", "_server", "must be a mapping with `argv:`"): DIAGNOSIS,
    ("devservers", "_words", "starting with the program"): DIAGNOSIS,
    ("devservers", "_port", "must be an integer from 1 to 65535"): DIAGNOSIS,
    ("devservers", "_ready", "`ready` must be"): DIAGNOSIS,
    ("devservers", "_env", "`env` must be a mapping"): DIAGNOSIS,
    ("devservers", "_env", "`pass` must be a list"): DIAGNOSIS,
    ("devservers", "_env", "is not an environment variable name"): DIAGNOSIS,
    ("devservers", "_env", "has no value"): DIAGNOSIS,
    ("devservers", "_env", "both with a value and under `pass`"): DIAGNOSIS,
    # THE THREE EXPRESSION RULES, measured 2026-12-23 over the ten reachable manifests: biz-cockpit alone declares
    # `servers:` (two of them, on `dev`), and all three rules accept it.
    #   - an UNKNOWN KEY of a server (`prot:`): ignored, the server would start without what the key meant. The
    #     rule `_repository` and `_container` carry, for their reason.
    #   - a `cwd:` that is absolute or leaves the product root (`../api`): the server would have started there.
    #   - a `venv:` with a path outside the server's `cwd` (`../.venv`): the venv would have worked. The same line
    #     refuses a `venv:` without its two keys, a diagnosis; a site is one kind, so it takes the one that costs
    #     something.
    #     THE CAUSE OF BOTH LIMITS, read in the code and decided by Marco 2026-12-23 (they stay): a `venv:` hangs
    #     off its server's `cwd:`, `pyvenv.ensure_venv` deletes an unhealthy venv before it rebuilds it, and
    #     `_provision`'s guard protects only a directory that is no venv. Without them a manifest could make the
    #     kernel delete another project's venv, outside the product. The `cwd:` one reopens when a product keeps a
    #     server beside its tree, the `venv:` one when two servers want one venv.
    ("devservers", "_server", "unknown key"): EXPRESSION,
    ("devservers", "_cwd", "must be a plain relative path under the product root"): EXPRESSION,
    ("devservers", "_venv", "both plain relative paths under"): EXPRESSION,

    # --- environments.py, the carrier directories a stack binds (si#782, from biz-cockpit#273) -------
    # Nine. Five diagnosis and four expression rules.
    #
    # Diagnosis: `directories:` that is not a list, an entry that is not a mapping, an entry with no
    # absolute `path:` (a bind source is resolved on the carrier; a relative one names nothing there), a
    # `mode:` that is not octal, and `directories:` on an environment with no `carrier:` - none of those
    # manifests says something `deploy carrier` could create or `deploy up` could check.
    #
    # THE FOUR EXPRESSION RULES, each of which refuses a manifest that could have worked:
    #   - an UNKNOWN KEY (`mod: "0750"`): ignored, the directory would be created and deployed to - with
    #     the mode the operator meant unchecked and reported ready. The same rule `_repository` carries.
    #   - an UNQUOTED `owner:`/`mode:`: `owner: 1000` would have worked. Refused because YAML 1.1 has
    #     changed the others before the kernel sees them - measured with the kernel's loader, `0750` is
    #     488, `750` is 750 (0o1356 as a mode), `33:33` is 2013 and `1000:50` is 60050 - and a parsed
    #     number cannot say which kind it was. ONE function for both keys, so one rule and not two.
    #   - an owner that is a NAME (`owner: cockpit`): Ansible would chown to the carrier's user of that
    #     name and the product might well run. Refused because the uid that matters is the container's,
    #     the name resolves in the carrier's /etc/passwd, and the archive the check reads carries numbers.
    #   - a PATH OUTSIDE `/[A-Za-z0-9._/-]+`, or with a `..` segment (`carrier_path`, a security review
    #     of #805): `/srv/my app` would have worked - Docker binds any path. Refused because the path
    #     reaches Ansible and a shell line on the carrier, and measured with the pinned ansible image,
    #     `/srv/app/{{ 7*7 }}` made the play create `/srv/app/49`: a template run as root. The function
    #     is public so the planned `${VAR}` resolution puts the RESOLVED value through it too.
    # The three questions, answered for all four:
    #   - does it forbid something a product might legitimately want? Measured 2026-11-20 over all
    #     eight reachable manifests through the GitHub API: no environment declares `directories:` (the
    #     one hit, cleon's `skip_directories:`, is another key). The one consumer that asked for the key,
    #     biz-cockpit (#273), writes its tree as `install -d -o 1000 -g 1000 -m 750` - numbers - and its
    #     eight paths (`/srv/biz-cockpit/<env>/data`, ...) all fit the path set.
    #   - would deleting be cheaper than guarding? No: each guards a check that would otherwise rule on a
    #     value nobody wrote and report a carrier ready, or refuse a correct one.
    #   - what would the fix cost a product that violated it? Two quotes, or a key spelled right, or a
    #     number for a name, or a renamed directory (the biggest bill of the four) - in a section no
    #     product has written yet.
    ("environments", "_directories", "must be a list of entries"): DIAGNOSIS,
    ("environments", "_directories", "is a mapping with a `path:`"): DIAGNOSIS,
    ("environments", "_directories", "entry does not take"): EXPRESSION,
    ("environments", "carrier_path", "names no absolute `path:`"): DIAGNOSIS,
    ("environments", "carrier_path", "may only use letters, digits"): EXPRESSION,
    ("environments", "_directories", "is not a uid or uid:gid"): EXPRESSION,
    ("environments", "_directories", "is not an octal mode"): DIAGNOSIS,
    ("environments", "_quoted", "must be quoted"): EXPRESSION,
    ("environments", "parse_data", "no machine for them to be created on"): DIAGNOSIS,

    # --- environments.py, the keys an environment takes and the kernel `docker` backend (si#880) ---------
    # Eight. Five diagnosis and three expression rules.
    #
    # THE EXPRESSION RULES:
    #   - an UNKNOWN ENVIRONMENT KEY (`requird:`): it used to be dropped without a word, and the environment
    #     deployed without what the key meant. Decided by Marco 2026-12-08. THE LIST IT RULES AGAINST IS
    #     DERIVED, not typed (decision F8): `environments.environment_keys` runs `parse_data` over a spec that
    #     records what it reads, so a key is taken the moment a reader reads it and the rule can never refuse
    #     a key the kernel acts on. The readers outside `parse_data` are held to the same list by
    #     `test_environment_keys.py`, over every module that calls `matrix_section`.
    #   - an UNKNOWN `container:` KEY (`volume:`): ignored, the container would start without its data and
    #     the health gate would report it ready. The rule `_directories` and `_repository` carry.
    #   - an UNQUOTED `ports:`/`volumes:` entry: `"5000:5000"` and `5000:5000` both survive YAML as strings,
    #     but measured with the kernel's PyYAML 2026-12-08, `22:22` arrives as 1342 and `3000:30` as 180030
    #     - base-60 integers - and a parsed number cannot say which port was written.
    # The three questions, answered for all three:
    #   - does it forbid something a product might legitimately want? Measured 2026-12-08 over all ten
    #     reachable manifests through the GitHub API: the environment keys in use are backend, description,
    #     carrier, stack, repository, required, optional and secret, all read by `parse_data`; no
    #     environment declares `container:`. So none of the ten is refused.
    #   - would deleting be cheaper than guarding? No: the dropped key is the defect, and the list is
    #     the one place that says what an environment takes.
    #   - what would the fix cost a product that violated it? A key spelled right, or two quotes.
    #
    # Diagnosis: `container:` that is not a mapping, a `name:` that is no docker container name (docker
    # would refuse `docker run --name`), a `health_budget_s:` that is not a whole number above 0 (the gate
    # disables itself at 0 and would report a dead container ready), and `ports:`/`volumes:` that is not a
    # list or holds an empty entry.
    ("environments", "parse_data", "an environment takes"): EXPRESSION,
    ("environments", "_container", "must be a mapping with a `name:`"): DIAGNOSIS,
    ("environments", "_container", "`container:` does not take"): EXPRESSION,
    ("environments", "_container", "it names the container `deploy up` starts"): DIAGNOSIS,
    ("environments", "_container", "it is the seconds the health gate waits"): DIAGNOSIS,
    # si#1338. The unknown key is `_container`'s rule for its reason: a misspelt `network:` would open the name to
    # every client. The rest is diagnosis: a name, a port or a network the proxy could not serve, a name no command
    # would register, and one name for two environments, of which the proxy could serve one.
    ("environments", "_proxy", "must be a mapping with a `host:`"): DIAGNOSIS,
    ("environments", "_proxy", "`proxy:` does not take"): EXPRESSION,
    ("environments", "_proxy", "it is the name the environment is reached under"): DIAGNOSIS,
    ("environments", "_proxy", "takes exactly one of"): DIAGNOSIS,
    ("environments", "_published", "a number from 1 "): DIAGNOSIS,
    # si#1408: paths of a name. What is refused would mean one thing to the proxy and another behind it, or nothing.
    ("environments", "_proxy", "names `{inside[0]}:` and `https_port:`"): DIAGNOSIS,
    ("environments", "_login", "must be a mapping with a `path:`"): DIAGNOSIS,
    ("environments", "_login", "does not take"): EXPRESSION,
    ("environments", "_login", "must be a list, not"): DIAGNOSIS,
    ("environments", "_login", "which is no header"): DIAGNOSIS,
    ("environments", "_login", "`may_be_off:` must be true or false"): DIAGNOSIS,
    ("environments", "_path", "is no path such as"): DIAGNOSIS,
    ("environments", "_paths", "must be a mapping such as"): DIAGNOSIS,
    # si#1408: `https:` beside `port:`, with a certificate the proxy gets.
    ("environments", "_proxy", "it is `true` when the proxy is to speak HTTPS"): DIAGNOSIS,
    ("environments", "_proxy", "names `https: true` and `https_port:`"): DIAGNOSIS,
    ("environments", "_proxy", "needs a public name"): DIAGNOSIS,
    ("environments", "_networks", "must be a list of networks"): DIAGNOSIS,
    ("environments", "_networks", "is no network"): DIAGNOSIS,
    ("environments", "_networks", "names an interface of one machine"): DIAGNOSIS,
    ("environments", "_check_proxied", "backend registers a name, so nothing would"): DIAGNOSIS,
    ("environments", "_check_proxied", "there is no proxy to register it with"): DIAGNOSIS,
    ("environments", "_check_proxied", "both claim the name"): DIAGNOSIS,
    ("environments", "_docker_words", "must be a list of strings"): DIAGNOSIS,
    ("environments", "_docker_words", "must be quoted"): EXPRESSION,
    ("environments", "_docker_words", "has an empty entry"): DIAGNOSIS,

    # --- environments.py, a `directories:` path written as `${NAME}` (si#809) -------------------------
    # Two. One diagnosis and one expression rule. LOAD TIME checks the template's shape and its names;
    # what the path resolves to is `deploy up`'s, which puts the resolved string through `carrier_path`
    # (a run-time refusal, outside this census, like the unresolved name it also refuses).
    #
    # Diagnosis: a `${NAME}` that names neither a `required:` nor an `optional:` value nor SIMPLON_VERSION.
    # Only those travel to the deployment (`stack_values`), so the path could never resolve and `deploy up`
    # would refuse every time.
    #
    # THE EXPRESSION RULE: a template of any other shape - `$NAME`, `${NAME:-default}`, or text around
    # `${NAME}` outside the path set. `${DATA_DIR:-/srv/app}` would have worked: compose reads it. Refused
    # because a default is the fallback `stack_values` refuses for `required:` (the directory lands where
    # nobody declared it when the value is missing), and the surrounding text reaches Ansible and a shell
    # like a literal path. The three questions:
    #   - does it forbid something a product might legitimately want? The one consumer, biz-cockpit,
    #     names its paths as `required:` values (`COCKPIT_DATA_DIR`, ...) and asked for `${VAR}` (si#809);
    #     its manifest declares no `directories:` yet (read 2026-11-21 through the GitHub API). Every form
    #     refused here was refused before si#809 as well, by `carrier_path`'s set: nothing a manifest
    #     could say yesterday is lost.
    #   - would deleting be cheaper than guarding? No: without it the kernel would have to resolve
    #     defaults the way compose does, and a missing value would create a directory nobody declared.
    #   - what would the fix cost? Drop the default and put the name in `required:`.
    ("environments", "directory_path", "which the deployment does not send"): DIAGNOSIS,
    ("environments", "directory_path", "name a value only as"): EXPRESSION,


    # --- layout.py (si#250) --------------------------------------------------------------------------
    # Four. Three diagnosis and one expression rule.
    #
    # Diagnosis: a `layout:` that is not a mapping declares nothing; a key set to an empty value says
    # nothing while looking like a statement; and a path that is absolute or climbs out with `..` names
    # something outside the product root, which is the only tree the toolchain runner mounts - so the
    # container would fail with a message about the image rather than about the manifest.
    #
    # THE UNKNOWN-KEY REFUSAL IS THE EXPRESSION RULE, and here the sorting question is genuinely close.
    # `build-root: kernel` for `build_root:` would be IGNORED, the command would run at the product root
    # exactly as it did before the section existed, and the product would work - it would simply build
    # the wrong tree, quietly. That is a working product from a refused manifest, so it is billed as an
    # expression rule even though the thing it prevents is the very defect si#250 was filed about.
    #
    # The three questions, answered:
    #   - does it forbid something a product might legitimately want? No manifest in the family declares
    #     the section at all - it is new - and the only thing refused is a key this kernel does not read.
    #     Zero over six, and said as a zero.
    #   - would deleting be cheaper than guarding? No: what is deleted is the only thing that makes a
    #     typo in this section loud. The section NAME being mistyped is already silent (it is in
    #     SILENT_ON_ABSENCE with that cost written down), so this is the one refusal left that catches a
    #     misspelling here at all.
    #   - what would the fix cost a product that violated it? One key renamed, in the file the refusal
    #     names, before anything has run.
    # --- launcherenv.py (si#467, moved onto the command by si#492) ----------------------------------
    # Six, all diagnosis. si#467's seven checked a top-level `launcher:` section; si#492 moved the list onto
    # the command (`env: { pass: [...] }`), so the section's own two shape checks went and the command's
    # `env:` took the other five. The sorting question is worth answering out loud for the unknown-key
    # refusal because `layout:`'s looks the same and is billed as expression. Here the refused manifest
    # could NOT have produced a working product: `env: { pas: [VSCE_PAT] }` is written precisely because the
    # command needs the variable on the container route, and ignoring the key forwards nothing - the command
    # then fails, there, with no word about why. `layout:`'s typo leaves a product that builds the wrong tree
    # and still works; this one leaves a product that does not.
    #
    # The rest: an `env:` or `pass:` of the wrong shape declares nothing; a name that is not an environment
    # variable name cannot even be written into the launcher's space-separated list; and a name the launcher
    # sets on the kernel's container itself - read off the two templates, `LAUNCH_*` with them - would put
    # the host's `HOME` or `PYTHONPATH` over the container's and break it. That one Marco classified a
    # diagnosis on 2026-10-16 (si#467). A name the launcher already forwards is accepted, so there is no
    # expression rule here at all.
    #
    # `check_retired` is si#344's reasoning for a cut form: `_ManifestModel` ignores an unknown top-level key,
    # so a leftover `launcher:` section would load and forward nothing - green at load and unset at the
    # first command that needed the name. None of the eight reachable manifests writes it (measured
    # 2026-11-11), so it refuses nothing a product meant.
    ("launcherenv", "check_retired", "section is gone (si#492)"): DIAGNOSIS,
    ("launcherenv", "of_command", "must be a mapping with"): DIAGNOSIS,
    ("launcherenv", "of_command", "it takes `{PASS}:`"): DIAGNOSIS,
    ("launcherenv", "of_command", "must be a list of variable names"): DIAGNOSIS,
    ("launcherenv", "of_command", "which is not an environment"): DIAGNOSIS,
    ("launcherenv", "of_command", "which the launcher sets on the"): DIAGNOSIS,

    ("layout", "declared", "must be a mapping of"): DIAGNOSIS,
    ("layout", "declared", "does not take"): EXPRESSION,
    ("layout", "_relative", "is empty, which says nothing"): DIAGNOSIS,
    ("layout", "_relative", "has to be a plain relative path"): DIAGNOSIS,
    # si#936: the template keys. Four new refusals (three here, the project name below), and the sorting question is the same close call as
    # the unknown-key one above. A `projects:` that is not a mapping declares nothing, so it is diagnosis.
    # A map key that is not `<technology>/<project>` and a `template:` that is not the int 1 are
    # EXPRESSION rules: the refused manifest would have loaded and built, only without the answer the
    # writer meant (a key no reader can look up is silently never read; `template: "1"` or `true` would
    # be taken for the marker or for nothing). These are values that cannot be read, not a tree that is
    # refused - nothing here ever looks at the directory layout. The three questions:
    #   - does it forbid something a product might legitimately want? No: the keys are new, no product manifest
    #     declared them when they were added (measured 2026-12-02), and only an unreadable value is refused.
    #   - would deleting be cheaper than guarding? No: without it a typo (`java/netctl` as `jva/netctl`)
    #     is a mapping entry that nothing ever consults.
    #   - what would the fix cost? One value corrected, before anything has run.
    ("layout", "_project_map", "must be a mapping of <technology>/<project>"): DIAGNOSIS,
    ("layout", "_project_map", "has to be <technology>/<project>"): EXPRESSION,
    # si#936: a project NAME with an empty, `.` or `..` part (the shared helper behind the map key check and
    # `outputs.for_kind`; a nested name is one since si#1366, so the rule forbids less): joined onto a directory it would leave it, so no working product wrote it
    ("layout", "validate_project_name", "is not a project name"): DIAGNOSIS,
    ("layout", "declared", "is not a version this kernel knows"): EXPRESSION,
    # si#888: `validate_relative_dir`, reached from `outputs.declared` through a bare imported name, which the
    # walk did not follow until si#888 - so the comment at `outputs.declared` saying these were "counted where
    # they live" was not true. All four diagnosis, for `_relative`'s reason above and one more: the value is
    # joined onto the product root and then handed to a clean, so an absolute path or a `..` cleans somewhere
    # else entirely. Empty says nothing. A `\` is the closest call: on the Linux runner `out\dir` would be ONE
    # directory with a backslash in its name, never the `out/dir` its writer meant, so the refused value has
    # no working reading - it is refused rather than translated because which separator was meant is a guess.
    ("layout", "validate_relative_dir", "is empty;"): DIAGNOSIS,
    ("layout", "validate_relative_dir", "is the separator here"): DIAGNOSIS,
    ("layout", "validate_relative_dir", "it must be relative"): DIAGNOSIS,
    ("layout", "validate_relative_dir", "is not a directory name"): DIAGNOSIS,
    # si#1053: a further import root both launchers have to write down.
    ("layout", "_python_roots", "must be a list of directories"): DIAGNOSIS,
    ("layout", "_python_roots", "cannot stand in a launcher"): DIAGNOSIS,

    # --- environments.py, the chain (si#5) ---------------------------------------------------------
    # Three, all diagnosis. An environment pointing at a carrier nobody declared has no target; a
    # `stack:` with no carrier has nowhere to be created; a `repository:` with no stack says where a
    # compose document comes from and nothing about what it would become. None of the three describes a
    # deployment that merely differs from the one intended - each describes none.
    ("environments", "parse_data", "is not declared - the"): DIAGNOSIS,
    ("environments", "parse_data", "so there is nowhere for that stack to go"): DIAGNOSIS,
    ("environments", "parse_data", "so nothing says what the compose document"): DIAGNOSIS,

    # --- deployment.py (si#235) ------------------------------------------------------------------
    # Every one of them DIAGNOSIS: each refuses a manifest that could not have produced a
    # working deployment at all. A `source:` naming a section the document does not declare, or an entry
    # that is a bare string rather than a mapping, or one carrying no registry, does not describe a
    # different deployment - it describes none. Two of the shapes are measured rather than imagined:
    # netctl's local images are bare strings and carry no registry; an entry with no registry (or no
    # repository) is refused by name with the keys the entry does have.
    #
    # None of them is an expression rule, so none needs a REACH entry: there is no manifest a product
    # might legitimately want that any of these forbids.
    ("deployment", "source_of", "cannot say which version it is deploying"): DIAGNOSIS,
    ("deployment", "source_of", "there is nowhere to look a version up"): DIAGNOSIS,
    ("deployment", "source_of", "it takes exactly one key"): DIAGNOSIS,
    ("deployment", "source_of", "names no entry"): DIAGNOSIS,
    ("deployment", "source_of", "carries no registry to deploy from: a deployable entry needs"): DIAGNOSIS,
    ("deployment", "_entry", "does not declare as a section"): DIAGNOSIS,
    ("deployment", "_entry", "which carries"): DIAGNOSIS,
    ("deployment", "_entry", "is not a mapping"): DIAGNOSIS,
    # The client-or-server axis. Neither side is a safe default - assuming `server` reaches for a backend
    # a client product does not have, assuming `client` installs a server's artefact onto the operator's
    # own machine - so an absent or unknown `kind:` is refused rather than guessed.
    ("deployment", "source_of", "is installed into a directory on this machine"): DIAGNOSIS,
    ("deployment", "source_of", "so there is nowhere to install it"): DIAGNOSIS,
    # A `server` with an `into:` WOULD deploy - the key would simply be ignored - so this looks like an
    # expression rule at first reading. It is filed as diagnosis on this repository's own precedent: the
    # four neighbours above (`stop_on_failure`, `parallel`, `keep_awake`, `hidden` on a namesake) all
    # refuse a key that does nothing where it is written, and all four are diagnosis. The declaration had
    # no working meaning THERE, which is the test - not whether the rest of the manifest still runs.
    ("deployment", "source_of", "would do nothing where it is written"): DIAGNOSIS,
    # --- tasks/generated.py (si#240) -----------------------------------------------------------------
    # Four, all diagnosis: a staleness gate handed no section, an entry that is not a mapping, or one
    # missing either half of "which file" and "which command" has nothing to rule on. None of them
    # forbids a manifest a product might want - they refuse one that says nothing.
    ("generated", "entries_of", "there is nothing to check for staleness"): DIAGNOSIS,
    ("generated", "entries_of", "is not a mapping"): DIAGNOSIS,
    ("generated", "entries_of", "there is no file to compare"): DIAGNOSIS,
    ("generated", "entries_of", "nothing says how to regenerate"): DIAGNOSIS,
    # --- environments.py, PULLED IN by si#235 rather than written for it ------------------------------
    # These four are not new code. They became LOAD-TIME refusals the day `tasks.deploy` handed the
    # manifest document to `parse_data`: before it, nothing walked from a manifest seam into this
    # function, so the census did not count them. That is the sum growing without a rule being written,
    # which is precisely what si#53 derived the population to make visible - and it is visible.
    # All four are diagnosis: an environment matrix that is not a mapping, is empty, names a backend no
    # product implements, or defaults to an environment it does not declare, describes no working
    # deployment at all.
    ("environments", "parse_data", "must be a mapping of environment name"): DIAGNOSIS,
    ("environments", "parse_data", "defines no environments"): DIAGNOSIS,
    ("environments", "parse_data", "backend must be"): DIAGNOSIS,
    ("environments", "parse_data", "is not a defined environment"): DIAGNOSIS,
    # si#1419, `sites:`. Nothing stands under it, a site is no mapping or has sites itself, two entries have one name,
    # and a default that names no environment to run in: no line could run on any of them.
    ("environments", "_sites_of", "must be a mapping of at least one site"): DIAGNOSIS,
    ("environments", "_sites_of", "must be a mapping of the keys it states itself"): DIAGNOSIS,
    ("environments", "_sites_of", "has `sites:` of its own"): DIAGNOSIS,
    ("environments", "_sites_of", "is both site"): DIAGNOSIS,
    ("environments", "_sites_of", "is no text"): DIAGNOSIS,
    ("environments", "parse_data", "'cd: default': {several}"): DIAGNOSIS,
    # --- manifest.py -----------------------------------------------------------------------------
    ("work", "_split_impl", "impl must be 'module:function'"): DIAGNOSIS,
    ("load", "_short_first_needs_a_short_flag_to_order", "needs a `short:` flag to put first"): DIAGNOSIS,
    ("load", "_a_positional_takes_no_short_flag", "is positional and takes no `short:`"): DIAGNOSIS,
    # Click accepts more in the short slot than this does, and a manifest that used it would render a
    # working command line. That makes it an expression rule rather than a diagnosis, however sensible.
    ("load", "_single_dashed_letter", "must be a single dash plus one letter"): EXPRESSION,
    ("load", "_str_tuple", "'depends_on' and 'passes' must be a list of names"): DIAGNOSIS,
    # si#267, and its neighbour above is the reason it needs an entry of its own rather than joining
    # `_as_bool`. Every other flag on a spec is coerced: `bool(value)` turns anything into a verdict.
    # This one has THREE states - true, false, and nobody has said - so a coercion would destroy the
    # third on the way in, which is the defect this repository hunts, at the loader's own door.
    # `unattended: maybe` has no reading and neither does the quoted string "true".
    ("load", "_tri_state", "'unattended' is true or false, got"): DIAGNOSIS,
    # si#490: the two task fields a derived release reads; a written value with no reading is refused.
    ("load", "_strict_bool", "'publishes' is true or false, got"): DIAGNOSIS,
    # si#858: the task field a derived CI job reads to put a leaf last; a written value with no reading is refused.
    ("load", "_strict_after_all", "'after_all' is true or false, got"): DIAGNOSIS,
    # si#1113: the command field a derived CI job reads to run a leaf first as well; the quoted string "false" is
    # true to Python and would run a teardown ahead of the job it tears down.
    ("load", "_strict_before_all", "'before_all' is true or false, got"): DIAGNOSIS,
    # si#1248: the command field a derived job reads to tolerate a leaf's red where it stands; the quoted "false" is
    # true to Python and would make a deciding leaf decide nothing.
    ("load", "_strict_advisory", "'advisory' is true or false, got"): DIAGNOSIS,
    # si#858: a command's `ci: { skip: "<reason>" }`. An empty reason and a boolean `ci:` are expression rules:
    # the bare `ci: false` spelling would have worked and said why nowhere. The rest name a declaration with
    # no working reading (not a mapping, a key nothing reads, a skip on an aggregate or on a command a derived
    # CI never selects).
    ("load", "_ci_skip", "`ci: skip:` says why"): EXPRESSION,
    ("load", "_ci_skip", "An opt-out without a reason is one nobody can read back"): EXPRESSION,
    # si#1098: `cadence: tag` without `skip:` would have run the leaf on the tag alone, the same as with one, but
    # says nowhere why no ci file verifies it - the ground of the two above. Measured before it shipped: `tag` is a
    # value no reachable manifest could write before si#1098, so it refuses none. Reopens when a product asks for a
    # tag leaf whose reason is not worth writing down.
    ("load", "_ci_skip", "without `skip:`. A leaf that runs on the tag alone"): EXPRESSION,
    ("load", "_ci_skip", "but `ci:` on a command is a mapping"): DIAGNOSIS,
    ("load", "_ci_skip", "The keys this kernel reads under a command's `ci:` are"): DIAGNOSIS,
    # si#861, si#993: an aggregate's `ci:` holds `gate:` or a matrix axis (decision F1), with `cadence:` and `timeout_minutes:`
    # beside either. Any other key (a leaf's variant key, `skip:`) or a `timeout_minutes:` or `env:` with neither
    # shapes nothing on an aggregate, and so would one of `gate:` and `platforms:` together, since no derived
    # workflow runs a gated matrix: diagnoses. si#1167 struck the refusal of `cadence:` alone: it is a scheduled
    # aggregate now, the nightly, so the raise below refuses only the keys with no job of the aggregate's to shape.
    ("load", "_ci_skip", "a derived CI runs leaves, so declare any other key"): DIAGNOSIS,
    ("load", "_ci_skip", "a release aggregate's `ci:` holds"): DIAGNOSIS,
    ("load", "_ci_skip", "without `gate:`, a matrix axis or `cadence:`, and an"): DIAGNOSIS,
    # si#1167 review: `cadence:` with no value (YAML null) alone on an aggregate names no time to run: a diagnosis.
    ("load", "_ci_skip", "declares `ci: cadence:` with no value, and a cadence alone"): DIAGNOSIS,
    ("load", "_ci_skip", "no derived workflow runs a gated matrix"): DIAGNOSIS,
    # si#1049 (Marco, 2026-12-10, option 2): `ci: runner:` on an aggregate is its gated job's machine; with no gate,
    # beside an axis or alone, no derived job reads it.
    ("load", "_ci_skip", "declares `ci: runner:` without `gate:`"): DIAGNOSIS,
    # si#1076: a `ci: runner:` written with no value reached `runners.resolve` as None, read as github-ubuntu, and
    # moved the release or gated job off the product's runner without a word. Blank is not missing: a diagnosis.
    ("load", "_ci_runner", "declares `ci: runner:` with no value"): DIAGNOSIS,
    ("load", "_ci_skip", "a derived CI runs only the leaves under `ci build` and"): DIAGNOSIS,
    # si#1064: a publishing command of `ci release` may carry `ci: { timeout_minutes: }`, its promotion job's time
    # limit; any other key would shape nothing there.
    ("load", "_ci_skip", "a publishing command of `ci release` holds `ci: timeout_minutes:`"): DIAGNOSIS,
    # si#860: the variant keys beside `skip:`. A value of the wrong shape has no reading (a cadence that is
    # no word and no five-field cron, a platform cell the kernel does not carry, an unquoted version YAML has
    # already turned into a float, a time limit that is not a positive whole number, an emulation buildx
    # cannot spell), and `skip:` beside a variant key shapes a leaf that does not run: all diagnoses.
    ("load", "_ci_skip", "the leaf does not run in CI, so"): DIAGNOSIS,
    ("load", "_ci_cadence", "`ci: cadence:` is `nightly`, `manual` or a cron string"): DIAGNOSIS,
    # si#860 final review: five words have a cron's count and no cron's meaning; GitHub would reject the file.
    ("load", "_ci_cadence", "is not cron: a `ci: cadence:` field holds digits"): DIAGNOSIS,
    # si#860 final review: `ci: {}` is neither a skip nor a variant, so it is inert, and said so rather than read
    # as a skip whose reason is missing.
    ("load", "_ci_skip", "says nothing: write a key"): DIAGNOSIS,
    ("load", "_ci_platforms", "`ci: {key}:` is a non-empty list of distinct cells"): DIAGNOSIS,
    ("load", "_ci_platforms", "which is no platform cell this kernel knows"): DIAGNOSIS,
    ("load", "_ci_python", "3.10 unquoted reads as 3.1: quote the version"): DIAGNOSIS,
    ("load", "_ci_python", "`ci: python:` is a non-empty list of distinct versions"): DIAGNOSIS,
    # si#1084: the same reader takes a release aggregate's `artifacts_timeout_minutes:`, naming the key as written.
    ("load", "_ci_timeout", ":` is a positive whole number of minutes"): DIAGNOSIS,
    ("load", "_ci_emulates", "is a non-empty list of platforms as buildx spells them"): DIAGNOSIS,
    # si#863: `ci: params:` that is no mapping, or an empty one, hands a derived step nothing it could name. Its
    # values are read by `work.param_value`, counted above with a declared step's `params:`.
    ("load", "_ci_params", "`ci: params:` is a non-empty mapping of parameter names to values"): DIAGNOSIS,
    # si#992: `ci: prepare:` that is no list of words, or an empty one, names no command to run; a word the merged
    # tree does not hold would render a preparation step that fails on every run, and every leaf after it skipped.
    ("load", "_ci_prepare", "`ci: prepare:` is a non-empty list of commands"): DIAGNOSIS,
    # si#1075: `ci: main_queue:` is `each`, `single` or `max`. No working meaning: a typo would keep one run per
    # push without a word, which is "nothing asked" and "asked wrongly" on one value.
    ("load", "_ci_main_queue", "`ci: main_queue:` is"): DIAGNOSIS,
    # si#1075 review: the key beside a declared `workflows: ci:`, where it shapes nothing the kernel derives.
    ("cipipeline", "_refuse_a_main_queue_nobody_derives", "shapes the derived ci.yml"): DIAGNOSIS,
    # si#1058: `ci: trigger:` is `pull_request` or `push`. No working meaning: a typo would keep the pull request
    # trigger without a word, "nothing asked" and "asked wrongly" on one value.
    ("load", "_ci_trigger", "`ci: trigger:` is"): DIAGNOSIS,
    # si#1058: the key beside a declared `workflows: ci:`, where it shapes nothing the kernel derives.
    ("cipipeline", "_refuse_a_trigger_nobody_derives", "shapes the derived ci.yml"): DIAGNOSIS,
    # si#1436: `ci: take_over:` is a boolean. The string "false" is true to Python, and CI would skip work somebody asked
    # for. `ci: after_take_over:` is `true` or left out: `false` would read as taking the catalogue's mark off.
    ("load", "_ci_take_over", "`ci: take_over:` is"): DIAGNOSIS,
    ("load", "_ci_after_take_over", "The key is `true` or left out"): DIAGNOSIS,
    ("load", "_ci_registry", "The key is `true` or left out"): DIAGNOSIS,
    # si#1436: the two keys where nothing reads them, and a marked command whose maker does not run after a takeover.
    ("cipipeline", "_refuse_a_takeover_nobody_derives", "shapes the derived ci.yml"): DIAGNOSIS,
    ("cipipeline", "_refuse_marks_nobody_reads", "and nothing reads it"): DIAGNOSIS,
    ("cipipeline", "_refuse_marks_that_take_from_a_skipped_job", "runs even where a run was taken over"): DIAGNOSIS,
    # si#1058: `ci: gate: synchronize:` that is no boolean. The string "false" is true to Python, so the gate would
    # run on the pushes it was written to stop.
    ("load", "_ci_gate", "`synchronize:` is `true`"): DIAGNOSIS,
    # si#1058 review F2, an EXPRESSION RULE (Marco, 2026-12-12): `synchronize: false` with no `label:` works - the
    # gate runs on opened and reopened - with a gap: a later push that brings the gate's paths gives the new head no
    # run, and under `merge: auto` it merges on CI alone (measured in the #1116 review). netctl accepts a gap of that
    # shape for its lab ("a PR that GROWS into the path set after it was opened does not auto-trigger", lab.yml
    # 64-68), but keeps the label as the way to close it. Over the reachable manifests it refuses nothing: no
    # product writes `synchronize:` before si#1058. Reopens when a product asks for a paths-only gate that runs once.
    ("load", "_ci_skip", "with no `label:`: only opening and"): EXPRESSION,
    # si#1058 review F3: `synchronize:` on a gate whose file the product writes itself would shape nothing.
    ("cipipeline", "_refuse_variants_in_owned_gates", "and its file is the product's own"): DIAGNOSIS,
    ("load", "_ci_prepare", "which is no command of this manifest"): DIAGNOSIS,
    # THE TWO EXPRESSION RULES, both the executor's call posted with Marco's si#860 decisions (he may
    # overrule): each refuses a leaf that could have been rendered, so each costs flexibility.
    #   - `platforms:` with `python:`: a cell per platform AND a cell per version would be a cross product.
    #     A product could mean it; none has asked, and nobody measured what it would cost a runner bill.
    #   - `platforms:` with `emulates:`: a Linux cell could register binfmt, a macOS or Windows cell cannot,
    #     and a native linux-arm64 cell makes emulating arm64 there pointless; one form, not a broken one.
    #   - what does a violation cost? Measured 2026-11-23 over the eight reachable manifests: none writes
    #     `ci:` on a command, so zero. What reopens either: a product asking for that combination.
    ("load", "_ci_variant", "`ci: platforms:` and `ci: python:` on one command"): EXPRESSION,
    ("load", "_ci_variant", "`ci: platforms:` and `ci: emulates:` on one leaf"): EXPRESSION,
    # si#1018: a third on the same ground, the executor's call: a route cell runs on the product's machine and a
    # `platforms:` or `python:` cell on a hosted one, so both on one leaf is a cross product nobody asked for. What
    # it costs: measured 2026-12-09 over the ten reachable manifests, none writes `routes:` (it is new here), so
    # zero. Reopens when a product asks for routes crossed with platforms or interpreters.
    ("load", "_ci_variant", "`ci: routes:` and `ci: {other}:` on one command"): EXPRESSION,
    # si#1018: DELIVERY_ROUTE in the leaf's env beside `routes:` puts every cell on one route (a step's env wins
    # over its job's): the cells would all verify the same thing under different names - a diagnosis.
    ("load", "_ci_variant", "to its own route, so one of the two would be dropped"): DIAGNOSIS,
    # si#1018: a route list of no reading, or a route no cell can name (`auto` and `inside` are the launcher's own).
    ("load", "_ci_routes", "`ci: routes:` is a non-empty list of distinct launcher routes"): DIAGNOSIS,
    ("load", "_ci_routes", "which is no route a cell can name"): DIAGNOSIS,
    # si#1018 (F4, Marco 2026-12-08): one env form. `ci: gate: env:` is retired, and with nothing reading it the
    # key would otherwise fall to the unknown-gate-key refusal with no word of where the mapping went - so this is
    # si#862's `_refuse_retired_keys` reasoning, a diagnosis that names `ci: env:`. The retirement itself is
    # Marco's decision; what it costs, measured 2026-12-09: none of the ten reachable manifests declares a
    # `ci: gate:` at all, so nobody migrates.
    ("load", "_ci_gate", "which is retired (si#1018)"): DIAGNOSIS,
    # si#861: a gate sits on an aggregate only (Marco, 2026-11-23, #861): an EXPRESSION rule, since a gate on a
    # single leaf could have been rendered, as a gated job of one member. What it costs: zero: #860's 2026-11-23
    # measurement found no `ci:` on any command in the reachable manifests, and `gate:` is new in #861. The way
    # out is one line, `depends_on: [<leaf>]`. Reopens when a product asks to gate a single leaf without wrapping it.
    ("load", "_ci_skip", "`ci: gate:` sits on an aggregate"): EXPRESSION,
    # si#861: the gate's own values. A shape with no reading, a key nothing reads, a literal that is no variable
    # name or carries an expression, and a gate no event could start: all diagnoses.
    ("load", "_ci_gate", "but `ci: gate:` is a mapping of"): DIAGNOSIS,
    ("load", "_ci_gate", "The keys this kernel reads under a gate"): DIAGNOSIS,
    ("load", "_ci_gate", "`paths:` is a non-empty list of non-empty globs"): DIAGNOSIS,
    ("load", "_ci_gate", "`label:` is the name of a pull request label"): DIAGNOSIS,
    # si#1018: the env literals moved into `_ci_env`, one reader for an aggregate's `ci: env:` and a leaf's.
    ("load", "_ci_env", "`env:` is a mapping of variable names"): DIAGNOSIS,
    ("load", "_ci_env", "which is no environment variable name"): DIAGNOSIS,
    ("load", "_ci_env", "An env value is a scalar"): DIAGNOSIS,
    # YAML 1.1 coerces silently (3.10 -> 3.1, a key `on` -> True): quote it, as si#860's unquoted python.
    ("load", "_ci_env", "which YAML read as a number"): DIAGNOSIS,
    ("load", "_ci_env", "which YAML read as a {type(name).__name__}"): DIAGNOSIS,
    ("load", "_ci_env", "secrets reach a job through the secrets module (si#833)"): DIAGNOSIS,
    ("load", "_ci_gate", "GitHub would evaluate it in the decide job"): DIAGNOSIS,
    ("load", "_ci_gate", "never runs on a pull request"): DIAGNOSIS,
    # si#861 final review: `!`, `?`, `+` and `[...]` mean something in GitHub's filter syntax the decide step
    # does not implement, so a glob with one would silently never match what it says.
    ("load", "_ci_gate", "subset of GitHub's filter syntax: `*` within one directory"): DIAGNOSIS,
    ("load", "_issuer", "'token' is github, app or absent, got"): DIAGNOSIS,
    # si#1451: what the run's token reads for a command. A write is an EXPRESSION rule: GitHub would grant it, and a job
    # that may write is the kernel's to derive, from a command of its own. The others name something no token has.
    ("load", "_token_reads", "names a write"): EXPRESSION,
    ("load", "_token_reads", "a list of names"): DIAGNOSIS,
    ("load", "_token_reads", "which is no scope a token can read"): DIAGNOSIS,
    ("load", "_token_reads", "says `token_reads:`, and an aggregate holds no token"): DIAGNOSIS,
    ("load", "_token_reads", "so nothing would read with them"): DIAGNOSIS,
    ("load", "_reject_removed_composites", "which has been removed"): DIAGNOSIS,
    ("load", "_coerce_groups", "'groups' must be a mapping of group name"): DIAGNOSIS,
    ("load", "_coerce_groups", "must be a mapping of command name -> spec"): DIAGNOSIS,
    ("load", "_validate_taxonomy", "declares no commands under ci:, cd: or support:"): DIAGNOSIS,
    ("load", "_validate_taxonomy", "passthrough_args cannot combine with depends_on"): DIAGNOSIS,
    ("load", "_validate_taxonomy", "stop_on_failure applies to an aggregate"): DIAGNOSIS,
    ("load", "_validate_taxonomy", "parallel applies to an aggregate"): DIAGNOSIS,
    ("load", "_validate_taxonomy", "passes applies to an aggregate"): DIAGNOSIS,
    ("load", "_validate_taxonomy", "keep_awake applies to an aggregate's plan"): DIAGNOSIS,
    # si#1248: `advisory` tolerates a derived job's STEP for a leaf; an aggregate has none, so the key would make
    # nothing advisory where it is written (keep_awake's trap above).
    ("load", "_validate_taxonomy", "advisory applies to a leaf"): DIAGNOSIS,
    # si#1248 (Marco, 2026-12-18): EXPRESSION - the pair would have rendered as `before_all` alone and worked; it is
    # refused so the one step does not carry two different statements about where it runs and what it reports.
    ("load", "_validate_taxonomy", "advisory and before_all together"): EXPRESSION,
    ("load", "_validate_taxonomy", "hidden has no effect on a group-default namesake"): DIAGNOSIS,
    # si#60: a nested group-default group answered `KeyError` out of `cli.assemble`. The refused
    # manifest produced no working product - it produced a stacktrace - so this is diagnosis, and
    # the capability stays deliberately unbuilt.
    ("load", "_validate_taxonomy", "a NESTED group cannot have a group-default namesake"): DIAGNOSIS,
    ("load", "_validate_taxonomy", "missing impl"): DIAGNOSIS,
    # An undocumented command is a working command. The kernel requires the sentence anyway.
    ("load", "_validate_taxonomy", "missing help"): EXPRESSION,
    ("load", "_validate_taxonomy", "is not a task in the manifest"): DIAGNOSIS,
    # si#580: a bare name several groups own has no one reading - the kernel would have to guess which
    # command runs - so it stays diagnosis, and its message now names the qualified spellings out.
    ("load", "_validate_taxonomy", "is ambiguous (owned by groups"): DIAGNOSIS,
    # si#580: a qualified entry (`build toolchain`) whose group or member does not exist - a typo, which
    # names nothing that could run; the message lists what the group does hold.
    ("load", "_validate_taxonomy", "names no task - "): DIAGNOSIS,
    ("load", "walk", "dependency cycle: "): DIAGNOSIS,
    # netctl#1319. The manifest loads and runs; what is wrong is the abort scope, which is invisible.
    ("load", "_validate_taxonomy", "disagree on stop_on_f"): EXPRESSION,
    # si#222. A document that does not parse could not have meant anything at all, so there is no
    # product it would have produced - and it is the only refusal that takes out every command at
    # once, which is why it is worth a sentence of its own rather than the parser's traceback.
    ("load", "load", "is not valid YAML"): DIAGNOSIS,
    # si#344 B2, ruling T4a. NOT the entry above: the document parses, and cleon's manifest with two
    # identical copies produced a working product, so "could not have meant anything" would be false here.
    # A diagnosis for another reason: YAML drops the first copy of a key written twice WITHOUT A WORD, and
    # the kernel cannot tell a stale edit from a deliberate repeat - the silent loss is the defect, and
    # only the person who wrote both copies can say which was meant. What it costs when the copies are
    # identical is one `manifest migrate` run (cleon, measured), not a line of what the product says.
    ("load", "load", "writes a key twice"): DIAGNOSIS,
    ("load", "load", "`{yamlwords.BODIES}:` is not a mapping"): DIAGNOSIS,
    ("load", "load", "generate names group(s)"): DIAGNOSIS,
    ("load", "load", "names a nested group the `taxonomy:` block"): DIAGNOSIS,
    ("load", "_enforce_the_catalogue_owns_the_groups", "may not declare `taxonomy:`"): EXPRESSION,
    ("load", "_enforce_the_catalogue_owns_the_groups", "names a group the catalogue's `groups:` does not declare"):
        EXPRESSION,
    # si#888: `clitaxonomy.merge_trees`, which `load` calls as a bare imported name and the walk did not follow
    # until si#888. An expression rule by its own docstring: a group in both `taxonomy:` blocks is refused
    # "rather than a precedence rule", and a precedence rule would have worked, merely differently. It sits on
    # the platform/product seam like the rule above, and it is SHADOWED by it: `load` refuses a product
    # `taxonomy:` before this merge whenever the catalogue has one, and with no catalogue taxonomy the first
    # half is empty, so from `load` the clash is not reachable (read from the code, not run).
    ("clitaxonomy", "merge_trees", "declared in BOTH the catalogue and the product manifest"): EXPRESSION,
    ("load", "_validate_param_bindings", "that are not parameters of"): DIAGNOSIS,
    # si#578. A pinned `with:` value whose type contradicts the body parameter's scalar annotation:
    # `bootstrap: true` for `bootstrap: str` died in `.strip()` as a traceback (cleon-firn, measured on
    # 0.38.0). Counted as diagnosis because the annotation is the body's own declared contract. The honest
    # edge: a body that only formats the value would have worked with the wrong type. Measured before
    # shipping: over the nine reachable manifests, 0 of the 196 pins whose body imports here were refused.
    # si#1347 added the list to the same raise: a text pinned where the body takes a list was read letter by letter.
    ("signatures", "check_pinned_types", "pins"): DIAGNOSIS,
    ("work", "resolve_ref", "cannot import module"): DIAGNOSIS,
    ("work", "resolve_ref", "has no attribute"): DIAGNOSIS,
    # si#400 4c: a reference that resolves to neither a Command class nor a callable has no body to run
    ("work", "command_class", "neither a Command class nor a callable"): DIAGNOSIS,

    # --- treeform.py -----------------------------------------------------------------------------
    ("treeform", "_check_node_keys", "declares unknown key"): DIAGNOSIS,
    ("treeform", "lower", "is not a mapping"): DIAGNOSIS,
    ("treeform", "merge", "is not a mapping"): DIAGNOSIS,
    ("treeform", "merge", "names a group the platform's tree does not declare"): EXPRESSION,
    ("treeform", "merge", "shape_is_the_platforms"): EXPRESSION,
    ("treeform", "merge", "declares no commands"): DIAGNOSIS,
    ("treeform", "_merge_tasks", "is declared as one kind of task and refined as another"): EXPRESSION,
    ("treeform", "_merge_tasks", "redeclares `{yamlwords.RUNS}:`"): EXPRESSION,
    ("treeform", "_check_task_is_mapping", "is not a mapping"): DIAGNOSIS,
    ("treeform", "check_command", "is not a mapping"): DIAGNOSIS,
    ("treeform", "check_command", "declares no `impl:`"): DIAGNOSIS,
    ("treeform", "check_command", "which belongs on a task rather than on the command"): DIAGNOSIS,
    ("treeform", "check_command", "declares unknown key"): DIAGNOSIS,
    # si#33: the flat form wrote a body straight onto a command, and it loaded.
    ("treeform", "_resolve_one", "declares `impl:`"): EXPRESSION,
    ("treeform", "_resolve_one", "declares neither `{yamlwords.RUNS}:` nor `depends_on:`"): DIAGNOSIS,
    ("treeform", "_resolve_one", "declares `with:` as"): DIAGNOSIS,
    ("treeform", "_resolve_one", "names no command"): DIAGNOSIS,
    ("treeform", "_resolve_one", "with `with:` and also declares `params:`"): DIAGNOSIS,
    # si#344 C.2 rule 7: a port binding and `with:` on the parameter it binds say one fact twice. When the two
    # agree the manifest would have worked, so it is an expression rule (spec C.7); it binds the kernel too.
    ("treeform", "_resolve_one", "binds a port and also pins"): EXPRESSION,
    # si#435 (decided 2026-10-15): `deploy:up`'s port is bound by `deploy: source:`, so `consumes:` on it says
    # that fact twice. Agreeing, it would have worked: an expression rule, as rule 7 is. It costs nothing measured:
    # the form was refused before the port existed (no port to bind), and 0 of 8 manifests write it.
    ("treeform", "_resolve_one", "takes that port from `deploy: source:`"): EXPRESSION,
    # si#343 (decided 2026-10-15): `build:image`'s `file` port is bound by the `contexts:` of the image it builds,
    # so `consumes:` on it says that fact twice - the same expression rule as si#435's, for the same reason. It
    # costs nothing measured: the port did not exist before, and 0 of 8 manifests declare a `kind: file`.
    ("treeform", "_resolve_one", "takes that port from the `contexts:`"): EXPRESSION,
    # si#1418: the page's place, once by its artifact and once by `with: output:`. When the two agree it would have
    # worked, so an expression rule as rule 7 is; it costs nothing measured, because the port is new. An artifact
    # without a `path:` says nothing the body could write to.
    ("treeform", "_resolve_one", "The page goes to the `path:`"): EXPRESSION,
    ("treeform", "_resolve_one", "which names no `path:`"): DIAGNOSIS,
    # si#344 C.2 final review: an aggregate runs no command, so a binding on it binds nothing (it crashed the loader
    # before); and a bound parameter's `params:` renders nowhere, the `with:` refusal above for a binding.
    ("treeform", "_resolve_one", "an aggregate runs no command"): DIAGNOSIS,
    ("treeform", "_resolve_one", "an aggregate's one output is"): DIAGNOSIS,
    ("treeform", "_resolve_one", "which hands the artifact's name to"): DIAGNOSIS,
    # si#420: two ports handing one `param:` two different artifacts - the body receives one name, and the other
    # binding was dropped without a word. One artifact on both still loads.
    ("treeform", "_resolve_one", "so the other binding would be lost"): DIAGNOSIS,
    # --- ports.py (si#344 C.2) ------------------------------------------------------------------------
    # A binding the task cannot take: no working meaning, so all four are diagnosis. Rule 4 (port names exist
    # on the task) is the second; the spec files it under C.5 as a merged-reach diagnosis.
    # si#1248 (Marco, 2026-12-18): EXPRESSION - a consumer of an advisory leaf's artifact would have run, on whatever
    # a tolerated red or a skipped run left; what it decides would rest on a verdict the run does not depend on.
    ("ports", "_check_advisory_consumed", "is `advisory`: a derived job does not depend on its verdict"): EXPRESSION,
    # Review of si#1248: the same rule, reached through the job: every later leaf waits for a deploy, so an advisory
    # deploy is a deciding leaf depending on an advisory one. EXPRESSION, as the rule it belongs to.
    ("load", "_task", "is a deploy, and every later leaf of its job waits for it"): EXPRESSION,
    # si#1248 point 5 (Marco, 2026-12-18): EXPRESSION, the same family - a tolerated publish would have rendered and
    # run, and a release whose publish failed would end green; a release whose publish is tolerated is no release.
    ("load", "_task", "publishes, and `advisory` would tolerate its red"): EXPRESSION,
    ("ports", "bindings", "binds a port to an artifact"): DIAGNOSIS,
    ("ports", "bindings", "has no"): DIAGNOSIS,
    ("ports", "_artifacts", "hands ONE artifact's name"): DIAGNOSIS,
    ("ports", "_artifacts", "names an artifact"): DIAGNOSIS,
    # A product task's port declaration the loader cannot read (si#344 C.2): diagnosis, each one.
    ("ports", "declared", "not a mapping of port name to port"): DIAGNOSIS,
    ("ports", "declared", "is not a mapping: it takes"): DIAGNOSIS,
    ("ports", "declared", "a port takes"): DIAGNOSIS,
    ("ports", "declared", "declares no `accepts:`"): DIAGNOSIS,
    ("ports", "declared", "is the name of a body parameter"): DIAGNOSIS,
    ("ports", "declared", "a port name says which port"): DIAGNOSIS,
    # C.5 rules 1, 2, 3 and 5 (si#344 C.2), all diagnosis, merged (spec C.7). Rule 1 is per plan (decided
    # 2026-10-14): firn's three producers of one image are a working product, and refusing them would have been
    # an expression rule nobody measured. Two producers in ONE plan have no working meaning: both write the
    # same artifact, the second overwrites the first, and which one a consumer reads depends on where it sits
    # in the plan - so a reader of the manifest cannot tell what was released (si#420).
    ("ports", "check", "no kind the catalogue declares"): DIAGNOSIS,
    ("ports", "check", "declare it there with its"): DIAGNOSIS,
    ("ports", "check", "and the kinds that refine it"): DIAGNOSIS,
    ("ports", "check", "and no task produces it"): DIAGNOSIS,
    # si#1137: a `release:notes` command producing into the file `releases: page:` names. The task overwrites
    # its artifact, so the page's hand-written sections are replaced by one release's notes, every earlier
    # release loses its section, and `test:release-notes` refuses the page: no working product. Narrowed to
    # what `release:notes` PRODUCES - an artifact nobody writes at that path harms nothing. Measured
    # 2026-12-13 over the ten reachable manifests (live): none refused.
    ("ports", "check_notes_not_at_page", "is the page `releases: page:` names"): DIAGNOSIS,
    ("ports", "_check_plan", "plans two producers of"): DIAGNOSIS,
    ("ports", "_check_plan", "first in `depends_on`"): DIAGNOSIS,
    # si#419: measured on the runner - a consumer in one branch of a fan starts with the producer in another,
    # even where its own branch lists the producer first. Zero of the eight live manifests says `parallel:`.
    ("ports", "_check_fans", "a fan starts its branches at once"): DIAGNOSIS,
    # si#1016: `archive:` beside an image without `platforms:` on `build:image` / `release:image`. The body refused
    # it at run time ("a single-platform build makes no index to archive"), so the manifest had no working meaning:
    # diagnosis, moved from run time to load.
    ("ports", "_check_index_archive", "a single-platform build makes no index to archive"): DIAGNOSIS,
    # si#1056: a push of an image that has no registry; its body refused it too, after the tag was cut.
    ("ports", "_check_has_a_registry", "which has only a `local:` name"): DIAGNOSIS,
    # si#1094: `archive:` on a `build:image` whose `with:` pins one platform. The body writes no archive and exits 0,
    # so the binding has no working meaning and the push reading it fails a job later: diagnosis. firn's `build
    # builder` was where handoff.plan's way out pointed; `ci: { params: { platform: } }` narrows ci.yml alone.
    ("ports", "_check_index_archive", "a build of one platform writes no archive"): DIAGNOSIS,
    # si#344 C.3. A test result with no `path:` has nowhere to be written: diagnosis. One produced outside
    # `ci: test:` would have worked - it is an expression rule, and it rules on the merged tree.
    ("ports", "_check_results", "a test result is what the test writes"): DIAGNOSIS,
    ("ports", "_check_results", "so only a task under `ci: test:` produces one"): EXPRESSION,
    ("ports", "_check_release", "and no test produces a result about it"): EXPRESSION,
    ("ports", "_check_release", "so no release goes past a test that ran"): EXPRESSION,
    # si#938 (Marco, 2026-12-07): rule 6 extended to a release command that binds nothing at all, when its
    # task's evidence port declares `compares_evidence` (release:image, github-attach, homebrew-tap, open-vsx:
    # the bodies that call `results.untested`). Those bodies refuse at run time with nothing bound, so a manifest
    # that says it would have loaded and failed only on release day: an expression rule. Measured over the ten
    # reachable manifests on 2026-12-07: the seven that load bind evidence on every such command, the three
    # that refuse do so for other reasons and name none of these tasks. It refuses none.
    ("ports", "_check_release", "and binds no test result to its"): EXPRESSION,
    # si#344 C.3 rule 8: a release is one aggregate naming one bundle, and its tag follows every publish.
    ("load", "_task", "only an aggregate under `ci: release:` does"): EXPRESSION,
    ("load", "_task", "a release aggregate names exactly"): EXPRESSION,
    # si#492, decided by Marco 2026-11-11. DIAGNOSIS: an aggregate runs no `toolchain:run` line, so an `env:`
    # on it would pass its names to nothing - green at load, unset at the member that needed them. The way
    # out is the member's own `env:`, which the refused manifest could have said and did not.
    ("load", "_task", "declares `env:`, and an aggregate runs no"): DIAGNOSIS,
    ("ports", "_check_bundles", "declare it with `kind: release`"): DIAGNOSIS,
    ("ports", "_check_bundles", "the bundle is a `kind: release`"): DIAGNOSIS,
    ("ports", "_check_bundles", "a tag cut before"): DIAGNOSIS,
    # si#489: with `release:github-publish` in the plan the PUBLISHED release is the statement. A publish
    # after it announces a push that has not happened - the same kind as "a tag cut before" above - and a
    # tag after it is a release `release:github-publish` refuses to publish at run time: both DIAGNOSIS.
    ("ports", "_check_bundles", "with a draft release the published release is the public statement"): DIAGNOSIS,
    # si#1181 moved it to `_check_plan_order` and widened it from a release aggregate to every command that plans:
    # the publish refuses the missing tag at run time whatever planned it, and a leaf that plans (si#1126) runs its
    # own `release:tag` last, so a fold over the publish was always in this order and loaded green. Still DIAGNOSIS.
    # Measured 2026-12-14 over the ten reachable manifests: the widening refuses none of them.
    ("ports", "_check_plan_order", "refuses a tag origin does not carry"): DIAGNOSIS,
    # si#1182: a `build:image-file` handed the release tag before the `release:image` of its image reads only the
    # published image, and nothing is published yet - red on every real release, and no reading of the refused
    # plan works: DIAGNOSIS. Measured 2026-12-14 over the ten reachable manifests: none plans it so today; cleon-firn
    # did in its PR #123 and moved it after the push in PR #125, by hand, after a red local run.
    ("ports", "_check_plan_order", "reads only the image published under it"): DIAGNOSIS,
    # si#489: the aggregate makes its bundle, so no member produces it. The plan would RUN - only the model
    # export breaks - so a product loses a way to say something that worked: EXPRESSION. Measured before it
    # shipped: of the eight reachable manifests only simplon's declares a release aggregate, and its bundle
    # `kernel-release` is produced by no member. Decided by Marco on 2026-10-17.
    ("ports", "_check_bundles", "the aggregate makes its bundle"): EXPRESSION,
    # final review of si#344 C.3: an order the load checks is only an order the run keeps if a failed
    # member stops the plan. A release aggregate that may not say `stop_on_failure: false` - expression.
    ("ports", "_check_bundles", "leaves `stop_on_failure` false"): EXPRESSION,
    # si#487 (si#463 D3, Marco 2026-11-03): the aggregate a `workflows: release:` names starts with
    # `release:check`. A dispatch release without it would run - unchecked - so a product loses a way to say
    # something that worked: EXPRESSION. Measured before it shipped: of the eight reachable product manifests
    # plus smcctl's, only simplon's declares `workflows: release:`, and simplon adopts the check in the same
    # change; firn meets it at firn#1040, whose migration writes the member anyway. si#862 widened it to every
    # ReleaseTask (that key is retired, and each derives release.yml); re-measured 2026-11-25 over the reachable
    # manifests: simplon's and firn's declare one, both start with the check, the rest declare none.
    ("ports", "_check_release_first", "a dispatch release is checked before anything is cut"): EXPRESSION,
    # `manifest.results` (si#344 C.3) raises too, at RUN time around a body; it is in READS_INLINE, so the walk
    # does not follow it and its three refusals are in neither count - measured: keys for them matched nothing.
    # si#1181: a leaf that plans (si#1126) binding `produces: release` its task has no port for. It was refused
    # already, by `ports.bindings` ("task 'release:tag' has no output port 'release'"), which named no way out; this
    # refuses it first and names the two-word form. No manifest that loaded before is refused: DIAGNOSIS.
    ("treeform", "_refuse_a_folded_release", "only a task without `{yamlwords.RUNS}:` names the release bundle"): DIAGNOSIS,
    ("treeform", "check_no_old_form", "is written in the flat command form"): EXPRESSION,
    # si#344, the cut. DIAGNOSIS, all of them: `_ManifestModel` ignores an unknown top-level key, so each of
    # these would otherwise load as a product with no commands, a deploy with no matrix or a site that is
    # not built - or, since cut 2, a product whose images no task can find - green at load and wrong at the
    # first command. The form they name does not load at all
    # any more, so nothing expressible is forbidden: the refusal is what replaces the silence.
    # si#1422. The missing key is an EXPRESSION rule: a manifest in the old words could still be told by the places they
    # stand at and be read as it always was, and it is refused because two vocabularies for one thing would stay for
    # ever (decided by the maintainer; the way out is one command, named in the message). The rest are diagnoses: a
    # version this kernel does not know, an old word beside the key, which would load and have no effect, and a coordinate
    # that got another name.
    ("treeform", "check_words", "does not say `{key}: {version}`"): EXPRESSION,
    ("treeform", "check_words", "it needs another version of simplon"): DIAGNOSIS,
    ("treeform", "check_words", "which is no whole number"): DIAGNOSIS,
    ("treeform", "check_words", "at the top level, where nothing reads it"): DIAGNOSIS,
    ("treeform", "check_words", "in these words a group holds"): DIAGNOSIS,
    ("treeform", "check_words", "`{yamlwords.OLD_RUNS}:` on "): DIAGNOSIS,
    # si#1422: no kernel body has the old name, so it would be refused as unknown anyway; this one says the new one
    ("treeform", "check_words", "and that command is called `"): DIAGNOSIS,
    # si#450: `gates:` would be a key nothing reads, and the product's suites would not run
    ("treeform", "check_words", "and that list is called `"): DIAGNOSIS,
    # si#450, the level and the type of a test. That each test has both is an EXPRESSION rule: a manifest without them
    # ran, and its report left the test out or put it under a heading its name had by chance (decided by the maintainer,
    # 2026-12-30). A word written twice is one too: it would have meant the word once. The rest are diagnoses: a word no
    # report has a heading for, either key on a task that only plans others, and a `test:suite` its first run would refuse.
    ("testlevels", "check", "every test says its level and its type"): EXPRESSION,
    ("testlevels", "check_form", "runs either an entry of"): DIAGNOSIS,
    # si#848, si#323: a cell per Python version over a command that takes its Python from an image. Every cell would say the
    # same about one version, under the names of several: no verdict about the others
    ("testlevels", "check_form", "to test with each of them, or leave `ci: python:` out"): DIAGNOSIS,
    ("cipipeline", "_refuse_chain_member", "in the `with:` of \'{member.words}\'"): DIAGNOSIS,
    ("load", "_test_kind", "tests nothing itself"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "A manifest maps its top-level keys"): DIAGNOSIS,
    # si#388. An empty document used to load as `{}` - a product with no name and only the catalogue's
    # commands, rc 0 for a file that says nothing.
    ("treeform", "check_no_pre_si344_form", "is empty: it declares no `product:`"): DIAGNOSIS,
    # si#388. A misspelt area (`ic:` for `ci:`) loaded as a product data section and lost its commands
    # without a word; only an area carries `tasks:` or `environments:`, and no data section of the eight
    # reachable manifests carries either (measured 2026-10-13), so it refuses nothing a product meant.
    ("treeform", "check_no_misspelt_area", "which is not an area, yet it carries"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "declares `groups:`, which si#344 replaced"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "which si#344 deleted"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "at the top level; since si#344"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "with the documentation site's keys"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "declares a top-level `site:`. The sites"): DIAGNOSIS,
    # si#1419. A key nothing ever read, so the product that wrote it has no site.
    ("treeform", "check_no_pre_si344_form", "declares `cd: site:`, which is gone"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "declares `images:`, which si#344 folded"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "which si#344 renamed `path:`"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "declares no `kind:`; since si#344"): DIAGNOSIS,
    ("treeform", "check_no_pre_si344_form", "`deploy: source:` names `images:`"): DIAGNOSIS,
    # si#81, and it is DIAGNOSIS by the sorting question rather than by preference. What is refused is a
    # `commands:` declaration that is accepted and INERT: a command of the same name already runs a
    # different body, so the one written here is dead in the tree and nothing said so. That is the same
    # call this census already makes for `hidden` on a group-default namesake and for a `nexus:` block
    # declaring no repositories. It is deliberately NARROWER than `check_every_task_is_used`, which si#53
    # struck: a declared task whose name no command has taken is an offer and still loads.
    ("treeform", "check_no_shadowed_command_declaration",
     "is declared under `{yamlwords.BODIES}:` and instantiated by no task"): DIAGNOSIS,
    ("treeform", "check_coordinate_placement", "is one of the platform's own group names"): EXPRESSION,
    # si#1194 (Marco 2026-12-15): the same rule, widened by one namespace. `runner:` names no top-level group, so
    # until then it was a family, `runner:disk-preflight` under `test` loaded, and a derived job finding the
    # task by body took whichever group came first. EXPRESSION, because such a command would have run: it
    # is a placement that may no longer be said. Measured over the ten reachable manifests before it was
    # written: zero violations (only simplon, firn and cleon-firn place a `runner:` task, all under
    # `support runner` once they take the move). Reach MERGED: it is handed the merged tree with the rest.
    ("treeform", "check_coordinate_placement", "command belongs under `"): EXPRESSION,
    # si#344, the transparent level. All three are DIAGNOSIS: none forbids a shape that would have
    # produced a working product. Two names reaching one command-line path would be two groups the CLI
    # cannot tell apart; a command on a transparent node would have no path at all and, unrefused, would
    # load green and run nowhere; an area section that is not a mapping is an indentation slip.
    ("treeform", "_refuse_a_second_path", "is reached through two transparent nodes"): DIAGNOSIS,
    ("treeform", "elide_transparent", "is transparent and declares `{yamlwords.MEMBERS}:`"): DIAGNOSIS,
    ("treeform", "tree_from_areas", "is not a mapping"): DIAGNOSIS,
    # si#344. A product may not make a node transparent: the CLI would lose a path segment the platform
    # did not decide to drop. The refused manifest assembles a working CLI, a different one.
    ("treeform", "refuse_area_shape", "declares `transparent:`"): EXPRESSION,
    # si#344, decision 5: nothing under ci takes an environment. A ci group made env-first would assemble
    # and run - gated - so this forbids something expressible.
    ("treeform", "refuse_area_shape", "Nothing under `ci:` takes an environment"): EXPRESSION,
    ("treeform", "tree_from_areas", "is neither a phase group nor a data key"): DIAGNOSIS,
    # si#344. `tasks:` written on the area itself: the area is skipped on the command line, so the
    # commands would have no path. Unrefused it reads as a phase group called "commands".
    ("treeform", "tree_from_areas", "stands directly under the area"): DIAGNOSIS,

    # --- tasks/testrun.py: the `suites:` section (si#61) --------------------------------------------
    #
    # ONE OF THE TWO THE TICKET WAS ABOUT IS GONE, AND HOW IT WENT IS THE INTERESTING PART. The census
    # sorts on one question - would the refused manifest have produced a WORKING product? - and for both
    # of them the measured answer was NO, which made both diagnosis and neither a cost. That answer was
    # right and it was not the whole story: TOGETHER they made an impl-only taxonomy - a product whose
    # only test runner is its own, which is every Java product - impossible to write at all, so a Java
    # product shipped a Python test asserting nothing in order to get a report.
    #
    #   - "exactly one suite must declare results: clear": still here, still diagnosis. Nothing but a
    #     clearing gate ever clears the shared results dir - `report()` merges into whatever is already
    #     there - so a taxonomy with no clearing gate merges this run into the last one's forever.
    #   - "an 'impl' suite cannot declare 'results'": GONE (si#61). It was diagnosis on a true reading -
    #     `Gate.clears` said True while `assess_gate` returned on the impl branch before the clear was
    #     reached, so the declaration counted and did nothing - and the repair was aimed at the wrong
    #     half. A key that is accepted and inert should be MADE to work where it can be; refusing it was
    #     only defensible while some other gate could carry the clear, and for an impl-only product none
    #     could. The impl branch honours the clear now, so there is nothing left to refuse. The raise
    #     site below is the same one, minus that key: `junit`, `args` and `preamble` are still inert on
    #     a gate the kernel only calls for an rc.
    #
    # Both halves stay measured against the mechanism in `test_suites_impl_only.py`, which is also where
    # the lesson is recorded: a refusal classified as diagnosis is not thereby free. Diagnosis is a
    # statement about the manifest that was refused; what the SET of refusals makes unsayable is a
    # separate question, and this census does not answer it.
    ("testrun", "_str", "is required"): DIAGNOSIS,
    ("testrun", "_str", "must be a non-empty string"): DIAGNOSIS,
    ("testrun", "_gate", "each suite must be a mapping"): DIAGNOSIS,
    # Both of these WIDENED with si#106's third gate kind and neither is a new refusal: a gate still
    # declares exactly one kind - `command:` is now one of the three it may be - and the opacity lock
    # still refuses the keys that do nothing on a gate the kernel runs for an rc alone. The one thing
    # that moved is `preamble`, which is inert on an `impl:` gate and MEANS something on a `command:`
    # one (the build that must succeed before the test command may run), so it is refused only where it
    # is still inert. The census key follows the message rather than the other way round.
    ("testrun", "_gate", "declare exactly one of 'suite'"): DIAGNOSIS,
    ("testrun", "_gate", "suite cannot declare"): DIAGNOSIS,
    ("testrun", "_gate", "'results' must be"): DIAGNOSIS,
    # A pytest gate with no `junit:` is not refused for tidiness: the name is spliced into the argv, and
    # an empty one leaves `--junit-xml=` pointing at the reports DIRECTORY. Measured beside the two above.
    ("testrun", "_gate", "must declare its own 'junit' file name"): DIAGNOSIS,
    ("testrun", "declared", "section is missing or is not a mapping"): DIAGNOSIS,
    ("testrun", "declared", "must be a non-empty list"): DIAGNOSIS,
    ("testrun", "declared", "names a suite twice"): DIAGNOSIS,
    # The one refusal in this section that costs a product something. Two gates each taking the same
    # passthrough `-k` is a coherent thing to declare and the manifest would load and run; what the
    # kernel refuses is the RESULT - an expression written for one suite filters the other down to
    # nothing and still reports green. Same shape as the `stop_on_failure` disagreement above.
    ("testrun", "declared", "at most one suite may declare args: true"): EXPRESSION,
    ("testrun", "declared", "exactly one suite must declare results:"): DIAGNOSIS,
    ("testrun", "declared", "is not the FIRST suite"): DIAGNOSIS,
    ("testrun", "declared", "'{SECTION}.report' must be a mapping"): DIAGNOSIS,
    ("testrun", "declared", "must be a list of result dirs"): DIAGNOSIS,
    ("testrun", "declared", "holds a non-path entry"): DIAGNOSIS,
    # si#1324: the command that collects the logs, without the directory it leaves them in, or misspelt.
    ("testrun", "declared", "names the command that writes the logs"): DIAGNOSIS,
    ("cipipeline", "_logs", "names no command of the manifest"): DIAGNOSIS,

    # --- the six modules the population was short by (si#53) -----------------------------------------
    #
    # si#61 added `tasks/testrun.py` because somebody hit it. si#53 derived the population instead, and
    # the same shape came back six more times: every module below refuses a product manifest on its
    # content alone, before any tool is consulted, exactly as `testrun.declared` does. They were outside
    # a census that published a total, and the block at the top of this module used to name one of them -
    # "an image without a pin" - as the example of what is NOT in the population. The pin is decided on a
    # manifest string with nothing running. It was never run time.
    #
    # `nexusproxy` (the `nexus:` section), `tasks/claudeplugins.py` (`claude:`), `tasks/image.py`
    # (`images:`), `tasks/site.py` (`site:`), `workflowgen` (`workflows:`) and `docker.pinned_image`
    # (reached from `site.declared`, deciding the `site.image:` string) - and every one of those sections
    # is declared by a real product manifest today.

    # --- docker.pinned_image: the image string a manifest section pins ---------------------------------
    #
    # An unpinned image and `:latest` BOTH build. What they produce depends on the day, which is the
    # whole content of si#47 - and si#47 is also why these are REACH_MERGED rather than an exemption: the
    # kernel pinned its own three unpinned images rather than keep the rule for products only.
    ("docker", "pinned_image", "must pin a version ('<image>:<tag>')"): EXPRESSION,
    ("docker", "pinned_image", "not the moving tag 'latest'"): EXPRESSION,
    # These two are the malformed halves of the same key - `foo:` and a digest that is not one. Nothing
    # would have been built at all, so they take nothing away.
    ("docker", "pinned_image", "has no usable tag"): DIAGNOSIS,
    ("docker", "pinned_image", "carries a broken digest"): DIAGNOSIS,

    # --- nexusproxy: the `nexus:` section (netctl declares one) ----------------------------------------
    ("nexusproxy", "declared", "section is missing or is not a mapping"): DIAGNOSIS,
    ("nexusproxy", "declared", "proxy_repositories' must be a list"): DIAGNOSIS,
    # "declares none" is the accepted-and-inert shape, not a taste: the message says what the empty list
    # buys - a `cleanup` that reports success while the blob store grows. A declaration that renders
    # nowhere is diagnosis by this census's own question.
    ("nexusproxy", "declared", "proxy_repositories' declares none"): DIAGNOSIS,
    # The one refusal in this section that costs a product something. A REST listing path is a coherent
    # thing to declare and the product would run; what the kernel refuses is the RESULT - a listing
    # answers 200 on an instance serving nothing, so `serving` would be green on a dead Nexus. Same shape
    # as testrun's `args: true` rule, and the `nexus:` section is product data the kernel goes through
    # unchanged, so "the kernel too" is a real statement here.
    ("nexusproxy", "declared", "content_probe_path' must be a CONTENT path"): EXPRESSION,
    ("nexusproxy", "declared", "each entry must be a mapping with 'name', 'format' and 'api'"): DIAGNOSIS,
    ("nexusproxy", "declared", "must name 'name', 'format' and 'api'"): DIAGNOSIS,
    ("nexusproxy", "_text", "is missing or empty"): DIAGNOSIS,

    # --- tasks/claudeplugins.py: the `claude:` section (netctl declares one) ---------------------------
    ("claudeplugins", "declared", "section is not a mapping"): DIAGNOSIS,
    ("claudeplugins", "declared", "marketplaces' must be a mapping"): DIAGNOSIS,
    ("claudeplugins", "declared", "plugins' must be a list"): DIAGNOSIS,
    ("claudeplugins", "declared", "must be a mapping with 'source' and 'repo'"): DIAGNOSIS,
    # Not a rule about what a product may say - nothing but github is implemented, so the refused
    # manifest names a mechanism that does not exist.
    ("claudeplugins", "declared", "only source 'github' is supported"): DIAGNOSIS,
    ("claudeplugins", "declared", "repo must be 'owner/name'"): DIAGNOSIS,
    ("claudeplugins", "declared", "must be 'name@marketplace'"): DIAGNOSIS,
    ("claudeplugins", "declared", "names undeclared marketplace"): DIAGNOSIS,
    # si#396: `requires:` names the executables the plugins run. A value that is not a list of names
    # checks nothing a product meant - `requires: node` would iterate as four letters - so refusing it
    # takes nothing away. Whether the named executable IS on PATH consults the machine: run time, not here.
    ("claudeplugins", "required", "must be a list of executable names"): DIAGNOSIS,
    # si#525: the effective set. An exclusion of nothing is a typo, and an empty set is not what a product
    # that turned the `claude` toolchain on asked for - the way out is to turn it off, and the message says so.
    ("claudeplugins", "effective", "must be a list of 'name@marketplace' ids"): DIAGNOSIS,
    ("claudeplugins", "effective", "which is not in the default - nothing to exclude"): DIAGNOSIS,
    ("claudeplugins", "effective", "so the effective plugin set is empty"): DIAGNOSIS,
    # A `claude:` section with no `claude` toolchain is a declaration nothing reads (final review, si#525).
    ("claudeplugins", "effective", "but 'claude' is not in"): DIAGNOSIS,
    # si#583. `auto_install:` that is not a bool: a quoted "false" read loosely is truthy and would install
    # what the product said not to, so it could not have produced the working product it asked for.
    ("claudeplugins", "effective", "auto_install' is true or false"): DIAGNOSIS,
    # si#590. A key the section does not read, at the top or in a marketplace entry. It never did anything,
    # so it could not have done what its author meant: `auto_instal: false` left the install on, `rev:` left
    # the marketplace unpinned. Over the nine reachable manifests it refuses none.
    ("claudeplugins", "_refuse_unknown_keys", "declares unknown key"): DIAGNOSIS,
    # --- tasks/profiles.py: the `toolchains:` list (si#525) -------------------------------------------
    # An unknown name is refused rather than read as "off": a misspelt `Claude` would turn Claude support
    # off without a word. A duplicate has no second meaning, and a scalar would iterate as letters.
    ("profiles", "declared_toolchains", "must be a list of toolchain names"): DIAGNOSIS,
    ("profiles", "declared_toolchains", "names '{entry}' twice"): DIAGNOSIS,
    ("profiles", "declared_toolchains", "is not a toolchain the kernel supports"): DIAGNOSIS,
    ("claudeplugins", "required", "is not an executable name"): DIAGNOSIS,

    # --- adapters/gh.py: the `gh:` section, the extensions `support install` installs (si#630) ---------
    # A `gh:` section without the `gh` toolchain is a declaration nothing reads, the `claude:` case again.
    ("gh", "declared_extensions", "but 'gh' is not in 'toolchains:'"): DIAGNOSIS,
    # A scalar section or list would iterate as letters; an unknown key (`extension:`) installs nothing
    # without a word, so neither could have produced what its author meant.
    ("gh", "declared_extensions", "must be a mapping with 'extensions:'"): DIAGNOSIS,
    ("gh", "declared_extensions", "declares unknown key(s)"): DIAGNOSIS,
    ("gh", "declared_extensions", "must be a list of 'owner/repo'"): DIAGNOSIS,
    # An entry gh could not resolve to a repository, and a repository named twice (two pins would re-pin
    # each other on every run).
    ("gh", "declared_extensions", "is not 'owner/repo' or"): DIAGNOSIS,
    ("gh", "declared_extensions", "names '{extension.repo}' twice"): DIAGNOSIS,

    # --- adapters/nodetool.py: the `node:` section, the Node `support install` installs (si#921) -------
    # The kernel pins no Node of its own, so a declared `node` toolchain without a version has nothing to
    # install; a version that is not x.y.z names no release archive. A `node:` section without the toolchain
    # is a declaration nothing reads, the `gh:` case again.
    ("nodetool", "declared_version", "there is no `node: {{ version:"): DIAGNOSIS,
    ("nodetool", "declared_version", "is not a release of the form"): DIAGNOSIS,
    ("nodetool", "declared_version", "`node:` is set but `node` is not in `toolchains:`"): DIAGNOSIS,

    # --- adapters/systempackages.py: the system_packages: section (si#935) ------------------------------
    # A scalar section or list would iterate as letters; an unknown key (`atp:`) installs nothing without a
    # word; a scalar manager value is no list of names. None could have produced what its author meant.
    ("systempackages", "declared", "must be a mapping of package manager to package list"): DIAGNOSIS,
    ("systempackages", "declared", "declares unknown key(s)"): DIAGNOSIS,
    ("systempackages", "declared", "must be a list of package names"): DIAGNOSIS,
    # A name twice has no second meaning; two pins of one name would contradict each other.
    ("systempackages", "declared", "names '{package.name}' twice"): DIAGNOSIS,
    # An entry the package manager would not read as one package: empty, `name=`, split by whitespace into
    # two arguments, or read as an option.
    ("systempackages", "_package", "is not a package name or name=version"): DIAGNOSIS,
    ("systempackages", "_package", "contains whitespace, which would split it"): DIAGNOSIS,
    ("systempackages", "_package", "starts with '-', which the package manager reads as an option"): DIAGNOSIS,
    # Homebrew has no name=version form, and a tap prefix names a tap, not a formula.
    ("systempackages", "_package", "pins a version, and Homebrew has no name=version form"): DIAGNOSIS,
    ("systempackages", "_package", "is not a Homebrew formula name"): DIAGNOSIS,
    # What `sudo apt-get install -y` reads as something other than this package (measured, si#935): an
    # architecture, release, glob or path; a trailing '-' REMOVES the package; a '.deb' installs a file from
    # disk; a pin that is no version. apk names are measured in alpine:3.20 and read by their own rule.
    ("systempackages", "_package", "is not a plain package name"): DIAGNOSIS,
    ("systempackages", "_package", "is not an apk package name"): DIAGNOSIS,
    ("systempackages", "_package", "ends in '-', which apt reads as 'remove this package'"): DIAGNOSIS,
    ("systempackages", "_package", "ends in '.deb', which apt installs as a file from disk"): DIAGNOSIS,
    ("systempackages", "_package", "which is not a package version"): DIAGNOSIS,

    # --- manifest/documents.py: `documents:`, the AsciiDoc documents (si#1499). Each of them names nothing that could be
    # rendered, or holds a key no reader would look up; `tasks/docs.py` adds what the tree beside it says -----------
    ("documents", "check_retired", "is gone (si#1499)"): DIAGNOSIS,
    ("documents", "declared", "names no document"): DIAGNOSIS,
    ("documents", "declared", "it takes `source:` and `files:`"): DIAGNOSIS,
    ("documents", "declared", "takes `formats:` and nothing else"): DIAGNOSIS,
    ("documents", "declared", "and docToolchain writes"): DIAGNOSIS,
    ("documents", "_inside", "is no path below the product root"): DIAGNOSIS,
    ("docs", "_wanted", "is not read any more (si#1499)"): DIAGNOSIS,
    ("docs", "_wanted", "the manifest names no documents"): DIAGNOSIS,
    ("docs", "_wanted", "names what is not there"): DIAGNOSIS,

    # --- tasks/image.py: `artifacts:` entries of `kind: image` (agile-cockpit declares one) ---
    ("image", "declared", "section is missing or is not a mapping - declare the registry"): DIAGNOSIS,
    ("image", "declared", "no image '{name}' in the"): DIAGNOSIS,
    # si#347, firn's two-platform image. Every one of these is a declaration buildx could not carry out:
    # a platform string it refuses, a name it cannot use for a bake target, a context nothing declares or
    # that leads back to itself. Three more were written and DELETED instead of entered here, by the
    # "would deleting be cheaper than guarding" question: an empty `platforms:` list and a platform or
    # context listed twice build a working image, so they are read (as absent, and once) rather than
    # refused; and "a context needs a constant `tag:`" became a derivation - the context is named under
    # the tag its own build would use, so a Dockerfile with `ARG VERSION` before FROM is not forbidden.
    ("image", "_platforms", "is not '<os>/<arch>[/<variant>]'"): DIAGNOSIS,
    ("image", "_bake_name", "cannot name a buildx bake target"): DIAGNOSIS,
    ("image", "_contexts", "contexts form a cycle"): DIAGNOSIS,
    ("image", "_contexts", "is not an image in the '{SECTION}:' section"): DIAGNOSIS,
    # si#343: a file context hands the build the file's directory, so a `file` with no `path:` has none to hand.
    ("image", "_file_contexts", "is a `file` and declares no `path:`"): DIAGNOSIS,
    # si#664: one name in `contexts:` and `build_contexts:` asks for two contexts under one name; the build
    # takes one, so as written one declaration would be dropped unsaid. Over the 8 reachable manifests
    # (GitHub API, 2026-11-14) only biz-cockpit declares `build_contexts:`, and its name is in no `contexts:`.
    ("image", "_directory_contexts", "is named by both `contexts:` and `build_contexts:`"): DIAGNOSIS,
    # si#1127 (Marco, 2026-12-14): `visibility:` is what `release:image` holds the ghcr.io package to after the
    # push. DIAGNOSIS, both. GitHub's packages API answers `private` or `public` and nothing else (measured
    # 2026-12-14), so any other value is a check that could never hold; and on a registry that is not ghcr.io
    # there is no package to ask, so the key would stand unheld with no word said - a declared check silently
    # skipped is the missing capability faked. Neither forbids a working publish: drop the key and it publishes
    # as before. Over the ten reachable manifests (GitHub API, 2026-12-14) none declares the key, which is new.
    ("image", "_visibility", "is not private or public"): DIAGNOSIS,
    ("image", "_visibility", "can be held only on {GHCR}"): DIAGNOSIS,

    # --- artifactsection.py and the generated artifactschema.py (si#344 B2) --------------------------------
    # DIAGNOSIS, all of them. An `artifacts:` that is not a mapping, an entry that is not one, a kind the
    # catalogue does not declare, a key the kind does not take (it would be ignored: a typo'd `platfroms:`
    # builds one platform with no word said), a key written with no value, and a value no reader can use (a
    # bool or a list where a string or number belongs, a string where a list belongs, a mapping of lists
    # where build arguments belong) - each describes no artifact a reader could have used as written.
    # Marco ruled the unknown key and the bool/null cases diagnosis (2026-10-12), and measured on the same day
    # over the 8 reachable manifests (live, through the GitHub API) and the 8 frozen fixtures: no entry carries
    # one of them. A number is NOT refused (decision A): the readers always read it with `str(...)`.
    # The shape refusals are raised in the GENERATED module; their wording is the template's
    # (src/firn/templates/schema.firnt), so these fragments are second sources of it.
    ("artifactsection", "check", "must be a mapping of artifact name to its entry"): DIAGNOSIS,
    ("artifactsection", "check", "is not a mapping - an artifact declares"): DIAGNOSIS,
    ("artifactsection", "check", "which the catalogue does not declare; the kinds are"): DIAGNOSIS,
    # An entry with no `kind:` at all: its own sentence, so the reader is not told "`kind: None`".
    ("artifactsection", "check", "declares no `kind:`; every entry names one"): DIAGNOSIS,
    # `entry` is the use-time half, reached from `tasks.image.declared`: the entry is a mapping, of a kind the
    # kernel knows, and of the kind the task reads or one that refines it. A wrong kind is a manifest whose
    # task would read keys the entry does not have - nothing built, nothing published.
    ("artifactsection", "entry", "is not a mapping - an artifact declares"): DIAGNOSIS,
    ("artifactsection", "entry", "names no kind this kernel knows"): DIAGNOSIS,
    ("artifactsection", "entry", "declares no `kind:`; the kinds are"): DIAGNOSIS,
    ("artifactsection", "entry", "and this command reads a"): DIAGNOSIS,
    # What a reader NEEDS, from the model (`NEEDS`): a missing one is a command that cannot run as declared.
    # One site for all ten readers; it replaces `image._str`'s "is required" and the hand-written presence
    # loops of the four package readers (those were inline, outside the census, and are gone).
    ("artifactsection", "entry", ":`, which "): DIAGNOSIS,
    ("artifactschema", "_known", "is not a key of the"): DIAGNOSIS,
    ("artifactschema", "_typed", "is written with no value"): DIAGNOSIS,
    ("artifactschema", "_typed", "must be a non-empty string or a number"): DIAGNOSIS,
    ("artifactschema", "_typed", "must be a list of non-empty strings"): DIAGNOSIS,
    ("artifactschema", "_typed", "must be a mapping of name to value"): DIAGNOSIS,
    ("artifactschema", "_typed", "must be a scalar, not"): DIAGNOSIS,
    # si#1371: a yes that is neither true nor false says nothing, and `executable:` without a url reaches no reader
    ("artifactschema", "_typed", "must be true or false"): DIAGNOSIS,
    ("artifactsection", "check", "`executable:` is read by `build:fetch`"): DIAGNOSIS,

    # --- manifest/sources.py: the `sources:` section, the submodules a job checks out (si#873) --------
    # Every one is a diagnosis: a scalar, an unknown key, a path outside the checkout or a path twice is a
    # section no reader could act on as its author meant, and each message says where and the way out.
    ("sources", "declared", "`sources:` must be a list of"): DIAGNOSIS,
    ("sources", "declared", "is not a mapping - a source declares"): DIAGNOSIS,
    ("sources", "declared", "declares unknown key"): DIAGNOSIS,
    ("sources", "declared", "declares no `submodule:`"): DIAGNOSIS,
    ("sources", "declared", "must be a non-empty relative path"): DIAGNOSIS,
    ("sources", "declared", "must not contain '..'"): DIAGNOSIS,
    ("sources", "declared", "`secret:` must be a variable name"): DIAGNOSIS,
    ("sources", "declared", "names the submodule"): DIAGNOSIS,

    # --- manifest/merge.py: the `merge:` section, the switch for the derived auto-merge workflow (si#874) -----
    # A diagnosis: the section has one value, and the message names it. Nothing was said that could have worked.
    ("merge", "declared", "`merge:` must be"): DIAGNOSIS,

    # --- manifest/handoffs.py: `handoffs: cache`, files between the jobs of a run (si#1389) --------------------
    # Diagnoses: the section has one value, and the message names it; and a job of the name the kernel's own last job
    # has would be written twice under one key, where YAML keeps the later one and the product's never runs.
    ("handoffs", "declared", "`handoffs:` must be"): DIAGNOSIS,
    ("workflowgen", "_cleanup_job", "the name of the job"): DIAGNOSIS,
    # A diagnosis: GitHub starts no job of such a file, whatever stands in it.
    ("workflowgen", "_within_the_limit", "bytes, and GitHub starts no job"): DIAGNOSIS,
    ("workflowgen", "_ids_fit", "characters, and GitHub starts no job"): DIAGNOSIS,

    # --- tasks/site.py: the `site:` section (three products declare one) ------------------------------
    ("site", "declared", "section is missing or is not a mapping - declare the pinned hugo image"):
        DIAGNOSIS,
    # The theme pin, si#47's other half. An unpinned module and a version QUERY both build a site; what
    # they build depends on the day. The kernel's own site pins its theme through this same code, so the
    # rule holds the kernel with the product.
    ("site", "_pinned_theme", "'theme' must pin a version"): EXPRESSION,
    ("site", "_pinned_theme", "which is a query rather than a version"): EXPRESSION,
    # The malformed halves: nothing before the '@', nothing after it.
    ("site", "_pinned_theme", "names no module before the '@'"): DIAGNOSIS,
    ("site", "_pinned_theme", "pins an empty version"): DIAGNOSIS,
    ("site", "_str", "is required"): DIAGNOSIS,
    ("site", "_str", "must be a non-empty string"): DIAGNOSIS,

    # --- workflowgen: the `workflows:` section (simplon's own manifest declares one) -------------------
    ("workflowgen", "parse", "must be a non-empty mapping of workflow name"): DIAGNOSIS,
    ("workflowgen", "_workflow", "must be a mapping, not {type(body)"): DIAGNOSIS,
    # An empty `exception:` (before si#864 an empty `handwritten:`) would generate nothing and work. The kernel
    # demands the SENTENCE, which is the same call as `missing help` on a command - and made in the same place, over
    # a merged surface the kernel's own manifest goes through.
    ("workflowgen", "_exception", "must say why no datum expresses this workflow"): EXPRESSION,
    # si#864 review F3: `exception: true` or a list would have declined the file as `str()` of it; refused as no
    # sentence, beside the empty reason and for its reason.
    ("workflowgen", "_exception", "must be a sentence saying why"): EXPRESSION,
    # si#864, spec 2026-11-22 section 6.3: an entry that writes `jobs:` or `on:` must say `exception: "<why>"`. The
    # refused entry would have rendered a working workflow, so EXPRESSION. Measured 2026-12-12 over the GitHub API,
    # the ten reachable manifests: firn's `workflows: release:` (one job, seven steps) and secure-windows-images'
    # `workflows: ci:` (one job, two steps, its own `on:`) are refused; biz-cockpit is refused by the retired word
    # below; simplon's `handoff-canary` carried the exception until si#1119 retired it; the other six declare no
    # `workflows:` section. The fix cost per product is one line, or the
    # migration that derives the workflow instead (#892-#899). Reopens when a product needs a workflow-level key
    # the kernel cannot derive and the Exception's reason cannot name a ticket.
    ("workflowgen", "_workflow", "and is no Exception (si#864)"): EXPRESSION,
    # si#864: `handwritten:` is folded into `exception:`; the retired word fails loudly rather than being read as an
    # alias (CLAUDE.md). The refused manifest worked before, so EXPRESSION. Measured 2026-12-12: biz-cockpit's
    # `workflows: publish:` is the one reachable entry that writes it; the fix is the one-word rename.
    ("workflowgen", "_workflow", "is retired (si#864)"): EXPRESSION,
    # GitHub itself requires a runner: a file without one is not a workflow that runs differently, it is a
    # file that never runs. (The trigger's refusal moved to `releasepipeline.refuse_untriggered_rollouts`, si#786.)
    ("workflowgen", "_workflow", "`jobs:` must be a non-empty mapping"): DIAGNOSIS,
    # si#864 review F1: beside a declining `exception:` every key but `path:` is refused - a misspelt `jbos:` or a
    # `permissions:` would be read by nothing, so the refused manifest had no working meaning for it.
    ("workflowgen", "_workflow", "so it cannot also declare"): DIAGNOSIS,
    # si#862 retired `release:`, `emulates:` and `timeout_minutes:` under `workflows:`, and a workflow-level machine
    # beside the release: the release is derived from the ReleaseTask, whose `ci:` holds the three. Nothing reads
    # the keys any more, so each would be ignored silently and the release would run elsewhere, without an emulator
    # or under another limit than the one written. One refusal names every retired key the entry writes.
    ("workflowgen", "_refuse_retired_keys", "si#862 retired these keys"): DIAGNOSIS,
    # si#490's `_release_key`, `_emulates`, `_release_timeout` and `_release_extras` are gone with the keys they
    # read (si#862); what they refused beside the release is `releasepipeline._refuse_beside_the_release` now, and
    # the value checks of `ci: emulates:` and `ci: timeout_minutes:` are the loader's (`_ci_emulates`,
    # `_ci_timeout`), as on a CI leaf.
    # #722, si#863: on a runner kind with `can_emulate = false` (an LXC runner) the registration is refused with
    # `permission denied`, so the release job would fail in its first step; the message names both ways out.
    ("workflowgen", "_refuse_emulates_where_it_cannot_register", "asks the release job to register emulation"):
        DIAGNOSIS,
    # si#719 struck the EXPRESSION rule that stood here (`permissions:` beside `release:` lowering
    # `contents`/`packages`): the write scopes are the derived job's own block now, so a lower workflow
    # default takes nothing from the release and there is nothing left to guard.
    ("workflowgen", "_job", "must be a mapping, not {type(spec)"): DIAGNOSIS,
    ("workflowgen", "_runs_on", "declares no `runs-on:`"): DIAGNOSIS,
    # si#266. Both are diagnosis: a list with a number in it, or a bool, is not a runner label in
    # any reading GitHub has - and the old behaviour was to coerce it with `str()` and emit a
    # label no runner can carry, so the job queued for ever with nothing said anywhere.
    ("workflowgen", "_runs_on", "is a list of runner LABELS"): DIAGNOSIS,
    ("workflowgen", "_runs_on", "is a label, a list of labels, or GitHub's"): DIAGNOSIS,
    ("workflowgen", "_job", "`steps:` must be a non-empty list"): DIAGNOSIS,
    ("workflowgen", "_job", "`checkout:` is true or false"): DIAGNOSIS,
    ("workflowgen", "_step", "must be a mapping, not {type(item)"): DIAGNOSIS,
    ("workflowgen", "_step", "declares neither `command:` nor a verbatim"): DIAGNOSIS,
    ("workflowgen", "_step", "a verbatim step needs `uses:` or `run:`"): DIAGNOSIS,
    ("workflowgen", "_step", "already gives this step its body"): DIAGNOSIS,
    ("workflowgen", "_step", "`params:` must map parameter names to values"): DIAGNOSIS,
    ("workflowgen", "_declared_trigger", "declares the trigger twice"): DIAGNOSIS,
    ("workflowgen", "_check_path", "must be relative to the product root"): DIAGNOSIS,
    ("workflowgen", "_check_path", "must be under '{DIRECTORY}/'"): DIAGNOSIS,
    ("workflowgen", "_check_path", "must end in .yml or .yaml"): DIAGNOSIS,
    ("workflowgen", "_reject_duplicate_paths", "one file has one owner"): DIAGNOSIS,
    # si#1334: the job would be red at its first start, since the machine runs no Linux container and the launcher
    # reads the model with one. si#1458: left for a job that says `checkout: false`, since the manifest a Linux job of the
    # run hands on goes into the checkout the kernel makes.
    ("workflowgen", "_refuse_a_machine_without_the_start", "cannot run a Linux container"): DIAGNOSIS,
    # si#292. `ref: '#v1'` has no reading: the `#` is the CLI's separator between repo and ref, so a
    # value carrying it would reach `marketplace add` as `o/r##v1`. Refused rather than stripped,
    # because a value silently edited before use is one the manifest no longer describes.
    ("claudeplugins", "declared", "`ref:` is the branch or tag alone"): DIAGNOSIS,
    # The rollout flow. All six are shapes with no reading: a stage that is not a mapping, one that names
    # no environment, one that names an environment twice (two jobs with one key - the FILE would be
    # invalid, not merely odd), a non-boolean `approval:`, a key a stage does not take, and a `flow:`
    # that is not an ordered list.
    #
    # TWO REFUSALS WERE WRITTEN HERE AND STRUCK, and both were expression rules by CLAUDE.md's first
    # question. `deploys: local` reads as obviously wrong for a pipeline and is something a product with
    # a locally-building backend might legitimately mean - and the case it IS wrong for already refuses
    # in `PortainerBackend.deploy`, with more context. `flow:` beside `jobs:` would have forbidden a
    # rollout plus a product's own notification job, which is si#267's lesson repeated: the generated
    # stages carry stable names, so a product hangs `needs:` on one and keeps its own file.
    ("workflowgen", "_stages", "is the ORDERED list of environments"): DIAGNOSIS,
    ("workflowgen", "_stages", "must be a mapping naming `to:`"): DIAGNOSIS,
    ("workflowgen", "_stages", "declares no `to:`"): DIAGNOSIS,
    ("workflowgen", "_stages", "a second time; a stage is one environment, once"): DIAGNOSIS,
    ("workflowgen", "_stages", "`approval:` is true or false"): DIAGNOSIS,
    # si#1469: a `depends_on:` that names no command could run none.
    ("workflowgen", "_stages", "is a list of this product's commands that must succeed"): DIAGNOSIS,
    ("workflowgen", "_stages", "which a stage does not take"): DIAGNOSIS,
    # si#267. All three are values with no reading: `derive: 7` names no group, `derive: [3]` names no
    # group either, and a step that is both a derived block and a step of its own has two bodies - the
    # same refusal `command:` beside `uses:` already carries, four lines up.
    #
    # WHAT IS DELIBERATELY NOT HERE is the refusal the first draft of si#267 carried: a job-level
    # `derive:` would have had to refuse `steps:` beside it, and that WOULD have been an expression
    # rule - a product wanting the derived pipeline plus a Check Run reporter of its own was saying
    # something a kernel could have honoured. Moving the derivation onto a step removed the rule instead
    # of justifying it, which is what "would deleting be cheaper than guarding" asks for.
    ("workflowgen", "_derived_groups", "names the command GROUPS whose leaves"): DIAGNOSIS,
    ("workflowgen", "_derived_groups", "takes group NAMES, and {item!r}"): DIAGNOSIS,
    ("workflowgen", "_step", "stands in for every step the named groups imply"): DIAGNOSIS,

    # --- cipipeline: the derived ci.yml (si#858), reached since `support github workflows` derives it for a
    # product that declares no `workflows: ci:`. Every one is a diagnosis: the workflow it refuses would fail
    # on a missing file, run a leaf nobody ruled on, or go green over nothing.
    ("workflowgen", "require_unattended", "does not say whether it can run with nobody watching"): DIAGNOSIS,
    ("cipipeline", "_refuse_consumers_of_absent_producers", "is not run by the CI"): DIAGNOSIS,
    ("cipipeline", "order", "_cycle(leaves, before, done)"): DIAGNOSIS,
    ("cipipeline", "_job", "_nothing_to_run(manifest, selection, path)"): DIAGNOSIS,
    ("cipipeline", "_refuse_producers_moved_last", "runs after all the other leaves (`after_all`)"): DIAGNOSIS,
    # si#1113, its mirror: a `before_all` leaf runs ahead of every other leaf, so one consuming what another leaf of the
    # run produces would run before its producer and fail on the missing file, tolerated and unsaid.
    ("cipipeline", "_refuse_consumers_moved_first", "runs ahead of all the other leaves (`before_all`)"): DIAGNOSIS,
    # si#860 final review: with `workflows: ci:` declared, ci.yml is the product's own, so a variant key on a
    # push leaf shapes nothing - the reasoning of a `ci:` key on a command no derived CI selects (si#858).
    ("cipipeline", "_refuse_variants_nobody_derives", "the kernel derives none, and the key would do nothing"):
        DIAGNOSIS,
    # si#860 final review: a cell leaf would produce its artifact once per cell, and a run hands it over once.
    ("cipipeline", "_refuse_cell_producers", "so it runs once per cell and would"): DIAGNOSIS,
    # si#861: a gate member runs in its gate's file with nobody watching, so one that may not, one that opts out
    # of a main job it is not in, or one whose cadence or cells its gate's file already decides would not run as
    # written; and artifacts do not cross workflow files, so a hand-off between a gate and another run would
    # fail on a missing file.
    ("cipipeline", "_refuse_member", "with nobody watching, and it declares `unattended: false`"): DIAGNOSIS,
    ("cipipeline", "_refuse_member", "membership already keeps it out of the main job"): DIAGNOSIS,
    ("cipipeline", "_refuse_member", "the gate's file decides when and where it runs"): DIAGNOSIS,
    # si#861 Task 5 review: a gate whose members all run `after_all` has a gated job that verifies nothing, and a
    # member's variant key where its gate's file is the product's own shapes nothing.
    ("cipipeline", "gates", "would verify nothing and only report on it"): DIAGNOSIS,
    ("cipipeline", "_refuse_variants_in_owned_gates", "and the key would shape nothing there"): DIAGNOSIS,
    ("cipipeline", "_refuse_members_consuming_from_outside", "so the gated run would fail on a missing file"):
        DIAGNOSIS,
    ("cipipeline", "_refuse_consumers_of_absent_producers", "so the run would fail on a missing file"): DIAGNOSIS,
    # si#887: a derived leaf whose task cannot run without a parameter that neither `with:` nor `ci: { params: }`
    # binds would be red in every run; the refusal names the command, the parameter and both ways out.
    ("cipipeline", "_refuse_unbound_required", "its step would be red in every run"): DIAGNOSIS,
    # si#993 (decision A, Marco 2026-12-08): an aggregate's `ci: platforms:` runs its members as the steps of one
    # matrix job. The diagnoses mirror the gate's: a member that may not run unwatched, opts out of a main job it
    # is not in, or carries a placement the matrix job already decides (a macOS or Windows cell also has no binfmt
    # for `emulates:`); a matrix job that would run nothing because every member is `after_all`; an artifact
    # handed into the job (each cell builds on its own tree) or out of it (produced once per cell, handed over
    # once); and a matrix job whose file is the product's own, where the key would shape nothing.
    ("cipipeline", "_refuse_chain_member", "so it runs in a matrix job with nobody watching"): DIAGNOSIS,
    ("cipipeline", "_refuse_chain_member", "the skip would not keep it out of the matrix job"): DIAGNOSIS,
    ("cipipeline", "_refuse_chain_member", "the aggregate's matrix job decides when and where it runs"): DIAGNOSIS,
    # si#1018 F1: under an aggregate's `routes:`, DELIVERY_ROUTE in a member's own `ci: env:` wins over the cell's (a
    # step's env over its job's), so every cell would run that member on one route under another route's name.
    ("cipipeline", "_refuse_chain_member", "a member's env is its own step's and wins over the cell's"): DIAGNOSIS,
    ("cipipeline", "chains", "so the matrix job of `{words}` would run nothing"): DIAGNOSIS,
    # si#1319: two silent defects. A publishing leaf in a matrix job's cells has a token that only reads, so it is red in
    # each (one with a secret of its own is let stand); a member of the release with an axis or a machine of its own, an
    # aggregate or a leaf, ran once in the release's job. No reachable release plans one (measured 2026-12-23).
    ("cipipeline", "_refuse_publishing_in_cells", "so it would fail in every cell"): DIAGNOSIS,
    # si#1190: EXPRESSION - a pull request per push would work, but its content would come from code nobody merged
    ("cipipeline", "_refuse_opening", "opens pull requests, and"): EXPRESSION,
    ("releasepipeline", "refuse_what_folds", "so it would run once and not on each of them"): DIAGNOSIS,
    ("releasepipeline", "refuse_what_folds", "would not run on that one"): DIAGNOSIS,
    # si#1286: a release per platform. Two rules cost a statement that could have worked, a second release in one
    # manifest: EXPRESSION, for the reason `_the_release` is one below, and measured over every reachable manifest:
    # none declares `ci: platforms:` under `ci release`. The rest name a job that would never run, a member that would
    # be skipped or red in every cell, a key nothing reads, or a job of whose two one would be lost.
    ("releasecells", "_refuse_a_second_release", "each derives release.yml, and a file has one owner"): EXPRESSION,
    ("releasecells", "_refuse_a_second_release", "more than one aggregate under `ci release` declares"): EXPRESSION,
    ("releasecells", "declared", "so there are no cells to take files from"): DIAGNOSIS,
    ("releasecells", "declared", "does not build (its `ci: platforms:` are"): DIAGNOSIS,
    ("releasecells", "_refuse_a_member_that_cannot_run", "cannot run in the release unattended"): DIAGNOSIS,
    ("releasecells", "_refuse_a_member_that_cannot_run", "is started with no version to hand it"): DIAGNOSIS,
    # What a dry run may run, a tag nothing hands over, and an artifact that is not where a kernel task reads it: each
    # would show on the real run only, or not at all.
    ("releasecells", "_refuse_an_unsaid_publish", "does not say whether it publishes"): DIAGNOSIS,
    ("releasecells", "_refuse_a_tag_nobody_says", "declares neither `tag:` nor `tag_from:`"): DIAGNOSIS,
    ("releasecells", "_refuse_one_path_for_several", "and takes it from several cells"): DIAGNOSIS,
    ("releasecells", "_refuse_beside_the_cells", "the name of a job derived from"): DIAGNOSIS,
    ("releasecells", "refuse_where_declined", "so the kernel derives no release.yml"): DIAGNOSIS,
    ("load", "_ci_skip", "and any other key would shape nothing - take it off"): DIAGNOSIS,
    # si#1286: `tag_from:`. Of two tags one would be ignored, and half a place names nothing to read. `read_tag` asks
    # the file the build wrote, at run time; it stands in a module the walk covers, and each answer is its own.
    ("artifactsection", "tag_from", "and an entry has one tag"): DIAGNOSIS,
    ("artifactsection", "tag_from", "`tag_from:` is exactly"): DIAGNOSIS,
    # si#1057: `token_from:`. A token in the name's place reads an unset variable, and a url that is no release asset of
    # github.com is sent no token, so the key would do nothing.
    ("artifactsection", "token_from", "is not the name of a variable"): DIAGNOSIS,
    ("artifactsection", "token_from", "is for a release asset on github.com"): DIAGNOSIS,
    # si#1360: an image's `secrets:`, for the first of those reasons.
    ("artifactsection", "build_secret_names", "is not the name of a variable"): DIAGNOSIS,
    ("artifactsection", "read_tag", "there is no such file"): DIAGNOSIS,
    ("artifactsection", "read_tag", "it could not be read"): DIAGNOSIS,
    ("artifactsection", "read_tag", "no line of it is"): DIAGNOSIS,
    ("artifactsection", "read_tag", "so which one is the tag is not said"): DIAGNOSIS,
    ("artifactsection", "read_tag", "its value there is empty"): DIAGNOSIS,
    ("artifactsection", "read_tag", "would be part of the tag"): DIAGNOSIS,
    # Review of si#993, decision F1 for an aggregate member: one with its own axis would run its leaves in both
    # matrix jobs, and the outer axis would not be the one it names.
    ("cipipeline", "_refuse_nested_axis", "a member of an aggregate with a matrix axis carries none"): DIAGNOSIS,
    # Marco's ruling on #1025 (option a): an aggregate with a matrix axis inside a gate would run its leaves in the
    # gated job and again, ungated, in its own matrix job.
    ("cipipeline", "_refuse_axis_in_gate", "so the gate would not decide when they run"): DIAGNOSIS,
    # si#1167 (Marco, 2026-12-13): the nightly publishes nothing; a publishing member could, with a secret of its own.
    ("cipipeline", "_refuse_publishing_member", "only the release publishes"): EXPRESSION,
    ("cipipeline", "_refuse_chain_crossings", "an artifact does not cross into a matrix job"): DIAGNOSIS,
    ("cipipeline", "_refuse_chain_crossings", "once per cell - one run hands an artifact over once"): DIAGNOSIS,
    ("cipipeline", "_refuse_chains_nobody_derives", "so the key would shape nothing and its members would run"):
        DIAGNOSIS,
    # si#874: `merge: auto` derives auto-merge.yml from the CI workflow and each gate's. With no CI workflow nothing
    # gates the merge; one without `workflow_dispatch` cannot be dispatched on the base after it (the policy's last
    # rule). A hand-written one is read from its file, and those refusals are NOT COUNTED BY RULING (module
    # docstring, beside `_refuse_foreign_files`).
    ("automerge", "derive", "so nothing gates the merge"): DIAGNOSIS,
    ("automerge", "derive", "has no `workflow_dispatch` trigger"): DIAGNOSIS,
    # si#862: the release job is derived through the model by `releasepipeline.derive`, which
    # `cipipeline.workflows` calls, so the walk reaches these now. They are not new rules: `workflowgen._release`
    # raised the same text from `render`, which neither seam reaches, so they stood outside the census until
    # then. Every one is a diagnosis: the release it refuses would reach no command with its version, hand a leaf
    # a wrong value, release past a member nobody ran, or check a secret GitHub refuses to store.
    ("releasepipeline", "derive", "passes no `tag`, so the version would reach no command"): DIAGNOSIS,
    ("releasepipeline", "derive", "and a dispatch carries only the version"): DIAGNOSIS,
    ("releasepipeline", "derive", "cannot run in the release job unattended"): DIAGNOSIS,
    ("cipipeline", "passed_secrets", "GitHub refuses a secret named GITHUB_*"): DIAGNOSIS,
    # si#1370: a prepared aggregate runs as one step, so two leaves that set one name differently cannot both be right.
    ("cipipeline", "prepare_env", "it runs as one step, which holds one"): DIAGNOSIS,
    # si#862: what `workflows: release:` may not say beside the derived release, moved here from si#490's
    # `workflowgen._release_key` because only the manifest knows whether a ReleaseTask derives one. Two cost a
    # statement a product could have made and that would have run - a second trigger, its own concurrency - and
    # are expression rules (decision 1 of 2026-10-17, and the concurrency ruled with it). The rest name a
    # declaration with no working reading: a rollout and a release deriving two triggers into one file, a job name
    # already taken, a version the job would shadow, a `permissions:` that is no default for any job.
    ("releasepipeline", "refuse_a_second_shape", "and the trigger is derived from the release aggregate"):
        EXPRESSION,
    ("releasepipeline", "refuse_a_second_shape", "is derived from the release aggregate '{words}' - {queued}"):
        EXPRESSION,
    ("releasepipeline", "refuse_a_second_shape", "one workflow is a rollout or a release"): DIAGNOSIS,
    ("releasepipeline", "_refuse_beside_the_release", "and the derived job is named"): DIAGNOSIS,
    # si#789: the derived `artifacts` job's name, as `release`'s above; none of the eight reachable manifests
    # declares a release job by that name (measured 2026-11-27).
    ("releasepipeline", "_refuse_beside_the_release", "the name of the derived job that runs the release's producers"):
        DIAGNOSIS,
    # si#786: the derived `rollout` job's name, as `artifacts`' above, and only where a rollout derives that job.
    ("releasepipeline", "_refuse_beside_the_release", "the name of the derived job that dispatches"): DIAGNOSIS,
    # si#786: moved from `workflowgen._workflow`, where it refused every rollout without `on:`; only the derivation
    # knows whether a derived release dispatches it. GitHub refuses a workflow without a trigger.
    ("releasepipeline", "refuse_untriggered_rollouts", "declares no `on:` trigger"): DIAGNOSIS,
    # si#1234: a derived release.yml with no workflow at .github/workflows/ci.yml: none derived, none declared (as a
    # path, `./` and all) and, where the verb hands in the product root, no hand-written file on disk. Its commit
    # step and `release:check` ask that file's runs by name (`github.main_ci_verdict`), and a repository without it
    # answers "none" or a 404, so the release is red at its first step on every dispatch: the refused manifest could
    # never have released. Two shapes reach it (no unattended `ci build`/`ci test` leaf beside other workflows, or
    # `workflows: ci:` at another `path:`); none of the ten reachable manifests is in either (measured 2026-12-16).
    ("releasepipeline", "refuse_a_release_no_ci_speaks_for", "so the release would fail its own first step"):
        DIAGNOSIS,
    # si#789 meets si#903: a producer on the tag whose required parameter only `ci: params:` binds; the
    # `artifacts` job does not apply them, so its step would be red on every release.
    ("releasepipeline", "_refuse_unbound_on_tag", "so its step would be red on every release"): DIAGNOSIS,
    # si#916: a promotion job's name taken by a declared job (GitHub would keep one of two jobs of one name).
    ("releasepipeline", "_promotion_jobs", "and release.yml already has a job of that name"): DIAGNOSIS,
    # si#986: ... or by a job the kernel derives itself (`release`, `artifacts`, the website's, `rollout`). Measured
    # over the reachable manifests (2026-12-08): no release-group member bears one of those names.
    ("releasepipeline", "_promotion_jobs", "is the derived job that"): DIAGNOSIS,
    # si#916 slice 2 (decision 2): a producer that must run in a promotion's job and needs a person - the promotion
    # would consume what nothing in the run makes.
    ("releasepipeline", "_placed", "declares `unattended: false` - the promotion would consume"): DIAGNOSIS,
    # si#916 slice 2 (decision 1): the upload step publishes the directory the `wheel` port consumes, and a binding
    # with no path names nothing to upload.
    ("releasepipeline", "_wheel_path", "is uploaded by the kernel's step after it"): DIAGNOSIS,
    # si#1164 (Marco, 2026-12-16, option D): a promotion leaf whose task declares an input port the command leaves
    # unbound - its fresh job would never receive what the task reads. Measured over the reachable manifests
    # (2026-12-16): every promotion leaf binds its ports; no product task runs as a promotion.
    ("releasepipeline", "_refuse_unbound_input", "what the task reads there would never reach the job"): DIAGNOSIS,
    ("releasepipeline", "_refuse_beside_the_release", "is the dispatch input's"): DIAGNOSIS,
    ("releasepipeline", "refuse_a_second_shape", "is a mapping of scope -> level"): DIAGNOSIS,
    # si#862, plan decision 3: two ReleaseCommands would each derive release.yml. A product could declare two
    # release aggregates before (only a `workflows:` entry named one), and both loaded and ran from a terminal:
    # EXPRESSION. Measured before it shipped over the reachable manifests: none declares two (simplon and firn one
    # each, the rest none). Reopens when a product needs two dispatch releases.
    ("releasepipeline", "_the_release", "more than one release aggregate"): EXPRESSION,
    # si#862: with `workflows: release: { exception: }` and no jobs (si#864) no release.yml is derived, so a ReleaseTask's `ci:` key
    # would shape nothing - `cipipeline._refuse_variants_nobody_derives`'s diagnosis, for the release.
    ("releasepipeline", "refuse_ci_where_declined", "so the kernel derives no release.yml"): DIAGNOSIS,
    # si#1064: a publishing command's `ci: { timeout_minutes: }` is the time limit of its promotion job; where none
    # is derived for it (planned, run by a declared job, `unattended: false`, no release.yml) it would shape nothing.
    ("releasepipeline", "refuse_promotion_limits_nobody_reads", "and no such job is derived"): DIAGNOSIS,
    # si#1084: the release aggregate's `ci: { artifacts_timeout_minutes: }` is the time limit of the `artifacts` job;
    # where no CI leaf is rebuilt on the tag, no such job is derived and the key would shape nothing.
    ("releasepipeline", "_artifacts", "no CI leaf builds on the tag what release.yml consumes"): DIAGNOSIS,
    # si#1093: what the release consumes, nothing on the tag builds and no registry holds - the consuming step would
    # fail on a missing file; `handoff.plan` refused the same input later, without why each producer is left out.
    # si#1321: `ci: native:`. No machine, no producer, or two platforms in one job whose archive and record hold one; and
    # what the release aggregate plans and the platform's machine cannot do before `release`: a push that would bake the
    # platform again emulated, a mount nothing hands over, a copy out of an image nobody has published yet, and an input
    # `release` makes, which is a loop of jobs.
    ("releasepipeline", "_on_machines", "GitHub has no hosted Linux machine for"): DIAGNOSIS,
    ("releasepipeline", "_on_machines", "one job builds one platform"): DIAGNOSIS,
    ("releasepipeline", "_artifacts", "and nothing the release builds or tests is for"): DIAGNOSIS,
    ("releasepipeline", "_refuse_what_cannot_move", "would build every platform again on its own machine"): DIAGNOSIS,
    ("releasepipeline", "_refuse_unmounted", "where nothing is mounted"): DIAGNOSIS,
    ("releasepipeline", "_refuse_what_cannot_move", "before anything is published"): DIAGNOSIS,
    # A command pinned to the platform and listed after the push. As a check of what was published it would be green about
    # nothing; one that needs only the build would have worked, which is what makes it an expression rule.
    ("releasepipeline", "_refuse_what_cannot_move", "stays in that job after the push"): EXPRESSION,
    ("handoff", "visit", "something there consumes what a job after it makes"): DIAGNOSIS,
    ("releasepipeline", "_refuse_unbuilt_on_tag", "and no `registry:` holds"): DIAGNOSIS,
    # si#1098: a leaf on the tag alone (`ci: { skip: <reason>, cadence: tag }`) that nothing on the tag runs - the
    # release consumes nothing it produces, it is attended, or no release.yml is derived - would run nowhere while
    # the manifest says it runs on the tag; the key would shape nothing, as `refuse_promotion_limits_nobody_reads`'s.
    ("releasepipeline", "refuse_tag_leaves_nothing_runs", "and nothing on the tag runs it"): DIAGNOSIS,
    # si#1098 review: where no release.yml is derived (no ReleaseTask, one declined by `exception:`) `cadence: tag` shapes
    # nothing the kernel derives - `refuse_promotion_limits_nobody_reads`' reading of a key there.
    ("releasepipeline", "refuse_tag_leaves_nothing_runs", "so the key shapes nothing the kernel"): DIAGNOSIS,
    # si#862 review: `_workflow` lets a `release` entry with no job stand (beside a ReleaseTask its `permissions:`
    # shape the derived release); without one it is a workflow with no job, which GitHub refuses.
    ("releasepipeline", "refuse_an_empty_entry", "and this manifest declares none"): DIAGNOSIS,
    # si#1180 (Marco, 2026-12-14): the kernel derives no publish.yml any more, and si#994's `ci: { publish: }` on an
    # aggregate under `ci release` is refused at load, naming release.yml and the nightly as the way out. DIAGNOSIS,
    # as Marco chose: no generator reads the key now, so accepting it would publish nothing and say nothing - a
    # manifest that kept it could not produce the workflow it asks for. The flexibility was spent by deleting the
    # generator (the decision on the ticket), not by this refusal; refusing is what keeps the deletion from being
    # silent. Measured over the ten reachable manifests: agile-cockpit's `release publish` is the one it refuses.
    ("load", "_ci_skip", "the kernel derives no publish.yml any more"): DIAGNOSIS,
    # si#862 task 4: `website: { pages: release, by: }` switches on the derived `docs` and `pages` jobs (si#851's
    # boundary). Every one is a diagnosis: a switch value the derivation has no reading for (si#995 added `push`),
    # half of a pair that is useless alone, a
    # `by:` that is no command line, a switch where no release.yml is derived, a leaf that would stop or be skipped
    # with nobody watching, a plan that builds no site for the upload, a job name the derivation already takes.
    ("site", "pages", "the values are `{PAGES_RELEASE}`"): DIAGNOSIS,
    ("site", "pages", "and no `pages:` says when it is deployed"): DIAGNOSIS,
    ("site", "pages", "needs `by:`, the command that builds the site"): DIAGNOSIS,
    ("site", "pages", "must name a group and a command (`build docs`)"): DIAGNOSIS,
    ("releasepipeline", "refuse_pages_nobody_derives", "so nothing would deploy it"): DIAGNOSIS,
    ("releasepipeline", "_docs_job", "cannot run in the docs job unattended"): DIAGNOSIS,
    ("releasepipeline", "_docs_job", "so the docs job would upload a directory nothing built"): DIAGNOSIS,
    # si#995 (Marco, 2026-12-08, option A + M1): `pages: push` derives pages.yml, which a `workflows: pages:` entry
    # switches off (its refusal of `after:` beside `push` went with si#916's retirement of `after:` everywhere);
    # `website: include:` fetches a registry artifact into the site, and an entry it cannot build a reference for
    # (no `registry:`, `repository:` or `tag:`, undeclared, no directory) or a key with no reading would fetch
    # nothing. All diagnoses.
    ("releasepipeline", "refuse_pages_where_declared", "which switches the derived one off"): DIAGNOSIS,
    # F3 (Marco, 2026-12-08): pages.yml follows a green CI (`workflow_run`), so a product with no CI workflow would
    # have nothing to follow.
    ("releasepipeline", "derive_pages", "and the product has no CI workflow"): DIAGNOSIS,
    ("site", "includes", "is a mapping of a directory under the site's output"): DIAGNOSIS,
    ("site", "includes", "which is no entry of"): DIAGNOSIS,
    ("site", "includes", "and an include unpacks a"): DIAGNOSIS,
    ("site", "includes", "so there is no reference to fetch"): DIAGNOSIS,
    ("releasepipeline", "_website", "derives a job named '{name}' - rename yours"): DIAGNOSIS,
    # si#1223: the same collision for the derived job that starts pages.yml, where GitHub would keep one of the two.
    ("releasepipeline", "_pages_refresh", "the name of the derived job that starts"): DIAGNOSIS,
    # si#1163: `also: latest` would set one tag per letter, green. Measured over the ten reachable manifests:
    # agile-cockpit and netctl write `also:`, each time as a list.
    ("load", "_check_also", "is a list of tags, each a non-empty string"): DIAGNOSIS,
    # si#916 F10 (Marco, 2026-12-08): `website: after:` is retired - the `published` kind is the one way to order the
    # site after a publish. An EXPRESSION rule: an `after:` naming a declared job would have worked. Measured before
    # it shipped: only simplon wrote one, and none of the other nine reachable manifests declares `pages:`.
    # A `website:` that is no mapping is a section with no reading, not the absence of `pages:`.
    ("site", "pages", "`after:` is retired (si#916)"): EXPRESSION,
    ("site", "pages", "must be a mapping (the pinned hugo image"): DIAGNOSIS,
    # si#862: `website: by:` names the command that builds the site as `<group> <name>`, resolved against the
    # command tree like a step's `command:` - the same walk, so the same three refusals. The release plan's
    # `_leaves` walks it too, but with its aggregate's words, which come from the tree and always resolve.
    ("workflowgen", "resolve_command", "must name a group and a command"): DIAGNOSIS,
    ("workflowgen", "resolve_command", "which this manifest does not declare"): DIAGNOSIS,
    ("workflowgen", "resolve_command", "names no command in group"): DIAGNOSIS,
    # si#900: `support install`'s firn editor gates follow the firn release the manifest's commands run, named by
    # the tag of `ghcr.io/marcozwyssig/firn`. A firn image with no tag, none, or two tags leave no release to
    # install the editor from; asked only with `firn` in `toolchains:`, off the container route and CI.
    ("firnrelease", "pinned_tag", "which has no tag - the firn release the editor comes from"): DIAGNOSIS,
    ("firnrelease", "pinned_tag", "so there is no firn version to install the editor for"): DIAGNOSIS,
    ("firnrelease", "pinned_tag", "at more than one tag"): DIAGNOSIS,
    # si#900 review: a firn command's `with: cwd:` that is neither a string nor null (null is the mount itself,
    # as `toolchain._cwd` reads it) names no folder for the workspace (nor for `toolchain:run`); decided on the
    # manifest alone, so it is checked where the pin is read, not past a tool.
    ("firnrelease", "firn_tasks", "which is not a folder name"): DIAGNOSIS,

    # --- si#1010: where a task module is generated (`taskgen.render`, Marco 2026-12-09) ---------------------
    # Every one is a diagnosis: the module it refuses would not parse, would not import, would dispatch the
    # wrong body, or would describe a parameter nowhere. A command name with no Python identifier, and a value
    # with no Python literal (or a YAML-typed date, which needs an import the module lacks), give source that
    # does not run. Two commands rendering one function shadow each other silently. A parameter pinned by
    # `with:` and described in `params:` has no command line for the description: rendered nowhere. A group
    # selection naming an undeclared group generates nothing for it.
    ("signatures", "identifier", "does not yield a legal Python identifier"): DIAGNOSIS,
    ("signatures", "literal", "cannot be written into generated source"): DIAGNOSIS,
    ("signatures", "literal", "has no literal form in Python source"): DIAGNOSIS,
    ("taskgen", "_function_names", "so one would silently shadow the other"): DIAGNOSIS,
    ("taskgen", "_params", "is fixed by `with:` and also described in `params:`"): DIAGNOSIS,
    ("taskgen", "_selected", "cannot generate group(s) the manifest does not declare"): DIAGNOSIS,
    # si#1155: the generated module renders `passes:` and a leaf that plans, so the two refusals that sent them to
    # `simplon.cli.assemble` are gone, and what the assembly refuses of `passes:` is reached here as well. Each is
    # a diagnosis: a passed name no planned leaf takes unpinned, or one a leaf that plans does not take itself,
    # would be handed to nobody; a flag has no value to hand on; a Typer default holds the spelling the hand-off
    # needs where the manifest cannot see it.
    ("taskgen", "receivers", "no leaf it plans takes it unpinned"): DIAGNOSIS,
    ("taskgen", "receivers", "a flag has none to hand"): DIAGNOSIS,
    ("taskgen", "receivers", "declares in a Typer default"): DIAGNOSIS,
    ("taskgen", "planning_receivers", "which its own command does not take on its command line"): DIAGNOSIS,
    # si#1060: a subgroup command's hidden root shortcut carries its subgroup (`git-commit`), and one spelt like
    # a top-level group would put two registrations on one root word; Click keeps one and drops the other
    # without a word (measured: the group wins, so the shortcut runs the group's help instead of the command).
    # The same shape as `_function_names` above. `cli.assemble` asks the same question; reached here first.
    ("clitaxonomy", "check_no_shadowed_alias", "which is also a top-level group"): DIAGNOSIS,

    # --- si#1010: where a workflow is generated (`GENERATION_ENTRIES`) -------------------------------------
    # None of these is a new rule: each was raised by `workflowgen.render` before, and neither seam reached it.
    # The hand-off (si#344 C.4, si#789, si#1004). All but one are diagnoses: the workflow it refuses would fail on
    # a missing file (no producer in the workflow, a consumer before its producer, a pathless artifact with no
    # archive, a path tar stores elsewhere), hand over whichever of several uploads finished last (an artifact made
    # in two jobs or in a matrix job: `_send` uploads with `overwrite: true`, so GitHub does not refuse the second
    # upload, the last writer wins and the consumer gets a file nobody chose), be refused by GitHub (jobs that need
    # each other), go green over nothing (a producer skipped by an `if:` its consumer does not share skips the
    # consumer, and a skipped job is not red), or push an archive whose image is not the one the evidence tested
    # (si#1004, Marco's exact rule: the release gate would be green over bytes no test saw).
    ("handoff", "plan", "before '{maker}' (step {made_at + 1})"): DIAGNOSIS,
    ("handoff", "plan", "and no job in this workflow produces it"): DIAGNOSIS,
    ("handoff", "plan", "which is produced in more than one job"): DIAGNOSIS,
    ("handoff", "plan", "runs once per matrix entry"): DIAGNOSIS,
    # A DIAGNOSIS again (si#1024). Review of #1023 counted it an expression rule: it refused every name outside
    # `[A-Za-z0-9._-]`, and `app+checked` would have crossed. Narrowed to its cause, it refuses exactly
    # upload-artifact's own reject list (`handoff.UPLOAD_ARTIFACT_REFUSES`, pinned against the action's source by
    # `test_handoff`), which GitHub would refuse at upload; the archive's file name is encoded, so no shell or
    # glob reads more into a name.
    ("handoff", "plan", "and upload-artifact rejects"): DIAGNOSIS,
    # si#1024 review: a `${{` in a crossing name is evaluated by GitHub in `with: name:`, so the artifact would be
    # uploaded under a name other than the one written (a rerun alone could look for another; an invalid
    # expression breaks the file).
    ("handoff", "plan", "expression. GitHub would"): DIAGNOSIS,
    ("handoff", "plan", "is absolute or leaves the checkout"): DIAGNOSIS,
    # si#1311 (Marco, 2026-12-23): EXPRESSION - an artifact whose `path:` holds more than itself would cross and be
    # read. It covers what the consuming job runs, so what another job wrote would be run there, by a step that may
    # hold a token. Measured over the ten reachable manifests first: none declares one.
    ("handoff", "plan", "covers what this job runs"): EXPRESSION,
    ("handoff", "plan", "and a skipped job is not a red one"): DIAGNOSIS,
    ("handoff", "_refuse_untested_archive", "declares no `path:`, so there is no file to hand over"): DIAGNOSIS,
    ("handoff", "_refuse_untested_archive", "holds a build that was not tested"): DIAGNOSIS,
    ("handoff", "visit", "form the loop; remove one of them"): DIAGNOSIS,
    ("handoff", "visit", "is produced by a job that waits for it"): DIAGNOSIS,
    # si#1311 (Marco, 2026-12-23): EXPRESSION - the command would have run. In a job that can publish it runs in a
    # throwaway copy of the tree, so without a declared output all it writes would be gone behind a green step. The
    # cost, measured over the ten reachable manifests: one command of firn's declares its output, two lines. A
    # command that only checks has nothing true to declare there and belongs in a job that cannot publish; reopen
    # when a reachable product needs one in its release job.
    ("workflowgen", "_refuse_a_build_with_no_output", "NO_OUTPUT"): EXPRESSION,
    # A `short:` on a parameter that renders as a positional renders nothing: a flag that does nothing where it
    # is written. Reached here through `_parameters` (a `false` flag's `--no-` form).
    ("signatures", "shape", "renders as a POSITIONAL argument"): DIAGNOSIS,
    # si#40/si#471/si#789: a step's `params:` against the command it runs. A parameter the command does not take,
    # a flag given something other than true or false, and a `false` the command line cannot say would each be
    # a usage error on a runner, or a step run the other way, with the manifest looking correct.
    ("workflowgen", "_parameters", "declares no parameter"): DIAGNOSIS,
    ("workflowgen", "_parameters", "has no `--no-{flag}`"): DIAGNOSIS,
    ("workflowgen", "_parameters", "as a flag: give it true or false"): DIAGNOSIS,
    # si#1024 struck "is set by no `env:` of this step": the generator cannot prove a variable unset (HOME, PATH, a
    # self-hosted runner's own environment, `$GITHUB_ENV`), so it was an expression rule. The diagnosis moved to
    # where absence is provable - the rendered `"${NAME?...}"` stops the step on the runner (`_rendered`).
    # Which needs a POSIX shell: in pwsh the guard is braced-variable syntax and would pass an empty value green,
    # so an unseen name on a step in any other shell is refused, naming the shell (si#1024 review).
    ("workflowgen", "_parameters", "where the kernel cannot write the line"): DIAGNOSIS,
    # A rollout stage naming no environment of the matrix: no `deploy up --version` line could be written (the
    # refusal si#928 found and left for its own ticket).
    ("workflowgen", "_rollout", "names no declared environment"): DIAGNOSIS,
    # si#1469: a value GitHub refuses to hold could never be set; and a stage that depends on a command where nobody
    # can say whether anything runs could not tell its first rollout from a later one, so it would skip or fail wrongly.
    ("workflowgen", "_stage_needs", "GitHub refuses a secret or a variable whose name begins with"): DIAGNOSIS,
    ("workflowgen", "_asks_what_runs", "simplon cannot ask backend"): DIAGNOSIS,
    ("workflowgen", "_asks_what_runs", "no command of this product says whether anything runs"): DIAGNOSIS,
    # si#1469: two inputs of one name in one dispatch; one of the two meanings would be lost.
    ("releasepipeline", "started_by_hand", "declares a dispatch input"): DIAGNOSIS,
    # si#267: `derive:` naming a group the manifest does not declare, or groups with no leaf a machine may run (a
    # job with no steps is a green tick over nothing).
    ("workflowgen", "derive", "which this manifest does not declare. It has"): DIAGNOSIS,
    ("workflowgen", "derive", "produced no step at all"): DIAGNOSIS,
    # The rendering's own guards: a hand-written entry has nothing to render, a value with no single-line YAML
    # form cannot be written where one is needed, and `validate` reads the text back as GitHub would - a file
    # that is no mapping, no YAML, or lacks `name:`, `on:`, jobs, a job's `runs-on` or its steps never runs.
    ("workflowgen", "render", "there is nothing to render"): DIAGNOSIS,
    ("workflowgen", "_scalar", "as a single-line YAML scalar"): DIAGNOSIS,
    ("workflowgen", "validate", "is not valid YAML"): DIAGNOSIS,
    ("workflowgen", "validate", "the rendered workflow is not a mapping"): DIAGNOSIS,
    ("workflowgen", "validate", "carries no `name:`"): DIAGNOSIS,
    ("workflowgen", "validate", "carries no `on:` trigger"): DIAGNOSIS,
    ("workflowgen", "validate", "trigger is empty"): DIAGNOSIS,
    ("workflowgen", "validate", "declares no jobs"): DIAGNOSIS,
    ("workflowgen", "validate", "job '{name}' is not a mapping"): DIAGNOSIS,
    ("workflowgen", "validate", "has no `runs-on`"): DIAGNOSIS,
    ("workflowgen", "validate", "has no steps"): DIAGNOSIS,
    # si#534: the GitHub App token step before a `token: app` leaf. Three are diagnoses: a `repository` that is no
    # `<owner>/<repo>` names nothing to mint for (si#1026: nor does an absent one beside an `owner` that is no one
    # account), an `env:` that is no mapping cannot carry the token, and a secret prefix GitHub refuses to store (a
    # leading digit, `GITHUB_`) could never be set.
    ("workflowgen", "_app_token", "so there is no one repository and no owner to mint its token for"): DIAGNOSIS,
    ("workflowgen", "_app_token", "not a mapping, so the kernel cannot add"): DIAGNOSIS,
    # si#1026 review F3: an owner-wide leaf's `owner` that is no GitHub login names an installation that cannot
    # exist; the action would fail at run time, far from the manifest line.
    ("workflowgen", "_app_token", "which is no GitHub login"): DIAGNOSIS,
    ("workflowgen", "_app_token", "GitHub refuses a secret name that starts with a digit"): DIAGNOSIS,
    # TWO ARE EXPRESSION RULES, and both would have produced a working file. An aggregate step holding the
    # `token: app` leaf among others would run: one `run:` line hands the token to every leaf, and only the one
    # that asked reads it. si#534's decision (its spec, 2026-10-18, and the commit 527a43af) is that the token
    # reaches the one leaf and no `run:` line carries it; this rule is that decision applied to an aggregate. A
    # step that sets GH_APP_TOKEN in its own `env:` beside `token: app` runs too: the minted token replaces the
    # product's value, as `_with_runner_env`'s "already sets" above - a fact said twice, one value winning
    # silently. The three questions: measured 2026-12-08 over the ten reachable manifests, no manifest writes
    # `token: app` or GH_APP_TOKEN at all; the one `token: app` leaf is the catalogue's `release:homebrew-tap`,
    # which simplon's own release.yml runs as its own step, so neither rule has refused anything. Deleting is
    # not cheaper: the token would reach commands that never asked for it. The way out is in each message.
    ("workflowgen", "_app_token", "runs {len(leaves)} leaves"): EXPRESSION,
    ("workflowgen", "_app_token", "so which value wins would be hidden"): EXPRESSION,

    # --- si#928: the task fronts, read through a named reader instead of inline -----------------------------
    # Each of these was a refusal decided on a manifest section a task body read INLINE, so the walk never
    # reached it (READS_INLINE excused the module). si#928 handed the document to a named reader in each
    # module - the `artifactsection` shape - and the walk now reaches them. No message changed.
    #
    # Most are diagnosis on sight: an entry that is not there, a key a coordinate needs and does not get, a
    # shape no tool can read, a version that is no version. None of those manifests produced anything.
    # A `which artifact?` refusal is decided on the PARAMETER, not on the manifest (class B), and is counted
    # because it sits inside a reader the walk now enters - the rule is "what the walk reaches is counted",
    # not "what the reader was meant for". The `has no tag` refusals read both (`tag or spec.tag`), and the
    # way out they name is the manifest's `tag:`, so they are manifest refusals with a fallback.
    ("artifact", "_declared", "no artifact '{name}'"): DIAGNOSIS,
    ("artifact", "to_publish", "has no tag"): DIAGNOSIS,
    ("asset", "_declared", "no asset '{name}'"): DIAGNOSIS,
    ("asset", "_to_publish", "has no tag"): DIAGNOSIS,
    # si#685: what `release:asset` would attach, decided before GitHub is asked. A host no `{os}`/`{arch}` word
    # names, a source that matches no file, an asset name GitHub would store as another or two files under one
    # name: each manifest would have attached nothing, or the wrong thing under a wrong URL. All diagnosis; the
    # name rule is `release:github-attach`'s `_KEPT_NAME`, measured in si#553, not a second one.
    ("asset", "_planned", "names its file by the host"): DIAGNOSIS,
    ("asset", "_planned", "nothing to publish for asset"): DIAGNOSIS,
    ("asset", "_planned", "so nothing was uploaded"): DIAGNOSIS,
    # An absolute `source:` has no meaning as a glob under the product root (pathlib refuses it with a bare
    # NotImplementedError); said by name instead. Diagnosis (review of #1227).
    ("asset", "_planned", "is absolute, and a source is a glob relative"): DIAGNOSIS,
    # `draft: true` (Marco on #1227): a value that is neither true nor false has no meaning to attach by, so
    # diagnosis. The refusal the key exists for - no draft, or only a published release - is decided on GitHub's
    # answer (`asset._the_draft`), at RUN time, and so is outside this population by its definition.
    ("asset", "_to_publish", "`draft:` is true or false"): DIAGNOSIS,
    ("conan", "_declared", "which artifact?"): DIAGNOSIS,
    ("conan", "_declared", "no artifact '{name}'"): DIAGNOSIS,
    ("conan", "_reference", "has no tag"): DIAGNOSIS,
    ("vsix", "entry", "which artifact?"): DIAGNOSIS,
    ("vsix", "entry", "no artifact '{name}'"): DIAGNOSIS,
    # si#1122 (Marco, 2026-12-12): a vsix entry's `open_vsx:`, the one Open VSX server a release publishes to,
    # checked at load for every vsix entry whether or not a command publishes it (`vsixregistry.check`), and
    # read again by the body and the derived release. Diagnosis: a table naming no server states nothing; a name
    # that is no variable cannot be set in a repository or a shell; a URL that is not https (or http to a
    # loopback host) is one the read-back refuses to fetch, so the publish could never be confirmed. The names
    # it reads are derived onto the launcher's list (si#810's mechanism), not asked for under `env: pass:`: that
    # guard was measured to be an expression rule (the venv route and CI publish without it) and was dropped
    # (Marco, 2026-12-13). The three expression rules, against CLAUDE.md's questions: measured
    # 2026-12-13 over the ten reachable manifests, none writes `open_vsx:` (it is new), so none is refused. A key
    # the table does not take is refused as every other kernel table refuses one (`carrierspec._block`). Both
    # `url:` and `url_from:` would work if one silently won; refusing says which is meant. No `token_from:` would
    # work by inheriting OVSX_PAT; the rule asks that the token be named explicitly, so the file says which secret
    # goes to the server (`token_from: OVSX_PAT` is accepted). The fix for each is one key in one entry.
    ("vsixregistry", "registry_of", "is none of them"): EXPRESSION,
    ("vsixregistry", "registry_of", "names the server twice"): EXPRESSION,
    ("vsixregistry", "registry_of", "names no server"): DIAGNOSIS,
    ("vsixregistry", "registry_of", "is no variable name"): DIAGNOSIS,
    ("vsixregistry", "registry_of", "names a server and no"): EXPRESSION,
    ("vsixregistry", "registry_of", "`{URL}:` {fault}"): DIAGNOSIS,
    ("homebrewformula", "_entry", "which artifact?"): DIAGNOSIS,
    ("homebrewformula", "_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("homebrewtap", "_entry", "which artifact?"): DIAGNOSIS,
    ("homebrewtap", "_entry", "no artifact '{name}'"): DIAGNOSIS,
    # si#1268: the bodies of build:homebrew-binary-formula and test:homebrew-binary-formula, binding no artifact or
    # one the manifest does not declare
    ("homebrewbinary", "_entry", "which artifact?"): DIAGNOSIS,
    ("homebrewbinary", "_entry", "no artifact '{name}'"): DIAGNOSIS,
    # si#1268 review (L2): a binary for a platform Homebrew does not run on, and a formula path brew cannot load as a
    # formula - neither could produce a working formula
    ("homebrewbinary", "_binary", "Homebrew does not run there"): DIAGNOSIS,
    ("homebrewbinary", "_formula", "is no formula file name"): DIAGNOSIS,
    ("image", "_archive_directory", "no artifact '{archive}'"): DIAGNOSIS,
    # si#916 slice 2: the bodies of release:pypi, release:pin-pr and test:wheel, and release:image's record, each
    # naming an artifact the manifest does not declare or binding none.
    ("image", "_record_path", "no artifact '{record}'"): DIAGNOSIS,
    ("pypi", "_entry", "which artifact?"): DIAGNOSIS,
    ("pypi", "_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("pinpr", "_entry", "which artifact?"): DIAGNOSIS,
    ("pinpr", "_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("wheeltest", "_entry", "which artifact?"): DIAGNOSIS,
    ("wheeltest", "_entry", "no artifact '{name}'"): DIAGNOSIS,
    # si#1195: `test:directory`'s reader, `test:wheel`'s two sentences for a directory it is not handed
    ("directorytest", "_entry", "which artifact?"): DIAGNOSIS,
    ("directorytest", "_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("results", "_test_result", "no artifact '{name}'"): DIAGNOSIS,
    ("results", "_test_result", "not a `test-result`"): DIAGNOSIS,
    ("results", "_test_result", "declares no `path:`"): DIAGNOSIS,
    ("releasenotes", "_notes_entry", "which artifact?"): DIAGNOSIS,
    ("releasenotes", "_notes_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("githubrelease", "_notes_entry", "which artifact?"): DIAGNOSIS,
    ("githubrelease", "_notes_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("githubrelease", "_record_path", "which artifact does"): DIAGNOSIS,
    ("githubrelease", "_record_path", "no artifact '{name}'"): DIAGNOSIS,
    ("githubrelease", "_record_path", "not a `release-assets`"): DIAGNOSIS,
    ("githubrelease", "_record_path", "declares no `path:`"): DIAGNOSIS,
    # `_planned`'s one sentence carries every problem it collected - an entry without `asset_name`, a name
    # GitHub would rewrite, a file not there, two entries expanding to one asset - and each is a draft whose
    # URLs would be wrong or whose files would be missing. One site, one kind.
    ("githubrelease", "_planned", "is bound to no files"): DIAGNOSIS,
    ("githubrelease", "_planned", "no artifact '{name}'"): DIAGNOSIS,
    ("githubrelease", "_planned", "so no asset was uploaded or deleted"): DIAGNOSIS,
    ("denylist", "_artifact", "declares none of that name"): DIAGNOSIS,
    ("denylist", "_artifact", "without a `path:`"): DIAGNOSIS,
    ("imagefile", "_path_entry", "which {what}?"): DIAGNOSIS,
    ("imagefile", "_path_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("imagefile", "_platform_of", "declares no `platform:`"): DIAGNOSIS,
    ("imagefile", "_platform_of", "declares no `platforms:`"): DIAGNOSIS,
    ("imagefile", "_platform_of", "is not built for it"): DIAGNOSIS,
    # si#686: `test:host-file` reads its file entry as `imagefile.file_entry` does, for the same reasons; a missing
    # `platform:` is refused by the port's `needs` in `artifactsection.entry`. (`build:compile`, merged with
    # `build:native` by si#1233, reads its binary entry through `binary.declared`, below.)
    ("hostnative", "_file_entry", "which file?"): DIAGNOSIS,
    ("hostnative", "_file_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("fetchfile", "declared", "no artifact '{name}'"): DIAGNOSIS,
    ("fetchfile", "declared", "not 64 hexadecimal characters"): DIAGNOSIS,
    ("fetchfile", "declared", "writes {VERSION} and the entry declares no"): DIAGNOSIS,
    ("fetchfile", "declared", "takes exactly"): DIAGNOSIS,
    # a version read and written nowhere: inert, so refusing it takes nothing away
    ("fetchfile", "declared", "the version would reach nothing"): DIAGNOSIS,
    # si#1299, EXPRESSION: it works until the version moves. Then the mirror delivers the old archive under the new
    # version, matching the old sha256, green: the si#493 defect through another door.
    ("fetchfile", "declared", "deliver the old file for a moved version"): EXPRESSION,
    ("fetchfile", "_refuse_malformed", "is a malformed url"): DIAGNOSIS,
    # si#1299: a second source that is not there - none written, one written twice, one never fetched.
    ("fetchfile", "_mirrors", "is an empty list"): DIAGNOSIS,
    ("fetchfile", "_mirrors", "write each mirror once"): DIAGNOSIS,
    # si#1299, EXPRESSION: `url:` again would be asked a second time and might deliver. That is a retry, which Marco
    # decided against (si#1265).
    ("fetchfile", "_mirrors", "names the entry's own `url:` again"): EXPRESSION,
    ("fetchfile", "_mirrors", "it could never stand in"): DIAGNOSIS,
    # si#447: `build:compile`'s binary entry. The platform outside `<os>/<arch>` of linux|darwin|windows and
    # amd64|arm64 is a diagnosis, not an expression rule: the body holds the produced file to the declared platform
    # by its header, and with a platform it cannot read it would have to call an unchecked file green, which is the
    # defect, not another way of saying the same thing. Measured 2026-12-15: none of the ten reachable manifests
    # declares `kind: binary` (it is new), and every `platform:` they write on a file entry is linux/amd64 or
    # linux/arm64, inside the set.
    ("binary", "declared", "which binary?"): DIAGNOSIS,
    ("binary", "declared", "no artifact '{name}'"): DIAGNOSIS,
    ("binary", "declared", "could not check this one"): DIAGNOSIS,
    # si#547: `build:msi` and `test:host-msi` read the `msi` entry, `build:msi` the binary it carries too. Each is a
    # diagnosis: an MSI for another system than Windows is no installer anything runs; an installer for one
    # architecture carrying a binary of another installs a command that cannot start; and a binary whose file name has
    # no .exe is installed on PATH under a name Windows does not run as a command (PATHEXT). Measured 2026-12-19: none
    # of the reachable manifests declares `kind: msi` (it is new).
    ("msi", "_msi_entry", "which msi?"): DIAGNOSIS,
    ("msi", "_msi_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("msi", "_msi_entry", "an MSI is a Windows installer"): DIAGNOSIS,
    ("msi", "_declared", "it carries is for"): DIAGNOSIS,
    ("msi", "_declared", "a file name ending in .exe"): DIAGNOSIS,
    # si#530: `build:choco-pack` and `test:choco` read the `nuget` entry the package is written to or read from; an
    # unbound or undeclared one names no package at all. The msi `build:choco-pack` carries is read by
    # `msi._msi_entry`, counted above.
    ("choco", "_package_entry", "which package?"): DIAGNOSIS,
    ("choco", "_package_entry", "no artifact '{name}'"): DIAGNOSIS,
    ("nuget", "_declared", "which artifact?"): DIAGNOSIS,
    ("nuget", "_declared", "no artifact '{name}'"): DIAGNOSIS,
    ("nuget", "_version", "has no tag"): DIAGNOSIS,
    ("nuget", "_source_name", "cannot be an XML element"): DIAGNOSIS,
    ("nuget", "_without_a_scheme", "carries a scheme"): DIAGNOSIS,
    ("nuget", "index_url", "names no owner"): DIAGNOSIS,
    ("maven", "_declared", "which artifact?"): DIAGNOSIS,
    ("maven", "_declared", "no artifact '{name}'"): DIAGNOSIS,
    # a key si#337 withdrew: it does nothing any more, so a manifest carrying it is not a different product
    ("maven", "refuse_withdrawn", "was withdrawn in 0.25.0"): DIAGNOSIS,
    ("maven", "_modules", "declares no `modules:`"): DIAGNOSIS,
    ("maven", "_modules", "is a list of module NAMES"): DIAGNOSIS,
    ("maven", "_resolved", "has no tag"): DIAGNOSIS,
    # si#1239 (Marco, 2026-12-19): a snapshot version handed to test:maven or release:maven. Gradle stages a snapshot
    # under timestamped names (measured by the review), so the test could only call every jar missing, and
    # release:maven publishes only what a green test ran: the refused manifest could not have published. Reopen if
    # a product wants to publish snapshots through release:maven.
    ("maven", "_not_a_snapshot", "is a snapshot, and test:maven and release:maven publish no snapshot"): DIAGNOSIS,
    # si#1216 (Marco, 2026-12-15): a `--tag` handed to `build:maven-pack` or `release:maven` is a release tag,
    # `vX.Y.Z` publishes `X.Y.Z`, and anything else is refused - by `vsix.release_version`, the one mapping the
    # vsix tasks use, so the walk reaches it through `maven._resolved`. AN EXPRESSION RULE: `--tag 1.2.3` staged
    # and published 1.2.3 before, and `--tag sha-abc` would have published the version `sha-abc`; both worked,
    # merely differently. Does it forbid something a product might want? Measured 2026-12-15 over the ten
    # reachable manifests (GitHub API): none declares a `kind: maven` entry or a command on either coordinate,
    # so the count it refuses is a zero over an empty set. A release passes `vX.Y.Z` (`release.VERSION`), so
    # the derived release never hits it. Would deleting be cheaper? No: the rule is the reason, a Maven
    # release version is immutable on the registry and a near miss published cannot be taken back. What the
    # fix costs: pass the release tag, or declare a constant `tag:` on the entry, which stays verbatim.
    # si#530 (Marco, 2026-12-19) extends it to `build:nuget-pack` and `release:nuget` through `nuget._version`: a
    # release's `--tag v0.74.0` had asked dotnet for the version `v0.74.0` and looked for `*.v0.74.0.nupkg`. Measured
    # 2026-12-19 over the ten reachable manifests: none uses a nuget task (two name the kind in a template comment),
    # so it refuses a zero over an empty set again.
    ("vsix", "release_version", "is no release tag vX.Y.Z"): EXPRESSION,
    ("maven", "repository_url", "carries a scheme"): DIAGNOSIS,
    # THE EXPRESSION RULES the fronts carry, each weighed against CLAUDE.md's three questions. The
    # population for the first question is the ten reachable manifests (fetched 2026-12-07 through the
    # GitHub API, `reachable-manifests` list): NONE declares a `kind: nuget` or `kind: maven` entry, so for
    # the three artifact rules the count of manifests they refuse is a zero over an empty set, and is said
    # as one.
    #
    # The registry must be GitHub Packages (nuget, maven). Would a foreign host have produced a working
    # product? Yes for any feed that takes the push without that credential - a private feed is exactly
    # what a product might want, and the transport is the same (the module head of `tasks/nuget.py`
    # measured it against BaGet; a feed that ignores the credential was NOT measured, it is the reading of
    # that transcript). What it would also have done is hand a GitHub token to that host - the reason for
    # the rule, and the reason
    # deleting it is not cheaper than guarding (`credentials.py`'s measured leak is the same shape). What a
    # product does instead: write its own config for its own feed; the kernel generates only what it can
    # vouch for.
    ("nuget", "_github_registry", "which is not GitHub Packages"): EXPRESSION,
    ("maven", "repository_url", "is not GitHub's"): EXPRESSION,
    # `path:` inside the output root (nuget's pack, and maven's through the same function): a `path:` such
    # as `dist/nuget` would have packed there and worked. The rule exists because a pack EMPTIES its path
    # first, so a path outside the kernel's own tree would delete a product's files. What a product does
    # instead: declare the path under `output:`; the fix costs the one key, and no reachable manifest has it.
    ("nuget", "_inside_the_output_root", "which is not inside the output root"): EXPRESSION,
    # `deploy:dev-servers` only where the active environment's backend is `local` (or `dev-servers`, the
    # same body behind `deploy <env> up`, si#881). The servers would have
    # started anyway - they serve the local tree whatever the selection says - so the refused run would have
    # WORKED, mislabelled. biz-cockpit is the one reachable product that places the coordinate (three
    # commands) and declares a `portainer` environment beside `local`, so the rule refuses a run it can
    # make, not a manifest it declares: its manifest is not in violation. The way out is in the sentence -
    # select a local environment env-first.
    ("devservers", "_refuse_unless_local", "the dev servers serve the local tree"): EXPRESSION,
    # `releases: page:` inside the product root. A page elsewhere would have been read and measured - a
    # working gate over another checkout's file. Both reachable products that declare `releases:`
    # (agile-cockpit, simplon) keep the page inside their root; the rule costs them nothing.
    ("releasenotes", "declared", "which is outside the product root"): EXPRESSION,
    ("releasenotes", "declared", "has no `{SECTION}:` section, so this gate"): DIAGNOSIS,
    ("releasenotes", "declared", "declares no `page:`"): DIAGNOSIS,
    ("releasenotes", "declared", "which is not a version"): DIAGNOSIS,
    # `complete_from` below `from`: a requirement about a section the same manifest says may be absent
    ("releasenotes", "declared", "which would mean nothing"): DIAGNOSIS,
    ("tracker", "_destination", "has no `{SECTION}:` section"): DIAGNOSIS,
    ("tracker", "_destination", "which this simplon cannot reach"): DIAGNOSIS,
    ("tracker", "_destination", "declares no `title:`"): DIAGNOSIS,
    ("labinstance", "_spec", "is missing the '{MANIFEST_SECTION}' section"): DIAGNOSIS,
    ("labinstance", "_spec", "is missing '{MANIFEST_SECTION}.{key}'"): DIAGNOSIS,
    ("labinstance", "_spec", "must be an integer"): DIAGNOSIS,
    ("labinstance", "_spec", "must be >= 1"): DIAGNOSIS,
    # si#883: each names a `cd: estates:` no estate could be resolved from
    ("estates", "ci_estate", "is not declared in `{SAID}: paths`"): DIAGNOSIS,
    ("estates", "_spec", "must be a mapping with `paths:`"): DIAGNOSIS,
    ("estates", "_spec", "must map at least one estate name to its file"): DIAGNOSIS,
    ("estates", "_spec", "must be a file path"): DIAGNOSIS,
    # si#883: the launcher renders the name into its container route (`${!name}`) to mount the directory
    ("estates", "_spec", "which is not an environment variable name"): DIAGNOSIS,
    # si#883 review: the mount would replace a variable the launcher sets on the kernel's container
    ("estates", "_spec", "which the launcher sets on the kernel's"): DIAGNOSIS,
    # si#1224: an explicit estate (`--estate`, DELIVERY_ESTATE) that contradicts the `estate:` of the run's
    # environment. A DIAGNOSIS (Marco on #1231): with the environment's `estate:` read at run time, the run is
    # handed two estates for one deployment, and either answer deploys somewhere one source did not name - a
    # stale variable in a shell would otherwise go past the mapping the manifest declares, unseen. The sentence
    # names both sources and both ways out. Measured 2026-12-15 over the ten reachable manifests: none declares
    # `cd: estates:` or an `estate:`.
    ("estates", "named", "two sources name two estates"): DIAGNOSIS,
    # si#1224: SIMPLON_ESTATE and SIMPLON_ESTATE_FILE, the names si#883 shipped, are retired for DELIVERY_ESTATE and
    # DELIVERY_ESTATE_FILE (Marco on #1231). One raise over `estates.RETIRED`, which the launchers render too, so
    # every route refuses alike. Nothing reads either name any more, so without this a value left under one would
    # be ignored and the environment's estate deployed in its place - si#862's `_refuse_retired_keys` reasoning,
    # a diagnosis that names the new variable.
    ("estates", "named", "is retired (si#1224): {instead}"): DIAGNOSIS,
    ("labegress", "_spec", "is missing the '{MANIFEST_SECTION}' section"): DIAGNOSIS,
    ("labegress", "_spec", "is missing '{MANIFEST_SECTION}.{key}'"): DIAGNOSIS,
    # a `:` in the tag makes `<tag>:<instance>` ambiguous, so one instance's teardown can match another's
    # rule: the isolation the section exists for, broken
    ("labegress", "_spec", "must not contain ':'"): DIAGNOSIS,
    ("buildfiles", "_declared_targets", "must be a mapping - this kernel reads"): DIAGNOSIS,
    ("buildfiles", "_declared_targets", "must be a mapping of target name"): DIAGNOSIS,
    ("buildfiles", "_declared_targets", "must be a mapping, got"): DIAGNOSIS,
    ("env", "_declared", "section is missing or empty"): DIAGNOSIS,
    ("env", "_declared", "must name a declared environment"): DIAGNOSIS,
    ("carrier", "_carrier_of", "is not a declared environment"): DIAGNOSIS,
    ("carrier", "_carrier_of", "declares no `carrier:`"): DIAGNOSIS,
    ("carrier", "_carrier_of", "declares no `proxmox:`"): DIAGNOSIS,
    # Reached from `carrier.variable_roles`, which `tasks.deploy` hands a document bound to a local (the walk
    # follows that hand-off since si#928). Narrowings for a branch `up` has already taken: a carrier without
    # the half has no working meaning on that path.
    ("carrier", "_declared_portainer", "declares no `portainer:`"): DIAGNOSIS,
    ("carrier", "_declared_runner", "declares no `runner:`"): DIAGNOSIS,
}

#: For each EXPRESSION rule only, the third kind `CLAUDE.md` names: how far the rule reaches.
REACH: dict[tuple[str, str, str], str] = {
    # si#1149: SEAM - about the environments a PRODUCT packs; the catalogue declares none.
    ("library", "_environment", "and a library deploys through"): REACH_SEAM,
    ("library", "_environment", "is an address of one estate"): REACH_SEAM,
    ("library", "_environment", "brings its compose file along"): REACH_SEAM,
    ("library", "_environment", "`directories:` names"): REACH_SEAM,
    ("library", "_places", "publishes a port on"): REACH_SEAM,
    ("library", "_places", "mounts"): REACH_SEAM,
    # si#1321: MERGED - the release aggregate's plan is read off the merged tree, the catalogue's placements included.
    ("releasepipeline", "_refuse_what_cannot_move", "stays in that job after the push"): REACH_MERGED,
    # si#1167: MERGED - `gates` walks every aggregate of the merged tree's `ci build` and `ci test` groups, the
    # catalogue's placements included.
    ("cipipeline", "_refuse_publishing_member", "only the release publishes"): REACH_MERGED,
    # si#1190: MERGED - `select` and `gates` walk every leaf of the merged tree's `ci build` and `ci test` groups.
    ("cipipeline", "_refuse_opening", "opens pull requests, and"): REACH_MERGED,
    # si#1058: MERGED - `_ci_skip` is handed every placed command's spec, the catalogue's too, which is why the rule
    # sits there and not in `_ci_gate` (handed only the product's aggregates).
    ("load", "_ci_skip", "with no `label:`: only opening and"): REACH_MERGED,
    # si#858: MERGED - the kernel's own catalogue places its commands through the same `_task`.
    ("load", "_ci_skip", "`ci: skip:` says why"): REACH_MERGED,
    ("load", "_ci_skip", "An opt-out without a reason is one nobody can read back"): REACH_MERGED,
    ("load", "_ci_skip", "without `skip:`. A leaf that runs on the tag alone"): REACH_MERGED,
    # si#860: MERGED by the same path - `_ci_variant` is handed every placed command's spec, the catalogue's too.
    ("load", "_ci_variant", "`ci: platforms:` and `ci: python:` on one command"): REACH_MERGED,
    ("load", "_ci_variant", "`ci: platforms:` and `ci: emulates:` on one leaf"): REACH_MERGED,
    # si#1018: MERGED by the same path - `_ci_variant` is handed every placed command's spec.
    ("load", "_ci_variant", "`ci: routes:` and `ci: {other}:` on one command"): REACH_MERGED,
    # si#861: MERGED by the same path - `_ci_skip` is handed every placed command's spec, the catalogue's too.
    ("load", "_ci_skip", "`ci: gate:` sits on an aggregate"): REACH_MERGED,
    # si#344 C.3: `_check_results` is handed the merged Manifest, so it rules on the catalogue's placements too.
    ("ports", "_check_results", "so only a task under `ci: test:` produces one"): REACH_MERGED,
    ("ports", "_check_release", "and no test produces a result about it"): REACH_MERGED,
    ("ports", "_check_release", "so no release goes past a test that ran"): REACH_MERGED,
    ("ports", "_check_release", "and binds no test result to its"): REACH_MERGED,
    ("load", "_task", "only an aggregate under `ci: release:` does"): REACH_MERGED,
    ("load", "_task", "a release aggregate names exactly"): REACH_MERGED,
    # si#1248: MERGED - `_check_advisory_consumed` and `_validate_taxonomy` are handed the merged tree, the catalogue's
    # placements included.
    ("ports", "_check_advisory_consumed", "is `advisory`: a derived job does not depend on its verdict"): REACH_MERGED,
    ("load", "_validate_taxonomy", "advisory and before_all together"): REACH_MERGED,
    ("load", "_task", "is a deploy, and every later leaf of its job waits for it"): REACH_MERGED,
    ("load", "_task", "publishes, and `advisory` would tolerate its red"): REACH_MERGED,
    ("load", "_token_reads", "names a write"): REACH_MERGED,
    ("ports", "_check_bundles", "leaves `stop_on_failure` false"): REACH_MERGED,
    ("ports", "_check_bundles", "the aggregate makes its bundle"): REACH_MERGED,
    ("ports", "_check_release_first", "a dispatch release is checked before anything is cut"): REACH_MERGED,
    # si#5's one expression rule. MERGED: this kernel's own manifest goes through the same parser, so a
    # stray key under a carrier of simplon's own would be refused exactly the same way. It declares no
    # carrier today, which is why the claim is about the parser rather than about a placement.
    # si#267. MERGED, and it is a placement rather than a claim about a parser: this kernel's own
    # `simplon.firn` names `runner: { kind: self-hosted-debian, labels: ghr-8 }`, so both rules rule on
    # the kernel's own CI job every time the workflows are generated.
    ("workflowgen", "_machine", "declares both"): REACH_MERGED,
    ("workflowgen", "_with_runner_env", "already sets"): REACH_MERGED,
    # si#1010. MERGED: every workflow the kernel renders goes through `_app_token`, simplon's own release.yml
    # included, whose `homebrew-tap` job runs the catalogue's `release:homebrew-tap`, the one `token: app` leaf.
    ("workflowgen", "_app_token", "runs {len(leaves)} leaves"): REACH_MERGED,
    # si#1311. MERGED: every job's hand-off is planned here, simplon's own ci.yml and release.yml included.
    ("handoff", "plan", "covers what this job runs"): REACH_MERGED,
    # si#1311. MERGED: every rendered job that can publish is asked, simplon's own release.yml included.
    ("workflowgen", "_refuse_a_build_with_no_output", "NO_OUTPUT"): REACH_MERGED,
    ("workflowgen", "_app_token", "so which value wins would be hidden"): REACH_MERGED,
    # si#1122. MERGED as a claim about the parser: the load runs every `kind: vsix` entry through
    # `vsixregistry.check`, published or not, one the kernel's own manifest declared included. simplon declares
    # none, so it is not a placement.
    ("vsixregistry", "registry_of", "is none of them"): REACH_MERGED,
    ("vsixregistry", "registry_of", "names the server twice"): REACH_MERGED,
    ("vsixregistry", "registry_of", "names a server and no"): REACH_MERGED,
    # si#490, moved by si#862. MERGED as a claim about the parser: every manifest's `workflows: release:` goes
    # through these two rules beside its ReleaseTask, this kernel's own manifest included (its `ci release all`
    # derives its release.yml). The catalogue declares no ReleaseTask, so it is not a placement.
    ("releasepipeline", "refuse_a_second_shape", "and the trigger is derived from the release aggregate"):
        REACH_MERGED,
    ("releasepipeline", "refuse_a_second_shape", "is derived from the release aggregate '{words}' - {queued}"):
        REACH_MERGED,
    # si#862. MERGED as a claim about the parser: `_the_release` is handed the loaded manifest, the catalogue's
    # placements with the product's, so a ReleaseTask the catalogue declared would be counted with the
    # product's. The catalogue declares none, so it is not a placement.
    ("releasepipeline", "_the_release", "more than one release aggregate"): REACH_MERGED,
    # si#1286, the same claim: the cells are looked for in the loaded manifest, the catalogue's placements with it.
    ("releasecells", "_refuse_a_second_release", "each derives release.yml, and a file has one owner"): REACH_MERGED,
    ("releasecells", "_refuse_a_second_release", "more than one aggregate under `ci release` declares"): REACH_MERGED,
    ("carrierspec", "_block", "does not take"): REACH_MERGED,
    # si#781, the same claim about the same parser: a `runner:` under a carrier of simplon's own would be
    # refused the same way. simplon declares no carrier, so it is a claim about the parser, not a placement.
    ("carrierspec", "_runner", "names an owner and no repository"): REACH_MERGED,
    ("environments", "_repository", "does not take"): REACH_MERGED,
    ("environments", "_names", "may not name"): REACH_MERGED,
    # si#782. MERGED as a claim about the parser, like si#5's: this kernel's own manifest goes through
    # `parse_data` too, and declares no `directories:` today.
    ("environments", "_directories", "entry does not take"): REACH_MERGED,
    ("environments", "_directories", "is not a uid or uid:gid"): REACH_MERGED,
    ("environments", "_quoted", "must be quoted"): REACH_MERGED,
    ("environments", "carrier_path", "may only use letters, digits"): REACH_MERGED,
    # si#880, the same claim about the same parser: simplon's own `cd:` goes through `parse_data` too.
    ("environments", "parse_data", "an environment takes"): REACH_MERGED,
    ("environments", "_container", "`container:` does not take"): REACH_MERGED,
    ("environments", "_proxy", "`proxy:` does not take"): REACH_MERGED,
    ("environments", "_login", "does not take"): REACH_MERGED,
    # si#1393: every carrier of a document, simplon's own if it declared one.
    ("carrierspec", "_certificates", "does not take"): REACH_MERGED,
    ("carrierspec", "_firewall", "does not take"): REACH_MERGED,
    ("carrierspec", "_carrier", "lets nobody in at port"): REACH_MERGED,
    ("carrierspec", "_nexus_repository", "does not take"): REACH_MERGED,
    ("carrierspec", "_nexus_repository", "carries a login"): REACH_MERGED,
    # si#1313: the servers of any environment, simplon's own `cd:` too if it declared some.
    ("devservers", "_server", "unknown key"): REACH_MERGED,
    ("devservers", "_cwd", "must be a plain relative path under the product root"): REACH_MERGED,
    ("devservers", "_venv", "both plain relative paths under"): REACH_MERGED,
    ("environments", "_docker_words", "must be quoted"): REACH_MERGED,
    # si#809, the same claim about the same parser.
    ("environments", "directory_path", "name a value only as"): REACH_MERGED,
    ("layout", "declared", "does not take"): REACH_MERGED,
    # si#936, the same claim about the same parser.
    ("layout", "_project_map", "has to be <technology>/<project>"): REACH_MERGED,
    ("layout", "declared", "is not a version this kernel knows"): REACH_MERGED,
    ("load", "_single_dashed_letter", "must be a single dash plus one letter"): REACH_MERGED,
    ("load", "_validate_taxonomy", "missing help"): REACH_MERGED,
    ("load", "_validate_taxonomy", "disagree on stop_on_f"): REACH_MERGED,
    ("load", "_enforce_the_catalogue_owns_the_groups", "may not declare `taxonomy:`"): REACH_SEAM,
    ("load", "_enforce_the_catalogue_owns_the_groups", "names a group the catalogue's `groups:` does not declare"):
        REACH_SEAM,
    ("clitaxonomy", "merge_trees", "declared in BOTH the catalogue and the product manifest"): REACH_SEAM,
    ("treeform", "merge", "names a group the platform's tree does not declare"): REACH_SEAM,
    ("treeform", "merge", "shape_is_the_platforms"): REACH_SEAM,
    ("treeform", "_merge_tasks", "is declared as one kind of task and refined as another"): REACH_MERGED,
    ("treeform", "_merge_tasks", "redeclares `{yamlwords.RUNS}:`"): REACH_MERGED,
    ("treeform", "_resolve_one", "declares `impl:`"): REACH_MERGED,
    ("treeform", "_resolve_one", "binds a port and also pins"): REACH_MERGED,
    ("treeform", "_resolve_one", "takes that port from `deploy: source:`"): REACH_MERGED,
    ("treeform", "_resolve_one", "takes that port from the `contexts:`"): REACH_MERGED,
    ("treeform", "_resolve_one", "The page goes to the `path:`"): REACH_MERGED,
    ("treeform", "check_no_old_form", "is written in the flat command form"): REACH_SEAM,
    # a manifest says which words it is in; the kernel's catalogue is read by the kernel beside it and says nothing
    ("treeform", "check_words", "does not say `{key}: {version}`"): REACH_SEAM,
    # both rule on the merged tasks: a command of the catalogue says them for the tasks that run it
    ("testlevels", "check", "every test says its level and its type"): REACH_MERGED,
    ("treeform", "check_coordinate_placement", "is one of the platform's own group names"): REACH_MERGED,
    ("treeform", "check_coordinate_placement", "command belongs under `"): REACH_MERGED,
    ("treeform", "refuse_area_shape", "declares `transparent:`"): REACH_SEAM,
    # Labelled SEAM, not MERGED, on a measurement: `load` does run this over the catalogue's own `ci`
    # groups, but those carry no command at all (every coordinate the catalogue places is under `support`),
    # so the recorder below is never handed a coordinate of the kernel's half. REACH_MERGED here would be
    # a claim the measurement cannot back; it becomes true the day the catalogue places one under `ci`.
    ("treeform", "refuse_area_shape", "Nothing under `ci:` takes an environment"): REACH_SEAM,
    # The `suites:` section is not part of the merged tree at all - it is product data end to end - so
    # "the kernel too" is a real statement here rather than an empty one: a kernel manifest declaring
    # `suites:` goes through the same `declared()` with no exemption path.
    ("testrun", "declared", "at most one suite may declare args: true"): REACH_MERGED,
    # The six modules si#53 brought into the population. All REACH_MERGED, and none of it is a coincidence
    # of wording: each of these sections is product-owned data the kernel reads through the SAME function
    # for its own manifest - simplon declares `site:` and `workflows:` and goes through `site.declared`,
    # `docker.pinned_image` and `workflowgen.parse` with no exemption path. si#47 is the precedent that
    # settled the pin case by making the kernel pin its own images rather than keeping the rule for
    # products.
    ("docker", "pinned_image", "must pin a version ('<image>:<tag>')"): REACH_MERGED,
    ("docker", "pinned_image", "not the moving tag 'latest'"): REACH_MERGED,
    ("nexusproxy", "declared", "content_probe_path' must be a CONTENT path"): REACH_MERGED,
    ("site", "_pinned_theme", "'theme' must pin a version"): REACH_MERGED,
    ("site", "_pinned_theme", "which is a query rather than a version"): REACH_MERGED,
    ("workflowgen", "_exception", "must say why no datum expresses this workflow"): REACH_MERGED,
    ("workflowgen", "_exception", "must be a sentence saying why"): REACH_MERGED,
    # si#864: `workflowgen.parse` reads the kernel's manifest as it reads a product's. simplon's own `handoff-canary`
    # wrote jobs and carried the exception until si#1119.
    ("workflowgen", "_workflow", "and is no Exception (si#864)"): REACH_MERGED,
    ("workflowgen", "_workflow", "is retired (si#864)"): REACH_MERGED,
    ("nuget", "_github_registry", "which is not GitHub Packages"): REACH_MERGED,
    ("maven", "repository_url", "is not GitHub's"): REACH_MERGED,
    # si#1216: no exemption - a vsix or a jar the kernel's own manifest declared would take its version the same way;
    # since si#530 a nuget package too (`nuget._version`, for `build:nuget-pack` and `release:nuget`).
    ("vsix", "release_version", "is no release tag vX.Y.Z"): REACH_MERGED,
    ("nuget", "_inside_the_output_root", "which is not inside the output root"): REACH_MERGED,
    # si#1299. MERGED as a claim about the reader: simplon's own `kind: file` entry would be held to both. It fetches
    # none, so it is not a placement.
    ("fetchfile", "declared", "deliver the old file for a moved version"): REACH_MERGED,
    ("fetchfile", "_mirrors", "names the entry's own `url:` again"): REACH_MERGED,
    ("devservers", "_refuse_unless_local", "the dev servers serve the local tree"): REACH_MERGED,
    ("releasenotes", "declared", "which is outside the product root"): REACH_MERGED,
    # si#916 F10: MERGED - `website:` is read from the manifest a product loads, and the kernel's own simplon.firn
    # is the one manifest that wrote `after:`; it moved to the `published` kind in the same change.
    ("site", "pages", "`after:` is retired (si#916)"): REACH_MERGED,
}


# --- reading the refusals out of the source --------------------------------------------------------------
#
# A small call-graph walk, and small on purpose. It follows exactly three kinds of edge, each of which is
# a thing this kernel actually does on the way from a manifest to a decision:
#
#   - `helper(...)`            a module-local function, or one bound by `from simplon.x import helper`
#                              (aliases too), walked where it is defined (si#888)
#   - `treeform.merge(...)`    a function in another simplon module, resolved through this module's imports
#   - `_ManifestModel(...)`    a Pydantic model's own validators, which pydantic calls and no call
#                              expression names - without this edge the loader's own rules are invisible
#
# It follows no dynamic dispatch and no callable passed as a value, and it does not need to: measured
# against the hand-made population it replaces, it reproduces `treeform.py` exactly (22) and `manifest.py`
# exactly (33 once the funnel is dropped), and `testrun.declared`'s closure is exactly the sixteen si#61
# counted by hand. Three independent agreements with a number somebody else measured is what makes this a
# derivation rather than a guess.


class _Module:
    """One kernel module's syntax tree, indexed by what the walk asks it: functions, classes, imports."""

    def __init__(self, dotted: str) -> None:
        self.dotted = dotted
        self.path = _module_file(dotted)
        if self.path is None:
            raise ValueError(f"no such kernel module: {dotted} - the walk is broken, not the kernel")
        source = self.path.read_text(encoding="utf-8")
        if not source.strip():
            raise ValueError(f"{self.path} is empty")
        self.tree = ast.parse(source)
        self.funcs: dict[str, list[ast.AST]] = {}
        self.classes: dict[str, ast.ClassDef] = {}
        self._index(self.tree)
        self.imports = self._imports()
        self.names = self._names()

    def _index(self, node) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                self.classes[child.name] = child
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs.setdefault(child.name, []).append(child)
            self._index(child)

    def _imports(self) -> dict[str, str]:
        """alias -> simplon-relative module, for the `module.function` edge."""
        out: dict[str, str] = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("simplon"):
                base = node.module[len("simplon."):] if node.module != "simplon" else ""
                for alias in node.names:
                    dotted = f"{base}.{alias.name}" if base else alias.name
                    if _module_file(dotted):
                        out[alias.asname or alias.name] = dotted
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("simplon."):
                        dotted = alias.name[len("simplon."):]
                        if _module_file(dotted):
                            out[alias.asname or alias.name.split(".")[-1]] = dotted
        return out

    def _names(self) -> dict[str, tuple[str, str]]:
        """alias -> (simplon-relative module, name), for a name imported bare with `from simplon.x import f`
        (si#888). Without it a call spelled `f(...)` is not walked where `x.f(...)` is, and the population
        changes with the spelling."""
        out: dict[str, tuple[str, str]] = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("simplon."):
                base = node.module[len("simplon."):]
                if not _module_file(base):
                    continue
                for alias in node.names:
                    if alias.name != "*" and not _module_file(f"{base}.{alias.name}"):
                        out[alias.asname or alias.name] = (base, alias.name)
        return out

    def is_model(self, name: str) -> bool:
        """A pydantic model: a class of this module whose bases reach `BaseModel`, directly or through other
        classes of this module. Transitive since si#344 B2: the generated `artifactschema` writes one model
        per artifact kind as a subclass of the kind it refines, and only the root names `BaseModel`."""
        seen: set[str] = set()
        stack = [name]
        while stack:
            current = stack.pop()
            klass = self.classes.get(current)
            if klass is None or current in seen:
                continue
            seen.add(current)
            for base in klass.bases:
                if getattr(base, "id", "") == "BaseModel":
                    return True
                if isinstance(base, ast.Name):
                    stack.append(base.id)
        return False


def _module_file(dotted: str):
    candidate = SRC.joinpath(*dotted.split("."))
    for path in (candidate.with_suffix(".py"), candidate / "__init__.py"):
        if path.exists():
            return path
    return None


def _dotted_of(path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


@functools.lru_cache(maxsize=None)
def _module(dotted: str) -> _Module:
    return _Module(dotted)


def _kernel_modules() -> list[str]:
    return sorted(_dotted_of(path) for path in SRC.rglob("*.py"))


def _is_the_section_walk(called, module: _Module) -> bool:
    """Is this call `context.section(...)` - the accessor, not a reader? See `SECTION_ACCESSOR`."""
    target, name = SECTION_ACCESSOR
    return (isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name)
            and called.attr == name and module.imports.get(called.value.id) == target)


def _is_the_accessor_call(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == DOCUMENT_ACCESSOR)


def _bound_to_the_document(scope: ast.AST) -> set[str]:
    """The locals `scope` binds to a `manifest_data()` call (`document = ctx.manifest_data()`), or to one of
    two values of which that call is one (`data = registry if registry is not None else ctx.manifest_data()`)."""
    def fetched(value: ast.AST) -> bool:
        if isinstance(value, ast.IfExp):
            return fetched(value.body) or fetched(value.orelse)
        if isinstance(value, ast.BoolOp):
            return any(fetched(operand) for operand in value.values)
        return _is_the_accessor_call(value)

    return {node.targets[0].id for node in ast.walk(scope)
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and fetched(node.value)}


def _handoffs_in(scope: ast.AST, module: _Module) -> list[ast.Call]:
    """Every call in `scope` HANDED the manifest document, the section walk excepted: an argument that is a
    `manifest_data()` call, or a local the function bound to one (si#928).

    The local is the shape a reader takes when the fetch has a failure of its own to answer -
    `adapters.tracker.declared` fetches inside a `try` that turns an unreadable manifest into a sentence, and
    then hands the document on. Without the local that hand-off was invisible.
    """
    bound = _bound_to_the_document(scope) if scope is not module.tree else set()
    out: list[ast.Call] = []
    for node in ast.walk(scope):
        if not isinstance(node, ast.Call) or _is_the_section_walk(node.func, module):
            continue
        handed = [*node.args, *(kw.value for kw in node.keywords)]
        if any(_is_the_accessor_call(arg) or (isinstance(arg, ast.Name) and arg.id in bound) for arg in handed):
            out.append(node)
    return out


def _reads_the_document_inline(scope: ast.AST, module: _Module) -> bool:
    """Does `scope` read the document by key ITSELF - `.get(k)`, `[k]`, `k in`, a method on it, or the first
    step of the section walk - on a `manifest_data()` call or on a local bound to one?"""
    bound = _bound_to_the_document(scope)

    def is_document(node: ast.AST) -> bool:
        return _is_the_accessor_call(node) or (isinstance(node, ast.Name) and node.id in bound)

    for node in ast.walk(scope):
        if isinstance(node, ast.Attribute) and is_document(node.value):
            return True
        if isinstance(node, ast.Subscript) and is_document(node.value):
            return True
        if (isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops)
                and any(is_document(c) for c in node.comparators)):
            return True
        if (isinstance(node, ast.Call) and _is_the_section_walk(node.func, module)
                and node.args and is_document(node.args[0])):
            return True
    return False


def _document_handoffs(module: _Module) -> list[ast.Call]:
    """Every call in `module` handed the manifest document (`_handoffs_in`), each once."""
    seen: dict[int, ast.Call] = {}
    for scope in [module.tree, *(function for bodies in module.funcs.values() for function in bodies)]:
        for node in _handoffs_in(scope, module):
            seen.setdefault(id(node), node)
    return list(seen.values())


@functools.lru_cache(maxsize=None)
def _document_entries() -> tuple[tuple[str, str], ...]:
    """Every function the kernel hands the manifest DOCUMENT to, read off the call sites.

    `declared(ctx.manifest_data(), ...)` names `declared` as an entry point without anybody saying so.
    A module that reads the document inline instead - `ctx.manifest_data().get(SECTION)` - has no such
    function and is answered by `_inline_readers` below, not here.
    """
    found: set[tuple[str, str]] = set()
    for dotted in _kernel_modules():
        module = _module(dotted)
        for node in _document_handoffs(module):
            called = node.func
            if isinstance(called, ast.Name):
                found.add((dotted, called.id))
            elif isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
                target = module.imports.get(called.value.id)
                if target:
                    found.add((target, called.attr))
    if not found:
        raise ValueError(f"no function is handed {DOCUMENT_ACCESSOR}() - the walk is broken, not the kernel")
    return tuple(sorted(found))


@functools.lru_cache(maxsize=None)
def _inline_readers() -> tuple[str, ...]:
    """Modules with a function that fetches the manifest document and then reads it ITSELF, or hands it to
    nobody - the reads the walk cannot follow, because it enters only functions the document is handed to.

    Asked per FUNCTION since si#928. It used to be asked per module - a module that handed the document to
    any function at all, or that held an entry point anywhere, was "covered" - and that let a task body read
    a section inline beside a reader it did hand the document to: `tasks.env.environments` handed it to
    `matrix_section` and then read `env_var` off it in the same body.
    """
    out: set[str] = set()
    for dotted in _kernel_modules():
        module = _module(dotted)
        for bodies in module.funcs.values():
            for function in bodies:
                if not _calls_the_accessor(function):
                    continue
                # A function may FETCH the document and hand it straight to somebody else's function
                # (`tasks/workflows.py` -> `workflowgen.parse`); that one is covered by the callee.
                if not _handoffs_in(function, module) or _reads_the_document_inline(function, module):
                    out.add(dotted)
    return tuple(sorted(out))



def _calls_the_accessor(node: ast.AST) -> bool:
    return any(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
               and call.func.attr == DOCUMENT_ACCESSOR for call in ast.walk(node))


@functools.lru_cache(maxsize=None)
def _reader_functions(dotted: str) -> frozenset[str]:
    """The functions of one module that reach `manifest_data()`, themselves or through a module-local call."""
    module = _module(dotted)
    hit = {name for name, bodies in module.funcs.items() if any(_calls_the_accessor(b) for b in bodies)}
    grew = True
    while grew:
        grew = False
        for name, bodies in module.funcs.items():
            if name not in hit and any(isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                                       and call.func.id in hit for b in bodies for call in ast.walk(b)):
                hit.add(name)
                grew = True
    return frozenset(hit)


def _generated_task_classes() -> set[str]:
    """The task classes firn generates (si#400 4b, the `Tasks` template), by firn's own id line in the file.

    Each one imports the body it wraps (`run = staticmethod(_body)`), which `_borrowers` reads as borrowing
    that body's reader. The wrapper decides nothing - `test_a_generated_task_class_refuses_nothing` holds
    that - so they are accounted for by this derivation, not by one typed reason per task.
    """
    return {_dotted_of(path) for path in (SRC / "tasks").glob("*.py") if "id=[Tasks:" in path.read_text()}


@functools.lru_cache(maxsize=None)
def _borrowers() -> dict[str, tuple[str, ...]]:
    """Modules that use another module's reader function and do not call the accessor themselves (si#331).

    A use is `module.reader` - called or handed on - or `from simplon.module import reader`.
    """
    out: dict[str, set[str]] = {}
    for dotted in _kernel_modules():
        module = _module(dotted)
        if _calls_the_accessor(module.tree):
            continue
        used: set[str] = set()
        for node in ast.walk(module.tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                target = module.imports.get(node.value.id)
                if target and target != dotted and node.attr in _reader_functions(target):
                    used.add(f"{target}.{node.attr}")
            elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("simplon."):
                base = node.module[len("simplon."):]
                if _module_file(base):
                    used.update(f"{base}.{alias.name}" for alias in node.names
                                if alias.name in _reader_functions(base))
        if used:
            out[dotted] = used
    return {dotted: tuple(sorted(used)) for dotted, used in sorted(out.items())}

# --- which top-level SECTIONS the kernel reads (si#346) ---------------------------------------------------
#
# The firn model of a manifest (`simplon.manifest`) has one property per section the kernel reads, and the
# list of those sections is the same kind of number the census is: typed, it is wrong on the first day
# nobody checks it. So it is DERIVED, from the same two seams the population is - `manifest.load(text)` and
# `ProductContext.manifest_data()` - by following the document itself rather than guessing it by name.
#
# THE FIRST DRAFT GUESSED IT BY NAME, and the guess is worth recording because it is si#83's mistake in a
# new place: a set that looks right and is not the set being talked about. Taking any local called `data`,
# `document`, `doc`, `raw` or `mapping` for the manifest found 30 keys, and eleven of them were not
# top-level manifest keys at all: `name` and `jobs` off a RENDERED workflow (`workflowgen`), `reference`,
# `platforms` and `manifests` off an image's JSON (`tasks.image`), `url`/`ref`/`compose`/`credential_from`
# off a `repository:` entry (`environments`), `max_id_len` off the `instance:` section `labinstance` binds
# to `data`, and `"\n"` from a `"\n" in data` on a YAML scalar. It also MISSED `ci`, `images`, `website`,
# `suites`, `releases`, `tracker`, `claude`, `nexus`, `build`, `instance`, `lab_egress`, `generate` and
# `taxonomy` - every section read through a loop variable, `context.section(...)` or a pydantic model.
# Renaming kernel locals to fit a heuristic would have made the test pass and the derivation no truer.
#
# So the walk is a data flow, and every step of it is a rule stated here:
#   - The document is born at a seam: a `.manifest_data()` call, or - inside `manifest.load` - the local
#     parsed from the text the loader was handed (`data = cast(Any, yamlkeys.load(text)) or {}`).
#   - It travels by assignment (`data = ctx.manifest_data()`, `x = data or {}`, `{**data, ...}`) and by
#     being handed to a kernel function, whose parameter at that position then IS the document.
#   - It is READ by `X.get(k)`, `X[k]`, `k in X`, the first path step of `context.section(X, k, ...)`, and
#     `Model.model_validate(X)`, which reads the model's fields - except a key the kernel itself wrote into
#     the spread it validates (`load` validates `{**data, "groups": ..., "commands": {}}`, so `groups` there
#     is the kernel's own output, not the manifest's).
#   - `k` is a string, a module constant bound to strings (`SECTION`, `SOURCE_SECTION`), or a loop
#     variable over them (`for area in ("ci", "cd")`).
#
# AND ONE RULE SEPARATES A KEY THE KERNEL MODELS FROM ONE IT READS ONLY TO REFUSE. si#344 refuses
# `groups:`, `env_groups:`, a top-level `default:`/`environments:`/`site:` and the flat form's `import:` BY
# NAME, so all of them are read - and none of them is a section a product may write. What tells them apart
# is not a list of those keys (a second source of `check_no_pre_si344_form`'s own sentences) but the shape
# of the function that reads them: A FUNCTION HANDED THE DOCUMENT THAT RETURNS NO VALUE IS A CHECK. It
# hands no section on to anything, so whatever it reads it reads to refuse or to let pass. HANDED is part
# of the rule, not a figure of speech: a function where the document is BORN - a task body calling
# `ctx.manifest_data()` and returning nothing, a seam - is never a check, however it ends, because there
# the reading and the using are one body (the first cut dropped every read in any value-less function,
# and `env_var` survived only because `tasks.env.environments` happens to `return 0`). A key read only
# in checks is refused, not modelled; a key a check reads AND a reader reads (`tasks`, which
# `check_no_old_form` inspects and `load` consumes) is modelled, because the reader is what makes it so.
# `test_a_key_the_kernel_reads_only_to_refuse_is_not_a_section` pins the dropped set EXACTLY to the keys
# si#344 cut, so the rule cannot quietly widen and drop a real section with them.
#
# A HAND-OFF THE WALK CANNOT RESOLVE IS A SECTION IT CANNOT SEE: `Cls.method(data)`, `self.m(data)`, a
# constructor, a function from a module outside the kernel. Each would shrink the answer silently, so the
# walk collects them and `test_every_hand_off_of_the_document_is_followed` holds that list at empty.
#
# A READ BY A KEY THE WALK CANNOT RESOLVE IS THE SAME BLIND SPOT FROM THE OTHER END: `document.get(kind)`
# with `kind` a parameter reads a section, and `_strings` turns it into no key at all. The walk collects
# those sites too, and `test_every_unresolved_key_read_is_named` pins them to `KEY_READS_COVERED`, each
# with the route by which its section is counted anyway - so a new one goes red instead of shrinking the
# answer (si#346's final review measured `deployment._entry` dropping both of its reads this way).
#
# What this cannot see, said rather than discovered: a manifest TEXT parsed somewhere other than the two
# seams (`environments.parse`, since deleted by si#670, and `tasks/toolchain.py`'s splice) - measured on
# the day this was written to read `cd` and `ci` only, both found here through the seams anyway - and a pydantic validator's own reads,
# because a model reads its FIELDS and a before-validator that tests for a key the model does not carry
# (`_reject_removed_composites`) is refusing it by construction. Three more, named by si#346's final
# review and not followed:
#   - the document flowing OUT through a return value. The walk follows it into callees, never back to
#     a caller, so a helper that returns the parsed document hands it to reads nobody walks.
#     `tasks/manifestmodel._load` (in `READS_INLINE` for that reason) and `tasks/firneditor._pinned` are the
#     ones there are, named with their reasons in `RETURNS_THE_DOCUMENT` and computed by
#     `test_every_helper_that_returns_the_document_is_named`, so a third one goes red;
#   - a starred or double-starred hand-off (`f(*args)`, `f(**data)`): `positions` and `keywords` see
#     only plain arguments, so the parameter that receives the document is never marked;
#   - `_model_fields` reads a model's own annotated fields only - not a `ClassVar` (which it wrongly
#     counts), not `validation_alias`/`AliasChoices`, and not a field inherited from a base model.


def _string_constants(module: _Module) -> dict[str, tuple[str, ...]]:
    """name -> the strings a module-level constant binds (`SECTION = "x"`, `SECTIONS = ("a", "b")`), and as
    `module.NAME` the ones of `yamlwords` where the module imports it (si#1422): the keys every reader of a command
    tree takes from there."""
    out: dict[str, tuple[str, ...]] = {}
    if module.imports.get("yamlwords") == "manifest.yamlwords":
        out = {f"yamlwords.{name}": strings for name, strings in _string_constants(_module("manifest.yamlwords")).items()}
    for node in module.tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            items = node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
            strings = [s for item in items if not isinstance(item, ast.Name) for s in _strings(item, out)]
            if strings and len(strings) == len(items):
                out[node.targets[0].id] = tuple(strings)
    return out


def _strings(node: ast.AST, names: dict[str, tuple[str, ...]]) -> tuple[str, ...]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return (node.value,)
    if isinstance(node, ast.Name):
        return names.get(node.id, ())
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return names.get(f"{node.value.id}.{node.attr}", ())
    if isinstance(node, ast.Tuple):
        return tuple(s for element in node.elts for s in _strings(element, names))
    return ()


def _returns_a_value(function: ast.AST) -> bool:
    return any(isinstance(node, (ast.Yield, ast.YieldFrom))
               or (isinstance(node, ast.Return) and node.value is not None
                   and not (isinstance(node.value, ast.Constant) and node.value.value is None))
               for node in ast.walk(function))


def _positional(function) -> list[str]:
    return [p.arg for p in (*function.args.posonlyargs, *function.args.args)]


def _model_fields(klass: ast.ClassDef) -> tuple[str, ...]:
    """The keys a pydantic model reads: its annotated fields, by `alias=` where it has one."""
    out = []
    for statement in klass.body:
        if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            alias = [kw.value.value for kw in getattr(statement.value, "keywords", ())
                     if kw.arg == "alias" and isinstance(kw.value, ast.Constant)]
            out.append(alias[0] if alias else statement.target.id)
    return tuple(out)


class _Read(NamedTuple):
    """One reading site of a top-level key."""

    key: str
    module: str
    function: str
    line: int
    check: bool  # read in a function HANDED the document that returns no value


@functools.lru_cache(maxsize=None)
def _document_reads() -> tuple[_Read, ...]:
    """Every place the manifest DOCUMENT is read by key, following the document from both seams."""
    return _document_flow()[0]


@functools.lru_cache(maxsize=None)
def _document_flow() -> tuple[tuple[_Read, ...], tuple[str, ...], tuple[str, ...]]:
    """The reads; every call handed the document that resolves to no kernel function; every read of the
    document by a key the walk cannot resolve to a string (`document.get(kind)`)."""
    queue: list[tuple[str, str, frozenset[str] | None]] = []
    for dotted in _kernel_modules():
        for name, functions in _module(dotted).funcs.items():
            if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                   and node.func.attr == DOCUMENT_ACCESSOR for f in functions for node in ast.walk(f)):
                queue.append((dotted, name, frozenset()))
    queue.append((*LOADER_ENTRY, None))  # None: the document is what the loader parses its text into

    reads: list[_Read] = []
    unresolved: list[str] = []
    blind: list[str] = []
    seen: set = set()
    while queue:
        item = queue.pop()
        if item in seen:
            continue
        seen.add(item)
        dotted, name, handed = item
        module = _module(dotted)
        for function in module.funcs.get(name, []):
            reads.extend(_reads_in(module, function, handed, queue, unresolved, blind))
    return tuple(sorted(set(reads))), tuple(sorted(set(unresolved))), tuple(sorted(set(blind)))


def _reads_in(module: _Module, function, handed: frozenset[str] | None, queue: list,
              unresolved: list[str], blind: list[str]) -> list[_Read]:
    names = dict(_string_constants(module))
    if handed is None:
        text = _positional(function)[0]
        bound = {node.targets[0].id for node in ast.walk(function)
                 if isinstance(node, ast.Assign) and len(node.targets) == 1
                 and isinstance(node.targets[0], ast.Name)
                 and any(isinstance(call, ast.Call) and any(isinstance(a, ast.Name) and a.id == text
                                                            for a in call.args)
                         for call in ast.walk(node.value))}
    else:
        bound = set(handed)

    def is_document(node) -> bool:
        if isinstance(node, ast.Name):
            return node.id in bound
        if isinstance(node, ast.BoolOp):
            return any(is_document(value) for value in node.values)
        if isinstance(node, ast.IfExp):
            return is_document(node.body) or is_document(node.orelse)
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == DOCUMENT_ACCESSOR)

    # The keys the kernel WRITES into a spread of the document (`{**data, "groups": ...}`) are its own.
    written: set[str] = set()
    grew = True
    while grew:
        grew = False
        for node in ast.walk(function):
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target, value = node.targets[0], node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                target, value = node.target, node.value
            else:
                continue
            if not isinstance(target, ast.Name):
                continue
            spread = isinstance(value, ast.Dict) and any(
                key is None and is_document(item) for key, item in zip(value.keys, value.values))
            if spread:
                written.update(s for key in value.keys if key is not None for s in _strings(key, names))
            if target.id not in bound and (spread or is_document(value)):
                bound.add(target.id)
                grew = True
    for node in ast.walk(function):
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name) and _strings(node.iter, names):
            names[node.target.id] = _strings(node.iter, names)

    dotted, name = module.dotted, function.name
    check = bool(handed) and not _returns_a_value(function)
    out: list[_Read] = []
    for node in ast.walk(function):
        keys: tuple[str, ...] = ()
        key_node: ast.AST | None = None  # the expression a by-key read of the document reads with
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
                and node.args and is_document(node.func.value)):
            key_node = node.args[0]
        elif isinstance(node, ast.Subscript) and is_document(node.value):
            key_node = node.slice
        elif (isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.In)
              and is_document(node.comparators[0])):
            key_node = node.left
        elif isinstance(node, ast.Call) and _is_the_section_walk(node.func, module):
            if len(node.args) > 1 and is_document(node.args[0]):
                key_node = node.args[1]  # the first path step is the top-level key
        elif isinstance(node, ast.Call):
            positions = [i for i, arg in enumerate(node.args) if is_document(arg)]
            keywords = {kw.arg for kw in node.keywords if kw.arg and is_document(kw.value)}
            called = node.func
            if not (positions or keywords):
                pass
            elif (isinstance(called, ast.Attribute) and called.attr == "model_validate"
                  and isinstance(called.value, ast.Name) and module.is_model(called.value.id)):
                keys = tuple(k for k in _model_fields(module.classes[called.value.id]) if k not in written)
            else:
                target = None
                if isinstance(called, ast.Name) and called.id in module.funcs:
                    target = (dotted, called.id)
                elif isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
                    imported = module.imports.get(called.value.id)
                    target = (imported, called.attr) if imported else None
                callees = _module(target[0]).funcs.get(target[1], []) if target else []
                if not callees and not (isinstance(called, ast.Name) and called.id in vars(builtins)):
                    unresolved.append(f"{dotted}:{node.lineno} {ast.unparse(called)}(...)")
                for callee in callees:
                    positional = _positional(callee)
                    every = {*positional, *(p.arg for p in callee.args.kwonlyargs)}
                    params = {positional[i] for i in positions if i < len(positional)} | (keywords & every)
                    queue.append((target[0], target[1], frozenset(params)))
        if key_node is not None:
            keys = _strings(key_node, names)
            if not keys:
                # The document IS read here, by a key no rule above resolves (a parameter, a
                # comprehension variable). Dropping it would shrink sections_read() silently (si#346).
                blind.append(f"{dotted}.{name}: {ast.unparse(node)}")
        out.extend(_Read(key, dotted, name, node.lineno, check) for key in keys)
    return out


def sections_read() -> frozenset[str]:
    """The top-level manifest keys this kernel reads, derived from both seams (si#346).

    A key read only by a CHECK - a function handed the document that returns no value - is not among
    them: it is read to be refused. See the block above for why that is a shape and not a list.
    """
    return frozenset(read.key for read in _document_reads() if not read.check)


def _closure(entries):
    """Every function body reachable from `entries`, as (module, FunctionDef)."""
    seen: set[tuple[str, str]] = set()
    bodies: list[tuple[str, ast.AST]] = []
    queue = list(entries)
    while queue:
        dotted, name = queue.pop()
        if (dotted, name) in seen:
            continue
        seen.add((dotted, name))
        module = _module(dotted)
        if name not in module.funcs and name in module.names:
            # a name this module only imports: walk it where it is defined (si#888), through any re-export
            queue.append(module.names[name])
            continue
        for function in module.funcs.get(name, []):
            bodies.append((dotted, function))
            called, models = _calls_out_of(function, module)
            queue.extend(called)
            for model in models:
                bodies.extend(_validators(module, model, seen))
    return bodies


@functools.lru_cache(maxsize=None)
def _raw_fields() -> dict[str, set[tuple[str, str]]]:
    """field -> the (module, class) that carry a value on it unread: a field typed `object` or `Any` (si#1313). Of
    every kernel class, not only those built from a manifest: a value from elsewhere that reaches a refusal goes
    red as unclassified, where a class left out by mistake would be silent."""
    out: dict[str, set[tuple[str, str]]] = {}
    for dotted in _kernel_modules():
        for name, klass in _module(dotted).classes.items():
            for field in klass.body:
                if (isinstance(field, ast.AnnAssign) and isinstance(field.target, ast.Name)
                        and re.search(r"\b(object|Any)\b", ast.unparse(field.annotation))):
                    out.setdefault(field.target.id, set()).add((dotted, name))
    return out


@functools.lru_cache(maxsize=None)
def _carried() -> tuple[set[tuple[str, str]], set[tuple[str, str, str]]]:
    """The functions handed a raw field, `f(env.servers)`, as (module, name) - and the hand-offs whose receiver is
    not placed, as (handing module, field, function): the field's name fits, but the module names no class that
    carries it, so it may be another class's field of the same name."""
    fields = _raw_fields()
    placed: set[tuple[str, str]] = set()
    unplaced: set[tuple[str, str, str]] = set()
    for dotted in _kernel_modules():
        module = _module(dotted)
        named = set(module.names.values()) | {(dotted, name) for name in module.classes}
        for call in ast.walk(module.tree):
            if not isinstance(call, ast.Call):
                continue
            targets, _ = _calls_out_of(ast.Call(func=call.func, args=[], keywords=[]), module)
            for value in [*call.args, *(keyword.value for keyword in call.keywords)] if targets else []:
                if isinstance(value, ast.Attribute) and value.attr in fields:
                    if fields[value.attr] & named:
                        placed.update(targets)
                    else:
                        unplaced.update((dotted, value.attr, name) for _, name in targets)
    return placed, unplaced


@functools.lru_cache(maxsize=None)
def _entries() -> tuple[tuple[str, str], ...]:
    """Everywhere the walk starts: the two seams, the generators, and whoever is handed a raw field."""
    return tuple(sorted({LOADER_ENTRY, *_document_entries(), *GENERATION_ENTRIES, *_carried()[0]}))


def _calls_out_of(scope: ast.AST, module: _Module) -> tuple[list[tuple[str, str]], list[str]]:
    """What `scope` calls: the kernel functions as (module, name), and the Pydantic models it constructs."""
    entries: list[tuple[str, str]] = []
    models: list[str] = []
    for call in ast.walk(scope):
        if not isinstance(call, ast.Call):
            continue
        called = call.func
        if isinstance(called, ast.Name):
            if called.id in module.funcs or called.id in module.names:
                entries.append((module.dotted, called.id))
            if module.is_model(called.id):
                models.append(called.id)
        elif isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
            target = module.imports.get(called.value.id)
            if target:
                entries.append((target, called.attr))
            elif module.is_model(called.value.id):
                models.append(called.value.id)
    return entries, models


def _validators(module: _Module, name: str, seen: set) -> list[tuple[str, ast.AST]]:
    """A Pydantic model's validator methods, and those of every model its own fields name.

    Pydantic calls these; no call expression in the source names them. Without this edge the loader's own
    rules - `_validate_taxonomy` and the rest, which are most of the census - would be invisible to a walk
    that only follows calls, and the population would silently shrink to a third of itself.
    """
    out: list[tuple[str, ast.AST]] = []
    stack = [name]
    while stack:
        current = stack.pop()
        if (module.dotted, "#" + current) in seen or current not in module.classes:
            continue
        seen.add((module.dotted, "#" + current))
        klass = module.classes[current]
        # A validator a subclass INHERITS runs for it too (measured on pydantic 2.13: the base's `"*"` field
        # validator and its `mode="before"` model validator rule on the subclass with `cls` the subclass) -
        # so the base's validators are this model's.
        stack.extend(base.id for base in klass.bases
                      if isinstance(base, ast.Name) and module.is_model(base.id))
        for node in ast.walk(klass):
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and any("validator" in ast.unparse(deco) for deco in node.decorator_list)):
                out.append((module.dotted, node))
            if isinstance(node, ast.AnnAssign) and node.annotation is not None:
                for inner in ast.walk(node.annotation):
                    named = (inner.id if isinstance(inner, ast.Name)
                             else inner.value if isinstance(inner, ast.Constant)
                             and isinstance(inner.value, str) else None)
                    if isinstance(named, str) and module.is_model(named):
                        stack.append(named)
    return out


def _with_nested(function):
    """A function and every function DEFINED inside it. `_validate_taxonomy` holds the cycle check as a
    nested `walk`, and a refusal belongs to the function that writes it rather than to whatever encloses
    that one - otherwise a census key would have to name an outer function it is not in."""
    out = [function]
    for node in ast.walk(function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node is not function:
            out.append(node)
    return out


def _log_call(node: ast.AST, level: str) -> bool:
    """Is this statement `log.<level>(message)` - the kernel's own `simplon.kernel.log`?"""
    call = node.value if isinstance(node, ast.Expr) else node
    return (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name) and call.func.value.id == "log"
            and call.func.attr == level and bool(call.args))


def _refuses_by_return(block: list, at: int) -> bool:
    """Does the `log.error` at `block[at]` end in a return that is not success - the next `return` or
    `raise` of the same block, `return 0` excepted? A `raise` after it is its own site (or no refusal at
    all), so only a return makes the log line the refusal."""
    for statement in block[at + 1:]:
        if isinstance(statement, ast.Raise):
            return False
        if isinstance(statement, ast.Return):
            return not (isinstance(statement.value, ast.Constant) and statement.value.value in (0, False)
                        and statement.value.value is not None)
    return False


@functools.lru_cache(maxsize=None)
def _refusal_types() -> frozenset[str]:
    """`ValueError` and every kernel class that IS one, by name - computed, not listed (si#928).

    `TaskRefused` (si#544) is a ValueError so every caller that catches a body's refusal keeps catching it,
    and a refusal moves to it one raise site at a time. A walk that matched the name `ValueError` alone lost
    each site the day it moved, with no refusal changed: the count shrinking on a refactor, the si#61 shape.
    """
    found = {"ValueError"}
    grew = True
    while grew:
        grew = False
        for dotted in _kernel_modules():
            for name, klass in _module(dotted).classes.items():
                if name not in found and any(getattr(base, "id", getattr(base, "attr", None)) in found
                                             for base in klass.bases):
                    found.add(name)
                    grew = True
    return frozenset(found)


def _own_raises(function):
    """The refusals written in THIS function, not in one nested inside it, as the source of each message.

    Three shapes (si#928): `raise ValueError(message)`; `log.die(message)`, which prints and exits 1; and
    `log.error(message)` followed in its own block by a return that is not `return 0` - the gate shape, rc
    or None. A raise-only walk saw none of the last two, so a reader that refuses the way its module does
    was outside the count whatever the walk reached."""
    nested = {id(node) for outer in _with_nested(function)[1:] for node in ast.walk(outer)}
    for node in ast.walk(function):
        if id(node) in nested:
            continue
        if (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)
                and getattr(node.exc.func, "id", getattr(node.exc.func, "attr", None)) in _refusal_types()
                and node.exc.args):
            yield ast.unparse(node.exc.args[0])
        elif isinstance(node, ast.Call) and _log_call(node, "die"):
            yield ast.unparse(node.args[0])
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if not isinstance(block, list):
                continue
            for at, statement in enumerate(block):
                if _log_call(statement, "error") and _refuses_by_return(block, at):
                    yield ast.unparse(statement.value.args[0])


def _parents(function: ast.AST) -> dict[int, ast.AST]:
    return {id(child): parent for parent in ast.walk(function) for child in ast.iter_child_nodes(parent)}


def _says_again(statement: ast.AST, function: ast.AST, module: _Module) -> bool:
    """Is the refusal `statement` the same failure said a second time (si#1303)?

    It is when it stands in an `except` that catches a refusal (a type of `_refusal_types`, or the
    `ValidationError` pydantic wraps one in) AND the `try` can raise one: a refusal is written in it, or in a
    kernel function or a model validator it reaches, transitively and whatever its type. That refusal has its
    own site (which need not be one this census counts), so the handler is the messenger. An `except` around anything else - `int()`, `re.compile`, a YAML parser - is where the kernel
    refuses for the first time, so the refusal in it is a diagnosis of its own."""
    parents = _parents(function)
    at = parents.get(id(statement))
    while at is not None and not isinstance(at, ast.ExceptHandler):
        at = parents.get(id(at))
    if at is None:
        return False
    caught = {getattr(node, "id", getattr(node, "attr", None)) for node in ast.walk(at.type)} if at.type else None
    if caught is not None and not caught & (_refusal_types() | {"ValidationError", "Exception"}):
        return False
    tried = ast.Module(body=parents[id(at)].body, type_ignores=[])
    if list(_own_raises(tried)):
        return True
    entries, models = _calls_out_of(tried, module)
    bodies = _closure(entries) + [body for model in models for body in _validators(module, model, set())]
    return any(True for _, body in bodies for inner in _with_nested(body) for _ in _own_raises(inner))


def _asks_the_environment(statement: ast.AST, function: ast.AST) -> bool:
    """Does the nearest `if` around the refusal read `os.environ`? Then the manifest did not decide it (si#1313)."""
    parents = _parents(function)
    at = parents.get(id(statement))
    while at is not None and not isinstance(at, ast.If):
        at = parents.get(id(at))
    return at is not None and any(isinstance(node, ast.Attribute) and ast.unparse(node) == "os.environ"
                                  for node in ast.walk(at.test))


def _raise_sites(bodies) -> list[tuple[str, str, str]]:
    """(module file stem, the function that writes the refusal, the source of its message)."""
    found: list[tuple[str, str, str]] = []
    for dotted, function in bodies:
        for inner in _with_nested(function):
            for message in _own_raises(inner):
                found.append((dotted.rsplit(".", 1)[-1], inner.name, message))
    return list(dict.fromkeys(found))


def _said_first(bodies) -> list[tuple[str, str, str]]:
    """`_raise_sites` without the refusals that only say an earlier one again (`_says_again`, si#1303) or ask the
    environment (`_asks_the_environment`, si#1313)."""
    found: list[tuple[str, str, str]] = []
    for dotted, function in bodies:
        for inner in _with_nested(function):
            out = {True: set(), False: set()}
            for statement, message in _refusal_statements(inner):
                out[_says_again(statement, inner, _module(dotted))
                    or _asks_the_environment(statement, inner)].add(message)
            found.extend((dotted.rsplit(".", 1)[-1], inner.name, message) for message in _own_raises(inner)
                         if message not in out[True] - out[False])
    return list(dict.fromkeys(found))


@functools.lru_cache(maxsize=None)
def _all_refusals() -> tuple[tuple[str, str, str], ...]:
    """The whole population, as (module file stem, enclosing function, the source of its message): everything
    reached from the two seams, from where a workflow or a task module is generated (`GENERATION_ENTRIES`,
    si#1010) and from where a raw value carried on a field is read (`_carried`, si#1313)."""
    found = _said_first(_closure(_entries()))
    if not found:
        raise ValueError("the walk found no refusals at all - it is broken, not the kernel")
    return tuple(found)


def _calls_to(function, module: _Module, targets: set[tuple[str, str]]) -> bool:
    """Does `function` call one of `targets` - bare, through a `from ... import`, or as `module.function`?"""
    for call in ast.walk(function):
        if not isinstance(call, ast.Call):
            continue
        called = call.func
        if isinstance(called, ast.Name):
            if (module.dotted, called.id) in targets or module.names.get(called.id) in targets:
                return True
        elif isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
            if (module.imports.get(called.value.id), called.attr) in targets:
                return True
    return False


@functools.lru_cache(maxsize=None)
def _generation_callers() -> tuple[tuple[str, str], ...]:
    """Every kernel function that reaches one of `GENERATION_ENTRIES` through its callers, transitively - the
    other generation entries, computed rather than listed (si#1010)."""
    reached = set(GENERATION_ENTRIES)
    grew = True
    while grew:
        grew = False
        for dotted in _kernel_modules():
            module = _module(dotted)
            for name, bodies in module.funcs.items():
                if (dotted, name) not in reached and any(_calls_to(body, module, reached) for body in bodies):
                    reached.add((dotted, name))
                    grew = True
    callers = tuple(sorted(reached - set(GENERATION_ENTRIES)))
    if not callers:
        raise ValueError(f"nothing calls {GENERATION_ENTRIES} - the derivation is broken, not the kernel")
    return callers


# --- class B: refusals decided on a `with:`/param value, OUTSIDE the population by rule (si#928) -------------
#
# A catalogue task's body takes its `with:` and `params:` values as ARGUMENTS. A refusal decided on one of
# them - `which artifact? pin one with ...`, a `timeout:` of 0, `inside:` not absolute - is decided on the
# command's own declaration, and it refuses the moment the command runs, before a tool. It is NOT in the
# population, by the rule stated in the module docstring, and it is not left uncounted quietly either: the
# set is COMPUTED here and its size printed by `test_refusals_decided_on_a_with_value_are_excluded_by_rule`.
#
# The rule the computation applies, and its reach, said rather than discovered:
#   - the bodies are the ones the catalogue's generated task classes import (`from ... import f as _body`);
#   - a value is HANDED IN when it is one of the body's parameters, or the parameter of a module-local
#     helper the body (or such a helper) passes a handed-in value to BY NAME - followed transitively. A call
#     into ANOTHER module is not followed (`docker`, `toolchain` and the adapters rule on their own arguments
#     for every caller);
#   - a LOCAL is handed in too when every binding of it - an assignment, or a `for`/comprehension over an
#     iterable - reads a handed-in value and passes the same purity test a condition must (`_handed_on`,
#     si#1221): `for entry in exclude:` binds `entry`, and `pieces = [needle] if ... else needle` binds
#     `pieces`. Following locals with no purity test took the set from 49 sites to 229 (si#928), nearly all
#     run-time verdicts on a tool's answer; with it, si#1221 read every site it added as with:-decided.
#     Reopens if a printed site turns out to be a run-time verdict. Anything that changes what a local holds
#     without the walk seeing the value - a store through `items[0] =`, a mutating method, a helper parameter
#     nobody handed in, a `global`, a `match` capture - is a binding it cannot vouch for, so the local stays out.
#     KNOWN LIMIT: a handed-in parameter is tainted wholesale, so an attribute read off it passes; it reopens
#     when a body is handed a parameter that is no `with:` value and a printed site reads through it. Nor is
#     a mutation through an alias, a callee or a loop variable followed (`alias = items; alias.append(...)`);
#     it reopens when a printed site's local is mutated that way;
#   - a refusal (any of `_own_raises`' three shapes) is class B when the test of an `if` around it names a
#     handed-in value, and the walk from the two seams does not reach it. A refusal inside a reader the walk
#     DOES reach is counted, whatever it decides on (`which artifact?` in `tasks.nuget._declared`);
#   - the NEAREST enclosing condition decides, and for a refusal in an `except` that is the `try` it answers
#     (si#1303): decided on handed-in values alone it is class B, unless it says a refusal again (`_says_again`);
#     that test must read NOTHING BUT handed-in values (`_reads_only_handed`): every name in it is a handed-in
#     value, a module-level constant or a builtin; every call a pure builtin, a pure `str`/mapping method, a
#     module-local helper that computes on its arguments alone (`_computes_on_its_arguments`) or one into
#     `_KERNEL_TABLES`; and nothing is taken off a host module (`os`, `shutil`, ...). An `if` comparing a tool's answer WITH a parameter
#     (`result.rc != rc`), asking the environment (`os.environ`, `shutil.which`) or the disk (`path.is_file()`)
#     is a run-time verdict, not a `with:` value's: it is in neither half - it was never in the population,
#     and it is not class B either, so the printed count is the with:-decided set and nothing else.


@functools.lru_cache(maxsize=None)
def _task_bodies() -> tuple[tuple[str, str], ...]:
    """(module, function) of every body a catalogue task class imports as `_body`, read off the generated files."""
    found: set[tuple[str, str]] = set()
    for dotted in _generated_task_classes():
        for node in ast.walk(_module(dotted).tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("simplon."):
                for alias in node.names:
                    if alias.asname == "_body":
                        found.add((node.module[len("simplon."):], alias.name))
    if not found:
        raise ValueError("no generated task class imports a `_body` - the derivation is broken, not the kernel")
    return tuple(sorted(found))


def _names_in(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _refusal_statements(function: ast.AST) -> list[tuple[ast.AST, str]]:
    """(statement, the source of its message) for each refusal written in `function` itself, in the three
    shapes `_own_raises` collects, so the two agree on what a refusal is."""
    nested = {id(node) for outer in _with_nested(function)[1:] for node in ast.walk(outer)}
    messages = list(_own_raises(function))
    out: list[tuple[ast.AST, str]] = []
    for node in ast.walk(function):
        if id(node) in nested or not isinstance(node, (ast.Raise, ast.Expr)):
            continue
        call = node.exc if isinstance(node, ast.Raise) else node.value
        if isinstance(call, ast.Call) and call.args and ast.unparse(call.args[0]) in messages:
            out.append((node, ast.unparse(call.args[0])))
    return out


#: Calls a condition may make and still be decided on its inputs alone: no tool, no environment, no disk.
_PURE_BUILTINS = frozenset({"isinstance", "len", "str", "int", "float", "bool", "type", "sorted", "set", "list",
                            "tuple", "dict", "any", "all", "min", "max", "repr", "frozenset", "enumerate", "zip",
                            "reversed", "range"})
_PURE_METHODS = frozenset({"startswith", "endswith", "strip", "lstrip", "rstrip", "lower", "upper", "split",
                           "partition", "rpartition", "isdigit", "isdecimal", "isalnum", "isidentifier", "get",
                           "keys", "values", "items", "count", "fullmatch", "match", "removeprefix",
                           "removesuffix", "join", "compile"})

#: Kernel modules a with:-decided condition may consult: tables of the kernel's own, no host behind them.
#: Every other simplon module counts as the host (`kernel.secrets` reads the environment, adapters run tools),
#: so a module missing here errs toward NOT listing a site as class B, never toward listing a run-time one.
_KERNEL_TABLES = frozenset({"tasks.profiles"})


def _module_level_names(module: _Module) -> set[str]:
    names = set(module.funcs) | set(module.classes) | set(module.imports)
    for node in module.tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names |= {t.id for t in targets if isinstance(t, ast.Name)}
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {(alias.asname or alias.name).split(".")[0] for alias in node.names}
    return names


def _host_modules(module: _Module) -> set[str]:
    """The names `module` binds to a module that is not simplon's (`os`, `shutil`, `subprocess`, ...), or to a
    name imported from one (`from os import environ`), `re` and friends excepted: asking one of them is asking
    the host."""
    pure = {"re", "string", "posixpath", "typing", "collections", "dataclasses"}
    out: set[str] = set()
    for node in module.tree.body:
        if isinstance(node, ast.Import):
            out |= {(alias.asname or alias.name).split(".")[0] for alias in node.names
                    if not alias.name.startswith("simplon") and alias.name.split(".")[0] not in pure}
        if (isinstance(node, ast.ImportFrom) and node.module and not node.level
                and not node.module.startswith("simplon") and node.module.split(".")[0] not in pure | {"__future__"}):
            out |= {alias.asname or alias.name for alias in node.names}
    return out


def _reads_only_handed(test: ast.AST, tainted: set[str], module: _Module, helpers: bool = True) -> bool:
    """Is `test` decided on handed-in values alone - no local computed at run time, no tool's answer, no
    environment, no disk? The second half of class B (comment above).

    Allowed: a handed-in value, a name a comprehension in the test binds, a module-level name, a builtin; a
    call to a pure builtin, to a pure `str`/mapping method, or into one of `_KERNEL_TABLES`
    (`profiles.known_toolchains()` is the kernel's data; `secrets.read` is the environment), or to a
    module-local helper that computes on its arguments alone. Refused: any other local, any other call (a
    `Path.is_file()`, a helper that asks the host), and anything taken off a host module (`os.environ`)."""
    bound_here = {n.id for n in ast.walk(test) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    allowed = tainted | bound_here | _module_level_names(module) | set(dir(builtins))
    host = _host_modules(module) - tainted

    def kernel_data(node: ast.AST) -> bool:
        return (isinstance(node, ast.Name) and node.id not in tainted
                and module.imports.get(node.id) in _KERNEL_TABLES)

    for node in ast.walk(test):
        if isinstance(node, ast.Name) and (node.id not in allowed or node.id in host):
            return False
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in host:
            return False
        if isinstance(node, ast.Call):
            called = node.func
            if (isinstance(called, ast.Name) and called.id not in _PURE_BUILTINS
                    and not (helpers and _computes_on_its_arguments(called.id, module))):
                return False
            if (isinstance(called, ast.Attribute) and called.attr not in _PURE_METHODS
                    and not kernel_data(called.value)):
                return False
    return True


class _WithoutRaises(ast.NodeTransformer):
    def visit_Raise(self, node: ast.Raise) -> ast.AST:
        return ast.copy_location(ast.Pass(), node)


def _computes_on_its_arguments(name: str, module: _Module) -> bool:
    """Is `name` a module-local helper whose answer is decided on its arguments alone, every statement of it
    passing `_reads_only_handed` (si#1303)? `denylist._joined` is one: it joins the pieces it is handed, so the
    pattern it answers with is still the `with:` value. A `raise` in it decides no answer and is its own site,
    so it is not read. A helper that calls a further helper is not vouched for."""
    bodies = module.funcs.get(name, [])
    return bool(bodies) and all(
        _reads_only_handed(_WithoutRaises().visit(ast.Module(body=copy.deepcopy(function.body), type_ignores=[])),
                           {a.arg for a in ast.walk(function.args) if isinstance(a, ast.arg)}, module, helpers=False)
        for function in bodies)


#: Method calls that change the object they are called on: a local they are called on is rebound to whatever
#: went in, so the call is a binding whose value is not decided here.
_MUTATING_METHODS = frozenset({"append", "extend", "insert", "update", "setdefault", "add"})


def _base_name(node: ast.AST) -> str | None:
    """The name a subscript or attribute chain hangs off (`items` for `items[0].x`), or None."""
    while isinstance(node, (ast.Subscript, ast.Attribute)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _bindings(function: ast.AST) -> dict[str, list[ast.AST | None]]:
    """Every name `function` binds, with the expression each binding takes its value from: an assignment's
    value, a `for`'s or a comprehension's iterable, a `with ... as`'s context. `None` for a binding whose
    value is not an expression here: an incoming parameter, `global`/`nonlocal`, `except ... as`, an import,
    a `match` capture, and anything that changes the object a name holds rather than the name - a store
    through `items[0] =` or `obj.x =`, a `del items[0]`, a mutating method (`items.append(...)`) or any method
    called on the name as a statement. `_handed_on` decides which parameters are handed in."""
    out: dict[str, list[ast.AST | None]] = {}

    def bind(target: ast.AST, source: ast.AST | None) -> None:
        for node in ast.walk(target):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                out.setdefault(node.id, []).append(source)
            elif isinstance(node, (ast.Subscript, ast.Attribute)) and isinstance(node.ctx, (ast.Store, ast.Del)):
                changed(node)

    def changed(node: ast.AST) -> None:
        name = _base_name(node)
        if name is not None:
            out.setdefault(name, []).append(None)

    if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        arguments = function.args
        for argument in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs,
                         *[a for a in (arguments.vararg, arguments.kwarg) if a is not None]):
            out.setdefault(argument.arg, []).append(None)
    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                bind(target, node.value)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value is not None:
            bind(node.target, node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            bind(node.target, node.iter)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            bind(node.optional_vars, node.context_expr)
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                bind(target, None)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                out.setdefault(name, []).append(None)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            out.setdefault(node.name, []).append(None)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            out.setdefault(node.name, []).append(None)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            out.setdefault(node.rest, []).append(None)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                out.setdefault((alias.asname or alias.name).split(".")[0], []).append(None)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) \
                and isinstance(node.value.func, ast.Attribute):
            changed(node.value.func.value)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _MUTATING_METHODS:
            changed(node.func.value)
    return out


def _handed_on(function: ast.AST, handed: set[str], module: _Module) -> set[str]:
    """`handed` grown by every local whose value is decided on handed-in values alone (si#1221).

    `for entry in exclude:` makes `entry` handed in, and so does `pieces = [needle] if ... else needle` after
    it: a refusal on either is decided on the `with:` list. A local qualifies when EVERY binding of it reads a
    handed-in value and passes `_reads_only_handed` - the same test a condition must pass - so a loop over a
    tool's answer (`for line in result.out.split()`), a local computed by a call into a module-local helper
    that does more than compute on its arguments (`_computes_on_its_arguments`, si#1303), or one rebound or mutated anywhere from the host stays out, and so does a helper's parameter nobody
    handed in (its incoming value is a binding `_bindings` cannot see). Followed to a fixed point, so a
    local computed from a loop variable binds too.

    KNOWN LIMIT: the handed-in parameters themselves are tainted WHOLESALE, whatever they are rebound to and
    whatever is read off them, as before si#1221 - so an attribute read off a handed parameter
    (`ctx.obj.manifest.get(...)`) passes as decided on the `with:` value. No task body hands such an object
    today. Reopens when a body or helper is handed a parameter that is not a `with:`/`params:` value (a
    context, a client) and a printed class-B site reads through it. Nor is aliasing followed: a local
    mutated through another name (`alias = items; alias.append(os.environ[...])`), inside a callee
    (`_fill(items)`), or through a loop variable over it (`for row in rows: row.append(...)`) keeps its
    binding. Reopens when a printed class-B site's local is mutated through an alias, a callee or a loop
    variable."""
    bindings = _bindings(function)
    grown = set(handed)
    while True:
        bound = {name for name, sources in bindings.items() if name not in grown and all(
            source is not None and _names_in(source) & grown and _reads_only_handed(source, grown, module)
            for source in sources)}
        if not bound:
            return grown
        grown |= bound


def _decided_on_handed(function: ast.AST, tainted: set[str], module: _Module) -> list[str]:
    """The message of each refusal in `function` whose NEAREST condition is decided on `tainted` alone: an
    `if` on a handed-in value around a check of the disk (`if binary:` ... `if not on_host.is_file():`) is a
    run-time verdict. For a refusal in an `except` the `try` is the condition (si#1303)."""
    parents = _parents(function)
    out: list[str] = []
    for statement, message in _refusal_statements(function):
        at = parents.get(id(statement))
        while at is not None and at is not function:
            if isinstance(at, ast.ExceptHandler):
                tried = ast.Module(body=parents[id(at)].body, type_ignores=[])
                if (not _says_again(statement, function, module) and _names_in(tried) & tainted
                        and _reads_only_handed(tried, tainted, module)):
                    out.append(message)
                break
            if isinstance(at, (ast.If, ast.While)):
                if _names_in(at.test) & tainted and _reads_only_handed(at.test, tainted, module):
                    out.append(message)
                break
            at = parents.get(id(at))
    return out


@functools.lru_cache(maxsize=None)
def _decided_on_a_with_value() -> tuple[tuple[str, str, str], ...]:
    """Class B, computed: the refusals in the task bodies and their module-local helpers that are decided on a
    value handed in as an argument, and that the walk from the two seams does not reach."""
    population = set(_all_refusals())
    queue = [(dotted, name, None) for dotted, name in _task_bodies()]
    seen: set = set()
    found: set[tuple[str, str, str]] = set()
    while queue:
        dotted, name, handed = queue.pop()
        if (dotted, name, handed) in seen:
            continue
        seen.add((dotted, name, handed))
        module = _module(dotted)
        for function in module.funcs.get(name, []):
            params = {a.arg for a in (*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs)}
            tainted = _handed_on(function, set(params if handed is None else handed), module)
            for message in _decided_on_handed(function, tainted, module):
                site = (dotted.rsplit(".", 1)[-1], function.name, message)
                if site not in population:
                    found.add(site)
            for call in ast.walk(function):
                if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                        and call.func.id in module.funcs):
                    continue
                for callee in module.funcs[call.func.id]:
                    positional = _positional(callee)
                    marked = {positional[i] for i, arg in enumerate(call.args)
                              if i < len(positional) and isinstance(arg, ast.Name) and arg.id in tainted}
                    marked |= {kw.arg for kw in call.keywords
                               if kw.arg and isinstance(kw.value, ast.Name) and kw.value.id in tainted}
                    if marked:
                        queue.append((dotted, call.func.id, frozenset(marked)))
    if not found:
        raise ValueError("no task body refuses on a value handed in - the derivation is broken, not the kernel")
    return tuple(sorted(found))


def _per_module() -> dict[str, int]:
    counts: dict[str, int] = {}
    for module, _, _ in _all_refusals():
        counts[module] = counts.get(module, 0) + 1
    return counts


def _matches(key: tuple[str, str, str]) -> list[tuple[str, str, str]]:
    """The refusals one census key names. Exactly one is the contract; the tests below hold it."""
    module, function, fragment = key
    return [site for site in _all_refusals()
            if site[0] == module and site[1] == function and fragment in site[2]]


def _counts() -> dict[str, int]:
    """The census's own numbers, by kind. The single source for what the website prints."""
    out = {DIAGNOSIS: 0, EXPRESSION: 0}
    for kind in CENSUS.values():
        out[kind] += 1
    return out


def _reach_counts() -> dict[str, int]:
    out = {REACH_MERGED: 0, REACH_SEAM: 0, REACH_KERNEL_EXEMPT: 0}
    for reach in REACH.values():
        out[reach] += 1
    return out


# --- the population ------------------------------------------------------------------------------------


def test_the_walk_finds_refusals_at_both_seams():
    """The one that has to fail first. Every count below is computed from this walk, so a walk that found
    nothing - a renamed module, an `ast` change, a refactor to a different raise shape - must be a red
    suite rather than a census of zero things classified perfectly.

    Named per SEAM as well as per module, because a total that looks healthy is exactly how the third
    module went missing in si#61.
    """
    # act
    per_module = _per_module()

    # assert: the loader seam refuses in both its modules
    assert per_module["load"] > 0
    assert per_module["treeform"] > 0

    # assert: and so does the document seam - `testrun` is si#61's module, and it is no longer the only
    # one the walk finds there, which is this change's own finding
    assert per_module["testrun"] > 0
    assert len(_document_entries()) > 1
    assert len(per_module) > 3

    # assert: nothing is counted in no module
    assert sum(per_module.values()) == len(_all_refusals())


def test_a_refusal_reached_through_a_bare_imported_name_is_counted():
    """si#888: the population must not depend on how a call is spelled. si#863 moved `param_value` into
    `simplon.model.work`; called bare after `from simplon.model.work import param_value`, its two
    refusals dropped out of the count, and the fix there respelled the call as a module attribute. The
    loader calls it bare again, so this holds the walk to the bare spelling, not the respelling."""
    # arrange: the loader really spells the call bare, through a `from ... import`
    loader = _module("manifest.load")
    (ci_params,) = loader.funcs["_ci_params"]
    called = [call.func for call in ast.walk(ci_params) if isinstance(call, ast.Call)]
    assert any(isinstance(func, ast.Name) and func.id == "param_value" for func in called)
    assert loader.names["param_value"] == ("model.work", "param_value")

    # act
    sites = _raise_sites(_closure([("manifest.load", "_ci_params")]))

    # assert: both of `param_value`'s refusals are reached from the loader, and so counted
    assert len([site for site in sites if site[:2] == ("work", "param_value")]) == 2
    assert len([site for site in _all_refusals() if site[:2] == ("work", "param_value")]) == 2


def test_the_walk_also_starts_where_a_workflow_or_a_task_module_is_generated():
    """si#1010: `handoff.plan` and `taskgen`'s refusals are decided on the manifest with no tool consulted, and
    neither seam reaches them - the tasks hand each `render` the validated Manifest, not the document. So the
    walk starts at `GENERATION_ENTRIES` too, and their refusals are in the population."""
    # arrange: neither seam alone reaches them, which is why the third starting point exists
    seams = {site[:2] for site in _raise_sites(_closure([LOADER_ENTRY, *_document_entries()]))}
    assert ("handoff", "plan") not in seams
    assert ("taskgen", "receivers") not in seams

    # act
    population = {site[:2] for site in _all_refusals()}

    # assert: the hand-off, the workflow rendering and the task-module rendering are counted - si#1155 took the
    # two refusals `taskgen.render` raised itself away, and what it reaches of `passes:` stands for it here
    assert ("handoff", "plan") in population
    assert ("workflowgen", "render") in population
    assert ("taskgen", "receivers") in population


#: Hand-offs of a field that only shares its NAME with a raw one, by (handing module, field, function), and why.
SAME_NAME_ONLY: dict[tuple[str, str, str], str] = {}


def test_a_raw_value_carried_on_a_field_is_followed_to_its_reader():
    """si#1313: `Environment.servers` is typed `object`, the value as written, and `devservers.parse_servers` rules
    on it. Red when the walk stops following such a field, and red when a hand-off it cannot place would reach
    refusals nobody counts - then import the carrying class where the field is handed on, or name it above."""
    # arrange
    without = {site[:2] for site in _said_first(_closure([LOADER_ENTRY, *_document_entries(), *GENERATION_ENTRIES]))}

    # act
    placed, unplaced = _carried()
    added = {site[:2] for site in _all_refusals()} - without
    uncounted = {hand_off for hand_off in unplaced for target in [hand_off[2]]
                 if set(_said_first(_closure([(hand_off[0], target)]))) - set(_all_refusals())}

    # assert
    assert ("tasks.devservers", "_parsed") in placed
    assert ("devservers", "parse_servers") in added and ("devservers", "_env") in added
    assert uncounted == set(SAME_NAME_ONLY), (
        f"a field named like a raw one is handed to a reader outside the count, or an entry is stale: {uncounted}")


def test_the_callers_of_the_generation_entries_add_only_refusals_decided_on_disk():
    """The other generation entries, said rather than assumed (si#1010). The `render`s are called by `write`,
    `check` and `lost_support`, and those by the task bodies; walked, they reach the refusal to overwrite a file
    the kernel did not generate - decided on disk, NOT COUNTED BY RULING (module docstring) - and nothing else.
    A manifest refusal written in one of them lands here, outside the population, and goes red."""
    # arrange
    callers = _generation_callers()
    print(f"\nthe other generation entries: {', '.join(f'{d}.{n}' for d, n in callers)}")

    # act
    added = {site[:2] for site in _said_first(_closure(callers))} - {site[:2] for site in _all_refusals()}

    # assert
    assert added == {("workflowgen", "_refuse_foreign_files")}, (
        f"a caller of {GENERATION_ENTRIES} refuses outside the population: {sorted(added)}. Decided on the "
        "manifest: move it under a `render` (or make it a generation entry) and classify it. Decided on "
        "disk: add it to this ruling and to the module docstring's NOT COUNTED BY RULING")

    # assert: and the callers of both entries were found, so the line above ruled on something
    for caller in [("tasks.workflowgen", "write"), ("tasks.workflowgen", "check"),
                   ("tasks.taskgen", "write"), ("tasks.taskgen", "check")]:
        assert caller in callers, caller


def test_every_module_that_reads_the_manifest_is_accounted_for():
    """ACCEPTANCE 3 of si#53, and the assurance the whole population change exists for.

    si#61's finding was not that one module was missing. It was that NOTHING WOULD HAVE NOTICED. A
    manifest reader could join the kernel, refuse a product's manifest, and the census would keep
    publishing a total that did not include it - a mechanism whose only job is that the sum cannot grow
    quietly, growing quietly.

    So: every module that touches the manifest document is either walked (its refusals are in the
    population, and `test_every_load_time_refusal_is_classified` then demands a kind for each) or named in
    `READS_INLINE` with the reason the walk cannot follow it. A new one is neither, and this goes red.
    """
    # arrange: every module that touches the document at all, computed
    touching = {dotted for dotted in _kernel_modules()
                if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                       and node.func.attr == DOCUMENT_ACCESSOR
                       for node in ast.walk(_module(dotted).tree))}

    # act: the modules whose refusals the walk actually collects, and the ones left over
    walked = {dotted for dotted, _ in _document_entries()}
    unaccounted = sorted(module for module in _inline_readers() if module not in READS_INLINE)

    # assert
    assert unaccounted == [], (
        "a module reads the manifest document and is in neither half of the census. Either hand the "
        "document to a function of its own - then the walk finds its refusals and they need a kind - or "
        "say in READS_INLINE why it cannot be walked. This is the check si#61 asked for: a manifest "
        f"reader must not be able to join quietly. {unaccounted}")

    # assert: and READS_INLINE names no module that no longer reads inline - an excuse that outlived its
    # reading is how `manifest.environments` stayed listed after it was walked (si#928)
    stale = sorted(module for module in READS_INLINE if module not in _inline_readers())
    assert stale == [], f"READS_INLINE excuses modules that no longer read the document inline: {stale}"

    # assert: and it ruled on something rather than on an empty set - a walk that found no reader at all
    # would satisfy the line above perfectly
    assert len(walked) > 1
    assert len(touching) > len(READS_INLINE)

    # assert: the declared half stays true too. A module that stops reading the manifest and keeps its
    # entry here would leave READS_INLINE describing something that no longer exists - the second-source
    # drift this repository pins everywhere else.
    assert set(READS_INLINE) <= touching, (
        f"READS_INLINE names a module that no longer reads the manifest: "
        f"{sorted(set(READS_INLINE) - touching)}")



def _helpers_returning_the_document() -> set[tuple[str, str]]:
    """Every kernel function whose `return` IS the document (alone or in a tuple): `manifest_data()`'s result
    itself, or the parameter a call site hands `manifest_data()` to. A value computed from it is not counted:
    that is what a reader returns. A document first bound to a local name is not seen (said, not found)."""
    found: set[tuple[str, str]] = set()

    def is_document(value, names) -> bool:
        """The returned value IS the document (or a tuple carrying it), not something computed from it."""
        if isinstance(value, ast.Tuple):
            return any(is_document(element, names) for element in value.elts)
        if isinstance(value, ast.Name):
            return value.id in names
        return (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                and value.func.attr == DOCUMENT_ACCESSOR)

    def returns(function, names) -> bool:
        return any(isinstance(node, ast.Return) and node.value is not None and is_document(node.value, names)
                   for node in ast.walk(function))

    for dotted in _kernel_modules():
        module = _module(dotted)
        for name, bodies in module.funcs.items():
            if any(returns(body, set()) for body in bodies):
                found.add((dotted, name))
        for call in ast.walk(module.tree):
            if not isinstance(call, ast.Call):
                continue
            handed = [(i, None) for i, arg in enumerate(call.args)
                      if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute)
                      and arg.func.attr == DOCUMENT_ACCESSOR]
            handed += [(None, kw.arg) for kw in call.keywords
                       if isinstance(kw.value, ast.Call) and isinstance(kw.value.func, ast.Attribute)
                       and kw.value.func.attr == DOCUMENT_ACCESSOR]
            if not handed:
                continue
            if isinstance(call.func, ast.Name):
                target = (dotted, call.func.id)
            elif isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) \
                    and module.imports.get(call.func.value.id):
                target = (module.imports[call.func.value.id], call.func.attr)
            else:
                continue
            for body in _module(target[0]).funcs.get(target[1], []):
                params = _positional(body)
                names = {params[i] if i is not None and i < len(params) else keyword for i, keyword in handed}
                if returns(body, names):
                    found.add(target)
    return found


def test_every_helper_that_returns_the_document_is_named():
    """si#900 review: the walk never follows the document back out through a return value, so a helper that
    returns it opens reads the census cannot see. Each one is named with its reason, and the set is held
    EXACTLY: a new one goes red, and so does an entry outliving its helper."""
    # act
    found = _helpers_returning_the_document()

    # assert
    assert found == set(RETURNS_THE_DOCUMENT), (
        "a function hands the manifest document out through its return value (or a named one no longer "
        "does): name it in RETURNS_THE_DOCUMENT with why what its caller does with the document may stay "
        f"unwalked, or hand the document on instead. unnamed: {sorted(found - set(RETURNS_THE_DOCUMENT))}, "
        f"stale: {sorted(set(RETURNS_THE_DOCUMENT) - found)}")


def test_a_module_that_borrows_another_modules_reader_is_accounted_for():
    """si#331: the test above asks who CALLS the accessor, and a module that borrows a reader calls it nowhere.

    That is how `tasks/maven.py` joined with three manifest refusals and nothing red. A module that uses
    another module's reader function is accounted for in BORROWS_A_READER, with the reason it decides
    nothing on what it borrows - or it reads the section itself and the test above takes it.
    """
    # arrange: the readers exist at all, so an empty answer below would mean something
    assert any(_reader_functions(dotted) for dotted in _kernel_modules()), (
        "no kernel function reaches the accessor - the walk is broken, and the comparison below would "
        "mean nothing")

    # act: a generated task class borrows the body it wraps and refuses nothing (the test below)
    generated = _generated_task_classes()
    borrowers = {m: used for m, used in _borrowers().items() if m not in generated}

    # assert
    assert set(borrowers) == set(BORROWS_A_READER), (
        "a module uses another module's manifest reader without reading the manifest itself, so its "
        "refusals on what it borrows are in neither half of the census. Read the section in the module "
        "(then the test above accounts for it), or say in BORROWS_A_READER why it decides nothing on it - "
        f"new: { {m: borrowers[m] for m in sorted(set(borrowers) - set(BORROWS_A_READER))} }, "
        f"gone: {sorted(set(BORROWS_A_READER) - set(borrowers))}")


def test_a_generated_task_class_refuses_nothing():
    """si#400 4b: what lets `_generated_task_classes` stand outside BORROWS_A_READER. A body moved into a
    class's protected region that raises is no longer a wrapper, and this goes red until it is accounted for."""
    # arrange
    generated = _generated_task_classes()

    # act
    raising = sorted(m for m in generated if any(isinstance(n, ast.Raise) for n in ast.walk(_module(m).tree)))

    # assert
    assert generated, "no generated task class found - the derivation is looking in the wrong place"
    assert raising == []


def test_the_section_walk_is_an_accessor_and_not_a_reader():
    """si#175, and it is si#61's property held over a second spelling of the seam.

    `context.section(ctx.manifest_data(), "build", "targets")` walks a document to a data section and
    REFUSES NOTHING - every sentence stays at the reader that wanted the section, in its own words. That
    makes it the one call the walk must read as neither half of the census: not an entry point (it holds
    no refusal to collect, and taking it for one would make the closure from it the whole answer), and
    not a hand-off (the nine readers that use it still raise their own refusals inline and must stay
    named in READS_INLINE rather than counted as covered by a callee).

    Nine modules read a section through it today, so if this ever stops being true the loss is not
    hypothetical.
    """
    # arrange: every module that calls the accessor at all, computed the way the walk computes
    callers = sorted(dotted for dotted in _kernel_modules()
                     if any(isinstance(node, ast.Call)
                            and _is_the_section_walk(node.func, _module(dotted))
                            for node in ast.walk(_module(dotted).tree)))

    # act
    entries = _document_entries()
    inline = set(_inline_readers())
    walked = {dotted for dotted, _ in entries}

    # assert: it ruled on a real population rather than on none
    assert len(callers) > 1, "nothing calls the section accessor - this test is measuring nothing"

    # assert: the accessor is not an entry point, so the walk keeps collecting the CALLERS' refusals
    assert SECTION_ACCESSOR not in entries, (
        "`context.section` was taken for a manifest reader. It raises nothing, so the closure from it "
        "would classify an empty set while the sentences its callers raise went uncounted")

    # assert: and every caller is still accounted for - walked through a function of its own, or named
    # in READS_INLINE. Reading a section through the accessor is not a hand-off.
    unaccounted = [dotted for dotted in callers
                   if dotted not in walked and dotted not in inline and dotted not in READS_INLINE]
    assert unaccounted == [], (
        "a module reads a section through `context.section` and fell out of both halves of the census. "
        f"The accessor covers nothing for its caller - the refusal is still the caller's: {unaccounted}")


# --- which top-level SECTIONS the kernel reads, derived like the population is (si#346) -------------------


def test_the_sections_the_kernel_reads_include_every_declared_section_constant():
    """A module that names its section in a `SECTION` constant reads it, so the derivation must find it.

    This cross-check keeps `sections_read()` honest. It is a second route to the same answer, and the
    two routes have to agree.
    """
    constants: set[str] = set()
    for dotted in _kernel_modules():
        for node in _module(dotted).tree.body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name) and "SECTION" in node.targets[0].id):
                value = node.value
                items = value.elts if isinstance(value, ast.Tuple) else [value]
                constants |= {item.value for item in items
                              if isinstance(item, ast.Constant) and isinstance(item.value, str)}

    assert constants and constants <= sections_read(), sorted(constants - sections_read())


def test_the_kernel_reads_its_command_tree_sections():
    """The loader's own keys, read in `manifest.load` and `treeform` rather than through a SECTION constant.

    `product:` IS NOT AMONG THEM, and that was measured, not forgotten: every reachable manifest writes it
    and nothing in the kernel reads it. The product's name comes from the launcher (`context.bootstrap
    (product, ...)`) and the manifest's own file name, so `product:` is a key the kernel ignores - which
    the brief this was written from assumed the other way round.
    """
    assert {"commands", "ci", "cd", "support", "generate"} <= sections_read()


def test_a_key_the_kernel_reads_only_to_refuse_is_not_a_section():
    """si#344 refuses the old form BY NAME, so the kernel reads those keys - and models none of them.

    The rule that drops them is a shape (a check returns no value), not a list of these keys; this is the
    list, held from the other side (and since si#344 B2 `images:`). Each one is a refusal in
    `treeform.check_no_pre_si344_form`
    or `check_no_old_form`, and the derivation must still SEE them read - otherwise the rule is dropping
    nothing and the emptiness below proves nothing.
    """
    # and `words` and `tasks` (si#1422): which words a manifest is in is asked of it and used for nothing else, and
    # `tasks` at the top level is the old name of `commands`
    # and `doctoolchain_version` (si#1499), which `documents.check_retired` refuses
    cut = {"groups", "env_groups", "default", "environments", "site", "import", "images", "launcher", "words", "tasks",
           "doctoolchain_version"}
    dropped = {read.key for read in _document_reads()} - sections_read()

    # EXACTLY, not "at least": a rule that also dropped a real section would pass a subset check
    assert dropped == cut, (sorted(dropped - cut), sorted(cut - dropped))


def test_every_hand_off_of_the_document_is_followed():
    """A call handed the document that resolves to no kernel function is a section nobody counted.

    Builtins (`isinstance`, `type`) are not hand-offs; everything else - a method, a constructor, a
    function from outside the kernel - is, and the walk cannot follow it. Empty on the day this was
    written, so the first one is news.
    """
    reads, unresolved, _ = _document_flow()

    assert reads, "the walk found no read at all - it is broken, and an empty list below would mean nothing"
    assert unresolved == (), (
        "the manifest document is handed to a call the section walk cannot follow, so whatever that call "
        f"reads is missing from sections_read(): {list(unresolved)}")


#: Empty since si#344 B2: `deployment._entry` reads `document.get(SOURCE_SECTION)`, a constant the walk
#: resolves, where it read `document.get(kind)` with `kind` a parameter.
KEY_READS_COVERED: dict[str, str] = {}


def test_every_unresolved_key_read_is_named():
    """A read of the document by a key the walk cannot resolve is a section it may not have counted.

    Each one is named in KEY_READS_COVERED with the route by which its section is counted anyway; a new
    one is neither, and this goes red. EXACTLY, so an entry outliving its read goes red too.
    """
    reads, _, blind = _document_flow()

    assert reads, "the walk found no read at all - it is broken, and the comparison below would mean nothing"
    assert set(blind) == set(KEY_READS_COVERED), (
        "the manifest document is read by a key the section walk cannot resolve, so that section may be "
        f"missing from sections_read() - new: {sorted(set(blind) - set(KEY_READS_COVERED))}, "
        f"gone: {sorted(set(KEY_READS_COVERED) - set(blind))}")


def test_a_refusal_that_only_says_an_earlier_one_again_is_not_counted():
    """The population's edge, seen rather than asserted.

    What the walk reaches and drops is what `_says_again` names: `load`'s funnel, which re-raises what
    `_ManifestModel` already raised, `artifactsection._validated`, which re-raises what a generated artifact
    model raised (si#344 B2), and since si#1303 `cipipeline._reports`, which repeats `testrun.declared`'s
    refusal with who asked in front. Each is counted at its own site, so counting the messenger would double it.
    A refusal of its own in an `except` stays: red when the rule comes to drop one.

    The `NOT_LOAD_TIME` class list that used to sit beside it is GONE and that is the point of the new
    walk: `Manifest`, `PlanNode` and `Suites` have methods that raise, and they are simply not reachable
    from either seam, so nothing has to remember to exclude them.
    """
    # arrange: the walk with nothing dropped
    everything = _raise_sites(_closure(_entries()))

    # act
    dropped = sorted(site for site in everything if site not in _all_refusals())

    # assert: site by site and not function by function - a second refusal dropped in one of these three
    # functions is a new one. This is the only thing that watches `_says_again`'s known limit
    expected = [("artifactsection", "_validated", "{_validation_message(error)}"),
                ("cipipeline", "_reports", "archives `suites: reports:`, and it cannot be read: {missing}"),
                # si#1313: the container route is the run's (`os.environ`), and `str(exc)` is `parse_servers` again
                ("devservers", "_parsed", "this run is in the kernel's container"),
                ("devservers", "_parsed", "str(exc)"),
                # si#1499: `build:documents` says what `documents.declared` refused
                ("docs", "_wanted", "str(refused)"),
                ("load", "load", "_validation_message(exc)")]
    assert len(dropped) == len(expected) and all(
        site[:2] == (module, function) and fragment in site[2]
        for site, (module, function, fragment) in zip(dropped, expected)), (
        "the refusals the census leaves out, as said again or as the environment's, are not the ones named here. "
        "Either the new one repeats a refusal that is counted at its own site: name it here. Or it is a new diagnosis: split its "
        "`try`, so that no kernel refusal can be raised in the part it answers for, and classify it in CENSUS. "
        f"Dropped: {dropped}")

    # assert: what `_reports` repeats is counted where it is first said
    assert ("testrun", "declared") in {site[:2] for site in _all_refusals()}

    # assert: and a refusal that starts from a foreign exception is counted (an `int()`, an import, a YAML parser)
    for site in (("carrierspec", "_positive"), ("work", "resolve_ref"), ("workflowgen", "validate")):
        assert site in {counted[:2] for counted in _all_refusals()}, site

    # assert: and the classes that used to need a list really are out of reach on their own
    reachable = {(module, function) for module, function, _ in _all_refusals()}
    for method in ("gate", "plan_for", "spec_for"):
        assert not [pair for pair in reachable if pair[1] == method], (
            f"'{method}' is a method on an already-loaded manifest and the walk reached it")



# --- the classification is complete, and every key still names something ---------------------------------


def test_every_load_time_refusal_is_classified():
    """Acceptance 2, and the mechanism the whole ticket is for.

    A refusal added tomorrow lands in the population automatically and has no census entry, so this goes
    red and names it. That is what "the sum was never weighed" is fixed by: it can no longer grow
    without somebody saying which kind it is.
    """
    # arrange
    classified = {site for key in CENSUS for site in _matches(key)}

    # act
    unclassified = sorted(set(_all_refusals()) - classified)

    # assert
    assert unclassified == [], (
        "a load-time refusal has no entry in CENSUS. Say which kind it is - diagnosis if the refused "
        "manifest could not have produced a working product, expression rule if it could - and if it is "
        "an expression rule, give it a REACH entry and justify it against the three questions in "
        f"CLAUDE.md: {unclassified}")

    # assert: and it ruled on the whole population rather than on an empty set
    assert len(classified) == len(_all_refusals())
    assert len(classified) > 0


@pytest.mark.parametrize("key", sorted(CENSUS))
def test_every_census_key_names_exactly_one_refusal(key):
    """The other direction: no stale entry, no fragment that has come to match two.

    The fragment is a second source for a message, and this repository pins a quoted error text against
    the real one rather than trusting it. A message reworded past its key would otherwise leave the key
    classifying nothing while the refusal it meant went uncounted.
    """
    # act
    matches = _matches(key)

    # assert
    assert len(matches) == 1, (
        f"census key {key} matches {len(matches)} refusals - a reworded message, a deleted refusal, or a "
        f"fragment that is no longer distinctive: {[m[0] for m in matches]}")


def test_only_expression_rules_carry_a_reach_and_all_of_them_do():
    """The third kind is a property of an expression rule, not a third bucket of sites.

    `CLAUDE.md`'s own examples force this reading: si#34 is listed under self-binding AND under
    expression rule, and si#47 - the other self-binding example - is an image pin in a task body, not a
    load-time refusal at all. So REACH covers the expression rules and nothing else.
    """
    # arrange
    expression = {key for key, kind in CENSUS.items() if kind == EXPRESSION}

    # assert
    assert set(REACH) == expression, (
        f"REACH and the expression rules disagree; missing a reach: {sorted(expression - set(REACH))}; "
        f"a reach on something that is not an expression rule: {sorted(set(REACH) - expression)}")

    # assert: and every reach is one of the three, so a typo cannot invent a fourth
    assert set(REACH.values()) <= {REACH_MERGED, REACH_SEAM, REACH_KERNEL_EXEMPT}
    assert len(expression) > 0


# --- no expression rule exempts the kernel any more (si#53) ----------------------------------------------


def test_no_expression_rule_exempts_the_kernel_from_itself():
    """What is left of acceptance 3's finding after the owner acted on it.

    There was exactly one self-exemption, `check_every_task_is_used`, and si#53 struck it: it was the only
    expression rule with no measured cause in ticket, commit or docstring, and over every reachable
    manifest - this kernel's own and the five then in `surface.CONSUMERS` - it had never refused anything.

    This suite used to measure its SIZE as well, "14 of the kernel's own 22 catalogue tasks", and si#83
    took that half of the argument away: the rule read `product_tasks` and was never handed a catalogue
    coordinate, so the 14 was counted over a set the rule did not look at. The two reasons above stand
    without it; the number does not, and it is gone rather than corrected.

    So the measurement becomes an assurance instead. Zero is not a vacuous number here: it is computed
    from REACH, which `test_only_expression_rules_carry_a_reach_and_all_of_them_do` holds against the
    census, which is computed from the source - and REACH itself is held against a run of the loader by
    `test_every_merged_reach_expression_rule_ruled_on_the_kernels_own_declarations`, which is the check
    that would have caught the struck rule reading only the product's half. A new self-exemption goes red
    here and has to bring the argument the struck one never had.
    """
    # arrange
    exempt = sorted(key for key, reach in REACH.items() if reach == REACH_KERNEL_EXEMPT)

    # act / assert
    assert exempt == [], (
        "an expression rule exempts the kernel from itself. si#53 struck the only one there was, for the "
        "reason its docstring could not answer: it forbade a product exactly what the kernel's own "
        "catalogue does - carrying a task as an OFFER - and it had never refused anything in any "
        f"reachable manifest. Say why this one is different, in the ticket: {exempt}")

    # assert: and there really were expression rules to rule on, so the emptiness above is a finding
    assert len(REACH) > 0
    assert set(REACH.values()) == {REACH_MERGED, REACH_SEAM}


# --- and "the kernel too" is now MEASURED rather than labelled (si#83) ------------------------------------
#
# si#83 is the fourth wrongly chosen set in this repository, and it is the one that had been LOAD-BEARING.
# The struck rule's signature was `check_every_task_is_used(flat, product_tasks)`, and the loader called it
# with exactly that: the merged tree, and the PRODUCT's `commands:` block. The catalogue's own coordinates were
# never handed to it. So si#48's "14 of the kernel's own 22 catalogue tasks" was measured over a set the
# rule had never looked at - the number was computed correctly and the population was the wrong one, for the
# fourth time after si#48 (grep count against the load path), si#61 (sixteen refusals outside the census)
# and si#53 (six manifests, not seven).
#
# The number is gone from the argument, and the sentence it was evidence for - "no expression rule exempts
# the kernel" - is re-measured here rather than re-typed. REACH above is a hand-written label, and a label
# is the exact shape of thing si#83 is about. What follows is the measurement behind it:
#
#     LOAD THE KERNEL'S OWN MANIFEST AGAINST THE REAL CATALOGUE, RECORD WHAT EACH RULE-BEARING FUNCTION
#     WAS HANDED, AND ASK WHETHER THE KERNEL'S OWN DECLARATIONS WERE IN IT.
#
# The kernel's own declarations are the coordinates the CATALOGUE's tree places and the kernel's manifest
# never names - what is in the merged tree because the platform put it there, not because this product asked
# for it. That is precisely the material `check_every_task_is_used` was denied, so a rule denied it today is
# an exemption of the same shape, whatever its label says.
#
# WHAT IT FOUND, on this tree: the catalogue holds 25 coordinates and places 9 of them; all 9 are the
# kernel's own half, and all 9 reach every merged-reach rule on the tree path. Exactly two rule-bearing
# functions were not handed them - `treeform.check_no_old_form` and
# `manifest._enforce_the_catalogue_owns_the_groups` - and every expression rule in both is already labelled
# REACH_SEAM. The hand-written labels and the measurement agree, which is what makes the zero above a
# finding rather than a claim.
#
# WHAT IT CANNOT SAY, recorded rather than left to be discovered: this measures the TREE path only, because
# that is the only place a platform half exists at all. The section readers take a manifest document and no
# catalogue - `test_a_section_rule_has_no_kernel_half_to_withhold` derives that from their signatures - so
# there is nothing there for a rule to be denied.

#: The modules on the merge path, where a manifest has a platform half and a product half (ports since
#: si#344 C.3: its rules run on the loaded, merged Manifest; clitaxonomy since si#888: `load` hands
#: `merge_trees` the catalogue's taxonomy and the product's, and the walk now follows that bare imported call).
TREE_MODULES = ("load", "treeform", "ports", "clitaxonomy")

#: The two expression rules pydantic runs, and why they need naming instead of wrapping. Both are
#: validators on `_ManifestModel` - a field validator and a model validator - so no expression in the
#: loader calls either, and the population they rule on is whatever `model_validate` was handed.
#: `test_the_rules_pydantic_runs_are_reached_through_the_model` holds that: a call site appearing for
#: either name turns this entry from a description into a stale one.
THROUGH_THE_MODEL = ("_single_dashed_letter", "_validate_taxonomy")

#: The entry point those two are reached through.
MODEL_ENTRY = "model_validate"


def _catalogue_placements(node: dict) -> set[str]:
    """Every coordinate a catalogue tree node and its descendants place, as `<namespace>:<name>`."""
    found = {str(spec["command"]) for spec in (node.get("tasks") or {}).values()
             if isinstance(spec, dict) and spec.get("command")}
    for child in (node.get("groups") or {}).values():
        found |= _catalogue_placements(child)
    return found


@functools.lru_cache(maxsize=None)
def _the_kernels_own_coordinates() -> tuple[str, ...]:
    """The coordinates that are in the merged tree because the CATALOGUE placed them.

    Derived from both files rather than typed, and the subtraction is the whole point: a coordinate the
    kernel's own manifest also names would be in the tree either way, so finding one proves nothing about
    whether a rule was handed the platform's half. Raises rather than returning an empty tuple - a catalogue
    that placed nothing would make every assertion below hold over no evidence at all.
    """
    cat = catalogue_mod.load()
    placed: set[str] = set()
    for node in (getattr(cat, "groups", {}) or {}).values():
        placed |= _catalogue_placements(node)
    document = ownmanifest.document()
    own: set[str] = set()
    # The product's tree in the ci / cd / support form (si#344): the phase groups stand under the two
    # areas, `support` on its own, and `cd:`'s data keys (`default`, `environments`) place nothing.
    nodes = [*(document.get("ci") or {}).values(), *(document.get("cd") or {}).values(),
             document.get("support") or {}]
    for node in nodes:
        if isinstance(node, dict):
            own |= _catalogue_placements(node)
    # An empty `own` subtracts nothing and every assertion below still holds - which is exactly what
    # happened when simplon.yaml left `groups:` and this read stayed on it. Refused rather than trusted.
    if not own:
        raise ValueError(
            "simplon.firn places no coordinate under ci / cd / support as read here, so the subtraction "
            "below would remove nothing - the read is broken, not the manifest")
    coordinates = placed - own
    if not coordinates:
        raise ValueError(
            "the catalogue places no coordinate the kernel's own manifest does not also name, so there is "
            "no platform half to measure a rule's reach against - the derivation is broken, not the kernel")
    return tuple(sorted(coordinates))


@functools.lru_cache(maxsize=None)
def _the_kernels_own_half() -> tuple[str, ...]:
    """Those coordinates AND the impls they resolve to, because the tree carries one before `resolve` and
    the other after it, and a rule sits on each side."""
    tasks = getattr(catalogue_mod.load(), "commands", {}) or {}
    marks = set(_the_kernels_own_coordinates())
    for coordinate in _the_kernels_own_coordinates():
        impl = str((tasks.get(coordinate) or {}).get("impl", ""))
        if impl:
            marks.add(impl)
    return tuple(sorted(marks))


def _rule_bearing_functions() -> set[str]:
    """The tree-path functions that carry an expression rule, read off CENSUS rather than listed."""
    return {function for (module, function, _), kind in CENSUS.items()
            if kind == EXPRESSION and module in TREE_MODULES}


def _populations(monkeypatch) -> dict[str, list[str]]:
    """What every rule-bearing function on the tree path was handed, loading the kernel's own manifest.

    Records the FIRST positional argument, which is the population each of these functions rules on -
    `flat`, `merged`, the command spec, the document. It is the first rather than all of them because a
    rule may be HANDED the catalogue as reference data while ruling on the product's document, and
    recording every argument would report a reach it does not have.

    Recorded as `repr` AT CALL TIME, not as the object: `_resolve_one` pops the `command:` key out of the spec
    it is given, so a reference kept and read afterwards shows an empty-handed rule that was in fact handed
    the coordinate. That was measured here, and reading it late is what turned it into a false exemption.
    """
    from simplon.manifest import load as manifest_mod
    from simplon.manifest import ports as ports_mod
    from simplon.manifest import treeform

    seen: dict[str, list[str]] = {}

    def record(module, name: str) -> None:
        original = getattr(module, name)

        def wrapper(*args, **kwargs):
            seen.setdefault(name, []).append(repr(args[0]) if args else "")
            return original(*args, **kwargs)

        monkeypatch.setattr(module, name, wrapper)

    for name in sorted(_rule_bearing_functions()):
        for module in (treeform, manifest_mod, ports_mod):
            if hasattr(module, name):
                record(module, name)
                break

    original_validate = manifest_mod._ManifestModel.model_validate

    def validate(data, *args, **kwargs):
        seen.setdefault(MODEL_ENTRY, []).append(repr(data))
        return original_validate(data, *args, **kwargs)

    monkeypatch.setattr(manifest_mod._ManifestModel, MODEL_ENTRY, validate)
    ownmanifest.loaded()
    return seen


def _entry_for(function: str) -> str:
    """Where a rule's population is observed: the function itself, or the model pydantic runs it from."""
    return MODEL_ENTRY if function in THROUGH_THE_MODEL else function


def _was_handed_the_kernels_half(seen: dict[str, list[str]], function: str) -> bool:
    """True iff any call of this rule's entry point carried a coordinate only the catalogue placed."""
    calls = seen.get(_entry_for(function))
    if calls is None:
        raise ValueError(
            f"'{function}' carries an expression rule and was never called while the kernel loaded its own "
            f"manifest - the recorder is broken, or the rule is no longer on the load path")
    return any(mark in call for call in calls for mark in _the_kernels_own_half())


def test_the_rules_pydantic_runs_are_reached_through_the_model():
    """THROUGH_THE_MODEL is a description of the source, so it is held against the source.

    Both names are validators nothing calls by name; if one grew a call site, its population would be that
    call's argument and not the model's, and every reach measured for it below would be measuring the wrong
    value while staying green.
    """
    # arrange
    source = (SRC / "manifest" / "load.py").read_text(encoding="utf-8")

    # act / assert
    for name in THROUGH_THE_MODEL:
        called = [node for node in ast.walk(ast.parse(source))
                  if isinstance(node, ast.Call)
                  and (getattr(node.func, "id", "") == name or getattr(node.func, "attr", "") == name)]
        assert called == [], (
            f"'{name}' now has a call site in the loader, so pydantic is no longer the only thing that "
            f"runs it - record where its population comes from instead of reading it off the model")
        assert f"def {name}(" in source, f"'{name}' is not defined in manifest.py any more"


def test_every_merged_reach_expression_rule_ruled_on_the_kernels_own_declarations(monkeypatch):
    """si#83, and the assertion that replaces a number nobody could have measured.

    REACH_MERGED says "the kernel is held to it too". Until now that was a hand-written word beside each
    rule, and the one rule that did NOT hold it was found out by reading its signature rather than by any
    check - after its exemption had been measured, published and quoted, over a set it never received.

    This runs the kernel's own manifest through the real catalogue and asks each rule what it was actually
    handed. A rule labelled REACH_MERGED whose population carries none of the catalogue's own placements is
    an exemption with a merged label on it, which is the exact defect si#83 reports one level up.
    """
    # arrange
    seen = _populations(monkeypatch)
    merged = sorted({function for (module, function, _), reach in REACH.items()
                     if reach == REACH_MERGED and module in TREE_MODULES})

    # act
    denied = [function for function in merged if not _was_handed_the_kernels_half(seen, function)]

    # assert
    assert denied == [], (
        "an expression rule is labelled REACH_MERGED and was never handed the kernel's own declarations. "
        "That is the shape of `check_every_task_is_used`, which read only `product_tasks` and was still "
        f"believed to hold the kernel: {denied}. Hand it the merged tree, or say REACH_SEAM and why")

    # assert: and there was a kernel half to be handed, and rules to hand it to - a catalogue that placed
    # nothing, or a census with no merged-reach tree rule, would satisfy the line above over nothing
    assert len(merged) > 0
    assert len(_the_kernels_own_half()) > 0


def test_the_only_tree_rules_not_handed_the_kernels_half_are_the_seam_statements(monkeypatch):
    """The other direction, and the one that keeps the paragraph on `building/rules.md` honest.

    Two rule-bearing functions on the tree path never see the catalogue's own placements:
    `treeform.check_no_old_form`, which rules on the product's document alone (it was shown the catalogue
    until si#85, for the rewrite it no longer prints), and `manifest._enforce_the_catalogue_owns_the_groups`,
    which is handed the group NAMES and not the placements under them. Every expression rule in both is a
    statement about the platform/product seam, and the census already says so.

    Without this, relabelling a seam rule REACH_MERGED would be free - and REACH is exactly the kind of
    hand-written word si#83 is about.
    """
    # arrange
    seen = _populations(monkeypatch)

    # act
    without = sorted(function for function in _rule_bearing_functions()
                     if not _was_handed_the_kernels_half(seen, function))

    # assert: every expression rule they carry is a seam statement
    for function in without:
        reaches = {reach for (module, name, _), reach in REACH.items() if name == function}
        assert reaches == {REACH_SEAM}, (
            f"'{function}' was never handed the kernel's own declarations, and it carries a rule that "
            f"claims to hold the kernel anyway: {sorted(reaches)}")

    # assert: and some rule WAS denied it, so the loop above ruled on something. A run in which every
    # function saw the kernel's half would pass it without executing once - which is how a check like this
    # comes to protect nothing.
    assert without, (
        "no rule-bearing function was denied the kernel's own declarations. Either the merge changed or "
        "the recorder is - the seam rules cannot see the catalogue's placements and this used to name two")
    assert len(without) < len(_rule_bearing_functions())


def test_a_section_rule_has_no_kernel_half_to_withhold():
    """Why the measurement above is the whole answer even though it walks the tree path only.

    The other expression rules live in section readers - `site:`, `workflows:`, `nexus:`, `suites:`, the
    image pin. Those take a manifest document and nothing else: there is no catalogue argument, so there is
    no platform half a rule could be handed or denied. That is derived from their signatures rather than
    asserted, so a section reader that grows one turns this red and its reach has to be measured like the
    tree's.
    """
    # arrange: the functions carrying an expression rule OUTSIDE the merge path
    functions = {(module, function) for (module, function, _), kind in CENSUS.items()
                 if kind == EXPRESSION and module not in TREE_MODULES}
    platform_words = ("catalogue", "platform", "kernel")

    # act
    carrying: list[str] = []
    ruled = 0
    for dotted in _kernel_modules():
        module = _module(dotted)
        for stem, function in functions:
            if dotted.rsplit(".", 1)[-1] != stem:
                continue
            for node in module.funcs.get(function, ()):
                ruled += 1
                names = [arg.arg for arg in node.args.args + node.args.kwonlyargs]
                if any(word in name for name in names for word in platform_words):
                    carrying.append(f"{dotted}.{function}({', '.join(names)})")

    # assert
    assert carrying == [], (
        "a section rule now takes the platform's half as well as the product's, so 'the kernel is held to "
        f"it too' is a measurable claim there and is no longer measured: {carrying}")

    # assert: and it looked at the section rules rather than at nothing
    assert ruled >= len(functions) > 0


def test_the_kernels_own_manifest_violates_none_of_its_own_expression_rules():
    """The kernel is a product of itself, so its own manifest is the first place an expression rule can
    be measured against something real. It loads, which is the whole assertion: a manifest that loads
    has violated no refusal in the census, expression rule or otherwise."""
    # arrange
    from simplon.manifest import load as manifest_mod

    # act
    loaded = ownmanifest.loaded()

    # assert: it really loaded a tree rather than an empty one that would satisfy this vacuously
    assert loaded.groups
    assert sum(len(members) for members in loaded.tasks.values()) > 0


# --- the website prints the census's numbers and not its own ---------------------------------------------


def _text() -> str:
    """The chapter, refusing to be empty - every parser below would otherwise hold vacuously."""
    body = CHAPTER.read_text(encoding="utf-8")
    if not body.strip():
        raise ValueError(f"{CHAPTER} is empty")
    return body


#: A row of the census table on the page: `| diagnosis | 39 | ... |`.
_ROW = re.compile(r"^\|\s*\*{0,2}([A-Za-z][A-Za-z /-]*?)\*{0,2}\s*\|\s*\*{0,2}(\d+)\*{0,2}\s*\|")


def _published_counts(heading: str, header: str) -> dict[str, int]:
    """One table on the page, as `label -> number`.

    Located by its heading AND its header row rather than by "the n-th table", so a table added above it
    does not silently become the thing under test. A table that is not there raises: an empty mapping
    would make every comparison over it hold vacuously.
    """
    lines = _text().split("\n")
    start = lines.index(heading)
    rows: dict[str, int] = {}
    seen_header = False
    for line in lines[start:]:
        if line.startswith(header):
            seen_header = True
            continue
        if not seen_header:
            continue
        if not line.startswith("|"):
            if rows:
                break
            continue
        match = _ROW.match(line)
        if match:
            rows[match.group(1).strip()] = int(match.group(2))
    if not rows:
        raise ValueError(f"{CHAPTER}: no table '{header}...' under '{heading}'")
    return rows


def test_the_page_prints_the_census_count_for_each_kind():
    """The trap this repository has fallen into twice this week, once six paragraphs under the sentence
    saying numbers are not typed: a number typed onto a page is wrong on the day nobody checks it.

    So every number the chapter prints about the census is compared with the census, which is itself
    computed from the source. Nothing here counts the page against itself.
    """
    # arrange
    expected = _counts()

    # act
    printed = _published_counts("## What a rule costs, and how many there are",
                                "| kind |")

    # assert: the two kinds that partition, each carrying the census's own number
    assert printed["diagnosis"] == expected[DIAGNOSIS]
    assert printed["expression rule"] == expected[EXPRESSION]

    # assert: and the total, which is the number the ticket asks for as the baseline
    assert printed["all load-time refusals"] == len(_all_refusals())
    assert printed["all load-time refusals"] == expected[DIAGNOSIS] + expected[EXPRESSION]


def test_the_page_prints_the_reach_of_the_expression_rules():
    """The third kind, published with the same guarantee. The self-exemption in particular is a number
    that would otherwise be true on the day it was typed and never again."""
    # arrange
    expected = _reach_counts()

    # act
    printed = _published_counts("### How far an expression rule reaches", "| reach |")

    # assert
    assert printed["the kernel is held to it too"] == expected[REACH_MERGED]
    assert printed["a statement about the platform/product seam"] == expected[REACH_SEAM]
    assert printed["the kernel exempts itself"] == expected[REACH_KERNEL_EXEMPT]

    # assert: and the three account for every expression rule, so a rule cannot fall out of the table
    assert sum(printed.values()) == _counts()[EXPRESSION]


def test_the_page_prints_the_catalogues_own_size_and_what_it_places():
    """si#83's two numbers, held for the reason si#83 exists.

    The number this pair replaced - 14 of 22 - was typed onto this page, into `CLAUDE.md` and into the
    commit that struck the rule, and nothing anywhere read it back. These two are read back: the size of
    the catalogue and how much of it the catalogue's own tree places are both computed from
    `catalogue.yaml` and `simplon.firn`, so a coordinate added tomorrow makes the page wrong and the suite
    red on the same day.
    """
    # arrange
    body = " ".join(_text().split())

    # act
    printed = re.search(r"catalogue holds \*\*(\d+)\*\* coordinates and its own tree places "
                        r"\*\*(\d+)\*\* of them", body)

    # assert
    assert printed, "the chapter no longer states the catalogue's size and what it places"
    assert int(printed.group(1)) == len(getattr(catalogue_mod.load(), "commands", {}) or {}), (
        f"the chapter says the catalogue holds {printed.group(1)} coordinates; catalogue.yaml has "
        f"{len(getattr(catalogue_mod.load(), 'tasks', {}) or {})}")
    assert int(printed.group(2)) == len(_the_kernels_own_coordinates()), (
        f"the chapter says the catalogue's tree places {printed.group(2)} of them; it places "
        f"{len(_the_kernels_own_coordinates())} the kernel's own manifest does not name")

    # assert: and the second is a real subset of the first, so the pair says something
    assert 0 < len(_the_kernels_own_coordinates()) < len(getattr(catalogue_mod.load(), "commands", {}) or {})


def test_the_page_states_the_three_quality_goals_and_the_three_kinds():
    """Acceptance 1: the goals and the distinction are on the chapter where the rules are explained,
    rather than only in the working agreements a reader of the website never sees."""
    # arrange
    body = _text()

    # act / assert: the three goals, in the owner's own words
    for goal in ("clear structure", "extensibility", "reusability"):
        assert goal in body, f"the chapter does not name the quality goal '{goal}'"

    # assert: and the distinction, with the half that carries the whole point of making it
    for kind in ("Diagnosis", "Self-binding", "Expression rule"):
        assert kind in body, f"the chapter does not name the kind '{kind}'"
    assert "Only this kind costs flexibility" in body

    # assert: and the bar a new expression rule has to clear, so the section is a rule rather than a note
    assert "#48" in body


def test_the_chapters_existing_anchors_still_resolve():
    """Three other pages link into this chapter by heading anchor. A new section above them must not
    rename one, and a heading is exactly the kind of thing an edit like this breaks silently."""
    # arrange: the anchors linked from elsewhere on the site, read off those pages rather than remembered
    linked = set()
    for page in sorted((ROOT / "src" / "site" / "content").rglob("*.md")):
        for anchor in re.findall(r"\brules/#([a-z0-9-]+)", page.read_text(encoding="utf-8")):
            linked.add(anchor)

    # act: the anchors Hugo derives from this chapter's own headings
    headings = re.findall(r"^#{2,3} (.+)$", _text(), re.M)
    available = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-") for h in headings}

    # assert
    assert linked, "no page links into this chapter any more - the assertion below would hold vacuously"
    assert linked <= available, f"a link into this chapter no longer resolves: {sorted(linked - available)}"


#: Expression rules decided on a `with:` value that the walk cannot see (class B by rule, and outside even the
#: printed set), weighed in the module docstring by decision: (module, function, needle) -> (kind, the reach as
#: measured, with its date and population, and what reopens it). The reach is a datum, not a computation: it
#: was measured through the GitHub API over every reachable manifest, which a test run cannot reach.
WEIGHED_OUTSIDE: dict[tuple[str, str, str], tuple[str, str, str]] = {
    ("firnaggregate", "only_refusal", "cannot tell whether"): (
        EXPRESSION,
        "2026-12-19, every reachable manifest: zero violations; cleon-firn the only placement, firn-builder:v0.28.1",
        "a product places build:editor-binary with a digest-only or non-firn-builder image"),
}


@pytest.mark.parametrize("image", ["ghcr.io/marcozwyssig/firn-builder@sha256:ab",
                                   "ghcr.io/marcozwyssig/firn-builder:latest", "ghcr.io/other/firn-builder:v0.28.1"])
def test_the_with_value_expression_rules_weighed_outside_the_walk_still_refuse(image):
    """si#1262: the record in `WEIGHED_OUTSIDE` is held to the code. Red when the rule stops refusing a shape it
    claims (or its message changes), when the measured placement (cleon-firn's v0.28.1) would now be refused -
    its reach would no longer be zero - and when the walk starts to see the site: then it belongs in CENSUS or
    the printed class B set, and this entry goes."""
    from simplon.tasks import firnaggregate

    # arrange
    (module, function, needle), (kind, reach, reopens) = next(iter(WEIGHED_OUTSIDE.items()))

    # act
    refused = getattr(firnaggregate, function)(image)

    # assert
    assert kind == EXPRESSION and reach and reopens
    assert refused.startswith(needle), refused
    assert firnaggregate.only_refusal("ghcr.io/marcozwyssig/firn-builder:v0.28.1") == ""
    walked = {(m, f) for m, f, _ in _all_refusals()} | {(m, f) for m, f, _ in _decided_on_a_with_value()}
    assert (module, function) not in walked, "the walk sees it now: count it there and drop this entry"


def test_refusals_decided_on_a_with_value_are_excluded_by_rule():
    """si#928, class B: a refusal decided on a `with:`/param value handed into a task body is outside the
    population BY RULE (module docstring), and the excluded set is computed and printed rather than typed.

    Red when it computes nothing (`_decided_on_a_with_value` raises), and red if an excluded site is also
    counted - one site cannot be both outside the population by rule and inside it by the walk. Red too when
    the set names more than it says: a run-time verdict whose `if` merely mentions a parameter (a container's
    exit code against the expected `rc`, a token read from the environment, a file looked for on disk) is
    not decided on a `with:` value, and a printed count that included it would be a number about the wrong
    set (si#928 review).
    """
    # act
    excluded = _decided_on_a_with_value()
    print(f"\nclass B, refusals whose nearest condition reads only with:/param values, excluded by rule: "
          f"{len(excluded)} site(s)")
    for module, function, message in excluded:
        print(f"  {module}.{function}: {message[:100]}")

    # assert: disjoint from the population, and every one sits in a module a task body lives in
    assert not set(excluded) & set(_all_refusals())
    body_modules = {dotted.rsplit(".", 1)[-1] for dotted, _ in _task_bodies()}
    assert {module for module, _, _ in excluded} <= body_modules

    # assert: a with:-decided site is in, and the run-time verdicts beside it are not
    by_function = {(module, function) for module, function, _ in excluded}
    assert ("imagefile", "extract") in by_function            # `inside:` not absolute
    assert any("is not a regular expression" in m             # raised from `re.error` (si#1303)
               for module, function, m in excluded if (module, function) == ("denylist", "_needles"))
    assert sum(1 for module, function, _ in excluded          # raised in a loop over a with: list (si#1221)
               if (module, function) in {("denylist", "_needles"), ("denylist", "_joined"),
                                         ("denylist", "_excluded")}) >= 6
    for run_time in [("image", "_run_once"),                   # `result.rc != rc`
                     ("imagefile", "_run_file"),               # the same, for a copied file
                     ("firngen", "_run"),                      # `if binary:` around `on_host.is_file()`
                     ("ciprivileges", "grant")]:               # a user looked up on the host
        assert run_time not in by_function, run_time
    assert not [m for module, function, m in excluded if (module, function) == ("vsix", "publish")
                and "TOKEN_VAR" in m], "an unset token is the environment's, not a with: value's"


_LOOPED = """
import os
from os import environ


def check(exclude, needles):
    for number, entry in enumerate(exclude, 1):
        if not isinstance(entry, str):
            raise ValueError(f"exclude entry {number} is no path")
    for needle in needles:
        pieces = [needle] if isinstance(needle, str) else needle
        if not pieces:
            raise ValueError("a needle is empty")
    names = [entry.strip() for entry in exclude]
    if not all(names):
        raise ValueError("a blank exclude entry")
    for line in os.popen(" ".join(exclude)).read().split():
        if not line:
            raise ValueError("the tool answered a blank line")
    for entry in exclude:
        path = entry
        path = os.environ.get(entry)
        if not path:
            raise ValueError("an entry the environment does not set")
    for entry in exclude:
        items = [entry]
        items[0] = os.environ.get(entry)
        if not items[0]:
            raise ValueError("stored through a subscript from the host")
        holder = dict(value=entry)
        holder.value = os.popen(entry).read()
        if not holder.get("value"):
            raise ValueError("stored through an attribute from the host")
        found = list(exclude)
        found.append(os.popen(entry).read())
        if not all(found):
            raise ValueError("appended from the host")
        kept = dict(value=entry)
        kept.pop("value")
        if not kept:
            raise ValueError("changed by a method called as a statement")
        given = dict(value=entry)
        _ = given.setdefault("other", os.popen(entry).read())
        if not all(given.values()):
            raise ValueError("changed by a mutating method inside an expression")


def _helper(name, answer):
    if not answer:
        raise ValueError("the incoming answer nobody handed in")
    answer = name


def _shared(name):
    global CACHE
    CACHE = name
    if not CACHE:
        raise ValueError("a global another caller may set")


def _matched(name):
    value = name
    match os.environ.get(name):
        case value:
            if not value:
                raise ValueError("a match capture of the host's answer")


def _from_environ(name):
    if not environ.get(name):
        raise ValueError("asked through a name imported from the host")
    if name not in environ:
        raise ValueError("looked up in a name imported from the host")
"""


def test_a_refusal_raised_in_a_loop_over_a_with_list_is_decided_on_it():
    """si#1221: a refusal inside `for entry in <with: list>` - on the loop variable, or on a local computed
    from it alone - is decided on the `with:` value, and class B must see it. Red when the walk stops at the
    parameters (the 5 of `denylist`'s 8 sites #1218 found missing). A loop over a tool's answer, or a local
    rebound from the environment, stays a run-time verdict - and so does every other way a local or a
    parameter comes to hold what the walk did not see (si#1221 review): a store through a subscript or an
    attribute, a mutating method, a helper parameter nobody handed in, a `global`, a `match` capture, and a
    host value imported by name."""
    # arrange
    module = _Module.__new__(_Module)
    module.tree = ast.parse(_LOOPED)
    module.funcs, module.classes, module.imports = {}, {}, {}
    module._index(module.tree)
    handed = {"check": {"exclude", "needles"}, "_helper": {"name"}, "_shared": {"name"}, "_matched": {"name"},
              "_from_environ": {"name"}}

    # act
    decided = [message for name, given in handed.items() for function in module.funcs[name]
               for message in _decided_on_handed(function, _handed_on(function, given, module), module)]

    # assert
    assert sorted(decided) == ["'a blank exclude entry'", "'a needle is empty'",
                               "f'exclude entry {number} is no path'"]


_IN_AN_EXCEPT = """
import os
import re


def _joined(pieces, what):
    if not pieces:
        raise ValueError("nothing to join")
    return "".join(pieces)


def _asked(name):
    return os.environ.get(name)


def check(pattern, pieces, seconds):
    try:
        re.compile(pattern)
    except re.error as broken:
        raise ValueError("own: no regular expression") from broken
    joined = _joined(pieces, "a pattern")
    try:
        found = re.compile(joined)
    except re.error:
        raise ValueError("own: through a helper that only computes")
    try:
        int(seconds)
    except (TypeError, ValueError):
        log.error("own: no number, said by a log line")
        return 1
    try:
        _joined(pieces, "a name")
    except ValueError as refused:
        raise ValueError(f"again: {refused}")
    try:
        if not pieces:
            raise ValueError("said in the try itself")
    except ValueError as refused:
        raise ValueError(f"again, from the same body: {refused}")
    try:
        open(pattern)
    except OSError:
        raise ValueError("the disk's")
    try:
        int(_asked(pattern))
    except ValueError:
        raise ValueError("the environment's, through a helper")
    try:
        int("7")
    except ValueError:
        raise ValueError("decided on no with: value")
"""


def test_a_refusal_in_an_except_is_told_apart_by_what_its_try_can_raise(monkeypatch):
    """si#1303: a refusal in an `except` was in neither set. One that starts from a foreign exception over a
    `with:` value is class B, like an `if` on the value; one that says a refusal again is not a second
    refusal; one whose `try` asked the disk or the environment is a run-time verdict."""
    # arrange
    module = _Module.__new__(_Module)
    module.dotted = "snippet"
    module.tree = ast.parse(_IN_AN_EXCEPT)
    module.funcs, module.classes, module.imports, module.names = {}, {}, {}, {}
    module._index(module.tree)
    function = module.funcs["check"][0]
    kernel = _module
    monkeypatch.setitem(globals(), "_module", lambda dotted: module if dotted == "snippet" else kernel(dotted))

    # act
    decided = _decided_on_handed(function, _handed_on(function, {"pattern", "pieces", "seconds"}, module), module)
    again = [message for statement, message in _refusal_statements(function)
             if _says_again(statement, function, module)]

    # assert
    assert sorted(decided) == ["'own: no number, said by a log line'", "'own: no regular expression'",
                               "'own: through a helper that only computes'", "'said in the try itself'"]
    assert sorted(again) == ["f'again, from the same body: {refused}'", "f'again: {refused}'"]


def test_refusals_decided_on_disk_are_outside_the_population():
    """NOT COUNTED BY RULING (module docstring): a refusal decided by a file on disk rather than by the manifest
    is no load-time refusal. `automerge.read_declined` refuses on a hand-written workflow's file; the walk
    must not reach it, and it must still refuse (else this would hold over nothing)."""
    # arrange
    import inspect
    from simplon.tasks import automerge

    # act
    reached = [site for site in _all_refusals() if site[0] == "automerge" and site[1] == "read_declined"]

    # assert
    assert reached == []
    assert inspect.getsource(automerge.read_declined).count("raise ValueError(") >= 4

    # assert: and walking from where a workflow is generated (si#1010) does not pull in the foreign-file refusal,
    # which sits one call above `render`
    assert [site for site in _all_refusals() if site[:2] == ("workflowgen", "_refuse_foreign_files")] == []
