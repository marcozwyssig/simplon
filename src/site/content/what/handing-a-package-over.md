---
title: "Handing a package over"
weight: 6
aliases:
  - "/using/handing-a-package-over/"
---

A build that nobody else can consume is half a build. This chapter is the other half: how a .NET product
publishes a library that a second product resolves, and how a C++ product hands a Conan package to one -
which turns out to be a different act entirely, for a reason that has nothing to do with C++.

## The short version

| you have | you publish with | a consumer gets it with |
|---|---|---|
| a .NET library | `build:nuget-pack`, `test:nuget`, then `release:nuget` | `build:nuget-config`, then an ordinary restore |
| a Conan package | `release:conan` | `build:conan-cache`, then `conan cache restore` |
| a VS Code extension | `build:vsix-pack`, `test:vsix`, then `release:open-vsx` | the editor, from Open VSX |
| the product's own deployment | `build:library`, `test:directory`, then `release:library` | [two files and docker](../../how/library/) |
| a Python wheel (your own build) | `test:wheel`, then `release:pypi` | `pip install`, from PyPI |

Each reads the manifest's existing `artifacts:` section - the same one `release:artifact` reads. There is
no new top-level key, and that is a decision: a section is cheap to add and expensive to remove, and a
registry, a package name and a scope are the same three facts whatever the ecosystem.

## NuGet: an ordinary registry

GitHub Packages serves NuGet natively, so both directions are ordinary commands against
`https://nuget.pkg.github.com/<owner>/index.json`.

```yaml
artifacts:
  corelib:
    kind: nuget
    registry: nuget.pkg.github.com/marcozwyssig
    image: mcr.microsoft.com/dotnet/sdk:9.0
    project: src/Core/Core.csproj
    path: build/nuget
    tag: 1.4.0
```

