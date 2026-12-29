"""Network-bound subprocess calls run with a time limit, one default per tool class (si#654).

A hung remote is a hung run: "a missing time limit is a missing verdict". The defaults live in
`simplon.kernel.limits`; these tests hold the three halves of the ticket - a timed-out call says which
tool, which operation and which limit; a remote git operation against a remote that never answers ends
with that verdict instead of hanging; and no `run()` of a network-bound tool class joins the kernel
without a limit.
"""
from __future__ import annotations

import ast
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

import pytest

import selfsigned
from conftest import ROOT
from simplon.adapters import githubpackages
from simplon.kernel import limits
from simplon.kernel import run as run_module
from simplon.tasks import gitops, maven, nuget


def test_a_timed_out_run_names_the_tool_the_operation_and_the_limit():
    # act
    res = run_module.run(["sleep", "30"], timeout=0.3)

    # assert: not a bare non-zero
    assert res.timed_out
    assert "`sleep 30` gave no answer within 0.3 s" in res.err


def test_the_operation_skips_git_s_own_options():
    # act
    shown = run_module.shown(["git", "-C", "/some/root", "ls-remote", "--symref", "origin", "HEAD"])

    # assert
    assert shown == "git ls-remote origin"


def test_a_docker_run_is_named_without_an_option_s_value_for_its_operation():
    # si#976: `--network none` gave "`docker run none` gave no answer", an option's value read as a word.
    # A `docker run` line is options up to the image, so nothing after `run` names the call.
    # act
    shown = run_module.shown(["docker", "run", "--rm", "--network", "none", "--name", "simplon-x-1",
                              "ghcr.io/x/firn:1", "gen", "--format=json"])

    # assert
    assert shown == "docker run"


# --- a remote that accepts and never answers ---------------------------------------------------------

