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
from simplon.tasks import cipipeline, workflowgen
from conftest import ROOT
from test_refusal_census import _module

#: The `release:` tasks that publish nothing: they read (the merges, the API) and write only the checkout.
#: A new `release:` task is in neither set until somebody says which it is - that is the point.
PUBLISH_READS = frozenset({"release:notes", "release:github-unpublished", "release:check"})

#: si#507: the gitops calls that talk to origin, read off gitops' own source - each `def` whose body passes
#: `remote=True` - so a call that starts doing so joins the population without an edit here.
_REMOTE_GIT = sorted(match.group(1) for match in re.finditer(
    r"^def (\w+)\(.*?(?=^def |\Z)", (ROOT / "src" / "simplon" / "tasks" / "gitops.py").read_text(), re.M | re.S)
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
    generated = (ROOT / "src" / Path(*module.split("."))).with_suffix(".py").read_text()
    found = re.search(r"from (simplon\.[\w.]+) import \w+ as _body", generated)
    body = found.group(1) if found else module
    return (ROOT / "src" / Path(*body.split("."))).with_suffix(".py").read_text()


def test_a_task_field_publishes_reaches_the_command_that_instantiates_it():
    loaded = _loaded("""
        tasks:
          ship: { impl: "simplon.test_impls:nullary", help: "Ship.", unattended: true, publishes: true,
                  token: github }
        ci:
          release:
            commands:
              ship: { task: ship }
              tag: { task: "release:tag" }
              notes: { task: "release:notes" }
        """)

    ship = loaded.commands["release"]["ship"]
    assert (ship.publishes, ship.token) == (True, "github")
    assert loaded.commands["release"]["tag"].publishes is True
    assert (loaded.commands["release"]["notes"].publishes, loaded.commands["release"]["notes"].token) == (False, "")


def test_publishes_is_true_or_false():
    with pytest.raises(ValueError, match="'publishes' is true or false"):
        _loaded("""
            tasks:
              ship: { impl: "simplon.test_impls:nullary", help: "Ship.", publishes: "yes" }
            ci:
              release:
                commands:
                  ship: { task: ship }
            """)


def test_token_names_a_known_issuer():
    with pytest.raises(ValueError, match="'token' is github, app or absent"):
        _loaded("""
            tasks:
              ship: { impl: "simplon.test_impls:nullary", help: "Ship.", token: gitlab }
            ci:
              release:
                commands:
                  ship: { task: ship }
            """)


def test_token_app_is_a_known_issuer():
    loaded = _loaded("""
        tasks:
          ship: { impl: "simplon.test_impls:nullary", help: "Ship.", token: app }
        ci:
          release:
            commands:
              ship: { task: ship }
        """)

    assert loaded.commands["release"]["ship"].token == "app"


def test_every_release_task_says_whether_it_publishes():
    """A publishing task that forgets the field runs on a rehearsal - the cost the decision of 2026-10-17
    accepted, and the reason this test exists: a new `release:` task has to be put in one set or the other."""
    tasks = catalogue.load().tasks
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
    tasks = catalogue.load().tasks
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
    "docs:site": "only with `website: include:` (si#995), and a site without one needs no token: the derived docs job "
                 "hands the token over itself. NOT covered: a leaf in ci.yml beside an include (no reachable product)",
    "docs:workflows-census": "typed by a maintainer: it lists the owner's private repositories, which the run's "
                             "token cannot, so its CI way is a `token: app` leaf (si#1026)",
    "support:default-branch": "typed by a maintainer: `--force` renames on GitHub with admin rights the run's token "
                              "does not have",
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
    tasks = catalogue.load().tasks

    # act
    asking = {key for key, spec in tasks.items() if _reaches_the_token(spec["impl"])}

    # assert: the walk sees the direct call, the login two hops away and the login handed on as a value
    assert {"build:maven-pack", "build:conan-cache", "release:image"} <= asking
    undeclared = {key for key in asking if tasks[key].get("token") is None}
    assert undeclared == set(ASKS_WITHOUT_DECLARING), (
        "a task that reaches githubpackages.token() declares `token: github` and the permission it needs in "
        "tasks.firn, or stands in ASKS_WITHOUT_DECLARING with the reason")


PACKAGE_READERS = """
product: app
artifacts:
  jars: { kind: maven, registry: ghcr.io, image: "g:1@sha256:@@", group: a.b, modules: [core], path: build/m, tag: "1.0" }
  net: { kind: nuget, registry: nuget.pkg.github.com/o, image: "n:1@sha256:@@", project: a.csproj, path: build/n, tag: "1.0" }
  cache: { kind: conan, registry: ghcr.io/o, repository: c, media_type: application/x-tar, path: build/c.tgz, tag: "1" }
ci:
  build:
    commands:
      leaf: { task: "%s", with: { name: %s } }
""".replace("@@", "0" * 64)


@pytest.mark.parametrize("task, artifact", [
    ("build:maven-pack", "jars"), ("build:nuget-pack", "net"), ("build:nuget-restore", "net"),
    ("build:conan-cache", "cache")])
def test_a_derived_step_that_reads_github_packages_is_handed_the_token_and_the_scope(task, artifact):
    # arrange
    text = PACKAGE_READERS % (task, artifact)
    data = yaml.safe_load(text)
    loaded = manifest.load(text, catalogue=catalogue.load(), manifest_path="app.yaml")

    # act
    (ci,) = [each for each in cipipeline.workflows(loaded, data, product="app") if each.key == "ci"]
    job = yaml.safe_load(workflowgen.render(ci, manifest=loaded, product="app", source="app.yaml",
                                            artifacts=artifactsection.declared(data)))["jobs"]["ci"]

    # assert: a read and never more, and the token in the step's own env
    assert job["permissions"] == {"contents": "read", "packages": "read"}
    (step,) = [each for each in job["steps"] if each.get("run") == "exec ./app.sh build leaf"]
    assert step["env"] == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
