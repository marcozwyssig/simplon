"""npm, Maven, Gradle and NuGet through the network's package server (si#1054): which line is led there, how, and what is said when not.

No container runs here: the server's answer and docker are replaced. What the four tools do with the files is measured in
`test_packageserver_e2e`.

AAA throughout.
"""
from __future__ import annotations

import json
import subprocess
import types
from pathlib import Path
from xml.etree import ElementTree

import pytest

from simplon.adapters import docker, nexusclient
from simplon.kernel.run import Result
from simplon.manifest import context
from simplon.manifest.context import ProductContext
from simplon.tasks import buildcopy, image, packageserver, toolchain

HTTPS, HTTP = "https://packages.example.org", "http://packages.example.org:8081"
MANIFEST = """
product: demo
artifacts:
  app: { kind: image, local: "demo:dev", dockerfile: Dockerfile, context: . }
ci:
  build:
    commands:
      made: { task: "toolchain:run", with: { image: "img:1", argv: [sh] } }
"""
SOUND = {"packages": {"": {}, "node_modules/a": {"integrity": "sha512-x"}, "node_modules/b": {"link": True}}}
VERIFIED = """<verification-metadata xmlns="https://schema.gradle.org/dependency-verification"><configuration>
<verify-metadata>true</verify-metadata>{more}</configuration><components><component group="g" name="n" version="1">
<artifact name="n.jar"><{sum} value="x"/></artifact></component></components></verification-metadata>"""


@pytest.fixture
def product(tmp_path, monkeypatch):
    root = tmp_path / "tree"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "demo.yaml").write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("demo", root, root / "demo.yaml"))
    monkeypatch.delenv(buildcopy.ENV, raising=False)
    monkeypatch.delenv(nexusclient.PAST_ENV, raising=False)
    monkeypatch.setenv(nexusclient.VARIABLE, HTTPS)
    return root


@pytest.fixture
def lab(monkeypatch):
    """The lines that ran with the generated files they were given, and what the server and the tool answer."""
    it = types.SimpleNamespace(ran=[], files=[], asked=[], answer=(200, ""), rcs=[], does=lambda: None)

    def container(argv, name="", **_):
        mount = next((word for word in argv if word.endswith(f":{packageserver.INSIDE}:ro")), "")
        it.ran.append(argv)
        it.files.append({one.name: one.read_text(encoding="utf-8") for one in Path(mount.split(":")[0]).iterdir()} if mount else {})
        it.does()
        return Result(it.rcs.pop(0) if it.rcs else 0, "", "")

    def asked(network):
        return lambda url: it.asked.append((network, url)) or it.answer

    monkeypatch.setattr(packageserver, "_asked", asked)
    monkeypatch.setattr(docker, "run_container", container)
    monkeypatch.setattr(docker, "user_args", lambda: [])
    return it


def _run(*argv, **more):
    return toolchain.run_toolchain(types.SimpleNamespace(command_path="./demo.sh build made"),
                                   **{"image": "img:1", "argv": list(argv), **more})


def _line(lab, at=-1):
    """What stands behind the image."""
    return lab.ran[at][lab.ran[at].index("img:1") + 1:]


@pytest.mark.parametrize(("argv", "file", "holds", "option", "words"), [
    (["npm", "ci"], "npmrc", f"registry={HTTPS}/repository/npm/", "npm_config_globalconfig=/simplon-packages/npmrc", ["npm", "ci"]),
    (["sh", "-c", "cd ui && npm ci"], "npmrc", HTTPS, "npm_config_globalconfig=/simplon-packages/npmrc", None),
    (["mvn", "verify"], "settings.xml", f"{HTTPS}/repository/maven-central/", None, ["mvn", "-gs", "/simplon-packages/settings.xml", "verify"]),
    (["sh", "-c", "mvn verify"], "settings.xml", HTTPS, "MAVEN_ARGS=-gs /simplon-packages/settings.xml", None),
    (["./gradlew", "test"], "init.gradle", f"{HTTPS}/repository/gradle-plugins/", None,
     ["./gradlew", "--init-script", "/simplon-packages/init.gradle", "test"]),
    (["dotnet", "build"], "nuget.config", f"{HTTPS}/repository/nuget/index.json", "RestoreConfigFile=/simplon-packages/nuget.config", None),
])
def test_each_tool_is_led_to_the_server_and_nothing_stays_in_the_tree(product, lab, argv, file, holds, option, words):
    # act
    rc = _run(*argv)

    # assert
    assert rc == 0 and holds in lab.files[0][file]
    assert _line(lab) == (words or argv)
    assert option is None or option in lab.ran[0]
    assert [one.name for one in (product / "build").iterdir()] == ["home"]