@pytest.fixture
def silent_remote():
    """A listener that accepts every connection and never says a word, as a stalled remote does."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    held: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except OSError:
                continue
            held.append(conn)

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}/product.git"
    finally:
        stop.set()
        thread.join(5)
        for conn in held:
            conn.close()                # a hung git (the red run) gets its EOF and ends
        listener.close()


def test_a_remote_git_operation_against_a_silent_remote_times_out(tmp_path, monkeypatch, silent_remote):
    # arrange: a repository whose origin never answers, and a short class default
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", silent_remote], check=True)
    monkeypatch.setattr(limits, "GIT_REMOTE", 1.0)
    monkeypatch.setattr(gitops, "ROOT", tmp_path)
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    got: list = []

    # act: in a thread, so the red run (no limit: it hangs) fails here rather than hanging the suite
    worker = threading.Thread(target=lambda: got.append(gitops.git(gitops.ROOT, "ls-remote", "origin")), daemon=True)
    worker.start()
    worker.join(20)

    # assert: the verdict came, and it says what timed out and after how long
    assert got, "git ls-remote against a silent remote did not return within 20 s"
    [res] = got
    assert res.timed_out and not res.ok
    assert "`git ls-remote origin` gave no answer within 1 s" in res.err


# --- a registry login against a registry that never answers (si#773) ----------------------------------

#: A login client that connects to the host it is given and waits for an answer, with no time limit of its
#: own: what `_login` hands its argv and its stdin to, and nothing else. oras and docker each carry an
#: internal timeout (measured against a silent listener: docker 25 s, oras 67 s), so only this stand-in
#: shows the kernel's own limit doing the stopping; the real oras is the test after it.
_WAITING_CLIENT = (
    "import socket, sys; host, port = sys.argv[1].rsplit(':', 1); sys.stdin.read(); "
    "socket.create_connection((host, int(port))).recv(1)"
)


def _login_in_a_thread(call) -> list:
    """Run `call` in a thread, so the red run (no limit: it waits) fails the test rather than hanging the suite."""
    got: list = []

    def attempt() -> None:
        try:
            call()
        except githubpackages.PackageError as refused:
            got.append(refused)

    worker = threading.Thread(target=attempt, daemon=True)
    worker.start()
    worker.join(15)
    assert got, "the login against a silent registry gave no verdict within 15 s"
    return got


def test_a_registry_login_against_a_silent_registry_times_out_with_its_own_message(monkeypatch, silent_remote):
    # arrange: a registry that accepts and never answers, a token, and a short limit
    host = urlsplit(silent_remote).netloc
    monkeypatch.setenv("GITHUB_TOKEN", "a-token")
    monkeypatch.setattr(limits, "REGISTRY_LOGIN", 1.0)

    # act
    [refused] = _login_in_a_thread(
        lambda: githubpackages._login([sys.executable, "-c", _WAITING_CLIENT], host, ""))

    # assert: a timeout, said as one - not a rejected credential, so no `gh auth refresh`
    assert "gave no answer within 1 s" in str(refused)
    assert host in str(refused)
    assert "gh auth refresh" not in str(refused)


def _provided_oras() -> str:
    """An oras this host already has (on PATH, or the one the kernel downloaded into this checkout's
    build/tools/bin); "" when there is none. The suite does not download one: the kernel image carries no
    oras (src/docker/simplon/Dockerfile)."""
    downloaded = ROOT / "build" / "tools" / "bin" / "oras"
    return shutil.which("oras") or (str(downloaded) if downloaded.is_file() else "")


def test_a_real_oras_login_against_a_silent_registry_times_out(tmp_path, monkeypatch, silent_remote):
    # arrange: the real oras, against a registry that accepts and never answers
    found = _provided_oras()
    if not found:
        pytest.skip("no oras on this host; the stand-in test above holds the limit")
    host = urlsplit(silent_remote).netloc
    monkeypatch.setenv("PATH", os.pathsep.join([os.path.dirname(found), os.environ["PATH"]]))
    monkeypatch.setenv("GITHUB_TOKEN", "a-token")
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path))
    monkeypatch.setattr(limits, "REGISTRY_LOGIN", 1.0)

    # act
    [refused] = _login_in_a_thread(lambda: githubpackages.login(host))

    # assert
    assert f"`oras login {host}` gave no answer within 1 s" in str(refused)
    assert "gh auth refresh" not in str(refused)


# --- the scan: no network-bound run() without a limit ------------------------------------------------

#: The tool class of a literal argv, or "" when it is not network-bound. Only literal lists are seen: an
#: argv built in a variable is outside this scan (a known limit of an AST scan, not a claim about it), unless
#: its enclosing function is named in `NON_LITERAL` below (si#773).
def _tool_class(argv: list[ast.expr]) -> str:
    words = [each.value if isinstance(each, ast.Constant) and isinstance(each.value, str) else None
             for each in argv]
    if not words or words[0] is None:
        return ""
    tool, rest = words[0], words[1:]
    if tool == "gh":
        return "GH"
    if tool == "oras":
        return "ORAS"
    if tool == "docker":
        return "DOCKER_PULL" if rest[:1] == ["pull"] else ""
    if tool == "git":
        while rest[:1] in (["-C"], ["-c"]):
            rest = rest[2:]
        return "GIT_REMOTE" if rest[:1] and rest[0] in limits.GIT_REMOTE_OPS else ""
    return ""


#: Network-bound calls that carry no class default, each with its reason. A new entry is a decision.
EXEMPT = {
    ("tasks/gitops.py", "gh auth refresh"):
        "interactive: gh opens a browser and waits for a person's one-time code",
    ("adapters/modelstart.py", "docker pull --quiet"):
        "limits.FIRN_PULL: one known image of 41 MB, pulled before a command a person waits for (si#1333)",
    ("adapters/githubpackages.py", "oras push"):
        "limits.upload: an upload's limit is its size's (si#1446)",
}


#: Network-bound `run()` calls whose argv the scan cannot read, named by (module, enclosing function), with
#: their tool class. si#773: `githubpackages._login` builds `[*command, host, ...]` for `oras login` and
#: `docker login`, so the literal scan never saw it and it ran with no limit. A new entry is a decision.
NON_LITERAL = {
    ("adapters/githubpackages.py", "_login"): "REGISTRY_LOGIN",
}


def _is_run(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call) or not node.args:
        return False
    func = node.func
    return (func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else "") == "run"


def _calls() -> list[tuple[str, int, str, str, ast.Call]]:
    """(module, line, tool class, the argv's leading words, call) for every literal-argv `run` in the kernel,
    and for every `run` inside a function `NON_LITERAL` names (its leading words are the function's name)."""
    found = []
    src = ROOT / "src" / "python" / "simplon"
    for path in sorted(src.rglob("*.py")):
        module = path.relative_to(src).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            kind = NON_LITERAL.get((module, getattr(function, "name", None)))
            if kind and isinstance(function, ast.FunctionDef):
                found += [(module, node.lineno, kind, function.name, node)
                          for node in ast.walk(function) if _is_run(node)]
        for node in ast.walk(tree):
            if not _is_run(node) or not isinstance(node.args[0], ast.List):
                continue
            kind = _tool_class(node.args[0].elts)
            if kind:
                lead = " ".join(each.value for each in node.args[0].elts[:3]
                                if isinstance(each, ast.Constant) and isinstance(each.value, str))
                found.append((module, node.lineno, kind, lead, node))
    return found


def test_the_scan_sees_the_calls_it_is_about():
    # assert: a scan that matched nothing would pass every rule below; it must see each class
    assert {kind for _, _, kind, _, _ in _calls()} == {"GH", "ORAS", "DOCKER_PULL", "REGISTRY_LOGIN"}


def test_every_named_non_literal_call_is_still_where_the_scan_looks():
    # act: a renamed or moved function would leave its entry matching nothing, and its call unscanned
    seen = {(module, lead) for module, _, _, lead, _ in _calls()}

    # assert
    assert [entry for entry in NON_LITERAL if entry not in seen] == []


def test_every_network_bound_run_carries_its_class_default():
    # act
    missing = []
    for module, line, kind, lead, call in _calls():
        if any(module == m and lead.startswith(prefix) for m, prefix in EXEMPT):
            continue
        given = next((kw.value for kw in call.keywords if kw.arg == "timeout"), None)
        if not (isinstance(given, ast.Attribute) and isinstance(given.value, ast.Name)
                and given.value.id == "limits" and given.attr == kind):
            missing.append(f"{module}:{line} `{lead}` needs timeout=limits.{kind} (or an override with its reason)")

    # assert
    assert missing == []


def test_every_network_bound_run_needs_no_terminal():
    """si#760: each of these reads no terminal, measured on a pty without a credential (the PR of si#760), so
    each runs in a group of its own and its limit kills everything it started. git's remote operations are
    declared in `gitops._git`, whose argv this scan cannot read; `EXEMPT` is the one that prompts."""
    # act
    undeclared = [f"{module}:{line} `{lead}` reads no terminal: declare terminal=False"
                  for module, line, _, lead, call in _calls()
                  if not any(module == m and lead.startswith(prefix) for m, prefix in EXEMPT)
                  and not any(kw.arg == "terminal" and isinstance(kw.value, ast.Constant) and kw.value.value is False
                              for kw in call.keywords)]

    # assert
    assert undeclared == []


def test_gitops_gives_every_remote_operation_the_git_default(monkeypatch):
    # arrange
    seen: list = []
    monkeypatch.setattr(gitops, "run", lambda argv, **kw: seen.append((argv[3], kw.get("timeout")))
                        or run_module.Result(0, "", ""))

    # act
    for op in sorted(limits.GIT_REMOTE_OPS):
        gitops.git(gitops.ROOT, op)
    gitops.git(gitops.ROOT, "status")

    # assert
    assert seen == [(op, limits.GIT_REMOTE) for op in sorted(limits.GIT_REMOTE_OPS)] + [("status", None)]



def test_init_submodules_against_a_silent_remote_times_out(tmp_path, monkeypatch, silent_remote):
    # arrange: a checkout that names a submodule whose remote never answers (si#741)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "-f", ".gitmodules",
                    "submodule.lib/platform.path", "lib/platform"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "-f", ".gitmodules",
                    "submodule.lib/platform.url", silent_remote], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "update-index", "--add", "--cacheinfo",
                    f"160000,{'1' * 40},lib/platform"], check=True)
    monkeypatch.setattr(limits, "GIT_REMOTE", 1.0)
    monkeypatch.setattr(gitops, "ROOT", tmp_path)
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    seen: list = []
    real_run = gitops.run
    monkeypatch.setattr(gitops, "run", lambda argv, **kw: seen.append(real_run(argv, **kw)) or seen[-1])
    got: list = []

    # act: in a thread, so the red run (no limit: it hangs) fails here rather than hanging the suite
    worker = threading.Thread(target=lambda: got.append(gitops.init_submodules()), daemon=True)
    worker.start()
    worker.join(20)

    # assert: the verdict came, and it is a timeout, not a plain git failure
    assert got, "git submodule update --init against a silent remote did not return within 20 s"
    assert got == [1]
    assert seen[-1].timed_out
    assert "`git submodule update` gave no answer within 1 s" in seen[-1].err


