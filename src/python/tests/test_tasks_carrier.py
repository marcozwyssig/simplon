"""`deploy:carrier` - the thing an environment stands on (si#5).

WHAT IS ASSERTED HERE AND WHAT WAS MEASURED ELSEWHERE. The command was driven end to end against a real
Proxmox (PVE 9.2.18, node `pve-2`) on 2026-09-14/15: it created an LXC, installed Docker and brought up
Portainer 2.45.0, and a second run reported `3 unchanged` from Pulumi and `changed=0 skipped=2` from
Ansible. None of that is reproducible in a suite without a hypervisor, so what is held here is the half
that CAN go wrong silently between such runs - the two programs the kernel renders, and the conditions
the decisions rest on.

THE THREE FACTS IN THE RENDERED PROGRAM THAT COST A MEASUREMENT EACH, and every one of them is a line
somebody would "tidy up" without knowing what it bought:

  1. `nesting` AND NOT `keyctl`. Proxmox refuses every feature flag except nesting to an API TOKEN -
     HTTP 403, "only allowed for root@pam", even for a root token made with `--privsep 0`. And Docker
     does not need it: Debian 13, kernel 7.0, `docker run hello-world` green with nesting alone.
  2. `keys` AND NOT `password`. Pulumi encrypts only MARKED values; the provider marks its own
     `apiToken` and `password`, the container resource marks nothing. A password would therefore stand
     in clear text in the state the product commits.
  3. NO COMPOSE in the playbook. Debian 13 carries only `docker-compose` v1 and answers
     `docker compose version` with "'compose' is not a docker command".

AAA throughout.
"""
from __future__ import annotations

import hashlib
import json
import pathlib

import pytest

from simplon.adapters import cachedir, docker, fetch
from simplon.kernel.run import Result
from simplon.model import carrierspec
from simplon.manifest import environments
from simplon.tasks import carrier, proxmoxapi

from conftest import lifecycle_name

def _code(text: str) -> str:
    """`text` with its comment lines removed.

    Both programs EXPLAIN what they do not do - keyctl, compose, `downloads.portainer.io` - so a test
    that searched the whole file would pass just as happily on a program that did those things and
    described them. Stripping the comments is what makes the assertion about the code.
    """
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


#: A private key's SHAPE (si#819): `private_key` checks for the BEGIN line and nothing more. Not a real key.
KEY_BODY = "AAAAprivate-key-material-nobody-should-find"
KEY = f"-----BEGIN OPENSSH PRIVATE KEY-----\n{KEY_BODY}\n-----END OPENSSH PRIVATE KEY-----\n"


CARRIER = carrierspec.Carrier(
    name="hausportainer",
    proxmox=carrierspec.Proxmox(node="pve-2", kind="lxc", endpoint="https://10.0.0.6:8006/",
                                token_from="PROXMOX", insecure=True, template="local:vztmpl/deb.tar.zst",
                                storage="local-zfs", ssh_key="ssh-ed25519 AAAA notarealkey"),
    portainer=carrierspec.Portainer(url_from="PORTAINER", endpoint=1),
)


PROVIDER = pathlib.Path("/kept/provider-linux-amd64.tar.gz")


def test_the_rendered_project_is_the_three_files_pulumi_needs(tmp_path):
    # act
    where = carrier.render(CARRIER, tmp_path)

    # assert
    assert {p.name for p in where.iterdir()} == {"__main__.py", "Pulumi.yaml", "requirements.txt"}
    assert where.is_relative_to(tmp_path / carrier.PROGRAM_DIR), (
        "the program is an OUTPUT and belongs under build/, which every product already ignores - the "
        "STATE is the half that is committed")


def test_every_kind_a_manifest_may_name_is_one_the_program_makes():
    """si#1423: `kind: vm` was accepted, and an LXC was made."""
    makes = {carrierspec.LXC: "proxmox.ContainerLegacy("}

    assert all(makes[kind] in _code(carrier.PROGRAM) for kind in carrierspec.KINDS)


def test_the_program_sets_nesting_and_does_not_set_keyctl():
    """MEASURED, not copied from a runbook. si#5 carried `keyctl=1` as a named precondition from
    2026-09-05; the API refuses it to a token at all, and Docker runs without it."""
    # act: the CODE, with the comments stripped - both words appear in the comment that explains them,
    # and a test that could not tell the two apart would pass on a program that sets keyctl and says so
    code = _code(carrier.PROGRAM)

    # assert
    assert "nesting=True" in code
    assert "keyctl" not in code, (
        "keyctl may appear in the comment that explains why it is absent, never in the resource")


def test_the_program_hands_a_public_key_and_never_a_password():
    """THE CONDITION THE COMMITTED STATE RESTS ON. The container resource marks nothing secret, so a
    password here would sit in clear text in a file the product is asked to commit."""
    # act
    program = carrier.PROGRAM

    # assert
    assert "keys=[os.environ[\"CARRIER_SSH_KEY\"]]" in program
    assert "password" not in program.replace("# ", "").split("user_account=")[1]


def test_a_carrier_that_set_a_password_would_be_refused(monkeypatch):
    """The manifest has no `password:` key, so this cannot be reached from a document today. It is here
    because the field is one line away in the provider, and a carrier growing one would otherwise
    quietly undo the decision that the state may be committed."""
    # arrange
    with_password = CARRIER._replace(proxmox=CARRIER.proxmox)
    monkeypatch.setattr(type(with_password.proxmox), "password", "geheim", raising=False)

    # act / assert
    with pytest.raises(SystemExit):
        carrier.check_no_password(with_password.proxmox)


def test_the_playbook_names_a_pinned_portainer_and_fetches_no_compose_file():
    """The community addon does `curl https://downloads.portainer.io/ce-sts/portainer-compose.yaml` - a
    moving channel - and runs compose. Both are what a pin exists to stop."""
    # act
    playbook = _play()

    # assert
    steps = _code(playbook)
    assert carrier.PORTAINER_IMAGE in steps
    assert "downloads.portainer.io" not in steps
    assert "docker compose" not in steps and "docker-compose" not in steps


@pytest.mark.parametrize("image", [carrier.PULUMI_IMAGE, carrier.ANSIBLE_IMAGE,
                                   carrier.PORTAINER_IMAGE])
def test_every_image_this_command_runs_is_pinned(image):
    """`docker.pinned_image`'s rule one level up: an unpinned toolchain means the same command builds
    something different next month. It applies to the tools as much as to what they install.

    The test ASKS the kernel's gate rather than restating it (si#771). It used to carry its own copy -
    `':' in image` and a tag outside latest/stable/lts/sts - and the two disagreed in both directions:
    the copy refused `stable`, `lts` and `sts`, which the gate accepts, and accepted an empty tag
    (`img:`), a broken digest and a bare `registry.example:5000/img`, which the gate refuses. A rule
    written twice drifts, so there is one, and it is `docker.pinned_image`."""
    # act / assert
    assert docker.pinned_image(image, "simplon.tasks.carrier") == image


# --- the refusal that used to arrive three minutes late ---------------------------------------------

def _storage(name: str, *, content: str, enabled: bool = True, active: bool = True):
    return proxmoxapi.Storage(name=name, content=tuple(content.split(",")),
                              enabled=enabled, active=active)


@pytest.mark.parametrize("storage, why", [
    (_storage("local-zfs", content="rootdir,images"), "serves containers"),
    (_storage("local", content="iso,backup,vztmpl"), "no rootdir"),
    (_storage("local-lvm", content="rootdir,images", enabled=False, active=False), "another node's"),
])
def test_a_storage_serves_containers_only_when_all_three_fields_say_so(storage, why):
    """MEASURED on the real cluster: `/nodes/pve-2/storage` lists `local-lvm` with `enabled: 0,
    active: 0` because it is defined for `pve-1`. A listing that includes what cannot be used is the
    recurring defect wearing an inventory's clothes - the answer cannot tell 'this node has it' from
    'this node knows of it'."""
    # assert
    assert storage.serves_containers is (why == "serves containers")


# --- the two gaps that left a carrier unusable (si#5, measured 2026-09-15) --------------------------

def _play() -> str:
    return carrier.PLAYBOOK.format(image=carrier.PORTAINER_IMAGE, port=carrier.PORTAINER_PORT,
                                   password="not-a-real-password", vars_file=carrier.VARS_FILE)


def test_portainer_is_started_already_initialised():
    """THE FIVE-MINUTE TRAP. A Portainer with no admin account locks itself - *"the Portainer instance
    timed out for security purposes"* - and `/api/users/admin/init` then answers 403 because 2.45 wants
    a setup token it prints into its own log. Measured: with the password file, `/api/users/admin/check`
    answers 204 from the first second."""
    # act
    steps = _code(_play())

    # assert
    assert "--admin-password-file" in steps
    assert "/run/secrets/adminpw" in steps


def test_a_portainer_that_was_started_without_it_is_replaced():
    """A play that acted only on a MISSING container would leave every carrier built before this change
    locked forever. That is the difference between converging and merely doing nothing twice - and it
    was driven: the trap was recreated by hand, the command took the instance down and rebuilt it."""
    # act
    steps = _code(_play())

    # assert
    assert "docker rm -f portainer" in steps
    assert steps.count('"admin-password-file" not in container_present.stdout') == 2, (
        "both the removal and the creation have to test it, or one of the two runs on its own")


def test_the_local_docker_environment_is_created():
    """A fresh Portainer manages NOTHING - `GET /api/endpoints` comes back empty while the carrier
    declares `endpoint: 1`. Without this, that number is a promise nobody keeps."""
    # act
    steps = _code(_play())

    # assert
    assert "EndpointCreationType" in steps
    assert "endpoints.json | length == 0" in steps, (
        "creating it unconditionally would add a second environment on every run")


