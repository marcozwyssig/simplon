"""The real npm, Maven, Gradle and NuGet led to a package server, one small package each (si#1054).

THE SERVER IS A STAND-IN (`packageforward`): the real Nexus gives out no file before a person has accepted its licence, and no test does
that. It hands on what the public registries answer, below Nexus' addresses. So what is measured is the tools: whether each takes the
generated file, what it does with a wrong byte, and what it leaves in the tree. A download through a real Nexus is NOT measured here.

ITS CERTIFICATE IS ITS OWN, so the products here trust it by a setting of theirs, and the kernel's question is told to look past it. That a
certificate nobody trusts is no server has a test of its own.

Skipped without docker. Needs the internet, as the registries are the real ones.

AAA throughout.
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import types
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest

from conftest import docker_is_usable
from simplon.adapters import nexusclient
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import buildcopy, image, packageserver, toolchain

pytestmark = pytest.mark.skipif(not docker_is_usable(), reason="no docker daemon here to run the tools on")

PYTHON, NODE = "python:3.12-slim", "node:26.13.0-alpine"
MAVEN, GRADLE, OLD_GRADLE = "maven:3.9-eclipse-temurin-21-alpine", "gradle:9.7.1-jdk21", "gradle:5.6.4-jdk11"
DOTNET = "mcr.microsoft.com/dotnet/sdk:9.0"
MANIFEST = """
product: demo
words: 2
artifacts:
  app: {{ kind: image, local: "{tag}", dockerfile: Dockerfile, context: . }}
ci:
  build:
    tasks:
      made: {{ command: "toolchain:run", with: {{ image: "x:1", argv: [sh] }} }}
"""


def _docker(*argv: str) -> str:
    return subprocess.run(["docker", *argv], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(scope="module")
def servers(tmp_path_factory):
    """The stand-in over https, on docker's default network, by its number there."""
    here = tmp_path_factory.mktemp("server")
    here.chmod(0o755)
    (here / "forward.py").write_bytes((Path(__file__).parent / "packageforward.py").read_bytes())
    name = f"si1054-{uuid.uuid4().hex[:8]}"
    _docker("run", "-d", "--rm", "--name", name, "-v", f"{here}:/here", PYTHON, "sleep", "3600")
    try:
        number = _docker("inspect", "--format", "{{.NetworkSettings.Networks.bridge.IPAddress}}", name)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=packages", "-addext",
                        f"subjectAltName=IP:{number}", "-keyout", str(here / "key.pem"), "-out", str(here / "cert.pem")],
                       check=True, capture_output=True)
        found = types.SimpleNamespace(here=here, https=f"https://{number}:8443")
        _docker("exec", "-d", name, "python", "/here/forward.py", "/here", found.https, json.dumps(nexusclient.PROBES))
        until = time.monotonic() + 120
        while not (here / "ready").exists():
            assert time.monotonic() < until, "the stand-in did not start"
            time.sleep(0.5)
        yield found
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


@pytest.fixture
def lab(servers, tmp_path, monkeypatch):
    """A product in a git repository, on a machine that names the server."""
    root = tmp_path / "tree"
    root.mkdir()
    tag = f"si1054-{uuid.uuid4().hex[:8]}:dev"
    (root / "demo.yaml").write_text(MANIFEST.format(tag=tag), encoding="utf-8")
    (root / "ca.pem").write_bytes((servers.here / "cert.pem").read_bytes())
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, root / "demo.yaml"))
    monkeypatch.setattr(packageserver, "_ASK", packageserver._ASK.replace("curl -sS", "curl -k -sS"))
    monkeypatch.delenv(buildcopy.ENV, raising=False)
    monkeypatch.setenv(nexusclient.VARIABLE, servers.https)
    for leftover in ("asked", "mode"):
        (servers.here / leftover).unlink(missing_ok=True)
    yield types.SimpleNamespace(root=root, server=servers, mode=servers.here / "mode", tag=tag)
    subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)


