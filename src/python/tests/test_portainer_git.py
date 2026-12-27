"""The git route and the backend the kernel ships (si#5, slice 3).

WHAT IS TESTED IS WHAT THE API MEASUREMENT COST. Every shape below was taken off a real Portainer before
it was written - the carrier `hausportainer` on 2026-09-15/16 - and the reason to pin them here is that
none of them is guessable from the documentation: that creating and redeploying are two DIFFERENT calls
with different bodies, that a public repository must be sent no authentication fields at all, and that
the Portainer the kernel installs answers only with TLS verification off.

No network: `_request` is the only place that opens one, and it is replaced.

AAA throughout.
"""
from __future__ import annotations

import ssl

import pytest

from simplon.adapters import instancerecord, backend, portainer
from simplon.model import carrierspec
from simplon.manifest import deployment, environments
from simplon.tasks import deploy as deploy_task

from conftest import Recorder, git_config
from simplon.manifest import context


@pytest.fixture(autouse=True)
def _a_product_to_record(tmp_path, monkeypatch):
    """`up` writes the record of what runs (si#1015), so there is a product with a manifest it can read."""
    (tmp_path / "p.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", context.ProductContext("p", tmp_path, tmp_path / "p.yaml"))

CARRIER = carrierspec.Carrier(
    name="hausportainer",
    proxmox=carrierspec.Proxmox(node="pve-2", kind="lxc"),
    portainer=carrierspec.Portainer(url_from="HAUS", endpoint=3, insecure=True),
)
REPOSITORY = environments.Repository(
    url="github.com/acme/app", ref="main", compose="deploy/docker-compose.yml")


@pytest.fixture
def target() -> portainer.PortainerTarget:
    return portainer.PortainerTarget(
        url="https://portainer.local", token="t", endpoint_id=3, stack_name="app-prod")


class Creating(Recorder):
    """A Portainer that has no such stack until it is created, and reports it up afterwards.

    The plain `Recorder` answers the same list every time, which cannot express the one thing the create
    path now depends on: that the stack EXISTS after the POST and has a status worth reading back.
    """

    def __init__(self, created: dict) -> None:
        super().__init__({"/stacks": []})
        self._created = created

    def __call__(self, target, method: str, path: str, body: dict | None = None) -> object:
        answer = super().__call__(target, method, path, body)
        if method == "POST":
            self.answers["/stacks"] = [self._created]
        return answer


def _sent(recorder: Recorder, method: str) -> tuple[str, str, dict]:
    """The one call that changed something, found by verb.

    Not `calls[-1]`: a deployment now READS THE OUTCOME BACK after writing it, so the last call is a GET
    and the interesting one is the write before it. That read-back is the point of si#5's last measurement
    and a test that indexed from the end would have hidden it.
    """
    return next(call for call in reversed(recorder.calls) if call[0] == method)


def _environment(**changes: object) -> environments.Environment:
    fields: dict = {"name": "prod", "backend": portainer.BACKEND, "description": "",
                    "carrier": "hausportainer", "stack": "app-prod", "repository": REPOSITORY}
    fields.update(changes)
    return environments.Environment(**fields)  # type: ignore[arg-type]


# --- the target a manifest describes ----------------------------------------------------------------

def test_the_carriers_prefix_becomes_the_two_variables_it_stands_for() -> None:
    """A manifest names `url_from: HAUS` and never a value. This is where that prefix turns into the
    variables `credentials.py`'s convention fixed."""
    # arrange
    environ = {"HAUS_URL": "https://10.0.0.124:9443/", "HAUS_TOKEN": "ptr_secret"}

    # act
    target = portainer.PortainerTarget.from_carrier(CARRIER, "app-prod", environ)

    # assert
    assert target.url == "https://10.0.0.124:9443", "the trailing slash would double the one in /api"
    assert target.token == "ptr_secret"
    assert target.stack_name == "app-prod"


def test_the_carrier_decides_the_endpoint_and_the_verification_not_the_environment() -> None:
    """Both are CONFIGURATION and both are in the manifest, so neither may be overridden by a variable
    that happens to be exported - a deployment must land where the file a reviewer read says it does."""
    # arrange
    environ = {"HAUS_URL": "https://p", "HAUS_TOKEN": "t", "PORTAINER_ENDPOINT_ID": "99"}

    # act
    target = portainer.PortainerTarget.from_carrier(CARRIER, "app-prod", environ)

    # assert
    assert target.endpoint_id == 3, "the carrier's endpoint, not the exported one"
    assert target.insecure is True


def test_a_carrier_whose_variables_are_unset_names_the_prefix_it_reads_from() -> None:
    # act / assert
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.PortainerTarget.from_carrier(CARRIER, "app-prod", {})

    assert "HAUS_URL and HAUS_TOKEN" in str(refused.value), (
        "the operator has to be told which variables to export, not which ones the kernel calls them")


def test_verification_is_on_unless_the_carrier_turns_it_off() -> None:
    """THE MEASUREMENT: against the real carrier a verifying request failed with
    CERTIFICATE_VERIFY_FAILED and the same request with verification off answered 200. Portainer makes
    its own certificate, so a carrier the kernel built is unreachable without this - and the manifest has
    to say so out loud."""
    # arrange
    verifying = portainer.PortainerTarget("https://p", "t", 1, "s")
    skipping = portainer.PortainerTarget("https://p", "t", 1, "s", insecure=True)

    # act / assert
    assert portainer._context(verifying) is None, "None means urllib's own verifying default"
    context = portainer._context(skipping)
    assert isinstance(context, ssl.SSLContext) and context.verify_mode == ssl.CERT_NONE


# --- what Portainer is actually sent ----------------------------------------------------------------

