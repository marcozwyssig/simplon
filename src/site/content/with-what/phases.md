---
title: "The five phases"
weight: 1
aliases:
  - "/building/phases/"
---

**Six groups, five phases.** [The table](#the-five-and-the-one-beside-them) is the short answer; the rest
of this page is why. If you came to look something up: [what the catalogue offers
today](#what-the-catalogue-offers-today) lists every coordinate by group, [the families](#the-families-and-where-they-land)
say which half of a coordinate decides its placement, and [the empty rib](#the-empty-rib) is
the honest answer to "why does the product still write the provider".

Every Simplon product hangs its commands off the same six top-level groups, and it cannot invent a
seventh. Five of them are the **phases of the delivery loop** - `build`, `test`, `release`, `deploy`,
`monitor` - and `support` is the group that supports those five rather than a sixth of them.

That is the corset the rest of this half of the site is written inside. The manifest chapter describes a
file whose top level is these groups; the environments chapter is about a distinction that exists only
between them; the placement rule in [Command and task](../../how/task-and-command/) is a rule about their
names. This chapter is the one that says what they are.

## The five, and the one beside them

The wording below is the catalogue's own - `src/python/simplon/catalogue.yaml` declares each group with the
`help:` a product inherits, so this table is a reading of the file every product merges onto:

| group | what it means | takes an environment |
|---|---|---|
| `build` | Produce the artefacts | no |
| `test` | Verify the artefacts | no |
| `release` | Publish the artefacts | no |
| `deploy` | Put the artefacts into an environment | **yes** |
| `monitor` | Watch what runs in an environment | **yes** |
| `support` | Check and set up the host and its tooling | no |

Five verbs and a workbench. The five are what a component *does* on its way from a source tree to
something running that somebody is watching; `support` is what you need in order to be able to do them
at all - a machine with the right tooling on it, a list of the environments that exist, the git verbs.
It sits beside the loop, not inside it, and nothing in the loop's flow passes through it.

{{< callout type="info" >}}
**Why this distinction is worth being pedantic about.** `support` carries a placement exactly like the
five: `support:install` belongs under `support` and nowhere else, and the loader says so. So the
*placement rule* is stated over all six **groups**. It does not follow that there are six phases - the
sixth group is a workbench, and a page or a message that counted six would be telling a reader the loop
has a stage it does not have. Six groups, five phases.
{{< /callout >}}

## What flows between them

The five are a loop rather than a list, and what makes it one is that each hands the next something
concrete. Read the labels, not the boxes - the boxes are only names:

```mermaid
flowchart LR
  subgraph loop["the delivery loop - the five phases"]
    direction LR
    build["build"]
    test["test"]
    release["release"]
    deploy["deploy<br/>env-first"]
    monitor["monitor<br/>env-first"]

    build -- "artefacts" --> test
    test -- "a verdict" --> release
    release -- "a published version" --> deploy
    deploy -- "a running instance" --> monitor
    monitor -- "what it observed" --> build
  end

  support["support<br/>not a phase"] -. "a host that can run the five" .-> loop
```

Each arrow is a handover, and each one is a different kind of thing:

- **`build` hands `test` artefacts.** Files that exist: a wheel, an image, a bundle. Not a promise that
  they work - that is the next arrow's job.
- **`test` hands `release` a verdict.** A pass or a fail over artefacts that already exist. This is why
  `test` never builds: a suite that rebuilds what it verifies has verified something nobody shipped.
- **`release` hands `deploy` a published version.** The artefacts, plus an identity somebody else can
  ask for by name - a tag, a version, a digest in a registry. Publishing is where a mistake stops being
  local.
- **`deploy` hands `monitor` a running instance.** Not a file any more: a thing with a state, in one
  named environment.
- **`monitor` hands `build` what it observed.** The loop closes here, and that is the only reason it is
  a loop. Monitoring that reaches nobody is a fifth phase that does not connect to a first.

`support` touches all five and is on none of the arrows, which is the picture of what it is: nothing is
handed *along* it. It is the bench the other five stand on.

## Why there are five, and not a sixth

Because a product cannot declare a group the platform does not already declare - and the refusal is not
a rule layered over the merge, it **is** the merge. A product's tree is merged onto the platform's, so a
path the platform does not declare has nowhere to land. That mechanism, and the load error it produces,
are set out in [The design, noun by noun](../../why/the-design/#the-cicd-process-is-a-closed-vocabulary) and are not
repeated here.

What follows from it is the thing this chapter is about: `test` means *verify* in every product built on
the kernel, and `myctl prod deploy up` reads the same to somebody who has never seen that product. The
vocabulary is worth exactly as much as it is fixed, which is why the five are declared once, centrally,
and why a sixth would have to be declared there too - once, for everybody.

## Env-first, and agnostic

`deploy` and `monitor` are declared `env_first: true` in the catalogue; the other three are not. That
one flag is the whole of the difference, and it runs in both directions:

```text
myctl prod deploy up        # the environment comes first, before the group
myctl deploy up             # refused: this group needs an environment
myctl build wheel           # no environment, and none accepted
myctl dev build wheel       # refused outright: this group takes no environment
```

The two env-first phases are the two that act **on** something rather than producing something. A
deployment is always a deployment *somewhere*, and "what is running" is only a question about one
environment at a time - so naming the environment is part of naming the command, which is why it is the
outer token rather than an option.

The other three refuse an environment token, and the reason is worth stating as a claim about
artefacts rather than as a convention: a wheel built "for dev" is either byte-identical to the one you
would have built anyway, in which case the token meant nothing, or it is a different artefact, in which
case the thing you tested and the thing you ship have quietly become two things.

The declaration, the matrix of environments, the dispatch's four steps and the backend gate are in
[Environments](../environments/).

## What the catalogue offers today

A coordinate reaches a phase two ways, and [Command and
task](../../how/task-and-command/#placement-or-family-which-half-of-a-coordinate-says-where-it-goes) is
where that rule lives:

- a coordinate whose namespace **is** a group name carries a **placement** - `build:image` sits under
  `build`, in every product, always;
- `runner` names the nested group `support runner` and carries that placement the same way (si#1194);
- any other namespace is a **family**, and the product files it where it likes - `toolchain:run` is under
  `build` in one product and under `test` in another, or in both.

So the count of commands *named after* a phase is not the count of tasks that phase ends up holding. It
is, however, the honest measure of what the platform carries **for that phase and no other**, which is
the number that says whether a rib is filled. Every namespace with its kind, its count and its coordinates is on
[Command coordinates](../coordinates/), which `./simplon.sh build model` generates from the catalogue's model
(si#562). This page held the same table and lists by hand until then, and does not repeat them.

**What each coordinate does is not written out here.** The sentence that says what one is for lives in the
[command reference](../commands/) - generated on every build from the catalogue's own `help:`, for
every coordinate there is. This page used to paraphrase those sentences beside the names, and by the time anybody
compared them several had quietly stopped saying what the catalogue says: `build:documents` had grown the
word *architecture*, `test:typecheck-python` had lost *(no Docker, no lab)*, `vcs:submodules` had lost
`lib/platform`. How many is a matter of how strictly one reads, and no count stands here for exactly
that reason - a number typed onto a page is the second source this paragraph is about. The reliable
fix is not to guard the copy but not to keep one.

Separately from all of this, a catalogue command is either **offered** - a product declares a task for
it - or **placed**, written into the tree for everybody. The bar a placed task has to clear, and why
`release:tag` does not clear it, are in [Offered, or placed](../../how/task-and-command/#offered-or-placed).

### `build`

*Produce the artefacts.* Whatever a product ships: a wheel, a container image, a bundle, a generated
site.

Its commands: [`build`](../coordinates/#build).

**What a product brings itself.** The artefact, and the source tree the two generators read. There are
three things the kernel knows how to build for you: a container image, the build files a C++ or a .NET
product hands to its compiler, and - since si#127 and si#128 - the half of a package handover that
happens on the CONSUMING side. Everything past that is a body in the product's own `commands:`, because
"build" means something different in every language. Each `build:` command reads something the product
brings - `build:image` an `artifacts:` entry of `kind: image`, the two generators a tree of sources, a package command an
`artifacts:` entry of its own kind - which is why they are offered rather than placed: declared for everybody, `build:image` would die on its first
line in a product with no Dockerfile, and a generator would write a CMake project for a product with
no C++ in it. `build:model` (si#400 4b) is offered by the same bar: it runs `firn gen` over a product's
firn project, and a product with no firn model has nothing for it to generate. It leaves firn's cache
(`.firn-cache/` beside `firn.toml`) alone. A checkout, rebase or merge that puts another firn output
back is no hand edit from firn v0.22.0 on
([firn#1478](https://github.com/marcozwyssig/firn/issues/1478)); an older firn reads the cache's record
of the newer file and calls it one (W303, si#918), and deleting `.firn-cache/` by hand gets past it.

**The tree is the declaration, and the manifest is the exception.** A directory holding sources
already says what it is - a library, or an executable when it holds a `main` - so the generators read
that rather than asking a product to state it twice. The one thing a directory cannot show is what a
target depends on, and that is the whole of what the optional `build: targets:` block carries.
Guessing it from include paths was considered and refused: it reads a C++ preprocessor approximately,
and an approximate answer in a build file fails at link time, in a message about symbols rather than
about the manifest.

**What they write is COMMITTED**, which is what makes determinism load-bearing rather than tidy.
Everything is sorted, and a solution's GUIDs are derived with `uuid5` from the project's path rather
than generated - a random one would put a new GUID in the diff on every run and make the committed
output unreviewable within a week. Each generated file carries a `DO NOT EDIT` header, and the
generator overwrites without asking. That is deliberately the opposite of `support:toolchain`'s
never-clobber rule, and the difference is the subject: a manifest is a product's own statement, a
`CMakeLists.txt` is a rendering of one. Reverting a statement would be wrong; reverting a rendering is
the point. A product whose build outgrows what the two generators can express keeps its hand-written
files and declares neither coordinate - nothing degrades, it simply does what every product does today.

This is also the rib where families land most, and simplon's own `build` is the illustration: `reference`,
`acceptance` and `site` in it run documentation commands. The count of phase-named commands is not the count of tasks a phase ends up with.

### `test`

*Verify the artefacts.* Over artefacts that already exist - the phase deliberately does not produce any.

Its commands: [`test`](../coordinates/#test).

**What a product brings itself.** A `suites:` section naming its suites, the [level and type](../test-levels/#level-and-type) of each test, and a `mypy.ini` if it wants
the type gate. `test:suite` is the clearest case in the catalogue of one body under several names: a
product declares one task per suite and pins the suite with `with:`, so `test price` and `test shop-system`
are two commands over one template. That mechanism is in [Test levels](../test-levels/).

**Most of them run something; some only read the repository.** `test:release-notes` declares no
gate and calls no runner. It asks one question - does the releases page describe the releases this
repository actually carries - and answers it out of `git tag`, `git log` and the page's own headings.
It is in `test` because its verdict is red or green and nothing else, and it is not in `release`
because release notes are written *before* the tag: a guard that only spoke when `release tag` was
typed would speak after every cheap chance to fix it had passed. What is the product's own reaches it
through a `releases:` section, in [The manifest](../../how/manifest/#releases---where-the-notes-live-and-from-when-they-are-complete).

`test:layout` asks where the files stand, and every product has it: it is red while a file git tracks is neither where the
[directory template](../layout/) puts it nor declared in [`layout:`](../../how/manifest/#layout---where-your-tree-sits).

`test:kernel-pins` reads the repository the same way: it compares the `simplon==` version the
orchestrator's `requirements.txt` pins with the `:vX.Y.Z` tag `image.pin` names, the two routes a
launcher reaches the kernel by, and is red naming both when they disagree. A product places it only
when it carries both pins; placed with one, it has nothing to compare and says so in red.

`test:stale-branch` reads the repository too, and asks it two questions of history: does HEAD delete a
file the default branch origin names changed after the fork, and does it point a submodule at an
ancestor of the default branch's commit? Its verdict has three values rather than two: stale, fresh, and
*could not tell* - a shallow clone, no fork point, a fetch that failed - which is red, because a guard
that could not run has found nothing only in the sense that it did not look.

`test:denylist` reads the repository as well, for a rule a maintainer can set for every product:
no tracked file and no tracked path names a word the product has ruled out. The words, the number of
occurrences still tolerated while a cleanup runs in phases (`ceiling`, default 0) and the paths left out,
each with its reason, are the command's `with:` values; a word can be given in pieces, so the manifest that
names it does not trip the check, and can carry an `allow` pattern for the identifiers that may keep it. Its verdict is an equality: above the ceiling is red and names the files
with the most, below it is red and says what to lower it to, and a tracked file it could not read is red,
never a count of 0. With `consumes: { artifact: <name> }` it reads that image, file or directory instead, with every layer and
every archive in it (si#1296). The form is in [The manifest](../../how/manifest/#pinning-values-with-with).

`test:plantuml` (si#1328) renders every PlantUML diagram and names each one that does not render, with its
file, its line and PlantUML's message. A diagram with a syntax error otherwise turns into an error picture in
the rendered document, and nothing goes red. The image is the product's pin:

```yaml
ci:
  test:
    tasks:
      plantuml:
        command: test:plantuml
        with:
          image: plantuml/plantuml:1.2026.10
          cwd: docs
```

- It reads every `.puml` file and every `[plantuml]` block of the `.adoc` files below `cwd`, the root when left out.
  Hidden directories and the output root are left out.
- A `[plantuml]` block that never closes is a finding of its own, at the line of the block.
- `!include` resolves as from the diagram's own directory. Files are read below the
  product root only; one that leads elsewhere is a finding.
- The container has no network unless `network` names one, which an `!include` of a URL needs, and it gets none of
  the environment the launcher passes on.
- No diagram found is red, and so is a run that did not account for every diagram.
- It cannot find what PlantUML does not call an error: an edge to an alias nobody defined draws a new element.

`test:asciidoc` (si#1440) converts every AsciiDoc document and names each message of Asciidoctor's with file and line. By
itself Asciidoctor drops a broken table cell or a missing include, prints a line and ends with 0. It is red for a broken
table, a missing include, a dead link, a diagram that does not render or whose program is missing, and for no document
found. No product gets the command by itself; one that wants it names it. It runs in the image `build:documents` renders in, so a
document that is right here is right there:

```yaml
ci:
  test:
    tasks:
      asciidoc:
        command: test:asciidoc
        with:
          documents: ["docs/**/*.adoc"]
```

```firn
ci test {
  run asciidoc {
    command = simplon.catalogue.test_asciidoc
    with documents { texts = "docs/**/*.adoc" }
  }
}
```

- `documents` are files or patterns below the product root. Left out, they are the files of the
  [`documents:` section](../../how/manifest/#an-asciidoc-document), and without that section `**/*.adoc`. Patterns do not look into hidden
  directories and the output root. An entry without a file is red.
- A file that another one of them includes whole is checked as its part, not a second time by itself. If the other one
  takes only a piece of it (`tag=`, `lines=`), or shows it in a listing or in a table cell without the style `a`, it is checked by itself too. A piece that cannot
  stand alone, because it links to its surroundings, say, is then red: name the documents in `documents` and leave it out.
- `documents` and `attributes` are lists of texts; anything else is refused. `attributes` are what `-a` is to Asciidoctor:
  `["partsdir=../parts", "draft"]` in YAML, `with attributes { texts = "partsdir=../parts", "draft" }` in firn. The command sets
  `imagesoutdir` and `diagram-cachedir` itself. What stands in a branch an `ifdef` switches off is not checked; a command
  for each set of attributes checks both sides.
- `level` is the severity from which a message is red. The default is `info`, because a dead link is no more than that to
  Asciidoctor. Messages below the level are printed all the same.
- `diagrams: false` leaves the diagrams alone. The image holds PlantUML, Graphviz and D2; a diagram that needs another program
  is red.
- The container has no network, sees the product read-only and gets none of the environment the launcher passes on. A
  diagram whose target is an absolute path in the product is red. A document that includes a file
  outside the product root is red.
- A message quotes no text of a document, only names: a path, an id or a title a link points to, an attribute, a style.
  Where Asciidoctor goes on with the line itself, as at a malformed `ifdef`, the message is cut before it.
  Of a diagram that does not render it says the place only; `test:plantuml` says what is wrong in it.
- It cannot find what Asciidoctor accepts: stray `|` that fill a whole row are a valid table with other cells, and a
  missing picture, a link into another document, an include of a URL and an `ifdef` that never closes give no message.

**`test:model-verify` holds the committed firn output against its model** (si#1242). It runs `firn verify`, which
writes nothing, and hands firn's exit code through. `test:generated` asks a neighbouring question by running each
`generated:` entry's command. Only `test:model-verify` finds a firn output no entry names, a file no template
produces any more, and a model or template file `firn fmt` would change. Only `test:generated` finds drift in what
firn does not write, and a generated file git does not track. A product with a firn project and a `generated:`
section places both, `test:model-verify` first: `test:generated` regenerates, and what it repaired is no longer
drift.

firn exits 0 for a project that generates nothing, and such a project is legitimate. So one that loses its targets, or
whose templates stop matching, stays green with "0 output files". A product whose project does generate says so
(si#1375):

```yaml
model-output: { command: "test:model-verify", with: { image: "ghcr.io/marcozwyssig/firn:v0.27.1", expect_output: true } }
```

Then a run that compared 0 output files is red, and so is one whose count the kernel cannot read. It rules on the whole
project: one target of several that produces nothing is still firn's warning W302 only.

**`test:model-projects` checks every firn project of a repository in one run** (si#692). The other firn commands run one
project, the one their `cwd` names. A repository with several lists them in `firn-workspace.toml` at its root, and one
command runs firn's steps in each:

```yaml
ci:
  build:
    tasks:
      projects: { command: "build:model-projects", with: { image: "ghcr.io/marcozwyssig/firn:v0.32.0", steps: [gen] } }
  test:
    tasks:
      projects:
        command: "test:model-projects"
        with: { image: "ghcr.io/marcozwyssig/firn:v0.32.0", steps: [validate, verify, fmt] }
```

- It is `firn projects run`: dependencies first, independent projects at once (`jobs`), and one verdict per project with
  the end of a red one's log. What depends on a project that did not pass is skipped, and the run is red, rc 8.
- No `firn-workspace.toml`, or one that lists no project, is red, rc 3.
- firn passes a project it only warned about. The kernel reads each project's log and is red, with the project's name, for
  what `build:model` is red for: a `templates` entry that names no template (W105), a protected region or a file no
  template produces any more (rc 4), and a `gen` that ran a template and wrote nothing.
- The steps run in the order you give: `validate`, `verify`, `fmt` (which only checks), `gen` and `binary`.
  `test:model-projects` refuses `gen`, after which `verify` would find in order whatever was committed.
- **A project with Java functions** needs its own binary. Put `binary` first and pin `firn-builder`, which has Gradle:
  firn then runs the steps after it with the binary it built. A binary an earlier run built is not used. Building many
  takes long, so raise `timeout` (900 seconds by default).
- `cwd`, `library` and `expect_output` of the commands for one project have no counterpart here.

**And one of them is answered by a person.** `test:walk` puts somebody through the product's own
`.feature` files a step at a time and records what they said - the manual half of an acceptance test, so
a customer can verify for themselves that the functionality they asked for is there. It is in `test`
rather than anywhere else because its verdict has to be comparable with the automatic one: both address
a scenario as `<feature file>:<scenario>`, which is the archive's own key, so a person's answer and a
runner's result join instead of merely resembling each other. The scenarios are the same files
[`build:acceptance-page`](#build) documents - one source, and the mode is chosen by which command is typed.
A step the person REFUSES becomes a bug ticket, worded by the product through a
[`tracker:` section](../../how/manifest/#tracker---where-a-refused-step-becomes-a-ticket).

**`test:suite` with `paths:` runs test directories of the product** (si#859), without a `suites:` section or a lab. The product names the data and the kernel
supplies the mechanism: a venv it provisions itself in its own image, the requirements installed into it, pytest over the
test roots. It is the command for the two hand-written CI lines most Python products carry
(`pip install pytest -r requirements.txt`, then `python -m pytest <root>`), placed under the `ci test`
group like any other test task:

```yaml
ci:
  test:
    tasks:
      price:
        command: "test:suite"
        level: unit
        type: functional
        with:
          paths: [tests, tools/tests]
          requirements: requirements.txt
          config: pytest.ini
```

- **The tests run in simplon's own published image** (si#848), with its Python, git and the docker client, and not with this machine's
  Python. The image is pulled once. It is the one of the release before the installed simplon, named by its digest, so it is
  there on every machine and also while a release runs. Without docker the run is red and says so; it never falls back to a venv of this machine.
- **`image: host`** runs them in a venv of this machine's `python3` instead, as up to 0.102.0. Write it for a suite that
  needs a program, a library or a file of this machine, that starts the product's own launcher (the image has a simplon of its own, not the
  version the product pins), that has `ci: python:`, whose cells are this
  machine's Pythons, that runs on a GitHub macOS runner, where there is no docker, or that opens unix sockets in its temporary directory,
  whose path is longer in the image. On Windows `test:suite` with `paths:` runs neither way. The version of `runner: python:` does not reach a suite
  in the image. **`image: <image>:<tag>`**
  names another image, such as one of the product with a system library; it needs a `python3` with venv and pip, and git where the
  product is a linked worktree's or its tests call git.
- **`network`** is the docker network the tests reach. Without one they reach none, so that a name somebody else answers for is an
  error and not a result. `bridge` gives them the internet, `host` the ports of this machine. The installs always have a network.
- **What a test finds in there.** The product at the same path as outside, and what it writes belongs to you. A home and a temporary
  directory of this run, removed after it, whose paths a container the tests start can mount. The variables the launcher hands to its own container
  (`DELIVERY_*`, `<PRODUCT>_*`, `CI`, the GitHub ones), what the task passes with `env: pass:`, what a suite sets with `ci: env:`, and `PYTEST_ADDOPTS`; no others, so a test that skips without a
  variable of yours skips here until the task passes it.
  **docker's socket, where you may use it yourself**, as on this machine before: a test that can use it can do what you can do with docker.
  Not your home, your `pip.conf` or your git configuration; The installs get the proxy variables and `PIP_*`, except one that names a file outside the
  product. That, a `pip.conf` of this machine that names a package source, a pytest option with a path outside the product and a `DOCKER_HOST` are warnings in the run.
- **`paths`** is a list of test roots, relative to the product root. Several roots share one venv and one
  requirements file, which is the shape of a product with a source suite and a tooling suite. When there are several roots, each
  is collected on its own first, because `pytest a b` exits 0 when `b` is empty; a root that collects
  nothing is **red** and named, never green. pytest's own exit 5 gets the same answer.
- **`requirements`** is the file installed into the venv. A `-r` or `-c` include inside it is part of the
  venv's stamp, so moving a pin in an included file rebuilds the venv. pytest is added **unpinned** only
  when the requirements do not bring it, and the run says so; a product's own pin wins. The stamp keeps
  that fallback pytest on a developer's checkout until the requirements change. On a CI run (`CI` or
  `GITHUB_ACTIONS` set to `true`) every job builds the venv fresh, so the fallback is the current release
  in every CI job. That is intended. It is rebuilt on every such step of the job, not once per job.
- **The venv lives outside the product tree** (si#1069), in the kernel's cache root (the one the directory
  caches use: `DELIVERY_DIR_CACHE`, else `$RUNNER_TOOL_CACHE/simplon/caches` on a CI runner, else
  `${XDG_CACHE_HOME:-~/.cache}/simplon/caches`), at `<product>/venvs/unit/image@<requirements path>-<checkout>-<digest>`
  (without `image@` for `image: host`).
  The digest is of the requirements, their includes and the image, so a change gets a venv of its own, and the one it
  replaced is removed once the new one is built (unless a running suite still holds it; it goes next time).
  Two checkouts never rebuild or remove each other's, and two runs that meet on one venv never build it at
  the same time (off CI they build it once): a lock beside it is held while it is built and while a suite runs from it. On the launcher's container route the root is
  mounted from the host; when the launcher cannot mount it (it warns), the run is red, because docker cannot reach a venv
  there; with `image: host` the venv goes into the container's own home and is built on every run. It used to sit
  under `build/`, which a root container run earlier in the same job could leave unwritable for the
  runner. A checkout that is gone leaves its last venv behind; removing `<product>/venvs` reclaims it and
  is safe when no suite is running from it.
- **`config`** is optional and is passed to pytest as `-c`.
- **`timeout`** is optional, in seconds. It bounds the pytest runs only: provisioning the venv and the pip
  installs run outside it, so a slow index cannot turn into a red suite. The pip installs have no limit of their own;
  pip's own socket timeouts bound a network hang. A run past it is red and named.
- Every path must be relative and inside the product root; an absolute or escaping entry is refused by
  name.

**Out of scope, and what reopens it.** A uv or `pyproject.toml` project (the environment is built from a
lock, not from a requirements file) and a `unittest` suite (not run by pytest) keep their own product
tasks. A second product of either shape asking for it is the trigger that reopens the question.

**The type gate can use the same venv** (si#323). `test:typecheck-python` runs mypy with the Python the launcher runs in, or the one
`python:` names. A product whose dependencies are in neither names its file, and mypy runs in a venv of it in simplon's image, by the same rules
as above, `image:` included:

```yaml
types: { command: "test:typecheck-python", with: { requirements: requirements.txt } }
```

The file brings mypy itself (`simplon[typecheck]`, or a version of your own). `requirements:` beside `python:` is refused, since a verdict is about one
installed set. A uv project runs `uv run --directory <dir> mypy` through `toolchain:run`.

**Its tests are in the run's report without a plugin** (si#1368). The kernel asks pytest for a JUnit XML
(`--junit-xml`, which every pytest can write), and the
[report of the run](../test-levels/#one-report-per-run) shows them under `unit`. Where the product's own pytest
configuration already asks for one, the kernel adds none and reads that file. For steps and attachments in the report
the product carries `allure-pytest` in its requirements, points it at a directory (`addopts = --alluredir=...`, relative
to the product root) and declares that directory under `suites: report: merge:`; those results then replace the XML.

### `release`

*Publish the artefacts.* The point where a mistake stops being local: a tag can be deleted but not un-seen, and a
pushed image is somebody else's dependency by the time you notice.

Its commands: [`release`](../coordinates/#release).

**What a product brings itself.** An `artifacts:` entry of the kind the command reads, or an `assets:` section, and - for
`release:tag` - a workflow that a tag actually triggers. Every one of them is **offered** rather than placed, and `release:tag`
is the case that fixed that bar: it is the one `release:` command that reads no product data at all, so it
came closest to being handed to everybody, and it is still not - because it **publishes**, and a
misfire is public and cannot be taken back.

`release:artifact` and `release:asset` are the same act aimed at different readers: a directory in a
registry that a consuming pipeline pulls with its own token, and files on a release page that a person
downloads. Which of the two a product offers is a question about its audience, and about what its
licence lets it hand out - never one the kernel answers for it.

The `release:github-*` commands are one GitHub Release, one command per moment of it: `unpublished` asks, before
anything is built, whether the tag's release is still unfinished (a draft or none - a published one is
never overwritten); `draft` writes the draft with the release notes as its body before the build; `attach` puts the tested
files and their `.sha256` sidecars on that draft after the build; and `publish` makes it public after the image,
once origin carries the tag. A question GitHub did not answer is red in each of them, never read as "no release".

`release:image` is worth reading as a rule rather than a task. It pushes *and then asks the registry
whether the tag is there*, because a push nobody verifies is the same defect as a report nobody reads. It asks before the push,
too: [a version's tag stays](../../how/manifest/#a-versions-tag-stays) on the image it was first pushed with (si#1460).

`release:nuget` had a false green of its own: `dotnet nuget push --skip-duplicate` answers a version that is taken with
exit code 0. Since si#1315 it asks the feed before it pushes, and compares, and since si#1340 it
uploads the package itself and asks again afterwards.

`release:nuget` and `release:conan` are two different answers to one question, and the difference is not
this kernel's taste - it is what GitHub Packages serves. **`release:maven` is the third answer, and it lands on
NuGet's side** (si#329): GitHub does serve a Maven registry, so there is somewhere to publish *to* and a
transport would have been the weaker shape. It follows `release:image`'s rule -
it reads the coordinates back out of the registry - and the reason is specific to this tool: a
`gradle publish` with no `maven-publish` publication configured has **no work to do and does not fail for
it**, so a green publish that uploaded nothing is reachable here.
Its verification has three outcomes rather than two, because a `401` means the token may not look and is not
the same answer as a missing jar.

Since si#344 C.3 it is two commands, as `release:nuget` is: `build:maven-pack` stages `gradle publish` into a file
repository under the entry's `path:`, so the jar exists before the release and a test can consume it, and
`release:maven` uploads exactly those files and then reads them back.

**It also answers the snapshot question itself** (si#330), rather than leaving it to each manifest. A
`-SNAPSHOT` version republishes under one coordinate; a release version is immutable. So a release version
that is *already* in the registry is refused **before a container starts**, because publishing again would
either fail part-way - some modules replaced, some not - or change nothing while reporting success. A
snapshot is never probed, since republishing is its purpose. And the two get different closing sentences: for
a release the read-back proves this run put the artefact there, for a snapshot it proves only that it is
there, because an earlier run may have left it. One sentence covering both claims would be the weaker of the
two.

The gradle task is fixed and not the product's to name: the pack runs
`publishAllPublicationsToSimplonStagingRepository` into a file repository, in every build of the composite
through the init script's `simplonStage` (si#1269), and `release:maven` uploads what was
staged and reads it back. The read-back always runs (si#337). 0.24.0 let the entry name
another one with `task:`, and si#334 measured the cost: `task: publishToMavenLocal` reaches no registry, so
the read-back found nothing and reported a green local publish as a failed release, with a wrong diagnosis.
The key was too wide rather than too weakly checked - this coordinate claims "the jars are in the registry,
and I looked", and a command that does not go there cannot be held to it. So the key is **withdrawn and
refused**, not ignored, because ignoring `task: ":core:publish"` would run a different publication without a
word. A publish that is not a release is the product's own command through `toolchain:run`.

**Java is now published and Python still is not**, which is deliberate and measured. `tasks/profiles.py`
builds four languages; this namespace publishes three of them. GitHub Packages has no Python index at all -
the kinds it serves are npm, RubyGems, Maven, Gradle, NuGet and Docker/Container - so a wheel is Conan's
situation and not NuGet's. And the route this repository itself uses for PyPI is **trusted publishing**, an
OIDC exchange between GitHub Actions and PyPI that no command line can perform: a `release:wheel` would have
to upload with an API token, introducing a long-lived credential where there is currently none in order to
replace a verbatim workflow step. The verbatim step is the right shape there, and this is the reason. NuGet is a registry it has, so `release:nuget`
packs a project and pushes it to `nuget.pkg.github.com`, and `build:nuget-config` and
`build:nuget-restore` are the consuming half. **There is no Conan registry in GitHub Packages at all**,
so `release:conan` is a *transport*: `conan cache save` writes an archive, this moves that archive into
the registry as an ordinary OCI artifact, and `build:conan-cache` pulls the exact tag back for the
product's own `conan cache restore`. No dependency graph is solved remotely and no version range is
resolved - that distinction is spelled out in [Handing a package over](../../what/handing-a-package-over/).

### `deploy`

*Put the artefacts into an environment.* Env-first: the environment is the outer token, before the group.

Its commands: [`deploy`](../coordinates/#deploy).

**And one of them makes the thing `up` and `down` deploy onto** (si#5). `deploy:carrier` reads the
`carriers:` section an environment points at and builds what it names: the machine on Proxmox, then the
Portainer on it. Two tools, each in a pinned container, each doing the half it is good at - Pulumi
describes a goal and keeps state, Ansible describes steps and keeps none.

On a carrier with a `proxy:` it also sets up the shared proxy, through which `up` registers an environment under a name
and `down` frees it again (si#1338, [`proxy:`](../../how/manifest/#proxy---names-instead-of-ports)).

**It is its own command and not a preamble to `deploy up`**, which was decided rather than assumed: two
verbs, two verdicts. A setup that fails says so, instead of taking a deployment down with it - and a
`deploy up` that created a container the first time it ran would be a very large command.

**It sits under `deploy` and not under `support`**, and that took back an earlier decision. Setting a
carrier up needs the environment; `support` is environment-less by taxonomy and `deploy` is already
environment-first. The alternatives on the table were opening `support` to environments, reaching the
environment through a variable, and a seventh group. None was needed.

**`deploy:dev-servers` deploys nothing anywhere** (si#921). It runs a product's dev servers from the source
tree on this host as one group, and it sits under `deploy` because it serves an environment: it refuses
unless the active one's backend is `local` or `dev-servers`, since the servers serve the local tree and the
local data. The same servers declared on the environment are `backend: dev-servers` (si#881, under
"backend: dev-servers" on the manifest page), reached with `deploy <env> up local`.

**One server form** (si#881, decision F6): a product declares its servers once, under the environment's
`servers:`, each by the name that prefixes its output, and a `deploy:dev-servers` command only selects
names from the active environment with `with: { servers: [name, ...] }`, or leaves `servers` out to run
them all:

```yaml
cd:
  environments:
    dev:
      backend: local
      servers:
        backend:
          argv: [uv, run, --project, src/backend, uvicorn, --factory, app.main:create_app,
                 --reload, --reload-dir, src/backend/src, --port, "8000"]
          port: 8000
          env: { DYLD_FALLBACK_LIBRARY_PATH: /opt/homebrew/lib }
        frontend:
          prepare: [sh, -c, "[ node_modules/.package-lock.json -nt package-lock.json ] || exec npm ci"]
          argv: [npm, run, dev]
          cwd: src/frontend
          port: 3000
  deploy:
    tasks:
      dev: { command: deploy:dev-servers }
      dev-backend: { command: deploy:dev-servers, with: { servers: [backend] } }
```

The si#921 form, a whole server mapping under the command's `with: servers:`, is refused when the command
runs, naming the servers it declared and the form that replaces it. A selected name the environment does
not declare is refused naming the ones it does.

- **Per server:** `argv` (required), `cwd` (a relative path under the root, default the root), `port`,
  `env` (the form `toolchain:run` takes: fixed strings, and `pass: [NAME]` for the caller's own value) and
  `prepare`, a command run before any server starts, `ready: { http: <url> }`, a URL that must answer
  200 once the server started (si#934), and `venv: { path: <dir>, requirements: <file> }`, the server's
  own Python venv (si#881, below). A server's `prepare` is not `ci: prepare:` (si#992): the server's runs
  once on this host, in the server's `cwd` and environment, before any server starts, and a non-zero rc
  ends the run; `ci: prepare:` names the commands every derived CI job not on a platform cell runs
  before its leaves. A malformed entry is refused naming the server and
  the key, when the command runs: the manifest still loads, so `help` does not show it. The servers run on
  the host and inherit the caller's whole environment, so `env: { pass: [NAME] }` is accepted for symmetry
  with `toolchain:run` and changes nothing there.
- **In this order:** the retired `with:` mapping, a selection that is not a list of names, the container
  route, a non-local environment, an environment with no `servers:` and a selected name it does not
  declare are refused; every `venv:` is
  built and its requirements installed; every `argv` and `prepare` program is probed, and one that is missing is named with its server (for `uv`, `node`, `npm`
  and `npx`, with the way out: declare the toolchain and run `support install`); every `prepare` runs in
  manifest order, and a non-zero rc stops the run before anything starts; every declared port is freed;
  then the servers start, each in its own process group, with `build/tools/bin` first on its PATH (put
  there after the manifest's `env`, so a `PATH` the manifest sets cannot drop it). A program the system
  cannot start (a missing `#!` interpreter, a file that is neither a binary nor a script) is refused
  naming the server and the program.
- **Ready, not only alive** (si#934): a live process group is not a serving server - uvicorn's `--reload`
  parent outlives a worker that died at import. Once the servers started, each `ready:` URL is knocked on
  until it answers 200, within one kernel budget from the start (`READY_WITHIN_S` in
  `simplon/tasks/devservers.py`, sized above biz-cockpit's first start, which syncs its venv: about 38 s
  measured in PR #929). A server that is not ready by then ends the group with rc 1, naming it
  and what the last knock got. A server without `ready:` is said once to have no readiness check. The
  check runs once: a reload that breaks the worker later is not seen.
- **A server's own venv** (si#881): `venv: { path: env, requirements: requirements.txt }`, both relative
  to the server's `cwd`. The venv is built when it is missing, half-built, or moved or copied with its
  repository (`pyvenv.ensure_venv`, si#717), and the requirements are installed into it with pip whenever
  their content (the file and every `-r`/`-c` include) differs from what the stamp inside the venv
  records. A failed install is pip's rc, with pip's own lines, and nothing starts; the stamp is written
  only after a successful install, so the next run tries again. The venv's `bin/` goes first on the
  server's PATH and `VIRTUAL_ENV` names it, so `argv: [python, wsgi.py]` runs the venv's interpreter.
- **uv brings its own Python:** `uv run` syncs the project's `.venv` and, when the project's Python is not
  on the host, may download a managed CPython into uv's own directory. That is uv's mechanism, chosen with
  the tool; the kernel does not switch it off. The same project's gates in an image do not touch that
  `.venv`: `toolchain:run` points their uv under the build cache (si#933, see `toolchain:run` below).
- **One group:** the first server to end, or a signal to the run, ends the others (SIGTERM to the whole
  process group, then SIGKILL), so a reloader's child does not keep the port. The rc is the ending
  server's (1 if it ended with 0), or 128 plus the signal's number when a signal ended the run: 130 for
  Ctrl-C, 143 for SIGTERM, 129 for SIGHUP, so closing the terminal ends the servers too. The last line
  names who ended the run and how.

**`deploy:compose` brings a stack a suite runs against up and down** (si#1019). One command, two actions bound
with `with:`, so a system suite that needs a compose stack (agile-cockpit's GitLab test lab) needs no product
code and no hand-written workflow. Both ends are members of a gate aggregate (`ci: gate:`, with `cadence:`
beside it for a nightly):

```yaml
cd:
  deploy:
    tasks:
      testlab-up:   { command: deploy:compose, with: { action: up, file: deploy/testlab/compose.yaml } }
      testlab-down: { command: deploy:compose, with: { action: down, file: deploy/testlab/compose.yaml }, after_all: true }
ci:
  test:
    tasks:
      nightly:
        depends_on: [testlab-up, system, report, testlab-down]
        ci: { gate: { label: systemtests }, cadence: nightly, timeout_minutes: 75 }
```

- **`up`** is `docker compose -f <file> up -d --wait --wait-timeout <timeout>` (default 900 s). In the gated
  job it runs like a preparation step: every later member waits for its success, so a stack that did not
  come up skips the suite instead of failing it a second time.
- **`down`** carries `after_all: true` on its command, so it runs last and `if: always()`, after a red suite
  too. It names every container of the stack with its state, prints the last lines of the log of each one
  not running as it should (OOMKilled, exited non-zero, unhealthy, restarting, restarted), and then runs
  `down -v --remove-orphans`. The diagnosis comes before the removal because nothing is left to ask after
  it, and `down` prints it whatever the suite said: it is handed no verdict, and "every container was
  running" is an answer too. A failed `up` prints the same diagnosis.
- **Probed, not assumed:** `docker compose version` must answer first. The kernel image carries the docker
  CLI and no compose plugin, so on the container route the refusal says so and names the venv route.
- **A stack that is not up** is said as such by `down`, and is green: the goal state.

**`deploy:stop`, `deploy:start`, `deploy:version` and `deploy:run` operate a stack Portainer already holds** (si#922), and each refuses an environment whose
backend is not `portainer`. `deploy:stop` and `deploy:start` stop and start it without removing it - where
`deploy:down` removes it. Measured against portainer-ce 2.45.0: Portainer's stop removes the stack's
containers and network (compose `down`) and keeps its definition, its values and its volumes; stopping a
stopped stack and starting a running one are said as "nothing was changed", not as failures.
`deploy:version` prints the version the stack runs, read from the `SIMPLON_VERSION` every `deploy:up` sends,
and refuses a stack that is still deploying, whose last deployment failed, or that carries none.
`deploy:run` is `docker compose run --rm --no-deps`: a one-off command in a new container of one service,
built from the document Portainer deployed and the values Portainer holds - so the image is the running
version's and the environment and mounts are the service's - and removed afterwards. Its `stopped:` names
services that must not be running; while one is, the run is refused with the command that stops it.
biz-cockpit's backup and restore are two bindings:

```yaml
deploy:
  tasks:
    backup:
      command: deploy:run
      with: { service: backend, argv: [python, -m, app.backup, create] }
    restore:          # ./biz-cockpit.sh prod deploy restore <snapshot>
      command: deploy:run
      with: { service: backend, argv: [python, -m, app.backup, restore], cwd: /backups, stopped: [backend] }
    stop:  { command: deploy:stop }
    start: { command: deploy:start }
```

The one-off reproduces what lives in the document: `image`, `environment`, `volumes` (a bind with an
absolute source, a named volume as `<stack>_<name>` or its declared `name:`, a tmpfs), `user`, `working_dir`
and `entrypoint`. It refuses what lives beside it - `env_file:`, `secrets:`, `configs:`, a relative bind
source - and a named volume the carrier does not have, which Docker would otherwise create empty. It joins no
network. Its output is written when it has ended, and a run past `timeout:` (900 s by default) is killed,
removed and red.

**What a product brings itself.** The rollout - unless it deploys to a Portainer, which is the one backend
the kernel ships, because the whole chain under it is the kernel's own. What `up` and `down` add is the
half no product had: *which* version is going out, whether it exists, and - for a server - handing it to
the backend, the product's own where it registered one. A `deploy:` section says whether this is a client application installed into a directory here
or a server brought up on a target, and which `artifacts:` entry the versions are looked up
in. See [`deploy:` in the manifest](../../how/manifest/#deploy---which-version-a-deployment-is-deploying).

Distributing a client application to a *fleet* of machines - an SCCM, an MDM - is out of scope and is not
what these grow into.

### `monitor`

*Watch what runs in an environment.* Env-first, for the same reason: "what is running" is a question about one
environment.

Its commands: [`monitor`](../coordinates/#monitor).

`deploy:up` leaves a **record of what runs** at the target: product, environment, backend, version, when it was started,
and where the product has them the instance and the estate (its name, never its content). It stands as labels on the
containers (`simplon.deployment...`), and for a Portainer stack as the stack's variables (`SIMPLON_DEPLOYMENT_...`), so
every machine reads the same and it goes with the instance.

**`monitor:status`** (si#1015) shows it, with every container and its state, and the name a Portainer environment is
reached under (si#1338). **`monitor:collect-logs`** (si#684) writes
each container's log, both streams in order, to `<container>.log.gz` in `build/logs` or the directory `into:` names. It
first removes the `*.log.gz` files an earlier run left in that directory. The values the instance holds for the
environment's `secret:` names are masked in the logs; a secret the product hands its containers in another way is
not, and after a failed Portainer deployment the command warns where an older value may show.

```yaml
monitor:
  tasks:
    status: { command: "monitor:status" }
    logs:   { command: "monitor:collect-logs", with: { into: build/lab-logs } }
```

| what is there | the answer |
|---|---|
| containers with a record | the record and the containers; rc 0 |
| containers without one: a devcontainer, or a `docker` or Portainer deployment of an older kernel | "running, not recorded"; rc 0 |
| no containers | said by name; rc 0 |
| a backend of the product's own, and no container with the record | a warning: what it started without the record is not seen; rc 0 |
| docker or Portainer did not answer, or a record is damaged | red |
| logs: some could not be read | each named as a warning; rc 0 |
| logs: containers, and not one could be read | red |

**`deploy:down` reads the record too:** in a product with `cd: estates:`, a run that names no estate takes the one the
instance runs.

**What a product brings itself.** Everything else that watches: probes, dashboards, alerts. A product with a backend of
its own puts the record on what it starts, and is then found like the kernel's own backends:

```python
record = instancerecord.current(env, version)            # simplon.adapters.instancerecord
run(["docker", "run", "-d", *instancerecord.label_args(record), image])
clablifecycle.BringUpSpec(..., record=record)            # a containerlab: put into the rendered topology
```

A backend whose containers this machine's docker does not hold offers `instance(env)`, which returns an
`instancerecord.Found`.

### `support`

*Check and set up the host and its tooling.* Not a phase - the group the five stand on.

Its commands: [`support`](../coordinates/#support).

**What a product brings itself.** Nothing, for the commands here the catalogue **places**: every product gets them
without asking, under the words [the list](../coordinates/#support) gives beside each. The placement itself is the catalogue's command tree (`groups.firn`). Each is useful in every product: `support install` touches the machine and reads no
manifest at all; `support completion` writes the product's shell completion out of the command tree every
manifest already has, and a completion that has to be asked for is a completion nobody has; `support sources`
tells a product with no `sources:` so in one line and succeeds. The rest read a section a product may not have
(`nexus:`, `environments:`), and are therefore offered. The commands that prepare a CI runner are the
`runner` shelf below.

`support:toolchain` was offered for a reason of its own until si#550 (si#95): it WRITES the product's own
manifest, and a command that edits the file a product is defined by should be one the product asked for.
si#525 made `toolchains:` a list every product has, so it is placed now. What it writes is a language's
ready-made build, so that a product declares its parameters and receives the rest.

`support:firn-editor` was placed until si#1061, and only a product with a firn project has a use for it. It is
offered now: `support toolchain firn <version>` writes it as `support firn editor`, on a shelf the catalogue
declares with help and no command. By hand it is:

```yaml
support:
  groups:
    firn:
      tasks:
        editor: { command: "support:firn-editor" }
```

A product that had the command and does not place it gets the unknown-command error.

`support:firn-fmt` (si#1317) is the write side of `test:model-format`: it runs `firn fmt` and names the files it
changed, or says there was nothing to format. Both run firn through the same code, with the same `image`, `cwd`,
`network` and `timeout`, so pin the same image in both; the red check names the product's own command for the fix.
firn formats the files of the path dependencies too, and its check reports the same ones, so a run in one project can
change files in another. A file firn cannot parse or resolve stays as it is and makes the run red, while the other
files are written. firn replaces a file it writes: its mode stays, its owner becomes whoever runs the command.
It is offered, not placed, because the firn image is the product's pin, and it sits under `support`
because a derived CI runs what is under `ci: build:`: a job that formats its own checkout would pass the check on a
commit that is not formatted.

```yaml
support:
  groups:
    firn:
      tasks:
        fmt:
          command: support:firn-fmt
          with: { image: "ghcr.io/marcozwyssig/firn:v0.28.1", network: none }
```

`support:firn-regions-move` (si#1351) runs `firn regions move`, which firn has from v0.29.0 on. After a resource is
renamed in the model, `firn gen` writes the new file and keeps the old one, because its protected regions hold
hand-written lines; `build:model` and `test:model-verify` are red until those lines are in the new file and the old one
is gone. The command does both. It takes the parameters of `build:model`, and:

- `pairs`, one `<old>=<new>` for each move, relative to `cwd`. A pair firn refuses changes nothing, and with several
  pairs all are checked before the first is moved.
- `check`, which lists the moves and writes nothing.

```yaml
support:
  groups:
    firn:
      tasks:
        regions-move:
          command: support:firn-regions-move
          with: { image: "ghcr.io/marcozwyssig/firn:v0.29.0", network: none }
```

```
./<product>.sh support firn regions-move --cwd src/app --pairs out/one.py=out/uno.py --check
./<product>.sh support firn regions-move --cwd src/app --pairs out/one.py=out/uno.py
```

| Outcome | It says | rc |
|---|---|---|
| nothing to move | `nothing to move` | 0 |
| moved | `moved <n> region(s) from <old> to <new>` | 0 |
| would move (`check`) | `would move <n> region(s) from <old> to <new>` | 4, simplon's verdict |
| failed | firn's code (E191, E192, E536 to E538, or a model error) with the file, and what the rc means | firn's |

Without `pairs` the command asks `firn verify` which files are kept for their regions: none is "nothing to move", and any
other answer names them and is red (4). It does not guess the new file. firn names no replacement, its report is the
same for a rename and for a deletion beside a new resource, and it takes a wrong pair without a word.

firn moves only a file it has a record of writing, and that record is its cache, `.firn-cache/`, which is not committed.
In a fresh checkout run your `build:model` command once before you rename; without the record the move is refused with
E537 and the lines are moved by hand.

`support:model-show` (`support model show`, si#1333) prints the manifest a start works with as YAML on stdout: the
file, or what firn makes of the product's model
([The manifest as a firn model](../../how/manifest/#the-manifest-as-a-firn-model)). Two commits compare by
redirecting it. With `--hand-on` it writes it to `build/firn/handed/manifest.json` instead, with the commit and the digests
of what it was made from: the workflows the kernel writes call it so for their macOS and Windows jobs (si#1458).

`support:model-migrate` (`support model migrate`, si#1219) replaces `<product>.yaml` with the firn model the product
writes from then on, `src/firn/delivery/<product>.firn`
([From YAML to a firn model](../../how/manifest/#from-yaml-to-a-firn-model)). It is run once per product.

`support:model` (`support manifest model <path>`, si#346) writes the validated manifest as a firn model,
`package product.<product>`, and it writes only after the manifest has loaded: a manifest the kernel
refuses leaves no file, so a model on disk is always one of a manifest that worked - a refused run leaves
the previous model in place, and the rc says whether it is the current one. Only the sections the
kernel reads are modelled; a product's own sections are `ProductData` with their key and nothing else.
firn names take no `-` yet (firn#962 will allow it), so names are mangled - the non-group children get a
`t_`, `e_`, `i_`, `a_`, `s_` or `d_` prefix - and the original is kept in `key`. A product on YAML
that commits the export lists it under `generated:`, so `test generated` fails when the file is not what the command
writes. simplon did so until its manifest became a model itself (si#1345); a product on a model needs no second one.
A product's exported model names four of simplon's M2 packages, `simplon.manifest`, `simplon.pipeline`,
`simplon.catalogue` and `simplon.vocabulary`, and since si#522 the wheel ships those as
package data with `simplon.layout`, the directory template (si#1366), `simplon/m2/simplon/`. Their source stays in this repository's `src/firn/`: firn refuses a
model folder inside its own `simplon` target (E105), so the build copies them, and `test_wheel` holds the
copy to the source byte for byte. `architecture` and `components` describe simplon's own code and do not
ship. `test:manifest-model` (`test manifest-model`, which `support toolchain firn` scaffolds) uses them:
it exports the manifest fresh, stages a firn project of its own below the output root, with the export and
the M2 as a path dependency (or, with `library`, the published `simplon-m2` jar on firn's classpath, si#1272), and runs `firn validate` there in the product's pinned firn image. firn's rc
passes through, and the product's own `firn.toml` is not touched. simplon runs it on itself in `test all`
and in CI. (The wheel's top level is still `simplon` only: `firn*` is excluded since si#378 and `site*`
since si#344 B1, when the website moved to `src/site`, and `test_wheel` holds both.)

`support:docker-preflight` (si#564) asks whether docker answers on this host's **active context** - the
one `docker context inspect` names, honouring `DOCKER_HOST` and `DOCKER_CONTEXT` - instead of assuming
`/var/run/docker.sock`, which Colima, Rancher Desktop, Podman and a rootless daemon do not use. It is red
only when docker does not answer. With `editor: devcontainer` it also asks what VS Code's Dev Containers
extension will see, which is docker without the terminal's `DOCKER_HOST`/`DOCKER_CONTEXT` (a VS Code
started from the Dock inherits no shell export), and names the ways in (si#689): the user setting
`"docker.context"`, which only "Reopen in Container" reads, and for a window opened by URI
(`code --folder-uri vscode-remote://dev-container+<hex>`) an authority that is the hex of
`{"hostPath": ..., "settings": {"context": ...}}` rather than of the bare folder path, which the
extension reads as `default`. It runs no `sudo` and writes no editor setting.
It is offered, not placed: only a product with an editor path or a docker it cannot assume needs it.

`support:disk-guard` (si#1055) makes room before a deploy: when the filesystem docker writes to has less than 15% free,
it prunes dangling images and the build cache, and says how much is free afterwards. It never touches a volume. With a
`nexus:` section in the manifest it names the proxy's cache volume on a disk that stays low, because that one is yours
to clean. The product names its own variables:

```yaml
disk-guard:
  command: "support:disk-guard"
  with: { enabled_env: SHOP_DISK_GUARD, min_free_env: SHOP_DISK_MIN_FREE_PCT }
```

`SHOP_DISK_GUARD=0` switches it off, `SHOP_DISK_MIN_FREE_PCT=25` prunes earlier; a value it cannot read is red. A disk
it could not measure and a prune docker refused are warnings with rc 0, because the work behind it may still succeed;
the command that says no to a full disk is `runner:disk-preflight`. It is offered, not placed.

### `runner`

Its commands: [`runner`](../coordinates/#runner).

*Set up and check a CI host.* A shelf in `support`, not a phase and not a family (si#1194): until then these
were `support:ci-*`. The catalogue declares the group `support runner` with help and no command, a product
that runs CI on its own hosts places the members it needs there, and a `runner:` coordinate placed anywhere
else is refused. None is placed by the catalogue. [Preparing a CI host](../../how/ci-hosts/) is the page
for a host's operator.

`runner:privileges` is offered for a reason of its own (si#92). It reads no section at
all, so by the placement bar it could be placed - and it deliberately is not, because it grants
`NOPASSWD: ALL` and a docker group. A command that changes who may become root on a machine has to be
something a product asked for, not something it received with the kernel. It refuses unless it is run as root, and says so: the privilege it hands out is the one the kernel
needs in order to be allowed to do anything, so it cannot take it from inside a job.

`runner:arm64` is offered for that reason at a third place (si#358). It registers a linux/arm64
emulator, which changes the host kernel for every process on it, so it is a command a person types on a
runner, as root, once. It checks first, against the same `simplon` builder a multi-platform build uses, and
installs only when that builder cannot run arm64: `qemu-user-binfmt` on a VM or bare metal, a boot-time
`binfmt_misc` registration in an LXC container. Any other `systemd-detect-virt` answer is refused by name.

**The three `disk-*` coordinates are one mechanism split across three moments (si#327)**, and the split
is the point rather than an accident of naming. `runner:disk-hygiene` is the one a person runs ONCE on
each runner, as root: it caps container logs, bounds the build cache through the engine's own GC and
installs a daily prune timer. It is offered for `privileges`' reason at a second place - it restarts the
docker engine, which kills every container on the machine, and that is not something anybody wants
appearing in a CLI they did not ask for it in.

The other two run inside a job and need no privilege at all. `runner:disk-preflight` refuses to start
work on a machine that cannot finish it; `runner:disk-cleanup` hands back what jobs left there more than a day
ago, whatever the run decided. They are placed in every product (si#1437), because the workflows that call
them are the kernel's: a generated job has both when its runner kind says the disk survives, and none on a
GitHub-hosted runner, whose machine is destroyed after every job. That is the one place in this catalogue
where the KIND OF MACHINE, not the manifest, decides whether a command ends up in a pipeline.

`runner:docker-preflight` (si#623) is the third in-job half and goes first: it runs a pinned container
from where the kernel uses docker and, on a refusal, names the uid and groups, the socket's uid, gid and
mode, the `--group-add` gids and the way out. The same runner kinds get it, where CI uses docker. Where the
runner kind sets `DELIVERY_DOCKER_BOOTSTRAP` it provisions a docker client before it probes (si#1141), and
leaves daemon access unfixed so a refused socket stays red; the
bootstrap the kind asks for runs in the job's first docker step instead of after a refusal.

## The empty rib

**No rib is empty any more.** `deploy` was until it got `deploy:up` and `deploy:down` (si#235), and `monitor` until it
got `monitor:status` and `monitor:collect-logs` (si#1015). The two that stayed empty longest were the env-first ones,
and that was no accident: a phase about the product's own material never sat empty, a phase about a shared environment
did.

**What is still missing is the expensive half: the provider.** Three products pointing at the same Proxmox or the same
Exoscale account are three products writing the same provider three times, and repetition of that shape is what the
kernel was extracted to remove. `deploy` says *which version* goes out, `monitor` reads back *what runs*; how a machine
or a cloud account is driven is each product's own, except for a Portainer.

Where that half belongs - in the kernel behind an extra, in a separate package, or in the product - is open as
[simplon#5](https://github.com/marcozwyssig/simplon/issues/5).

## The families, and where they land

The other coordinates name no group, so they say what a command **is** without saying when it runs. A
product files each one where it belongs in *its* loop:

### `vcs`

Its commands: [`vcs`](../coordinates/#vcs).

Committing belongs to no phase at all, which is the clearest argument that the second axis has to exist:
had every coordinate been forced to name a group, this family would have been the first thing to break.
The catalogue places them under `support git`.

### `tasks`

Its commands: [`tasks`](../coordinates/#tasks).

The command machinery itself, and host tooling for whoever develops the product rather than a stage of the
loop - which is why the catalogue places them under `support tasks` and not at the top level, where
`tasks` would have claimed a very generic token beside `build` and `test`.

### `toolchain`

Its commands: [`toolchain`](../coordinates/#toolchain).

A pinned image run over the product tree, as the calling user, with named caches (si#95). It is the half
of a build that is the same in every language: Java, C++, .NET and Python differ in which image runs and
which argv it is handed, not in how a container is wired to a source tree.

**A family rather than a placement, and that is load-bearing.** A coordinate opening with a group name may
only be placed under that group, and a toolchain is needed by `build` AND `test` - `ctest`,
`dotnet test` and `gradle test` all belong under the latter. `build:toolchain` would have been unusable
where half its callers live.

**What a product brings itself.** The name of the toolchain and the argv: `toolchain: java` brings the kernel's image for the
language and the settings it needs ([how](../../how/manifest/#a-build-in-a-toolchain-by-name)). `support toolchain
<language>` writes ready-made commands into the manifest, and the product owns them from then on. The image behind the name is
the kernel's and moves with it; `image:` beside the name is the product's own pin.

**Every toolchain is named in `toolchains:`** (si#525), and the host tools among them bring no
commands. `support toolchain <name>` adds the name to that top-level list. For `python`, `java`, `cpp`,
`dotnet` and `firn` it also writes the commands. `claude`, `gh`, `brew`, `uv` and `node` are host tools: they bring a step in
`support install` instead. `firn` brings both: its commands, and three editor gates in `support install`.

- **`claude`:** `support install` installs simplon's plugin default (eight base plugins, plus one LSP
  plugin for each language in the list), and so does the launcher right after it refreshed its deps. A
  product adds to the set or excludes from it in a `claude:` section and never restates it.
  `support claude md` writes `CLAUDE.md` (simplon's central working agreements, then the product's own
  region between two markers, kept byte for byte) and the `enabledPlugins` of `.claude/settings.json`.
  List both under `generated:` and `test generated` holds them.
- **The step's five outcomes, which never read alike:**
  - **off:** `claude` is not in the list, and nothing is said.
  - **skipped, and why:** no `claude` on PATH, CI, or the container route.
  - **nothing missing.**
  - **installed N:** the line says to restart Claude Code.
  - **failed:** the plugin is named.
- **Exit codes:** the launcher never fails a command over a plugin; `support install` is rc 1 on a
  failure.
- **`system packages`** (si#935): the run-time system packages the manifest's `system_packages:` declares,
  right after brew and before oras, so a Mac's brew route has its Homebrew. Not a toolchain: the section alone
  turns it on, and an absent one says nothing. The route is the platform's: brew on macOS (never as root),
  apt on a Linux with `apt-get` and `dpkg-query`; Linuxbrew is never used. An Alpine host is told the
  `apk add` line to run, any other host that there is no way to install them here. A probe (`dpkg-query`,
  `brew list --versions`) decides what is missing, so a host that already has every package says present
  and runs nothing through sudo. A missing apt package is installed with `apt-get update` and
  `apt-get install -y`, through sudo unless already root, and only for names the archive has exactly;
  with neither root nor sudo the line names the command to run as root. A probe that could not be asked
  is "could not ask", red, and installs nothing over it. A broken section fails the command naming it,
  and every other gate still runs.
- **`uv` and `node`** (si#921): the programs `deploy:dev-servers` starts a Python and a JavaScript server
  with, put into the product's own `build/tools/bin` after gh and before the plugins. uv at the version the
  kernel pins, from its GitHub release; Node at the version the manifest's `node: { version: }` declares
  (required with the toolchain: the kernel pins no Node), from nodejs.org, with `npm` and `npx` beside it.
  uv's archive is checked against a digest pinned in the kernel; Node's against the line for it in the
  `SHASUMS256.txt` nodejs.org publishes beside the release, fetched at run time, because the version is the
  product's and the kernel cannot pin a digest for it. Each says present (the pinned or
  declared version is already there), installed, skipped (the container route, CI) or failed. A broken
  `node:` section fails the command naming it, says Node was skipped, and every other gate still runs.
- **`firn`: the editor** (si#900). `support install` requires VS Code, unless the host says it has none
  (`--firn-editor none`, below), and provisions the firn extension,
  its language server and a workspace for the firn release the
  manifest's commands run (the one tag of `ghcr.io/marcozwyssig/firn`; none or several is a diagnosis
  naming the commands). Three gates, in this order, each in its own words, every one attempted:
  - **firn extension:** `zwyssig.firn` at the pinned version, installed from the release's checked
    `.vsix` through `code`; with no `code` on PATH the gate says there is no way to install it here and
    fails, on every run, until VS Code is there or the host says it has none.
  - **firn runtime:** `--firn-runtime local` (the release's checked binary for this host, under
    `build/tools/bin`) or `docker` (a stdio wrapper, `build/tools/bin/firn-docker`, that runs the pinned
    image the manifest names, digest included, over the tree mounted at its own host path). A flag is remembered per host in
    `${XDG_CONFIG_HOME:-~/.config}/simplon/firn-runtime`; without a flag or a stored value the default is
    `local` when the release ships a binary for this host, else `docker`. Every run names the runtime and
    its source (`flag`, `stored`, or `default (<why>)`). A release that cannot be read, with nothing
    stored, fails the gate: it never falls to `docker`.
  - **firn workspace:** `<product>.code-workspace` at the product root, one folder per project in
    `firn-workspace.toml` (else the folder each model command runs in), `firn.binary` pointing at the
    runtime. Each folder is named by its path below what the projects share, and the search leaves its
    `build/` out. Written per host, so it must be git-ignored; when it is not, the gate fails and names the
    line to add (or, for a tracked file, the `git rm --cached` to run). Not written when the runtime gate
    left no binary, and the run says so, nor on `docker` when a project lies outside the product root,
    which the container cannot see.
  - **With Java functions** (si#930, firn v0.21.0 on): when a project's `firn.toml` names a
    `[java] registry` and switches `javamodel` on, one window's server has to hold every project's
    functions, so the editor runs the product binary of an aggregate project, `editor/` (firn docs/05
    section 7). `support:firn-editor` (`support firn editor`, where the product places it) writes its four files (`firn.toml`, `build.gradle.kts`,
    `settings.gradle.kts`, `.gitignore`), rendered by the product's pinned firn from
    `firn-workspace.toml` and each listed `firn.toml`; the product commits them and lists `"editor",` in
    `firn-workspace.toml`, and `--check` (or a `generated:` entry) reports drift. `build:editor-binary`
    (`support toolchain firn-binary` places it as `build editor`) runs `firn projects run binary --only
    editor` in firn-builder: the aggregate natively, the projects it depends on only as jars (si#1262). An
    image older than firn-builder v0.27.1 has no `--only` and is refused by name before anything runs, and
    so is an image whose tag does not read as `firn-builder:vX.Y.Z` (a digest alone, another repository,
    `latest`), since whether it carries `--only` cannot be told; a workspace that does not list `editor`
    is firn's own E535, which the build names. **On a Mac with Apple silicon** the build runs on the Mac itself (si#1485), since
    the image's binary is a Linux one: it needs firn-builder v0.29.0 or later, a JDK with native-image named by `GRAALVM_HOME`, Xcode's
    command line tools, Gradle and docker, and names all that is missing in one run. A Mac with an Intel chip and Windows have no
    build, and in the kernel's container on a Mac `DELIVERY_ROUTE=venv` is the way. The runtime gate is then skipped, `--firn-runtime` is
    ignored with a line saying so, and the workspace names `editor/build/firn/firn` and its `lsp.args` at
    once; it stays failed, naming the build, until the binary is there. It also fails, each naming the way
    out, for a `firn.toml` that cannot be read, no `firn-workspace.toml`, a firn pin older than v0.21.0, a
    firn-builder pin older than v0.27.1 (the floor the build holds it to), a workspace that does not list
    `editor`, a registry project without a `build.gradle.kts`, and a project folder whose
    `.vscode/settings.json` sets `firn.binary` or `firn.argumentFile`. On a host other than Linux it says
    there is no way to build the binary there yet.
  - **A host without VS Code** (si#924): `--firn-editor none` says so once and is remembered per host in
    `${XDG_CONFIG_HOME:-~/.config}/simplon/firn-editor`; `--firn-editor code` (the default) takes it back.
    The extension and the workspace are then skipped, each naming that file, and the runtime gate runs as
    chosen, so another editor (neovim, say) finds the language server under `build/tools/bin`. Every run
    names the editor and its source (`flag`, `stored` or `default`). With Java functions the runtime gate is
    skipped too, so nothing is left to run: the exit code is 0 and the last firn line warns that nothing was
    checked or installed. A `firn.toml` that cannot be read still fails the workspace gate, because which
    binary an editor needs could not be told.
  The release is read once per run; without a token, without access, or without the asset, the gate
  says which.
- **The container route provisions nothing** (si#710). Inside the kernel container `support install`
  skips brew, the system packages, gh, the gh extensions, uv, Node, the plugins and the firn editor gates, each with one line saying to
  run it on the venv route, and the skip is rc 0. Before si#710 the gates saw the image's own gh and
  installed into the throwaway container. In CI the firn editor gates are skipped the same way, and a
  `--firn-runtime` or `--firn-editor` given there, or without `firn` declared, is said to be ignored and is
  not stored.

**And it writes every one of them under `build`** (si#111), including `unit` and `analyse`, which the
si#95 design's own command table had put at `test unit` and `test analyse`. The split the kernel keeps is
not build-versus-test by subject matter but **rc versus verdict**: a `toolchain:run` command runs a
pinned image over the tree and hands back the container's exit code, and that is all it does, while a
gate under `test` turns one of those commands into a verdict with a setup marker and an archive
([Test levels](../test-levels/#a-suite-may-name-a-command-in-your-own-tree)). Filing the bare `ctest` at
`test unit` would stand a number with no verdict beside a verdict under one group, and the number is
exactly the one that reports last week's binaries as a full green suite. `toolchain:run` remains a
family for the reason above and not for this one: a product may file it anywhere it needs, and the C++
use case files the very same coordinate under `deploy up` to run the binary it compiled.

**One profile places a command under `test`, and the exception is measured rather than waived**
(si#371). `support toolchain firn <version>` writes `firn validate` as `test model` and `firn gen` as
`build model`. The argument above is about a number that can describe something older than the tree:
`ctest` runs the binaries the last build left behind. `firn validate` reads the model files as they stand,
with no build step between, so its exit code is the verdict about the tree - the same shape as
`test typecheck-python`, which runs mypy over the source and stands under `test` for that reason. firn's
codes are 0 clean, 1 model wrong, 2 usage, 3 no project and 70 internal, and `toolchain:run` hands every
one back unchanged, so "no project" can never read as "clean".

**`cwd:` starts a command below the mount** (si#371). firn reads `firn.toml` from the directory it starts
in and takes no project option, so a firn project whose `firn.toml` is in `src/` needs `cwd: src` on both
commands. The tree stays mounted whole; only the working directory moves. A value that is absolute or
climbs out with `..` is refused by the same gate `layout: build_root:` uses.

**One of the scaffolded commands writes an API contract** (si#240). The `python` and `java` profiles
carry a `spec` command that exports the product's OpenAPI document into a file it commits - because an
API contract is a *build* output like any other generated file, and the group its one real consumer
already placed it in.

The two languages cost different things, and the table says which:

| | Python | Java |
|---|---|---|
| what runs | `app.openapi()` on the app object, in memory | the product's `springdoc-openapi` Gradle plugin |
| the product supplies | the app, spelled the way uvicorn spells it, and where the file goes | the plugin, and its own `openApi { }` block |
| network | `none` - the export never starts a server | needed; the plugin starts the application and stops it again |
| without the prerequisite | `ModuleNotFoundError`, rc 1, no file written | `Task 'generateOpenApiDocs' not found`, BUILD FAILED, rc 1 |

Both were measured on 2026-09-14 against real trees rather than read off a manual, and the last row is
the one that decided the Java line was worth writing at all: the slot beside it stays empty because
`gradle check -x test` runs nothing and reports success, and a command that cannot go red is worse than
a missing one.

**And then the contract is a file that can go stale, which is the other half.** An exported document
committed beside the code carries the same fact twice, so it goes in the manifest's `generated:` section
and `test:generated` rules on it - the same gate, the same six lines, for a contract as for a shell
completion. That half is not a profile entry and not a language's: see
[`generated:`](../../how/manifest/#generated---the-files-that-must-be-what-their-command-produces).

**Read the exit code against 0, never against 1.** The kernel returns what the container returned and
interprets nothing, and the tools disagree about what failure is worth: a failing `ctest` run exits **8**,
`dotnet format --verify-no-changes` exits **2** on a formatting fault, `gradle test` and `mypy` exit 1.
A CI step or a gate that compares to `1` reads two of those four as a pass.

**What a command declares is what the impl takes.** The `with:` block's keys - `image`, `workdir`,
`argv`, `env`, `caches` - are the body's parameters one for one, because that is how the loader binds a
`with:` block at all (si#105). Pin every one a command uses: an unpinned parameter is rendered as a real
option, so a command that leaves `env:` out grows a real `--env` - and no profile pins `env:` or
`caches:`, so a scaffolded command carries both until the product writes them. A value typed into one of
those is refused by the same gate that reads the manifest, naming the command, rather than crashing
inside the body. What the caller types after the command name is APPENDED to the manifest's argv, and an
empty tail changes the line by not one byte.

**uv in an image keeps its own environment: `UV_PROJECT_ENVIRONMENT` (si#933).** Every container
`toolchain:run` starts gets `UV_PROJECT_ENVIRONMENT=<workdir>/<output>/cache/venv/<command>`, the command's
words joined by `-`: `test backend` runs its uv in `/work/build/cache/venv/test-backend`. Without it uv
uses the project's `.venv`, and so does a host dev server (`deploy:dev-servers`). The image's interpreter is
not the host's, so each found the other's environment "linked to non-existent Python interpreter" and
rebuilt it, on every run. Where uv does not run, the variable changes nothing.

- **One per command, not one per product.** An absolute value is taken as is, so one shared path puts
  every `--project` tree in one venv. Measured with uv 0.13.13: `uv sync --project b` then uninstalls a's
  packages, and two projects pinning one package differently swap it on every `uv run`. A relative value
  is no way out: uv resolves it against the project root, back in the source tree.
- **The manifest's value wins.** Set `UV_PROJECT_ENVIRONMENT` in `env:` to share one venv between commands
  of one project, or to give each project its own when one command runs two of them in one container,
  which the per-command default does not separate.
- **A gate and the typed command share one venv:** the launcher word is not part of the name.
- **`test:image` sets no such default.** It runs the product's own image, whose environment is part of
  what is under test, and it mounts no tree and hands over no `HOME` to put one under. A smoke run that
  needs one says so in its `env:`.

**A path in the tree over a path in the container: `mounts:` (si#511).** npm, and every tool like it,
fetches platform-specific packages for the machine it runs on. So a `node_modules` installed on a macOS
host has no musl bindings, and a gate in an Alpine image cannot pass. The fix is a tree-local directory
over the container's copy:

```yaml
with:
  image: node:24-alpine
  argv: [sh, -c, "npm ci && npm test"]
  mounts: ["build/cache/node_modules-linux:/work/src/frontend/node_modules"]
```

- **Form.** Each entry is `<path under the tree>:<absolute path in the container>`, optionally followed by
  `:ro`. A source that is absolute, climbs, or reaches outside the tree through a symlink is refused. So
  is a target that is the tree mount itself or above it, and two entries on one target.
- **The kernel creates both ends first, as you.** docker creates a missing mount point itself, owned by
  root. Measured with `--user 4242:4242`: the container's write then fails with `Permission denied`, and an
  empty root-owned directory stays in the tree. So before the run the kernel makes the source, and the
  target's place in the tree when the target lies inside it. It refuses instead, having made nothing, when
  a path is a file or belongs to another uid.
- **Not a cache.** `rm -rf build`, a fresh checkout and every CI job take a mount under the tree with
  them. A cache that outlives the tree is `caches:`'s `dir:` form, below.
- **From Python.** A product that calls `docker_argv` itself passes `Toolchain(..., mounts=[Mount(source,
  target)])` and calls `toolchain.prepare_mounts(cfg, root, where)` before the run. That function returns
  the refusal, or `""` once both ends exist. `simplon.adapters.hostpath.mount_argv` spells one translated
  `-v` for anything else.

**Load packages through the network's server** (si#1054): on a machine that names one, npm, Maven, Gradle and NuGet do, and the manifest says
nothing about it ([how](../../how/manifest/#npm-maven-gradle-and-nuget-through-the-server)).

**Run only what has to run: `inputs:`, `prepare:` and `tools:` (si#672).**

```yaml
test-frontend:
  command: "toolchain:run"
  produces: { out: frontend-report }        # an artifact with a `path:`
  with:
    image: node:24-bookworm
    argv: [npm, run, test]
    inputs: [src/frontend]                  # nothing runs while this is as it was at the last green run
    prepare: { argv: [npm, ci], inputs: [package-lock.json], makes: [node_modules] }
    tools: [npm, git]                       # refused by name when the image has no such program
```

- **`inputs:`** are files and directories. After a green run the kernel keeps a digest of their content, the image and the line
  under `up-to-date/` in the output directory. With the same digest and the output still there the command says *"up to date, nothing was run"*
  and is green. It needs a declared output. The kernel does not see that a variable from `env: pass:` has another value, or that somebody
  edited the output; remove the output to run again. A symbolic link counts with what it leads to; one to a directory outside of the
  product is refused by name, and so is one to what is built here, unless the link itself is the input.
- **`prepare:`** runs its line first, in the same container settings, when its inputs changed or what it `makes:` is gone. Several commands
  with the same `makes:` share it, and one process at a time makes it.
- **In a job that can publish nothing is skipped**: what is published there is built there.
- **A declared output that is not there after a green run is red**, in every run. "Not there" is all the kernel sees: a green command that wrote
  nothing passes when the file of an earlier run is still there, and that counts as made from the new inputs. A tool that finds nothing to do, as
  Gradle does, looks the same.
- **An image named by its `local:` name that is not on this machine** is refused with the command that builds it.

**A cache that outlives the tree: `caches:` (si#95, si#865).** Each entry is one of two forms:

```yaml
with:
  env: { GRADLE_USER_HOME: /cache/gradle }
  caches: [{ dir: gradle, path: /cache/gradle }]
```

- **`dir:`, a host directory made as you.** It lives at `<cache root>/<product>/<dir>-<instance>`, outside
  the tree, so `clean`, a fresh checkout and actions/checkout leave it alone. The cache root is
  `DELIVERY_DIR_CACHE`, else `$RUNNER_TOOL_CACHE/simplon/caches` on a CI runner, else
  `${XDG_CACHE_HOME:-~/.cache}/simplon/caches`. The kernel makes the directory before the run, as you, and
  refuses before the run when it cannot be made or another uid owns it. The refusal names the directory
  and the repair. The check is shallow: the directory's own owner, not every file in it. The name is one
  plain directory name: no `/`, `\`, `:`, `.` or `..`.
- **`volume:`, a named docker volume** `<product>-<volume>-<instance>`. Docker creates it with the owner of
  the mount point in the image, root when the image has no such directory. A container run as you then
  cannot write into it: `touch: /cache/gradle/x: Permission denied`, measured with `--user 1000:1000`
  (si#865). It works only when the image makes that path writable itself.
- **Exactly one of the two per entry**, and `path:` always.
- **`test:image` takes the same key (si#866)**, parsed, made and named by the same code, so an image
  under test keeps a warm cache too. The `dir:` directory is made as you, which is the uid the image runs
  as while `user:` stays true; under `user: false` the image's own `USER` must be root or you to write it.
- **On the container route** the launcher mounts the cache root into the kernel's container at
  `/cache/dirs` and tells the kernel both sides, the way it does for the tree. A cache root that cannot be
  mounted is one warning. A `dir:` cache is then refused by name before its command runs.
- **From Python.** A product that calls `docker_argv` itself passes `CacheDir(dir, path)` in `caches=` and
  calls `toolchain.prepare_caches(cfg, product, instance, where)` before the run. It answers the checked
  paths and the refusal; pass the paths to `docker_argv` as `cache_dirs=`.
- **A shared cache root must be sticky or writable by its owner alone.** Otherwise another user could swap
  a checked directory for a link before the mount, so the run is refused and the message names the
  `chmod`. Below the root, the kernel makes `<product>` and the entry mode 0700 and refuses a link there.

## Where to go next

The six groups are the top level of every manifest, so [The manifest](../../how/manifest/) is the next chapter
to read: the tree, the group lock, and the product data sections each of the commands above reads.

For what this looks like on a real product, the [command reference](../commands/) is simplon's
own, generated from the assembled application on every build - and worth reading for what is *not* in
it. There is no `deploy` and no `monitor` in that reference at all, because a group with no command anywhere
under it does not render, and simplon neither deploys nor watches anything of its own - it OFFERS the
deploy commands without placing them. The emptiness is visible from the other side there.
