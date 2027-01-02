---
title: "Architecture"
weight: 7
---

GENERATED from `src/firn/architecture/model/simplon/arc42/system/system.firn` by `./simplon.sh build architecture` (si#390).

Every module of `src/python/simplon/` belongs to one component. An import may stay inside its component or go
to a component on a lower layer; two components on the same layer do not import each other. Any other
import is a named exception below, with the ticket that resolves it. `src/python/tests/test_architecture.py`
holds the code to this page.

The whole document, in the chapters of arc42, is [simplon's software architecture](arc42/index.html).

The test reads Python imports only. A body named by text - a product's `impl: "module:function"`, or the
generated command class a catalogue coordinate names - is resolved at run time, and no layer applies to it.

| Layer | Component | What it is for |
|---|---|---|
| 0 | `kernel` | Running a plan: steps, outcomes, the subprocess seam, the log. |
| 1 | `model` | The vocabulary a pipeline is said in: the task and command base classes, the artifact schema and the carrier spec. It imports nothing outside itself. |
| 2 | `manifest` | Reading the configuration, validating it, and building the plan from it. |
| 3 | `adapters` | The tools and platforms a command drives: docker, oras, a registry, a lab, a proxy. |
| 4 | `tasks` | The catalogue's command bodies, and the generators they call. |
| 6 | `cli` | The command line: simplon and simplon init, and what a product may import. |
| 5 | `ui` | Running a plan in front of a person. |

## kernel

`kernel.steps`, `kernel.product`, `kernel.plan`, `kernel.run`, `kernel.limits`, `kernel.awake`, `kernel.provenance`, `kernel.runhost`, `kernel.log`, `kernel.verdict`, `kernel.steplog`, `kernel.secrets`, `kernel.waits`, `kernel.degraded`, `kernel.filelock`, `kernel.moved`

## model

`model.work`, `model.artifactschema`, `model.workflowschema`, `model.automerge`, `model.layouttemplate`, `model.carrierspec`

## manifest

`manifest.load`, `manifest.treeform`, `manifest.commandkeys`, `manifest.yamlkeys`, `manifest.yamllines`, `manifest.yamlwords`, `manifest.modelwords`, `manifest.artifactsection`, `manifest.ports`, `manifest.results`, `manifest.bound`, `manifest.environments`, `manifest.layout`, `manifest.launcherenv`, `manifest.outputs`, `manifest.deployment`, `manifest.signatures`, `manifest.context`, `manifest.catalogue`, `manifest.testlevels`, `manifest.runners`, `manifest.handoffs`, `manifest.documents`, `manifest.merge`, `manifest.sources`, `manifest.vsixregistry`, `manifest.manifestmodel`, `manifest.modelfiles`, `manifest.modelschema`, `manifest.deliverymodel`, `manifest.startchoices`, `manifest.starter`, `manifest.clitaxonomy`

## adapters

`adapters.backend`, `adapters.brew`, `adapters.cachedir`, `adapters.checksum`, `adapters.tempclean`, `adapters.treearchive`, `adapters.clablifecycle`, `adapters.clabrender`, `adapters.compose`, `adapters.credentials`, `adapters.devcontainer`, `adapters.disk`, `adapters.diskguard`, `adapters.docker`, `adapters.fetch`, `adapters.firnrelease`, `adapters.gh`, `adapters.github`, `adapters.githubpackages`, `adapters.healthgate`, `adapters.host`, `adapters.hostinstall`, `adapters.hostpath`, `adapters.imagenames`, `adapters.interact`, `adapters.estates`, `adapters.labegress`, `adapters.library`, `adapters.labhost`, `adapters.carrierproxy`, `adapters.carriernexus`, `adapters.nexusapi`, `adapters.nexusclient`, `adapters.instancerecord`, `adapters.labinstance`, `adapters.askagain`, `adapters.wholelimit`, `adapters.labnet`, `adapters.linux`, `adapters.modelstart`, `adapters.startimage`, `adapters.nexusproxy`, `adapters.pins`, `adapters.oras`, `adapters.openvsx`, `adapters.portainer`, `adapters.ports`, `adapters.pypi`, `adapters.pyvenv`, `adapters.repofile`, `adapters.tools`, `adapters.topology`, `adapters.tracker`, `adapters.nodetool`, `adapters.systempackages`, `adapters.uvtool`

## tasks

`tasks.completiongen`, `tasks.runreport`, `tasks.testoverview`, `tasks.taskgen`, `tasks.acceptance`, `tasks.allure`, `tasks.artifact`, `tasks.artifactscan`, `tasks.asset`, `tasks.buildfiles`, `tasks.carrier`, `tasks.ciarm64`, `tasks.cidisk`, `tasks.automerge`, `tasks.cipipeline`, `tasks.releasepipeline`, `tasks.releasecells`, `tasks.ciprivileges`, `tasks.dockerdisk`, `tasks.dockerpreflight`, `tasks.claudemd`, `tasks.claudeplugins`, `tasks.cliref`, `tasks.completion`, `tasks.launchers`, `tasks.pythonlock`, `tasks.conan`, `tasks.deploy`, `tasks.monitor`, `tasks.composestack`, `tasks.dockercontainer`, `tasks.devservers`, `tasks.docs`, `tasks.workflowscensus`, `tasks.fetchfile`, `tasks.binary`, `tasks.firneditor`, `tasks.firngen`, `tasks.firnscreen`, `tasks.firnaggregate`, `tasks.firnprojects`, `tasks.firnhost`, `tasks.library`, `tasks.m2library`, `tasks.env`, `tasks.layoutreport`, `tasks.pinreport`, `tasks.generated`, `tasks.gitops`, `tasks.defaultbranch`, `tasks.forkapproval`, `tasks.librarycode`, `tasks.buildcopy`, `tasks.uptodate`, `tasks.packageserver`, `tasks.cachehandoff`, `tasks.handoff`, `tasks.hosttools`, `tasks.image`, `tasks.imageprovenance`, `tasks.imagefile`, `tasks.hostnative`, `tasks.msi`, `tasks.choco`, `tasks.junitsummary`, `tasks.manifestcheck`, `tasks.manifestmodel`, `tasks.modelmigrate`, `tasks.maven`, `tasks.migrate`, `tasks.migratefirn`, `tasks.migratelevels`, `tasks.migratewords`, `tasks.nexus`, `tasks.nuget`, `tasks.vsix`, `tasks.profiles`, `tasks.proxmoxapi`, `tasks.release`, `tasks.githubrelease`, `tasks.releasefiles`, `tasks.homebrewformula`, `tasks.homebrewclosure`, `tasks.homebrewtap`, `tasks.homebrewbinary`, `tasks.pypi`, `tasks.wheeltest`, `tasks.directorytest`, `tasks.pinpr`, `tasks.changepr`, `tasks.mavenpin`, `tasks.releasenotes`, `tasks.surfacediff`, `tasks.takeover`, `tasks.stalebranch`, `tasks.plantuml`, `tasks.asciidoc`, `tasks.kernelpins`, `tasks.denylist`, `tasks.sources`, `tasks.site`, `tasks.taskverbs`, `tasks.testrun`, `tasks.toolchain`, `tasks.typecheck`, `tasks.suiteimage`, `tasks.unittests`, `tasks.vcs`, `tasks.walk`, `tasks.workflows`, `tasks.workflowgen`, and one generated class per catalogue task: `tasks.vcs_commit`, `tasks.vcs_push`, `tasks.vcs_prune_branches`, `tasks.vcs_clean`, `tasks.vcs_auth_scopes`, `tasks.vcs_submodules`, `tasks.vcs_maven_pin`, `tasks.runner_privileges`, `tasks.runner_disk_hygiene`, `tasks.runner_arm64`, `tasks.runner_disk_preflight`, `tasks.runner_disk_cleanup`, `tasks.runner_docker_preflight`, `tasks.support_docker_preflight`, `tasks.support_disk_guard`, `tasks.test_suite`, `tasks.test_typecheck_python`, `tasks.test_generated`, `tasks.test_layout`, `tasks.test_release_notes`, `tasks.test_stale_branch`, `tasks.test_kernel_pins`, `tasks.test_denylist`, `tasks.test_report`, `tasks.test_failures`, `tasks.test_accept`, `tasks.test_manifest_model`, `tasks.test_walk`, `tasks.test_model`, `tasks.test_model_format`, `tasks.test_model_verify`, `tasks.test_model_projects`, `tasks.test_plantuml`, `tasks.test_asciidoc`, `tasks.support_nexus`, `tasks.support_install`, `tasks.support_sources`, `tasks.support_claude_plugins`, `tasks.support_claude_md`, `tasks.support_firn_editor`, `tasks.support_firn_fmt`, `tasks.support_firn_regions_move`, `tasks.support_environments`, `tasks.support_pins`, `tasks.support_layout`, `tasks.support_completion`, `tasks.support_launchers`, `tasks.support_workflows`, `tasks.support_default_branch`, `tasks.support_fork_approval`, `tasks.build_documents`, `tasks.build_site`, `tasks.build_cli_reference`, `tasks.build_acceptance_page`, `tasks.support_workflows_census`, `tasks.test_image`, `tasks.test_image_provenance`, `tasks.build_image`, `tasks.build_image_file`, `tasks.test_file`, `tasks.test_host_file`, `tasks.test_host_gradle`, `tasks.test_host_msi`, `tasks.test_choco`, `tasks.build_vsix_pack`, `tasks.test_directory`, `tasks.test_vsix`, `tasks.release_open_vsx`, `tasks.build_cmake_files`, `tasks.build_dotnet_solution`, `tasks.build_nuget_config`, `tasks.build_nuget_restore`, `tasks.build_conan_cache`, `tasks.build_fetch`, `tasks.build_compile`, `tasks.build_msi`, `tasks.build_choco_pack`, `tasks.build_model`, `tasks.build_model_binary`, `tasks.build_m2_library`, `tasks.build_editor_binary`, `tasks.build_model_projects`, `tasks.build_model_decorate`, `tasks.deploy_carrier`, `tasks.deploy_up`, `tasks.deploy_down`, `tasks.deploy_stop`, `tasks.deploy_start`, `tasks.deploy_version`, `tasks.deploy_run`, `tasks.deploy_dev_servers`, `tasks.deploy_compose`, `tasks.monitor_status`, `tasks.monitor_collect_logs`, `tasks.release_artifact`, `tasks.release_library`, `tasks.release_asset`, `tasks.build_nuget_pack`, `tasks.build_library`, `tasks.test_nuget`, `tasks.release_nuget`, `tasks.release_conan`, `tasks.build_maven_pack`, `tasks.test_maven`, `tasks.release_maven`, `tasks.build_homebrew_formula`, `tasks.test_homebrew_formula`, `tasks.build_homebrew_binary_formula`, `tasks.test_homebrew_binary_formula`, `tasks.release_homebrew_tap`, `tasks.release_image`, `tasks.release_pypi`, `tasks.test_wheel`, `tasks.release_pin_pr`, `tasks.release_notes`, `tasks.release_check`, `tasks.release_tag`, `tasks.release_github_unpublished`, `tasks.release_github_draft`, `tasks.release_github_attach`, `tasks.release_github_publish`, `tasks.tasks_generate`, `tasks.tasks_catalogue`, `tasks.support_migrate`, `tasks.support_model_show`, `tasks.support_model`, `tasks.support_model_migrate`, `tasks.support_toolchain`, `tasks.toolchain_run`

## cli

`cli.__init__`, `cli.start`, `cli.startdialog`, `cli.bootstrap`, `cli.placeholder`, `cli.product`, `cli.library`, `cli.surface`

## ui

`ui.clipboard`, `ui.tui`

## Interfaces

What a component offers others as a seam. Every other import between two components is a dependency, and the whole document draws
both.

| Interface | Offered by | Used by | Class | What it is |
|---|---|---|---|---|
| Command | `model` | `manifest`, `tasks`, `cli` | `model.work.Command` | What every command is: its coordinate, its parameters and its body. Its ports say which kinds of artifacts it takes and gives. |
| Manifest | `manifest` | `adapters`, `tasks`, `cli` | `manifest.context.ProductContext` | What the product says: its data reaches a command through this one reader and never through an import. |
| Deploy backend | `adapters` | `tasks` | `adapters.backend.Backend` | How an environment is deployed, taken down and asked for its state. A product can bring one of its own. |

## Exceptions

| Import | Why | Ticket |
|---|---|---|
| `manifest.context` -> `adapters.modelstart` | The manifest of a product on a firn model comes from firn's container, and starting one is an adapter's work. The import is inside the function, so a product on YAML never reaches it. | si#1333 |

## What is tested

| Test | Level | Type | Execution | Run by |
|---|---|---|---|---|
| Suite | unit | functional | dynamic, automatic | `test simplon` |
| EndToEnd | integration | functional | dynamic, automatic | `test simplon` |
| Types | unit | maintainability | static, automatic | `test typecheck-python` |
| Model | unit | maintainability | static, automatic | `test model` |
| ModelOutput | integration | maintainability | static, automatic | `test model-output` |
| ArchitectureOutput | integration | maintainability | static, automatic | `test architecture` |
| Generated | integration | maintainability | dynamic, automatic | `test generated` |
| ManifestModel | integration | functional | dynamic, automatic | `test manifest-model` |
| ReleaseNotes | integration | maintainability | static, automatic | `test release-notes` |
| Wheel | system | portability | dynamic, automatic | `test wheel` |
| Installer | system | portability | dynamic, automatic | `test installer` |
| Image | system | functional | dynamic, automatic | `test image` |
| MavenPackage | component | portability | static, automatic | `test maven-m2` |
| HomebrewFormula | system | portability | dynamic, automatic | `test homebrew-formula` |
| Walk | acceptance | functional | dynamic, manual | `test simplon-acceptance` |

A gate is held to the commands its workflow runs: "main is green" to `.github/workflows/ci.yml`, "a release is published"
to the checks in `.github/workflows/release.yml`.

| Gate | Criterion | Decided by |
|---|---|---|
| main is green | The kernel does what its tests say, and its types fit. | Suite, EndToEnd, Types |
| main is green | What is generated or written about the code is up to date. | Model, ModelOutput, ArchitectureOutput, Generated, ManifestModel, ReleaseNotes |
| main is green | What is shipped installs and starts. | Wheel, Installer, Image |
| main is green | What is shipped can be built. | `build wheel`, `build image`, `build m2-library`, `build reference`, `build acceptance`, `build architecture-document`, `build installer`, `build site` |
| a release is published | Every package of the release passes its own check. | Wheel, Image, MavenPackage, HomebrewFormula |

## At run time: pipes and filters

A task of simplon's own pipeline that takes or gives an artifact is a filter, and that artifact is a pipe. A filter knows no
other filter: what it needs comes through a pipe.

| Filter | Runs | Takes | Gives |
|---|---|---|---|
| `build installer` | `installer` | `dist`, `kernel-oci` | `install-sh`, `install-ps1` |
| `build site` | `build:site` | `command-reference`, `acceptance-page`, `architecture-document`, `install-sh`, `install-ps1` |  |
| `build homebrew-formula` | `build:homebrew-formula` | `dist`, `pypi-published` | `simplon-formula` |
| `build wheel` | `wheel` |  | `dist` |
| `build reference` | `build:cli-reference` |  | `command-reference` |
| `build acceptance` | `build:acceptance-page` |  | `acceptance-page` |
| `build architecture-document` | `toolchain:run` |  | `architecture-document` |
| `build image` | `build:image` |  | `kernel`, `kernel-oci` |
| `build m2-library` | `build:m2-library` |  | `m2-library` |
| `build maven-pack` | `build:maven-pack` |  | `m2-maven` |
| `test image` | `test:image` | `kernel` | `kernel-checked` |
| `test installer` | `installer-check` | `dist` |  |
| `test wheel` | `test:wheel` | `dist` | `wheel-checked` |
| `test maven-m2` | `test:maven` | `m2-maven` | `m2-maven-checked` |
| `test homebrew-formula` | `test:homebrew-formula` | `simplon-formula`, `dist` | `simplon-formula-checked` |
| `release tag` | `release:tag` | `kernel-notes` | `kernel-tag` |
| `release maven` | `release:maven` | `m2-maven`, `m2-maven-checked` |  |
| `release pypi` | `release:pypi` | `dist`, `wheel-checked` | `pypi-published` |
| `release push-image` | `release:image` | `kernel`, `kernel-oci`, `kernel-checked`, `pypi-published` | `kernel-pushed` |
| `release pin-pr` | `release:pin-pr` | `kernel-pushed` |  |
| `release homebrew-tap` | `release:homebrew-tap` | `simplon-formula`, `simplon-formula-checked` |  |
| `release notes` | `release:notes` |  | `kernel-notes` |
<!-- Generated by firn, do not edit outside protected regions. id=[BlockPage:,54780fd2e7dbee7f] -->