def _asked(lab) -> str:
    """What the tool asked the server for, without the kernel's own questions."""
    asked = lab.server.here / "asked"
    lines = asked.read_text(encoding="utf-8").splitlines() if asked.exists() else []
    return "\n".join(line for line in lines if line.split("/", 3)[3] not in nexusclient.PROBES.values())


CENTRAL = "https://repo.maven.apache.org/maven2/junit/junit/4.13.2/junit-4.13.2.pom"
_patience = [90.0]


def _central_answers(tool: str) -> None:
    """Maven Central refuses a network for a while that has asked it often (429). That says nothing about the tools: it is waited for,
    once in a run, and then the test is skipped with the reason."""
    while tool in (MAVEN, GRADLE, OLD_GRADLE):
        try:
            urllib.request.urlopen(CENTRAL, timeout=30).close()
            return
        except urllib.error.HTTPError as refused:
            if refused.code != 429:
                raise
        except urllib.error.URLError as unreachable:
            # a name server that drops a question now and then says nothing about the tools either; one that stays silent is a failure
            if not isinstance(unreachable.reason, socket.gaierror) or _patience[0] <= 0:
                raise
            _patience[0] -= 10
            time.sleep(10)
            continue
        if _patience[0] <= 0:
            pytest.skip("Maven Central refuses this network for now: 429 Too Many Requests")
        _patience[0] -= 10
        time.sleep(10)


def _run(tool: str, *argv: str, network: "str | None" = None, **env: str) -> int:
    _central_answers(tool)
    return toolchain.run_toolchain(types.SimpleNamespace(command_path="./demo.sh build made"), image=tool, argv=list(argv), env=env,
                                   network=network)


def _without_server(tool: str, *argv: str, **env: str) -> int:
    with pytest.MonkeyPatch.context() as patched:
        patched.delenv(nexusclient.VARIABLE)
        return _run(tool, *argv, **env)


def _loaded(fill, tool: str, *argv: str, **env: str) -> bool:
    """Whether `fill` (`_run` or `_without_server`) loaded what a test only needs to begin with. Asked a second time, because the internet may
    not answer once, and that is not what the test is about. What a test measures is run once."""
    return any(fill(tool, *argv, **env) == 0 for _ in range(2))


# --- npm --------------------------------------------------------------------------------------------------------

LOCK = {"name": "demo", "version": "1.0.0", "lockfileVersion": 3, "requires": True, "packages": {
    "": {"name": "demo", "version": "1.0.0", "dependencies": {"is-odd": "3.0.1"}},
    "node_modules/is-number": {"version": "6.0.0", "resolved": "https://registry.npmjs.org/is-number/-/is-number-6.0.0.tgz",
                               "integrity": "sha512-Wu1VHeILBK8KAWJUAiSZQX94GmOE45Rg6/538fKwiloUu21KncEkYGPqob2oSZ5mUT73vLGrHQjKw3KMPwfDzg=="},
    "node_modules/is-odd": {"version": "3.0.1", "resolved": "https://registry.npmjs.org/is-odd/-/is-odd-3.0.1.tgz",
                            "integrity": "sha512-CQpnWPrDwmP1+SMHXZhtLtJv90yiyVfluGsX5iNCVkrhQtU3TQHsUWPG9wkdk9Lgd5yNpAg9jQEo90CBaXgWMA==",
                            "dependencies": {"is-number": "^6.0.0"}}}}


def _npm(root: Path, lock: bool = True) -> None:
    (root / "package.json").write_text(json.dumps({"name": "demo", "version": "1.0.0", "dependencies": {"is-odd": "3.0.1"}}))
    (root / ".npmrc").write_text("fetch-retries=0\n")  # npm waits up to a minute between two tries
    if lock:
        (root / "package-lock.json").write_text(json.dumps(LOCK))


TRUST = {"NODE_EXTRA_CA_CERTS": "/work/ca.pem"}


