"""npm, Maven, Gradle and NuGet through the network's package server, in a container (si#1054).

The address, the file that is asked for and what the answer means are `adapters.nexusclient`'s, as for pip. This module knows how each
tool is told, and when it may be.

NOTHING OF THE PRODUCT IS CHANGED. Each tool gets a generated file from outside of the tree, at the level where the product's own
settings win: npm's global npmrc, Maven's global settings, an init script for Gradle, and for NuGet, which has no such level, a copy of
the product's nuget.config with the address of nuget.org replaced. Only the public registries are led to the server; a repository the
product names itself is asked as before.

THE QUESTION IS ASKED FROM A CONTAINER ON THE COMMAND'S NETWORK. The machine may reach a server its containers do not, and the reverse.

OVER PLAIN HTTP a tool is led there only when the checkout says what every loaded byte is (`_unchecked`). Otherwise it needs HTTPS.

A RED COMMAND IS NOT RUN AGAIN, because a line may do more than load; it names the server instead. A `prepare:` line is one that loads,
and runs once more without it.

A TOOL IS KNOWN BY ITS NAME IN THE LINE. One that a script of the product starts is not seen and loads from the internet.
"""
from __future__ import annotations

import json
import posixpath
import re
import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from simplon.adapters import docker, hostpath, nexusclient, pins
from simplon.kernel import log
from simplon.manifest import outputs
from simplon.tasks import gitops

#: Where the generated files stand in the container.
INSIDE = "/simplon-packages"
#: The one question, for a shell with curl: the status on the first line, and behind it what was said when it is no 200.
_ASK = ('code=$(curl -sS --max-time "$2" -o /tmp/body -w "%{http_code}" "$1" 2>/tmp/why); echo "$code"; '
        '[ "$code" = 200 ] || head -qc 2000 /tmp/body /tmp/why 2>/dev/null; exit 0')
#: The start of the container is not the server's time. The first question on a machine pulls the image, too.
_ASK_LIMIT = 120.0


class Tool(NamedTuple):
    """One tool: how the message calls it, the words that start it, the kernel's repositories it loads from, its file."""

    name: str
    words: frozenset[str]
    repositories: tuple[str, ...]
    file: str


NPM = Tool("npm", frozenset({"npm", "npx"}), ("npm",), "npmrc")
MAVEN = Tool("Maven", frozenset({"mvn", "mvnw"}), ("maven-central",), "settings.xml")
GRADLE = Tool("Gradle", frozenset({"gradle", "gradlew"}), ("maven-central", "gradle-plugins"), "init.gradle")
NUGET = Tool("NuGet", frozenset({"dotnet"}), ("nuget",), "nuget.config")
TOOLS = (NPM, MAVEN, GRADLE, NUGET)

#: What npm does with the registry itself. The server only hands out copies.
_NPM_TALKS = frozenset({"audit", "publish", "unpublish", "login", "logout", "adduser", "whoami", "deprecate", "dist-tag", "owner",
                        "access", "token"})
#: The scripts of the product itself that `npm ci` runs.
_NPM_SCRIPTS = ("preinstall", "install", "postinstall", "prepublish", "preprepare", "prepare", "postprepare")
#: The options `npm ci` may have over plain http: they change neither the place nor what is checked.
_NPM_HARMLESS = frozenset({"--ignore-scripts", "--no-audit", "--no-fund", "--prefer-offline", "--omit=dev"})
#: What takes Gradle's check away, lets it write its own sums, or builds another directory.
_GRADLE_LOOSER = ("-F", "--dependency-verification", "-M", "--write-verification-metadata", "-p", "--project-dir", "-I", "--init-script",
                  "-Dorg.gradle.dependency.verification", "--include-build")
#: Variables that can take it away as well.
_JAVA_OPTIONS = frozenset({"gradle_opts", "java_opts", "java_tool_options"})
_NPM_LOCKS = (":(glob)**/package-lock.json", ":(glob)**/npm-shrinkwrap.json")
_NUGET_ORG = "https://api.nuget.org/v3/index.json"
_NUGET_NAME = "nuget.org"

