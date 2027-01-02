"""pytest bootstrap for the simplon unit tests: put the src-layout source tree on sys.path so
`from simplon import ...` resolves without an install (mirrors netctl's convention)."""
import sys
from pathlib import Path

import pytest

# The source tree now sits in src-layout one level above the tests. The wheel check
# (test_wheel.py) deliberately runs WITHOUT this path -- it is the only test that uses the
# package the way a consumer would.
# si#283: the unit suite lives beside the code it judges, under `src/python/`, so the product root is three
# levels up. `tests/` at the root still holds the acceptance level and the run's
# artefacts, which are not unit tests and do not move with them.
ROOT = Path(__file__).resolve().parents[3]

#: The suite's own fixture tree, anchored on THIS file rather than spelled out from the root (si#283).
#: Three chapter tests wrote `ROOT / "tests" / "fixtures"` and all three broke the moment the suite moved
#: - the same second source as the root anchor itself, one level down. A path relative to the suite
#: follows the suite.
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT / "src" / "python"))
# si#491: this product's own task bodies (`orchestrator.cli:test_suite`, ...) live where the launcher puts
# them on the path. Since `release all` plans `test simplon`, reading its leaves' signatures - which the
# release job's renderer and `cli.receivers` both do (si#490) - imports them, so the suite needs the same
# path the launcher gives a command. Appended, not prepended: nothing here may shadow `simplon`.
sys.path.append(str(ROOT / "src" / "python" / "orchestrator"))

from simplon.adapters import hostpath   # noqa: E402  (needs the sys.path line above)

#: The environment variables that change what a PURE kernel function returns, cleared for every test.
#: si#1135: DELIVERY_REGISTRY_CONFIG too, which a derived CI job's registry login exports and the launcher
#: mounts: a launcher test run in that job would otherwise see the mount on every container line.
AMBIENT = ("DELIVERY_HOST_ROOT", "DELIVERY_HOST_SYSTEM", "DELIVERY_MOUNT_ROOT", "DELIVERY_DIR_CACHE", "DELIVERY_DIR_CACHE_HOST",
           "DELIVERY_ESTATES_MOUNT", "DELIVERY_ESTATES_HOST", "DELIVERY_REGISTRY_CONFIG",
           # si#1368: the run this suite is itself a level of, and the CI job it runs in
           "DELIVERY_RUN", "DELIVERY_TEST_JOB", "DELIVERY_TEST_ATTEMPT", "DELIVERY_TEST_PLAN", "DELIVERY_TEST_NEEDS",
           "DELIVERY_TEST_HERE",
           # si#1054: what the run this suite is part of remembers of the package server; one test's dead server is not the next one's
           "DELIVERY_NEXUS_PAST")

def pytest_collection_modifyitems(config, items) -> None:
    """In a process of a run that goes side by side (si#1435): the files with real containers first, because few tests there take
    minutes and would otherwise be what everybody waits for at the end.

    A FILE STAYS IN ONE PROCESS and any two files may run at the same moment. So a name outside the process (a container, a tag, a
    volume, a directory below /tmp) carries something random, a port comes from `freeport`, an image is taken away by its name and
    never by its id, and nothing is written into this checkout."""
    if hasattr(config, "workerinput"):
        items.sort(key=lambda item: not item.path.stem.endswith("_e2e"))


_died: "list[str]" = []


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error) -> None:
    if error:
        _died.append(f"{node.gateway.id}: {error}")


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session) -> None:
    """A process that died is red also when it died between two tests, where xdist finds no test to blame and stays green."""
    if _died and session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter) -> None:
    for one in _died:
        terminalreporter.write_line(f"a process of this run died, so the run is red: {one}", red=True)
    if _died:
        from xdist.dsession import get_default_max_worker_restart   # only a run with xdist gets here
        if len(_died) > (get_default_max_worker_restart(terminalreporter.config) or 0):
            terminalreporter.write_line("no new process took over from the last one, so the rest of its file did not run", red=True)