def test_the_playbook_uses_no_go_template():
    """`{{ ... }}` is a Go template AND Jinja, so a `docker --format` string is read by Ansible before
    docker ever sees it. Measured: the play failed to parse at all - *"Values starting with a quote must
    end with the same quote"*. Searching the raw inspect JSON costs nothing and cannot be misread."""
    # act
    steps = _code(_play())

    # assert
    assert "--format" not in steps and "join .Config" not in steps


def test_the_host_may_not_share_the_groups_name():
    """Ansible warns *"Found both group and host with same name: carrier"* and the two then shadow each
    other in ways that surface as a missing variable three tasks later."""
    # arrange
    import inspect as _inspect

    # act
    source = _inspect.getsource(carrier._ansible)

    # assert
    assert "{carrier.name} ansible_host=" in source


@pytest.mark.parametrize("value, why", [("", "not set at all"), ("kurz", "shorter than Portainer takes")])
def test_a_missing_or_short_admin_password_is_refused_before_anything_runs(monkeypatch, value, why):
    """Refusing here beats delivering a carrier whose Portainer nobody can ever log into: Portainer
    refuses to start on a short password, and one that never starts never initialises."""
    # arrange
    monkeypatch.setenv("PORTAINER_PASSWORD", value)

    # act / assert
    with pytest.raises(SystemExit):
        carrier.portainer_password(CARRIER)


def test_the_password_is_read_off_the_same_prefix_the_url_is(monkeypatch):
    """One prefix, the credentials beside it - which is what keeps a carrier from needing a second field
    for every secret it touches."""
    # arrange
    monkeypatch.setenv("PORTAINER_PASSWORD", "long-enough-password")

    # act / assert
    assert carrier.portainer_password(CARRIER) == "long-enough-password"


# --- no secret is written to a file or onto a command line ------------------------------------------

def test_the_rendered_playbook_carries_no_password():
    """THE DEFECT THIS EXISTS FOR, and it was mine. The first version interpolated the admin password
    into the playbook, which the kernel then wrote into `build/carrier/<name>/carrier.yml` at mode
    0644 - world-readable on the operator's machine, and the exact thing `credentials.py` exists to
    prevent, committed by the code that cites it.

    The play reads the value with `lookup('env', ...)` now, so the rendered file carries the NAME and
    never the value.
    """
    # arrange
    secret = "a-password-nobody-should-find"

    # act
    rendered = carrier.PLAYBOOK.format(image=carrier.PORTAINER_IMAGE, port=carrier.PORTAINER_PORT,
                                       vars_file=carrier.VARS_FILE)

    # assert
    assert secret not in rendered
    assert "lookup('env', portainer_password_variable)" in rendered, (
        "the play has to NAME the variable, or it reads nothing and Portainer starts uninitialised")
    assert "{password}" not in carrier.PLAYBOOK, (
        "a format field for the value is the defect itself, waiting for a caller to fill it")


def test_no_secret_is_put_on_a_docker_command_line():
    """`credentials.py`'s own rule: argv is world-readable - `/proc/<pid>/cmdline` on Linux, `ps` on
    macOS - and a command line lands in the shell history. `docker run -e NAME` takes the value out of
    this process's environment; `-e NAME=value` writes it where anyone on the host can read it for as
    long as the container runs.

    Read off the SOURCE rather than by running docker, because what is being held is how the argv is
    built, and a test that needed a daemon would not run in this suite at all.
    """
    # arrange
    import inspect as _inspect
    import re

    # arrange: the variables that carry a SECRET, and only those. The first draft of this test flagged
    # every interpolated `-e NAME=value` and therefore flagged the node name, the datastore and the
    # PUBLIC ssh key - configuration, all of it, and none of it a problem on a command line. A rule that
    # reports configuration as a leak is a rule somebody loosens on the day it is inconvenient, and then
    # it no longer catches the real case.
    secret_bearing = {carrier.CARRIER_TOKEN_ENV, carrier.PULUMI_PASSPHRASE_ENV,
                      f"PORTAINER{carrier.PASSWORD_SUFFIX}"}

    # act
    source = _inspect.getsource(carrier._pulumi) + _inspect.getsource(carrier._ansible)
    with_value = {name for name in re.findall(r'"-e",\s*f?"([A-Z_]+)=', source)}

    # assert
    leaked = sorted(secret_bearing & with_value)
    assert leaked == [], (
        f"these put a secret's VALUE on the command line: {leaked}. Set it in os.environ and pass the "
        f"bare name, which is what `docker run -e NAME` is for")


# --- a carrier that is a machine and nothing else (si#258) ------------------------------------------

MACHINE = carrierspec.Carrier(
    name="lab",
    proxmox=carrierspec.Proxmox(node="pve-2", kind="lxc", endpoint="https://10.0.0.6:8006/",
                                token_from="PROXMOX", insecure=True, template="local:vztmpl/deb.tar.zst",
                                storage="local-zfs", ssh_key="ssh-ed25519 AAAA notarealkey"),
)


def _stub(monkeypatch, tmp_path, carrier_, seen: list) -> None:
    """Everything `up` reaches outside itself, replaced. Nothing here runs Pulumi, Ansible or Proxmox."""
    from simplon.manifest import context

    # si#280: `_carrier_of` hands the MACHINE back beside the carrier, so its refusal of a carrier with
    # no `proxmox:` is a narrowing the type gate can see rather than an assertion further down.
    monkeypatch.setattr(carrier, "_carrier_of",
                        lambda document, env: (environments.Environment("prod", "portainer", ""), carrier_,
                                     carrier_.proxmox))
    monkeypatch.setattr(carrier, "_token", lambda *a, **k: "tok")
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: 0)
    monkeypatch.setattr(carrier, "_provider", lambda: PROVIDER)  # si#1413, tested on its own
    monkeypatch.setattr(carrier, "_address", lambda *a, **k: "10.0.0.9")
    monkeypatch.setattr(carrier, "_recognise", lambda *a, **k: 0)  # si#1410, tested on its own
    monkeypatch.setattr(carrier, "_ansible", lambda *a, **k: seen.append("ansible") or 0)
    monkeypatch.setattr(carrier, "directories_on", lambda name: [])  # si#782, tested on its own
    monkeypatch.setattr(carrier.proxmoxapi, "check_storage", lambda *a, **k: None)
    monkeypatch.setattr(carrier.proxmoxapi, "named", lambda *a, **k: [])
    monkeypatch.setattr(context, "_current",
                        context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    # si#928: `up` fetches the document and hands it to `_carrier_of`, which is stubbed above.
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: {})


def test_a_carrier_with_no_portainer_is_created_and_nothing_is_installed(monkeypatch, tmp_path):
    """THE BRANCH si#258 ASKED FOR. Before it, `_ansible` ran at the end of every `up` regardless of what
    the carrier declared - an apt -> Docker -> Portainer playbook on a machine that may have no apt."""
    # arrange
    seen: list[str] = []
    _stub(monkeypatch, tmp_path, MACHINE, seen)

    # act
    rc = carrier.up("prod")

    # assert
    assert rc == 0
    assert seen == [], "nothing may be configured on a carrier that declares nothing"


def test_a_machine_only_carrier_needs_no_admin_password(monkeypatch, tmp_path):
    """The refusal that guards a Portainer must not reach a carrier that has none: there is no admin
    account to be locked out of, and demanding one would refuse a carrier that works."""
    # arrange
    seen: list[str] = []
    _stub(monkeypatch, tmp_path, MACHINE, seen)
    monkeypatch.delenv("PORTAINER_PASSWORD", raising=False)

    # act / assert - no SystemExit
    assert carrier.up("prod") == 0


def test_a_carrier_that_declares_a_portainer_still_gets_one(monkeypatch, tmp_path):
    """The compatibility half, and the one that would have caught a branch written the wrong way round."""
    # arrange
    seen: list[str] = []
    _stub(monkeypatch, tmp_path, CARRIER, seen)
    monkeypatch.setenv("PORTAINER_PASSWORD", "a-long-enough-password")
    monkeypatch.setenv(carrier.SSH_PRIVATE_KEY_ENV, KEY)

    # act
    rc = carrier.up("prod")

    # assert
    assert rc == 0
    assert seen == ["ansible"], "a declared Portainer is still installed"


# --- si#280: the machine-maker is the one command that needs a machine ---------------------------------


def test_deploy_carrier_refuses_a_portainer_that_was_built_by_somebody_else(monkeypatch, tmp_path):
    """The other half of making `proxmox:` optional, and the reason it costs nothing elsewhere.

    Every command that reaches a carrier goes through `carrier.portainer`; this one is the machine-maker
    and is the single place the absence has to be a refusal. It names the alternative rather than the
    fault, because a reader who lands here is here by accident and not by mistake - they pointed at a
    Portainer that already exists and typed the command that creates one.
    """
    from simplon.manifest import context

    monkeypatch.setattr(carrier.carrierspec, "declared", lambda *a, **k: {
        "theirs": carrier.carrierspec.Carrier(
            name="theirs", proxmox=None,
            portainer=carrier.carrierspec.Portainer(url_from="PORTAINER", endpoint=1))})
    monkeypatch.setattr(carrier.environments, "parse_data", lambda *a, **k: environments.Registry(
        default="prod",
        environments={"prod": environments.Environment("prod", "portainer", "", carrier="theirs")}))
    monkeypatch.setattr(context, "_current",
                        context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(context.ProductContext, "manifest_data", lambda self: {})

    with pytest.raises(SystemExit):
        carrier._carrier_of({}, "prod")


def test_the_backends_are_read_from_a_cd_matrix():
    # arrange
    document = {"cd": {"default": "dev", "environments": {"dev": {"backend": "proxmox"}}}}

    # act / assert
    assert carrier._backends(document) == ("proxmox",)


# --- si#412: both containers are named and labelled; only the play is removed on interrupt ---------------

@pytest.fixture
def _lines(monkeypatch, tmp_path):
    """Every line `_pulumi` / `_ansible` streams, recorded; the product registered so the label has a name."""
    from simplon.manifest import context
    seen: list = []
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))
    monkeypatch.setattr(carrier.run, "stream", lambda argv, **kw: (seen.append(list(argv)), 0)[1])
    monkeypatch.setenv(f"PORTAINER{carrier.PASSWORD_SUFFIX}", "a-long-enough-password")
    return seen


