"""si#490: `publishes:` and `token:` - which tasks a dry run skips, and which steps are handed GITHUB_TOKEN.

Both are facts about a task's BODY, declared once in the catalogue beside `unattended:` and inherited by
every command that instantiates the task, for `unattended`'s reason (si#267). A derived release workflow
reads them: a `publishes: true` leaf gets `if: ${{ !inputs.dry_run }}`, a `token: github` leaf gets the
workflow's token in its step `env:` - and no other step sees it.

A field is only as good as the population that carries it, so two tests here hold the population: every
`release:` task says whether it publishes, and the token is declared exactly where a body authenticates
to GitHub.
"""
from __future__ import annotations

import ast
import re
import textwrap
from pathlib import Path

import pytest
import yaml

from simplon.manifest import artifactsection, catalogue
from simplon.manifest import load as manifest
from simplon.model import artifactschema
from simplon.model.work import Task
from simplon.tasks import cipipeline, workflowgen, workflows
from conftest import ROOT
from test_refusal_census import _module

#: Which steps a manifest gives is said exactly here; the report the kernel adds has `test_placed_report.py`.
pytestmark = pytest.mark.usefixtures("no_placed_report")

#: The `release:` tasks that publish nothing: they read (the merges, the API) and write only the checkout.
#: A new `release:` task is in neither set until somebody says which it is - that is the point.
PUBLISH_READS = frozenset({"release:notes", "release:github-unpublished", "release:check"})

#: si#507: the gitops calls that talk to origin, read off gitops' own source - each `def` whose body passes
#: `remote=True` - so a call that starts doing so joins the population without an edit here.
_REMOTE_GIT = sorted(match.group(1) for match in re.finditer(
    r"^def (\w+)\(.*?(?=^def |\Z)", (ROOT / "src" / "python" / "simplon" / "tasks" / "gitops.py").read_text(), re.M | re.S)
    if "remote=True)" in match.group(0))

#: How a body authenticates to GitHub, read off its module's source: the packages adapter, the Releases
#: adapter (directly or through `githubrelease`), the `gh` CLI, which reads GITHUB_TOKEN too, or a gitops
#: call to origin, which hands git the token itself since the release job's checkout persists none (si#507).
_AUTHENTICATES = re.compile(r"githubpackages|from simplon\.adapters import[^\n]*\bgithub\b|githubrelease"
                            r"|\[\"gh\","
                            rf"|gitops\.(?:{'|'.join(_REMOTE_GIT)})\(")

#: How a body authenticates with the GitHub App token a `token: app` step is handed (si#534): it reads the
#: variable by its name. Such a body may import the `github` adapter too (`adapters.repofile` does, one hop
#: away), and the app token is what it is handed, so the app check is asked first.
_READS_APP_TOKEN = re.compile(re.escape(f'"{workflowgen.APP_TOKEN_ENV}"'))


def _loaded(text: str):
    return manifest.load(textwrap.dedent(text), catalogue=catalogue.load())


def _body_source(impl: str) -> str:
    """The source of the module a catalogue task's body lives in: the generated class names it as `_body`."""
    module = impl.split(":", 1)[0]
    generated = (ROOT / "src" / "python" / Path(*module.split("."))).with_suffix(".py").read_text()
    found = re.search(r"from (simplon\.[\w.]+) import \w+ as _body", generated)
    body = found.group(1) if found else module
    return (ROOT / "src" / "python" / Path(*body.split("."))).with_suffix(".py").read_text()


def test_a_task_field_publishes_reaches_the_command_that_instantiates_it():
    loaded = _loaded("""
        words: 2
        commands:
          ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true, publishes: true,
                  token: github }
        ci:
          release:
            tasks:
              ship: { command: ship }
              tag: { command: "release:tag" }
              notes: { command: "release:notes" }
        """)

    ship = loaded.tasks["release"]["ship"]
    assert (ship.publishes, ship.token) == (True, "github")
    assert loaded.tasks["release"]["tag"].publishes is True
    assert (loaded.tasks["release"]["notes"].publishes, loaded.tasks["release"]["notes"].token) == (False, "")