@pytest.mark.parametrize("off", ["no address", "no network", "no tool", "offline", "own registry"])
def test_where_nothing_is_to_be_done_nothing_is_asked_said_or_changed(product, lab, monkeypatch, capsys, off):
    # arrange
    argv, more = ["npm", "ci"], {}
    if off == "no address":
        monkeypatch.delenv(nexusclient.VARIABLE)
    elif off == "no network":
        more = {"network": "none"}
    elif off == "no tool":
        argv = ["make", "npm-packages"]
    elif off == "offline":
        argv = ["gradle", "--offline", "test"]
    else:
        more = {"env": {"NPM_CONFIG_REGISTRY": "https://mine/"}}

    # act
    rc = _run(*argv, **more)

    # assert
    assert rc == 0 and lab.asked == [] and _line(lab) == argv and lab.files == [{}]
    assert "packages.example.org" not in "".join(capsys.readouterr())


@pytest.mark.parametrize(("answer", "why"), [((None, "no route"), "no route"), ((403, "End User License Agreement"), "accept its licence"),
                                             ((404, ""), "HTTP 404")])
def test_a_server_that_gives_no_file_is_said_and_the_command_runs_as_before(product, lab, capsys, answer, why):
    # arrange
    lab.answer = answer

    # act
    rc = _run("npm", "ci", network="lan")

    # assert: asked from the command's own network
    said = capsys.readouterr().out
    assert rc == 0 and _line(lab) == ["npm", "ci"] and lab.files == [{}]
    assert lab.asked == [("lan", f"{HTTPS}/repository/npm/{nexusclient.PROBES['npm']}")]
    assert why in said and "so npm loads from the internet" in said


def test_gradle_needs_both_of_its_repositories(product, lab):
    # act
    _run("gradle", "test")

    # assert
    assert [url.split("/")[4] for _, url in lab.asked] == ["maven-central", "gradle-plugins"]


@pytest.mark.parametrize(("argv", "more", "why"), [
    (["npm", "publish"], {}, "talks to the registry itself"),
    (["sh", "-c", "npm ci && npm audit"], {}, "talks to the registry itself"),
    (["sh", "-c", "gradle test"], {}, "starts with it"),
    (["sh", "-c", "mvn test"], {"env": {"MAVEN_ARGS": "-B"}}, "MAVEN_ARGS itself"),
])
def test_a_line_that_cannot_be_led_there_says_why(product, lab, capsys, argv, more, why):
    # act
    rc = _run(*argv, **more)

    # assert
    assert rc == 0 and _line(lab) == argv and lab.files == [{}] and lab.asked == []
    assert why in capsys.readouterr().out


def test_an_address_with_a_login_stops_the_command_and_is_not_shown(product, lab, monkeypatch, capsys):
    # arrange
    monkeypatch.setenv(nexusclient.VARIABLE, "https://me:hunter2@packages.example.org")

    # act
    rc = _run("npm", "ci")

    # assert
    said = "".join(capsys.readouterr())
    assert rc == 1 and lab.ran == [] and nexusclient.VARIABLE in said and "hunter2" not in said


# --- over plain http --------------------------------------------------------------------------------------------


def _npm(root, lock=None, **package):
    (root / "package.json").write_text(json.dumps(package), encoding="utf-8")
    (root / "package-lock.json").write_text(json.dumps(lock or SOUND), encoding="utf-8")


def _with(path="node_modules/c", **one):
    return {"packages": {**SOUND["packages"], path: one}}