def test_an_absent_stack_is_created_from_the_repository(monkeypatch, target) -> None:
    # arrange
    recorder = Creating({"Name": "app-prod", "EndpointId": 3, "Id": 9,
                         "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)})
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    message = portainer.deploy_from_repository(target, REPOSITORY)

    # assert
    method, path, body = _sent(recorder, "POST")
    assert (method, path) == ("POST", "/stacks/create/standalone/repository?endpointId=3")
    assert body["repositoryURL"] == "https://github.com/acme/app", "a manifest writes no scheme"
    assert body["repositoryReferenceName"] == "refs/heads/main"
    assert body["composeFile"] == "deploy/docker-compose.yml", (
        "the whole reason `repository:` is a block: the document is not at the root")
    assert "created" in message


def test_an_existing_stack_is_redeployed_with_the_reference_and_no_second_description(monkeypatch, target) -> None:
    """THE SHAPE THAT COST TWO MEASUREMENTS. The redeploy takes the reference and ignores a url or a compose file
    (si#1337), so the reference is sent every time and the rest only where Portainer holds another one."""
    # arrange
    recorder = Recorder({"/stacks": [{"Name": "app-prod", "EndpointId": 3, "Id": 7, "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)}]})
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    message = portainer.deploy_from_repository(target, REPOSITORY)

    # assert
    method, path, body = _sent(recorder, "PUT")
    assert (method, path) == ("PUT", "/stacks/7/git/redeploy?endpointId=3")
    assert body["repositoryReferenceName"] == "refs/heads/main"
    assert "repositoryURL" not in body and "composeFile" not in body
    assert not [call for call in recorder.calls if call[0] == "POST"], "Portainer holds the manifest's url and file"
    assert body["pullImage"] is True, "a redeploy that keeps the old image is the defect, not the feature"
    assert "redeployed" in message


def _existing(repository: environments.Repository, **config: object) -> Recorder:
    """A Portainer whose stack stays as it is whatever it is sent: 200 to everything, nothing taken."""
    return Recorder({"/stacks": [{"Name": "app-prod", "EndpointId": 3, "Id": 7, "Status": portainer.STATUS_UP,
                                  "Env": [{"name": "SIMPLON_VERSION", "value": "1.3.0"}],
                                  "GitConfig": {**git_config(repository), **config}}]})


@pytest.mark.parametrize("changed, said", [
    ({"url": "github.com/acme/moved"}, "url https://github.com/acme/app"),
    ({"compose": "other.yml"}, "compose file deploy/docker-compose.yml"),
])
def test_a_portainer_that_keeps_the_old_url_or_file_is_refused_before_anything_is_deployed(
        monkeypatch, target, changed, said) -> None:
    """MEASURED on 2.27.0 and 2.33.0: `POST /stacks/{id}/git` answers 200 and keeps both (si#1337)."""
    # arrange
    recorder = _existing(REPOSITORY)
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.deploy_from_repository(target, REPOSITORY._replace(ref="next", **changed), ("reader", "pat"),
                                         {"SIMPLON_VERSION": "1.4.0"})

    # assert: what is held, what is wanted and the way out; no redeploy
    message = str(refused.value)
    assert said in message and next(iter(changed.values())) in message and "`deploy:down`" in message
    assert not [call for call in recorder.calls if call[0] == "PUT"]
    # assert: the refused call left the stack's variables and reference as they were, and carried no credential
    body = _sent(recorder, "POST")[2]
    assert body["env"] == [{"name": "SIMPLON_VERSION", "value": "1.3.0"}]
    assert body["repositoryReferenceName"] == "refs/heads/main"
    assert body["repositoryAuthentication"] is False and "repositoryPassword" not in body


@pytest.mark.parametrize("held, named, same", [
    ("https://github.com/Acme/App", "github.com/Acme/App", True),
    ("https://github.com/Acme/App", "HTTPS://GitHub.com/Acme/App.git/", True),
    ("http://git.lab:8080/Acme/App", "HTTP://Git.Lab:8080/Acme/App.git", True),
    ("https://git.lab/Acme/App", "https://reader:pat@git.lab/Acme/App.git", True),
    ("https://github.com/acme/app", "github.com/Acme/App", False),
    ("http://git.lab:8080/Acme/App", "http://git.lab:9090/Acme/App", False),
    ("http://git.lab/Acme/App", "https://git.lab/Acme/App", False),
])
def test_two_spellings_of_one_repository_are_the_same_and_another_path_is_not(held, named, same) -> None:
    """MEASURED on 2.27.0, 2.33.0 and 2.45.0: all keep the case of the path. 2.45.0 stores scheme and host in lower
    case, without `.git`, a trailing `/` and the `user:password@` part (si#1337)."""
    # arrange
    repository = REPOSITORY._replace(url=named)

    # act
    elsewhere = portainer._held_elsewhere({"GitConfig": {**git_config(REPOSITORY), "URL": held}}, repository)

    # assert
    assert (elsewhere == "") is same


@pytest.mark.parametrize("url, shown", [
    ("https://reader:pat@git.lab/Acme/App.git", "https://git.lab/Acme/App.git"),
    ("reader:pat@git.lab/Acme/App", "git.lab/Acme/App"),
    ("https://reader:p@t@git.lab/Acme/App", "https://git.lab/Acme/App"),
    ("ssh://git:pat@git.lab:22/Acme/App.git", "ssh://git.lab:22/Acme/App.git"),
    ("git@git.lab:Acme/App.git", "git.lab:Acme/App.git"),
    ("github.com/Acme/App@v1", "github.com/Acme/App@v1"),
    ('{"message":"Get \\"http://reader:***@git.lab/App\\": refused"}', '{"message":"Get \\"http://git.lab/App\\": refused"}'),
])
def test_a_url_is_shown_without_its_user_and_password(url, shown) -> None:
    # act / assert
    assert portainer._shown(url) == shown


@pytest.mark.parametrize("url", [
    "https://git.other#@git.lab/Acme/App", "https://git.other?@git.lab/Acme/App", "https://git.other\\@git.lab/Acme/App",
    "https://git.lab/Acme/App?x=1", "https://git.lab/Acme/App#x", "https://git.lab:port/Acme/App", "https:///Acme/App",
])
def test_a_url_no_two_readers_agree_on_is_the_same_only_as_itself(url) -> None:
    # act / assert: only the very same text counts as the same repository
    assert not portainer._same_url(url, "https://git.lab/Acme/App")
    assert portainer._same_url(url, url)


@pytest.mark.parametrize("url", [
    "https://reader:pa#ss@git.lab/App", "https://reader:pa?ss@git.lab/App", "https://reader:pa\\ss@git.lab/App",
    "https://reader:pa/ss@git.lab/App", "reader:pa#ss@git.lab/App", "reader:pa/ss@git.lab/App",
    "https://reader:123/ss@git.lab/App", "https://reader:p@s/secret@git.lab/App", "https://reader:pat@git.lab/App@v1",
    "https://git.lab:8443/App@v1",
])
def test_an_address_that_cannot_be_read_is_not_shown_at_all(url) -> None:
    # act / assert: neither a part of the password nor a host that is not the one contacted
    scheme = "https://" if "://" in url else ""
    assert portainer._shown(url) == f"{scheme}<unreadable address>"
    if scheme:
        assert portainer._shown(f"clone of {url} failed") == f"clone of {scheme}<unreadable address> failed"


@pytest.mark.parametrize("url", ["https://git.lab/App@v1", "https://git.lab:8443/App", "https://git.lab/App?x=1"])
def test_an_at_sign_in_the_path_hides_nothing(url) -> None:
    # act / assert
    assert portainer._shown(url) == url


@pytest.mark.parametrize("url", ["https://reader:pat@git.lab/Acme/App", "reader:pat@git.lab/Acme/App"])
def test_no_message_of_a_deployment_carries_the_urls_user_and_password(monkeypatch, capsys, target, url) -> None:
    """Every line that names the repository: deployed, held elsewhere, another ref, a build, an unread document."""
    # arrange
    private = REPOSITORY._replace(url=url)
    monkeypatch.setattr(portainer, "_target_for", lambda env: (target, private))
    monkeypatch.setattr(portainer, "check_stack_access", lambda *a: None)
    monkeypatch.setattr(portainer, "_compose_text", lambda repository: None)
    said = []

    def attempt(repository, held) -> None:
        monkeypatch.setattr(portainer, "_request", _existing(REPOSITORY, URL=held))
        try:
            said.append(portainer.deploy_from_repository(target, repository))
        except portainer.PortainerError as refused:
            said.append(str(refused))
    as_held = url if "://" in url else f"https://{url}"

    # act
    attempt(private, as_held)
    attempt(private._replace(ref="next"), as_held)
    attempt(private, "https://other:secret@git.lab/Else")
    said.append(portainer.describe(target))
    monkeypatch.setattr(portainer, "_request", _existing(REPOSITORY, URL=as_held))
    version = deployment.Version(selector="1.4.0", tag="1.4.0", builds=False)
    portainer.PortainerBackend().deploy(_environment(), version)
    with pytest.raises(ValueError) as builds:
        portainer.PortainerBackend().deploy(_environment(), version._replace(builds=True))
    said += [str(builds.value), *capsys.readouterr()]

    # assert
    text = "\n".join(said)
    assert text.count("git.lab/Acme/App") >= 6
    assert not [word for word in ("reader", "pat@", "other", "secret", "@git.lab") if word in text], text


def test_a_reference_portainer_reports_other_than_the_manifests_is_red_and_both_are_named(monkeypatch, target) -> None:
    # arrange
    monkeypatch.setattr(portainer, "_request", _existing(REPOSITORY))

    # act / assert
    with pytest.raises(portainer.PortainerError,
                       match=r"redeployed from https://github.com/acme/app \(refs/heads/main at ac4e7d108ea6\).*"
                             r"the manifest names .*\(refs/heads/next\)"):
        portainer.deploy_from_repository(target, REPOSITORY._replace(ref="next"))


def test_a_public_repository_is_sent_no_authentication_fields_at_all(monkeypatch, target) -> None:
    """`repositoryAuthentication: true` with two empty strings fails the clone on a credential nobody
    meant to supply - "nothing to do" arriving as "failed" one layer down."""
    # arrange
    recorder = Creating({"Name": "app-prod", "EndpointId": 3, "Id": 9,
                         "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)})
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    portainer.deploy_from_repository(target, REPOSITORY, credential=None)

    # assert
    body = _sent(recorder, "POST")[2]
    assert not any(key.startswith("repositoryAuth") or key.startswith("repositoryUser")
                   or key.startswith("repositoryPass") for key in body)


def test_a_private_repository_carries_the_credential_on_every_deployment(monkeypatch, target) -> None:
    """MEASURED: without these three the same request answers "authentication required: Repository not
    found". Sent on EVERY deployment, whether or not Portainer keeps the one the stack was created with."""
    # arrange
    recorder = Recorder({"/stacks": [{"Name": "app-prod", "EndpointId": 3, "Id": 7, "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)}]})
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    portainer.deploy_from_repository(target, REPOSITORY, credential=("reader", "pat"))

    # assert
    body = _sent(recorder, "PUT")[2]
    assert body["repositoryAuthentication"] is True
    assert (body["repositoryUsername"], body["repositoryPassword"]) == ("reader", "pat")


@pytest.mark.parametrize("ref, sent", [
    ("main", "refs/heads/main"),
    ("release/2.x", "refs/heads/release/2.x"),
    ("refs/tags/v1.4.0", "refs/tags/v1.4.0"),
])
def test_a_reference_that_is_already_one_is_passed_through(ref, sent) -> None:
    """Which is what lets a product deploy from a TAG without a second manifest key saying what kind of
    reference it wrote."""
    # act / assert
    assert portainer._reference(ref) == sent


# --- removing and describing ------------------------------------------------------------------------

def test_removing_a_stack_that_is_not_there_refuses_and_lists_what_is(monkeypatch, target) -> None:
    """"Removed nothing" and "removed the stack" are two outcomes. An operator tearing an environment
    down has to be able to tell them apart - especially here, where the likely cause is a `stack:` that
    does not say what they think it says."""
    # arrange
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": [{"Name": "other", "EndpointId": 3}]}))

    # act / assert
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.remove(target)

    message = str(refused.value)
    assert "app-prod" in message and "other" in message, (
        f"both what was asked for and what is there: {message}")


def test_describing_a_stack_that_is_not_there_is_an_answer_and_not_a_refusal(monkeypatch, target) -> None:
    """The opposite of `remove` on purpose: asking what is deployed and being told "nothing" is a
    complete answer to the question that was asked."""
    # arrange
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": []}))

    # act
    described = portainer.describe(target)

    # assert
    assert "not deployed" in described and "no stacks" in described


def test_describing_names_where_the_running_stack_came_from(monkeypatch, target) -> None:
    # arrange
    stack = {"Name": "app-prod", "EndpointId": 3, "Id": 7,
             "GitConfig": {"URL": "https://github.com/acme/app", "ReferenceName": "refs/heads/main"}}
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": [stack]}))

    # act
    described = portainer.describe(target)

    # assert
    assert "github.com/acme/app" in described and "refs/heads/main" in described


# --- the backend the kernel ships -------------------------------------------------------------------

def test_the_kernel_ships_a_portainer_backend_so_a_product_registers_nothing() -> None:
    """THE OWNER DECISION OF 2026-09-15 ("Backend im Kernel"). The chain under this backend is already
    the kernel's - `deploy carrier` builds the Portainer, `carriers:` describes it - so a product that
    had to write the class would be writing the far end of a pipe the kernel owns both ends of."""
    # act
    backends = deploy_task.drivable_backends()

    # assert
    assert isinstance(backends[portainer.BACKEND], portainer.PortainerBackend)
    assert isinstance(backends[portainer.BACKEND], backend.Backend), (
        "structural: the shipped one satisfies the same Protocol a product's does")


def test_a_products_own_registration_wins_over_the_shipped_one(monkeypatch) -> None:
    """The alternative - refusing the collision - would mean the kernel shipping a backend could break a
    product that already had one of that name."""
    # arrange
    class Theirs:
        name = portainer.BACKEND

        def deploy(self, env, version): return 0
        def destroy(self, env): return 0
        def status(self, env): return ""

    monkeypatch.setattr(backend, "_REGISTERED", {portainer.BACKEND: Theirs()})

    # act
    backends = deploy_task.drivable_backends()

    # assert
    assert isinstance(backends[portainer.BACKEND], Theirs)


def test_a_product_that_registered_nothing_is_not_refused_any_more() -> None:
    """`backend.registered` still refuses for a product driving `resolve` itself - that is its question.
    The kernel's own deploy commands stopped asking it, because since si#5 an empty product registry is
    the ordinary case rather than a mistake."""
    # act / assert
    assert backend.product_registry() == {}
    assert deploy_task.drivable_backends(), "the kernel can deploy with no product registration at all"


@pytest.mark.parametrize("environment, fragment", [
    (_environment(carrier=""), "nothing says which Portainer"),
    (_environment(stack=""), "nothing says what the deployment is called"),
    (_environment(repository=None), "names no `repository:` and no `compose:`"),
])
def test_half_a_chain_is_refused_by_the_key_that_is_missing(environment, fragment) -> None:
    # act / assert
    with pytest.raises(ValueError) as refused:
        portainer._target_for(environment)

    assert fragment in str(refused.value)


def test_local_is_refused_because_portainer_clones_rather_than_uploads(monkeypatch) -> None:
    """`local` deploys the current code base, and there is no code base on the far end of a clone. The
    refusal says that in one sentence instead of deploying whatever the repository last carried."""
    # arrange
    monkeypatch.setattr(portainer, "_target_for",
                        lambda env: (portainer.PortainerTarget("u", "t", 1, "s"), REPOSITORY))
    version = deployment.Version(selector="local", tag="", builds=True)

    # act / assert
    with pytest.raises(ValueError) as refused:
        portainer.PortainerBackend().deploy(_environment(), version)

    assert "nothing on this machine for it to deploy" in str(refused.value)


def test_the_resolved_version_reaches_the_stack(monkeypatch) -> None:
    """WITHOUT THIS the command prints "deploying 1.4.0" and deploys whatever the compose document
    happened to name - the defect this repository hunts, one command earlier. It is the kernel's OWN
    variable; a product's values are a slice of their own."""
    # arrange
    sent: dict = {}
    monkeypatch.setattr(portainer, "_target_for",
                        lambda env: (portainer.PortainerTarget("u", "t", 1, "s"), REPOSITORY))
    monkeypatch.setattr(portainer, "deploy_from_repository",
                        lambda t, r, c, env_vars, sends, ended: sent.update(env_vars) or "created")
    monkeypatch.setattr(portainer, "check_registry_access", lambda *args: None)  # si#785, tested below

    # act
    code = portainer.PortainerBackend().deploy(
        _environment(), deployment.Version(selector="1.4.0", tag="1.4.0", builds=False))

    # assert
    assert code == 0
    record = instancerecord.from_variables(sent)
    assert record is not None and (record.product, record.environment, record.version) == ("p", "prod", "1.4.0")
    assert sent == record.variables() and sent[portainer.VERSION_VAR] == "1.4.0"


def test_a_named_credential_that_is_not_exported_is_refused_rather_than_dropped(monkeypatch) -> None:
    """A manifest saying `credential_from: GIT` is a statement that this repository needs one. Deploying
    without it fails inside Portainer with "authentication required: Repository not found", which blames
    the repository for a variable that was never exported."""
    # arrange
    monkeypatch.delenv("GIT_USER", raising=False)
    monkeypatch.delenv("GIT_PASSWORD", raising=False)
    repository = REPOSITORY._replace(credential_from="GIT")

    # act / assert
    with pytest.raises(ValueError) as refused:
        portainer._clone_credential(repository, _environment())

    message = str(refused.value)
    assert "GIT_USER and GIT_PASSWORD" in message


def test_a_repository_that_names_no_credential_asks_for_none(monkeypatch) -> None:
    """A public repository needs no credential, and asking for one would refuse a manifest that works."""
    # act / assert
    assert portainer._clone_credential(REPOSITORY, _environment()) is None


# --- reading the outcome back, which is what the 200 does not say -----------------------------------

def test_a_stack_that_failed_to_come_up_is_not_reported_as_deployed(monkeypatch, target) -> None:
    """THE FIND, and it was found against the real carrier rather than reasoned about. A repository whose
    compose file does not exist is accepted with HTTP 200; the stack then fails, and without the read-back
    `deploy up` printed "created" and exited 0. The message below is Portainer's own, shortened - a
    quoted error text is a second source for a string, so it is pinned against the real one."""
    # arrange
    failed = {"Name": "app-prod", "EndpointId": 3, "Id": 7, "Status": portainer.STATUS_FAILED,
              "DeploymentStatus": [{"Status": 3, "Message": ""},
                                   {"Status": 4, "Message": "failed to pull images of the stack"}]}
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": [failed]}))

    # act / assert
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.deploy_from_repository(target, REPOSITORY)

    message = str(refused.value)
    assert "could not bring it up" in message
    assert "failed to pull images of the stack" in message, "Portainer's own sentence, not a paraphrase"


def test_a_deployment_still_running_is_waited_for_rather_than_guessed(monkeypatch, target) -> None:
    """MEASURED: the stack sat in `3` for roughly twenty seconds while one image pulled, and came up
    afterwards. A run that read the status once would have called that a failure."""
    # arrange
    def stack(status: int) -> dict:
        return {"Name": "app-prod", "EndpointId": 3, "Id": 7, "Status": status}

    seen = iter([[stack(portainer.STATUS_DEPLOYING)], [stack(portainer.STATUS_UP)]])
    monkeypatch.setattr(portainer, "_request", lambda *_a, **_k: next(seen))
    slept: list[float] = []

    # act
    settled = portainer._settled(target, stack(portainer.STATUS_DEPLOYING), "created", timeout=60.0,
                                 now=lambda: 0.0, sleep=slept.append)

    # assert - the walk is driven by find_stack, which reads through the patched _request
    assert len(slept) == 2, "it waited once per look, and stopped as soon as the stack was up"
    assert settled["Status"] == portainer.STATUS_UP


def test_running_out_of_the_wait_is_its_own_outcome(monkeypatch, target) -> None:
    """Not a failure and not a success. A slow pull is not a broken deployment, and an operator told the
    wait ended knows to look rather than to deploy again."""
    # arrange
    deploying = {"Name": "app-prod", "EndpointId": 3, "Id": 7, "Status": portainer.STATUS_DEPLOYING}
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": [deploying]}))
    clock = iter([0.0, 999.0, 999.0])

    # act / assert
    with pytest.raises(portainer.PortainerError) as refused:
        portainer._settled(target, deploying, "created", timeout=60.0,
                           now=lambda: next(clock), sleep=lambda _s: None)

    message = str(refused.value)
    assert "still deploying" in message and "rather than deploying again" in message
    assert "could not bring it up" not in message, "a wait that ran out is not a failure"


# --- what this backend does NOT do, pinned rather than described (biz-cockpit#263) -------------------

def test_a_deployment_sends_no_compose_document_and_therefore_no_ports(monkeypatch, target) -> None:
    """A CONSUMER ASKED FOR THIS AS A PROBE RATHER THAN A SENTENCE, and the reason is the better half of
    the request: a description ages silently, a probe breaks loudly.

    biz-cockpit is VPN-only with no authentication (their ADR 0009), so anything that made a service
    publicly reachable would be a blocker rather than a feature. The guarantee they needed is that
    `deploy up` decides nothing about ports: what a service binds is written in THEIR compose document,
    and this backend never sends, rewrites or generates one. It hands over a repository and a name.

    The assertion is therefore on the whole key set and not on `ports` alone - a future key that carried a
    port, an override or a second compose document would have to pass through here, and this test is what
    makes adding one a decision somebody takes rather than a line somebody writes.
    """
    # arrange
    recorder = Creating({"Name": "app-prod", "EndpointId": 3, "Id": 9, "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)})
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    portainer.deploy_from_repository(target, REPOSITORY, credential=("reader", "pat"),
                                     env_vars={portainer.VERSION_VAR: "1.4.0"})

    # assert
    body = _sent(recorder, "POST")[2]
    assert set(body) == {"name", "repositoryURL", "repositoryReferenceName", "composeFile", "env",
                         "repositoryAuthentication", "repositoryUsername", "repositoryPassword"}, (
        "a new key in this body is a new thing the kernel decides about somebody's deployment")
    assert "stackFileContent" not in body, (
        "the git route never sends a document - that is the string route, and the two must not blur")


def test_the_whole_module_never_writes_a_compose_document(monkeypatch, target) -> None:
    """The same promise one level up, so it cannot be kept by this file alone. `stackFileContent` is the
    one field through which a compose document could reach Portainer, and on the git route nothing may
    build one - not from a template, not from a product's file, not from the version."""
    # arrange
    recorder = Creating({"Name": "app-prod", "EndpointId": 3, "Id": 9, "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)})
    monkeypatch.setattr(portainer, "_request", recorder)
    monkeypatch.setattr(portainer, "_target_for", lambda env: (target, REPOSITORY))
    monkeypatch.setattr(portainer, "check_registry_access", lambda *args: None)  # si#785, tested below

    # act
    portainer.PortainerBackend().deploy(
        _environment(), deployment.Version(selector="1.4.0", tag="1.4.0", builds=False))

    # assert
    assert not any("stackFileContent" in (body or {}) for _m, _p, body in recorder.calls)


# --- a value arrives as it was given, or is refused (si#1412) ----------------------------------------

@pytest.mark.parametrize("there", [False, True])
def test_a_value_with_a_dollar_is_sent_doubled_on_the_git_route_too(monkeypatch, target, there) -> None:
    # arrange
    stack = {"Name": "app-prod", "EndpointId": 3, "Id": 9, "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)}
    recorder = Recorder({"/stacks": [stack]}) if there else Creating(stack)
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    portainer.deploy_from_repository(target, REPOSITORY, env_vars={"DB_PASSWORD": "a$b$$c"})

    # assert
    body = _sent(recorder, "PUT" if there else "POST")[2]
    assert body["env"] == [{"name": "DB_PASSWORD", "value": "a$$b$$$$c"}]


@pytest.mark.parametrize("value", ["x #y", "'x'", '"x', "two\nlines"])
def test_a_value_that_would_arrive_changed_is_refused_by_its_name_before_portainer_is_asked(monkeypatch, value) -> None:
    # arrange
    target = portainer.PortainerTarget(url="http://portainer.invalid", token="t", endpoint_id=3, stack_name="app-prod")
    recorder = Recorder({})
    monkeypatch.setattr(portainer, "_request", recorder)
    monkeypatch.setattr(portainer, "_target_for", lambda env: (target, REPOSITORY))
    monkeypatch.setattr(portainer, "stack_values", lambda env: {"DB_PASSWORD": value})

    # act
    with pytest.raises(portainer.PortainerError) as refused:
        portainer.PortainerBackend().deploy(_environment(), deployment.Version(selector="1.4.0", tag="1.4.0", builds=False))

    # assert
    assert "DB_PASSWORD" in str(refused.value) and value not in str(refused.value) and recorder.calls == []


# --- the values a deployment must be given (si#5, from biz-cockpit#263) ------------------------------

REQUIRED = ("COCKPIT_DATA_DIR", "BACKUP_DIR", "HTTP_BIND")


def test_the_named_values_are_read_out_of_the_environment_the_command_runs_in() -> None:
    """The consumer's own answer: from the deploy command, at EVERY deploy, not once into Portainer's
    web interface. Portainer stores them either way - the question is whether its copy is an image
    something refreshes or an original nobody does."""
    # arrange
    environ = {"COCKPIT_DATA_DIR": "/srv/biz-cockpit/prod/data", "BACKUP_DIR": "/srv/biz-cockpit/prod/backups",
               "HTTP_BIND": "127.0.0.1", "UNRELATED": "not sent"}

    # act
    values = portainer.stack_values(_environment(required=REQUIRED), environ)

    # assert
    assert values == {"COCKPIT_DATA_DIR": "/srv/biz-cockpit/prod/data",
                      "BACKUP_DIR": "/srv/biz-cockpit/prod/backups", "HTTP_BIND": "127.0.0.1"}
    assert "UNRELATED" not in values, (
        "only what the manifest names reaches the deployment - a reader has to be able to see what goes")


def test_an_empty_value_fails_the_deployment_rather_than_falling_back(monkeypatch) -> None:
    """THE CASE THE CONSUMER ASKED FOR, and it is worth the refusal because of how it fails without one.
    Their document writes `${COCKPIT_DATA_DIR:-${HOME}/.biz-cockpit}:/data`: a missing value does not
    crash compose, it falls back - and the bind mount lands in the CARRIER's /root instead of
    /srv/biz-cockpit/prod. The container writes happily, the deployment looks green, and the database sits
    outside everything `backup` knows about. Green because nobody looks."""
    # arrange
    environ = {"COCKPIT_DATA_DIR": "/srv/prod/data", "BACKUP_DIR": "   ", "HTTP_BIND": ""}

    # act / assert
    with pytest.raises(ValueError) as refused:
        portainer.stack_values(_environment(required=REQUIRED), environ)

    message = str(refused.value)
    assert "BACKUP_DIR" in message and "HTTP_BIND" in message, (
        f"every missing one at once - repairing eight variables one run at a time is the kernel's work "
        f"being handed to an operator: {message}")
    assert "COCKPIT_DATA_DIR" not in message, "the ones that ARE set are not named as problems"


def test_the_values_and_the_version_travel_together(monkeypatch) -> None:
    # arrange
    sent: dict = {}
    monkeypatch.setattr(portainer, "_target_for",
                        lambda env: (portainer.PortainerTarget("u", "t", 1, "s"), REPOSITORY))
    monkeypatch.setattr(portainer, "deploy_from_repository",
                        lambda t, r, c, env_vars, sends, ended: sent.update(env_vars) or "created")
    monkeypatch.setattr(portainer, "check_registry_access", lambda *args: None)  # si#785, tested below
    monkeypatch.setenv("HTTP_BIND", "127.0.0.1")

    # act
    portainer.PortainerBackend().deploy(
        _environment(required=("HTTP_BIND",)),
        deployment.Version(selector="1.4.0", tag="1.4.0", builds=False))

    # assert
    record = instancerecord.from_variables(sent)
    assert record is not None and sent == {"HTTP_BIND": "127.0.0.1", **record.variables()}
    assert sent[portainer.VERSION_VAR] == "1.4.0"


# --- what the manifest may and may not say about those values ---------------------------------------

def test_a_manifest_names_variables_and_never_holds_one() -> None:
    """The same guarantee `credential_from:` gives one line up. Somebody writing `NAME=value` here is
    writing a value into a committed file, and it must not be read as a name containing an equals sign."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        environments._names(["TOGGL_API_TOKEN=4c2b9f"], "required", "environment 'prod'")

    assert "never holds its value" in str(refused.value)


def test_the_manifest_may_not_claim_the_variable_the_kernel_sets() -> None:
    """Two answers to one question. Whichever won, `--version` would mean whatever happened to be
    exported - and nothing would print which of the two had been used."""
    # act / assert
    with pytest.raises(ValueError) as refused:
        environments._names([portainer.VERSION_VAR], "optional", "environment 'prod'")

    assert "the kernel sets it from the version being deployed" in str(refused.value)


def test_required_values_with_no_stack_have_nowhere_to_go() -> None:
    # arrange
    document = {"cd": {"environments": {"prod": {"backend": "portainer", "required": ["A"]}},
                       "default": "prod"}}

    # act / assert
    with pytest.raises(ValueError) as refused:
        environments.parse_data(document, ("portainer",))

    assert "no deployment for those values to be given to" in str(refused.value)


def test_a_product_that_names_no_values_is_given_none() -> None:
    """An absent `required:` is not a refusal: the six products that predate all of this declare none."""
    # act / assert
    assert portainer.stack_values(_environment(), {}) == {}


# --- the third state one list could not say (biz-cockpit#263, their correction) ----------------------

def test_an_optional_value_travels_when_it_is_set() -> None:
    """THE CASE THE FIRST FORM COULD NOT EXPRESS, and it was a real product's, not a hypothetical. Their
    compose writes `${SMALLINVOICE_CLIENT_SECRET:-}`: the integration is deliberately optional. In
    `required:` the product becomes uninstallable without a Smallinvoice account; in neither list the
    secret never reaches the stack and the integration is not optional but impossible."""
    # arrange
    env = _environment(required=("HTTP_BIND",), optional=("SMALLINVOICE_CLIENT_SECRET", "APP_TITLE"))
    environ = {"HTTP_BIND": "127.0.0.1", "SMALLINVOICE_CLIENT_SECRET": "si_live"}

    # act
    values = portainer.stack_values(env, environ)

    # assert
    assert values == {"HTTP_BIND": "127.0.0.1", "SMALLINVOICE_CLIENT_SECRET": "si_live"}
    assert "APP_TITLE" not in values, (
        "an optional name with no value is left OUT rather than sent as an empty string - sending \"\" "
        "and sending nothing are the same to that document today, and the day they differ the kernel "
        "would have chosen for it")


def test_an_absent_optional_value_does_not_fail_the_deployment() -> None:
    """The whole point of the second list: `deploy up` must work for an operator who has no Smallinvoice
    account at all, which is what their ticket #201 made possible in the first place."""
    # arrange
    env = _environment(required=("HTTP_BIND",),
                       optional=("SMALLINVOICE_CLIENT_SECRET", "TOGGL_API_TOKEN"))

    # act
    values = portainer.stack_values(env, {"HTTP_BIND": "127.0.0.1"})

    # assert
    assert values == {"HTTP_BIND": "127.0.0.1"}


def test_a_name_in_both_lists_is_refused_rather_than_ranked() -> None:
    """"Must have a value" and "may be absent" about one variable is not a precedence question with a
    right answer - it is a manifest that says two things, and the kernel picking one would decide it
    silently."""
    # arrange
    document = {"carriers": {"haus": {"proxmox": {"node": "pve", "kind": "lxc"},
                                      "portainer": {"url_from": "P"}}},
                "cd": {"environments": {"prod": {"backend": "portainer", "carrier": "haus", "stack": "s",
                                                 "required": ["TOGGL_API_TOKEN"],
                                                 "optional": ["TOGGL_API_TOKEN"]}},
                       "default": "prod"}}

    # act / assert
    with pytest.raises(ValueError) as refused:
        environments.parse_data(document, ("portainer",))

    message = str(refused.value)
    assert "TOGGL_API_TOKEN" in message and "One of the two lists is the answer" in message


def test_optional_alone_still_needs_somewhere_to_go() -> None:
    # arrange
    document = {"cd": {"environments": {"prod": {"backend": "portainer", "optional": ["APP_TITLE"]}},
                       "default": "prod"}}

    # act / assert
    with pytest.raises(ValueError) as refused:
        environments.parse_data(document, ("portainer",))

    assert "no deployment for those values to be given to" in str(refused.value)


# --- a private ghcr image Portainer cannot pull, refused before anything is deployed (si#785) --------

def _compose(*images: str) -> str:
    services = "\n".join(f"  s{n}:\n    image: \"{image}\"" for n, image in enumerate(images))
    return f"services:\n{services}\n"


def _registry_check(monkeypatch, compose: "str | None", answers: dict,
                    registries: object = ()) -> Creating:
    """The three things the check reads, replaced: the compose document, ghcr.io's anonymous token
    endpoint (an HTTP status per repository path, or the exception the request raised) and Portainer.

    `raising=False` on the two new seams is deliberate: on the code before si#785 they do not exist, and
    the red these tests showed first had to be "it deployed", not "the test could not patch".
    """
    asked: list[str] = []

    def token_status(path: str) -> int:
        asked.append(path)
        answer = answers[path]
        if isinstance(answer, Exception):
            raise answer
        return answer

    recorder = Creating({"Name": "app-prod", "EndpointId": 3, "Id": 9, "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)})
    recorder.answers["/registries"] = list(registries) if registries is not None else None
    recorder.asked = asked  # type: ignore[attr-defined]
    monkeypatch.setattr(portainer, "_request", recorder)
    monkeypatch.setattr(portainer, "_target_for", lambda env: (
        portainer.PortainerTarget("https://portainer.local", "t", 3, "app-prod"), REPOSITORY))
    monkeypatch.setattr(portainer, "_compose_text", lambda repository: compose, raising=False)
    monkeypatch.setattr(portainer, "_ghcr_token_status", token_status, raising=False)
    return recorder


def _deploy() -> int:
    return portainer.PortainerBackend().deploy(
        _environment(), deployment.Version(selector="1.4.0", tag="1.4.0", builds=False))


def _writes(recorder: Recorder) -> list:
    return [call for call in recorder.calls if call[0] != "GET"]


def test_a_private_ghcr_image_without_a_registry_entry_is_refused_before_anything_is_deployed(
        monkeypatch) -> None:
    """THE TICKET'S ACCEPTANCE, seen red first: before si#785 this deployed, and the stack then failed
    at container start with "unauthorized" - on the far side of the seam, after the stack existed."""
    # arrange
    recorder = _registry_check(
        monkeypatch, _compose("ghcr.io/acme/app:${SIMPLON_VERSION}"),
        {"acme/app": 401}, registries=[{"URL": "docker.io"}])

    # act / assert
    with pytest.raises(portainer.PortainerError) as refused:
        _deploy()

    message = str(refused.value)
    assert "ghcr.io/acme/app:1.4.0" in message
    assert "https://portainer.local" in message and "no registry entry for ghcr.io" in message
    assert "Registries" in message and "read:packages" in message, "the way out is named"
    assert _writes(recorder) == [], "nothing may be deployed before the check has refused"


def test_every_private_image_is_named_in_one_refusal(monkeypatch) -> None:
    """An operator repairing two images one run at a time is being made to do the kernel's work."""
    # arrange
    _registry_check(monkeypatch, _compose("ghcr.io/acme/api:1", "ghcr.io/acme/web:1"),
                    {"acme/api": 401, "acme/web": 401})

    # act / assert
    with pytest.raises(portainer.PortainerError) as refused:
        _deploy()

    assert "ghcr.io/acme/api:1" in str(refused.value) and "ghcr.io/acme/web:1" in str(refused.value)


def test_a_private_ghcr_image_is_deployed_when_portainer_holds_the_registry(monkeypatch) -> None:
    # arrange
    recorder = _registry_check(monkeypatch, _compose("ghcr.io/acme/app:1"), {"acme/app": 401},
                               registries=[{"URL": "ghcr.io"}])

    # act
    code = _deploy()

    # assert
    assert code == 0
    assert _sent(recorder, "POST")


def test_a_public_ghcr_image_is_not_refused_and_portainer_is_not_asked(monkeypatch) -> None:
    """Public means ghcr.io hands out an anonymous pull token - measured 2026-11-20 on a public package:
    200 and a token. Portainer needs no entry for it, so its registry list is not even read."""
    # arrange
    recorder = _registry_check(monkeypatch, _compose("ghcr.io/acme/app:1"), {"acme/app": 200})

    # act
    code = _deploy()

    # assert
    assert code == 0
    assert recorder.asked == ["acme/app"]  # type: ignore[attr-defined]
    assert ("GET", "/registries", None) not in recorder.calls


def test_an_image_from_another_registry_is_neither_probed_nor_refused(monkeypatch) -> None:
    # arrange
    recorder = _registry_check(
        monkeypatch, _compose("caddy:2-alpine", "docker.io/library/redis:7", "registry.example/acme/x:1",
                              "localhost:5000/x"), {})

    # act
    code = _deploy()

    # assert
    assert code == 0
    assert recorder.asked == []  # type: ignore[attr-defined]


@pytest.mark.parametrize("answer", [403, 500, OSError("ghcr.io unreachable")])
def test_a_probe_that_did_not_answer_is_neither_public_nor_private(monkeypatch, capsys, answer) -> None:
    """A FAILED PROBE IS NOT A RESULT. 403 is what ghcr.io answers for a name it does not serve
    (measured 2026-11-20, against a repository that does not exist); a 500 or no connection says
    nothing at all. None of them is "public" - the run says it could not tell, naming the image - and
    none is "private" either, so nothing is refused on it."""
    # arrange
    _registry_check(monkeypatch, _compose("ghcr.io/acme/app:1"), {"acme/app": answer})

    # act
    code = _deploy()

    # assert
    assert code == 0
    assert "could not tell whether ghcr.io/acme/app:1 is private" in capsys.readouterr().out


def test_a_portainer_that_cannot_say_what_it_holds_stops_the_deployment_as_unasked(monkeypatch) -> None:
    """Not asked is neither "registry present" nor "missing". The deployment stops - the same Portainer
    has to accept the stack next - and the sentence is that Portainer could not tell, not that an entry
    is missing."""
    # arrange
    recorder = _registry_check(monkeypatch, _compose("ghcr.io/acme/app:1"), {"acme/app": 401},
                               registries=None)

    # act / assert
    with pytest.raises(portainer.PortainerError) as stopped:
        _deploy()

    assert "cannot tell" in str(stopped.value)
    assert "no registry entry" not in str(stopped.value)
    assert _writes(recorder) == []


def test_an_image_written_with_variables_is_checked_as_the_stack_will_resolve_it(monkeypatch) -> None:
    """The compose document resolves its image against the values this deployment sends; the check reads
    it through the same values, so `${OWNER}` is not mistaken for a registry nobody can probe."""
    # arrange
    monkeypatch.setenv("OWNER", "acme")
    recorder = _registry_check(monkeypatch, _compose("${REG:-ghcr.io}/${OWNER}/app:${SIMPLON_VERSION}"),
                               {"acme/app": 401})

    # act / assert
    with pytest.raises(portainer.PortainerError, match="ghcr.io/acme/app:1.4.0"):
        portainer.PortainerBackend().deploy(
            _environment(required=("OWNER",)),
            deployment.Version(selector="1.4.0", tag="1.4.0", builds=False))

    assert recorder.asked == ["acme/app"]  # type: ignore[attr-defined]


def test_an_image_whose_registry_cannot_be_resolved_is_said_rather_than_skipped(monkeypatch, capsys) -> None:
    # arrange
    _registry_check(monkeypatch, _compose("${IMAGE}"), {})

    # act
    code = _deploy()

    # assert
    assert code == 0
    assert "${IMAGE}" in capsys.readouterr().out


def test_a_compose_document_not_in_this_checkout_is_said_rather_than_read_as_no_images(monkeypatch,
                                                                                      capsys) -> None:
    """The check reads the compose document out of THIS checkout, while Portainer clones the repository.
    Where the file is not here the check has nothing to read - which is not "no ghcr image"."""
    # arrange
    _registry_check(monkeypatch, None, {})

    # act
    code = _deploy()

    # assert
    assert code == 0
    said = capsys.readouterr().out
    assert "registry check did not run" in said and REPOSITORY.compose in said


@pytest.mark.parametrize("status, verdict", [(200, "public"), (401, "private"), (403, None), (500, None)])
def test_ghcrs_anonymous_token_answer_decides_the_visibility(monkeypatch, status, verdict) -> None:
    """The measurement of 2026-11-20, pinned: 200 for a public package, 401 "authentication required"
    for a private one, 403 "denied" for a name ghcr.io does not serve. Only the first two are verdicts."""
    # arrange
    monkeypatch.setattr(portainer, "_ghcr_token_status", lambda path: status, raising=False)

    # act
    seen, _why = portainer.ghcr_visibility("acme/app")

    # assert
    assert seen == verdict


# --- the registry entry created from the environment (si#783) ----------------------------------------

#: A token-shaped value that must reach Portainer's request body and nowhere else.
GHCR_TOKEN = "ghp_readpackages_never_printed"


class Registering(Creating):
    """A Portainer that holds no ghcr.io entry until `POST /registries` creates one.

    `Creating` answers every POST by making the stack exist, which would turn the deployment that follows
    a registry write into a redeploy; this one keeps the two apart, so the test can see both writes.
    """

    def __init__(self, created: dict, answer: object = "registry") -> None:
        super().__init__(created)
        self.answers["/registries"] = [{"URL": "docker.io"}]
        self._answer = answer

    def __call__(self, target, method: str, path: str, body: dict | None = None) -> object:
        if method == "POST" and path == "/registries":
            self.calls.append((method, path, body))
            if self._answer != "registry":
                return self._answer
            entry = {"Id": 4, "Name": body["Name"], "URL": body["URL"], "Type": body["Type"]}
            self.answers["/registries"] = [*self.answers["/registries"], entry]
            return entry
        return super().__call__(target, method, path, body)


def _registering(monkeypatch, environ: dict, answer: object = "registry") -> Registering:
    recorder = Registering({"Name": "app-prod", "EndpointId": 3, "Id": 9, "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)},
                           answer)
    for name in ("HAUS_GHCR_USER", "HAUS_GHCR_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(portainer, "_request", recorder)
    monkeypatch.setattr(portainer, "_target_for", lambda env: (
        portainer.PortainerTarget.from_carrier(
            CARRIER, "app-prod", {"HAUS_URL": "https://portainer.local", "HAUS_TOKEN": "t"}),
        REPOSITORY))
    monkeypatch.setattr(portainer, "_compose_text", lambda repository: _compose("ghcr.io/acme/app:1"))
    monkeypatch.setattr(portainer, "_ghcr_token_status", lambda path: 401)
    return recorder


def test_a_missing_entry_is_created_from_the_environment_and_the_stack_then_deployed(monkeypatch,
                                                                                      capsys) -> None:
    """THE TICKET: with a read:packages token exported under the carrier's prefix, the entry si#785
    refused on is created through Portainer's API, and the deployment goes on. The body is Portainer CE
    2.45.0's `registryCreatePayload` with Type 3 (custom): CE's create handler accepts types 1-7 only, so
    the GitHub type (8) is not creatable there."""
    # arrange
    recorder = _registering(monkeypatch, {"HAUS_GHCR_USER": "acme-bot", "HAUS_GHCR_PASSWORD": GHCR_TOKEN})

    # act
    code = _deploy()

    # assert
    assert code == 0
    writes = _writes(recorder)
    assert writes[0] == ("POST", "/registries", {
        "Name": "ghcr.io", "Type": 3, "URL": "ghcr.io", "Authentication": True,
        "Username": "acme-bot", "Password": GHCR_TOKEN}), "the entry comes first"
    assert writes[1][1].startswith("/stacks"), "and the stack after it"
    said = capsys.readouterr()
    assert "ghcr.io" in said.out and "acme-bot" in said.out
    assert GHCR_TOKEN not in said.out + said.err, "the token is never printed"


def test_without_the_token_the_refusal_stays_and_names_the_variables(monkeypatch) -> None:
    """A missing capability is absent, never faked: no token, no entry, and the refusal says which two
    variables would have made one."""
    # arrange
    recorder = _registering(monkeypatch, {})

    # act / assert
    with pytest.raises(portainer.PortainerError) as refused:
        _deploy()

    message = str(refused.value)
    assert "no registry entry for ghcr.io" in message
    assert "HAUS_GHCR_USER" in message and "HAUS_GHCR_PASSWORD" in message and "read:packages" in message
    assert "si#783 will" not in message, "the promise is kept, so it is no longer made"
    assert _writes(recorder) == []


def test_half_a_registry_credential_creates_nothing_and_names_the_half_that_is_missing(monkeypatch) -> None:
    # arrange
    recorder = _registering(monkeypatch, {"HAUS_GHCR_USER": "acme-bot"})

    # act / assert
    with pytest.raises(portainer.PortainerError) as refused:
        _deploy()

    assert "HAUS_GHCR_PASSWORD is not set" in str(refused.value)
    assert _writes(recorder) == []


def test_an_existing_entry_is_not_created_a_second_time(monkeypatch) -> None:
    # arrange
    recorder = _registering(monkeypatch, {"HAUS_GHCR_USER": "acme-bot", "HAUS_GHCR_PASSWORD": GHCR_TOKEN})
    recorder.answers["/registries"] = [{"URL": "ghcr.io"}]

    # act
    code = _deploy()

    # assert
    assert code == 0
    assert not [call for call in recorder.calls if call[:2] == ("POST", "/registries")]


def test_an_answer_that_is_not_the_created_entry_stops_the_deployment(monkeypatch) -> None:
    """A 200 with no entry in it is not "created": the stack would fail at start exactly as before, so the
    run stops here and says so."""
    # arrange
    recorder = _registering(monkeypatch, {"HAUS_GHCR_USER": "acme-bot", "HAUS_GHCR_PASSWORD": GHCR_TOKEN},
                            answer=None)

    # act / assert
    with pytest.raises(portainer.PortainerError) as stopped:
        _deploy()

    assert "POST /registries" in str(stopped.value) and GHCR_TOKEN not in str(stopped.value)
    assert [call[1] for call in _writes(recorder)] == ["/registries"], "no stack after a failed entry"


def test_the_carrier_names_where_the_registry_credential_is_read_from() -> None:
    # act
    target = portainer.PortainerTarget.from_carrier(
        CARRIER, "app-prod", {"HAUS_URL": "https://p", "HAUS_TOKEN": "t"})

    # assert
    assert target.registry_from == "HAUS_GHCR"


def test_the_entry_reaches_a_listening_server_as_portainer_reads_it() -> None:
    """A STUB, AND ONLY THAT: a local HTTP server stands in for Portainer and records the one request.
    It proves the real `urllib` path - URL, verb, `X-API-Key`, JSON body - and nothing about whether a
    real Portainer accepts the body or whether the entry then lets a private image pull. That is the
    ticket's acceptance and was not measured here."""
    import http.server
    import json
    import threading

    seen: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            seen["method"] = self.command
            seen["path"] = self.path
            seen["key"] = self.headers.get("X-API-Key")
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            reply = json.dumps({"Id": 4, "Name": "ghcr.io", "URL": "ghcr.io", "Type": 3}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *args) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    try:
        # act
        portainer.create_registry(
            portainer.PortainerTarget(f"http://127.0.0.1:{server.server_port}", "ptr_key", 3, "s"),
            "acme-bot", GHCR_TOKEN)
    finally:
        thread.join(timeout=10)
        server.server_close()

    # assert
    assert seen["method"] == "POST" and seen["path"] == "/api/registries"
    assert seen["key"] == "ptr_key"
    assert seen["body"] == {"Name": "ghcr.io", "Type": 3, "URL": "ghcr.io", "Authentication": True,
                            "Username": "acme-bot", "Password": GHCR_TOKEN}


# --- who can read the stack's stored environment (si#840, 3b) ----------------------------------------
#
# Portainer keeps a stack's environment in clear. Measured on si#840 against Portainer CE 2.45.0: a stack
# the admin's API key created answers `ResourceControl: {AdministratorsOnly: true, Public: false}`, a
# standard user is denied it, and once it is public the standard user reads every value. The answers below
# are those shapes.

def _stack(control: "dict | None") -> dict:
    stack: dict = {"Name": "app-prod", "EndpointId": 3, "Id": 9, "Status": portainer.STATUS_UP, "GitConfig": git_config(REPOSITORY)}
    if control is not None:
        stack["ResourceControl"] = control
    return stack


ADMINS_ONLY = {"AdministratorsOnly": True, "Public": False, "UserAccesses": [], "TeamAccesses": []}


def test_an_administrators_only_stack_says_nothing(monkeypatch, capsys, target) -> None:
    # arrange
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": [_stack(ADMINS_ONLY)]}))

    # act
    portainer.check_stack_access(target, _environment(required=("TOKEN",), secret=("TOKEN",)))

    # assert
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("control, readers", [
    ({"AdministratorsOnly": False, "Public": True}, "every Portainer user (the stack is public)"),
    ({"AdministratorsOnly": False, "Public": False, "UserAccesses": [{"UserId": 2}], "TeamAccesses": []},
     "1 user(s)"),
    ({"AdministratorsOnly": False, "Public": False, "UserAccesses": [], "TeamAccesses": [{"TeamId": 1}]},
     "1 team(s)"),
])
def test_a_stack_opened_beyond_the_administrators_is_a_warning_that_says_to_whom(monkeypatch, capsys,
                                                                                 target, control,
                                                                                 readers) -> None:
    # arrange
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": [_stack(control)]}))

    # act
    portainer.check_stack_access(target, _environment(required=("TOKEN",), secret=("TOKEN",)))

    # assert
    out = capsys.readouterr().out
    assert "stack app-prod on https://portainer.local is not administrators-only" in out
    assert f"{readers} can read its environment, which holds the value(s) of TOKEN in clear" in out
    assert out.count("\n") == 1, "one line"


@pytest.mark.parametrize("answer, why", [
    (portainer.PortainerError("Portainer answered 403 to GET /stacks: denied"), "Portainer answered 403"),
    ([], "it was not found"),
    ([_stack(None)], "Portainer reported no resource control for it"),
])
def test_a_read_that_could_not_answer_says_it_could_not_tell(monkeypatch, capsys, target, answer,
                                                            why) -> None:
    """Not silence: "could not tell" is not "administrators-only"."""
    # arrange
    def request(*_args, **_kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(portainer, "_request", request)

    # act
    portainer.check_stack_access(target, _environment(required=("TOKEN",), secret=("TOKEN",)))

    # assert
    out = capsys.readouterr().out
    assert "could not tell who can read stack app-prod's environment, which holds the value(s) of TOKEN" in out
    assert why in out


def test_a_stack_of_plain_values_is_not_asked_about(monkeypatch, target) -> None:
    # arrange
    recorder = Recorder({"/stacks": [_stack({"Public": True})]})
    monkeypatch.setattr(portainer, "_request", recorder)

    # act
    portainer.check_stack_access(target, _environment(required=("PORT",)))

    # assert
    assert recorder.calls == []


def test_deploy_up_asks_after_the_stack_is_deployed(monkeypatch, capsys) -> None:
    # arrange
    monkeypatch.setenv("TOKEN", "canary-840-token")
    monkeypatch.setattr(portainer, "_target_for",
                        lambda env: (portainer.PortainerTarget("u", "t", 3, "app-prod"), REPOSITORY))
    monkeypatch.setattr(portainer, "deploy_from_repository", lambda *a, **k: "created")
    monkeypatch.setattr(portainer, "check_registry_access", lambda *args: None)
    monkeypatch.setattr(portainer, "_request", Recorder({"/stacks": [_stack({"Public": True})]}))

    # act
    portainer.PortainerBackend().deploy(_environment(required=("TOKEN",), secret=("TOKEN",)),
                                        deployment.Version(selector="1.4.0", tag="1.4.0", builds=False))

    # assert
    out = capsys.readouterr().out
    assert out.index("created") < out.index("is not administrators-only")
