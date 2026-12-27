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
VALUES = {"BOX_URL": "http://portainer.invalid", "BOX_ENDPOINT": "1", "SHOP_NAME": "0123", "SHOP_COLOUR": "blue"}
SECRETS = {"BOX_TOKEN": "token-of-the-test", "SHOP_PASSWORD": "password-of-the-test"}

GREET = """import json, os
from simplon.manifest import context
def run():
    ctx = context.current()
    (ctx.work / "said").write_text(json.dumps({"name": os.environ.get("SHOP_NAME"), "place": os.environ.get("SHOP_PLACE"),
        "url": os.environ.get("BOX_URL"), "file": os.path.basename(os.environ.get("DELIVERY_ESTATE_FILE", "")),
        "colour": os.environ.get("SHOP_COLOUR"), "key": os.environ.get("SHOP_KEY"), "text": (ctx.root / "data/greeting.txt").read_text()}))
    return 0
"""


@pytest.fixture
def run(product, tmp_path):     # noqa: F811
    """Install a library and return a function that runs a command line in an estate with the given file."""
    data = document()
    data["cd"]["deploy"]["commands"]["greet"]["env"] = {"pass": ["SHOP_NAME", "SHOP_PLACE", "SHOP_COLOUR", "SHOP_KEY"]}
    data["cd"]["deploy"]["commands"]["again"] = {"depends_on": ["down", "up"], "help": "Remove it and deploy it"}
    folder = product(data, requirements="simplon==0.93.0\n")
    (tmp_path / "deploy/orchestrator/shopcommands/greet.py").write_text(GREET)
    build(commands=["deploy greet", "deploy again"], files=["data"], secret=["SHOP_KEY"],
          describe=[*DESCRIBE, "SHOP_COLOUR the colour of the door", "SHOP_KEY the key of the door"])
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
    done = run("prod deploy --estate home greet", file="devices.yaml", SHOP_PLACE="somewhere", SHOP_KEY="key-of-the-test")
    # assert
    assert done.returncode == 0, done.stdout + done.stderr
    said = json.loads((tmp_path / "work/said").read_text())     # not off the output, where the kernel masks them
    assert said == {"name": "0123", "place": None, "url": None, "file": "devices.yaml", "text": "hello",
                    "colour": "blue", "key": "key-of-the-test"}


def test_everything_that_is_missing_is_named_at_once_before_anything_starts(run):
    # act
    done = run("prod deploy --estate home up", values={"BOX_URL": VALUES["BOX_URL"], "SHOP_NAME": ""},
               BOX_TOKEN="token-of-the-test")
    # assert
    said = done.stdout + done.stderr
    assert done.returncode == 1 and "nothing was started" in said and "Traceback" not in said
    assert "`values:` of estate home: BOX_ENDPOINT, SHOP_NAME" in said and "secret: SHOP_PASSWORD" in said


def test_a_command_that_deploys_nothing_asks_for_the_way_to_the_carrier_only(run):
    # act: it fails at the address that does not exist, and not at a value of the deployment
    done = run("prod monitor --estate home status", values={key: VALUES[key] for key in ("BOX_URL", "BOX_ENDPOINT")},
               BOX_TOKEN="x" * 12)
    # assert
    said = done.stdout + done.stderr
    assert "SHOP_NAME" not in said and "portainer.invalid" in said and "Traceback" not in said


def test_a_command_of_several_starts_none_while_a_value_of_one_is_missing(run):
    # act: `again` runs down first, and down alone would need no SHOP_NAME
    done = run("prod deploy --estate home again", values={key: VALUES[key] for key in ("BOX_URL", "BOX_ENDPOINT")},
               BOX_TOKEN="token-of-the-test")
    # assert
    said = done.stdout + done.stderr
    assert done.returncode == 1 and "nothing was started" in said and "SHOP_NAME" in said and "SHOP_PASSWORD" in said
    assert "portainer.invalid" not in said


def test_a_value_only_a_command_reads_is_asked_for_by_name(run):
    # act
    done = run("prod deploy --estate home greet", values={"SHOP_NAME": "x"})
    # assert: the plain one in the file, the secret one in the environment
    said = done.stdout + done.stderr
    assert done.returncode == 1 and "of estate home: SHOP_COLOUR" in said and "secret: SHOP_KEY" in said


@pytest.mark.parametrize("wrong, said", [
    ("SHOP_PASSWORD: password-of-the-test", "is a secret"), ("SHOP_NAM: x", "reads SHOP_NAM of estate cabin"),
    ("BOX_URL: 'https://admin:password-of-the-test@portainer.example.org'", "login")])
def test_every_estate_of_the_file_is_checked_and_not_only_the_one_named(run, wrong, said):
    # act
    done = run("prod deploy --estate home greet", SHOP_KEY="key-of-the-test",
               text=f"library: {REFERENCE}\nestates:\n  home:\n    values: {json.dumps(VALUES)}\n"
                    f"  cabin:\n    values:\n      {wrong}\n")
    # assert
    out = done.stdout + done.stderr
    assert done.returncode == 1 and said in out and "cabin" in out and "password-of-the-test" not in out


def test_a_portainer_that_is_not_there_is_a_sentence_and_no_traceback(run):
    # act
    downs = [run(f"prod deploy --estate home {word}", values={**VALUES, "BOX_URL": url}, **SECRETS)
             for word in ("down", "up") for url in ("http://portainer.invalid", "portainer.example.org")]
    # assert
    for done in downs[:2]:       # `up` asks the registry first, which is not there either
        out = done.stdout + done.stderr
        assert done.returncode != 0 and "Portainer" in out and "Traceback" not in out and "portainer." in out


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
    run("prod deploy --estate home greet", DELIVERY_LIBRARY_LOGIN=login, SHOP_KEY="key-of-the-test")
    # assert
    held = json.loads((tmp_path / "home/.docker/config.json").read_text())
    assert held == {"auths": {"registry.example.org": {"auth": base64.b64encode(b"reader:pat-of-the-test").decode()}}}


def test_a_helper_that_holds_a_token_instead_of_a_password_is_understood(run, tmp_path):
    # act: docker's own spelling of an identity token
    run("prod deploy --estate home greet", SHOP_KEY="key-of-the-test",
        DELIVERY_LIBRARY_LOGIN=json.dumps({"Username": "<token>", "Secret": "pat-of-the-test"}))
    # assert
    held = json.loads((tmp_path / "home/.docker/config.json").read_text())
    assert held == {"auths": {"registry.example.org": {"identitytoken": "pat-of-the-test"}}}


# --- simplon init --estate ------------------------------------------------------------------------------------


def test_init_writes_the_launcher_and_the_file_once(tmp_path, capsys):
    # act
    first = bootstrap.main(["init", "shop", "--dir", str(tmp_path), "--estate", "ghcr.io/example/shop-commands"])
    written = (tmp_path / "estate.yaml").read_text()
    (tmp_path / "estate.yaml").write_text("library: mine\n")
    again = bootstrap.main(["init", "shop", "--dir", str(tmp_path), "--estate"])
    # assert
    shim = tmp_path / "shop.sh"
    assert written.splitlines()[0] == "library: ghcr.io/example/shop-commands"
    assert "\nestates:" not in written     # the printed example starts with it, and is put below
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
