"""si#534: a `token: app` leaf gets a GitHub App token, minted for the one repository it names.

A derived step mints it: `actions/create-github-app-token`, pinned, directly before the leaf's step, with the
leaf's own `if:`, so a dry run mints nothing and needs no secret. The leaf step reads the token from that
step's output through its `env:`, and no `run:` line ever carries a secret or the token.
"""
from __future__ import annotations

import re
import textwrap

import pytest
import yaml

from simplon.manifest import artifactsection
from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import releasepipeline, workflowgen

from test_workflowgen import _RELEASE_PRODUCT, _RELEASE_WORKFLOWS


def tap(repository: str = "") -> int:
    """The fixture body: it takes the repository a `with:` binds and does nothing with it."""
    return 0


_PINNED = "actions/create-github-app-token@bcd2ba49218906704ab6c1aa796996da409d3eb1"

_PRODUCT = """
product: app
words: 2
commands:
  tap: { impl: "test_workflowgen_app_token:tap", help: "Tap.", token: app, unattended: true }
  plain: { impl: "test_workflowgen_app_token:tap", help: "Plain.", unattended: true }
ci:
  release:
    tasks:
      tap: { command: tap, with: { repository: marcozwyssig/homebrew-tap } }
      cask: { command: tap, with: { repository: marcozwyssig/homebrew-cask } }
      plain: { command: plain }
      both: { depends_on: [plain, tap], help: "Both." }
"""


def _workflow(steps: str) -> str:
    return textwrap.dedent("""
    workflows:
      ci:
        exception: "a test fixture"
        on: [push]
        jobs:
          ship:
            runs-on: ubuntu-latest
            steps:
    """) + textwrap.indent(textwrap.dedent(steps), " " * 10)


def _render(steps: str, product: str = _PRODUCT) -> str:
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    picked = workflowgen.parse(yaml.safe_load(_workflow(steps)))[0]
    return workflowgen.render(picked, manifest=loaded, product="app", source="app.yaml", artifacts={})


def _steps(text: str, job: str = "ship") -> list[dict]:
    return yaml.safe_load(text)["jobs"][job]["steps"]


def _token_and_leaf(steps: list[dict], line: str) -> tuple[dict, dict]:
    at = next(i for i, step in enumerate(steps) if step.get("run", "").startswith(f"exec {line}"))
    return steps[at - 1], steps[at]


def test_secret_prefix_is_the_repository_name_upper_snake():
    assert workflowgen.secret_prefix("marcozwyssig/homebrew-tap") == "HOMEBREW_TAP"


def test_a_product_job_step_gets_the_token_step_before_it():
    token, leaf = _token_and_leaf(_steps(_render("- command: release tap\n")), "./app.sh release tap")

    assert token["uses"] == _PINNED
    assert token["with"] == {"client-id": "${{ secrets.HOMEBREW_TAP_CLIENT_ID }}",
                             "private-key": "${{ secrets.HOMEBREW_TAP_APP_KEY }}",
                             "owner": "marcozwyssig", "repositories": "homebrew-tap",
                             "permission-contents": "write"}
    assert leaf["env"] == {"GH_APP_TOKEN": f"${{{{ steps.{token['id']}.outputs.token }}}}"}


def test_the_pin_carries_its_version_as_a_comment():
    text = _render("- command: release tap\n")
    lines = text.splitlines()
    at = next(i for i, line in enumerate(lines) if _PINNED in line)
    assert any("v3.2.0" in line for line in lines[max(0, at - 12):at] if line.strip().startswith("#"))


