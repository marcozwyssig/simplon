"""The manifest `simplon init` writes, as a template (moved down from `cli.bootstrap`, si#1219).

Here and not beside the scaffolder, because `support model migrate` reads it too: it tells a product which comments
are the scaffold's own words. `simplon.cli.bootstrap` fills in the placeholders (`@@PRODUCT@@` and its two others).
"""

MANIFEST = """\
# @@PRODUCT@@ delivery manifest - the single declarative source Simplon
# (simplon.manifest.load) assembles @@PRODUCT@@'s CLI from. Scaffolded by
# `simplon init`. Fill it in: replace the placeholder commands with your real bodies and
# add the tasks that instantiate them.
#
# Sections:
#   product       the product label (shim/manifest name + diagnostics).
#   words         which words the keys are written in; `support manifest migrate` turns older ones into these.
#   commands      the BODIES, each declared once: a bare name -> { impl: "module:function", help }.
#   ci            the TASK TREE's integration half (build, test, release), hung off the one the
#                 kernel's catalogue owns: group -> `tasks:` -> task -> { command: <name>, ... }.
#                 A task is an INSTANCE of a command, so it never writes `impl:` itself.
#   cd            the delivery half: the deployment env matrix (a backend per env) + the default env,
#                 and the env-first groups (deploy, monitor) that run against one of them.
#   support       host preflight and tooling - beside the loop, not a stage of it.
#   layout        where YOUR tree sits: `template: 1` (the directory template) is on, and two optional
#                 keys say where a build runs and where tests live.
product: @@PRODUCT@@
words: 2

# --- the toolchains this product uses (si#525) ---
#   claude  Claude Code: `support install` installs simplon's plugin set (and the launcher does, after it
#           refreshes its deps); `support claude md` writes CLAUDE.md with your own region kept. Add to the
#           set in a `claude:` section (`plugins:`, `exclude:`), or remove `claude` here to turn it off.
#   gh      the GitHub CLI, which the release and git commands use.
# `support toolchain <name>` adds one: python, java, cpp, dotnet, firn (and their commands), claude, gh,
# brew.
# A block list, so adding one inserts a line and rewrites none (si#110).
toolchains:
  - claude
  - gh

# --- where your tree sits (si#250) ---
# `template: 1` is ACTIVE: a fresh product starts on the directory template. The two commented keys
# further down are OPTIONAL and the values shown are the defaults, so a product whose shape is the
# ordinary one leaves them alone and loses nothing. The kernel GENERATES against these facts, and a
# product that arranges its tree differently otherwise gets commands that look right and are not.
#
#   build_root  where inside your tree a containerised command RUNS. This is the question `workdir:`
#               looks like it answers and does not: `workdir:` is the path your tree is MOUNTED at, so
#               naming a subdirectory there relocates the whole tree instead of descending into it. If
#               your Gradle or CMake build root is not the repository root, say so here.
#   template    1 opts into the directory template: sources under src/<technology>/<project>, with the unit
#               and component tests of each in its tests/ and its packaging in pkg/<kind>/; the integration, system and
#               acceptance tests under tests/<level>, outputs under build/. src/README.md names the command that shows
#               your tree against it.
#   tests       the directory holding the tests above the acceptance line - where a merged report lands
#               and where acceptance scenarios are read from.
#
# Nothing here is prescribed: measured across this family, six products have six layouts, and a kernel
# that held them to one would refuse five of them. This section is how you tell it yours.
layout:
  template: 1           # the directory template (si#936): src/<technology>/<project>, tests/<level>
#   build_root: ""        # "" is the product root
#   tests: tests

# --- artifacts: what this product builds and hands over (si#344) ---
# Every entry names its `kind:` (image, directory, nuget, maven, conan, ...); the kernel's commands read one by
# name (`with: { name: app }`). An image only a script of yours builds is `local:`.
# artifacts:
#   app: { kind: image, local: @@PRODUCT@@:local }

# --- product build data (read RAW by your own bodies, IGNORED by the CLI engine) ---
# The CLI engine reads only commands/ci/cd/support and ignores any other top-level section, so your product's
# own build data lives here. Uncomment + extend as the pipeline grows.
# volumes:
#   build_cache: @@PRODUCT@@-build-cache

# THE BODIES. A command is a TEMPLATE: it names a "module:function" the run can import, and it is
# declared exactly once no matter how many tasks run it. Two tasks that differ only in the data
# they run with (`test unit` and `test system`) are two tasks over ONE command, each pinning its own
# values with `with:` - which is why the body is here and the placement is below.
#
# These five are placeholders, one per phase, so a fresh product has a CLI that runs before it has anything
# to run. Each fails and says so. Replace them, in one of two ways:
#
#   - a body the KERNEL has: drop the command here and let the task below name a catalogue coordinate
#     (`command: "test:suite"`). `./@@PRODUCT@@.sh support tasks catalogue` lists them.
#   - a body of YOUR OWN: write a function that returns an exit code into a module under
#     @@PKG_DIR@@/, e.g. `build` in tasks.py there, and name it: `impl: "orchestrator.tasks:build"`.
#     That module is also where a deployment backend of your own is registered (`simplon.adapters.backend`).
commands:
  build:   { impl: "simplon.cli.placeholder:build",   help: "Build the product artefacts (placeholder)" }
  check:   { impl: "simplon.cli.placeholder:check",   help: "Verify the artefacts (placeholder)" }
  up:      { impl: "simplon.cli.placeholder:up",      help: "Deploy the product to the target environment (placeholder)" }
  down:    { impl: "simplon.cli.placeholder:down",    help: "Tear the deployment down (placeholder)" }
  status:  { impl: "simplon.cli.placeholder:status",  help: "Report what is running in the target environment (placeholder)" }

# THE TASK TREE, and it is not this file's invention: the kernel's catalogue declares the CI/CD loop
# - build -> test -> release -> deploy -> monitor, plus support - and every product hangs its tasks
# off those same six slots. That is the whole point: a person moving between two Simplon products finds
# the same groups holding the same general tasks. The first three sit under `ci:`, the two env-first
# ones under `cd:` beside the environments they run against, and `support` stands on its own. A group
# name the catalogue does not declare is refused at load; add it to the platform's catalogue once, for
# everybody, or find the slot it belongs in.
#
# All six are shown here, each with at least one task, because a group is only useful once something
# is in it - and because the loop is easiest to learn on the day the product is empty. A group you
# declare and leave without a single task anywhere under it is a load error naming the group: it is a
# promise nobody kept. So grow a phase by ADDING to the list under its `tasks:`, and if you truly
# have nothing for one yet, delete the group and let the catalogue's default (nothing rendered) stand.
ci:
  build:
    tasks:
      # WHAT YOU PRODUCE: the wheel, the image, the bundle - whatever a later phase hands over.
      build: { command: build }
  test:
    tasks:
      # WHAT YOU CHECK: one task per test object, named after what it tests. Every test says its `level:` (unit,
      # component, integration, system, acceptance) and its `type:` (functional, security, ...), one word or a list,
      # and is refused without them; the name is never read for either. A catalogue command says what it knows:
      # `test:typecheck-python` needs neither key, `test:suite` (a declared pytest suite) needs both.
      #   backend:         { command: "test:suite", level: component, type: functional }
      #   shop-acceptance: { command: "test:suite", level: acceptance, type: functional }
      check: { command: check, level: system, type: functional }
      # THREE WORKFLOWS, DERIVED (si#1167): `ci` runs on every check-in, `release` cuts a version, tests it
      # and publishes it, and a NIGHTLY runs the complete test once a night. Unit and integration levels
      # are plain leaves here, so ci.yml runs them per push; the system and acceptance levels go into one
      # aggregate with `ci: { cadence: nightly }`, which takes them out of ci.yml and into a file of their
      # own (ci-test-nightly.yml), run at 02:17 UTC and on dispatch, never on a pull request:
      #   nightly:
      #     help: "The complete test: system and acceptance."
      #     depends_on: [shop-system, shop-acceptance]
      #     ci: { cadence: nightly, timeout_minutes: 90 }
  release:
    tasks:
      # WHAT YOU HAND OVER. `tag` is the catalogue's own `release:tag`: the BODY lives in the kernel,
      # this line only confirms the placement in your tree. A task with a colon in its `command:` names
      # a catalogue coordinate; one without names one from the `commands:` block above. Its neighbours
      # `release:artifact` and `release:image` need an `artifacts:` entry of the kind they read, so declare those
      # the day you have one.
      tag: { command: "release:tag" }
cd:
  # The deployment environment matrix (#15, folded into the one manifest per #651 strand 1): one env per
  # row, `backend` decides HOW it is realised (`local` today, a cloud backend
  # later). An env-first task runs against ONE env, selected as the
  # outer token; `default` is the implicit one.
  default: dev
  environments:
    dev: { backend: local, description: "Local development environment (the default)." }
  deploy:
    tasks:
      # WHERE IT RUNS. `deploy` and `monitor` are ENV-FIRST in the catalogue, so the environment is the
      # outer token: `@@PRODUCT@@ <env> deploy up` (`dev` below is the default). Every other group takes
      # no env and refuses one.
      up:   { command: up }
      down: { command: down }
      # An AGGREGATE: no body at all, only a plan. The kernel binds it at assembly time and runs its dependency plan build->up as
      # live-streamed `./@@PRODUCT@@.sh <cmd>` steps - a live example, not a dead placeholder. A task
      # is either an instance of a command or a plan over other tasks, never both. `stop_on_failure:
      # false` (the default) runs every planned step and takes the worst rc.
      all:
        help: "Run build then deploy up end to end (the build->up dependency plan)."
        depends_on: [build, up]
        stop_on_failure: false
  monitor:
    tasks:
      # WHAT IT LOOKS LIKE ONCE IT RUNS: health, logs, the version actually deployed. Env-first, like
      # `deploy` - you watch ONE environment.
      status: { command: status }
support:
  tasks:
    # HOST PREFLIGHT AND TOOLING - not a stage of the loop, which is why it sits beside the five
    # rather than among them. `install` is the catalogue's `support:install`, placed the same way
    # `release tag` is above. The catalogue also brings `support git` (commit/push/...) and
    # `support tasks` with no line from you at all - run `@@PRODUCT@@ support tasks catalogue` to see
    # every coordinate it offers.
    install: { command: "support:install" }
"""
