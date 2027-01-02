---
title: "Directory template"
weight: 11
---

GENERATED from `src/firn/model/simplon/layout/layout.firn` by `./simplon.sh build model`.

What a product authors stands in `src/<technology>/<component>`, with the tests and the packaging of that component
inside it. The tests over more than one component stand in `tests/<level>`, and at the root only what a tool looks
for there. `test layout`, in the CI of every product, is red for what stands elsewhere and is not declared. How to declare a deviation, and how to
move an existing product, is on [the manifest page](../../how/manifest/#layout---where-your-tree-sits).

## Technology names

A technology is the tool that owns the project. A component is the topmost folder with one of its build files, at
any depth; without one it is the first folder below the technology.

| Name | Owns | Build files |
|---|---|---|
| `cpp` | a C++ build | `CMakeLists.txt` |
| `dotnet` | a .NET solution or project | `*.sln`, `*.slnx`, `*.csproj`, `*.fsproj`, `*.vbproj` |
| `java` | a Java build, Gradle or Maven | `pom.xml`, `settings.gradle*`, `build.gradle*` |
| `python` | a Python project, the orchestrator block among them | `pyproject.toml`, `setup.py`, `requirements.txt` |
| `typescript` | a TypeScript or JavaScript package | `package.json` |
| `gradle` | Gradle build logic: plugins and conventions | `settings.gradle*`, `build.gradle*` |
| `firn` | a firn model | `firn.toml` |
| `site` | a website, built with Hugo | `hugo.yaml`, `hugo.yml`, `hugo.toml`, `hugo.json` |
| `adoc` | an AsciiDoc document |  |
| `markdown` | a Markdown document, plans and specs among them |  |
| `compose` | a compose stack | `compose*.yaml`, `compose*.yml`, `docker-compose*.yaml`, `docker-compose*.yml` |
| `docker` | an image, the entrypoint scripts beside its Dockerfile included | `Dockerfile*` |
| `shell` | shell scripts that belong to no other tool |  |
| `packer` | a Packer template and the files it copies in | `*.pkr.hcl`, `*.pkr.json` |
| `as` | an actifsource project, the Eclipse features and the update site of its plugins included | `.asproject` |

## Inside a component

| Path | Holds |
|---|---|
| `src/{technology}/{component}/tests/` | its unit and its component tests; where its build tool has a place of its own for them, that one (`src/test/java`) |
| `src/{technology}/{component}/pkg/Dockerfile` | the recipe of its image, where the image is all it is packaged as |
| `src/{technology}/{component}/pkg/{kind}/` | the recipe and the scripts of one kind of package: `docker/`, `msi/`, `nuget/`, any other by its name on the page of the artifact kinds |

A package that its project file describes has no folder of its own: a wheel (`pyproject.toml`), a NuGet package
(`.csproj`). An image that belongs to no component stands in `src/docker/<name>`. What is built goes to `build/`, never
beside the recipe. [Which level of test stands where](../test-levels/#where-the-tests-of-a-level-live) is with the levels.

## Inside an AsciiDoc document

`{document}` is the document's folder, and `{language}/` is left out where there is one language. AsciiDoc that firn
generates and the product commits follows the same rule; rendered HTML and PDF go to `build/`.

| Path | Holds |
|---|---|
| `src/adoc/{document}/[a-z][a-z]/` | one language, by its ISO 639-1 code; left out where there is only one |
| `src/adoc/{document}/{language}/{document}.adoc` | the entry, which includes the chapters |
| `src/adoc/{document}/{language}/[0-9]*_*/` | one chapter, numbered; what is inside it may nest deeper |
| `src/adoc/{document}/{language}/images/` | the pictures of this language |
| `src/adoc/{document}/diagrams/` | PlantUML, shared by all languages |
| `src/adoc/adr/*.adoc` | the architecture decisions, one per file |

[What docToolchain needs for it](../../how/manifest/#an-asciidoc-document) is on the manifest page.

## The root list

`{product}` is the product's name, a path ending in `/` a whole folder, `*` any characters of one name.

| Path | Tool | Why |
|---|---|---|
| `{product}.sh` | simplon | the way in |
| `{product}.cmd` | simplon | the way in, on Windows |
| `{product}.yaml` | simplon | the launcher's kernel finds the manifest beside it |
| `deploy/completions/` | simplon | `support completion` writes the shell completion here |
| `deploy/image/image.pin` | simplon | the launchers read the kernel image here |
| `deploy/carriers/` | simplon | the state of a deployment carrier |
| `firn.toml` | firn | one firn project for the whole repository |
| `firn-workspace.toml` | firn | the list of the repository's firn projects |
| `.gitignore` | git | rules that reach the whole tree |
| `.gitattributes` | git | rules that reach the whole tree |
| `.gitmodules` | git | git reads it only here |
| `.dockerignore` | Docker | for a build whose context is the root |
| `.github/` | GitHub | workflows are read only here |
| `README.md` | GitHub | the front page |
| `LICENSE` | GitHub | the licence GitHub shows |
| `.claude/` | Claude Code | the settings, read where Claude Code starts |
| `CLAUDE.md` | Claude Code | the working agreements; `support claude md` writes them here |
| `AGENTS.md` | Claude Code | the working agreements for other agents |
| `.devcontainer/` | editors | the dev container specification |
| `.vscode/` | editors | the settings of the opened folder |
| `.editorconfig` | editors | searched from a file upwards |
| `.gitguardian.yaml` | ggshield | read in the working directory |
| `docToolchainConfig.groovy` | docToolchain | the kernel hands docToolchain this path |
| `nuget.config` | NuGet | the kernel writes it here |

These stand in `layout: build_root:`, which is the root unless the product says otherwise:

| Path | Tool | Why |
|---|---|---|
| `settings.gradle*` | Gradle | the settings of the build |
| `build.gradle*` | Gradle | the root project |
| `gradle.properties` | Gradle | read beside the settings |
| `gradle/` | Gradle | the wrapper and the version catalogue |
| `gradlew*` | Gradle | the wrapper's scripts |
| `CMakeLists.txt` | CMake | the top of the build |
| `pyproject.toml` | Python | the project folder of an install |
| `setup.py` | Python | the project folder of an install |
| `mypy.ini` | mypy | read in the working directory |

## The kernel's places

| Path | Holds |
|---|---|
| `src/python/orchestrator` | the orchestrator block of a fresh `simplon init` |
| `src/firn/delivery` | the delivery model, where the manifest is one |
| `src/site` | the website, when `website: source:` names no other place |
| `src/markdown/superpowers` | plans and specs the agent skills write |
| `tests/acceptance` | the acceptance tests |
| `tests/system` | the system tests |
| `tests/integration` | the integration tests, over components that work together |
<!-- Generated by firn, do not edit outside protected regions. id=[LayoutPage:,4a11e31990bfd020] -->