def test_npm_ci_loads_through_the_server_and_leaves_the_lock_file_alone(lab):
    # arrange
    _npm(lab.root)

    # act
    rc = _run(NODE, "npm", "ci", "--no-audit", **TRUST)

    # assert
    assert rc == 0 and (lab.root / "node_modules" / "is-number" / "package.json").is_file()
    assert "/repository/npm/is-odd/-/is-odd-3.0.1.tgz" in _asked(lab)
    assert json.loads((lab.root / "package-lock.json").read_text()) == LOCK


def test_npm_ci_stops_at_a_wrong_byte(lab, capfd):
    # arrange
    _npm(lab.root)
    lab.mode.write_text("spoil")

    # act
    rc = _run(NODE, "npm", "ci", "--no-audit", **TRUST)

    # assert
    said = "".join(capfd.readouterr())
    assert rc != 0 and "EINTEGRITY" in said and lab.server.https in said


@pytest.mark.parametrize("filled_by_the_server", [True, False])
def test_npm_ci_finds_offline_what_either_loaded(lab, filled_by_the_server):
    # arrange
    _npm(lab.root)
    fill = _run if filled_by_the_server else _without_server
    assert _loaded(fill, NODE, "npm", "ci", "--no-audit", **TRUST)
    assert bool(_asked(lab)) is filled_by_the_server

    # act / assert
    assert _run(NODE, "npm", "ci", "--no-audit", "--offline", network="none") == 0


def test_npm_with_a_login_for_npmjs_goes_there(lab, capfd):
    # arrange
    _npm(lab.root)
    (lab.root / ".npmrc").write_text("//registry.npmjs.org/:always-auth=false\n")

    # act
    rc = _run(NODE, "npm", "ci", "--no-audit")

    # assert
    assert rc == 0 and _asked(lab) == "" and ".npmrc holds a login" in capfd.readouterr().out


def test_npm_install_that_writes_the_address_into_the_lock_file_is_red(lab, capfd):
    # arrange
    _npm(lab.root, lock=False)

    # act
    rc = _run(NODE, "npm", "install", "--no-audit", **TRUST)

    # assert
    assert rc == 1 and "stands in package-lock.json " in capfd.readouterr().err


def test_a_registry_in_the_products_own_npmrc_wins(lab):
    # arrange
    _npm(lab.root)
    (lab.root / ".npmrc").write_text("registry=https://registry.npmjs.org/\n")

    # act
    rc = _run(NODE, "npm", "ci", "--no-audit")

    # assert
    assert rc == 0 and _asked(lab) == ""


def test_a_certificate_nobody_trusts_is_no_server(lab, monkeypatch, capfd):
    # arrange: the kernel's question as it is shipped
    _npm(lab.root)
    monkeypatch.setattr(packageserver, "_ASK", packageserver._ASK.replace("curl -k -sS", "curl -sS"))

    # act
    rc = _run(NODE, "npm", "ci", "--no-audit")

    # assert
    said = capfd.readouterr().out
    assert rc == 0 and _asked(lab) == "" and "SSL certificate problem" in said and "could not be asked" not in said
    assert "so npm loads from the internet" in said


def test_a_server_that_is_gone_costs_one_line(lab, monkeypatch, capfd):
    # arrange
    _npm(lab.root)
    monkeypatch.setenv(nexusclient.VARIABLE, "https://no-such-server.invalid")

    # act
    rc = _run(NODE, "npm", "ci", "--no-audit")

    # assert
    said = capfd.readouterr().out
    assert rc == 0 and said.count("so npm loads from the internet") == 1 and "(curl: (6) Could not resolve host: no-such-server.invalid)" in said


def test_a_server_that_gives_its_one_file_and_no_more_stops_the_command_and_not_a_preparation(lab, capfd):
    # arrange
    _npm(lab.root)
    lab.mode.write_text("probe")
    npm = ["npm", "ci", "--no-audit"]
    direct = types.SimpleNamespace(command_path="./demo.sh build made")

    # act
    red = toolchain.run_toolchain(direct, image=NODE, argv=npm, env=TRUST)
    green = toolchain.run_toolchain(direct, image=NODE, argv=["node", "-e", "require('is-odd')"], env=TRUST, prepare={
        "argv": npm, "inputs": ["package-lock.json"], "makes": ["node_modules"]})

    # assert
    said = capfd.readouterr()
    assert red != 0 and lab.server.https in said.err
    assert green == 0 and "It runs once more, from the internet" in said.out


