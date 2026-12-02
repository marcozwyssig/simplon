# si#930: the firn editor runs the product binary of an aggregate project

Status: draft, for approval. D1 to D4, the six residuals and O1 to O5 decided by Marco on 2026-12-02;
the spec as a whole awaits his approval before building. First draft 2026-11-29 (parked behind si#549). Milestone
M1, lane L4. Follow-up to si#900 (PR #925, in v0.52.0); implements firn#1460's consumer side (firn v0.21.0,
firn `docs/05-project-config.md` section 7 "The editor's binary: an aggregate project", `docs/adr/0138`).

Evidence: the read-only measurement of 2026-12-02 (sources below cite file:line as verified on
`origin/main` at 0c6348b; drift against the measurement is listed in section 10), firn's docs/05 section 7
and adr/0138 at tag v0.21.0, and a shallow clone of cleon-firn `main` taken 2026-12-02.

## 1. Intent

Marco 2026-11-29: the VS Code extension is what matters. Since si#900, `support install` gives a product
with `toolchains: [firn]` the extension, a runtime and a `.code-workspace`, but projects with Java functions
show false `E181` errors because one window runs one server with one binary. firn v0.21.0 answers it: the
editor runs ONE product binary built over all function-bearing projects, through an aggregate project in the
product's workspace (adr/0138 option B1, with F1). This ticket makes the kernel generate that aggregate,
build its binary on request, and point the workspace at it, and removes si#900's interim naming of the
affected projects.

## 2. Goals, non-goals, anti-goals

Goals:

- The kernel generates the aggregate's four files through firn; the product commits them; drift is
  reported (D1).
- A build task builds the product binary with `firn projects run binary` (D2).
- `support install`'s workspace gate points `firn.binary` and `firn.argumentFile` at the aggregate's outputs
  when the product has function-bearing projects, and stops naming those projects (D3).
- A pin too old for the aggregate behaviour is said, not left to show false `E181` (D4).
- A window over all of cleon-firn's projects shows no false `E181`.

Non-goals:

