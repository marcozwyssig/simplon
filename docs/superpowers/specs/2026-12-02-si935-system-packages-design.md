# si#935: system packages as a declared requirement

Status: approved by Marco 2026-12-02. Written 2026-12-02 from a read-only measurement of ten repositories (appendix A)
and from the code on main at 0c6348b. The three choices in section 9 are decided (Marco, 2026-12-02); the rest
was approved as a whole the same day. Demand: biz-cockpit (biz-cockpit#395), the cause behind si#934.

## 1. Intent

WeasyPrint, installed by uv, loads C libraries through cffi at import time. biz-cockpit types the four Debian
packages it needs twice by hand (`src/backend/pkg/Dockerfile:20-21`, `deploy/provision/ci/Dockerfile:20-21`,
byte-identical), and the dev host gets none of them: on its Proxmox LXC the backend worker of `deploy dev`
dies with "cannot load library 'libpango-1.0-0'" while the group looks up (si#934). On macOS the same need is
Homebrew's `pango`, and the manifest already carries a Homebrew prefix typed into an `env:` line for it
(biz-cockpit.yaml:462, `DYLD_FALLBACK_LIBRARY_PATH`).

Marco 2026-11-29: "Das sollte weiterhin über requirements laufen. Unabhängig docker oder venv." The run-time
system packages are a requirement the product declares once; the kernel meets it on the host (`support
install`) and hands it to the image (`build:image`). The form is the kernel's.

## 2. Goals, non-goals, anti-goals

Goals:

- One manifest declaration of the system packages a product's code needs at run time, per package manager.
- `support:install` meets it on the host, or says in one line why it cannot and what to run instead.
- `build:image` hands the same list to the Dockerfile, so a Dockerfile names no package of that list.
- biz-cockpit's backend Dockerfile carries no copy, and its host gets pango through `support install`.

Non-goals:

- Build-time packages (a compiler, `git` for setuptools-scm, a repository key's `gnupg`): they belong to the
  Dockerfile's build stage and are never needed on a host (section 4.1).
- Host tools the kernel already provisions (gh, uv, node, brew) or a product checks itself (swi's `doctor`).
- Making a library loadable once installed: the macOS search path stays biz-cockpit's `env:` line (section
  7, reopen trigger there). Whether a started server really serves is si#934's readiness check.
- Every package manager there is: apt, apk and brew only (section 4.1; choco and the rest in section 7).

Anti-goals:

- A gate that cannot tell "nothing declared" from "declared and met" from "could not ask" (section 6).
- A probe that cannot answer read as "missing", so that the gate installs over a machine it could not ask
  (si#740's rule, `hostinstall.NoAnswer`).
- An install that runs and leaves the package absent, reported as INSTALLED.
- A Dockerfile that installs nothing because the list did not arrive, and a build that stays green about it.
  Measured below: that is docker's default behaviour.
- A missing declaration filled in by the kernel: no section, nothing installed, nothing passed, nothing said.

## 3. Constraints (measured)

### 3.1 The population

Appendix A is the table; the counts are computed from it. Hand-typed install lists: **21 lists in 5 of 10
repositories** (netctl 12, firn 4, biz-cockpit 2, simplon 2, asbundle 1; agile-cockpit, cleon, cleon-firn,
smcctl and secure-windows-images none). apt 15, apk 6, brew 0, dnf/yum/zypper/pacman 0. Run-time 16, build-time
only 5. **One exact duplicate pair, biz-cockpit rows 1 and 2.** Everything else is partial overlap inside netctl
(`iproute2` in six lists, each list different) or deliberate (simplon's `git` in build and run stage,
`deploy/image/Dockerfile:94-97` says why).

No manifest of the ten declares system packages today. The precedents for "the manifest says what the host
needs" are `toolchains:`, `node: { version }`, `gh: { extensions }` and `claude: { requires }`.

Only biz-cockpit has a host-side run-time library need that a manifest or script states. swi's `doctor`
(`preflight.py:55,91,97`) holds a hand-typed `choco install <tool> -y` hint per missing host tool (packer,
7zip, tigervnc); it installs nothing, and the tools are programs, not libraries.

### 3.2 The kernel seams (read on main 0c6348b)

- `support:install` is `hosttools.install()` (`src/simplon/tasks/hosttools.py:110-165`): every gate attempted,
  failures collected, rc 1 if any. Gates run only when declared (`_host_gate`, :73).
- The outcome vocabulary is `hostinstall.State` (`src/simplon/adapters/hostinstall.py:39`): OFF, PRESENT,
  INSTALLED, SKIPPED exit 0; NO_ROUTE and FAILED exit 1 (`rc`, :54). `machine_skip_reason` (:90) skips the
  container route (si#710) and CI. `privileged` (:129) prefixes `sudo` or returns None; its only caller is
  gh's apt route (`gh.py:107,127`). `act` (:145) runs uncaptured with a 600 s limit.
- No "is this package installed" probe exists anywhere in `src/simplon`, and no shared "install these apt
  packages" function: gh's route installs one fixed package, `ciarm64.py:155` another, as root only.
- `build:image` passes `--build-arg KEY=value` for `{**provenance(root), **cfg.build_args}`
  (`tasks/image.py:577-586`, :606-608): VERSION and REVISION are derived, a declared `build_args:` entry wins.
  The merge is repeated at :1071, :1342, :1896 and :1957. A list value in `build_args:` is refused (`'{key}':
  '{name}' must be a scalar`, `model/artifactschema.py:314`, generated from
  `src/firn/model/simplon/vocabulary/kinds.firn`, `f_build_args`, shape `table`).
- A new top-level section joins `KERNEL_SECTIONS` (`manifest/manifestmodel.py:77-81`) and the firn model
  (`src/firn/model/simplon/manifest/manifest.firn`, one `KernelSection` property per section); the census
  (`src/tests/test_refusal_census.py`) walks every reader reached from `manifest_data()`.

### 3.3 Measured for this design (2026-12-02, this machine: Debian 13, docker 29.10.1)

- **A build argument the Dockerfile does not declare arrives empty, rc 0, no warning.** `RUN echo
  "[$SYSTEM_PACKAGES_APT]"` without `ARG`, built with `--build-arg SYSTEM_PACKAGES_APT="libpango-1.0-0
  fonts-liberation"`: prints `[]`, exit 0, nothing in the `--progress=plain` log mentions the unused argument.
  With `ARG SYSTEM_PACKAGES_APT` it prints the list.
- **`apt-get install -y` with no package exits 0** (`apt-get -s install -y`, rc 0). Together: a Dockerfile
  that forgets its `ARG` line installs nothing and the build is green.
- **`${SYSTEM_PACKAGES_APT:?not passed}` turns both failures loud**: without `ARG` and with `ARG` but no
  `--build-arg`, the `RUN` fails with `/bin/sh: SYSTEM_PACKAGES_APT: not passed`, exit 2, build rc 1; with
  both it passes the list.
- **`dpkg-query -W -f='${db:Status-Status}\n' <pkg>`** prints `installed`, rc 0, for an installed package;
  for a package that is not installed AND for a name that does not exist it prints `dpkg-query: no packages
  found matching <pkg>` to stderr, rc 1. Several names in one call: the found ones print, the missing ones are
  named on stderr, rc 1. dpkg-query cannot tell a typo from a missing package.
- **`apt-get -s install -y <pkg>`** needs no root: rc 0 for a known package (`libpango-1.0-0`), rc 100 with
  `E: Unable to locate package` for an unknown name. (The gate does not rely on it: a name with no exact
  package is read by apt-get as a pattern, so the gate looks each missing name up with `apt-cache pkgnames`
  first and stops at NO_ROUTE, see step 4.)
- Not measured (no such host here): Homebrew's probe and install, an Alpine host, a host where `sudo` needs a
  password. The builder measures brew on a Mac (section 8).

## 4. The design

### 4.1 The manifest section

A new top-level kernel section, product-wide, one list per package manager, run-time packages only. Name
`system_packages:` (decided, Marco 2026-12-02, section 9.1).

```yaml
# biz-cockpit.yaml
system_packages:
  apt: [libpango-1.0-0, libpangoft2-1.0-0, libharfbuzz-subset0, fonts-liberation]
  brew: [pango]
```

- **Not `system:`**: asbundle.yaml:147 has a top-level `system:` of its own (temp_dir, retries, dirs). **Not
  `requires`**: `claude.requires:` means "this executable must exist, red if not" (si#396, smcctl.yaml:123 is
  its second consumer) and si#672 plans `requires: [tool]` for `toolchain:run` in the same sense. This section
  means "these packages get installed"; one word for both would make a reader guess which. `system_packages`
  is free in all ten manifests and in simplon.yaml (grep of the top-level keys).
- **Keys: `apt`, `apk`, `brew`.** apt and apk cover all 21 measured lists; brew is the macOS half of the one
  host need. Each value is a list of package names. An entry may carry an exact version for apt and apk
  (`frr=10.7.1-0~deb13u1`, the syntax both managers take; rows 5 and 11 pin), never for brew, which has no such
  syntax.
- **Run-time only.** The host never needs a build-time package, and the five build-time lists (rows 4, 10, 16,
  19, 21) have no copy to remove. The section's documentation says "what the product's code loads or runs at
  run time"; a build stage keeps its own line.
- **Product-wide, not per image or per server** (my call, reopen trigger in section 7). The host is one machine
  for all of a product's dev servers, and servers live in a task's `with:`, which `support install` does not
  read. For images: biz-cockpit's two consumers need the same list, and an image that does not want it is
  untouched because a Dockerfile without the `ARG` ignores the argument (measured, 3.3, and `image.py:46-47`).
  netctl's twelve different lists would need per-image lists; netctl has not asked.
- **No toolchain entry switches it on.** `gh:` needs `gh` in `toolchains:` because the gh gate installs the
  tool the section configures. Here the section itself is the declaration and the package manager is the
  host's; a second statement would need a rule to keep the two consistent, and deleting is cheaper than
  guarding.
- **An absent key is "nothing declared for that manager"**, an empty list the same. No section, no gate.

### 4.2 `support install` on the host

A new gate, `system packages`, in `hosttools.install()` right after the brew gate (brew may be what it
installs through) and before oras. It reads the section through one reader (`declared(data, source)`, a new
adapter module; the name is the builder's) and reports through `hostinstall.report`, adding `"system packages"`
to `failed` on rc 1.

Route by platform, not by "whatever is on PATH" as `gh.route` does:

| host | manager used | why |
|---|---|---|
| macOS | brew | the only route for macOS libraries |
| Linux with `apt-get` and `dpkg-query` | apt | the system loader finds what apt installs |
| Linux with `apk` and without apt | none run; NO_ROUTE names `apk add <list>` | no Alpine dev host known (section 7) |
| anything else (Windows, other Linux) | none | NO_ROUTE, naming what the manifest declares |

Linuxbrew is not used for system packages on Linux even when present: its libraries sit under its own prefix,
outside the loader's default path, so it would install and the import would still fail (Homebrew's documented
layout, not measured here).

Per gate run, on a host the gate may provision:

1. **Probe.** apt: one `dpkg-query -W -f='${Package} ${db:Status-Status} ${Version}\n' <names...>`, through
   `run` with a time limit. A package counts as present when its status is `installed` and, for a pinned
   entry, its version equals the pin. brew: `brew list --versions <formula>` (to be measured, section 8).
2. **All present**: PRESENT, detail naming how many (computed). Nothing else runs, so no sudo prompt on a
   machine that is already right.
3. **Some missing, no root and no sudo** (`privileged(["true"]) is None`, as gh does): NO_ROUTE whose detail
   is the exact command line to run as root, for the missing packages only:
   `apt-get update && apt-get install -y libpango-1.0-0 libpangoft2-1.0-0`.
4. **Some missing, root or sudo**: `apt-get update`, then `apt-get install -y <missing>`, each through
   `privileged` and `act` (uncaptured: a sudo prompt reaches the person). brew: `brew install <missing>`,
   never as root (the brew gate's rule, `brew.py:127-129`).
5. **Probe again.** Every declared package present: INSTALLED, naming what was installed. Still missing after
   the manager exited 0: FAILED, "<manager> exited 0 but <names> are not installed". A typo'd apt name never
   reaches `apt-get install`: after `apt-get update` the gate looks each missing name up exactly
   (`apt-cache pkgnames`), and a name the archive has no package for is NO_ROUTE, "apt's archive has no
   package named exactly <names>", with nothing installed.

### 4.3 `build:image`: handing the list to the Dockerfile

Decided form (Marco 2026-12-02, section 9.2): the kernel derives one build argument per declared manager,
`SYSTEM_PACKAGES_APT`, `SYSTEM_PACKAGES_APK`, `SYSTEM_PACKAGES_BREW`, each the list joined by single spaces,
passed exactly as VERSION and REVISION are: on every image build, with a declared `build_args:` entry of the
same name winning. A manager the section does not declare gets no argument at all (absent, not empty).

The Dockerfile carries the line, not the list, and uses the `:?` guard the documentation will show:

```dockerfile
FROM python:3.12-slim-bookworm AS runtime
ARG SYSTEM_PACKAGES_APT
RUN apt-get update && apt-get install --no-install-recommends -y ${SYSTEM_PACKAGES_APT:?declared in system_packages.apt} \
    && rm -rf /var/lib/apt/lists/*
```

The guard is the Dockerfile's, not a kernel check: measured in 3.3, it makes a forgotten `ARG`, a build that
did not pass the argument, and a manifest that declares no apt list each a red build at the line that needs
it. The kernel cannot see inside a Dockerfile and does not try (section 7).

The flags (`--no-install-recommends`, the list cleanup) stay the Dockerfile's: an image wants to be slim, a
dev host does not care.

### 4.4 What the build argument does not reach

`build:image` is not the only builder of biz-cockpit's Dockerfiles (read in biz-cockpit's tree):

- the CI image (row 2) is built by biz-cockpit's own Python, `build_ci_image`
  (`orchestrator/cli.py:76-85`, `docker build -t biz-cockpit-ci:0.1.0 -f deploy/provision/ci/Dockerfile`),
  because `build:image` would give it a registry name; si#672's "local image" is what moves it to the kernel;
- the local compose stack builds the backend Dockerfile itself (`deploy/provision/docker-compose.yml:23-25`,
  "Der lokale dev-Stapel baut ueber compose selbst", biz-cockpit.yaml:29).

With option A and the guard, both turn red until they pass the argument; without the guard both build an image
without pango, silently. Decided (9.2): the kernel's reach ends at `build:image`. The CI image keeps its
copy until si#672 moves it into the kernel; the compose build passes the argument or uses the kernel-built
image, which is biz-cockpit's call.

### 4.5 `deploy:dev-servers`

No probe before start in this ticket (decided, Marco 2026-12-02, section 9.3): that stays si#934. The probe
and its vocabulary are fixed here, so si#934 can reuse them.

### 4.6 Model, sections, documentation

- `system_packages` joins `KERNEL_SECTIONS` and gets a property in `manifest.firn` (generated always through
  firn), then `./simplon.sh build model`; `test_firn_manifest_coverage` holds the three copies together.
- The `build_args:` shape in `kinds.firn` does not change under option A.
- Documentation: the manifest page that lists sections, the `support install` gates, the image page (the `ARG`
  and `:?` idiom), and the census on `with-what/rules.md` (computed, not typed).

## 5. Refusals, with their kind

All load-time refusals live in the one section reader and are reached from `manifest_data()`, so the census
walks them without a `READS_INLINE` entry; each needs a census entry before the suite is green again.

| refusal | kind | why |
|---|---|---|
| `system_packages:` is not a mapping | diagnosis | a scalar or list would iterate as letters or as nameless entries |
| a key other than `apt`, `apk`, `brew` | diagnosis | nothing reads it, so `dnf:` or `atp:` would install nothing without a word; the message names the three keys read |
| a value that is not a list of non-empty strings | diagnosis | `apt: libpango` would iterate as letters |
| an entry with whitespace or starting with `-` | diagnosis | whitespace splits into two arguments in the joined build arg and on the command line; a leading `-` is an option to apt-get, not a package |
| a brew entry with `=` | diagnosis | brew has no `name=version` syntax; the install could only fail |
| a package named twice in one list (by name, before `=`) | diagnosis | two pins would contradict; the gh and toolchains precedent (`gh.py`, `profiles.py`: "a duplicate has no second meaning") |

**No expression rule.** Nothing above forbids a form that would have worked differently. Measured against the
ten reachable manifests: none has the section, so none is refused; the name collides with none.

Run-time outcomes (they consult the machine, so they are not load-time census entries, si#396's precedent):
NO_ROUTE and FAILED of the gate. No dev-servers refusal here (9.3).

## 6. Nothing to do, cannot, failed: each its own outcome

| situation | outcome | rc | line |
|---|---|---|---|
| no section, or every list empty | OFF | 0 | nothing (a product that needs nothing pays nothing) |
| container route (si#710) or `CI=true` | SKIPPED | 0 | the shared `machine_skip_reason` sentence |
| the section declares no list for this host's manager (only `apt:`, host is macOS) | SKIPPED | 0 | "the manifest declares no brew packages; nothing installed for this platform" |
| this host has no manager the gate routes (Windows, a Linux without apt) and the section declares lists | NO_ROUTE | 1 | names the declared lists and, for apk on an apk host, `apk add <list>` |
| macOS, brew declared, brew does not run | NO_ROUTE | 1 | `brew install pango`, and "install Homebrew (declare `brew` in `toolchains:`)" |
| probe: every package present | PRESENT | 0 | count of packages |
| probe gives no answer (timed out, did not start, rc other than 0/1, or rc 1 without a "no packages found" line for a declared name) | FAILED | 1 | "could not ask dpkg-query: ..."; nothing installed over it |
| missing, no root, no sudo | NO_ROUTE | 1 | the exact root command line for the missing packages |
| install command fails or times out | FAILED | 1 | the manager's rc or the limit (`act`) |
| manager exited 0, probe still misses some | FAILED | 1 | names them |
| missing, installed, probe confirms | INSTALLED | 0 | names them |

The SKIPPED-for-another-platform row is a judgement: the declaration cannot say whether the product needs
nothing on macOS or forgot brew. It is green because the run says it in its own words, which no other outcome
uses, and a product that needs nothing there needs no extra statement.

## 7. Rejected alternatives, with the trigger that reopens each

- **Section name `system:`.** Taken by asbundle.yaml:147. Reopens if asbundle drops its own `system:`.
- **Reusing `requires`.** Means "must exist, red if not" in `claude.requires` (si#396) and si#672. Reopens if
  the kernel decides one vocabulary for "must exist" and "gets installed" (si#451's interfaces would be the
  place).
- **Per dev-server lists.** One host for all servers; `support install` does not read task `with:`. Reopens
  when dev servers run on a host other than the one `support install` provisions.
- **Per image artifact lists.** Reopens when a product with two kernel-built images that need different lists
  for one manager asks to migrate (netctl's rows 7 and 8 have that shape; netctl has not asked).
- **Build-time packages in the section.** A host never needs them and no build-time list has a copy. Reopens
  when one product types the same build-time list in two Dockerfiles.
- **choco and winget.** No product install list; swi's five hint sites name host tools and install nothing, and
  no kernel gate routes choco. Reopens when swi asks the kernel to take over its `doctor`, or a product declares
  a Windows run-time library need.
- **dnf, yum, zypper, pacman.** Zero lists in ten repositories. Reopens when a product with such a base image
  asks.
- **An apk host route that runs `apk add`.** No Alpine dev host is known; the gate names the command instead.
  Reopens when somebody develops on an Alpine host.
- **Linuxbrew for system packages on Linux.** Libraries outside the loader path. Reopens on a Linux host
  without apt where a product needs a library and brew is the only manager.
- **Always running `apt-get install` (idempotent) instead of probing.** It needs root on every run, prompts
  for sudo on a machine that is already right, and cannot report PRESENT. Reopens if the probe proves
  unreliable on a real host.
- **The kernel checks inside each built image that the packages are there** (`dpkg-query` in a throwaway
  container). The `:?` guard makes the measured silent case loud, and biz-cockpit's smoke tests run the image
  before `release:image` publishes it. Reopens when a kernel-built image is found without a declared package
  that the build passed.
- **The kernel derives macOS's `DYLD_FALLBACK_LIBRARY_PATH` from the brew prefix.** biz-cockpit's `env:` line
  works on Apple silicon; its own comment names Intel Macs as the open case. Reopens when somebody develops
  biz-cockpit on an Intel Mac, or a second product needs a Homebrew library from a uv Python.
- **The kernel also exports `SYSTEM_PACKAGES_<MANAGER>` into the environment of the product's commands**
  (option A+ of 9.2), so a builder the kernel does not own names the variable: `docker build --build-arg
  SYSTEM_PACKAGES_APT` and compose `build: args: [SYSTEM_PACKAGES_APT]`. A new kernel-to-product environment
  seam every product command sees, for one product's two builders. Reopens when biz-cockpit confirms that its
  compose or CI build still needs the variables after its migration (si#672 included).
- **A generated file in each image's build context** (option B of 9.2), read by `COPY` and `xargs`. The kernel
  would have to know every build context, the CI image's included, which is no `artifacts:` entry. Reopens
  with per-image lists (above), or when a builder that can take neither argument nor environment needs the
  list.
- **`build_args:` taking a list value** (option C of 9.2): a shape change in `kinds.firn` for every image
  entry, a join rule for one key, and the list still typed per image. Reopens when a second list-valued build
  argument is asked for.
- **A section named `requirements:`, `packages:` or `os_packages:`** (9.1). `requirements` already names the
  pip requirements file of `test:unit` (`catalogue.yaml:169`) and si#682's `requirements.txt`; `packages`
  also means OCI, npm and PyPI packages here; `os` reads oddly for Homebrew. Reopens if a section of the
  same meaning is ever renamed for the firn model (si#456).
- **`deploy:dev-servers` probes before it starts** (9.3, option B). One more run-time refusal, and a host whose
  library came from elsewhere would be refused although it would serve. Reopens in si#934, which owns it.

## 8. Left to the builder

- The module and function names; the gate's position confirmed against a fresh macOS run (brew first).
- brew's probe and its answers, measured on a Mac: `brew list --versions <formula>` for an installed formula,
  a missing one, and a name that does not exist; and whether a formula installed as a dependency counts.
- `DEBIAN_FRONTEND=noninteractive` through `sudo` (sudo does not keep the environment by default; not measured
  here): passed as `sudo env DEBIAN_FRONTEND=noninteractive apt-get ...` or not at all.
- One function for the derived build arguments, used by all five merge sites in `image.py`, so a release build
  cannot pass what a local build does not.
- si#923's closing line names "system packages" among the failed gates once that ticket lands.
- Census entries, `with-what/rules.md`, docs.

## 9. Decisions (Marco, 2026-12-02)

Asked as choice lists with the evidence below; the options not taken are in section 7 with their triggers.

### 9.1 The section's name: `system_packages:`

Free in all ten manifests and simplon.yaml; says what is installed and where it comes from. Not taken:
`requirements:`, `packages:`, `os_packages:`.

### 9.2 How the list reaches a Dockerfile: kernel-derived build arguments (option A)

`SYSTEM_PACKAGES_<MANAGER>`, space-joined, passed by `build:image` like VERSION/REVISION, a declared
`build_args:` entry of the same name winning; the Dockerfile reads `${SYSTEM_PACKAGES_<MANAGER>:?...}`. No
shape change, no firn kinds change. The accepted cost (4.4): biz-cockpit's CI image keeps its copy until
si#672's local image moves it into `build:image`, and its compose build passes the argument or uses the
kernel-built image. With the guard both fail loudly, never silently. Not taken: A+ (the kernel also exports
the variables to product commands), B (a generated file per build context), C (`build_args:` takes lists).

### 9.3 `deploy:dev-servers` does not probe before it starts

That stays si#934, together with the readiness check it needs regardless (a package present is not a library
that loads: the macOS search path is exactly that case). No new run-time refusal in this ticket.

## 10. Acceptance

Measured against a scratch copy of biz-cockpit on a branch, against a simplon build carrying this change; runs
against real hosts and runs against staged failures are reported apart.

- biz-cockpit.yaml declares the section of 4.1; `./biz-cockpit.sh help` loads it.
- `src/backend/pkg/Dockerfile` names no package of the list (`ARG SYSTEM_PACKAGES_APT` and the guarded line of
  4.3); `build:image` builds the backend image, and the import of `app.main` inside it succeeds (biz-cockpit's
  smoke test). The frontend image builds unchanged. The backend Dockerfile built without the argument fails at
  the guard with its sentence.
- `deploy/provision/ci/Dockerfile`: keeps its copy until si#672 (9.2); this item is checked when si#672
  lands and is listed as open, not as done.
- On a Debian 13 host (or a Debian 13 container as root, without `DELIVERY_ROUTE` and `CI`) without pango:
  `support install` reports the gate INSTALLED, naming the four packages; a second run reports PRESENT and runs
  no apt command. As a non-root user without sudo: NO_ROUTE, rc 1, with the exact `apt-get update && apt-get
  install -y ...` line. A typo'd name: NO_ROUTE, "apt's archive has no package named exactly <name>", and
  nothing installed.
- Staged, reported separately: `dpkg-query` made to hang or exit 2 gives FAILED "could not ask", and nothing
  is installed.
- On biz-cockpit's Proxmox LXC after `support install`: `deploy dev` starts, the backend worker imports
  `app.main` without "cannot load library 'libpango-1.0-0'", and the frontend's `/api` answers without 500
  (si#934's symptom gone at its cause).
- On a Mac with Homebrew: the gate installs or finds `pango` (the builder's measurement, section 8).
- Every new refusal of section 5 seen red once, each with a census entry; the census suite red before the
  entries and green after.

## Appendix A: the population (measurement 2026-12-02)

Method: the GitHub tree of each repository's HEAD, then the contents of every Dockerfile, shell, yml/yaml,
toml, ps1, hcl, Makefile, j2, py and go file (cleon-firn: its 66 code and config files of 24819 entries),
grepped for apt/apt-get/apk/brew/dnf/yum/zypper/pacman/choco/winget install or add. simplon: local checkout.
The generated `python3-venv` line of every launcher is excluded (kernel-owned, one source). Repositories
outside the ten were not measured. B = build-time only, R = run-time.

| # | repo | file:line | mgr | packages | kind |
|---|------|-----------|-----|----------|------|
| 1 | biz-cockpit | src/backend/pkg/Dockerfile:20-21 | apt | libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-liberation | R |
| 2 | biz-cockpit | deploy/provision/ci/Dockerfile:20-21 | apt | the same four, byte-identical | R |
| 3 | firn | .devcontainer/Dockerfile:47 | apt | ca-certificates git | R |
| 4 | firn | deploy/provision/builder/Dockerfile:170 | apk | musl-default musl-default-dev zlib-static | B |
| 5 | firn | deploy/provision/builder/Dockerfile:203 | apk | font-liberation=${LIBERATION_VERSION} | R, pinned |
| 6 | firn | src/pkg/Dockerfile:122 | apk | graphviz | R |
| 7 | netctl | src/netctl/pkg/Dockerfile:11 | apt | iproute2 zabbix-agent2 curl | R |
| 8 | netctl | src/sidecar/pkg/Dockerfile:7 | apt | iproute2 snmp | R |
| 9 | netctl | deploy/provision/lab/unmanaged/Dockerfile:28-29 | apt | lldpd iproute2 tini | R |
| 10 | netctl | deploy/provision/lab/frr/Dockerfile:78-79 | apt | curl gnupg ca-certificates | B |
| 11 | netctl | deploy/provision/lab/frr/Dockerfile:84-90 | apt | frr=10.7.1-0~deb13u1 frr-pythontools openssh-server sudo iproute2 procps lldpd bash tini tcpdump wireguard-tools dnsmasq snmpd snmp iputils-ping | R, pinned |
| 12 | netctl | deploy/provision/lab/iol/Dockerfile:20-21 | apt | iproute2 iputils-ping net-tools sudo curl ca-certificates gnupg | R |
| 13 | netctl | deploy/provision/lab/iol/Dockerfile:28 | apt | iouyap | R |
| 14 | netctl | deploy/provision/lab/radius/Dockerfile:34 | apk | openssh sudo tini | R |
| 15 | netctl | deploy/provision/lab/supplicant/Dockerfile:14 | apk | wpa_supplicant iproute2 tini | R |
| 16 | netctl | deploy/provision/lab/vyos/prepare-rootfs.sh:88 | apt | squashfs-tools-ng libarchive-tools | B |
| 17 | netctl | deploy/provision/runner/provision-runner.sh:89 | apt (host, root) | curl ca-certificates git sudo acl python3 python3-venv | R |
| 18 | netctl | deploy/provision/labgen/.../netctl.clab.yml.j2:1191 | apk | zabbix-agent2 | R, generated text |
| 19 | simplon | deploy/image/Dockerfile:61-62 | apt | git | B |
| 20 | simplon | deploy/image/Dockerfile:98-99 | apt | ca-certificates curl git | R |
| 21 | asbundle | deploy/provision/orchestrator/src/python/orchestrator/container.py:33 | apt | unzip | B |
