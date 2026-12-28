"""si#1335: `deploy:carrier` and `deploy:up` through the real renderer - which phases, what a red one says, and that
the API token `deploy:carrier` shows once reaches the terminal and no log.

`docker` is a stand-in on PATH that answers as the pinned images do, so the kernel's own `run` starts a real child.
Not measured here: the play's output from a real ansible. The stand-in writes the default callback's form.
"""
from __future__ import annotations

import pytest

pytest.importorskip("textual")

from simplon.adapters import portainer  # noqa: E402
from simplon.kernel import steps  # noqa: E402
from simplon.kernel.steps import TaskRefused  # noqa: E402
from simplon.manifest import environments  # noqa: E402
from simplon.tasks import carrier, deploy, dockercontainer  # noqa: E402

from test_dockercontainer import _BUILT, _env, docker_host  # noqa: E402,F401
from test_orchestrator_phases import _log, _states, product, terminal  # noqa: E402,F401
from test_tasks_carrier import CARRIER, KEY, MACHINE  # noqa: E402
from simplon.manifest import context


@pytest.fixture(autouse=True)
def _a_product_to_record(tmp_path, monkeypatch):
    """`up` writes the record of what runs (si#1015), so there is a product with a manifest it can read."""
    (tmp_path / "demo.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("demo", tmp_path, tmp_path / "demo.yaml"))

TOKEN = "ptr_notarealtoken="

PLAY = f"""
PLAY [Docker and Portainer] ****

TASK [Docker is there] ****
ok: [hausportainer]

TASK [{carrier.SHOW_TASK}] ****
SHOWN

TASK [{carrier.EXISTS_TASK}] ****
skipping: [hausportainer]

PLAY RECAP ****
hausportainer : ok=9 changed=3
"""
MINTED = f"""ok: [hausportainer] => {{
    "msg": [
        "PORTAINER_TOKEN={TOKEN}",
        "Shown ONCE"
    ]
}}"""


@pytest.fixture
def lab(monkeypatch, tmp_path, product):  # noqa: F811
    """A carrier whose Proxmox answers and whose docker is a script; `pulumi_rc` and `play` are what it says."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    says = {"pulumi_rc": 0, "play": PLAY.replace("SHOWN", MINTED)}

    def write() -> None:
        (tmp_path / "play.txt").write_text(says["play"], encoding="utf-8")
        docker = bin_dir / "docker"
        docker.write_text(f"""#!/bin/sh
echo "$*" >> {tmp_path}/docker.calls
case "$*" in
  *ansible-playbook*) cat {tmp_path}/play.txt;;
  *) echo "pulumi speaking"; echo "pulumi on stderr" >&2; exit {says['pulumi_rc']};;