def _interrupted(monkeypatch, seen: list) -> None:
    def stream(argv, **kw):
        seen.append(list(argv))
        raise KeyboardInterrupt
    monkeypatch.setattr(carrier.run, "stream", stream)


def test_the_pulumi_and_the_ansible_containers_are_named_and_labelled(_lines, tmp_path):
    # act
    carrier._pulumi(CARRIER, CARRIER.proxmox, "tok", tmp_path, tmp_path / "state", "h", provider=PROVIDER)
    carrier._ansible(CARRIER, "10.0.0.9", tmp_path, 9443)

    # assert
    assert [bool(lifecycle_name(line, "p")) for line in _lines] == [True, True]


def test_an_interrupted_play_removes_the_container_it_named(_lines, monkeypatch, removals, tmp_path):
    # arrange
    seen: list = []
    _interrupted(monkeypatch, seen)

    # act
    with pytest.raises(KeyboardInterrupt):
        carrier._ansible(CARRIER, "10.0.0.9", tmp_path, 9443)

    # assert
    assert removals == [lifecycle_name(seen[0], "p")]


def test_an_interrupted_pulumi_run_is_left_to_finish_and_its_label_finds_it(_lines, monkeypatch, removals,
                                                                            tmp_path):
    # arrange: the documented exemption - a SIGKILLed `pulumi up` leaves pending operations in the state
    seen: list = []
    _interrupted(monkeypatch, seen)

    # act
    with pytest.raises(KeyboardInterrupt):
        carrier._pulumi(CARRIER, CARRIER.proxmox, "tok", tmp_path, tmp_path / "state", "h", provider=PROVIDER)

    # assert: nothing removed, and the container is still one the label finds
    assert removals == []
    lifecycle_name(seen[0], "p")


def test_pulumi_is_execed_so_the_signal_the_client_forwards_reaches_pulumi_itself(_lines, tmp_path):
    # arrange: si#416. `--init` hands a forwarded signal to its direct child only, and measured on
    # 2026-10-14 pulumi 3.262 takes ONE SIGINT or SIGTERM as a clean cancel - in-flight operations finish,
    # "update canceled" - and a second as "terminating", the resource left "(interrupted)". So the shell in
    # front must not be the child that receives it. The image's bash 5.2 happens to exec the last command
    # of an `&&` list by itself; the `exec` says so rather than leaning on that
    # act
    carrier._pulumi(CARRIER, CARRIER.proxmox, "tok", tmp_path, tmp_path / "state", "h", provider=PROVIDER)

    # assert
    script = _lines[0][-1]
    assert _lines[0][-3:-1] == ["bash", "-c"]
    assert script.endswith("&& exec pulumi up --yes --non-interactive"), script


# --- the API token `deploy up` reads (si#784) --------------------------------------------------------
#
# The API shape is Portainer CE 2.45.0's own source, read at the tag: `POST /api/users/{id}/tokens`
# takes a JWT and never an API key (api/http/handler/users/user_create_access_token.go), wants the
# user's password beside the description, and answers `rawAPIKey` once; `GET` on the same path lists the
# user's keys with the digest blanked (user_get_access_tokens.go); `GenerateApiKey` keeps only a SHA-256
# of the raw key and refuses no duplicate description (api/apikey/service.go). The play was driven
# against a real portainer-ce:2.45.0 container on 2026-11-20; see the PR for that run.

def _tasks() -> list[dict]:
    import yaml
    return yaml.safe_load(carrier.playbook(CARRIER))[0]["tasks"]


def _token_tasks() -> list[dict]:
    tasks = _tasks()
    names = [task["name"] for task in tasks]
    return tasks[names.index(carrier.TOKEN_FIRST_TASK):]


def _task(name: str) -> dict:
    return next(task for task in _token_tasks() if task["name"] == name)


def test_the_token_is_minted_after_the_admin_has_logged_in():
    # arrange
    names = [task["name"] for task in _tasks()]

    # act
    mint = _task(carrier.MINT_TASK)["ansible.builtin.uri"]

    # assert
    assert names.index("Log in as the admin") < names.index(carrier.TOKEN_FIRST_TASK)
    assert mint["method"] == "POST" and str(mint["url"]).endswith("/tokens"), mint


def test_a_token_is_minted_only_when_none_with_its_description_exists():
    """A SECOND RUN MAY NOT MINT A SECOND TOKEN SILENTLY. Portainer refuses no duplicate description, so
    a play that minted on every run would leave one more live credential behind it per run."""
    # act
    when = str(_task(carrier.MINT_TASK).get("when", ""))

    # assert
    assert when.startswith("existing | length == 0 and "), when
    assert carrier.TOKEN_DESCRIPTION in carrier.playbook(CARRIER)


#: What a task holds when it sees a secret: the admin JWT, the admin password, the raw API key.
SECRETS = ("auth.json.jwt", "portainer_password", "rawAPIKey")


def test_every_task_that_sees_a_secret_logs_nothing_but_the_one_that_shows_the_token():
    """THE TOKEN IS SHOWN ONCE, by one task, and every other task in the WHOLE play that sees the JWT, the
    password or the raw key runs with `no_log` - the pre-existing endpoint tasks included, which sent the
    JWT in a header with nothing hiding it. The display task is the exception and the only one.

    THE PASSWORD CHECK (si#820) IS NOT AN EXCEPTION, and it is excluded by what it does rather than by
    name: it reads the password's LENGTH in `when:`, which Ansible does not print, and its message names
    the variable. Under `no_log` that message would be hidden, and a stop that does not say why is the
    decoration CLAUDE.md names. `test_the_portainer_play_stops_when_the_password_it_reads_is_empty` holds
    that it prints no value."""
    # act
    seeing = [task for task in _tasks() if any(s in str(task) for s in SECRETS)
              and task["name"] != carrier.PASSWORD_CHECK_TASK]
    loud = [task["name"] for task in seeing if not task.get("no_log")]

    # assert
    assert {"Which Docker environments does it manage?", "The local one exists"} <= {
        task["name"] for task in seeing}, "the tasks that see a secret were not found"
    assert loud == [carrier.SHOW_TASK]


def test_a_hidden_api_call_still_says_why_it_failed():
    """`no_log` HIDES A FAILURE'S OWN WORDS with the secret, so every hidden API call is told not to fail
    on its own (`failed_when: false`) and the task after it fails instead, naming the status, the
    module's message and Portainer's - none of which carries the header or the body that was sent. The
    pattern si#781 used for the runner's registration token."""
    # arrange
    tasks = _tasks()

    # act
    hidden = [(i, task) for i, task in enumerate(tasks)
              if "ansible.builtin.uri" in task and task.get("no_log")]

    # assert
    assert len(hidden) >= 5, [task["name"] for _, task in hidden]
    for i, task in hidden:
        assert task.get("failed_when") is False, task["name"]
        said = tasks[i + 1]
        assert "ansible.builtin.fail" in said, f"nothing after {task['name']!r} says why it failed"
        message = str(said["ansible.builtin.fail"]["msg"])
        assert f"{task['register']}.status" in message and f"{task['register']}.msg" in message, message
        assert not any(s in message for s in SECRETS), message
        assert not said.get("no_log"), said["name"]


def test_the_token_is_shown_under_the_variable_deploy_up_reads():
    """`url_from: PORTAINER` means `deploy up` reads PORTAINER_TOKEN - held against the adapter that
    reads it rather than against a string typed twice."""
    # arrange
    from simplon.adapters import portainer
    shown = _task(carrier.SHOW_TASK)["ansible.builtin.debug"]["msg"][0]
    assert shown.split("=", 1)[0] == "{{ portainer_token_variable }}", (
        "the name is read from the !unsafe vars file, never spliced into the play (si#815)")
    variable = carrier.manifest_values(CARRIER)["portainer_token_variable"]
    environ = {"PORTAINER_URL": "https://10.0.0.9:9443", variable: "ptr_x"}

    env = environments.Environment("prod", portainer.BACKEND, "", carrier=CARRIER.name)

    # act
    target = portainer.PortainerTarget.from_carrier(CARRIER, "s", environ=environ)
    forwarded = portainer.variables_read(env, {CARRIER.name: CARRIER}, deploying=True)

    # assert
    assert target.token == "ptr_x", variable
    assert variable in forwarded, f"si#810's launcher would not forward {variable} to `deploy up`"


def test_a_second_run_says_a_token_exists_and_how_to_replace_it():
    # act
    said = _task(carrier.EXISTS_TASK)
    message = str(said["ansible.builtin.debug"]["msg"])

    # assert
    assert said.get("when") == "existing | length > 0"
    assert "DELETE" in message and "/tokens/" in message
    assert "minted.json" not in message


def test_the_ansible_run_renders_the_token_tasks(_lines, tmp_path):
    # act
    carrier._ansible(CARRIER, "10.0.0.9", tmp_path, 9443)

    # assert
    assert carrier.MINT_TASK in (tmp_path / "carrier.yml").read_text(encoding="utf-8")


# --- no token is minted into a log (si#784, owner decision on #804) ----------------------------------
#
# The raw key is shown on stdout, so a run whose stdout is not a person's terminal - CI, a pipe, a
# captured step - would put it into a log. Such a run mints nothing and says how to mint it. The KERNEL
# decides, because only it can see its own stdout: the play runs in `docker run` without `-t`, where
# every run looks non-interactive.

class _Tty:
    def __init__(self, tty: bool) -> None:
        self.tty = tty

    def isatty(self) -> bool:
        return self.tty

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        pass


