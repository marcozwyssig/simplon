"""What the launchers load before there is a kernel (si#1053, si#1399): get-pip.py, and pip through the network's package
server; and the further import roots of a product.

PIP ASKS THE SERVER OVER HTTPS ONLY. It installs without hashes, so over plain HTTP nothing would check what it runs.

A REAL HTTPS SERVER on this machine, with a certificate of its own that the environment names, stands for Nexus, with the answers 3.99.2 was measured to give before its licence is
accepted (403 and the licence's name). What it cannot show is a Nexus that serves: no test accepts a licence. AAA throughout.
"""
from __future__ import annotations

import http.server
import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import threading
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

from simplon.adapters import nexusclient, pyvenv
from simplon.cli import bootstrap
from simplon.manifest import layout
from simplon.tasks import launchers

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="no openssl to make a certificate with")
LICENCE = b"You must accept the End User License Agreement (EULA) through the UI"


@pytest.fixture(scope="module")
def certificate(tmp_path_factory) -> Path:
    """A certificate for this machine that signs itself, with its key in the same file. For its name and not its number:
    the pip here (its truststore) stops with "check_hostname requires server_hostname" at https on a number."""
    path = tmp_path_factory.mktemp("tls")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost", "-keyout", str(path / "key"), "-out", str(path / "cert")],
                   check=True, capture_output=True)
    (path / "both").write_text((path / "key").read_text() + (path / "cert").read_text(), encoding="utf-8")
    return path / "both"


