"""The top-level manifest keys the kernel reads, and what a run says when one is missing (si#159).

WHAT si#159 ASKED. `groups:` is refused when it names a group the platform's tree does not declare, and
the message is a good one. Every OTHER top-level key is subject to nothing: it is a product DATA section,
the mechanism `website:`, `images:`, `releases:`, `workflows:`, `nexus:` and `claude:` all use, and a product
adds its own freely. The ticket's worry was that a typo in one of those names is therefore silent - the
section simply does not exist, the task that reads it behaves as though the product opted out, and no run
says a word.

WHAT WAS MEASURED, BEFORE ANY RULE WAS DESIGNED. Every manifest this kernel can reach was read: this
repository's own `simplon.yaml` plus the five then in `simplon.cli.surface.CONSUMERS` (agile-cockpit, asbundle,
biz-cockpit, cleon, netctl) and `secure-windows-images`, the manifest the ticket was written against, on
its `migrate-to-simplon` branch. Seventy top-level keys across the seven.

    read by a kernel task  59
    read by NOBODY          0
    read by the PRODUCT'S OWN task bodies  11

The eleven are asbundle's `jdk` `ant` `eclipse` `container` `system` `github`, biz-cockpit's `image_tag`,
cleon's `release`, netctl's `volumes` `topology` and secure-windows-images' `release`. Each was traced to
the line that reads it - `orchestrator/config.py`, `orchestrator/cli.py`, `orchestrator/paths.py`,
`packer/manifest.py` - so not one of them is a typo, a leftover, or anything a rule should have caught.
**The population an "unknown top-level key" rule would exist for is zero.** That is si#85's shape and it
decides the ticket.

IT ALSO KILLS EACH CANDIDATE RULE INDIVIDUALLY, which is worth writing down so the next reader does not
re-derive it:

  - WARN ON A KEY NO DECLARED TASK READS. Sixteen per cent of the measured population (11 of 70) is read
    by a body the kernel cannot see - a product's own `impl:`, in the product's own repository. The rule
    fires on every one of them. It is not that the kernel struggles to know which sections ITS tasks read
    (it can - that is `MODULES` below); it is that the question the rule asks is not answerable at all.
  - LET A TASK DECLARE THE SECTION IT READS. Same population, plus a manifest surface change that every
    existing task in five repositories would have to adopt before the check said anything true.
  - REFUSE A KEY CLOSE TO A KNOWN ONE. Measured against the real manifests, an edit-distance-1 rule
    refuses TWO of the seven: cleon and secure-windows-images both declare a top-level `release:` section
    of their own, one character from the kernel's `releases:`, and both are read by the product. A rule
    that refuses the legitimate case is worse than the silence it replaces.

AND THE PREMISE ITSELF DID NOT SURVIVE. A mistyped kernel section is NOT silent today. Fifteen of the
seventeen top-level keys the kernel reads are NAMED by the reader that wanted them, the moment that reader
runs - `test_a_mistyped_section_is_named_by_the_reader_that_wanted_it` drives every one of them through a
real manifest on disk and a real `ProductContext` to prove it, rather than reading the source and
believing it. So what si#159 found is not an enforcement gap. It is two smaller things, and this module
holds both:

  1. WHICH NAMES THE KERNEL HAS CLAIMED WAS DISCOVERABLE ONLY BY READING THE KERNEL. The ticket's own
     case: a product whose domain word is "release" had to read `src/python/simplon/tasks/releasenotes.py` to
     learn that `releases:` means `{page, from, complete_from}` to somebody. The names are published on
     `building/manifest.md` now, and `test_the_page_publishes_every_key_the_kernel_reads` holds the page
     to this module in BOTH directions, so the list cannot rot in either.
  2. TWO KEYS ARE SILENT ON ABSENCE, AND THAT IS A DECISION RATHER THAN AN OVERSIGHT. `build:` and
     `env_var:` are in `SILENT_ON_ABSENCE` with the reason each was written for. They are DRIVEN too,
     asserting the silence - a declared exception nobody measured is a claim, and this repository has
     been wrong about one before.

WHY THE POPULATION IS DERIVED AND NOT TYPED, which `test_refusal_census` learned the expensive way (si#61:
a module missing from a typed list put sixteen refusals outside a census whose whole job was that the sum
could not grow quietly). A manifest DOCUMENT leaves the kernel through exactly one accessor,
`ProductContext.manifest_data()`, so the modules that read one are a fact about the source rather than
about anybody's memory. `_document_readers()` reads them off the call sites and
`test_every_module_that_reads_the_manifest_document_is_accounted_for` goes red the day a new one appears.
What a module then READS is declared in `MODULES` - that half cannot be derived without following the
document through a parameter into a module constant, and a walk that clever is a second thing to be wrong
about.

AAA throughout.
"""
from __future__ import annotations