# --- an upload by a tool (si#1446) --------------------------------------------------------------------------

#: Says a word every 0.05 s and never ends, as a tool whose registry trickles; so does what it started.
_TRICKLES = "(while :; do echo child; sleep 0.05; done) & while :; do echo on; sleep 0.05; done"


def _gone(group: int) -> bool:
    """Whether the process group ends within 5 s: a killed one stays listed until init has collected it."""
    end = time.monotonic() + 5
    while time.monotonic() < end:
        try:
            os.killpg(group, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_an_uploads_limit_grows_with_its_size():
    assert limits.upload(0) == 120 and limits.upload(500_000_000) - limits.upload(0) == pytest.approx(500_000_000 / limits.SLOWEST_UPLOAD)
    assert limits.upload(500_000_000) > 2 * 3600


@pytest.mark.parametrize("start", [
    lambda argv: run_module.stream(argv, timeout=1.0),
    lambda argv: run_module.run_stream(argv, lambda line: None, timeout=1.0),
], ids=["stream", "run_stream"])
def test_a_streamed_command_past_its_limit_is_stopped_with_its_whole_group(start, monkeypatch, capfd, tmp_path):
    # arrange: no terminal, as in CI, so the child has a group of its own
    monkeypatch.setattr(run_module, "_own_group", lambda terminal: True)
    mark = tmp_path / "pids"
    ended: list = []

    # act: in a thread, because without the limit it never ends
    working = threading.Thread(target=lambda: ended.append(start(["sh", "-c", f"echo $$ > {mark}; {_TRICKLES}"])), daemon=True)
    working.start()
    working.join(12)

    # assert: the group is gone, the one started in the background too
    assert ended and ended[0] != 0
    assert _gone(int(mark.read_text()))
    assert "within 1 s and was stopped" in capfd.readouterr().err


def test_an_oras_push_gets_the_limit_of_its_size_and_a_stopped_one_says_what_to_do(monkeypatch, tmp_path):
    # arrange
    (tmp_path / "f").write_bytes(bytes(1_000_000))
    given: list = []
    monkeypatch.setattr(githubpackages, "require_oras", lambda: None)
    ended = [run_module.Result(rc=-9, out="", err="", timed_out=True)] * 2
    monkeypatch.setattr(run_module, "run", lambda argv, **kwargs: given.append((kwargs["timeout"], kwargs["capture"])) or ended.pop())

    # act
    for push in (lambda: githubpackages.push("r/o:1", str(tmp_path / "f"), "t"), lambda: githubpackages.push_files("r/o:1", tmp_path, "t")):
        with pytest.raises(githubpackages.PackageError, match="oras push r/o:1 was stopped.*Run it again") as stopped:
            push()
        assert "write:packages" not in str(stopped.value)

    # assert
    assert given == [(limits.upload(1_000_000), False)] * 2


def test_an_oras_push_that_a_signal_ended_before_its_limit_is_a_failure_and_not_a_stop(monkeypatch, tmp_path):
    # arrange: the kernel's out-of-memory kill, for one
    (tmp_path / "f").write_bytes(b"f")
    monkeypatch.setattr(githubpackages, "require_oras", lambda: None)
    monkeypatch.setattr(run_module, "run", lambda argv, **kwargs: run_module.Result(rc=-9, out="", err=""))

    # act, assert
    with pytest.raises(githubpackages.PackageError, match=r"oras push r/o:1 failed \(rc=-9\)"):
        githubpackages.push("r/o:1", str(tmp_path / "f"), "t")


def test_a_command_that_ended_in_time_is_not_stopped_because_its_reader_is_slow(capfd):
    # arrange: ends within the limit with 40 lines, one read each, which take longer to show than the limit and the grace after it
    seen: list = []

    def slow(line: str) -> None:
        time.sleep(0.2)
        seen.append(line)

    # act
    rc = run_module.run_stream(["sh", "-c", "for n in $(seq 40); do echo $n; sleep 0.01; done"], slow, timeout=1.0)

    # assert: all of it is shown, and nothing says it was stopped
    said = "".join(capfd.readouterr())
    assert rc == 0 and seen == [str(n) for n in range(1, 41)] and "stopped" not in said and "had ended" not in said


def test_what_a_command_left_running_on_its_output_ends_at_the_limit_and_the_command_keeps_its_own_word(monkeypatch, capfd, tmp_path):
    # arrange: the command ends at once with 0, and what it started holds the output
    monkeypatch.setattr(run_module, "_own_group", lambda terminal: True)
    monkeypatch.setattr(run_module, "_UNWIND_GRACE", 0.5)
    mark = tmp_path / "pid"
    began = time.monotonic()

    # act
    rc = run_module.run_stream(["sh", "-c", f"echo $$ > {mark}; sleep 30 & exit 0"], lambda line: None, timeout=1.0)

    # assert
    said = " ".join("".join(capfd.readouterr()).split())
    assert rc == 0 and time.monotonic() - began < 6 and _gone(int(mark.read_text()))
    assert "`sh` had ended, and something it started still held its output after 1 s" in said and "was stopped" not in said


@pytest.mark.parametrize("ends, rc", [("exit 0", 0), ("exit 3", 3)])
def test_a_command_that_ended_as_its_limit_ran_out_keeps_its_own_word(monkeypatch, capfd, ends, rc):
    # arrange: the wait gives up in the moment the command ends
    def late(proc, input_text, timeout):
        proc.wait()
        raise subprocess.TimeoutExpired(proc.args, timeout)
    monkeypatch.setattr(run_module, "_communicate", late)

    # act, assert
    assert run_module.stream(["sh", "-c", ends], timeout=1.0) == rc
    assert "stopped" not in capfd.readouterr().err


@pytest.mark.parametrize("start", [
    lambda argv: run_module.stream(argv, timeout=0.5),
    lambda argv: run_module.run_stream(argv, lambda line: None, timeout=0.5),
], ids=["stream", "run_stream"])
def test_a_command_that_was_stopped_never_returns_0(start, monkeypatch, capfd):
    # arrange: it ends with 0 between the look and the kill
    monkeypatch.setattr(run_module, "_kill", lambda proc, group, job: proc.wait())

    # act, assert
    assert start(["sh", "-c", "sleep 1.5"]) != 0
    assert "was stopped" in capfd.readouterr().err


# --- the connections the kernel opens itself check the certificate (si#1446) ----------------------------------


@pytest.mark.parametrize("send", [
    lambda url: maven._put(url, b"jar", "t"),
    lambda url: nuget._put_package(url, b"package", "u", "t")[0],
], ids=["maven", "nuget"])
def test_a_registry_with_a_certificate_nobody_vouches_for_gets_nothing(tmp_path, monkeypatch, send):
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    with selfsigned.serve(tmp_path, 201, b"") as (port, certificate, seen):
        # act
        refused = send(f"https://localhost:{port}/x")
        untrusted = list(seen)
        monkeypatch.setenv("SSL_CERT_FILE", certificate)
        taken = send(f"https://localhost:{port}/x")

    # assert: the same server gets it once its certificate is trusted, so it was the check
    assert (refused, untrusted) == (0, []) and taken == 201 and len(seen) == 1