`build:nuget-pack` runs `dotnet pack` inside the pinned SDK image and writes `<id>.<version>.nupkg` into the
artifact's `path:`. `test:nuget` builds a project against that file, and `release:nuget` then uploads
exactly what the test ran. They are separate commands so that a test can consume the package in between: the
release rule asks for a test result about every artifact a release publishes (si#344). The jar side has the same shape: `build:maven-pack` stages the modules into the
artifact's `path:`, `test:maven` checks what was staged, and `release:maven` uploads exactly what that test
ran and reads it back.

The version comes from `--tag` if you pass one and from `tag:` if you do not - the same rule
`release:artifact` follows, and for the same reason: some products know their number before the build
and some only after it. For the package and the jar alike, a `--tag` is the release tag: `v1.2.3` publishes `1.2.3`,
and any other `--tag` is refused, because a version published to a feed cannot be taken back; a `tag:` on the entry
is used as written
([`kind: maven`](../../how/manifest/#kind-maven---the-jar)).

### The test, and what the push is held to

```yaml
artifacts:
  corelib-check: { kind: test-result, path: build/test/corelib.json }
ci:
  build:
    commands:
      corelib: { task: "build:nuget-pack", produces: { nuget: corelib } }
  test:
    commands:
      corelib: { task: "test:nuget", consumes: { nuget: corelib }, produces: { test-result: corelib-check } }
  release:
    commands:
      corelib: { task: "release:nuget", consumes: { nuget: corelib, evidence: [corelib-check] } }
```

**`test:nuget`** (si#1315) does the smallest thing a consumer does. In the artifact's SDK image, an otherwise empty
project references the package, restores it from the packed file and builds. The project targets the image's own
framework. The test is red when the restore or the build fails or takes longer than `timeout:` (600 s each by default),
when the package gives a project nothing or has assemblies for .NET Framework only, and when its assembly or its
analyzer is not readable. The record names the file's sha256. It calls nothing in your library: that stays your own
tests' work. A package for Windows only, or for a newer framework than the image, is red here.

- **A package without dependencies** is tested without network and without a token.
- **A package with dependencies** needs its feeds. The restore then gets the network and your committed `nuget.config`
  (nuget.org if there is none), and the token if that file names `%GITHUB_TOKEN%`: the same feeds `build:nuget-pack`
  resolved it from. The build gets neither. The tested package itself still comes from the packed file, even if a feed
  already has that version. A source given as a relative path in `nuget.config` is not reachable from the test.
- A Chocolatey package has a test of its own, `test:choco`.
- **A .NET tool** (`PackAsTool`) is not covered, because no project can reference one, and the test says so and is red.
  Write the record with a task of your own under `ci: test:` that installs and runs the tool: a JSON object with
  `verdict` (0 is green) and `runs`, each with the package's path as `reference` and `sha256:<digest>` as `id`.

**`release:nuget` pushes only what that test ran** (si#1315), and asks the feed first:

- The feed it asks and pushes to is the entry's `registry:`. It reads no `nuget.config` and starts no container.
- The sha256 of the package has to be the one in the bound record. Any other `.nupkg` in the folder is refused, and so
  is a `.snupkg`, which GitHub's feed has no place for. `build:nuget-pack` empties the folder of both.
- **The feed has the version with the same content:** done, nothing is pushed. So a release can be run again.
- **With other content:** red, and every entry that differs is named. Cut a new version.
- **It does not have it** (404), and answers a search with the same token: the package is pushed. A version that is taken after all is a 409, and red.
- **It gives no answer:** red, nothing is pushed. A token that may not read (401 or 403) only warns, and pushes.

"Same content" is the same entries with the same bytes, not the same file. Two packs of one source never give the same
file: `dotnet pack` and `choco pack` both write a random name for the core properties file, and new times.

**The upload** (si#1340) is one request that carries the credential from the start, to the push address the feed's
service index names. That address gets the token only when it is https on the registry's own host, and a redirect is not
followed. The time limit grows with the package: 120 s plus one second per 64 KiB, and 120 s without a sign of life end
it too. A failure names the HTTP status, what the feed said and what to do.

**After the upload the feed is asked for the version**, up to six times within a minute. Other content is red, and so is a
version that does not appear: run the release again, and if the version is there by then with the tested content, it is
done. A token that may push but not read only warns, because then nothing can be compared.

`--dry-run` does all of that except the push and what follows it, and there a 401 or 403 is red. **The write itself is
not rehearsed**: a green rehearsal does not prove that the
token may write: a 404 and a search say nothing about that. The search is there because GitHub answers 404 to an invalid
token too, and the search with 401 (measured 2026-12-23). What it answers a valid token without `read:packages` is not
measured.

### The credential, and why it is not in the file

`build:nuget-config` writes the product's `nuget.config`. **That file is meant to be committed, and it
holds no token.** What it holds is the *name* of an environment variable:

```xml
<packageSourceCredentials>
  <github>
    <add key="Username" value="marcozwyssig" />
    <add key="ClearTextPassword" value="%GITHUB_TOKEN%" />
  </github>
</packageSourceCredentials>
```

NuGet expands `%GITHUB_TOKEN%` from the environment when it reads the file. That was measured on Linux
with the .NET 9 SDK rather than assumed, because the whole design rests on it: if it did not work, the
only remaining options would put a secret either into a file somebody commits or onto a command line
anybody with `ps` can read.

{{< callout type="warning" >}}
**Three neighbouring things that do not work, so you do not spend the afternoon finding out.**

`dotnet nuget push --api-key <token>` alone does **not** authenticate against a feed that wants an
`Authorization` header. Measured: `Unable to load the service index ... 401 (Unauthorized)`. An api key
is not a credential.

The `<apikeys>` section of a `nuget.config` cannot hold a key on Linux at all. Measured:
`error: Encryption is not supported on non-Windows platforms.` So you cannot move a key out of the
command line by putting it in the config.

A `dotnet nuget push` against a source that carries credentials sends the **whole package without them first**, and
repeats it with them only after a 401. Measured: a feed that does not read the package before it answers holds that push
until its time limit. That is why `release:nuget` does not use `dotnet` and uploads the package itself (si#1340).
{{< /callout >}}

The token itself reaches the container of a pack, a test or a restore as a `--env-file` that is
created 0600, used, and deleted in a
`finally` - never as `-e GITHUB_TOKEN=<value>`, which `docker inspect` keeps and `ps` shows.

### Consuming, which is a coordinate and not a toolchain command

`build:nuget-restore` exists because a product **cannot** declare it. A `toolchain:run` command's
environment is what the manifest names and nothing else, and a token is exactly what a manifest may not
name. So the one step that has to carry a secret into a container is the kernel's.

{{< callout type="info" >}}
**Two facts inherited from the uniform build, both of which cost a measurement there.**

`dotnet` under a container running as the calling user needs a writable home. As an unmapped uid it dies
on `/.dotnet` denied; as uid 0 it passes - which is why it had to be measured rather than reasoned about.
Every container these coordinates start gets the kernel's home under the output directory, `build/home`,
and `dotnet` reads `$HOME` first. Until si#325 the kernel set `DOTNET_CLI_HOME` as well, to
`build/dotnet-home`; that directory is no longer written, and you can delete it.

**The target framework must match the SDK image.** `net8.0` *builds* in a 9.0 image and then refuses to
run with rc 150. Nothing in this kernel can check that for you: it is a property of your `.csproj`.
{{< /callout >}}

## Conan: a transport, not a remote

**GitHub Packages has no Conan registry.** The kinds it serves are npm, RubyGems, Maven, Gradle, NuGet
and Docker/Container - and nothing else. So the NuGet shape above simply cannot be built for Conan, and
what `release:conan` does instead is move a file.

`conan cache save` writes the recipes and binaries of a package list to a `.tgz`. `release:conan` pushes
that archive into a registry as an ordinary OCI artifact - the same mechanism `release:artifact` uses -
and `build:conan-cache` pulls it back. The consumer then runs `conan cache restore` and builds against
its own cache.

```yaml
artifacts:
  cpplib:
    kind: conan
    registry: ghcr.io/marcozwyssig
    repository: demo-conan
    path: build/conan/demo.tgz
    media_type: application/vnd.conan.cache.v1+tgz
```

{{< callout type="warning" >}}
**Read this as a transport, because it is not a remote.** There is no `conan install` resolution against
the registry. There are no version ranges. No dependency graph is solved remotely. The consumer names an
**exact tag**, pulls it, and restores what was in it.

If you design around "Conan packages in GitHub Packages" expecting the usual remote semantics, every one
of those four sentences will surprise you later, in somebody else's build.
{{< /callout >}}

### Whether Conan could do better by itself

It is a fair question, and it was measured rather than looked up. Conan 2.32.0:

```text
$ conan remote add --help
  -t {local-recipes-index}, --type {local-recipes-index}   Define the remote type
```

`local-recipes-index` is the only remote type Conan accepts. There is no OCI remote, no `oci://` scheme
and no container-registry backend, so pointing Conan at GHCR is not an option that was passed over - it
does not exist. What would reopen this design is countable: a second value in that list.

### Why the kernel does not run Conan for you

`conan cache save` and `conan cache restore` stay your own `toolchain:run` commands, against your own
cache volume, with your own package pattern. The kernel moves a file and knows nothing about what is in
it. A kernel that learned a package manager's cache semantics would be a kernel that learned a language
toolchain, which is the thing it refuses to do everywhere else.

### Why the two halves are not symmetric

The .NET consumer needs the credential *inside* the container, because `dotnet restore` is what talks to
the feed. The Conan consumer does not: the whole registry conversation happens on the host, and what
reaches the container is a path. That asymmetry is the design, not an omission in one of the two.

## A VS Code extension

A VS Code extension is a `.vsix` file, and it goes to Open VSX with three coordinates: `build:vsix-pack` packs it,
`test:vsix` checks the bytes, `release:open-vsx` publishes exactly the bytes that were checked and then reads the
version back from Open VSX. The Visual Studio Marketplace is a later task and is not covered here.

```yaml
artifacts:
  ext:
    kind: vsix
    path: build/ext.vsix
    image: node:22.12.0@sha256:<digest>
    extension: src/typescript/vscode
  ext-check: { kind: test-result, path: build/test/ext.json }
ci:
  build:
    commands:
      extension: { task: "build:vsix-pack", produces: { vsix: ext } }
  test:
    commands:
      vsix: { task: "test:vsix", consumes: { vsix: ext }, produces: { test-result: ext-check } }
  release:
    commands:
      open-vsx: { task: "release:open-vsx", consumes: { vsix: ext, evidence: [ext-check] },
                  env: { pass: [OVSX_PAT] } }
```

The `vsix` entry takes `path` (the `.vsix`), `image` (the node image, which must be pinned), `extension` (the
extension's source directory), `readme` (a listing page packed in place of the extension's own) and `beside`
(files copied next to its `package.json`, a licence for instance). The version is the release tag without its `v`;
with no tag the committed `package.json` version is used, for packing and checking only, and `release:open-vsx`
refuses an empty tag. The committed `package.json` is never edited.

The tools are the extension's own: `@vscode/vsce` and `ovsx` are `devDependencies` of the extension, run as
`npx --no-install`, so the kernel pins no npm tool version. The publish runs `npm ci --ignore-scripts` first, and
the token is not in the container for that line: `OVSX_PAT` reaches only the `ovsx publish` line, by name.

The pack runs the extension's install scripts, and the publish keeps some of what they could leave behind away
from the token. Both publish lines get a new, empty `HOME` of their own, never the `build/home` the pack used,
and both run with `--workspaces=false`, so a `package.json` above the extension cannot move npm out of it. Before
anything runs, the extension's `.npmrc`, `package.json`, `package-lock.json` and `npm-shrinkwrap.json` must be
exactly what `HEAD` holds: a changed or missing committed file refuses, and so does one git does not track,
ignored or not. A checkout whose eol or filter attributes rewrite those files is refused too.

That check catches drift and a planted npm file; it is not a boundary. A pack in the same checkout can also write
the product's `.git`, or create a repository of its own at a product root below the top level, and nothing the
publish reads can tell a forged commit from a real one. The boundary is a
checkout no pack ran in: the promotion job below, which downloads the `.vsix` and its record. Publishing from
the tree a pack just ran in hands `OVSX_PAT` to a container that tree's build scripts could have prepared.

`build:vsix-pack` compiles nothing itself: vsce runs the extension's `vscode:prepublish` script, so an extension
that is built (TypeScript, a bundler) declares it, e.g. `"vscode:prepublish": "npm run compile"`. Without it the
pack fails with vsce's own message that the extension's entrypoint is missing.

`OVSX_PAT` is an Actions secret. The command passes it with `env: { pass: [OVSX_PAT] }`, and the derived release
hands that step the secret of the same name. A publish member of the release aggregate must come before
`release:github-publish`, as every publish does.

### Another Open VSX server (si#1122)

A release publishes to one server. Without more, that is open-vsx.org with `OVSX_PAT`. The entry's `open_vsx:`
names another, and the lookup, `ovsx publish --registryUrl` and the read-back then all ask that one:

```yaml
  ext:
    kind: vsix
    # ...
    open_vsx: { url_from: OVSX_REGISTRY_URL, token_from: MY_OVSX_PAT }
```

`url_from:` names a repository variable or secret the URL is read from when the publish runs; `url:` writes the
URL itself instead. Either is held to https (http only to a loopback host), and `token_from:` names the secret
the server's token is read from, named explicitly even when it is `OVSX_PAT`. The load checks the table on every
`vsix` entry, published or not. Neither name goes under `env: pass:`: the kernel derives both onto the launcher's
list and the publish command's own, as it does for a deploy's names, and the release hands the step both; after
adding `open_vsx:`, re-render the launchers (`simplon init --dir . --launchers-only`).

While the repository's `OVSX_REGISTRY_URL` is unset or empty, the release does not publish the extension and says
so: the `release` job's secrets check writes a notice and a line in the run's summary that the promotion job is
skipped, leaves the secrets only that job passes unchecked (naming them), and the job shows as skipped, never as a publish that went green. Run by
hand with the variable unset, `release:open-vsx` refuses and publishes nothing; it never falls back to
open-vsx.org.

After the publish the task asks Open VSX for the version and compares the sha256 it serves with the file's. A
read-back that does not see the version within its limit is red with `published (ovsx rc 0) but not visible after
<N> s; rerun this job to confirm`: the upload went through, the registry may still be scanning it, and rerunning the
job confirms rather than publishes twice.

{{< callout type="info" >}}
The release derives the promotion job (si#916). Place the `release:open-vsx` command in the release group and
leave it out of the release aggregate: release.yml then runs it in a job of its own, named after the command,
after the jobs that built the `.vsix` and its record, which hand both over. Its token scopes are its task's in the
catalogue, and its time limit the release job's, unless the command says `ci: { timeout_minutes: 30 }`
(si#1064): a hung read-back then frees the runner after that limit. A rehearsal runs it with `--dry-run` and without the secret; the `release` job checks that the secret
is set before it cuts the tag. A job a product still declares for the command keeps running it, through
`command:` or a `run:` line that calls the launcher with it, and no second job is derived. A command declared
`unattended: false` gets no job: release.yml names it in a comment, and a person runs it. A publish placed in the derived `release` job while the
build runs in `artifacts` is refused as a job loop.

Putting `build:vsix-pack` and `test:vsix` into the release aggregate instead does derive, and it is unsafe twice.
The `release` job then packs and publishes in one checkout, so the extension's install scripts run in the tree
the token's container reads. And a rerun packs again, and a `.vsix` is not byte-for-byte reproducible, so the
rerun gets a new digest. If the first attempt uploaded and its read-back timed out, the rerun's bytes differ from
what Open VSX holds, and the publish is refused for that tag for good. Keep the publish out of the aggregate and
let the release derive its job.
{{< /callout >}}

## When a publish is refused

Both halves send a GitHub token only to GitHub's own hosts - `ghcr.io` and `nuget.pkg.github.com`.
Point either at another registry and the answer is a refusal that names the host, not a token quietly
handed to whoever the manifest named. The VS Code extension sends no GitHub token at all: `OVSX_PAT` reaches
only the extension's own `ovsx`, on its publish line.

And the failure everyone hits once: `gh auth login` does not request the package scopes. The fix is in
every message that could be caused by it -

```text
gh auth refresh -h github.com -s read:packages,write:packages
```

`read:packages` is the one a **consumer** needs, which is worth knowing because the first person to hit
it is usually not the person who published.

## Why there is no Maven task, and why the PyPI task came late

The obvious next question about this chapter is why it has two rows and not four. .NET gets a task, C++
gets a task, and the two languages with the biggest package ecosystems on earth get nothing - which
reads as a gap, and was filed as one.

It was measured before it was filled. On 2026-09-14, over the six products that install this kernel -
their manifests, their build files and all **fifteen** of their CI workflows, read through the GitHub
API:

| looked for | found |
|---|---|
| `twine` or a PyPI publish action | none |
| a Gradle or Maven publish | none |
| `dotnet nuget push` | none |
| `conan upload` | none |
| a manifest placing `build:nuget-pack`, `release:nuget` or `release:conan` | none |

**Not one product in the family publishes a language package.** Not a wheel, not a jar, not a nupkg, not
a Conan package. The two tasks this chapter documents are placed by nobody, and the demos they were
shown on are throwaway trees.

The candidate the ticket named did not survive the measurement either. cleon is the family's Java
product that publishes, so it was the one to ask what a Maven publishing task would be worth - and cleon has
no Maven build at all: it is an Eclipse/p2 project that publishes an **update site**. netctl's Gradle
build names `mavenCentral()` once, to *read* dependencies. The count of reachable products that could
place a Maven publishing task is zero.

### What every product does publish, and it is already the same for all four languages

- **a container image** - `release:image`
- **a directory a pipeline pulls** - `release:artifact`
- **files a person downloads** - `release:asset`

None of the three knows what language built what it moves, and all twelve publishing commands across the
family bind one of them or the product's own body. **That is where the symmetry is**: Python and Java
hand things over exactly the way .NET and C++ do. The asymmetry runs the other way - two languages have
*two extra* tasks that nothing uses.

### Python's answer: the task checks, the derived job uploads

The measurement above stands for the family; simplon itself is the exception it did not count, and si#916
moved its hand-written publish job into the kernel when every release job became derived.

simplon publishes its own wheel through `release:pypi` (si#916), and the task still holds no credential. Its
body checks that every file in `dist/` was built as the tag's version and is the one `test:wheel` installed in a
clean venv and ran, then writes a `published` record. The upload itself is a step the derived release job adds
after the body: `pypa/gh-action-pypi-publish` by Trusted Publishing, in the `pypi` environment with
`id-token: write`. Trusted publishing exists only inside a CI run, so a task that uploaded by itself would need an
API token - the exact credential trusted publishing removes. The split keeps the check typeable
(`release pypi --dry-run` from a checkout) and the secret absent.

{{< callout type="info" >}}
**A registry with a token is a `release` task end to end; a registry with Trusted Publishing is a task that
checks plus a derived upload.** `release:nuget` exists because GitHub Packages serves NuGet. `release:conan`
exists because it does *not* serve Conan and a file had to be moved instead. `release:pypi` exists because the
bytes must be checked and recorded before an upload nobody can take back, and the upload is the workflow's.
{{< /callout >}}
