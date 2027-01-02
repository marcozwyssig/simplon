---
title: "Test levels"
weight: 3
aliases:
  - "/building/test-levels/"
---

## Look it up

Every test says two things about itself: its **level**, what it looks at (one unit, one component, the whole system), and
its **type**, which quality it looks for. [Level and type](#level-and-type) has the words. A **suite** is one entry under
`suites: runs:`, and the rest of this chapter is what the keys in it mean.

| key | on a suite | what it decides |
|---|---|---|
| `name` | required | the suite's name, and what `with: { name: ... }` pins on the command |
| `level`, `type` | required, unless the task that runs it says them | [what kind of test it is](#level-and-type) |
| `suite` | one of three | a pytest directory the kernel runs itself |
| `impl` | one of three | [an opaque body](#an-impl-suite-is-opaque-and-says-so): your runner, your verdict |
| `command` | one of three | [a command in your own tree](#a-suite-may-name-a-command-in-your-own-tree) |
| `junit` | optional | where the runner left its JUnit XML, [relative to `reports`](#where-your-runner-put-its-results) |
| `results` | optional | [`clear` or `append`](#order-and-who-clears) - who empties the allure archive |
| `args` | optional | whether the suite forwards the caller's trailing arguments |
| `preamble` | optional | [a callable run before the suite](#hooks-precondition-preamble-and-the-one-rule-that-governs-them) |
| `announce` | optional | the line printed when the level starts |

Beside `runs:` the section takes `reports:` (where the whole report tree lives, default
`tests/reports`), `filtered_results:` (default `allure-results-filtered`, see [Exploratory runs are
quarantined](#exploratory-runs-are-quarantined)), `precondition:`, `report:` and `logs:` - the directory a
run leaves its logs in (netctl's `test/reports/logs`), which a derived gate's report upload archives with
the report (si#1114). The kernel writes no logs itself yet, so the product that does says where. In
a lab with several levels each one's results are [uploaded as it finishes](../../how/manifest/), before the
next one starts (si#1279), and with `logs_command:` - the command that writes the logs, `test collect-logs` - so are
the logs up to there (si#1324).

Three questions this chapter answers, if one of them is yours:

- *How do I attach a runner that is not pytest?* [`suite:` against `impl:`](#suite-against-impl---and-this-is-how-you-attach-gradle).
- *Why does my level report green when nothing ran?* [When a level does not exist](#when-a-level-does-not-exist).
- *What do I have to write to add one?* [Checklist for adding a suite](#checklist-for-adding-a-suite).

---

A suite is a task that instantiates a command - the [same model as everywhere
else](../../how/task-and-command/) - and the command is `test:suite`. What makes the test half of the loop worth its
own chapter is that one body backs *every* level a product has, and the differences between the levels
are data in a manifest section rather than code.

```yaml
ci:
  test:
    tasks:
      price:           { command: "test:suite", level: unit, type: functional, help: "The price rules, without the rest." }
      shop-system:     { command: "test:suite", level: system, type: functional, help: "The shop in the lab." }
      shop-acceptance: { command: "test:suite", level: acceptance, type: functional, help: "The journeys of a customer." }
      all:             { command: "test:accept", help: "Every suite in order, then the report." }
```

Four tasks, two commands. Which directory or runner each one has comes from the `suites:` section, where the entry has the
task's name (`with: { name: ... }` names another one).

## Level and type

**Every test says both**, and a manifest with a test that lacks one is refused, with every such test in one message
(si#450). A run's report is grouped by them, and before, a test without a known level was missing from it.

| `level:` | what the test looks at | example of a test object |
|---|---|---|
| `unit` | one building block of the code | `price` |
| `component` | one component of the product | `backend` |
| `integration` | components that work together | `backend-database` |
| `system` | all components together, which is the product | `shop` |
| `acceptance` | the same system as its customer sees it | `shop` |

| `type:` | what it looks for |
|---|---|
| `functional` | it does what it should |
| `performance-efficiency`, `compatibility`, `usability`, `reliability`, `security`, `maintainability`, `portability`, `safety` | the quality characteristic of ISO/IEC 25010:2023 |

```yaml
ci:
  test:
    tasks:
      backend:  { command: "test:suite", level: component, type: functional }
      types:    { command: "test:typecheck-python" }              # unit and maintainability, which the command says itself
      image:    { command: "test:image" }                         # component and functional: one of several images
      package:  { command: "test:wheel", level: system }          # functional; this package is the whole product
      smoke:    { command: smoke, level: system, type: [functional, reliability] }
```

- **One word or a list.** A test with several stands under each of them in the report and is counted once.
- **Write only what the command does not say.** Most `test:` commands of the catalogue know both, and
  [the coordinates page](../coordinates/) shows which. A key on the task wins over the command's.
- **A check of one package, image or file is `component`**, unless the task says otherwise: where that package is the whole
  product, write `level: system`. The command cannot know which it is, and most products ship more than one.
- **On a task or on the suite it runs**, not on both. A command of your own under `commands:` can say them for every task
  that runs it.
- **A static check has a level too**: that of what it reads. One source, model or document by itself is `unit`; things that
  have to agree, such as a generated file and its source, are `integration`.
- **What is a test:** every task in the group `test`, every task that runs a `test:` command elsewhere, the task `build unit`,
  where `support toolchain` puts the tests of C++, .NET, Java and Python, and any other task that says a level or a type. `test:report`, `test:accept`, `test:failures`, `test:layout`, the command `suites: logs_command:`
  names and a task that only plans others are none.

**A task's name says what is tested, the test object**: `backend`, `image`, `price`. The kernel reads neither level nor type
from a name. Where one object is tested at two levels, call the tasks `shop-system` and `shop-acceptance`. That is a
convention: nothing checks it.

`support manifest migrate` writes the level where a name of before said it (`system`, `acceptance-ui`), and lists the tests
a person has to describe, as lines to paste with the words to choose from. It also names the tasks that got `component` because
nobody said otherwise.

### Where the tests of a level live

| level | directory |
|---|---|
| `unit`, `component` | beside the component: `src/<technology>/<component>/tests`, or where its build tool wants them (`src/test/java`) |
| `integration`, `system`, `acceptance` | `tests/<level>` at the root |

The first two are read by whoever changes that component, and move with it. The others look at more than one, so no source
directory owns them. `support layout` reports a directory it does not know and refuses nothing.

What a move of a Python suite below `src/` costs: setuptools' `packages.find` treats the directory as a package, and the
first wheel after it shipped `tests` as a **top-level package**, on every consumer's import path. Exclude it in
`pyproject.toml`, and in mypy's configuration if the tests are not type-checked.

## The `suites:` section

```yaml
suites:
  reports: "test/reports"
  precondition: "orchestrator.health:cluster_ready"

  runs:
    - name: "price"
      suite: "test/unit/python"
      junit: "junit-unit.xml"
      results: "clear"
    - name: "shop-system"
      suite: "test/system/python"
      junit: "junit-system.xml"
      results: "append"
      args: true
      preamble: "orchestrator.lab:ready"
      announce: "system suite: the dataplane suite against the running lab"
    - name: "shop-acceptance"
      impl: "orchestrator.journeys:run"

  report:
    merge: ["a/build/allure-results", "b/build/allure-results"]
    parent_suite: "Unit"
```

Every one of those keys is validated when the section is read, loudly and with the offending key named,
rather than surfacing minutes later as a pytest run against a path that does not exist. A missing section
is itself the first error:

> sample.yaml: the 'suites' section is missing or is not a mapping

`reports` is where the whole report tree lives. It may be declared and otherwise defaults to
`tests/reports` - beside the suite rather than under the product root, because the outputs of a test run
belong with the tests and a root directory called `reports/` says nothing about what produced it. The
example above declares it anyway, which is what a product whose outputs belong elsewhere does; an EMPTY
`reports:` is refused rather than read as a request for the default. `filtered_results` may be declared
and otherwise defaults to `allure-results-filtered`; what it is for is
[further down](#exploratory-runs-are-quarantined).

## `suite:` against `impl:` - and this is how you attach Gradle

Every suite declares **exactly one** of three keys, and the choice is the whole answer to "how do I run
something that is not pytest".

| | `suite:` | `impl:` | `command:` |
|---|---|---|---|
| what it names | a pytest root, relative to the product | a `module:function` the kernel calls | a command in your own tree, as you type it |
| who owns the argv | the kernel | you | your manifest, once, in that command |
| what the kernel does | makes the level's venv, clears or appends the shared results, runs pytest with the allure and junit flags, streams it | calls it, takes its return value as the exit code, and nothing else | runs it the way the CLI runs it - its `command:`'s body with its own `with:` pinned - and takes the exit code, and nothing else |

A pytest suite is the case where the kernel knows the runner. It builds the argv itself -
`<python> -m pytest --alluredir=<results> --junit-xml=<junit> <extra>` - runs it with the level's own
directory as the working directory so that its `conftest.py` loads, and writes into the shared results
tree that the report step later merges and renders.

**That runner is the kernel's own pytest, in a venv on the host** (a `test:suite` with `paths:` is the one that runs in
[simplon's image](../phases/#test)), which is the one thing to know before
reaching for `suite:` for a level you want in a container. A containerised suite cannot be a `suite:`
suite at all; it is a `command:` suite, and the section below is what that looks like. The host venv is
built by the kernel and needs a `python3` that can create one - the suite says so by name when there is
none, and names the container route in the same breath.

An `impl:` suite is the case where it does not, and that is the seam a Gradle build, an npm suite, a
browser journey runner or a homegrown harness comes in through. **You do not teach the kernel Gradle.**
You write an ordinary command body that shells out to it and returns its exit code, and you declare a suite
that names that body:

```python
from simplon.manifest import context
from simplon.kernel.run import run


def integration() -> int:
    """Run the JVM integration suite through the project's Gradle wrapper."""
    root = context.current().root
    return run(["./gradlew", "--no-daemon", "integrationTest"], capture=False, cwd=str(root)).rc
```

```yaml
runs:
  - name: "integration"
    impl: "orchestrator.jvm:integration"
```

The kernel sequences that level with the others, honours the section-level precondition ahead of it, and
folds its return code into the run's verdict. What it does not do is pretend to understand it.

Declaring two of them, or none, is refused rather than guessed at:

> sample.yaml: 'suites.runs[0]' ('unit'): declare exactly one of 'suite' (a pytest root), 'impl' (a
> product-owned runner) or 'command' (a command in this product's own tree), not several and not none

### A suite may name a command in your own tree

`impl:` asks for a Python body, and a product whose test runner is a containerised toolchain has none to
offer. `ctest`, `dotnet test` and `gradle test` reach it through `toolchain:run`, which makes them
**commands**: declared once in the manifest with the image, the argv and the caches pinned, and typed as
`./cppdemo.sh build unit`. A suite names that command
([simplon#106](https://github.com/marcozwyssig/simplon/issues/106)):

```yaml
runs:
  - name: "unit"
    command: "build unit"          # what a person types, and what the suite reports on
    preamble: "build compile"      # the build that has to succeed first
    results: "clear"
```

The kernel resolves it the way the CLI does - the body the command's `command:` names, called with that
command's own `with:` pinned - so the image and the argv are stated **once** and the verdict is about the
command a person actually runs. Nothing is copied into the `suites:` section, so there is nothing there
to drift.

**And `preamble:` is why this is a suite kind rather than a convenience.** Measured on a C++ product:

```text
$ ./cppdemo.sh build compile        # a deliberate type error
error: cannot initialize a variable of type 'int' with an lvalue of type 'const char *'
rc 2
$ ./cppdemo.sh build unit           # ctest, over the binaries the failed compile did not replace
100% tests passed, 0 tests failed out of 3
rc 0
```

Three passing tests reported for a product that does not compile, and nothing could see the pair, because
neither half was a suite. Named as a suite's setup, the build runs first and a non-zero return code ends
the level **before the test command runs at all**:

> unit: setup failed (preamble 'build compile', rc 2) - 'build compile' failed, so 'build unit' never
> ran - which is what naming it here is for: a test command over the artefacts a failed build left
> standing reports the last good result and calls it green

That is the rule a pytest suite's preamble has always had, and it is the true sentence here too: the tests
did not run, so the run has learned nothing about the product. A suite's `precondition:` names a command
on a command suite as well - a product with no Python in it must not have to write a Python body in order
to reach a hook.

**The rc a command suite folds into its verdict is the container's own, and the tools disagree about it.**
The kernel interprets nothing, so what reaches the verdict is whatever the tool chose: a failing `ctest`
run exits **8**, `dotnet format --verify-no-changes` exits **2** on a formatting fault, `gradle test` and
`mypy` exit 1. Non-zero is the whole rule; anything comparing to `1` reads two of those four as a pass.

What is refused, and only when the suite actually runs, because deciding it needs the parsed manifest:

> 'suites.runs.unit.command': 'build ctest' is not a command in this product's tree (declared: build
> compile, build unit)

> 'suites.runs.unit.command': 'build all' plans other commands and runs no body of its own, so there is
> no single rc for a suite to report - name one of the commands it plans

> 'suites.runs.unit.command': 'build unit' pins imag with `with:`, which
> simplon.tasks.toolchain_run:ToolchainRun does not take (it takes: argv, caches, cwd, env, extra,
> image, inputs, mounts, network, prepare, toolchain, tools, workdir)

That last one is the calling convention in a refusal, and it is the one `simplon.cli._bound` already
makes: a suite runs a command with what the manifest pinned and nothing else, so a `with:` key naming no
parameter is refused by name rather than arriving as a `TypeError` three frames down. A parameter the
body *requires* and no `with:` key pins is refused the same way, pointing at the block to edit -
`toolchain:run` has none, because every one of its parameters carries a default, so what a command with
neither `toolchain:` nor `image:` gets instead is the toolchain's own diagnosis:

> build unit: no `toolchain:` and no `image:` - a toolchain command names the kernel's toolchain it runs in (cpp, dotnet, java,
> node, python), or an image

**Read the first two words.** The message names the command a person types, not the coordinate behind
it, and that is what the suite hands the body: a `toolchain:run` command reads exactly one thing off a CLI
context, the path of the command it is running, and a suite knows that from the manifest. It hands over
that and nothing else ([simplon#136](https://github.com/marcozwyssig/simplon/issues/136)). A body
reaching for the rest of a Click context - `args`, `params`, `obj` - is asking a suite for a command line,
and a suite has none, so it is told so by name instead of being handed an invented empty one.

**The one command a suite may never name is the one that runs the suites:**

> 'suites.runs.unit.command': 'test accept' is the command that RUNS the suites, so a suite naming it
> would run itself until the interpreter stopped it - name the command whose rc this level is about
> instead

Until si#136 that loop was closed only as a side effect - `test:suite`'s body takes a CLI context, and
every context-taking body was refused - which also meant the kind could not reach `toolchain:run` at all,
and the case both the [C++](../../what/case-cpp/) and the [.NET](../../what/case-dotnet/) chapters rest
on did not run. The refusal now says what it is about.

### A containerised level names the network it is on

The suite kind above is also how a level runs **in a container**: a `command:` suite naming a
`toolchain:run` command, with [`results_from:`](#where-your-runner-put-its-results) harvesting what the
container wrote into the run's archive. It needs nothing of the kernel that is not already here, and
si#197 drove a Gherkin acceptance suite through it with every scenario and step intact in the report.

One key decides whether such a level can rule on anything, and leaving it out is not neutral:

```yaml
      unit:
        command: "toolchain:run"
        with:
          image: "python:3.12"
          workdir: /src
          network: none          # this level reaches nothing, and says so
          argv: ["python", "-m", "pytest", "-q"]
```

Without it the container joins docker's default bridge, where a name that is not there **still
resolves**. Measured on an acceptance scenario reaching a service by name with no `network:` declared:
the name went to the host's upstream resolver, came back as `185.199.109.153` (GitHub Pages), and the
page answered `404` - so the level reported a defect in a product it had never touched. The 404 made
that a false red. **A 200 would have made it a false green**, which is the defect this whole page exists
against, arriving through DNS.

So name it. `none` for a level that reaches nothing - `python -m pytest` and `python -m mypy` over a
mounted tree were both measured green with no network at all - and the network your target is actually
on for a level that reaches a deployed product. The scaffolded python profile pins `none` on `unit` and
`analyse` for that reason, and leaves `deps` alone, because installing from an index is the one thing
that needs the wire.

### An `impl:` suite is opaque, and says so

Because the kernel only calls an `impl:` suite's runner for the return code, three keys make no sense on
one, and declaring them **fails** rather than being quietly dropped:

> sample.yaml: 'suites.runs[2]' ('shop-acceptance'): an 'impl' suite cannot declare 'junit', 'args' - the
> kernel only calls its runner for the rc

A `command:` suite is opaque in the same way and shares two of those three. `preamble` is the key that
parts them: inert on an `impl:` suite, and the point of the kind on a `command:` one.

`results` used to be on that list, and taking it off is worth the sentence. The argument for refusing it
was real: an `impl:` suite carrying `results: clear` satisfied the "exactly one suite clears" rule below
while **nothing ever actually cleared**, because the clear hung on the pytest branch and an `impl:` suite
returns before it. A key accepted and inert is worse than one refused.

But the repair was on the wrong side. The clear could hang on nothing else, so a product whose only test
runner is its own could write no loadable `suites:` section at all - measured on a Java product with no
Python in it: both spellings refused, no report, and the way out was to ship a pytest suite holding
`assert True` purely to own the directory, at 29 MB of suite venv and an archive that counted four tests
where the product has three. So the inert half was fixed instead: an `impl:` suite honours the clear now,
and declaring it says exactly what it does - **this suite opens the run, and the run's results directory
starts empty**.

It still writes nothing into that directory. That is a different statement, and it stays pinned: a fix
that let the kernel invent a result for a runner it cannot see would have moved this defect rather than
removed it.

If your non-pytest runner produces results of its own - allure's or anything allure reads - name the
directory it wrote them into on the suite, with `results_from:`. That is the next section.

### Where your runner put its results

A suite may name the directory its own runner wrote results into
([simplon#133](https://github.com/marcozwyssig/simplon/issues/133)):

```yaml
runs:
  - name: "unit"
    command: "build unit"                # or impl:, or suite:
    results_from: "build/test-results"   # where THIS level's runner wrote
    results: "clear"
```

After the runner has run, the kernel merges that directory into this run's Allure results and renders it
with everything else. Nothing about the merge is new - `simplon.tasks.allure.merge_results` has been
technology-agnostic since it was written, and a product reached it by writing a command body in Python that
called it. **That was the gap: the capability was real, undeclared, and reachable only by writing the
Python the manifest exists to avoid.**

`results` and `results_from` are two different statements and it is worth reading them together once.
`results: clear` says *whose run this directory belongs to*; `results_from:` says *where this level's
results came from*. The first is about ownership, the second about a source, and a suite commonly carries
both.

**It is legal on every kind**, for the reason `results:` is: the mechanism does not vary - a directory is
merged and the contribution is checked - so there is nothing to refuse on one kind and allow on another.
A pytest suite rarely wants it, because the kernel already points `--alluredir` at the shared results
directory, but rarely wanting something is not the same as being unable to say it.

**What the report reads, measured rather than assumed.** Raw Allure `*-result.json`, JUnit XML and a
`dotnet test` TRX file all render out of ONE results directory, with no conversion and no second
directory. Driven on 2026-09-09 against the kernel's pinned `allure-docker-service:2.44.0`: two results
from `pytest --alluredir`, three from `ctest --output-junit` and one from `dotnet test --logger trx`,
merged together, rendered as `total: 6` across three suites. The image ships a `junit-xml`, an `xunit-xml`
and a `trx` plugin beside the Allure reader.

Two details from the same measurement, because they change what you should expect:

- **ctest names its suite `(empty)`.** `ctest --output-junit` writes `<testsuite name="(empty)">`, so its
  cases would arrive under a suite of that name. The [one report](#one-report-per-run) writes the level there instead, in
  its own copy; `parent_suite:` acts on Allure raw results only ([what the merge will not do to your
  files](#what-the-merge-reports-and-what-it-will-not-do-to-your-files));
- **the .NET SDK image ships a TRX logger and no JUnit one.**
  `dotnet test --logger "trx;LogFileName=results.trx"` needs no `PackageReference` at all; `--logger
  junit` answers `Could not find a test logger with AssemblyQualifiedName, URI or FriendlyName 'junit'`
  and exits 1. So a .NET level reaches the report through TRX, or through a `JunitXml.TestLogger`
  reference it adds itself.

#### A level that contributed nothing is red

This is the half the key exists for. **An Allure report rendered with a level missing looks exactly like
one where the level passed**, so a suite that declared where its results land and produced none of them is
red, whatever its runner's exit code says:

> unit: failed (rc 1) - 'build/test-results' contributed no results to this run (nothing merged: 0 of 1
> declared source dirs present, missing: …/build/test-results) - and an Allure report rendered with a
> level missing looks exactly like one where that level passed, which is why an exit code of 0 is not
> enough here

The commonest way to meet it is not a broken runner.
`ctest --test-dir build --output-on-failure` prints `100% tests passed, 0 tests failed out of 3`
and writes **no results file**: declare `results_from:` without adding `--output-junit` to the command and
you get exactly the line above. That pair is driven in `src/python/tests/test_suites_results_from_e2e.py`, with the
archive read back out of its own embedded data.

**And a file arriving is not the same as a level having run.** `ctest -L <a label nothing carries>`
exits **0**, prints `No tests were found!!!` and - asked for `--output-junit` - writes a perfectly
well-formed file with `tests="0"` in it. `dotnet test --filter` over a filter that matches nothing does
the same. A check that counted files would be green over that, so the kernel counts **test cases**:

> unit: failed (rc 1) - 'build/test-results' contributed no results to this run (merged 1 file from 1 of
> 1 declared source dirs: 1 copied unchanged, carrying no parentSuite; not one of the 1 file merged holds
> a test case - a runner whose selection matched nothing writes exactly this and exits 0) - …

It counts them in the shapes it demonstrably meets - the JUnit family, xunit's own XML, and TRX - and **a
format it cannot read counts as a contribution**. Allure reads more formats than this kernel knows about,
and calling a level empty because the kernel could not parse its evidence would be a false red invented
by the checker, which is the same defect pointing the other way.

**And the results have to be this run's.** Nothing on the kernel's side of the seam ever empties a
product's own results directory, so the merge is given the instant the suite's runner started and leaves
anything older where it is - si#70's rule, at suite scope. A runner that wrote nothing therefore does not
quietly contribute last week's results, and the line says which case it is:

> unit: failed (rc 1) - 'build/test-results' contributed no results to this run (nothing merged: 1 of 1
> declared source dirs present; 1 file older than this run left behind, as it is the previous run's
> (…/build/test-results/ctest.xml)) - …

Nothing is harvested for a suite that never ran its body - a failed `precondition`, a failed `preamble`, or
a runner that dropped the setup marker. In all three the run learned nothing about the product, and
merging whatever was lying in the directory would invent evidence.

`report.merge` is unchanged and still there: it is the section-level list of directories **other steps**
wrote, merged at the end. A directory a suite names in `results_from:` does not need repeating in it.

**And neither key may name the results directory itself.** `results_from:` means *where your runner
wrote*, not *where the results end up*, and pointing either key at the kernel's own results directory used
to end the step in a `shutil` traceback about copying a file onto itself. It is now refused by name, and a
suite that named it is red rather than green - because those files are already at the destination, so
nothing travelled and none of them is evidence this level produced:

> unit: failed (rc 1) - 'tests/reports/allure-results' contributed no results to this run (nothing
> merged: 0 of 1 declared source dirs present; 1 declared source dir is the destination itself and was not
> merged (…/tests/reports/allure-results) - those files are already at the destination, so nothing
> travelled and none of them counts as this merge's evidence. Name the directory the runner writes into,
> or drop the key) - …

### What the kernel says about your runner, and what only you can say

Opacity cuts both ways, and the second way is the one that produced a bug. Because the kernel sees a
return code and nothing else, a red `impl:` suite reports **the return code and says so**:

> unit: failed (rc 1) - the product's own runner returned this rc; the kernel did not run a suite here
> and cannot say whether one ran at all

It used to borrow the sentence written for a pytest suite - *the suite ran and reported failures* - and
that sentence was measured against a Gradle build with a deliberate compiler error
([simplon#65](https://github.com/marcozwyssig/simplon/issues/65)): nothing compiled, no test executed, no
JUnit XML was written, and the log line, the stamp and the archive's Environment widget all said the suite
had run and reported failures. *Not knowing* is a thing a record may say. It is not a licence to say
something else.

**Which leaves the half only you have.** From out there a compiler error and a failing assertion are the
same `rc 1`; from inside your runner they are not. So the setup marker is open to an `impl:` suite exactly
as it is to a pytest suite ([simplon#59](https://github.com/marcozwyssig/simplon/issues/59)): the kernel
puts a path in `SIMPLON_SETUP_FAILED` before it calls you, and a file written there names the stage that
broke. Write it only when you *know*, and the suite reports `setup-failed` with your word in it:

```python
import os
from simplon.tasks.testrun import SETUP_MARKER_ENV


def integration() -> int:
    """Run the JVM integration suite, and say when the build never reached it."""
    root = context.current().root
    results = root / "build" / "junit-xml"
    shutil.rmtree(results, ignore_errors=True)          # this run's evidence, not the last run's
    rc = run(["./gradlew", "--no-daemon", "integrationTest"], capture=False, cwd=str(root)).rc
    if rc != 0 and not list(results.glob("TEST-*.xml")):
        # gradle stopped before :test - a statement about this lab, not about the product
        with open(os.environ[SETUP_MARKER_ENV], "w", encoding="utf-8") as fh:
            fh.write("gradle build (:test never ran)\n")
    return rc
```

> unit: setup failed (gradle build (:test never ran), rc 1) - the suite never ran, so this says nothing
> about the product

The claim wins over your return code, including over a green one: a runner that reports a broken setup
and still returns `0` is a runner whose green means nothing. And a runner that writes nothing gets
`passed` or `failed` and **no invented stage** - the kernel does not guess a setup failure out of a
non-zero number, because a guessed one is the same false statement pointing the other way.

### The variable is a path, and it is always set

`SIMPLON_SETUP_FAILED` is exported before **every** suite the kernel calls, red or green, and removed
again afterwards. Its presence therefore says nothing: `[ -n "$SIMPLON_SETUP_FAILED" ]` is true on every
run of every suite, and a runner that reads it as a flag has read a question as an answer. What carries
the claim is the **file**. The kernel deletes it on the way in - so a marker left by an earlier run can
never be read as this one's verdict - and only a runner that writes it has said anything at all.

The name is the one part of this seam that reads like a boolean while holding a slot to write into. It
stays as it is: it is in a released version and on this page, and a rename would break a documented seam
to buy what this paragraph buys. **Write the file; do not test the variable.**

Which also means your runner need not be Python. The variable is inherited by whatever the suite spawns,
so a shell or a Gradle wrapper says the same thing the same way:

```bash
./gradlew --no-daemon integrationTest
rc=$?
if [ "$rc" -ne 0 ] && ! ls build/junit-xml/TEST-*.xml >/dev/null 2>&1; then
    printf 'gradle build (:test never ran)\n' > "$SIMPLON_SETUP_FAILED"
fi
exit "$rc"
```

**And a suite that writes nothing stays silent - the kernel does not offer this seam at run time.** The
sentence a red `impl:` suite prints already says what the kernel does not know; appending *and here is
how you could tell me* would put an advertisement in the log line, the stamp and the archive's
Environment widget, on every red run, for a reader who is usually a CI system. The place to find this is
a page, and this is the page.

## Order, and who clears

The `runs:` list is a list because **order is meaning**: the suites run in the order they are declared,
and that is the only place the order is stated.

Exactly one of them clears the shared results directory; the rest append into it. That is the whole of
the clear-versus-append rule, and it is held as data rather than as an `if` in the kernel, because which
level runs first is a statement about a product's own test tree.

Three ways to get it wrong, all three refused at load:

> sample.yaml: exactly one suite must declare results: clear (the first one to run); got ['unit', 'system']

Two clearing suites means the second silently deletes what the first wrote.

> sample.yaml: exactly one suite must declare results: clear (the first one to run); got none

No clearing suite means every run appends onto the last one, forever, and the archive stops describing a
run at all.

> sample.yaml: 'system' clears the shared results but is not the FIRST suite; a later clear deletes what
> the suites before it wrote

The clearing suite must be the one that runs first, for the same reason.

Note what "clear" clears: this run's results directory and the transient render directory, once, at the
start. It does not touch the archived HTML reports of previous runs - those are timestamped files and the
point of keeping them.

## Exploratory runs are quarantined

One suite may declare `args: true`, and that suite's command forwards whatever you type after it straight
to pytest:

```text
$ ./myctl.sh test shop-system -k test_forwarding_survives_restart
```

That turns a twenty-minute suite into a one-minute answer, and it is the single most useful thing about
the test half of the loop. It is also, by definition, a **partial** run - so it must never touch the
canonical archive. Any run carrying extra arguments is redirected for its whole length into
`filtered_results`, gets its own junit file name and its own archive prefix, and leaves the last real
suite's archive exactly as it was. The kernel says so once, loudly, when it happens.

Consider what the two alternatives would have produced. Clearing the shared results and filling them with
one test's output leaves an archive that looks like a full suite and reports a single test. Appending
mixes two runs in one report. Both are green-looking artefacts describing something that did not happen.

At most one suite may take the arguments, and a second is refused:

> sample.yaml: at most one suite may declare args: true; got ['shop-system', 'shop-acceptance']

The reason is specific: both suites would receive the same `-k <expr>` verbatim, and an expression written
for one suite filters a different suite down to zero tests **while still reporting green**. A partial run
that does not look like one is the thing this whole section is built to prevent.

## Hooks: precondition, preamble, and the one rule that governs them

Three keys name a `module:function` the kernel resolves exactly the way it resolves a command's `impl:`
- except on a `command:` suite, where the suite's own two name a **command** instead, for the reason that
kind exists at all:

- `precondition` on the **section** - a fail-fast health verdict, run once before any suite work. A
  non-zero return aborts the run in seconds instead of wasting the whole collection, and nothing has been
  cleared, because nothing ran.
- `precondition` on a **suite** - the same, scoped to that level.
- `preamble` on a **suite** - the idempotent preparation that level needs (a converged inventory, a
  provisioned service, a settled forwarding plane). It runs inside the same keep-awake window as the suite
  itself, so a long convergence wait cannot idle-sleep the host out from under it.

{{< callout type="warning" >}}
**A hook must return an `int` on every path.** Including the path where it simply finishes.

This is not style. It is the difference between a suite that runs and a suite that reports success without
running.
{{< /callout >}}

Here is the whole chain, and every link in it is ordinary, defensible code.

A hook is a function a product wrote. An ordinary Python function that just does its work and reaches the
end of its body returns `None` - there is no `return` statement to notice missing, because falling off
the end of a function is not an error:

```python
def cluster_ready() -> None:
    """Wait until the cluster reports every node healthy."""
    wait_for(nodes_healthy, timeout=180)      # succeeded: no exception, no return
```

The kernel then asked the question every caller of a hook asks:

```python
rc = hook()
if rc != 0:
    return rc
```

`None != 0` is `True`. So a precondition that had just **succeeded** aborted its suite, and the suite
returned that `None` upward. The CLI's return-value coercion maps anything that is not an `int` to exit
0 - deliberately, because a body that returns a log line or a result object is a body written when the
return value could not matter, not a failure. The run therefore ended like this:

- the precondition passed;
- the suite never ran;
- the process exited **0**;
- and under `test:accept`, the report step then archived the *previous* run's results, because the suite
  that would have cleared them returned before it got that far.

**A test suite that skipped itself and called that a pass.** That is the one outcome a suite must never
produce, and every individual step on the way there was reasonable.

The fix is at the seam, not at the call sites. A hook is resolved through one function, so that function
now coerces what comes back into an exit code before anybody compares it to zero: a real `int` is the
verdict, and anything else - `None` included - counts as success rather than as an abort. It sits in the
one place because there are four call sites and they must not be able to drift apart; a hook is a hook
whether it is a section precondition, a suite precondition, a preamble or a suite's own `impl:`.

`bool` is excluded from "a real int" on purpose, and for the reason it is tempting: `return True` from
such a body means *success*, and `int(True)` is `1`, which is failure.

That coercion narrows the damage; it does not remove your obligation, and this is the part worth
carrying away:

- a hook that returns nothing on its **success** path is now merely sloppy - it reads as a pass, which is
  what it meant;
- a hook that returns nothing on a **failure** path reads as a pass too, and that one is still a suite
  reporting green over a broken precondition. No coercion anywhere can tell those two apart, because the
  information was never produced.

So: `return 0` when it is fine and a non-zero when it is not, on every branch, and annotate the function
`-> int` so a type checker can say something about it. A hook that raises instead is also fine - an
exception is loud and reaches the caller as a failure - but silence is not.

## Running them all: `test:accept`

`test:accept` chains every declared suite in order and then the report step, and returns a binary verdict
over all of them.

It does **not** fail fast. The point of the convenience is the full red/green picture and an archived
report either way, so a red level does not stop the ones after it - but a red level must surface as a
red exit code, and the summary names every level with its own return code so the one that failed is
visible without reading back through the log. The report step counts towards the verdict too: a run whose
archive silently failed to render is not a green run.

The one exception is the section-level `precondition`. An unhealthy environment aborts before any of it,
because collecting twenty minutes of failures against a cluster that is down tells you nothing you did
not already know.

## One report per run

**Every run that executes tests ends with one Allure report over all of them** (si#1368), one group for each test.
It is written to the reports directory: `build/reports/` with `layout: { template: 1 }` or
without a `suites:` section, else where `suites: reports:` says. One `test price` gives the same report with that one
test. The product writes nothing for it.

**What is in it:** every suite of `suites:` and every other [test](#level-and-type) the manifest declares, a linter or a type
checker too: such a check has no tests to count, so its entry says that it passed or failed.

**Where the results come from:**

| runner | what the kernel does |
|---|---|
| a pytest suite | takes the Allure results it writes anyway |
| `test:suite` with `paths:` | asks pytest for a JUnit XML |
| Gradle, Maven, or any runner that writes JUnit or TRX | finds every such file written while the command ran, in any module |
| ctest, `dotnet test`, npm, a plain `pytest` | the same, once the runner is told to write one: `--output-junit`, `--logger trx`, `jest-junit`, `--junit-xml`. The scaffolded C++, .NET and Python `unit` commands do; one scaffolded before v0.85.0 needs the option added |
| a directory named in `report: merge:` or `results_from:` | takes that and does not search |

The kernel recognises a result file by its content, so no folder is listed for the usual case. **Of two tests that run at the
same moment** (`parallel: true`) nobody can say which wrote a file that was found, so neither takes one and the report says
which test ran beside it. A test whose runner is told where to write (the first two rows and the last) is not in the way. Run
the others one after the other, or make them entries of `suites: runs:` with `results_from:`.

**What the report says about a level that is not simply green or red.** Each is an entry of its own beside the levels,
so the overview is never all green with one missing, and the same sentence is in the report's *Environment*, in the
terminal and on the workflow run's page:

| entry | shown as | meaning |
|---|---|---|
| `system: NOT RUN` | skipped | this run did not start it |
| `unit: NO RESULTS` | unknown | it passed and left no result file. Gradle does this when everything is up to date |
| `unit: NO RESULTS` | broken | it failed, or was killed, before it wrote one; or its job's results did not arrive |
| an extra test under `unit` | broken | the command was red and every test it reported is green |
| `unit`, with a red test | failed | the command ended green all the same: a test was run again, or its runner does not count one. The sentence says so and not "passed" |

**A test that two modules both have says which one it is from** (si#1373): `demo.CalcTest.adds() [core]` beside
`demo.CalcTest.adds() [app]`. The module is the directory the build tool wrote its results under (`core/build/test-results`,
`core/target/surefire-reports`, `tests/Core.Tests/TestResults`, `core/build/allure-results`), and the product's own is
`[the product root]`. A test that only one module has keeps its name, and so does everything in a product with one module.
Two result files with one test from any other place are numbered, `[2]`. Raw Allure results are the exception where the
level is green: two of one history id are then one test run again, and allure shows the first as its retry.
On a red level a test that was retried therefore shows as two, and the number follows the names of the files, not the
order in which they ran.

**Only this run's results are in it.** A run is one start of the launcher with every step of its plan. `test report`
typed on its own, on your machine, has no run behind it: it makes the same report from what each test left last, and gives the time of each. A command
started with arguments for its runner (`test price --tests X`) may run a part of its tests, so it is left out, as is an
[exploratory run](#exploratory-runs-are-quarantined). The options the task itself declares narrow nothing, and neither does what
`ci: params:` writes into a workflow. `--collect-only` and its like run no test: the run ends 0 and says so, not "passed".

**A report never changes a verdict.** When it cannot be made, the run says so and keeps the exit code of the tests.
`test:report` and `test:accept` stay red on a failed render, as below.

### The page with the levels

Beside the Allure file `allure-<time>.html` lies `tests-<time>.html` (si#450). It is the page to open first: it always
shows the five levels, unit, component, integration, system and acceptance, in this order, each with its tests by type.

| column | what it says |
|---|---|
| Type | `functional`, or the quality characteristic the test looks at |
| Test object | the name of the task or suite, which links to its tests in the Allure file beside it |
| Result | passed, FAILED, NO RESULT, and for the last two why |
| Tests | how many there were and how many of them are red; "one check" for a check that counts none |
| Time | how long the test took |

**A level is never an empty place.** One without a result says why: the product has no test of this level, its tests are
not in this workflow, they did not run in this run, they did not end, or they left no result.

**A test with several levels or types** stands under each of them. It is marked there as the same test, and the totals
count it once.

The same table is on the page of a workflow run, without the links. The page is written also where no Allure can be
rendered.

### In CI: one report per workflow run

**Every workflow the kernel derives makes one report over all its jobs**, and a product writes nothing for it (si#450). The
kernel places the command `test report` in every product that has a test. Check-in, nightly, a gate and the release are
runs of their own, each with its own report: it holds what ran in that workflow and nothing from another one. A test that
another workflow runs is named with "not in this workflow".

- **All tests in one job:** `test report` is that job's last step, and the artifact is `allure-report`.
- **Tests in several jobs or matrix cells:** each test job hands its results on as one archive, also when it is red, and
  a last job `test-report` makes the one report. It runs also when others failed, on a GitHub-hosted machine if the
  workflow uses one already, else on the product's own. In the release it waits for the jobs that run a test, and no
  job waits for it.
- **Re-running one failed job** runs `test-report` again, with that job's new results and the other jobs' old ones. A job
  whose results did not arrive is named, and its earlier attempt's results are not used instead. The results are kept
  7 days; after that a re-run names the other jobs as missing. The report itself is kept 14 days for a check-in (`ci.yml`)
  and 90 days for every other workflow.
- **A test whose task is `advisory: true`** and that failed reads "FAILED (advisory)": its red did not stop the run.
- **A job that was cancelled before it started** ran none of its tests, and they are named as not run.
- **A red report:** the one the kernel places never turns a run red. It is a warning. A product that wants a missing
  report to be red places the command itself, `report: { command: "test:report" }` under `ci: test: tasks:`. A product
  that did so keeps its name for it, its place and its verdict.
- **No report at all:** `report: { ci: { skip: "why" } }` in the same place.

**A workflow you write by hand** makes the report with two steps at the end of the job that runs the tests:

```yaml
- if: ${{ always() && steps.checkout.outcome == 'success' }}   # `id: checkout` on the checkout step
  run: ./myproduct.sh test report
- if: always()
  uses: actions/upload-artifact@v4
  with: { name: allure-report, path: "build/reports/*.html" }
```

Such a report cannot know which tests the workflow leaves out, so a test without a result says "there are no results of
it". With tests in several jobs, a derived workflow is the shorter way: the kernel then also writes the hand-over.

## The report step

`test:report` runs no tests. It renders the [one report](#one-report-per-run) and merges the result directories named in `report.merge` into this run's
results - tagging anything not already labelled with `parent_suite`, so a module's results group under one
heading - and renders the merged single-file HTML archive to a timestamped name.

Its verdict follows the [missing-tool rule](../rules/#a-missing-tool-is-not-a-failed-tool) exactly:

- **no render tool on the host at all** → a hint and green. The machine that runs the loop is not always
  the one that archives, and archiving must not itself be the reason a run is red.
- **a render tool that was there and failed** → red. That is not best-effort any more; it is a step that
  was asked to do something it can do and did not, and a run that silently ships no archive is
  indistinguishable from one that shipped a good one.

A typo in `report.merge` is caught at load rather than at merge time, because a missing directory is
deliberately *not* an error there - a standalone report still archives whatever is present - so a
stringified nonsense path would be skipped in silence:

> sample.yaml: 'suites.report.merge' holds a non-path entry: None

### What the merge reports, and what it will not do to your files

The merge says what it **did**, not that it was called
([simplon#64](https://github.com/marcozwyssig/simplon/issues/64)). It used to print
`per-module results merged (parentSuite=Java)` whatever had happened, and two different runs got that
identical sentence without having done what it claims:

> per-module results: merged 1 file from 1 of 1 declared source dirs: 1 copied unchanged, carrying no
> parentSuite; skipped 1 subdirectory allure would not read (…/build/test-results/test/binary)

> per-module results: nothing merged: 0 of 1 declared source dirs present, missing: …/build/junit-xml

Three things in that are worth reading off:

**`parent_suite` applies to allure raw results only.** Tagging means editing a `*-result.json`, so a JUnit
XML - or any other foreign format - is copied through untagged and reaches the report under whatever suite
its own format names. The line no longer claims otherwise.

**A declared source that is not there is a warning, not a failure.** Skipping it stays right - a standalone
report step archives what is present - but it is now named, because that is exactly the shape of a run
where a build stopped before writing anything.

**A subdirectory is skipped, and named.** Gradle's default `build/test-results/test/` holds `binary/`
beside the XML, and the merge used to hand every entry to `shutil.copy`, which raises `IsADirectoryError`
on a directory - so the standard layout of the most common non-pytest runner in existence crashed the
report step, and products worked around it by redirecting Gradle's report to a flat directory
([simplon#62](https://github.com/marcozwyssig/simplon/issues/62)). **That workaround is no longer needed.**
The choice between skipping, recursing and refusing was measured rather than argued: an allure results
directory is read *flat*, and a results dir holding `aaa-result.json` next to `sub/bbb-result.json` renders
`total: 1` with only the top-level suite. Recursing would copy bytes the renderer ignores; skipping is the
only one of the three that is true. If your runner writes attachments into a subdirectory, flatten them -
allure would not have read them there either.

## The failure list: `test:failures`

`test:failures` runs no tests either. It reads back the JUnit XML every suite in `suites:` left and prints,
per suite, one verdict line, one `FAILED <suite>: <test id>` line per red test
([simplon#679](https://github.com/marcozwyssig/simplon/issues/679)) and one `XFAIL <suite>: <test id> -
<reason>` line per expected failure ([simplon#1052](https://github.com/marcozwyssig/simplon/issues/1052)):
an excused test did not run its assertion, and its reason says why, which a count cannot. A reason is
collapsed onto its one line, and one longer than `simplon.tasks.junitsummary.REASON_MAX` characters is cut
and ends in `...`; the whole text stays in the JUnit file. A pytest suite is read from its
`junit:` in the reports dir (`<junit>-filtered.xml` with `--filtered`); a `command:` or `impl:` suite from
the JUnit XML at the top level of its `results_from:`. The same text goes to `failures.txt` in the reports
dir, so two runs diff with plain `diff`, and to `$GITHUB_STEP_SUMMARY` when that is set.

Each suite gets one of:

- **PASSED** - nothing failed.
- **FAILED** - the failing test ids follow. Or every test in the report passed and the suite itself was red,
  for instance a pytest that exited 6 for more warnings than `--max-warnings` allows: the line then ends in
  `the suite was red: <the suite's own line>` (see the suite's record, below).
- **INCOMPLETE** - nothing failed, but tests were skipped with a reason containing `simplon: not started`
  (`simplon.tasks.junitsummary.NOT_STARTED`). That text is the kernel's contract with a product that stops
  starting tests (a suite budget that ran out): put it in the `pytest.skip(...)` reason. Any other skip is
  an ordinary skip. A suite that already writes a wording of its own keeps it and names it on the command
  instead; the named text then replaces the kernel's:

  ```yaml
  ci:
    test:
      tasks:
        failures: { command: "test:failures", with: { not_started: "#1935: suite budget" } }
  ```

  The text is matched as a case-sensitive substring of the skip reason, so pick one nothing else says: a
  generic word such as `skip` would make ordinary skips not started too. A blank one is refused.
- **NO VERDICT** - no report to read: the file is missing, unreadable, or holds no test case, whatever the
  cause (a cancelled run, a killed pytest, a preamble that stopped the suite). Or the report is there and the
  suite's own record beside it is not, or cannot be read.
- **NOT IN THIS JOB** - a derived workflow tells this step which suites its job runs (`DELIVERY_TEST_HERE`), and this
  one is not among them and left nothing here: the lab workflow runs it, say, while this is ci.yml. It is named and is no
  red. A suite the job does run and that left no report stays NO VERDICT, one that left anything is read like any other,
  and one that no task of the product runs is asked for in every job.
- **NOT READ** - the suite leaves nothing this command reads: an `impl:` or `command:` suite without
  `results_from:`, or one whose results are in another format (a TRX). Not red, even when every suite is
  one: nothing is missing, and the overall line says NOT READ rather than PASSED.

**The suite's record is the second witness**
([simplon#1165](https://github.com/marcozwyssig/simplon/issues/1165)). The XML says which tests passed; it
cannot say how the suite ended. So every suite leaves its own record beside its JUnit report in the reports dir,
`gate-verdict-<suite>.json` (`gate-verdict-<suite>-filtered.json` for an exploratory run): its verdict, rc, stage
and line, the same line the terminal printed. The suite clears it before it runs and writes it when it ends, so
the record is always this run's. `test:failures` reads the report and the record together:

- a red record over an all-green report is **FAILED**, never PASSED, so no `success` check run is published
  beside a red suite step;
- a report with no record beside it is **NO VERDICT** and red. A suite of this kernel writes the record in the
  same run as the report, so a missing one means a suite that raised before it ended, a pytest run by hand into
  the suite's path, or a report an older kernel left;
- a record never makes a suite greener than its report.

**One check run per suite** ([simplon#1112](https://github.com/marcozwyssig/simplon/issues/1112)). Where its
step is handed the commit to report on in `DELIVERY_CHECK_RUN_SHA` - a derived workflow's step is, with the
pull request's head commit - the same reading also writes one completed check run per suite through
GitHub's Checks API, named after the suite (`system`, `acceptance-dataplane`), with the run's own
`GITHUB_TOKEN`: the catalogue gives the command `token: github` and `checks: write`, and the derived job that
runs it, and no other, carries that scope. PASSED is `success`, FAILED `failure` with the suite's lines of
the list, INCOMPLETE `failure` as well: tests were not started, and GitHub counts a `neutral` check as passing
where the check is required. A suite with NO VERDICT, NOT IN THIS JOB or NOT READ gets no check run, and the log says
why: a check run for a suite that never ran would be a verdict without a subject, and the
third-party reporter this replaces published exactly that, green. A check run GitHub refuses (a token
without the scope, a fork's pull request) is red: the verdict did not reach the pull request. Without the
variable - a workstation, a hand-written workflow - nothing is asked of GitHub, and the log says that too.

**It is red only on NO VERDICT** (and on a check run that could not be written). A failure alone exits 0: the
suite's own step is already red for it. A missing report is what nothing else in the run says, and a list
that printed nothing for it would read as "0 failures". The catalogue marks it `after_all`, so a derived
job runs it last and `if: always()`, beside the report step. It has no cutoff: on a workstation, a report
an earlier run left is read as this run's.

**A suite it could never read is named before a run** ([simplon#1467](https://github.com/marcozwyssig/simplon/issues/1467)).
Only `test:suite` writes the record of how a suite ended (and `test:accept`, which runs every suite that way). A product
that places `test:failures` and runs an entry of `suites: runs:` by a command of its own gets NO VERDICT for it however its
tests end. `support github workflows` names such an entry, with and without `--check`, and the task to write:
`{ command: "test:suite", with: { name: "<the entry's name>" } }`. It is a notice, not a refusal: without `test:failures`
such an entry is a normal one.

**There is no switch that makes a missing report exit 0**, though one was asked for: a product whose own
reporter always exited 0, because *the verdict belongs to the suite step*. Where that step is red, this red
is a second one on a run that is red anyway, and costs nothing. Where it is not - the reports never reached
this step, a suite never ran in this job - this exit code is the only red there is, and a 0 would give "no
report" and "no failures" one value to everything that reads the exit code. That product had measured the
text half of the same defect itself: a run cut by its job timeout mid-suite, the suite's report never
written, and its failure list still saying GREEN because the suites after it were green. A suite the run was never
meant to execute is another matter, and only a derived workflow can tell it: NOT IN THIS JOB, above
([simplon#1462](https://github.com/marcozwyssig/simplon/issues/1462)). In a workflow written by hand nothing says which
suites it runs, so every missing report is red there.

### A suite whose runner is not pytest: `results_from:`

A pytest suite is always read: the kernel chose its `junit:` path. An `impl:` or `command:` suite runs a
runner the kernel cannot see, so `test:failures` reads it only where the suite says the runner wrote -
[`results_from:`](#where-your-runner-put-its-results), the same key that hands those results to the
report. Without it the suite is NOT READ, whatever its runner wrote and wherever. A Playwright suite behind
an `impl:` suite, for instance (netctl's `acceptance-ui`), names the directory its JUnit reporter writes into:

```yaml
suites:
  runs:
    - name: acceptance-ui
      impl: "orchestrator.tooling:acceptance_ui"
      results_from: "src/netctl/src/java/web/src/main/frontend/e2e/reports"
```

Only `.xml` files at the top level of that directory are read, and only those whose root is a JUnit
`<testsuite>` or `<testsuites>`. A directory that is missing, empty or holds a JUnit file with no test case
in it is NO VERDICT; one holding results in another format only (a TRX) is NOT READ. Declaring the key
is also a promise to the suite itself: a runner that then writes nothing there makes the suite red, for the
reason [a level that contributed nothing is red](#a-level-that-contributed-nothing-is-red). So check when
your runner writes there: netctl's Playwright config adds its JUnit reporter only when `CI` is set, so the
same suite run on a workstation without `CI` writes no JUnit and is red for contributing nothing.

**One difference from a list you may be replacing.** A line names its suite, `FAILED <suite>: <test id>`,
not the bare `FAILED <test id>` a reporter reading one suite file at a time can get away with. Two lists written by
`test:failures` diff cleanly against each other; a list it wrote does not diff line for line against one
the old format wrote.

## What a suite assures that an aggregate does not

You do not have to declare `suites:` at all. A product can put each runner behind its own command and tie
them together with an [aggregate](../../how/task-and-command/#the-third-kind-of-task-an-aggregate):

```yaml
test:
  tasks:
    unit-backend:  { command: pytest-backend }
    unit-frontend: { command: vitest }
    all:           { depends_on: [unit-backend, unit-frontend] }
```

That runs. Four of the eight products in this family do exactly that and declare no suites, and when one
of them was asked why, the answer was not opposition:

> no resistance, just work with no visible benefit — our `ci` runs everything it should run, and a
> `suites:` section would first have to show what it additionally assures.

Nobody had named the benefit. This chapter names it.

### A suite has five verdicts. An aggregate step has two.

```python
PASSED   FAILED   SETUP_FAILED   NOT_RUN   KILLED
```

An aggregate runs commands and reads return codes, so every step is `PASSED` or `FAILED` and nothing
else. **The three a suite can say and a return code cannot are exactly the "nothing to do" cases** this
project separates from "failed":

| verdict | what happened | what an aggregate would report |
|---|---|---|
| `NOT_RUN` | a declared `precondition:` said no, so the suite never started — and it cleared nothing, so the last real run's results survive | red, about a product it never looked at |
| `SETUP_FAILED` | the `preamble:` failed, so the suite did not run; or pytest's own exit code said it never ran the suite: 2 interrupted (a collection error, say), 3 internal error, 4 usage error, 5 no tests collected, or a code pytest does not define, each named in the line ([simplon#1165](https://github.com/marcozwyssig/simplon/issues/1165)) | red, or worse: green over a suite that ran against a lab that was not there; for pytest's 4, "the suite ran and reported failures" |
| `KILLED` | a negative wait status is a **signal**; a suite that was shot reported nothing | "the suite ran and found failures" — a statement about the product **that nobody made** |

`SETUP_FAILED` is not hypothetical. That rc used to be computed and dropped, so a lab that failed to
converge ran the suite anyway and whatever came back was recorded as a verdict about the product.

### And the rest, which is bookkeeping rather than judgement

* **results ownership**: `results: clear` names the one suite that empties the shared archive, and
  `results_from` says where a runner left its own. A suite that never started clears nothing.
* **one report across levels**: the [report step](#the-report-step) merges what every suite wrote.
* **quarantine** — an exploratory run writes to `filtered_results` instead of the real archive.
* **hooks whose verdicts are honoured** — `precondition:` and `preamble:`, with the rcs above.
* **JUnit placement, argument forwarding, the announce line**, and a keep-awake window around a long
  convergence.

### So: is it worth it?

If your levels are a pytest tree and a runner or two, and nothing in your pipeline has a precondition
that can legitimately say no, an aggregate is genuinely enough and this section is the answer to why you
skipped it. **If any of your levels can fail to start** — a lab that has to converge, an environment
that may not be there, a suite a timeout can kill — then an aggregate cannot tell that from a product
that is broken, and that is the whole of what `suites: runs:` buys.

{{< callout type="info" >}}
A product that declares no suites has its tests in the same report, under the level and type of each task. What it lacks
is the five verdicts.
{{< /callout >}}

## When a level does not exist

A task of `test:suite` whose pinned `name` matches no declared suite is a manifest typo, not a
runtime condition to limp along with, and the error lists what *is* declared:

> sample.yaml: ci: test: tasks: shop: `test:suite` runs either an entry of `suites: runs:` (`with: { name: <entry> }`) or
> directories of the product (`with: { paths: [<dir>, ...], requirements: <file> }`), and this one names 'shop-sytem', which
> is none of the entries (price, shop-system, shop-acceptance)

## A test that is no suite: `test:release-notes`

Not every command under `test` is a suite. `test:release-notes` declares no gate, appears in no
`suites:` section and runs no runner. It asks one question about the repository - does the releases page
describe the releases the repository actually carries - and answers it out of `git tag`, `git log` and
the page's own `## X.Y.Z` headings. Its three values live in a
[`releases:` section](../../how/manifest/#releases---where-the-notes-live-and-from-when-they-are-complete), and
placing it is one line:

```yaml
ci:
  test:
    tasks:
      release-notes: { command: "test:release-notes" }
```

**Why it is in `test` at all.** Its verdict is red or green and nothing else, which is what the phase
means, and `test:` is a group name, so [the placement rule](../../how/task-and-command/) puts it under `test` in
every product rather than leaving it to taste.

**Why it is not in `release`.** Folding it into `release:tag` was the obvious alternative - one command,
no bypass, exactly where the damage is. It is rejected because release notes are written *before* the
tag: the tag points at a tree that already carries them. A guard that only speaks when `release tag` is
typed speaks after every cheap chance to fix it has passed, and it would catch none of the pull requests
where the omission is actually made. The release being prepared has a measurable range already - it ends
at `HEAD` - so the same question is answerable on every push, and being answerable continuously is what
makes this a gate rather than a ceremony.

**It reports what it ruled on, green or red.** Every run prints the range each section answers for and
what `HEAD` resolved to:

```text
==> releases.md: 8 documented, 23 tagged, notes from 0.4.0, complete from 0.5.0
==> HEAD is eb671cc 'Merge pull request #137 from marcozwyssig/feat/129-init-reads-the-repository'
==>   v0.9.0     v0.8.0..v0.9.0  5 merges, 4 tickets, 4 named
==>   v0.10.0    v0.9.0..HEAD  11 merges, 12 tickets, 7 named
ERR the v0.10.0 section names 7 of the 12 tickets merged into v0.9.0..HEAD; missing: si#129, si#130
```

That second line is not decoration. The range is `<last tag>..HEAD` **of the state this run checked
out**, and a `pull_request` run checks out `refs/pull/N/merge` - your branch as merged with the base - so
a branch green on its own tip goes red the moment the base moves. Both readings are correct and neither
used to be said out loud, which is the only reason it read as a flaky gate.

A range with squash merges counts them beside the merges (`2 merges, 8 squashed pull requests, ...`), and a
commit that names no pull request is listed under its range (si#1374).

**It fails on the branch, and it asks for the spelling that is true (si#270).** Both halves were wrong
until 0.16.0, and both were measured on this repository: of the last 40 pushes to `main`, 6 were red and
5 of the 6 were this gate — always after the merge, never before it. A branch's own commits are not
merges, so nothing read them; now the two parents of GitHub's ephemeral merge are read, and 36 of 41
merges since v0.12.0 would have failed on their own branch instead. And when a merge's commits name no
number at all, the gate no longer demands `si#N` — that number is the pull request's, `si#N` is this
house's spelling for an *issue*, and a section headed with it sends its reader to a merge rather than to
the reason for it. It asks for `#N` and says why.

**A run that ruled on nothing is red.** A floor above every release, a page whose headings stopped being
`## X.Y.Z`, a checkout with no tags, a range that holds commits and no change the gate can read - each leaves the gate with nothing to measure, and a green there is
a report that nobody looked. The tag-less checkout is diagnosed as the *checkout*: `actions/checkout`
fetches no tags unless you ask, so the message names `fetch-depth: 0` rather than blaming the page.

## Checklist for adding a suite

1. Decide `suite:` or `impl:` - is this pytest, or is the runner yours?
2. Put it in `runs:` **in the position it should run in**. If it must run first, it is the one that
   carries `results: clear`, and the previous first gate stops carrying it.
3. A `suite:` gate needs its own `junit:` file name; an `impl:` gate must not declare one.
4. If the level's runner writes results of its own, name that directory with `results_from:` - and run it
   once with the results absent, because a level that contributes nothing must go red rather than render
   as a gap that looks like a pass.
5. Give it a `preamble:` if it needs the environment prepared, and a `precondition:` if it should abort
   early rather than fail slowly. Both return an `int` on every path.
6. Place the task: `{ command: "test:suite", level: <level>, type: <type>, with: { name: "<the entry's name>" }, help: "..." }`.
7. Run it once on purpose against something broken, and check that the exit code is not 0. A gate is only
   worth having if it can go red.
