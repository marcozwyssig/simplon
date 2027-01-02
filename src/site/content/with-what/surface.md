---
title: "What you may import"
weight: 2
aliases:
  - "/building/surface/"
---

The kernel has **two** public surfaces, and until recently nothing said which was which.

The first one this site already describes at length: the **command catalogue**. A product writes
`<namespace>:<name>` in its manifest and never names a Python module, which is what lets a command body
move inside the kernel without breaking anybody.

The second is ordinary Python. A product's own command bodies `import simplon.kernel.log`, `simplon.kernel.run`,
`simplon.adapters.host` and call them directly — that is not a workaround, it is the point of a kernel. But that
surface had no edge. Every module sat at the top level of the package side by side (since si#399 they sit
in one package per component - `kernel`, `model`, `manifest`, `adapters`, `tasks`, `ui`, `cli`): the ones a product
may rely on, the ones the kernel merely shares between its own command bodies, and the ones that are pure
internal machinery. If you were extending the kernel, the only way to find out what you were allowed to
import was to read every consumer and guess.

## The rule

**A module that only the kernel's own command bodies import is not a library.** It does not belong in
the kernel's other packages; it belongs under `simplon/tasks/`, with the bodies that use it.

```
simplon/kernel/log.py         library — import it
simplon/kernel/run.py         library — import it
simplon/manifest/catalogue.py   machinery — may change without notice
simplon/tasks/vcs.py          a task body — reach it by coordinate, `vcs:commit`
simplon/tasks/gitops.py       that body's innards — no promise at all
```

### One of them is worth naming: `simplon.adapters.fetch`

si#142 added it, and why it is public is the rule in miniature. The kernel downloaded a file in three
places, and all three were a bare `urllib.request.urlretrieve`: no progress, no timeout, no temporary
name, and a `# noqa: S310` beside two of them arguing that the URL was a pinned https asset. That
argument is true of those three URLs and says nothing at all about the fourth one, which a product was
going to write. So there is one, and it is yours:

```python
from pathlib import Path
from simplon import fetch

fetch.download("https://example.test/tool.tgz", Path("build/tools/tool.tgz"), label="tool")
```

It refuses anything but https on **every hop** of a redirect chain, not only the URL you asked for and
the URL that answered: urllib follows the middle of a chain by its own rule, which admits `http` and
`ftp`, so `https` to `http` to `https` used to pass both of those checks with one hop in the clear. It
times out, so a server that accepts the connection and never answers fails instead of hanging your
command forever. It writes to a temporary name in the destination directory and renames on success, so
an interrupted download never leaves a file a later run reads as cached. It compares what arrived
against what was announced, because `HTTPResponse.read` on a truncated body returns nothing and raises
nothing. And it reports differently depending on who is reading: one line repainted in a terminal, two
lines and a rare heartbeat in a log, never a carriage return into CI.

