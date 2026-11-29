# si#930: the firn editor runs the product binary of an aggregate project

Status: design, decided by Marco on 2026-11-29 (choice lists in the session that wrote this file). Milestone
M1, lane L4. Follow-up to si#900 (PR #925, in v0.52.0); implements firn#1460's consumer side (firn v0.21.0,
firn docs/05 section 7, adr/0138).

## 1. Intent

Marco 2026-11-29: the VS Code extension is what matters. Since si#900, `support install` gives a product with
`toolchains: [firn]` the extension, a runtime and a `.code-workspace`, but projects with Java functions show
false `E181` errors because one window runs one server with one classpath (cleon-firn: 18 of 53 projects;
arc42's `firn validate` rc 1 with the stock binary). firn v0.21.0 answers it: the editor runs ONE product
binary built over all function-bearing projects, through an aggregate project in the product's workspace.
This ticket makes the kernel produce that aggregate, build its binary on request, and point the workspace at
it, and removes si#900's interim naming of the affected projects.

## 2. Goals, non-goals, anti-goals

Goals:

- The kernel generates the aggregate project (Marco 2026-11-29): three files under `editor/`, derived from
  `firn-workspace.toml` and every listed project whose `firn.toml` names a `[java] registry`, with a
  GENERATED header; the product commits them; a `--check` reports drift.
- A build command builds the product binary (Marco 2026-11-29): a catalogue task that runs
  `firn projects run binary` in the pinned `firn-builder` image at the product root.
- `support install`'s workspace gate points `firn.binary` and `firn.argumentFile` at the aggregate's outputs
  when the product has function-bearing projects, and stops naming those projects.
- A window over all of cleon-firn's projects shows no false `E181`.

Non-goals:

- Building the binary inside `support install` (rejected 5: minutes of Gradle, Docker and its cache on every
  install).
- macOS and Windows: the aggregate binary is a static Linux binary (firn-builder); a non-Linux host with
  function-bearing projects stays without a correct product window until firn ships native builders
  (firn#1133, #1136).
- Jar libraries with Java functions that are not workspace projects (firn docs/05 section 7 says they go on
  the aggregate's runtime classpath; no reachable product has one; reopens when one does).

Anti-goals:

- A generated aggregate that silently misses a function-bearing project (that project's functions stay
  E181 without a word). A project that cannot be read (its `firn.toml` unparsable) is a diagnosis, never
  "has no registry".
- Settings that point at a binary nobody can build, or a gate that reports the workspace green while the
  aggregate's files drift from the projects.
- Hand-built output: the three files are rendered from a firn model instance through `.firnt` templates
  (house rule "generated always through firn"), not assembled as strings in Python.

## 3. Constraints

- firn's recipe (firn session 2026-11-29, recorded on si#930) is normative for the file contents:
  `firn.toml` `name = "editor"`, `model = []`, `templates = []`, `[dependencies]` one
  `<p> = { path = "<relative path from editor/ to the project>" }` per function-bearing project;
  `build.gradle.kts` `plugins { java }`, `val firnSdk: FileCollection by extra`,
  `dependencies { compileOnly(firnSdk); implementation(fileTree("<rel>/build/libs") { include("*.jar") }) }`
  per dependency; `settings.gradle.kts` `rootProject.name = "editor"`.
- The aggregate must be listed in `firn-workspace.toml`, and so must every dependency (E533 otherwise).
- Outputs: `editor/build/firn/firn` and `editor/build/firn/lsp.args`. Workspace settings, relative to the
  workspace file's folder: `"firn.binary": "editor/build/firn/firn"`, `"firn.argumentFile":
  "editor/build/firn/lsp.args"`, `firn.mode` stdio. No project folder's `.vscode/settings.json` may set either.
  A `firn.binary` naming a missing file starts no server; the extension starts it when the build writes it.
- firn v0.21.0 or later carries the aggregate behaviour; cleon-firn pins v0.21.0 already (measured
  2026-11-29); simplon's own pin is si#926 (simplon has no function-bearing projects, so it is unaffected).
- Generated files are committed with the change that causes them; `--check` like `support claude md`.

## 4. The design

### 4.1 The model and the generator

A firn model instance describes the aggregate (its name, its dependencies with their relative paths); the
three files are rendered from it through `.firnt` templates. A support command (name the builder's, in
the `support firn ...` neighbourhood of the catalogue) derives the instance from `firn-workspace.toml` and
each listed project's `firn.toml`, writes `editor/`, and with `--check` writes nothing and reports drift.
`support install`'s firn gates call the same derivation and report drift as a failed gate naming the
command that fixes it (my call: install does not write committed files behind the product's back).

The folder is `editor/` at the product root, beside `firn-workspace.toml` (my call: firn's own example
name; a manifest key to rename it only when a product asks).

`firn-workspace.toml` must list `editor`; the generator adds the entry when it is missing (my call:
"the product writes nothing by hand", Marco's reason for generating) and reports that it did.

A product with no function-bearing project gets no aggregate: the generator writes nothing, deletes nothing
it did not write, and says so.

### 4.2 Building

A catalogue task (name the builder's, e.g. `build:editor-binary`, placed by the scaffold as `build editor`)
runs `firn projects run binary` in the pinned `firn-builder` image at the product root, as the caller, with
the tree at its host path (the build writes absolute paths into `lsp.args`, as `build:model-binary` already
handles). Its rc is firn's; a green build that leaves no `editor/build/firn/firn` is red.

### 4.3 The workspace gate

When the product has function-bearing projects: the workspace's `firn.binary` and `firn.argumentFile` are the
aggregate's outputs (whatever the chosen runtime: on the docker route the aggregate binary still runs on the
host, firn's recipe point 3), and the run says whether the binary exists yet ("build it with `<command>`;
the editor starts the server when it appears"). The si#900 naming of projects whose own binary the editor
does not use goes. When the product has none: unchanged from si#900. A project folder's
`.vscode/settings.json` that sets `firn.binary` or `firn.argumentFile` is a diagnosis naming it.

## 5. Approaches considered

- **Kernel generates, product commits** (picked, Marco 2026-11-29): no hand maintenance, a new
  function-bearing project joins on the next run, drift is visible.
- Product carries `editor/`, kernel checks. Rejected: hand work for every new project.
- Kernel generates into `build/`, nothing committed. Rejected: the aggregate must be listed in the committed
  `firn-workspace.toml`, and an unlisted build is unmeasured.
- Building: **its own build command** (picked) over building in `support install`.

## 6. Left to the builder

- Names of the support command and the build task, and their placement.
- The firn model's shape for the aggregate and where its templates live.
- How "function-bearing" is read from `firn.toml` (`[java] registry` present), with a diagnosis for an
  unreadable one.
- Census entries and docs.

## 7. Acceptance

- In a copy of cleon-firn (v0.21.0): the generator writes `editor/` with the function-bearing projects
  (compare with a count of `[java] registry` in the tree), adds `editor` to `firn-workspace.toml`; `--check`
  is clean after, red after removing one dependency line.
- The build command produces `editor/build/firn/firn` and `lsp.args`; `editor/build/firn/firn validate` in
  arc42 is rc 0 with no E181 (against rc 1 with the stock binary).
- `support install` writes the workspace pointing at the aggregate; the LSP probe through that binary gives
  no E181 on an arc42 file that uses a Java function.
- A real VS Code window over all projects shows no false E181: confirmed on a host with `code` (not this
  one); then firn is told, and firn closes firn#1460.