import ast
import contextlib
import functools
import io
import re

import pytest
import yaml

from simplon.manifest import sources as sourcesdecl
from simplon.manifest import handoffs as handoffsdecl
from simplon.manifest import merge as mergedecl
from simplon.model import carrierspec
from simplon.manifest import context, deployment, environments, launcherenv, layout, outputs
from simplon.adapters import gh, labegress, labinstance, nexusproxy, nodetool, systempackages, tracker
from simplon.tasks import (artifact, asset, buildfiles, cipipeline, claudeplugins, docs, env, generated,
                           releasenotes,
                           site, testrun)

import sitepages
from conftest import ROOT

SRC = ROOT / "src" / "python" / "simplon"

#: The one accessor a product's manifest DOCUMENT leaves `simplon.manifest.context` through. Read off the call
#: sites rather than assumed, exactly as `test_refusal_census` does with the same name: a rename here
#: finds no readers at all and `_document_readers` raises rather than quietly measuring nothing.
DOCUMENT_ACCESSOR = "manifest_data"

#: The page that publishes the names, so a manifest author learns them from the documentation instead of
#: from `src/python/simplon/tasks/releasenotes.py` - which is what the product in si#159 actually had to do.
PAGE = sitepages.chapter("manifest.md")

#: The heading the published table sits under. A heading rather than a line number, because a page moves.
PUBLISHED_UNDER = "### The names the kernel has claimed"

