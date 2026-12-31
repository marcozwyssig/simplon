"""si#1139: a workflow a pull request starts refuses a fork's head on a machine that outlives the job.

A `pull_request` run checks out the pull request's code. On a self-hosted runner that code runs on a machine the
repository's later pushes and releases run on, as the runner's user and beside its docker daemon. GitHub withholds
the repository's secrets from a fork's run; it does not withhold the machine. So the generated job stops a run
whose head is another repository before its checkout, red and named, wherever the machine is not GitHub's. A
branch of the same repository runs: whoever can push one can change the workflow itself.

Three halves. The generator half reads the rendered file. The condition half evaluates the rendered `if:` over
every event shape that matters. The script half runs the rendered `run:` with bash.

LIMITS, recorded here because nobody else will find them:
- `_evaluate` is not GitHub's expression engine. It handles exactly what FORK_CONDITION is written in (context
  paths, single-quoted strings, `==`, `!=`, `&&`) and refuses anything else, so a condition rewritten in another
  form fails here rather than being judged by a stub that does not understand it. GitHub's null-versus-string
  comparison (a deleted fork's head repository) is taken from its documentation: `null` is not equal to a
  non-empty string, and Python's `None != 'x'` agrees.
- A real fork's pull request against a self-hosted runner is the acceptance si#1139 asks for, and it needs a fork
  and a runner; it is not in this file.
"""
import re
import subprocess

import pytest
import yaml

from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import load as manifest_mod
from simplon.tasks import workflowgen

from conftest import ROOT

_MANIFEST = """
words: 2
commands:
  suite: { impl: "simplon.test_impls:nullary", help: "Run every test." }

ci:
  test:
    tasks:
      all: { command: suite, level: system, type: functional }
"""

_JOBS = """
words: 2
workflows:
  ci:
    exception: "a test fixture"
    on: {on}
    permissions: {{ contents: read }}
    jobs:
      hosted:
        runs-on: ubuntu-latest
        steps:
          - command: test all
      own-machine:
        runs-on: firn
        steps:
          - command: test all
      kind:
        runner: {{ kind: self-hosted-debian, labels: ghr-8 }}
        steps:
          - command: test all
      no-checkout:
        runs-on: firn
        checkout: false
        steps:
          - run: echo mine
"""

_REPOSITORY = "owner/product"


@pytest.fixture(scope="module")
def manifest():
    return manifest_mod.load(_MANIFEST, catalogue=catalogue_mod.load())


def _jobs(manifest, on: str) -> dict:
    workflow = workflowgen.parse(yaml.safe_load(_JOBS.format(on=on)))[0]
    text = workflowgen.render(workflow, manifest=manifest, product="sample", source="sample.yaml", artifacts={})
    return yaml.safe_load(text)["jobs"]


def _fork_step(manifest) -> dict:
    return next(step for step in _jobs(manifest, "[pull_request]")["own-machine"]["steps"]
                if step.get("name") == workflowgen.FORK_NAME)


# --- the generator ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("on", ["pull_request", "[pull_request, push]", "{pull_request: {types: [opened]}, push: {}}"])
def test_every_job_of_a_pull_request_workflow_refuses_before_its_checkout(manifest, on):
    # arrange / act
    jobs = _jobs(manifest, on)

    # assert: after the reap and the reclaim, before the checkout or the job's own first step
    for name, job in jobs.items():
        names = [step.get("name") for step in job["steps"]]
        assert names[:3] == [*workflowgen.PRE_CHECKOUT_NAMES, workflowgen.FORK_NAME], name
    for name in ("hosted", "own-machine", "kind"):
        assert jobs[name]["steps"][3]["uses"] == workflowgen.CHECKOUT_ACTION, name
    assert jobs["no-checkout"]["steps"][3] == {"run": "echo mine"}


@pytest.mark.parametrize("on", ["[push]", "workflow_dispatch", "{push: {branches: [main]}, workflow_dispatch: {}}"])
def test_a_workflow_no_pull_request_starts_carries_no_refusal(manifest, on):
    # arrange / act
    jobs = _jobs(manifest, on)

    # assert
    assert not [name for name, job in jobs.items()
                if any(step.get("name") == workflowgen.FORK_NAME for step in job["steps"])]