def test_publishes_is_true_or_false():
    with pytest.raises(ValueError, match="'publishes' is true or false"):
        _loaded("""
            words: 2
            commands:
              ship: { impl: "simplon.test_impls:nullary", help: "Ship.", publishes: "yes" }
            ci:
              release:
                tasks:
                  ship: { command: ship }
            """)


def test_token_names_a_known_issuer():
    with pytest.raises(ValueError, match="'token' is github, app or absent"):
        _loaded("""
            words: 2
            commands:
              ship: { impl: "simplon.test_impls:nullary", help: "Ship.", token: gitlab }
            ci:
              release:
                tasks:
                  ship: { command: ship }
            """)


def test_token_app_is_a_known_issuer():
    loaded = _loaded("""
        words: 2
        commands:
          ship: { impl: "simplon.test_impls:nullary", help: "Ship.", token: app }
        ci:
          release:
            tasks:
              ship: { command: ship }
        """)

    assert loaded.tasks["release"]["ship"].token == "app"


def test_every_release_task_says_whether_it_publishes():
    """A publishing task that forgets the field runs on a rehearsal - the cost the decision of 2026-10-17
    accepted, and the reason this test exists: a new `release:` task has to be put in one set or the other."""
    tasks = catalogue.load().commands
    release = {key for key in tasks if key.startswith("release:")}
    publishing = {key for key in release if tasks[key].get("publishes") is True}

    assert not publishing & PUBLISH_READS
    assert release - publishing - PUBLISH_READS == set(), (
        "these release tasks say neither `publishes: true` nor are listed as reads")
    assert PUBLISH_READS <= release


def test_token_is_declared_exactly_where_a_release_body_authenticates_to_github():
    """Scoped to `release:` (ruling of si#490 Task 1): a build or vcs body imports the packages adapter too,
    for a pull or a scope grant, and a release job's build step is exactly where the token must NOT go.

    Outside `release:` the check runs one way only (si#1112): a task that DECLARES a token must have a body
    that authenticates with it - `test:failures` writes one check run per suite with the run's token - while
    a task that declares none is not asked, so si#490's ruling on build and vcs bodies stands."""
    tasks = catalogue.load().commands
    for key, spec in sorted(tasks.items()):
        asked = key.startswith("release:") or spec.get("token") is not None
        source = _body_source(spec["impl"]) if asked else ""
        wanted = ("app" if _READS_APP_TOKEN.search(source)
                  else "github" if _AUTHENTICATES.search(source) else None)
        assert spec.get("token") == wanted, (
            f"{key}: its body {'authenticates' if wanted else 'does not authenticate'} to GitHub"
            f"{f' with the {wanted} token' if wanted else ''}, and its `token:` is {spec.get('token')!r}")


# --- si#1278: a task whose body asks for the run's token says so --------------------------------------------------

#: Where the kernel's one GitHub token is read.
TOKEN_READER = ("adapters.githubpackages", "token")

#: The tasks whose body reaches the reader and which declare no token, each with its reason. A task in neither
#: place is a derived step that is red for want of a token nobody handed it.
ASKS_WITHOUT_DECLARING = {
    "build:fetch": "only for a mirror in the product's own release (si#1299): the loader derives `token: github` for a "
                   "command whose entry names one, so a fetch of a public file gets none. No scope to name: every "
                   "derived job holds `contents: read`, which its checkout needs",
    "build:editor-binary": "only on a Mac with Apple silicon (si#1485): there it reads firn's release as `support:install` "
                           "does. In a job, which runs on Linux, it builds in the image and asks for no token",
    "build:site": "only with `website: include:` (si#995), and a site without one needs no token: the derived docs job "
                 "hands the token over itself. NOT covered: a leaf in ci.yml beside an include (no reachable product)",
    "support:workflows-census": "typed by a maintainer: it lists the owner's private repositories, which the run's "
                             "token cannot, so its CI way is a `token: app` leaf (si#1026)",
    "support:default-branch": "typed by a maintainer: `--force` renames on GitHub with admin rights the run's token "
                              "does not have",
    "support:fork-approval": "typed by a maintainer: the setting belongs to the administration of the repository, which "
                             "no `permissions:` key gives the run's token",
    "support:install": "sets up a developer's machine: it reads the private firn repository, which the run's token "
                       "of another repository cannot",
}