@pytest.mark.parametrize(("argv", "lock", "package", "led"), [
    (["npm", "ci"], None, {}, True),
    (["npm", "ci", "--no-audit"], None, {"scripts": {"test": "x"}}, True),
    (["npm", "ci", "--ignore-scripts"], _with(integrity="sha512-x", hasInstallScript=True), {"scripts": {"prepare": "x"}}, True),
    (["npm", "install"], None, {}, False),
    (["npm", "ci", "--prefix", "ui"], None, {}, False),
    (["sh", "-c", "npm ci"], None, {}, False),
    (["npm", "ci"], _with(resolved="https://registry.npmjs.org/c"), {}, False),
    (["npm", "ci"], _with(integrity="sha1-x"), {}, False),
    (["npm", "ci"], _with(resolved="git+ssh://git@github.com/o/c.git#1"), {}, False),
    (["npm", "ci"], _with(integrity="sha512-x", hasInstallScript=True), {}, False),
    (["npm", "ci"], None, {"scripts": {"postinstall": "x"}}, False),
    (["npm", "ci"], {"dependencies": {}}, {}, False),
])
def test_npm_over_http_only_with_a_strong_hash_for_everything(product, lab, monkeypatch, capsys, argv, lock, package, led):
    # arrange
    monkeypatch.setenv(nexusclient.VARIABLE, HTTP)
    _npm(product, lock, **package)

    # act
    _run(*argv)

    # assert
    assert bool(lab.files[0]) is led and bool(lab.asked) is led
    assert (nexusclient.PLAIN_HTTP in capsys.readouterr().out) is not led


@pytest.mark.parametrize(("argv", "more", "sum_", "led"), [
    (["gradle", "test"], "", "sha256", True),
    (["gradle", "test"], "", "sha1", False),
    (["gradle", "test"], "<trusted-artifacts><trust group='g'/></trusted-artifacts>", "sha256", False),
    (["gradle", "test"], "<trusted-keys><trusted-key id='1'/></trusted-keys>", "sha256", False),
    (["gradle", "test", "--dependency-verification=off"], "", "sha256", False),
    (["gradle", "-Flenient", "test"], "", "sha256", False),
    (["gradle", "--write-verification-metadata", "sha256"], "", "sha256", False),
])
def test_gradle_over_http_only_with_its_own_check_on(product, lab, monkeypatch, argv, more, sum_, led):
    # arrange
    monkeypatch.setenv(nexusclient.VARIABLE, HTTP)
    (product / "settings.gradle").touch()
    (product / "gradle").mkdir()
    (product / "gradle" / "verification-metadata.xml").write_text(VERIFIED.format(more=more, sum=sum_), encoding="utf-8")

    # act
    _run(*argv)

    # assert
    assert bool(lab.files[0]) is led
    assert not led or "allowInsecureProtocol = true" in lab.files[0]["init.gradle"]


@pytest.mark.parametrize("spoilt", ["no file", "switched off", "a property", "java options"])
def test_gradle_over_http_without_its_check_loads_from_the_internet(product, lab, monkeypatch, spoilt):
    # arrange
    monkeypatch.setenv(nexusclient.VARIABLE, HTTP)
    (product / "settings.gradle").touch()
    (product / "gradle").mkdir()
    text = VERIFIED.format(more="", sum="sha256")
    if spoilt == "switched off":
        text = text.replace(">true<", ">false<")
    if spoilt != "no file":
        (product / "gradle" / "verification-metadata.xml").write_text(text, encoding="utf-8")
    if spoilt == "a property":
        (product / "gradle.properties").write_text("org.gradle.dependency.verification=lenient\n", encoding="utf-8")

    # act
    _run("gradle", "test", env={"GRADLE_OPTS": "-Dorg.gradle.dependency.verification=off"} if spoilt == "java options" else {})

    # assert
    assert lab.files == [{}] and lab.asked == []


@pytest.mark.parametrize("argv", [["mvn", "verify"], ["dotnet", "restore", "--locked-mode"]])
def test_maven_and_nuget_never_over_http(product, lab, monkeypatch, capsys, argv):
    # arrange
    monkeypatch.setenv(nexusclient.VARIABLE, HTTP)

    # act
    _run(*argv)

    # assert
    assert lab.files == [{}] and lab.asked == [] and "needs HTTPS or hashes" in capsys.readouterr().out


def test_over_https_no_file_allows_plain_http(product, lab):
    # act
    _run("gradle", "test")
    _run("mvn", "test")

    # assert: and Maven keeps the block it ships with
    assert "allowInsecureProtocol" not in lab.files[0]["init.gradle"]
    assert "external:http:*" in lab.files[1]["settings.xml"] and "<blocked>true</blocked>" in lab.files[1]["settings.xml"]


# --- a red run --------------------------------------------------------------------------------------------------


def test_a_red_command_names_the_server_and_does_not_run_again(product, lab, capsys):
    # arrange
    lab.rcs = [3]

    # act
    rc = _run("npm", "test")

    # assert
    assert rc == 3 and len(lab.ran) == 1
    assert HTTPS in (said := capsys.readouterr().err) and "DELIVERY_NEXUS_URL=" in said


