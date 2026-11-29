# si#549: build, check and publish a VS Code extension (Open VSX)

Status: design, decided by Marco on 2026-11-29 (choice lists in the session that wrote this file). Milestone
M1, lane L4. Answers firn#197 as re-scoped by Marco on 2026-11-14 ("building and publishing the VS Code
extension are simplon tasks, not firn's own jobs").

## 1. Intent

Marco 2026-11-29: what matters is that the VS Code extension can be built and published. Today firn does it
with three tasks of its own (`orchestrator/extension.py`, 628 lines): `extension-package` (`build
extension`), `extension-check` (`test vsix`) and `extension-publish` (`release publish-extension`, to the
Visual Studio Marketplace with `VSCE_PAT`); `release attach` puts the checked `.vsix` on the GitHub release.
None of that needs product knowledge beyond data (where the sources are, which licence, which listing page),
so it belongs in the kernel. Then firn replaces its three tasks with the kernel's and deletes its module.

## 2. Goals, non-goals, anti-goals

Goals (approach A, Marco 2026-11-29):

- `build:vsix-pack`: package an extension's source directory into a `.vsix` stamped with the release
  version.
- `test:vsix`: check a `.vsix` the way VS Code reads it on install, writing a test result (the evidence rule
  6 asks for before anything is published).
- `release:open-vsx`: publish the checked `.vsix` to Open VSX (Marco 2026-11-29: Open VSX now), reading it
  back after publishing.
- firn can delete `extension-package`, `extension-check`, `extension-publish` and `orchestrator/extension.py`.

Non-goals:

- The Visual Studio Marketplace (Marco 2026-11-29: later). Its task (`release:vscode-marketplace`, `vsce
  publish`) has the same shape and hangs off the same checked `.vsix`; reopens as its own part of this
  ticket when Marco asks for it.
- Running the extension's own tests (`test extension-tests` stays a `toolchain:run` line of firn's).
- Installing the extension into a real VS Code in CI (no VS Code in any image; firn docs/07 section 7).

Anti-goals:

- A published extension that is not the bytes the check inspected (si#553's rule: publish only what was
  checked).
- A development build reaching a registry: only a release version `X.Y.Z` is packaged for publishing.
- The token reaching anything but the publish command, or appearing in a manifest line.
- A rerun of a red release that publishes a second time or fails because the version is already there, when
  the bytes there are this release's (rerun the failed job, never a second tag).
- A publish tool whose version nobody chose.

## 3. Constraints

- Measured population (2026-10-25 GitHub code search over every `marcozwyssig` repository, confirmed by
  Marco's 2026-11-14 decision): one VS Code extension, firn's (`src/typescript/vscode`, publisher `zwyssig`,
  name `firn`).
- Open VSX: the namespace `zwyssig` exists and the token is available (Marco 2026-11-29); it goes into
  firn's Actions secrets as `OVSX_PAT` and reaches only the publish command through `env: { pass:
  [OVSX_PAT] }` (si#492).
- firn pins its packaging tool as a devDependency of the extension (`"@vscode/vsce": "4.0.0"`, lockfile
  integrity, `npx --no-install vsce`, firn#1041): the tool that holds a token is a version somebody chose.
- The version is the release tag without its `v`; the committed `package.json` is never edited
  (`--no-update-package-json`); a tag that is not `vX.Y.Z` has no version to take (firn's
  `version_for`).
- Every npm call runs in a pinned image through the kernel's container line, as firn's do today.

## 4. The design

### 4.1 `build:vsix-pack`

Parameters (manifest data): the extension's source directory; the image with node and npm; the release tag
(passed by the release like firn's `release all` does); optional extra files to place beside
`package.json` for packaging (firn: the root `LICENSE`, which vsce wants there); optional listing page
(`--readme-path`, firn #197: the page the listing shows is not the README). It runs `npm ci` and the
extension's pinned `vsce package --no-update-package-json` with the stamped version, writes the `.vsix` to
its declared output path, and produces a `file` artifact. vsce asks on stdin in some cases; stdin is closed
and such a question is a refusal naming it (firn #315).

### 4.2 `test:vsix`

Consumes the `.vsix` and the expected identity (publisher, name, the version from the tag) and checks, as
firn's `extension-check` does: a zip that reads back, `extension.vsixmanifest`, `extension/package.json`
naming `<publisher>.<name>` at that version, `engines.vscode` present, the `main` file packaged. Its record
has `test:file`'s shape (path and sha256), so the publish step uploads only the bytes it inspected.

### 4.3 `release:open-vsx`

Consumes the `.vsix` and its `test:vsix` result (rule 6) and runs the extension's pinned `ovsx publish
--packagePath <vsix>` with `OVSX_PAT` from the environment (my call: `ovsx` is a devDependency of the
extension like `vsce`, run with `npx --no-install`; missing, it is a refusal naming the devDependency to
add). On a dry run it publishes nothing and says what it would publish. After publishing it reads the
version back from Open VSX's API and compares the published file's sha256 with the record's. When the
version is already published: identical bytes are "present, nothing to do"; different bytes are a refusal
naming both digests. The bytes stay the same across a rerun because of si#789, not because packaging is
reproducible: the `.vsix` is a producer on the tag, built once by the derived `artifacts` job, and the
promotion job that publishes downloads it, so a rerun of a failed publish job publishes the same file
(firn's move must wire `build extension` and `test vsix` as producers, not as members of `release all`; my
call, answering the builder check). Right after `ovsx publish` the version may not be visible yet (Open VSX
may scan uploads first; firn found the Marketplace's index lags a minute or two): the read-back polls with a
time limit, and a timeout is red with its own sentence, "published (ovsx rc 0) but not visible after N s;
rerun this job to confirm", whose rerun then lands on the "present" branch (my call: no verdict is not
green). A publish member before the GitHub release's publish (rule 8 order, as for nuget and
maven).

### 4.4 firn's move

After a simplon release carries the three tasks: firn's `build extension`, `test vsix` and `release
publish-extension` (renamed as firn likes) name the kernel coordinates with their data, `ovsx` joins the
extension's devDependencies, `OVSX_PAT` goes into the repository's secrets, and the three product tasks and
`orchestrator/extension.py` are deleted. firn does this in its own repository; simplon tells firn's session
when the release is out.

## 5. Approaches considered

- **A. Three catalogue tasks; firn's product tasks go** (picked, Marco 2026-11-29): matches the firn#197
  decision; Open VSX now and the Marketplace later hang off the same checked package.
- B. Only the publish task in the kernel; firn keeps packaging and checking. Rejected: product Python for
  work that needs no product knowledge.

## 6. Left to the builder

- Open VSX's API for the read-back (endpoint and which field carries the file's sha256), measured against
  the real registry with a version that exists.
- How the release passes the tag to `build:vsix-pack` and how the three ports wire into the derived release
  (si#789: built on the tag by the `artifacts` job, promoted by a download).
- Whether firn's "is current" fingerprint skip in packaging is worth keeping in the kernel task.
- Catalogue kinds (`vsix` refining `file`, or `file` as is), census entries, docs.

## 7. Acceptance

- Against firn's tree in a scratch copy: `build:vsix-pack` with `--tag v0.21.0` writes a `.vsix` that
  `test:vsix` passes; a `.vsix` stamped with another version, without `main`, or not a zip fails the check,
  each with its own sentence.
- `release:open-vsx` dry run names what it would publish and publishes nothing; the read-back is measured
  against a version already on Open VSX (identical bytes: present; a different file: refused).
- The first real publish runs only with Marco's yes, from firn's release after firn's move.
