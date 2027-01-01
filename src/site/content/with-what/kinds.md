---
title: "Artifact kinds"
weight: 6
---

GENERATED from `src/firn/model/simplon/vocabulary/kinds.firn` (the kinds) and
`src/firn/model/simplon/catalogue/tasks.firn` (the ports) by `./simplon.sh build model`.

**Model first.** A change that adds a kind, a port or any other generated name goes in this order: change
the `.firn` model or template, run `./simplon.sh build model`, then write the code and the manifest that
read the new names. Every `./simplon.sh` command loads simplon's manifest first, `build model` too, so code
that reads a name the generated files do not have yet stops every command, the one that would generate
it included. The launcher then names the missing name and its module; set aside the change that reads
it, run `build model`, and bring the change back (si#919).
A catalogue command that simplon's own manifest places is renamed in three steps: add the new one and run `build model`,
place it, then remove the old one and run `build model` again (si#1345).

An artifact names its kind; a port accepts a kind and every kind that refines it.

| Kind | Refines |
|---|---|
| `artifact` |  |
| `image` | `artifact` |
| `directory` | `artifact` |
| `file` | `artifact` |
| `homebrew-formula` | `file` |
| `binary` | `file` |
| `msi` | `file` |
| `vsix` | `file` |
| `site` | `directory` |
| `nuget` | `artifact` |
| `maven` | `artifact` |
| `conan` | `artifact` |
| `test-result` | `artifact` |
| `release-notes` | `artifact` |
| `tag` | `artifact` |
| `release` | `artifact` |
| `github-release` | `release` |
| `release-assets` | `release` |
| `published` | `artifact` |
| `pushed` | `artifact` |

## Ports

A catalogue command takes and gives artifacts through its ports. A port accepts a kind and every kind that
refines it; a port that binds a parameter receives the bound artifact's name in it.

A command binds a port with `produces: { <port>: <artifact> }` on an output and
`consumes: { <port>: <artifact> }` on an input. The artifact is an `artifacts:` entry whose kind the port accepts.
A port that binds a parameter hands the artifact's name to it; `with: { name: ... }` on that parameter is read as
the same binding, and `simplon manifest migrate` rewrites it into the port's.

| Command | Port | Direction | Accepts | Binds |
|---|---|---|---|---|
| `test:suite` | `binary` | input | `binary` | `binary` |
| `test:denylist` | `artifact` | input | `artifact` | `artifact` |
| `test:manifest-model` | `library` | input | `file` | `library` |
| `test:model` | `library` | input | `file` | `library` |
| `test:model` | `libraries` | input | `directory` | `libraries` |
| `test:model-format` | `library` | input | `file` | `library` |
| `test:model-format` | `libraries` | input | `directory` | `libraries` |
| `test:model-verify` | `library` | input | `file` | `library` |
| `test:model-verify` | `libraries` | input | `directory` | `libraries` |
| `support:firn-fmt` | `library` | input | `file` | `library` |
| `support:firn-fmt` | `libraries` | input | `directory` | `libraries` |
| `support:firn-regions-move` | `library` | input | `file` | `library` |
| `support:firn-regions-move` | `libraries` | input | `directory` | `libraries` |
| `build:site` | `pages` | input | `file` |  |
| `build:site` | `site` | output | `site` |  |
| `build:cli-reference` | `page` | output | `file` |  |
| `build:acceptance-page` | `page` | output | `file` |  |
| `test:image` | `image` | input | `image` | `name` |
| `test:image` | `source` | input | `directory` |  |
| `test:image` | `test-result` | output | `test-result` | `results` |
| `test:image-provenance` | `image` | input | `image` | `name` |
| `build:image` | `file` | input | `file` |  |
| `build:image` | `image` | output | `image` | `name` |
| `build:image` | `archive` | output | `directory` | `archive` |
| `build:image-file` | `image` | input | `image` | `name` |
| `build:image-file` | `file` | output | `file` | `file` |
| `test:file` | `file` | input | `file` | `file` |
| `test:file` | `test-result` | output | `test-result` | `results` |
| `test:host-file` | `file` | input | `file` | `file` |
| `test:host-file` | `test-result` | output | `test-result` | `results` |
| `test:host-gradle` | `test-result` | output | `test-result` | `results` |
| `test:host-msi` | `file` | input | `msi` | `file` |
| `test:host-msi` | `test-result` | output | `test-result` | `results` |
| `test:choco` | `nuget` | input | `nuget` | `file` |
| `test:choco` | `test-result` | output | `test-result` | `results` |
| `build:vsix-pack` | `vsix` | output | `vsix` | `name` |
| `test:directory` | `directory` | input | `directory` | `directory` |
| `test:directory` | `test-result` | output | `test-result` | `results` |
| `test:vsix` | `vsix` | input | `vsix` | `file` |
| `test:vsix` | `test-result` | output | `test-result` | `results` |
| `release:open-vsx` | `vsix` | input | `vsix` | `name` |
| `release:open-vsx` | `evidence` | input | `test-result` |  |
| `build:nuget-config` | `nuget` | input | `nuget` | `name` |
| `build:nuget-restore` | `nuget` | input | `nuget` | `name` |
| `build:conan-cache` | `conan` | input | `conan` | `name` |
| `build:fetch` | `file` | output | `file` | `name` |
| `build:compile` | `binary` | output | `binary` | `name` |
| `build:msi` | `binary` | input | `binary` | `binary` |
| `build:msi` | `msi` | output | `msi` | `name` |
| `build:choco-pack` | `msi` | input | `msi` | `installer` |
| `build:choco-pack` | `nuget` | output | `nuget` | `name` |
| `build:model` | `library` | input | `file` | `library` |
| `build:model` | `libraries` | input | `directory` | `libraries` |
| `build:model-binary` | `library` | input | `file` | `library` |
| `build:m2-library` | `library` | output | `file` | `library` |
| `build:editor-binary` | `file` | output | `file` | `file` |
| `build:model-decorate` | `library` | input | `file` | `library` |
| `build:model-decorate` | `libraries` | input | `directory` | `libraries` |
| `deploy:up` | `source` | input | `artifact` |  |
| `release:artifact` | `directory` | input | `directory` | `name` |
| `release:artifact` | `evidence` | input | `test-result` |  |
| `release:library` | `directory` | input | `directory` | `name` |
| `release:library` | `evidence` | input | `test-result` |  |
| `build:nuget-pack` | `nuget` | output | `nuget` | `name` |
| `build:library` | `library` | output | `directory` | `library` |
| `test:nuget` | `nuget` | input | `nuget` | `name` |
| `test:nuget` | `test-result` | output | `test-result` | `results` |
| `release:nuget` | `nuget` | input | `nuget` | `name` |
| `release:nuget` | `evidence` | input | `test-result` |  |
| `release:conan` | `conan` | input | `conan` | `name` |
| `release:conan` | `evidence` | input | `test-result` |  |
| `build:maven-pack` | `maven` | output | `maven` | `name` |
| `test:maven` | `maven` | input | `maven` | `name` |
| `test:maven` | `test-result` | output | `test-result` | `results` |
| `release:maven` | `maven` | input | `maven` | `name` |
| `release:maven` | `evidence` | input | `test-result` |  |
| `build:homebrew-formula` | `wheel` | input | `directory` | `wheel` |
| `build:homebrew-formula` | `published` | input | `published` |  |
| `build:homebrew-formula` | `formula` | output | `homebrew-formula` | `formula` |
| `test:homebrew-formula` | `formula` | input | `homebrew-formula` | `formula` |
| `test:homebrew-formula` | `wheel` | input | `directory` | `wheel` |
| `test:homebrew-formula` | `test-result` | output | `test-result` | `results` |
| `build:homebrew-binary-formula` | `binary` | input | `binary` | `binary` |
| `build:homebrew-binary-formula` | `assets` | input | `release-assets` | `assets` |
| `build:homebrew-binary-formula` | `formula` | output | `homebrew-formula` | `formula` |
| `test:homebrew-binary-formula` | `binary` | input | `binary` | `binary` |
| `test:homebrew-binary-formula` | `formula` | input | `homebrew-formula` | `formula` |
| `test:homebrew-binary-formula` | `test-result` | output | `test-result` | `results` |
| `release:homebrew-tap` | `formula` | input | `homebrew-formula` | `formula` |
| `release:homebrew-tap` | `evidence` | input | `test-result` |  |
| `release:image` | `image` | input | `image` | `name` |
| `release:image` | `archive` | input | `directory` | `archive` |
| `release:image` | `evidence` | input | `test-result` |  |
| `release:image` | `published` | input | `published` |  |
| `release:image` | `record` | output | `pushed` | `record` |
| `release:pypi` | `wheel` | input | `directory` | `wheel` |
| `release:pypi` | `evidence` | input | `test-result` |  |
| `release:pypi` | `published` | output | `published` | `published` |
| `test:wheel` | `wheel` | input | `directory` | `wheel` |
| `test:wheel` | `test-result` | output | `test-result` | `results` |
| `release:pin-pr` | `record` | input | `pushed` | `record` |
| `release:notes` | `release-notes` | output | `release-notes` | `name` |
| `release:tag` | `release-notes` | input | `release-notes` |  |
| `release:tag` | `tag` | output | `tag` |  |
| `release:github-draft` | `release-notes` | input | `release-notes` | `name` |
| `release:github-attach` | `files` | input | `file` |  |
| `release:github-attach` | `directories` | input | `directory` |  |
| `release:github-attach` | `evidence` | input | `test-result` |  |
| `release:github-attach` | `release-assets` | output | `release-assets` | `assets` |
| `release:github-publish` | `github-release` | output | `github-release` |  |
| `toolchain:run` | `source` | input | `artifact` |  |
| `toolchain:run` | `out` | output | `artifact` |  |

**A release consumes the results of the tests on what it publishes.** Every publish leaf has an `evidence` input
port accepting `test-result`. A task under `ci: release:` that consumes an artifact must bind
every test result about it there, and at least one must exist (rule 6). A test result is about what its producer consumes, directly:
a unit test of the source is not a test of the image built from it. The notes, the tag, the bundle and the evidence
itself need none. One widening (si#789): an artifact bound to an input port that declares
`verifies_against_evidence` is covered by the tests about an artifact the same task produced beside it, when
the release consumes that one too, because that port's body holds it against what the evidence ran before it
publishes. On every other port rule 6 is as strict as without it. The ports that declare it:

- `release:image`, port `archive`

A release command whose body holds every reference it publishes against what the evidence ran refuses with no
evidence bound, so under `ci: release:` its evidence port must be bound even when the command binds nothing
else (si#938). The ports that declare `compares_evidence`:

- `release:open-vsx`, port `evidence`
- `release:nuget`, port `evidence`
- `release:maven`, port `evidence`
- `release:homebrew-tap`, port `evidence`
- `release:image`, port `evidence`
- `release:pypi`, port `evidence`
- `release:github-attach`, port `evidence`

The evidence is read before anything is published (si#434). The load checks the binding; at run time every bound
record is read before the publish body runs, and a record that is missing, red or without a verdict stops it.
The commands whose port declares `compares_evidence` (the list above) also compare what the record tested with what
they would publish (si#439, si#938): each run names the reference and the id it tested, so a reference no run
names, or one any run names with other bytes, is refused.
<!-- Generated by firn, do not edit outside protected regions. id=[Docs:,639dbaef409b932c] -->