@pytest.mark.parametrize("ci, tty, mint", [
    ("", True, True),
    ("true", True, False),
    ("", False, False),
    ("1", False, False),
])
def test_only_a_run_on_a_terminal_outside_ci_mints(monkeypatch, ci, tty, mint):
    # arrange
    monkeypatch.setenv("CI", ci)
    monkeypatch.setattr(carrier.sys, "stdout", _Tty(tty))

    # act / assert
    assert carrier.interactive() is mint


@pytest.mark.parametrize("tty, value", [(True, "true"), (False, "false")])
def test_the_kernels_decision_reaches_the_play(_lines, monkeypatch, tmp_path, tty, value):
    # arrange
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(carrier.sys, "stdout", _Tty(tty))

    # act
    carrier._ansible(CARRIER, "10.0.0.9", tmp_path, 9443)

    # assert
    argv = _lines[0]
    assert argv[argv.index(f"{carrier.MINT_VAR}={value}") - 1] == "-e", argv


def test_a_run_that_may_not_mint_says_so_and_names_the_command_that_does():
    # arrange
    flag = f"{carrier.MINT_VAR} | default(false) | bool"

    # act
    said = _task(carrier.NOT_INTERACTIVE_TASK)
    message = str(said["ansible.builtin.debug"]["msg"])

    # assert
    assert flag in str(_task(carrier.MINT_TASK)["when"])
    assert said["when"] == f"existing | length == 0 and not ({flag})"
    assert "deploy carrier" in message and "terminal" in message
    assert not any(s in message for s in SECRETS)


# --- si#781: the runner half - a pinned, registered self-hosted actions runner ----------------------

RUNNER = carrierspec.Carrier(
    name="cockpit-runner",
    proxmox=MACHINE.proxmox,
    runner=carrierspec.Runner(repository="marcozwyssig/biz-cockpit", labels=("cockpit-runner", "x64"),
                              token_from="COCKPIT"),
)

#: A value no rendered file and no command line may ever carry.
TOKEN = "AREGISTRATIONTOKEN-nobody-should-find"


def _runner_play() -> dict:
    import yaml

    (play,) = yaml.safe_load(carrier.runner_play(RUNNER))
    return play


def test_a_missing_registration_token_is_a_diagnosis_naming_the_variable(monkeypatch, capsys):
    # arrange
    monkeypatch.delenv("COCKPIT_RUNNER_TOKEN", raising=False)

    # act
    with pytest.raises(SystemExit):
        carrier.runner_token(RUNNER)

    # assert
    message = capsys.readouterr().err
    assert "COCKPIT_RUNNER_TOKEN is not set" in message
    assert "repos/marcozwyssig/biz-cockpit/actions/runners/registration-token" in message, (
        "the diagnosis names the way out: where a registration token comes from")


def test_the_token_is_refused_before_the_machine_is_made(monkeypatch, tmp_path):
    """The check belongs before Pulumi runs: a machine made and then left without its runner is the
    half-done outcome the Portainer password check already prevents for its own half."""
    # arrange
    seen: list[str] = []
    _stub(monkeypatch, tmp_path, RUNNER, seen)
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: seen.append("pulumi") or 0)
    monkeypatch.delenv("COCKPIT_RUNNER_TOKEN", raising=False)

    # act
    with pytest.raises(SystemExit):
        carrier.up("prod")

    # assert
    assert seen == []


def test_a_carrier_that_declares_a_runner_gets_one(monkeypatch, tmp_path):
    # arrange
    seen: list[str] = []
    _stub(monkeypatch, tmp_path, RUNNER, seen)
    monkeypatch.setenv("COCKPIT_RUNNER_TOKEN", TOKEN)
    monkeypatch.setenv(carrier.SSH_PRIVATE_KEY_ENV, KEY)

    # act
    rc = carrier.up("prod")

    # assert
    assert rc == 0
    assert seen == ["ansible"]


def test_the_token_reaches_no_rendered_file_and_no_command_line(_lines, monkeypatch, tmp_path):
    """The acceptance's own words, for the half that can be measured here: the kernel's side of the run.
    Every file `_ansible` renders is read back, and the docker argv with it."""
    # arrange
    monkeypatch.setenv("COCKPIT_RUNNER_TOKEN", TOKEN)

    # act
    carrier._ansible(RUNNER, "10.0.0.9", tmp_path, carrier.PORTAINER_PORT)

    # assert
    rendered = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert rendered, "the play has to have been rendered for this to say anything"
    assert [p.name for p in rendered if TOKEN in p.read_text(encoding="utf-8")] == []
    (argv,) = _lines
    assert not any(TOKEN in arg for arg in argv)
    assert argv[argv.index("COCKPIT_RUNNER_TOKEN") - 1] == "-e", (
        "the variable crosses into the Ansible container by NAME, `docker run -e NAME`")
    assert "lookup('env', runner_token_variable)" in (tmp_path / "carrier.yml").read_text(encoding="utf-8")
    assert 'runner_token_variable: !unsafe "COCKPIT_RUNNER_TOKEN"' in (
        tmp_path / carrier.VARS_FILE).read_text(encoding="utf-8")


def test_the_registration_reads_the_token_from_stdin_and_logs_nothing():
    """On the carrier's side: the token is the module's `stdin`, read by the shell into the one variable
    the runner itself takes its arguments from and then deletes (`ACTIONS_RUNNER_INPUT_TOKEN`), so it is
    on no argv there either. `no_log` keeps it out of Ansible's own output."""
    # arrange
    play = _runner_play()

    # act
    (register,) = [t for t in play["tasks"] if "config.sh" in str(t.get("ansible.builtin.command", ""))]

    # assert
    command = register["ansible.builtin.command"]
    assert register["no_log"] is True
    assert command["stdin"] == "{{ runner_token }}"
    assert "runner_token" not in " ".join(command["argv"])
    assert "ACTIONS_RUNNER_INPUT_TOKEN" in " ".join(command["argv"])
    assert "--token" not in " ".join(command["argv"])


def test_the_play_is_pipelined_so_no_module_argument_lands_in_a_file_on_the_carrier():
    """Without pipelining Ansible copies every module, ARGUMENTS INCLUDED, into ~/.ansible/tmp on the
    target before running it - and the registration's arguments carry the token."""
    # act / assert
    assert _runner_play()["vars"]["ansible_pipelining"] is True


def test_the_runner_is_the_pinned_release_and_its_digest_is_checked():
    # arrange
    play = _runner_play()

    # act
    (download,) = [t["ansible.builtin.get_url"] for t in play["tasks"] if "ansible.builtin.get_url" in t]

    # assert
    assert play["vars"]["runner_version"] == carrier.RUNNER_VERSION
    assert play["vars"]["runner_sha256"] == carrier.RUNNER_SHA256
    assert download["checksum"] == "sha256:{{ runner_sha256[runner_arch] }}"
    assert all(len(d) == 64 and int(d, 16) >= 0 for d in carrier.RUNNER_SHA256.values())


def test_the_runner_registers_on_its_repository_with_its_labels_as_a_service():
    # arrange
    play = _runner_play()

    # act
    text = carrier.runner_play(RUNNER)

    # assert
    values = carrier.manifest_values(RUNNER)
    assert values["runner_url"] == "https://github.com/marcozwyssig/biz-cockpit"
    assert values["runner_labels"] == "cockpit-runner,x64"
    assert values["runner_name"] == "cockpit-runner"
    assert play["vars_files"] == [carrier.VARS_FILE]
    assert "./svc.sh install" in text
    assert "Listening for Jobs" in text, "the play waits for the runner to say it is online"


def test_the_machine_is_what_the_self_hosted_debian_kind_describes():
    """`runners.TABLE['self-hosted-debian']`: the machine's own python3 builds the launcher's venv (so
    `python3-venv`), and docker is reachable by the job's user."""
    # arrange
    play = _runner_play()

    # act
    packages = [t["ansible.builtin.apt"]["name"] for t in play["tasks"] if "ansible.builtin.apt" in t]
    (user,) = [t["ansible.builtin.user"] for t in play["tasks"] if "ansible.builtin.user" in t]

    # assert
    assert {"docker.io", "python3", "python3-venv", "git"} <= set(packages[0])
    assert "docker" in user["groups"]


def test_each_half_renders_only_its_own_play(_lines, monkeypatch, tmp_path):
    # arrange
    monkeypatch.setenv("COCKPIT_RUNNER_TOKEN", TOKEN)
    (tmp_path / "r").mkdir()

    # act
    carrier._ansible(RUNNER, "10.0.0.9", tmp_path / "r", carrier.PORTAINER_PORT)
    carrier._ansible(CARRIER, "10.0.0.9", tmp_path, carrier.PORTAINER_PORT)

    # assert
    runner_only = (tmp_path / "r" / "carrier.yml").read_text(encoding="utf-8")
    portainer_only = (tmp_path / "carrier.yml").read_text(encoding="utf-8")
    assert "portainer_image" not in runner_only and "runner_version" in runner_only
    assert "runner_version" not in portainer_only and "portainer_image" in portainer_only
    assert "COCKPIT_RUNNER_TOKEN" not in _lines[1], "a carrier without a runner passes no runner token"


# --- si#802: the play reads the variable the kernel checked and forwarded -----------------------------