@pytest.fixture(autouse=True)
def _this_suite_runs_as_if_on_a_host(monkeypatch):
    """Pin the two facts the kernel reads about WHERE it is running, so a unit test says the same thing
    on both of si#201's routes.

    WHY IT EXISTS, measured rather than reasoned. `simplon test all` can now be run through the kernel's
    container image, and inside it both facts are true: `DELIVERY_HOST_ROOT` is exported by the launcher,
    and `/.dockerenv` is on the filesystem. `simplon.adapters.hostpath.translate` consults both, so every unit
    test of an argv builder that passes a `tmp_path` - which is not under the mount - met a refusal it
    was never written for. The container route came back 74 failed against 4 on the venv route, and
    every one of the 74 was that.

    The routes have to reach the same verdict; that is si#199's whole acceptance criterion. A suite whose
    result depends on where the interpreter happens to sit cannot give one. So the default is "on a
    host", stated once, and a test that is ABOUT the container branch sets these itself with monkeypatch
    - a later `setattr` on the same attribute simply wins.
    """
    for name in AMBIENT:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(hostpath, "in_a_container", lambda: False)


@pytest.fixture(autouse=True)
def _a_run_has_the_host_the_cli_registers():
    """Every real run starts in `cli.main`, which registers the run host the kernel reads (si#391). The
    suite registers the same one, built by the same function, so a test sees what a run sees. A test that
    is ABOUT the unregistered case clears it with `runhost.register(None)`."""
    from simplon import cli
    from simplon.kernel import runhost
    runhost.register(cli.run_host())
    yield
    runhost.register(None)


@pytest.fixture(autouse=True)
def _a_unit_test_runs_on_a_machine_that_needs_no_limit(request, monkeypatch):
    """On a machine that is itself a container every `docker run` line carries `--memory` (si#1428), and elsewhere none does. Outside the
    e2e files a test sees the second everywhere, so that a line it compares is the same on both. A few of those files start real
    containers too; they are small, and run without the limit. An e2e file asks the machine afresh and keeps its answer."""
    from simplon.adapters import docker
    monkeypatch.setattr(docker, "_memory", None if request.module.__name__.endswith("_e2e") else 0)
    monkeypatch.setattr(docker, "_memory_said", False)
    monkeypatch.setattr(docker, "_memory_again", 0.0, raising=False)


@pytest.fixture(autouse=True)
def _a_registry_that_does_not_answer_costs_a_test_no_time(monkeypatch):
    """A read without an answer is asked again after a pause (si#1434). The test that is about the pauses sets them."""
    from simplon.adapters import askagain, pypi
    monkeypatch.setattr(askagain, "PAUSES", (0.0, 0.0, 0.0))
    monkeypatch.setattr(pypi, "LAG_PAUSE", 0.0)


@pytest.fixture(autouse=True)
def _no_product_context_outlives_its_test():
    """The registered product is process state too (si#1326): one a test registers decided what a later test read, so
    a test that forgot its own was green or red by its neighbours. What an import at the head of a test module
    registered stays."""
    from simplon.manifest import context
    before = context._current
    yield
    context._current = before


@pytest.fixture(autouse=True)
def _no_step_log_goes_into_this_checkout(monkeypatch):
    """Importing simplon's own CLI registers this checkout as the product (si#1435). A test that runs steps then wrote its logs into
    `build/logs`, over those of the run it is part of and over another process's. Here such a test has no place for them."""
    from simplon.kernel import steplog
    real = steplog.log_directory

    def elsewhere() -> "Path | None":
        found = real()
        return None if found == ROOT / "build" / "logs" else found
    monkeypatch.setattr(steplog, "log_directory", elsewhere)


@pytest.fixture(autouse=True)
def _no_secret_outlives_its_test():
    """`simplon.kernel.secrets` is process state (si#833): a value one test registers would be redacted in
    every later test's output - a fake token `t` would mask every `t`. And `cli.main` wraps `sys.stdout` and
    `sys.stderr`, which must not stay wrapped around pytest's capture after the test that called it."""
    from simplon.kernel import secrets
    secrets.reset()
    out, err = sys.stdout, sys.stderr
    yield
    secrets.reset()
    if isinstance(sys.stdout, secrets._Redacting):
        sys.stdout = out
    if isinstance(sys.stderr, secrets._Redacting):
        sys.stderr = err


class Recorder:
    """A Portainer that records the calls and answers by path.

    IN CONFTEST RATHER THAN IN A TEST MODULE, and the reason is a gate that went red. The second suite to
    need it imported it as `from tests.test_portainer import ...`, which resolves when pytest is invoked
    from the repository root and does NOT when it is invoked from inside `tests/` - and inside `tests/` is
    how `test simplon` runs it, so its conftest applies. Copying the class into the second module would
    have been the second source this repository removes everywhere else. A shared fixture module is the
    place that is on the path either way.
    """

    def __init__(self, answers: dict) -> None:
        self.answers = answers
        self.calls: list = []

    def __call__(self, _target, method: str, path: str, body: dict | None = None, **_named: object) -> object:
        self.calls.append((method, path, body))
        for prefix, answer in self.answers.items():
            if path.startswith(prefix):
                return answer
        return None