_NPMRC = "registry={npm}\n"
#: The first mirror is the one Maven ships in the file this one stands in for: no repository over plain http.
_SETTINGS = """<settings>
  <mirrors>
    <mirror>
      <id>maven-default-http-blocker</id>
      <mirrorOf>external:http:*</mirrorOf>
      <url>http://0.0.0.0/</url>
      <blocked>true</blocked>
    </mirror>
    <mirror>
      <id>simplon-package-server</id>
      <mirrorOf>central</mirrorOf>
      <url>{maven_central}</url>
    </mirror>
  </mirrors>
</settings>
"""
#: Each repository keeps its place, its name and its filters; only the address changes. A settings file that names no repository for
#: plugins uses the portal without saying so, and is given it by name.
_INIT = """def served = [
    'https://repo.maven.apache.org/maven2': '{maven_central}',
    'https://repo1.maven.org/maven2': '{maven_central}',
    'https://plugins.gradle.org/m2': '{gradle_plugins}',
]
def lead = {{ repositories ->
    repositories.withType(MavenArtifactRepository).configureEach {{ one ->
        def to = served[one.url?.toString()?.replaceAll('/+$', '')]
        if (to != null) {{
            one.url = to{insecure}
        }}
    }}
}}
beforeSettings {{ settings ->
    lead(settings.buildscript.repositories)
    lead(settings.pluginManagement.repositories)
    if (settings.hasProperty('dependencyResolutionManagement')) {{
        lead(settings.dependencyResolutionManagement.repositories)
    }}
}}
settingsEvaluated {{ settings ->
    if (settings.pluginManagement.repositories.isEmpty()) {{
        settings.pluginManagement.repositories.gradlePluginPortal()
    }}
}}
allprojects {{ project ->
    lead(project.buildscript.repositories)
    lead(project.repositories)
}}
"""
#: The server knows no list of vulnerable packages, so NuGet goes on asking nuget.org for it.
_NUGET_CONFIG = f"""<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <packageSources>
    <add key="{_NUGET_NAME}" value="{_NUGET_ORG}" protocolVersion="3" />
  </packageSources>
</configuration>
"""


class _Not(Exception):
    """Why a tool is not led to the server, as the end of a sentence."""


def _asked(network: "str | None") -> nexusclient.Fetch:
    """A GET from a container on `network`, as `nexusclient.check` takes one."""
    def fetch(url: str) -> "tuple[int | None, str]":
        name, flags = docker.lifecycle()
        done = docker.run_container(["docker", "run", "--rm", *(["--network", network] if network else []), *flags,
                                     "--entrypoint", "sh", pins.image("curl"), "-c", _ASK, "sh", url, f"{nexusclient.TIMEOUT_S:g}"],
                                    name, capture=True, timeout=_ASK_LIMIT)
        code, _, said = done.out.partition("\n")
        if not done.ok or not code.strip().isdigit():
            return None, f"it could not be asked from a container: {(done.err or done.out).strip()[-200:] or 'no answer'}"
        return (int(code), said) if int(code) else (None, said.strip().partition("\n")[0])  # curl's reason, without its advice
    return fetch


def names_in(line: Sequence[str]) -> set[str]:
    """The words of a line without their directories, a shell line's inside included."""
    return {posixpath.basename(word) for word in re.findall(r"[\w./-]+", " ".join(line))}


def in_line(line: Sequence[str]) -> list[Tool]:
    """The tools a line names."""
    named = names_in(line)
    return [tool for tool in TOOLS if named & tool.words]


def in_dockerfile(text: str) -> list[Tool]:
    """The tools whose file a Dockerfile mounts."""
    return [tool for tool in TOOLS if re.search(rf"\bid=['\"]?{secret_id(tool)}\b(?!-)", text)]


def secret_id(tool: Tool) -> str:
    return f"simplon-{tool.name.lower()}"


def _address_in(url: str) -> str:
    """What a file holds that was written with the server's address, whatever the scheme."""
    return url.partition("://")[2] + "/repository/"