def test_the_play_reads_the_password_under_the_prefix_the_carrier_names(_lines, monkeypatch, tmp_path):
    """`url_from: COCKPIT` means the kernel checks `COCKPIT_PASSWORD` and forwards `COCKPIT_PASSWORD`
    into the Ansible container. A play that read a fixed `PORTAINER_PASSWORD` would read an empty
    string there, and Portainer would start with an empty admin password file - behind a length check
    that passed on the variable the play never looked at."""
    # arrange
    cockpit = carrierspec.Carrier(
        name=CARRIER.name, proxmox=CARRIER.proxmox,
        portainer=carrierspec.Portainer(url_from="COCKPIT", endpoint=1))
    monkeypatch.setenv(f"COCKPIT{carrier.PASSWORD_SUFFIX}", "a-long-enough-password")

    # act
    carrier._ansible(cockpit, "10.0.0.9", tmp_path, 9443)

    # assert
    argv = _lines[0]
    forwarded = argv[argv.index("-e") + 1]
    play = (tmp_path / "carrier.yml").read_text(encoding="utf-8")
    values = (tmp_path / carrier.VARS_FILE).read_text(encoding="utf-8")
    assert forwarded == "COCKPIT_PASSWORD"
    assert "lookup('env', portainer_password_variable)" in play
    assert f'portainer_password_variable: !unsafe "{forwarded}"' in values, (
        "the play reads a variable the kernel did not forward")
    assert "PORTAINER_PASSWORD" not in play + values


def test_the_portainer_play_stops_when_the_password_it_reads_is_empty():
    """si#820, MEASURED BEFORE THE FIX with the pinned ansible image: a `url_from:` with a space in it
    made `lookup('env', ...)` read nothing while the kernel's own check had seen the variable set, and the
    play wrote an EMPTY admin password file and went on - the runner play beside it stopped on its empty
    token. The prefix is refused at load now; this check is what says so if the read comes back empty by
    any other road. FIRST, so nothing is installed on a machine whose Portainer could not be logged into."""
    # act
    tasks = _tasks()

    # assert
    first = tasks[0]
    assert first["name"] == carrier.PASSWORD_CHECK_TASK
    assert "ansible.builtin.fail" in first and first["when"] == "portainer_password | length == 0"
    assert "{{ portainer_password_variable }}" in first["ansible.builtin.fail"]["msg"], (
        "the stop names the variable, as the runner play's does")
    assert "{{ portainer_password }}" not in str(first), "the stop prints the name, never the value"


# --- si#815: no manifest string reaches a play as a template ----------------------------------------

#: What a hostile manifest could write: a template for each value the plays take from the file, and a
#: prefix that closes the `lookup('env', '...')` it used to be spliced into.
TEMPLATE = "{{ lookup('pipe','id') }}"
SPLICE = "X') }}{{ lookup('pipe','id') }}{{ ('"

HOSTILE = carrierspec.Carrier(
    name="c" + TEMPLATE,
    proxmox=MACHINE.proxmox,
    portainer=carrierspec.Portainer(url_from=SPLICE, endpoint=1),
    runner=carrierspec.Runner(repository="o/r", labels=(TEMPLATE, "x64"), token_from=SPLICE),
)


def _unsafe_loader():
    """A YAML loader that reads `!unsafe` as Ansible does - the tagged scalar, as it is - and remembers
    which values carried the tag."""
    import yaml

    tagged: list[str] = []

    class Loader(yaml.SafeLoader):
        pass

    def unsafe(loader, node):
        tagged.append(loader.construct_scalar(node))
        return tagged[-1]

    Loader.add_constructor("!unsafe", unsafe)
    return Loader, tagged


def test_no_manifest_string_is_written_into_a_play(_lines, monkeypatch, tmp_path):
    """MEASURED BEFORE THE FIX with the pinned ansible image (si#815): a label written as
    `{{ lookup('pipe','id') }}` reached the play as `uid=0(root) ...`, and a `token_from` or `url_from`
    holding `') }}{{ ... }}{{ ('` closed the env lookup it was spliced into and ran what followed - on the
    controller, which holds the carrier's ssh key and the forwarded secrets. So the plays carry NONE of the
    manifest's strings: each one is in the vars file, tagged `!unsafe`, and read there as it was written."""
    # arrange
    import yaml

    monkeypatch.setenv(f"{SPLICE}{carrier.RUNNER_TOKEN_SUFFIX}", TOKEN)
    monkeypatch.setenv(f"{SPLICE}{carrier.PASSWORD_SUFFIX}", "a-long-enough-password")
    loader, tagged = _unsafe_loader()

    # act
    carrier._ansible(HOSTILE, "10.0.0.9", tmp_path, carrier.PORTAINER_PORT)

    # assert
    plays = (tmp_path / "carrier.yml").read_text(encoding="utf-8")
    assert "lookup('pipe'" not in plays, "a manifest string was written into a play, where Ansible templates it"
    assert [play.get("vars_files") for play in yaml.safe_load(plays)] == [[carrier.VARS_FILE]] * 2
    values = yaml.load((tmp_path / carrier.VARS_FILE).read_text(encoding="utf-8"), Loader=loader)
    assert values["runner_labels"] == f"{TEMPLATE},x64"
    assert values["runner_name"] == HOSTILE.name
    assert values["runner_token_variable"] == f"{SPLICE}{carrier.RUNNER_TOKEN_SUFFIX}"
    assert values["portainer_password_variable"] == f"{SPLICE}{carrier.PASSWORD_SUFFIX}"
    assert values["portainer_token_variable"] == f"{SPLICE}_TOKEN", "si#784's shown name, the same way"
    assert sorted(tagged) == sorted(v for k, v in values.items() if k != "carrier_directories"), (
        "every manifest value carries the tag - an untagged one is a template again")


# --- si#819: the key is a CONTENT, checked before the machine, handed over by name --------------------


@pytest.mark.parametrize("value", ["", "   \n", "/home/me/.ssh/id_ed25519", "ssh-ed25519 AAAAC3Nz you@host",
                                   f"-----BEGIN OPENSSH PUBLIC KEY-----\n{KEY_BODY}\n"])
def test_a_key_that_is_not_a_private_key_is_refused_before_the_machine_is_made(
        monkeypatch, tmp_path, capsys, value):
    """Before si#819 the key was checked after `_pulumi`, so a missing key cost a whole LXC. A path, a
    public half or nothing at all is refused now, before anything runs - and the value is never printed."""
    # arrange
    seen: list[str] = []
    _stub(monkeypatch, tmp_path, CARRIER, seen)
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: seen.append("pulumi") or 0)
    monkeypatch.setenv("PORTAINER_PASSWORD", "a-long-enough-password")
    monkeypatch.setenv(carrier.SSH_PRIVATE_KEY_ENV, value)
    monkeypatch.delenv(carrier.RETIRED_SSH_KEY_ENV, raising=False)

    # act
    with pytest.raises(SystemExit):
        carrier.up("prod")

    # assert
    assert seen == [], "the refusal has to come before the machine is made"
    out = capsys.readouterr()
    said = out.out + out.err
    assert carrier.SSH_PRIVATE_KEY_ENV in said and "cat ~/.ssh/id_ed25519" in said, said
    if value.strip():
        assert value.strip() not in said, "the value itself is never printed"


def test_the_retired_path_variable_is_refused_by_name_and_names_its_successor(monkeypatch, tmp_path, capsys):
    """Retired loudly, not kept as an alias: one name that meant "a path" on one side of the container
    boundary and "nothing" on the other is the defect si#819 measured."""
    # arrange
    seen: list[str] = []
    _stub(monkeypatch, tmp_path, CARRIER, seen)
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: seen.append("pulumi") or 0)
    monkeypatch.setenv("PORTAINER_PASSWORD", "a-long-enough-password")
    monkeypatch.delenv(carrier.SSH_PRIVATE_KEY_ENV, raising=False)
    monkeypatch.setenv(carrier.RETIRED_SSH_KEY_ENV, str(tmp_path / "id_ed25519"))

    # act
    with pytest.raises(SystemExit):
        carrier.up("prod")

    # assert
    assert seen == []
    out = capsys.readouterr()
    said = out.out + out.err
    assert f"{carrier.RETIRED_SSH_KEY_ENV} is retired" in said, said
    assert f'{carrier.SSH_PRIVATE_KEY_ENV}="$(cat ~/.ssh/id_ed25519)"' in said
    assert "re-render" in said


def test_a_machine_only_carrier_needs_no_key(monkeypatch, tmp_path):
    """Nothing reaches the machine over ssh, so nothing may demand a key for it."""
    # arrange
    seen: list[str] = []
    _stub(monkeypatch, tmp_path, MACHINE, seen)
    monkeypatch.delenv(carrier.SSH_PRIVATE_KEY_ENV, raising=False)
    monkeypatch.delenv(carrier.RETIRED_SSH_KEY_ENV, raising=False)

    # act / assert - no SystemExit
    assert carrier.up("prod") == 0


@pytest.mark.parametrize("given", [KEY.rstrip("\n"), KEY.replace("\n", "\r\n"), KEY + "\n\n"])
def test_the_key_is_left_normalised_for_the_container(monkeypatch, given):
    """Measured against `alpine/ansible:2.21.0`: CRLF line ends and a missing final newline each give
    ssh-keygen's "error in libcrypto: unsupported". LF only and no trailing whitespace here; the container
    writes the one newline itself."""
    # arrange
    monkeypatch.setenv(carrier.SSH_PRIVATE_KEY_ENV, given)

    # act
    carrier.private_key(CARRIER)

    # assert
    import os
    assert os.environ[carrier.SSH_PRIVATE_KEY_ENV] == KEY.rstrip("\n")


def test_the_key_crosses_by_name_into_a_tmpfs_and_reaches_no_file_and_no_command_line(
        _lines, monkeypatch, tmp_path):
    """The key's content is on no argv, in no rendered file, and the container is told to write it into
    a tmpfs - not a mount of the host's disk, which is what si#819 replaced."""
    # arrange
    monkeypatch.setenv(carrier.SSH_PRIVATE_KEY_ENV, KEY)

    # act
    carrier._ansible(CARRIER, "10.0.0.9", tmp_path, carrier.PORTAINER_PORT)

    # assert
    (argv,) = _lines
    assert not any(KEY_BODY in arg for arg in argv)
    assert [p.name for p in tmp_path.rglob("*") if p.is_file() and KEY_BODY in p.read_text("utf-8")] == []
    assert argv[argv.index(carrier.SSH_PRIVATE_KEY_ENV) - 1] == "-e", "by NAME, `docker run -e NAME`"
    assert argv[argv.index("--tmpfs") + 1] == f"{carrier.KEY_DIR}:mode=0700"
    assert argv[argv.index("--private-key") + 1] == f"{carrier.KEY_DIR}/key"
    assert not any(arg.endswith(":/key:ro") for arg in argv), "no host file is mounted as the key any more"