def _references(module, function) -> set[tuple[str, str]]:
    """The kernel functions `function` names, called or handed on as a value (`_credentialed(..., docker_login)`).
    A name the function binds itself is its own, not the module's function of that name."""
    own = {node.arg for node in ast.walk(function) if isinstance(node, ast.arg)} | {
        node.id for node in ast.walk(function) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
    out = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Name) and node.id not in own:
            out.add(module.names.get(node.id, (module.dotted, node.id)))
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id not in own:
            if node.value.id in module.imports:
                out.add((module.imports[node.value.id], node.attr))
    return out


def _reaches_the_token(impl: str) -> bool:
    """Whether the body behind a catalogue task's `impl` reaches `githubpackages.token()`. It follows module
    functions by name; a method called on an object and a function kept in a module constant are not followed."""
    generated = _module(impl.split(":", 1)[0].removeprefix("simplon."))
    todo, seen = [generated.names["_body"]], set()
    while todo:
        at = todo.pop()
        if at == TOKEN_READER:
            return True
        if at in seen:
            continue
        seen.add(at)
        module = _module(at[0])
        for function in module.funcs.get(at[1], ()):
            todo += _references(module, function)
    return False


def test_every_task_whose_body_asks_for_the_runs_token_declares_it():
    # arrange
    tasks = catalogue.load().commands

    # act
    asking = {key for key, spec in tasks.items() if _reaches_the_token(spec["impl"])}

    # assert: the walk sees the direct call, the login two hops away and the login handed on as a value
    assert {"release:maven", "build:conan-cache", "release:image"} <= asking
    # si#1299: they fetch their toolchains through `build:fetch`'s body, and run the product's build in the same step
    assert not {"build:compile", "test:host-gradle", "build:msi"} & asking
    assert "build:maven-pack" not in asking   # si#1309: it runs the product's Gradle build, which gets no token
    undeclared = {key for key in asking if tasks[key].get("token") is None}
    assert undeclared == set(ASKS_WITHOUT_DECLARING), (
        "a task that reaches githubpackages.token() declares `token: github` and the permission it needs in "
        "tasks.firn, or stands in ASKS_WITHOUT_DECLARING with the reason")


#: The tasks that declare `token: github` and name no scope of their own, each with its reason. A task in neither
#: place gets the token in a job whose token may not do what it is asked for.
NAMES_NO_SCOPE = {
    "build:homebrew-binary-formula": "reads a release asset; the release job it runs in holds `release:tag`'s "
                                     "`contents: write`",
    "test:homebrew-binary-formula": "on the image, as `build:homebrew-binary-formula`; on the host it reads nothing "
                                    "from GitHub",
    "release:github-unpublished": "reads the repository's own releases, in the release job",
}


def test_every_task_that_asks_for_the_runs_token_names_its_scope():
    """si#1301: the token alone is half of it: a derived job gives it the scopes the catalogue names for its tasks."""
    # arrange
    tasks = catalogue.load().commands

    # act
    asking = {key for key, spec in tasks.items() if spec.get("token") and _reaches_the_token(spec["impl"])}

    # assert
    assert {key for key in asking if key not in artifactschema.PERMISSIONS} == set(NAMES_NO_SCOPE), (
        "a task that reaches githubpackages.token() names the permission it needs in tasks.firn, or stands in "
        "NAMES_NO_SCOPE with the reason")


