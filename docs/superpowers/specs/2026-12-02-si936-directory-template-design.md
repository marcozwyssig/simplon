# Directory template: `src/<technology>/<project>`, mirrored under `build/`

Status: design, 2026-12-02. Two deliverables: a simplon kernel change (si#936) and a netctl
migration in slices (M18 tickets).

## Intent

Every product in the family should have the same shape, so that a reader, a gate or a generator finds
sources, tests and build output without first learning the product:

```
src/<technology>/<project>/          code, tests/<level>/, pkg/, api/
build/<technology>/<project>/        everything built from it
tests/                               acceptance/ and system/ ONLY
docs/  deploy/                       top level, not projects
```

simplon owns the template: it scaffolds it for a new product and it can CHECK any product against it.

## Goals

- `simplon init` scaffolds the template for a new product.
- An existing product declares, path by path, where it deviates. The kernel then knows where things
  actually are (gates and generators read the declaration) and can report how far a product is from
  the template.
- A check with exactly two valid states per template path: conformant, or declared. An undeclared
  deviation is a finding.
- netctl migrates in slices; each slice deletes one declaration entry. The migration is done when the
  netctl `layout:` section carries no deviation.

## Non-goals

- Forcing existing products to migrate. cleon (Eclipse shape) and asbundle (no `src/`) stay valid
  permanently as declared deviations.
- Migrating `lib/platform`. It is its own product (git submodule); it migrates or declares on its own.
- Moving tool-owned generated trees that the tool dictates (see Constraints, Vaadin).

## Anti-goals

- A refusal. The kernel never refuses a manifest or a tree because of the template. si#250's
  "declared, not prescribed" stays true: the template changes the DEFAULT, the declaration stays the
  mechanism. A design that makes cleon or asbundle fail a kernel gate is a failure even if it works.
- A boolean "does not follow the template" escape hatch. It would make the check uninformative and the
  migration unmeasurable.
- Re-reversing #865: the Vaadin/Hilla frontend stays inside the `web` module.

## Constraints

- si#250 (`simplon/manifest/layout.py`) struck `sources:` because no kernel code read it. The checker
  introduced here IS that reader, plus the gates/generators that resolve paths through it. Every new
  key must have a reader in the same release (si#48 rule).
- si#314 (`simplon/manifest/outputs.py`): `output:` is a value (default `build`) with kinds
  `cpp, dotnet, java, python, docker, docs, logs, site`. Container images are a pointer at
  `<output>/docker/image.txt`. This design extends `<output>/<kind>/` to `<output>/<kind>/<project>/`
  for the language kinds; `docs`, `site`, `logs`, `docker` stay as they are.
- The spelling `tests` is already decided (owner, 2026-09-16). netctl has NO `layout:` section today;
  its `test/` paths are declared piecemeal elsewhere in `netctl.yaml`: `suites.reports: test/reports`
  and each gate's `suite:` path. The checker must read those existing declarations too, not only
  `layout:`, or slice 1 reports them as undeclared.
- Kernel exceptions that today contradict the template and must be resolved in the kernel change:
  reports written to `tests/reports` (must go under `build/`), suite venvs inside the suite directories
  (must go under `build/`), docs fixed at `build/docToolchain` (becomes `build/docs`, or is declared).
- Vaadin writes `web/src/main/frontend/generated/`, `vite.generated.ts`, `types.d.ts` and
  `src/main/bundles/` inside its npmFolder. These are tool-dictated; they stay where Vaadin puts them
  and are listed in the declaration as permanent tool-owned paths, not as migration debt.

## Decisions taken with the owner (2026-12-02)

1. **Scaffold default + declared deviation.** New products get the template; existing ones declare
   where they deviate. No refusal.
2. **Technology = the build tool that owns the project.** The frontend is built by Gradle, so it stays
   in `src/java/netctl/web`. Orchestrator and labgen are Python projects: `src/python/orchestrator`,
   `src/python/labgen`.
3. **Tests inside a project are uniform:** `<project>/tests/<level>/` (`unit`, `integration`,
   `component`, ...), for every technology. Gradle gets explicit sourceSets per level (netctl already
   does level-on-top today). Top-level `tests/` holds only `acceptance/` and `system/`.
4. **Declaration is path by path in the existing `layout:` section** (approach 1 below).
5. **Kernel defaults change through an opt-in marker, not a hard switch.** A manifest without
   `layout: { template: 1 }` keeps today's kernel defaults (`tests/reports`, suite venvs in the suite
   directories, `build/docToolchain`) unchanged, so no existing product changes behaviour on a blind
   bump; a silently moved report path would empty the CI upload without an error. `simplon init`
   writes the marker for every new product, and only there the template paths are the defaults. An
   existing product switches by setting the marker itself. This is NOT approach 3: the marker selects
   the default set, it is not a list of exemptions; deviations are still declared path by path.

## Approaches considered

1. **Path-by-path mapping in `layout:`** (CHOSEN). Each entry maps a template path to the actual path:

   ```yaml
   layout:
     tests: test
     projects:
       java/netctl: src/netctl/src/java
       python/sidecar: src/sidecar/src/python
     project_tests:
       java/netctl: src/netctl/test
       python/sidecar: src/sidecar/test
   ```

   Checkable, tells the kernel where things are, each slice removes exactly one entry. Cost: the
   vocabulary grows by one key per template part.
2. **A boolean `layout: { template: false }` plus prose.** Rejected: not checkable, no measurable
   migration, the kernel still guesses.
3. **Template version + exempted rule ids** (`template: 1`, `exempt: [tests-at-root, ...]`). Rejected:
   checkable, but the ids do not say WHERE things are, so gates and generators still could not
   resolve paths; and the checker has to carry a rule catalogue.

## What a project contains (template)

```
src/<technology>/<project>/
  <code>                    e.g. Gradle modules domain/ application/ ..., or a Python package
  tests/<level>/            unit/, integration/, component/
  pkg/                      Dockerfile and entrypoints for the project's image
  api/                      contracts the project PROVIDES (e.g. device.proto at the sidecar)
```

## netctl mapping (target)

| Today | Target |
|---|---|
| `src/netctl/src/java/<module>` | `src/java/netctl/<module>` |
| `src/netctl/test/<level>/java/<module>` | `src/java/netctl/tests/<level>/<module>` |
| `src/netctl/pkg` | `src/java/netctl/pkg` |
| `src/netctl/api` | `src/java/netctl/api` |
| `src/sidecar/src/python` | `src/python/sidecar` |
| `src/sidecar/test/unit` | `src/python/sidecar/tests/unit` |
| `src/sidecar/{api,pkg}` | `src/python/sidecar/{api,pkg}` |
| `deploy/provision/orchestrator/{src,test}` | `src/python/orchestrator` (+ `tests/unit`) |
| `deploy/provision/labgen/{src,test}` | `src/python/labgen` (+ `tests/unit`) |
| `test/acceptance`, `test/system` | `tests/acceptance`, `tests/system` |
| `test/system/test/unit/python` (lab-free unit level of the suite) | `tests/system/tests/unit` |
| `test/reports` | `build/reports` |
| Gradle `<module>/build` | `build/java/netctl/<module>` |
| Playwright output under `web/src/main/frontend/e2e` | `build/java/netctl/web/e2e` (spec files stay) |
| `deploy/env/dev` (rendered dev lab) | stays: `deploy/env/*` is deployment config, not build output; the RENDERED artefacts for non-dev instances already go to `build/instances/<id>` |
| images without `build/docker/image.txt` | write the pointer per si#314 |
| `deploy/provision/{builder,compose,runner,sonatype,lab}` | stay under `deploy/` (not projects) |

## netctl migration slices (proposed order)

Each slice: move, adjust every path reader, delete one `layout:` entry, gates green.

1. **Declare today's shape** in `netctl.yaml` `layout:` once the kernel reads it: a MARKER-FREE
   declaration (`projects`, `project_tests` and `tests` only; no `template: 1`), so no default moves. The
   check reports zero undeclared deviations. Baseline. `template: 1` is set in the later slice that changes
   `docToolchainConfig.groovy`'s `outputPath` to `build/docs` and accepts the suite-venv move to
   `build/venvs/suites/`, because the marker moves the docs output and the suite venvs together.
2. **Top-level `tests/`**: `test/` -> `tests/`, reports to `build/reports`.
3. **Sidecar** -> `src/python/sidecar`.
4. **Orchestrator + labgen** -> `src/python/*`. Touches `netctl.sh`, the venv bootstrap and CI.
5. **Java** -> `src/java/netctl`, tests to `tests/<level>/<module>`. Touches `settings.gradle.kts`,
   the composite with `lib/platform`, Dockerfiles, CLAUDE.md, arc42 docs.
6. **Build outputs** -> `build/java/netctl/<module>`, Playwright, image pointers.

Slices 2 to 6 are independent of each other once slice 1 exists; the order is by risk (smallest first,
Java last because it touches the most readers).

## simplon change (si request)

- `layout:` gains the path-mapping keys (`projects`, `project_tests`, `outputs`; `projects` and not `sources`, because the top-level `sources:` section (si#873) already means git submodules),
  each with a reader in the same release. Only the layout report (`support layout`) reads `projects` and
  `project_tests` in this release; generators (e.g. the build-file generator's `src/<name>/` assumption) follow
  in a later ticket.
- `simplon init` scaffolds the template.
- A layout check (command name and whether it is a gate or a report: builder's call) that lists, per
  template path, conformant / declared / undeclared.
- Resolve the kernel's own contradictions listed under Constraints (reports, suite venvs, docs dir)
  behind the `template: 1` marker (decision 5): new defaults with the marker, old defaults without.
- Gates and generators that today assume a path resolve it through `layout:`.
- simplon's own repository either conforms or declares (it writes docs into `src/site/content/` for
  hugo; that is a declared deviation).

## How the checker finds what to check (builder check, my call)

- It inspects only the template's own locations: `src/`, the top-level `tests/`, and `<output>/`.
  Root files (`mypy.ini`, `netctl-lab.html`, ...) and `docs/`, `deploy/`, `lib/` are not checked.
- A project is `src/<technology>/<project>` with `<technology>` one of the kernel's language kinds
  (`cpp, dotnet, java, python`), or a `projects:` entry. Anything else directly under `src/` that no
  entry declares is an undeclared deviation.
- A `projects:` value may name a parent directory for a whole family of projects, so cleon declares its
  Eclipse plugins in one line instead of one per plugin.
- asbundle (no `src/`, no `tests/`) has nothing to check and is trivially conformant.
- The check is a REPORT, not a gate. A gate would turn every family product red on its next simplon
  bump until it declares, which the anti-goal forbids.
- `lib/` (submodules such as `lib/platform`) is not a project of the product and is invisible to the
  check, including its Gradle build dirs.
- The build-output mapping is per project, not per module.

## Delivery (my call)

- The simplon change is built in the simplon repository as its own plan and release; the netctl plan
  starts after netctl bumps to that release. Slice 1 depends on it, slices 2 to 6 depend on slice 1.
- Slice 4 moves the orchestrator with the kernel's supported path (`simplon init --orch-dir
  src/python/orchestrator`, regenerating the launcher), not by hand-editing `netctl.sh`. The
  orchestrator venv is an environment, not a build output: it moves with the orchestrator and is
  ignored, not relocated to `build/` (that would also touch `lib/platform`'s `launch.sh`).

## Left to the builder

- Exact key names in `layout:` beyond the shape shown above.
- Name and form of the check command.
- Whether `git mv` per slice or a scripted move; the history-preserving choice is preferred.
- How Gradle sourceSets express the per-level test directories.