def test_the_derived_release_job_gets_the_token_step_too():
    product = (_RELEASE_PRODUCT
               .replace("ci:\n", 'commands:\n  tap: { impl: "test_workflowgen_app_token:tap", help: "Tap.", '
                                 "token: app, unattended: true, publishes: true }\nci:\n", 1)
               .replace("      all:\n", "      tap: { command: tap, with: { repository: marcozwyssig/homebrew-tap } }\n"
                                       "      all:\n", 1)
               .replace("tag, gh-publish]", "tag, gh-publish, tap]"))
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = {**yaml.safe_load(product), **yaml.safe_load(_RELEASE_WORKFLOWS)}
    text = workflowgen.render(_released(loaded, data), manifest=loaded, product="app", source="app.yaml",
                              artifacts=artifactsection.declared(data))

    token, leaf = _token_and_leaf(_steps(text, "release"), "./app.sh release tap")
    assert token["uses"] == _PINNED
    assert token["with"]["repositories"] == "homebrew-tap"
    assert leaf["env"] == {"GH_APP_TOKEN": f"${{{{ steps.{token['id']}.outputs.token }}}}"}
    # The leaf publishes, so a dry run skips it, and the token step with it.
    assert leaf["if"] == token["if"] == "${{ !inputs.dry_run }}"


def test_the_token_step_carries_the_leaf_steps_if():
    token, leaf = _token_and_leaf(
        _steps(_render("- command: release tap\n  if: ${{ !inputs.dry_run }}\n")), "./app.sh release tap")
    assert leaf["if"] == "${{ !inputs.dry_run }}"
    assert token["if"] == "${{ !inputs.dry_run }}"


def test_the_leaf_steps_own_env_is_kept():
    _, leaf = _token_and_leaf(_steps(_render("- command: release tap\n  env: { MODE: fast }\n")),
                              "./app.sh release tap")
    assert leaf["env"]["MODE"] == "fast" and "GH_APP_TOKEN" in leaf["env"]


def test_no_secret_reaches_a_run_line():
    steps = _steps(_render("- command: release tap\n- command: release cask\n"))
    runs = [str(step["run"]) for step in steps if "run" in step]
    assert runs
    assert not [run for run in runs if "secrets." in run or "GH_APP_TOKEN" in run]


def test_two_app_token_steps_in_one_job_have_distinct_ids():
    steps = _steps(_render("- command: release tap\n- command: release cask\n"))
    ids = [step["id"] for step in steps if step.get("uses") == _PINNED]
    assert len(ids) == 2 and len(set(ids)) == 2
    first, second = (_token_and_leaf(steps, f"./app.sh release {leaf}") for leaf in ("tap", "cask"))
    assert second[0]["with"]["repositories"] == "homebrew-cask"
    assert first[1]["env"]["GH_APP_TOKEN"] != second[1]["env"]["GH_APP_TOKEN"]


def test_a_step_without_an_app_leaf_gets_no_token_step():
    steps = _steps(_render("- command: release plain\n"))
    assert not [step for step in steps if step.get("uses") == _PINNED]
    assert not [step for step in steps if "GH_APP_TOKEN" in (step.get("env") or {})]


def test_a_token_app_leaf_without_repository_is_refused():
    product = _PRODUCT.replace("tap: { command: tap, with: { repository: marcozwyssig/homebrew-tap } }",
                               "tap: { command: tap }")
    with pytest.raises(ValueError, match="'release tap'") as exc:
        _render("- command: release tap\n", product)
    assert "repository: <owner>/<repo>" in str(exc.value)


@pytest.mark.parametrize("repository", ["homebrew-tap", "a/b/c", "/x"])
def test_a_repository_not_owner_slash_repo_is_refused(repository):
    product = _PRODUCT.replace("marcozwyssig/homebrew-tap", repository)
    with pytest.raises(ValueError, match=re.escape("<owner>/<repo>")) as exc:
        _render("- command: release tap\n", product)
    assert repr(repository) in str(exc.value) or repository in str(exc.value)


def test_an_aggregate_step_with_an_app_leaf_is_refused_in_a_product_job():
    with pytest.raises(ValueError, match="run 'release tap' as its own step"):
        _render("- command: release both\n")


def test_a_step_that_declares_gh_app_token_itself_is_refused():
    with pytest.raises(ValueError, match="GH_APP_TOKEN"):
        _render("- command: release tap\n  env: { GH_APP_TOKEN: mine }\n")