@contextmanager
def _server(files: "tuple[int, bytes]", certificate: "Path | None" = None, lists: "bytes" = b"<html>"):
    """(address, the paths asked for). `files` answers every path that is no list."""
    asked: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            asked.append(self.path)
            code, body = (200, lists) if "/simple/" in self.path else files
            self.send_response(code)
            self.send_header("Content-Type", "text/html" if "/simple/" in self.path else "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if certificate is not None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate)
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http{'s' if certificate else ''}://localhost:{httpd.server_port}", asked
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


def test_pip_loads_through_a_server_that_gives_a_file(certificate):
    # arrange / act
    with _server((200, b"wheel"), certificate) as (url, asked):
        done = _wrapped({nexusclient.VARIABLE: url + "/", "SSL_CERT_FILE": str(certificate)})

    # assert: the list before the file, since Nexus reads the file's address off it; and the certificates pip trusts are
    # the ones the check trusted
    assert json.loads(done.stdout) == {"PIP_INDEX_URL": f"{url}/repository/pypi/simple", "PIP_CERT": str(certificate)}
    assert asked == ["/repository/pypi/" + nexusclient.LISTS["pypi"], "/repository/pypi/" + nexusclient.PROBES["pypi"]]
    assert done.stderr == ""


def test_a_real_pip_installs_from_it(certificate, tmp_path):
    # arrange: a wheel, and an index that names it
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as wheel:
        wheel.writestr("si1053.py", "HERE = 1\n")
        wheel.writestr("si1053-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: si1053\nVersion: 1.0\n")
        wheel.writestr("si1053-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr("si1053-1.0.dist-info/RECORD", "")
    name = "si1053-1.0-py3-none-any.whl"

    # act
    with _server((200, packed.getvalue()), certificate, f'<a href="/files/{name}">{name}</a>'.encode()) as (url, _):
        done = _wrapped({nexusclient.VARIABLE: url, "SSL_CERT_FILE": str(certificate)},
                        [sys.executable, "-m", "pip", "install", "-q", "--no-cache-dir", "--disable-pip-version-check",
                         "--target", str(tmp_path), "si1053"])

    # assert
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "si1053.py").is_file()


def test_over_http_pip_goes_to_the_internet_and_the_server_is_not_asked():
    # arrange / act
    with _server((200, b"wheel")) as (url, asked):
        done = _wrapped({nexusclient.VARIABLE: url})

    # assert
    assert json.loads(done.stdout) == {} and asked == []
    assert done.stderr.count("\n") == 1 and "needs HTTPS or hashes" in done.stderr


def test_nothing_ever_tells_pip_to_trust_a_host():
    # act / assert
    assert "TRUSTED" not in launchers.PIP_INDEX
    assert not [text for text in _launchers() if "TRUSTED_HOST" in text or "trusted-host" in text]


@pytest.mark.parametrize(("files", "why"), [((403, LICENCE), "nobody has accepted its licence"), ((404, b""), "HTTP 404")])
def test_a_server_that_gives_no_file_is_said_once_and_pip_runs_as_before(certificate, files, why):
    # arrange / act
    with _server(files, certificate) as (url, _):
        done = _wrapped({nexusclient.VARIABLE: url, "SSL_CERT_FILE": str(certificate)})

    # assert
    assert json.loads(done.stdout) == {} and done.returncode == 0
    assert done.stderr.count("\n") == 1
    assert url in done.stderr and why in done.stderr and "pip loads from the internet" in done.stderr


def test_a_certificate_nobody_here_trusts_is_no_server(certificate):
    # arrange / act
    with _server((200, b"wheel"), certificate) as (url, _):
        done = _wrapped({nexusclient.VARIABLE: url})

    # assert
    assert json.loads(done.stdout) == {} and done.returncode == 0
    assert "self-signed certificate" in done.stderr


def test_nobody_there_is_said_and_pip_runs_as_before():
    # act
    done = _wrapped({nexusclient.VARIABLE: "https://127.0.0.1:9"})

    # assert
    assert json.loads(done.stdout) == {} and done.returncode == 0
    assert "https://127.0.0.1:9 gives" in done.stderr and "Connection refused" in done.stderr


BAD = ["http://me:hunter2@nexus:8081", "https://hunter2@nexus", "me:hunter2@nexus:8081", "nexus/hunter2",
       "ftp://nexus/hunter2", "https://nexus:hunter2/", "https://"]


@pytest.mark.parametrize("address", BAD)
def test_an_address_with_a_login_or_that_is_none_is_refused_and_not_shown(address, monkeypatch):
    # arrange
    monkeypatch.setenv(nexusclient.VARIABLE, address)

    # act
    done = _wrapped({nexusclient.VARIABLE: address})
    with pytest.raises(nexusclient.AddressError) as refused:
        nexusclient.address()

    # assert: the run stops before pip, naming the variable
    assert done.returncode == 1 and done.stdout == ""
    for said in (done.stderr, str(refused.value)):
        assert nexusclient.VARIABLE in said and "hunter2" not in said and "Traceback" not in said


@pytest.mark.parametrize(("given", "plain"), [("HTTPS://Nexus.lan:8443/base/", "https://nexus.lan:8443/base"),
                                              ("http://[fd00::1]:8081", "http://[fd00::1]:8081"),
                                              ("https://nexus/?token=hunter2#x", "https://nexus"), (" ", "")])
def test_an_address_is_built_again_from_its_parts(given, plain):
    # act / assert
    assert nexusclient.address({nexusclient.VARIABLE: given}) == plain


def test_an_index_of_the_callers_own_wins_and_the_server_is_not_asked(certificate):
    # arrange / act
    with _server((200, b"wheel"), certificate) as (url, asked):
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


@pytest.mark.parametrize(("files", "tls"), [((200, b"wheel"), True), ((403, LICENCE), True), ((200, b"wheel"), False)])
def test_the_kernels_own_pip_follows_the_same_rule(files, tls, certificate, monkeypatch, capsys):
    # arrange
    nexusclient._pip_verdict.cache_clear()
    for name in [name for name in os.environ if "proxy" in name.lower()]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    monkeypatch.setattr(urllib.request, "_opener", None)  # it keeps the certificates of the first https of this process

    # act: twice, as two suites of one run do
    with _server(files, certificate if tls else None) as (url, asked):
        mine = [nexusclient.pip_environment({nexusclient.VARIABLE: url, "SSL_CERT_FILE": str(certificate)})
                for _ in range(2)]
        launchers_rule = json.loads(_wrapped({nexusclient.VARIABLE: url, "SSL_CERT_FILE": str(certificate)}).stdout)

    # assert: one check by the kernel for the whole run and one by the launcher
    assert mine == [launchers_rule, launchers_rule]
    assert len(asked) == (4 if tls else 0)
    assert "".join(capsys.readouterr()).count("pip loads from the internet") == (0 if mine[0] else 1)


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