def _npm_unchecked(argv: Sequence[str], at: Path) -> bool:
    """Whether `npm ci` would load anything its lock file holds no strong hash of. An install script may load what it likes."""
    if len(argv) < 2 or posixpath.basename(argv[0]) != "npm" or argv[1] != "ci" or not set(argv[2:]) <= _NPM_HARMLESS:
        return True
    lock = at / "npm-shrinkwrap.json"
    held = json.loads((lock if lock.is_file() else at / "package-lock.json").read_text(encoding="utf-8"))
    own = json.loads((at / "package.json").read_text(encoding="utf-8"))
    quiet = "--ignore-scripts" in argv
    if not isinstance(held.get("packages"), dict) or not quiet and set(own.get("scripts") or {}) & set(_NPM_SCRIPTS):
        return True
    for path, one in held["packages"].items():
        if one.get("hasInstallScript") and not quiet:
            return True
        if "node_modules/" not in path or one.get("link") or one.get("inBundle"):
            continue  # the product itself, a part of it, or a part of a package that is checked
        if not str(one.get("integrity", "")).startswith(("sha512-", "sha384-", "sha256-")):
            return True
    return False


def _gradle_unchecked(argv: Sequence[str], at: Path) -> bool:
    """Whether Gradle would load anything `verification-metadata.xml` holds no strong sum of. A file it does not name is red."""
    if any(word.startswith(_GRADLE_LOOSER) for word in argv[1:]) or not any(at.glob("settings.gradle*")):
        return True
    properties = at / "gradle.properties"
    if properties.is_file() and "dependency.verification" in properties.read_text(encoding="utf-8"):
        return True
    root = ElementTree.parse(at / "gradle" / "verification-metadata.xml").getroot()  # noqa: S314 - the product's own file
    if root.findtext("{*}configuration/{*}verify-metadata") != "true":
        return True
    if any(root.find(f"{{*}}configuration/{{*}}{looser}/*") is not None for looser in ("trusted-artifacts", "trusted-keys")):
        return True
    return any(one.find("{*}sha256") is None and one.find("{*}sha512") is None for one in root.iterfind(".//{*}artifact"))


def _unchecked(tool: Tool, argv: Sequence[str], at: Path) -> bool:
    """Whether `tool` may load something nobody checks. Maven has no file that says what it loads. NuGet has one, and the packs its SDK
    loads by itself do not stand in it."""
    check = {NPM: _npm_unchecked, GRADLE: _gradle_unchecked}.get(tool)
    if check is None:
        return True
    try:
        return check(argv, at)
    except (OSError, ValueError, AttributeError, ElementTree.ParseError):  # no such file, or one the tool will refuse
        return True


def nuget_config(root: "Path | None", start: str, url: str) -> str:
    """The product's nuget.config with the address of nuget.org replaced, or one that names it alone. The copy stands somewhere else and
    in place of every other one, so there may be one only, above where the command starts, and with no path relative to itself."""
    text = _NUGET_CONFIG
    if root is not None:
        listed = gitops.git(root, "ls-files", "--cached", "--others", "--exclude-standard", "--", ":(icase,glob)**/nuget.config")
        if not listed.ok:
            raise _Not("git does not say which nuget.config this product has")
        own = [Path(one) for one in listed.out.splitlines() if (root / one).is_file()]
        if len(own) > 1 or own and own[0].parent not in (Path(start), *Path(start).parents):
            raise _Not(f"one nuget.config above the project can be led there, and this product has {', '.join(map(str, own))}")
        if own:
            text = (root / own[0]).read_text(encoding="utf-8-sig")
    try:
        document = ElementTree.fromstring(text)  # noqa: S314 - the product's own file
    except ElementTree.ParseError:
        raise _Not("its nuget.config is no XML") from None
    sources = document.find("packageSources")
    if sources is None:
        sources = ElementTree.SubElement(document, "packageSources")
    added = sources.findall("add")
    paths = [one.get("value", "") for one in added] + [
        one.get("value", "") for one in document.iterfind("config/add")
        if one.get("key", "").lower() in ("globalpackagesfolder", "repositorypath")]
    if any("://" not in one and not one.startswith(("/", "%")) for one in paths):
        raise _Not("its nuget.config names a directory relative to itself")
    public = [one for one in added if one.get("value", "").rstrip("/").lower() == _NUGET_ORG]
    if not public and sources.find("clear") is None and all(one.get("key", "").lower() != _NUGET_NAME for one in added):
        public = [ElementTree.SubElement(sources, "add", key=_NUGET_NAME, protocolVersion="3")]  # what NuGet adds by itself
    if not public:
        raise _Not("its nuget.config does not name nuget.org")
    for one in public:
        one.set("value", nexusclient.repository(url, "nuget") + "index.json")
    if document.find("auditSources") is None:
        audit = ElementTree.SubElement(document, "auditSources")
        ElementTree.SubElement(audit, "add", key=_NUGET_NAME, value=_NUGET_ORG)
    return ElementTree.tostring(document, encoding="unicode", xml_declaration=True)