def test_a_step_env_that_is_not_a_mapping_is_refused():
    with pytest.raises(ValueError, match=r"'release tap'.*`env:` must be a mapping"):
        _render('- command: release tap\n  env: "${{ fromJSON(vars.E) }}"\n')


@pytest.mark.parametrize("repository, prefix", [("homebrew-tap", "HOMEBREW_TAP"),
                                                ("owner.github.io", "OWNER_GITHUB_IO")])
def test_secret_prefix_maps_what_a_secret_name_cannot_carry(repository, prefix):
    assert workflowgen.secret_prefix(f"marcozwyssig/{repository}") == prefix
    token, _ = _token_and_leaf(_steps(_render("- command: release tap\n",
                                              _PRODUCT.replace("homebrew-tap", repository))),
                               "./app.sh release tap")
    assert token["with"]["client-id"] == f"${{{{ secrets.{prefix}_CLIENT_ID }}}}"


@pytest.mark.parametrize("repository, prefix", [("1tap", "1TAP"), ("github-tap", "GITHUB_TAP")])
def test_a_prefix_github_forbids_is_refused(repository, prefix):
    with pytest.raises(ValueError, match=re.escape(f"marcozwyssig/{repository}")) as exc:
        _render("- command: release tap\n", _PRODUCT.replace("homebrew-tap", repository))
    assert prefix in str(exc.value)


def test_the_note_mentions_the_if_only_when_one_is_copied():
    plain = _render("- command: release tap\n")
    guarded = _render("- command: release tap\n  if: ${{ !inputs.dry_run }}\n")
    assert "carries the leaf's `if:`" not in plain
    assert "carries the leaf's `if:`" in guarded


# --- si#574: the release's dry run is red when a secret a `token: app` step needs is not set -----------------

_TAP_TASK = ('commands:\n  tap: { impl: "test_workflowgen_app_token:tap", help: "Tap.", '
             "token: app, unattended: true, publishes: true }\nci:\n")
_TAP_COMMAND = "      tap: { command: tap, with: { repository: marcozwyssig/homebrew-tap } }\n      all:\n"
_CHECK_NAME = "Check the secrets every `token: app` step needs"

_TAP_JOB = """      tap-job:
        runs-on: ubuntu-latest
        needs: release
        steps: [{ command: release tap }]
"""


def _release_with_tap(*, in_release: bool, job: str = "") -> str:
    """The release workflow with a `token: app` leaf: a member of the aggregate (the derived job runs it), or
    the one step of a product job beside the derived one, which is simplon's own homebrew-tap shape."""
    product = _RELEASE_PRODUCT.replace("ci:\n", _TAP_TASK, 1).replace("      all:\n", _TAP_COMMAND, 1)
    if in_release:
        product = product.replace("tag, gh-publish]", "tag, gh-publish, tap]")
    return _render_release(product, _RELEASE_WORKFLOWS + job)


def _render_release(product: str = _RELEASE_PRODUCT, workflows: str = _RELEASE_WORKFLOWS) -> str:
    loaded = manifest_mod.load(product, catalogue=catalogue_mod.load(), manifest_path="app.yaml")
    data = {**yaml.safe_load(product), **yaml.safe_load(workflows)}
    return workflowgen.render(_released(loaded, data), manifest=loaded, product="app", source="app.yaml",
                              artifacts=artifactsection.declared(data))


def _released(loaded, data) -> "workflowgen.Workflow":
    """si#862: the release entry as `cipipeline.workflows` hands it to the renderer, derived through the model."""
    entry = workflowgen.parse(data)[0]
    return releasepipeline.to_workflow(releasepipeline.derive(loaded, data, entry), loaded, data, entry, product="app")


def _check(text: str) -> "tuple[int, dict] | None":
    found = [(at, step) for at, step in enumerate(_steps(text, "release")) if step.get("name") == _CHECK_NAME]
    return found[0] if found else None


@pytest.mark.parametrize("in_release, job", [(True, ""), (False, _TAP_JOB)],
                         ids=["leaf-in-the-derived-job", "leaf-in-a-product-job"])
