"""A run from an installed library: `simplon.cli.library`, started as the estate's launcher starts it (si#1149).

A process of its own per run, with a library built by `build:library` and installed read-only. The container, the
registry and the launcher around it are `test_library_e2e.py`'s. AAA throughout.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from simplon.cli import bootstrap
from test_library import DESCRIBE, build, document, product     # noqa: F401 (`product` is a fixture)

SRC = Path(__file__).resolve().parents[1]
REFERENCE = "localhost:5000/shop-commands:v1.4.0@sha256:" + "a" * 64
VALUES = {"BOX_URL": "http://portainer.invalid", "SHOP_NAME": "0123"}
SECRETS = {"BOX_TOKEN": "token-of-the-test", "SHOP_PASSWORD": "password-of-the-test"}

GREET = """import json, os
from simplon.manifest import context
def run():
    ctx = context.current()
    (ctx.work / "said").write_text(json.dumps({"name": os.environ.get("SHOP_NAME"), "place": os.environ.get("SHOP_PLACE"),
        "url": os.environ.get("BOX_URL"), "file": os.path.basename(os.environ.get("DELIVERY_ESTATE_FILE", "")),
        "text": (ctx.root / "data/greeting.txt").read_text()}))
    return 0
"""


@pytest.fixture
def run(product, tmp_path):     # noqa: F811
    """Install a library and return a function that runs a command line in an estate with the given file."""
    data = document()
    data["cd"]["deploy"]["commands"]["greet"]["env"] = {"pass": ["SHOP_NAME", "SHOP_PLACE"]}
    folder = product(data, requirements="simplon==0.93.0\n")
    (tmp_path / "deploy/orchestrator/shopcommands/greet.py").write_text(GREET)
    build(commands=["deploy greet"], files=["data"])
    site, estate, work = tmp_path / "site", tmp_path / "estate", tmp_path / "work"
    estate.mkdir()
    work.mkdir()
    with zipfile.ZipFile(next(folder.glob("*.whl"))) as wheel:
        wheel.extractall(site)
    for path in site.rglob("*"):
        path.chmod(0o555 if path.is_dir() else 0o444)

    def start(line: str, values: dict | None = None, file: str = "", text: str | None = None, **environ: str):
        body = {"library": REFERENCE, "estates": {"home": {"values": VALUES if values is None else values}}}
        if file:
            body["estates"]["home"]["file"] = file
            (estate / file).write_text("x")
        (estate / "estate.yaml").write_text(json.dumps(body) if text is None else text)
        return subprocess.run(
            [sys.executable, "-m", "simplon.cli.library", *line.split()], cwd=work, capture_output=True, text=True,
            timeout=120, env={"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home"), "NO_COLOR": "1",
                              "COLUMNS": "200", "PYTHONPATH": f"{site}:{SRC}", "DELIVERY_ROUTE": "inside",
                              "DELIVERY_LIBRARY": REFERENCE, "DELIVERY_LIBRARY_ESTATES": str(estate),
                              "DELIVERY_WORK_ROOT": str(work), **environ})
    yield start
    for path in [site, *site.rglob("*")]:
        if path.is_dir():
            path.chmod(0o755)


def test_a_command_reads_the_values_of_the_estate_it_names(run, tmp_path):
    # act: a value set on the machine and not in the file is not the estate's
    done = run("prod deploy --estate home greet", file="devices.yaml", SHOP_PLACE="somewhere")
    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    said = json.loads((tmp_path / "work/said").read_text())     # not off the output, where the kernel masks them
    assert said == {"name": "0123", "place": None, "url": None, "file": "devices.yaml", "text": "hello"}


def test_everything_that_is_missing_is_named_at_once_before_anything_starts(run):
    # act
    done = run("prod deploy --estate home up", values={"BOX_URL": VALUES["BOX_URL"], "SHOP_NAME": ""},
               BOX_TOKEN="token-of-the-test")
    # assert
    said = done.stdout + done.stderr
    assert done.returncode == 1 and "nothing was started" in said and "Traceback" not in said
    assert "`values:` of estate home: SHOP_NAME" in said and "secret: SHOP_PASSWORD" in said


def test_a_command_that_deploys_nothing_asks_for_the_way_to_the_carrier_only(run):
    # act: it fails at the address that does not exist, and not at a value of the deployment
    done = run("prod monitor --estate home status", values={"BOX_URL": VALUES["BOX_URL"]}, BOX_TOKEN="x" * 12)
    # assert
    said = done.stdout + done.stderr
    assert "SHOP_NAME" not in said and "portainer.invalid" in said and "Traceback" not in said


@pytest.mark.parametrize("line, call, said", [
    ("prod deploy --estate home up", {"values": {**VALUES, **SECRETS}}, "is a secret"),
    ("prod deploy --estate home up", {"values": {**VALUES, "SHOP_NAM": "x"}}, "nothing in this library reads SHOP_NAM"),
    ("prod deploy up", {}, "which estate?"),
    ("prod deploy --estate cabin up", {}, "home"),
    ("prod deploy --estate home up", {"text": f"library: {REFERENCE}\nestates: {{}}\n"}, "estate example"),
    ("prod deploy --estate home up --version v1.5.0", SECRETS, "use v1.5.0"),
    ("uat deploy --estate home up", SECRETS, "uat"),
    ("build image", {}, "needs the source"),
    ("test all", {}, "needs the source")])
def test_what_cannot_be_meant_is_refused_without_a_traceback(run, line, call, said):
    # act
    done = run(line, **call)
    # assert
    out = done.stdout + done.stderr
    assert done.returncode != 0 and said in out and "Traceback" not in out
    assert not [value for value in SECRETS.values() if value in out]


def test_the_help_offers_what_a_library_can_do(run):
    # act
    done = run("help", text="library: x\n")
    # assert
    assert done.returncode == 0 and "deploy" in done.stdout and "monitor" in done.stdout
    assert "support" not in done.stdout and "release" not in done.stdout


def test_the_example_can_be_filled_in_and_holds_no_value(run):
    # act: it needs no estate, since it is what the first one is written from
    done = run("estate example", text="")
    # assert
    assert done.returncode == 0 and "      SHOP_NAME:\n" in done.stdout and DESCRIBE[0].split(" ", 1)[1] in done.stdout
    assert "#   SHOP_PASSWORD:" in done.stdout and "SHOP_PLACE" in done.stdout


@pytest.mark.parametrize("login", [
    base64.b64encode(b"reader:pat-of-the-test").decode(),
    json.dumps({"ServerURL": "registry.example.org", "Username": "reader", "Secret": "pat-of-the-test"})])
def test_the_login_is_left_where_docker_and_oras_look_for_it(run, tmp_path, login):
    # act
    run("prod deploy --estate home greet", DELIVERY_LIBRARY_LOGIN=login)
    # assert
    held = json.loads((tmp_path / "home/.docker/config.json").read_text())
    assert held == {"auths": {"registry.example.org": {"auth": base64.b64encode(b"reader:pat-of-the-test").decode()}}}


# --- simplon init --estate ------------------------------------------------------------------------------------


def test_init_writes_the_launcher_and_the_file_once(tmp_path, capsys):
    # act
    first = bootstrap.main(["init", "shop", "--dir", str(tmp_path), "--estate", "ghcr.io/example/shop-commands"])
    (tmp_path / "estate.yaml").write_text("library: mine\n")
    again = bootstrap.main(["init", "shop", "--dir", str(tmp_path), "--estate"])
    # assert
    shim = tmp_path / "shop.sh"
    assert (first, again) == (0, 0) and (tmp_path / "estate.yaml").read_text() == "library: mine\n"
    assert os.access(shim, os.X_OK) and "{{" not in shim.read_text().replace("{{range", "")
    assert subprocess.run(["bash", "-n", str(shim)], timeout=30).returncode == 0


@pytest.mark.parametrize("args, said", [
    (["shop", "--estate"], "--estate <registry>/<repository>"),
    (["shop", "--estate", "ghcr.io/x/y:v1"], "without a version"),
    (["Shop!", "--estate", "ghcr.io/x/y"], "Shop!")])
def test_init_refuses_what_it_cannot_write(tmp_path, capsys, args, said):
    # act
    rc = bootstrap.main(["init", *args, "--dir", str(tmp_path)])
    # assert
    assert rc == 2 and said in capsys.readouterr().err
    assert not list(tmp_path.iterdir())