#: si#1301: one product per kind of derived job that runs a leaf. `%s` is the leaf's task and its bindings.
PACKAGE_READERS = """
product: app
words: 2
artifacts:
  net: { kind: nuget, registry: nuget.pkg.github.com/o, image: "n:1@sha256:@@", project: a.csproj, path: build/n, tag: "1.0" }
  cache: { kind: conan, registry: ghcr.io/o, repository: c, media_type: application/x-tar, path: build/c.tgz, tag: "1" }
  base: { kind: image, registry: docker.io, repository: o/base, dockerfile: Dockerfile, context: ., tag: "1" }
  binary: { kind: file, path: build/app, platform: linux/amd64 }
  app-release: { kind: release }
ci:
  build:
    tasks:
""".replace("@@", "0" * 64)

RELEASE = """
  release:
    tasks:
      check: { command: "release:check" }
      tag: { command: "release:tag" }
      all: { depends_on: [check%s, tag], passes: [tag], produces: { release: app-release }, stop_on_failure: true, help: a }
"""

#: Every task that reads GitHub Packages and never writes there, with what binds it in `PACKAGE_READERS`.
READERS = {
    "build:nuget-pack": "with: { name: net }",
    "build:nuget-restore": "with: { name: net }",
    "test:nuget": "level: system, with: { name: net }",
    "build:conan-cache": "with: { name: cache }",
    "build:image": "with: { name: base }",
    "build:image-file": "with: { name: base, file: binary, inside: /app }",
}

_LEAF = '      leaf: { command: "%s", %s }\n'
_PLAIN = '      other: { command: "build:conan-cache", with: { name: cache } }\n'


def _cells(axis: str) -> str:
    return '      leaf: { command: "%s", %s, ci: { ' + axis + ' } }\n'


def _aggregate(ci: str) -> str:
    return _LEAF + "      many: { depends_on: [leaf], help: m, ci: { " + ci + " } }\n"


_CADENCE = "cadence: nightly, runner: github-macos-arm64"

#: job kind -> (the `ci build` commands with the leaf, the file, the job that runs the leaf)
JOB_KINDS = {
    "the main job": (_LEAF, "ci.yml", "ci"),
    "a leaf's python cells": (_cells('python: ["3.13"]') + _PLAIN, "ci.yml", "build-leaf-python"),
    "a leaf's route cells": (_cells("routes: [venv, container]") + _PLAIN, "ci.yml", "build-leaf-routes"),
    "a leaf's platform cells": (_cells("platforms: [linux-x64, macos-arm64]") + _PLAIN, "ci.yml",
                                "build-leaf-platforms"),
    "an aggregate's python cells": (_aggregate('python: ["3.13"]') + _PLAIN, "ci.yml", "build-many-python"),
    "an aggregate's route cells": (_aggregate("routes: [venv, container]") + _PLAIN, "ci.yml", "build-many-routes"),
    "an aggregate's platform cells": (_aggregate("platforms: [linux-x64, macos-arm64]") + _PLAIN, "ci.yml",
                                      "build-many-platforms"),
    "a host aggregate's own file": (_aggregate(_CADENCE) + _PLAIN, "ci-build-many.yml", "build-many"),
    "a host job of the release": (_aggregate(_CADENCE) + _PLAIN + RELEASE % ", many", "release.yml", "build-many"),
}


def _rendered(text: str, tmp_path: Path) -> dict[str, dict]:
    """Every generated workflow of `text`, parsed back, by file name."""
    data = yaml.safe_load(text)
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="app.yaml")
    return {workflow.path.rsplit("/", 1)[-1]: yaml.safe_load(workflowgen.render(
        workflow, manifest=loaded, product="app", source="app.yaml", environments=data,
        artifacts=artifactsection.declared(data)))
        for workflow in workflows.assemble(loaded, data, product="app", root=tmp_path) if workflow.generated}