#: Every module that reads the manifest document, and the top-level keys it reads out of it. The KEYS are
#: declared; the MODULES are derived and checked against this mapping, so a reader cannot join quietly.
#:
#: ONE entry reads no key of its own, `tasks.completion`: it fetches the document and hands it to
#: `completiongen.environments_of`, which reads the matrix under `cd:` - a key `tasks.env` already
#: declares. It is here because the derivation finds it, and a module that reads the document is a module
#: this mapping must rule on, whether or not it has a key of its own. (`tasks.workflows` hands the
#: document on too, to `cipipeline.workflows`, but `workflows:` is read for that command and nobody else's,
#: so it is declared here rather than left to a module that does not appear in the walk at all.)
MODULES: dict[str, tuple[str, ...]] = {
    # `deploy:` is its own; `artifacts:` is READ BUT NOT OWNED - si#235's section POINTS at an entry of it
    # rather than restating the registry, and since si#344 B2 images are entries of it too
    "manifest.deployment": ("deploy", "artifacts"),
    # reads the document and hands it to `environments.parse_data`, the same shape as tasks.completion
    "tasks.deploy": (),
    "tasks.dockercontainer": (),
    # hands the document to `environments.parse_data` and `carrierspec.declared`, the same shape as
    # `tasks.deploy` - it declares no key of its own
    "tasks.carrier": (),
    # si#921: hands the document to `environments.declared_backends` and `environments.Provider` for the
    # local-environment check; its `servers:` arrive through `with:`, not as a top-level key
    "tasks.devservers": (),
    # si#346: fetches the document and hands it, with the validated Manifest, to `manifestmodel.export`
    # - the same shape as tasks.deploy; it declares no key of its own
    # si#522: reads `layout`'s build root through `layout.declared` and hands the document on; no key of its own
    "tasks.manifestcheck": (),
    # si#1272: hands the document to `imagefile.file_entry` for the jar's `path:`; no key of its own
    "tasks.m2library": (),
    # si#1341: hands the document to `imagefile.file_entry` for the library jar's `path:`; no key of its own
    "tasks.firngen": (),
    "tasks.manifestmodel": (),
    # si#1219: hands the document to `layout.declared` and to the exporter, which carries every key; reads none
    "tasks.modelmigrate": (),
    # si#936: fetches the document and hands it to `layout.declared` and `outputs.declared`; no key of its own
    "tasks.layoutreport": (),
    "tasks.generated": ("generated",),
    # si#314: the one directory a build writes into. A top-level SCALAR rather than a section - it
    # carries one value, and a section would invite a second key to grow beside it saying the same thing
    # differently.
    "manifest.outputs": ("output",),
    # si#344 C.3: the `test-result` entries a command produces, read around its body at run time.
    "manifest.results": ("artifacts",),
    # `carriers:` is read HERE and not in `carrierspec.py`, which is the same shape as `deployment`'s inner
    # half: that module is handed the document and validates it, this one is what reaches the document
    # and cross-checks an environment's `carrier:` against what it declares. The key belongs to whoever
    # can name it when it is mistyped, and that is the reader with the document in its hand. The matrix
    # itself stands under `cd:` since si#344 (`matrix_section`), so `cd` is the top-level key read.
    "manifest.environments": ("cd", "carriers"),
    "adapters.labegress": ("lab_egress",),
    "adapters.labinstance": ("instance",),
    # si#883: `cd: estates:`, and an environment's `estate:` through `matrix_section`, both under `cd`
    "adapters.estates": ("cd",),
    # si#1015: hands the document to `estates.declared` and `estates.named`
    "adapters.instancerecord": (),
    "adapters.nexusproxy": ("nexus",),
    # the backend the kernel ships (si#5): it reaches the document to look up the carrier an environment
    # names, and hands it to `carrierspec.declared`. `carriers:` is not declared here for the reason the
    # `environments` entry gives - the key belongs to the reader that can name it when it is mistyped,
    # and that is the one that cross-checks the environments against it.
    "adapters.portainer": (),
    # si#250's `layout:`, declared by the THREE modules that fetch the document and hand it to
    # `layout.declared` - the same shape `artifacts:` has across three readers, and for the same reason
    # the `environments` entry gives: the key belongs to whoever has the document in its hand, and here
    # that is three of them. `layout.py` itself is handed the document and is therefore no more a reader
    # than `carrierspec.py` is.
    "tasks.acceptance": ("layout",),      # where the acceptance scenarios are read from
    # si#1311: a command's `produces:` names the artifacts whose `path:` comes back from a throwaway build tree
    "tasks.buildcopy": ("artifacts",),
    "tasks.uptodate": ("artifacts",),
    "adapters.carriernexus": (),  # hands the document to `carrierspec.declared`
    "tasks.toolchain": ("layout",),       # where it runs (si#492 moved the names it passes onto the command)
    # si#492: the container-route check reads the commands' `env: pass:` lists out of the command areas,
    # which are the loader's keys (`COMMAND_SECTIONS`), not a data section of its own.
    "cli.__init__": (),
    # si#671: hands the document to `environments.declared_backends`, which `manifest.environments` answers for.
    "cli.product": (),
    # si#1149: hands the document on, to the environments and to the task that asks for values
    "cli.library": (),
    # it copies `commands:`, a key of the tree that `manifest.load` reads, for the commands it packs
    "tasks.library": ("cd", "artifacts"),
    "tasks.artifact": ("artifacts",),
    "tasks.asset": ("assets",),
    "tasks.githubrelease": ("artifacts",),
    "tasks.releasefiles": ("artifacts",),     # si#1476: which PDFs the product attaches itself
    "tasks.homebrewformula": ("artifacts",),
    "tasks.denylist": ("artifacts",),
    "tasks.imagefile": ("artifacts",),
    "tasks.homebrewtap": ("artifacts",),
    "tasks.homebrewbinary": ("artifacts",),   # si#1268: its `binary`, `release-assets`, formula and result entries
    "tasks.pypi": ("artifacts",),       # si#916: its `wheel` and `published` entries
    "tasks.wheeltest": ("artifacts",),  # si#916: its `wheel` and `results` entries
    "tasks.directorytest": ("artifacts",),  # si#1195: its `directory` and `results` entries
    "tasks.pinpr": ("artifacts",),      # si#916: the `pushed` record
    "tasks.buildfiles": ("build",),
    "tasks.claudeplugins": ("claude", "toolchains"),   # si#525: toolchains through profiles.declared_toolchains
    "tasks.claudemd": ("claude", "toolchains"),   # si#525: through claudeplugins.effective
    # si#526: which host gates (brew, gh) support install asks; si#630: the gh extensions, through
    # `gh.declared_extensions`
    # node: si#921, through nodetool.declared_version; system_packages: si#935, through systempackages.declared
    "tasks.hosttools": ("toolchains", "gh", "node", "system_packages"),
    # si#900: hands the document to `firnrelease.pinned_tag` (through `_pinned`), which reads the firn image tag
    # off the command areas, the loader's keys like `cli.__init__`'s; `toolchains:` comes from hosttools
    "tasks.firneditor": (),
    # si#930: hands the document to `profiles.declared_toolchains`, `firneditor._pinned`, `_model_folders`,
    # `layout.declared` and `generated.entries_if_any`, the modules whose keys those are
    "tasks.firnaggregate": (),
    "tasks.sources": ("sources",),                      # si#873: through sources.declared
    "tasks.completion": (),          # hands the document to `completiongen.environments_of`
    "tasks.conan": ("artifacts",),   # the same `artifacts:` section as tasks.artifact (si#127)
    "tasks.fetchfile": ("artifacts",),   # a `kind: file` entry (si#343)
    "tasks.binary": ("artifacts",),      # a `kind: binary` entry, for build:compile and test:suite (si#447)
    "tasks.hostnative": ("artifacts",),  # si#686, si#1233: the binary entry and its toolchains' `kind: file` entries
    "tasks.msi": ("artifacts",),         # si#547: the msi entry, the binary it carries and the WiX `kind: file` entry
    "tasks.choco": ("artifacts",),       # si#530: the nuget package entry and the msi entry it carries
    "tasks.docs": ("documents",),               # si#1499: through documents.declared
    "tasks.asciidoc": ("documents",),           # the same
    "tasks.env": ("cd", "env_var"),
    # its `kind: image` entries (si#344 B2); system_packages: si#935, through systempackages.declared in `declared`
    "tasks.image": ("artifacts", "system_packages"),
    "tasks.nuget": ("artifacts",),   # likewise
    "tasks.vsix": ("artifacts",),    # likewise (si#549)
    "tasks.maven": ("artifacts",),   # likewise, a fourth time (si#329)
    "tasks.releasenotes": ("releases",),
    "tasks.site": ("website",),
    # si#1368: `suites:` through `testrun.declared`, the reports' place through `outputs.declared`
    "tasks.runreport": ("suites",),
    "tasks.testrun": ("suites", "layout"),   # `layout:` decides where its merged report lands
    # hands the document to `cipipeline.workflows`, which parses `workflows:` and, where no entry is keyed
    # `ci`, derives ci.yml on the machine `runner:` names (si#858); `runners.resolve` owns its validation
    # (si#874: and `merge:`, through `merge.declared`, which switches the derived auto-merge workflow on;
    # si#1389: and `handoffs:`, through `handoffs.declared`, which hands files on through the Actions cache)
    "tasks.workflows": ("workflows", "runner", "merge", "handoffs"),
    # A rollout workflow (`flow:`) is written from the ENVIRONMENT MATRIX: the flow says the order, the
    # matrix says what each environment receives. So the generator reads the two sections the matrix
    # lives in, and only when a workflow declares stages - a product with no `flow:` hands it nothing.
    "tasks.workflowgen": ("workflows", "cd", "carriers"),
    "adapters.tracker": ("tracker",),
}