def test_simplons_own_pull_request_workflows_refuse_before_every_checkout():
    # arrange: the committed, generated files a pull request starts
    jobs = {}
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if workflowgen.pull_request_starts(doc.get("on", doc.get(True))):
            jobs.update({(path.name, name): job for name, job in doc["jobs"].items()})

    # act: every job that checks out, and where the refusal stands relative to the checkout
    checking_out = {key: [step.get("name") or step.get("uses", "") for step in job["steps"]]
                    for key, job in jobs.items()
                    if any(str(step.get("uses", "")).startswith("actions/checkout") for step in job["steps"])}

    # assert
    assert checking_out
    for key, names in checking_out.items():
        checkout = next(at for at, name in enumerate(names) if str(name).startswith("actions/checkout"))
        assert workflowgen.FORK_NAME in names[:checkout], key


# --- the condition ---------------------------------------------------------------------------------------------

_TOKEN = re.compile(r"\s*(?:(?P<str>'[^']*')|(?P<op>==|!=|&&)|(?P<path>[a-z_]+(?:\.[a-z_]+)*))")


def _evaluate(expression: str, contexts: dict) -> bool:
    """FORK_CONDITION's own grammar, and nothing more (see the module docstring): comparisons joined by `&&`."""
    tokens, at = [], 0
    while at < len(expression):
        match = _TOKEN.match(expression, at)
        assert match and match.end() > at, f"not in the grammar this evaluator reads: {expression[at:]!r}"
        at = match.end()
        if match["str"]:
            tokens.append(("value", match["str"][1:-1]))
        elif match["op"]:
            tokens.append(("op", match["op"]))
        else:
            value = contexts
            for part in match["path"].split("."):
                value = value.get(part) if isinstance(value, dict) else None
            tokens.append(("value", value))
    verdict = True
    for at in range(0, len(tokens), 4):
        (left_kind, left), (_, op), (right_kind, right) = tokens[at:at + 3]
        assert left_kind == right_kind == "value" and op in ("==", "!="), tokens[at:at + 3]
        verdict = verdict and ((left == right) if op == "==" else (left != right))
        if at + 3 < len(tokens):
            assert tokens[at + 3] == ("op", "&&"), tokens[at + 3]
    return verdict


def _event(name: str, head: "str | None", environment: str) -> dict:
    pull = {"head": {"repo": None if head is None else {"full_name": head}}}
    return {"github": {"event_name": name, "repository": _REPOSITORY,
                       "event": {"pull_request": pull} if name == "pull_request" else {}},
            "runner": {"environment": environment}}


@pytest.mark.parametrize("event, refuses", [
    (_event("pull_request", "stranger/product", "self-hosted"), True),
    # a deleted fork: GitHub gives the head repository as null
    (_event("pull_request", None, "self-hosted"), True),
    # a runner too old to set runner.environment errs toward refusing, as the reap errs toward looking
    (_event("pull_request", "stranger/product", ""), True),
    (_event("pull_request", "stranger/product", "github-hosted"), False),
    (_event("pull_request", _REPOSITORY, "self-hosted"), False),
    (_event("push", None, "self-hosted"), False),
    (_event("workflow_dispatch", None, "self-hosted"), False),
], ids=["fork-self-hosted", "deleted-fork", "unknown-machine", "fork-hosted", "same-repository", "push", "dispatch"])
def test_the_condition_refuses_exactly_a_forks_head_off_githubs_machines(event, refuses):
    # act / assert
    assert _evaluate(workflowgen.FORK_CONDITION, event) is refuses


def test_the_rendered_step_carries_the_condition(manifest):
    # act
    step = _fork_step(manifest)

    # assert: the constant the condition half evaluates is the one in the file, with no shell of its own
    assert step["if"] == workflowgen.FORK_CONDITION
    assert "shell" not in step


# --- the script ------------------------------------------------------------------------------------------------


def test_the_script_fails_and_says_why(manifest):
    # act
    done = subprocess.run(["bash", "-c", _fork_step(manifest)["run"]], capture_output=True, text=True, timeout=30)

    # assert
    assert done.returncode == 1
    assert done.stdout.startswith("::error::this pull request comes from a fork")
    assert "si#1139" in done.stdout