esac
""", encoding="utf-8")
        docker.chmod(0o755)

    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    for name, value in {"PORTAINER_PASSWORD": "a-long-enough-password", carrier.SSH_PRIVATE_KEY_ENV: KEY}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CI", raising=False)
    declared = {"carrier": CARRIER}
    monkeypatch.setattr(carrier, "_carrier_of", lambda document, env: (
        environments.Environment("prod", "portainer", ""), declared["carrier"], declared["carrier"].proxmox))
    monkeypatch.setattr(carrier, "_token", lambda *a: "tok")
    monkeypatch.setattr(carrier, "_address", lambda *a: "10.0.0.9")
    monkeypatch.setattr(carrier, "directories_on", lambda name: [])
    monkeypatch.setattr(carrier.proxmoxapi, "check_storage", lambda *a, **k: None)
    monkeypatch.setattr(carrier.proxmoxapi, "named", lambda *a, **k: [])
    monkeypatch.setattr(carrier, "_recognise", lambda *a: 0)
    monkeypatch.setattr(carrier, "_provider", lambda: tmp_path / "provider-linux-amd64.tar.gz")
    monkeypatch.setattr("simplon.manifest.context.ProductContext.manifest_data", lambda self: {})
    write()
    return {"says": says, "write": write, "declared": declared, "calls": tmp_path / "docker.calls"}


def _logs(product) -> str:  # noqa: F811
    return "".join(path.read_text(encoding="utf-8") for path in (product / "build" / "logs").iterdir())


# --- deploy:carrier ------------------------------------------------------------------------------------

def test_the_carrier_shows_its_phases(lab, terminal, product):  # noqa: F811
    assert carrier.up() == 0
    assert _states(terminal[0]) == [("storage", "ok"), ("container name", "ok"), ("provider", "ok"), ("machine", "ok"),
                                    ("address", "ok"), ("host key", "ok"), ("docker", "ok")]
    machine = _log(product, "deploy-carrier-machine.log")
    assert "pulumi speaking" in machine and "pulumi on stderr" in machine
    assert "ansible_host=10.0.0.9" in (product / carrier.PROGRAM_DIR / CARRIER.name / "inventory.ini").read_text()


def test_the_api_token_is_shown_on_the_terminal_and_in_no_log(capsys, lab, terminal, product):  # noqa: F811
    assert carrier.up() == 0
    assert "simplon_mint_token=true" in lab["calls"].read_text(), "a person at a terminal gets a token, as before"
    assert f"PORTAINER_TOKEN={TOKEN}" in capsys.readouterr().out
    logs = _logs(product)
    assert TOKEN not in logs and "kept out of this log" in logs
    assert "ok=9 changed=3" in _log(product, "deploy-carrier-docker.log"), "the log goes on after the block"


def test_a_play_that_shows_no_token_keeps_nothing_back(capsys, lab, terminal, product):  # noqa: F811
    lab["says"]["play"] = PLAY.replace("SHOWN", "skipping: [hausportainer]")
    lab["write"]()
    assert carrier.up() == 0
    assert carrier.SHOW_TASK not in capsys.readouterr().out
    assert "kept out of this log" not in _logs(product)


def test_a_play_that_ends_inside_the_block_still_shows_it(capsys, lab, terminal, product):  # noqa: F811
    lab["says"]["play"] = PLAY.split("SHOWN")[0] + MINTED.rsplit("\n", 1)[0]      # cut off, no newline at the end
    lab["write"]()
    assert carrier.up() == 0
    assert TOKEN in capsys.readouterr().out and TOKEN not in _logs(product)


def test_a_heading_in_two_pieces_is_not_missed():
    said, shown = [], []
    kept = carrier._TokenKeptBack(said.append, shown)
    for piece in (f"TASK [{carrier.SHOW_TASK[:9]}", f"{carrier.SHOW_TASK[9:]}] ***\nPORTAINER_TO", f"KEN={TOKEN}\n"):
        kept.write(piece)
    kept.close()
    assert TOKEN in "".join(shown) and TOKEN not in "".join(said)


def test_a_red_pulumi_names_the_machine_and_installs_nothing(capsys, lab, terminal, product):  # noqa: F811
    lab["says"]["pulumi_rc"] = 5
    lab["write"]()
    assert carrier.up() == 5
    assert _states(terminal[0]) == [("storage", "ok"), ("container name", "ok"), ("provider", "ok"), ("machine", "failed"), ("address", "skipped"),
                                    ("host key", "skipped"), ("docker", "skipped")]
    said = capsys.readouterr().out
    assert "why deploy:carrier machine failed (rc 5):" in said and "deploy-carrier-machine.log" in said, said
    assert "the carrier was not created (pulumi exited 5)" in said, said
    assert "ansible-playbook" not in lab["calls"].read_text()


def test_a_carrier_that_is_a_machine_shows_two_phases_and_says_so_after(capsys, lab, terminal):  # noqa: F811
    lab["declared"]["carrier"] = MACHINE
    assert carrier.up() == 0
    assert _states(terminal[0]) == [("storage", "ok"), ("container name", "ok"), ("provider", "ok"), ("machine", "ok")]
    assert "nothing was installed on it" in capsys.readouterr().out


def test_without_the_ui_the_play_writes_to_the_terminal_itself(capfd, lab, terminal, product, monkeypatch):  # noqa: F811
    monkeypatch.setenv(steps.NO_TUI_ENV, "1")
    assert carrier.up() == 0
    out = capfd.readouterr().out
    assert terminal == [] and PLAY.replace("SHOWN", MINTED) in out and "kept out" not in out


# --- deploy:up -----------------------------------------------------------------------------------------

@pytest.fixture
def stack(monkeypatch, product):  # noqa: F811
    """`deploy:up` with Portainer's four conversations replaced; `did` is their order."""
    did: list[str] = []
    target = portainer.PortainerTarget(url="https://portainer.local", token="t", endpoint_id=3, stack_name="app-prod")
    env = environments.Environment(name="prod", backend=portainer.BACKEND, description="", carrier="haus",
                                   stack="app-prod", repository=environments.Repository(
                                       url="github.com/acme/app", ref="main", compose="compose.yml"))
    monkeypatch.setattr(portainer, "_target_for", lambda env: (target, env.repository))
    monkeypatch.setattr(portainer, "_clone_credential", lambda repository, env: None)
    monkeypatch.setattr(portainer, "_built_by_kernel", lambda env: True)
    monkeypatch.setattr(portainer, "check_directories", lambda *a, **k: did.append("directories"))
    monkeypatch.setattr(portainer, "check_registry_access", lambda *a: did.append("registry"))
    monkeypatch.setattr(portainer, "deploy_from_repository", lambda *a, **k: did.append("stack") or "stack redeployed")
    monkeypatch.setattr(portainer, "check_stack_access", lambda *a: did.append("access"))
    monkeypatch.setattr(portainer, "_say_what_ended", lambda *a: None)
    monkeypatch.setattr(portainer, "find_stack", lambda *a: None)
    monkeypatch.setattr(deploy, "_environment", lambda: env)
    monkeypatch.setattr(deploy, "_estate", lambda: None)
    monkeypatch.setattr(deploy.deployment, "declared", lambda: type("S", (), {"application": "server"})())
    monkeypatch.setattr(deploy.deployment, "resolve", lambda *a, **k: deploy.deployment.Version("1.4.0", "1.4.0", False))
    return did