#: The keys whose ABSENCE says nothing, each with the reason it was written that way. All are driven
#: below, asserting the silence rather than asserting the comment: a declared exception nobody measured is
#: a claim, and si#48/si#83 are what that costs when the claim is about a set nobody looked at.
SILENT_ON_ABSENCE = {
    "claude": "an absent `claude:` section is the NORMAL case since si#525: simplon ships the plugin default, "
              "and the section only ADDS to it or excludes from it, so a product with nothing to add writes "
              "nothing. WHAT THAT COSTS, said rather than left to be found: `claued:` is silent too, and the "
              "product gets the default without its additions. `support claude plugins -n` lists every "
              "plugin with its origin, which is where a missing `(product)` line shows.",
    "toolchains": "an absent `toolchains:` list is the NORMAL case for a product scaffolded before si#525: it "
                  "uses no host toolchain, and `support install` says nothing about Claude. WHAT THAT COSTS: "
                  "`toolchain: [claude]` (singular) is silent too, and Claude support stays off - which "
                  "`support claude plugins` then says in so many words ('claude' is not in toolchains:). An "
                  "unknown NAME inside a correctly spelled list is refused (si#525).",
    "gh": "an absent `gh:` section is the NORMAL case since si#630: a product that needs no gh extension "
          "declares none, and `support install` installs none and says nothing beyond the gh gate (Marco, "
          "2026-11-11). WHAT THAT COSTS: `hg:` is silent too, and the extensions are not installed - "
          "which the first `gh <extension>` the product runs then says. A key mistyped INSIDE a correctly "
          "spelled section is refused, and so is the section without the `gh` toolchain (si#630).",
    "system_packages": "an absent `system_packages:` section is the NORMAL case (spec 4.1, si#935): a product "
                       "that needs no system package declares none, and `support install` and `build:image` say "
                       "nothing. WHAT THAT COSTS: `system_packaegs:` is silent too, and nothing is installed or "
                       "passed. A Dockerfile using the documented `:?` guard then fails at its install line. A "
                       "key mistyped INSIDE a correctly spelled section is refused.",
    "sources": "an absent `sources:` list is the NORMAL case (si#873): a product with no submodule to check "
               "out declares none, and `support sources` says so in one line and succeeds. WHAT THAT COSTS: "
               "`source:` is silent too, and the submodule is not checked out - which the first step that "
               "needs a file from it then says.",
    "merge": "an absent `merge:` is the NORMAL case (si#874): a product that merges by hand writes nothing, and "
             "no auto-merge workflow is derived. WHAT THAT COSTS: `merg:` is silent too, and a product that "
             "meant `merge: auto` gets no auto-merge and nothing says so - the missing "
             "`.github/workflows/auto-merge.yml` is the only sign. A value other than `auto` is refused at load.",
    "handoffs": "an absent `handoffs:` is the NORMAL case (si#1389): files cross between the jobs of a run through "
                "GitHub's artifact storage, as before the key existed. WHAT THAT COSTS: `handofs:` is silent too, and "
                "the upload steps in the generated workflow are the only sign. A value other than `cache` is refused at "
                "load.",
    "layout": "an absent `layout:` section is the NORMAL case and is what every product in this family "
              "has - the section arrived with si#250 and its defaults are exactly what the kernel "
              "assumed before it existed, so a manifest that says nothing runs the line it ran "
              "yesterday. WHAT THAT COSTS, said rather than left to be discovered: a section name "
              "mistyped as `layotu:` is silent too, and only a key mistyped INSIDE a correctly spelled "
              "section is refused. Making an unrecognised top-level key loud is a rule about every "
              "section and not about this one.",
    "runner": "an absent `runner:` section is the NORMAL case (si#858): the derived CI workflow then runs "
              "on `github-ubuntu`, which is what a product that never named a machine has always had. "
              "WHAT THAT COSTS: `runnre:` is silent too, and the jobs stay on GitHub's own runner. A kind "
              "the table does not carry, and a self-hosted kind with no label, are refused inside a "
              "correctly spelled section.",
    "build": "an absent `build:` section is the NORMAL case - `build cmake-files` renders the build "
             "files from the SOURCES, and `build: targets:` only adds the dependency edges a directory "
             "cannot show. `_declared_targets` says so at its own docstring and returns an empty "
             "mapping. So does a `build:` section a product declares for its OWN reasons and that "
             "holds no `targets:`, which two live manifests have - si#172, and "
             "`tests/test_manifest_build_section.py` drives it.",
    "output": "an absent `output:` is the NORMAL case and is what every manifest in this family has "
              "today: si#314 wrote down a convention rather than inventing one - gradle, maven, cargo "
              "and the two manifests here that already name a destination all say `build` or a sibling "
              "of it - so a manifest that says nothing writes where it wrote yesterday. WHAT THAT "
              "COSTS, stated rather than left to be found: `otuput: build-out` is silent too, and the "
              "build lands in `build/`. That is the price of a default, and it is the same price "
              "`layout:` pays; making an unrecognised top-level key loud is a rule about every section "
              "and not about this one.",
    "env_var": "`env_var:` names the variable a product's env-first CLI publishes the active environment "
               "into. A product that selects an environment by token and `default:` alone has no such "
               "variable, so `_active` answers with the default - 'not an error, since a listing must "
               "still work on a manifest that has not adopted the key yet'.",
}

