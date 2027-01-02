# GENERATED from src/firn/model/simplon/vocabulary/kinds.firn (the kinds) and
# src/firn/model/simplon/catalogue/tasks.firn (the ports) by `./simplon.sh build model`. Do not edit:
# firn rewrites the whole file on every run, and this file has no protected region. If it is missing or
# empty, every `./simplon.sh` command stops at import: `git checkout -- src/python/simplon/model/artifactschema.py`.
"""The `artifacts:` entry of each kind, as a pydantic model (si#344 B2, spec B.1-B.3).

One class per kind of the catalogue's vocabulary. A kind that refines another is a subclass of it, so
`isinstance(entry, DirectoryEntry)` holds for a `site` too: a reader accepts a kind and every kind that
refines it. A key the kind does not declare is refused by name (`_known`); a declared key's value has
the SHAPE the model gives it (`_typed`). Which keys a reader NEEDS is `NEEDS`, applied by
`simplon.manifest.artifactsection.entry`. Every refusal here is a `raise ValueError` in the root's validators,
where the refusal census counts it.
"""
from __future__ import annotations

import datetime
import difflib
from collections.abc import Mapping
from typing import ClassVar, NamedTuple, TypeAlias

from pydantic import BaseModel, ConfigDict, ValidationInfo, field_validator, model_validator

#: A field's type, by the SHAPE the model gives its key. `_typed` makes a present value fit it first.
_text: TypeAlias = "str | None"
_texts: TypeAlias = "tuple[str, ...] | None"
_table: TypeAlias = "dict[str, str] | None"
_flag: TypeAlias = "bool | None"
_untyped: TypeAlias = object

#: Each kind and the one kind it refines, "" for the root - the catalogue's `kinds:`, from the same model.
REFINES: dict[str, str] = {
    "artifact": "",
    "image": "artifact",
    "directory": "artifact",
    "file": "artifact",
    "homebrew-formula": "file",
    "binary": "file",
    "msi": "file",
    "vsix": "file",
    "site": "directory",
    "nuget": "artifact",
    "maven": "artifact",
    "conan": "artifact",
    "test-result": "artifact",
    "release-notes": "artifact",
    "tag": "artifact",
    "release": "artifact",
    "github-release": "release",
    "release-assets": "release",
    "published": "artifact",
    "pushed": "artifact",
}



class Port(NamedTuple):
    """One port of a catalogue command (si#344 C.1): its name, `input` or `output`, the kind it accepts (and
    every kind refining it), the body parameter that receives the bound artifact's name ("" for none) and
    the keys it needs on the entry it reads."""

    name: str
    direction: str
    accepts: str
    param: str
    needs: tuple[str, ...]