def test_deploy_up_shows_the_portainer_phases(stack, terminal, product):  # noqa: F811
    assert deploy.up("1.4.0") == 0
    assert _states(terminal[0]) == [("registry", "ok"), ("stack", "ok")]
    assert stack == ["registry", "stack", "access"]
    assert "stack redeployed" in _log(product, "deploy-up-stack.log")


def test_a_red_registry_stops_deploy_up_before_the_stack(capsys, stack, terminal, monkeypatch):  # noqa: F811
    def refuse(*_args) -> None:
        raise portainer.PortainerError("no registry entry for ghcr.io")

    monkeypatch.setattr(portainer, "check_registry_access", refuse)
    with pytest.raises(TaskRefused, match="no registry entry"):
        deploy.up("1.4.0")
    assert _states(terminal[0]) == [("registry", "failed"), ("stack", "skipped")] and stack == []
    assert "why deploy:up registry crashed" in capsys.readouterr().out


def test_the_docker_backend_shows_its_phases(docker_host, terminal):  # noqa: F811
    assert dockercontainer.DockerContainerBackend().deploy(_env(), _BUILT) == 0
    assert _states(terminal[0]) == [("image", "ok"), ("container", "ok"), ("health", "ok")]
    assert docker_host.gated[0].budget_s == 120, "the budget the second phase settled reaches the third"


def test_a_refusal_in_a_phase_is_still_a_refusal(docker_host, terminal, monkeypatch):  # noqa: F811
    monkeypatch.setattr(dockercontainer.image, "present_locally", lambda ref: False)
    with pytest.raises(TaskRefused, match="does not hold it"):
        dockercontainer.DockerContainerBackend().deploy(_env(), _BUILT)
    assert _states(terminal[0]) == [("image", "failed"), ("container", "skipped"), ("health", "skipped")]