def test_a_red_command_without_the_server_does_not_name_it(product, lab, capsys):
    # arrange
    lab.rcs, lab.answer = [3], (404, "")

    # act
    rc = _run("npm", "test")

    # assert
    assert rc == 3 and "DELIVERY_NEXUS_URL=" not in capsys.readouterr().err


@pytest.mark.parametrize(("second", "rc", "lines"), [(0, 0, 3), (4, 1, 2)])
def test_a_red_prepare_runs_once_more_without_the_server(product, lab, capsys, monkeypatch, second, rc, lines):
    # arrange
    monkeypatch.setattr(toolchain.uptodate, "run", lambda argv, **_: Result(0, "sha256:1", ""))
    (product / "lock").touch()
    (product / "node_modules").mkdir()
    lab.rcs = [1, second]

    # act
    got = _run("make", prepare={"argv": ["npm", "ci"], "inputs": ["lock"], "makes": ["node_modules"]})

    # assert
    assert got == rc and len(lab.ran) == lines and [bool(files) for files in lab.files[:2]] == [True, False]
    assert "It runs once more, from the internet" in capsys.readouterr().out


# --- the address in a file of the product -----------------------------------------------------------------------


@pytest.mark.parametrize(("name", "tracked", "red"), [("package-lock.json", True, True), ("package-lock.json", False, True),
                                                       ("notes", True, True), ("notes", False, False)])
def test_the_address_in_a_file_git_holds_is_red_and_named(product, lab, capsys, name, tracked, red):
    # arrange
    (product / name).write_text("{}", encoding="utf-8")
    if tracked:
        subprocess.run(["git", "-C", str(product), "add", name], check=True)
    lab.does = lambda: (product / name).write_text(f"{HTTPS}/repository/npm/a.tgz", encoding="utf-8")

    # act
    rc = _run("npm", "install")

    # assert
    assert rc == int(red) and (f"into {name}," in capsys.readouterr().err) is red


def test_a_file_that_held_the_address_before_is_not_the_commands(product, lab):
    # arrange
    (product / "notes").write_text(f"{HTTPS}/repository/npm/", encoding="utf-8")
    subprocess.run(["git", "-C", str(product), "add", "notes"], check=True)

    # act / assert
    assert _run("npm", "ci") == 0


# --- nuget.config -----------------------------------------------------------------------------------------------


def _config(root, sources, path="nuget.config", more=""):
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(f"<configuration><packageSources>{sources}</packageSources>{more}</configuration>", encoding="utf-8")


def _sources(text, section="packageSources"):
    return {one.get("key"): one.get("value") for one in ElementTree.fromstring(text).iterfind(f"{section}/add")}


PUBLIC = '<add key="public" value="https://api.nuget.org/v3/index.json"/>'
PRIVATE = '<add key="mine" value="https://nuget.pkg.github.com/me/index.json"/>'
SERVED = f"{HTTPS}/repository/nuget/index.json"


@pytest.mark.parametrize(("sources", "expected"), [
    (f"<clear/>{PUBLIC}{PRIVATE}", {"public": SERVED, "mine": "https://nuget.pkg.github.com/me/index.json"}),
    (PRIVATE, {"nuget.org": SERVED, "mine": "https://nuget.pkg.github.com/me/index.json"}),
])
def test_the_products_own_sources_stay_and_the_audit_still_asks_nuget_org(product, lab, sources, expected):
    # arrange
    _config(product, sources)

    # act
    _run("dotnet", "build")

    # assert
    text = lab.files[0]["nuget.config"]
    assert _sources(text) == expected
    assert _sources(text, "auditSources") == {"nuget.org": "https://api.nuget.org/v3/index.json"}


@pytest.mark.parametrize(("path", "sources", "more", "why"), [
    ("nuget.config", f"<clear/>{PRIVATE}", "", "does not name nuget.org"),
    ("nuget.config", PUBLIC + '<add key="here" value="./packages"/>', "", "relative to itself"),
    ("nuget.config", PUBLIC, '<config><add key="globalPackagesFolder" value="pk"/></config>', "relative to itself"),
    ("other/NuGet.Config", PUBLIC, "", "above the project"),
])
def test_a_nuget_config_that_cannot_be_copied_is_said(product, lab, capsys, path, sources, more, why):
    # arrange
    _config(product, sources, path, more)

    # act
    rc = _run("dotnet", "build")

    # assert
    assert rc == 0 and lab.files == [{}] and why in capsys.readouterr().out


