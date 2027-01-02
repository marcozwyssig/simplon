---
title: "Command coordinates"
weight: 10
---

GENERATED from `src/firn/model/simplon/catalogue/` (`tasks.firn`, `groups.firn`) by `./simplon.sh build model`.

Every command the kernel's catalogue offers, by the namespace its coordinate opens with. What each namespace is for
and what a product brings to it is in [The five phases](../phases/); what one command does is said in the
[command reference](../commands/). A command marked "placed as" is in every product under those words; any other is
offered, and a product places it ([Offered, or placed](../../how/task-and-command/#offered-or-placed)). A `test:`
command names the [level and the type](../test-levels/#level-and-type) it says itself; the task says what is not there.
One marked "static" does not run what it looks at.

A **phase**, `support` and a **shelf** are groups of the command tree: a coordinate named after one may only be
placed there. A **family** names no group, and a product places its commands where it likes
([Placement or family](../../how/task-and-command/#placement-or-family-which-half-of-a-coordinate-says-where-it-goes)).

| Namespace | Kind | Commands |
|---|---|---|
| [`build`](#build) | phase, agnostic | 27 |
| [`test`](#test) | phase, agnostic | 33 |
| [`release`](#release) | phase, agnostic | 18 |
| [`deploy`](#deploy) | phase, env-first | 9 |
| [`monitor`](#monitor) | phase, env-first | 2 |
| [`support`](#support) | not a phase | 24 |
| [`runner`](#runner) | shelf in `support` | 6 |
| [`vcs`](#vcs) | family | 7 |
| [`tasks`](#tasks) | family | 2 |
| [`toolchain`](#toolchain) | family | 1 |

Commands in the catalogue: 129.

## `build`

Commands: 27.

- `build:acceptance-page`
- `build:choco-pack`
- `build:cli-reference`
- `build:cmake-files`
- `build:compile`
- `build:conan-cache`
- `build:documents`
- `build:dotnet-solution`
- `build:editor-binary`
- `build:fetch`
- `build:homebrew-binary-formula`
- `build:homebrew-formula`
- `build:image`
- `build:image-file`
- `build:library`
- `build:m2-library`
- `build:maven-pack`
- `build:model`
- `build:model-binary`
- `build:model-decorate`
- `build:model-projects`
- `build:msi`
- `build:nuget-config`
- `build:nuget-pack`
- `build:nuget-restore`
- `build:site`
- `build:vsix-pack`

## `test`

Commands: 33.

- `test:accept`
- `test:asciidoc`, level `unit`, type `maintainability`, static
- `test:choco`, level `component`, type `portability`
- `test:denylist`, level `unit` (`component` with its port `artifact` bound), type `security`, static
- `test:directory`, level `component`, type `functional`, static
- `test:failures`
- `test:file`, level `component`, type `functional`
- `test:generated`, level `integration`, type `maintainability`
- `test:homebrew-binary-formula`, level `component`, type `portability`
- `test:homebrew-formula`, level `component`, type `portability`
- `test:host-file`, level `component`, type `functional`
- `test:host-gradle`
- `test:host-msi`, level `component`, type `portability`
- `test:image`, level `component`, type `functional`
- `test:image-provenance`, level `component`, type `security`, static
- `test:kernel-pins`, level `integration`, type `maintainability`, static
- `test:layout`, placed as `test layout`
- `test:manifest-model`, level `integration`, type `functional`
- `test:maven`, level `component`, type `portability`, static
- `test:model`, level `unit`, type `maintainability`, static
- `test:model-format`, level `unit`, type `maintainability`, static
- `test:model-projects`, level `unit`, type `maintainability`, static
- `test:model-verify`, level `integration`, type `maintainability`, static
- `test:nuget`, level `component`, type `portability`
- `test:plantuml`, level `unit`, type `maintainability`, static
- `test:release-notes`, level `integration`, type `maintainability`, static
- `test:report`, placed as `test report`
- `test:stale-branch`, level `integration`, type `maintainability`, static
- `test:suite`
- `test:typecheck-python`, level `unit`, type `maintainability`, static
- `test:vsix`, level `component`, type `portability`, static
- `test:walk`, level `acceptance`, type `functional`
- `test:wheel`, level `component`, type `portability`

## `release`

Commands: 18.

- `release:artifact`
- `release:asset`
- `release:check`
- `release:conan`
- `release:github-attach`
- `release:github-draft`
- `release:github-publish`
- `release:github-unpublished`
- `release:homebrew-tap`
- `release:image`
- `release:library`
- `release:maven`
- `release:notes`
- `release:nuget`
- `release:open-vsx`
- `release:pin-pr`
- `release:pypi`
- `release:tag`

## `deploy`

Commands: 9.

- `deploy:carrier`
- `deploy:compose`
- `deploy:dev-servers`
- `deploy:down`
- `deploy:run`
- `deploy:start`
- `deploy:stop`
- `deploy:up`
- `deploy:version`

## `monitor`

Commands: 2.

- `monitor:collect-logs`
- `monitor:status`

## `support`

Commands: 24.

- `support:claude-md`, placed as `support claude md`
- `support:claude-plugins`, placed as `support claude plugins`
- `support:completion`, placed as `support completion`
- `support:default-branch`
- `support:disk-guard`
- `support:docker-preflight`
- `support:environments`
- `support:firn-editor`
- `support:firn-fmt`
- `support:firn-regions-move`
- `support:fork-approval`
- `support:install`, placed as `support install`
- `support:launchers`, placed as `support launchers`
- `support:layout`, placed as `support layout`
- `support:migrate`, placed as `support manifest migrate`
- `support:model`, placed as `support manifest model`
- `support:model-migrate`, placed as `support model migrate`
- `support:model-show`, placed as `support model show`
- `support:nexus`
- `support:pins`
- `support:sources`, placed as `support sources`
- `support:toolchain`, placed as `support toolchain`
- `support:workflows`, placed as `support github workflows`
- `support:workflows-census`

## `runner`

Commands: 6.

- `runner:arm64`
- `runner:disk-cleanup`, placed as `support runner disk-cleanup`
- `runner:disk-hygiene`
- `runner:disk-preflight`, placed as `support runner disk-preflight`
- `runner:docker-preflight`, placed as `support runner docker-probe`
- `runner:privileges`

## `vcs`

Commands: 7.

- `vcs:auth-scopes`, placed as `support git auth-scopes`
- `vcs:clean`, placed as `support git clean`
- `vcs:commit`, placed as `support git commit`
- `vcs:maven-pin`
- `vcs:prune-branches`, placed as `support git prune-branches`
- `vcs:push`, placed as `support git push`
- `vcs:submodules`

## `tasks`

Commands: 2.

- `tasks:catalogue`, placed as `support tasks catalogue`
- `tasks:generate`, placed as `support tasks generate`

## `toolchain`

Commands: 1.

- `toolchain:run`
<!-- Generated by firn, do not edit outside protected regions. id=[Docs:,3194e6f8928738da] -->