def git_config(repository, commit: str = "ac4e7d108ea633ea22c02cf0c626dcfa357a65e9") -> dict:
    """What Portainer reports for a stack it cloned from `repository`, in the shape 2.45.0 answered (si#1337)."""
    return {"URL": f"https://{repository.url}", "ReferenceName": f"refs/heads/{repository.ref}",
            "ConfigFilePath": repository.compose, "ConfigHash": commit, "TLSSkipVerify": False}


def docker_is_usable() -> bool:
    """Whether a real docker CLI on this machine can be run at all - the guard the e2e suites skip on.

    IN CONFTEST BECAUSE IT WAS IN THREE FILES, wordforword, and because the third state it now handles
    was found the expensive way. The line used to read:

        shutil.which("docker") is not None and run(["docker", "version"]).ok

    which knows two states and met a third on a CI runner (2026-09-16): `shutil.which` returned a path -
    it checks the permission bits and they were set - and the exec then failed with
    `PermissionError: [Errno 13] Permission denied: 'docker'`, the signature of a binary on a `noexec`
    mount. A guard whose job is to decide whether to SKIP crashed the whole module instead, and three
    copies of it crashed identically.

    "Present but unusable" is the same answer as "absent" to the question these suites ask.
    """
    import shutil

    from simplon.kernel.run import run

    if shutil.which("docker") is None:
        return False
    try:
        return run(["docker", "version"]).ok
    except OSError:
        return False


def lifecycle_name(argv: list[str], product: str) -> str:
    """The container name a `docker run` line carries, once it is shown to carry all of si#409's
    lifecycle: `--init`, a `--name`, and the `simplon.run=<product>` label (si#412).

    One helper for every site because the property is one property: a site that grew its own
    spelling of the check would be the place the next one drifts from it."""
    assert argv[:2] == ["docker", "run"], f"not a docker run line: {argv}"
    assert "--init" in argv, f"no --init: {argv}"
    labels = [argv[i + 1] for i, token in enumerate(argv[:-1]) if token == "--label"]
    assert f"simplon.run={product}" in labels, f"no simplon.run={product} label: {argv}"
    assert "--name" in argv, f"no --name: {argv}"
    return argv[argv.index("--name") + 1]


@pytest.fixture
def removals(monkeypatch):
    """Every `docker rm -f <name>` the si#409 unwind issues, recorded instead of run (si#412).

    The unwind runs through `simplon.adapters.docker.run`, so a site's own faked `run`/`stream` never
    sees it - which is what lets a test tell the site's container line from the cleanup after it."""
    from simplon.adapters import docker
    from simplon.kernel.run import Result
    seen: list[str] = []

    def fake(argv, **kwargs):
        if argv[:3] == ["docker", "rm", "-f"]:
            seen.append(argv[3])
        return Result(rc=0, out="", err="")
    monkeypatch.setattr(docker, "run", fake)
    return seen


def without_lifecycle(argv: list[str]) -> list[str]:
    """`argv` with si#409's lifecycle flags taken out, for a test that pins the REST of a line.

    The name is fresh per run by construction, so a test that compares a whole line would otherwise have
    to fake the name generator; this keeps such a test about what it was written for."""
    out: list[str] = []
    skip = False
    for i, token in enumerate(argv):
        if skip:
            skip = False
            continue
        if token == "--init":
            continue
        if token == "--name" or (token == "--label" and i + 1 < len(argv)
                                 and argv[i + 1].startswith("simplon.")):
            skip = True
            continue
        out.append(token)
    return out


@pytest.fixture
def no_placed_report(monkeypatch):
    """Load manifests without the tests the kernel places: `test report` in a product that has a test (si#450) and `test layout`
    in every product (si#1482). For tests that say
    exactly which steps, jobs or tasks a manifest gives, where that one would be in every answer; what it adds is asserted in
    `test_placed_report.py`."""
    from simplon.manifest import treeform
    monkeypatch.setattr(treeform, "PLACED_TESTS", dict.fromkeys(treeform.PLACED_TESTS, lambda product: False))