# --- si#1410: Proxmox's authority, and the container's own key ------------------------------------------------

OURS, THEIRS = "ssh-ed25519 AAAAb3Vycw==", "ssh-ed25519 AAAAdGhlaXJz"


def _of(key: str) -> tuple[str, str]:
    kind, _, body = key.partition(" ")
    return kind, body


@pytest.fixture
def _carrier_keys(monkeypatch, tmp_path):
    """What the container answers with and what Proxmox' log says, settable; returns the recogniser and the record."""
    state = {"presented": [OURS], "log": {carrier.fingerprint(_of(OURS)[1])}}
    monkeypatch.setattr(carrier, "_presented_keys", lambda address: {_of(key) for key in state["presented"]})
    monkeypatch.setattr(carrier, "_vmid", lambda *a, **k: 100)
    monkeypatch.setattr(carrier.proxmoxapi, "created_keys", lambda *a, **k: frozenset(state["log"]))
    work = tmp_path / "work"
    work.mkdir()
    return state, lambda: carrier._recognise(MACHINE, MACHINE.proxmox, "tok", "", "192.0.2.50", work, tmp_path)


def test_a_new_container_is_recognised_by_the_key_in_proxmox_log_and_remembered(_carrier_keys, tmp_path, capsys):
    _state, recognise = _carrier_keys

    assert recognise() == 0
    record = tmp_path / carrier.STATE_DIR / "lab.known_hosts"
    assert f"lab {OURS}" in record.read_text(encoding="utf-8")
    assert (tmp_path / "work" / carrier.KNOWN_HOSTS).read_text(encoding="utf-8") == record.read_text(encoding="utf-8")
    assert "unchecked" not in capsys.readouterr().out


def test_a_container_that_shows_another_key_than_the_log_is_refused_and_not_remembered(_carrier_keys, tmp_path, capsys):
    state, recognise = _carrier_keys
    state["presented"] = [THEIRS]

    assert recognise() == 1
    assert not (tmp_path / carrier.STATE_DIR / "lab.known_hosts").exists()
    said = capsys.readouterr()
    assert carrier.fingerprint(_of(THEIRS)[1]) in said.out + said.err


def test_a_second_run_asks_nothing_and_a_changed_key_is_refused_with_the_way_out(_carrier_keys, tmp_path, capsys):
    state, recognise = _carrier_keys
    assert recognise() == 0
    state["log"] = set()    # Proxmox keeps its logs for a time only

    assert recognise() == 0
    state["presented"] = [THEIRS]
    assert recognise() == 1

    said = capsys.readouterr()
    assert "deploy/carriers/lab.known_hosts" in said.out + said.err
    assert OURS in (tmp_path / carrier.STATE_DIR / "lab.known_hosts").read_text(encoding="utf-8")


def test_a_carrier_whose_log_is_gone_goes_on_and_the_run_says_the_key_is_unchecked(_carrier_keys, tmp_path, capsys):
    state, recognise = _carrier_keys
    state["log"] = set()

    assert recognise() == 0
    said = capsys.readouterr()
    assert "unchecked" in said.out + said.err
    assert (tmp_path / carrier.STATE_DIR / "lab.known_hosts").is_file()


def test_a_container_that_shows_no_key_is_red(_carrier_keys):
    state, recognise = _carrier_keys
    state["presented"] = []

    assert recognise() == 1


def test_the_play_accepts_only_the_remembered_key(_lines, tmp_path):
    carrier._ansible(CARRIER, "192.0.2.50", tmp_path, 9443)

    line = " ".join(_lines[0])
    assert "ANSIBLE_HOST_KEY_CHECKING=False" not in line
    assert "StrictHostKeyChecking=yes" in line and "HostKeyAlias=hausportainer" in line


def test_pulumi_trusts_the_named_authority_beside_the_systems_and_only_when_one_is_named(_lines, tmp_path):
    (tmp_path / "ca.pem").write_text("the authority", encoding="utf-8")

    carrier._pulumi(MACHINE, MACHINE.proxmox, "tok", tmp_path, tmp_path / "state", "h", provider=PROVIDER)
    carrier._pulumi(MACHINE, MACHINE.proxmox, "tok", tmp_path, tmp_path / "state", "h", provider=PROVIDER, ca=str(tmp_path / "ca.pem"))

    assert not [word for word in _lines[0] if "SSL_CERT" in word]
    assert "SSL_CERT_DIR=/etc/ssl/certs:/work/authority" in _lines[1]
    assert (tmp_path / "authority" / "ca.pem").read_text(encoding="utf-8") == "the authority"


def test_an_authority_file_that_is_none_is_refused_before_anything_runs(monkeypatch, tmp_path, capsys):
    seen: list = []
    named = MACHINE._replace(proxmox=MACHINE.proxmox._replace(ca_file="pve.pem", insecure=False))
    _stub(monkeypatch, tmp_path, named, seen)
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: seen.append("pulumi") or 0)

    with pytest.raises(SystemExit):
        carrier.up("prod")

    said = capsys.readouterr()
    assert "ca_file" in said.out + said.err and seen == []


# --- si#1409: the firewall on the carrier -------------------------------------------------------------------

DECLARED = ((22, "192.0.2.10"), (9443, "192.0.2.10"))
WALLED = CARRIER._replace(proxmox=CARRIER.proxmox._replace(firewall=DECLARED))


def _rule(port: int, source: str, **more) -> dict:
    return {"type": "in", "action": "ACCEPT", "proto": "tcp", "dport": str(port), "source": source, "enable": 1,
            "comment": carrier.FIREWALL_MARK, **more}


def _wall(*rules: dict, interface: bool = True, **options) -> proxmoxapi.Firewall:
    return proxmoxapi.Firewall({"enable": "1", "policy_in": "DROP", **options}, {"net0": interface}, rules)


RULES_IN_STATE = {"type": "proxmoxve:firewall/rulesLegacy:RulesLegacy"}


def _state(where, name: str, *resources: dict, pending: tuple = ()) -> None:
    """Pulumi's state of a carrier, in the form it writes."""
    file = where / ".pulumi/stacks/simplon-carrier" / f"{name}.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    latest = {"resources": list(resources), "pending_operations": [{"resource": one, "type": "creating"} for one in pending]}
    file.write_text(json.dumps({"version": 3, "checkpoint": {"latest": latest}}), encoding="utf-8")


AS_DECLARED = _wall(*(_rule(*one) for one in DECLARED), **carrier.FIREWALL_OPTIONS)
NONE = proxmoxapi.Firewall({}, {"net0": False}, ())


def _environment_of(line: list[str]) -> dict[str, str]:
    return dict(word.partition("=")[::2] for before, word in zip(line, line[1:]) if before == "-e")


def test_a_carrier_without_a_firewall_runs_pulumi_as_before(_lines, tmp_path):
    carrier._pulumi(CARRIER, CARRIER.proxmox, "tok", tmp_path, tmp_path / "state", "h", provider=PROVIDER)

    assert "CARRIER_FIREWALL" not in _environment_of(_lines[0])
    assert "refresh" not in _lines[0][-1]
    assert 'ignore_changes=None if firewall else ["networkInterfaces[0].firewall"]' in carrier.PROGRAM


def test_a_declared_firewall_reaches_pulumi_and_is_compared_with_proxmox_once_pulumi_knows_it(_lines, tmp_path):
    state = tmp_path / "state"
    carrier._pulumi(WALLED, WALLED.proxmox, "tok", tmp_path, state, "h", provider=PROVIDER)
    _state(state, "hausportainer", RULES_IN_STATE)
    carrier._pulumi(WALLED, WALLED.proxmox, "tok", tmp_path, state, "h", provider=PROVIDER, enforced=False)

    first, second = (json.loads(_environment_of(line)["CARRIER_FIREWALL"]) for line in _lines)
    assert first == {"rules": [[22, "192.0.2.10"], [9443, "192.0.2.10"]], "on": True, "mark": carrier.FIREWALL_MARK}
    assert second["on"] is False
    assert "refresh" not in _lines[0][-1]
    # with the program, because without it pulumi asks with the token of the run before (measured)
    assert "pulumi refresh --run-program" in _lines[1][-1] and "exec pulumi up" in _lines[1][-1]


@pytest.mark.parametrize(("found", "managed", "says"), [
    (NONE, False, ""),
    (AS_DECLARED, True, ""),
    (AS_DECLARED, False, "tcp 22 from 192.0.2.10 (left by an earlier run of this command, safe to remove)"),
    (_wall(_rule(22, "192.0.2.10"), _rule(8080, "", comment="")), True, "tcp 8080 from anywhere"),
    (_wall(policy_out="DROP"), False, "policy_out DROP"),
])
def test_what_was_set_by_hand_is_named_and_not_replaced(found, managed, says):
    said = ", ".join(carrier._by_hand(found, managed))

    assert says in said if says else said == ""


