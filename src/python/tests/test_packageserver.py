"""npm, Maven, Gradle and NuGet through the network's package server (si#1054): which line is led there, how, and what is said when not.

No container runs here: the server's answer and docker are replaced. What the four tools do with the files is measured in
`test_packageserver_e2e`.

AAA throughout.
"""
from __future__ import annotations

import shutil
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
words: 2
artifacts:
  app: { kind: image, local: "demo:dev", dockerfile: Dockerfile, context: . }
ci:
  build:
    tasks:
      made: { command: "toolchain:run", with: { image: "img:1", argv: [sh] } }
"""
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
    (["mvn", "verify"], "settings.xml", f"{HTTPS}/repository/maven-central/", None, ["mvn", "-s", "/simplon-packages/settings.xml", "verify"]),
    (["sh", "-c", "mvn verify"], "settings.xml", HTTPS, "MAVEN_ARGS=-s /simplon-packages/settings.xml", None),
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


@pytest.mark.parametrize("off", ["no address", "no network", "no tool", "a directory", "a version", "offline", "Maven offline", "own registry"])
def test_where_nothing_is_to_be_done_nothing_is_asked_said_or_changed(product, lab, monkeypatch, capsys, off):
    # arrange
    argv, more = ["npm", "ci"], {}
    if off == "no address":
        monkeypatch.delenv(nexusclient.VARIABLE)
    elif off == "no network":
        more = {"network": "none"}
    elif off == "no tool":
        argv = ["make", "npm-packages"]
    elif off == "a directory":
        argv = ["ls", "src/gradle", "npm/lib"]
    elif off == "a version":
        argv = ["npm", "--version"]
    elif off == "offline":
        argv = ["npm", "ci", "--offline"]
    elif off == "Maven offline":
        argv = ["mvn", "-o", "verify"]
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


@pytest.mark.parametrize("argv", [["/opt/maven/bin/mvn", "verify"], ["sh", "-c", "cd app && ./mvnw verify"],
                                  ["sh", "-c", "/opt/maven/bin/mvn verify"]])
def test_a_tool_with_its_directory_in_front_is_still_one(product, lab, argv):
    # act
    _run(*argv)

    # assert
    assert "settings.xml" in lab.files[0]


def test_the_first_no_is_enough(product, lab):
    # arrange
    lab.answer = (404, "")

    # act
    _run("gradle", "test")

    # assert
    assert len(lab.asked) == 1


@pytest.mark.parametrize(("answer", "asked"), [((None, "no route"), 2), ((404, ""), 4)])
def test_a_server_that_does_not_answer_is_asked_once_per_network_in_a_run(product, lab, capsys, answer, asked):
    # arrange
    lab.answer = answer

    # act
    with nexusclient.said_again():
        for network in ("lan", "lan", "lan", None):
            _run("npm", "ci", network=network)

    # assert: every command still says it
    assert len(lab.asked) == asked
    assert capsys.readouterr().out.split("this run loaded")[0].count("so npm loads from the internet") == 4


def test_gradle_needs_both_of_its_repositories(product, lab):
    # act
    _run("gradle", "test")

    # assert
    assert [url.split("/")[4] for _, url in lab.asked] == ["maven-central", "gradle-plugins"]


@pytest.mark.parametrize(("argv", "more", "why"), [
    (["npm", "publish"], {}, "talks to the registry itself"),
    (["sh", "-c", "npm ci && npm audit"], {}, "talks to the registry itself"),
    (["npx", "semantic-release"], {}, "talks to the registry itself"),
    (["npx", "lerna", "version"], {}, "talks to the registry itself"),
    (["sh", "-c", "npx changeset tag"], {}, "talks to the registry itself"),
    (["npx", "release-it@17"], {}, "talks to the registry itself"),
    (["mvn", "-B", "deploy"], {}, "talks to the registry itself"),
    (["sh", "-c", "gradle test"], {}, "starts with it"),
    (["mvn", "-s", "ci/mine.xml", "test"], {}, "Maven settings of its own"),
    (["mvn", "-B", "-gs", "/etc/mine.xml", "test"], {}, "Maven settings of its own"),
    (["sh", "-c", "mvn test --global-settings=x"], {}, "Maven settings of its own"),
    (["mvn", "test"], {"env": {"MAVEN_ARGS": "-B --settings x"}}, "Maven settings of its own"),
    (["dotnet", "nuget", "add", "source", "https://mine/"], {}, "changes NuGet's sources"),
    (["npm", "ci", "--userconfig", "x"], {}, "npmrc of its own"),
    (["npm", "ci"], {"env": {"NPM_CONFIG_USERCONFIG": "x"}}, "npmrc of its own"),
    (["npm", "ci"], {"env": {"npm_config_//registry.npmjs.org/:_authToken": "x"}}, "a login"),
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


def _write(root, path, text, ignored=False):
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")
    if ignored:
        with (root / ".gitignore").open("a", encoding="utf-8") as kept:
            kept.write(f"/{path}\n")


@pytest.mark.parametrize("argv", [["npm", "ci"], ["gradle", "test"], ["gradle", "--offline", "test"], ["mvn", "verify"], ["dotnet", "restore"]])
def test_over_plain_http_nothing_is_led_and_nobody_is_asked(product, lab, monkeypatch, capsys, argv):
    # arrange
    monkeypatch.setenv(nexusclient.VARIABLE, HTTP)

    # act
    rc = _run(*argv)

    # assert
    assert rc == 0 and lab.files == [{}] and lab.asked == [] and _line(lab) == argv
    assert ("needs HTTPS), so" in capsys.readouterr().out) is ("--offline" not in argv)


# --- a setting of the product is not passed by ------------------------------------------------------------------

POM = "<project xmlns='http://maven.apache.org/POM/4.0.0'>{}</project>"
OWN = "<{0}><id>central</id><url>{1}</url></{0}>"


@pytest.mark.parametrize(("path", "text", "led"), [
    (".mvn/maven.config", "-T1C\n--settings\nci/mine.xml\n", False),
    (".mvn/maven.config", "-gs mine.xml", False),
    (".mvn/maven.config", "-T1C\n", True),
    ("ci/settings.xml", "<settings><mirrors/></settings>", False),
    ("build/home/.m2/settings.xml", "<settings/>", False),
    ("build/gen/settings.xml", "<settings/>", True),
    ("conf/app-settings.xml", "<app/>", True),
    ("pom.xml", POM.format(f"<repositories>{OWN.format('repository', 'https://mine/')}</repositories>"), False),
    ("a/pom.xml", POM.format(f"<pluginRepositories>{OWN.format('pluginRepository', '${mine}')}</pluginRepositories>"), False),
    ("pom.xml", POM.format(f"<repositories>{OWN.format('repository', 'https://repo.maven.apache.org/maven2/')}</repositories>"), True),
    ("pom.xml", POM.format(f"<distributionManagement>{OWN.format('repository', 'https://mine/')}</distributionManagement>"), True),
    ("pom.xml", "<project>central", False),
])
@pytest.mark.parametrize("ignored", [False, True])
def test_maven_is_led_only_when_no_file_of_the_product_speaks_against_it(product, lab, capsys, path, text, led, ignored):
    # arrange
    _write(product, path, text, ignored)

    # act
    rc = _run("mvn", "verify")

    # assert
    assert rc == 0 and bool(lab.files[0]) is led and bool(lab.asked) is led
    assert (path in capsys.readouterr().out) is not led


def test_mavens_mirror_is_central_itself_and_no_login_goes_along(product, lab):
    # act
    _run("mvn", "verify")

    # assert: the same id with and without the server, so an offline line finds what either loaded
    document = ElementTree.fromstring(lab.files[0]["settings.xml"])
    assert [(one.findtext("id"), one.findtext("mirrorOf")) for one in document.iterfind("mirrors/mirror")] == [("central", "central")]
    assert [[(told.tag, told.text) for told in one] for one in document.iterfind("servers/server")] == [[("id", "central")]]


@pytest.mark.parametrize(("path", "text", "led"), [
    (".npmrc", "//registry.npmjs.org/:_authToken=${NPM_TOKEN}\n", False),
    ("ui/.npmrc", "save-exact=true\n //registry.npmjs.org/:_auth = x\n", False),
    ("build/home/.npmrc", "//registry.npmjs.org/:_authToken=x\n", False),
    (".npmrc", "_authToken=x\n", False),
    (".npmrc", "# //registry.npmjs.org/:_authToken=x\n@me:registry=https://npm.pkg.github.com/\n//npm.pkg.github.com/:_authToken=x\n", True),
    ("node_modules/a/.npmrc", "//registry.npmjs.org/:_authToken=x\n", True),
])
@pytest.mark.parametrize("ignored", [False, True])
def test_npm_is_not_led_away_from_a_registry_it_has_a_login_for(product, lab, capsys, path, text, led, ignored):
    # arrange
    _write(product, path, text, ignored)

    # act
    rc = _run("npm", "ci")

    # assert
    said = capsys.readouterr().out
    assert rc == 0 and bool(lab.files[0]) is led and (path in said) is not led and "NPM_TOKEN" not in said


# --- offline ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("argv", "more"), [(["gradle", "--offline", "test"], {}), (["./gradlew", "test"], {"network": "none"})])
def test_gradle_offline_is_told_where_its_cache_may_be_from_and_nobody_is_asked(product, lab, capsys, argv, more):
    # act
    rc = _run(*argv, **more)

    # assert
    assert rc == 0 and lab.asked == []
    assert _line(lab) == [argv[0], "--init-script", "/simplon-packages/init.gradle", *argv[1:]]
    assert "def lead = false\n" in lab.files[0]["init.gradle"] and HTTPS in lab.files[0]["init.gradle"]
    assert "packages.example.org" not in "".join(capsys.readouterr())


def test_gradle_that_loads_leaves_the_offline_script_beside_its_cache(product, lab):
    # act
    _run("gradle", "test")

    # assert
    script = lab.files[0]["init.gradle"]
    assert "def lead = true\n" in script and "def keep = '/simplon-packages/init.gradle'" in script and "@" not in script


def test_gradle_keeps_a_login_for_the_address_it_was_made_for(product, lab):
    # act
    _run("gradle", "test")

    # assert: what Gradle does with it is measured in the e2e test
    script = lab.files[0]["init.gradle"]
    assert script.index("} else if (to != null && login(one)) {") < script.index("one.url = to")


# --- a red run# --- a red run --------------------------------------------------------------------------------------------------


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
    said = capsys.readouterr().err
    assert rc == int(red) and (f"stands in {name} " in said and "or commit it" in said) is red


def _commit(root, *names):
    who = ["-c", "user.name=a", "-c", "user.email=a@example.org"]
    subprocess.run(["git", "-C", str(root), "add", *names], check=True)
    subprocess.run(["git", "-C", str(root), *who, "commit", "-qm", "x"], check=True)


def test_a_file_whose_last_commit_holds_the_address_is_fine(product, lab):
    # arrange
    (product / "notes").write_text(f"{HTTPS}/repository/npm/", encoding="utf-8")
    _commit(product, "notes")

    # act / assert
    assert _run("npm", "ci") == 0


def test_the_address_is_red_the_second_time_too(product, lab):
    # arrange
    (product / "package-lock.json").write_text("{}", encoding="utf-8")
    _commit(product, "package-lock.json")
    lab.does = lambda: (product / "package-lock.json").write_text(f"{HTTPS}/repository/npm/a.tgz", encoding="utf-8")

    # act / assert
    assert [_run("npm", "install"), _run("npm", "install")] == [1, 1]


def test_outside_of_a_git_repository_one_line_says_that_nothing_checks_it(product, lab, monkeypatch, capsys):
    # arrange
    shutil.rmtree(product / ".git")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(product.parent))

    # act
    rc = _run("gradle", "test")

    # assert
    assert rc == 0 and capsys.readouterr().out.count("so nothing checks that") == 1


@pytest.mark.parametrize("argv", [["npm", "ci"], ["mvn", "verify"], ["dotnet", "restore"]])
def test_outside_of_a_git_repository_a_tool_whose_settings_cannot_be_seen_is_not_led(product, lab, monkeypatch, capsys, argv):
    # arrange
    shutil.rmtree(product / ".git")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(product.parent))

    # act
    rc = _run(*argv)

    # assert
    assert rc == 0 and lab.files == [{}] and lab.asked == [] and _line(lab) == argv
    assert capsys.readouterr().out.count("git does not say which") == 1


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


DEFAULT = '<add key="nuget.org" value="https://api.nuget.org/v3/index.json" protocolVersion="3"/>'


@pytest.mark.parametrize(("path", "sources", "led"), [
    ("nuget.config", PUBLIC + PRIVATE, False),
    ("build/home/.nuget/NuGet/NuGet.Config", DEFAULT + PRIVATE, False),
    ("build/home/.nuget/NuGet/NuGet.Config", DEFAULT, True),
])
def test_a_nuget_config_git_ignores_is_seen(product, lab, capsys, path, sources, led):
    # arrange
    _config(product, sources, path)
    (product / ".gitignore").write_text(f"/{path}\n", encoding="utf-8")

    # act
    rc = _run("dotnet", "build")

    # assert
    assert rc == 0 and bool(lab.files[0]) is led and (path in capsys.readouterr().out) is not led


def test_the_kernels_own_copies_are_no_files_of_the_product(product, lab, monkeypatch):
    # arrange: `prepare:` leaves the generated file where the command looks for the product's
    monkeypatch.setattr(toolchain.uptodate, "run", lambda argv, **_: Result(0, "sha256:1", ""))
    (product / "lock").touch()
    (product / "obj").mkdir()

    # act
    _run("dotnet", "build", prepare={"argv": ["dotnet", "restore"], "inputs": ["lock"], "makes": ["obj"]})

    # assert
    assert [set(files) for files in lab.files] == [{"nuget.config"}] * 2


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


@pytest.mark.parametrize("answer", [(200, ""), (None, "no route")])
def test_gradle_in_an_image_build_finds_an_earlier_layers_packages_and_leaves_no_address(product, lab, monkeypatch, answer):
    # arrange
    lab.answer = answer

    # act
    rc, ran = _build(product, monkeypatch, "FROM x\nRUN --mount=type=secret,id=simplon-gradle,target=/x gradle build --offline\n")

    # assert
    [(_, script)] = [word for word in ran[0] if isinstance(word, tuple)]
    assert rc == 0 and "def keep = ''" in script and f"def lead = {'true' if answer[0] else 'false'}\n" in script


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