#: For each key, a manifest document in which it is correctly declared, and the reader that acts on it.
#: The test MISTYPES the key in that document and drives the reader, so what is proved is that the reader
#: got past everything else and then named THIS key - not merely that it raised something.
#:
#: Every driver goes through a manifest FILE on disk and a registered `ProductContext`, including the ones
#: whose function takes the document as an argument. A uniform front door is what makes the two halves
#: comparable: the loud fifteen and the silent two are driven by the same harness.
DRIVERS: dict[str, tuple[dict, object]] = {
    "website": ({"website": {"image": "x"}},
                lambda: site.declared(context.current().manifest_data())),
    "suites": ({"suites": {"runs": []}},
               lambda: testrun.declared(context.current().manifest_data())),
    "claude": ({"toolchains": ["claude"], "claude": {"plugins": ["kotlin-lsp@claude-plugins-official"]}},
               lambda: claudeplugins.effective(context.current().manifest_data())),
    "toolchains": ({"toolchains": ["claude"]},
                   lambda: claudeplugins.effective(context.current().manifest_data())),
    "gh": ({"toolchains": ["gh"], "gh": {"extensions": ["github/gh-stack"]}},
           lambda: gh.declared_extensions(context.current().manifest_data(), ("gh",))),
    # si#921: with the toolchain declared, a mistyped `node:` is a Node with no version, which is refused
    # naming the section - loud on absence, unlike `gh:`, because the kernel pins no Node of its own.
    "node": ({"toolchains": ["node"], "node": {"version": "26.13.0"}},
             lambda: nodetool.declared_version(context.current().manifest_data(), ("node",), "sample.yaml")),
    "system_packages": ({"system_packages": {"apt": ["libpango-1.0-0"]}},
                        lambda: systempackages.declared(context.current().manifest_data(), "sample.yaml")),
    "sources": ({"sources": [{"submodule": "lib/platform"}]},
                lambda: sourcesdecl.declared(context.current().manifest_data())),
    "merge": ({"merge": "auto"}, lambda: mergedecl.declared(context.current().manifest_data())),
    "handoffs": ({"handoffs": "cache"}, lambda: handoffsdecl.declared(context.current().manifest_data())),
    "nexus": ({"nexus": {"proxy_repositories": []}},
              lambda: nexusproxy.declared(context.current().manifest_data(), context.current().root)),
    # Driven the way `support github workflows` reads it (si#858). An absent section is no longer refused by
    # `parse`: it is the product with no `workflows: ci:`, whose ci.yml is derived, and a product with no CI
    # leaf to derive it from is told to declare `workflows: ci:` itself.
    "workflows": ({"workflows": {"ci": {}}},
                  lambda: cipipeline.workflows(context.current().manifest(), context.current().manifest_data(),
                                               product=context.current().name)),
    # si#314: a SCALAR key rather than a section, and the only one here - the driver reads it the way
    # every producing coordinate does, through the product context.
    "output": ({"output": "build-out"}, lambda: outputs.root()),
    # Driven through `environments`, and the document has to carry an ENVIRONMENT POINTING AT the
    # carrier: an unreferenced `carriers:` section is legitimately optional, so the mistyped form is only
    # loud when somebody asked for what the typo hid. That is the real failure and this drives it.
    "carriers": ({"carriers": {"haus": {"proxmox": {"node": "pve1", "kind": "lxc"},
                                        "portainer": {"url_from": "PORTAINER"}}},
                  "cd": {"environments": {"prod": {"backend": "local", "carrier": "haus"}},
                         "default": "prod"}},
                 lambda: environments.parse_data(context.current().manifest_data(), ("local",))),
    "releases": ({"releases": {"page": "releases.md"}},
                 lambda: releasenotes.declared(context.current().manifest_data())),
    "assets": ({"assets": {"bundle": {}}}, lambda: asset._declared(context.current().manifest_data(), "bundle")),
    "artifacts": ({"artifacts": {"site": {"kind": "directory"}}},
                  lambda: artifact._declared(context.current().manifest_data(), "site")),
    # si#235. The document carries BOTH halves because the section points rather than restates: a
    # `deploy:` that named a section the document does not declare is one of this reader's own refusals,
    # so driving it with a complete pair is what makes a MISTYPED `deploy:` the thing under test here.
    "generated": ({"generated": {"completion": {"path": "out/c.sh", "by": "support completion"}}},
                  generated.declared),
    "deploy": ({"artifacts": {"app": {"kind": "image", "registry": "r", "repository": "d"}},
                "deploy": {"source": {"artifacts": "app"}}},
               deployment.declared),
    "instance": ({"instance": {"env_var": "X", "max_id_len": 2}},
                 labinstance.spec),
    "lab_egress": ({"lab_egress": {"interface": "eth0"}},
                   labegress.spec),
    "documents": ({"documents": {"files": {"a.adoc": {}}}},
                  lambda: docs._wanted(context.current().root, context.current().manifest_data())),
    "cd": ({"cd": {"environments": {"dev": {}}, "default": "dev"}}, env.environments),
    "build": ({"build": {"targets": {}}},
              lambda: buildfiles._declared_targets(context.current(), context.current().manifest_data())),
    "env_var": ({"cd": {"environments": {"dev": {}}, "default": "dev"}, "env_var": "SAMPLE_ENV"},
                env.environments),
    "tracker": ({"tracker": {"title": "Refused: {scenario}"}}, tracker.declared),
    # si#858: driven the way `support github workflows` reads it, so the document carries a CI leaf for the
    # derivation to reach the machine with; a mistyped `runner:` is then the only thing that can go wrong.
    "runner": ({"commands": {"suite": {"impl": "simplon.test_impls:nullary", "help": "Run every test."}},
                "ci": {"test": {"tasks": {"all": {"command": "suite", "unattended": True}}}},
                "runner": "github-ubuntu"},
               lambda: cipipeline.workflows(context.current().manifest(), context.current().manifest_data(),
                                               product=context.current().name)),
    "layout": ({"layout": {"build_root": "kernel"}}, lambda: layout.declared({"layout": {}})),
}