#: Each catalogue command that takes or gives an artifact -> its ports, inputs first.
PORTS: dict[str, tuple[Port, ...]] = {
    "test:suite": (
        Port("binary", "input", "binary", "binary", ("path", "platform", )),
    ),
    "test:denylist": (
        Port("artifact", "input", "artifact", "artifact", ()),
    ),
    "test:manifest-model": (
        Port("library", "input", "file", "library", ("path", )),
    ),
    "test:model": (
        Port("library", "input", "file", "library", ("path", )),
        Port("libraries", "input", "directory", "libraries", ("path", )),
    ),
    "test:model-format": (
        Port("library", "input", "file", "library", ("path", )),
        Port("libraries", "input", "directory", "libraries", ("path", )),
    ),
    "test:model-verify": (
        Port("library", "input", "file", "library", ("path", )),
        Port("libraries", "input", "directory", "libraries", ("path", )),
    ),
    "support:firn-fmt": (
        Port("library", "input", "file", "library", ("path", )),
        Port("libraries", "input", "directory", "libraries", ("path", )),
    ),
    "support:firn-regions-move": (
        Port("library", "input", "file", "library", ("path", )),
        Port("libraries", "input", "directory", "libraries", ("path", )),
    ),
    "build:site": (
        Port("pages", "input", "file", "", ()),
        Port("site", "output", "site", "", ()),
    ),
    "build:cli-reference": (
        Port("page", "output", "file", "", ("path", )),
    ),
    "build:acceptance-page": (
        Port("page", "output", "file", "", ("path", )),
    ),
    "test:image": (
        Port("image", "input", "image", "name", ("registry", "repository", "dockerfile", "context", )),
        Port("source", "input", "directory", "", ("path", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "test:image-provenance": (
        Port("image", "input", "image", "name", ("registry", "repository", "dockerfile", "context", )),
    ),
    "build:image": (
        Port("file", "input", "file", "", ()),
        Port("image", "output", "image", "name", ("registry", "repository", "dockerfile", "context", )),
        Port("archive", "output", "directory", "archive", ("path", )),
    ),
    "build:image-file": (
        Port("image", "input", "image", "name", ("registry", "repository", "dockerfile", "context", )),
        Port("file", "output", "file", "file", ("path", )),
    ),
    "test:file": (
        Port("file", "input", "file", "file", ("path", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "test:host-file": (
        Port("file", "input", "file", "file", ("path", "platform", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "test:host-gradle": (
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "test:host-msi": (
        Port("file", "input", "msi", "file", ("path", "platform", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "test:choco": (
        Port("nuget", "input", "nuget", "file", ("path", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "build:vsix-pack": (
        Port("vsix", "output", "vsix", "name", ("path", "image", "extension", )),
    ),
    "test:directory": (
        Port("directory", "input", "directory", "directory", ("path", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "test:vsix": (
        Port("vsix", "input", "vsix", "file", ("path", "extension", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "release:open-vsx": (
        Port("vsix", "input", "vsix", "name", ("path", "image", "extension", )),
        Port("evidence", "input", "test-result", "", ()),
    ),
    "build:nuget-config": (
        Port("nuget", "input", "nuget", "name", ("registry", )),
    ),
    "build:nuget-restore": (
        Port("nuget", "input", "nuget", "name", ("registry", "image", "project", )),
    ),
    "build:conan-cache": (
        Port("conan", "input", "conan", "name", ("registry", "repository", "media_type", "path", )),
    ),
    "build:fetch": (
        Port("file", "output", "file", "name", ("path", "url", "sha256", )),
    ),
    "build:compile": (
        Port("binary", "output", "binary", "name", ("path", "platform", )),
    ),
    "build:msi": (
        Port("binary", "input", "binary", "binary", ("path", "platform", )),
        Port("msi", "output", "msi", "name", ("path", "platform", )),
    ),
    "build:choco-pack": (
        Port("msi", "input", "msi", "installer", ("path", "platform", )),
        Port("nuget", "output", "nuget", "name", ("path", )),
    ),
    "build:model": (
        Port("library", "input", "file", "library", ("path", )),
        Port("libraries", "input", "directory", "libraries", ("path", )),
    ),
    "build:model-binary": (
        Port("library", "input", "file", "library", ("path", )),
    ),
    "build:m2-library": (
        Port("library", "output", "file", "library", ("path", )),
    ),
    "build:editor-binary": (
        Port("file", "output", "file", "file", ("path", )),
    ),
    "build:model-decorate": (
        Port("library", "input", "file", "library", ("path", )),
        Port("libraries", "input", "directory", "libraries", ("path", )),
    ),
    "deploy:up": (
        Port("source", "input", "artifact", "", ()),
    ),
    "release:artifact": (
        Port("directory", "input", "directory", "name", ("registry", "repository", "media_type", "path", )),
        Port("evidence", "input", "test-result", "", ()),
    ),
    "release:library": (
        Port("directory", "input", "directory", "name", ("registry", "repository", "path", )),
        Port("evidence", "input", "test-result", "", ()),
    ),
    "build:nuget-pack": (
        Port("nuget", "output", "nuget", "name", ("image", "project", "path", )),
    ),
    "build:library": (
        Port("library", "output", "directory", "library", ("path", )),
    ),
    "test:nuget": (
        Port("nuget", "input", "nuget", "name", ("image", "path", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "release:nuget": (
        Port("nuget", "input", "nuget", "name", ("registry", "path", )),
        Port("evidence", "input", "test-result", "", ()),
    ),
    "release:conan": (
        Port("conan", "input", "conan", "name", ("registry", "repository", "media_type", "path", )),
        Port("evidence", "input", "test-result", "", ()),
    ),
    "build:maven-pack": (
        Port("maven", "output", "maven", "name", ("image", "group", "modules", "path", )),
    ),
    "test:maven": (
        Port("maven", "input", "maven", "name", ("group", "modules", "path", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "release:maven": (
        Port("maven", "input", "maven", "name", ("registry", "group", "modules", "path", )),
        Port("evidence", "input", "test-result", "", ()),
    ),
    "build:homebrew-formula": (
        Port("wheel", "input", "directory", "wheel", ("path", )),
        Port("published", "input", "published", "", ()),
        Port("formula", "output", "homebrew-formula", "formula", ("path", )),
    ),
    "test:homebrew-formula": (
        Port("formula", "input", "homebrew-formula", "formula", ("path", )),
        Port("wheel", "input", "directory", "wheel", ("path", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "build:homebrew-binary-formula": (
        Port("binary", "input", "binary", "binary", ("path", "platform", "asset_name", )),
        Port("assets", "input", "release-assets", "assets", ("path", )),
        Port("formula", "output", "homebrew-formula", "formula", ("path", )),
    ),
    "test:homebrew-binary-formula": (
        Port("binary", "input", "binary", "binary", ("path", "platform", "asset_name", )),
        Port("formula", "input", "homebrew-formula", "formula", ("path", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "release:homebrew-tap": (
        Port("formula", "input", "homebrew-formula", "formula", ("path", )),
        Port("evidence", "input", "test-result", "", ()),
    ),
    "release:image": (
        Port("image", "input", "image", "name", ("registry", "repository", "dockerfile", "context", )),
        Port("archive", "input", "directory", "archive", ("path", )),
        Port("evidence", "input", "test-result", "", ()),
        Port("published", "input", "published", "", ()),
        Port("record", "output", "pushed", "record", ("path", )),
    ),
    "release:pypi": (
        Port("wheel", "input", "directory", "wheel", ("path", )),
        Port("evidence", "input", "test-result", "", ()),
        Port("published", "output", "published", "published", ("path", )),
    ),
    "test:wheel": (
        Port("wheel", "input", "directory", "wheel", ("path", )),
        Port("test-result", "output", "test-result", "results", ("path", )),
    ),
    "release:pin-pr": (
        Port("record", "input", "pushed", "record", ("path", )),
    ),
    "release:notes": (
        Port("release-notes", "output", "release-notes", "name", ("path", )),
    ),
    "release:tag": (
        Port("release-notes", "input", "release-notes", "", ()),
        Port("tag", "output", "tag", "", ()),
    ),
    "release:github-draft": (
        Port("release-notes", "input", "release-notes", "name", ("path", )),
    ),
    "release:github-attach": (
        Port("files", "input", "file", "", ("path", )),
        Port("directories", "input", "directory", "", ("path", )),
        Port("evidence", "input", "test-result", "", ()),
        Port("release-assets", "output", "release-assets", "assets", ("path", )),
    ),
    "release:github-publish": (
        Port("github-release", "output", "github-release", "", ()),
    ),
    "toolchain:run": (
        Port("source", "input", "artifact", "", ()),
        Port("out", "output", "artifact", "", ()),
    ),
}

#: si#789, rule 6: the (command, input port) pairs whose body holds the artifact the port reads against the evidence
#: the command consumes. Only there is a test about an artifact the same command produced beside it a test about it.
VERIFIED_AGAINST_EVIDENCE: frozenset[tuple[str, str]] = frozenset({
    ("release:image", "archive"),
})

#: si#938, rule 6: the (command, evidence port) pairs whose body holds every reference it publishes against what the
#: bound evidence ran (`results.untested`). Only these must be bound under `ci: release:` with nothing else consumed.
COMPARES_EVIDENCE: frozenset[tuple[str, str]] = frozenset({
    ("release:open-vsx", "evidence"),
    ("release:nuget", "evidence"),
    ("release:maven", "evidence"),
    ("release:homebrew-tap", "evidence"),
    ("release:image", "evidence"),
    ("release:pypi", "evidence"),
    ("release:github-attach", "evidence"),
})

#: si#1296: the (command, input port) pairs -> the level of a test that binds the port, where the command's own is for one
#: that does not.
PORT_LEVEL: dict[tuple[str, str], str] = {
    ("test:denylist", "artifact"): "component",
}

#: si#916: each catalogue command -> the token scopes its step needs beyond `contents: read`, as GitHub's
#: `permissions:` spells them. A derived promotion job (`releasepipeline`) carries them as its own, and the
#: release job the union over the commands it runs (si#984); a command with none is no entry.
PERMISSIONS: dict[str, dict[str, str]] = {
    "vcs:maven-pin": {"contents": "write", "pull-requests": "write", "actions": "write", "packages": "read"},
    "test:failures": {"checks": "write"},
    "build:image": {"packages": "read"},
    "build:image-file": {"packages": "read"},
    "build:nuget-restore": {"packages": "read"},
    "build:conan-cache": {"packages": "read"},
    "release:artifact": {"packages": "write"},
    "release:library": {"packages": "write"},
    "release:asset": {"contents": "write"},
    "build:nuget-pack": {"packages": "read"},
    "test:nuget": {"packages": "read"},
    "release:nuget": {"packages": "write"},
    "release:conan": {"packages": "write"},
    "release:maven": {"packages": "write"},
    "release:image": {"packages": "write"},
    "release:pypi": {"id-token": "write"},
    "release:pin-pr": {"contents": "write", "pull-requests": "write", "actions": "write"},
    "release:check": {"actions": "read"},
    "release:tag": {"contents": "write"},
    "release:github-draft": {"contents": "write"},
    "release:github-attach": {"contents": "write"},
    "release:github-publish": {"contents": "write"},
}

#: si#1436: the catalogue commands that read the history or the tags of the repository and not only the content of the
#: commit. A derived ci.yml runs them even where `ci: take_over:` took over another run (`cipipeline`).
READS_HISTORY: frozenset[str] = frozenset({
    "test:release-notes",
    "test:stale-branch",
})

#: si#450: the tests of one package, image or file, whose level `component` a product changes where it is the whole product.
DEFAULT_LEVEL: frozenset[str] = frozenset({
    "test:image",
    "test:image-provenance",
    "test:file",
    "test:host-file",
    "test:host-msi",
    "test:choco",
    "test:directory",
    "test:vsix",
    "test:nuget",
    "test:maven",
    "test:homebrew-formula",
    "test:homebrew-binary-formula",
    "test:wheel",
})

#: Every catalogue command -> the body the model names. Since si#400 4c the one place a body is named.
BODIES: dict[str, str] = {
    "vcs:commit": "simplon.tasks.vcs:commit",
    "vcs:push": "simplon.tasks.vcs:push",
    "vcs:prune-branches": "simplon.tasks.vcs:prune_branches",
    "vcs:clean": "simplon.tasks.vcs:clean",
    "vcs:auth-scopes": "simplon.tasks.vcs:auth_scopes",
    "vcs:submodules": "simplon.tasks.vcs:submodules",
    "vcs:maven-pin": "simplon.tasks.mavenpin:bump",
    "runner:privileges": "simplon.tasks.ciprivileges:grant",
    "runner:disk-hygiene": "simplon.tasks.cidisk:hygiene",
    "runner:arm64": "simplon.tasks.ciarm64:arm64",
    "runner:disk-preflight": "simplon.tasks.cidisk:preflight",
    "runner:disk-cleanup": "simplon.tasks.cidisk:cleanup",
    "runner:docker-preflight": "simplon.tasks.dockerpreflight:ci_preflight",
    "support:docker-preflight": "simplon.tasks.dockerpreflight:preflight",
    "support:disk-guard": "simplon.tasks.dockerdisk:guard",
    "test:suite": "simplon.tasks.testrun:gate",
    "test:typecheck-python": "simplon.tasks.typecheck:check",
    "test:generated": "simplon.tasks.generated:check",
    "test:layout": "simplon.tasks.layoutreport:check",
    "test:release-notes": "simplon.tasks.releasenotes:check",
    "test:stale-branch": "simplon.tasks.stalebranch:check",
    "test:kernel-pins": "simplon.tasks.kernelpins:check",
    "test:denylist": "simplon.tasks.denylist:check",
    "test:report": "simplon.tasks.testrun:report_cmd",
    "test:failures": "simplon.tasks.junitsummary:summary",
    "test:accept": "simplon.tasks.testrun:accept_cmd",
    "test:manifest-model": "simplon.tasks.manifestcheck:check",
    "test:walk": "simplon.tasks.walk:walk",
    "test:model": "simplon.tasks.firngen:validate",
    "test:model-format": "simplon.tasks.firngen:format_check",
    "test:model-verify": "simplon.tasks.firngen:verify",
    "test:model-projects": "simplon.tasks.firnprojects:check",
    "test:plantuml": "simplon.tasks.plantuml:check",
    "test:asciidoc": "simplon.tasks.asciidoc:check",
    "support:nexus": "simplon.tasks.nexus:nexus_cmd",
    "support:install": "simplon.tasks.hosttools:install",
    "support:sources": "simplon.tasks.sources:sources_cmd",
    "support:claude-plugins": "simplon.tasks.claudeplugins:install_cmd",
    "support:claude-md": "simplon.tasks.claudemd:claude_md_cmd",
    "support:firn-editor": "simplon.tasks.firnaggregate:generate",
    "support:firn-fmt": "simplon.tasks.firngen:format_write",
    "support:firn-regions-move": "simplon.tasks.firngen:regions_move",
    "support:environments": "simplon.tasks.env:environments",
    "support:pins": "simplon.tasks.pinreport:report",
    "support:layout": "simplon.tasks.layoutreport:report",
    "support:completion": "simplon.tasks.completion:generate",
    "support:launchers": "simplon.tasks.launchers:generate",
    "support:workflows": "simplon.tasks.workflows:generate",
    "support:default-branch": "simplon.tasks.defaultbranch:rename",
    "support:fork-approval": "simplon.tasks.forkapproval:check",
    "build:documents": "simplon.tasks.docs:render",
    "build:site": "simplon.tasks.site:build",
    "build:cli-reference": "simplon.tasks.cliref:reference",
    "build:acceptance-page": "simplon.tasks.acceptance:document",
    "support:workflows-census": "simplon.tasks.workflowscensus:census",
    "test:image": "simplon.tasks.image:smoke",
    "test:image-provenance": "simplon.tasks.imageprovenance:check",
    "build:image": "simplon.tasks.image:build",
    "build:image-file": "simplon.tasks.imagefile:extract",
    "test:file": "simplon.tasks.imagefile:check",
    "test:host-file": "simplon.tasks.hostnative:check",
    "test:host-gradle": "simplon.tasks.hostnative:gradle_test",
    "test:host-msi": "simplon.tasks.msi:check",
    "test:choco": "simplon.tasks.choco:check",
    "build:vsix-pack": "simplon.tasks.vsix:pack",
    "test:directory": "simplon.tasks.directorytest:check",
    "test:vsix": "simplon.tasks.vsix:check",
    "release:open-vsx": "simplon.tasks.vsix:publish",
    "build:cmake-files": "simplon.tasks.buildfiles:cmake",
    "build:dotnet-solution": "simplon.tasks.buildfiles:dotnet",
    "build:nuget-config": "simplon.tasks.nuget:config",
    "build:nuget-restore": "simplon.tasks.nuget:restore",
    "build:conan-cache": "simplon.tasks.conan:fetch",
    "build:fetch": "simplon.tasks.fetchfile:fetch",
    "build:compile": "simplon.tasks.hostnative:build",
    "build:msi": "simplon.tasks.msi:build",
    "build:choco-pack": "simplon.tasks.choco:build",
    "build:model": "simplon.tasks.firngen:generate",
    "build:model-binary": "simplon.tasks.firngen:model_binary",
    "build:m2-library": "simplon.tasks.m2library:build",
    "build:editor-binary": "simplon.tasks.firnaggregate:build",
    "build:model-projects": "simplon.tasks.firnprojects:build",
    "build:model-decorate": "simplon.tasks.firngen:decorate",
    "deploy:carrier": "simplon.tasks.carrier:up",
    "deploy:up": "simplon.tasks.deploy:up",
    "deploy:down": "simplon.tasks.deploy:down",
    "deploy:stop": "simplon.tasks.deploy:stop",
    "deploy:start": "simplon.tasks.deploy:start",
    "deploy:version": "simplon.tasks.deploy:version",
    "deploy:run": "simplon.tasks.deploy:run_once",
    "deploy:dev-servers": "simplon.tasks.devservers:dev_servers",
    "deploy:compose": "simplon.tasks.composestack:compose",
    "monitor:status": "simplon.tasks.monitor:status",
    "monitor:collect-logs": "simplon.tasks.monitor:collect_logs",
    "release:artifact": "simplon.tasks.artifact:publish",
    "release:library": "simplon.tasks.library:publish",
    "release:asset": "simplon.tasks.asset:publish",
    "build:nuget-pack": "simplon.tasks.nuget:pack",
    "build:library": "simplon.tasks.library:build",
    "test:nuget": "simplon.tasks.nuget:check",
    "release:nuget": "simplon.tasks.nuget:push",
    "release:conan": "simplon.tasks.conan:publish",
    "build:maven-pack": "simplon.tasks.maven:pack",
    "test:maven": "simplon.tasks.maven:check",
    "release:maven": "simplon.tasks.maven:push",
    "build:homebrew-formula": "simplon.tasks.homebrewformula:build",
    "test:homebrew-formula": "simplon.tasks.homebrewtap:check",
    "build:homebrew-binary-formula": "simplon.tasks.homebrewbinary:build",
    "test:homebrew-binary-formula": "simplon.tasks.homebrewbinary:check",
    "release:homebrew-tap": "simplon.tasks.homebrewtap:tap",
    "release:image": "simplon.tasks.image:release",
    "release:pypi": "simplon.tasks.pypi:release",
    "test:wheel": "simplon.tasks.wheeltest:check",
    "release:pin-pr": "simplon.tasks.pinpr:open_pr",
    "release:notes": "simplon.tasks.releasenotes:write",
    "release:check": "simplon.tasks.release:check",
    "release:tag": "simplon.tasks.release:tag",
    "release:github-unpublished": "simplon.tasks.githubrelease:unpublished",
    "release:github-draft": "simplon.tasks.githubrelease:draft",
    "release:github-attach": "simplon.tasks.githubrelease:attach",
    "release:github-publish": "simplon.tasks.githubrelease:publish",
    "tasks:generate": "simplon.tasks.taskverbs:generate",
    "tasks:catalogue": "simplon.tasks.taskverbs:catalogue",
    "support:migrate": "simplon.tasks.migrate:migrate",
    "support:model-show": "simplon.tasks.manifestmodel:show",
    "support:model": "simplon.tasks.manifestmodel:model",
    "support:model-migrate": "simplon.tasks.modelmigrate:migrate",
    "support:toolchain": "simplon.tasks.toolchain:scaffold",
    "toolchain:run": "simplon.tasks.toolchain:run_toolchain",
}

#: The catalogue coordinate that reads ONE entry by name (`with: { name: ... }`) -> the kind it reads: its
#: port that binds `name`. `simplon manifest migrate` derives a kindless entry's kind from it.
READERS: dict[str, str] = {c: p.accepts for c, ports in PORTS.items() for p in ports if p.param == "name"}

#: The catalogue coordinate -> the keys that port needs, in the order a reader is told about them.
NEEDS: dict[str, tuple[str, ...]] = {c: p.needs for c, ports in PORTS.items() for p in ports if p.param == "name"}


class ArtifactEntry(BaseModel):
    """The `artifact` kind, the root every kind refines."""

    # `forbid` is a backstop only: `_known` refuses an undeclared key first, in a sentence of its own.
    model_config = ConfigDict(extra="forbid", frozen=True)

    KIND: ClassVar[str] = "artifact"
    SHAPES: ClassVar[dict[str, str]] = {
        "kind": "text",
        "path": "text",
        "registry": "text",
    }

    kind: str
    path: _text = None
    registry: _text = None

    @model_validator(mode="before")
    @classmethod
    def _known(cls, data: object) -> object:
        # A key the kind does not declare would be ignored - a typo'd `platfroms:` would build one
        # platform with no word said - so it is refused by name, with the nearest key the kind has.
        if isinstance(data, Mapping):
            for key in data:
                if str(key) not in cls.SHAPES:
                    near = difflib.get_close_matches(str(key), list(cls.SHAPES), n=1)
                    hint = f" - did you mean '{near[0]}'?" if near else ""
                    raise ValueError(f"'{key}' is not a key of the `{cls.KIND}` artifact{hint}; it takes "
                                     f"{', '.join(sorted(cls.SHAPES))}")
        return data

    @field_validator("*", mode="before")
    @classmethod
    def _typed(cls, value: object, info: ValidationInfo) -> object:
        # Every SHAPE refusal is raised here, for every kind (the validator is inherited): pydantic's
        # own type errors carry no `raise` the census could count, so a value never reaches one.
        key = info.field_name or ""
        shape = cls.SHAPES.get(key, "untyped")
        if value is None:
            raise ValueError(f"'{key}' is written with no value - give it one, or delete the key")
        if shape == "untyped":
            return value
        if shape == "text":
            # A number or an unquoted YAML date is a value here, read as the readers always read it (`str(...)`);
            # a bool is not.
            if isinstance(value, bool) or not isinstance(value, (str, int, float, datetime.date)) or not str(value).strip():
                raise ValueError(f"'{key}' must be a non-empty string or a number")
            return str(value).strip()
        if shape == "texts":
            if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
                raise ValueError(f"'{key}' must be a list of non-empty strings, e.g. [a, b]")
            return tuple(dict.fromkeys(item.strip() for item in value))
        if shape == "flag":
            if not isinstance(value, bool):
                raise ValueError(f"'{key}' must be true or false")
            return value
        if not isinstance(value, Mapping):
            raise ValueError(f"'{key}' must be a mapping of name to value")
        out: dict[str, str] = {}
        for name, item in value.items():
            if item is None or isinstance(item, (list, dict, tuple)):
                raise ValueError(f"'{key}': '{name}' must be a scalar, not {type(item).__name__}")
            out[str(name)] = "true" if item is True else "false" if item is False else str(item)
        return out


class ImageEntry(ArtifactEntry):
    """The `image` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "image"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
        "repository": "text",
        "dockerfile": "text",
        "context": "text",
        "tag": "text",
        "tag_from": "table",
        "platforms": "texts",
        "contexts": "texts",
        "build_args": "table",
        "local": "text",
        "name": "untyped",
        "build_contexts": "table",
        "visibility": "text",
        "secrets": "texts",
    }
    repository: _text = None
    dockerfile: _text = None
    context: _text = None
    tag: _text = None
    tag_from: _table = None
    platforms: _texts = None
    contexts: _texts = None
    build_args: _table = None
    local: _text = None
    name: _untyped = None
    build_contexts: _table = None
    visibility: _text = None
    secrets: _texts = None


class DirectoryEntry(ArtifactEntry):
    """The `directory` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "directory"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
        "repository": "text",
        "media_type": "text",
        "tag": "text",
        "tag_from": "table",
        "archive": "text",
        "asset_name": "text",
    }
    repository: _text = None
    media_type: _text = None
    tag: _text = None
    tag_from: _table = None
    archive: _text = None
    asset_name: _text = None


class FileEntry(ArtifactEntry):
    """The `file` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "file"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
        "url": "text",
        "mirrors": "texts",
        "token_from": "text",
        "sha256": "text",
        "executable": "flag",
        "version_from": "table",
        "platform": "text",
        "asset_name": "text",
    }
    url: _text = None
    mirrors: _texts = None
    token_from: _text = None
    sha256: _text = None
    executable: _flag = None
    version_from: _table = None
    platform: _text = None
    asset_name: _text = None


class Homebrew_formulaEntry(FileEntry):
    """The `homebrew-formula` kind, which refines `file`."""

    KIND: ClassVar[str] = "homebrew-formula"
    SHAPES: ClassVar[dict[str, str]] = {
        **FileEntry.SHAPES,
    }


class BinaryEntry(FileEntry):
    """The `binary` kind, which refines `file`."""

    KIND: ClassVar[str] = "binary"
    SHAPES: ClassVar[dict[str, str]] = {
        **FileEntry.SHAPES,
    }


class MsiEntry(FileEntry):
    """The `msi` kind, which refines `file`."""

    KIND: ClassVar[str] = "msi"
    SHAPES: ClassVar[dict[str, str]] = {
        **FileEntry.SHAPES,
    }


class VsixEntry(FileEntry):
    """The `vsix` kind, which refines `file`."""

    KIND: ClassVar[str] = "vsix"
    SHAPES: ClassVar[dict[str, str]] = {
        **FileEntry.SHAPES,
        "image": "text",
        "extension": "text",
        "readme": "text",
        "beside": "texts",
        "open_vsx": "table",
    }
    image: _text = None
    extension: _text = None
    readme: _text = None
    beside: _texts = None
    open_vsx: _table = None


class SiteEntry(DirectoryEntry):
    """The `site` kind, which refines `directory`."""

    KIND: ClassVar[str] = "site"
    SHAPES: ClassVar[dict[str, str]] = {
        **DirectoryEntry.SHAPES,
    }


class NugetEntry(ArtifactEntry):
    """The `nuget` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "nuget"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
        "image": "text",
        "project": "text",
        "source_name": "text",
        "tag": "text",
    }
    image: _text = None
    project: _text = None
    source_name: _text = None
    tag: _text = None


class MavenEntry(ArtifactEntry):
    """The `maven` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "maven"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
        "image": "text",
        "group": "text",
        "modules": "untyped",
        "gradle_plugins": "texts",
        "tag": "text",
    }
    image: _text = None
    group: _text = None
    modules: _untyped = None
    gradle_plugins: _texts = None
    tag: _text = None


class ConanEntry(ArtifactEntry):
    """The `conan` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "conan"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
        "repository": "text",
        "media_type": "text",
        "tag": "text",
    }
    repository: _text = None
    media_type: _text = None
    tag: _text = None


class Test_resultEntry(ArtifactEntry):
    """The `test-result` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "test-result"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
    }


class Release_notesEntry(ArtifactEntry):
    """The `release-notes` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "release-notes"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
    }


class TagEntry(ArtifactEntry):
    """The `tag` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "tag"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
    }


class ReleaseEntry(ArtifactEntry):
    """The `release` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "release"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
    }


class Github_releaseEntry(ReleaseEntry):
    """The `github-release` kind, which refines `release`."""

    KIND: ClassVar[str] = "github-release"
    SHAPES: ClassVar[dict[str, str]] = {
        **ReleaseEntry.SHAPES,
    }


class Release_assetsEntry(ReleaseEntry):
    """The `release-assets` kind, which refines `release`."""

    KIND: ClassVar[str] = "release-assets"
    SHAPES: ClassVar[dict[str, str]] = {
        **ReleaseEntry.SHAPES,
    }


class PublishedEntry(ArtifactEntry):
    """The `published` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "published"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
    }


class PushedEntry(ArtifactEntry):
    """The `pushed` kind, which refines `artifact`."""

    KIND: ClassVar[str] = "pushed"
    SHAPES: ClassVar[dict[str, str]] = {
        **ArtifactEntry.SHAPES,
    }


def validate(kind: str, body: Mapping[str, object]) -> ArtifactEntry:
    """`body` validated as an entry of `kind`. The caller has checked that `kind` is a kind of the
    catalogue; a KeyError here means this module and the catalogue came from different models."""
    if kind == "artifact":
        return ArtifactEntry.model_validate(body)
    if kind == "image":
        return ImageEntry.model_validate(body)
    if kind == "directory":
        return DirectoryEntry.model_validate(body)
    if kind == "file":
        return FileEntry.model_validate(body)
    if kind == "homebrew-formula":
        return Homebrew_formulaEntry.model_validate(body)
    if kind == "binary":
        return BinaryEntry.model_validate(body)
    if kind == "msi":
        return MsiEntry.model_validate(body)
    if kind == "vsix":
        return VsixEntry.model_validate(body)
    if kind == "site":
        return SiteEntry.model_validate(body)
    if kind == "nuget":
        return NugetEntry.model_validate(body)
    if kind == "maven":
        return MavenEntry.model_validate(body)
    if kind == "conan":
        return ConanEntry.model_validate(body)
    if kind == "test-result":
        return Test_resultEntry.model_validate(body)
    if kind == "release-notes":
        return Release_notesEntry.model_validate(body)
    if kind == "tag":
        return TagEntry.model_validate(body)
    if kind == "release":
        return ReleaseEntry.model_validate(body)
    if kind == "github-release":
        return Github_releaseEntry.model_validate(body)
    if kind == "release-assets":
        return Release_assetsEntry.model_validate(body)
    if kind == "published":
        return PublishedEntry.model_validate(body)
    if kind == "pushed":
        return PushedEntry.model_validate(body)
    raise KeyError(kind)
# Generated by firn, do not edit outside protected regions. id=[ArtifactSchema:,4c5409ba426d92dc]