def test_the_release_job_checks_the_app_secrets_first_and_on_a_dry_run_too(in_release, job):
    """si#574: v0.37.0's dry run was green because it skips the one step that needs the secrets; the real run
    then stopped after PyPI. The check reads `secrets.X != ''`, never the value, and carries no `if:`."""
    # act
    text = _release_with_tap(in_release=in_release, job=job)

    # assert
    found = _check(text)
    assert found is not None
    at, step = found
    steps = _steps(text, "release")
    cut = next(i for i, s in enumerate(steps) if s.get("name") == "Cut the tag in this checkout")
    assert at < cut
    assert "if" not in step
    assert step["env"] == {"SET_HOMEBREW_TAP_CLIENT_ID": "${{ secrets.HOMEBREW_TAP_CLIENT_ID != '' }}",
                           "SET_HOMEBREW_TAP_APP_KEY": "${{ secrets.HOMEBREW_TAP_APP_KEY != '' }}"}
    assert "secrets." not in step["run"]


def test_a_release_with_no_app_leaf_checks_no_secret():
    assert _check(_render_release()) is None


def test_a_leaf_in_a_job_with_an_environment_is_not_checked_and_the_file_says_so():
    """An environment's secrets are visible only to a job that names it, so the release job cannot read them:
    a check there would be red with the secret set. Not checked, and said in the release job."""
    # act
    text = _release_with_tap(in_release=False, job=_TAP_JOB + "        environment: tap\n")

    # assert
    assert _check(text) is None
    release_job = text.split("\njobs:")[1].split("\n  announce:")[0]      # its note stands above it
    assert "si#574" in release_job and "tap-job" in release_job and "environment" in release_job


@pytest.mark.parametrize("client, key, rc", [("true", "true", 0), ("false", "true", 1), ("false", "false", 1)])
def test_the_check_is_red_naming_each_secret_that_is_not_set(client, key, rc):
    """The step's own `run:` text, run by a real bash with the values GitHub's expression gives."""
    import subprocess
    _, step = _check(_release_with_tap(in_release=True))
    env = {"PATH": "/usr/bin:/bin", "SET_HOMEBREW_TAP_CLIENT_ID": client, "SET_HOMEBREW_TAP_APP_KEY": key}

    # act
    done = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True)

    # assert
    assert done.returncode == rc
    if rc:
        assert "::error::" in done.stdout
        assert ("HOMEBREW_TAP_CLIENT_ID" in done.stdout) == (client == "false")
        assert ("HOMEBREW_TAP_APP_KEY" in done.stdout) == (key == "false")


# --- si#1026: `owner:` and no `repository:` mints one token for every repository the App is installed on ------

def owner_wide(owner: str = "") -> int:
    """The fixture body of an owner-wide leaf: it takes the owner a `with:` binds."""
    return 0


_OWNER_PRODUCT = """
product: app
words: 2
commands:
  census: { impl: "test_workflowgen_app_token:owner_wide", help: "Census.", token: app, unattended: true }
ci:
  release:
    tasks:
      census: { command: census, level: system, type: functional, with: { owner: marcozwyssig } }
"""


def test_an_owner_wide_leaf_mints_for_the_owner_with_no_repository_list_and_reads_only():
    """The action's own form: `owner:` with no `repositories:` ("Creating token for all repositories owned by
    <owner>", its lib/main.js at the pin). Read-only: the widest token the kernel mints does not write."""
    # act
    token, leaf = _token_and_leaf(_steps(_render("- command: release census\n", _OWNER_PRODUCT)),
                                  "./app.sh release census")

    # assert
    assert token["uses"] == _PINNED
    assert token["with"] == {"client-id": "${{ secrets.MARCOZWYSSIG_OWNER_CLIENT }}",
                             "private-key": "${{ secrets.MARCOZWYSSIG_OWNER_PEM }}",
                             "owner": "marcozwyssig", "permission-contents": "read"}
    assert leaf["env"] == {"GH_APP_TOKEN": f"${{{{ steps.{token['id']}.outputs.token }}}}"}