KEYS = tuple(sorted({key for keys in MODULES.values() for key in keys}))

#: The sections the LOADER reads the commands from (si#344), published in the same table because they are
#: names the kernel has claimed just as much. Not in `MODULES`: `manifest.load` is handed the text and
#: never calls `manifest_data()`, and a mistyped one is the loader's business, not a data reader's. `cd`
#: is in both - the commands that take an environment, and the matrix they take it from.
COMMAND_SECTIONS = ("ci", "cd", "support")


def _mistyped(key: str) -> str:
    """The key with its last two characters transposed: `suites` -> `suitse`, `build` -> `buidl`.

    A transposition rather than a random string, because what si#159 is about is a MISTAKE that looks
    like the real name - `claued`, `nexsu`, `imagse`. A key spelled `zzz` would prove the reader refuses
    something; this proves it refuses the thing a person actually types.
    """
    return key[:-2] + key[-1] + key[-2]


def _register(monkeypatch, tmp_path, document: dict):
    """Write `document` as a real manifest on disk and make it the current product for ONE test.

    Through `monkeypatch.setattr` rather than `context.set_current`, and the distinction is this
    repository's own (`test_releases_page._declared` says it in as many words): `context._current` is a
    module global, so registering a tmp_path product through the real setter would decide the current
    product for every test module that runs after this one in the same process. pytest reverts an
    attribute it patched; it reverts nothing a setter did.
    """
    path = tmp_path / "sample.yaml"
    path.write_text(yaml.safe_dump({"words": 2, **document}), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("sample", tmp_path, path))
    return path