@pytest.mark.parametrize(("found", "says"), [
    (AS_DECLARED, ""),
    (AS_DECLARED._replace(rules=AS_DECLARED.rules[:1]), "tcp 9443 from 192.0.2.10 is missing"),
    (AS_DECLARED._replace(rules=(*AS_DECLARED.rules, _rule(80, "192.0.2.1"))), "tcp 80 from 192.0.2.1 is not declared"),
    (AS_DECLARED._replace(rules=(_rule(22, "192.0.2.10", enable=0), AS_DECLARED.rules[1])), "tcp 22 from 192.0.2.10 is missing"),
    (AS_DECLARED._replace(interfaces={"net0": False}), "off at the interface net0"),
    (AS_DECLARED._replace(interfaces={"net0": True, "net1": False}), "off at the interface net1"),
    (AS_DECLARED._replace(options={**AS_DECLARED.options, "enable": "0"}), "enable is 0"),
    (AS_DECLARED._replace(options={**AS_DECLARED.options, "policy_in": "ACCEPT"}), "policy_in is ACCEPT"),
])
def test_a_firewall_that_is_not_as_declared_is_named(found, says):
    said = ", ".join(carrier._differs(found, DECLARED))

    assert says in said if says else said == ""


@pytest.fixture
def _walled(monkeypatch, tmp_path):
    """`up` for a carrier with a firewall, everything outside replaced: what Proxmox answers is settable."""
    seen: list = []
    _stub(monkeypatch, tmp_path, WALLED, seen)
    monkeypatch.setenv("PORTAINER_PASSWORD", "a-long-enough-password")
    monkeypatch.setenv(carrier.SSH_PRIVATE_KEY_ENV, KEY)
    state = {"before": NONE, "after": AS_DECLARED, "datacenter": True, "blocked": []}

    def pulumi(*a, enforced=True, **k):
        seen.append("on" if enforced else "off")
        return 0

    def datacenter(*a, **k):
        if isinstance(state["datacenter"], Exception):
            raise state["datacenter"]
        return state["datacenter"]

    monkeypatch.setattr(carrier, "_pulumi", pulumi)
    monkeypatch.setattr(carrier, "_managed", lambda *a: state["before"] is not NONE)
    monkeypatch.setattr(carrier, "_blocked", lambda address, ports: [port for port in ports if port in state["blocked"]
                        or port == carrier.PORTAINER_PORT and "ansible" not in seen])    # silent while nothing listens (si#1472)
    monkeypatch.setattr(carrier.time, "sleep", lambda s: seen.append("waited"))
    monkeypatch.setattr(carrier, "_vmid", lambda *a, **k: 100)
    monkeypatch.setattr(carrier.proxmoxapi, "firewall",
                        lambda *a, **k: state["after"] if "on" in seen else state["before"])
    monkeypatch.setattr(carrier.proxmoxapi, "datacenter_firewall", datacenter)
    return state, seen


def test_a_firewall_is_switched_on_and_a_second_run_waits_for_nothing(_walled):
    state, seen = _walled

    assert carrier.up("prod") == 0
    assert seen == ["on", "waited", "ansible"]
    seen.clear()
    state["before"] = AS_DECLARED
    assert carrier.up("prod") == 0
    assert seen == ["on", "ansible"]


def test_rules_made_by_hand_stop_the_run_before_anything_is_changed(_walled, capsys):
    state, seen = _walled
    state["before"] = _wall(_rule(8080, "192.0.2.7", comment="mine"))

    assert carrier.up("prod") == 1
    assert seen == []
    said = capsys.readouterr()
    assert "tcp 8080 from 192.0.2.7" in said.out + said.err
    assert "switch the container's firewall off first" in said.out + said.err, "without rules its DROP shuts everybody out"


@pytest.mark.parametrize(("before", "calls"), [(NONE, ["on", "waited", "off"]), (AS_DECLARED, ["on"])])
def test_a_firewall_that_shuts_this_machine_out_is_switched_off_again_unless_it_was_on_before(_walled, before, calls):
    state, seen = _walled
    state.update(before=before, blocked=[22])

    assert carrier.up("prod") == 1
    assert seen == calls, "what was protected before the run stays so"


@pytest.mark.parametrize(("before", "calls"), [(NONE, ["on", "waited", "ansible"]), (AS_DECLARED, ["on", "ansible"])])
def test_portainers_port_is_asked_once_portainer_listens_there(_walled, capsys, before, calls):
    """si#1472: a port where nothing listens yet may stay silent behind Proxmox's firewall, like one that is shut. The
    firewall stays on then: Portainer is installed, and would be open to everybody without it."""
    state, seen = _walled
    state.update(before=before, blocked=[carrier.PORTAINER_PORT])

    assert carrier.up("prod") == 1
    assert seen == calls, "SSH got through, so the container is set up first"
    said = capsys.readouterr()
    assert "does not answer this machine at port 9443" in said.out + said.err and "stays on" in said.out + said.err


@pytest.mark.parametrize(("datacenter", "rc", "says"), [
    (False, 1, "datacenter"), (proxmoxapi.ProxmoxError("answered 403"), 0, "Sys.Audit"), (True, 0, "")])
def test_the_datacenters_switch_is_reported_and_never_set(_walled, capsys, datacenter, rc, says):
    state, seen = _walled
    state["datacenter"] = datacenter

    assert carrier.up("prod") == rc
    assert "ansible" in seen, "what the carrier declares is set up before the run says so"
    said = capsys.readouterr()
    assert says in said.out + said.err
    assert ("lets this machine in" in said.out + said.err) == (datacenter is not True), "nothing was filtered, so nothing was proven"


def test_a_closed_port_is_told_from_one_nothing_listens_on(monkeypatch):
    answers = {22: None, 80: ConnectionRefusedError(), 9443: TimeoutError()}

    class Taken:
        def __enter__(self): return self
        def __exit__(self, *_): return False

    def connect(target, timeout):
        if answers[target[1]] is not None:
            raise answers[target[1]]
        return Taken()

    monkeypatch.setattr(carrier.socket, "create_connection", connect)
    monkeypatch.setattr(carrier, "SSH_START_S", 0.0)

    assert carrier._blocked("192.0.2.50", [22, 80, 9443]) == [9443]


# --- the review of si#1409 and si#1410 -------------------------------------------------------------------------

def test_a_rebuilt_container_gets_a_firewall_of_its_own():
    """Measured: the provider looks for the old container's rules in the new one, fails, and leaves both containers."""
    assert carrier.PROGRAM.count('replace_on_changes=["containerId"]') == 2


def test_an_operation_that_was_broken_off_is_no_resource(tmp_path):
    assert not carrier._managed(tmp_path, "lab")
    _state(tmp_path, "lab", pending=(RULES_IN_STATE,))
    assert not carrier._managed(tmp_path, "lab")
    _state(tmp_path, "lab", RULES_IN_STATE)
    assert carrier._managed(tmp_path, "lab")


def _container(created: str, **more) -> dict:
    return {"type": "proxmoxve:index/containerLegacy:ContainerLegacy", "id": "100", "created": created, **more}


def test_a_container_this_command_built_anew_is_recognised_by_its_own_creation(_carrier_keys, tmp_path, capsys):
    # arrange
    state, recognise = _carrier_keys
    _state(tmp_path / carrier.STATE_DIR, "lab", _container("2026-01-01T00:00:00Z"))
    assert recognise() == 0
    record = tmp_path / carrier.STATE_DIR / "lab.known_hosts"

    # act: a new one, the old one still to be deleted, and first without a log that says so
    _state(tmp_path / carrier.STATE_DIR, "lab", _container("2026-02-02T00:00:00Z"),
           _container("2026-01-01T00:00:00Z", delete=True))
    state["presented"] = [THEIRS]
    state["log"] = set()
    assert recognise() == 1
    assert OURS in record.read_text(encoding="utf-8")
    state["log"] = {carrier.fingerprint(_of(THEIRS)[1])}

    # assert
    assert recognise() == 0
    assert THEIRS in record.read_text(encoding="utf-8") and OURS not in record.read_text(encoding="utf-8")
    assert "commit it" in capsys.readouterr().out
    state["presented"] = [OURS]
    assert recognise() == 1


def test_only_lines_of_the_carrier_itself_are_its_keys():
    text = f"lab {OURS}\n# lab {THEIRS}\nother {THEIRS}\nLab ssh-rsa AAAA\nlab broken\n"

    assert carrier._keys_in(text, "Lab") == {_of(OURS), ("ssh-rsa", "AAAA")}


def test_an_unchecked_key_is_asked_again_unless_the_file_is_committed(_carrier_keys, capsys):
    state, recognise = _carrier_keys
    state["log"] = set()

    recognise()

    said = capsys.readouterr()
    assert "until that file is committed" in said.out + said.err


@pytest.mark.parametrize("pulumi", [0, 1])
@pytest.mark.parametrize("declared", [CARRIER, WALLED, MACHINE])
def test_a_container_deleted_by_hand_is_named_with_the_way_out(_walled, monkeypatch, tmp_path, capsys, declared, pulumi):
    _others, seen = _walled
    _stub(monkeypatch, tmp_path, declared, seen)
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: pulumi)
    monkeypatch.setattr(carrier.proxmoxapi, "container_ids", lambda *a, **k: [])
    _state(tmp_path / carrier.STATE_DIR, declared.name, _container("2026-01-01T00:00:00Z"))

    assert carrier.up("prod") == 1

    said = capsys.readouterr()
    assert "is gone from" in said.out + said.err and "moved to another node" in said.out + said.err
    assert f"deploy/carriers/.pulumi/stacks/simplon-carrier/{declared.name}.json" in said.out + said.err


@pytest.mark.parametrize("walled", [False, True])
def test_a_container_of_this_name_the_state_does_not_know_stops_the_run_before_pulumi(
        _walled, monkeypatch, tmp_path, capsys, walled):
    _others, seen = _walled
    _stub(monkeypatch, tmp_path, WALLED if walled else CARRIER, seen)
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: seen.append("pulumi") or 0)
    monkeypatch.setattr(carrier.proxmoxapi, "named", lambda *a, **k: [(107, "pve-3")])

    assert carrier.up("prod") == 1

    said = capsys.readouterr()
    assert "cut off while it made it" in said.out + said.err
    assert "107 on pve-3" in said.out + said.err and "hausportainer.json" in said.out + said.err
    assert "pulumi" not in seen

    _state(tmp_path / carrier.STATE_DIR, "hausportainer", _container("2026-01-01T00:00:00Z"))
    monkeypatch.setattr(carrier.proxmoxapi, "container_ids", lambda *a, **k: [100])
    carrier.up("prod")
    assert "pulumi" in seen, "a container the state knows is this product's own"