def test_the_owner_wide_note_says_every_repository_of_the_owner_and_read():
    text = _render("- command: release census\n", _OWNER_PRODUCT)
    assert "every repository of marcozwyssig the App is installed on, with contents: read" in " ".join(
        line.strip().lstrip("# ") for line in text.splitlines())


def test_a_bound_repository_still_mints_for_that_one_repository_beside_an_owner():
    """`repository:` decides when it is bound: the per-repository form is unchanged by the owner-wide one."""
    product = (_OWNER_PRODUCT
               + "      tap: { command: tap, with: { repository: marcozwyssig/homebrew-tap } }\n").replace(
        "commands:\n", 'commands:\n  tap: { impl: "test_workflowgen_app_token:tap", help: "Tap.", token: app, '
                    "unattended: true }\n", 1)
    token, _ = _token_and_leaf(_steps(_render("- command: release tap\n", product)), "./app.sh release tap")
    assert token["with"]["repositories"] == "homebrew-tap"
    assert token["with"]["permission-contents"] == "write"


@pytest.mark.parametrize("owner", ["marcozwyssig/simplon", "''"])
def test_an_owner_that_names_no_one_account_is_refused_naming_both_forms(owner):
    with pytest.raises(ValueError, match="no one repository and no owner") as exc:
        _render("- command: release census\n", _OWNER_PRODUCT.replace("owner: marcozwyssig", f"owner: {owner}"))
    assert "`with: { owner: <owner> }`" in str(exc.value)
    assert "`with: { repository: <owner>/<repo> }`" in str(exc.value)


@pytest.mark.parametrize("owner, prefix", [("1owner", "1OWNER"), ("github-owner", "GITHUB_OWNER")])
def test_an_owner_whose_prefix_github_forbids_is_refused(owner, prefix):
    with pytest.raises(ValueError, match=re.escape(f"`owner: {owner}`")) as exc:
        _render("- command: release census\n", _OWNER_PRODUCT.replace("owner: marcozwyssig", f"owner: {owner}"))
    assert prefix in str(exc.value)


def test_the_release_job_checks_an_owner_wide_leafs_secrets_too():
    """si#574 covers the owner-wide form: its secrets are named after the owner."""
    # arrange
    product = (_RELEASE_PRODUCT
               .replace("ci:\n", 'commands:\n  census: { impl: "test_workflowgen_app_token:owner_wide", help: "C.", '
                                 "token: app, unattended: true, publishes: true }\nci:\n", 1)
               .replace("      all:\n", "      census: { command: census, level: system, type: functional, with: { owner: marcozwyssig } }\n"
                                       "      all:\n", 1)
               .replace("tag, gh-publish]", "tag, gh-publish, census]"))

    # act
    found = _check(_render_release(product))

    # assert
    assert found is not None
    assert found[1]["env"] == {"SET_MARCOZWYSSIG_OWNER_CLIENT": "${{ secrets.MARCOZWYSSIG_OWNER_CLIENT != '' }}",
                               "SET_MARCOZWYSSIG_OWNER_PEM": "${{ secrets.MARCOZWYSSIG_OWNER_PEM != '' }}"}