def test_the_readers_are_every_task_the_catalogue_gives_a_read_of_packages():
    # one that opens pull requests has a job of its own, whose scopes test_cipipeline_change_job.py asks for (si#1190)
    assert set(READERS) == {task for task, scopes in artifactschema.PERMISSIONS.items()
                            if scopes.get("packages") == "read" and "pull-requests" not in scopes}


@pytest.mark.parametrize("task", READERS)
@pytest.mark.parametrize("kind", JOB_KINDS)
def test_a_derived_step_that_reads_github_packages_is_handed_the_token_and_the_scope(kind, task, tmp_path):
    # arrange
    commands, file, key = JOB_KINDS[kind]
    group, head = task.split(":")[0], PACKAGE_READERS
    if group == "test":     # si#1315: a `test:` coordinate stands under `ci test`, so its commands and jobs do too
        build, test = "  build:\n    tasks:\n", "  test:\n    tasks:\n"
        head = head.replace(build, build + _PLAIN + test if _PLAIN in commands else test)
        commands = commands.replace(_PLAIN, "")
        file, key = file.replace("ci-build-", "ci-test-"), key.replace("build-", "test-")

    # act
    job = _rendered(head + commands % (task, READERS[task]), tmp_path)[file]["jobs"][key]

    # assert: a read and never more, and the token in the step's own env
    assert job["permissions"] == {"contents": "read", "packages": "read"}
    (step,) = [each for each in job["steps"] if f" {group} leaf" in str(each.get("run", ""))]
    assert step["env"]["GITHUB_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"


MIRRORED = PACKAGE_READERS.replace("  app-release:", """\
  iso: { kind: file, path: build/a.iso, url: "https://e.org/a.iso", sha256: "%s", mirrors: ["https://%s"] }
  app-release:""" % ("0" * 64, "%s"))
OWN_ASSET = "github.com/o/r/releases/download/a-1/a.iso"
_FETCH = "with: { name: iso }"


@pytest.mark.parametrize("kind", JOB_KINDS)
def test_a_fetch_with_a_release_asset_for_a_mirror_is_handed_the_token_and_no_other_step_is(kind, tmp_path):
    """si#1299: the step and only it, in a job that may read the repository's contents and write nothing."""
    # arrange
    commands, file, key = JOB_KINDS[kind]
    text = MIRRORED.replace("%s", OWN_ASSET) + commands % ("build:fetch", _FETCH)

    # act
    workflow = _rendered(text, tmp_path)[file]

    # assert
    job = workflow["jobs"][key]
    scopes = job.get("permissions", workflow.get("permissions"))
    assert scopes["contents"] == "read" and "write" not in scopes.values()
    holders = [step["run"] for step in job["steps"] if "GITHUB_TOKEN" in step.get("env", {})
               and "build other" not in str(step.get("run"))]
    assert len(holders) == 1 and " build leaf" in holders[0]


# --- si#1451: a command of the product's own names what its token reads ------------------------------------------------

OWN = PACKAGE_READERS.replace("artifacts:\n", """\
commands:
  own: { impl: "simplon.test_impls:nullary", help: "Fetch from Maven.", unattended: true, token: github, token_reads: [packages, checks] }
artifacts:
""", 1)


@pytest.mark.parametrize("kind", JOB_KINDS)
def test_the_job_of_a_products_own_command_gets_the_reads_it_names(kind, tmp_path):
    commands, file, key = JOB_KINDS[kind]

    workflow = _rendered(OWN + commands % ("own", "help: l"), tmp_path)[file]

    job = workflow["jobs"][key]
    assert job["permissions"] == {"contents": "read", "packages": "read", "checks": "read"}
    (step,) = [each for each in job["steps"] if " build leaf" in str(each.get("run", ""))]
    assert step["env"]["GITHUB_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    # and no job that does not run it is given the scope; one that calls a file which does has to grant it
    for name, other in workflow["jobs"].items():
        runs = "uses" in other or any(" build leaf" in str(each.get("run")) for each in other["steps"])
        assert runs or "checks" not in (other.get("permissions") or {}), name


@pytest.mark.parametrize("task", ["token_reads: [issues]", "token_reads: []"])
def test_what_a_task_says_itself_goes_before_what_its_command_says(task, tmp_path):
    job = _rendered(OWN + _LEAF % ("own", task), tmp_path)["ci.yml"]["jobs"]["ci"]
    assert job.get("permissions", {}).get("issues") == ("read" if "issues" in task else None)
    assert "packages" not in job.get("permissions", {})


def test_a_command_of_the_catalogue_may_be_given_a_read_too(tmp_path):
    """`toolchain:run` runs what the product says, so the catalogue cannot know what that reads."""
    leaf = '      leaf: { command: "toolchain:run", unattended: true, with: { image: "b:1", argv: [mvn] }, token: github, token_reads: [packages] }\n'
    job = _rendered(PACKAGE_READERS + leaf, tmp_path)["ci.yml"]["jobs"]["ci"]
    assert job["permissions"] == {"contents": "read", "packages": "read"}


def test_a_read_beside_a_write_of_the_same_scope_leaves_the_write(monkeypatch, tmp_path):
    """Two lines for one scope would be a key written twice, and the last one would decide."""
    monkeypatch.setitem(artifactschema.PERMISSIONS, "build:conan-cache", {"packages": "write"})
    job = _rendered(OWN + _LEAF % ("own", "help: l") + _PLAIN, tmp_path)["ci.yml"]["jobs"]["ci"]
    assert job["permissions"]["packages"] == "write"


@pytest.mark.parametrize("keys, says", [
    ("token: github, token_reads: { packages: write }", r"names a write.*READS and nothing else"),
    ("token: github, token_reads: [{ packages: write }]", r"names a write"),
    ("token: github, token_reads: ['packages:write']", r"names a write"),
    ("token: github, token_reads: packages", r"a list of names, `token_reads: "),
    ("token: github, token_reads: { packages: read }", r"a list of names"),
    ("token: github, token_reads: [package]", r"names 'package', which is no scope .*packages"),
    ("token: github, token_reads: [id-token]", r"names 'id-token', which is no scope"),
    ("token_reads: [packages]", r"'build leaf' says `token_reads:` and no `token: github`"),
    ("token: app, token_reads: [packages], with: { repository: o/r }", r"'build leaf' says `token_reads:` and `token: app`"),
])
def test_what_no_token_could_read_is_refused(keys, says):
    text = PACKAGE_READERS.replace("artifacts:\n", 'commands:\n  own: { impl: "simplon.test_impls:nullary", help: o, unattended: true }\nartifacts:\n', 1)
    with pytest.raises(ValueError, match=f"(?s){says}"):
        manifest.load(text + _LEAF % ("own", keys), catalogue=catalogue.load(), manifest_path="app.yaml")


def test_an_aggregate_has_no_token_and_names_nothing_it_reads():
    many = "      many: { depends_on: [leaf], help: m, token: github, token_reads: [packages] }\n"
    with pytest.raises(ValueError, match="aggregate 'build many' says `token_reads:`"):
        manifest.load(OWN + _LEAF % ("own", "help: l") + many, catalogue=catalogue.load(), manifest_path="app.yaml")


SITE_INCLUDES = PACKAGE_READERS.replace("artifacts:\n", """\
website: { image: "hugomods/hugo:exts-0.148.2", include: { p2: updates } }
artifacts:
  updates: { kind: directory, registry: ghcr.io/o, repository: u, tag: latest }
""", 1)


@pytest.mark.parametrize("kind", JOB_KINDS)
def test_a_site_that_includes_a_package_is_built_with_the_token_and_the_scope(kind, tmp_path):
    """si#1298: in every kind of derived job, as a task the catalogue gives the read."""
    # arrange
    commands, file, key = JOB_KINDS[kind]

    # act
    job = _rendered(SITE_INCLUDES + commands % ("build:site", "help: s"), tmp_path)[file]["jobs"][key]

    # assert
    assert job["permissions"] == {"contents": "read", "packages": "read"}
    (step,) = [each for each in job["steps"] if " build leaf" in str(each.get("run", ""))]
    assert step["env"]["GITHUB_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"


def test_a_fetch_whose_name_only_the_ci_binds_is_handed_the_token_too(tmp_path):
    commands, file, key = JOB_KINDS["the main job"]

    job = _rendered(MIRRORED.replace("%s", OWN_ASSET) + commands % (
        "build:fetch", "ci: { params: { name: iso } }"), tmp_path)[file]["jobs"][key]

    (step,) = [each for each in job["steps"] if " build leaf" in str(each.get("run", ""))]
    assert "GITHUB_TOKEN" in step["env"]


def test_an_aggregate_with_the_fetch_and_the_compile_runs_both_in_each_platforms_job(tmp_path):
    """The form how/manifest.md shows: the fetch first, with the token, and the compile after it without."""
    text = (MIRRORED.replace("%s", OWN_ASSET).replace("  iso:", "  bin: { kind: binary, path: build/b, platform: "
                                                      "darwin/arm64 }\n  iso:")
            + '      sdk: { command: "build:fetch", with: { name: iso } }\n'
            + '      app: { command: "build:compile", with: { name: bin, tool: gradle, target: t, toolchains: [iso] } }\n'
            + "      native: { depends_on: [sdk, app], stop_on_failure: true, help: n, "
            + "ci: { platforms: [macos-arm64, windows-x64] } }\n" + _PLAIN)

    steps = _rendered(text, tmp_path)["ci.yml"]["jobs"]["build-native-platforms"]["steps"]

    ours = [("sdk" if " build sdk" in step["run"] else "app", "GITHUB_TOKEN" in step.get("env", {})) for step in steps
            if " build sdk" in str(step.get("run")) or " build app" in str(step.get("run"))]
    assert [name for name, _ in ours] == sorted((name for name, _ in ours), key=["sdk", "app"].index)
    assert set(ours) == {("sdk", True), ("app", False)}


@pytest.mark.parametrize("kind", JOB_KINDS)
def test_a_fetch_that_names_a_secret_is_handed_it_in_its_own_step_and_the_runs_token_is_not(kind, tmp_path):
    """si#1057: the way every `env: pass:` secret goes, from the secret of its own name; the job's scopes stay."""
    # arrange
    commands, file, key = JOB_KINDS[kind]
    text = MIRRORED.replace("%s", OWN_ASSET).replace("url: \"https://e.org/a.iso\"", "token_from: TOOLS_TOKEN, "
                                                     "url: \"https://github.com/o/n/releases/download/v1/a.iso\"")
    text = text.replace(f', mirrors: ["https://{OWN_ASSET}"]', "") + commands % ("build:fetch", _FETCH)

    # act
    workflow = _rendered(text, tmp_path)[file]

    # assert
    steps = [step for job in workflow["jobs"].values() for step in job.get("steps", ())
             if "TOOLS_TOKEN" in step.get("env", {})]
    assert steps and all(" build leaf" in step["run"] and "GITHUB_TOKEN" not in step["env"]
                         and step["env"]["TOOLS_TOKEN"] == "${{ secrets.TOOLS_TOKEN }}" for step in steps)
    assert [step for step in steps if step in workflow["jobs"][key]["steps"]]


def test_a_secret_no_workflow_could_fill_is_refused_where_one_is_derived(tmp_path):
    commands, _, _ = JOB_KINDS["the main job"]
    text = MIRRORED.replace("%s", OWN_ASSET).replace("url: \"https://e.org/a.iso\"", "token_from: GITHUB_PAT, "
                                                     "url: \"https://github.com/o/n/releases/download/v1/a.iso\"")

    with pytest.raises(ValueError, match="passes GITHUB_PAT .* whose `token_from:` names it"):
        _rendered(text + commands % ("build:fetch", _FETCH), tmp_path)


@pytest.mark.parametrize("mirror", ["mirror.example.org/a.iso", "github.com/o/r/raw/main/a.iso",
                                    "github.com.example.org/o/r/releases/download/a-1/a.iso"])
def test_a_fetch_whose_mirrors_are_no_release_asset_is_handed_no_token(mirror, tmp_path):
    commands, file, key = JOB_KINDS["the main job"]

    job = _rendered(MIRRORED.replace("%s", mirror) + commands % ("build:fetch", _FETCH), tmp_path)[file]["jobs"][key]

    (step,) = [each for each in job["steps"] if " build leaf" in str(each.get("run", ""))]
    assert "GITHUB_TOKEN" not in step.get("env", {})


def test_a_build_that_reads_the_mirrored_file_as_a_toolchain_is_handed_no_token(tmp_path):
    """Not for the toolchain and not for its own entry, a `binary`, which takes `mirrors:` as every file does."""
    text = (MIRRORED.replace("%s", OWN_ASSET).replace("  iso:", "  bin: { kind: binary, path: build/b, platform: "
                                                      "darwin/arm64, mirrors: ['https://" + OWN_ASSET + "'] }\n  iso:")
            + '      leaf: { command: "build:compile", with: { name: bin, tool: gradle, target: t, toolchains: [iso] } }\n'
            + "      many: { depends_on: [leaf], help: m, ci: { " + _CADENCE + " } }\n" + _PLAIN)

    job = _rendered(text, tmp_path)["ci-build-many.yml"]["jobs"]["build-many"]

    assert any(" build leaf" in str(step.get("run", "")) for step in job["steps"])
    assert not any("GITHUB_TOKEN" in step.get("env", {}) for step in job["steps"])


def test_a_job_whose_tasks_read_no_package_gets_no_scope_for_it(tmp_path):
    # arrange: the axis on a leaf that asks for nothing, beside a main job that reads a package
    leaf = '      leaf: { command: "build:documents", ci: { python: ["3.13"] } }\n'

    # act
    jobs = _rendered(PACKAGE_READERS + leaf + _PLAIN, tmp_path)["ci.yml"]["jobs"]

    # assert
    assert "permissions" not in jobs["build-leaf-python"]
    assert jobs["ci"]["permissions"] == {"contents": "read", "packages": "read"}


def test_a_matrix_or_host_job_is_never_given_a_write():
    scopes = cipipeline.read_scopes(Task(help="h", impl="x:y", command=task) for task in artifactschema.PERMISSIONS)

    assert {scope.scope: scope.access for scope in scopes} == {"packages": "read", "actions": "read"}


def test_a_ci_prepare_command_is_handed_no_token(tmp_path):
    """si#1301: a preparation runs in every derived job, so a token there would reach every job; the docs say it."""
    # arrange
    prepared = PACKAGE_READERS.replace("ci:\n", "ci:\n  prepare: [build fetch]\n", 1)
    text = (prepared + _LEAF % ("build:nuget-pack", READERS["build:nuget-pack"])
            + '      fetch: { command: "build:conan-cache", with: { name: cache }, ci: { skip: "a preparation" } }\n'
            + RELEASE % "")

    # act
    files = _rendered(text, tmp_path)

    # assert
    steps = [step for file in files.values() for job in file["jobs"].values() for step in job.get("steps", ())
             if str(step.get("run", "")).endswith(" build fetch")]
    assert steps
    assert all("GITHUB_TOKEN" not in step.get("env", {}) for step in steps)
