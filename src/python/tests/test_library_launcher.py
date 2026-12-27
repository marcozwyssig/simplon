"""The launcher of an estate against a docker that writes down what it was asked (si#1149).

LIMITS: the docker here is a script. It runs the python the launcher hands the image on this machine and only records the
last call, so it says what the launcher passes on and not that a container starts: `test_library_e2e.py` does. AAA.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys

import pytest

from simplon.tasks import launchers

DIGEST = "a" * 64
DOCKER = f"""#!/bin/sh
case "$*" in
  *"--network none"*) while [ "$1" != python ]; do shift; done; shift; exec {sys.executable} "$@" ;;
  *) printf '%s\\n' "$@" > "$SEEN"; printf 'login=%s\\n' "$DELIVERY_LIBRARY_LOGIN" ;;
esac
"""
HELPER = """#!/bin/sh
read -r host
[ "$host" = ghcr.io ] && echo '{"ServerURL":"ghcr.io","Username":"reader","Secret":"pat"}' || exit 1
"""
AUTH = base64.b64encode(b"reader:pat").decode()


@pytest.fixture
def start(tmp_path):
    """Run the launcher over a library that is in the cache; returns (rc, output, the arguments docker got)."""
    here, home, tools = tmp_path / "estate", tmp_path / "home", tmp_path / "bin"
    held = home / f".cache/simplon/libraries/shop/{DIGEST}"
    for directory in (here, held, tools, home / ".docker"):
        directory.mkdir(parents=True)
    (held / "library.txt").write_text("product=shop\nkernel=0.93.0\nimage=kernel:v0.93.0\nlauncher=1\nregistry=ghcr.io\n"
                                      "secrets=BOX_TOKEN SHOP_PASSWORD\nversion=v1.4.0\n")
    (here / "shop.sh").write_text(launchers.render_estate("shop"))
    for name, text in {"docker": DOCKER, "docker-credential-store": HELPER}.items():
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)

    def run(line: str, config: dict | None = None, library: str = f"r.example/shop:v1.4.0@sha256:{DIGEST}", **environ: str):
        (here / "estate.yaml").write_text(f"library: {library}\n")
        if config is not None:
            (home / ".docker/config.json").write_text(json.dumps(config))
        seen = tmp_path / "seen"
        done = subprocess.run(["bash", str(here / "shop.sh"), *line.split()], capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL,
                              env={"PATH": f"{tools}:{os.environ['PATH']}", "HOME": str(home), "SEEN": str(seen), **environ})
        return done.returncode, done.stdout + done.stderr, seen.read_text().splitlines() if seen.exists() else []
    return run


@pytest.mark.parametrize("config, login", [
    ({"auths": {"ghcr.io": {"auth": AUTH}, "other.example": {"auth": "b3RoZXI6cGF0"}}}, AUTH),
    ({"auths": {"ghcr.io": {}}, "credsStore": "store"}, '{"ServerURL":"ghcr.io","Username":"reader","Secret":"pat"}'),
    ({"credHelpers": {"ghcr.io": "store"}}, '{"ServerURL":"ghcr.io","Username":"reader","Secret":"pat"}'),
    ({"auths": {"other.example": {"auth": "b3RoZXI6cGF0"}}}, ""), (None, "")])
def test_the_one_login_of_the_registry_crosses_and_no_other(start, config, login):
    # act
    rc, said, _ = start("prod deploy up", config)
    # assert
    assert rc == 0 and said == f"login={login}\n"


def test_secrets_cross_by_name_and_only_the_ones_the_library_lists(start):
    # act
    rc, _, args = start("prod deploy --estate home up", BOX_TOKEN="value-one", OTHER_TOKEN="value-two")
    # assert
    assert rc == 0 and args[-5:] == ["prod", "deploy", "--estate", "home", "up"]
    assert "BOX_TOKEN" in args and not {"SHOP_PASSWORD", "OTHER_TOKEN"} & set(args)
    assert not [arg for arg in args if "value-" in arg]
    assert [arg for arg in args if arg.endswith(":/library:ro")] and [arg for arg in args if arg.endswith(":/estates:ro")]


@pytest.mark.parametrize("library, said", [
    ("r.example/shop", "names no version"), ("r.example/shop:v1.4.0", "without its digest"),
    (f"r.example/shop:v1.5.0@sha256:{DIGEST}", "names two versions"), ("", "no line `library: ...`"),
    ("localhost:5000/shop", "names no version of localhost:5000/shop")])
def test_a_file_that_names_no_one_version_starts_nothing(start, library, said):
    # act
    rc, out, args = start("prod deploy up", library=library)
    # assert
    assert rc == 1 and said in out and args == []


def test_every_pinned_oras_a_launcher_can_run_is_in_it():
    # act
    text = launchers.render_estate("shop")
    # assert
    from simplon.adapters import oras
    assert oras.ORAS_VERSION in text and "{{" not in text
    assert all(text.count(sha) for (system, _), sha in oras._SHA256.items() if system != "windows")