def test_the_census_as_a_nightly_leaf_gets_its_owner_wide_token_in_the_derived_cadence_file(tmp_path, monkeypatch):
    """The shape #1026's done-when asks for: the census of workflows under `ci test` with
    `cadence: nightly`, declares `token: app` on the leaf and binds `owner`; the derived ci-nightly.yml mints the
    token right before it. The coordinate is `support:` since si#1422 and no derived workflow runs what stands there, so the product
    names the kernel's body itself, as the migration says. The real path, `support github workflows`, not a model."""
    from simplon.manifest import context
    from simplon.tasks import workflows as workflows_task
    # arrange
    manifest = tmp_path / "demo.yaml"
    manifest.write_text(textwrap.dedent("""
        product: demo
        words: 2
        commands:
          ship: { impl: "simplon.test_impls:nullary", help: "Ship." }
          census: { impl: "simplon.tasks.workflowscensus:census", help: "Measure." }
        ci:
          test:
            tasks:
              one: { command: ship, level: system, type: functional, unattended: true }
              census:
                command: census
                level: system
                type: functional
                unattended: true
                token: app
                with: { owner: marcozwyssig, output: site/data/census.json }
                ci: { cadence: nightly }
        """), encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext(name="demo", root=tmp_path,
                                                                    manifest_path=manifest))

    # act
    assert workflows_task.generate() == 0

    # assert
    nightly = yaml.safe_load((tmp_path / ".github/workflows/ci-nightly.yml").read_text(encoding="utf-8"))
    steps = [step for job in nightly["jobs"].values() for step in job["steps"]]
    token, leaf = _token_and_leaf(steps, "./demo.sh test census")
    assert token["with"]["owner"] == "marcozwyssig" and "repositories" not in token["with"]
    assert leaf["env"]["GH_APP_TOKEN"] == f"${{{{ steps.{token['id']}.outputs.token }}}}"


@pytest.mark.parametrize("written", ["repository:", "repository: ~", "repository: ''"])
def test_a_written_but_empty_repository_beside_an_owner_is_refused_not_owner_wide(written):
    """Review F1: the per-repository form is chosen by the key being written, so an empty value is refused
    rather than read as "no repository" and widened to every repository of the owner."""
    product = _OWNER_PRODUCT.replace("with: { owner: marcozwyssig }", f"with: {{ owner: marcozwyssig, {written} }}")
    with pytest.raises(ValueError, match="no one repository and no owner"):
        _render("- command: release census\n", product)


@pytest.mark.parametrize("owner, repository", [("marcozwyssig", "x/marcozwyssig"), ("a-b", "x/a_b"),
                                               ("owner-x", "y/owner-x"), ("x-app", "y/x"), ("x", "y/x-owner")])
def test_an_owner_wide_secret_name_no_repository_name_can_produce(owner, repository):
    """Review F2: same prefix, different suffixes. Every per-repository name ends in `_CLIENT_ID` or `_APP_KEY`
    and no owner-wide name does, so the two sets cannot meet whatever the names; the pairs here share a prefix
    or would have under a prefix-only scheme."""
    org, _, name = repository.partition("/")
    owner_wide = set(workflowgen._app_secrets(owner, ""))
    per_repository = set(workflowgen._app_secrets(org, name))
    assert not owner_wide & per_repository
    assert all(not s.endswith(tuple(f"_{x}" for x in workflowgen.REPOSITORY_SECRET_SUFFIXES)) for s in owner_wide)
    assert all(s.endswith(tuple(f"_{x}" for x in workflowgen.REPOSITORY_SECRET_SUFFIXES)) for s in per_repository)


#: Review F3: GitHub's sign-up rule for a username, as its form states it ("Username may only contain alphanumeric
#: characters or single hyphens, and cannot begin or end with a hyphen") with a 39-character limit. Quoted from
#: GitHub's sign-up page, not fetched by this test.
@pytest.mark.parametrize("owner", ["' '", "'a b'", "'marcozwyssig '", "marco.zwyssig", "-marco", "marco-", "a--b",
                                   "a" * 40, "marco_zwyssig"])
def test_an_owner_that_is_no_github_login_is_refused(owner):
    with pytest.raises(ValueError, match="which is no GitHub login"):
        _render("- command: release census\n", _OWNER_PRODUCT.replace("owner: marcozwyssig", f"owner: {owner}"))


@pytest.mark.parametrize("owner", ["a", "a-b", "A1-b2-c3", "a" * 39])
def test_an_owner_that_is_a_github_login_renders(owner):
    token, _ = _token_and_leaf(_steps(_render("- command: release census\n",
                                              _OWNER_PRODUCT.replace("owner: marcozwyssig", f"owner: {owner}"))),
                               "./app.sh release census")
    assert token["with"]["owner"] == owner