# --- build:image ------------------------------------------------------------------------------------------------


def _build(product, monkeypatch, dockerfile, rc=0):
    (product / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    ran = []

    def stream(argv, **_):
        ran.append([(word, Path(word.partition("src=")[2]).read_text(encoding="utf-8")) if "src=" in word else word for word in argv])
        return rc

    monkeypatch.setattr(image, "stream", stream)
    monkeypatch.setattr(docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(image, "present_locally", lambda ref: True)
    monkeypatch.setattr(image, "local_id", lambda ref: "sha256:1")
    return image.build(name="app"), ran


def test_a_dockerfile_that_mounts_a_file_gets_it_as_a_secret_and_the_line_has_no_address(product, lab, monkeypatch):
    # act
    rc, ran = _build(product, monkeypatch, "FROM x\nRUN --mount=type=secret,id=simplon-npm,target=/usr/local/etc/npmrc npm ci\n")

    # assert
    given = [word for word in ran[0] if isinstance(word, tuple)]
    assert rc == 0 and len(given) == 1 and given[0][0].startswith("id=simplon-npm,src=")
    assert given[0][1] == f"registry={HTTPS}/repository/npm/\n"
    assert "packages.example.org" not in " ".join(word for word in ran[0] if isinstance(word, str))
    assert not list((product / "build").glob("package-server-*"))


@pytest.mark.parametrize("case", ["mounts nothing", "no address", "http", "no answer"])
def test_every_other_build_is_the_one_it_was(product, lab, monkeypatch, capsys, case):
    # arrange
    text = "FROM x\nRUN npm ci\n" if case == "mounts nothing" else "FROM x\nRUN --mount=type=secret,id=simplon-npm npm ci\n"
    if case == "no address":
        monkeypatch.delenv(nexusclient.VARIABLE)
    elif case == "http":
        monkeypatch.setenv(nexusclient.VARIABLE, HTTP)
    elif case == "no answer":
        lab.answer = (None, "no route")

    # act
    rc, ran = _build(product, monkeypatch, text)

    # assert
    assert rc == 0 and "--secret" not in ran[0]
    assert ("loads from the internet" in capsys.readouterr().out) is (case in ("http", "no answer"))
    assert bool(lab.asked) is (case == "no answer")


def test_a_red_build_names_the_server_and_does_not_run_again(product, lab, monkeypatch, capsys):
    # act
    rc, ran = _build(product, monkeypatch, "FROM x\nRUN --mount=type=secret,id=simplon-maven mvn package\n", 1)

    # assert
    assert rc == 1 and len(ran) == 1 and f"Maven packages of {HTTPS}" in capsys.readouterr().err


def test_a_build_for_several_platforms_mounts_it_for_the_images_that_ask(product):
    # arrange
    cfg = image.Image("ghcr.io", "o/app", "Dockerfile", ".", platforms=("linux/amd64", "linux/arm64"))

    # act
    made = image.bake_definition(cfg, "app", "ghcr.io/o/app:1", {}, product, staging=product, served={"app": ["id=simplon-npm,src=/f"]})
    plain = image.bake_definition(cfg, "app", "ghcr.io/o/app:1", {}, product, staging=product)

    # assert
    assert all(target["secret"] == ["id=simplon-npm,src=/f"] for target in made["target"].values())
    assert all("secret" not in target for target in plain["target"].values())


# --- the end of the run -----------------------------------------------------------------------------------------


def test_the_end_of_the_run_says_each_line_once_more_and_only_the_outermost_start_does(monkeypatch, capsys):
    # arrange
    monkeypatch.delenv(nexusclient.PAST_ENV, raising=False)

    # act
    with nexusclient.said_again():
        nexusclient.went_past("npm went past")
        with nexusclient.said_again():  # a command the run starts
            nexusclient.went_past("npm went past")
            nexusclient.went_past("Maven went past")
        print("---")

    # assert
    said = capsys.readouterr().out.split("---")[1]
    assert said.count("npm went past") == 1 and said.count("Maven went past") == 1 and "past the package server:" in said


def test_a_run_that_went_past_nothing_says_nothing(monkeypatch, capsys):
    # arrange
    monkeypatch.delenv(nexusclient.PAST_ENV, raising=False)

    # act
    with nexusclient.said_again():
        pass

    # assert
    assert capsys.readouterr().out == ""
