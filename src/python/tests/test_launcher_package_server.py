"""What the launchers load before there is a kernel (si#1053, si#1399): get-pip.py, and pip through the network's package
server; and the further import roots of a product.

A REAL HTTP SERVER on this machine stands for Nexus, with the answers 3.99.2 was measured to give before its licence is
accepted (403 and the licence's name). What it cannot show is a Nexus that serves: no test accepts a licence. AAA throughout.
"""
from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

from simplon.adapters import nexusclient, pyvenv
from simplon.cli import bootstrap
from simplon.manifest import layout
from simplon.tasks import launchers

LICENCE = b"You must accept the End User License Agreement (EULA) through the UI"


@contextmanager
def _server(files: "tuple[int, bytes]", lists: "tuple[int, bytes]" = (200, b"<html>")):
    """(address, the paths asked for). `files` answers every path that is no list."""
    asked: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            asked.append(self.path)
            code, body = lists if "/simple/" in self.path else files
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}", asked
    finally:
        httpd.shutdown()
        httpd.server_close()


SHOW = [sys.executable, "-c", "import json,os; print(json.dumps({k: v for k, v in os.environ.items() if k[:4] == 'PIP_'}))"]


def _wrapped(environ: "dict[str, str]", command: "list[str] | None" = None) -> "subprocess.CompletedProcess[str]":
    env = {k: v for k, v in os.environ.items() if not k.startswith("PIP_") and "proxy" not in k.lower()
           and k != nexusclient.VARIABLE}
    return subprocess.run([sys.executable, "-I", "-c", launchers.PIP_INDEX, "democtl", *(command or SHOW)],
                          env={**env, **environ}, capture_output=True, text=True, timeout=60)


# --- pip through the package server -------------------------------------------------------------------------


def test_pip_loads_through_a_server_that_gives_a_file():
    # arrange / act
    with _server((200, b"wheel")) as (url, asked):
        done = _wrapped({nexusclient.VARIABLE: url + "/", "PIP_TRUSTED_HOST": "mine"})

    # assert: the list before the file, since Nexus reads the file's address off it
    assert json.loads(done.stdout) == {"PIP_INDEX_URL": f"{url}/repository/pypi/simple",
                                       "PIP_TRUSTED_HOST": f"mine {url.removeprefix('http://')}"}
    assert asked == ["/repository/pypi/" + nexusclient.LISTS["pypi"], "/repository/pypi/" + nexusclient.PROBES["pypi"]]
    assert done.stderr == ""


@pytest.mark.parametrize(("files", "why"), [((403, LICENCE), "nobody has accepted its licence"),
                                            ((404, b""), "HTTP Error 404")])
def test_a_server_that_gives_no_file_is_said_once_and_pip_runs_as_before(files, why):
    # arrange / act
    with _server(files) as (url, _):
        done = _wrapped({nexusclient.VARIABLE: url})

    # assert
    assert json.loads(done.stdout) == {} and done.returncode == 0
    assert done.stderr.count("\n") == 1
    assert url in done.stderr and why in done.stderr and "pip loads from the internet" in done.stderr


@pytest.mark.parametrize("url", ["http://127.0.0.1:9", "no-address"])
def test_nobody_there_is_said_and_pip_runs_as_before(url):
    # act
    done = _wrapped({nexusclient.VARIABLE: url})

    # assert
    assert json.loads(done.stdout) == {} and done.returncode == 0
    assert url in done.stderr and "Traceback" not in done.stderr


def test_an_index_of_the_callers_own_wins_and_the_server_is_not_asked():
    # arrange / act
    with _server((200, b"wheel")) as (url, asked):
        done = _wrapped({nexusclient.VARIABLE: url, "PIP_INDEX_URL": "https://mine/simple"})

    # assert
    assert json.loads(done.stdout) == {"PIP_INDEX_URL": "https://mine/simple"} and asked == []


def test_without_an_address_nothing_is_said_or_changed():
    # act
    done = _wrapped({})

    # assert
    assert (json.loads(done.stdout), done.stderr) == ({}, "")


def test_the_commands_own_exit_code_comes_back():
    # act / assert: the launcher stops on a red pip
    assert _wrapped({}, [sys.executable, "-c", "raise SystemExit(7)"]).returncode == 7


@pytest.mark.parametrize("files", [(200, b"wheel"), (403, LICENCE)])
def test_the_kernels_own_pip_follows_the_same_rule(files, capsys):
    # arrange
    nexusclient._pip_verdict.cache_clear()

    # act: twice, as two suites of one run do
    with _server(files) as (url, asked):
        mine = [nexusclient.pip_environment({nexusclient.VARIABLE: url}) for _ in range(2)]
        launchers_rule = json.loads(_wrapped({nexusclient.VARIABLE: url}).stdout)

    # assert
    assert mine == [launchers_rule, launchers_rule]
    assert len(asked) == 4, "one check by the kernel for the whole run and one by the launcher"
    assert "".join(capsys.readouterr()).count("pip loads from the internet") == (0 if files[0] == 200 else 1)


def test_a_trusted_host_is_not_named_on_https(monkeypatch):
    # arrange: pip would stop checking the certificate
    nexusclient._pip_verdict.cache_clear()
    monkeypatch.setattr(nexusclient, "check", lambda url, name: nexusclient.judged(200, ""))

    # act
    env = nexusclient.pip_environment({nexusclient.VARIABLE: "https://n"})

    # assert
    assert env == {"PIP_INDEX_URL": "https://n/repository/pypi/simple"}


# --- get-pip.py ------------------------------------------------------------------------------------------------