When no answer came (a lost connection, a time limit, a body that ended early), or a 429, 502, 503 or 504, it asks again up to three times,
after 5, 15 and 30 seconds, with a line for each (si#1444). Every other answer stands: a 401, 403 or 404, a body that is not the pinned
one, a certificate that is not trusted, a full disk. A silent server costs about three minutes. `repeat=False` asks once, for a caller that has another
source or repeats by itself.

`resume=True` (si#176) is the one thing it does not do by default. With it, a transfer that dies keeps
what arrived under `<dest>.part` and the next attempt or call continues from there, which is what a product
fetching a five-gigabyte medium over a link that sometimes drops needs, and what the three small
artefacts the kernel itself fetches do not. It resumes only what it can prove: a sidecar records the URL
and the object version those bytes came from, the request carries `If-Range`, and anything that is not a
`206` confirming the exact offset asked for truncates the partial file and downloads the whole object
again. A server with no range support is therefore a fresh download, never an append.

`sha256=` (si#668) pins the body. The whole file is hashed before it takes the destination's name, and
a digest that is not the pinned one raises `DownloadError` naming the file, the URL, the expected and the
received digest, with nothing written and no part kept to resume from. Every download the kernel itself
makes passes one: the docker static CLI, the oras archive, the pip wheel for a Python without one, Homebrew's and Docker's install
scripts and the GitHub CLI keyring.

It also owns the pair that says how big something is, and the pair is two functions on purpose:

```python
fetch.human_bytes(450_000_000)         # '450.0 MB'  decimal, what a Content-Length announces
fetch.human_bytes_binary(450_000_000)  # '429.2 MiB' 1024-based, what a file manager reports
```

`human_bytes(n, binary=True)` would have been one function, and a flag is read once at the call site and
never again by whoever reads the log. The units differ too, and that is the part worth knowing before
you print either one: si#192 arrived from a product that caps a channel at 450'000'000 bytes because the
channel rejects at 500 MB decimal, and whose own 1024-based helper spelled that `429.2 MB` - comfortably
under a cap it was in fact sitting on. That cost it a publish. Below 1000 the two produce the same
string, because there is no ambiguity there to resolve.

### And `simplon.adapters.checksum`, which is the same argument at a different seam

si#177 added it for the same reason si#142 added `fetch`: the kernel had no way to hash a file, so the
first product that pins media by hash wrote its own - and the interesting half is not the hashing, it is
the cache beside it.

```python
from pathlib import Path
from simplon import checksum

digest = checksum.sha256_of(Path("media/win11.iso"), cache=checksum.cache_dir(root))
```

A command whose whole job is to report what is present should not read five gigabytes to answer, so the
digest is written to a sidecar and read back - and **a cache that can be wrong is worse than no cache**,
because a checksum is the one place where being wrong is silent. Three conditions have to hold before a
sidecar is believed: the size is unchanged, `st_mtime_ns` is unchanged, and the sidecar's stat was taken
at least a second after the mtime it records. The third is git's own answer to its "racily clean" index
entries, and it is what survives a write inside the same second - the case a sync client, `touch -d`,
`unzip` and `tar` all produce by stamping whole seconds, and the class of defect si#86 and si#169 both
were in one week.

What it still cannot see is a rewrite that restores **both** size and mtime, and the module says so
rather than leaving it to be discovered. Anything else - an unreadable sidecar, a malformed one, one
written by a version that spelled the record differently - recomputes; nothing trusts a record it could
not fully check.

On Windows the read can meet a file another process is holding, which is observed rather than
hypothetical: a synchronisation client or an on-access virus scanner takes byte-range locks while it
uploads or scans, and a 5 GB medium is held for minutes. si#193 gives that condition a name rather than a
retry. `simplon.kernel.filelock` recognises the two Windows error numbers that mean it and raises
`filelock.FileLockedError`, an `OSError` subclass whose message says which process class is likely
holding the file, what to exclude, and that no retry is coming. `fetch.download` takes the same position
in the spelling it already promised, appending the sentence to its `DownloadError`. **There is no retry
schedule, on purpose**: nobody has measured how long such a hold lasts, and this kernel does not carry a
number nothing derives.

The sidecars live in `build/checksums/`, which is deliberate and not a new decision: `/build/` is already
the first line of the `.gitignore` block si#155 scaffolds, so this module adds nothing to the list of
what the kernel writes into your tree. A dotfile beside the media would have.

### What `simplon/tasks/` is, stated carefully

The obvious phrasing (*"a product may not import a command body"*) is **false**, and it is worth being
exact about, because four of the five products that install the kernel import one today — sixteen
import sites, measured — and the kernel is what taught them to:

* a hand-written composition root imports a body to call or wrap it (`from simplon.tasks import image`
  in agile-cockpit, `from simplon.tasks import artifact` in cleon);
* the **generated** CLI imports every body it registers — and that generator is the kernel's own
  `templates/cli.py.j2`. Twelve such lines across netctl and asbundle were written by us.

So the coordinate is the **front door**, not the only door. `<namespace>:<name>` is what a *manifest*
may say — it never names a module path, which is what lets a body move inside the kernel without
breaking a product. A direct import is the deliberate exception a composition root and the generator
take.

The line that does hold inside `simplon/tasks/` is **named versus unnamed**: a module some catalogue
coordinate points its body at is reachable, by coordinate first and by import where a composition
root has reason to. A module in there that **no** coordinate names is innards (`allure`, `artifactscan`, `automerge`, `binary`, `buildcopy`, `cachehandoff`, `changepr`, `cipipeline`, `dockercontainer`, `firneditor`, `firnhost`, `firnscreen`, `gitops`,
`handoff`, `homebrewclosure`, `librarycode`, `migratefirn`, `migratelevels`, `migratewords`, `packageserver`, `profiles`, `proxmoxapi`, `pythonlock`, `releasecells`, `releasefiles`, `releasepipeline`, `runreport`, `suiteimage`, `surfacediff`, `takeover`, `testoverview`, `unittests` and `uptodate` today), and nothing outside the directory imports any of them, except that the CLI imports `runreport`.
`runreport` makes the one test report of a run (si#1368); the CLI, `testrun`, `unittests` and `cipipeline` call it.
`artifactscan` reads every file of a shipped artifact (si#1296); only `denylist` calls it.
`testoverview` writes the page with the levels in front of it (si#450); only `runreport` calls it.
`cipipeline` decides what a product's derived CI workflow contains (si#858); only `tasks.workflows`, the body of `support github workflows`, calls it.
`dockercontainer` is the kernel's `backend: docker` (si#880); only `deploy.drivable_backends` names it.
`automerge` derives the auto-merge workflow of a product that writes `merge: auto` (si#874); only `cipipeline` calls it.
`releasepipeline` derives a product's dispatch release workflow through the workflow model (si#862); `cipipeline` calls it, and `releasecells`.
`releasecells` derives the release workflow of a product that releases per platform (si#1286), with `releasepipeline`'s steps; only `cipipeline` calls it.
`releasefiles` puts a product's PDFs and its test report onto the draft release (si#1476); `githubrelease` calls it, and `releasepipeline` asks it which command renders the PDFs.
`surfacediff` lists the promised names (`LIBRARY`) removed or changed since the previous tag, for the releaser to check against the notes (si#1062); only `releasenotes`, the body of `release:notes`, calls it.
`firneditor` drives `support install`'s three firn editor gates (si#900): the VS Code extension, the runtime (local or docker, remembered per host) and the workspace; `hosttools`, `firnaggregate` and `firnprojects` call it.
`firnhost` builds the editor's binary on a Mac with Apple silicon itself (si#1485); only `firnaggregate` calls it.
`firnscreen` decides which of firn's output reaches the screen when a product builds on a library outside it (si#1450); `firngen` and `firnprojects` call it.
`handoff` works out which artifacts cross a job boundary of a generated workflow; `workflowgen` calls it, and `buildcopy` asks it which paths cover what a job runs.
`packageserver` leads npm, Maven, Gradle and NuGet to the network's package server (si#1054); `toolchain` and `image` call it.
`cachehandoff` writes the steps that hand a file on through the Actions cache (si#1389); `workflowgen`, `cipipeline` and `releasepipeline` call it.
`takeover` holds what lets a push take over a green run for the same content (si#1436); `cipipeline` and `workflowgen` call it.
`changepr` brings a change in through a pull request (si#1190); `pinpr`, the body of `release:pin-pr`, and `mavenpin`, the body of `vcs:maven-pin`, call it.
`buildcopy` gives a container build a throwaway copy of the product tree in a job that can publish, and brings its declared output back (si#1311); the bodies that start such a build call it, and `workflowgen` for the rule that goes with it.
`migratelevels` writes the level a test's name says, and names what a person has to say (si#450); `migrate` and `migratefirn` call it.
`unittests` runs the pytest suites of a product's own directories (si#859); `testrun`, the body of `test:suite`, calls it, and `typecheck` for its venv (si#323).
`suiteimage` runs them in simplon's image (si#848); `unittests` and `typecheck` call it.
`uptodate` says what a `toolchain:run` command need not do again and what has to be there first (si#672); only `toolchain` calls it.
`binary` reads a `kind: binary` entry and the platform a file's header names (si#447); `hostnative`, the body of `build:compile` since si#1233, and `testrun`, the body of `test:suite`, call it.
`librarycode` finds the files `build:library` packs: those git tracks, and of the code the modules a command imports (si#1149);
only `library` calls it.
`migratewords` is the pass of `support:migrate` that swaps the words `tasks:`, `commands:` and `task:` in a YAML
manifest, and `migratefirn` the one for a firn model (si#1422); `migrate` calls both, and `simplon manifest migrate` the second.
`homebrewclosure` measures a wheel's install closure in the pinned brew image; only `build:homebrew-formula`'s
body calls it.
`pythonlock` writes `requirements.lock`, the Python packages a launcher installs, by checksum (si#1403); `launchers` calls it.
`proxmoxapi` arrived as a demotion rather than as a new module: it was written beside `cli.py`, where
a library lives, and this rule moved it. It only reads: whether this node can put a container on this storage,
so that a carrier's mistake is a refusal naming a line instead of an HTTP 500 three minutes into a provider
run, and the container's address, host keys (si#1410) and firewall (si#1409). Only `deploy:carrier`'s body calls it. `profiles` is the clearest
case of the rule: it is the language table `support:toolchain` reads while
writing a ready-made configuration into a product's manifest, so it is reached through that coordinate
and never named by one of its own. That split is derived from `catalogue.yaml`, not declared, so it
cannot drift.

There is a second half, and it is the one that cost a review its afternoon:

**A promised module may not share a name with a command body.** `simplon.images` sat one character of path
away from `simplon.tasks.image`, and the two were not even related: the command body builds and pushes
with docker and has never imported the other. Where such a pair exists, the *library* half is the half
that gets renamed, because it is the half a product types.

## Where the answer actually lives

In the package, not on this page:

```python
from simplon.cli import surface

surface.LIBRARY     # modules you may import, by path: `kernel.run`, `adapters.host`
surface.PACKAGES    # the package promised whole: `tasks`
surface.INTERNAL    # the kernel's machinery; it may change without notice
surface.MOVED       # old path -> new home
```

That is deliberate. Everywhere it can, this repository derives a fact rather than restating it — the
command reference is read off the assembled app, the version comes off the tag. This one **cannot** be
derived, and it is worth saying why, because it looks like it can: you can measure who imports what
today, but a promise is about tomorrow. `simplon.kernel.verdict` has no consumer in any repository right now
and is a library all the same — it was written as one, it names no product, and the next product to read
a suite's outcome is meant to find it. `simplon.manifest.catalogue` has no consumer either and is machinery. The
import graph cannot tell those two apart, because the difference is an intention.

The example used to be `simplon.adapters.compose`, and it has since acquired a consumer — which is the argument
rather than a dent in it. A module classified by who imports it today would have changed sides that day
without anybody deciding anything.

So the intention is written down once, in `simplon/cli/surface.py`, and `tests/test_surface.py` holds it to
the tree: every module — and the `tasks` package — has to appear in exactly one of the sets, so nothing
can be added to the kernel without somebody deciding which surface it is on.

That test, and the one forbidding a library module named after a command body, bind the **kernel**, not
you. A future kernel author may no longer place a module wherever they like or reuse a body's name;
no product manifest, command or import is affected either way.

### The machinery, by name

Short enough to state, and the half you most need, because everything else is yours:

`adapters.askagain` · `adapters.brew` · `adapters.carriernexus` · `adapters.carrierproxy` · `adapters.diskguard` · `adapters.firnrelease` · `adapters.gh` · `adapters.github` · `adapters.hostinstall` · `adapters.library` · `adapters.modelstart` · `adapters.nexusapi` · `adapters.nexusclient` · `adapters.nodetool` · `adapters.openvsx` · `adapters.oras` · `adapters.pins` · `adapters.pypi` · `adapters.repofile` · `adapters.startimage` · `adapters.systempackages` · `adapters.tempclean` · `adapters.treearchive` · `adapters.uvtool` · `adapters.wholelimit` · `cli.bootstrap` · `cli.library` · `cli.placeholder` · `cli.product` · `cli.start` · `cli.startdialog` ·
`manifest.catalogue` · `manifest.clitaxonomy` · `manifest.commandkeys` · `manifest.deliverymodel` · `manifest.documents` · `manifest.handoffs` · `manifest.launcherenv` · `manifest.manifestmodel` · `manifest.merge` · `manifest.modelfiles` · `manifest.modelschema` · `manifest.modelwords` · `manifest.ports` · `manifest.runners` · `manifest.signatures` · `manifest.sources` · `manifest.startchoices` · `manifest.starter` · `manifest.testlevels` · `manifest.vsixregistry` · `manifest.yamlkeys` · `manifest.yamllines` · `manifest.yamlwords` ·
`model.automerge` · `model.layouttemplate` · `model.workflowschema` · `kernel.limits` · `kernel.moved` · `kernel.provenance` ·
`kernel.runhost` · `kernel.secrets` · `kernel.steplog` · `test_impls` · `ui.clipboard`

`model.work` and `model.artifactschema` are on the library list (si#473). Every command class firn
generates (the kernel's, and a product's own from the same template) imports `simplon.model.work.Command`,
and every class with ports `simplon.model.artifactschema.Port`, so a product's generated code bakes both
paths in, and both are library now. `artifactschema` is still generated and rewritten whole: its names
are promised, its text is not. The base class stood in `model.task` until 0.100.0, and
promoting that name made it collide with the command body module
`simplon.tasks.tasks` (the bodies of `support tasks generate` and `support tasks catalogue`), so that
module is `simplon.tasks.taskverbs` since 0.33.0.

**The firn M2 is a promise too** (si#522). The five packages the wheel ships under `simplon/m2/simplon/`
(`manifest`, `pipeline`, `catalogue`, `vocabulary`, and since si#1366 `layout`, the [directory template](../layout/)) are what a product's exported manifest model is
validated against, and what its delivery model (si#1219) is written in, so their type, attribute and literal names are part of the interface. They are
versioned with the kernel: an export and the M2 it is checked against always come from the same kernel,
so there is no skew to bridge, and a rename or removal is a breaking change named in the release notes,
with no deprecation period. Nothing compares the names against a baseline; that waits for the first M2
change that breaks a product.

`runners` needs a word too, because `workflowgen` beside it is a library module and this is not. It is a
**table** of facts about kinds of CI machine — what a self-hosted Debian runner provides, why
`actions/setup-python` cannot help there — and a product reaches those facts by naming a kind in its
manifest, never by importing the table. That is the point of carrying it here: the kernel learns a
machine once, for everybody, and stays free to add a kind or correct a measured field without that being
a promise it broke.

`bootstrap` needs a word. It carries the `simplon` console script, so `simplon.cli.bootstrap:main` **is** a
promised entry point — what is not promised is importing the module for its other functions.

`product` is the same case: `python -m simplon.cli.product` is what the launcher of a product without a package
runs, and the module is not for importing. `placeholder` holds the bodies a fresh scaffold's example commands name
until the product replaces them.

## When something moves

A move is a break in the public surface: a product that writes `from simplon import log` falls over. So a
moved module does not simply go. Its old path keeps importing until a stated release, and says so when it
is imported:

```
FutureWarning: simplon.log has moved to simplon.kernel.log; import it from there.
The old path still works and is removed in 0.33.0.
```

A `FutureWarning` rather than the customary `DeprecationWarning`, and that is measured rather than
preferred. Python's default filters *ignore* a `DeprecationWarning` unless the frame that triggered it
is `__main__` — and the frame that triggers this one is a product's own module, which never is. The
notice would have been shown to nobody.

**The old path is the very same module, not a stand-in.** The first move (0.4.x) left stub modules that
forwarded attribute lookups. si#399 measured why that is not good enough: products patch the kernel by
string — `patch("simplon.orchestrator.steps.run_stream")`, thirteen such lines — and a patch on a stub
lands on the stub. The real function keeps running, and the product's test stays green while testing
nothing. Since si#399 an alias in `simplon.kernel.moved` answers an old path with the module that lives at
the new one, so a patch through either name reaches the code that runs, and a star-import gets the
module's real names.

That deadline is tracked rather than remembered. `simplon.cli.surface` carries `MOVED` (what is promised),
`MOVED_CONSUMERS` (every line in every repository that still imports an old path — measured, down to the
file and the line number) and `MOVED_DUE_AFTER` (the release the promise names), with a test that turns
red once a version past it is built.

**The second period: si#399, the package per component.** Every module moved into the package of its
component, and `simplon.orchestrator` was dissolved. The move shipped in 0.31; the old paths worked
through 0.32 and **are gone since 0.33.0**, and `surface.MOVED` is empty again until the next move.

Migrating is a rename, because every module kept its name: `simplon.X` is `simplon.<layer>.X`, and the
layer is the one `surface.LIBRARY` or `surface.INTERNAL` lists it under (`log` is `kernel.log`, `host` is
`adapters.host`). One name is on both lists: the `simplon.ports` that moved is `adapters.ports`, and
`manifest.ports` is a different, internal module. The dissolved package went to three places: `orchestrator.plan`, `.product` and `.steps`
to `simplon.kernel`, `orchestrator.manifest` to `simplon.manifest.load`, `orchestrator.model.treeform` to
`simplon.manifest.treeform`, and `orchestrator.tui` to `simplon.ui`. A string a test patches by changes with the import:
`patch("simplon.orchestrator.steps.run_stream")` is `patch("simplon.kernel.steps.run_stream")`.

**In the same release, si#473 split `simplon.domain` in two, with no alias at all.** `simplon.model` is
the vocabulary — the task and command base classes, the artifact schema, the carrier spec — and imports
nothing outside itself; `simplon.manifest` is everything that reads a manifest. The loader is
`simplon.manifest.load`, the one module that changed its name. Shipping the split with si#470 means a
product that still imports a pre-si#399 path migrates once, straight to the new home:

| Old path | New path |
|---|---|
| `simplon.domain.artifactschema` | `simplon.model.artifactschema` |
| `simplon.domain.artifactsection` | `simplon.manifest.artifactsection` |
| `simplon.domain.carrierspec` | `simplon.model.carrierspec` |
| `simplon.domain.catalogue` | `simplon.manifest.catalogue` |
| `simplon.domain.clitaxonomy` | `simplon.manifest.clitaxonomy` |
| `simplon.domain.command` | `simplon.model.work` |
| `simplon.domain.context` | `simplon.manifest.context` |
| `simplon.domain.deployment` | `simplon.manifest.deployment` |
| `simplon.domain.environments` | `simplon.manifest.environments` |
| `simplon.domain.layout` | `simplon.manifest.layout` |
| `simplon.domain.manifest` | `simplon.manifest.load` |
| `simplon.domain.manifestmodel` | `simplon.manifest.manifestmodel` |
| `simplon.domain.outputs` | `simplon.manifest.outputs` |
| `simplon.domain.ports` | `simplon.manifest.ports` |
| `simplon.domain.results` | `simplon.manifest.results` |
| `simplon.domain.runners` | `simplon.manifest.runners` |
| `simplon.domain.signatures` | `simplon.manifest.signatures` |
| `simplon.domain.task` | `simplon.model.work` |
| `simplon.domain.treeform` | `simplon.manifest.treeform` |
| `simplon.domain.yamlkeys` | `simplon.manifest.yamlkeys` |

**The third move: si#1422, two words that changed places.** Since 0.100.0 a *command* is what simplon offers and a
*task* is what a product has of it. The classes follow, and because `Task` and `Command` both exist before and
after with the other meaning, they stand in a new module, and the two old ones no longer import:

| Old name | New name |
|---|---|
| `simplon.model.task.Task` | `simplon.model.work.Command` |
| `simplon.model.task.task_class` | `simplon.model.work.command_class` |
| every other name of `simplon.model.task` | the same name in `simplon.model.work` |
| `simplon.model.command.Command` | `simplon.model.work.TaskBase` |
| `simplon.model.command.TaskCommand` | `simplon.model.work.Task` |
| `simplon.model.command.AggregateCommand` | `simplon.model.work.AggregateTask` |
| `simplon.model.command.ReleaseCommand` | `simplon.model.work.ReleaseTask` |
| every other name of `simplon.model.command` | the same name in `simplon.model.work` |
| the same names imported from `simplon.manifest.load`, which only borrowed them | from `simplon.model.work`, by the new name |
| `simplon.tasks.docs_site.DocsSite` | `simplon.tasks.build_site.BuildSite` |
| `simplon.tasks.docs_reference.DocsReference` | `simplon.tasks.build_cli_reference.BuildCliReference` |
| `simplon.tasks.docs_acceptance.DocsAcceptance` | `simplon.tasks.build_acceptance_page.BuildAcceptancePage` |
| `simplon.tasks.docs_render.DocsRender` | `simplon.tasks.build_documents.BuildDocuments` |
| `simplon.tasks.docs_workflows_census.DocsWorkflowsCensus` | `simplon.tasks.support_workflows_census.SupportWorkflowsCensus` |
| `simplon.tasks.test_gate.TestGate` | `simplon.tasks.test_suite.TestSuite` |
| `simplon.tasks.test_unit.TestUnit` | `simplon.tasks.test_suite.TestSuite` |
| `simplon.kernel.plan.CommandDecl` | `simplon.kernel.plan.TaskDecl` |
| `Manifest.commands` | `Manifest.tasks` |
| `TaskCommand.task`, `TaskCommand.task_class()` | `Task.command`, `Task.command_class()` |

`test_gate` and `test_unit` went in 0.101.0, everything else here in 0.100.0. An import of an old module, of `CommandDecl` or of a class from the loader fails and says the new name; `simplon.kernel.moved.GONE` holds the
notices, and `GONE_DUE_AFTER` there says how long they stand. The attributes in the last two rows are simply
missing, so a read of one is an `AttributeError`.

### The names that are just missing (si#1422)

These changed with the words too and leave no notice. `support manifest migrate` lists the lines of a product's Python that
read one of the four of `simplon.tasks.testrun` (si#450), also in a product that is in the current words already:

| Old name | New name |
|---|---|
| `TaskCommand`, `AggregateCommand`, `Command` from `simplon.cli`, `simplon.tasks.taskgen` or `simplon.tasks.workflowgen` | `Task`, `AggregateTask`, `TaskBase` from `simplon.model.work` |
| `simplon.tasks.testrun.Suites.gates` (0.101.0) | `Suites.runs` |
| `simplon.tasks.testrun.Gate` (0.101.0) | `simplon.tasks.testrun.SuiteRun` |
| `simplon.tasks.testrun.level_of` (0.101.0) | none: a level is no longer read from a name. `Task.level` has what the manifest says |
| `simplon.tasks.testrun.LEVELS` (0.101.0) | `simplon.manifest.testlevels.LEVELS` |
| `simplon.manifest.load.release_commands` | `release_tasks` |
| `TaxonomyNode.commands` | `TaxonomyNode.tasks` |
| `simplon.manifest.environments.bound_command(task=...)` | `bound_command(command=...)` |
| in `simplon.manifest.treeform`: `TASK_KEYS`, `check_task`, `old_form_tasks` | `COMMAND_KEYS`, `check_command`, `old_form_commands` |
| in `simplon.manifest.treeform`: `COMMAND_ONLY_KEYS`, `paths_with_commands`, `check_no_shadowed_task_declaration` | `TASK_ONLY_KEYS`, `paths_with_tasks`, `check_no_shadowed_command_declaration` |
| the parameters `product_tasks` and `catalogue_tasks` in `simplon.manifest.treeform` | `product_commands`, `catalogue_commands` |
| in `simplon.tasks.workflowgen`: `INSTALL_TASK`, `REPORT_TASK`, `SOURCES_TASK` | `INSTALL_COMMAND`, `REPORT_COMMAND`, `SOURCES_COMMAND` |

**The notices of the second period stood through 0.33; since 0.34.0 those paths are a plain miss.** The tombstones of si#473
named the new home in the error for the one release that removed the paths, and they went in 0.34.0 on
their deadline (si#485), as the aliases had in 0.33.0. An old path is now a `ModuleNotFoundError` like any
unknown name, and the tables above are the whole migration: find the old path in the left column and
import from the right.

**The first period ran through 0.4.x and ended at 0.5.0.** Four modules stood as tombstones and are now
gone; an import of one is a `ModuleNotFoundError`. The gate is what ended it: the test went red on the
release run, after the tag and before the publish, so v0.5.0 was cut, published nothing, and the period
closed the same afternoon rather than lasting a fifth release. See
[Releases](../../when/releases/#050) for what moved where.

The lesson worth carrying to the next removal is about the measurement, not the files. The record said six
import lines in three repositories; re-measured on the day, it was three lines in one — two of the
recorded lines had never been simplon's at all (a sibling kernel ships a module of the same name), and
one product had already migrated. **Re-measure before removing.** A count taken once decays, and that
one decayed inside a day.

The second removal measured the other half of that lesson. On the day si#399's deadline came due, six of
the seven products that install the kernel still imported an old path — and not one of them was a product
the aliases protected, because each pins a simplon from before the move, where the old paths are the real
modules. A grace period reaches only a product that runs the release carrying it; the others migrate when
they bump past it, and their issues list the lines.
