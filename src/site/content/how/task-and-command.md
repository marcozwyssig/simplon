---
title: "Command and task"
weight: 3
aliases:
  - "/building/task-and-command/"
---

Two words that sound like synonyms and are not, and almost everything in the manifest follows from the
difference. Read this chapter first: the rest of this half of the site assumes it.

> A **command** is a template. It carries the body.
> A **task** is an instance of one. It carries the name, the group, and the values pinned for this
> particular placement.

Nothing else in the model is allowed to blur that. A body is declared once, in one place; a name in the
command tree is always a placement of something already declared. So "where does this task's code
live" has exactly one answer, and "what happens if I change this body" has a knowable one - it changes
for every placement of it, everywhere.

## The two declarations, side by side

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

The `commands:` entry is the template: a name, a body, and the wording that goes with the body. The
`ci:` entry is the placement: this template, under this group, called this. They are two entries
because they answer two questions, and a product very often wants the same answer to the first one and a
different answer to the second one twice over.

| | **command** | **task** |
|---|---|---|
| answers | *what does this do* | *what is it called, where does it live, with what data* |
| declared under | `commands:` | `<group>: tasks:`, under `ci:`, `cd:` or `support:` |
| how many of the other | any number of tasks | exactly one command (or none, if it is an aggregate) |
| may name a body | yes, and must | never |
| may pin a value | never | yes, with `with:` |

## Which keys belong to which

A command takes exactly eleven keys:

```text
impl   help   passthrough_args   params   unattended   publishes   token   token_reads   after_all   input   output
```

A task takes those it needs to say what it runs, plus the ones that describe *this* placement:

```text
command   with   produces   consumes   help   params   hidden   keep_awake   stop_on_failure   parallel   depends_on   passes   override   ci
```

Seven of the command's keys are **inherited** by every task that instantiates it unless the task says
otherwise: `help`, `passthrough_args`, `unattended`, `publishes`, `token`, `token_reads` and `after_all`. That is the template doing its job - one command
documents itself once, and every placement gets that wording for free while remaining free to override
it.