def test_a_list_proxmox_does_not_give_is_no_proof_that_the_name_is_free(monkeypatch, tmp_path):
    seen: list = []
    _stub(monkeypatch, tmp_path, MACHINE, seen)
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: seen.append("pulumi") or 0)

    def silent(*a, **k):
        raise carrier.proxmoxapi.ProxmoxError("no answer")
    monkeypatch.setattr(carrier.proxmoxapi, "named", silent)

    assert carrier.up("prod") == 1
    assert seen == []


@pytest.mark.parametrize("text", ["<<<<<<< HEAD\n{}\n=======\n{}\n>>>>>>> x\n", "[]"])
def test_a_state_that_cannot_be_read_is_named_and_stops_the_run(monkeypatch, tmp_path, capsys, text):
    seen: list = []
    _stub(monkeypatch, tmp_path, MACHINE, seen)
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: seen.append("pulumi") or 0)
    _state(tmp_path / carrier.STATE_DIR, "lab")
    stack = carrier._stack(tmp_path / carrier.STATE_DIR, "lab")
    stack.write_text(text, encoding="utf-8")

    with pytest.raises(SystemExit):
        carrier.up("prod")

    said = capsys.readouterr()
    assert str(stack) in said.out + said.err and "cannot be read" in said.out + said.err and seen == []


def test_the_message_about_other_keys_names_the_one_line_that_then_works(_carrier_keys, tmp_path, capsys):
    # arrange: built anew, and the machine shows other keys than the log
    state, recognise = _carrier_keys
    _state(tmp_path / carrier.STATE_DIR, "lab", _container("2026-01-01T00:00:00Z"))
    assert recognise() == 0
    _state(tmp_path / carrier.STATE_DIR, "lab", _container("2026-02-02T00:00:00Z"))
    state["presented"] = [THEIRS]
    assert recognise() == 1
    said = capsys.readouterr()

    # act
    assert "replace the whole content of deploy/carriers/lab.known_hosts with this one line" in said.out + said.err
    (tmp_path / carrier.STATE_DIR / "lab.known_hosts").write_text(f"lab {THEIRS}\n", encoding="utf-8")

    # assert
    assert recognise() == 0


def test_a_kept_key_without_the_time_of_its_container_may_be_of_one_this_command_rebuilt(_carrier_keys, tmp_path, capsys):
    state, recognise = _carrier_keys
    record = tmp_path / carrier.STATE_DIR / "lab.known_hosts"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(f"lab {THEIRS}\n", encoding="utf-8")

    assert recognise() == 1

    said = capsys.readouterr()
    assert "by this command or by somebody else" in said.out + said.err


def test_a_run_that_was_cut_off_left_a_container_and_the_one_in_the_state_is_used(monkeypatch, tmp_path, capsys):
    # arrange: Proxmox lists the left one first
    asked: list = []
    real = carrier._address
    _stub(monkeypatch, tmp_path, CARRIER, [])
    monkeypatch.setenv("PORTAINER_PASSWORD", "a-long-enough-password")
    monkeypatch.setenv(carrier.SSH_PRIVATE_KEY_ENV, KEY)
    monkeypatch.setattr(carrier, "_address", real)
    monkeypatch.setattr(carrier.proxmoxapi, "container_ids", lambda *a, **k: [101, 102])
    monkeypatch.setattr(carrier.proxmoxapi, "address", lambda e, t, n, vmid, **k: asked.append(vmid) or "192.0.2.50")
    _state(tmp_path / carrier.STATE_DIR, "hausportainer", _container("2026-01-01T00:00:00Z", id="102"))

    # act
    rc = carrier.up("prod")

    # assert
    assert rc == 0 and asked == [102]
    said = capsys.readouterr()
    assert "101 on pve-2" in said.out + said.err and "left over" in said.out + said.err


def test_the_number_of_a_carrier_is_the_one_in_the_state_and_only_while_proxmox_lists_it(monkeypatch, tmp_path):
    there = [101, 102]
    monkeypatch.setattr(carrier.proxmoxapi, "container_ids", lambda *a, **k: there)

    def number():
        return carrier._vmid(MACHINE, MACHINE.proxmox, "tok", "", tmp_path)

    assert number() == 0
    _state(tmp_path, "lab", _container("2026-01-01T00:00:00Z", id="102"))
    assert number() == 102
    there.remove(102)
    assert number() == 0


@pytest.mark.parametrize("pulumi", [0, 7])
def test_a_container_nobody_confirmed_is_not_reported_as_there(monkeypatch, tmp_path, capsys, pulumi):
    _stub(monkeypatch, tmp_path, MACHINE, [])
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: pulumi)
    _state(tmp_path / carrier.STATE_DIR, "lab", _container("2026-01-01T00:00:00Z"))

    def silent(*a, **k):
        raise carrier.proxmoxapi.ProxmoxError("no answer")
    monkeypatch.setattr(carrier.proxmoxapi, "container_ids", silent)

    assert carrier.up("prod") == (pulumi or 1)
    said = capsys.readouterr()
    assert "no answer" in said.out + said.err and "exists on" not in said.out + said.err


def test_a_run_that_stops_before_its_end_has_said_what_the_firewall_lacks(_walled, monkeypatch, capsys):
    # arrange
    state, seen = _walled
    behind = WALLED._replace(proxy=True)
    monkeypatch.setattr(carrier, "_carrier_of",
                        lambda document, env: (environments.Environment("prod", "portainer", ""), behind, behind.proxmox))
    monkeypatch.setattr(carrier, "_ansible", lambda *a, **k: 3)
    state["datacenter"] = False

    # act
    rc = carrier.up("prod")

    # assert
    assert rc == 3
    said = capsys.readouterr()
    assert "off for the datacenter" in said.out + said.err and "port 80 and 443" in said.out + said.err


# --- si#1413: Pulumi's Proxmox provider is kept on the machine and checked ------------------------------------

BODY = b"the release file"


@pytest.fixture
def _release(monkeypatch, tmp_path):
    """A machine whose docker is amd64 and a GitHub that serves BODY: what it was asked for."""
    asked: list[str] = []

    def download(url, dest, *, label="", sha256=""):
        asked.append(url)
        assert sha256 == hashlib.sha256(BODY).hexdigest()
        dest.write_bytes(BODY)
    monkeypatch.setenv(cachedir.CACHE_ENV, str(tmp_path / "caches"))
    monkeypatch.setattr(carrier.run, "run", lambda argv, **kw: Result(0, "amd64\n", ""))
    monkeypatch.setattr(carrier.fetch, "download", download)
    monkeypatch.setitem(carrier.PROVIDER_SHA256, "amd64", hashlib.sha256(BODY).hexdigest())
    return asked


def test_the_provider_is_loaded_once_from_its_own_address_and_kept(_release):
    # act
    first, second = carrier._provider(), carrier._provider()

    # assert: not the API, whose 60 requests an hour are what turned runs red
    version = carrier.PROVIDER_VERSION
    assert _release == [f"https://github.com/muhlba91/pulumi-proxmoxve/releases/download/v{version}/"
                        f"pulumi-resource-proxmoxve-v{version}-linux-amd64.tar.gz"]
    assert first == second and first.read_bytes() == BODY


def test_a_kept_provider_that_is_not_the_pinned_file_is_loaded_again(_release, capsys):
    # arrange
    carrier._provider().write_bytes(b"something else")

    # act
    kept = carrier._provider()

    # assert
    assert kept.read_bytes() == BODY and len(_release) == 2
    assert "is not the pinned file" in capsys.readouterr().out


def test_a_provider_that_does_not_come_stops_the_run_before_pulumi_and_says_so(_release, monkeypatch, tmp_path, capfd):
    # arrange
    def refused(url, dest, **kw):
        raise fetch.DownloadError(f"could not download {url}: HTTPError: HTTP Error 403: rate limit exceeded")
    provider, seen = carrier._provider, []
    _stub(monkeypatch, tmp_path, MACHINE, seen)
    monkeypatch.setattr(carrier, "_provider", provider)
    monkeypatch.setattr(carrier, "_pulumi", lambda *a, **k: seen.append("pulumi") or 0)
    monkeypatch.setattr(carrier.fetch, "download", refused)

    # act
    rc = carrier.up("prod")

    # assert
    said = "".join(capfd.readouterr())
    assert rc == 1 and seen == []
    assert "could not be loaded, so nothing was changed" in said and "403" in said and "in a few minutes" in said


def test_a_docker_the_provider_is_not_pinned_for_is_named(_release, monkeypatch, capsys):
    monkeypatch.setattr(carrier.run, "run", lambda argv, **kw: Result(0, "s390x\n", ""))

    assert carrier._provider() is None

    assert "s390x" in capsys.readouterr().err and _release == []


def test_pulumi_gets_the_kept_provider_before_it_looks_for_one(_lines, tmp_path):
    # act
    carrier._pulumi(CARRIER, CARRIER.proxmox, "tok", tmp_path, tmp_path / "state", "h", provider=PROVIDER)

    # assert
    script = _lines[0][-1]
    install = f"pulumi plugin install resource proxmoxve v{carrier.PROVIDER_VERSION} --file /provider/provider-linux-amd64.tar.gz"
    assert "/kept:/provider:ro" in _lines[0]
    assert _lines[0][_lines[0].index("--platform") + 1] == "linux/amd64", "the file is for one platform"
    assert install in script and script.index(install) < script.index("pulumi stack init")
    assert f"pulumi-proxmoxve=={carrier.PROVIDER_VERSION}\n" in carrier.REQUIREMENTS