def content(tool: Tool, url: str, root: "Path | None" = None, start: str = "") -> str:
    """The file that leads `tool` to the server at `url`."""
    central, plugins = (nexusclient.repository(url, name) for name in GRADLE.repositories)
    if tool is NPM:
        return _NPMRC.format(npm=nexusclient.repository(url, "npm"))
    if tool is MAVEN:
        return _SETTINGS.format(maven_central=escape(central))
    if tool is GRADLE:
        insecure = "" if url.startswith("https:") else "\n            one.allowInsecureProtocol = true"
        return _INIT.format(maven_central=central, gradle_plugins=plugins, insecure=insecure)
    return nuget_config(root, start, url)


class Handed(NamedTuple):
    """What one line gets: docker's options, and its words with what Gradle needs among them."""

    options: tuple[str, ...]
    argv: list[str]


class Server:
    """The package server for one command. `used` is what the last line was led to it for."""

    def __init__(self, where: str, root: Path) -> None:
        self._where, self._root = where, root
        self._directory: "Path | None" = None
        self._asked: "dict[Tool, str]" = {}
        self._before: "set[str] | None" = None
        self.url = ""
        self.used: "tuple[Tool, ...]" = ()

    def _put(self, tool: Tool, text: str) -> Path:
        """One generated file. In the output root, because on the launcher's container route the daemon mounts nothing outside the tree."""
        if self._directory is None:
            outputs.root().mkdir(parents=True, exist_ok=True)
            self._directory = Path(tempfile.mkdtemp(prefix="package-server-", dir=outputs.root()))
        path = self._directory / tool.file
        path.write_text(text, encoding="utf-8")
        return path

    def remove(self) -> None:
        if self._directory is not None:
            shutil.rmtree(self._directory, ignore_errors=True)
            self._directory = None

    def _serves(self, tool: Tool, network: "str | None") -> str:
        """Why the server gives `tool` nothing, or "". Asked once per command."""
        if tool not in self._asked:
            verdicts = [nexusclient.check(self.url, name, _asked(network)) for name in tool.repositories]
            self._asked[tool] = next((one.said for one in verdicts if one.serves is not nexusclient.Serves.YES), "")
        return self._asked[tool]

    def _past(self, tool: Tool, why: str) -> None:
        nexusclient.went_past(f"{self._where}: {self.url} gives no {tool.name} package ({why}), so {tool.name} loads from the internet")

    def _led(self, tools: Sequence[Tool], network: "str | None", why_not: "Callable[[Tool], str]",
             root: "Path | None", start: str = "") -> "dict[Tool, Path]":
        """The file of each tool that is led to the server; the reason, said, for each other one."""
        led: "dict[Tool, Path]" = {}
        self.url = self.url or (nexusclient.address() if tools else "")
        for tool in tools if self.url else ():
            try:
                if why := why_not(tool) or self._serves(tool, network):
                    raise _Not(why)
                led[tool] = self._put(tool, content(tool, self.url, root, start))
            except _Not as reason:
                self._past(tool, str(reason))
        self.used = tuple(led)
        return led

    def for_line(self, argv: Sequence[str], start: str, network: "str | None", own: Sequence[str]) -> Handed:
        """What the line `argv` gets, which starts in the directory `start` below the product root. `own` are the variables the command
        sets itself: its own registry wins, and nothing is asked or said, as with a PIP_INDEX_URL."""
        line, words, mine = list(argv), names_in(argv), {name.lower() for name in own}
        first = posixpath.basename(line[0])
        settled = {NPM: mine & {"npm_config_registry", "npm_config_globalconfig"}, NUGET: mine & {"restoreconfigfile"}}
        tools = [] if network == "none" or "--offline" in words else [tool for tool in in_line(line) if not settled.get(tool)]

        def why_not(tool: Tool) -> str:
            if self.url.startswith("http:") and (_unchecked(tool, line, self._root / start) or mine & _JAVA_OPTIONS):
                return f"{tool.name} {nexusclient.PLAIN_HTTP}"
            if tool is NPM and words & _NPM_TALKS:
                return "the line talks to the registry itself"
            if tool is MAVEN and "maven_args" in mine and first not in MAVEN.words:
                return "the command sets MAVEN_ARGS itself"
            if tool is GRADLE and first not in GRADLE.words:
                return "Gradle can only be told when the line starts with it"
            return ""

        led = self._led(tools, network, why_not, self._root, start)
        if not led:
            return Handed((), line)
        assert self._directory is not None
        if self._before is None:
            self._before = self._holding()
        options = ["-v", f"{hostpath.translate(self._directory)}:{INSIDE}:ro"]
        if NPM in led:
            options += ["-e", f"npm_config_globalconfig={INSIDE}/{NPM.file}"]
        if NUGET in led:
            options += ["-e", f"RestoreConfigFile={INSIDE}/{NUGET.file}"]
        if GRADLE in led:
            line[1:1] = ["--init-script", f"{INSIDE}/{GRADLE.file}"]
        if MAVEN in led and first in MAVEN.words:
            line[1:1] = ["-gs", f"{INSIDE}/{MAVEN.file}"]
        elif MAVEN in led:
            options += ["-e", f"MAVEN_ARGS=-gs {INSIDE}/{MAVEN.file}"]  # read since Maven 3.9
        return Handed(tuple(options), line)

    def _holding(self) -> set[str]:
        """The tracked files that hold the server's address, and npm's lock files git does not know yet."""
        grep = ("grep", "-l", "-z", "-I", "-F")
        found = [gitops.git(self._root, *grep, "-e", _address_in(self.url)),
                 gitops.git(self._root, *grep, "--untracked", "-e", _address_in(self.url), "--", *_NPM_LOCKS)]
        if any(one.rc not in (0, 1) for one in found):
            log.warn(f"{self._where}: git does not say which files hold the address of the package server, so nothing checks that")
            return set()
        return {name for one in found for name in one.out.split("\0") if name}

    def left_behind(self) -> str:
        """The refusal of a command that wrote the server's address into a file git holds or would take, or "". Nobody outside of this
        network could use the file."""
        if self._before is None:
            return ""
        new = sorted(self._holding() - self._before)
        return (f"{self._where}: it wrote the address of the package server into {', '.join(new)}, and nobody outside of this network can "
                f"use that. Take the change back and run the command with `{nexusclient.VARIABLE}=` in front of it") if new else ""

    def blamed(self, code: int) -> str:
        """What to say behind a red run whose packages came from the server."""
        return (f"{self._where}: red (rc {code}) with the {', '.join(tool.name for tool in self.used)} packages of {self.url}. If a package "
                f"did not load above, `{nexusclient.VARIABLE}=` in front of the command loads from the internet")

    def for_build(self, dockerfiles: Mapping[str, str], network: "str | None") -> dict[str, list[str]]:
        """docker's `--secret` values for each image: the files its Dockerfile mounts and the server can serve. A build reads the address
        nowhere else, so it is in no argument, layer or history entry."""
        wanted = {name: in_dockerfile(text) for name, text in dockerfiles.items()}
        led = self._led([tool for tool in TOOLS if any(tool in some for some in wanted.values())], network,
                        lambda tool: f"{tool.name} {nexusclient.PLAIN_HTTP.removesuffix(' or hashes')}" if self.url.startswith("http:") else "",
                        None)
        return {name: [f"id={secret_id(tool)},src={led[tool]}" for tool in some if tool in led] for name, some in wanted.items()}


@contextmanager
def of(where: str, root: Path) -> Iterator[Server]:
    """The package server for one command, its generated files taken away at the end."""
    server = Server(where, root)
    try:
        yield server
    finally:
        server.remove()