`unattended` (si#267) is the newest and the one worth a sentence of its own: it says whether a pipeline
may run this task with nobody at the keyboard. It belongs to the command rather than to the task
because it is a fact about the *body* - `test:walk` asks a person to answer each acceptance scenario, and
it asks that of every product that imports the coordinate. Declared once in the platform catalogue, it is
true for everybody, which is what lets the kernel [derive a pipeline](../manifest/#workflows---the-ci-files-generated-from-this-same-manifest)
from a command tree instead of making each product write one.

It has **three** states and not two. `unattended: true` and `unattended: false` are answers; leaving the
key out is *nobody has said*, and that is neither. A derivation cannot guess it either way - reading it
as false drops a gate and the pipeline goes green for the wrong reason, reading it as true puts a task
that wants a person on a runner - so an undeclared task is named and refused instead. It is also the
first flag on a spec that is not coerced: the older ones are `bool(value)`, and `bool(None)` is `False`, which
would destroy the third state at the loader's own door.

`publishes` and `token` (si#490) are facts about the body for the same reason, and a
[derived release](../manifest/) reads both. A `publishes: true` command's act cannot be taken back, so a dry
run skips its step. A `token: github` command authenticates to GitHub, so its step's `env:`, and no other
step's, carries the run's `GITHUB_TOKEN`. No generated checkout persists a credential (si#507, si#622),
so a command that talks to origin with git declares `token: github` too. Neither is coerced: `publishes: "yes"`
and `token: gitlab` are refused.

`after_all` (si#858) is the same kind of fact: an `after_all: true` command runs after every other leaf of its CI job and
whatever they did (`if: always()`), so a failed leaf still leaves its report. `test:report` is the one that says it.
A quoted value is refused.

`ci` (si#858) is a task's own key, not a command's: `ci: { skip: "<reason>" }` keeps one task out of the
derived CI and says why. Since si#860 the same mapping also takes the variant keys `cadence`, `platforms`,
`python`, `timeout_minutes` and `emulates`, which say how a leaf runs rather than whether
([the variant keys](../manifest/#variant-keys-how-a-leaf-runs)). A bare `ci: false`, an empty reason, any
other key, `skip` beside a variant key and any of them on an aggregate are all refused, the last because a
derived CI runs leaves. The one variant beside `skip` is `cadence: tag` (si#1098): no ci file runs the leaf, and
the release's `artifacts` job does.

A `token: app` command (si#534) writes to one repository the run's own token cannot reach. Its leaf binds that
repository with `with: { repository: <owner>/<repo> }`, and every generated job, the derived release job
and a product's own, mints a GitHub App token for it in a step directly before the leaf's, under the leaf
step's `if:`. Only the leaf's step sees the token, as `GH_APP_TOKEN` in its `env:`. The two secrets that
mint it are named by the repository: `marcozwyssig/homebrew-public` reads `HOMEBREW_PUBLIC_CLIENT_ID` and
`HOMEBREW_PUBLIC_APP_KEY` (the name after the `/`, every character outside `[A-Za-z0-9]` as `_`, upper-cased). The
[manifest page](../manifest/) lists what is refused.

`impl` is not in that list, because it is never the task's to declare. `with` is not in it either, and
the reason is worth stating plainly: **a template that pinned a value would not be a template.** It would
be one particular use of itself, and the second product that wanted the same body with different data
would have to fork it. The same argument covers `hidden`, `keep_awake`, `stop_on_failure`, `parallel`,
`depends_on` and `passes` - a template that hid itself, or planned other tasks, has stopped being a template
and become a use.

## The five refusals

Each of these is a load error with the offending name in it, not a warning and not a silent drop. They
are worth reading as a group, because together they are the whole of the rule.

**A task that declares a body.**

> task 'build wheel' declares `impl:`. A task is an instance of a command: declare the body once under
> `commands:` and point this task at it with `command:`.

**A command that declares a task's key.**

> command 'wheel' declares `with:`, which belongs on a task rather than on the command it instantiates. Move
> it to the task under `ci:`, `cd:` or `support:`.

**A command that declares a key nobody reads.** Anything outside the thirteen is rejected rather than dropped,
including keys that read as entirely plausible on a template:

> command 'wheel' declares unknown key `group:`. A command takes impl, help, passthrough_args, params,
> unattended, publishes, token, token_reads, after_all, level, type, input, output - check the spelling.

**A command with no body at all.** The message names the alternative, because the mistake it usually
represents is reaching for the wrong construct:

> command 'all' declares no `impl:`. A command is a template for a body, so it names one as "module:function";
> a task that plans other tasks uses `depends_on:` instead.

**A command that no task instantiates.**

> command 'wheel' is declared and no task instantiates it. A template nobody uses is a dead declaration:
> add a task for it under `groups:`, or delete it.

That last one is scoped to the *product's* own `commands:` on purpose. The kernel's catalogue deliberately
declares more than it places: a command that needs a manifest section or a running lab must not become a
baseline task that dies on its first line in every product that has neither.

{{< callout type="info" >}}
Read the five together and the shape behind them is one rule: **a declaration that renders nowhere is
worse than one that fails.** A command key that is read by nobody, a template nothing instantiates, a body
written where it cannot be found - each of them loads clean and then does not exist, which is the most
expensive kind of nothing. There is [a rule about exactly this](../../with-what/rules/), and it is the one that comes
up most often.
{{< /callout >}}

## The colon tells you which `commands:` is meant

A task's `command:` value is resolved by one function against two sources, and the colon is the whole of
the decision:

| `command:` value | Where the template comes from |
|---|---|
| `wheel` (no colon) | a command **this manifest** declares under its own `commands:` |
| `build:site`, a colon | a **catalogue coordinate**: the template lives in the kernel |

The two name spaces cannot intersect - a bare name can never contain a colon - so nothing shadows
anything and there is no precedence rule to memorise. A bare name is yours; a coordinate is the
platform's. A value that resolves in neither is a load error that lists what *is* available in the source
it looked in:

> task 'build site' names no command: 'docs:website' is not declared by the platform catalogue. A name
> with a colon is a platform coordinate, a name without one is a command in this manifest's `commands:`.
> Available there: build:cli-reference, build:documents, build:site, support:claude-plugins, ...

A coordinate is deliberately not a module path. The body behind `build:site` can move inside the kernel
without breaking a single product manifest, and that indirection is the entire reason the catalogue
exists.

## One template, several tasks

This is the payoff, and it is the reason the split earns its keep:

```yaml
ci:
  test:
    tasks:
      price:       { command: "test:suite", level: unit, type: functional, with: { name: "price" }, help: "The price rules." }
      shop-system: { command: "test:suite", level: system, type: functional, with: { name: "lab" }, help: "The shop in the lab." }
      shop-smoke:  { command: "test:suite", level: system, type: reliability, with: { name: "smoke" }, help: "It starts." }
```

Three tasks. One body. What differs is what the manifest says about each: the suite it pins, and [the level and the
type](../../with-what/test-levels/#level-and-type) of the test.

A pinned parameter is **absent from the command line**. It is not an option with a default that can still
be overridden - it is removed from the generated signature and supplied at call time. `myctl test price
--name lab` is not a command, and that is the point: the manifest decided, so there is nothing left to
decide at the prompt.

The one conflict that follows from this is checked, because it would otherwise be invisible:

> task 'test price' pins name with `with:` and also declares `params:` for it. A pinned parameter is off
> the command line, so its presentation renders nowhere - drop the `params:` entry, or drop the pin if the
> user should still be able to set it.

Note the scope: this is about the task's **own** `params:`. A parameter the *template* documents and
this task pins is the design's canonical shape - one command documents a parameter once, every instance
may pin it - so the pinned key is simply dropped from the merged presentation rather than rejected. Any
sibling task that leaves it unpinned still gets the documentation.

## The third kind of task: an aggregate

A task need not instantiate a command at all. It can instead be a plan over other tasks:

```yaml
docs:
  help: "Write the command reference, then build the website from it."
  depends_on: [reference, site]
```

A task needs at least one of `command:` and `depends_on:`:

> task 'build docs' declares neither `command:` nor `depends_on:`. A task either instantiates a command or
> is an aggregate that plans other tasks.

It may have both (si#1126). Such a task is a leaf that plans its dependencies before its own command, so one
word is both the command and the chain that ends in it:

```yaml
tag:
  command: "release:tag"
  depends_on: [build image, test image, release image]
  passes: [tag]
  stop_on_failure: true
```

Typed, `release tag v1.3.0` builds, tests and pushes the image and then cuts the tag, and the command line is
still `release:tag`'s own. A plan runs every step as a process of its own, and a step that is such a leaf runs its
command alone, because its dependencies have already run before it in that plan. A derived workflow does the same,
since it runs leaves one by one. What the leaf `passes:` is one of its own parameters, handed to the leaves it
plans that take it. A generated task module does not bind such a task; `simplon.cli.assemble` does.

Such a leaf is no release aggregate (si#1181): it names no bundle, so it derives no release.yml, and its own
command runs last, after everything it plans. A release that drafts, attaches and publishes a GitHub Release, or
that wants its release.yml, stays two words - `cut: { command: "release:tag" }` and an aggregate that lists `release
cut` before `release:github-publish` and names the bundle. The load refuses the fold that tries either:

> task 'release tag' runs command 'release:tag' and plans `depends_on:`, and binds `produces: release` - only a
> task without `command:` names the release bundle and derives release.yml, and a leaf that plans runs its own
> command last. Put `command: "release:tag"` on a task of its own, list it in `depends_on:`, and take `command:` off
> 'release tag'

An aggregate is still a task - it has a name, a group, a help text and a place in the tree. What it
does not have is a template, which is why `depends_on` is a task key and could never be a command key.
The rest of the mechanics - post-order walk, dedup, list order as execution order - are in [the
manifest](../manifest/#aggregates-depends_on).

An aggregate runs no body and binds no port. The one output it may name is a release's bundle,
`produces: { release: <artifact> }`, and only under `ci: release:`, with `stop_on_failure: true` (rule 8; see
[the release chain](../manifest/#a-release-consumes-its-test-results-and-names-one-bundle)). Such an
aggregate states the release's members and their order, and hands them the tag it is given with
[`passes: [tag]`](../manifest/#passes-what-an-aggregate-hands-its-leaves) (si#433). `depends_on` reaches a leaf
by a bare name only one group owns (#519), or by its group path where several do (si#580: `release image`).
simplon's publish leaf was named `push-image` and not `image` before the path form existed, because
`build image` and `test image` already own that name.

## Refinement, and deliberate replacement

Because the catalogue *places* some tasks itself, a product's tree and the platform's can name the same
task. Merging is per key, not per node, so a product refining one thing keeps everything else:

- point at the **same** `command:` (or name none) and change `help:`, `params:` or `with:` - that is a
  **refinement**, and it is silent, because it is the mechanism working;
- point at a **different** `command:` and it is not a refinement. It is a second, different body under one
  name, and the loader stops rather than letting one dictionary win over the other.

The rejection names both bodies by their real `module:function` rather than by the coordinate they share:

> task 'support install' redeclares `command:` from 'support:install' to 'install' - two different bodies
> placed under one name: the platform's is `simplon.tasks.hosttools:install`, the product's is
> `orchestrator.cli:install`. Which one runs is exactly the silent choice this loader refuses to make -
> `install` and `install` look the same, `simplon.tasks.hosttools:install` and `orchestrator.cli:install`
> do not. If the product's body must deliberately replace the platform's here, add `override: true` [...]

`install` and `install` read identically; two module paths do not. A human cannot act on the first pair
and can act on the second. `override: true` is the explicit yes, and an overriding node then stands
**alone** rather than merging with the base's `help:` and `params:` - those describe the body that no
longer runs. This has [its own rule](../../with-what/rules/#a-name-collision-breaks-loudly).

One more shape is refused for the same reason: refining a command-backed task into an aggregate, or the
reverse. Moving a task between the two is a different task wearing the same name, and it is asked
to have its own.

## Offered, or placed

A catalogue command can reach a product two ways, and the difference decides who chooses.

**Offered** is the default. The command exists at its coordinate, and a product that wants it declares a
task pointing at it. Most commands are here: `build:site`, `release:artifact`, `test:suite` and the rest
all need a section in the product's manifest, so a task placed for everyone would die on its first
line in a product that declared nothing.

**Placed** means the kernel writes the task into its own tree, and every product using the tree form
gets it. There is no way to decline one: the two trees are unioned, and a product cannot subtract.

That absence of a veto is what sets the bar. A placed task has to be **useful in every product**, not
merely harmless in most:

- it reads nothing from a product manifest, so it cannot fail for lack of declaration;
- it acts on the machine or the repository, which every product has;
- and a product that never runs it is no worse off for having it.

`support install`, the `support git` verbs and `support tasks` pass all three. `release:tag` does not,
and it is the case that fixed the rule: it **publishes** — it cuts a tag and pushes it, so a misfire is
public and cannot be taken back, and a product with no tag-triggered workflow has nothing waiting for
that tag. Offering it costs a product one line in its manifest. Placing it would cost every product a
task it never asked for, pointed at its own origin.

Simplon releases by tag, so simplon declares it — which is exactly the shape a product should copy.

## Placement or family: which half of a coordinate says where it goes

"Offered, or placed" above decides whether the kernel hands a task to everybody. This is the question
underneath it, and it applies to every coordinate whether the kernel placed it or a product did: **where
may this one go?**

> A coordinate that starts with one of the **platform's own group names** belongs in exactly that group.
> Any other namespace is a **family**, and the product places it where it likes.

So `build:image` is under `build`, in every product, always; `toolchain:run` runs a tool in a container and says
nothing at all about when.

{{< callout type="info" >}}
**Six groups, five phases.** The platform declares six top-level groups, and they are not six of the same
thing. `build`, `test`, `release`, `deploy` and `monitor` are the **phases of the delivery loop**, and they
have [a chapter of their own](../../with-what/phases/): what each means, what flows between them, and what the
catalogue carries for each today. `support` is not a sixth: it is the group that **supports** those
five, which is why it sits beside them rather than among them.

The rule above is deliberately stated over **groups** rather than phases, and it has to be: `support:install`
is a real placed coordinate, and a rule that only knew about phases would be the one rule leaving it
ungoverned. So all six group names carry a placement, and "phase" keeps meaning the five things it means
everywhere else on this site.
{{< /callout >}}

### The four names a product reaches for, and where each one goes

A product adopting the kernel tends to want the same four groups beyond the six, and si#286 asked whether
one of them belongs in the taxonomy. Measured over every manifest this family can reach: **none of them
does, and no product that has adopted declares a group outside the six.**

| what a product wants to write | where it goes | why |
|---|---|---|
| `lint:` | a task in **`test`** | it verifies. `test lint`, `test lint-backend` |
| `contract:` | **`test`** when it checks a contract, **`build`** when it generates from a schema | the group is what the task DOES, and only that product knows which |
| a `ci` group | a task or an [aggregate](#the-third-kind-of-task-an-aggregate) in **`test`** | a pipeline is not a phase; it names the phases it runs. (`ci:` is the manifest's area for `build`, `test` and `release` since si#344, so a group of that name could not stand beside them anyway) |
| `dev:` | an entry in **`cd: environments:`** | it is a place to deploy to, reached as `dev deploy up` |

The evidence is not four opinions. `dev` is an environment in five of the eight manifests and a group in
none; `ci` is a workflow key in three and a group in none; and one product had already filed `lint`,
`check-contract` and `ci` as members of its own `test` group before the question was asked. Its reason is
the one this table is built on: **they verify, so they belong in the group that verifies - a group of
their own would only repeat the name.**

`ci` is worth one more sentence, because it is the name that looks most like a group and is least like
one. A CI pipeline runs the phases; it is not a phase. si#267's [`derive:`](../manifest/) now writes that
pipeline from the command tree, so a `ci` group would be a third spelling of something that already has
two homes.

### Why two axes, and why this is what keeps them two

The namespace says the **family**; the group says the **placement**. They are two questions because
products genuinely answer them differently:

```yaml
# a compiler runs in the build
build:
  tasks:
    compile: { command: "toolchain:run" }

# and its test runner, by the very same command, in the test
test:
  tasks:
    unit: { command: "toolchain:run" }
```

Both are right, and no rule should have to pick. That is exactly what the two alternatives on the table
would have cost. Making every coordinate thematic (`image:build`, `pytest:suite`) would have renamed every
product manifest to say something they already said. Making every coordinate a group name would have
deleted the second axis outright - and would have broken on `vcs:commit` first, because committing
belongs to no single phase.

What the rule removes is neither axis. It is the **third state**: a namespace that reads like a group and
is placed somewhere else. That case is the only one where a reader cannot tell which axis a name is on -
and, before this rule, nothing stopped it from appearing.

### What it costs today: nothing

Measured over both manifests that exist before the rule was written - simplon's own and agile-cockpit's -
**zero** placements violate it. The rule does not rename anything; it writes down what both files already
do, and turns a habit into something the loader holds.

It holds over the **merged** tree, so the tasks the catalogue places itself - `support install`, the
`support git` verbs - are ruled on beside the product's own. A rule the kernel exempted itself from would
be a rule about other people's manifests.

### The refusal

Placing a group-named coordinate anywhere but its group is a load error. It names both coordinates - the
one in the tree and the one in the catalogue - the group that is allowed, and the way out:

> task 'test image' places the coordinate 'build:image', and 'build' is one of the platform's own group
> names. A coordinate that starts with one says where the task belongs, so 'build:image' belongs under
> `ci: build:` and nowhere else - this places it under 'test'. Move the task to `ci: build:
> tasks: image:`. It is then typed `build image` and no longer `test image`, so change that too wherever it is
> named: `depends_on:`, `workflows:`, `by:`, scripts and pages. The names that carry a placement are the platform's groups:
> build, deploy, monitor, release, support, test - the phases of the delivery loop, plus the group that
> supports them

Two details of the scope are worth stating, because both are deliberate:

- **Only the first segment of the path decides.** `support git commit` is in `support`, so a coordinate
  filed one shelf deeper inside its own group is placed correctly - the rule is about which group a task
  runs in, not which shelf it sits on inside one. The message spells that path the way your manifest does
  (`support git`), not the way the tree keys it.
- **A bare `command:` name is outside the rule.** A name without a colon is a command this manifest declares
  itself; there is no namespace to read, and where a product files its own body is its own business.


## How to read a manifest with this in hand

Three questions, in this order, will tell you what any entry is:

1. **Is it under `commands:` or under `tasks:`?** That is template versus placement, and it settles which
   keys are even legal.
2. **Does its `command:` value contain a colon?** That settles where the body comes from - this file, or the
   kernel.
3. **Does it have `depends_on:` instead?** Then it has no body at all; it is a plan, and its steps are
   other tasks in the same tree.

With those three answered, [The manifest](../manifest/) is a description of a file rather than a set of
new ideas.