# --- Maven and Gradle -------------------------------------------------------------------------------------------

POM = """<project><modelVersion>4.0.0</modelVersion><groupId>d</groupId><artifactId>d</artifactId><version>1</version>
<packaging>pom</packaging><dependencyManagement><dependencies><dependency><groupId>org.junit</groupId><artifactId>junit-bom</artifactId>
<version>5.11.4</version><type>pom</type><scope>import</scope></dependency></dependencies></dependencyManagement></project>"""
STORE = "-Djavax.net.ssl.trustStore=/work/ca.p12 -Djavax.net.ssl.trustStorePassword=changeit"


def _java_trusts(lab, tool: str) -> None:
    """The certificate beside the public ones, since what does not come from the server still loads."""
    done = subprocess.run(["docker", "run", "--rm", "-v", f"{lab.root}:/work", "--entrypoint", "sh", tool, "-c",
                           "cp $(find / -name cacerts -path '*security*' 2>/dev/null | head -1) /work/ca.p12 && chmod 666 /work/ca.p12 && "
                           "keytool -importcert -noprompt -alias si1054 -file /work/ca.pem -keystore /work/ca.p12 -storepass changeit"],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("line", [["mvn", "-B", "validate"], ["sh", "-c", "mvn -B validate"]])
def test_maven_loads_through_the_server(lab, line):
    # arrange
    _java_trusts(lab, MAVEN)
    (lab.root / "pom.xml").write_text(POM)

    # act
    rc = _run(MAVEN, *line, MAVEN_OPTS=f"{STORE} -Dmaven.repo.local=/tmp/m2")

    # assert
    assert rc == 0 and "/repository/maven-central/org/junit/junit-bom/5.11.4/junit-bom-5.11.4.pom" in _asked(lab)


@pytest.mark.parametrize("filled_by_the_server", [True, False])
@pytest.mark.parametrize(("line", "network"), [(["mvn", "-B", "-o", "validate"], None), (["mvn", "-B", "-o", "validate"], "none"),
                                               (["sh", "-c", "mvn -B -o validate"], None)])
def test_maven_finds_offline_what_either_loaded(lab, filled_by_the_server, line, network):
    # arrange
    _java_trusts(lab, MAVEN)
    (lab.root / "pom.xml").write_text(POM)
    kept = {"MAVEN_OPTS": f"{STORE} -Dmaven.repo.local=/work/build/m2"}
    assert _loaded(_run if filled_by_the_server else _without_server, MAVEN, "mvn", "-B", "validate", **kept)
    assert bool(_asked(lab)) is filled_by_the_server

    # act / assert
    assert _run(MAVEN, *line, network=network, **kept) == 0


def test_mavens_own_settings_named_in_its_config_win(lab, capfd):
    # arrange
    (lab.root / "pom.xml").write_text(POM)
    (lab.root / ".mvn").mkdir()
    (lab.root / ".mvn" / "maven.config").write_text("-s\nmine.xml\n")
    (lab.root / "mine.xml").write_text("<settings><mirrors><mirror><id>mine</id><mirrorOf>*</mirrorOf>"
                                       "<url>https://repo1.maven.org/maven2</url></mirror></mirrors></settings>")

    # act
    rc = _run(MAVEN, "mvn", "-B", "validate", MAVEN_OPTS="-Dmaven.repo.local=/tmp/m2")

    # assert
    said = capfd.readouterr().out
    assert rc == 0 and _asked(lab) == "" and "Downloaded from mine" in said and "maven.config names Maven settings of its own" in said


SETTINGS = "rootProject.name = 'demo'\n"
BUILD = """plugins {{ id 'java' {plugin} }}
repositories {{ mavenCentral() }}
dependencies {{ implementation 'org.hamcrest:hamcrest:2.2' }}
tasks.register('load') {{ def got = configurations.runtimeClasspath; doLast {{ println "GOT " + got.files*.name }} }}
"""
PLUGIN = "; id 'io.spring.dependency-management' version '1.1.7'"


def _gradle(lab, plugin: str = "", settings: str = SETTINGS) -> None:
    (lab.root / "settings.gradle").write_text(settings)
    (lab.root / "build.gradle").write_text(BUILD.format(plugin=plugin))
    (lab.root / ".gitignore").write_text("build/\n.gradle/\n")


@pytest.mark.parametrize("settings", [SETTINGS, "pluginManagement { repositories { gradlePluginPortal() } }\n"
                                      "dependencyResolutionManagement { repositories { mavenCentral() } }\n" + SETTINGS])
def test_gradle_loads_packages_and_plugins_through_the_server(lab, settings):
    # arrange
    _java_trusts(lab, GRADLE)
    _gradle(lab, PLUGIN, settings)

    # act
    rc = _run(GRADLE, "gradle", "-q", "--no-daemon", "load", GRADLE_OPTS=STORE, GRADLE_USER_HOME="/tmp/g")

    # assert
    asked = _asked(lab)
    assert rc == 0 and "/repository/maven-central/org/hamcrest/hamcrest/2.2/hamcrest-2.2.jar" in asked
    assert "/repository/gradle-plugins/io/spring/dependency-management/" in asked


@pytest.mark.parametrize("login", ["credentials { username = 'me'; password = 'secret' }",
                                   "credentials(HttpHeaderCredentials) { name = 'X-Me'; value = 'secret' }\n"
                                   "authentication { header(HttpHeaderAuthentication) }"])
def test_gradle_with_a_login_for_maven_central_goes_there(lab, capfd, login):
    # arrange: the plugin still comes from the server
    _java_trusts(lab, GRADLE)
    _gradle(lab, PLUGIN)
    text = (lab.root / "build.gradle").read_text()
    (lab.root / "build.gradle").write_text(text.replace("mavenCentral()", f"mavenCentral {{\n{login}\n}}"))

    # act
    rc = _run(GRADLE, "gradle", "-q", "--no-daemon", "load", GRADLE_OPTS=STORE, GRADLE_USER_HOME="/tmp/g")

    # assert
    asked = _asked(lab)
    assert rc == 0 and "org/hamcrest/hamcrest/2.2/" not in asked and "/repository/gradle-plugins/" in asked
    assert "".join(capfd.readouterr()).count("has a login") == 1


KEPT = {"GRADLE_OPTS": STORE, "GRADLE_USER_HOME": "/work/build/g"}


@pytest.mark.parametrize("filled_by_the_server", [True, False])
@pytest.mark.parametrize("named_in_the_settings", [True, False])
def test_gradle_finds_offline_what_either_loaded(lab, filled_by_the_server, named_in_the_settings):
    # arrange
    _java_trusts(lab, GRADLE)
    _gradle(lab, PLUGIN, "pluginManagement { repositories { gradlePluginPortal() } }\n"
                         "dependencyResolutionManagement { repositories { mavenCentral() } }\n" + SETTINGS
            if named_in_the_settings else SETTINGS)
    load = ["gradle", "-q", "--no-daemon", "load"]
    assert _loaded(_run if filled_by_the_server else _without_server, GRADLE, *load, **KEPT)
    assert bool(_asked(lab)) is filled_by_the_server

    # act: as a line of its own, in a shell, without a network, and on a machine that names no server
    rcs = [_run(GRADLE, *load, "--offline", **KEPT), _run(GRADLE, "sh", "-c", " ".join([*load, "--offline"]), **KEPT),
           _run(GRADLE, *load, network="none", **KEPT), _run(GRADLE, "sh", "-c", " ".join(load), network="none", **KEPT),
           _without_server(GRADLE, *load, "--offline", **KEPT)]

    # assert
    assert rcs == [0] * 5


def test_gradle_finds_offline_what_the_server_gave_when_only_its_cache_was_kept(lab):
    # arrange
    _java_trusts(lab, GRADLE)
    _gradle(lab, PLUGIN)
    load = ["gradle", "-q", "--no-daemon", "load"]
    assert _loaded(_run, GRADLE, *load, **KEPT)
    [script] = (lab.root / "build" / "g" / "init.d").iterdir()
    script.unlink()

    # act / assert
    assert _run(GRADLE, *load, "--offline", **KEPT) == 0


def test_gradle_stops_at_a_wrong_byte_when_the_product_keeps_sums(lab, capfd):
    # arrange: the sums as Gradle writes them itself, from the internet
    _java_trusts(lab, GRADLE)
    _gradle(lab, PLUGIN)
    home = {"GRADLE_OPTS": STORE, "GRADLE_USER_HOME": "/tmp/g"}
    assert _loaded(_without_server, GRADLE, "gradle", "-q", "--no-daemon", "--write-verification-metadata", "sha256", "load", **home)
    lab.mode.write_text("spoil")

    # act
    rc = _run(GRADLE, "gradle", "-q", "--no-daemon", "load", **home)

    # assert
    assert rc != 0 and "Dependency verification failed" in "".join(capfd.readouterr())


def test_a_gradle_that_is_too_old_loads_from_the_internet_and_says_so(lab, capfd):
    # arrange
    _gradle(lab)

    # act
    rc = _run(OLD_GRADLE, "gradle", "-q", "--no-daemon", "load", GRADLE_USER_HOME="/tmp/g")

    # assert
    assert rc == 0 and _asked(lab) == "" and "this Gradle is older than 6.4" in "".join(capfd.readouterr())


# --- NuGet ------------------------------------------------------------------------------------------------------

PROJECT = """<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net9.0</TargetFramework></PropertyGroup>
<ItemGroup><PackageReference Include="Newtonsoft.Json" Version="13.0.3" /></ItemGroup></Project>"""


def _public_certificates() -> str:
    found = subprocess.run([sys.executable, "-c", "import ssl; print(ssl.get_default_verify_paths().cafile or "
                            "'/etc/ssl/certs/ca-certificates.crt')"], capture_output=True, text=True, check=True)
    return Path(found.stdout.strip()).read_text()


@pytest.mark.parametrize("config", ["", '<configuration><packageSources><clear/><add key="public" '
                                    'value="https://api.nuget.org/v3/index.json"/></packageSources></configuration>'])
def test_nuget_loads_through_the_server_and_the_products_file_stays(lab, config):
    # arrange
    (lab.root / "demo.csproj").write_text(PROJECT)
    (lab.root / ".gitignore").write_text("build/\nobj/\n")
    if config:
        (lab.root / "nuget.config").write_text(config)
    (lab.root / "all.pem").write_text(_public_certificates() + (lab.root / "ca.pem").read_text())

    # act
    rc = _run(DOTNET, "dotnet", "restore", SSL_CERT_FILE="/work/all.pem", NUGET_PACKAGES="/tmp/n")

    # assert
    assert rc == 0 and "/repository/nuget/v3/content/0/newtonsoft.json/13.0.3/newtonsoft.json.13.0.3.nupkg" in _asked(lab)
    assert not config or (lab.root / "nuget.config").read_text() == config


def test_nuget_loads_the_packs_of_the_sdk_through_the_server_too(lab):
    # arrange: a program for an older .NET than the SDK's, with its runtime in it
    (lab.root / "demo.csproj").write_text(PROJECT.replace("net9.0", "net8.0").replace("</PropertyGroup>",
                                          "<OutputType>Exe</OutputType><SelfContained>true</SelfContained></PropertyGroup>"))
    (lab.root / ".gitignore").write_text("build/\nobj/\n")
    (lab.root / "all.pem").write_text(_public_certificates() + (lab.root / "ca.pem").read_text())

    # act
    rc = _run(DOTNET, "dotnet", "restore", "-r", "linux-x64", SSL_CERT_FILE="/work/all.pem", NUGET_PACKAGES="/tmp/n")

    # assert
    asked = _asked(lab)
    assert rc == 0
    for pack in ("microsoft.netcore.app.ref", "microsoft.netcore.app.runtime.linux-x64"):
        assert f"/repository/nuget/v3/content/0/{pack}/8.0." in asked


def test_nuget_is_led_until_the_product_adds_a_source_of_its_own(lab, capfd):
    # arrange: without NuGet's cache of downloads, which would hide who is asked
    restore = ["dotnet", "restore", "--force", "--no-http-cache"]
    (lab.root / "demo.csproj").write_text(PROJECT)
    (lab.root / ".gitignore").write_text("build/\nobj/\n")
    (lab.root / "all.pem").write_text(_public_certificates() + (lab.root / "ca.pem").read_text())
    trust = {"SSL_CERT_FILE": "/work/all.pem"}

    # act: the first run writes NuGet's own file into the home
    first = _run(DOTNET, *restore, NUGET_PACKAGES="/tmp/n", **trust)
    (lab.server.here / "asked").unlink()
    second = _run(DOTNET, *restore, NUGET_PACKAGES="/tmp/n", **trust)
    led = _asked(lab)
    (lab.server.here / "asked").unlink()
    added = _run(DOTNET, "dotnet", "nuget", "add", "source", "/work/mine", "--name", "mine", **trust)
    (lab.root / "mine").mkdir()
    third = _run(DOTNET, *restore, NUGET_PACKAGES="/tmp/n", **trust)

    # assert
    assert [first, second, added, third] == [0] * 4 and "/repository/nuget/" in led and _asked(lab) == ""
    assert "git ignores build/home/.nuget/NuGet/NuGet.Config" in capfd.readouterr().out


# --- build:image ------------------------------------------------------------------------------------------------


def test_a_build_on_the_kernels_builder_loads_through_the_server_too(lab, monkeypatch):
    # arrange: its RUN lines are on the machine's network, and so is the question
    _npm(lab.root)
    text = (lab.root / "demo.yaml").read_text(encoding="utf-8")
    (lab.root / "demo.yaml").write_text(text.replace(f'local: "{lab.tag}"', 'registry: "example.invalid", repository: demo, tag: "1.0", '
                                                     f'platforms: ["{image._native_platform()}"]'), encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", lab.root, lab.root / "demo.yaml"))
    (lab.root / "Dockerfile").write_text(
        f"FROM {NODE}\nWORKDIR /app\nCOPY ca.pem package.json package-lock.json ./\n"
        f"RUN --mount=type=secret,id=simplon-npm,target=/usr/local/etc/npmrc NODE_EXTRA_CA_CERTS=/app/ca.pem npm ci --no-audit # {lab.tag}\n")

    # act
    rc = image.build(name="app")

    # assert
    held = _docker("images", "--format", "{{.Repository}}:{{.Tag}}", "example.invalid/demo").split()
    subprocess.run(["docker", "rmi", "-f", *held], capture_output=True)
    assert rc == 0 and "/repository/npm/is-odd/-/is-odd-3.0.1.tgz" in _asked(lab)


@pytest.mark.parametrize("answers", [True, False])
def test_a_build_loads_through_the_server_and_the_image_does_not_know_it(lab, monkeypatch, answers):
    # arrange
    _npm(lab.root)
    if not answers:
        monkeypatch.setenv(nexusclient.VARIABLE, "https://no-such-server.invalid")
    (lab.root / "Dockerfile").write_text(
        f"FROM {NODE}\nWORKDIR /app\nCOPY ca.pem package.json package-lock.json ./\n"
        f"RUN --mount=type=secret,id=simplon-npm,target=/usr/local/etc/npmrc NODE_EXTRA_CA_CERTS=/app/ca.pem npm ci --no-audit # {lab.tag}\n")

    # act
    rc = image.build(name="app")

    # assert
    assert rc == 0 and ("/repository/npm/is-odd/-/is-odd-3.0.1.tgz" in _asked(lab)) is answers
    number = lab.server.https.partition("://")[2]
    assert number not in _docker("history", "--no-trunc", lab.tag)
    left = subprocess.run(["docker", "run", "--rm", lab.tag, "grep", "-rl", "--exclude-dir=proc", "--exclude-dir=sys", number, "/app",
                           "/usr/local/etc", "/root"], capture_output=True, text=True).stdout
    assert left == ""


@pytest.mark.parametrize(("tool", "mount", "line", "loaded"), [
    (MAVEN, "id=simplon-maven,target=/root/.m2/settings.xml", f"MAVEN_OPTS='{STORE}' mvn -B validate",
     "/repository/maven-central/org/junit/junit-bom/5.11.4/junit-bom-5.11.4.pom"),
    (GRADLE, "id=simplon-gradle,target=/root/.gradle/init.d/simplon.gradle",
     f"GRADLE_USER_HOME=/root/.gradle GRADLE_OPTS='{STORE}' gradle -q --no-daemon load", "/repository/maven-central/org/hamcrest/hamcrest/2.2/"),
    (DOTNET, "id=simplon-nuget,target=/root/.nuget/NuGet/NuGet.Config", "SSL_CERT_FILE=/work/all.pem dotnet restore",
     "/repository/nuget/v3/content/0/newtonsoft.json/13.0.3/"),
])
def test_the_mounts_the_page_shows_lead_the_other_three_there(lab, tool, mount, line, loaded):
    # arrange
    _central_answers(tool)
    if tool is DOTNET:
        (lab.root / "demo.csproj").write_text(PROJECT)
        (lab.root / "all.pem").write_text(_public_certificates() + (lab.root / "ca.pem").read_text())
    else:
        _java_trusts(lab, tool)
        (lab.root / "pom.xml").write_text(POM) if tool is MAVEN else _gradle(lab)
    page = (Path(__file__).parents[2] / "site" / "content" / "how" / "manifest.md").read_text(encoding="utf-8")
    assert f"RUN --mount=type=secret,{mount} " in page
    (lab.root / "Dockerfile").write_text(f"FROM {tool}\nUSER root\nWORKDIR /work\nCOPY . .\n"
                                         f"RUN --mount=type=secret,{mount} {line} # {lab.tag}\n")

    # act
    rc = image.build(name="app")

    # assert
    assert rc == 0 and loaded in _asked(lab)


def test_gradle_in_an_image_build_finds_offline_what_an_earlier_layer_loaded(lab, monkeypatch):
    # arrange
    _central_answers(GRADLE)
    _java_trusts(lab, GRADLE)
    _gradle(lab, PLUGIN)
    mount = "RUN --mount=type=secret,id=simplon-gradle,target=/opt/gradle/init.d/simplon.gradle gradle -q --no-daemon load"
    text = (f"FROM {GRADLE}\nWORKDIR /work\nCOPY ca.p12 settings.gradle build.gradle ./\nENV GRADLE_OPTS='{STORE}' GRADLE_USER_HOME=/g\n"
            f"{mount} # {lab.tag}\n{mount} --offline")
    (lab.root / "Dockerfile").write_text(f"{text}\n")

    # act: the second time the first layer is there already, and the server is gone
    first = image.build(name="app")
    asked = _asked(lab)
    monkeypatch.setenv(nexusclient.VARIABLE, lab.server.https)
    monkeypatch.setattr(packageserver, "_asked", lambda network: lambda url: (None, "gone"))
    (lab.root / "Dockerfile").write_text(f"{text} --quiet\n")
    second = image.build(name="app")

    # assert
    assert first == 0 and second == 0 and "/repository/maven-central/org/hamcrest/" in asked
    assert not _docker("run", "--rm", "--entrypoint", "sh", lab.tag, "-c", "ls /g/init.d 2>/dev/null || true")
