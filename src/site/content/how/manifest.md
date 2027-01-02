---
title: "The manifest"
weight: 4
aliases:
  - "/building/manifest/"
---

## The file, at a glance

A **command** is what is on offer: a body with a name, from the kernel's catalogue or under this file's own `commands:`. A
**task** is what a product makes of one: a name in a group, with the values for it. What a person types is a task.

```yaml
commands:
  greet: { impl: "myctl.hello:greet", help: "Say hello." }   # the command: what it does
ci:
  test:
    tasks:
      hello: { command: greet, with: { name: world } }       # the task: `./myctl.sh test hello`
```

The whole top level of a manifest, and where each part is explained:

```yaml
product: myctl            # the product's name
words: 2                  # which words the file is written in
commands:                 # the BODIES, each a module:function, declared once
ci:                       # the COMMAND TREE's integration half - build, test, release
cd:                       # the delivery half - deploy, monitor - and the environments they run in
support:                  # host preflight and tooling, beside the loop rather than in it
website:                  # ... and any other product data section a catalogue task reads
```

| what you want to do | where |
|---|---|
| add a task, or a sub-group | [The command tree](#the-command-tree) |
| point a task at a command | [`command:`, and what the task adds](#command-and-what-the-task-adds) |
| place the same body twice with different values | [Pinning values with `with:`](#pinning-values-with-with) |
| rename or re-help a task the catalogue placed | [Refining a platform task](#refining-a-platform-task-and-replacing-one) |
| make one task run several others | [Aggregates: `depends_on`](#aggregates-depends_on) |
| run steps side by side | [`parallel`](#parallel-the-one-key-that-suspends-list-order) |
| declare the environments a product deploys to | [Environments](#environments) |
| give a catalogue command its values | [Product data sections](#product-data-sections) |
| find out whether a name is already taken | [The names the kernel has claimed](#the-names-the-kernel-has-claimed) |
| write the manifest as a firn model instead of YAML | [The manifest as a firn model](#the-manifest-as-a-firn-model) |
| replace the YAML with a firn model | [From YAML to a firn model](#from-yaml-to-a-firn-model) |
| migrate a manifest or a model that does not say `words: 2` | [The words](#the-words-and-the-line-that-names-them) |
| move an old flat manifest onto the tree | [The flat form](#the-flat-form-and-how-to-leave-it) |

Two rules hold everywhere below, and most load errors are one of them: **a task never writes
`impl:`** - it names a `command:` and the body is declared once - and **the platform owns which groups
exist**, so a product adds to a group and never rewrites its `help:` or its `env_first:`.

---

One YAML file per product. It declares which tasks a product has, what they run, what they are called and
which of them take an environment - and the CLI is assembled from it, so there is no second place where
any of that is also true. The program's own help lists the tasks under the heading "Commands": that is the ordinary word for what
a person types, and every command-line program says it so.

## The words, and the line that names them

Until 0.99.0 the two words were used the other way round (si#1422):

| where | until 0.99.0 | since 0.100.0 |
|---|---|---|
| at the top level, the bodies | `tasks:` | `commands:` |
| in a group, what a person can type | `commands:` | `tasks:` |
| on such an entry, what it runs | `task:` | `command:` |

Five commands of the catalogue got another name with it. The family `docs:` is gone, and an entry that still says one of
these is refused with the new name:

| until 0.99.0 | since 0.100.0 | may stand under |
|---|---|---|
| `docs:site` | `build:site` | `ci: build:` |
| `docs:reference` | `build:cli-reference` | `ci: build:` |
| `docs:acceptance` | `build:acceptance-page` | `ci: build:` |
| `docs:render` | `build:documents` | `ci: build:` |
| `docs:workflows-census` | `support:workflows-census` | `support:` |

And 0.101.0 gave the suites their own word, because a gate holds criteria and runs nothing, and made one command of the two
that run pytest (si#450):

| until 0.100.0 | since 0.101.0 |
|---|---|
| `test:gate` | `test:suite` |
| `test:unit` | `test:suite`, with `level: unit` and `type: functional` |
| `suites: gates:` | `suites: runs:` |

Since then every test says its [level and its type](../../with-what/test-levels/#level-and-type), and a manifest with one that
does not is refused. The migration writes the level where the name of the test says it (`system`, `acceptance-ui`), and
prints a list of what a person has to write. Until that is written every command is refused with the same list, also the
ones the migration prints, so do it first.

The `command:` of a suite, of a workflow step and `logs_command:` are the words a person types, and did not change.

**`words: 2` says that a file is written in these words**, directly below `product:`. A file without it is refused, and the
message names the command that migrates it. The old and the new words are the same ones at other places, so without the
line an old file could be read as another manifest. A firn model has no such line: the template writes it.

**After a new pin, first run `./<product>.sh support launchers`.** It installs the new version, refuses the manifest and prints the
line to copy, `simplon manifest migrate`, for the venv and for the container. Run before that, the venv still holds the old
simplon, which finds nothing to migrate and ends with 0. With a `requirements.lock` it is the only command that runs until the
lock is written again, which it does itself once the manifest is accepted. The migration rewrites a manifest in place, and it works on one
that is refused:

- **YAML**: the words and names of these tables, the new line and the levels change, and nothing else: comments, order, quotes and line endings stay. An
  older form (`groups:`, `images:`) is brought up in the same run.
- **a firn model**: the words change in every file below `src/firn/delivery/`, and firn has to prove it first. The old model, read
  with the metamodel of the release it was written for, and the new one have to say the same, or nothing is written. So this needs docker, and the
  container route needs the host's docker socket, as the printed command has it.

The names are changed in the same run, also in a manifest that says `words: 2` already. **A task that stands in another
group than its new name allows is named and not moved**, because the words a person types would change with it: `support
site` would be `build site`. Two ways out, and until one is taken every command is
refused, with the same text:

- move it by hand, and change it wherever it is typed or named. Under `ci: build:` it then runs in every derived CI run, unless
  the task says `unattended: false`;
- leave it where it is, and let it run a command of the manifest's own with the kernel's body, as the message writes it:
  `commands: site: { impl: "simplon.tasks.site:build", ... }`. The typed word and the CI stay as they are. The token for the
  packages a site includes is derived for `build:site` alone, so there the task says `token: github` and `token_reads: [packages]`.

**A CLI module that `support tasks generate` wrote** imports each command by the name of its class, and the CLI imports the module, so
with an old name no command would start. The migration changes the five names in it, says so, and prints the
`support tasks generate` to run for the rest of the file. Other Python of the product it only names.

What it cannot judge it leaves as it is and says why, and run again it changes nothing. It also names, for a look by hand, or with the command that writes it
where the file says it is generated:

- every workflow, script and page that types a task which stands in the wrong group: it fails after the move, and nothing says so
  before;
- comments of a YAML manifest that say an old key or an old name;
- the product's own Python and firn files that say a class or a coordinate that changed. Where one says `Task` or `Command` of
  `simplon.pipeline`, both names are still there and mean the other thing;
- Python that reads `tasks`, `commands` or `task` out of a manifest, with `manifest_data()`, with a YAML reader of its own, or in a
  file that names the manifest: it gets the other list, or nothing, and no error. A file that is only handed the data by another
  one is not found;
- every other YAML file with a top-level `product:` and no `words:`, a template for new products for one.

**From a release before 0.99.0**, a product with a firn model first moves to 0.99.0. A YAML manifest can come from any release.

## The manifest as a firn model

A product can write its manifest as a firn model instead of the YAML file (si#1333). The model is every `.firn`
file below `src/firn/delivery/`; `<product>.sh` then marks the product's root. **A product has one of the two:** with
the YAML file and a model in one checkout every command is refused, and the message names both.

Nothing generated is committed. Each run starts firn's docker image once, hands it the model together with the
metamodel and the template this kernel ships, and works with the YAML it gets back; the commands a plan starts take
the result of their run. So every command needs docker, `help` included, and the first one on a machine needs the
network for the image. `support model show` prints the manifest, to read it or to compare two commits. A product on
YAML starts no firn.

**The firn version is the kernel's.** A product that needs another one names it in `src/firn/delivery/firn.pin`,
one line with a tag or a digest. Blank lines and `#` comments may stand around it, and a reference without a version, or
with `latest`, is refused.

| the start says | what to do |
|---|---|
| docker is missing | install it; on a CI runner `DELIVERY_DOCKER_BOOTSTRAP=1` lets the kernel bring it |
| docker is installed but not running | start it |
| the registry refused the pull | give the repository read access to the package, or log in |
| the image does not exist | correct `src/firn/delivery/firn.pin`, or delete it for the kernel's own |
| the image is not on this machine and its registry is not reachable | start once with the network; later starts work without it |
| the model is at its old place, `delivery/model/` | move it as the message says; it was read there before 0.85.0 (si#1365) |
| the model is wrong | firn's own message follows, with the file and the line in the checkout |
| firn gave no answer in time | the container was stopped; start again |
| the file is not the manifest this run began with | start the command again |
| the manifest another job made is missing, or was made from another commit, model, simplon or firn | run the job it names again, and this one after it |
| firn accepts the model and says something, a warning above all | nothing has to be done for this run: the text is on stderr, once per run, and no exit code changes (si#1346) |

A start that fails is an error, and no earlier result is used in its place. A model changed while a run is going on
does not change that run: it keeps the manifest it began with.

**On GitHub's macOS and Windows** (si#1458) the firn image cannot run. In the workflows the kernel writes, a Linux job of
the same run, `delivery-model`, makes the manifest and hands it on, and each job with such a machine takes it before its
first command: a `ci: platforms:` cell, an aggregate on `github-macos-arm64` or `github-windows-x64`, in a file of its own or
in release.yml, a release per platform, and a job of your own under `workflows:`. The file carries the commit and the digests of
the model and of simplon's metamodel, and the firn version. Every start in that job compares its checksum with the one the Linux job
gave, and each of the others with its own checkout. One that differs or is missing is an error, and firn is not started
instead. You write nothing for it. A job of yours that says `checkout: false` cannot take it and is refused when the workflows
are written. A product on YAML gets no such job.

**The model is a firn project of its own** (si#1365), so it can use another firn version than the product's other
models. `firn.toml` beside it is for firn's editor, and for `firn fmt` or `firn validate` by hand; no start reads it,
and `support model migrate` writes it. It is committed and does not change with the kernel. What it depends on, the
metamodel, is the kernel's: every start puts it below `build/firn/delivery/`, which git ignores. In a fresh checkout,
and after a `clean`, the editor therefore says that this dependency has no `firn.toml` until one command has run.

**Beside another firn model.** A `firn.toml` at the repository root names in `model` the folders of its own models, for
example `src/firn/other`. A list that covers all of `src/firn` covers the delivery model too, and firn then refuses the
root project with `cannot resolve 'simplon.manifest.Product'` in `src/firn/delivery/`, because that project does not
have the metamodel. The product's commands still start. Name the folders one by one.

## The command tree

Groups are slots in the CI/CD loop; commands are the members of a group. The kernel's catalogue owns
which groups exist - `build`, `test` and `release` under `ci:`, `deploy` and `monitor` under `cd:`, and
`support` on its own - and a product fills them:

```yaml
product: myctl
words: 2

ci:
  build:
    tasks:
      wheel: { command: "pkg:wheel", help: "Build the wheel." }
support:
  groups:
    git:
      tasks:
        commit: { command: "vcs:commit" }
```

`ci` and `cd` are **areas**, not groups: they say which half of the loop a phase belongs to, and they never
appear on the command line. The command above is `myctl build wheel`, exactly as it would be without them.

A group node a product writes has four keys: `help`, `env_first`, `groups` and `commands`. A fifth,
`transparent`, is the catalogue's alone - it is what makes `ci` and `cd` areas - and a product that writes
it is refused. Members live under
`tasks:` rather than directly on the node, and that is not tidiness - without it `help:` would be a
group attribute in one place and a command called "help" in another.

**The platform owns the group shape.** A product may *add* commands and sub-groups to a group it
inherits. It may not rewrite that group's `help:` or its `env_first:`. Both are statements about what
the group *is*, and `env_first` in particular is load-bearing: a product quietly turning it off would
ungate every command underneath it. The group lock is not a check layered over the merge - it is the
merge. There is one tree, so there is no second way to bring a group into existence.

**A group you name is a promise.** Declare a group in your own tree and leave it without a single
command anywhere in its subtree, and the manifest fails to load, naming the group. A group only the
*catalogue* offers, that your tree never mentions, is simply dropped from the assembled CLI - see [the
rule](../../with-what/rules/#a-group-with-no-commands-does-not-appear) and why both halves are needed.

## `command:`, and what the task adds

Every task is an **instance** of a command: the command carries the body, the task carries the name, the
group and the values pinned for this placement. That model, its five refusals and the two name spaces the
colon tells apart are [a chapter of their own](../task-and-command/); what follows is only what the
*manifest file* looks like once you have it.

```yaml
commands:
  wheel:
    impl: "orchestrator.cli:build_wheel"
    help: "Build the wheel."

ci:
  build:
    tasks:
      wheel: { command: "wheel" }
```

A task never writes `impl:` itself. A bare `command:` value names a command this manifest declares; one with
a colon names a catalogue coordinate, whose body lives in the kernel.

## Pinning values with `with:`

The same body, placed twice, with different data:

```yaml
ci:
  test:
    tasks:
      price:       { command: "test:suite", level: unit, type: functional, with: { name: "price" }, help: "The price rules." }
      shop-system: { command: "test:suite", level: system, type: functional, with: { name: "lab" }, help: "The shop in the lab." }
```

A pinned parameter is removed from the generated signature and supplied at call time, so it is absent
from the command line entirely: `myctl test price --name lab` is not a command.

A pinned value keeps the type YAML gave it, and nothing converts it on the way to the body. Where the
body declares a parameter `str`, `bool`, `int` or `float`, a value of another type is refused when the
manifest is loaded, before any command runs. The usual case is an unquoted `true` or a number for a `str`
parameter: `with: { bootstrap: true }` is refused, and `with: { bootstrap: "true" }` loads (si#578).
Where the body takes a list, a single value is refused too: `with: { extra: "x.db" }` on `deploy:run` was read
letter by letter, and the message names the form that works, `extra: [x.db]` (si#1347).

`params:` is the other half, and it is strictly about **presentation**: help text, the short flag, the
metavar, the order the declarations render in. The signature - name, type, default - is read off the
body. Declaring the type in YAML as well would state it twice and let the two drift, which is the exact
failure `impl:` on a command already has.

```yaml
prune-branches:
  command: "vcs:prune-branches"
  params:
    dry_run: { help: "preview only", short: "-n" }
    remote:  { help: "also delete merged branches on origin" }
```

### A value the manifest must not spell: `test:denylist`

A `with:` value may be a list or a mapping as well as a scalar, and `test:denylist` takes three of
them. It fails when a tracked file, or a tracked path, names a word the product has ruled out:

```yaml
ci:
  test:
    tasks:
      denylist:
        command: "test:denylist"
        with:
          needles: [["ac", "me"]]     # looks for "acme", case-insensitive
          ceiling: 120                # occurrences still tolerated; the default is 0
          exclude:
            - { path: src/generated/, reason: "written by the upstream generator; goes with its next bump" }
```

- `needles` - each one a string, or a list of pieces joined with nothing. The manifest is a tracked file
  too, so a word spelt out here would trip the check it configures; the pieces do not. The run never
  prints a needle: it counts them, and every path it prints has each match masked with `*`. Matches of
  one needle are counted without overlap; the counts of several needles are summed.
- `allow` - what a needle does not count. A needle may be a mapping, `{ needle, allow }`, where `allow` is a
  regular expression (a string or pieces: it spells the word too). An occurrence that lies whole inside a
  match is allowed, and the run says how many were. **The pattern is case-sensitive although the needle is
  not**; `(?i:...)` around the word gives it any case. Ruling out "acme" in prose while identifiers such as
  `acmeName` and `AcmeNamespace` stay:

  ```yaml
  needles:
    - needle: ["ac", "me"]
      allow: ["[A-Za-z](?i:ac", "me)|(?i:ac", "me)[A-Z_]"]
  ```

  Without the `(?i:...)`, `[A-Za-z]acme|acme[A-Z_]` leaves `AcmeNamespace` counted. On firn's tree
  (commit a5a88c6, 2026-12-22, its own word in this pattern) the form above allowed 454 of 1180 occurrences
  and left 726, all of them the bare word; without `(?i:...)` it allowed 59. If the whole pattern ignored
  case, `[A-Z_]` would allow "acmes" in a sentence as well. A pattern that allows nothing is green. One that
  has not finished after 60 seconds is stopped and is red, and so is an invalid or empty one.

  The pattern sees a file's whole content and, separately, the whole path, not one line at a time: `^` and
  `$` mean a line only after `(?m)`. It reads characters, not a language, so the form above also allows a
  bare word right after an escape in source code: in `"\nacme"` the `n` is a letter before the word.
- `ceiling` - how many occurrences are still tolerated while a cleanup runs in phases. The verdict is
  an equality: above it is red and names the files with the most, below it is red and says "lower the
  ceiling to N", so the ground a phase won is not given back quietly.
- `exclude` - paths left out, each a file or a directory, each with a `reason`. An entry under which git
  tracks nothing is red: it exempts nothing. Exclusions that leave nothing to scan are red too.

What is scanned is what `git ls-files` lists, path names and contents as they are in the work tree; a
submodule by its path name only, which the run says; a symlink by the target it points at, never followed.
A tracked file it cannot read, or a `git ls-files` that fails, is red, never a count of 0.

**A finished artifact is read the same way** (si#1296) when the task consumes it. It then reads that artifact and no tracked
file, so a product that also checks its sources has one task more:

```yaml
words:       { command: "test:denylist", with: { needles: &words [["ac", "me"]] } }
words-image: { command: "test:denylist", with: { needles: *words }, consumes: { artifact: app } }
```

- **What is read:** every layer of an image on this machine, with its labels, its environment and the commands of its
  history, or the file or directory at the artifact's `path:`: a binary, a wheel, a jar, a `.vsix`, a `.nupkg`, the
  release notes. A file a later layer deletes is still shipped, so it counts.
- **Archives are opened**, also one in another: zip, also one behind or in a program or a script, tar, `.deb`, a static library,
  gzip, bzip2, xz and lzma. A path inside one is written `lib/app.jar!META-INF/NOTICE`, and an `exclude:` entry takes that
  form or names the whole archive.
- **What cannot be opened is red**, never a count of 0: an MSI, a cabinet, an RPM, a 7-Zip, RAR, zstd, lz4 or cpio file, an ISO,
  squashfs or macOS disk image, a virtual disk, a broken or encrypted archive, the beginning of a zip without its end, and an
  archive with something behind its end that is no archive of the same kind. Check what is in it before it is packed, and name it under `exclude:` with that reason.
- **The scan has limits**, since a small file can unpack to any size. Past one the run is red and says which:

  ```yaml
  words-image:
    command: "test:denylist"
    consumes: { artifact: app }
    with:
      needles: *words
      limits: { gigabytes: 200 }     # what is unpacked, each level counted; the default is 50
  ```

  `depth` is how many archives may lie in one another (8, at most 50), and `hits` how many matches are kept (100000). Write
  one only where a product needs more.
- **A name from an archive is printed with its control characters escaped**, so it cannot write a line of its own into a log.
- **The word is looked for in UTF-8 and in UTF-16**, which Windows programs hold their texts in. An `allow` pattern sees
  the 200 characters on either side of a match.
- **Its level is `component`**, where a check of the sources is `unit`. Both are `security`.
- **Foreign software holds words of its own.** An image names the vendors of its packages, and a program with a runtime
  built in names many more. A path in `exclude:` answers the first; in a binary such a word cannot be told apart. A word of
  three letters is found in any larger binary by chance, so give one of five letters or more.

What it does not see: text that a format compresses by itself, in a PDF, a picture or a program that unpacks itself; and what
an archive says beside its files: a zip's comment, the original name in a gzip, the owner's name and the extended attributes
in a tar. Read as plain bytes, so that a word compressed in it is not found, are a `.lzma` file with other settings than the
usual ones, a plain zlib stream, a thin `ar`, and any archive inside a program that is not a zip. A word in UTF-32 is not found.

**A link:** an artifact whose `path:` is a link is read as the file or directory it points at. Of a link inside a directory or
an archive only its name and the name of its target are read, also when the target lies outside.

What a text match in tracked files cannot see: content is read as UTF-8, so a needle written in another encoding (UTF-16,
Latin-1 with a non-ASCII letter) or another Unicode normal form (NFD, a letter followed by a combining
accent) is not found in a file that was read. A path name that is not UTF-8 is scanned and opened under its
own bytes.

## Binding artifacts: `produces:` and `consumes:`

A command that takes or gives an artifact has **ports**, listed with the kind each accepts on
[the kinds page](../../with-what/kinds/). A command binds each port to an `artifacts:` entry:

```yaml
ci:
  build:
    tasks:
      image: { command: "build:image", produces: { image: kernel } }
  release:
    tasks:
      image: { command: "release:image", consumes: { image: kernel } }
artifacts:
  kernel: { kind: image, registry: ghcr.io/me, repository: kernel, dockerfile: Dockerfile, context: . }
```

A port with a parameter hands the artifact's name to it. This replaces `with: { name: kernel }`, which
still loads and is read as the same binding. `simplon manifest migrate` rewrites it, and writing both is
refused, because the two say one thing twice. A command of your own declares its ports beside its `impl:`:

```yaml
commands:
  pack:
    impl: "orchestrator.cli:pack"
    input:  { site: { accepts: site } }
    output: { bundle: { accepts: directory, param: name } }
```

`build:cli-reference` and `build:acceptance-page` write one page. Where it goes is said once, in one of two ways: with
`with: { output: <path> }`, or by the artifact the command produces, whose `path:` is then the page's place.
`build:site` can consume such pages. A plan with the site before its pages is then refused, and a site built alone names
the pages that are not there yet:

```yaml
ci:
  build:
    tasks:
      reference: { command: "build:cli-reference", produces: { page: command-reference } }
      site: { command: "build:site", consumes: { pages: [command-reference] } }
artifacts:
  command-reference: { kind: file, path: src/site/content/with-what/commands.md }
```

Writing both `produces: { page: ... }` and `with: { output: ... }` is refused. With neither, `output` is an argument
the command asks for.

The loader holds every binding before anything runs:

- the port exists on the command, on the side the key binds;
- the artifact is declared, and its kind is the port's or refines it;
- something produces what a command consumes, or the artifact names a `registry:` it is fetched from;
- no aggregate plans two producers of one artifact, or a consumer before its producer - or beside it, in
  two branches of a `parallel: true` fan, where listing the producer first does not help.

Several commands may produce one artifact (an everyday single-platform build beside the release's
all-platform one); a plan picks one.

### A release consumes its test results, and names one bundle

A release is the chain the bindings draw: build produces the image, a test consumes it and produces a
`test-result`, the publish consumes the image and the result as its `evidence`, and an aggregate under
`ci: release:` names the bundle.

The evidence is **read before anything is published** (si#434). The load checks that every test result a
release needs is bound to it. At run time, the wrapper around every command body reads each bound record
before the body runs, and calls the body only when all of them are green. There are three refusals, each in
its own words:

- **not written:** "... has not been written - the test that produces it has not run here"
- **red:** "... is red: verdict 1 - its `runs` say which run failed"
- **no verdict:** "... holds no verdict - a release reads a JSON record with an integer `verdict` ..."

A record is the JSON that `test:image` writes, with an integer `verdict` (0 is green). Each of its runs
names the reference it tested and the daemon id that reference had, and a green record without them is
refused too:

- **no subject:** "... is green but does not name what it tested - every run needs its `reference` and `id`; ..."

`release:image` then compares the record with what it would push (si#439), so a green record left from an
earlier build no longer reads as green:

- **never tested:** "... was never tested: the evidence ran ..." - the record is about another tag
- **rebuilt since:** "... was rebuilt after it was tested: the test ran ..., and it is ... now"

This is simplon's own chain, in the YAML form:

```yaml
ci:
  test:
    tasks:
      image:
        command: "test:image"
        level: system
        consumes: { image: kernel }
        produces: { test-result: kernel-checked }
        with: { argv: "simplon --help", expect: "usage: simplon" }
  release:
    tasks:
      notes: { command: "release:notes", produces: { release-notes: kernel-notes } }
      tag: { command: "release:tag", consumes: { release-notes: kernel-notes }, produces: { tag: kernel-tag } }
      push-image:
        command: "release:image"
        consumes:
          image: kernel
          evidence: [kernel-checked]
      all:
        depends_on: [notes, push-image, tag]
        passes: [tag]
        produces: { release: kernel-release }
        stop_on_failure: true
artifacts:
  kernel-checked: { kind: test-result, path: build/test/kernel-image.json }
  kernel-release: { kind: release }
```

**`expect:` searches stdout, and only stdout** (si#1264), in `test:image`, `test:file` and `test:host-file`
alike. When the text is not there, the refusal says stdout was searched, shows each stream under its own name,
and adds "found on stderr; `expect:` searches stdout" when the text stood on the other stream. A tool that
prints its summary on stderr (firn's `gen` does) is better tested by what it writes, `test:host-file`'s
`written:` and `expected:` below, than by its words. Matching both streams and an `expect_stream:` parameter
were not taken (Marco, 2026-12-18): no product needs them. Reopened by a product whose tool prints its only
success text on stderr and has no tree or file to compare. `test:wheel`'s `expect:` is not one of these: it searches stdout and stderr together.

Two rules hold the chain (the kinds page has [the ports](../../with-what/kinds/#ports)):

- **Rule 6.** A release command that consumes an artifact must bind every test result about it to `evidence`.
  A test result is about what its producer consumes, directly. One widening (si#789): on an input port that
  declares `verifies_against_evidence`, an artifact is also covered by the tests about what the same command
  produced beside it, when the release consumes that one too - the port's body holds it against what the
  evidence ran. The kinds page lists [the ports that declare it](../../with-what/kinds/#ports); on every other
  port the rule is as strict as without the widening. With no such test the load refuses: "... and no
  test produces a result about it - add a task under `ci: test:` ...". With one left unbound it refuses:
  "... so no release goes past a test that ran". The four kinds a release produces about itself
  (`test-result`, `release-notes`, `tag`, `release`) need no evidence. A release task whose command's body
  compares the evidence with what it publishes (the evidence ports that declare `compares_evidence`, listed
  on [the kinds page](../../with-what/kinds/)) binds a test result to its evidence port even when it binds
  nothing else (si#938): the load refuses
  "... which publishes only what a test ran, and binds no test result to its ...", naming the port. At run
  time each of those bodies applies one rule to what it publishes: no evidence bound refuses, a reference no run names refuses, and so does ANY run that
  names the reference with other bytes, even beside a run with the current ones.
- **Rule 8.** Only an aggregate under `ci: release:` names an output, and it names exactly one, a
  `kind: release` artifact. The load refuses "... only an aggregate under `ci: release:` does" and "... a
  release aggregate names exactly one output", and it refuses a plan that lists `release:tag` before a publish
  ("... a tag cut before the push it announces ..."), because a public tag is false if the push fails. It
  also refuses a release aggregate without `stop_on_failure: true` ("... leaves `stop_on_failure` false"):
  the order holds at run time only if a failed member stops the plan. Two orders are refused in every command
  that plans, release or not: `release:tag` after `release:github-publish` ("... refuses a tag origin does not
  carry ..."), and a `build:image-file` handed the tag before the `release:image` of its image ("... reads only
  the image published under it ..."). A leaf that plans (`command:` beside `depends_on:`) runs its own command last
  and names no bundle ("... only a task without `command:` names the release bundle ..."), so a release stays
  two words: the tag on a command of its own, and the aggregate that lists it.

`release all` **states** the release - its members, its bundle and their one safe order, checked at load -
and with `stop_on_failure` a failed leaf stops the plan. With [`passes: [tag]`](#passes-what-an-aggregate-hands-its-leaves)
it is also a release you can run: `./simplon.sh release all --tag v0.32.0` hands the tag to every member that
takes one. simplon's own `release.yml` is the first workflow derived from such an aggregate (si#491):
`release all` is its release aggregate, so its job runs the release check, the notes and the
tag in this order, so a commit without green main CI gets no tag (si#789). The image's arm64 test runs on the
tag after it is pushed: if it goes red, the tag stays and nothing is published. Typed in a checkout, `release all` still ends by
pushing the tag - and for simplon nothing then publishes it, because only the button does; if `main`
moves before the button is pressed, that version is refused there as taken. PyPI, the site and the image publish in product
jobs after it, and a publish that fails there is finished by rerunning that job.

## Refining a platform task, and replacing one

A task the catalogue already places can be refined in the product's own tree: change its `help:`, add
`params:`, pin a `with:`. Point it at a *different* `command:` and the loader stops, naming both bodies by
their real `module:function` and offering `override: true` as the explicit yes. That refusal has [its own
rule](../../with-what/rules/#a-name-collision-breaks-loudly), and the merge behaviour behind it is in [Command and
task](../task-and-command/#refinement-and-deliberate-replacement).

## Aggregates: `depends_on`

A task with no body, only a plan:

```yaml
all:
  help: "Build then deploy, end to end."
  depends_on: [build, up]
  stop_on_failure: false
```

A leaf may carry `depends_on` too (si#1126): it then plans its dependencies before its own command. Plan steps
execute as subprocesses, so such a leaf, run as a step, would re-expand its dependencies in the child and
break the run-each-once guarantee. The plan therefore marks the step of such a leaf with its own words
(`DELIVERY_PLANNED=release tag`), and a leaf whose mark names it runs its command alone and says so in its
output. A mark that names another task, or a value exported by hand, is ignored with a warning, so the
worst a stray value does is run the plan. The mark is taken out when it is read, so nothing the step starts
inherits it.

**A product step factory must keep every `DELIVERY_*` name** in the environment it starts a step with.
`StepFactoryContext.for_shim` and `for_module` do. A factory that scrubs the environment drops the mark, so the
leaf plans again in its own step, and again in that plan's step. The plan counts how deep it runs
(`DELIVERY_PLAN_DEPTH`) and refuses past six plans inside one another with a message that names this rule,
rather than recursing without end.

The plan is a post-order depth-first walk over `depends_on`, deduplicated by task, so a task reached
along several paths appears exactly once. **List order is execution order** among siblings, and that is
how one step is made to run before another:

```yaml
docs:
  help: "Write the command reference, then build the website from it."
  depends_on: [reference, site]
```

`reference` writes the page that `site` reads. Nothing in the list says so except the order, and that is
deliberate: the same fact written twice - once as an order, once as an edge - is a second source that can
drift.

### `parallel`: the one key that suspends list order

Because position is the only statement of order, a task whose dependencies genuinely do *not* need
each other has to say so:

```yaml
images:
  help: "The five device images."
  depends_on: [sidecar, frr, vyos, ios, radius]
  parallel: true
```

Those five subtrees then run at the same time, and whatever follows `images` in its own parent's list
starts only when every one of them is done. That is the join, and it needs no new key: `depends_on`
already means "after", and `parallel` is the one place it stops meaning it.

**It is declared and not derived, and that was measured.** A dependency graph already states what must
come after what, so deriving parallelism from it - everything unconnected runs at once - looks like the
better answer. Over the six manifests simplon can reach, 541 pairs of planned steps have no edge between
them and **466 of those would break if they ran together**: the orders those manifests rely on are
written as list position, not as edges. Deriving would have run a website build before the page it
publishes, a packaging step before the thing it packages, and a gradle build inside an image that did not
exist yet.

Two things it does not change. A branch is still a chain - `parallel` applies to the dependencies of the
task that declares it, not to what is inside them - and `stop_on_failure` still decides what a failure
skips. A step already running when a sibling fails is left to finish rather than killed, because a killed
subprocess exits non-zero and that number cannot be told from the step having failed on its own; the
members of one fan are never skipped for each other, since the declaration says none of them needs
another; and the work after the join is skipped in the ordinary way.

The loader holds that declaration to the data. A fan whose branches consume what another branch produces
is refused at load (si#419), because its consumer may start before the artifact is written. That holds
even when the consumer's own branch lists the producer first: a task is planned once, at its first
place in the plan, so the producer runs in the other branch and the consumer's branch does not wait for it.
Plan the producer ahead of the fan instead.

How MANY run at once is the machine's answer rather than the manifest's, because the manifest travels
between machines and the number does not: `SIMPLON_MAX_PARALLEL` sets it, and the default is four or the
CPU count, whichever is smaller.

WHICH RUNNER draws the plan is the machine's answer too, and asking for the plain one is `--no-tui`. That
belongs with what a run looks like rather than with what a manifest declares: [Running a
task](../running/).

### `passes`: what an aggregate hands its leaves

Every leaf of a plan runs as its own subprocess, `./<product>.sh <group> <task>`, so an aggregate has no
way to give a leaf a value except on that leaf's command line. `passes:` names the parameters an aggregate
takes on its own command line and hands on:

```yaml
all:
  depends_on: [notes, push-image, tag]
  passes: [tag]
```

`./simplon.sh release all --tag v0.32.0` then runs `release notes --tag=v0.32.0`, `release push-image
--tag=v0.32.0` and `release tag -- v0.32.0`. Each leaf gets the value in its own form: `release tag` requires
its tag, so there it is a positional argument. A leaf whose body does not take the parameter gets nothing,
and so does a leaf that pins it with `with:`. The option is required on the aggregate where any leaf that
takes it requires it, so a missing `--tag` is refused before anything runs.

It is declared, not derived from the leaves' parameter names, because a shared name is not a shared
meaning. `name` is the notes file on one release leaf and the image on the next, and forwarding by name
would hand one value to both. Assembling the CLI refuses a passed name that no planned leaf takes
unpinned. The load refuses `passes:` on a leaf, because a leaf plans nothing to pass it to. A generated
CLI module refuses it too, because its dispatcher takes only a task name. A product with its own step
factory gives it an `args` keyword; `run_command` refuses a factory without one before anything runs.

Every `depends_on` entry must name one known task, and the graph must be acyclic. Both are checked at
load, not at run: a dependency naming a task that does not exist is a manifest error, and it should not
wait until the eleventh minute of a pipeline to say so.

An entry is usually a bare task name, and a bare name works while exactly one group owns it. When
several do - a product's `build toolchain` beside the `support toolchain` the kernel places - the bare name
is refused as ambiguous, and the message names the way out: write the task by its group path, the way
the command line types it (si#580).

```yaml
devcontainer:
  depends_on: [preflight, build toolchain, extension]
```

A nested group is every segment of its path, `support tasks generate`. The spelling is the one a
workflow step's `command:` already uses; the dotted `build.toolchain` in error messages is the kernel's
internal path, and the colon belongs to command coordinates (`build:image`). A qualified entry naming a group
or task that does not exist is refused at load with what the group does hold. Writing a task by its
path where its bare name would do is allowed, and it is the same command: the plan runs it once.

`hidden: true` keeps a task out of every `--help` listing while leaving it fully invocable - which is
what a plan step named in a `depends_on` needs, since it must be a real task but need not clutter a
menu meant for a human.

## Environments

```yaml
cd:
  default: dev
  environments:
    dev:  { backend: local,    description: "Local development environment." }
    prod: { backend: exoscale, description: "Production." }
  deploy:
    tasks:
      up: { command: "up" }
```

The environment matrix stands under `cd:`, beside the commands that run against it. What stands under
`cd:` takes an environment and nothing else does: the catalogue's `cd` node is env-first as a whole, so
`deploy` and `monitor` are gated the same way in every product and no manifest has to say it. A group
under `ci:` that declares `env_first:` is refused - a build, a test and a release run the same in every
environment. Everything not gated refuses the token. See [Environments](../../with-what/environments/) for
what the dispatch does with it.

### An environment with several sites

An environment that stands in several places says so with `sites:` (si#1419). What the places share is written once:

```yaml
product: shop
words: 2
carriers:
  box-a: { portainer: { url_from: BOX_A, endpoint: 1 } }
  box-b: { portainer: { url_from: BOX_B, endpoint: 1 } }
cd:
  default: dev
  environments:
    dev: { backend: devcontainer }
    prod:
      backend: portainer
      stack: shop-prod
      compose: deploy/compose.yml
      required: [SHOP_NAME, SHOP_PASSWORD]
      secret: [SHOP_PASSWORD]
      sites:
        a: { carrier: box-a }
        b: { carrier: box-b, deploys: v1.3.0 }
```

The same in a model:

```firn
package product.shop
import simplon.manifest.*
import simplon.pipeline.*

shop typeOf Product {
  default = "dev"
  environments dev typeOf Environment {
    backend = "devcontainer"
  }
  environments prod typeOf Environment {
    backend = "portainer"
    stack = "shop-prod"
    required = "SHOP_NAME", "SHOP_PASSWORD"
    secret = "SHOP_PASSWORD"
    compose = "deploy/compose.yml"
    sites a typeOf Environment {
      carrier = "box-a"
    }
    sites b typeOf Environment {
      carrier = "box-b"
      deploys = "v1.3.0"
    }
  }
  carriers typeOf Carriers {
    entry box-a typeOf Carrier {
      portainer typeOf CarrierPortainer {
        url_from = "BOX_A"
        entry endpoint typeOf Value {
          number = 1
        }
      }
    }
    entry box-b typeOf Carrier {
      portainer typeOf CarrierPortainer {
        url_from = "BOX_B"
        entry endpoint typeOf Value {
          number = 1
        }
      }
    }
  }
}
```

- **A site is an environment.** Its name is `<environment>-<site>`, here `prod-a` and `prod-b`, and it is used wherever an
  environment is named: `./shop.sh prod-a deploy up`, `DELIVERY_ENVIRONMENT=prod-a`, `to: prod-a` in a rollout's `flow:`,
  `default:`, completion.
- **A site may state everything an environment may**, except `sites:`. What it states replaces the environment's value as a
  whole: nothing is merged. A site that needs one name more writes the whole list, `required: [SHOP_NAME, SHOP_PASSWORD, SHOP_REGION]`, and one
  that does without the password states both lists, `required: [SHOP_NAME]` and `secret: []`. A site that states nothing is `a: {}`.
- **Two keys protect, and a site that states them has to state the protection too.** A site that adds a secret with
  `required: [SHOP_NAME, SHOP_PASSWORD, SHOP_KEY]` and `secret: [SHOP_KEY]` makes `SHOP_PASSWORD` a plain value there: write `secret: [SHOP_KEY, SHOP_PASSWORD]`. And `proxy: { host: ..., port: ... }` at a site has no
  `login:`, no `networks:` and no `https:`, also when the environment's `proxy:` has them: write them again in the site's.
  `support environments` says what fell away (`no longer secret: SHOP_PASSWORD`, `without the login of prod`), and so do `deploy up` of that
  site and `build:library` when it packs it.
- **Two sites on one machine need a `stack:` each**; `deploy up` refuses the second one otherwise.
- **A name YAML reads as something else is quoted**, `"no":`, `"010":` or `"1.10":`; without the quotes it is refused.
- **`prod` alone is refused** with the list of its sites, also when there is only one, so that a second site breaks no script.
  There is no line that runs on all of them.
- `support environments` lists the sites and says which keys each one states itself.

**Moving environments that are written out today.** Where `prod-a` and `prod-b` stand as two environments:

1. Write `prod:` with the keys that are the same in both, and under `sites:` what differs. Keep the names: `prod-a` becomes site `a`
   of `prod`. If the stacks are called differently today, `stack:` stands in each site.
2. Run `support environments`. It has to list the same names as before, each with its backend and with the keys that differ.
3. Run `support workflows` and `support completion`. With the same names in the same order the files stay as they are.
4. Deploy as before, `prod-a deploy up`. It updates the stack that is there, and no `deploy down` is needed.

An environment whose name is not `<environment>-<site>` gets a new name by the move, and `deploy up` refuses a stack that is recorded for
the old one. Leave it as it is, or remove the stack under the old name first.

## Product data sections

Beyond the command tree, a manifest carries the **data** its commands read. This is the seam that makes a
catalogue command a promise to three products instead of a convenience for one: the mechanism is the
kernel's, the values are the product's, and the section is where they meet.

```yaml
website:
  image: "hugomods/hugo:exts-0.148.2"
  output: "build/website"
  base_url: "https://example.github.io/myctl/"
  theme: "github.com/imfing/hextra@v0.12.3"
  # source: "src/site"   # omitted: that is the default
```

`image` and `output` are **required to be declared** rather than defaulted. A kernel that named the image
would be choosing a documentation generator on every product's behalf, and one that guessed `output`
would hand a recursive delete a directory nobody typed. A missing section fails at load, naming the key,
instead of as a container run against a directory that is not there.

**`source` defaults to `src/site`** (si#1366), the [directory template](../../with-what/layout/)'s place for a
website, so a product that says nothing lands on the convention, and one that names a path still gets exactly what it
named. Until 0.85.0 the default was `docs/site` (si#183), and a tree that has a `docs/site` folder keeps it. Omitting
the key is the recommended way to write it.
Note the line the default does not cross: `source` is only ever read, `output` is handed to
`shutil.rmtree` before every build, and that is the whole reason one of them has a default and the other
never will.

Two of those values are refused unless they pin a version. `image: "hugomods/hugo"` means `:latest`,
which moves under the build; `theme: "...@latest"` fetches whatever is newest on the day it runs. A
build whose output depends on when it ran is not a build, and a documentation site is committed-to
prose - a generator change rewrites it wholesale. `source` and `output` must be plain relative paths
under the product root, for a blunter reason: `output` is handed to a recursive delete, and
`output: /var/tmp/x` would delete `/var/tmp/x`.

**It is a default and not a rule, and that was measured rather than preferred.** A `source:` outside
one place REFUSED would turn away a product that has done nothing wrong. Measured over the same population
si#159 and si#172 used - every manifest this kernel can reach: its own, the five then in
`simplon.cli.surface.CONSUMERS`, and secure-windows-images - three of those seven declare a `site:` section
and the three do not agree: cleon at `site`, biz-cockpit at `docs/website`, simplon at `docs/site` (until si#344 B1; it names `src/site` now, and the argument below was made at `docs/site`). Two of those three would
fail on their first run with a kernel that insisted - an expression rule with no measured cause, which
this platform declines to write ([the rules chapter](../../with-what/rules/) says why).

By that same count the default serves none of the three, because all three name the key. It is for the
**fourth**: the day your product gets a website, it writes four keys instead of five and lands on the
convention without having had to read this page.

**Deploying the site to GitHub Pages is a switch, not a consequence of the section** (si#862). A product
whose release workflow the kernel derives says when and with which command:

```yaml
website:
  image: "hugomods/hugo:exts-0.148.2"
  pages: release      # deploy to this repository's GitHub Pages after each release
  by: "build docs"    # the command that builds the whole site, as you type it
```

`support github workflows` then adds the jobs `docs` and `pages` to release.yml. `docs` runs on the release job's machine, waits
for `release` and for every derived job that writes an artefact of kind `published` (si#916: give the command
that publishes what the site documents a `produces: { published: ... }`, so the site never documents a version
nobody can install) or that publishes an artifact a command of `by:` reads too (si#1458), cuts the tag on a dry run or requires the pushed one on a real run, runs `by:`,
and uploads `output` as its last step. `pages` deploys that upload in a job of its own on GitHub-hosted
Ubuntu, with `pages: write` and `id-token: write`, and skips only the deploy on a dry run. The split is
si#851's: in one job `deploy-pages` listed the artifacts a second after the upload and found none, and
"Re-run failed jobs" now reruns the deploy alone. A full rerun of the run needs its `github-pages` artifacts
deleted first, or the deploy finds two.

Without a `published` artefact the build waits for `release` alone, so a job that fails for a reason of its own
(a missing secret, si#638) does not skip the site. `after:`, the key that once named jobs to wait for, is retired
(si#916) and refused with the `published` way out: one way to say "the site comes after a publish".

`pages:` takes two values (si#995). `release` is the one above. `push` makes the site follow the repository
instead of the release: `support github workflows` derives a `pages.yml` of its own. `push` means after a
green CI on the default branch, never a raw push: pages.yml listens to `workflow_run` of the CI workflow
(completed, on the default branch) and to `workflow_dispatch`, with no `paths:` filter, and its `docs` job runs
only on a dispatch or on a CI run that succeeded and was no pull request's. A product with no CI workflow is
refused. The `docs` job runs `by:` on the product's `runner:` and uploads `output` last, and its `pages` job
deploys as above, and no tag is cut or required. Declaring `workflows: pages:` yourself switches
the derived file off, so beside `pages: push` it is refused.

`by:` must plan a `build:site` leaf (an aggregate that also writes generated pages first is the usual answer)
and every leaf in it must be `unattended: true`. A `website:` without `pages:` derives nothing: a product that
serves its site from another repository, or not at all, says nothing more.

**A registry artifact can be merged into the site** with `include:`, a mapping of a directory under `output`
to an `artifacts:` entry:

```yaml
artifacts:
  updatesite: { kind: directory, registry: ghcr.io/owner, repository: app-updatesite, tag: latest }
website:
  image: "hugomods/hugo:exts-0.148.2"
  pages: push
  by: "support site"
  include: { p2: updatesite }   # fetched into <output>/p2 after hugo, before the upload
```

`build:site` fetches each entry at its declared `tag:` once hugo has built the site, so a local build and the
deployed one hold the same tree. The entry must be a `directory` (what `release:artifact` pushes) with
`registry:`, `repository:` and `tag:`; one without them is refused. A failed fetch is red, so no site is
deployed without the directory, and a directory hugo already wrote is refused rather than mixed into. Where an
include comes from GitHub Packages, every derived job that builds the site - the `docs` job, and a `build:site`
leaf in ci.yml, a gate's or a cadence file - gets `packages: read`, and that one step the run's `GITHUB_TOKEN`
(si#1298). A site without such an include is built with neither. The token goes to GitHub Packages only; another
registry is pulled with the login `oras login` has stored.

**The site follows the release that publishes the artifact** (si#1163, si#1223, si#1320). The include fetches one
fixed tag, so the publish moves that tag beside the version:

```yaml
ci:
  release:
    tasks:
      updatesite:
        command: "release:artifact"
        consumes: { directory: updatesite, evidence: [updatesite-checked] }
        with: { also: [latest] }     # the version's tag, and `latest` on the same digest
```

- `also:` sets each further tag on the digest just pushed and reads it back, as `release:image`'s does. A patch
  of an older line `vX.Y.Z` leaves it where it is ([only the newest line publishes "latest"](../releasing/)). A tag
  that is not of the form `vX.Y.Z` is on no line, so it **always** moves the `also:` tags: a product that numbers its
  releases otherwise keeps the order itself.
- With `pages: push`, the release's `refresh-pages` job starts pages.yml on the default branch once every job that
  publishes an included artifact is done. A rehearsal skips it, and so does a patch of an older line, which the
  release job says in the run's summary. An include whose tag the release does not move is named in a warning
  instead, because a new build of the site would fetch the same bytes. The dispatch builds the default branch as it
  is at that moment; it does not wait for that commit's CI.
- With `pages: release`, the `docs` job waits for every job that publishes an included artifact. It gives the same
  warning about a tag the release does not move, because the site is then built with what that tag names already.
- `also:` is a list. `also: latest` is refused when the manifest is loaded.
- **A job of your own that is skipped takes the site with it.** Where the publishing job is one you declare under
  `workflows: release:` and its `if:` skips it, GitHub skips every job that needs it: `docs` and `pages`, or
  `refresh-pages`. The run stays green and the site keeps what it had. Put the condition on the job's publishing step
  instead if the site has to be deployed anyway.
- Both find the publish by its task: a `release:artifact` whose entry names the same `registry:` and `repository:` as
  the include. A command of your own that pushes the artifact is not recognised, so nothing waits for it and nothing
  starts pages.yml.

**Once, before the include: the tag has to exist.** Until something published `latest`, the fetch is red, so
`build:site` is red in CI, and `release:check` refuses to release a commit without a green ci.yml. The release that
would create the tag is then the one that cannot run. So do it in two steps:

1. Add `also: [latest]` to the publishing command, without `include:`, and release once. The release creates the tag.
2. Add `include:`.

A product that cannot wait for a release builds and tests the artifact and publishes it once by hand, under any
tag that is not `vX.Y.Z`: `./<product>.sh release updatesite --tag bootstrap` pushes `bootstrap` and sets `latest`
on it. `--tag latest` is refused beside `also: [latest]`, and without the test's result nothing is published. A
package pushed by hand may not belong to the repository yet: check in its package settings that the repository's
Actions may write to it, or the next release cannot push.

{{< callout type="warning" >}}
**`build:site` writes into your working tree, on purpose.** A theme declared as a Hugo module means the
build runs `hugo mod get <module>@<version>` before it builds, and that rewrites `go.mod` and refreshes
`go.sum` in the site directory. It is idempotent when the manifest pin and `go.mod` already agree - the
normal state - but the first build after you move the pin leaves a real diff.

A publishing job that asserts "working tree clean" after building the site will fail on it. That is the
mechanism working, not a fault: the manifest is the single place the theme version is declared, and
`hugo mod get` is what makes `go.mod` agree with it. Commit `go.mod` and `go.sum`; do not gate on a
clean tree after a site build.

It also writes `build/hugo-cache/`, which is Hugo's own cache kept between runs so that a second build
needs no network - the module it resolves and the theme's remote assets are both answered from it. A
download that was refused is not: Hugo would keep a 403 for good, so the kernel drops it before the next build. That
path is the kernel's, not the manifest's: it is covered by the same `build/` rule a product's `clean`
and `.gitignore` already carry, and a CI job that wants offline builds is the one that should cache it.
{{< /callout >}}

### A site without a CDN

While Hugo builds, the Hextra theme fetches FlexSearch and, for a page
with a diagram, Mermaid from a public CDN (si#1424), and Mermaid as `@latest`. When that CDN refuses, the site is not built. Hextra
takes a file of yours instead:

1. Take `dist/flexsearch.bundle.min.js` and `dist/mermaid.min.js` out of the npm packages of the versions you want.
   `npm pack flexsearch@0.8.143` fetches one, and npm checks it. The version the theme would load stands in its
   `layouts/_partials/scripts/search.html`; for Mermaid take the one of the image that checks your diagrams, which the
   build names when it runs it.
2. Put them under `assets/js/` in the site directory, and the `LICENSE` of each package under `static/js/`, for example as
   `mermaid-11.17.0.LICENSE`: Hugo then publishes it beside the script, as the licences ask of a copy. Commit all four. Mermaid is about 3.5 MB, and about 1 MB in git.
3. Name them in `hugo.yaml`:

```yaml
params:
  search:
    flexsearch:
      js: "js/flexsearch-0.8.143.min.js"
  mermaid:
    js: "js/mermaid-11.17.0.min.js"
```

Set no `base:` beside `js:`, or the theme fetches again. Measured with Hextra v0.12.3; its KaTeX, MathJax, asciinema and image zoom
have a CDN of their own when a page or the configuration uses them.

### The names the kernel has claimed

A top-level key the kernel does not read is **the product's own**, and nothing here rules on it. That is
the design rather than a gap: the section is where a catalogue command's mechanism meets a product's values,
and a product that could not invent one would have to ask the kernel for permission to have data.
Measured over every manifest this kernel can reach, its own and those in other repositories, some top-level
keys are exactly that, and every one of them is read by a body in the product's own repository. Adding a key
nobody here has heard of is a supported thing to do. The one shape it may not have is an area's: a section
that carries `tasks:` or `environments:` at any depth is refused as a misspelt `ci:`, `cd:` or `support:`
(si#388), because its commands would otherwise vanish without a word.

What was missing is the other half: **which names are already taken**. The product si#159 was reported
from builds three Windows Server *releases*, and it learned that `releases:` already means
`{page, from, complete_from}` to `test:release-notes` by reading `src/python/simplon/tasks/releasenotes.py`. A
reserved name that can only be found in the source is a trap with a delay on it, so every one is
published here: the sections a kernel reader reads, and `ci:` and `support:`, which only the
loader reads. `cd:` is both - the loader reads its commands, and the environment readers the matrix beside
them. `tests/test_manifest_top_level.py` holds this table to the kernel in both directions.

| key | read by | what it carries |
| --- | --- | --- |
| `artifacts:` | `release:artifact`, `build:nuget-pack`, `test:nuget`, `release:nuget`, `release:conan-*`, `build:maven-pack`, `release:maven`, `build:image`, `release:image`, `test:image`, `test:image-provenance` | one entry per artifact, each with its `kind:` (`image`, `directory`, `nuget`, `maven`, `conan`, ...) and that kind's keys - see [the kinds](../../with-what/kinds/) |
| `assets:` | `release:asset` | one entry per set of files attached to a GitHub release, each with a `.sha256` beside it and read back by size and digest (si#685): `source:` (a glob under the product root), optional `asset_name:`, `repository:`, `tag:`, `title:` and `notes:` (the last two only for a release it creates), and `draft:`. Without `draft:` the step attaches to the one release the tag names, draft or published, and creates a published one when there is none. With `draft: true` it attaches only to the one draft `release:github-draft` made: it never creates a release and never touches a published one, so a missing draft (or one the listing does not show yet) is red and says whether it found no release or only a published one. `asset_name:` and `source:` may say `{tag}`, and `{os}` (`linux`, `darwin`, `windows`), `{arch}` (`amd64`, `arm64`) and `{exe}` (`.exe` on Windows, else empty), which the host it runs on fills in, so one entry names every runner's binary: `firn-{tag}-{os}-{arch}{exe}`. A same-named asset is replaced, so matrix cells whose `asset_name:` (or file name) does not carry `{os}`/`{arch}` replace each other's file on the one release, and only the last cell's survives. `source:` is relative to the product root; an absolute one is refused |
| `build:` | `build:cmake-files`, `build:dotnet-solution` | `targets:`, the dependency edges between build targets that a directory layout cannot show |
| `carriers:` | the environment selector | one entry per thing an environment is realised ON: its `proxmox:` node and kind, the `portainer:` on it, the shared `proxy:` in that Portainer (si#1338), and a self-hosted actions `runner:` |
| `cd:` | the loader, the environment selector, `--estate` (si#883) | the `deploy:` and `monitor:` commands, and the environment matrix beside them: `environments:` (name, backend, description) and `default:` (the environment a command targets when no env token is given). Optionally `estates:` beside them: `paths:`, each estate's name and its file, opaque to the kernel, read relative to the directory in the variable `env_var:` names, or from the product's root when it is unset or not named. A relative value of that variable is itself read against the product's root, not the caller's directory, and `env_var:` may not name a variable the launcher sets itself (`HOME`, `PYTHONPATH`, `DELIVERY_ROUTE`, `LAUNCH_*`, ...). A command that reads the estate (`deploy:up`, or a product's own through `estates.current()`) takes it in this order (si#1224): **explicit** - `<product> <env> deploy --estate <name> up`, or `DELIVERY_ESTATE` - **then the environment's `estate:`**, the one next to its `deploys:` in the environment the run selected (the env token, else `default:`), and says so in the log (``estate lab, from environment dev's `estate:` ``), **else refused**: there is no default estate, and an environment without `estate:` gives none. An explicit name that contradicts the environment's `estate:` is refused, naming both. An explicit name is exported as `DELIVERY_ESTATE` (which crosses the container route with the rest of `DELIVERY_*`; si#883's `SIMPLON_ESTATE` is retired and refused when set, by the launcher on every route); one taken from the environment is not, so a nested run in another environment never reads it as explicit. The file is exported as `DELIVERY_ESTATE_FILE` (si#883's `SIMPLON_ESTATE_FILE` is retired the same way) at the start of every run for which an estate applies, explicit or the environment's, and is unset when none does, so a shell body can read it without asking the kernel. It is never an input: an inherited value is dropped and resolved again for this run, on both routes, because on the container route it would be a host path. When the estate does not resolve, it stays unset with a warning that says why; a command that reads no estate is never refused for it. A derived run line still names the environment's `estate:` as a literal (`deploy --estate lab up`), and a hand-written line that names no estate gets the same one. On the launcher's container route the directory `env_var:` names is mounted read-only (the launchers carry the variable's name, so re-render them with `support launchers` after adding or renaming it); a directory the launcher could not mount is refused by name. Without `estates:` nothing changes |
| `ci:` | the loader | the `build:`, `test:` and `release:` commands |
| `claude:` | `support:claude-plugins`, `support:install` | optional, and only what a product ADDS to simplon's plugin default (si#525): `plugins:` and the `marketplaces:` they need, `exclude:` for a default plugin it does not want, and `requires:`, executables its own plugins run. One missing from PATH makes the command fail (rc 1). A default or toolchain plugin whose own executable is missing (`gh` for github, `node` for token-optimizer, a language server for an LSP plugin) is not installed, and the run names the plugin and the executable and stays green; one already installed is left and named as unable to run (si#582). A marketplace declared under a default's name replaces that default, so `ref:` pins it too; one this machine registered from another repo or ref fails and names `claude plugin marketplace remove` as the way out (si#581). `auto_install: false` stops the launcher from installing missing plugins before any command after a deps refresh (si#525); then only an explicit `support install` or `support claude plugins` installs (si#583). An absent section means the default |
| `deploy:` | the deploy commands | `source:`, naming the `artifacts:` entry a deployment's versions are looked up in |
| `documents:` | `build:documents`, `test:asciidoc` | the AsciiDoc documents: `files:`, each with its `formats:` (`html`, `pdf`; both when left out), below `source:` (`src/adoc`) - see [an AsciiDoc document](#an-asciidoc-document). The PDFs go onto the GitHub Release by themselves ([how to say no](../releasing/#the-documents-and-the-test-report-of-a-release)) |
| `env_var:` | `support:environments` | the variable a product's env-first CLI publishes the active environment into |
| `generated:` | `test:generated` | one entry per committed generated file: its `path:` and the `by:` command that produces it |
| `gh:` | `support:install` | optional, and only with `gh` in `toolchains:` (si#630): `extensions:`, the gh extensions this product's workflow needs, each `owner/repo` or `owner/repo@<version>`. `support install` installs each after gh itself, `--pin`ned when a version is given, the latest release once when none is; a second run installs nothing. One listed at another version than its pin is removed and installed at the pin, because `gh extension install --pin` over an install changes nothing and exits 0. A script extension's list entry shows a commit prefix, so a tag pin never matches and the extension re-installs on every run; pin the full commit sha to avoid that (binary extensions such as gh-stack are unaffected). Each says present, installed, re-pinned or failed, every one is attempted, and a failed one fails the command. When the gh gate left no gh that runs (skipped, failed), or gh is not logged in (`gh auth login` is the way out), the run says the extensions were skipped and that alone does not fail the command. An absent section installs none and says nothing |
| `handoffs:` | the generated workflows (si#1389) | `cache`, the only value: files cross between the jobs of a run through the Actions cache instead of GitHub's artifact storage ([below](#handoffs---files-between-jobs-through-the-actions-cache)) |
| `instance:` | the multi-tenant lab | the env var naming the lab instance, and the product's id-length budget |
| `lab_egress:` | the lab egress helper | the host interface a lab reaches the outside through |
| `layout:` | `build:toolchain`, `test:*`, `build:acceptance-page` | where inside your tree a containerised command runs, and which directory holds the tests above the acceptance line, and (si#936) the `src/<technology>/<project>` template and its project maps |
| `merge:` | the derived auto-merge workflow (si#874) | `auto`, the only value: the kernel derives `auto-merge.yml`, which merges a labelled pull request once every run for its commit is green |
| `nexus:` | the `nexus` commands of a product that runs a Nexus of its own | the proxy repositories, the compose file and the container this product runs |
| `node:` | `support:install` | only with `node` in `toolchains:`, and then required (si#921): `version:`, the Node release (`x.y.z`) `support install` puts into `build/tools/node-v<version>/`, with `node`, `npm` and `npx` linked into `build/tools/bin`. The kernel pins no Node of its own, so `node` declared without a version is refused naming the section, and so is a version that is not `x.y.z` and a `node:` section without the toolchain |
| `output:` | every producing coordinate | the one directory this product's build writes into, as `<output>/<kind>/`. Defaults to `build` |
| `releases:` | `test:release-notes` | `page:`, `from:` and `complete_from:`, the three values that gate says what it measures against |
| `runner:` | the derived CI workflow (si#858) | the machine its jobs run on: a kind such as `github-ubuntu` (the default), or `{ kind: self-hosted-debian, labels: <label> }`; `python: "3.14"` pins the interpreter `actions/setup-python` puts there for every derived job on it that runs the launcher (si#997) |
| `sources:` | `support:sources` | optional (si#873): a list of `submodule:` (a path in `.gitmodules`) and, for a private one, `secret:`, the name of the variable that holds its GitHub token. `support sources` checks each out at the commit the superproject pins, handing the token to git through its environment and never its command line. An empty `secret:` variable is refused under GitHub Actions (a fork or Dependabot pull request gets no secrets) and, outside Actions, the submodule is updated with your own git configuration and the run says so. An absent section checks nothing out and says so in one line |
| `suites:` | `test:*` | the test-level taxonomy: the gates, their order, and which one clears the shared results |
| `support:` | the loader | the commands that support the five phases rather than being one, and their sub-groups |
| `system_packages:` | `support:install`, `build:image` | optional (si#935): the system packages this product's code needs at RUN time (a library it loads, a program it runs), one list per package manager under `apt:`, `apk:` and `brew:`. A build-time package (a compiler, `git`) stays in the Dockerfile's build stage. An apt or apk entry is a plain package name or `name=version`; a brew entry is a formula name, without a tap and without a version. A name the package manager would read as something else (an option, an architecture, a release, a glob, a path, a `.deb`, a trailing `-`, which apt reads as "remove") is refused at load, naming the entry. `support install` meets the list on this host: apt on a Debian or Ubuntu host (with sudo where needed, after `apt-get update`, and only for names the archive has exactly), brew on macOS; an Alpine host is told the `apk add` line to run as root, and any other host that there is no way to install them here. It says present (nothing missing, and nothing runs as root), installed, skipped (the container route, CI, or no list for this host's package manager), no way to install it here, or failed; the last two fail the command, and a package manager that cannot be asked is a failure, never "missing". Every image build gets one build argument per declared manager, `SYSTEM_PACKAGES_APT`, `SYSTEM_PACKAGES_APK`, `SYSTEM_PACKAGES_BREW`, the entries joined by spaces; a manager not declared gets none. An absent section installs nothing, passes nothing and says nothing |
| `tracker:` | `test:walk` | where a refused acceptance step becomes a bug ticket, and the product's own wording for it: `title:`, plus `kind:`, `repo:`, `labels:` and `preamble:` |
| `toolchains:` | `support:claude-plugins`, `support:install`, `support:toolchain` | the toolchains this product uses: `python`, `java`, `cpp`, `dotnet`, `firn`, `claude`, `gh`, `brew`, `uv`, `node` (si#525, si#526, si#921). `support toolchain <name>` adds one; for `firn` that is `test model`, `build model` and `test manifest-model`, which validates this manifest, exported fresh, against the firn M2 simplon ships (si#522). `claude` turns on the Claude Code plugins (eight base plugins, plus one LSP plugin per language listed here). `gh` and `brew` make `support install` provision the GitHub CLI and Homebrew: brew first, then gh through brew, winget or GitHub's signed apt repository (with sudo where needed). Each says present, installed, skipped (container, CI, a platform Homebrew does not run on), no way to install it here, or failed; the last two fail the command. `uv` and `node` make `support install` put uv (at the version the kernel pins) and Node (at the version `node:` declares) into the product's `build/tools/bin`, checked against the release's published digest, for `deploy:dev-servers` to run the product's dev servers with (si#921); they report in the same words. `firn` also makes `support install` provision the firn editor (si#900): the VS Code extension, the language server's runtime (`--firn-runtime local|docker`, remembered per host) and `<product>.code-workspace`, for the firn release the commands' image tag names; where a project carries Java functions, the workspace names the product binary of the aggregate project `editor/` that `support firn editor` writes and `build:editor-binary` builds (si#930). An unknown name is refused, and an absent list turns everything here off |
| `website:` | `build:site`, the derived release workflow (si#862) and pages.yml (si#995) | the pinned Hugo image, where the sources live, where the site is built to; `pages: release` and `by:` deploy it to this repository's GitHub Pages after each release, once every job that writes a `published` artefact is done (`after:` is retired, si#916), `pages: push` after a green CI on the default branch (si#995); `include:` merges registry artifacts into it |
| `workflows:` | `release:workflows` | one entry per generated CI file |

A key that is **mistyped** is therefore not the silent no-op it looks like. Most of the sections a
reader reads are named by the reader that wanted them, the moment that reader runs: `websiet:` instead
of `website:` answers `the 'website' section is missing or is not a mapping`, and every other reader
refuses the same way, naming the key it looked for. The ones that say nothing say nothing on purpose:

- **`build:`** - an absent section is the normal case. `build cmake-files` and `build dotnet-solution`
  render the build files from the SOURCES, and `build: targets:` only adds the edges the directories
  cannot show. A `build:` section that exists for some other reason and carries no `targets:` says the
  same thing, on purpose - two live manifests have one, and the next section is about them.
- **`env_var:`** - a product that selects its environment by token and `default:` alone has no such
  variable, and a listing must still work on a manifest that has not adopted the key.
- **`layout:`** - an absent section is what every product in this family has. It arrived with si#250 and
  its defaults are exactly what the kernel assumed before it existed, so a manifest that says nothing
  runs the line it ran yesterday. The cost is stated rather than left to be found: `layotu:` is silent
  too, and only a key mistyped *inside* a correctly spelled `layout:` is refused. The si#936 keys (`template:`, `projects:`, `project_tests:`,
  `outputs:`) are absent in every manifest too, and an absent `template:` leaves every default where it was.
- **`output:`** - an absent key is the normal case and is what every manifest in this family has today.
  si#314 wrote down a convention rather than inventing one, so a manifest that says nothing writes where
  it wrote yesterday. Same cost as `layout:`, stated for the same reason: `otuput: build-out` is silent
  too, and the build lands in `build/`.
- **`runner:`** - an absent section is the normal case (si#858): the derived CI workflow then runs on
  `github-ubuntu`, which is what a product that never named a machine has always had. The cost, stated:
  `runnre:` is silent too, and the jobs stay on `github-ubuntu`. A kind the table does not carry, and a
  self-hosted kind with no label, are refused inside a correctly spelled section, and so are a `python:`
  that is no quoted version and a `python:` on a kind `actions/setup-python` cannot serve (si#997). A
  matrix cell keeps its own `ci: python:`; a release on its own `ci: { runner: }` takes no pin from here.

- **`handoffs:`** - an absent key is the normal case (si#1389): files cross between jobs through GitHub's artifact
  storage. The cost, stated: `handofs:` is silent too, and the upload steps in the generated workflow are the only sign.

Each is driven in the test module above, so the silence is measured rather than assumed.

### Reading a section, yours or the kernel's

A product's own command body reads its own section through `simplon.manifest.context.section`, the same walk the
kernel's own readers use:

```python
from simplon.manifest import context

ctx = context.current()
packer, blame, got = context.section(ctx.manifest_data(), "build", "packer")
if blame:
    raise ValueError(f"{ctx.manifest_path}: `build: packer:` is not declared")
```

It walks a **path**, because `build:` is shared and a product that wants its own data under a phase has
to nest (the section above). It stops at the first step that is not a mapping and **names that step**:
`buidl: packer:` blames `build`, so a typo in the outer key never reports the inner one as absent.
`got` is what the blamed step held - `None` exactly when it is not declared at all, which is how a
reader tells "the product said nothing" from "the product said the wrong thing". A section declared and
empty is found, not blamed.

**It never raises, and that is deliberate.** Each reader above says something specific
when its section is missing, and si#159 measured that nearly all the sections it measured already refuse
by name and quote the key. An accessor that raised would replace those sentences with one. So it answers the
question and the reader keeps its own refusal - which is also what keeps every refusal countable where
it is written, in [the rules chapter](../../with-what/rules/)'s census.

### `build:` is shared, and `build: targets:` is the kernel's

`build` is the one name that is a **group** and a **top-level data section** at the same time: the
catalogue declares a `build` group, and `build:cmake-files` and `build:dotnet-solution` read their
`targets:` out of a top-level `build:` section. The kernel's own source used to carry a comment saying
the two could never meet. They already do (si#172).

Measured over the same seven manifests si#159 read, two products carry a top-level `build:` section of
their own and no `targets:` in it: cleon's holds `bundle:`, `ant:` and `site:`, and
secure-windows-images' holds `packer:` and `templates:`. Neither is doing anything wrong. The kernel
picked a name that was already taken, and one of those manifests had already written a comment to its
own authors explaining the collision and telling them not to add a `targets:` key.

**The rule, so nobody has to read the source for it again:**

- `build:` is **yours**. Declare it, put what you like in it, and nothing here refuses it. Refusing it
  is what si#159's measurement rules out - top-level keys across those manifests
  are read by product command bodies in repositories this kernel cannot see, so a rule over the top-level
  namespace refuses live products on its first run.
- The kernel reads exactly **one key** out of it, `targets:`, and rules on nothing else in there.
- An **absent** `targets:` means what an absent `build:` means: the source tree is the whole
  declaration. That is not a fallback, it is si#102's design - the directories say what the targets are,
  and `targets:` only adds the dependency edges they cannot show. Driven: a product carrying either of
  those two real sections and placing `build:cmake-files` writes exactly the files a product with no
  `build:` section writes.
- Inside `build:`, the word **`targets` is the kernel's**. If your own build vocabulary has targets -
  cleon's Ant block is one rename away, with `generate_targets:`, `compile_targets:` and
  `package_targets:` - call yours something else. A `targets:` of the wrong shape is refused by name and
  tells you to rename; it is not silent.

### `artifacts:` - what this product builds and hands over

Every entry is one artifact, named, with its **`kind:`** - one of the kinds the catalogue declares, listed
on [the kinds page](../../with-what/kinds/): `image`, `directory` (and `site`, which refines it), `nuget`,
`maven`, `conan`, ... A product cannot add a kind. A task binds one entry to its command's port
([`produces:` / `consumes:`](#binding-artifacts-produces-and-consumes)), and the port accepts an entry of its kind or of a kind that refines it - `release:artifact` reads a `directory`,
so a `site` too; an entry of any other kind is refused with both kinds named.

```yaml
artifacts:
  app:
    kind: image
    registry: ghcr.io/example
    repository: myctl
    dockerfile: Dockerfile
    context: .
  updatesite:
    kind: directory
    registry: ghcr.io/example
    repository: myctl-updatesite
    path: build-out/site        # where it lies once built
    media_type: application/vnd.example.updatesite.v1+zip
  web: { kind: image, local: "myctl-web:local" }   # built by your own script; no kernel task builds it
```

Each kind's keys and their shapes are checked when the manifest loads - a list where a list belongs, a
string or a number where a string does (`tag: 25` is the tag `25`) - and a key the kind does not take is
refused by name, with the nearest key it does take, because otherwise it would be ignored without a word.
What a command NEEDS it is told when it runs, all at once: `release:nuget` needs `registry` and
`path`; `build:nuget-pack` needs `image`, `project` and `path`; `test:nuget` needs `image` and `path`; `build:nuget-config` only `registry`, so one entry
can serve both. The refusal of an unknown key
lists the keys the kind does take; your own code asks `simplon.manifest.artifactsection.is_a(kind, "image")` rather
than comparing `kind` to a string, so a kind that refines `image` is one too. Before si#344 B2 `path:` was called `source:`,
`images:` was a section of its own, and an entry needed no `kind:`; the loader refuses each of those by
name, and `simplon manifest migrate` rewrites all three (it derives a missing kind from the catalogue command
that reads the entry, and refuses by name when nothing does).

### `kind: maven` - the jar

`build:maven-pack` stages the declared Gradle modules into the entry's `path:` as a Maven file repository, and
`release:maven` uploads exactly those files to GitHub's registry and reads each module back
([handing a package over](../../what/handing-a-package-over/)).

```yaml
artifacts:
  jar:
    kind: maven
    registry: maven.pkg.github.com/example/myctl
    image: gradle:9.7.1-jdk21
    group: com.example.myctl
    modules: [core]
    path: build/maven
    tag: 0.1.0-SNAPSHOT         # optional; a constant version, used as written
```

**A `--tag` is the release tag, and the version is its number.** `--tag v1.2.3` stages and uploads `1.2.3`, the
mapping the vsix commands use: both coordinates map the same tag to the same version, so what the pack staged is
what the release finds. Any other `--tag` - `1.2.3`, `sha-1a2b3c4`, `v1.2.3-rc1` - is refused, naming the
`vX.Y.Z` form, because a Maven release version is immutable on the registry and a near miss published cannot be
taken back (si#1216). Without `--tag` the entry's `tag:` is the version, verbatim: a snapshot or a number you
keep yourself is not a release tag and is not mapped.

**`test:maven` is the test result `release:maven` needs** (si#1239). The release rule asks for a test result
about every artifact a release publishes, so `release:maven` is placed with one bound to its `evidence` port:

```yaml
ci:
  test:
    tasks:
      jars: { command: "test:maven", level: component, consumes: { maven: jar }, produces: { test-result: jar-check } }
  release:
    tasks:
      maven: { command: "release:maven", consumes: { maven: jar, evidence: [jar-check] } }
```

It reads what `build:maven-pack` staged at the version `--tag` names (the same mapping), and is green when every
module has `<module>-<version>.jar` and `<module>-<version>.pom`, no jar has a forbidden classifier
(`forbid_classifiers`, default `sources` and `javadoc`), no jar entry matches a forbidden glob
(`forbid_entries`, default `**/*.java`, where `**` is any number of directories), and each POM names its own
artifactId and version. `[]` forbids nothing; leaving the key out keeps the default. A missing file, an
unreadable jar or POM, and nothing staged at the version are red; so is a module list that is empty, because
a verdict about nothing is not green.

**The test and the release cover the whole file set** (si#1239, Marco). The set is every file in a coordinate's
version directory except the checksums (`.md5`, `.sha1`, `.sha256`, `.sha512`, also over an `.asc`): jars of
every classifier, the POM, Gradle's `.module`, and anything else staged there. The forbid rules apply to every
jar in it, so a forbidden classifier staged at all is red; an unreadable file is red with its reason, and so
is a staged checksum that is not exactly the bare-hex digest of a file in the set (a diagnosis of the staging). The record has one run per coordinate, named
`group:module:version`, whose id is `<file>:sha256:<hex>` for every file of the set, sorted and comma-joined.
`release:maven` reads each directory once, holds the set against that record before it asks for the token,
and uploads exactly the bytes of that reading, each followed by its `.md5`, `.sha1`, `.sha256` and `.sha512` as
bare hex computed from those bytes. No staged checksum file is uploaded: only its digest could be checked, and
anything after it would be published untested. Measured on a real `gradle:9.7.1-jdk21` staging: the derived
checksums are byte for byte the ones Gradle wrote. A file added, removed or changed after the test, or a
coordinate the test did not run, is refused before the token, and nothing on disk is read again for the upload. The module's own `maven-metadata.xml`, beside the version directories, is
not uploaded: no test runs it. si#436 measured that GitHub serves metadata of its own when one was uploaded;
that a release with none uploaded resolves is not measured, and the first real upload shows it.

**A re-run uploads only what is missing** (si#1284). A file the registry already holds with the tested bytes is
done, and one that differs refuses the release before any upload:
[releasing](../releasing/#a-dispatch-release-that-stopped-half-way) says what that rests on.

**A snapshot is refused** by `test:maven` and `release:maven` (Marco, 2026-12-19). Gradle stages a snapshot under
timestamped file names (`core-1.0-20261218.213359-1.jar`), and a release publishes only what a test ran, so
`release:maven` is placed for a tagged version: `--tag vX.Y.Z`. `build:maven-pack` still stages a snapshot; its
upload is your own command. Reopen if a product wants to publish snapshots through `release:maven`.

**A Gradle plugin is declared by its id** (si#1239, Marco's option B'). A plugin's marker
`<id>:<id>.gradle.plugin:<version>` sits in the plugin id's group, not in `group:`, and is a POM with no jar,
so it is no module:

```yaml
    gradle_plugins: [com.example.myctl.gradle]
```

Each marker is staged, tested, uploaded and read back beside the modules. Measured with `gradle:9.7.1-jdk21`
(`java-gradle-plugin` and `maven-publish`): a marker's version directory holds its POM and the POM's four
checksums, and no `.module`. `test:maven` holds it to a POM with no jar (a jar staged beside it is red: the POM says there is none) that names its own coordinate and depends on
a module of this entry staged with a jar at the version. A module keeps its jar rule, so a marker never
excuses a missing jar. The staging itself is `build:maven-pack`'s.

**Every build of the composite is staged** (si#1269). firn found that a plugin in an included build never
reached the staging path (firn #1595): a bare `publishAllPublicationsToSimplonStagingRepository` on the command
line selects in the root build only. The kernel's init script runs in every build of a composite, so it
registers a task `simplonStage` in each build's root project, depending on that build's publish tasks and on
`simplonStage` in each build it includes, and the pack runs `gradle simplonStage`. Nothing is declared for it:
a plain, multi-project, nested or `pluginManagement` included build is reached alike, and one without
`maven-publish` contributes nothing (measured with `gradle:9.7.1-jdk21`, with and without
`--configuration-cache`). An included build stages at the version the tag names only if its build script
leaves `-Pversion` alone; one that sets `version` from a property of its own stages at that, and the pack goes
red naming the declared module it did not find.

A measured limit: a cyclic composite (root includes `a`, `a` includes `../b`, `b` includes `../a`) fails with
Gradle's "Circular dependency between the following tasks: :a:simplonStage", rc 1, and stages nothing. The
bare task used to exit 0 there with the included builds unstaged, so failing loudly is kept. Reopen if a
product with a cyclic composite appears.

The cost, accepted: a build-logic build that applies `maven-publish` is staged too, as an undeclared root
module always was. `test:maven` and `release:maven` read only the declared coordinates. Rejected: a manifest
key naming the included builds, run as `:<build>:<task>` - Gradle reads that as an exact path, so it misses a
multi-project included build's subprojects and fails on a build without `maven-publish` (both measured), and
the build's name would be a second source beside `settings.gradle`. Reopen it if a product needs an included
build's publications kept OUT of the staging path. Reading `settings.gradle(.kts)` in the kernel is rejected
too: a Kotlin settings script computes its includes (firn's does), and Gradle answers the question itself.

### The metamodel, for a firn project that builds on it

simplon's metamodel (its packages `manifest`, `pipeline`, `vocabulary` and `catalogue`) is published with every release
as a firn library, `info.zwyssig.simplon:simplon-m2` at the kernel's version, in the Maven registry of the simplon
repository (si#1272). A firn project that extends it reads the jar on the classpath, `firn validate -cp <jar>` or
Gradle's: `firn.toml` can name a dependency by path only (firn's E106).

GitHub's Maven registry answers no reader without a token, for a public package too, so a build that fetches the jar
needs one with `read:packages`, and the network. A container that runs firn with `network: none` reads a jar an earlier
step fetched.

`test:manifest-model` with the jar bound to `library` validates the manifest against it instead of the installed
kernel's copy. The jar has to be the installed kernel's: another version is red with both versions named, and so is a
jar of the same version whose files differ. A jar that is not there is red too, never skipped.

```yaml
artifacts:
  m2: { kind: file, path: build/m2/simplon-m2.jar }
ci:
  build:
    tasks:
      m2: { command: "build:m2-library", with: { image: "ghcr.io/marcozwyssig/firn:v0.28.1" }, produces: { library: m2 } }
  test:
    tasks:
      manifest-model:
        command: "test:manifest-model"
        with: { image: "ghcr.io/marcozwyssig/firn:v0.28.1" }
        consumes: { library: m2 }
```

`build:m2-library` writes the same jar from the installed kernel, with no registry in between; simplon's own release
publishes what it wrote. Without `library` the check stages the installed kernel's metamodel as before, so there the two
are one version by construction.

The project that builds on the library gets it the same way (si#1341). `build:model`, `test:model`, `test:model-verify`,
`test:model-format`, `support:firn-fmt`, `support:firn-regions-move` and `build:model-decorate` take `library` and hand
the jar to firn as `-cp`.
All of them need it, the two format commands too: firn resolves every name before it formats a file. It may be any firn
library, not only simplon's. A jar that is not there, or is no firn library, is red and named before firn starts; firn
itself skips such a jar in silence and then reports each name it cannot resolve. These commands do not compare the jar with
the installed kernel; `test:manifest-model` does.

A library delivered as several jars lies in a directory (si#1457). Gradle fills it with a `Sync` of the runtime classpath, which
brings each jar at the version its BOM names. The same seven commands take that directory as `libraries`, and firn gets
every firn library in it:

```yaml
artifacts:
  libraries: { kind: directory, path: build/libraries }
ci:
  build:
    tasks:
      model:
        command: "build:model"
        with: { image: "ghcr.io/marcozwyssig/firn:v0.34.0" }
        consumes: { libraries: libraries }
```

A jar that cannot be read is red and named, and so is a directory without a firn library. A jar in it that is no firn
library, such as a dependency of one, is named and left out. Which version a jar has is not compared: that is the BOM's
part. `build:model-binary` does not take the directory, since the product's own Gradle build resolves the jars there.

**What firn says about a file outside the product is counted, not shown** (si#1418). A project can build on a library inside
the pinned image, and firn's diagnostics about it quote its lines. If that library is private and the product's CI log
is public, they do not belong there, and nobody can act on them in this checkout. So these commands say
`30 warnings in dependencies outside this product, not shown`; an error keeps its code and the places of it that are the
product's own. Where the project has such a library, output of firn that is no diagnostic is counted too. On your own
machine `DELIVERY_FIRN_DEPENDENCIES=show` shows all of it; in CI it does nothing. A rule the library itself defines and
the product's model breaks is shown whole, with the library's message: it names a place in the product, and says what to
change there.

`build:model-projects`, `test:model-projects` and `build:model-binary` do the same (si#1450). Where a project builds on such
a library, or `library:` names a jar, their output comes at the end of the run and not while it runs, and the logs in
`build/firn/projects/` are written without the library's text. Of a Gradle build you see Gradle's own lines and what the
Java compiler says about your files.

`build:model-decorate` runs the product's own firn, `build/firn/firn`. With `binary: ""` it runs the image's, for an image
that was built with every function the model's selectors call.

```yaml
ci:
  build:
    tasks:
      model:
        command: "build:model"
        with: { image: "ghcr.io/marcozwyssig/firn:v0.28.1", cwd: src/app, network: none }
        consumes: { library: m2 }
      binary:
        command: "build:model-binary"
        with: { image: "ghcr.io/marcozwyssig/firn-builder:v0.28.1", cwd: src/app, bootstrap: "false" }
        consumes: { library: m2 }
```

`build:model-binary` runs Gradle, which decides on the classpath. The command passes the jar's absolute path as the Gradle
property `library`, and the project's build script names that file as a dependency. A file needs no repository, so the
build stays offline and without a network:

```kotlin
dependencies {
    implementation(files(providers.gradleProperty("library").get()))
}
```

A script that writes the path itself, `files("../../build/m2/simplon-m2.jar")`, works too. Bind `library` all the same:
Gradle skips a file that is not there, and the build is green without the library.

### `tag_from:`: a tag the build computes

A product whose version falls out of its own build has no constant `tag:`, and nobody to type `--tag`. Its
`kind: directory` or `kind: image` entry, or its `assets:` entry, says where the build wrote it (si#1286):

```yaml
assets:
  bundle:
    source: "build/dist/*.zip"
    tag_from: { file: build/dist/coordinates.env, key: RELEASE_TAG }
```

`file:` is a file of `KEY=value` lines under the product root, read when the command needs the tag, and taken as written (no
quotes, no `export`). `--tag` wins over it, `tag:` and `tag_from:` are not declared together (where a site
includes the package at a constant `tag:`, that is a second entry for the same package), and for an image it stands
before the derived `VERSION`. A tag is printable ASCII. Quotes and a comment behind the value are refused, not cut off. A missing file, a missing
key, one written twice and an empty value are red, each naming the file and the key: none of them falls back to
another tag.

### `kind: image` - the container image

`build:image`, `test:image` and `release:image` read one `artifacts:` entry of
`kind: image`, bound per command - `produces: { image: app }` on the build, `consumes: { image: app }` on
the test and the release - because a product may build more than one:

```yaml
artifacts:
  app:
    kind: image
    registry: ghcr.io/example
    repository: myctl
    dockerfile: Dockerfile
    context: .
    tag: latest                 # optional; `--tag` overrides it, and `tag_from:` may stand in its place
    build_args:                 # optional; yours, on top of the two the kernel derives
      PYTHON_VERSION: "3.12"
```

The first four are required of every image you publish: the reference the build tags is the reference the
release pushes, and an unqualified name is one docker resolves against Docker Hub. `dockerfile` and `context` must stay under the product root - `context: /` would stream your
whole filesystem to the daemon as a build context.

**`local:` is a further name on this machine (si#1056).** `build:image` tags the image with it beside the
registry reference, so what names it locally, a lab topology or a compose file, finds the image just
built. An entry with `local:` and neither `registry:` nor `repository:` never leaves the machine: it is
built and tested under that name alone, a `--tag` does not rename it, and `release:image` refuses it. One of
the two registry keys alone is refused as a mistake. With `platforms:`, the platform of the docker daemon
gets the local name. An entry with `local:` and nothing to build from is an image your own code builds, and
no kernel command touches it.

```yaml
artifacts:
  router:  { kind: image, registry: ghcr.io/example, repository: router, dockerfile: router/Dockerfile, context: router, local: "router:local" }
  sidecar: { kind: image, dockerfile: sidecar/Dockerfile, context: sidecar, local: "sidecar:local" }
```

**`VERSION` and `REVISION` are passed on every build, and you do not declare them.** The kernel derives
them from *your* checkout - `git describe --tags --always --dirty` and `git rev-parse HEAD` - so the
image built on a laptop carries its provenance exactly as the one built in Actions does. Declare either
name in `build_args:` and yours wins; a Dockerfile that declares neither `ARG` ignores both at no cost.
The two are missing, with a warning, only when there is no checkout to ask - an exported tarball - and
your Dockerfile's own `ARG VERSION=dev` then stands rather than being overwritten with a placeholder.

**A `--tag` that is a release version (`vX.Y.Z`) is the `VERSION`.** A release that builds and pushes the
image before it cuts the tag would otherwise stamp the release before it, because `git describe` cannot
name a tag that does not exist yet. The image gets what `describe` will answer once the tag is cut at this
commit (`v1.3.0`, or `v1.3.0-dirty` from a dirty tree). Any other tag - `latest`, `sha-1a2b3c4` - leaves
the derived `VERSION` alone, and a `build_args: VERSION:` still wins over both.

{{< callout type="info" >}}
A shallow CI clone has no tags, so `git describe` falls back to the short commit. For a build with no
`--tag` or a tag that is not `vX.Y.Z`, check out with `fetch-depth: 0` if you want the release tag in the
label; a `vX.Y.Z` `--tag` is stamped as it is and needs no tags in the clone.
{{< /callout >}}

**`SYSTEM_PACKAGES_APT`, `SYSTEM_PACKAGES_APK` and `SYSTEM_PACKAGES_BREW` are derived from
`system_packages:`** the same way: one argument per manager the section declares, its entries joined by
single spaces (a pinned entry as `name=version`), passed on every build. A `build_args:` entry of the same
name wins for the image that declares it, and only for that image: in a bake its context targets keep the
derived list, exactly as a `build_args: VERSION:` override stays with its own image. To narrow the list for a
base image as well, override it on that image too. A manager the section does not declare gets no argument at all, not an empty one. The
Dockerfile carries the line, not the list, and guards it:

```dockerfile
FROM python:3.12-slim-bookworm AS runtime
ARG SYSTEM_PACKAGES_APT
RUN apt-get update && apt-get install --no-install-recommends -y ${SYSTEM_PACKAGES_APT:?declared in system_packages.apt} \
    && rm -rf /var/lib/apt/lists/*
```

The guard is not decoration. Measured, a build argument the Dockerfile does not declare with `ARG`
arrives empty, with no warning, and `apt-get install -y` with no package exits 0: without the `:?` a
forgotten `ARG` line, a build that passed no argument and a manifest with no `apt:` list each build a
green image without the packages. With it, each is a red build at the line that needs the list. The
kernel never looks inside your Dockerfile; the guard is yours.

Only the kernel's image commands pass these arguments: `build:image`, and `release:image` when it bakes the
platforms of an image that declares `platforms:`. A builder of the same Dockerfile outside it - a compose
`build:`, your own `docker build` - gets none and stops at the guard until it passes
`--build-arg SYSTEM_PACKAGES_APT=...` itself or uses the image `build:image` built.

`release:image` asks the **registry** whether the tag arrived before it reports success. A push whose
result nobody reads is the same defect as a report nobody reads, and this project has shipped that twice.
The question goes through `oras` - the tool the kernel provisions anyway - and not through a docker
client, because `docker manifest inspect` answers out of `~/.docker/manifests/` and will confirm a tag
that only ever existed on your machine.

##### A version's tag stays

The tag of a release version (`vX.Y.Z`) stays on the image it was first pushed with (si#1460), as PyPI keeps the first wheel of a
version. Before a push `release:image` asks the registry for the tag:

- **It is not there:** the image is pushed.
- **It is there with the same image:** nothing is pushed, and the command is green, so a re-run gets past it. `also:` is set as always.
- **It is there with another image:** red, with both digests, and nothing is pushed. A build gives other bytes each time, so re-run
  the failed jobs only and not the whole release, or release the next version.
- **The registry does not say:** red, and nothing is pushed.

`--dry-run` asks the same and says what the release would do. It is logged in nowhere, so for a private package it may get no answer; it
says so and goes on. Every other tag goes on moving: `latest`, `sha-<7>`, and `1.4.0` without the `v`.

##### Further tags of the same image

Two tags of the same bytes are one publish (si#994): `with: { also: [latest] }` sets each further tag in
the registry on the digest the primary tag was read back with, after the evidence check, and reads every
one back against that digest. Nothing is built or tested a second time, so `latest` and `sha-<7>` name one
index; a second build under the other tag would not, because a multi-platform bake changes the platform
digests (si#789).

**On ghcr.io, `release:image` then asks GitHub about the package (si#1127).** It must be linked to the
repository the release runs for (`GITHUB_REPOSITORY`, else origin's), because a package takes the access of
the repository it is linked to. A package linked to another repository, or a public one linked to none, is
red after the push. For a **private** package GitHub names no repository to the run's own token even when it
is linked (measured on firn's v0.27.0 release), so there the link is said to be NOT judged, as a warning, and
the run goes on; check it once in the package settings. The usual cause is an `org.opencontainers.image.source` label inherited from a base
image: an image built `FROM` firn's claims firn's repository unless it sets its own. The way out is one
setting on the package (Package settings, connect the repository), and so that a new package links itself,
the label in your Dockerfile:

```dockerfile
LABEL org.opencontainers.image.source="https://github.com/<owner>/<repository>"
```

The visibility is reported, and held only when the entry declares it, as `private` or `public`:

```yaml
artifacts:
  app:
    kind: image
    # ... registry, repository, dockerfile, context as above
    visibility: private       # optional, ghcr.io only; red after the push when the package is not
```

A question GitHub does not answer (a token without `read:packages` by hand, a package that does not grant
the repository access in a workflow) is red too: a push nobody could check is not reported as published.

If `registry:` does not name `ghcr.io`, no GitHub token is minted for it. The push then uses whatever
credential your own `docker login <host>` stored, and a rejection says so instead of pointing at
`gh auth refresh`, which would mean nothing on someone else's registry.

#### Several platforms, and an image built from another one

Two optional keys turn one entry into a multi-platform image (si#347):

```yaml
artifacts:
  toolchain:                      # never published; only ever an input
    kind: image
    registry: ghcr.io
    repository: example/toolchain
    dockerfile: deploy/builder/Dockerfile
    context: .
    tag: "25"
  app:
    kind: image
    registry: ghcr.io
    repository: example/app
    dockerfile: Dockerfile        # starts `FROM ghcr.io/example/toolchain:25 AS build`
    context: .
    platforms: [linux/amd64, linux/arm64]
    contexts: [toolchain]
```

**`platforms:`** sends the build through `docker buildx bake` with a builder called `simplon` (created
with the docker-container driver the first time, and never made your current builder; it runs the BuildKit the kernel names by digest, and one that runs another is made again with its cache, unless a build is using it). `build:image`
loads each platform into the daemon under its own reference - `ghcr.io/example/app:1.0-linux-arm64` - and
tags the host's own platform under the plain reference too, so anything that runs the image by name still
does. `build:image` and `test:image` both take `platform:` to work on one declared platform only - pin
`platform: linux/amd64` with `with:` on the commands a developer and CI run every day, so they stay one
native build on a host with no emulator. `platform: native` (si#675) is the docker daemon's own platform,
read when the command runs and said, so one manifest serves an amd64 and an arm64 machine; a daemon that
does not say which it has, or an image not declared for it, is red. Docker is told that platform by name, so a
`DOCKER_DEFAULT_PLATFORM` on the machine changes nothing. `release:image` refuses until every declared platform has been
built: run `build image` without `platform:` before it. It then pushes **one manifest list**, fetches the
index from the registry and looks for every declared platform in it - a tag that resolves but lost a
platform is red - and holds each platform's manifest digest against the one the build recorded. Before the push
(si#1448) the builder makes each platform's image once more, without sending it: with its cache warm that takes a moment and gives
exactly the images the smoke ran. Where the cache was pruned in between it is a second build, and nothing is pushed, because
nothing ran those images. The push itself then only sends, and has a limit like every upload: two minutes and the bytes of all
platforms at 64 KB/s. An entry without `platforms:` builds and pushes with exactly the argv it
always had.

**A build that reads a private registry** (si#1360) names the secret on the image, and the Dockerfile mounts it
for the one line that needs it:

```yaml
artifacts:
  app:
    kind: image
    # registry, repository, dockerfile, context as above
    platforms: [linux/amd64, linux/arm64]
    secrets: [MAVEN_TOKEN]          # names, never values
```

```dockerfile
RUN --mount=type=secret,id=MAVEN_TOKEN,env=MAVEN_TOKEN ./gradlew build
```

The value goes to docker through the environment, as a build secret: it stands in no build argument, layer,
history entry or bake file, for whatever platform the build is. It is read from the variable of the same name; a
derived workflow fills that from the Actions secret of the same name, for the steps that build this image and no
others. The launcher carries the name, so re-render the launchers after adding or changing one. `GITHUB_TOKEN` is the token the kernel uses anyway (the variable, else `gh`). A variable that is not set,
or empty, is red before the build, because docker would mount an empty secret and stay green. What your own `RUN`
line prints or writes is yours: a tool that copies the token into a file leaves it in the layer. A new value alone does
not run a cached line again.

**A pull request from a fork gets no Actions secret, and neither does one from Dependabot**, so the build of such an image
is red there, before it starts. For Dependabot, store the secret a second time under the repository's Dependabot secrets.
For forks there is no such place, and no key leaves a command out for them alone. If you take pull requests from forks,
take the build and what consumes it out of ci.yml: `ci: { cadence: nightly }` runs them every night on the default
branch, `ci: { skip: "<why>", cadence: tag }` in the release only.

**Was this image built from what is checked out?** (si#675) `test:image-provenance` compares labels of the
image in the daemon with git. Your Dockerfile writes them, from the `REVISION` every build is handed:

```dockerfile
ARG REVISION
ARG SOURCE_TREE
LABEL com.example.app.revision=$REVISION com.example.app.tree=$SOURCE_TREE
```

```yaml
provenance:
  command: "test:image-provenance"
  level: system
  consumes: { image: app }
  with: { revision: com.example.app.revision, tree: com.example.app.tree }   # optional: source: <the label with the repository's address>
```

Another commit is red, and both are named. An image without the label, a checkout with uncommitted or untracked files and
a checkout with no commit are red as "cannot tell". `REVISION` is the commit whatever was changed on top of it, so
`SOURCE_TREE` says how the tree was when the image was built: `clean`, or `dirty` with a changed or an untracked file
(an ignored one does not count). `dirty` is red, and an image without that label is "cannot tell", as is `unknown`, which
the build hands over when git does not say. Each image gets it only when its own Dockerfile declares it, an image of `contexts:` too. Without `tree:` the check still compares the commit, and says that it did not ask this. Use a label name of your own: the standard
`org.opencontainers.image.revision` is inherited from the base image and then names a commit of the base.
With `platforms:` every platform is asked, or the one `platform:` names.

**A base image on ghcr.io** (si#1235). When the Dockerfile of the build, or of a context baked alongside,
names the host `ghcr.io` (bare, with a path or with a port) on a line that is not a comment, or in its
`# syntax=` directive, or a build argument does, `build:image` logs in to ghcr.io with the GitHub token for the
build alone. That covers a `FROM`, an `ARG` default a `FROM` expands, `COPY --from=` and `RUN --mount=from=`. The
login goes into a docker config of its own, which is deleted when the build ends, green or red. A builder
resolves a `FROM` against the registry, and a release job keeps no login of its own (si#1135), so a private base
image needs this. The derived workflows hand the `build image` step the run's `GITHUB_TOKEN` (`token: github`)
and its job `packages: read`; the package also has to grant the repository Actions access (Manage Actions
access, role Read).

- For the whole build that config holds **only the ghcr.io login**: every other stored login is left out
  (`auths`, `credsStore`, `credHelpers`), a Docker Hub login included, so pulls from Docker Hub are anonymous
  for that build and count against the anonymous rate limit.
- On a developer machine the token is `GITHUB_TOKEN`, else `gh auth token`, and it replaces your own
  `docker login ghcr.io` for the build. A gh login without `read:packages` therefore cannot read a private base
  image even when your stored docker login could: run `gh auth refresh -h github.com -s read:packages`.
- With no token the build runs as before, on this host's own docker config, and says so. A login that ghcr.io
  refuses, or that does not finish, is red before anything is built. A build that names no GitHub host asks for
  no token and says that no login was attempted.

**A file copied out of a published image** (si#1276). `build:image-file` handed a `tag` reads the image published
under it (`source: registry`), the release's copy after `release:image` included. On ghcr.io it logs in with the
GitHub token for the copy alone, in a docker config of its own that is deleted when the copy ends. The derived
workflows hand its step the run's `GITHUB_TOKEN` (`token: github`) and its job `packages: read`; the package has to
grant the repository Actions access with role Read.

- With no token, and also with a login ghcr.io refuses (a wrong token, a token without `read:packages`) or that
  does not finish, the copy warns with the login's own words and reads anonymously. `build:image` is red on a
  refused login instead. The copy goes on because a public package reads without any login, so a refusal does
  not mean the copy will fail.
- A private package then answers `unauthorized`, and the copy is red. The message names both causes (the tag is
  not published, or this host may not read it) and the way to read it: `gh auth refresh -h github.com -s
  read:packages` on a host, or in a workflow `permissions: packages: read` and Actions access with role Read.

**`contexts:`** names other `kind: image` entries of `artifacts:` that the Dockerfile starts `FROM`. The name the
`FROM` line uses is not typed again: it is the named image's own `registry/repository:tag` (its `tag:`,
or the derived `VERSION` when it declares none), so the two cannot drift apart. With `platforms:`, the
named image is built in the same bake, for the same platforms, with no tag and no output, so it is
supplied per platform and never pushed anywhere. Without `platforms:`, the plain `docker build` resolves
`FROM` in the daemon, so the named image has to be built first, and a build that would otherwise try to
pull it is refused with the command that builds it.

**Emulation is your host's business, and simplon says so rather than doing it.** Building arm64 on an
x86_64 runner needs QEMU registered in the kernel - a privileged, host-wide change that lasts until
reboot. simplon reads which platforms its builder can run, warns about any it cannot, and names the one
command that registers them:

```sh
docker run --privileged --rm tonistiigi/binfmt:qemu-v10.2.3 --install arm64
```

That registration **lasts until the host reboots**. On a runner that should keep building arm64 after a
restart, register the handlers persistently instead - the distribution's `qemu-user-static` (with
`binfmt-support` or systemd-binfmt), which re-registers them at boot. After either, `docker buildx rm
simplon` lets the builder be created again so it sees them.

The warning alone does not stop the build, and the build may pass: BuildKit can emulate its `RUN`s on its
own. Running the image on that platform is what then fails, with `exec format error` (firn measured that
46 minutes into a release). A Dockerfile that cross-compiles (`FROM --platform=$BUILDPLATFORM`) needs no
emulator to build at all, so a build is not refused for the builder's list alone.

**An image your tests run on a platform is refused before the build when this host cannot run it**
(si#546). simplon reads that from the manifest: a `test:image` command that consumes the image with
`platform: <p>` runs it on `<p>`, and one without `platform:` runs it on every declared platform. For each
such platform being built, other than the daemon's own, simplon runs a small pinned image with
`docker run --platform <p>` first. If that answers `exec format error`, the build is refused in seconds,
naming the test commands and the command that registers the emulator. If the probe fails for another
reason (no network for its pull, say), there is no verdict: simplon says so and builds.

buildx itself is required: the static docker CLI simplon can bootstrap carries no
plugins, so install `docker-buildx-plugin`, or use `docker/setup-buildx-action` in a workflow.

A **GitHub-hosted runner** is set up fresh for every job, so the generated workflow's job needs its own
`docker/setup-qemu-action` (and `docker/setup-buildx-action`) step before `build image`; simplon generates
neither.

#### A file from outside, fetched once and handed to the build

A Dockerfile that downloads an archive itself cannot build offline, and it downloads the archive again
whenever the builder's cache is pruned. A `kind: file` entry lets simplon do the download instead
(si#343). `build:fetch` checks the file's sha256 and leaves it under `path:`, and an image whose
`contexts:` names the entry is handed the file's directory as a build context under the entry's name:

```yaml
artifacts:
  gradle-dist:
    kind: file
    path: build/dist/gradle.zip     # git-ignored; the build context is build/dist
    url: https://services.gradle.org/distributions/gradle-{version}-bin.zip
    sha256: acd53f1edaf02f1a8ff99879f8a34b302661a057d9b063ae9e35b552f804d20a
    version_from: { file: gradle/libs.versions.toml, key: versions.gradle }
  toolchain:
    kind: image
    # ... registry, repository, dockerfile, context as above
    contexts: [gradle-dist]         # RUN --mount=type=bind,from=gradle-dist,source=/gradle.zip,...
```

```yaml
ci:
  build:
    tasks:
      gradle: { command: "build:fetch", produces: { file: gradle-dist } }
      toolchain: { command: "build:image", produces: { image: toolchain } }
```

- **`version_from:`** is optional. It names a TOML file under the product root and a dotted key in it,
  and `{version}` in `url:` is replaced by that value, so the version is written in one place. A
  `{version}` without `version_from:` is refused, and so is a `version_from:` with no `{version}` in the
  url.
- **`mirrors:`** is optional (si#1299): a list of urls the same file is fetched from when `url:` does not
  deliver, for a publisher that prunes old releases.

  ```yaml
      url: https://example.org/releases/tool-{version}.iso
      mirrors: ["https://mirror.example.net/tool-{version}.iso"]
  ```

  `url:` is asked first, then the mirrors in the order written. Each is asked once, and only the last one again when it gives no answer
  (si#1444), so a silent url does not keep its mirror waiting for minutes. A 404, any other HTTP error, no
  connection, a stalled or a truncated download asks the next one; when none delivers, the run is red and
  names what each answered. **A source that sends a file with another sha256 ends the run red**, and no mirror
  is asked after it: other content under a declared url is a finding, not an outage. When a mirror steps
  in, the run is green with a warning that names it. A later run that finds the file in place or in the
  download cache asks no source and only says where the file came from. With `version_from:` every mirror
  writes `{version}`, as `url:` does. An empty list, a url named twice, a malformed url and a mirror that is not
  https are refused. A fault of this machine (a full disk, a directory it may not write) is red at once and
  asks no mirror.

  **A mirror is not tested while `url:` delivers**: a wrong tag or name in it shows on the day it is needed.
  So test it by hand once, when you write it: put a name that does not exist into `url:`, keep only the
  mirror to be tested, delete the file under `path:`, and run the command that places `build:fetch` without the
  download cache, `DELIVERY_DIST_CACHE=off ./<product>.sh build <command>`. The run has to be green and say `the
  mirror ... stepped in`. Then restore the entry.

  **A mirror may be an asset of the product's own release**, a private repository's too. Write the url the
  browser shows, `https://github.com/<owner>/<repo>/releases/download/<tag>/<name>`: `build:fetch` reads it
  through GitHub's API with the run's token, or with `gh`'s by hand. The product's own repository is
  `GITHUB_REPOSITORY`, else origin's; no other mirror gets a token, `url:` gets one only through `token_from:`
  (below), and none follows a redirect. A derived step gets `GITHUB_TOKEN` only where the entry names such a mirror, and its job needs no
  more than `contents: read`. Without a token the mirror is asked anonymously, which is enough for a public
  repository, and a 404 is reported with why no token was sent. Any other spelling (`www.`, a query,
  `releases/latest/download/`) is no asset to the kernel and gets none; its 404 says so.

  **Only `build:fetch` holds that token.** `build:compile`, `test:host-gradle` and `build:msi` fetch what
  `toolchains:` names in the step that runs your build, so they read none, not even one the host has. With
  such a mirror, place a `build:fetch` of the entry before them in the same job: the file it leaves in place or in the
  download cache is a hit for them. For a `build:compile` with cells of its own, the `platforms:` (or `cadence:` with
  `runner:`) moves to an aggregate that holds both, because a cell of the leaf alone runs only the leaf:

  ```yaml
  sdk: { command: "build:fetch", with: { name: sdk } }
  app: { command: "build:compile", with: { name: app, tool: gradle, target: nativeCompile, toolchains: [sdk] } }
  native:
    depends_on: [sdk, app]
    stop_on_failure: true
    help: "Fetch the SDK and compile the app on each platform."
    ci: { platforms: [macos-arm64, windows-x64] }
  ```

  **Not covered**, so such a mirror is asked without a token there: a `ci: prepare:` command (which does get the secret
  `token_from:` names, si#1370), and a `build:fetch`
  inside the aggregate `website: by:` names, which the `docs` job runs as one step.
- **`token_from:`** is optional (si#1057): the name of the secret `url:` is read with, for a release asset of
  **another** repository on github.com, a private one's.

  ```yaml
    tool:
      kind: file
      path: build/dist/tool.bin
      url: https://github.com/acme/tools/releases/download/v1.4.0/tool.bin
      token_from: TOOLS_TOKEN      # the name of the variable, never the token
      sha256: acd53f1edaf02f1a8ff99879f8a34b302661a057d9b063ae9e35b552f804d20a
  ```

  The token must be allowed to read that repository's contents: fine-grained with `Contents: read-only` on it, or a
  classic one with `repo`. By hand, export it as `TOOLS_TOKEN`. In a derived workflow the step that fetches the entry,
  and no other, gets it from the Actions secret of the same name; do not repeat it under `env: pass:`. The launcher
  carries the name, so re-render the launchers after adding or changing one.

  `build:fetch` sends the token to GitHub's API for that repository only, never to the storage GitHub redirects to and
  never to a mirror. Without the variable the url is asked without a token, which is enough for a public repository, and
  a 404 names the variable. With it, the run tells "the token does not see the repository" from "the release or the asset
  is not there"; a repository that does not exist and one the token may not see are one answer from GitHub. A url that is
  no release asset on github.com refuses the key. What "Only `build:fetch` holds that token" and "Not covered" say above
  holds for this token too, except that a `ci: prepare:` command gets it (si#1370).
- **`executable: true`** is optional (si#1371): `build:fetch` leaves the file executable for everybody who may read it,
  for a tool a later step runs. It holds after a download, out of the download cache and for a file already in place.
  Without the key a file is written with the mode a plain write gives, because an image build's layer cache counts the
  mode. Taking the key out again does not change a file already in place: delete it, and the next fetch writes it so. So
  adding the key rebuilds, once, the layers of an image that takes the file. On Windows the file's suffix decides whether
  it runs, and the key changes nothing. An entry without `url:` is refused with it, since nothing would read it.
- **The sha256 belongs to one file.** When the version moves, the download arrives with another
  checksum. Nothing is stored, and the run is red and names both the checksum and where the version was
  read from.
- **A file already there with its checksum, fetched from the url the manifest names now, is not fetched
  again**, and the run says so. A file there with another checksum, such as the archive of an older
  version, is replaced. The url is part of the match (si#493): each fetched file and each cache entry
  carries a record beside it, `<file>.url`, naming the source that delivered it (`url:` or a mirror), and
  a file whose record names a url the entry does not, or none, is
  fetched again so the checksum rules on what the url serves now. A moved version with the old sha256 is
  therefore red even when the old archive is still there.
- **A download cache outside the tree keeps the file across `clean`, checkouts and CI jobs** (si#600). It
  lives at `DELIVERY_DIST_CACHE`, else `$RUNNER_TOOL_CACHE/simplon/dist` on a CI runner, else
  `${XDG_CACHE_HOME:-~/.cache}/simplon/dist`, keyed `<sha256>/<file name>`; `DELIVERY_DIST_CACHE=off`
  turns it off. A hit is copied beside `path:`, its sha256 checked again on the copy, and renamed into
  place without a download. A miss downloads as before and then copies the verified file into the cache.
  Both leave the file with the mode a plain `open()` gives it under the caller's umask (typically
  0644), as every fetched file gets, because BuildKit's layer cache key includes the mode. The cache
  entry takes that mode too (si#669), so another uid sharing the cache can read it back. A cache fault
  (an unreadable entry, a wrong checksum in the cache, a cache that cannot be written) is a warning and a
  miss, never the verdict, and the log says which of four things happened: restored from the download
  cache, fetched and stored in it, fetched with the cache not written, or fetched with the cache off. On
  the container route the launcher creates the host's cache directory and mounts it at `/cache/dist`; a
  directory it cannot create, or a path with a colon, is one warning and the cache is off for that run.
  The Windows launcher mounts no cache and passes `off`.
- **A derived job on a GitHub-hosted platform cell carries that cache across runs** (si#1265). Such a
  machine starts with an empty `$RUNNER_TOOL_CACHE`, so for every `toolchains:` file its leaves name in
  `with:`, the job restores `<cache>/<sha256>/` with `actions/cache/restore` right after its arch check,
  keyed `simplon-dist-<sha256>-<hash of url, file name and mirrors>` (what an entry must match to be used), and
  saves it last, whatever the verdict, when the restore missed. An entry is taken only when it holds exactly the
  expected files (si#1389), otherwise a warning says so and the file is downloaded. What is taken is checked like any hit.
  A cold cache still downloads. A source that gives no answer, or a 429, 502, 503 or 504, is asked again up to three times (si#1444), and a
  failed download says the url, how often it was asked, the seconds it took and what the cache held. Only platform cells get this: a job on another
  GitHub-hosted kind (`github-ubuntu`) starts empty too and stays uncached, which a stalled download
  turning such a job red would reopen.
- **`build:image` consumes the file without a `consumes:`.** The loader derives the binding from
  `contexts:`, so an aggregate that plans the image before the fetch is refused. So is an image whose
  file no command fetches. Writing `consumes: { file: ... }` on the image command is refused, because
  `contexts:` already says it.
- **The firn editor's binary is a file an image can take too** (si#1128). `build:editor-binary` writes it at
  `editor/build/firn/firn`, so that is the entry's `path:`:

  ```yaml
  artifacts:
    editor: { kind: file, path: editor/build/firn/firn }
    app: { kind: image, contexts: [editor], ... }
  ci:
    build:
      tasks:
        editor-binary: { command: "build:editor-binary", with: { image: ... }, produces: { file: editor } }
  ```

  `build:image` then refuses a binary that is not current, before docker starts, and names the files that changed, by project, and
  the command that builds it. Current means by content: the files git tracks or would track in `editor/` and in every
  project it depends on, directly or not, are those the build read; what firn and Gradle write there (`build/`, `.gradle/`,
  `.firn-cache/`, at any depth) counts only where git tracks it, so a new source folder named `build` counts once it is
  added with `git add`. A commit that touches none of them leaves the binary
  current, and an edit you have not committed does not. In a workflow, a binary that another job of the run handed over
  comes without the record of its sources: it is taken as it is, and a warning says `freshness NOT CHECKED`. A new builder image version alone does not make it stale.
- **A file context needs BuildKit** (`--build-context`), the builder that `docker build` uses since
  Docker 23 and the one the kernel image carries.

#### A directory of your own tree, handed to the build under a name

`build_contexts:` maps a name to a directory under the product root, and `build:image` passes each as
`--build-context <name>=<directory>` (si#664) - with `platforms:`, as a context of every bake target that
builds the image. A Dockerfile reads it with `COPY --from=<name>`:

```yaml
artifacts:
  frontend:
    kind: image
    # ... registry, repository, dockerfile, context as above
    build_contexts:
      backend-api: src/backend/api  # COPY --from=backend-api openapi.json ./
```

The path is relative to the product root, not to `context:`, and must stay under it, like `context:`. A
directory that does not exist is named before docker is started. A name that `contexts:` already uses is
refused, because the build takes one context per name.

#### A file attached to a GitHub Release, under a name and a checksum

A `kind: file` entry may carry an optional **`asset_name:`**, the name `release:github-attach` publishes
the file under (si#553). `{tag}` in it is replaced with the command's `tag`. A second entry of the kind
`release-assets` is where the command records what it attached; it takes a `path:` and no other key.

```yaml
artifacts:
  firn-amd64: { kind: file, path: build/files/firn-linux-amd64, platform: linux/amd64,
                asset_name: "firn-{tag}-linux-amd64" }
  firn-arm64: { kind: file, path: build/files/firn-linux-arm64, platform: linux/arm64,
                asset_name: "firn-{tag}-linux-arm64" }
  firn-assets: { kind: release-assets, path: build/release/assets.json }
```

```yaml
ci:
  release:
    tasks:
      attach:
        command: "release:github-attach"
        consumes:
          files: [firn-amd64, firn-arm64]
          evidence: [firn-amd64-runs, firn-arm64-runs]    # the test:file results about these files
        produces: { release-assets: firn-assets }
```

- **Each upload has a line before and after it, a limit and one more try** (si#1441), here and in `release:asset`: 30 seconds and what the file takes at
  64 KB/s. What the release holds then decides: a complete file with the right sha256 is done, and a half or foreign one is deleted and sent again.
- **`asset_name` is required only by `release:github-attach`.** `build:fetch`, `build:image-file` and
  `test:file` ignore it, so an existing entry is unchanged. A file bound to `attach` without one is
  refused, because the path's basename carries no tag.
- **GitHub keeps `A-Z a-z 0-9 _ . + @ -` and rewrites the rest**, so a name with another character, an
  empty one or one that starts with `.` is refused when the command runs, before GitHub is asked.
- **Each file is attached with `<asset_name>.sha256`**, in `sha256sum -c` format, and the draft ends up
  holding exactly the bound files and their sidecars. The URLs in the `release-assets` record are
  public only after `release:github-publish`.
- **The files must be the tested ones.** The `evidence:` results are compared with each file's path and
  sha256 before any upload.
- **The PDFs of `build:documents` and the test report need no entry here** (si#1476). `release:github-publish` attaches them right before it
  publishes. `with: { documents: false }` and `with: { report: true }` or `{ report: false }` on that command change it:
  [what a release carries](../releasing/#the-documents-and-the-test-report-of-a-release).

#### A binary compiled from your source, for the host's platform

A **`kind: binary`** entry is a file the source compiles into, for one platform (si#447). It refines
`kind: file` and adds no key: `path:` is where the toolchain writes the binary, `platform:` is the
`<os>/<arch>` it is built for, and `asset_name:` is the name a release attaches it under. Because it is a
file, everything that reads a file reads it too: `release:github-attach` attaches it with its `.sha256`, and
`test:file` runs it. Declare one entry per platform, as for a file copied out of an image.

`build:compile` produces it. It runs the toolchain `tool:` names, and only for the platform of the host the command
runs on: a native compiler such as GraalVM's native-image does not cross-compile. Gradle runs on that host: the one the
host has, or, given **`toolchains:`**, toolchains it fetches pinned by url and sha256 (si#1233).
[CMake and .NET](#a-c-or-net-binary) run in the kernel's container.

```yaml
artifacts:
  firn-linux-amd64:
    kind: binary
    path: src/java/firn-cli/build/native/nativeCompile/firn
    platform: linux/amd64
    asset_name: "firn-{tag}-linux-amd64"

ci:
  build:
    tasks:
      native:
        command: "build:compile"
        produces: { binary: firn-linux-amd64 }
        with:
          tool: gradle
          target: ":firn-cli:nativeCompile"
          args: [--no-daemon, --console=plain]
```

- **`tool:`** names the toolchain: `gradle`, `cmake` or `dotnet`. **`target:`** is what it builds
  (for Gradle, the task) and **`args:`** follow it, one list item per argument, verbatim but for `{tag}`.
  **`cwd:`** is the directory under the root the build runs in, and **`timeout:`** the seconds it may take
  (3600 when left out). There is no free command line: a toolchain the kernel does not run yet is one line in
  the kernel.
- **`{tag}` in an `args:` item is the version** (si#1253), so the binary can say the version its smoke expects:
  `args: [-PfirnVersion={tag}]`. It is replaced with **`tag:`** (`--tag` on the command line; `release all
  --tag` and the release's host job hand it on), else with the version the product's own git checkout derives,
  the same resolution `test:host-file` uses for `{tag}` in `expect:`. With neither, the command is refused and
  names `--tag`, rather than stamping a binary with no version. `args:` without `{tag}` need neither. The log
  line shows the arguments as they ran, after the replacement.
- **Without `toolchains:`, the host's toolchain runs:** the build's own `gradlew` (`gradlew.bat` on Windows)
  in `cwd:` when there is one, otherwise `gradle` on the PATH.
- **`platform:` is `<os>/<arch>`**: the os one of `linux`, `darwin` and `windows`, the arch `amd64` or
  `arm64`. Another value is refused when the command runs, because the body could not check the file
  against it. A binary declared for another platform than the host's is refused before anything is fetched
  or compiled, so a binary is never written under another system's name.
- **The file under `path:` is this run's.** It is removed before the build, so Gradle reruns the task that
  writes it and nothing left by an earlier run can pass for the new binary.
- **Red is red.** A toolchain that fails, does not finish within `timeout:` or cannot be started; a green
  toolchain that left no file at `path:`; and a file whose ELF, Mach-O or PE header names another platform:
  each fails the command. A green run names the file's size and sha256.
- **A test level runs against it.** `test:suite` takes an optional `binary` input port: a gate command with
  `consumes: { binary: <entry> }` hands its suite the binary's absolute path in `SIMPLON_BINARY` and its
  platform in `SIMPLON_BINARY_PLATFORM`, and the suite starts it from there. Before any test runs, the gate
  refuses a binary declared for another platform than the host's, one that is not at its `path:` yet, and a
  file whose header names another platform. Unbound, the gate sets neither variable.
- **It checks the format and the architecture, not that the binary runs.** A musl binary is `linux/amd64`
  and still cannot start on a glibc host; running it is `test:file`'s job, `test:host-file`'s on macOS and
  Windows (below), or the smoke run of the release.

##### A C++ or .NET binary

`tool: cmake` and `tool: dotnet` compile in the kernel's `cpp` and `dotnet` images, the ones
[`toolchain:`](#a-build-in-a-toolchain-by-name) names (si#1285). The host needs docker and no compiler:

```yaml
product: nativeshop
words: 2
artifacts:
  tool-linux-amd64: { kind: binary, path: build/src/tool/tool, platform: linux/amd64 }
  app-linux-amd64: { kind: binary, path: build/publish/App, platform: linux/amd64 }
ci:
  build:
    tasks:
      tool:
        command: "build:compile"
        produces: { binary: tool-linux-amd64 }
        with: { tool: cmake, target: tool }
      app:
        command: "build:compile"
        produces: { binary: app-linux-amd64 }
        with: { tool: dotnet, target: src/App/App.csproj }
```

The same in a model:

```firn
package product.nativeshop
import simplon.catalogue.*
import simplon.manifest.*
import simplon.pipeline.*
import simplon.vocabulary.*

nativeshop typeOf Product {
  artifacts tool-linux-amd64 typeOf Binary {
    path = "build/src/tool/tool"
    platform = "linux/amd64"
  }
  artifacts app-linux-amd64 typeOf Binary {
    path = "build/publish/App"
    platform = "linux/amd64"
  }
  ci build typeOf Group {
    run tool typeOf Task {
      command = build_compile
      output binary typeOf Binding {
        artifact = tool-linux-amd64
      }
      with tool typeOf Value {
        text = "cmake"
      }
      with target typeOf Value {
        text = "tool"
      }
    }
    run app typeOf Task {
      command = build_compile
      output binary typeOf Binding {
        artifact = app-linux-amd64
      }
      with tool typeOf Value {
        text = "dotnet"
      }
      with target typeOf Value {
        text = "src/App/App.csproj"
      }
    }
  }
}
```

- **`cmake`** configures `build/` and builds the one `target:` in it, as the commands of `support toolchain cpp` do. `args:` go to the
  configure step and win: `args: [-DCMAKE_BUILD_TYPE=Release]`. `path:` is where CMake puts the program, `build/src/<name>/<name>`
  with the files of `build:cmake-files`.
- **`dotnet`** publishes the project `target:` as one file with .NET in it, into the directory of `path:`. The file is named after the
  assembly. A program that uses a culture also needs the system's ICU library where it runs, or `args: [-p:InvariantGlobalization=true]`,
  which does without cultures.
- **Linux only,** `linux/amd64` and `linux/arm64`, each on a host of that kind. Another platform is refused, and so is `toolchains:`, which
  the container would not see.
- **The compiler is the kernel's** and can move with a kernel bump.

##### Pinned toolchains, macOS and Windows

A binary for macOS or Windows is built on a GitHub-hosted machine
of that system, because neither can be cross-compiled from Linux by GraalVM `native-image` (si#686), and those
machines have no docker. `toolchains:` names `kind: file` entries with `url:` and `sha256:`; each is fetched
through `build:fetch`'s cache and checksum, unpacked under `build/toolchains/`, and its `bin/` goes first on
`PATH`, with `JAVA_HOME`/`GRAALVM_HOME` on the one holding `java`. A `gradle` in a pinned toolchain's `bin/` then
runs, even where the build has a wrapper: pinning a Gradle is asking for it. A pin with no Gradle in it (a JDK
alone) keeps the order above, the wrapper and then the host's PATH, and the log line says which one ran. **`test:host-file`** runs the binary on the
same machine and records a `test:file` result, so `release:github-attach` takes it as evidence unchanged.

```yaml
artifacts:
  graalvm-macos:   { kind: file, path: build/dist/graalvm-macos.tar.gz, url: "https://...", sha256: "..." }
  gradle-dist:     { kind: file, path: build/dist/gradle.zip, url: "https://...", sha256: "..." }
  firn-darwin-arm64: { kind: binary, path: src/java/firn-cli/build/native/nativeCompile/firn,
                       platform: darwin/arm64, asset_name: "firn-{tag}-darwin-arm64" }
  firn-darwin-arm64-runs: { kind: test-result, path: build/test/firn-darwin-arm64.json }

ci:
  build:
    tasks:
      native-macos:
        command: "build:compile"
        with: { tool: gradle, target: ":firn-cli:nativeCompile", args: [-PfirnVersion={tag}, -PnativeStatic=false],
                toolchains: [graalvm-macos, gradle-dist], cwd: src/java }
        produces: { binary: firn-darwin-arm64 }
  test:
    tasks:
      native-macos-version:
        command: "test:host-file"
        level: system
        with: { argv: "--version", expect: "firn {tag}", timeout: 60 }
        consumes: { file: firn-darwin-arm64 }
        produces: { test-result: firn-darwin-arm64-runs }
      native-macos:
        depends_on: [native-macos, native-macos-version]
        ci: { cadence: "23 3 * * 1", runner: github-macos-arm64, timeout_minutes: 90 }
  release:
    tasks:
      all:
        depends_on: [draft, test native-macos, attach, publish]
```

- **The runner kinds are platform cells.** `github-macos-arm64` runs on the `macos-arm64` cell's label and
  `github-windows-x64` on the `windows-x64` cell's, the same labels `ci: platforms:` uses; both set
  `DELIVERY_ROUTE=venv`, because neither machine has a Linux docker. A job on one first checks that the
  machine's architecture is the cell's, and on Windows runs the launcher as `<product>.cmd` under `cmd`.
- **The aggregate is the one declaration.** On its `cadence:` it runs in a CI file of its own, which is the
  smoke between releases. As a member of the release aggregate it runs in a job of its own on its machine,
  after a `commit` job has fixed the commit and before the `release` job, with the tag cut and the version
  stamped as the release job does them; its file and test result reach the release job through the
  hand-off, and `attach` uploads them there. A release with no such member has no `commit` job.
- **`test:host-file` refuses a file entry for another platform than the host's**, like `build:compile`, and
  has no container route. A smoke that could not run writes no record, so `attach` finds no evidence rather
  than an old one.
- **On Windows, MSVC** is taken from Visual Studio's `vcvarsall.bat x64`, found with `vswhere`, before every
  build, pinned or not; its `PATH` is merged into one, with the toolchains' `bin/` in front. Without Visual
  Studio, or when `vswhere` fails (said with its exit code or its timeout), the build says so and runs anyway,
  because `native-image` on JDK 17 and later looks for MSVC itself.
- **`test:host-file`'s `argv` is split into words like a shell line**: quotes group a word. On Windows a
  backslash stays a backslash (`-p C:\src\app`), as it is a path separator there, not an escape.
- **A written tree is compared byte for byte with `written:` and `expected:`** (si#1249), both or neither,
  each a directory under the product root that does not hold the other. Both are relative to the **product
  root**, while `argv` runs with the **binary's own directory** as its working directory, which is why the
  example's `--project` climbs six levels and its `written:` does not:

  ```yaml
  native-windows-gen-03:
    command: "test:host-file"
    level: system
    consumes: { file: firn-windows-amd64 }
    with: { argv: "gen --project ../../../../../../tests/acceptance/03-hello-entity", timeout: 120,
            written: tests/acceptance/03-hello-entity/gen, expected: tests/acceptance/03-hello-entity/expected }
  ```

  `written` is removed before the run, so the tree compared is this run's, never one an earlier run left.
  Because it is removed, it is refused before anything is removed when it would take something else with
  it: the `expected` tree, the file to run or the `stdin:` file, anything git tracks, a git directory (any
  path with a `.git` component, and in a worktree also the directories its `.git` file points to), or a path
  a symlink leads out of the product root. These are decided on the resolved paths, and asked again after the
  run before anything is removed, since the run may have replaced a parent with a symlink (si#1292): a refusal
  then is red and removes nothing, and so is a path the run moved elsewhere: nothing cleared that place before
  the run, so a `written` tree there is not compared. Each path is guarded once more directly before its own
  removal, and a refusal at that point stops what is still to go; between that check and the removal a process
  the run left behind can still swap a parent, a window that stays open. What the guard asks git, and where it stops:
  - A submodule and a nested clone are asked about their own files. A nested clone or a linked worktree that is
    named **as a whole**, or lies under a named directory, is removed: it may be the run's own output, like CMake's `build/_deps`.
  - A git that cannot answer is a refusal, never "nothing tracked": no repository, one whose work tree is
    elsewhere, an index that is unreadable, or one that is gone although there are commits. `GIT_DIR`,
    `GIT_INDEX_FILE` and the like in the environment are ignored.
  - **Open:** a product that lies in a directory of another repository without tracking it gets that
    repository's answer, "nothing tracked", and only the other guards hold.
    The same holds after a run that deletes the product's own `.git` inside a larger repository.
  - Where the disk folds case, `Tests/case` is refused for a tracked `tests/case`; where it does not, `gen/`
    beside a tracked `Gen/` is another path. The folding half is measured on a Linux tmpfs with `casefold`;
    macOS and Windows are **unmeasured**. Git folds ASCII letters only, so a tracked path that differs in the
    case of another letter is not found.
  - The kernel's own directories (`build/test`, `build/logs`) are not guarded: naming one removes the records
    and logs of the other commands.

  After a green run every file that differs, is missing or is
  extra is named, and the run is red; so is a symlink, an empty directory or a special file in either
  tree, named with its kind, since it has no bytes to compare and no symlink is followed. A run that wrote
  no file is red, never "no differences", and an `expected` tree that holds no file is refused before
  anything runs. A red run says the tree was not compared. After a green compare the `written` tree is
  removed again (si#1273), so no later step picks up its output as its own input (firn's acceptance level
  copied a fixture whole and saw the `gen/` a compare had left); a red compare or a red run keeps it, as the
  evidence. A removal that fails, or leaves anything at the path, makes the verdict red, with the reason. Two
  Windows limits of that removal are **unmeasured**: a handle another process holds on a fresh file
  (Defender, the indexer) fails it with WinError 32, so a green compare turns red; and read-only files are
  not removed. Neither has a retry or a handler until a Windows host-cell run measures it. The result
  record carries a `tree:` with both paths, whether it was compared, its verdict, the counts of differing,
  missing, extra and irregular entries, and `removed:`, true only when nothing was left at the path after a
  green compare. The bytes are compared as they are, on every system: a file that differs only in its line
  endings is red and said so. On Windows the checkout converts text files to CRLF
  ([below](../ci-hosts/#a-windows-checkout-crlf-and-long-paths-si1250)), so mark an expected tree `-text` in
  `.gitattributes` and no checkout converts it. A parameter rather than a command of its own, so the tree is tied
  to the run that wrote it; a `test:tree` is reopened when a product wants a tree compared that no
  `test:host-file` run writes.
- **What else a run leaves is named with `removes:`** (si#1292), a list of paths relative to the product root.
  `firn gen` writes its `gen/` and also a build cache beside it, and a later step that copies the fixture
  picks up both:

  ```yaml
  native-windows-gen-03:
    command: "test:host-file"
    level: system
    consumes: { file: firn-windows-amd64 }
    with: { argv: "gen --project ../../../../../../tests/acceptance/03-hello-entity", timeout: 120,
            written: tests/acceptance/03-hello-entity/gen, expected: tests/acceptance/03-hello-entity/expected,
            removes: [tests/acceptance/03-hello-entity/.firn-cache] }
  ```

  Each path, a file or a directory, is removed before the run, so the run does not start from what an earlier
  one left, and again after a green run (with `written:`, after a green compare). A red run keeps them, as the
  evidence. The guards are those of `written:`, its limits included, before the run and again before the
  removal after it; a path that would take part of the `expected` tree is refused too. A path that is a symlink is removed as the link; what it leads to stays. A path that
  was not there after the run is said in the log and is not red; one that cannot be removed is red. The record
  carries `removes:`, each path with `removed`, `absent`, `failed` (refused or still there, which is red), and
  where nothing is removed (a red run, or another path refused) `kept`, `absent`, or `unknown` when the disk
  did not answer. It works without `written:` too.
  Rejected: removing everything the run created, read off git, because a git-ignored cache does not show in a
  plain `git status` and with ignored files included unrelated new files go too; and removing only what is new
  beside `written:`, because a leftover of an earlier run stays. Reopened when a product cannot name what its
  run leaves behind.
- **The cadence costs billed minutes: give it a weekly cron** (Marco, 2026-12-15), as above. The release calls
  only the `cadence: nightly` aggregates as its complete test, so a weekly one runs once in a release, in its
  host job. `cadence: nightly` would bill the machine every night and twice in every release.
- **A run that reports and never decides: `advisory: true` and `test:host-gradle`** (si#1248, Marco 2026-12-18).
  A product's acceptance suite on a host cell, against the binary built there, with its result per test case,
  that must not hold the smoke or a release:

  ```yaml
  native-windows-acceptance:
    command: "test:host-gradle"
    level: acceptance
    type: functional
    advisory: true
    produces: { test-result: firn-windows-acceptance }
    with: { tool: gradle, target: acceptanceTest, args: [-PnativeStatic=false], toolchains: [graalvm-windows, gradle-dist],
            results_from: tests/acceptance/firn-cli/build/test-results/acceptanceTest, timeout: 3600 }
  ```

  - **`test:host-gradle`** runs the Gradle test task `target:` on the host, with `build:compile`'s preparation:
    `toolchains:` fetched and put first on PATH (or the host's toolchain), MSVC on Windows, `{tag}` in `args:`. It
    reads every `TEST-*.xml` at the top of `results_from:` (a path under the product root) and says each test case
    with its verdict: as lines in the log, as a table in the job summary, and in the record `results` names. Those
    reports are removed before the run, and no other file in that directory is touched. Gradle runs with
    `--no-build-cache`, last on its line, because a test task restored from the build cache would bring back an
    earlier run's reports, and with them an earlier run's verdict. A failing case is named and the run is red. Gradle
    red over an all-green report is red too. **Everything else is "did not run"**: a refused parameter or
    preparation, a Gradle that did not start or finish, no report, a report that is not JUnit XML, no case, or only
    skipped cases. That is red, said in the summary, and `ran: false` in the record; never green and never "0
    failed".
  - **`advisory: true`** on a command has every derived job run it where it stands, report its verdict and not
    depend on it: ci.yml, a cadence or gate file, a matrix cell, and a release host job alike. Its step carries
    `continue-on-error: true`. The step after it runs `always()` and says one of three things, in the log and the
    job summary: **passed**, **failed (tolerated)** or **did not run** (its step was skipped or cancelled). The
    last two are also warning annotations. In a `stop_on_failure` aggregate the advisory member waits for the
    member before it, as any member does, and no member waits for it. CI only: run by hand, an advisory command is
    as red as any other. It is the command's own, never inherited from its task.
  - **Refused:** `advisory` that is not true or false; `advisory` on an aggregate, which has no step of its own to
    tolerate (write it on the leaves); `advisory` beside `before_all`, which already tolerates the leaf's red ahead
    of every other leaf; a command that is not advisory consuming what an advisory one produces, since it would
    run on what a tolerated red or a skipped run left (an advisory consumer is fine); and `advisory` on a deploy,
    which every later leaf of its job waits for, so a tolerated red deploy would skip them all and end green; and
    `advisory` on a publishing leaf (a command with `publishes: true`), because a release whose publish is tolerated is
    no release (Marco, 2026-12-18).
  - **An advisory test's result is no evidence.** A release is not asked to bind a result an advisory command
    writes about what it releases, and it may not consume one.
  - **The cadence is the one above**, a weekly cron: it gives the schedule and a dispatch. Nothing new says
    "manual and weekly".
  - **The cases that fail on one system only are named in release.yml** (si#1261, Marco 2026-12-19). Where two or
    more host jobs of a release hold an advisory `test:host-gradle` member with the same `target:` and a test result,
    each such member's record is uploaded right after the step that says how it went. The upload runs `always()`,
    a missing record is no file rather than an error, and a failed upload (`continue-on-error`) never turns the host
    job red, since the release waits for that job. The upload is named by its host job and its artifact, so one
    member placed in two host aggregates crosses as two records. A job `advisory-across-cells` then runs after those host jobs, whatever they did
    (`always()`), on ubuntu-latest with no checkout. A python script there reads the records and says three things
    in the log and the job summary, per `target:`. First, every case that failed on some cells and passed on
    others, also as a warning. Second, every case one record holds and another does not. Third, every cell whose
    record is missing (with its job's result), unreadable or `ran: false`. Such a cell is never read as passed, and
    with fewer than two records that ran nothing is compared. Nothing needs the job, and its script always ends green, its
    own failure included (which it says): it reports, as the members it reads do, and decides nothing. The job says
    `continue-on-error: true` too, for a job that GitHub never starts. The case is
    the record's `classname::name`; grouping cases into a product's fixtures is the product's reading. No manifest
    key: the same test target on two cells is the same suite.
  - **Not measured, or not said** (si#1261 review):
    - A rerun of one host job alone: whether the comparison then reads a record an earlier attempt uploaded, and
      which one, is not measured. The upload overwrites under the same name, so a rerun that writes a record replaces
      it; a rerun that writes none may leave the earlier one in place.
    - A case that failed on one cell and was skipped on another is not named as failing on one system only. The
      ticket asks for failed beside passed. Reopens if firn asks for failed beside skipped.
  - **Rejected, with what reopens each.**
    - `ci: { advisory: true }`. Every other `ci:` key moves a leaf between files or cells, and this one moves
      nothing. The release host job also does not read a leaf's `ci:` variant. Reopens if `advisory` should ever
      differ per cell or per cadence.
    - An advisory aggregate (job-level `continue-on-error`). It would also tolerate a broken build, and GitHub
      shows the run green. Reopens if a product needs a whole job advisory, with every leaf in it advisory.
    - `build:compile` without a binary, or a product command running Gradle. The first is a build coordinate that
      tests, and the second is a product writing what the kernel derives. Reopens if a reachable product needs a
      test runner other than Gradle on a host (a free command line, as `build:compile`'s reopening says).
    - `test:failures` reading the run through a `suites:` gate with `results_from:`. It lists
      failures only, never the cases that passed. Its other reason is gone: a derived job is told which suites it
      runs, so the others are no red there (si#1462). Reopens if the comparison should need the failures alone.
    - The comparison in CI (si#1261). Each host aggregate runs on its cadence in a CI file of its own, so no CI run
      holds two cells, and joining two files' runs would pair different commits. Reopens when an advisory member sits
      in a `ci: platforms:` matrix, whose cells share one run.
    - A manifest key naming which records are compared (si#1261). The product would write what the kernel derives
      from `target:`. Reopens if a reachable product runs two different suites under one target on two cells.
    - The comparison on the product's runner with the launcher (si#1261). No derived job calls a kernel command the
      manifest does not name, and a self-hosted machine is not known to carry python. Reopens if the comparison needs
      the kernel's own code beyond reading the records.
- **The labels move.** Both cells are on `macos-latest` and `windows-latest`, so a new GitHub image can change
  what a release builds on without notice; [Preparing a CI host](../ci-hosts/#github-hosted-macos-and-windows-nothing-to-prepare-and-what-was-measured-instead-si686)
  says what that costs and what catches it.

#### A Windows installer for a binary

A **`kind: msi`** entry is a Windows installer (si#547). It refines `kind: file` and adds no key: `path:` is where
the installer is written, `platform:` is `windows/amd64` or `windows/arm64`, and `asset_name:` is the name a
release attaches it under, with its `.sha256`, as for any file. `build:msi` writes it from a `kind: binary` entry,
and `test:host-msi` installs it, runs it and removes it again. Both run on the Windows host job, after
`build:compile`, where the exe already is.

```yaml
artifacts:
  wix:
    kind: file
    path: build/dist/wix314-binaries.zip
    url: "https://github.com/wixtoolset/wix3/releases/download/wix3141rtm/wix314-binaries.zip"
    sha256: 6ac824e1642d6f7277d0ed7ea09411a508f6116ba6fae0aa5f2c7daa2ff43d31
  firn-windows-amd64-msi:
    kind: msi
    path: build/release/files/firn-windows-amd64.msi
    platform: windows/amd64
    asset_name: "firn-{tag}-windows-amd64.msi"
  firn-windows-amd64-msi-check: { kind: test-result, path: build/test/firn-windows-amd64-msi.json }

ci:
  build:
    tasks:
      msi-windows:
        command: "build:msi"
        consumes: { binary: firn-windows-amd64 }
        produces: { msi: firn-windows-amd64-msi }
        with: { toolchains: [wix] }
  test:
    tasks:
      msi-windows:
        command: "test:host-msi"
        level: system
        consumes: { file: firn-windows-amd64-msi }
        produces: { test-result: firn-windows-amd64-msi-check }
        with: { timeout: 300 }
```

- **WiX is pinned, never the runner's.** `toolchains:` is required and names the `kind: file` entry of WiX 3.14's
  binaries zip (the sha256 above was measured on 2026-12-19 by downloading the official `wix3141rtm` asset twice).
  It is fetched through `build:fetch`'s cache and checksum, which a hosted cell restores by its sha256 (si#1265),
  and unpacked under `build/toolchains/`. The WiX the Windows runner image carries is not used, because it moves
  with the image.
- **The product writes nothing about the installer.** The kernel writes the `.wxs` under `build/msi/<entry>/`: the
  product name as the MSI's name and manufacturer, the version from the tag (`vX.Y.Z` becomes `X.Y.Z`; anything
  else given as `tag:`, or a field above 255.255.65535, is refused), the binary installed under its own file name into
  `Program Files\<product>`, that directory appended to the system `PATH`, and an **UpgradeCode derived from the
  product name** (UUIDv5), so every version of a product carries the same code and a new one replaces the old one
  (`MajorUpgrade`). The binary's file name must end in `.exe`, since Windows finds a command on `PATH` by its
  extension. `tag:` is the release's (`release all --tag` and the host job hand it on). Without one, as in the
  aggregate's cadence smoke, the checkout's describe is used: its `vX.Y.Z` prefix becomes the version
  (`v1.2.3-4-gabc1234` installs as 1.2.3), the log says it is not a release (every time no tag was handed on, a
  tagged commit's bare `v1.2.3` too), the Description carries the full
  describe, and `test:host-msi` expects that describe from `--version` (Marco, 2026-12-19). A describe with no
  release tag in front is refused.
- **`build:msi` is red** for a candle or light that fails, does not finish within `timeout:` (600 s each by
  default) or cannot start, for a light that left no file at `path:` (removed before the build, so an old one never
  passes for the new one), and for a file that is no MSI by its header. A binary or an installer declared for
  another platform than the host's is refused before anything is fetched.
- **A `timeout:` on Windows ends everything the command started, with three exceptions** (si#1302). The
  kernel runs a command there in a job object, so the program behind a shim such as `choco.exe` ends with the
  shim. Not reached are: the work of the Windows Installer service, to which `msiexec` hands an installation, so
  one past its limit may still go on after the step is red; a process started through WMI
  (`Win32_Process.Create`), which the WMI service starts; and a process started to leave the job
  (`CREATE_BREAKAWAY_FROM_JOB`).
- **`test:host-msi`** runs `msiexec /i /qn`, then a fresh PowerShell that reads `PATH` as the registry holds it
  (Machine and User, not the job's own environment, which predates the install). The command must resolve to the
  one `.exe` in the install directory, and its `--version` must say the tag. Then `msiexec /x /qn`, and afterwards
  the install directory and the `PATH` entry must be gone. Each step is in the record with its verdict, and a red
  step after the install still uninstalls, and so does a red install that left the directory behind. An install
  stopped by its timeout is said as possibly still installed, since the Windows Installer service goes on with it.
  msiexec's 3010 and 1641 count as success with a restart pending, and are said as such. Before anything installs,
  three things are refused, each without a record:
  - an install directory that is already there;
  - any installed product with this product's upgrade code, asked of Windows Installer (`RelatedProducts`), since the
    install would upgrade it away and the uninstall then remove it;
  - a system `PATH` that already holds the install directory, so the `PATH` check after the install proves that the
    installer wrote the entry.
  A reading of the `PATH` that answers nothing is no reading, and is red, never "not on PATH". The record names the
  msi's path and sha256, so `release:github-attach` takes it as the installer's evidence.
- **Unsigned in this version.** SmartScreen or an organisation's policy may warn about or refuse it; signing is
  si#687.
- **Measured only on Windows.** The kernel's tests check the `.wxs`, the command lines and their order, and the
  record for every way a run goes, with candle, light, msiexec and PowerShell played by a stand-in. Whether WiX
  3.14 starts on the runner's .NET Framework, whether light's ICE validation passes there and whether msiexec
  behaves as assumed is measured by the first run on `github-windows-x64`, as is whether PowerShell reaches
  `RelatedProducts` on the Windows Installer COM object the way the test asks.
- **Rejected, with what reopens each.**
  - A `command:` parameter naming the installed command. The test takes it from the one `.exe` the install wrote.
    Reopens if a product installs more than one file.
  - The runner image's WiX, or WiX 4/5/6 through dotnet. Marco pinned 3.14 as a zip (2026-12-19). Reopens if 3.14
    stops running on the hosted image.
  - A manifest key for the UpgradeCode or the manufacturer. The product would write what the kernel derives.
    Reopens if a reachable product needs a manufacturer other than its name, or must keep an UpgradeCode an older
    installer already shipped with.

#### A Chocolatey package around the installer

`build:choco-pack` packs a private Chocolatey package around the `kind: msi` entry `build:msi` wrote (si#530), and
`test:choco` installs it with choco, runs it and removes it again. Both run on the Windows host job after
`build:msi` (Chocolatey 2.8 is on the windows-2025 runner). The package is a plain **`kind: nuget`** entry, so the
existing `release:nuget` pushes it to GitHub Packages in the release job: the package directory and the install
test's record cross to that job through the hand-off, and a dry run rehearses the push. `release:nuget` needs the
entry's `registry:` and `path:`. Since si#1340 it needs no `image:` and no committed `nuget.config`; an entry that has
them stays valid.

```yaml
artifacts:
  firn-choco:
    kind: nuget
    registry: nuget.pkg.github.com/marcozwyssig
    path: build/choco
  firn-choco-check: { kind: test-result, path: build/test/firn-choco.json }

ci:
  build:
    tasks:
      choco-windows:
        command: "build:choco-pack"
        consumes: { msi: firn-windows-amd64-msi }
        produces: { nuget: firn-choco }
  test:
    tasks:
      choco-windows:
        command: "test:choco"
        level: system
        consumes: { nuget: firn-choco }
        produces: { test-result: firn-choco-check }
        with: { timeout: 600 }
  release:
    tasks:
      choco:
        command: "release:nuget"
        consumes: { nuget: firn-choco, evidence: [firn-choco-check] }
```

Place `release:nuget` in the release aggregate **before `release:tag`**, so a red push cuts no tag. A dry run compares
the package with the test's record and with the feed (si#1315,
[what the push is held to](../../what/handing-a-package-over/#the-test-and-what-the-push-is-held-to)) and pushes
nothing: whether the token may write is first measured by a real release.

- **The msi is inside the package.** It goes into the package's `tools/`, so nothing is downloaded at install and
  the checksum is inherent. The kernel writes the nuspec and both scripts under `build/choco-work/<entry>/`: the
  package id, title and authors are the product name, and the version is the msi's (`vX.Y.Z` becomes `X.Y.Z`;
  without a tag, the `vX.Y.Z` in front of the checkout's describe, said as not a release, as for `build:msi`).
  `chocolateyinstall.ps1` runs `msiexec /i` on the embedded msi silently and `chocolateyuninstall.ps1` runs
  `msiexec /x`; both accept 0, 3010 and 1641.
- **No `<repository>` in the nuspec.** Chocolatey 2.8 refuses it ("CHCU0002: <repository> elements are not supported
  in Chocolatey CLI, use <packageSourceUrl> instead", measured 2026-12-19). GitHub links a NuGet package to a
  repository through that element, so the package is pushed unlinked. Whether a push with the workflow's
  `GITHUB_TOKEN` may create an unlinked new package is **unmeasured**: the first real release measures it.
- **The push takes the release tag.** `release:nuget` (and `build:nuget-pack`) map a `--tag vX.Y.Z` to the version
  `X.Y.Z` and refuse any other `--tag`, as `release:maven` does since si#1216, so the release's tag finds
  `<product>.X.Y.Z.nupkg`. A `tag:` declared on the entry is used as written.
- **`build:choco-pack` is red** for a `choco pack` that fails, does not finish within `timeout:` (600 s by default)
  or cannot start, for a green pack that left no `<product>.<version>.nupkg` in `path:` (packages there are removed
  before the pack, so an old one never passes for the new one), and for a package that does not carry the msi and
  both scripts under `tools/`. `path:` must lie inside the output root. An msi for another platform than the host's,
  a missing msi and a file that is no MSI by its header are refused before choco runs.
- **`test:choco`** runs `choco install <product> --source <path> --version <version>`, then the same checks as
  `test:host-msi`: the one `.exe` in the install directory, the system `PATH` holding it, and a fresh PowerShell
  whose `<command> --version` says the tag. Then `choco uninstall`, and afterwards choco must no longer list the
  package and the install directory and the `PATH` entry must be gone. The uninstall runs after every install
  attempt. Before anything installs, the package already installed by Chocolatey, an existing install directory,
  any installed product with the msi's upgrade code and a system `PATH` already holding the install directory are
  refused, each without a record. `choco list` always names Chocolatey itself, so an answer without it is no reading,
  never "not installed" or "gone". That Chocolatey on Windows lists its own package is read from source, not run:
  the runner image's Install-Chocolatey.ps1 runs the official install.ps1, which copies chocolatey.nupkg into
  `lib\chocolatey`. The Linux chocolatey/choco image lists nothing; only the first Windows run measures it, and if
  Windows lists nothing too the test is red, never green. The record names the package's path and sha256.
- **Chocolatey's automatic uninstaller** still runs after a successful `chocolateyuninstall.ps1` (Chocolatey 2.8),
  but `AutomaticUninstallerService.Remove` skips an uninstall registry key that is already gone, so after the
  script's `msiexec /x` it finds nothing to remove. Read from source; the first Windows run measures it.
- **Unsigned**, like the msi (si#687).
- **Measured, and not.** `choco pack` 2.8.0 (the chocolatey/choco image) packs the kernel's nuspec and scripts, and
  the kernel's tests repeat that where the image is pulled. A choco-packed nupkg went through `dotnet nuget push` to
  a folder feed and to a NuGet v3 server (BaGet). GitHub's limit is far off: a `nupkg` "must be smaller than 2.147
  GB". Whether choco installs from the local directory as written and the scripts run under choco's PowerShell host
  is measured by the first run on `github-windows-x64`; the push to GitHub Packages itself by the first release.
- **Rejected, with what reopens each.**
  - A `choco` kind refining `nuget`. `release:nuget`'s port reads `registry`, `image` and `path`, which a `nuget`
    entry carries, and `choco pack` names the file as `nuget.packed` looks for it. Reopens if a choco package needs a
    key a `nuget` entry does not have.
  - Downloading the msi from the release asset at install. Marco embedded it (2026-12-19): no download, an inherent
    checksum. Reopens if the package outgrows a feed's limit.
  - Chocolatey's `Install-ChocolateyInstallPackage` helper in the scripts. Plain `Start-Process msiexec` assumes
    nothing about choco's helpers. Reopens if the first Windows run shows the plain script missing what the helper
    does.

#### A built site or a directory attached as an archive

A `kind: directory` entry, and so a `kind: site`, takes the same **`asset_name:`** (si#1195). Bound to
`release:github-attach`'s `directories` port, the directory is packed as a **reproducible tar.gz** and attached
under that name with its `.sha256` sidecar, recorded in the `release-assets` record like a file. Reproducible
means the same tree gives the same bytes: members in path order with no top directory, every mtime 1980-01-01,
owner 0 with no names, modes 0755 or 0644 by the owner's execute bit, symlinks kept as links, gzip with no name
and no time. A socket, a fifo or a device in the tree is refused, not left out.

Its evidence is **`test:directory`**: green when the directory holds a file and, for a `site`, an `index.html` at
its root. Its record names the directory's path and the archive's sha256, and the attach packs the tree again and
compares, so a file changed, added or removed after the test uploads nothing.

```yaml
artifacts:
  firn-site: { kind: site, path: build/website/site, asset_name: "firn-{tag}-site.tar.gz" }
  firn-site-checked: { kind: test-result, path: build/firn-site-checked.json }

ci:
  build:
    tasks:
      site: { command: "build:site", produces: { site: firn-site } }
  test:
    tasks:
      site: { command: "test:directory", level: component, consumes: { directory: firn-site },
              produces: { test-result: firn-site-checked } }
  release:
    tasks:
      attach:
        command: "release:github-attach"
        consumes:
          directories: [firn-site]
          evidence: [firn-site-checked]
        produces: { release-assets: firn-assets }
```

The archive's gzip stream is zlib's: the test and the attach run in the kernel's image, one zlib, so their
digests agree; a digest computed with another zlib is not promised to.

### `releases:` - where the notes live, and from when they are complete

`test:release-notes` reads this one. It is the smallest product-data section in the kernel, and that is
the point of it: the rule it feeds needs no product knowledge at all, so what a product owes it is three
values and nothing else.

```yaml
releases:
  page: "docs/site/content/when/releases.md"  # where the notes live, under the product root
  from: "0.4.0"                            # the first release that must have a section at all
  complete_from: "0.5.0"                   # the first section that must name every ticket in its range
```

The gate then answers four questions out of `git tag`, `git log` and the page's own `## X.Y.Z` headings:
is every release at or above `from` written up at all; does the page promise a version nobody can
install; does every merge in a documented range name a ticket in its subject; and does every section
from `complete_from` on name each of them.

**A squash merge counts like a merge commit** (si#1374). It is an ordinary commit on the range's
first-parent line whose subject ends in the pull request's number, `fix: the check (#207)`. The section
names it by that number, or by every ticket the title carries: `(#12) (#34)` is pull request 34 with
ticket 12, and either is enough. A `Revert "..."` is named by its own number only. The body is not read.
A commit on that line that names no pull request (a direct push, a rebase merge) is printed with its sha and
subject and is not red. A range from `complete_from` on that holds only such commits **is** red, because the
gate read none of the work in it: bring the work in through a pull request, or, when the range is already
released, raise `complete_from`. A branch cut right after a release is in that state on your own machine until
its pull request runs.

**Nothing reads the prose.** What a change *meant* is knowledge no tool has. The whole claim is that a
number appears somewhere in the section, which is deliberately the weakest claim that catches the
failure this exists for - a release section that describes the pull request it was written in rather
than the release it names.

**The two floors, and why the second is a floor rather than a list.** `from` is where notes begin:
earlier releases have their tags and their commits, and writing them up now would mean reconstructing a
record from memory. `complete_from` is where *completeness* begins, and the gap between the two is the
excused set. An exemption list would be the thing that grows quietly, one entry at a time, each looking
justified on its own; a second floor can only ever be raised in public. A product that excuses nothing
writes the same number twice, and a `complete_from` *below* `from` is refused, because it would demand
completeness of a section the same manifest says may be absent.

**The spelling is the page's, not `git`'s.** `0.4.0`, three parts and no `v`. The tag carries the `v`
and the heading does not, so `from: "v0.4.0"` is refused rather than helpfully stripped - it would
otherwise be a floor that matches no section at all.

{{< callout type="warning" >}}
**The range is `<last tag>..HEAD` of the state being checked, and which state that is depends on the
event.** A `push` to your default branch has the merge that just landed as `HEAD`, so a pull request's
own ticket is in range from the second it merges. A `pull_request` run checks out `refs/pull/N/merge` -
your branch *as merged with the base* - so a branch green on its own tip goes red the moment the base
moves. Both are the gate working; neither used to be said. Every run now prints what `HEAD` resolved
to, and names GitHub's own merge in as many words when that is what it found.

**A pull request never has to name its own PR number.** GitHub's `Merge pull request #N from <branch>`
is a statement about the *act of merging*, not about the work, so the gate reads the commits that merge brought
in instead. The number the notes have to carry is the *ticket* number in your own commit subjects - one
you had before the branch existed. Without that rule a release-notes PR would demand a note about
itself, and a follow-up PR would bring its own number too: the regress has no floor.
{{< /callout >}}

**It is offered, not placed.** A product with no release notes never sees the command, and one that
declares this section places it in one line under `test`. A checkout with no tags is diagnosed as the
*checkout* - `actions/checkout` fetches no tags unless you ask - rather than blamed on the page, and a
run that ruled on nothing is red rather than green.

**The page can also be the release's notes** (si#1137). `release:notes` writes one line per merge, squash
merges included, by default; pinned with `with: { source: page }` it writes the tag's own `## X.Y.Z` section of this page to
its `release-notes` artifact instead, which `release:github-draft` then takes as the release's body. A
missing or empty section is red and writes nothing, naming the page and the heading. That is the check
the gate above cannot make before the tag, because it rules on a version only once the tag exists: place
the leaf first in a release aggregate and an undocumented version stops before anything is built. It reads
no GitHub, so a dry run runs it too. A refusal also removes notes an earlier run left at the artifact's
path, so another version's notes never stand in for this one's. It keeps, and names, anything that may be
more than stale notes: a symbolic link (never followed), a file outside the product root or under `.git/`,
the page or the manifest (the same file, hard links included), and any file git tracks. A `release:notes`
command that writes to the page itself is refused at load: it would overwrite the notes it reads. The heading is exactly `## X.Y.Z`, as
for the gate: `## 0.6.0 - 2026-12-12` is no section, and the refusal names such a line when it finds one.

**`source: page` reads the whole `releases:` section**, `from:` and `complete_from:` included, although
it uses only `page:`. The section is read by the gate's reader, and a product that keeps its notes on a
page has the gate to declare them for anyway; without the two floors the leaf is red with the gate's
sentence naming them.

```yaml
ci:
  release:
    tasks:
      notes: { command: "release:notes", with: { source: page }, produces: { release-notes: app-notes } }
artifacts:
  app-notes: { kind: release-notes, path: build/release/notes.md }
```

### `sources:` - submodules every job checks out at their pins

A product that builds from a git submodule, a private one above all, declares it once. The kernel then makes
it present, in every job of every workflow it writes and on your own machine, with one command you can also
type.

```yaml
sources:
  - submodule: lib/platform           # a path listed in .gitmodules, relative to the checkout
    secret: PLATFORM_REPO_TOKEN       # optional: the variable that holds a token for a private clone
```

`./<product>.sh support sources` runs `git submodule update --init --recursive` for each entry, so the
submodule lands **at the commit your superproject pins**, not at the tip of its branch. A public submodule
declares no `secret:` and gets a plain update.

**The token reaches git through the environment and nowhere else.** The kernel hands git one
`url.<authenticated>.insteadOf` rewrite of `https://github.com/` through `GIT_CONFIG_COUNT` and its
`GIT_CONFIG_KEY_n` / `GIT_CONFIG_VALUE_n` pair. It is on no command line and in no file, it is read through
the same secrets module as every other token (so it is masked in the log), and git's own error output is
redacted before it is printed.

**The secret reaches the kernel on both routes.** The venv route inherits your whole environment. On the
container route the launcher forwards each `secret:`, and `GITHUB_ACTIONS` when any source declares one,
because the kernel derives them from this section ([as it does a deploy's names](#a-commands-env-pass---the-variables-that-cross-to-its-toolchain)):
re-render the launchers with `simplon init --dir . --launchers-only` after changing it. Only `support sources`
keeps them; every other command has them unset before it runs.

**A token call hides your global git configuration.** The call carries `GIT_CONFIG_GLOBAL=/dev/null`, because
a stale global `url.*.insteadOf` for the same prefix beats the environment's rewrite and the clone then fails
(measured with git 2.47.3; git prefers the first match of equal length). Your own file is hidden for that one
call and never edited. A call without a token keeps your configuration, which is what makes a credential
helper or an ssh rewrite work.

**What an empty token means depends on where you are.**

| where | the variable is unset or empty | the variable is set |
|---|---|---|
| under GitHub Actions | refused before git runs, naming the secret (a fork or Dependabot pull request gets no secrets, and an unauthenticated clone would fail, measured with no credentials as `fatal: could not read Username for 'https://github.com': terminal prompts disabled`). The way out: for a Dependabot pull request, set the secret as a Dependabot secret too; a fork pull request gets none, so if the submodule is public, drop `secret:` | used |
| anywhere else | the submodule is updated with your own git configuration and credentials, and the run says so in one line | used |

**Every job checks them out, right after its own checkout.** `support github workflows` places the step after
`actions/checkout` (and `setup-python` where the job has one), before the docker probe, the disk preflight and
the commands `ci: prepare:` names. The step's `env:` names each source's secret as `${{ secrets.<NAME> }}`, on that step only.
A derived job carries it as its first preparation step, `prepare_sources`, and each later leaf waits for its
success, so a failed checkout stops the job instead of letting a leaf read an empty directory. The release
workflow's jobs get it too. A job with `checkout: false` has no checkout to follow and gets no step and no
`secrets.` reference. A product with no `sources:` section gets no step, and every file stays as it was.

If the product declares `sources:` and overrides `support sources` with another body (`override: true`), no
command checks the sources out: the job gets a comment saying so and the line that places `support:sources`
under a name of its own, never a guessed command.

**What is refused, and where.** At load time: `sources:` that is not a list, an entry that is not a mapping, an
unknown key, a `submodule:` that is empty, absolute or contains `..`, a `secret:` that is not a variable name,
and one path named twice. At run time: a path that is not in `.gitmodules` (the message lists the ones that
are), a `secret:` on a submodule whose URL does not start with `https://github.com/` (the rewrite would not
apply and the token would go unused without a word), and git exiting non-zero.

**Limits, so the next reader finds them here.**

- `GIT_CONFIG_GLOBAL=/dev/null` on a token call hides every global key, not only a stale rewrite. Unmeasured:
  a global `safe.directory` (a container job whose user differs from the repository's owner), `http.proxy` and
  `http.sslCAInfo` (a runner behind a proxy or a private CA set in `~/.gitconfig` fails the token call), and a
  credential helper (a nested private submodule outside GitHub loses your helper).
- The URL check reads `.gitmodules`. A submodule that is already initialised uses the URL in `.git/config`,
  which a local `set-url` or `sync` can make differ.
- A relative `.gitmodules` URL with a `secret:` is refused by the prefix check. The one consumer with a private
  submodule uses an absolute GitHub URL (read through the GitHub API, 2026-11-24); a product with a relative
  one reopens this.
- A nested private submodule inheriting the rewrite, and a Windows or macOS cell, are unmeasured.

**Only submodules.** A foreign repository checked out beside the product, `{repo, path, ref?, secret?}`, is not
offered. It reopens when a product needs one in CI.

### `workflows:` - the CI files, generated from this same manifest

The manifest has always been meant to have **two outputs**. It assembles the command line, and - with
`support:workflows` - it writes the GitHub workflows that call it.

```yaml
workflows:
  ci:
    exception: "a push CI of our own until the lab gate is a datum (myctl#42)"
    note: |
      Every push and every pull request, and it is the SAME command a developer types.
    on: [push, pull_request]
    jobs:
      self-build:
        runs-on: ubuntu-latest
        python: "3.12"
        steps:
          - command: test all
          - command: build wheel
```

**Every entry that writes `jobs:` or `on:` is an Exception, and says so** (si#864). The kernel derives the
workflows from the command tree ([below](#a-product-with-no-workflows-ci)); a workflow it does not derive is
written here only with `exception: "<why no datum expresses this yet, with the ticket that will>"`. Without
it the entry is refused where the workflows are generated (`support github workflows`, and every
derivation that reads `workflows:`; `manifest.load` does not parse the section), naming the two ways out: the reason, or taking `jobs:` and `on:` out so the
kernel derives the file. An empty `exception:` is refused too. The reason is printed on every
`support github workflows` run, and `support:workflows-census` counts the Exceptions of every reachable
product. An entry with `exception:` and no `jobs:` declines
the file altogether: it is the product's own and is never written (the [file nobody owns](#--check-and-the-file-nobody-owns)).
`handwritten:`, the word that declined a file before si#864, is refused by name: write `exception:` in its
place.

The line that matters is `command: test all`. It is not a string that happens to look like a command -
it is **resolved against the command tree above** before anything is written, and what lands in the file
is `exec ./myctl.sh test all`. Rename that command and generation fails, loudly, in the same commit. Today,
in a hand-written workflow, a renamed command leaves a `run:` line calling something that is gone, and
the first anybody hears of it is a red runner.

Everything the kernel cannot know stays yours and is carried through untouched, **at the level GitHub
puts it**:

| level | carried |
|---|---|
| workflow | `permissions:`, `concurrency:`, `defaults:`, `env:`, `run-name:` - and anything else GitHub adds |
| job | `permissions:`, `environment:`, `needs:`, `concurrency:`, `if:`, `strategy:`, `timeout-minutes:`, ... |
| step (beside `command:`) | `name:`, `if:`, `env:`, `id:`, `continue-on-error:`, `working-directory:`, ... |

The levels are not interchangeable, and getting them the wrong way round is the mistake this table
exists to prevent: `environment:` and `needs:` are a **job's**, `defaults:` and `run-name:` are a
**workflow's**. Neither list is enumerated in the kernel - the keys are simply passed through, because a
kernel that policed GitHub's schema would be wrong the week GitHub extends it.

**An `env:` at any of the three levels reaches the runner, not necessarily the kernel.** On the container
route only `<PRODUCT>_*`, a command's `env: pass:` and the fixed names cross into the kernel's container,
so a plain name a command body reads must carry your prefix
([which names cross](#a-commands-env-pass---the-variables-that-cross-to-its-toolchain), si#1156).

A **step** is the exception, and deliberately: it has exactly one body, so a key that is neither a
modifier nor a body is refused rather than carried. Two bodies - `command:` beside `uses:` or `run:` -
are refused for the same reason.

**`flow:` on a workflow rolls a release out to your environments, in order.** The kernel writes one job
per stage:

```yaml
cd:
  environments:
    test: { backend: portainer, carrier: haus, stack: app-test, deploys: latest }
    prod: { backend: portainer, carrier: haus, stack: app-prod, deploys: "1.4.0" }

workflows:
  rollout:
    runner: { kind: github-ubuntu }
    flow:
      - to: test
      - to: prod
        approval: true
```

**A kernel-derived release starts it** (si#786). Beside a release.yml the kernel derives from a
ReleaseTask, the rollout gets `on: workflow_dispatch`, and release.yml ends with a job `rollout` that
dispatches it on the tag with `gh workflow run`: after `release` and every job declared beside it, skipped
on a dry run, with a token that may start workflows (`actions: write`) and nothing else. A dispatch,
because GitHub starts no workflow for an event the run's own `GITHUB_TOKEN` created, the pushed tag or a
GitHub Release included - a rollout on `push: tags` or `release: published` would never hear of this
release. An `on:` you write is kept, and the dispatch is added beside it. Without a derived release there
is nothing to dispatch from, so a rollout with stages that start on their own writes `on:` itself. The `rollout`
job runs on the machine your release runs on (si#1469).

**Two declarations, because they answer two questions.** The environment says **what** it receives, with
`deploys:` — `latest` for the version just released, or a pinned tag. The flow says in **which order**
environments are reached and which stage a person releases. A staging instance wants the newest
publication and a production one wants a chosen tag, and that is true however the rollout is triggered;
putting the version in the flow as well would give one truth two homes.

**`latest` is the release on whose tag the run is** (si#1495), which is how the release starts it. An image is found as `v1.4.0` and as
`1.4.0`; if the registry has neither, the stage is red. On a branch `latest` is the newest published version. The release starts the
rollout only after every job that publishes an image is green.

**An environment without `deploys:` is started by hand** (si#1469). The release never starts its stage. A person does,
under Actions, the rollout workflow, *Run workflow*, with the environment and the version, or on the command line:

```sh
gh workflow run rollout.yml --ref v1.4.0 -f environment=prod -f version=v1.4.0
```

Of the stages only that one runs then; a job of your own beside them runs as it says. Start it on the version's tag, as above: the checkout the job deploys from is the branch or
tag it was started on. Started without an environment, the run is the one the release starts: every stage with
`deploys:`, in order.

**`depends_on:` names what must succeed before a stage deploys** (si#1469), a list of your own commands:

```yaml
cd:
  environments:
    test: { backend: portainer, carrier: haus, stack: app-test, compose: compose.yml, deploys: latest }
    prod: { backend: portainer, carrier: haus, stack: app-prod, compose: compose.yml, required: [APP_HOST, DB_PASSWORD], secret: [DB_PASSWORD] }
  deploy:
    tasks:
      up: { command: "deploy:up" }
      version: { command: "deploy:version" }
      snapshot: { command: "deploy:run", with: { service: backend, argv: [backup] } }

workflows:
  rollout:
    runner: { kind: github-ubuntu }
    flow:
      - { to: test }
      - { to: prod, depends_on: [deploy snapshot] }
```

In a firn model a stage is an object of its own:

```firn
workflows {
  entry rollout {
    flow {
      to = "test"
    }
    flow {
      to = "prod"
      depends_on = "deploy snapshot"
    }
    entry runner {
      entry kind {
        text = "github-ubuntu"
      }
    }
  }
}
```

The commands run in the stage's own job, in the order written, for the stage's environment. A red one stops the stage,
so nothing is deployed. At the very first rollout nothing runs there yet: they are skipped, and the run says so. The job
asks `deploy:version` for that, which is why the product has to have that command, and the environment
`backend: portainer`. A Portainer that does not answer, or a stack whose last deployment failed, is no first rollout: the
stage is red.

**The values a stage reads come from the repository's settings** (si#1469). The names are derived from the manifest: the
environment's `required:` and `optional:`, the carrier's `url_from:` and the repository's `credential_from:`. Under
Settings, *Secrets and variables*, *Actions*, a name that is secret belongs under Secrets and any other under
Variables. For `prod` above, with `url_from: HAUS`:

| kind | names |
|---|---|
| secrets | `HAUS_TOKEN`, `DB_PASSWORD` |
| variables | `HAUS_URL`, `APP_HOST` |

Each job gets the names of its own environment only. A step before the first stage names every one that is missing, for all
stages the release starts. A stage started by hand and a stage with `approval: true` check their own, since the values of
the latter may stand in GitHub's `environment:`, where only its own job reads them. An `optional:` name, the carrier's
own ghcr.io login (`HAUS_GHCR_USER`, `HAUS_GHCR_PASSWORD`) and `HAUS_INSECURE` are passed and may be missing. A name that
begins with `GITHUB_` is refused, because GitHub takes none.

What comes out is `deploy-test` and `deploy-prod`, the second with `needs: deploy-test` — chained rather
than merely ordered in the file, because **GitHub runs jobs in parallel unless told otherwise** and a
rollout whose order lived only in the emitted order would reach production and staging at once while
looking correct.

`approval: true` gates nothing here: it gives the job GitHub's own `environment:`, which is where an
account configures required reviewers, wait timers and the secrets that stage may see. Who may approve is
an account setting, and it is the only half that can be changed without a commit.

Two stages that read the same name with different values, such as `APP_HOST` for `test` and for `prod`, both need
`approval: true`: a repository holds one value per name, and only GitHub's `environment:` gives a stage its own. Without
required reviewers in the account, such a stage starts by itself.

{{< callout type="warning" >}}
**No version is ever written into a script by GitHub.** One from `deploys:` is a literal in your manifest, so the kernel
writes `deploy up --version 1.4.0`. One a person types for a stage by hand reaches the command through the environment
alone (`--version "$ROLLOUT_VERSION"`), and the job's first step of its own checks that it is a release version,
`1.4.0` or `v1.4.0`, before anything reads it.
{{< /callout >}}

**Your own jobs stand beside it.** A workflow may declare `flow:` and `jobs:` together — the generated
names are stable, so a notification job hangs `needs: deploy-prod` on one. And a step may now hand a
command a parameter:

```yaml
        - command: deploy up
          params: { version: "1.4.0" }
```

The parameter **name is checked against what the command declares**, which is si#40's join one level in:
a renamed parameter breaks generation instead of becoming a `run:` line that fails on a runner three
minutes into a job.

**A value chosen at dispatch reaches the command through the environment, never through the script**
(si#488). Name the variable instead of writing the value:

```yaml
    on:
      workflow_dispatch:
        inputs: { version: { required: true } }
    jobs:
      release:
        env: { RELEASE_VERSION: "${{ inputs.version }}" }
        steps:
          - command: release tag
            params: { tag: { env: RELEASE_VERSION } }
```

The step renders as `./<product>.sh release tag -- "$RELEASE_VERSION"`: GitHub writes nothing into the
script, the shell expands the variable, and the double quotes keep whatever a person typed one
argument. Writing `${{ inputs.version }}` into `params:` would put the input into the script itself,
which the callout above rules out. A plain `$RELEASE_VERSION` value would not work
either: it is quoted like any literal and reaches the command as those characters.

A variable an `env:` of the step, its job or the workflow sets, or one GitHub sets itself (`GITHUB_*`,
`RUNNER_*`, `CI`), renders as above. Any other name is **guarded** (si#1024):
`"${NAME?is unset, and no env of the workflow sets it}"`. The generator cannot prove such a name unset -
`HOME` and `PATH` are set on every runner, a self-hosted runner brings its own environment, an earlier step
may write it to `$GITHUB_ENV` - so it does not refuse it; the shell can, and an unset name stops the step
red instead of running the command as if no value were given. An empty value is set, and passes. The
guard is POSIX, so on a step whose `shell:` is not bash or sh such a name is refused: set it in an `env:`. A
`params:` value that is neither a scalar nor `{ env: NAME }` is refused: it used to reach the command as
its Python text.

**A release aggregate derives `.github/workflows/release.yml`, the whole dispatch release** (si#490,
si#862). The aggregate under `ci: release:` that `produces: { release: <artifact> }` (a ReleaseTask) is
all it takes: no `workflows:` entry names it. Its `ci:` holds the machine, the platforms and the time limits:

```yaml
ci:
  release:
    tasks:
      all:
        depends_on: [check, notes, tag]
        passes: [tag]
        produces: { release: app-release }
        stop_on_failure: true
        ci: { runner: github-ubuntu, emulates: [linux/arm64], timeout_minutes: 60 }
```

- **`runner:`** the release job's machine, a kind with its labels as the top-level `runner:` takes it.
  Without it the job runs on the product's top-level `runner:`.
- **`emulates:`**, **`native:`**, **`timeout_minutes:`** and **`artifacts_timeout_minutes:`**, below.

**`workflows: release:` adds jobs** to the derived release.yml, beside the `release` job (they can `needs:
release` and read `inputs.version` and `inputs.dry_run`), with the workflow's `permissions:`, `env:`, `name:`
and `note:`; an entry with only those and no `jobs:` is fine, so `permissions: { id-token: write }` alone
reaches the `release` job. It is the one key the [switch rule](#a-product-with-no-workflows-ci) reads differently: declaring
it does not switch the derived file off, because PyPI's Trusted Publishing is bound to the file name
release.yml. A publish job no longer has to live in it: a publishing command in the release group, outside the
aggregate, gets a derived job of its own (si#916), and simplon's entry carries only `name:` and `note:`. Jobs
added here make the entry an Exception, so it carries `exception:` (si#864). **`exception:` without `jobs:`**
under `release` does switch it off, and
a `ci:` key on the release aggregate is then refused, because nothing would read it. Without a release
aggregate, `workflows: release:` is an ordinary declared workflow. Two release aggregates are refused (an
expression rule): each would derive release.yml.

**Retired by si#862**, each refused naming its new place: `release:`, `emulates:` and `timeout_minutes:`
under any `workflows:` key, and a workflow-level `runs-on:`, `runs_on:` or `runner:` under `release`
(beside no `flow:`). They now live on the release aggregate's `ci:`.

What the kernel writes:

- **The trigger.** `on: workflow_dispatch` with `version` (required) and `dry_run` (default **true**).
  There is no tag trigger: a release is started by a person who types the version.
- **`permissions:`** The `release` job's own block is `contents: read` raised by the scopes the
  catalogue gives the commands it runs (si#984): `release:tag` brings `contents: write`, `release:image`
  `packages: write`, `release:check` `actions: read`. A write scope sits there and only there (si#719).
  The workflow-level `permissions:` is the default of every other job without its own
  block: the product's `permissions:` under `workflows: release:` as written, or `contents: read` when it declares
  none. A scope the product declares there, such as `id-token: write`, also reaches the `release` job,
  whose block replaces the workflow's; a command's scope raises it, never lowers it.
- **`concurrency:`** One release per version, never cancelled in progress.
- **One job, `release`.** It cuts the tag in the checkout, checks that `git describe` is the version, runs
  the aggregate's leaves **in the plan's own order**, and ends with a dry-run step that prints the notes.
  The order is what rule 8 already checked at load, so the workflow orders nothing itself. Its first
  launcher step is `<launcher> help`, with no token in its environment (si#718): the launcher's first run
  builds its venv from PyPI, and that install no longer runs beside the token a `token: github` step gets.
- **Emulation, when you ask for it.** `ci: { emulates: [linux/arm64] }` on the release aggregate makes the job's first
  step register those platforms (buildx's `<os>/<arch>[/<variant>]` spelling) through
  `docker/setup-qemu-action`, pinned by commit, with the kernel's own binfmt image (si#570). The job is
  derived and takes no step of yours, so this is how a suite that runs a foreign-platform file, as a
  `test:file` e2e does, gets an emulator on a hosted runner. A job you write yourself registers it with
  its own step. **On an LXC runner** (`runner: { kind: self-hosted-container }`, the release job's or the
  product's) it is refused at generation (#722): the registration is refused there with `permission denied`,
  so the job would fail in its first step. Register the emulator once on the LXC runner itself with the
  `runner:arm64` command, as si#358 describes, and drop `emulates:`, or name a kind that can with
  `ci: { runner: }` on the release aggregate, as simplon does with `github-ubuntu`.
- **A native machine instead of emulation** (si#1321). `ci: { native: [linux/arm64] }` on the release aggregate builds and
  tests that platform in a job of its own, on a GitHub-hosted machine of that platform: `artifacts-linux-arm64` for what
  `artifacts` builds, and `release-linux-arm64`, before `release`, for what the aggregate itself plans. The jobs `artifacts` and
  `release` keep the platform left over. Where the image crosses as an archive, that is all a product writes:

  ```yaml
  all: { depends_on: [check, notes, tag], passes: [tag], produces: { release: app-release },
         ci: { native: [linux/arm64] } }
  ```

  - **What moves:** `build:image`, `test:image` and `test:image-provenance` of every image that declares the platform, for
    that platform (a `test:image-provenance` runs in a release only when the aggregate plans it); `build:image-file` and
    `test:file` of a file entry whose `platform:` names it; and any other command that
    pins it in `with: { platform: }` and publishes nothing, a command of your own included. `platform: native` runs on every
    machine, unless the command makes a file: that runs once. No other command of the release moves.
  - **A cross-compiled file** (`platform: linux/arm64` on the entry, made by a toolchain on the release's own machine) is
    built once, and the copy that goes out is the copy that was tested. What `artifacts` makes is handed to the native job
    and tested there. What `release` makes, or a preparation, is tested in `release`: that `test:file` runs the file there,
    emulated, so keep `emulates:` for the platform beside `native:`, or the emulator on an LXC runner.
  - **Every native job is prepared as the others are**: it runs each command of `ci: prepare:` first, on its own machine. A
    preparation that works on amd64 alone is red there. Each preparation costs its time in every job of the workflows, so
    keep in `prepare:` what every job needs. One that pulls an image from ghcr.io, named in its `with: { image: }`, does so logged in.
  - **What a moved command reads** has to be there. What it `consumes:` is handed over from `artifacts`, and the job then starts
    after `artifacts`, not beside it. `release-linux-arm64` runs before `release`, so nothing `release` makes can reach
    it. A command that makes such an input can go into `ci: prepare:`, and then every job makes its own. That is no way for
    what is published or is the record of a test, because the copy that goes out would not be the one that was tested: there,
    take the key off, or let nothing on the native machine read it. Refused when the workflows are generated, naming the
    command and what to change: a `mount:` of a path another job makes or of a directory above one (what `artifacts` makes is
    handed over once the command also `consumes:` it), a `release:image` in
    the aggregate without `archive:`, a copy out of the image the aggregate has published, and a pinned command listed after
    the push, which would run before it. An input that is declared nowhere is not seen: a mount of the whole checkout, or a
    file a command of yours opens by itself. Such a command is red in the native job when it needs the file, and says nothing
    when it does not mind that the file is missing.
  - **One tag over all of them.** Each job hands on its archive and its test record. `release:image` checks each archive
    against its own record, puts them together into one index, holds every platform against its test, pushes, and reads
    the index back, in the `release` job as in a promotion's. A platform that is missing, or that was built twice, is red
    before the push, in a dry run too. Where the aggregate itself pushes, that is before anything else is out as well: in
    every release, `release` runs the push with `--dry-run` as soon as the parts are there: right after its
    own build and tests of the image, ahead of every command listed after them. What `depends_on:` lists before those, a tag
    or a package, is out before the parts can be joined, so list what publishes after the build and its tests. Where a
    promotion job pushes, `artifacts` builds on the tag, so the tag is already out. The image has to cross as an archive: `archive:` on the build and on the push.
  - **The report is one over all jobs** (si#450). The native job, the job of another host and `release` hand their results
    on, and a last job `test-report` makes [the one report](../../with-what/test-levels/#in-ci-one-report-per-workflow-run),
    also when one of them is red. A `test:report` in the aggregate moves there.
  - **Machines and cost.** `linux/arm64` runs on `ubuntu-24.04-arm`, `linux/amd64` on `ubuntu-24.04`. They are free for a
    public repository; a private one pays for the minutes, which is why the kernel does not choose it for you. Name all
    but one platform of the image. A base image has to exist for the platform, as under emulation.
  - The key works the same with `handoffs: cache`. A platform with no hosted Linux machine, or one nothing in the release is
    built for, is refused when the workflows are generated.
- **A time limit** (si#720). The job carries `timeout-minutes`, by default the kernel's
  `RELEASE_TIMEOUT_MINUTES` (the source of its value is named where it is set, in `workflowgen.py`), so a
  hung release does not hold its runner for GitHub's default of 360 minutes. `ci: { timeout_minutes: <n> }`
  on the release aggregate sets another; a value that is not a positive whole number is refused at load.
  A promotion job (si#916) runs on the release job's machine and takes its time limit too, unless the
  publishing command it is derived for writes its own `ci: { timeout_minutes: <n> }` (si#1064). That limit
  covers the whole job, the producers placed in it before the command included, as the release aggregate's
  covers every member of the `release` job. It is the one `ci:` key such a command holds: another is refused
  at load. The key on a command no job is derived for (the aggregate plans it, a declared job runs it, it
  declares `unattended: false`, or no release.yml is derived, and no publish aggregate plans it) is refused
  when the workflows are generated, because it would shape nothing.
  The `artifacts` job (si#789) takes the release job's limit too, unless the release aggregate writes
  `ci: { artifacts_timeout_minutes: <n> }` (si#1084), that job's limit over every step of it, and the limit of
  each `artifacts-…` job of `native:`; a `release-…` one has the release job's. Where no
  `artifacts` job is derived, because no CI leaf is rebuilt on the tag, the key is refused when the workflows
  are generated, because it would shape nothing.

The version reaches each leaf that takes `tag` unpinned as `"$RELEASE_VERSION"`, exactly as
`release all --tag v1.4.0` would hand it on the command line. Two command fields decide the rest. They are
declared on the command, so a catalogue command brings its own and a command of your own declares them:

- **`publishes: true`:** the command's act cannot be taken back, so a dry run skips its step;
- **`token: github`:** the command authenticates to GitHub, so its step's `env:`, and no other step's,
  carries the run's `GITHUB_TOKEN`, in release.yml and in every derived CI file (ci.yml, a gate's file, a
  cadence file; si#1017) alike. Every generated checkout says `persist-credentials: false`, so the
  token is not left in `.git/config` for a build or test step to read either (si#507 for the release job,
  si#622 for every job). `release:check` and `release:tag` declare `token: github` for that reason: they
  fetch from and push to origin, and hand git the token themselves. A step of your own that runs
  `git push`, or `git fetch` against a private repository, has no credential in a generated job: make it
  a command that declares `token: github` and talks to origin through `simplon.tasks.gitops`, or say
  `checkout: false` and write the job's checkout yourself.
  The build commands that ask for the token to read GitHub Packages declare it too (si#1278):
  `build:nuget-pack`, `build:nuget-restore` and `build:conan-cache`, and `test:nuget` for a package's dependencies
  (si#1315). The job that runs one of them, or `build:image` or
  `build:image-file`, gets `packages: read` in every derived workflow, wherever the leaf stands: a main job, a cadence
  or gate job, a `python:`, `routes:` or `platforms:` cell, and in release.yml the `release` and `artifacts` jobs, a
  promotion job and a host job (si#1301). A cell and a host job are given the reads the catalogue names for their commands and
  never a write, because they publish nothing. A `ci: prepare:` command gets no token of the run (below).
  `build:fetch` gets the token only for an entry with a mirror in a GitHub release (si#1299), and no scope beyond
  `contents: read`. The secret an entry's `token_from:` names (si#1057) is no token of the run's: it comes as an
  `env: pass:` name does.
  **`build:maven-pack` gets none either** (si#1309): its container runs your Gradle build, where every plugin and
  dependency could read it, and in a release job that token may write. A `GITHUB_TOKEN` or a `gh` login on the host
  does not reach the container. What that container may write is a second question, answered by
  [a job that can publish](#a-job-that-can-publish). A build that resolves from a private registry cannot be packed
  with it today. The first product that needs it reopens the decision: it would get a job of its own with read access.
- **`token_reads: [packages]`** beside `token: github` (si#1451): what the token reads for this task beyond the repository's
  contents, by GitHub's names for `permissions:`. The kernel knows it for its own commands; for one of yours, or for what
  `toolchain:run` runs, you say it. Every derived job that runs the task gets the scopes, as it does for the commands above, and no
  other job does:

  ```yaml
  commands:
    contract: { impl: "app.checks:contract", help: "Test against the published library.", unattended: true,
                token: github, token_reads: [packages] }
  ```

  In a firn model it is `token = "github"` and `token_reads = "packages"`. A task takes it from its command and can say its
  own, `token_reads: []` for none. It names reads alone: a write, a name that is no scope and a list without
  `token: github` are refused. **The scope belongs to the whole job:** every other task in it with `token: github` can read the same,
  and a task without it gets no token. In a job you write yourself the `permissions:` are yours.
- **`env: pass:`** on the leaf's command (si#836): a secret a publish reads under its own fixed name, such
  as the Gradle Plugin Portal's `GRADLE_PUBLISH_KEY` and `GRADLE_PUBLISH_SECRET`, is named there and
  nowhere else. The leaf's step gets each name in its own `env:` as `${{ secrets.<NAME> }}`, and no other
  step does; store the secret under that name in the repository's Actions secrets. The release job checks,
  before the cut and on a dry run too, that every such secret is set, reading `secrets.X != ''` and never
  the value, and is red naming the ones that are not: a missing secret would otherwise reach a publishing
  step as an empty string on the real run only, after the tag. A name the kernel fills itself keeps that
  mechanism: `GITHUB_TOKEN` for a `token: github` leaf, `GH_APP_TOKEN` for a `token: app` leaf. Any other
  `GITHUB_*` name is refused at render, because GitHub refuses a secret by that name; the run's own
  `GITHUB_TOKEN` reaches only a `token: github` leaf. Only derived jobs fill names this way, the
  release's and, since si#1017, those of ci.yml, a gate's file and a cadence file, so `env: pass:` and
  `token:` reach the same jobs; the check that every secret is set runs in the release job only. A job
  of your own writes its step's `env:` itself.
- **`token: app`** (si#534): the command writes to one repository the run's own token cannot reach, such as
  a Homebrew tap. The leaf binds it as `with: { repository: <owner>/<repo> }`, and the generator puts an
  `actions/create-github-app-token` step (pinned, v3.2.0) directly before the leaf's step, in the derived
  release job and in any job of your own. That step mints a token for that one repository with
  `contents: write`, under the leaf step's `if:`, so a dry run mints nothing. The leaf step alone reads it,
  as `GH_APP_TOKEN` in its `env:`. The app's two secrets are named after the repository: its name,
  every character outside `[A-Za-z0-9]` written as `_`, upper-cased, so `marcozwyssig/homebrew-public` reads
  `HOMEBREW_PUBLIC_CLIENT_ID` and `HOMEBREW_PUBLIC_APP_KEY`. Refused at render: a leaf with no `repository` or
  one not shaped `<owner>/<repo>`, a name whose prefix GitHub would refuse as a secret name (it starts with
  a digit or with `GITHUB_`), a step whose `env:` is not a mapping or sets `GH_APP_TOKEN` itself, and an
  aggregate step whose plan holds such a
  leaf among others, because one `run:` line would hand the token to all of them. Run the leaf as its own
  step. In release.yml the derived `release` job checks, before the cut and on a dry run too,
  that every such secret of the workflow's `token: app` leaves is set, reading `secrets.X != ''` and never
  the value (si#574). A leaf in a job that names an `environment:` is not checked, because the release job
  cannot see that environment's secrets; the generated file says so above the `release` job.
- **`token: app` with `owner:`** (si#1026): a leaf that binds `with: { owner: <owner> }` and no
  `repository` gets a token for every repository of that owner the App is installed on: the same step,
  with `owner:` and no `repositories:`, which is the action's own owner-wide form. It is minted with
  `contents: read` only, because a token over every repository that could write is the widest the
  kernel would mint. Its secrets are named after the owner with suffixes of their own, so
  `owner: marcozwyssig` reads `MARCOZWYSSIG_OWNER_CLIENT` and `MARCOZWYSSIG_OWNER_PEM`: a repository's
  names end in `_CLIENT_ID` and `_APP_KEY` and these end in neither, so no repository name can make one
  pair serve both a read-only owner App and a writing repository App. The release job's check covers
  them as it covers a repository's. Refused at render: an `owner` that is no GitHub login
  (alphanumerics or single hyphens, not at either end, at most 39 characters), and a written but empty
  `repository` beside it, which is never read as "owner-wide". A bound `repository` decides over `owner`. The command must take an `owner`
  parameter for the binding to be accepted; the body of `support:workflows-census` does, and with such a token it lists
  its population through `GET /installation/repositories` and is red unless the App is installed on
  all of the owner's repositories. `token:` may be written on the leaf itself, so a catalogue command that
  does not declare it is given an App token only where a product asks:

  ```yaml
  commands:
    census: { impl: "simplon.tasks.workflowscensus:census", help: "Measure how the workflows are made." }
  ci:
    test:
      tasks:
        workflows-census:
          command: census
          unattended: true
          token: app
          with: { owner: marcozwyssig, output: build/workflow-census.json }
          ci: { cadence: nightly }
  ```

  It names the body and not the coordinate, because a `support:` coordinate stands under `support:` alone, and a derived
  workflow runs nothing from there (si#1422). simplon itself runs this one by hand, because its table names private repositories. In a public repository a run's log is public too, so
  place a command that reads private repositories in a job only where its output may be read by everybody.

Refused in `workflows: release:` beside the derived release:

- an `on:` (a second trigger would start a release with no version) and a `concurrency:`;
- `flow:` (each derives its own trigger);
- a job of your own called `release`;
- an `env:` that sets `RELEASE_VERSION`.

Refused at generation:

- an aggregate that passes no `tag`, or passes a second parameter a dispatch cannot fill;
- `ci: { emulates: }` on a runner kind that cannot register emulation;
- a leaf that is not `unattended: true`.

Your own jobs may stand beside it and `needs: release`.
[Cutting a release](../releasing/#a-dispatch-release-that-stopped-half-way) says how a run that stopped
half-way is finished.

**`derive:` on a step writes the pipeline the command tree already implies** (si#267). A step that
declares it is not one step but a placeholder for however many the named groups carry:

```yaml
    jobs:
      self-build:
        runner: { kind: self-hosted-debian, labels: ghr-8 }
        steps:
          - derive: [build, test]
```

Every **leaf** of each named group that may run with nobody watching becomes a step, in the order the
manifest declares it. Leaves rather than aggregates, because a GitHub job stops at its first red step -
emitting `test all` would collapse four verdicts into one and lose the order its members were written
in. An aggregate is skipped without comment, because nothing is missing from the file; a leaf that is
skipped **is named in the file**, with the reason, since a reader wondering where `test simplon-acceptance` went is
standing in the workflow and not in the kernel's source.

Which leaves may run is the `unattended:` flag from [command and task](../task-and-command/), declared
in the platform catalogue once for every product that imports the coordinate. A leaf that says nothing
is refused by name rather than guessed at.

**A derived step stands beside your own**, and that is the reason it is a step rather than a key on the
job. A product that wants the derived pipeline plus a Check Run reporter writes both and decides where
the seam falls:

```yaml
        steps:
          - uses: actions/setup-node@v4
          - derive: [build, test]
          - command: release image
```

A job-level `derive:` would have had to refuse `steps:` beside it — and that refusal would have been an
expression rule, forbidding something a product legitimately wants and sending it back to writing the
whole file by hand, which is the work this feature exists to remove.

**An artifact that crosses a job boundary is handed over** (si#344). Every job starts on a fresh machine, so
a file one job writes is not there for the next. When a command in one job `produces:` an artifact that a
command in another job of the same workflow `consumes:`, the generated file says so itself:

- the producing job archives the artifact's `path:` with `tar` after its last producing step and uploads it
  under the artifact's name;
- the consuming job gets `needs:` on the producing job (after any `needs:` you declared), and downloads and
  unpacks it before its first step, so a verbatim `run:` or `uses:` step that reads the file finds it too
  (si#789).

The archive keeps the path and the file modes, which `upload-artifact` alone does not. Producer and consumer
in one job hand nothing over, and a workflow with no such edge is written exactly as before. The archive is
kept for one kernel value, the upload step's `retention-days`: 7 days, so a red job can be rerun alone after a
weekend (si#944), and 1 day for a dry run, because archives count against the account's Actions quota (si#1382). A producer written as a verbatim `run:` line is not seen: write it as a `command:`. On 2026-12-23 the
hand-off ran on GitHub's Windows and macOS runners (si#1311): a plain artifact crossed with its mode, and an archive
with a link out of its path was red on both. On macOS the kernel's check refused it; on Windows `tar` failed on the
link before that check. Links inside the path are not measured on Windows.

**What cannot be handed over is refused when the workflow is generated,** naming the workflow and the jobs
involved, and the artifact where one is the cause:

| The workflow would... | Refused because |
|---|---|
| consume an artifact that no job in it produces, and that has no `registry:` | nothing puts it there. A release whose evidence no job writes would be green with no test run |
| consume, in one job, before the step of that job that produces it | the order is yours; the data only checks it |
| consume an artifact that is produced in more than one job, or in a matrix job | one run uploads one artifact once |
| hand over an artifact with no `path:` | there is no file. An image stays in one job's docker daemon, so build and use it in one job - or, as `release:image` does since si#789, consume beside it an artifact with a `path:` that the same step produced (`build:image`'s `archive`), on a port that verifies it against the evidence ([the kinds page lists them](../../with-what/kinds/#ports)): that one crosses and carries it. The archive is written only by a build of every declared platform, so `archive:` on a `build:image` whose `with:` pins `platform:` is refused at load (si#1094): narrow ci.yml's build with `ci: { params: { platform: } }` instead, as simplon's own `build image` does. On any other port the image is refused |
| hand over an artifact whose name holds a `${{` expression | GitHub evaluates it in `with: name:`, so the artifact would be uploaded under a name other than the one written |
| hand over an artifact whose name holds one of `" : < > | * ? \ /`, a carriage return or a line feed | `upload-artifact` rejects exactly these in an artifact name (si#1024, its own list, pinned). Any other name crosses as it is: `app+checked` and `app checked` included; the archive it crosses in is named with the name percent-encoded, so no shell or glob reads more into it |
| hand over an artifact whose `path:` is absolute or has a `..` segment | `tar` stores it somewhere else, so the consumer finds nothing where it looks |
| hand over an artifact whose `path:` covers what the consuming job runs (the checkout itself, `.git`, `build/tools/bin`) | what another job wrote would be run there (si#1311) |
| hand over from a job with an `if:` that the consuming job does not share | a skipped producer skips its consumer, and a skipped job is not red: the run would be green with nothing done |
| have jobs that need each other | GitHub refuses the file. If your own `needs:` form the loop, the message says so |

A hand-off between two workflows is not generated: give the artifact a `registry:` and let the body fetch it.

A test that reads a directory another command writes says so with an edge, or nothing runs that command before it where the kernel picks what runs: `test:image` takes it on `source:` (si#1094), beside the `mount:` that puts it in the container, and `toolchain:run` writes one on `out:`. The release's `artifacts` job then runs the writer before the test, and a job boundary hands the directory over by its `path:`.

**`runner:` names a KIND of machine, and the kernel supplies what follows from it** (si#267). This is
the answer to a day that was spent twice: moving one repository's CI to a self-hosted runner meant
learning that `actions/setup-python` never installs Python, that a container job cannot be the thing that
provisions docker, and that `DELIVERY_DOCKER_BOOTSTRAP=1` exists — all of it already written down, in a
comment in another product's manifest.

```yaml
    jobs:
      self-build:
        runner: { kind: self-hosted-debian, labels: ghr-8 }
```

| kind | `runs-on:` | `setup-python` | environment |
|---|---|---|---|
| `github-ubuntu` (the default) | `ubuntu-latest` | yes | — |
| `self-hosted-debian` | yours to name | **no** | `DELIVERY_DOCKER_BOOTSTRAP: "1"` |
| `self-hosted-container` | yours to name | **no** | `DELIVERY_DOCKER_BOOTSTRAP: "1"` |
| `github-macos-arm64` | the `macos-arm64` cell's (`macos-latest`) | yes | `DELIVERY_ROUTE: venv` |
| `github-windows-x64` | the `windows-x64` cell's (`windows-latest`) | yes | `DELIVERY_ROUTE: venv` |

The two GitHub-hosted macOS and Windows kinds (si#686) take their label from the platform cell they
name, so `ci: platforms:` and a runner kind cannot name two different machines for one system; see
[a binary compiled from your source, for the host's platform](#a-binary-compiled-from-your-source-for-the-hosts-platform).

**`self-hosted-container` is a self-hosted runner that is itself an LXC container** (#722, si#863), such as
firn's `ghr-7` and this repository's `ghr-8`. It reaches Python and docker as `self-hosted-debian` does, and it
**cannot register emulation**: `tonistiigi/binfmt --install`, which `docker/setup-qemu-action` runs, is refused
there with `permission denied` on `/proc/sys/fs/binfmt_misc/register` (si#358). So a derived CI job on it
registers nothing for a leaf's `ci: emulates:` and names the gap in its note, and a release whose `emulates:`
would run on it is refused at generation. Register the emulator once on the machine instead, by hand and as
root, with the `runner:arm64` command (si#358's boot-time registration in the container's own
`binfmt_misc`), and drop `emulates:`.

The **label stays yours**: `ghr-8` names one machine and no kernel can guess it, and
`[self-hosted, Linux, X64]` is not an answer — it describes every self-hosted Linux machine the account
will ever register, so the day a second one joins, the jobs are shared out with nothing saying so. A kind
that carries no label of its own therefore refuses until the job names the machine.

What the kind buys is the rest. A `python:` pin on a kind that cannot honour it is **refused at
generation**, because a pin that cannot be honoured reads as a guarantee and is a wish; the kind's own
environment is merged into the job's, and a variable the two set differently is refused rather than
resolved. The kind's one-line reason is written into the generated file, so a reader who finds
`runs-on: ghr-8` beside `DELIVERY_DOCKER_BOOTSTRAP: '1'` does not have to find the kernel to learn why
they belong together.

`runner:` and `runs-on:` answer the same question, so declaring both is refused. **Neither is
deprecated:** `runs-on:` is the whole of what a product needs when its machine has nothing to teach
anybody, and a new kind is added to the kernel's table once, for everybody, rather than described again
in each manifest.

**`runs-on:` may be a label, a list of labels, or GitHub's `group:`/`labels:` mapping** - all three of
GitHub's shapes, carried through as written. A list is the documented way to reach a self-hosted runner,
because one label is rarely enough once an account has more than one machine:

```yaml
    jobs:
      template:
        runs-on: [self-hosted, windows, vmware]
```

Until 0.16.0 the value was coerced with `str()`, so that list came out as the single label
`"['self-hosted', 'windows', 'vmware']"` - valid YAML, valid GitHub syntax, and a runner that cannot
exist, so the job queued for ever with no error anywhere (si#266). A value GitHub has no reading for at
all - a number, a bool, a list with something other than a label in it - is refused naming the line.

**A workflow of jobs that declares no `on:` runs as CI** (si#787): on a pull request, on a push to
`main`, and by dispatch - not on a push to every branch, which beside `pull_request` runs the whole CI
twice for every push to a pull request's branch. A product on another default branch, or with any other
reason, writes `on:` and keeps what it wrote. **A deployment never gets the CI default**: a `flow:`
workflow that declares no `on:` is dispatched by the derived release (si#786), and where the kernel derives
no release it is refused. A step the kernel has no business modelling - `pypa/gh-action-pypi-publish`, an
upload, a shell script that reports something - is written out verbatim beside the resolved ones.

A command step keeps its modifiers, which is what lets it stay a command step:

```yaml
steps:
  - name: The system gate
    command: test system
  - name: Publish the report
    if: always()
    command: test report
```

Without that, every step carrying a `name:` or an `if:` would have had to be written as a verbatim
`run:` line - the hand-typed, unchecked string this section exists to abolish. Measured across six real
products: **34 of 41** command-invoking steps carry one of `name:`, `if:` or `env:`.

A command step that declares no `name:` shows its `run:` line in the Actions UI, and that line is
`exec ./myctl.sh test all` - the string you type in a checkout, run as the step's own process. The
kernel does not invent a name for it; say `name:` if you want different words.

The `exec` is how a cancelled run stops cleanly (si#666). GitHub cancels a step by signalling the step's
shell and nothing below it; without `exec` that shell dies alone and the kernel and its test run keep
going, reparented, with no report written. With it the kernel is the process that is signalled, and it
hands the stop on to the test run, which writes its report on the way out. The `run:` line is one
command, so nothing after it is skipped. A step whose declared shell is not bash or sh (`shell: pwsh`,
an expression, at the step, job or workflow level) keeps the plain line.

Three things are the kernel's, and all are settings you should not have to remember. Every job starts
with a step that removes the containers a cancelled job left running on a self-hosted machine, ahead of
the checkout it would otherwise write into ([CI hosts](../ci-hosts/), si#756), and then gives back to the
runner's user the files such a container left as root, which the checkout could not clean (si#991). The checkout is
emitted with `fetch-depth: 0`, because `actions/checkout` defaults to a shallow clone that carries no
tags - so anything deriving a version from one gets a wrong answer *silently* rather than an error - and
with `persist-credentials: false`, so the job's token is not left in `.git/config` for every step to
read (si#622); and `python:` becomes a `setup-python` step, or nothing at all if you declare none. A job that wants neither
says `checkout: false` and writes its own.

**Your comments survive.** `note:` may sit on the workflow, on a job or on a step, and is written out as
a comment in that position. That is a requirement rather than a nicety - a real workflow carries measured
values and the reasoning for absences, and a generator that dropped them would make the file worse than
the one it replaced.

{{< callout type="warning" >}}
**`on:` is a boolean in YAML 1.1.** `yaml.safe_load("on: [push]")` gives you a mapping keyed by `True`,
not by `"on"`. Write the trigger the natural way here - the loader reads both spellings - but if you ever
parse a workflow yourself, look under `True`, or you will search a section you never had and read the
miss as an answer.
{{< /callout >}}

#### A product with no `workflows: ci:`

**`support github workflows` derives `.github/workflows/ci.yml` from the command tree** when no entry
under `workflows:` is keyed `ci` (si#858). Declaring `workflows: ci:` is the switch, and the only one: a
product that declares its CI keeps exactly the file it renders today, and every other product gets the
derived one beside whatever else it declares. A product with no `workflows:` section at all gets it too.
`workflows: release:` is the one key read differently (si#862): beside a release aggregate it adds jobs to
the derived release.yml, and only an `exception:` without `jobs:` switches that file off.
The same rule holds for [the cadence files](#variant-keys-how-a-leaf-runs) (si#860): a declared key
switches off the derived workflow of that key and no other, so `workflows: ci:` keeps `ci-nightly.yml`,
and `workflows: ci-nightly:` keeps ci.yml. With `workflows: ci:` declared, a variant key on a leaf that
would run in ci.yml (`python:`, `platforms:`, `timeout_minutes:`, `emulates:`, without a `cadence:`) is
refused: the file is yours, and nothing would read the key.

**What runs** is the rule of `derive:`: every leaf of a `build` or `test` group of the `ci` area,
nested groups included, that says `unattended: true`. Aggregates are passed over, because their members
are leaves in their own right. A leaf that has not ruled on `unattended:` is refused by name; a leaf
with `unattended: false` is left out and named in the file with that reason, as `test simplon-acceptance` is.

**`ci: { skip: "<reason>" }` on a command keeps one leaf out** and says why, in the file, beside the
leaves left out for `unattended: false`. A skip wins even where `unattended:` is undeclared, which only
matters to a leaf that would run. A bare `ci: false` and a skip with no reason are refused: they would
have worked, and they say nowhere why a leaf is not verified ([the rules](../../with-what/rules/)).
`ci:` on any command that is not a leaf under `ci build` or `ci test` (a `cd`, `support` or `ci release`
command) is refused too: no derived CI selects it, so the key would do nothing. On an aggregate there it
holds only [`gate:`](#gate-an-aggregate-that-runs-only-when-it-is-asked-for), with `cadence:` and
`timeout_minutes:` beside it.

```yaml
ci:
  test:
    tasks:
      shop-system: { command: "test:suite", level: system, type: functional, ci: { skip: "needs a running lab; run by hand before a release" } }
```

**`cadence: tag` beside the skip runs the leaf on the tag alone** (si#1098). No ci file runs it, as for any
skip, and the release's `artifacts` job (below) does, where the release
consumes what it builds: firn's linux/arm64 check of its builder image, native-image under QEMU for up to
9000 s, which no push should wait for and `release push-builder` cannot publish without. The skip's reason
says why ci.yml leaves it out, and the file names it with that reason and `cadence: tag`. `cadence: tag`
without `skip:` is refused for the reason a bare `ci: false` is; beside `skip:` no other value of
`cadence:` and no other key stands. A leaf of a ci file that consumes what only such a leaf produces is refused
by name (unless the artifact has a `registry:` it is fetched from), and so is a tag leaf release.yml does
not run (no step of it consumes what the leaf produces, or the leaf says `unattended: false`) and one in a
product with no derived release.yml.

```yaml
ci:
  test:
    tasks:
      builder-arm64:
        command: "test:image"
        level: component
        ci: { skip: "native-image under QEMU, 9000 s: too slow for every push", cadence: tag }
        consumes: { image: firn-builder }
        produces: { test-result: firn-builder-check-arm64 }
```

**A `generated:` producer is left out where `test:generated` runs** (si#886). The staleness gate
regenerates every [`generated:`](#generated---the-files-that-must-be-what-their-command-produces) entry
and compares it with the committed tree, so the entry's `by:` command run before it in the same job
would leave it comparing the regenerated tree with itself, and every leaf after the producer would run
on that tree instead of the committed one. So when a leaf of the run instantiates `test:generated`
(whatever your command calls it), every leaf that is the `by:` of a `generated:` entry is left out and
named in the file with that reason. You write no `ci: { skip: }` for it. Without a `test:generated` leaf
in the run nothing compares the tree, and the producer runs like any other leaf; a `by:` that names no
leaf of `ci build` or `ci test` (a `support` command) changes nothing. A gate's own file is a run of its
own: where a gate's members hold a `test:generated` leaf, a member that is a `by:` is left out of that
file and named there, since a member cannot declare `ci: { skip: }`.

**`test:model-verify` runs before what regenerates** (si#1242). It compares the committed firn output with
its model and writes nothing, and the leaves of a run share one checkout. So it moves in front of the first
`test:generated` leaf, and of the first `build:model` leaf with the same `cwd`: after either of them it
would compare the regenerated tree with itself. `test:model-projects` with the step `verify` does the same, in front of
`build:model` in any directory and of `build:model-projects` with the step `gen` (si#692). In an aggregate of your own you write the order, so put it
before those two there.

**A leaf whose command needs a parameter nothing binds is refused** (si#887). A derived step runs the
command with nothing but its `ci: { params: }`, so a catalogue command that cannot run without a value
(`build:homebrew-formula`'s `source`, an artifact's `name` a
port would hand it) would be red in every run. When neither the command's `with:` (a `produces:` or
`consumes:` binding counts, it is written there) nor `ci: { params: }` binds such a parameter, generating
the workflow is refused, naming the command, the parameter and the two ways out: bind it for the derived
run with `ci: { params: }`, or keep the leaf out with `ci: { skip: }` (for a gate member, which cannot
declare `ci: { skip: }`, take it out of the gate). Which parameters a command cannot run
without is the catalogue's (`required` on the command's parameter in its model), not the signature's: an
empty default refused by the body counts. A product's own command has no model, so its body's signature
says it (si#903): a parameter without a default is one the command line reads as a positional, and the
derived step passes none, so it is refused the same way. That reads the body at generation, as the CLI
does to run it: a body the generator cannot import is one the step could not run either. A leaf that is
skipped or left out is not asked. The release's `artifacts` job (si#789), which runs a leaf once more on the
tag, does not apply `ci: { params: }`: a leaf it selects whose parameter only `ci: { params: }` binds is
refused there, and the way out is binding it in the command's `with:`.

**The order is manifest order, a consumer after its producer.** Manifest order is the loaded
manifest's: the platform's group order (`build`, then `test`, then nested groups such as `test.x` in
catalogue order) and, inside a group, the order your YAML writes. The one extra precedence is a port: a
leaf that `consumes:` an artifact runs after the leaves that `produces:` it, and moves no further than
that. A cycle through the leaves' artifacts is refused, naming the loop, and so is a leaf that consumes
what a leaf the CI does not run produces, unless the artifact has a `registry:` it is fetched from. So
every `build` leaf runs before every `test` leaf, and no `test` leaf is last because the YAML lists it
last: it does not need to be, as the next paragraph says.

**One red leaf hides none of the others.** A GitHub job stops at its first red step, so every leaf after
the first runs `if: ${{ !cancelled() && ... }}` and the job is red if any leaf was. The `...` is the
preparation: the disk preflight where the machine's disk persists, before it the docker probe if the job uses
docker, and the commands it names in `ci: prepare:` (below). They run first, carry the ids
`prepare_docker`, `prepare_disk` and `prepare_install`, and every later leaf also asks that each one
present succeeded, so after a red preparation the leaves are skipped instead of every one turning red
for the same cause. The report and its upload still run (`after_all`, below) and say what they found.

**The probe, the disk preflight and the cleanup are `runner:*` commands** (si#1194) under `support runner`. Every product
has all three (si#1437), and the probe goes into a job when one of its commands runs in an image
([when, and how to ask for it](../ci-hosts/#can-the-kernel-run-a-container-at-all-si623)). The job finds them by command, not by name, so
one you place under a name of your own runs under that name:

```yaml
support:
  groups:
    runner:
      tasks:
        docker-probe: { command: "runner:docker-preflight" }
```

They are placed there and nowhere else: a `runner:` command under another group is refused at load.
Until si#1194 these were `support:ci-docker-preflight`, `support:ci-disk-preflight` and
`support:ci-disk-cleanup`. There is no alias: an old coordinate is refused as unknown.
[Preparing a CI host](../ci-hosts/) has the other three.

**`ci: prepare:` names the preparation yourself** (si#992). A derived job installs nothing on its own:
beside the phase groups under `ci:`, `prepare:` lists the commands every derived job runs before its
leaves, in the order written, as you type them after the launcher:

```yaml
ci:
  prepare: [support install]
  build:
    tasks:
      ...
```

Each runs as a preparation step (`prepare_install`, then `prepare_install_2`, ...) in the main job, a
cadence or gate job and every python or route cell job, whatever body the command runs (the catalogue's
`support:install` or one of the product's own, `override: true`), and every later leaf waits for each one's
success. A command the merged tree does not hold is refused at load, naming it, and so is a value that is not
a non-empty list. Without the key no derived job prepares, and the file says nothing about it.

**A preparation step gets the variables its command names** (si#1370): each `env: pass:` name and the secret of an
entry's `token_from:`, from the Actions secret of the same name, in the step's own `env:`, in ci.yml, a cadence or
gate file, release.yml and pages.yml alike. An aggregate gets those of all its leaves. In ci.yml, a cadence and a gate
file it gets their `ci: env:` literals too, as their own steps do; two leaves that give one name two values are refused.
The release checks these secrets with the others before the cut. A preparation runs in every derived job off a platform
cell, so name there only what every one of them may read.

**It gets no token of the run** (si#1301), whatever its command declares: neither `GITHUB_TOKEN` nor the token minted for
`token: app`. The run's token would reach every one of those jobs, the publishing ones with their write scopes
included. So a command that
reads GitHub Packages (`build:conan-cache`, `build:nuget-restore`, or a `build:image` whose Dockerfile names a private ghcr.io image) does not
belong in `ci: prepare:`: place it as a leaf, ahead of the leaf that needs what it fetches. Rejected: handing the token
to a preparation whose command declares `token: github`. **Reopen** when a reachable product needs a preparation that
reads GitHub Packages and cannot be a leaf.

**A job on a platform cell runs none of them** (si#1247, Marco 2026-12-17): a job on a runner kind that is
one (`github-macos-arm64` or `github-windows-x64`, as an aggregate's `ci: runner:` or as the product's own
`runner:`, in ci.yml and release.yml alike) and every `ci: platforms:` cell, a Linux one included. `ci: prepare:` sets up your own machine; a platform cell is a GitHub-hosted machine thrown away
after the job, and on macOS and Windows it has no Linux docker, so firn's `build toolchain` (a docker image
build) failed its macOS job before the first leaf. The kernel cannot tell a command that needs docker from
one a host needs, so the machine decides, as release.yml's host jobs always did (si#686); the job's file
says why it has no preparation. A preparation such a job needs is its aggregate's first member, with
`stop_on_failure: true` holding the rest behind it. Rejected: a per-aggregate `ci: { prepare: [] }` (every
product with a host aggregate would have to remember it, or go red on the host at run time) and a
catalogue mark per command for "needs docker" (a product `impl:` or an aggregate is opaque to it). **Reopen**
when a reachable product needs a preparation on a platform machine that cannot be an aggregate member.
Such a job's registry login asks only for the images its leaves name in `with: image:` (si#1257), as
every job does (si#1486): an image `ci: prepare:` builds on your own machine is built nowhere there, so
asking for firn's never-published toolchain image got a 404 and held every leaf back.

The derived release.yml reads it too (si#992, decision F5): the `release` job, `artifacts`, each job of
`ci: native:` (si#1321, a GitHub-hosted Linux machine with docker), every promotion job and the website's `docs` job run the named commands, in order, before any command of their
own. In `release` they run after the launcher is provisioned and before the tag is cut, so a failed
preparation stops the release before the tag exists. `pages` and `rollout` run no command of the product
and get none. pages.yml's `docs` job (`website: pages: push`) runs them before its command too.

Declaring `toolchains:` no longer adds a `support install` step (si#1003, reversing si#858's "install
where `toolchains:` is declared"). Under `CI=true`, `support install` provisions only oras and skips
every other gate, and oras is provisioned on demand where a command needs it, so the derived step
provisioned nothing a leaf needed; this was measured on a scratch product and on simplon's own CI run
48138606075. **Reopen** when a host gate of `support install` stops skipping in CI, or when a leaf is
measured red on a runner for want of a toolchain; until then a product that wants a preparation names it
in `ci: prepare:`.

**A consumer waits for its producer.** A leaf that consumes what another leaf produces would go red on
the missing file if its producer went red, so one cause would show as two red steps. The producer
carries a step id made from its command words (`build wheel` gets `leaf_build_wheel`),
and the consumer's condition also asks `steps.<that id>.outcome == 'success'`: a red producer leaves
its consumer skipped, not red. An artifact fetched from its `registry:` has no producer in the job and
adds nothing to the condition.

**`after_all: true` on a command puts its leaf last** and runs it `if: always()`: `test:report`, which the kernel places
in every product with a test, says it, so the report is written over every verdict, red ones included. Its upload follows it, `if: always()`,
archiving the reports directory. Where the test levels run in several jobs or cells of the workflow, both move to a
last job, `test-report` ([one report per run](../../with-what/test-levels/#in-ci-one-report-per-workflow-run)). An
`after_all` leaf that produces what another leaf consumes is refused: last, it would run after its
consumer.

**A step that starts the launcher runs on this run's own checkout, or not at all** (si#1464). A condition that holds
after a red step (`always()`, `!cancelled()`, `failure()`) also asks for the checkout: the checkout has the id
`prepare_checkout`, and the step reads `if: ${{ always() && steps.prepare_checkout.outcome == 'success' }}`. That holds for
every generated step and for the condition of a `command:` step you write. A job with `checkout: false` is held to the one
`actions/checkout` step it writes itself; a job with none, or with several, stays as it is written.

**ci.yml keeps nothing for the release** (si#789). A release does not promote what an earlier run of ci.yml
built: it builds again, on the tag, in its own run. The derived release.yml gets an `artifacts` job after
`release`, which selects the CI leaves (a build or test command ci.yml would run, unattended, with no
`ci: { skip: }`, and one whose skip says `cadence: tag`, si#1098) that produce an artifact a leaf of release.yml consumes, and the tests whose `evidence:` a
release step consumes, then the producers of what those consume. What release.yml makes itself is not rebuilt.
The job runs on the release job's machine, with its emulation and time limit (its own where the release
aggregate writes `ci: { artifacts_timeout_minutes: <n> }`, si#1084), and with the release's parameters,
not a leaf's `ci: params:`, so what is built and tested is what the release publishes. It hands each
artifact over to the jobs that consume it in the same run. On a real run it requires the tag the
`release` job pushed to be on origin at this commit; on a dry run, which pushes no tag, it cuts the tag in
its own checkout, so the build is stamped with the version a real run would release. A product whose CI
builds nothing the release consumes gets no `artifacts` job. Which commands those are for your manifest is
shown by `support github workflows`, which writes the job into release.yml.

**The machine is the product's top-level `runner:`**, the same kinds a job's `runner:` takes. Absent,
it is `github-ubuntu`:

```yaml
runner: { kind: self-hosted-debian, labels: ghr-8 }
```

The derived workflow's main job is `ci`, on that machine, triggered on a pull request, a push to `main`
and by dispatch, and it reads only (`permissions: { contents: read }`). A push to a pull request
cancels that pull request's run in progress, and nothing else is ever cancelled (si#990):

```yaml
concurrency:
  group: ci-${{ github.event_name == 'pull_request' && github.ref || github.run_id }}
  cancel-in-progress: true
```

Only pull-request runs share a group, one per ref. A run on the default branch or a dispatch takes a group
of its own (its run id), so it is never cancelled and never displaced: GitHub keeps one pending run per
group, so a per-ref group would let a newer push replace a waiting default-branch run. No branch name is
written, so a product whose default branch is `master` gets the same rule. There is no key for that: a
product that wants every superseded run kept declares `workflows: ci:`. The gate and cadence files keep
`cancel-in-progress: false`.

**`ci: main_queue:` says what happens to the default-branch push runs waiting behind one in progress**
(si#1075), in GitHub's own concurrency words. It stands beside the phase groups under `ci:`, as `prepare:`
does:

```yaml
ci:
  main_queue: single   # each (the default) | single | max
```

- **`each`**, or no key: the rule above, one run per push, each in a group of its own.
- **`single`**: a push run shares its ref's group, so a default-branch run in progress finishes, and of the
  push runs waiting behind it GitHub keeps the newest (one pending run per group). A burst of merges on one
  machine costs one more run instead of one per merge. A pull request's run is still cancelled by the next
  push to it.
- **`max`**: the same group with GitHub's `queue: max`, so every push runs, in order, up to GitHub's 100
  pending runs, and no verdict is replaced. GitHub refuses `queue: max` beside `cancel-in-progress: true`, so
  no run in progress is cancelled under `max`, a pull request's included: every push to a pull request runs
  too.

```yaml
concurrency:   # single
  group: ci-${{ github.event_name == 'workflow_dispatch' && github.run_id || github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
```

```yaml
concurrency:   # max
  group: ci-${{ github.event_name == 'workflow_dispatch' && github.run_id || github.ref }}
  cancel-in-progress: false
  queue: max
```

A dispatch keeps a group of its own under both, so nobody's dispatch is replaced. Under `single` a replaced
run ends `cancelled`, and its commit gets no CI verdict of its own. Whatever follows a green CI run -
pages.yml, auto-merge - starts only for a run that succeeded, so it follows the newest commit and skips the
replaced ones. `release:check` refuses
a replaced commit and names the way out: release the commit the default branch carries now, whose run is
the one kept. Do not re-run the replaced run to release it: the re-run joins the same group and may replace
the head's waiting run in turn. The cadence files keep their own groups. With `workflows: ci:` declared the
kernel derives no ci.yml, and the key is refused there: it would shape nothing.

**`ci: trigger:` says which events start ci.yml** (si#1058), in GitHub's event words, beside `main_queue:`:

```yaml
ci:
  trigger: push   # pull_request (the default) | push
```

- **`pull_request`**, or no key: a pull request's events, a push to the default branch and a dispatch, as above.
- **`push`**: a push to any branch and a dispatch, and no pull request event (netctl#935). A pull request's
  head is verified once per push instead of twice, by the push run, whose checks GitHub shows on the pull
  request when the branch is in this repository. What the push run does not do is build the merge result
  (`refs/pull/<n>/merge`) or run for a pull request from a fork, whose pushes land in the fork. The runs a newer
  one supersedes are then a branch's own, so a push to a branch other than the default one shares its ref's
  group and cancels the run in progress, and a default-branch push or a dispatch takes its run id:

  ```yaml
  concurrency:
    group: ci-${{ github.event_name == 'push' && github.ref != 'refs/heads/main' && github.ref || github.run_id }}
    cancel-in-progress: true
  ```

  Beside `main_queue: single` the group is that key's, and `cancel-in-progress:` reads the same branch-push
  condition instead of `github.event_name == 'pull_request'`. The default branch is `main` here as in every
  derived file. With `workflows: ci:` declared the key is refused, as `main_queue:` is.

**`ci: take_over: true` lets a push to the default branch take over a green run for the same content** (si#1436)
instead of running every job a second time. It is off until you write it:

```yaml
ci:
  trigger: push
  take_over: true   # false (the default) | true
```

ci.yml then starts with a job `takeover` on a GitHub-hosted machine, which asks GitHub for such a run. All of
this must hold, and where anything is missing or unclear the jobs run as they do without the key, and the log of
`takeover` says why:

- **The content is the same**: the tree id of the two commits, never a message, a time or a branch name.
- **The run is one of ci.yml in this repository, started by a push or by hand.** A pull request's run does not count: it
  tests the merge with the base, and GitHub does not say which commit that was. So the key does something under
  `trigger: push`, or where somebody starts ci.yml by hand on the branch before the merge, and nothing where only pull
  request runs exist.
- **It is the newest run of that content.** A newer red or cancelled one is not passed over, and while a run of the same
  content has not ended, the jobs run too.
- **The run ended green, and so did every job of today's plan**, each cell of a matrix included. A job that is
  missing or was skipped is not green.
- **It is fresh**: none of these jobs started more than 24 hours ago.

A forced push, a push to a `release/v*` branch, a run started by hand and one that is started again always do the work.

**How to tell the two apart.** A run that ran shows its jobs. A run that took over shows them as skipped, and its summary
says "Taken over, not run again" with a link to the run that did the work; the test report of that run is copied to this one.
The commit counts as green for a release and for the website, as one that ran does. A run that took over is never taken
over itself. A merge that `merge: auto` makes starts ci.yml by hand (a dispatch), so it always runs.

**What a takeover does not cover** is everything a verdict depends on besides the content of the commit:

- **The history and the tags.** `test:release-notes` and `test:stale-branch` read them, so they run on every push, in a job
  `history` where a run was taken over, and red there makes the run red. A command of your own that reads the history, the tags
  or the date says so with [`after_take_over: true`](#variant-keys-how-a-leaf-runs).
- **What a command does on the default branch.** One that publishes an `edge` image, uploads a coverage figure or writes check
  runs does none of it after a takeover. Mark it with the same key, or leave the takeover off. `test:failures` writes check
  runs and cannot carry the mark, because it runs after all the others: a commit that took over has none of its check runs.
- **The version of a build.** An image or a package takes its version from the tags (`git describe`), and its
  commit from `HEAD`. A run that took over built nothing, so it has no such file; a release builds its own as always.
  `test:image-provenance`, which compares an image with `HEAD`, did so for the commit of the other run.
- **The world outside**: a moving image tag, a package released since, a server a test asks. For up to 24 hours the older
  answer stands. A command on a [`cadence:`](#variant-keys-how-a-leaf-runs) is the place to notice those.
- **Caches.** A skipped job saves none, so what ci.yml keeps in the Actions cache is not renewed on the default branch.

With `workflows: ci:` declared the key is refused, as `main_queue:` is.

A leaf with `ci: python:` or
`ci: platforms:` adds a job of its own beside it ([the variant keys](#variant-keys-how-a-leaf-runs)).

**When nothing can run, there is no file.** A product that declares other workflows and has no leaf a
machine may run gets no ci.yml and one log line saying why; with no workflow declared at all, the
derivation is refused, because generating nothing would look green. Where every leaf carries a
`cadence:`, the refusal names the cadence files they run in: the push path verifies nothing, so place a
leaf without `cadence:`, or declare `workflows: ci:` with a push CI of your own.

A product with a ReleaseTask is the exception to the first sentence (si#1234): its derived release.yml
asks the runs of `.github/workflows/ci.yml` whether the commit is green, so a release with no workflow at
that file name (derived, declared, or your own file in the checkout) is refused rather than left to fail
its first step on every dispatch.

**A ci.yml the kernel did not write is refused, not overwritten.** If `.github/workflows/ci.yml` exists
without the generated header and nothing declares `workflows: ci:`, the run stops and names the file:
keep it by declaring it as `exception: "<why>"`, or delete it and let the kernel derive it. Without the
refusal a kernel upgrade would replace a product's own CI silently, and `--check` would call the loss
drift. This refusal is not counted in [the refusal census](../../with-what/rules/): it is decided by a
file on disk, not by the manifest. A misspelt `workflows:` key cannot be told from a missing one, so a
product whose ci.yml is already generated gets the derived file over it; that shows as a diff to review,
and as drift under `--check`. The same refusal guards every cadence workflow below, and its way out is
that file's own key: a hand-written nightly is kept by `workflows: ci-nightly: { exception: "<why>" }`.

#### A derived release beside a ci.yml you keep

(si#899) `workflows: ci: { exception: "<why>" }` switches off the derived ci.yml and nothing else: a
ReleaseTask still derives release.yml. Its gate is `release check`, which asks for a green run of the file
`.github/workflows/ci.yml` on the default branch whose head is the commit, started by a push or by a dispatch,
by that file name, whoever writes the file. A dispatch counts because an auto-merge workflow merges with the
run's token, which starts no push run, and then dispatches ci.yml on the default branch (the derived one does,
see [`merge:`](#merge---the-workflow-that-merges-a-green-pull-request)), so an auto-merged commit carries a
dispatch run and no push run. A run of another commit never counts. So a ci.yml of your own has to keep that
name and run for every commit on the default branch. A green dispatch run counts whatever its inputs were: if
your own ci.yml takes `workflow_dispatch` inputs that narrow the run (skip the tests, say), drop them, or know
that such a run makes the commit green for the release. A gate's file (a lab on pull requests, derived or
your own) is never asked: a gate decides pull requests, not releases. An image with no `path:` cannot be
handed from the `artifacts` job to a promotion job, so a product whose build writes no archive of its image
builds and pushes it inside the release aggregate (`depends_on: [release check, release tag, <build>,
<package>, <publish>]`): `release check` runs before the tag is cut, every member after it runs after the tag,
in the `release` job, a `publishes: true` member is skipped on a dry run, and a member that takes `tag` gets
the version. The job has one token, with the scopes of every step in it (`contents: write` for `release tag`,
`actions: read` for `release check`, and what the workflow adds); it reaches the `token: github` commands only
(`release check`, `release tag` and your publishing command), never a build, a package or a `ci: prepare:`
step. Its registry scope is the workflow's: write `workflows: release: { permissions: { contents: read,
packages: write } }`, because only the catalogue's publishing commands carry their scopes.

#### Variant keys: how a leaf runs

**`skip:` says whether a leaf runs; `cadence:`, `platforms:`, `python:`, `routes:`, `timeout_minutes:`,
`emulates:`, `params:`, `env:`, `after_take_over:` and `registry:` under the same `ci:` say how** (si#860, si#863, si#1018, si#1436). Each is
read at load, and a value of the wrong shape is refused with the form it should take:

```yaml
ci:
  test:
    tasks:
      compose:  { command: "test:suite", level: system, type: functional, ci: { cadence: nightly } }
      weekly:   { command: "test:suite", level: system, type: functional, ci: { cadence: "17 3 * * 1" } }
      cells:    { command: "test:suite", level: system, type: functional, ci: { platforms: [linux-x64, linux-arm64, macos-x64, macos-arm64, windows-x64] } }
      newest:   { command: "test:suite", level: system, type: functional, ci: { python: ["3.14"] } }
      routed:   { command: "test:suite", level: system, type: functional, ci: { routes: [venv, container] } }
      lab:      { command: "test:suite", level: system, type: functional, ci: { timeout_minutes: 95 } }
      foreign:  { command: "test:suite", level: system, type: functional, ci: { emulates: [linux/arm64] } }
      system:   { command: "test:suite", level: system, type: functional, ci: { params: { name: system } } }
      slow:     { command: "test:suite", level: system, type: functional, ci: { env: { COCKPIT_TESTLAB_READY_MINUTES: "35" } } }
```

`platforms:`, `python:` and `routes:` are the three matrix axes, one per leaf; each gives the leaf a job of
cells, `<command words>-<axis>`, and the axis decides what happens to its run in the main job:

| axis | a cell per | where a cell runs | a leaf's run in the main job | an aggregate's members elsewhere |
| --- | --- | --- | --- | --- |
| `platforms:` | platform cell | that cell's hosted machine | replaced | replaced |
| `python:` | Python version | GitHub-hosted Ubuntu | kept, one cell more | replaced |
| `routes:` | launcher route | the product's own `runner:` | replaced | replaced |

The same three axes go on an aggregate (si#993, si#1018), whose members then run as the steps of one matrix
job and nowhere else, `python:` included: a chain shares one tree per cell, and a second run of its members
outside the cell would not.

- **`cadence:`** takes the leaf out of ci.yml and into a workflow of its own, never run per push:
  `nightly` goes to `.github/workflows/ci-nightly.yml`, run at the kernel's cron `17 2 * * *` (UTC, off
  the full hour on purpose) and on dispatch; `manual` goes to `ci-manual.yml`, run only on dispatch; a
  five-field cron string goes to `ci-scheduled.yml`, one job per distinct cron, each job run on its own
  schedule and every job on a dispatch. Each cron field holds digits, `*`, `,`, `-` and `/`, the month
  and weekday fields also their names (`JAN`, `MON-FRI`); anything else is refused, naming the field. `tag`
  stands beside `skip:` alone, and puts no file anywhere: the leaf runs on the tag (si#1098, above). A file exists only while a leaf carries its cadence. Each is built
  like ci.yml (preparation, its leaves, the `after_all` leaves without a cadence of their own, so the
  report and its upload, cleanup), and a run in progress is never cancelled by the next
  (`concurrency: { group: <file stem>, cancel-in-progress: false }`). GitHub keeps one pending run per
  group and a newer one replaces it, so `ci-scheduled.yml` keys its group on the schedule that fired
  (`ci-scheduled-${{ github.event.schedule || 'dispatch' }}`): one cron's waiting run never displaces
  another's. ci.yml names each such leaf under
  "Left out", with the file it runs in. Two cadences fire apart, so a consumer whose producer has another
  cadence is refused as a consumer of a leaf the run does not run.
- **`platforms:`** runs the leaf once in each named cell and nowhere else, never also in the main job. The
  cells are the kernel's, not GitHub's runner labels: each cell's label, shell, launcher and the
  architecture `uname -m` must print there are defined in the kernel's
  `src/firn/model/simplon/workflow/runners.firn`, and the example above names every one (a test reads it
  back). An unknown name is refused with the list.
  The job is `<command words>-platforms`, a matrix with `fail-fast` off; each cell checks its architecture
  before anything else, a bash cell `exec`s the launcher, and the Windows cell runs `<product>.cmd` in `cmd`.
  Where a Windows cell downloads a hand-off, its unpack there has not been measured on a Windows runner, and
  the job's note says so. A run whose every leaf is a platform leaf has no main job, so its `after_all`
  leaves (the report) do not run there; the first cell job says that too.
- **`python:`** adds cells rather than replacing the run: the leaf still runs in the main job, and once
  more per listed version in `<command words>-python`, on GitHub-hosted Ubuntu with `setup-python`
  whatever the product's `runner:` is. Quote a version: `3.10` unquoted is the number 3.1, and refused.
- **`routes:`** runs the leaf once per named launcher route, `venv` or `container`, and nowhere else (si#1018).
  The cells run on the product's own `runner:`, prepared as the main job is (docker probe, disk preflight
  and cleanup where that machine's disk persists), and each sets `DELIVERY_ROUTE` to its route for every
  launcher line of the job. `auto` and `inside` are refused: the first resolves to one of the two on the
  machine, the second is the container route's own. The `container` cell first points `DOCKER_CONFIG` at an
  empty directory under the runner's temp: on that route the host's docker only pulls and starts the public
  kernel image, and a stale login the runner holds makes ghcr.io deny the pull (firn#1039). The `venv`
  cell keeps the runner's docker config, which its toolchain containers may need.
- **A platform or python cell job carries no report.** Its result is its colour, one per cell; a python
  cell gets the commands `ci: prepare:` names and a platform cell does not (si#1247, above), and neither gets
  a disk preflight or docker probe, since a hosted machine's disk does not persist. A route cell carries
  no report either. A cell job runs beside the main job, never after it, so
  an `after_all` leaf with
  `python:` or `platforms:` gets cells that run while the main job's leaves still run, not after them.
  A cell leaf that produces an artifact another leaf consumes is refused: its cells would produce it once
  each, and a run hands an artifact over once. Take the variant off the producer, or give the artifact a
  `registry:` its consumer fetches it from.
- **`timeout_minutes:`** is a positive whole number. In the main job it is the leaf's step's
  `timeout-minutes`, so the leaves beside it keep theirs; in a cell job it is the job's, the same for every
  cell.
- **`emulates:`** names platforms as buildx spells them. The job registers emulation for all of them once,
  before its leaves, with the action and binfmt pin the derived release uses; every later leaf waits for
  that step's success. On a runner kind that cannot emulate (`self-hosted-container`, an LXC runner, #722),
  nothing is registered and the job's note names the gap; a leaf that runs a foreign binary there needs
  the emulator registered once on the machine with the `runner:arm64` command (si#358).
- **`params:`** hands the leaf parameters in every derived workflow it runs in, and nowhere else: a
  person typing the command and the release's step get none of them, where a `with:` would pin them for
  both. Each value takes a declared workflow step's `params:` form and is rendered exactly as one is
  (si#368, si#471, si#488): a parameter the command takes positionally goes after `--`, any other as its
  `--name`, a scalar shell-quoted, `{ env: NAME }` as `"$NAME"`. A variable no `env:` of the job sets (a
  gate's or the leaf's own) and GitHub does not (`GITHUB_SHA`) is guarded instead, so the step stops on
  the runner where it is unset (si#1024). A name the command does not take is refused, naming the command's parameters, as
  a `with:` key is. Simplon's own
  `build image` and `test image` carry `params: { platform: linux/amd64 }` (si#368): the kernel image
  declares arm64 too, and the release builds both, but a push should not pay for an emulated stage.
- **`env:`** is literals for the leaf's own step, in every derived workflow it runs in, cells included. A
  value is read as GitHub reads it (`3` is `"3"`, `true` is `"true"`); a `${{ ... }}` value is refused, since a
  secret reaches a job through the secrets module (si#833), and so is `DELIVERY_ROUTE` beside `routes:`,
  which would put every cell on one route. It is the one env form: an aggregate's `ci: env:` is the same
  reader, and the env of the one job the aggregate runs in (si#1018).
- **`after_take_over: true`** is for a product with `ci: take_over: true` ([above](#a-product-with-no-workflows-ci)): the
  command reads more than the content of the commit, so it runs even where another run was taken over (si#1436). It runs in the
  job `history` then, and a leaf with cells in its own cells. The catalogue's `test:release-notes` and `test:stale-branch` do
  so without it. What such a command consumes must come from a command that carries the key too, and the key is refused where
  nothing reads it: without `take_over: true`, on a `cadence:`, in a gate or on an `after_all` command.
- **`registry: true`** is for a command that pulls a private image from ghcr.io that its `with: image:` does not name: a body of
  your own, a test suite, or a Dockerfile or compose file that names one (si#1486). Its job then logs in to ghcr.io with the run's
  token, and asks first for every image the manifest pins there and the job does not build. Without the key a job logs in only for
  the images its commands name. In release.yml and pages.yml the job pulls those images before its commands and keeps no login.

`skip:` beside any of them is refused, since the leaf does not run, save `cadence: tag`, which puts a skipped
leaf on the tag (si#1098, [above](#a-product-with-no-workflows-ci)). Three pairs are refused on one leaf:
`platforms:` with `python:` (a cross product of cells and versions nobody has asked for; put the versions
on a leaf of their own), `routes:` with `platforms:` or `python:` (the same cross product, the product's
machine against hosted ones) and `platforms:` with `emulates:` (a macOS or Windows cell has no binfmt; name the
native cell instead). All would have rendered, so all are expression rules on
[the rules page](../../with-what/rules/), each reopening when a product asks for that combination.

#### A change that comes in through a pull request

**`vcs:maven-pin`** moves the version of a library you use to the newest one released (si#1190):

```yaml
ci:
  build:
    tasks:
      massif-pin:
        command: "vcs:maven-pin"
        with: { pin: massif, registry: maven.pkg.github.com/marcozwyssig/massif }
        ci: { cadence: nightly }
```

In a firn model the same command is:

```firn
run massif-pin typeOf Task {
  command = vcs_maven_pin
  with pin typeOf Value {
    text = "massif"
  }
  with registry typeOf Value {
    text = "maven.pkg.github.com/marcozwyssig/massif"
  }
  ci typeOf CiVariant {
    cadence = "nightly"
  }
}
```

`pin` is a key below `[versions]` in `gradle/libs.versions.toml`, and the libraries it stands for are the `[libraries]` entries whose
`version.ref` names it:

```toml
[versions]
massif = "0.1.0"

[libraries]
massif-consensus = { module = "info.zwyssig.massif:consensus", version.ref = "massif" }
```

- **One line changes**, and every other byte of the file stays, comments included.
- **Only a released version is taken**: X.Y.Z, the highest that the registry has for every library of the pin. A snapshot, a pre-release
  and an older version are not. When nothing is newer, the run is green and says so.
- **Red, with the reason:** a pin that is missing or there twice, one that is no X.Y.Z, one no library names, and a registry that
  does not answer or refuses the token.
- **The registry is GitHub's**, asked with the run's token. That token reads public packages and those of its own repository.
  A private Maven package of another repository it cannot read, because GitHub gives such a package the rights of its repository: the run is red then.
- `[plugins]` entries are not looked at.

- **It opens a pull request and never merges.** The branch is `pin/<pin>`, made from `main`. While the pull request is open, a newer
  release updates it.
- **Its CI runs with the new version before anybody has looked at it.** So place this for a library whose publisher you trust.
- **Nothing is proposed twice.** A pull request that is open for this version is left alone, also when `main` moved on: no push and no CI
  run. The branch is made anew when it no longer merges into `main` or holds more than this change, so do not commit to it. (With a git
  older than 2.38 that cannot be told, and every run pushes.)
- **What a failed run left undone, the next one does**: the push, the CI run, the title.
- **A pull request you closed without merging** is not opened again for the same version. The run names it and is green.
- **One that is open and out of date**, because `main` already has the version or the release was withdrawn, is named with its link. Close it.
- **CI is dispatched on the branch**, because what the run's own token pushes starts no workflow. That needs a `ci.yml` that can be
  dispatched, which the derived one can.
- **By hand** it runs with your own login, and `--dry-run` says what it would do.
- **A job of its own.** In the derived workflow only that job gets `contents: write`, `pull-requests: write` and `actions: write`. Every
  other job keeps what it had, and a product that does not place the command gets none of it.
- **It needs a `cadence:`** (`nightly`, `manual` or a cron), and is refused without one, behind a `gate:` and in `ci: prepare:`: those run
  the code of a pull request, and that must not open another one.
- Once for each repository: **Settings, Actions, General, Allow GitHub Actions to create and approve pull requests**. Without it the
  branch is pushed and the run is red, with the link to open the pull request by hand.

#### A job that can publish

A generated job **can publish** when its `permissions:` carry a write scope, when it mints a GitHub App token, or when
it runs a task whose command publishes. A job of your own with no `permissions:`, on it or on its workflow, counts too,
because it gets the repository's default, which may write; so does one whose scopes are an expression. `checks: write`
alone does not count: `test:failures` needs it in the job that runs the tests, and check runs publish nothing. In such
a job three things differ ([si#1311](https://github.com/marcozwyssig/simplon/issues/1311)). There is no manifest key for
any of them.

- **It starts from an empty workspace.** On a runner of your own the workspace outlives the job, and
  `actions/checkout` keeps its `.git`. A step before the checkout empties it, so the checkout fetches everything again
  (`sources:` too). **So does a job that deploys**, a stage of a rollout and any job with an `environment:`
  ([si#1493](https://github.com/marcozwyssig/simplon/issues/1493)). **So does a job whose files or commit a publishing job takes**, also through a job in between, and the job that
  uploads the Pages site (si#1384): what it builds is what goes out. A GitHub-hosted machine starts empty and skips the step. **A self-hosted Windows machine skips it
  too**, because bash is not a given there, and starts from what the last job left. A file system mounted inside the
  workspace is left alone and makes the step red. What a job leaves outside the workspace (images, cache volumes, the
  runner's home) stays.
- **The kernel's container builds run in a throwaway copy of the tree.** These are `build:maven-pack`,
  `build:nuget-pack`, `build:vsix-pack`, `build:editor-binary`, `build:m2-library` and `toolchain:run`. The copy holds everything the tree
  holds, `.git` and what earlier steps built included. Only the declared output comes back: the entry's `path:`, the
  editor's `build/firn`, and for `toolchain:run` the artifact its command `produces:`. What git does not track at that
  path is not in the copy, and a command that changed nothing there is red. The workflow switches this on
  with `DELIVERY_BUILD_COPY: '1'`; set it by hand to try it. Everywhere else, on your machine too, a build writes into
  the tree as before.
- **A `toolchain:run` command there declares its output**, or the workflow is not generated: everything else it writes
  is thrown away, and the step would be green. Declare the directory or file it writes and bind it:

  ```yaml
  artifacts:
    fixture: { kind: directory, path: build/fixture }
  ci:
    build:
      tasks:
        fixture: { command: "toolchain:run", produces: { out: fixture }, with: { ... } }
  ```

  A command that writes nothing, such as a check or a tool that uploads by itself, has nothing true to declare. Run a
  check in a job that cannot publish, and give an upload a command of your own.

**In every job, whether it can publish or not, an artifact another job handed over is taken in by its declared `path:`
alone.** It is downloaded into a directory of its own, which has to hold the one expected archive, and that is unpacked
in an empty directory. The step is red when the path leads through a link, holds anything but files, directories and
links, or holds a link that leads out of it; setuid and setgid bits are dropped. A path that covers what the job runs
(the checkout itself, `.git`, `build/tools/bin`) does not cross and does not come back from a copy.

**A job that takes an artifact in needs an Actions runner 2.327.1 or newer**, because `actions/download-artifact@v8`
runs on node24. A GitHub-hosted runner is, and a self-hosted one that updates itself is. An older one fails the job
before its first step, naming the node version it does not know: update the runner.

**What this does not do.** It protects what later steps run, not what a build may read or write into its own output.

- A build decides what its own output contains. The checks and the test record say what was tested, not that it is good.
- These builds still run in the tree: `build:nuget-restore`, `build:model`, `build:model-binary`, `build:site` and
  `build:documents`, every build on the host (`build:compile`), and every container a command of your own starts.
- `build:nuget-pack` still hands its container the run's token, which a private feed needs. So does a `toolchain:run`
  with `env: pass:` for each secret named there. The copy does not keep a build from reading what it is given.
- A job that holds a secret and none of the three marks above is not a job that can publish here. Nothing says what the
  secret may do.
- A cache volume several jobs share keeps what each of them wrote.
- An artifact declared over your own sources (`path: src`) comes in and back like any other. Files git tracks there stay
  in the copy, so they come back as the build left them.

#### ci, release, nightly: the three workflows every product runs

**Every product runs three derived workflows, and each test level has one home** (Marco, 2026-12-13, si#1167):

| workflow | runs | test levels | written as |
| --- | --- | --- | --- |
| `ci.yml` | on every check-in (push, pull request) | unit, integration | plain leaves under `ci build` and `ci test` |
| `release.yml` | a new version: tagged, built once, tested completely, then published | the checks over the built artefacts, and the complete test through the nightly | the release aggregate under `ci release` ([below](#a-derived-release-beside-a-ciyml-you-keep)) |
| `ci-<words>.yml` | once a night, and on dispatch | system, acceptance: the complete test | one aggregate with `ci: { cadence: nightly }` |

The nightly is one aggregate under `ci test` whose `ci:` holds `cadence:` alone. Its members leave ci.yml for a
file of their own, named after the aggregate, run at the kernel's nightly cron `17 2 * * *` (UTC) and on
dispatch, never on a push or a pull request:

```yaml
ci:
  test:
    tasks:
      price:           { command: "test:suite", level: unit, type: functional }
      shop-system:     { command: "test:suite", level: system, type: functional }
      shop-acceptance: { command: "test:suite", level: acceptance, type: functional }
      report:          { command: "test:report" }
      nightly:
        help: "The complete test: system and acceptance."
        depends_on: [shop-system, shop-acceptance, report]
        ci:
          cadence: nightly
          timeout_minutes: 75
          env: { COCKPIT_TESTLAB_READY_MINUTES: "35" }
          runner: { kind: self-hosted-debian, labels: [self-hosted, lab] }
```

- **The file** is `.github/workflows/ci-test-nightly.yml` here, the gate's naming (`ci-<aggregate words,
  dashed>.yml`), and its one job, `test-nightly`, is built as a gate's gated job is ([below](#gate-an-aggregate-that-runs-only-when-it-is-asked-for)):
  preparation, the members in plan order with a Deploy member preparing, the `after_all` members last and
  always, the report upload, cleanup. There is no decide job, since no pull request reaches the file. A run in
  progress is never cancelled by the next (`concurrency: { group: ci-<stem>-<ref>, cancel-in-progress: false }`).
- **`cadence:`** is `nightly`, `manual` (dispatch only) or a five-field cron string, as on a leaf.
  **`timeout_minutes:`** is the job's `timeout-minutes`, **`env:`** its literals, **`runner:`** its machine, in
  the release aggregate's form; unwritten, the product's `runner:`.
- **Members** obey the gate's rules: unattended, no `ci: skip:`, and no `cadence:` or matrix axis of their own,
  since the aggregate's file decides when and where they run. ci.yml names each under "Left out", with the file.
- **It publishes nothing** (Marco, 2026-12-13): the file has one job and no publish or promotion job, and its
  token is `contents: read` (with `packages: read` where a pinned image is pulled), never a write scope. Only
  the release publishes. A member that could still write is refused, naming the way out (it belongs to the
  release under `ci release`): a command that `publishes:`, a command the catalogue gives a write scope, and
  `token: app` bound to one repository, which mints `contents: write`. An owner-wide App token is read-only and
  allowed. What the kernel cannot see is not enforced: a secret a member is handed through `env: pass:` writes
  whatever that secret can.
- **`merge: auto` does not listen to it**: its run says nothing about a pull request's commit, as a cadence
  file's does not.
- **Unit and integration stay in ci.yml**: they are what a check-in is verified by. A level that needs a lab or
  tens of minutes is a member of the nightly, not a `gate:` with a label - a gate reruns on every push to a pull
  request carrying its label, which is a different promise. A gate is for the long verdict a specific change
  asks for; the nightly is the complete test whatever changed.

- **The release runs it too** (Marco, 2026-12-14, si#1167 option A): where the product derives a release.yml,
  the nightly's file also takes a `workflow_call` with one input, `commit`, and release.yml runs it as a job of
  its own, named after the file, right after the `release` job has cut the tag. It hands over the commit the
  `release` job fixed, and the nightly's job checks out that commit (`ref: ${{ inputs.commit || github.sha }}`:
  its run's own commit on the schedule or a dispatch). Every job that publishes - each promotion, the website's
  `docs` and `pages`, the `rollout`, and every job declared under `workflows: release:` - waits for it;
  `artifacts` builds beside it. A red complete test leaves the tag without artifacts; rerunning the release
  takes the tag's commit and tests again, and a fix needs a new patch version. The calling job grants the
  scopes the nightly's jobs ask for and no more (a called workflow can only lower them), and hands on the
  run's secrets (`secrets: inherit`), since a member's `env: pass:` reads them by name. A release's call queues
  in a group of its own commit (`ci-<stem>-${{ inputs.commit || github.ref }}`), so it never displaces a
  pending nightly and no nightly displaces it. Several such aggregates are all run, and every publishing job
  waits for all of them. A product without one gets a release.yml unchanged, and its `release` job's note says
  that no complete test runs before the publishing jobs. A leaf's own `cadence: nightly` (ci-nightly.yml) is no
  complete test and is not run; neither is a nightly file the product declares as its own. Leaves the release
  aggregate plans run in the `release` job, before the complete test: what should wait for it is a publishing
  command of the release group the aggregate does not plan, which gets a job of its own.
- **There is no publish.yml** (Marco, 2026-12-13, si#1180): a version is published by release.yml, after the
  complete test. si#994's `ci: { publish: }` on an aggregate under `ci release`, which derived a publish
  workflow per green push, is refused at load, naming release.yml and the nightly as the way out.

Until si#1167 an aggregate with `cadence:` alone was refused, and agile-cockpit put a label-only `gate:` on its
nightly to get it derived.

#### `gate:`: an aggregate that runs only when it is asked for

**`ci: { gate: ... }` on an aggregate runs its members in a workflow of their own, and only when a pull
request touches the paths or carries the label** (si#861). It is for the long verdict a push should not
pay for: netctl's containerlab lab, tens of minutes long, run when the lab's own files change or somebody
asks. `gate:` sits on an aggregate only (a leaf is gated by wrapping it in one, `depends_on: [<leaf>]`), and
the aggregate's `ci:` holds `gate:` with `cadence:`, `timeout_minutes:`, `env:` and `runner:` beside it, nothing else.
The gate itself holds `paths:`, `label:` and `synchronize:`.

```yaml
ci:
  test:
    tasks:
      lab:
        depends_on: [down, up, seed, system, acceptance-dataplane, report]
        help: "Bring the lab up and run the system and acceptance gates against it."
        ci:
          gate:
            paths: ["src/sidecar/api/grpc/**", "deploy/env/*/lab.yml", "**/Dockerfile"]
            label: needs-lab
          env: { NETCTL_MGMT_SUBNET: 10.128.0.0/24 }
          cadence: nightly
          timeout_minutes: 95
          runner: { kind: self-hosted-debian, labels: [self-hosted, lab] }
```

- **`synchronize: false`** (si#1058) takes `synchronize` off the file's pull request events: a push to the
  pull request starts no run of the gate, for a gate so long (netctl's lab, ~100 minutes on a host that
  holds two) that every fix push would queue another. Opening, reopening, a label and a dispatch still run
  it. The new head has no verdict of the gate then, which is the point and is stated. **Every pull request
  event while the gate's label is on the pull request runs the gate**, whatever the paths say and whichever
  label was just added, as netctl's lab.yml does: no push ran it for that head, and a skipped run would be a
  green run of the gate for a head nothing verified. So a pushed head gets its run when any label is added,
  the gate's label is added again, the pull request is reopened, or the workflow is dispatched. Under
  `merge: auto` the gate keeps the label rule and loses `derived-gate-ran`: a pull request carrying the label
  waits for a run of the gate for its head, one without the label merges on CI alone, as with a hand-written
  gate. Unwritten, or `true`, the gate runs on every push.

  What it costs, and netctl pays the same: a pull request opened with the gate's label runs the gate twice,
  on `opened` and on its `labeled` event, whatever its paths; and every further label added while the gate's
  label is on starts another full run of the gate.

  The gap it leaves: on a pull request *without* the label, the paths are read on `opened` and `reopened`
  only. A push that brings the gate's paths starts nothing, and a label added afterwards that is not the
  gate's decides false without reading the paths again, so that head merges on CI alone. netctl's lab.yml
  reads the paths on every event it hears; here, add the gate's label, or reopen the pull request, to have
  the paths read. A gate with `synchronize: false` and no `label:` is refused (an expression rule on
  [the rules page](../../with-what/rules/)): with no label, nothing could give a later head a run. On a gate
  whose file the product writes itself (`workflows: <stem>:`) the key is refused: it would shape nothing.
- **`paths:`** are the `*`/`**` subset of GitHub's filter syntax (`on.pull_request.paths`): `**` crosses
  `/`, `*` does not, and every other character is itself. A glob that starts with `!` or holds `?`, `+`,
  `[` or `]` is refused at load: GitHub's syntax gives those a meaning the decide step does not implement,
  so the gate would never match what it says. The kernel translates them into one regular expression when
  it derives the file; the decide step matches the changed files against it. **`label:`** is the label's
  name as spelt on GitHub, a `${{` expression is refused. A gate names `paths:`, `label:` or both: with neither it never starts on a
  pull request, and the load refuses it.
- **The estate files open a gate with `paths:` too** (si#1058): on a manifest with `cd: estates:`, each entry
  of its `paths:` joins such a gate's paths without being written there, read literally, so a pull request
  that changes only an estate runs the lab that deploys it. All of them, not only the one the gated deploy's
  environment names: a run can name another through `DELIVERY_ESTATE` or `ci: env:`. An entry is resolved
  from the product's root, through the directory `env_var:` names where the gate's own `ci: env:` sets that
  variable; a value the runner's machine or a repository variable gives it is not read, so a gate whose
  estates live there names them in `paths:` itself. An entry that resolves to an absolute path, or above the
  root, is no file of the repository and is left out; the decide job's note names the files it opens on and
  the entries it left out. A gate with `label:` and no `paths:` stays label-only: an estate does not open
  it. Anything else the gate must open on (the code that reads an estate, a suite) stays in `paths:`: the
  manifest does not name it as a file.
- **`env:`** beside the gate is literals for the gated job, read as a leaf's `env:` is. A `${{ ... }}` value
  is refused: a secret reaches a job through the secrets module (si#833), not through the manifest.
  `ci: gate: env:`, the form si#861 gave it, is retired (si#1018) and refused naming `ci: env:`.
- **`cadence:`** beside the gate adds a schedule to the gate's own file (`nightly` is `17 2 * * *`, a cron
  string itself, `manual` nothing beyond dispatch). The gate never moves into `ci-nightly.yml`.
  **`timeout_minutes:`** is the gated job's `timeout-minutes`.
- **`runner:`** beside the gate is the gated job's machine (si#1049), in the release aggregate's form and with its
  refusals: a kind, or `{ kind, labels }`. The gated job takes those labels and that machine's docker and disk
  steps, and no `python:` pin from the product's `runner:`, which describes another machine. The decide job
  stays on the product's `runner:`: it is a path check of seconds. Unwritten, the gated job runs on the
  product's machine too. `runner:` sits beside a gate or `cadence:` alone (si#1167): an aggregate with a matrix
  axis and no gate runs its cells where the axis puts them, so the load refuses it there.
- **The file** is `.github/workflows/ci-<aggregate words, dashed>.yml`, so `test lab` is `ci-test-lab.yml`;
  its workflow name is the same stem. The one switch of [`workflows:`](#a-product-with-no-workflows-ci)
  holds: a declared `workflows:` key equal to the stem switches off that gate's file and no other, and the
  members stay out of ci.yml, because the file you keep runs them. A pull request opens it on `opened`,
  `reopened`, `synchronize` (unless `synchronize: false`) and `labeled`, and a dispatch runs it; a push to
  `main` never does.
- **The decide job** runs first, on the product's `runner:`, with no checkout and no launcher, and gives
  one verdict per event from the event and the pull request's changed files, never from earlier runs:

  | Event | The gated job runs |
  | --- | --- |
  | `workflow_dispatch`, `schedule` | always |
  | `opened` | when a changed path matches |
  | `synchronize`, `reopened` | when a changed path matches, or the pull request carries the label |
  | `labeled` | when the label just added is the gate's and no changed path matches (a match already ran on `opened` or `synchronize`); under `synchronize: false` every event with the gate's label on the pull request runs it |

  Every verdict writes a `why` to the log and the job summary. Removing the label and adding it again runs
  the gate again, on purpose, when no changed path matches; on a pull request whose paths match, re-run the
  workflow run instead. A pull request opened with the label already set runs once, on its `labeled`
  event, when no path matches, and once, on `opened`, when one does. A gate with no `paths:` opens on its
  label alone, estates or not, and its `opened` verdict says so. The decide step lists the changed files with `gh api`
  (the `gh` CLI must be on the runner, as it is on GitHub-hosted ones) and a `gh` that fails fails the
  step: a failed probe is not a pull request that changed nothing. The list is logged with workflow
  commands stopped, so a file named like `::error::` is only text. GitHub's files endpoint lists at most
  3000 files: where no listed file matches, the decide step asks for the pull request's count of changed
  files, and a pull request that changes more than are listed counts as a match, because a truncated list
  cannot say that nothing matched.
- **Members** are the aggregate's plan leaves, so a member aggregate contributes its leaves once. Each runs
  as a step of the gated job and not also in ci.yml. The gated job is built like ci.yml's main job:
  preparation, the members in plan order, the report upload, cleanup. **The gate's evidence upload**
  follows the HTML's (si#1114) as `<report name>-evidence`, with what the manifest says the run left: every
  pytest gate's `junit:` in the reports dir, the JUnit XML at the top of every `results_from:`, `failures.txt`
  where the job runs `test:failures`, and the directory `suites: logs:` names (netctl's container logs). The
  HTML keeps its own upload, where a missing report is red as before; a missing evidence file is a warning,
  since `test:failures` already says NO VERDICT for a missing junit. A failed upload of either is a
  warning that names it, in the log and in the run's summary (si#1402): no job reads it, and the verdict is the tests' own. ci.yml gets the HTML upload alone, as before. **Each test member's
  results are also uploaded as it finishes** (si#1279), where the job runs more than one: right after its step, unless
  that step was skipped, as `<report name>-<command>` (`allure-report-test-lab-test-system`), with the gate's `junit:`,
  the JUnit XML of its `results_from:` and its own record. A job that meets its time limit in a step the runner does not
  end starts no later step, `always()` or not, so what is uploaded only at the end is lost. A member's gate is the one
  its `test:suite` runs, the one whose `command:` it is, or the one it is named after as `test <gate>`. A member that ran
  and left no file is a warning at the step named after it. A failed early upload is a warning too and decides nothing
  about the steps after it. The job's comment names every test member with
  no early upload, or only part of one, and why: it is no gate, it is `test:accept` (every gate in one step), its gate
  names no file it leaves, or another member may write the same path, so nothing says whose file it is. The failure list
  is written after the tests, so it is in the evidence upload alone. **The logs join the early uploads with `suites:
  logs_command:`** (si#1324), the command that writes `suites: logs:`, as the CLI types it (`logs_command: test
  collect-logs`): where it is a member of the job, it also runs after each test member that was not skipped, behind the
  upload of that member's results and with the parameters and the environment of its own step, for at most 5 minutes
  unless its `ci: timeout_minutes:` says otherwise, and the directory is uploaded as `<report name>-<command>-logs`.
  Container logs reach back to the start of the container, so each of these archives holds the earlier ones' lines too.
  A failure to collect or to upload there is a warning; after a failed collection the archive may hold an earlier
  member's logs, and the warning says so. Without the key, or where the command is no member, the logs are in the
  evidence upload alone. A cadence file
  (`ci-nightly.yml` and its siblings) has the early uploads too and, at the end, the HTML alone; ci.yml has no early
  upload. An `after_all` member (the report)
  stays in every run it ends, ci.yml included, as it is a verdict over each of them; a gate of only
  `after_all` members is refused. A member that consumes an artifact a leaf in another file produces is
  refused, naming both files: artifacts do not cross workflow files, unless the artifact has a `registry:`.
  A leaf in two gates runs in both.
- **A Deploy member prepares.** A member that is a `Deploy` (a command of an env-first group, netctl's
  `down`, `up` and `seed`) gets a step id like a preparation step, and every later member that is not a
  Deploy waits for its success. The verifying members among themselves keep the `!cancelled()` of a plain
  run, so one red verifier hides none of the others. A Deploy placed after a verifying member in plain
  order is skipped when that member went red, as any plain step is. **A teardown** is a Deploy with
  `after_all: true` (`teardown: { command: <the down task>, unattended: true, after_all: true }` in the
  env-first group, named in the gate's `depends_on:`): in the gated job it prepares nothing and runs with
  the other `after_all` members (the report), after every member, in plan order and with `if: always()`,
  so it runs after a red member too. **One command at both ends** (si#1113): `before_all: true` on a
  command runs it first as well, after the preparation and ahead of every other member, its red tolerated
  (`continue-on-error`) and said by the next step, as a run annotation and in the job summary; nothing waits
  for its success, so a pre-clean that finds no deployment, or a half-gone one, does not skip the run. With
  `after_all: true` beside it the same command is also the teardown, and it runs last of the `after_all`
  members, so the report, the failure list and the collected logs read what it destroys first:
  `down: { command: <the down task>, unattended: true, before_all: true, after_all: true }`, named once in the
  gate's `depends_on:` - netctl's `./netctl.sh down || true` before the build and `if: always()` at the end.
  Its red is tolerated **by design**, so `before_all` belongs on a pre-clean and never on a task whose
  failure must fail the run: a real check marked `before_all` reports its red as a warning and lets the job
  go green. `before_all` is the task's own and never inherited from its command; a `before_all` leaf that consumes
  what another leaf of the job produces is refused, as it would run before its producer. A check whose verdict is
  wanted but must not decide the run is `advisory: true` instead (si#1248, [a binary for the host's platform](#a-binary-compiled-from-your-source-for-the-hosts-platform)
  has the details): it runs where it stands, and its outcome is said whether it passed, failed or did not run. The gated job reads `stop_on_failure` as ci.yml's
  main job does (si#1013): a member of a `stop_on_failure: true` aggregate waits for the success of the
  member before it, so CI skips what a local run of that aggregate skips, and the job's note names the
  members it binds. Without the flag the verifying members stay independent.
- **Concurrency never cancels.** The gated job's group is `ci-<stem>-<ref>-<verdict>`, with
  `cancel-in-progress: false`, so a run in progress is not killed by the next push, and a job the decide
  step skipped never shares a group with a real run. The decide job is never queued. Whether GitHub puts a
  skipped job into its group at all has not been measured.

#### A matrix axis on an aggregate: a chain per cell

An aggregate under `ci build` or `ci test` may carry a matrix axis, `ci: { platforms: [...] }`,
`ci: { python: [...] }` or `ci: { routes: [...] }` (one of them, as on a leaf), with `cadence:`,
`timeout_minutes:` and `env:` beside it (si#993, si#1018). It renders as **one matrix job**, `<aggregate words>-<axis>`, in the file its cadence names
(ci.yml without one; `cadence: manual` keeps a private repository's hosted minutes to dispatches). In each
cell its plan leaves run as steps in plan order, so a leaf sees what the leaves before it left in that
cell's checkout: a chain such as fetch, compile, package. With `stop_on_failure: true` each member waits
for the success of the member before it; without it a member runs unless the run is cancelled or a
preparation step (a platform cell's architecture check among them) went red. The members leave every other
run; an `after_all` member stays in the main run, as a cell carries no report.

```yaml
ci:
  build:
    tasks:
      build:
        depends_on: [fetch-bundle, compile, package]
        stop_on_failure: true
        ci:
          platforms: [linux-x64, macos-arm64, windows-x64]
          cadence: manual
```

A `routes:` cell runs on the product's own `runner:` and is prepared as a leaf's route cell is (docker
probe, disk preflight and cleanup where that machine's disk persists, the `container` cell's anonymous pull
first), with its route as `DELIVERY_ROUTE` for every member; every member after the first waits for the pull
not to have failed. A container route of several leaves, such as firn's `container-route` job, is one
aggregate. `test vsix` is a member because it consumes the extension `build extension` packages in the job,
and nothing crosses the job's edge:

```yaml
ci:
  test:
    tasks:
      container-route:
        depends_on: [build toolchain, test all, build extension, extension-tests, orchestrator, vsix]
        ci: { routes: [container] }
```

The aggregate's `env:` is literals, as a leaf's, on the matrix job: every cell and every member sees them,
and a member's own `ci: env:` stays on its step. A member carries no axis, no `cadence:` and no `emulates:`
of its own, may not be attended or skipped, and under `routes:` may not set `DELIVERY_ROUTE` in its
`ci: env:`, which would win over the cell's and run it on one route in every cell. Nothing crosses the
job's edge: an artifact a member consumes from outside the aggregate, or one a member produces for a leaf
outside it, is refused unless it has a `registry:`. `gate:` beside an axis is refused, since no derived
workflow runs a gated matrix, and so is an axis whose file the product declares as its own.

Nothing publishes from such a job (si#1319): its token only reads and its steps are handed no version, so a publishing
member that would push with the run's own token is refused. Nor does a release aggregate plan a command, an
aggregate or a leaf, with `platforms:`, `python:` or `routes:`: the release runs its members in one job on one
machine. For one machine per platform there, give each its own aggregate with `ci: { cadence:, runner: }`, named in the
release's own `depends_on:` (si#686), or make the release itself one per platform. Every Python version or route
belongs in the nightly, which the release runs before it publishes.

#### A release per platform: `platforms:` and `cells:` under `ci release`

A product whose artifact is native to its platform, and whose version its own build computes, has no one tag to cut
and no one job to publish from. For it an aggregate under `ci release` declares `ci: { platforms: [...] }` (si#1286),
and the derived release.yml runs its members once on each platform, building ones and publishing ones together. An
aggregate with `ci: { cells: [...] }` is a job that runs once after them and takes files from the cells it names:

```yaml
ci:
  release:
    tasks:
      platforms:
        help: "Build, check and publish the bundle on each platform."
        depends_on: [assemble, package, test bundle, release bundle, release asset]
        stop_on_failure: true
        ci: { platforms: [linux-x64, linux-arm64, windows-x64], timeout_minutes: 45 }
      linux-image:
        help: "One image from the two Linux bundles."
        depends_on: [stage-image, build image, release image]
        ci: { cells: [linux-x64, linux-arm64], timeout_minutes: 30 }
```

- **The dispatch asks for the platforms**, `cells`: names separated by spaces, or `all`. It has no default, and an
  empty or unknown name is red before anything is built. `dry_run` builds and checks everything and publishes nothing;
  in the place of each publishing step whose entry says `tag_from:` it checks that the tag can be read. One release
  runs at a time, whatever it selects; of several that wait GitHub keeps the newest and cancels the others.
  There is no `version` input, no release line and no "newest" decision: this release orders no versions.
- **Every job builds the run's own commit**, and the first job, `plan`, is red unless ci.yml is green on it. No run
  found, a run still going, a red run and a question GitHub did not answer are four messages. A nightly file the
  product derives runs on the same commit before any cell.
- **The tag comes from the build:** [`tag_from:`](#tag_from-a-tag-the-build-computes) on the `artifacts:` or `assets:`
  entry. A release that `release:asset` creates here is cut on the commit the cells built.
- **A red cell stops neither the others nor what they published.** The jobs after the cells are skipped then; start the
  release again with that platform alone, and once more with every platform those jobs need.
- **What the job after the cells gets** is what its members consume and the cells produce. From one named cell it lies at
  the artifact's own `path:`. From several, each cell's lies at `build/cells/<cell>/<path>`, and a member of your own
  puts it where the next one reads it; a kernel command that reads the artifact itself is refused there. When the dispatch leaves a named cell out, the job is skipped and the summary of
  `plan` says so.
- **A website that includes what this release publishes** (`pages: push`) is built again after the cells and every job
  that publishes such an artifact (si#1223). It is not when the dispatch leaves out a cell one of those jobs needs, and
  the summary of `plan` says so.
- **Beside `platforms:`** `ci:` holds `timeout_minutes:` and `env:`; **beside `cells:`** also `runner:` and `emulates:`.
  Each job's token gets what the kernel's own commands in it need. The writes of `workflows: release: permissions:` reach
  only a job with a command of your own that is handed `token: github` or a secret (`env: pass:`), or that says
  `publishes: true`, so keyless signing with `id-token: write` works without a `token:`.
- **A command of your own that is handed a token or a secret says whether it publishes**: `publishes: true`, and a dry
  run skips it, or `publishes: false`, and a dry run runs it. `toolchain:run` runs your line, so it is one of them. One
  that is handed neither says nothing. A member carries no `platforms:`, `python:`, `routes:` or `runner:` of its own.
- **Every member is `unattended: true`** and needs no version: `release:check`, `release:tag` and the
  `release:github-*` commands belong to a release aggregate, and a manifest has one or the other.

#### `--check`, and the file nobody owns

`myctl support github workflows --check` reports drift and **returns 1**, so one command is both a pre-commit
hook and a CI step. It also returns 1 for a file in `.github/workflows/` that **no entry names**. That
second case is the reason the section exists: a workflow nothing generates and nothing declares looks,
from the directory, exactly like one somebody maintains - and it keeps running long after it stopped
meaning anything.

There are two ways to answer it: delete the file and let the kernel derive what it can, or declare it the
product's own, which is a real answer rather than an escape hatch:

```yaml
workflows:
  release:
    exception: >-
      two-thirds prose and two multi-line shell scripts; declaring it would move that work
      rather than remove it
```

A declined workflow is never written to, and it is **named with its reason on every run** - because
"this one is hand-written" is easy to keep believing after it has stopped being true.

The declaration has to keep being true, too: if the file it names is **not there**, `--check` returns 1
and says so. A name with nothing behind it fails exactly the way a file nobody names does - by looking
accounted for.

Other sections work the same way: `suites:` is the test-level taxonomy a product's own test tree
defines, `cd: environments:` the deployment matrix, `nexus:` and `claude:` the data their respective commands
read. A command that needs a section it does not find fails on its first line, which is why such commands stay
*commands* in the catalogue rather than being placed as tasks for everybody.

### `handoffs:` - files between jobs through the Actions cache

```yaml
handoffs: cache
```

By default a file one job builds and another takes crosses through GitHub's artifact storage. That storage is limited per
month, and once it is used up every upload is refused, so a release stops. With `handoffs: cache` these files cross
through the Actions cache, which has an allowance of its own (10 GB per repository) and refuses nothing: when it is full,
GitHub removes the entries read longest ago. Any other value is refused at load. Run `support github workflows` and commit the
result.

- **What moves:** declared artifacts, the test results for the one report, and the records of advisory tests. **What
  stays in the artifact storage:** what a person downloads (the test report, results and logs) and the website for GitHub
  Pages. So a full storage can still turn the report's upload red.
- **Each file is checked.** The producing job hands on the key and the sha256 as a job output, and the consuming job is red
  when the file is missing or is not that file. What crosses holds exactly the one expected file and is refused otherwise;
  nothing of it is written into the checkout before that is known. The run's summary names each file with its size, sha256 and job.
- **Re-running only the failed jobs works** as long as GitHub holds the files. It removes what nobody read for 7 days. The
  red job then says so, with the job that built the file. **The way out depends on whether one of those jobs has published** (si#1404):
  - **None of the jobs that depend on it has published:** re-run the job that built it, alone. GitHub then also re-runs every job that depends on it,
    those that were green included. The others keep their results.
  - **One of those jobs has published already:** do not re-run. The build gives other bytes, and the jobs that published would run again: a
    registry that keeps a version refuses them or stays with the old ones, and an image's tag is overwritten. Release the
    next version.
- **When no job failed or was cancelled**, the last job, `handoff-cleanup`, removes the run's files. Otherwise they stay, so
  that the failed jobs can be run again. A job that only reports (`continue-on-error: true`, takes no artifact, no job needs it) is
  not asked: `advisory-across-cells`, and a `test-report` that no `test:report` of yours placed. Its own red never turns the run red. A
  `test-report` that failed then finds no results when it alone is run again: run the whole workflow again.
- **It needs zstd**, because an entry is found again only with the same compression. GitHub's machines have it. On a
  Linux machine of your own without it the job runs it through docker, from a pinned image. **That docker has to be on the
  runner's own PATH**: a client that `DELIVERY_DOCKER_BOOTSTRAP` fetches comes too late. On a Windows machine of your own,
  install zstd, and Git for Windows in its usual place. Without either, the job is red and says so. If a job of yours also uses `actions/cache` itself, install zstd on that runner, or that step may stop finding its
  own entries.
- **Pushing 1.3 GB takes minutes.** firn measured 9 minutes to save such a file and 3 to restore it.

### `merge:` - the workflow that merges a green pull request

```yaml
merge: auto
```

One value and no parameters: a fixed policy. `support github workflows` then derives
`.github/workflows/auto-merge.yml`, which squash-merges an open pull request carrying the label `auto-merge`
once every run for its head commit is green. The label and the method become parameters when a second product
needs another one. Absent, the section derives nothing. Any other value, or a bare `merge:`, is refused at
load time, naming `auto`.

**What it listens to.** `workflow_run` of the product's CI workflow and of every gate's workflow (derived
`ci-<words>.yml`, or declared), by their `name:`; the job runs for a completed run that succeeded and that no
schedule started. Cadence workflows (nightly, manual, scheduled) are no triggers: their
run says nothing about a pull request's commit. A hand-written CI or gate workflow, one declared under
`workflows:` with `exception:` and no `jobs:`, is read from its file for its `name:` and `on:`, so a rename shows as drift
under `--check`.

**There is no label trigger.** GitHub blocks `pull_request_target` by default in public repositories from
2026-12-02, so the label is read when a run completes, as netctl does: a pull request labelled after its runs
are green merges once CI is re-run on it.

**The job is one inline script, and no repository code runs in it.** It runs in the privileged `workflow_run`
context with a write token, so it has no checkout and no launcher. Its concurrency group is the job's own, one
per head branch and commit, with `cancel-in-progress: false`: only a run whose job passes its `if:` takes it,
so a red completion never displaces a run that would merge. A CI run and a gate run completing together for one
commit queue, and the second finds the pull request merged and does nothing. With more than two runs for one
commit, GitHub keeps one pending run per group and cancels the pending one it replaces; harmless, because the
run that survives reads every run for that commit again. Runs for different commits are kept apart by
`--match-head-commit`.

**The rules, the token and the script's inputs** are on [the auto-merge policy](../../with-what/auto-merge/),
generated from the model (`src/firn/model/simplon/automerge/automerge.firn`) that the script and the workflow's
comments are generated from too. A rule that holds the merge says why in the log: a run that is still running
and a run that completed red are told apart, and the first is reconsidered when that run completes. A fork's
pull request is never merged. The merge is bound to the verified commit with `--match-head-commit`.

**A gate the kernel derives must have run for the commit; a hand-written one only when its label is on.** A
derived gate's decide job runs on every pull request event, so a pull request always has a run of it. A stacked
pull request is where that matters: when a child merges into its labelled parent, the merge dispatches CI on the
parent's branch, and that head moved without a pull request event, so no gate ran on it. The parent then waits
for a push to its branch or for the gate's workflow to be dispatched there (the log names the
`gh workflow run` command). A hand-written gate, such as one that runs on its label or a schedule only, is not
asked for a run unless the pull request carries its label.

**Which file GitHub runs.** `workflow_run` fires only from the workflow file on the default branch, so the pull
request that introduces `merge: auto` cannot merge itself.

**What the merge leaves on the default branch.** The merge is pushed with the run's token, which starts no
workflow, and ci.yml is then dispatched on the default branch, so a merged commit's CI verdict is a dispatch run.
`release check` counts it as it counts a push run (si#899, see
[a derived release beside a ci.yml you keep](#a-derived-release-beside-a-ciyml-you-keep)).

**Keeping your own file.** The derived file is switched off by declaring the key:

```yaml
workflows:
  auto-merge:
    exception: "<why>"
```

A hand-written `.github/workflows/auto-merge.yml` that is not declared is refused, since the kernel would derive
over it: delete it, or declare it as above.
A product that moves from its own file to `merge: auto` deletes the file and keeps its gate's `label:`, which
stands in for what netctl's script called `needs-lab`.

**What is refused.** At load time: a `merge:` value other than `auto`. At derive time, each a diagnosis naming
the way out: no CI workflow at all (nothing would gate the merge), a CI workflow without `workflow_dispatch`
(rule `dispatch-ci-on-base` could not dispatch it), and a hand-written trigger workflow with no file, a file
outside the product root, a file that is not a workflow, or no `name:` (`workflow_run` filters by name, and
GitHub's fallback to the path is not measured to match).

**Unmeasured, so the next reader finds it here.**

- Whether `GITHUB_TOKEN` may read `collaborators/<login>/permission`, which rule `labeller-can-merge` needs. If
  it may not, every merge is red, not green: a failed read is no verdict. The first product to run it measures
  this.
- A label added by a GitHub App (`renovate[bot]`, say): its login is no collaborator, so the permission read is
  expected to fail and the run to be red, not a green "may not merge" (read off the script, not run against
  GitHub). Someone who may merge removes the label, adds it again and re-runs CI.
- netctl's note that the repository's default workflow permissions must be set to write for the `permissions:`
  block to take effect. It is netctl's prerequisite, recorded here as stated and not measured by this kernel.

### `output:` - the one directory a build writes into

```yaml
output: build        # the default; a product that needs another says so once
```

Everything the kernel's producing coordinates write lands under it, sorted by **kind**:

```
build/
  cpp/ dotnet/ java/ python/    what a compile produced
  docker/                       image.txt - the reference and the id of what `build:image` built
  docs/                         rendered documentation
  site/                         the built website
  logs/                         the step logs and the run transcript
```

The four language kinds are the kernel's own toolchain profiles, so a language it can build for is a
language it can say where the result went; a test holds that correspondence, and a fifth profile without
a kind turns it red.

**It is a default, not a rule.** A coordinate that names its own destination gets exactly what it named -
`site: output:` still wins over `<output>/site`, and a document written into the source tree because a
generator reads it from there is a legitimate thing to declare. That is measured rather than conceded:
over every manifest this kernel can reach, two producing coordinates write outside `build/` today, and
one of them is in this repository's own manifest.

**WHAT RESOLVES AGAINST IT, EXHAUSTIVELY** — because "not listed" and "not migrated" look the same to a
reader, and a report that quietly moved looks exactly like a report that does not exist:

| what | where it goes |
| --- | --- |
| the run transcript, and a step's own log | `<output>/logs/` — see below: not every run writes one |
| `build:image`'s pointer | `<output>/docker/image.txt` |
| `build:site`, when the `website:` section names no `output:` | `<output>/site/` |
| the HOME a containerised run gets (si#319) | `<output>/home/` — honoured by a uid with no passwd entry; a container running as root takes that entry's home instead (si#325) |

**`<output>/logs/` is written by a run made of STEPS, not by every command.** Measured, because "on every
run" and "on a step run" are two different promises: the run transcript is written by the step pipeline -
the TUI and the headless runner - and by `test simplon-acceptance`; a step's own log is written when that step CRASHES,
or when an operator saves it from the TUI's palette. A gate invoked straight from the CLI (`test price`)
runs the command body and no pipeline, so it writes neither, and a product that has only ever run gates
correctly finds no `logs/` directory at all. Reported by a consumer who upgraded, looked for it, and did
not find it.

**Nothing else moved, and `reports:` in particular did not.** A test run's outputs still fall back to
`tests/reports` beside the suite when `suites: reports:` names nothing — the rule 0.7.0 shipped, unchanged
here. A product that wrote down *"no `reports:`, the kernel's fallback is what we want"* keeps exactly
what it decided. The day that changes it will be a ticket with this table in it, not a side effect.

**`build/` is disposable, and that was already true.** A fetched tool binary, a step log and a rendered
site are all build outputs that `clean` removes - the kernel says so in `tools.py`, in `steplog.py` and
in the `.gitignore` it scaffolds. What si#314 changed is that a product's own artefacts now arrive there
at all, instead of sitting wherever each tool happened to default to.

**The one output that is not a file.** A container image lives in a daemon, not in a directory, so
`build:image` writes a POINTER: `<output>/docker/image.txt`, carrying the reference and the daemon's
image id. That is what a deployment redeems anyway. `docker save` was measured and rejected - about a
gigabyte per build for a toolchain image, written by something nobody reads.

### `layout:` - where your tree sits

The kernel **generates** against two facts about your directories, and before si#250 it guessed both.

```yaml
layout:
  build_root: kernel      # default: "" - the product root
  tests: tests            # default: tests
```

**The directory template (si#936, for the whole repository since si#1366)**: what you author stands in
`src/<technology>/<component>`, with the unit and component tests of a component in its `tests/` and its packaging in
`pkg/<kind>/`. The integration, system and acceptance tests stand in `tests/<level>`, and at the root only what a tool looks
for there. The technology names, the root list and the kernel's own places are tables on [the template's page](../../with-what/layout/).

It is four more keys, all optional. `template: 1` is the marker (the int
`1`, nothing else: `"1"`, `true` and `2` are refused). The three maps say where something stands instead. A key is
`<technology>/<project>`, the technology one of the template's names and the project at any depth, and a value is a plain
relative path:

```yaml
layout:
  template: 1
  projects:                                               # where a project's sources sit
    java/netctl: src/netctl/src/java
    java/shop/orders: services/orders                     # stands for src/java/shop/orders
    markdown/changelog: CHANGELOG.md                      # one file is a project too
  project_tests: {java/netctl: src/netctl/test}           # where its tests sit
  outputs:       {java/netctl: build/netctl}              # where its build output lands
```

On its own the marker changes nothing `layout` answers. With `template: 1` three defaults move, and two generators read one folder deeper:

- the reports sit in `<output>/reports` (unless `suites.reports` is set);
- each test-gate suite's venv sits in `<output>/venvs/suites/<suite>`, the suite path's parts joined with `--` (the orchestrator
  venv does not move);
- the docs render into `<output>/docs`;
- `build:cmake-files` reads its targets from `src/cpp/<name>/` and `build:dotnet-solution` from `src/dotnet/<name>/`
  (si#1367). A `src/<name>/` beside the technology folders is still a target. A project that `projects:` places
  elsewhere is not read.

The output root itself does not move.

**`test layout` is red for a file that is in neither place** (si#1482): not where the template puts it, and not declared
here. Every product has the command and its derived CI runs it, with or without `template: 1`; a `ci.yml` written by hand needs the
step. It judges the files git tracks.
Where it is red, it names each folder with the place it belongs to, and prints the lines that declare all of it where it is:

```text
test layout: 23 files neither where the directory template puts them nor declared in `layout:` of the manifest:
  CHANGELOG.md (1 file): outside src, tests and the root list
  docs/adr (22 files): outside src, tests and the root list
Move each to its place, or declare it where it is, one line for a folder. These lines declare all of them:
layout:
  projects:
    markdown/CHANGELOG.md: CHANGELOG.md
    markdown/docs/adr: docs/adr
```

The technology in a line is a guess from the files in the folder; where none fits, the line says `<technology>` and you
choose one. A product whose manifest is a firn model gets them as `entry` blocks. Where git cannot list the files, there is no verdict and the command is red.

**`support layout` shows the whole tree.** It reads the files git tracks or would track:

```text
  conformant  src/java/shop/orders  (src/<technology>/<project>)
  declared    docs/website  (src/site/shop, 8 files)
  undeclared  docs/adr  (outside src, tests and the root list, 22 files)
1 conformant, 1 declared, 1 undeclared (22 files)
```

A component is found by its build file, at any depth. The orchestrator block needs no line in `layout:`, because the
launcher names it. This command exits 0 on every tree it could read; where git does not answer it is red, and in a tree
without a checkout the last line says that only `src` and the tests directory were read.

#### An AsciiDoc document

`support layout` also looks inside `src/adoc` (si#1396), and names the place a file or folder belongs to. The parts are
[a table on the template's page](../../with-what/layout/#inside-an-asciidoc-document):

```text
src/adoc/guide/                    two languages       src/adoc/arc42/                    one language
    de/guide.adoc                  the entry               arc42.adoc
    de/01_introduction/...         a chapter               01_introduction/...
    de/images/                     its pictures            images/
    en/...                         the same again
    diagrams/context.puml          for both languages      diagrams/context.puml
src/adoc/adr/0001-one-decision.adoc
```

The manifest names the documents, and `build:documents` renders them:

```yaml
documents:
  source: src/adoc                            # the default
  files:
    arc42/arc42.adoc:                         # HTML and PDF
    guide/de/guide.adoc:
    guide/en/guide.adoc: {formats: [html]}
```

```firn
documents {
  files arc42 { key = "arc42/arc42.adoc" }
  files guide_de { key = "guide/de/guide.adoc" }
  files guide_en { key = "guide/en/guide.adoc" formats = "html" }
}
```

It runs docToolchain in simplon's own image, for amd64 and arm64, which also holds D2. So `[plantuml]` and `[d2]` blocks
render without anything installed. Every picture is put into the HTML file itself. A picture that is not there and a diagram that does not render
are red; of the diagram the run names document and line.

A PDF theme is the document's own. Its header names the folder and the theme, here `theme/own-theme.yml` beside the entry:

```text
:pdf-themesdir: {docdir}/theme
:pdf-theme: own
```

A picture is `image::context.png[]`, and a shared diagram `plantuml::../diagrams/context.puml[format=svg]`, without the
`../` where there is one language. Both paths start at the entry, also inside a chapter. `test:plantuml` checks the
`.puml` files. A `[plantuml]` block that includes one through `{docdir}` renders too, but `test:plantuml` cannot follow it
and is red. `test:asciidoc` converts the documents as a whole and names
[what Asciidoctor only prints](../../with-what/phases/#test): a broken table, a missing include, a dead link.

**Give diagrams of different documents different file names.** docToolchain keeps the diagrams of all PDFs in one folder. On
a second render without a clean `build/`, a PDF showed the other document's diagram of the same name.

This was measured with docToolchain v3.5.0, HTML and PDF, one language and two.

**From 0.105.0 on simplon configures docToolchain** (si#1499). A `docToolchainConfig.groovy` of the product's own, the key
`doctoolchain_version:` and `image:` at `test:asciidoc` are red, and the message says what to write. Move
`inputPath` to `source:` and each entry of `inputFiles` to `files:`, then delete the file.

**To move an existing document**, one commit per step:

1. Move the folder to `src/adoc/<document>/` and name the entry `<document>.adoc`. Name it in `documents: files:`.
2. With several languages, move each into `<language>/`, with its own entry and `images/`.
3. Number the chapter folders, `01_introduction/`, and correct the `include::` lines.
4. Move the `.puml` files to `diagrams/` and correct the lines that name them.
5. Render, and compare the pages. Then run `support layout`.

What stays elsewhere is declared like everything else, `projects: { adoc/arc42/glossary: src/adoc/arc42/glossary }`.

#### Moving an existing product to the template

Nothing forces a move: declared is a final state too, and the lines `test layout` prints make it green at once. Each step below is one commit, green on its own, and lowers the
last number of `support layout`.

1. **Declare everything that deviates**, in `projects`, `project_tests` and `tests`, until the report says
   `0 undeclared`. From here each step moves one folder and removes its line.
2. **Documents:** `docs/adr` and the like to `src/markdown/` or `src/adoc/`, plans and specs of the agent skills to
   `src/markdown/superpowers/`. Check the links between pages and to code. An AsciiDoc document has
   [steps of its own](#an-asciidoc-document).
3. **The website** to `src/site`, and `website: source:` with it. Check that the site builds with the same pages.
4. **Dockerfiles** to `src/docker/<image>/` and **compose files** to `src/compose/<stack>/`, with `dockerfile:` and
   `compose:` in the manifest. The build context stays the root, so `COPY` lines stay; check the relative paths inside a
   compose file. A running stack that reads its compose file from git asks for the old path until it is deployed again.
5. **The orchestrator block:** `mkdir -p src/python`, `git mv <old> src/python/orchestrator`, then
   `simplon init --dir . --launchers-only --orch-dir src/python/orchestrator`. Check for the old path in the manifest,
   `mypy.ini` and `.dockerignore`, then run `./<product>.sh help`.
6. **One firn project:** `firn.toml` at the root. Its `model` names folders such as `src/firn/model` and not `src/firn`,
   which would load the [delivery model](#the-manifest-as-a-firn-model) too. With several projects each keeps its own.
7. **`template: 1`.** It moves reports, suite venvs and rendered documents below the output root, so check each CI step
   that uploads `tests/reports` or `build/docToolchain`.
8. **Code**, component by component, only where you want it.

`deploy/completions`, `deploy/image/image.pin` and `deploy/carriers` are the kernel's own and stay where they are.

**`build_root:` is the question `workdir:` looks like it answers and does not.** `workdir:` is the path
your tree is *mounted* at inside the container - `toolchain:run` writes
`-v <product root>:<workdir> -w <workdir>` - so naming a subdirectory there relocates the whole tree
rather than descending into it. `build_root:` descends, and the mount stays the product root, which a
build that walks up to find its fixtures needs:

```text
without layout:            -v /home/dev/firn:/work -w /work        gradle assemble
build_root: kernel         -v /home/dev/firn:/work -w /work/kernel gradle assemble
```

That trap cost a real adoption: the Java profile scaffolds `gradle assemble`, the product's Gradle root
was one directory down, and the scaffolded command was silently wrong.

**`tests:` is the directory above the acceptance line** - where `test report` writes its merged report
and where `docs acceptance` reads scenarios. **The spelling the kernel writes is `tests`**, decided once
because both were in live use and nothing had chosen. A product whose root directory is `test/` says so
here in one line, instead of working around it in every command that touches a path.

**One more path question belongs to the command, not to `layout:`.** To lay a tree directory over a path
in the container, a `toolchain:run` command declares `mounts:`, and the kernel creates both ends as you
first. See [the toolchain section](../../with-what/phases/) (si#511).

**Nothing here is prescribed, and that is a measurement rather than a preference.** Across this family,
six products have six layouts - one is an Eclipse plugin tree, one has no `src/` at all. A kernel that
stated one layout and held products to it would refuse five of the six. So this section lets a product
*say* what the kernel was otherwise guessing; it never rules on a tree.

**`python_roots:` puts further directories on the import path** (si#1053), after the orchestrator's own and before the caller's
`PYTHONPATH`, on the venv route and in the container:

```yaml
layout:
  python_roots: [deploy/provision/labgen/src/python]
```

Both launchers carry the list, so run `support launchers` after a change. A directory that is not there is refused then,
because Python itself passes over it in silence.

**An absent section is the normal case**, and its defaults are exactly what the kernel assumed before it
existed - so a manifest that says nothing runs the line it ran yesterday. The cost is stated rather than
left to be found: a section name mistyped as `layotu:` is silent, and only a key mistyped *inside* a
correctly spelled `layout:` is refused.

### A build in a toolchain by name

`toolchain:run` takes the name of a language, and the kernel has the image and what it needs to run as you (si#345):

```yaml
product: toolshop
words: 2
ci:
  build:
    tasks:
      compile:
        command: "toolchain:run"
        with:
          toolchain: java
          argv: [gradle, assemble, testClasses, --no-daemon, --console=plain]
```

The same in a model:

```firn
package product.toolshop
import simplon.catalogue.*
import simplon.manifest.*
import simplon.pipeline.*

toolshop typeOf Product {
  ci build typeOf Group {
    run compile typeOf Task {
      command = toolchain_run
      with toolchain typeOf Value {
        text = "java"
      }
      with argv typeOf Value {
        texts = "gradle", "assemble", "testClasses", "--no-daemon", "--console=plain"
      }
    }
  }
}
```

| `toolchain:` | what runs in it |
|---|---|
| `cpp` | clang, CMake, `ctest`, `run-clang-tidy` |
| `dotnet` | the .NET SDK |
| `java` | Gradle and a JDK, with `GRADLE_USER_HOME` in the home the kernel gives the container |
| `node` | Node and npm |
| `python` | uv and Python |

- **The versions are the kernel's.** They stand in `simplon/adapters/pins.py`, each by digest, and a kernel bump can move one. The release
  notes say so.
- **`image:` beside the name is your own image**, with the settings kept: for a compiler that stays where it is, or an image with more in it.
  `support toolchain java 21` writes both. `image:` alone is a command in any image, with no settings.
- **Your `env:` and `caches:` win.** What a tool loads lies in `build/home`, so it is there for the next run of this checkout and gone with
  `build/`. A cache that outlives the checkout is [a `dir:` cache](../../with-what/phases/#toolchain) and the variable that points the tool there.

### A command's `env: pass:` - the variables that cross to its toolchain

On the container route the launcher forwards a fixed set of variables into the kernel's container and
nothing else: `DELIVERY_*`, `CI`, `NO_COLOR`, `TERM`, `TZ`, `GITHUB_TOKEN`, `GH_TOKEN`, the runner's own
names a kernel command reads (`GITHUB_ACTIONS`, `GITHUB_ACTOR`, `GITHUB_API_URL`, `GITHUB_REF`,
`GITHUB_REPOSITORY`, `GITHUB_RUN_ID`, `GITHUB_SERVER_URL`, si#1156) and your product's own `<PRODUCT>_*`.
The list is `launcherenv.FORWARDED_ROLES`. That is deliberate - forwarding the whole environment is how a secret reaches a place
nobody looked - and it leaves out a tool that reads its secret under its own fixed name. Name those on
the command that needs them (si#492):

```yaml
ci:
  release:
    tasks:
      publish-extension:
        command: "toolchain:run"
        env: { pass: [VSCE_PAT] }
        with: { image: ..., argv: [...] }
```

In the release job such a command also has to declare an output, or be a command of your own
([a job that can publish](#a-job-that-can-publish)).

**A name a workflow's `env:` sets is not on that list** (si#1156). `workflows: <wf>: env:`, a job's or a
step's `env:` set the variable on the runner, and on the venv route the kernel inherits it; on the
container route it stops at the launcher unless it is in your `<PRODUCT>_*` namespace or a command's
`env: pass:` names it. So spell what your own command body reads with your prefix (`NETCTL_DOCKER_REGISTRY`,
not `DOCKER_REGISTRY`), and use `env: pass:` for a name a third-party tool reads under its own spelling.
A `params:` value `{ env: NAME }` is not affected: it is expanded on the runner, before the launcher. Of
GitHub's own names only those listed above cross; the rest (`GITHUB_SHA`, `GITHUB_EVENT_PATH`, the
runner's `ACTIONS_*` tokens, ...) stay on the host. `GITHUB_STEP_SUMMARY` and `GITHUB_PATH` stay too: they
name files outside the mounted tree, so on the container route a command writes no step summary.

**Each name reaches that command's toolchain and no other command's.** The command's `toolchain:run` line
gets `-e VSCE_PAT`, on either route; a command that does not declare the name never sees it, so a token
one publish needs is not handed to a gradle build or an `npm install` in the same product. The launcher's
own hop into the kernel's container carries the union of every command's list, because the launcher is
built before the manifest is read; that container runs simplon's own code and nothing third-party. An
aggregate passes nothing of its own: each command it plans keeps its own list, and an `env:` written on
an aggregate is refused at load, because it would reach nothing - put it on the member commands.

**Each name crosses by name, never as a value.** The value is on no command line and in no log. A name
your shell does not export stays unset on the far side: it is not forwarded as an empty string.

**In release.yml the derived job fills the names from the repository's Actions secrets**
(si#836): the step of a command that declares `env: pass:` gets each name as `${{ secrets.<NAME> }}` in its
own `env:`, and the job checks before the cut that each is set. The rules are with `token:` under the
release workflow above.

**The launcher carries its own copy, so re-render it after editing the list.** The launcher is bash and
builds the container line before any Python exists to read this file with - the reason the image pin is a
plain file. So `simplon init` writes the names into `<product>.sh` and `<product>.cmd`. After editing
the list, run this at the product root:

```sh
simplon init --dir . --launchers-only
```

`./<product>.sh support launchers` does the same through the launcher, and `support launchers --check`
writes nothing and exits 1 with the diff when either launcher differs from what that re-render would
write (si#690), so it can stand in a pre-commit hook or a CI step. Both look after
[`requirements.lock`](../what-init-wrote/#the-python-packages-by-checksum), too (si#1403).

A launcher you forgot to re-render is **refused, not silent**. The launcher also exports the list it was
rendered with (`DELIVERY_ENV_PASS`), and on the container route the kernel compares that with the union
of the commands' lists and the names it derives (below). It also exports the fixed names it forwards
(`DELIVERY_FORWARDED`) and the kernel compares those with its own list, so a launcher rendered by an older
kernel, before a fixed name was added, is refused too (si#1156): after a kernel bump that adds one,
re-render the launchers. It refuses the run, naming the variables the launcher does not forward or still forwards, and
the command above. Without that check a missing variable would look exactly like one your host never
set. The venv route has no container and inherits your whole environment, so nothing is compared there.

What a command's `env:` refuses at load, on either route:

- a name that is not an environment variable name (a letter or `_`, then letters, digits and `_`);
- a name the launcher sets on the kernel's container itself - `HOME`, `PYTHONPATH`, `PYTHONUSERBASE`,
  `DELIVERY_ROUTE`, `DELIVERY_HOST_ROOT`, `DELIVERY_HOST_SYSTEM`, `DELIVERY_MOUNT_ROOT`, `DELIVERY_ENV_PASS`, `DELIVERY_FORWARDED`,
  `DELIVERY_DIST_CACHE` and anything in
  `LAUNCH_*`. The list is read off the launcher templates, and forwarding your host's value over one of
  them would break the container;
- a key under `env:` other than `pass:`, because a key the kernel ignored would forward nothing.

**`launcher: env: pass:` is gone.** si#467's manifest-wide section handed its names to every
`toolchain:run` container; a manifest that still writes it is refused at load, naming the command-level
form and the re-render above as the way out.

**A declared name reaches the kernel's process only** (si#757): the launcher's own dependency install runs without it,
on the container route and on the venv route. That holds for a declared name the launcher forwards anyway too
(`GH_TOKEN`, `<PRODUCT>_*`, a `DELIVERY_*` it does not set itself). A `requirements.txt` that reads such a name reads
nothing: give the install a name no command declares.

**A `deploy:up` or `deploy:down` command needs no `env: pass:` for what this file already names** (si#810).
The kernel derives those names from every `backend: portainer` environment: a deploy reads the carrier's
`<url_from>_URL` and `<url_from>_TOKEN`, its ghcr.io credential `<url_from>_GHCR_USER` and
`<url_from>_GHCR_PASSWORD`, the repository's `<credential_from>_USER` and `<credential_from>_PASSWORD`, and
every name in `required:` and `optional:`. A teardown reads only the first two. They join the launcher's
list and that command's own, and no other command keeps them. An environment on a backend the product
registers contributes its `required:` and `optional:` names and nothing else (si#877): the kernel does not
know what more a backend it does not ship reads. Re-render the launchers after changing a
carrier or an environment, as after changing a list. A name the launcher sets itself (`HOME`) is not
derived, and neither is a name no manifest writes (`PORTAINER_STACK`, `PORTAINER_ENDPOINT_ID`).

**A `deploy:carrier` command needs none either** (si#812). For every environment whose carrier declares
`proxmox:`, whatever its backend, the kernel derives what making that carrier reads: the Proxmox
`<token_from>_API_TOKEN`, the Portainer admin password `<url_from>_PASSWORD` when the carrier declares
`portainer:`, the registration token `<token_from>_RUNNER_TOKEN` when it declares `runner:`, and the
kernel's own `SIMPLON_STATE_PASSPHRASE` and, when there is something to install, `SIMPLON_CARRIER_SSH_PRIVATE_KEY`.
They reach the carrier command and no other.

**A `build:fetch` command needs none either** (si#1057): the secret its entry's `token_from:` names joins the
launcher's list and that command's own.

**`support sources` needs none either** (si#873). The kernel places it, so no command of yours could carry
its names; they are derived from the [`sources:` section](#sources---submodules-every-job-checks-out-at-their-pins) itself:
every `secret:`. They join the launcher's list and a command bound to `support:sources` keeps them; no
other command does. The token is secret and masked. `GITHUB_ACTIONS`, which the command reads to refuse an
empty secret under Actions, is one of the fixed names every launcher forwards (si#1156), plain.

**A `release tag` command needs none either** (si#1170). The derived release job hands it `GH_APP_TOKEN`,
the GitHub App token it mints when the repository holds the App's secrets, and `RELEASE_TAG_TOKEN`, the job's
decision (`app` or `github`); see [releasing](../releasing/#a-github-app-cuts-the-tag-one-time-setup). Both
join the launcher's list, and a command bound to `release:tag` keeps them; no other command does. The token is
secret. Every product with a `release tag` re-renders its launchers once (`simplon init --dir . --launchers-only`)
after the kernel that derives them:
an older launcher is refused on the container route with the names it does not forward.

### The memory of a tool's container

A machine that is itself a container (an LXC, for example) has less memory than its host, and a docker container on it is
shown the host's. Measured: 96 GB on a machine of 12 GB, and Java took a quarter of that, 24 GB, as its largest heap. So the
kernel starts its containers with `--memory`, set to what docker's machine has (`docker info` says it). On a machine
where both numbers are the same, a CI runner for example, nothing is set (si#1428).

When memory runs out, Linux ends a process in such a container, and the run usually says so with the limit. Docker does not
always record it: a container that ended with 137 is then named with memory as a possible reason. After a long run docker may know neither, and
`deploy carrier` does not ask. A smaller heap often avoids it, because Java then collects instead. A product sets one per command, and there is no key of the kernel's for it:

| the tool | what sets its heap |
| --- | --- |
| Java, Maven | `env: { JAVA_TOOL_OPTIONS: "-Xmx2g" }` on the `toolchain:run` command |
| a tool that starts Java with an `-Xmx` of its own, as Gradle does | the tool's own setting; it wins over `JAVA_TOOL_OPTIONS`. For Gradle, `org.gradle.jvmargs` |
| Node | `env: { NODE_OPTIONS: "--max-old-space-size=4096" }`. Node 20 and 26 take about 4 GB where they see 96 GB, and about 2 GB where they see 12 |
| GraalVM's `native-image` | `-J-Xmx4g` among its arguments. It does not take `JAVA_TOOL_OPTIONS`; version 25 also takes `env: { NATIVE_IMAGE_OPTIONS: "-J-Xmx4g" }`, and version 21.0.2 does not |

.NET needs nothing: it takes up to three quarters of the limit by itself (9 GB of 12, measured with 9.0).

**An old Java does not see the limit** on a new Linux: with 4 GB allowed, 11.0.5 and GraalVM 21.0.2 still took a quarter of the host's
memory, and Temurin 21.0.12 a quarter of the 4 GB. Give an old one its `-Xmx`, or take a newer image.

Not limited:

- **An image build.** A limit on the kernel's builder does not reach what a `RUN` step sees: with 1 GB on the builder, Java in a step still took
  24 GB as its largest heap. Write the `-Xmx` into the Dockerfile's step.
- **What a product deploys.** The kernel sets nothing there. A Java service that runs on such a machine needs its own `-Xmx`, or a `mem_limit:` in its compose
  file.
- **Several containers at once.** Each may use what the machine has, and not their sum.

### `carriers:` - what an environment is realised on

An environment says *where* it deploys with `backend:`. It says *onto what* by naming a **carrier** - and
a carrier is named once and pointed at many times, because one Portainer serves several applications and,
on the same instance, several environments.

**Both halves of a carrier are optional, and each absence is a statement.** `proxmox:` is the machine the
kernel makes; `portainer:` is what it installs on it. A carrier with only `proxmox:` is a machine created
and deliberately not configured (si#258). A carrier with only `portainer:` is a Portainer **somebody else
built** - it has been running for months, the kernel did not make it and will not, and all this manifest
needs is where it answers (si#280):

```yaml
carriers:
  theirs:
    portainer:
      url_from: PORTAINER
      insecure: true
```

`deploy carrier` refuses that one by name, because there is no machine for it to make, and it says so in
terms of the alternative rather than of a fault - unless it declares a [`proxy:`](#proxy---names-instead-of-ports),
which is then all the command sets up there. A carrier declaring **neither** half is refused at load:
each absence says something, both at once say nothing that any command can act on.

```yaml
carriers:
  hausportainer:
    proxmox:
      endpoint: https://10.0.0.6:8006/
      token_from: PROXMOX       # a PREFIX -> PROXMOX_API_TOKEN; never the token itself
      ca_file: deploy/pve-root-ca.pem   # who signed Proxmox's certificate; see below
      node: pve1
      kind: lxc                 # a container on the node; the only kind so far
      template: local:vztmpl/debian-13-standard_amd64.tar.zst
      storage: local-lvm
      cores: 2                  # these three may be left out
      memory: 2048
      disk: 4
      ssh_key: "ssh-ed25519 AAAAC3Nz... you@host"
      firewall:                 # who gets in; left out, the kernel leaves the firewall alone
        - { ports: [80, 443], from: 192.0.2.0/24 }
        - { ports: [22, 9443], from: [192.0.2.10, 192.0.2.11] }
    portainer:
      url_from: PORTAINER       # a PREFIX, never a value
      endpoint: 1               # Portainer's own id; 1 is what a single-host install has
      insecure: true            # Portainer makes its own certificate on first start

cd:
  environments:
    test:
      backend: portainer
      carrier: hausportainer
      stack: myctl-test
      repository:
        url: github.com/you/myctl
        compose: deploy/docker-compose.yml   # default: docker-compose.yml at the root
    prod:
      backend: portainer
      carrier: hausportainer      # the SAME carrier
      stack: myctl-prod
      repository:
        url: github.com/you/myctl
        ref: release/2.x          # default: main; `refs/tags/v2.1.0` deploys a tag
        compose: deploy/docker-compose.yml
        credential_from: GIT      # a PREFIX -> GIT_USER, GIT_PASSWORD; omit it for a public repository
      required:                   # must have a value, or the deployment stops
        - COCKPIT_DATA_DIR
        - BACKUP_DIR
        - HTTP_BIND
      optional:                   # travels when set, absent when not
        - SMALLINVOICE_CLIENT_SECRET
        - APP_TITLE
      secret:                     # of the two lists above, the values the kernel never prints
        - SMALLINVOICE_CLIENT_SECRET
      directories:                # created by `deploy carrier` (or `deploy up`), checked by `deploy up`
        - { path: /srv/myctl/prod/data, owner: "1000:1000", mode: "0750" }
        - { path: /srv/myctl/prod/backups, owner: "1000" }   # group and mode left alone
```

**The sizes you leave out are the ones the community Proxmox helper script uses** - 2 cores, 2048 MB,
4 GB - read off `ct/docker.sh` rather than invented, so a carrier that says nothing gets what that tool
would have given it.

**Two secrets are read from the environment and neither has a field here.** `token_from: PROXMOX` means
`PROXMOX_API_TOKEN`; `url_from: PORTAINER` means `PORTAINER_URL`, `PORTAINER_TOKEN` and - because
Portainer needs an admin account *at start* or it locks itself after five minutes - `PORTAINER_PASSWORD`,
which must be at least twelve characters.

**`PORTAINER_TOKEN` is minted by `deploy carrier`, not by hand** (si#784). After the admin exists, the
run creates an API token described `simplon deploy:carrier` and prints it once, as
`PORTAINER_TOKEN=ptr_...`, on the terminal: it is written into no file, and Portainer itself keeps only
its digest. Store it where `deploy up` reads it. A second run finds the token by that description and
mints none - it says one exists, and prints the command that revokes it; revoke it and run again for a
new one. **Only a run at a terminal mints:** with `CI` set, or output that is not a terminal, the
run says no token was minted and that `deploy carrier` from a terminal mints it - because there the
output is a log somebody keeps.

**`ssh_key:` is a PUBLIC key and belongs in the file.** It is not a secret, and putting it here is what
makes the carrier fully described by the manifest. The private half never appears.

**The private half is a variable holding the key's CONTENT** (si#819): `SIMPLON_CARRIER_SSH_PRIVATE_KEY`,
read only by a carrier that declares `portainer:` or `runner:`, and asked before the machine is made, so a
missing or malformed key costs no LXC.

```bash
export SIMPLON_CARRIER_SSH_PRIVATE_KEY="$(cat ~/.ssh/id_ed25519)"
```

A content and not a path, because a path is the host's and the kernel may run in a container that sees
only the product root: measured, `~/.ssh/id_ed25519` arrived there as `/tmp/.ssh/id_ed25519`. The value
must carry a `-----BEGIN ... PRIVATE KEY-----` line; a path, a public half or nothing is refused, and the
value is never printed. CRLF line ends and the final newline `$(cat ...)` strips are both repaired, since
ssh refuses either. The key crosses into the Ansible container by name (`docker run -e NAME`), which
writes it to a tmpfs with mode 0600 - no copy lands in the tree or on the host's disk. What that costs:
like every other secret the carrier reads, the value is visible to `docker inspect` of the containers
it runs in while they run. `SIMPLON_CARRIER_SSH_KEY`, the path it replaced, is retired: set on its own,
it is refused with the new name and how to fill it.

**One feature the kernel sets and you cannot get wrong:** an unprivileged LXC will not start a Docker
daemon without `nesting`, so it is not a field - it is what a carrier *is*, set on every container the
kernel creates. Whoever has set it by hand once has also forgotten it once.

**`keyctl` is NOT set, and that was measured (si#5), not forgotten.** Proxmox refuses every feature
flag except `nesting` to an API token - HTTP 403, "only allowed for root@pam", even for a root token
made with `--privsep 0` - and the kernel creates the carrier with a token. Docker does not need it
either: on Debian 13 with kernel 7.0, overlay2 and cgroup v2, `docker run hello-world` is green with
`nesting` alone. A runbook that adds `keyctl` would make the create fail, not the carrier better.

**`insecure:` must be `true` or `false`, never a string.** Every non-empty string is truthy, so
`insecure: "no"` would mean the opposite of what it says. It is the one value here that is refused
rather than read leniently.

**`ca_file:` names the certificate authority that signed Proxmox's certificate** (si#1410), as a PEM file, by its path from
the product's root. A certificate is public, so commit it. Proxmox makes an authority of its own at its installation, and that one
is `/etc/pve/pve-root-ca.pem` on the node. The kernel and Pulumi trust it beside the authorities the system knows, and refuse a
server signed by anybody else, before anything is made. The name in `endpoint:` has to be one the certificate is for. Without
`ca_file:` and with a certificate no known authority signed, `insecure: true` goes on as before, and nobody checks whom the kernel
talks to. The two together are refused. Measured with the pinned Pulumi image and its provider against a local TLS server.

**Pulumi's Proxmox provider is loaded once per machine** (si#1413), from its release page and not through GitHub's API, whose limit used to
turn runs red. It is checked against a sha256 the kernel pins, in every run, and kept outside the tree: in `DELIVERY_DIR_CACHE`, else
`$RUNNER_TOOL_CACHE/simplon/caches` on a CI runner, else `${XDG_CACHE_HOME:-~/.cache}/simplon/caches`. The Python packages beside it still come from PyPI in every
run.

**A container deleted by hand in Proxmox** is named by the run, with the one file of Pulumi's state to delete. The run after that makes a
new container. A container that was moved to another node, or that the token may not see, looks the same to the run, so look in Proxmox
before you delete the file.

**A container that has the carrier's name and is not in Pulumi's state** stops the run before anything is made, with its number and node,
because Proxmox would take a second one of the same name. If it is this carrier, bring the state file back. Otherwise rename or remove
the container. A run that was cut off while Proxmox made the container leaves one too: remove it. The run finds it on every node, as far as
the token sees it. Once the state holds the carrier, the run uses that one by its number, and warns about another one of the same name on the node.

**The container is recognised by its SSH host key** (si#1410). Proxmox makes new keys in each container it creates and writes their
fingerprints into the log of that task. The first `deploy carrier` compares the key the container shows with that log, and keeps
it in `deploy/carriers/<carrier>.known_hosts`. **Commit that file** beside the state: from then on only this key is accepted. It is
kept under the carrier's name, so a new address from DHCP changes nothing. When the keys differ, nothing is sent to the machine and
the run is red.

- **When `deploy carrier` itself builds the container anew**, after another `template:` for example, it compares the new key with the log
  of that creation and replaces the file. Commit it again. When Proxmox shows no such log, the run is red.
- For a container that somebody else rebuilt on purpose, delete the file and run again. The same holds when the file has no line
  `# built`, because then the run cannot tell its own rebuild from another one.
- A carrier whose creation log is gone is taken as it is. The run says that its key is unchecked, and prints the command
  that shows the right one in the container's console. That happens once only when the file is committed: a checkout without it takes
  the key unchecked again. Proxmox removes old logs, and a token without `Sys.Audit` on the node sees
  only the tasks it started itself. When Proxmox refuses the log to the token, that counts as no log; when it does not answer, the run
  is red.
- Measured with a real SSH server and the pinned Ansible image. The log was read off Proxmox's source, and its form is not measured
  against a real Proxmox.

**`firewall:` says who gets in, and nobody else does** (si#1409). Each rule lets the networks under `from:` in at the TCP ports under
`ports:`. `from: 0.0.0.0/0` is everybody, for IPv4; `from: ::/0` for IPv6. `deploy carrier` writes the rules into the container's
firewall in Proxmox, sets what comes in to DROP, and switches the firewall on for the container and its interface. What goes out stays
free. A second run changes nothing, and one after somebody changed a declared rule in Proxmox puts it back. A run is
red when the switch is off at an interface, also at a second one the kernel did not make: everybody gets in there. It names the
interface, and you switch it on in Proxmox.

- **Left out, the firewall is not touched**, also a switch set by hand. Until 0.95.0 the kernel could switch that off again: in the run
  after one that had changed the container.
- **The first run with `firewall:` restarts the container**, because its interface changes. Where the switch was set by hand it can restart
  too: Pulumi compares with its own state, which may not know the switch.
- **Rules made by hand are never replaced.** The run stops before it changes anything and names them, and options such as an outgoing
  DROP too. Write what is to stay into `firewall:`. Then, in Proxmox, **switch the container's firewall off first** and only then remove the
  rules, because a firewall without rules lets nobody in. Run again right away: until then nothing is filtered.
- **The machine that runs the command has to get in**, at 22 for SSH and at 9443 for Portainer. A `firewall:` that opens one of them to
  nobody is refused at load. The run connects to 22 after the change. When it gets no answer, it switches a firewall that was off before
  the run off again. It connects to 9443 once Portainer listens there: behind Proxmox's firewall a port where nothing listens may stay
  silent, like one that is shut. Without an answer there the firewall stays on, because Portainer is installed by then. One that was on
  before the run stays on in both cases: correct the rule and run again, which goes through Proxmox and not through the
  container. A run that is stopped while it connects leaves the new firewall on, and the next one takes it for one that was on before.
- **The switch for the datacenter is yours.** Without it Proxmox applies no rule at all, and with it the firewall of every guest that has
  one. The kernel never sets it. When it is off, the run warns as soon as the container has its address, goes on, and is red at its end.
  A run that stops before that, at the proxy or the package server for example, has only the warning. When the token may not see the switch,
  the run warns. Nothing is filtered while it is off, so such a run has not shown that this machine gets in. **Run the command again right
  after the switch is on.**
- **Striking `firewall:` leaves it as it is in Proxmox**, rules and switch. To declare it again later, switch the container's firewall off
  there first, then remove the rules, then run.
- The shared proxy answers at 80 and 443. When a carrier with `proxy:` opens one of them to nobody, the run warns as soon as the container
  has its address. Nexus stands behind that
  proxy and needs no port of its own.
- **What the token needs:** `VM.Audit` and `VM.Config.Network` on the container, and `Sys.Audit` on `/` to see the datacenter's switch.

Measured with the pinned Pulumi image against a stand-in for Proxmox's API that keeps what it is sent. The rights and the 10 seconds
Proxmox takes to apply a change were read off its source. **Not measured:** a real Proxmox, and so whether a packet is dropped.

**A lower-case prefix is accepted.** `token_from: proxmox` reading `proxmox_API_TOKEN` is legal on every
platform the kernel runs on, and a rule against it was written and struck: it would have refused a
manifest that works.

**Why a section rather than more keys on each environment.** Written into the environments, the carrier
above would stand in the file twice - and the two could drift apart with nothing comparing them. Stated
once, they cannot.

**`carrier:` is not a second `backend:`.** They answer different questions and both are needed:
`backend:` says who deploys, `carrier:` says onto what. The backend stays what it has always been - the
one axis a product extends by registering an implementation.

**`repository:` is where Portainer pulls the compose document from, itself.** Which means Portainer needs
read access to it; the orchestrator does not. It is a block rather than a bare URL because the first real
consumer's compose document is not at the repository root, and `compose:` is the only place that can say
so. `credential_from:` names a PREFIX like every other credential here, and the credential is **sent with
every deployment**. Portainer keeps the one a stack was created with, and a redeploy stores none (measured on
2.27.0, 2.33.0 and 2.45.0). A changed `url:` or `compose:` takes a kept one off the stack.

**`compose:` on the environment itself is the other way** (si#1149): `compose: deploy/compose.yml`, a file below the
product root, which the kernel reads and sends to Portainer as text. Portainer then needs no access to a repository. An
environment has one of the two. Only the document is sent, so one that takes something from a file beside it (`build:`,
`env_file:`, `extends:`, `include:`, a relative volume, a config with `file:`) is refused by name. A stack Portainer
cloned before takes the file with the next `deploy up`
([what happens to its volumes](../library/#a-stack-portainer-cloned-until-now)).

**A changed `repository:` reaches a stack that already exists** (si#1337). `deploy up` sends the `ref:` with
every deployment. A changed `url:` or `compose:` is written to the stack first, which Portainer 2.45.0 takes;
2.27.0 and 2.33.0 answer that call with success and keep the old value, so `deploy up` reads the stack back and
refuses before it deploys anything. Then update Portainer, or remove the stack and deploy it again. The line
`deploy up` ends with names the url, the reference, the commit and the file Portainer reports.

**A private image on ghcr.io needs a registry entry in Portainer, and the kernel creates it.** Before the
first write, `deploy up` asks ghcr.io anonymously whether each `ghcr.io/...` image in the compose document
is public (si#785). When one is private and Portainer holds no `ghcr.io` entry, the entry is created
through Portainer's API from two variables named after the carrier's `url_from:` - `url_from: PORTAINER`
means `PORTAINER_GHCR_USER` (the GitHub account) and `PORTAINER_GHCR_PASSWORD` (a token with
`read:packages`) - and the deployment goes on (si#783). Without them the deployment is **refused** before
anything is written, naming both variables; without the entry it would have been accepted and then failed
at container start with `unauthorized`. This one **is stored in Portainer** as well:
Portainer pulls with it whenever it redeploys, so it has to be there. The token goes into that one request
and nowhere else. Portainer CE has no GitHub registry type (CE 2.45.0 accepts types 1-7), so the entry is
a custom registry with URL `ghcr.io`, which is also what to add by hand if you would rather not export the
token. Creating it takes a Portainer token of an administrator; any other is answered 403.

**`backend: portainer` needs no product code.** It is one of the four backends the kernel ships, because
the whole chain under it is already the kernel's: `deploy carrier` builds the Portainer, `carriers:`
describes it, and this section points at it. A product that registers its own implementation under that
name still wins.

**`backend: devcontainer` is the second, and it deploys the working tree into a container your
repository describes.**

```yaml
cd:
  environments:
    dev: { backend: devcontainer, description: "The development container." }
```

`deploy dev up local` brings up what `.devcontainer/devcontainer.json` describes; `deploy dev down`
removes it; `deploy dev status` says whether it is running. It is here for the same reason `portainer`
is - the chain under it is the kernel's, since Docker is a thing this kernel installs and checks - and it
needs no product code beyond the file the specification already defines.

**It names no editor, and that is the decision rather than an omission.** `devcontainer.json` is an
[open specification](https://containers.dev) with a reference CLI of its own, read by more than one
consumer; this backend drives that CLI and stops there. Which editor a person then attaches is theirs and
their product's, and a kernel that opened one would be coupling every product to it.

**It refuses a published version.** `local` is the only selector that means anything: a development
environment is the working tree, mounted. A tag names something in a registry, which is a deployment of a
different thing under the same verb.

**`backend: docker` is the third, and it runs one container of your own image on this machine** (si#880).

```yaml
deploy: { kind: server, source: { artifacts: app } }
cd:
  environments:
    local:
      backend: docker
      container: { name: agile-cockpit, ports: ["5000:5000"], volumes: ["cockpit-data:/data"], health_budget_s: 120 }
      required: [SECRET_KEY]
      secret: [SECRET_KEY]
```

`deploy local up local` starts what `build:image` tagged for the `deploy: source:` entry (refused, not
pulled, when docker does not hold it); `deploy local up 1.4.0` pulls the published tag. Before `docker run`
it reads the image's HEALTHCHECK and refuses an image with none, or a `health_budget_s:` under its floor
(start-period + retries x interval); leave `health_budget_s:` out and the floor is the budget. The values travel by name (`-e SECRET_KEY`), never on the command line,
and the run ends with the health gate on the container's own HEALTHCHECK. `deploy local down` is `docker rm
-f`, and a container that is not there is the goal state. Quote `ports:` and `volumes:` entries: unquoted,
YAML reads `22:22` as 1342. It is named `docker` and not `local` because `local` means the local tree and
data (the dev servers, `is_local`); a product that registers its own `local` or `docker` keeps it.

An environment takes only the keys the kernel reads, and an unknown one is refused by name: the list is
derived from the reader, so a key is taken the moment the kernel reads it.

**`backend: dev-servers` is the fourth, and it runs the product from its source tree on this host**
(si#881). The environment's `servers:` is the one place a server set is declared, the same block
`deploy:dev-servers` selects names from (its keys are on the phases page), and the same body runs them, as
one group, in the foreground:

```yaml
cd:
  environments:
    dev:
      backend: dev-servers
      description: "The app from source."
      servers:
        app:
          argv: [python, wsgi.py]
          venv: { path: env, requirements: requirements.txt }
```

`deploy dev up local` builds the server's venv when it needs one, installs its requirements when they
changed, starts it and streams its output until it ends or Ctrl-C stops it. `local` is the only version it
takes; a published one is refused. `deploy dev down` has nothing to remove, since nothing stays deployed
once `up` returns, and says so with rc 0. An environment with this backend and no `servers:` is refused, and
so is `servers:` on `portainer`, `devcontainer` or `docker`, where nothing would start them.

**`portainer: insecure:` is the same value as the Proxmox one and is there for a measured reason.**
Portainer generates its own certificate on first start, so a carrier the kernel has just built answers
only with verification off. Give it a real certificate and leave this out.

**`portainer: from_estate: true`** says that whoever deploys names both beside the address, as `<url_from>_ENDPOINT` and
`<url_from>_INSECURE`: `endpoint:` and `insecure:` are not read then, and a missing number is refused.
[`build:library`](../library/) writes it, because the Portainer is the estate's.

{{< callout type="warning" >}}
**`deploy up` does not report success on a deployment that did not come up.** Portainer answers `200` to
accepting a stack, not to running one - a stack whose compose file does not exist is accepted and then
fails - so the deployment is read back until Portainer says it is up, and three outcomes are told apart:
it is up, it failed *(with Portainer's own sentence)*, or it is still deploying when the wait ran out.
{{< /callout >}}

**`required:` and `optional:` name the variables a deployment is given.** The values come from the
environment the deploy command runs in, on *every* deployment - not from a copy maintained by hand in
Portainer. Portainer stores them either way; the question is only whether its copy is an image something
refreshes or an original nobody does, and two masters of one set of values drift.

**A backend the product registers is given them too** (si#877). On `portainer` they travel into the
stack, so there they need a `stack:`; neither `portainer` nor `devcontainer` hands them to anything else, and a
`portainer` or `devcontainer` environment that declares them with no `stack:` is refused. The kernel's
`docker` passes them to its container by name, and the servers of `dev-servers` inherit the
environment `deploy up` runs in, so the values reach them. Any other `backend:` is the product's own, and it is the
deployment the values are given to: it reads `env.required` and `env.optional` itself, while `deploy up` refuses a missing `required:` value by name
before calling it and treats a `secret:` name exactly as below.

```yaml
dev: { backend: local, required: [SECRET_KEY], secret: [SECRET_KEY] }
```

**Two lists, because "travels" and "may not be empty" are two statements.** A name in `required:` must
have a value when the deployment runs. A name in `optional:` travels when it has one and is left out when
it has not - and *left out*, not sent as an empty string, because to a document that writes `${X:-}` those
are the same today and the day they differ the kernel would have decided for it. A name in neither list
does not reach the deployment at all, so the two lists are the whole answer to "what goes over".

It was one list first, and the second one is not symmetry - it is a case one list could not say. A real
product writes `${SMALLINVOICE_CLIENT_SECRET:-}` where **empty means "not connected"**: the integration is
deliberately optional. In `required:` the product becomes uninstallable without a Smallinvoice account; in
neither list the secret never arrives and the integration is not optional but impossible. A name in *both*
lists is refused rather than ranked.

**An empty value fails the deployment.** It is the one place a consuming product asked for *more*
strictness than was offered, and the case is worth the refusal:

```yaml
# in the compose document
- "${COCKPIT_DATA_DIR:-${HOME}/.biz-cockpit}:/data"
```

A missing value does not make compose fail - it falls back, and the bind mount lands in the *carrier's*
`/root/.biz-cockpit` instead of `/srv/biz-cockpit/prod`. The container writes happily, the deployment
looks green, and the database sits outside everything the product's own `backup` knows about. An instance
that runs and is not backed up is this project's recurring defect exactly: green because nobody looks. So
every missing value is named, all of them at once - repairing eight variables one run at a time is the
kernel's work handed to an operator.

**With `backend: portainer` a value arrives as it was given** (si#1412), on both ways, `repository:` and `compose:`: a `$`, a `#`, a quote, a
line break in the middle. Only blanks and line breaks at its two ends are cut off, also the last one of a PEM key. Nothing in a value is
expanded: `${NAME}` in one arrives as these characters. Portainer hands the values to compose in an env file, so the kernel writes them for
that: a `$` twice, and a value with a line break, with ` #` or with a quote at its start in double quotes. Portainer's web page shows
them like that.

**A name that is not in the list does not reach the deployment**, which is what keeps the manifest
readable as the answer to "what goes over". And a manifest names variables here, never holds one:
`TOGGL_API_TOKEN=4c2b9f` is refused rather than read as a name with an equals sign in it.

**`secret:` says which of those values the kernel must never print** (si#833). Every other name in
`required:` and `optional:` is plain: a port or a flag treated as secret would turn `80` or `1` into `***`
in every log line. A secret value is replaced by `***` wherever the kernel would print it - a log line, a
refusal, the step logs and the run transcript, a `directories:` path or an image templated from it - and in
GitHub Actions it is masked with `::add-mask::` as soon as it is read. A command line that would carry it
is refused: a secret crosses into a container by name (`-e NAME`), never as `NAME=value`. A name under
`secret:` must be in `required:` or `optional:`; one in neither is never read, and is refused by name.

The names the kernel derives need no entry, because the reader that spells them knows which half of a
pair is the secret: the carrier's `<url_from>_TOKEN`, the `_PASSWORD` of the ghcr.io and repository
credentials, and everything `deploy carrier` reads (the Portainer admin password, the runner and Proxmox
tokens, the state passphrase, the SSH private key). A command's `env: pass:` names need none either: the
kernel only forwards them, and treats each as secret.

What this does not cover, said rather than implied, is accepted, each with what reopens it (si#833,
si#840):

- **`docker inspect` of the kernel's container**, whose Config.Env holds every forwarded value. Reading
  it takes the docker socket, which is root on that host, and root can read the process anyway. It
  reopens on a docker daemon shared with someone who is not root-equivalent on that host (a shared
  remote `DOCKER_HOST`, a multi-tenant runner).
- **A `directories:` path resolved from a secret** reaches the carrier's daemon as a bind source, the
  stack's own mount included, on the same terms. A missing one is not created: `deploy up` refuses it by
  template and name, and you create it on the carrier yourself or take the name out of `secret:`.
- **A tool started with its output going straight to the terminal.** It holds the value anyway and can
  print it; in GitHub Actions the mask covers it. It reopens on a terminal run whose output is kept
  (recorded, piped into a file, shared).
- **The stack environment Portainer stores**, in clear, readable by its administrators, who hold the
  carrier's docker socket. `deploy up` warns when the stack is not administrators-only, or when it could
  not tell. It reopens on a stack opened beyond administrators, a Portainer user who is not
  root-equivalent on the carrier, or a Portainer backup kept outside root custody.

**The version reaches the stack as `SIMPLON_VERSION`.** A compose document writes
`image: ghcr.io/acme/app:${SIMPLON_VERSION}`, so `deploy up --version 1.4.0` deploys 1.4.0 rather than
whatever the document happened to name. It is the kernel's variable and `required:` may not claim it -
two answers to one question, and nothing would print which had been used. `local` is refused here:
Portainer clones, and there is nothing on your machine for it to clone.

**`directories:` names the host directories the stack binds, and they are there before it starts.**
Docker creates a missing bind source itself, *as root*, and a service running as uid 1000 then dies with
`unable to open database file` - a sentence that points at none of this. Each entry takes an absolute
`path:` of letters, digits, `.`, `_`, `-` and `/` with no `..` segment (it reaches Ansible and a shell on
the carrier, where `{{ ... }}` would be a template run as root), an `owner:` (`"uid"` or `"uid:gid"`) and a `mode:` (`"0750"`); what an entry leaves out is
neither set nor checked. `deploy carrier` creates the directories of *every* environment on that carrier,
parents first and plain, then each with its owner and mode. `deploy up` checks them on the carrier before
the stack is touched, and refuses naming every directory that is missing, owned by someone else, of
another mode or a file - with the `install -d` line that makes each one as declared.

**On a carrier with no `proxmox:`, `deploy up` creates a missing directory itself** (si#808): `deploy
carrier` never builds such a carrier, so nothing else would. It runs the same `install -d` line on the
carrier (missing parents come out `0:0 0755`, what the entry leaves out is not passed), checks the result
again, and only then deploys; a second run creates nothing and says so. A directory that **exists** with
the wrong owner, mode or type is never rewritten: it is refused as above, and while anything is refused
nothing is created. When not even the top-level parent exists (no `/srv`), it refuses with the
`install -d` line rather than bind the carrier's root writable.

**A `path:` may take its value from the deployment** (si#809): `path: ${COCKPIT_DATA_DIR}` or
`path: ${ROOT}/backups`, so a directory and the bind mount that names the same `required:` value cannot
drift apart. Only the form `${NAME}` is read - no `$NAME`, no `${NAME:-default}`, because a default would
put the directory where nobody declared it when the value is missing - and the name must be in the
environment's `required:` or `optional:` (or be `SIMPLON_VERSION`), since nothing else reaches the
deployment. **At load** the kernel can only check that shape: the text around the variable is in the path
set, and the path is absolute unless a variable stands first. **`deploy up`** resolves it against the
values it sends Portainer, puts the resolved string through the same path rule a literal path passed at
load, and refuses before the carrier is asked anything when the value breaks it or when a name has no
value (only an `optional:` one can be empty there). A templated directory is created by `deploy up` on
every carrier, also one `deploy carrier` builds: `deploy carrier` does not have the deployment's values
(one run serves `test` and `prod`, which give one name two values), so it names each such path, says
`deploy up` creates it, and never writes it literally.

The list belongs to the **environment**, not the carrier: a bind mount is the stack's, and two
environments sharing one carrier are kept apart by their trees, so `deploy up` for `prod` must not refuse
over `test`'s.

**`owner:` and `mode:` are quoted strings, and an unquoted one is refused.** YAML reads them as numbers
before the kernel sees them: `0750` arrives as 488, `33:33` as 2013 (a base-60 integer), and the kernel
cannot tell 488 the mode from 488 the typo. `owner:` is numeric because the container runs as a number; a
name would resolve in the carrier's `/etc/passwd`, which is not the container's.

**How `deploy up` sees the carrier at all.** It holds a Portainer URL and a token, and nothing else - no
ssh key and, on a carrier somebody else built, no address. So it asks the Docker daemon Portainer manages,
which is the very daemon that will resolve the stack's bind mounts: it creates (and never starts) a
container from an empty image the kernel carries, binding the path read-only, and reads the directory's
owner and mode from the container's archive. A missing path is refused by Docker at that create, and that
bind form does *not* create the path. The container is removed again. If the check cannot be made - a
token that may not create containers, a daemon that does not answer - it says so by name and refuses
nothing: "could not tell" is neither "ready" nor "missing". Creating goes through the same proxy: a
short-lived container from a busybox image pinned by digest (pulled through Portainer when the daemon
lacks it) binds the deepest existing parent writable, runs `install -d`, and is removed. The command is
handed to Docker as a list of words, never a shell line; each word is a constant, a number, or the path
the rule above already let through.

{{< callout type="warning" >}}
**No secret may be written here, and the section has no field for one.** `url_from: PORTAINER` names the
prefix, so the URL is read from `PORTAINER_URL` and the token from `PORTAINER_TOKEN`. A key this section
does not take is **refused, not ignored** - because a parser that skipped what it did not recognise would
let a `token: ghp_...` sit quietly in a committed file, which is a thing that has already happened once
in this family.
{{< /callout >}}

**An absent section is not a refusal.** A product that deploys nowhere yet has no carrier to describe,
and every field above defaults to empty. The section becomes required the moment an environment points at
one - and then a `carrier:` naming nothing declared is refused, and told which carriers exist.

**`portainer:` is optional, and leaving it out is a statement.** A carrier that declares only `proxmox:`
is a machine the kernel creates and does **not** configure:

```yaml
carriers:
  lab:
    proxmox:
      endpoint: https://10.0.0.6:8006/
      token_from: PROXMOX
      node: pve-2
      kind: lxc
      template: local:vztmpl/debian-13-standard_amd64.tar.zst
      storage: local-zfs
      ssh_key: "ssh-ed25519 AAAAC3Nz... you@host"
```

`deploy carrier` then stops after the machine exists and says so - *"exists on pve-2 and nothing was
installed on it"*. What runs there is your own to deploy, through a backend you register. Until si#258
the `portainer:` block was required, which made *carrier* and *Portainer host* the same word: an
apt -> Docker -> Portainer playbook ran at the end of every run with no branch in it, so a product that
wanted a machine got a workload it never asked for - and on a machine without `apt`, a red run.

**`kind: vm` is refused** (si#1423): a carrier is an LXC today. It used to be accepted, and an LXC was made.

**`backend: portainer` pointed at such a carrier is refused by name**, because that backend has nowhere
to put its stack. The refusal names the carrier and both ways out.

**`runner:` makes the machine a self-hosted GitHub Actions runner** (si#781), the machine
`runner: { kind: self-hosted-debian }` describes to the workflow generator:

```yaml
carriers:
  cockpit-runner:
    proxmox: { ... }                      # the machine, as above
    runner:
      repository: you/myctl               # owner/name - the runner registers on this repository
      labels: [cockpit-runner]            # may be left out: the carrier's name is the label
      token_from: MYCTL                   # a PREFIX -> MYCTL_RUNNER_TOKEN; never the token itself
```

`deploy carrier` installs Docker, git and a `python3` that can make a venv, downloads actions/runner at
the version the kernel pins and checks its sha256, registers it on the repository under the carrier's
name with its labels, installs it as a service, and finishes only when the runner itself says it is
listening for jobs. It runs as its own user, `actions-runner`, which may reach Docker.

**The registration token is read from the environment** - `gh api -X POST
repos/you/myctl/actions/runners/registration-token --jq .token` makes one, valid for an hour. A missing
one stops the command before the machine is made, naming the variable. A re-run asks for one too, though
a runner that is already registered does not use it: the kernel cannot know that before it has reached
the machine.

**The token is written to no file on either side and put on no command line.** It crosses into the
Ansible container as `docker run -e NAME`, the play reads it with `lookup('env', ...)`, the play is
pipelined so no module argument is copied to the carrier as a file, and the carrier's shell reads it from
stdin into `ACTIONS_RUNNER_INPUT_TOKEN`, which the runner takes as its token and removes from its own
environment. What the runner keeps after registering is its own credential, not this token.

**`repository:` is one repository, `owner/name`.** A bare owner would register an organisation runner;
that is refused, because nothing here has measured it. So is a character GitHub does not allow in an
owner (letters, digits, `-`) or a name (adds `.` and `_`). The labels and the carrier's name take any
character: like a directory's path, every value read from the manifest reaches the play through a vars
file tagged `!unsafe`, so Ansible takes it as written and never as a template (si#815). A `runner:` needs a `proxmox:` beside it - the
runner is installed on the machine `deploy carrier` makes, and without one there is nothing to install it
on.

**The pin is what is installed, not what runs a month later.** A self-hosted runner updates itself when
GitHub publishes a new version, and this half leaves that on: GitHub's own documentation says a runner
with updates turned off must be updated within 63 days of a newer version (30 on GitHub Enterprise
Server), and each version has a date after which it can no longer *register* at all - so the kernel's pin
is bumped like every other one.

### `proxy:` - names instead of ports

Several environments on one carrier can share the ports 80 and 443 (si#1338). The carrier declares the proxy, and each
environment that wants one names itself:

```yaml
carriers:
  hausportainer:
    portainer: { url_from: PORTAINER }
    proxy: {}                      # the block is the switch; `certificates:` below is its one key

cd:
  environments:
    prod:
      backend: portainer
      carrier: hausportainer
      stack: myctl-prod
      repository: { url: github.com/you/myctl }
      proxy:
        host: myctl.lan
        port: 8081                 # the stack speaks HTTP on the carrier's 127.0.0.1:8081
        # https: true              # and the proxy HTTPS, with a certificate it gets itself
        # https_port: 8443         # instead: it speaks HTTPS there, with its own certificate
        networks: [10.0.0.0/24]    # who may reach the name
```

**An environment without a `proxy:` keeps its port, and nothing changes for it.**

| key | meaning |
| --- | --- |
| `host:` | the name, as DNS knows it. The DNS entry that leads to the carrier is made by hand |
| `port:` | exactly one of the two ports: the stack speaks HTTP there |
| `https:` | `true` beside `port:`: the name answers over HTTPS, with a certificate the proxy gets and renews (see below). Left out, it answers over HTTP |
| `https_port:` | the stack speaks HTTPS there. The proxy passes the connection through by its name and never opens it, so the certificate stays the product's; `http://` on that name is sent on to `https://` |
| `paths:` | parts of the name that lead to another port than `port:`, see [Paths](#paths) |
| `login:` | who may pass: the proxy asks an address of the environment before each request, see [Login](#login) |
| `networks:` | the networks a client may come from; every other one is turned away. Left out, every client gets in, and `deploy up` says so |

**The compose document publishes the port on loopback only**, as `127.0.0.1:8081:80`, so that the name is the one way
in. The kernel does not rewrite the document. Once the stack is up, it reads what Docker publishes and registers the name only when

- a running container of the stack publishes the port on `127.0.0.1`,
- the port is not published on any other address, and
- the container port behind it is not published on any other address under a second number either.

Another port of the stack that is open from outside is a warning, and so is a container on the host's network: Docker
does not say what that one listens on, so it is not checked.

- **`deploy carrier`** puts the proxy (Traefik) into the carrier's Portainer as the stack `simplon-proxy`, also on a carrier with only
  `portainer:`. A port that is taken is refused with the name of the container that holds it, if one does. On a
  carrier made in the same run the API token is not in the environment yet; that phase is red and asks for a second run.
- **`deploy up`** refuses a name another product or environment holds, before the stack is touched, and a port another
  name leads to: a route whose stack is gone would otherwise serve the new one under the old name. It registers the
  name once the stack is up, and is green only when the proxy has taken it over.
- **`deploy down`** frees the name and is green only when the proxy has let it go. Without a proxy to ask it warns: the
  route is kept in the volume and comes back with the next `deploy carrier`; run `deploy down` once more after that.
- **`monitor status`** shows the name, and whether the proxy has loaded it.

**`simplon-proxy` is the proxy's own stack.** An environment on that carrier whose stack has this name is refused, also
when `PORTAINER_STACK` says so.

**One proxy per Docker host.** A Portainer that manages several servers has one carrier per server here, each with its
own `endpoint:` and its own proxy. A name claimed twice is found on one server and not across two.

What to know before using it:

- While the proxy is down, no name on that carrier answers. The environments run on.
- The product sees the proxy as its client and not the caller's address. Over HTTP the caller stands in
  `X-Forwarded-For`; over `https_port:` it does not reach the product.
- `networks:` judges the address that reaches the carrier. Behind another proxy or NAT that is the other machine's.
- Host, `Origin` and the cookies pass unchanged. The proxy replaces or removes what a caller sends as `X-Forwarded-For`, `-Proto`, `-Host`, `-Port`,
  `-Server`, `-Method`, `-Uri`, `-Prefix`, `-Tls-Client-Cert` and `-Tls-Client-Cert-Info`, and `X-Real-Ip`. **Every other header arrives as the caller wrote it**, `X-Forwarded-User` and
  `Forwarded` too, unless the name has a [`login:`](#login).
- The proxy puts a path into its plain form before it looks for a route, and the product gets that form: `//a` becomes `/a`, `/a/../b` becomes `/b`, and `%61`
  becomes `a`.
- The proxy speaks HTTP/1.1, and HTTP/2 over HTTPS, both on TCP. It limits neither the size of an upload nor how long a request takes to arrive;
  Traefik itself would end one after 60 seconds.
- Not measured: a proxy inside an unprivileged LXC, and a client on another machine.

#### Paths

One name can lead to several ports of an environment (si#1408), so a front end and a back end need no proxy of their own in front of them:

```yaml
      proxy:
        host: myctl.example.org
        port: 8081                 # everything else
        paths:
          /api: 8082
```

A path means itself and everything below it: `/api` and `/api/users`, not `/apis`. The longest one that fits wins, in whatever order they
stand. Apart from the plain form named above, it arrives as it is. Every port is published on loopback only and checked like the first one. A name with
`https_port:` takes no paths, because the proxy does not open what it passes through.

#### Login

The proxy can ask the product before each request whether it may pass (si#1408). The login itself stays the product's.

```yaml
      proxy:
        host: myctl.example.org
        port: 8081
        https: true
        paths: { /api: 8082, /oauth2: 8082 }
        login:
          path: /api/auth/check    # asked before each request, on the port this path leads to
          open: [/oauth2]          # what must work before somebody has signed in
          headers: [X-Auth-User]   # what the answer tells the product about who is asking
          # may_be_off: true       # the product has a setting that lets everybody in, and that is meant
```

- **The address gets a GET with the headers of the request**, cookies included, without its body. Method, host and path with its query stand in
  `X-Forwarded-Method`, `X-Forwarded-Host` and `X-Forwarded-Uri`. The proxy sets these; what a caller sends under these names is dropped.
- **Only an answer of 200 to 299 lets the request pass.** Every other one goes to the browser as it is, for example a 302 to the sign-in page,
  whose address may be a relative one, or a 401 with its text. Cookies that come with a 2xx are not passed on.
- **When the address does not answer, nobody passes** and the browser gets an error.
- **`open:` takes paths out of it**, each with everything below it, and works together with `paths:`. A path in its plain form that still has a `%`, a `;`, a
  backslash or a sign outside of ASCII in it is asked for all the same; a blank, `%20`, is not one of them.
- **Every path the login lives on needs its place in `paths:`** when it is not on `port:`. Many a front end answers any path with its page and a 200, and a
  login asked there would let everybody in.
- **A name that is shut, or new, opens only after the login was seen refusing** somebody who has not signed in, with a 3xx, a 401 or a 403. `deploy up` asks the address
  itself and gives a product five minutes to start. A 2xx, another answer or none is red, and nobody passes; the next `deploy up` asks again. A product
  that can switch its login off says `may_be_off: true`; then the name opens, and every deployment and `monitor status` warn instead.
- **A login that is new or changed shuts the name while the stack is deployed**, with a 403 for everybody, and narrower `networks:` hold from before the stack is
  touched. Another `port:` or other `paths:` on a name with a login count as a changed one. When the deployment ends red, that stays, and the message says what the name does. The next green one opens it.
- **A name that is open with the same login stays open while the stack is deployed**, since every deployment would be an outage otherwise. The login is
  asked at the end, also when the deployment ends red, and the name is shut unless it refuses. A login without a usable answer after a red end may
  still be starting: the name is shut, the login is asked for up to 30 seconds more, and what stood there before comes back when it refuses. When the run did not see Portainer end the deployment (it is still deploying, the request timed out, the stack is not there or has no known status), the login
  that answers may be that of the version before, so the name is shut without asking it. A deployment that Portainer refused, for example because the branch
  does not exist, takes no working product away: when the stack still has the same containers, the login is asked. Until then a new version whose login says yes to everybody
  lets everybody in. A run that is killed in between, or a CI job that is cancelled, can leave it so until the next one; `monitor status` shows it.
- **A login needs a Portainer that says how a deployment ended.** Measured with 2.45.0, the version `deploy carrier` installs. When the status of the stack is
  neither up nor failed at the end, the run is red, the message names the status and the version, and the name is shut (`may_be_off: true`: a warning).
  Deployments without a login do not ask for that.
- **Do not deploy one environment twice at the same time.** The run that ends later can open a name for a moment that the other one shut. A run that
  ended red brings no name back that another run has changed or freed meanwhile; its message says so.
- **`headers:` are taken from the answer of the login only.** What a caller sends under such a name reaches the product on no path, the open ones
  included, and neither does the same name with `_` in place of `-`. A header the product relies on and that does not stand here comes from the caller. `Authorization` and `Cookie` may stand here: the login
  still gets the caller's, and the product what the login sets.
- **These are always taken from the caller** on a name with a login, on every path: `X-Forwarded-User`, `-Email`, `-Groups`, `-Preferred-Username`,
  `-Access-Token` and `-Ssl`, `Forwarded`, `X-Original-Url` and `X-Rewrite-Url`.

A container of the stack that is reached past the proxy asks nobody, which is why every port has to be on loopback. A name with `https_port:` takes no `login:`.

#### Certificates

The proxy gets a certificate for every name that asks for one (si#1408). The product then needs no proxy of its own for HTTPS. **Two things turn
it on, and nothing changes without both:** the carrier says how certificates are got, and the environment says `https: true`.

```yaml
carriers:
  hausportainer:
    portainer: { url_from: PORTAINER }
    proxy:
      certificates:
        dns_provider: cloudflare            # Traefik's own name for whoever serves the zone
        dns_variables: [CF_DNS_API_TOKEN]   # and the variables Traefik documents for it

cd:
  environments:
    prod:
      proxy: { host: myctl.example.org, port: 8081, https: true, networks: [10.0.0.0/24] }
```

| key of `certificates:` | meaning |
| --- | --- |
| `dns_provider` | who serves the zone, as [Traefik calls it](https://doc.traefik.io/traefik/https/acme/#providers). Required |
| `dns_variables` | the names of the variables Traefik reads for that provider; the values stay in your environment |
| `wait` | how many seconds lie between the entry in the zone and the check, 60 when left out |
| `staging` | `true` for a trial: certificates no machine trusts, from an authority with much higher limits |

**What to prepare**, once:

1. A domain whose DNS provider is on Traefik's list.
2. A token for that one zone and no other. At Cloudflare it needs two permissions, *Zone / Zone / Read* and *Zone / DNS / Edit*.
3. For each name a DNS entry that leads to the carrier's address in the network. That may be a private one; at Cloudflare the entry is then
   "DNS only". Some routers hide a private address in such an answer until the name is allowed there.

The token is set where `deploy carrier` runs. simplon writes it into no file of the product, no route and no log. **On the carrier it can be read:** it is a
value of the proxy's stack in Portainer and stands in the environment of the proxy's container, so every administrator of that Portainer sees it,
and whoever may use docker there. `deploy carrier` warns when the stack is open to more than the administrators. That is why the token should be able to do
nothing but change that one zone. A value that starts with a quote, or has a line break or a ` #` in it, is refused, because it would not arrive as it is.

The certificates come from Let's Encrypt, which checks an entry that the proxy writes into the zone, so nothing has to be reachable from the internet.
A name appears in public lists of certificates; choose one that says nothing.

**The proxy waits and does not look itself.** Traefik would ask for the entry until it sees it. In a network whose DNS server answers every query from
its own memory, a look that comes too early makes that server remember "does not exist", for half an hour in one case, and the certificate never
comes. So the proxy waits for `wait:` and lets Let's Encrypt decide. Raise it when the authority did not see the entry.

- **Without a certificate the name leads nowhere.** `deploy up` is red and names the step that failed: the provider, its variables,
  the zone, the entry, or the authority. The name's route is taken out again. Nothing falls back to HTTP.
- **`http://` on the name is sent on to `https://`** with an answer no browser remembers (302, and 307 for anything but GET and HEAD), and the
  proxy sets no HSTS: a remembered one would lock people out when a version without HTTPS is back.
- **Traefik renews a certificate by itself**, 30 days before it ends. They are on a volume of their own and survive a new version of the proxy.
  `monitor status` shows the day each one ends, and says so when fewer than 14 days are left.
- **A new `host:`** serves once it has its certificate. The name before goes on until then, and stays when there is none, unless the new route
  lets in fewer people or the environment has another `port:` too. Then the name before ends at once.
- **Who runs `deploy carrier` without `certificates:` leaves them as they are.** Several manifests can name one carrier, and one of them
  has to say it. Two that say different things are refused while names of the other product have a certificate there. simplon before 0.95.0 does not know this: do not run its `deploy carrier` on such a carrier.
- **A container on the carrier reaches a name as everybody does**, over its public name on port 443, when its DNS knows the name. A product
  can read its own certificate that way. The proxy sees the container's address then: `networks:` answers its requests with 403 unless that
  one is allowed, and the certificate is shown all the same.
- **simplon is no running service, so nobody is told when a renewal fails** unless somebody looks at `monitor status`.
- Not measured: Let's Encrypt itself, an entry written with a real token, and a renewal. The tests use Pebble, Let's Encrypt's own test
  server, and ask Cloudflare with a token that is not valid.

### `nexus:` on a carrier - the network's package server

One server in the network keeps a copy of every public package and image the builds load (si#1393): Sonatype Nexus Repository,
Community Edition, with a PostgreSQL beside it. **One repository declares it**, the one that describes the network; a
product declares nothing.

```yaml
carriers:
  packages:
    portainer: { url_from: PACKAGES }
    proxy:                                  # its HTTPS: see "Certificates" above
      certificates: { dns_provider: cloudflare, dns_variables: [CF_DNS_API_TOKEN] }
    nexus:
      host: packages.example.org
      port: 8081
      keep_days: 30
      password_from: PACKAGES_NEXUS

cd:
  default: network
  environments:
    network: { backend: portainer, carrier: packages, stack: packages }   # `deploy carrier` finds the carrier through it
```

A `proxmox:` block beside them makes the machine too. **Give it a machine of its own:** Nexus only warns when it is full, so
the disk is the one limit that holds. 4 CPUs, 6 GB of memory and 200 GB of disk are a reasonable start.

| key | meaning |
| --- | --- |
| `host` | the public name the server answers under, over HTTPS through the carrier's proxy. Required |
| `port` | where the proxy finds it on the carrier's `127.0.0.1`. Any free one. Required |
| `keep_days` | after how many days without a request a package is removed. Required |
| `password_from` | a PREFIX: `PACKAGES_NEXUS` reads the administrator's password from `PACKAGES_NEXUS_PASSWORD`. Required |
| `repositories` | further ones, each with `name`, `format` (docker, maven, npm, nuget, pypi, raw) and `upstream` |

**What to prepare** is the list under [Certificates](#certificates): a domain, a token for its zone, and the DNS entry for `host`. The
server's port is open on the carrier's `127.0.0.1` only, so its administrator's page is not reachable over plain HTTP either.

**What has to be set** where `deploy carrier` runs, for the example above:

| variable | what it is |
| --- | --- |
| `PACKAGES_URL`, `PACKAGES_TOKEN` | the carrier's Portainer |
| `PACKAGES_NEXUS_PASSWORD` | the administrator's password, which the first run sets |
| `CF_DNS_API_TOKEN` | the token for the zone. It is kept as a value of the proxy's stack in Portainer |

With a `proxmox:` block come `PACKAGES_PASSWORD` and what that block asks for.

Every server has `docker-hub`, `ghcr`, `npm`, `pypi`, `maven-central`, `gradle-plugins`, `nuget`, `files-github` and
`files-nodejs`. The names are fixed, because everybody who loads through the server derives an address from them.

**`deploy carrier` does all of it, except agreeing**, in two runs:

1. The first sets the proxy and the server up, waits for the certificate, sets the password, creates the repositories, lets everybody read
   them and sets up the nightly cleanup. It ends red with *"it waits for a person"*: Nexus gives out no file before somebody has accepted
   its licence and the notice that it sends usage data to Sonatype. simplon does neither. Open the address, sign in as `admin` and decide.
2. The second is green when every repository of the kernel has given a file.

With `proxmox:` there is one more before them. It makes the machine and its Portainer, and `PACKAGES_URL` and `PACKAGES_TOKEN` come from
there. A run after that writes only what differs from the model, and says so when nothing does. What somebody added by hand is
named and stays.

**Without a certificate the server answers nobody**, and `deploy carrier` is red with the step that failed.

**On each machine that should use it**, set `DELIVERY_NEXUS_URL` to its address, `https://<name>`. Without it a machine loads from the
internet, as before. The first thing that uses it is pip (si#1053): the launcher on both routes, and the venvs of the test
suites. Each asks for one file first. When the server gives none, one line says why, and pip loads from the internet. When pip
fails although that file came, a line names the server and pip runs once more without it. It does not when the launcher installs
[by checksum](../what-init-wrote/#the-python-packages-by-checksum) and the server gave other bytes: that stops the run (si#1403).
A `PIP_INDEX_URL` of your own wins. Then come
npm, Maven, Gradle and NuGet, [below](#npm-maven-gradle-and-nuget-through-the-server).

**Over plain `http://` nothing that is not checked is loaded from a server.** That is for a server simplon did not set up. pip may install
without hashes, so with such an address it loads from the internet and says "needs HTTPS or hashes". With an authority of your own,
`SSL_CERT_FILE` names its certificate. Use a name in the address, not a number: pip cannot do HTTPS on a number. An address with a
login in it is refused and not shown.

#### npm, Maven, Gradle and NuGet through the server

On a machine with `DELIVERY_NEXUS_URL`, a `toolchain:run` command that names `npm`, `npx`, `mvn`, `mvnw`, `gradle`, `gradlew` or
`dotnet` loads through the server (si#1054). **The product changes nothing.** The kernel first asks for one file, from a container on the
command's own network. When none comes, one line says why, the command loads from the internet, and the end of the run says it again.
What only Gradle itself finds out (it is too old, its directory cannot be written, a repository has a login) is said once, in its own output.

| Tool | What the kernel hands over | What it does |
|---|---|---|
| npm | a global npmrc with the registry | every `.npmrc`, option and variable of the product wins |
| Maven | user settings with a mirror of Maven Central (`-s`; inside `sh -c` as `MAVEN_ARGS`, which Maven reads since 3.9) | every other repository is asked as before |
| Gradle, from 6.4 | an init script that leads Maven Central and the plugin portal there | every other repository, the order and the filters stay |
| NuGet | a copy of the product's `nuget.config` in which the address of nuget.org is replaced | every other source and the source mapping stay. The list of vulnerable packages still comes from nuget.org |

**A product's own settings come first.** Where the kernel cannot be sure that it only adds, it does not lead the tool to the server, and one line says why:

- npm: an `.npmrc` in the checkout or a variable of the command holds a login for `registry.npmjs.org`, or the command names an npmrc;
- Maven: the line, `MAVEN_ARGS` or `.mvn/maven.config` names a settings file, the checkout holds one, or a `pom.xml` names another repository `central`;
- NuGet: git ignores a `nuget.config` that says more than NuGet's own, there are several, one names a directory relative to itself, or the line
  changes the sources;
- Gradle: its repository for Maven Central or the plugin portal has a login. That repository alone loads as before. A login the build adds after
  declaring the repository is not seen and would go to the server.

Files git ignores are read for this, too. Outside of a git repository the kernel cannot see a product's settings, so npm, Maven and NuGet are not led there.
Not seen either: settings the line itself copies into place, the files of a submodule, and a parent POM from outside of the checkout.
**What stands only in the image or in a cache is not seen.** These give way to the kernel's file: the
image's global npmrc, a `settings.xml` in the `.m2` of its user, its `MAVEN_ARGS` (inside `sh -c`), and its NuGet configuration. Its global Maven settings
stay, except a mirror or a login they have for Maven Central. For an image that needs its own, name the file in the manifest and the kernel stays
away: `npm_config_globalconfig` or `RestoreConfigFile` under `env:`, or `-s <file>` in the Maven line.

**Offline** the server is not asked. Maven finds what was loaded through the server and what was not; so does npm with a lock file, and NuGet in its
package directory. Gradle's cache knows a package by the address it came from, so Gradle also looks for the server's address when it is offline: the kernel
tells it so in a line that starts with `gradle` or `gradlew`, and a small script in Gradle's own directory
(`init.d/simplon-packages-<number>.gradle`), which the loading command leaves there, does so everywhere else. In a container without a network both also
tell Gradle that it is offline. `npm install --offline` and `npx --offline`
without a lock file find only what came from the same address.

- **`exclusiveContent` in a Gradle build** that names Maven Central or the plugin portal as the only repository of a group: offline, Gradle does not
  find what the server gave for that group. Run the loading command with `DELIVERY_NEXUS_URL=` in front.
- **A product that publishes its Gradle directory** publishes the server's address with that script. The file may be deleted; then only a line that starts
  with `gradle` or `gradlew` finds the server's packages offline.

**What the checkout checks.** The server hands out bytes; which bytes are right stands in the product's files: `integrity` in
`package-lock.json` with `npm ci`, `gradle/verification-metadata.xml`, `contentHash` in `packages.lock.json` with `--locked-mode`. A product
without such a file trusts the server as it trusted the public registry before. `npm install`, `npx`, Maven, and the packs the .NET SDK
loads by itself are checked by none of them.

**Over plain `http://`** none of them is led to the server, and one line says so.

**A command that is red** with packages of the server names the server and does not run again, since it may do more than load. A `prepare:` line
only makes what the command needs, so it runs once more, from the internet. `DELIVERY_NEXUS_URL=` in front of a command does that for all of it.

**A command that writes the server's address into a file git holds is red** and names the file, because nobody outside of the network could use it.
It is red until the change is taken back or committed. `npm install` does that for each package it adds to a lock file: run it with
`DELIVERY_NEXUS_URL=` in front. Outside of a git repository nothing checks this.

What loads from the internet as before:

- yarn and pnpm, and a tool that a script of the product starts, because its name is not in the line;
- Gradle inside `sh -c`, and Gradle before 6.4;
- npm lines with `audit`, `publish` or another word for the registry itself, or with `semantic-release`, `lerna`, `changeset` or `release-it`; Maven
  lines with `deploy`;
- a command with its own registry, `MAVEN_ARGS` in `sh -c`, or `RestoreConfigFile`;
- a plugin in the `plugins` block of a `settings.gradle` that names no plugin repository, and what a wrapper loads to start itself;
- a command with `network: none` or `--offline`, and `mvn -o`: nothing is asked and nothing is said.

**A script that publishes to npm** (`npm run release`) is not seen as one, and `npm publish` in it would go to the server, which takes nothing. Name the
registry in `package.json` (`publishConfig: { registry: ... }`), or run the command with `DELIVERY_NEXUS_URL=` in front.

**In an image build** only the Dockerfile can say which `RUN` line loads packages. It mounts the file it wants, and `build:image` hands it over
as a build secret, so the address stands in no argument, layer or history entry:

```dockerfile
RUN --mount=type=secret,id=simplon-npm,target=/usr/local/etc/npmrc npm ci
RUN --mount=type=secret,id=simplon-maven,target=/root/.m2/settings.xml mvn package
RUN --mount=type=secret,id=simplon-gradle,target=/root/.gradle/init.d/simplon.gradle gradle build
RUN --mount=type=secret,id=simplon-nuget,target=/root/.nuget/NuGet/NuGet.Config dotnet restore
```

Without a server the file is not there and the line loads from the internet, so do not write `required=true`. A line that does not run as root
adds `mode=0444`. In the image of `gradle`, whose home is another one, the target is `/opt/gradle/init.d/simplon.gradle`. Over plain `http://` nothing is handed over.
The mounted file takes the place of one the image has there. A `RUN` line with `gradle --offline` mounts it as well, or it does not find what an earlier line loaded
through the server. An image whose Gradle cache is to be used offline later does not mount it at all: the cache would know the server's address and
nobody else would. What a tool writes into the image is yours: NuGet notes beside each package in its cache where it came from.

**`support nexus status`** (the command `support:nexus`) says how the server is doing: licence, components and requests
against the limits of the edition (40,000 and 100,000 a day; above either it stores nothing new), the disk, and a file of each
repository, and the day the certificate ends. It is red when one of them is not well, and also when one could not be read. In a product it says what this machine gets from the address it was given.

What to know before using it:

- **It holds copies of public packages only, and no upstream gets a login.** Everybody in the network may read the declared
  repositories and see their upstream addresses, and Nexus cannot tell a public package from one that only an account may read. A login somebody sets
  in the web page is taken out by the next `deploy carrier`. Private images and packages are loaded from where they are, with the job's own token.
- **Docker Hub counts the whole network as one address**, 100 pulls in 6 hours without a login. A copy the server has does not count.
- **The database has a password of its own**, made at the first run and kept as a value of the stack in Portainer. A run that finds the
  database and no password says so and changes nothing.
- **No backup is needed.** After a loss run `deploy carrier` again and accept the licence again.
- **A newer Nexus** comes with a newer kernel. `deploy carrier` loads its image first, then stops the server and dumps the database into the
  volume `simplon-nexus-dumps`. When the new one cannot be started, the version before runs again. Once the new one has started, Nexus
  has no way back but that dump.
- **It needs the internet, also for itself.** After 30 days in which it could not report its usage it stores nothing new.
- A repository added with `repositories` is not checked with a file, because the kernel knows none.
- Not measured: everything behind the licence, and a server inside an unprivileged LXC.

### `deploy:` - which version a deployment is deploying

A deployment names its version, and it has three kinds of answer:

```text
./myctl.sh prod deploy up --version 1.4.0     this exact published version
./myctl.sh prod deploy up --version latest    the newest published version
./myctl.sh prod deploy up --version local     the current code base, built now
```

**Three values for three meanings**, rather than one value that sometimes means a lookup and sometimes a
build. `local` touches no registry at all - that is the point of it - while the other two resolve against
one, and a version the registry does not serve is refused *before* anything starts:

> ghcr.io/acme/demo-app does not serve '9.9.9' to this host, so nothing was deployed: the tag is not there,
> or the registry would not say because this host is not logged in to it (a private package answers both
> alike; `docker login ghcr.io` first). Published versions are what `latest` resolves against; `local`
> deploys the current code base without needing one

**`latest` is the registry's own `latest` tag** when the package has one, so a product whose CI moves
that tag decides what `latest` means. Without it, `latest` is the highest release version among the
package's tags (`1.4.0` or `v1.4.0`, compared by number, not by the order the registry lists them). With
neither, it is refused, and the message says both are missing and how many tags the package does list.

Asking for nothing is refused too. "Whatever is newest" is a choice somebody makes, and a deployment that
made it silently would be exactly the accident this section exists to remove.

**The section points at an entry you already have**, rather than naming a registry a second time:

```yaml
artifacts:
  app: { kind: image, registry: ghcr.io/acme, repository: demo-app, dockerfile: Dockerfile }

deploy:
  source: { artifacts: app }
```

Everything about *where* comes from that entry, so there is one place a registry is written down. An
entry that cannot serve as a deployment source says so by name - one that is a bare string rather than a
mapping, or that carries no `registry:` - and the message lists the keys it does carry, because the next
question is what to add.

**The section is also the binding** (si#435). `deploy:up` has an input port, `source`, and the loader binds
it from `deploy: source:`, so the plan rules see a deploy as they see every other consumer: an aggregate
that runs `deploy up` before the build of its image is refused at load. A `consumes:` on a `deploy:up`
task is refused, because it would state the same fact a second time:

> task 'deploy up' binds `consumes: source`, and command 'deploy:up' takes that port from `deploy: source:`,
> which already names what is deployed - name it there, once

A deploy asks for no test result. That question belongs to the test levels, which have not been built yet
(si#450).

{{< callout type="info" >}}
**One source, many targets.** `dev|test|uat|prod` choose where a deployment goes, not where the artefact
comes from. Build once, deploy often - and a promotion is only provable if the number that went to test
is the number that goes to prod.
{{< /callout >}}

### `generated:` - the files that must be what their command produces

A generated file you commit carries one fact twice: the source it comes from, and the bytes in the tree.
They drift, and the drift is visible only to somebody who regenerates - which is exactly the person who
was not going to.

```yaml
generated:
  completion: { path: deploy/completions/myctl.bash, by: support completion }
  reference:  { path: docs/site/content/with-what/commands.md, by: docs reference }
```

`./myctl.sh test generated` runs each `by:` and fails if the file it produced is not the file that was
committed, naming which one and what to run. `by:` is the command a person would type, without the
launcher.

{{< callout type="warning" >}}
**It regenerates into your working tree.** That is what makes the comparison real - generating into a
temporary directory would compare two files your own command never produced side by side. A CI checkout
is disposable; on your own machine, expect the files to be rewritten.
{{< /callout >}}

**A file git does not track is a failure, not a pass.** The obvious implementation of this gate is
`git diff --exit-code`, and over an untracked path that exits 0 - so the artefact that was never
committed at all, which is this mistake in its most complete form, would come back green. Each entry is
checked for being tracked before anything is regenerated.

**And a regeneration that fails is not freshness either.** A command that could not run leaves the file
exactly as it was, so the diff is empty. The gate reads the return code, because "regenerated, and it
matched" and "did not regenerate, and nothing changed" are two different things.

**An API contract is one of these, and that is the whole of the answer** (si#240). A product that exports
its OpenAPI document and commits it has a generated file like any other - so the export is a `build`
command the `spec` entry of the python and java toolchain profiles scaffolds, and the *checking* is this
section:

```yaml
generated:
  contract: { path: api/rest/openapi.json, by: build spec }
```

Nothing about that is REST-specific, and nothing about it is a language's. The question had been asked
twice in this family before it was answered once: a Python product wrote `git diff --exit-code` over its
contract and called it its CI staleness gate, and this kernel wrote a suite for its own shell completion.
Both are the same six lines - and the first of them is the version that passes green over a contract
nobody ever committed.

### `tracker:` - where a refused step becomes a ticket

`test:walk` puts a person through the product's `.feature` files one step at a time. When they refuse a
step, that refusal is a bug report somebody has to write - so the kernel writes it, and this section is
what it needs to know:

```yaml
tracker:
  kind: github                 # the only one implemented; the default
  repo: ""                     # "owner/name", or "" for the checkout's own remote
  labels: ["bug"]
  title: "Acceptance refused: {scenario} ({version})"
  preamble: >
    A person walked the acceptance scenarios and refused this step. The verdict is a
    human judgement rather than a measurement.
```

**`title:` is the one key with no default**, on purpose: a kernel-invented title is the first thing a
maintainer reads and the last thing the kernel should be guessing. It may name `product`, `version`,
`revision`, `address`, `feature`, `scenario`, `step`, `step_number` and `step_total`; a field that is not
on that list is answered with the list.

**`preamble:` is the product's own wording**, put above the evidence the kernel writes underneath - the
step, the version, the revision, who walked it, when, and what they said.

A second walk that refuses the same step again **does not open a second ticket**. Each one carries a
`simplon-walk-id:` line in visible prose, and the search for it is what makes the walk idempotent - the
line is prose rather than an HTML comment so the person reading the ticket can see why, too.

{{< callout type="info" >}}
**Nothing here ever costs a refusal.** A section that is missing, incomplete or wrong - no `title:`, a
`kind:` this simplon cannot reach, a manifest that will not parse - is said out loud and names what it
wanted, and then the walk carries on: the refusals stay in the record and the run is still red. That is
why none of it raises. The sitting has a person's afternoon behind it, and a manifest typo must not throw
it away.
{{< /callout >}}

## From YAML to a firn model

`support model migrate` (si#1219) replaces `<product>.yaml` with `src/firn/delivery/<product>.firn`. It runs firn on the
new model first and compares: the same document, the same order of commands, artifacts and every list, the same loaded
manifest, and as many comments as before. Then it writes the model and removes the YAML. Where the two differ it names
the first difference and writes nothing. Commit the model, the `firn.toml` beside it and the removal.

```firn
package product.myctl
import simplon.manifest.*
import simplon.pipeline.*
import simplon.vocabulary.*

myctl typeOf Product {
  ci build typeOf Group {
    run wheel typeOf Task {
      command = pack
      output directory typeOf Binding {
        artifact = dist
      }
    }
    plan all typeOf AggregateTask {
      help = "Build everything"
      depends_on = wheel
    }
  }
  commands pack typeOf ProductCommand {
    body = "myctl.build:pack"
    help = "Pack the files"
    output directory typeOf Port {
      accepts = Directory
    }
  }
  artifacts dist typeOf Directory {
    path = "build/dist"
  }
  data theme typeOf ProductData {
    entry colour typeOf Value {
      text = "blue"
    }
    entry sizes typeOf Value {
      texts = "s", "m"
    }
  }
}
```

**Short names** (si#1363). An `import` takes over what one of the kernel's packages holds: `manifest`, `pipeline`,
`vocabulary` and `catalogue`, whose names are the catalogue's commands (`build:site` is `build_site`). What the product
declares itself needs no import. The migration writes the imports the model needs and every name as short as it can be.
`firn fmt` keeps it so. It also writes the class where it may be left out: `run wheel {` becomes `run wheel typeOf
Task {`. Three things to know:

- The nearest thing of a name wins. Inside a task `wheel` the command `wheel` is `myctl.wheel`.
- `Deploy` stands in two of the packages and is written in full, `simplon.manifest.Deploy`.
- firn warns about an import nothing needs (W011) and about a name something else in reach has too (W012); `firn fmt`
  settles the second.

A model in full names works as before. To make one short, add the `import` lines and run `firn fmt`. That takes firn
v0.30.0 or later, in `firn.pin` where the product has one, and as the `image:` of its own commands that run `fmt`
(`support:firn-fmt`, `test:model-format`). A firn before it reads a model with imports, but its `fmt` takes them away and
writes full names, and so its check is red on a short model.

| in the YAML | in the model |
|---|---|
| a group under `ci:` or `cd:`, and `support:` | `ci build { ... }`, `cd deploy { ... }`, `support support { ... }`; a group below it is a `group` |
| a command with a `command:` | `run`; one that only plans others is a `plan`, and one that also `produces:` is a `bundle` |
| `produces:` and `consumes:` | `output` and `input`, named after the port |
| an artifact's `kind:` | its class: `kind: test-result` is `artifacts checked typeOf TestResult { ... }` |
| an artifact's other keys | `path = "build/dist"`; a list is `platforms = "linux/amd64", "linux/arm64"`, and a mapping one block per key, `build_args VERSION { text = "3" }` |
| `accepts:` on a command's port | the kind's class, `accepts = Directory` |
| `depends_on:` | references to the commands; the bare word is written while it names one command, else the path |
| a section the kernel reads | the section's own name, `suites { ... }` |
| a section only the product reads | `data <name> { ... }` |
| a key the metamodel has no property for | `entry <name> { ... }` |
| a name firn cannot spell, or one used twice under one owner | any free name, with `key = "the/name"` |

An `entry` and a `data` section hold one value: `text`, `number`, `flag`, `texts` (a list of texts), `item` (a list of
anything), `entry` (a mapping) or `empty` (`map`, `list` or `null`). Two of them in one place are an error that names the
place.

**What firn refuses itself** (si#647), with the file and the line: a key an artifact's kind does not have, a value of
another shape than the key takes (a text where a list or a mapping stands; a number is taken as text), a kind that does
not exist, an artifact without one, and a port of a catalogue or product command bound to an artifact of a kind it does not
accept. An `entry` on an artifact is not held to the kind's keys: the kernel refuses it when it loads the manifest.

**Comments are carried**, each above the entry it stood at; one behind a value moves above it. The migration lists the
paragraphs that are still the text of `simplon init`, which describe the YAML: delete them by hand if they no longer
help. Anchors are written out, because firn has none.

**The commands that write a manifest** (si#1346): `support toolchain <language>` does not edit a model. It prints the
lines to add, as firn, and is red with the model's name; where nothing is missing it is green. `simplon init --force`
writes what is missing beside a model and no `<product>.yaml`, and renders the launchers from the model. `simplon init`
for a new product writes YAML.

## The flat form, and how to leave it

You may meet an older spelling, in a manifest that predates the tree: a body written straight onto a
task, and catalogue commands placed through an `import:` section plus a coordinate-keyed `tasks:` entry.

```yaml
groups:
  build:
    wheel: { impl: "orchestrator.cli:build_wheel", help: "Build the wheel." }

import:
  delivery: [docs]

tasks:
  docs:reference:
    group: build
```

**That form was abolished in 0.4.0.** A manifest written that way no longer loads, and the loader says
so by name rather than letting it die further down as a missing key on some node. Since si#344 it says so
last: the missing `words: 2` and the `groups:` key are refused first, with `simplon manifest migrate` as the way out, and the
migration swaps the words and moves each group under `ci:`, `cd:` or `support:` without reading what it holds - so the flat
groups are still flat afterwards, and this is the refusal that names them there:

```
this manifest is written in the flat command form, which no longer loads: the form was abolished in
0.4.0 and this kernel is past it.

What says so here: group(s) 'build' name commands directly, with `impl:` on them; task(s)
'docs:reference' are keyed by a platform coordinate; an `import:` section makes catalogue coordinates
available.

What it becomes:
  - a task is an INSTANCE of a command: declare the body once under `commands:` and let the task point
    at it with `command:`, under `ci: build: tasks:` (or the phase it belongs to), `cd: deploy:
    tasks:` or `support: tasks:`
  - a catalogue command keeps its body in the kernel - the task names the coordinate
    (`command: "<namespace>:<name>"`) and copies nothing
  - the catalogue's own commands arrive by merging its tree, so `import:` has nothing left to do -
    delete the section

This migration is documented at
  https://marcozwyssig.github.io/simplon/how/manifest/#the-flat-form-and-how-to-leave-it
and the shape it leads to at
  https://marcozwyssig.github.io/simplon/how/manifest/

Nothing here rewrites the file for you: the sections have to be edited by hand, which is also the only
way your comments survive the move.
```

The manifest above becomes:

```yaml
commands:
  wheel: { impl: "orchestrator.cli:build_wheel", help: "Build the wheel." }

ci:
  build:
    tasks:
      wheel: { command: "wheel" }
      reference: { command: "build:cli-reference" }
```

*(Until 0.11.0 the refusal also printed that block for you, rendered from your own manifest. The
renderer went in si#85: no manifest that installs this kernel had been on the flat form since 0.4.0, so
it was some 250 lines describing the manifest's shape a second time, where nobody reading was left to
notice it drifting - and si#56 had just found a property of it that was mis-documented from the day it
was written. This page is the source that is maintained.)*

Seven things to know while you convert:

- **An aggregate crosses unchanged.** A task with `depends_on:` and no `impl:` was never a body, so
  there is nothing to move out of it.
- **A shared body becomes one command.** Two tasks that spelled out the same `impl:` are one template
  with two placements - which is the point of the form. Do not carry the duplication across.
- **A name collision needs two command names.** `build build` and `deploy build` are two different bodies
  under one command name. That is legal in the tree and impossible in one flat `commands:` block, so one of
  the two bodies has to be declared under a different command name; the tasks keep the names they had.
- **A name the catalogue places needs `override: true`.** `support install` is your body under a name
  the platform already uses, so the merge demands you say you mean it. Where your placement names the
  platform's *own* body, it is a refinement and needs no key.
- **A `commands:` entry with `group:` keeps its body and loses the key.** Its body is already where the
  tree form wants it; what makes it flat is that it places its own task. Delete `group:`, and add the
  task under its group's `tasks:` - in `ci:`, `cd:` or `support:` - pointing at the command with
  `command:`. Leaving the key behind is
  the one case where a manifest fixed by eye is refused a second time.
- **A coordinate-shaped name with its own `impl:` is *your* body, not the platform's.** `build:site:` with
  no `impl:` names the kernel's command and copies nothing; `build:site:` carrying an `impl:` was never a
  placement of the platform's body at all - it is yours under a name that looks like theirs. Keep the
  `impl:`, rename the command to a bare name, and point the task at that.
- **Your comments are yours to carry.** Nothing rewrites the file for you any more, which is the one
  respect in which this is easier than it was: a generated block was correct YAML carrying none of the
  reasoning the file it replaced carried, and a consumer whose manifest held forty lines of it kept them
  only because somebody looked.

What no conversion can fix is an old manifest that says something the tree form does not allow at all -
a group the platform's tree does not declare, a coordinate placed outside the group its namespace names,
a name that is an aggregate for you and a task-backed command in the catalogue. Those are refusals of
your manifest rather than of its spelling, and each names its own way out.

What you lose is the `import:` section, and you lose nothing with it: the catalogue's own commands
arrive by merging its tree, and any other coordinate is named directly by the command that wants it.