def _get_pip(tmp_path: Path, body: bytes, sha: str) -> "tuple[subprocess.CompletedProcess[str], Path]":
    to = tmp_path / "get-pip.py"
    with _server((200, body)) as (url, _):
        code = launchers.GET_PIP.replace(pyvenv.GET_PIP_URL, url + "/get-pip.py").replace(pyvenv.GET_PIP_SHA256, sha)
        done = subprocess.run([sys.executable, "-I", "-c", code, "democtl", str(to)], capture_output=True, text=True,
                              env={**os.environ, "no_proxy": "*"}, timeout=60)
    return done, to


def test_get_pip_with_the_pinned_sum_is_written(tmp_path):
    # act: the sum of b"x"
    done, to = _get_pip(tmp_path, b"x", "2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881")

    # assert
    assert done.returncode == 0 and to.read_bytes() == b"x"


def test_get_pip_with_another_sum_is_named_and_never_reaches_the_disk(tmp_path):
    # act
    done, to = _get_pip(tmp_path, b"y", pyvenv.GET_PIP_SHA256)

    # assert
    assert done.returncode == 1 and not to.exists()
    assert "it was not run" in done.stderr and pyvenv.GET_PIP_SHA256 in done.stderr


def test_no_launcher_loads_a_script_from_a_moving_address():
    # act / assert
    for text in _launchers():
        assert "bootstrap.pypa.io" not in text
    assert pyvenv.GET_PIP_URL in _launchers()[0] and pyvenv.GET_PIP_SHA256 in _launchers()[0]


# --- both launchers ---------------------------------------------------------------------------------------------


def _launchers(roots: "tuple[str, ...]" = ()) -> "list[str]":
    return [launchers._render_launcher("democtl", name, "deploy/orchestrator", python_roots=roots)
            for name in ("launch.sh.j2", "launch.cmd.j2")]


@pytest.mark.parametrize("code", [launchers.PIP_INDEX, launchers.GET_PIP])
def test_a_one_line_program_survives_both_shells(code):
    # act / assert: what bash and cmd.exe would read inside double quotes
    assert not set(code) & set('$`"\\!%^&|<>\n')


def test_every_pip_of_the_launchers_goes_through_the_rule():
    # act: the code of both launchers, continued lines joined
    lines = [line for text in _launchers() for line in text.replace("\\\n", " ").splitlines()
             if not line.lstrip().startswith(("#", "rem "))]
    pips = [line for line in lines if " install " in line and "pip" in line.lower() and "apt" not in line
            and "printf" not in line]

    # assert: venv and container, sh and cmd
    assert len(pips) == 4
    assert all(launchers.PIP_INDEX in line for line in pips)


def test_the_further_roots_stand_after_the_orchestrators_own_on_both_routes():
    # act
    shell, batch = _launchers(("deploy/lab/src", "tools/py"))

    # assert
    assert 'export PYTHONPATH="$LAUNCH_ORCH_DIR:$ROOT/deploy/lab/src:$ROOT/tools/py${PYTHONPATH:+:$PYTHONPATH}"' in shell
    assert '"PYTHONPATH=$ORCH_IN_SRC:/src/deploy/lab/src:/src/tools/py"' in shell
    assert ('set "PYTHONPATH=%LAUNCH_ORCH_DIR%;%LAUNCH_ROOT%\\deploy\\lab\\src;%LAUNCH_ROOT%\\tools\\py;%PYTHONPATH%"'
            in batch)
    assert '-e "PYTHONPATH=%ORCH_IN_SRC%:/src/deploy/lab/src:/src/tools/py""' in batch


def _product(tmp_path: Path, roots: object) -> Path:
    bootstrap.write("democtl", tmp_path)
    manifest = tmp_path / "democtl.yaml"
    data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    data.setdefault("layout", {})["python_roots"] = roots
    manifest.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return tmp_path


def test_the_roots_are_read_off_the_manifest(tmp_path):
    # arrange
    (tmp_path / "deploy/lab").mkdir(parents=True)
    root = _product(tmp_path, ["deploy/lab"])

    # act
    rendered = launchers.launcher_bytes("democtl", root, launchers.launcher_orch_dir("democtl", root, None))

    # assert
    assert b":$ROOT/deploy/lab" in rendered["democtl.sh"] and b"%LAUNCH_ROOT%\\deploy\\lab" in rendered["democtl.cmd"]


def test_a_root_that_is_not_there_is_refused_because_python_says_nothing(tmp_path):
    # arrange
    root = _product(tmp_path, ["deploy/gone"])

    # act / assert
    with pytest.raises(ValueError, match="names deploy/gone, and there is no such directory"):
        launchers.launcher_bytes("democtl", root, launchers.launcher_orch_dir("democtl", root, None))


@pytest.mark.parametrize(("roots", "said"), [("deploy/lab", "must be a list"), (["../x"], "is not a directory name"),
                                             (["/x"], "it must be relative"), (["a$b"], "cannot stand in a launcher"),
                                             (["a;b"], "cannot stand in a launcher"), ([None], "is empty")])
def test_a_root_a_launcher_cannot_carry_is_refused(roots, said):
    # act / assert
    with pytest.raises(ValueError, match=said):
        layout.declared({"layout": {"python_roots": roots}})


# --- the batch file that rewrites itself (si#974) ------------------------------------------------------------------


def test_cmd_reads_nothing_after_the_kernel_returns():
    """`support launchers` rewrites the batch file cmd.exe is reading, so the call and the end are one line."""
    # act
    lines = _launchers()[1].splitlines()
    calls = [line for line in lines if "%LAUNCH_MODULE% %*" in line]

    # assert
    assert len(calls) == 3 and all(line.endswith("%LAUNCH_MODULE% %* & exit /b") for line in calls)
    assert not [line for line in lines if "exit /b %ERRORLEVEL%" in line and not line.startswith("rem")]