def _drive(monkeypatch, tmp_path, document: dict, reader) -> str:
    """Register `document` as the current product, run `reader`, and return everything the run said - the
    message of whatever it raised, plus whatever it printed.

    All three channels, because the kernel refuses a section in all three: a `ValueError` out of a
    `declared()`, a `log.error` plus a `None` out of the release-notes gate (whose whole output is a
    return code and a sentence), and a `log.die` out of the buildfiles module. A harness that only caught
    the raise would report the gate as silent and be wrong about it.
    """
    _register(monkeypatch, tmp_path, document)

    out, err, raised = io.StringIO(), io.StringIO(), ""
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            reader()
        except (ValueError, SystemExit) as exc:
            raised = str(exc)
    # Without the folder: on GitHub's machines it is `/tmp/pytest-of-runner`, and `runner` is one of the keys.
    return f"{raised}\n{out.getvalue()}\n{err.getvalue()}".replace(str(tmp_path), "<folder>")


@functools.lru_cache(maxsize=None)
def _document_readers() -> tuple[str, ...]:
    """Every kernel module that calls `ProductContext.manifest_data()`, read off the call sites.

    AST rather than grep, and the difference is measured: `bootstrap` and `completiongen` both carry the
    string `manifest_data()` - in a scaffolding template and in a module docstring - and a text search
    reports them as readers of a document neither one touches.
    """
    found = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
               and node.func.attr == DOCUMENT_ACCESSOR for node in ast.walk(tree)):
            parts = list(path.relative_to(SRC).with_suffix("").parts)
            found.append(".".join(parts))
    if not found:
        raise ValueError(f"no kernel module calls {DOCUMENT_ACCESSOR}() - the walk is broken, not the "
                         f"kernel")
    return tuple(found)


@functools.lru_cache(maxsize=None)
def _published() -> tuple[str, ...]:
    """The keys the manifest page publishes, read out of the table under `PUBLISHED_UNDER`."""
    text = PAGE.read_text(encoding="utf-8")
    if PUBLISHED_UNDER not in text:
        raise ValueError(f"{PAGE} has no '{PUBLISHED_UNDER}' heading - the page this module holds is "
                         f"gone, which is a failure and not an empty result")
    # To the next SUBSECTION, not the next chapter: `## Product data sections` runs on for another 200
    # lines past this table, and three `###` sections in it carry tables of their own. Slicing to `\n## `
    # would sweep a future row shaped `| \`ci:\` | ... |` into the published set and report it as a stale
    # key, which is a true failure pointing at the wrong file.
    after = text.split(PUBLISHED_UNDER, 1)[1].split("\n### ", 1)[0]
    return tuple(re.findall(r"^\|\s*`([a-z_]+):`", after, flags=re.MULTILINE))


# --- the population ------------------------------------------------------------------------------------

def test_every_module_that_reads_the_manifest_document_is_accounted_for():
    # arrange: the modules are derived from the source, the keys they read are declared above
    derived = set(_document_readers())

    # act
    unaccounted = derived - set(MODULES)
    invented = set(MODULES) - derived

    # assert
    assert derived, "the walk found no manifest readers at all"
    assert not unaccounted, (
        f"module(s) {sorted(unaccounted)} read the manifest document and are in no entry of MODULES - "
        f"say which top-level key(s) each reads, or an empty tuple if it hands the document on")
    assert not invented, (
        f"MODULES names {sorted(invented)}, which read no manifest document any more - a reader that "
        f"has gone is a second source that has started to rot")