- Building the binary inside `support install` (minutes of Gradle, Docker and its cache on every install).
- macOS and Windows: the aggregate binary is a static Linux binary built in firn-builder; a non-Linux host
  with function-bearing projects gets `NO_ROUTE` from the workspace gate (section 5.3) until firn ships
  native builders (firn#1133, firn#1136).
- Jar libraries with Java functions that are not workspace projects (firn docs/05 section 7, review L6:
  they go on the aggregate's runtime classpath). No reachable product has one; reopens when one does.

Anti-goals:

- A generated aggregate that silently misses a function-bearing project. A `firn.toml` that cannot be read
  is a diagnosis, never "has no registry".
- Settings that point at a binary while the gate reports green over a binary that is not there, or a gate
  green while the aggregate drifts from the projects without anyone being told where drift is checked.
- Hand-built output: the four files are rendered from a firn model instance through `.firnt` templates
  (house rule "generated always through firn", Marco 2026-11-24), not assembled as strings in Python.

## 3. Constraints (normative, from firn v0.21.0)

- Aggregate `firn.toml`: `name = "editor"`, `model = []`, `templates = []`, and `[dependencies]` with one
  `<name> = { path = "<relative path from editor/ to the project>" }` per project that declares
  `[java] registry` (with `kernel_templates = ["javamodel"]`). The key is the project's `name` from its own
  `firn.toml` (E183 otherwise); cleon-firn's names (`applications-actifsource`, `common-xml`) are not its
  folder paths, so the generator reads `name`.
- `build.gradle.kts`: `plugins { java }`, `val firnSdk: FileCollection by extra`,
  `dependencies { compileOnly(firnSdk); implementation(fileTree("<rel>/build/libs") { include("*.jar") }) }`
  per dependency; no `firn gen`, no `firn library`. A missing or stale jar is E184 at build.
  `settings.gradle.kts`: `rootProject.name = "editor"`.
- The aggregate and every dependency are listed in `firn-workspace.toml` (E533 otherwise). Paths are
  relative to `editor/`; cleon-firn's projects are nested (`src/firn/common/xml`), so a dependency path is
  `../src/firn/common/xml`.
- Built by `firn projects run binary` at the product root. Outputs `editor/build/firn/firn` and
  `editor/build/firn/lsp.args` (`lsp` alone when every jar is a source dependency's).
- Settings at workspace level, relative to the workspace file's folder: `"firn.binary":
  "editor/build/firn/firn"`, `"firn.argumentFile": "editor/build/firn/lsp.args"`. A folder that sets either
  itself is read first, so no project folder sets them.
- Before the first build a `firn.binary` naming a missing file starts no server; the extension says so and
  starts the server when the build writes the file. firn's text says the settings are written after the
  first build (review S4); this design writes them at once (O3, decided 2026-12-02) and firn is told.
- Stale binary: `W104` on the changed project's `firn.toml`, cleared by building again.

## 4. Decisions (Marco, 2026-12-02)

### D1. The kernel generates the aggregate through firn; the product commits it (decided 2026-12-02)

The kernel generates `editor/firn.toml`, `editor/build.gradle.kts`, `editor/settings.gradle.kts` and (O2,
decided 2026-12-02) `editor/.gitignore` through firn, rendered in the product's pinned firn image; the product commits them; drift rides the manifest's
existing `generated:` gate (`test generated`, `src/simplon/tasks/generated.py`) and the generator's
`--check`. The folder is fixed as `editor/` at the product root, beside `firn-workspace.toml`.

How (left to the builder in its details):

- A support task (proposal: `support:firn-editor`, placed by the kernel's own tree as `support firn editor`,
  the way `support:claude-md` is placed as `support claude md`, `src/simplon/catalogue.yaml:55-59`) with a
  `--check` param ("report drift and write nothing").
- It derives a model instance (the aggregate's name, its dependencies' names and relative paths) from
  `firn-workspace.toml` and each listed project's `firn.toml`, stages a throwaway firn project with that
  instance, an M2 type and the `.firnt` templates shipped as package data, and runs `firn gen` in the image
  `firnrelease.pinned_tag` names (`src/simplon/adapters/firnrelease.py:101`), the same pin the editor gates
  already follow. The pattern is `test:manifest-model`'s (`src/simplon/tasks/manifestcheck.py:54` `stage`,
  M2 shipped under `simplon/m2`). Whether firn may write a target outside the staged project, or the stage
  is rendered and then copied into `editor/`, is the builder's first measurement.
- The files carry firn's generated header; firn's kept-file behaviour (`W303`, kernel rc `KEPT_RC = 4`,
  `src/simplon/tasks/firngen.py:42`) protects a hand-written file in `editor/` for free.
- `firn.toml` content is now read by the kernel (`name`, `[java] registry`, `kernel_templates`). The
  derived-workflows decision D6 (`docs/superpowers/specs/2026-11-22-derived-workflows-design.md:62, :474`)
  rejected the kernel reading `firn.toml` to FAN OUT projects; this read decides membership, not order, so
  D6's trigger ("a second product needs a kernel-side fan-out") is not hit. The kernel's "reads no
  `firn.toml`" line moves, and the spec says so rather than hiding it.
- si#680 (kernel-written Gradle files for `build:model-binary`, open at measurement time) is the same
  family; a builder coordinates with it but neither waits for the other.

### D2. A build task of its own (decided 2026-12-02)

A new catalogue task `build:editor-binary` runs `firn projects run binary` at the product root. Its image
comes from the command's `with: image:` (firn-builder), like `build:model-binary` (`tasks.firn:1005`,
`firngen.model_binary` at `src/simplon/tasks/firngen.py:120`). As there: the caller's uid, the root mounted
at its own host path (`lsp.args` holds absolute paths), `network` default `none`. A `jobs` param passes
firn's `--jobs` through (docs/05 section 7: the bound is memory). The profile `firn-binary`
(`src/simplon/tasks/profiles.py:504-512`) gains the command, placed `build editor`, so
`support toolchain firn-binary` scaffolds it.

When the workspace gate finds the binary missing and no command places `build:editor-binary`, it fails
with a diagnosis naming how to add one (`support toolchain firn-binary`, or a manifest command with
`task: build:editor-binary` and `with: image: ghcr.io/marcozwyssig/firn-builder:<tag>`).

### D3. The workspace gate chooses by `[java] registry` (decided 2026-12-02)

The gate chooses by projects with a `[java] registry`, read from each listed `firn.toml`, not by `*.java`
files. Measured on cleon-firn: 19 projects have a registry; si#900's `java_projects`
(`src/simplon/tasks/firneditor.py:295`) finds 18 with `.java` files. The difference is
`src/firn/applications/actifsource`: a registry, `kernel_templates = ["javamodel"]`, `[target.java] path =
"java"`, and no `build.gradle.kts` and no checked-in Java.

- With any registry project: `firn.binary` = `editor/build/firn/firn`, `firn.argumentFile` =
  `editor/build/firn/lsp.args`, on every runtime route including docker (the docker script,
  `firneditor.docker_script` at `firneditor.py:110`, holds no product functions; firn's recipe point 3).
- Without: si#900's behaviour unchanged. Its interim Java naming goes: `JAVA_ISSUE`
  (`firneditor.py:256`), `java_projects` (`:295`), the "uses the stock firn for" detail (`:361-363`), and the
  tests in `src/tests/test_firneditor.py` that assert them.
- A registry project without `build.gradle.kts` (cleon-firn's `applications/actifsource`) is a diagnosis.
  That it can never produce a jar (E184 at the aggregate) is inferred from the tree and firn docs/05
  section 6, not run; acceptance step 1 measures it. If `firn projects run binary` builds that project's
  jar without a `build.gradle.kts`, the diagnosis is wrong and goes before it ships.
- A project folder's `.vscode/settings.json` setting `firn.binary` or `firn.argumentFile` is a diagnosis
  naming the file and line. Detected by the key text, not by `json.loads`: VS Code's settings files are
  JSONC (comments, trailing commas), and a parse failure there must not become "could not tell". Measured:
  cleon-firn has no `.vscode` folder at all.

### D4. The pin is new enough (decided 2026-12-02)

When function-bearing projects exist and the pinned firn tag (`firnrelease.pinned_tag`) is older than
v0.21.0, the workspace gate fails with a diagnosis naming the pin, the commands at that tag, and v0.21.0.
Kept separate from si#926 (simplon's own `firn:v0.11.0` pin: simplon has no function-bearing projects, so
the aggregate path is a no-op for it). Both tags are checked (O5, decided 2026-12-02): the firn tag and
the firn-builder tag of the command placing `build:editor-binary`, each against v0.21.0, because the
window's language server is the builder's version and `firnrelease._firn_tag` matches only
`ghcr.io/marcozwyssig/firn`.

Kind: **diagnosis**. On v0.19.0 and v0.20.0 the aggregate builds but the editor lacks F1 (each project with
its own `lsp.args`) and the `E181`/`W104` labels, so the window shows the false `E181`s this ticket exists to
remove, under a green kernel: what was said would not have worked. It forbids nothing a product could
legitimately want, since the only effect it refuses is the defect itself.

Not the first ordering on tag values, contrary to the measurement: `profiles._below(version,
BUILDER_SINCE)` (`src/simplon/tasks/profiles.py:533, 543-553`) already orders firn versions when
`support toolchain firn-binary` scaffolds. The new check reuses that parse (`v` prefix, dot-separated
integers). A tag that does not parse is NOT "new enough": `_below` passes it ("the registry is the judge"),
which is right for an image pull and wrong here, where nothing downstream judges it. It fails the gate
with its own sentence ("cannot tell whether firn <tag> carries the aggregate behaviour of v0.21.0"). Cost
of that line, measured over every reachable manifest: every `ghcr.io/marcozwyssig/firn*` pin is `vX.Y.Z`
(cleon-firn `v0.21.0`; simplon `v0.11.0`); `firn-toolchain:25` is another repository `_firn_tag` does not
match. That the extension gate's release lookup (`firnrelease.read(tag)`) already fails for a tag with no
GitHub Release is inferred, not measured.

## 5. The residuals (decided 2026-12-02, the measurement's recommendation for each)

None was contradicted by the code or by firn's docs at v0.21.0. Neighbouring facts the residuals do not
cover are decided in section 9 (O1 to O5).

1. **Which firn renders**: the product's pinned firn image (D1). `support install` does not render: it
   checks that the four files are present and points at `support firn editor --check` (and `test
   generated`) for drift. Install's gates are skipped on the container route and in CI
   (`hostinstall.machine_skip_reason`, `firneditor.py:408`), so install was never where drift is caught.
2. **Build image**: the command's `with: image:` (D2); no command placing the task is a diagnosis naming
   how to add one.
3. **Function-bearing projects but no `firn-workspace.toml`**: a diagnosis naming the file. Kind:
   diagnosis, because `firn projects run binary` needs `firn-workspace.toml` listing the aggregate (docs/05
   section 7, E533): without one nothing the kernel writes could be built. Reachable population: 0 of the
   eight reachable products (only cleon-firn has function-bearing projects, and it has the file).
4. **Drift where install is skipped**: the manifest's `generated:` entries. When the aggregate is in use
   and no `generated:` entry names `editor/` (or a file in it), the generator and the workspace gate say so
   (a note, not a failure). Reading the section must tell "no section" (note) from "a section that does not
   parse" (failed): `generated.entries_of` raises on a missing section (`generated.py:69-75`), so the gate
   reads it tolerantly rather than calling that. Measured: cleon-firn's manifest has no `generated:`
   section today.
5. **Retiring**: with no function-bearing project left, the generator deletes only the files in `editor/`
   that carry its generated header, leaves any other file, and says which it left. Refusing a hand-made
   `editor/` would be an expression rule with no measured cause, so it is not one. The `editor` line in
   `firn-workspace.toml` is the product's (O1): the generator says to remove it, and edits nothing.
6. **`editor` in the `.code-workspace`**: a visible folder. Folders are `projects()`
   (`firneditor.py:269`), so it appears as soon as `firn-workspace.toml` lists it; no filter is written.

## 6. Outcomes: "nothing to do" versus "failed"

Every outcome below has its own words and its own rc or gate state; none shares a value with another
meaning.

Generator (`support firn editor`, `--check`):

| situation | rc | says |
|---|---|---|
| no listed project has a registry, no headed file in `editor/` | 0 | nothing to generate, with the number of projects read |
| no registry, headed files present | 0 (with `--check`: 1) | removed them / would remove them; names any un-headed file left |
| files rendered and identical | 0 | current |
| files written | 0 (with `--check`: 1, names the files) | what changed |
| a listed `firn.toml` missing or unparsable | 1 | the file and the parser's reason; never "no registry" |
| registry project without `build.gradle.kts` | 1, nothing written | the project and both ways out |
| function-bearing projects, no `firn-workspace.toml` | 1 | residual 3 |
| `firn-workspace.toml` does not list `editor` | 1 | the exact line to add (O1) |
| no firn pin, or several (`pinned_tag`) | 1 | `pinned_tag`'s existing sentences |
| firn or docker fails | firn's rc, named by `FIRN_CODES`/`DOCKER_CODES` | never 0 |
| firn keeps a hand-written file (`W303`) | 4 (`KEPT_RC`) | the file |
| no `generated:` entry names `editor/` | unchanged | a note (residual 4) |

Build (`build:editor-binary`):

| situation | rc |
|---|---|
| no `editor/firn.toml` | 1: "no aggregate; `support firn editor` writes it" (never a green "nothing to build": a placed build that built nothing is not green) |
| firn's rc non-zero | firn's rc, named |
| firn green, no `editor/build/firn/firn` | 1 (simplon's verdict, as `model_binary` does at `firngen.py:149-152`) |
| firn green, binary there | 0 |

Workspace gate (`support install`, firn workspace):

| situation | state |
|---|---|
| a listed `firn.toml` unreadable | FAILED "could not tell which projects carry Java functions" (not "none") |
| no registry project | si#900's outcomes, unchanged |
| registry project, no `firn-workspace.toml` | FAILED (residual 3) |
| firn tag or firn-builder tag below v0.21.0, or unparsable | FAILED (D4, O5) |
| `firn-workspace.toml` does not list `editor` | FAILED, naming the exact line to add (O1) |
| registry project without `build.gradle.kts` | FAILED (D3) |
| `.vscode/settings.json` in a project sets either key | FAILED, file and line |
| any of the four aggregate files missing | FAILED "run support firn editor" |
| binary missing | FAILED, naming the build command, or (none placed) how to add one (D2). The settings are written anyway (O3). Binary missing is not green |
| binary there, `lsp.args` missing | FAILED (a build that wrote a binary and no argument file is broken) |
| non-Linux host | NO_ROUTE (non-goal; names firn#1133/#1136) |
| written and git-ignored, binary and `lsp.args` there | PRESENT or INSTALLED, detail notes residual 4 when it applies |
| written but not git-ignored / tracked | FAILED, as si#900 (`firneditor.py:350-359`) |

Runtime gate in the aggregate case (O4, decided 2026-12-02): SKIPPED with "the editor runs
editor/build/firn/firn"; `--firn-runtime` is then ignored with a line saying so, and the workspace gate does
not wait for a runtime binary. SKIPPED is its own state and words, not PRESENT.

## 7. Refusals and the census

Every new refusal is a **diagnosis**: in each case what was said could not have worked (the build or the
window fails), the message names where and the way out. No expression rule is added.

| refusal | kind | why that kind | census |
|---|---|---|---|
| `firn.toml` unreadable | diagnosis | "could not tell" would otherwise read as "none" | outside: decided on disk |
| registry project without `build.gradle.kts` | diagnosis | no jar, E184 (inferred, acceptance measures) | outside: disk |
| `.vscode/settings.json` sets a key | diagnosis | a folder setting is read first and breaks the window (docs/05 s7) | outside: disk |
| registry projects, no `firn-workspace.toml` | diagnosis | `firn projects run binary` cannot build an unlisted aggregate | outside: disk |
| `firn-workspace.toml` does not list `editor` (O1) | diagnosis | an unlisted aggregate is not built (E533) | outside: disk |
| firn or firn-builder pin below v0.21.0, or unparsable (D4, O5) | diagnosis | v0.19/v0.20 give the false `E181` under a green kernel | outside if placed after the registry read (it needs one); see below |
| no command places `build:editor-binary` | diagnosis | the gate cannot name a build that does not exist | outside: only reached after a disk read (binary missing) |
| aggregate files missing / binary missing / `lsp.args` missing | diagnosis (gate state) | | outside: disk |
| build: no `editor/firn.toml`; green build with no binary | diagnosis (run time) | | outside: run time |

Census implications (`src/tests/test_refusal_census.py`):

- The population is load-time refusals reached from the two manifest seams with nothing consulted in
  between. All of the above are decided on disk or at run time, so they join no census entry, as
  `test_refusals_decided_on_disk_are_outside_the_population` (`:3170`) states for that class. That holds
  only if D4's comparison sits after the registry read (in the workspace gate or the generator). Placed
  inside `firneditor._pinned`, which the walk enters, it becomes a load-time refusal: it then needs a
  `DIAGNOSIS` entry beside `pinned_tag`'s three (`:1491-1493`), and `RETURNS_THE_DOCUMENT`'s reason for
  `_pinned` (`:264-267`, "whose refusals are decided on disk") must be rewritten. The builder picks the
  placement and the census follows; it does not stay silent.
- The generator reads the manifest (the pin). A new module that calls `manifest_data()` is either walked or
  named in `READS_INLINE` with its reason (`test_every_module_that_reads_the_manifest_is_accounted_for`,
  `:2301`). Recommended: it obtains the pin through `firneditor._pinned` (or a shared walked helper) so the
  walk sees the existing `pinned_tag` refusals and no new READS_INLINE entry is needed.
- `build:editor-binary` takes its image as a param from `with:`, like `firngen` (already in
  `BORROWS_A_READER` for `toolchain.invocation`); a body in `firngen.py` needs no new entry, a body in a new
  module does.
- The published counts on `with-what/rules.md` are computed by the census; no count is typed here.

## 8. Acceptance

Product-side prerequisites, to tell cleon-firn (measured on its `main`, 2026-12-02):

- **Its `.gitignore` has no `*.code-workspace` line** (no line contains "workspace"), and no workspace file
  is committed. si#900's workspace gate therefore fails on cleon-firn with "written but not git-ignored; add
  the line /cleon-firn.code-workspace to .gitignore" until the product adds it. This predates si#930 and
  blocks its acceptance.
- Its `.gitignore` ignores `/build/` (root only) and `/src/firn/*/*/build/`, so `editor/build/` is not
  ignored by it; the generated `editor/.gitignore` covers it (O2), so no product line is needed.
- **It adds `editor` to its `firn-workspace.toml`** (O1): the kernel only names the line.
- `applications/actifsource` has a registry and no `build.gradle.kts`: D3's diagnosis fires there unless
  step 1 shows firn builds it anyway.
- `generated:` entries for `editor/` (residual 4), a command placing `build:editor-binary` with
  `firn-builder:v0.21.0`, and a bump of its kernel pin.

Steps, on a simplon release carrying si#930 (cleon-firn runs simplon 0.49.0 and firn v0.21.0 today,
`deploy/provision/orchestrator/requirements.txt:12`, `cleon-firn.yaml:86-130`):

1. Before coding the D3 diagnosis: in a copy of cleon-firn, run `firn projects run binary` and see whether
   `applications/actifsource` yields a jar.
2. `support firn editor` writes `editor/` with one dependency per `[java] registry` in the tree (compare
   with a count computed from the tree, not typed); `--check` is clean after, red after deleting one
   dependency line; `test generated` with the new entries is green, red after a hand edit.
3. `build editor` produces `editor/build/firn/firn` and `lsp.args`; `editor/build/firn/firn validate` in
   arc42 is rc 0 with no `E181` (against rc 1 with the stock binary).
4. `support install` writes the workspace with the aggregate's settings; the gate is red before step 3
   (binary missing) and green after; the LSP probe through that binary gives no `E181` on an arc42 file
   that uses a Java function.
5. Staged failures, kept apart from the real run: an unparsable `firn.toml`, a pin set to v0.20.0, a
   `.vscode/settings.json` with `firn.binary`, a removed `firn-workspace.toml`; each is red with its own
   sentence.
6. A real VS Code window over all projects shows no false `E181`: on a host with `code` (not this one);
   then firn is told and closes firn#1460.

## 9. Decisions O1 to O5 (Marco, 2026-12-02)

Raised by this spec as open decisions; each decided as recommended. The options not taken are in
section 10 with their reopen triggers.

**O1. The product adds `editor` to `firn-workspace.toml` (decided 2026-12-02).** The file is hand-written
(cleon-firn's says "A project the import adds or removes is added or removed here"), and `test generated`
cannot see an edit to it, since its entries name `editor/`. When the line is missing, the generator and the
workspace gate fail with a diagnosis naming the exact line to add (`"editor",` in `projects`). The kernel
does not edit the file. Retiring says to remove the line.

**O2. The generator writes a fourth file, `editor/.gitignore` (decided 2026-12-02).** It holds `/build/`
and `/.gradle/`, as cleon-firn's own projects each carry one. Without it, `test generated` after a local
build sees untracked files under `editor/` and reports them stale (`generated._untracked`,
`generated.py:106`). D1 is four generated files; nothing is asked of the product's `.gitignore`.

**O3. The workspace settings are written at once (decided 2026-12-02).** As soon as registry projects
exist, `firn.binary` and `firn.argumentFile` point at the aggregate's outputs. The gate stays FAILED until
the binary exists and names the build command; the extension starts the server when the build writes the
binary, so no second `support install` is needed. This departs from firn docs/05 section 7 (S4, "written
after the first build"); firn is told.

**O4. The runtime gate reports SKIPPED when the aggregate is in use (decided 2026-12-02).** Its binary or
docker script is then used by no window (`firneditor.py:203`, `:441-449`). The reason is stated ("the editor
runs editor/build/firn/firn"); `--firn-runtime` is ignored with a line saying so. A green gate for an unused
binary would be presence reported as capability.

**O5. D4 checks both tags (decided 2026-12-02).** The firn tag (`firnrelease.pinned_tag`) and the
firn-builder tag of the command placing `build:editor-binary`, each against v0.21.0, as a diagnosis. The
window's language server is the builder's version, and `firnrelease._firn_tag` matches only
`ghcr.io/marcozwyssig/firn`, so a mismatch would otherwise pass unnoticed. Measured: cleon-firn pins both at
v0.21.0. Census: the builder tag is read from the manifest; if the comparison sits in a function the walk
enters, it needs a `DIAGNOSIS` entry (section 7).

## 10. Rejected alternatives, each with the trigger that reopens it

- **Python string templates for the four files.** Rejected: house rule 2026-11-24. Reopens if the
  builder measures that firn can neither write the target nor render into a stage that is copied.
- **Product writes `editor/` by hand, kernel only checks.** Rejected: hand work for every new
  function-bearing project. Reopens when a product needs an aggregate the kernel cannot derive (a jar
  library with functions, L6).
- **Generate into `build/`, nothing committed.** Rejected: the aggregate must be listed in the committed
  `firn-workspace.toml`. Reopens if firn builds an aggregate the workspace does not list.
- **Render with the kernel's own firn image.** Rejected: the kernel pins `firn:v0.11.0` (si#926), older
  than the aggregate behaviour, and the product validates with its own. Reopens if the kernel's pin is
  kept at or above every consumer's.
- **`support install` renders to check drift.** Rejected: Docker on every install, and install is skipped
  where drift matters (CI). Reopens if a consumer with the aggregate declares no `generated:` entry and
  drift is measured reaching main.
- **Build in `support install`.** Rejected: minutes of Gradle and Docker per install. Reopens if firn ships
  a host-native builder whose aggregate build fits install's time.
- **Reuse `build:model-binary` with `cwd: editor`.** Rejected: it runs `gradle firnBinary` in one folder and
  does not build the dependencies first. Reopens if firn's `firnBinary` builds dependencies itself.
- **Derive the firn-builder image from the firn pin.** Rejected: a second source for an image reference the
  manifest already pins. Reopens with the derived-workflows work (si#787-#789) if images become derived.
- **Detect by `*.java` files (si#900).** Rejected by D3: misses a project whose Java is generated at build
  time (actifsource). Reopens if firn's recipe stops keying on `[java] registry`.
- **Detect by the `editor/` folder on disk.** Rejected: a stale folder keeps pointing at a dead binary, and
  "could not tell" cannot be told from "none". Reopens never on its own; only with a different detection
  rule from firn.
- **`--firn-runtime aggregate` per host.** Rejected: the project data decides, not the host. Reopens if a
  product wants the stock window on purpose.
- **A manifest key for the folder name.** Rejected: one consumer, no collision measured (cleon-firn has no
  `editor` path). Reopens when a product has an `editor/` of its own or asks.
- **Create `firn-workspace.toml` when missing (residual 3).** Rejected: a committed file written by guess.
  Reopens when a reachable product has function-bearing projects and no workspace file.
- **Refuse a hand-made `editor/` (residual 5).** Rejected: an expression rule with no measured cause.
  Reopens if a hand-made `editor/` is measured breaking the generator.
- **Hide `editor` from the `.code-workspace` (residual 6).** Rejected: visible shows why a build is
  needed. Reopens on a consumer's complaint.
- **The generator inserts `editor` into `firn-workspace.toml` (O1 A).** Rejected: an in-place Python edit
  of a hand-written file, invisible to `test generated`, and retiring would need a marker. Reopens if
  products are measured forgetting the line after the diagnosis named it.
- **The kernel generates `firn-workspace.toml` whole (O1 C).** Rejected: takes over a file firn's import
  writes to. Reopens if firn stops writing it.
- **The product ignores `editor/build/` in its own `.gitignore` (O2 A).** Rejected: a line per product and
  one more gate check for something a generated file makes impossible to miss. Reopens if firn refuses or
  overwrites a `.gitignore` inside a project folder.
- **Write the settings only after the first build (O3 B, firn's S4 wording).** Rejected: a second
  `support install` after the build, and the false `E181`s stay visible meanwhile. Reopens if the extension
  is measured not starting the server when the binary appears.
- **Runtime gate unchanged in the aggregate case (O4 A).** Rejected: work and a green line for an unused
  binary. Reopens if a non-editor use of the runtime binary appears.
- **D4 checks the firn tag only (O5 A).** Rejected: firn `v0.21.0` with `firn-builder:v0.20.0` would pass
  and show the false `E181`. Reopens never while the builder decides the server's version.
- **Require the builder tag to equal the firn tag (O5 C).** Rejected: an expression rule; a newer builder is
  legitimate. Reopens if a builder/firn version skew is measured breaking a build.
- **Fold D4 into si#926.** Rejected: si#926 pins simplon's own project, which has no function-bearing
  projects, and constrains no product. Reopens never: the two pins answer different questions.

## 11. Measurement drift (2026-12-02 measurement against `origin/main` 0c6348b and cleon-firn `main`)

- `build:model-binary` is at `tasks.firn:1005`, not `:1102`.
- `FIRN_CODES` is at `firngen.py:47-60`, not `:35-48`; `_run` at `:178`, not `~:195`.
- The `firn-binary` profile is at `profiles.py:504-512`, not `:507-511`.
- "First ordering rule on tag values" is wrong: `profiles._below`/`BUILDER_SINCE` (`:533`, `:543-553`)
  orders firn versions already.
- cleon-firn has 53 `firn.toml` files, all listed in its `firn-workspace.toml`; the measurement said 54.
- Not in the measurement: cleon-firn has no `generated:` section; its `.gitignore` does not ignore
  `editor/build/` (O2, now covered by the generated `editor/.gitignore`); `firnrelease._firn_tag` does not
  match `firn-builder` (O5, so D4 reads the builder tag separately); `generated.entries_of` raises on a
  missing `generated:` section (`generated.py:69-75`, so the gate reads it tolerantly, residual 4); cleon-firn has no
  `.vscode` folder (the measurement left this unchecked).