def test_the_keys_are_the_ones_the_readers_are_driven_with():
    # arrange / act: the declared keys, and the keys the harness can actually drive
    missing = set(KEYS) - set(DRIVERS)
    extra = set(DRIVERS) - set(KEYS)

    # assert
    assert KEYS, "no top-level key is declared at all"
    assert LOUD_ON_ABSENCE, ("every key the kernel reads is in SILENT_ON_ABSENCE, so the parametrisation "
                             "that drives a mistyped one collects nothing and reports green")
    assert not missing, f"key(s) {sorted(missing)} are declared and driven by nothing"
    assert not extra, f"DRIVERS names {sorted(extra)}, which no module reads"


# --- what a run says when a key is mistyped --------------------------------------------------------------

#: The keys a run must NAME when they are missing: every one the kernel reads, less the two whose silence
#: is declared. Bound to a name and asserted non-empty below, because a parametrisation that collected
#: nothing would pass exactly like one that collected fourteen - this repository's own recurring defect.
LOUD_ON_ABSENCE = tuple(key for key in KEYS if key not in SILENT_ON_ABSENCE)


@pytest.mark.parametrize("key", LOUD_ON_ABSENCE)
def test_a_mistyped_section_is_named_by_the_reader_that_wanted_it(key, monkeypatch, tmp_path):
    # arrange: a real manifest in which the key is spelled the way a person mistypes it
    document, reader = DRIVERS[key]
    document = {_mistyped(name) if name == key else name: value for name, value in document.items()}

    # act
    said = _drive(monkeypatch, tmp_path, document, reader)

    # assert
    assert key in said, (
        f"a manifest that spells '{key}' as '{_mistyped(key)}' produced: {said.strip()!r}. The reader "
        f"has to NAME the key it wanted, or the typo is exactly the silent opt-out si#159 reported")


@pytest.mark.parametrize("key", sorted(SILENT_ON_ABSENCE))
def test_the_two_keys_whose_absence_says_nothing_are_the_two_declared_so(key, monkeypatch, tmp_path):
    # arrange: the same mistyping, on a key whose absence is a documented opt-out
    document, reader = DRIVERS[key]
    document = {_mistyped(name) if name == key else name: value for name, value in document.items()}

    # act
    said = _drive(monkeypatch, tmp_path, document, reader)

    # assert
    assert key not in said, (
        f"'{key}' is in SILENT_ON_ABSENCE, whose reason reads: {SILENT_ON_ABSENCE[key]} - but the run "
        f"named it: {said.strip()!r}. Either the reader now speaks and the entry should go, or the "
        f"reason is about a different key")


# --- what the documentation says -------------------------------------------------------------------------

def test_the_page_publishes_every_key_the_kernel_reads():
    # arrange
    published = _published()

    # act
    unpublished = (set(KEYS) | set(COMMAND_SECTIONS)) - set(published)
    stale = set(published) - set(KEYS) - set(COMMAND_SECTIONS)

    # assert
    assert published, f"{PAGE} publishes no key under '{PUBLISHED_UNDER}'"
    assert not unpublished, (
        f"the kernel reads {sorted(unpublished)} and the page does not say so - which is si#159's own "
        f"case: a reserved name discoverable only by reading the kernel is a trap with a delay on it")
    assert not stale, (
        f"the page publishes {sorted(stale)}, which no kernel module reads any more")


def test_the_page_says_which_of_them_are_silent_when_absent():
    # arrange
    text = PAGE.read_text(encoding="utf-8")

    # act / assert: both silent keys are named on the page, so the two exceptions are not kernel folklore
    for key in SILENT_ON_ABSENCE:
        assert f"`{key}:`" in text, f"{PAGE} never mentions `{key}:`, whose absence a run says nothing about"


# --- the freedom si#159 must not close --------------------------------------------------------------------

def test_a_top_level_key_the_kernel_never_heard_of_is_read_by_nobody_and_refused_by_nobody(
        monkeypatch, tmp_path):
    # arrange: the shape every measured product uses - a data section of the product's own invention,
    # here secure-windows-images' `packer:`, beside a correctly spelled kernel section
    document = {"website": {"image": "hugomods/hugo:exts-0.148.2", "source": "site", "output": "build/site"},
                "packer": {"cpus": 4, "memory": 8192}}
    _register(monkeypatch, tmp_path, document)

    # act
    data = context.current().manifest_data()
    declared = site.declared(data)

    # assert: the unknown section survives the read and costs the known one nothing
    assert data["packer"] == {"cpus": 4, "memory": 8192}
    assert declared.source == "site"
