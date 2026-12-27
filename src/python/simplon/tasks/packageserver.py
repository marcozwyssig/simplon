"""npm, Maven, Gradle and NuGet through the network's package server, in a container (si#1054).

The address, the file that is asked for and what the answer means are `adapters.nexusclient`'s, as for pip. This module knows how each
tool is told, and when it may be.

NOTHING OF THE PRODUCT IS CHANGED, AND NO SETTING OF ITS OWN IS PASSED BY. Each tool gets a generated file from outside of the tree: npm a
global npmrc, Maven user settings, Gradle an init script, and NuGet, which has no level below the product's, a copy of the product's
nuget.config with the address of nuget.org replaced. Only the public registries are led to the server. Where a setting of the product
could be hidden by that file, or a login could go to the server, the tool is not led and one line says why. What stands only in the image
is not seen, nor a login a Gradle build gives its repository after declaring it.

WHAT WAS LOADED THROUGH THE SERVER IS FOUND OFFLINE, AND THE REVERSE. Maven files a package under the id of its repository, so the mirror
has the id `central`. Gradle files it under the address, so a script beside its cache adds the server's repositories when it is offline.

THE QUESTION IS ASKED FROM A CONTAINER ON THE COMMAND'S NETWORK. The machine may reach a server its containers do not, and the reverse.

OVER PLAIN HTTP nothing is led there.

A RED COMMAND IS NOT RUN AGAIN, because a line may do more than load; it names the server instead. A `prepare:` line is one that loads,
and runs once more without it.

A TOOL IS KNOWN BY ITS NAME IN THE LINE. One that a script of the product starts is not seen and loads from the internet.
"""
from __future__ import annotations

import hashlib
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

#: The wrappers a product keeps in its tree, so a path in front of the name is no reason to doubt it.
_WRAPPERS = frozenset({"mvnw", "gradlew"})
#: A line of nothing but these loads no package.
_LOADS_NOTHING = frozenset({"--version", "-v", "-V", "--help", "-h", "--info"})
#: What talks to the registry itself, the publishers `npx` starts included. The server only hands out copies.
_TALKS = {
    NPM: frozenset({"audit", "publish", "unpublish", "login", "logout", "adduser", "whoami", "deprecate", "dist-tag", "owner", "access",
                    "token", "semantic-release", "lerna", "changeset", "release-it"}),
    MAVEN: frozenset({"deploy", "site-deploy", "perform"}),
}
_NPMJS = "registry.npmjs.org"
#: A login in an npmrc for npmjs, or for whatever the registry is.
_NPM_LOGIN = re.compile(rf"^\s*(?://{re.escape(_NPMJS)}\b|(?:_auth|_authToken|_password|username)\s*=)", re.MULTILINE)
#: The same in the names of variables, and another npmrc of the user.
_NPM_LOGIN_NAME = re.compile(rf"npm_config_(?://{re.escape(_NPMJS)}\b|_auth$|_authtoken$|_password$|username$|userconfig$)")
#: Maven's options for a settings file, behind its name in a line or alone in a file of options.
_SETTINGS_OPTION = r"(?:-g?s|--(?:global-)?settings)"
_MAVEN_SETTINGS = re.compile(rf"\bmvnw?\b[^;&|]*\s{_SETTINGS_OPTION}")
_OWN_SETTINGS = re.compile(rf"(?:^|\s){_SETTINGS_OPTION}")
_CENTRAL = frozenset({"https://repo.maven.apache.org/maven2", "https://repo1.maven.org/maven2"})
_NPM_LOCKS = (":(glob)**/package-lock.json", ":(glob)**/npm-shrinkwrap.json")
_NUGET_ORG = "https://api.nuget.org/v3/index.json"
_NUGET_NAME = "nuget.org"

_NPMRC = "registry={npm}\n"
#: The mirror is called like what it stands for: a package is then found offline whichever of the two it came from. The empty login takes
#: the place of one the image's own settings may have for `central`, which is not the server's.
_SETTINGS = """<settings>
  <servers>
    <server>
      <id>central</id>
    </server>
  </servers>
  <mirrors>
    <mirror>
      <id>central</id>
      <mirrorOf>central</mirrorOf>
      <url>{maven_central}</url>
    </mirror>
  </mirrors>
</settings>
"""
#: Online each repository keeps its place, its name and its filters, and only its address changes. Offline, or in a container without a
#: network, no address is changed: behind each repository comes one with the server's address, since Gradle's cache knows a package by the
#: address it came from. Without a network Gradle is told that it is offline, or it gives up at the first repository it cannot reach and
#: never looks at the next one's packages in its cache. A copy that does only that stays in Gradle's own directory (@KEEP@ is this file), for the next command that is
#: offline, whoever starts it. A settings file that names no repository for plugins uses the portal without saying so, and is given it
#: by name. A repository with a login stays where it is, since the login would go along; so does one that does not say whether it has
#: one (Gradle does not promise that method). `beforeSettings` came with Gradle 6.0, and with 6.4 a repository says which files it reads.
_INIT = """def lead = @LEAD@
def keep = '@KEEP@'
def past = { why -> System.err.println("simplon: ${why}, so Gradle loads from the internet and not from the package server") }
if (org.gradle.util.GradleVersion.current().baseVersion < org.gradle.util.GradleVersion.version('6.4')) {
    if (lead) {
        past('this Gradle is older than 6.4')
    }
    return
}
def cut = gradle.startParameter.offline
try {
    cut = cut || Collections.list(NetworkInterface.getNetworkInterfaces()).findAll { it.up }.every { it.loopback }
} catch (Exception ignored) {
    // Gradle will say itself what it cannot reach
}
if (lead && !cut && keep) {
    try {
        def kept = new File(gradle.gradleUserHomeDir, 'init.d/simplon-packages-@HASH@.gradle')
        def text = new File(keep).text.replaceFirst('def lead = true', 'def lead = false')
        if (!kept.exists() || kept.text != text) {
            kept.parentFile.mkdirs()
            def made = new File(kept.path + '.' + UUID.randomUUID())
            made.text = text
            if (!made.renameTo(kept)) {
                made.delete()
                throw new IOException("${kept} cannot be written")
            }
        }
    } catch (Exception why) {
        lead = false
        past("an offline build would not find the packages again (${why.message})")
    }
}
if (!lead && !cut) {
    return
}
if (cut) {
    gradle.startParameter.offline = true
}
def served = [
    'https://repo.maven.apache.org/maven2': '@CENTRAL@',
    'https://repo1.maven.org/maven2': '@CENTRAL@',
    'https://plugins.gradle.org/m2': '@PLUGINS@',
]
def login = { one ->
    try {
        def held = one.getConfiguredCredentials()
        return held instanceof Provider ? held.present : held != null
    } catch (Exception ignored) {
        return true
    }
}
def said = false
def point = { repositories ->
    repositories.withType(MavenArtifactRepository).all { one ->
        def to = served[one.url?.toString()?.replaceAll('/+$', '')]
        if (to != null && cut) {
            def from = one.getMetadataSources()
            repositories.maven { two ->
                two.url = to
                two.metadataSources { into ->
                    if (from.gradleMetadataEnabled) into.gradleMetadata()
                    if (from.mavenPomEnabled) into.mavenPom()
                    if (from.artifactEnabled) into.artifact()
                    if (from.ignoreGradleMetadataRedirectionEnabled) into.ignoreGradleMetadataRedirection()
                }
            }
        } else if (to != null && login(one)) {
            if (!said) {
                past("its repository ${one.name} has a login that is not the server's")
            }
            said = true
        } else if (to != null) {
            one.url = to
        }
    }
}
beforeSettings { settings ->
    point(settings.buildscript.repositories)
    point(settings.pluginManagement.repositories)
    if (settings.hasProperty('dependencyResolutionManagement')) {
        point(settings.dependencyResolutionManagement.repositories)
    }
}
settingsEvaluated { settings ->
    if (settings.pluginManagement.repositories.isEmpty()) {
        settings.pluginManagement.repositories.gradlePluginPortal()
    }
}
allprojects { project ->
    point(project.buildscript.repositories)
    point(project.repositories)
}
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
    """The words of a line, a shell line's inside included. What has a directory in front of it is none."""
    return {word for word in _words(line) if "/" not in word}


def _words(line: Sequence[str]) -> list[str]:
    return re.findall(r"[\w./-]+", " ".join(line))


def in_line(line: Sequence[str]) -> list[Tool]:
    """The tools a line names. A path is one when the line starts with it, when it ends in a wrapper's name, or below a `bin`."""
    named = names_in(line)
    for word in _words(line):
        directory, name = posixpath.split(word)
        if directory and (word == line[0] or name in _WRAPPERS or posixpath.basename(directory) == "bin"):
            named.add(name)
    return [tool for tool in TOOLS if named & tool.words]


def in_dockerfile(text: str) -> list[Tool]:
    """The tools whose file a Dockerfile mounts."""
    return [tool for tool in TOOLS if re.search(rf"\bid=['\"]?{secret_id(tool)}\b(?!-)", text)]


def secret_id(tool: Tool) -> str:
    return f"simplon-{tool.name.lower()}"


def _address_in(url: str) -> str:
    """What a file holds that was written with the server's address, whatever the scheme."""
    return url.partition("://")[2] + "/repository/"


def _held(root: Path, what: str, *names: str) -> list[tuple[Path, str]]:
    """The product's files with one of `names` and their text, the ignored ones included, since a file with a login in it is one. Of the
    output only the commands' home counts: the rest is copies."""
    listed = gitops.git(root, "ls-files", "-z", "--cached", "--others", "--", *(f":(icase,glob)**/{name}" for name in names),
                        ":(exclude,glob)**/node_modules/**")
    if not listed.ok:
        raise _Not(f"git does not say which {what} this product has")
    output = outputs.root()
    found = []
    for name in sorted(set(listed.out.split("\0")) - {""}):
        path = root / name
        if not path.is_file() or path.is_relative_to(output) and not path.is_relative_to(output / outputs.HOME):
            continue
        try:
            found.append((Path(name), path.read_text(encoding="utf-8-sig")))
        except (OSError, UnicodeDecodeError):
            raise _Not(f"{name} cannot be read") from None
    return found


def _npm_own(root: Path, line: Sequence[str], own: Mapping[str, str]) -> str:
    """Why npm's own settings speak against another registry: a login goes to the address it was made for and to no other."""
    text = " ".join(line)
    if _NPMJS in text or "userconfig" in text or any(_NPM_LOGIN_NAME.match(name.lower()) for name in own):
        return f"the command names {_NPMJS}, a login or an npmrc of its own"
    held = [str(path) for path, said in _held(root, ".npmrc", ".npmrc") if _NPM_LOGIN.search(said)]
    return f"{', '.join(held)} holds a login for {_NPMJS}, which is not the server's" if held else ""


def _maven_own(root: Path, line: Sequence[str], own: Mapping[str, str]) -> str:
    """Why Maven's own settings speak against it: a settings file the generated one would hide, or another `central`."""
    if _MAVEN_SETTINGS.search(" ".join(line)) or _OWN_SETTINGS.search(own.get("MAVEN_ARGS", "")):
        return "the command names Maven settings of its own"
    for path, said in _held(root, "Maven files", "*settings*.xml", "maven.config", "*pom*.xml"):
        if path.name.lower() == "maven.config":
            if _OWN_SETTINGS.search(said):
                return f"{path} names Maven settings of its own"
        elif "settings" in path.name.lower():
            if "<settings" in said:
                return f"{path} is a Maven settings file of its own"
        elif "central" in said:
            try:
                document = ElementTree.fromstring(said)  # noqa: S314 - the product's own file
            except ElementTree.ParseError:
                return f"{path} is no XML"
            for one in (*document.iterfind(".//{*}repositories/{*}repository"),
                        *document.iterfind(".//{*}pluginRepositories/{*}pluginRepository")):
                named, at = ((one.findtext(f"{{*}}{what}") or "").strip() for what in ("id", "url"))
                if named == "central" and at.rstrip("/") not in _CENTRAL:
                    return f"{path} names a repository `central` of its own"
    return ""


def _says_nothing(config: str) -> bool:
    """Whether a nuget.config is the one `dotnet` writes into a home that has none: nuget.org and nothing else."""
    try:
        told = [one for section in ElementTree.fromstring(config) for one in section]  # noqa: S314 - written by a tool of the product
    except ElementTree.ParseError:
        return False
    return [(one.tag, one.get("value", "").rstrip("/").lower()) for one in told] in ([], [("add", _NUGET_ORG)])


def nuget_config(root: "Path | None", start: str, url: str) -> str:
    """The product's nuget.config with the address of nuget.org replaced, or one that names it alone. The copy stands somewhere else and
    in place of every other one, so there may be one only, above where the command starts, and with no path relative to itself."""
    text = _NUGET_CONFIG
    if root is not None:
        own = _held(root, "nuget.config", "nuget.config")
        shown = gitops.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ":(icase,glob)**/nuget.config")
        hidden = {str(path) for path, _ in own} - set(shown.out.split("\0"))
        own = [(path, said) for path, said in own if str(path) not in hidden or not _says_nothing(said)]
        if held := [str(path) for path, _ in own if str(path) in hidden]:
            raise _Not(f"git ignores {', '.join(held)}, so it may hold a source or a login of this machine")
        if len(own) > 1 or own and own[0][0].parent not in (Path(start), *Path(start).parents):
            raise _Not("one nuget.config above the project can be led there, and this product has "
                       + ", ".join(str(path) for path, _ in own))
        if own:
            text = own[0][1]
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


def gradle_init(url: str, *, lead: bool, keep: str = "") -> str:
    """Gradle's init script for the server at `url`. Without `lead` it only finds offline what the server gave before. `keep` is where
    the script stands for Gradle, when Gradle's directory outlives the command; an image does not learn the address."""
    central, plugins = (nexusclient.repository(url, name) for name in GRADLE.repositories)
    text = _INIT
    for name, value in (("LEAD", str(lead).lower()), ("KEEP", keep), ("CENTRAL", central), ("PLUGINS", plugins),
                        ("HASH", hashlib.sha256(url.encode()).hexdigest()[:12])):
        text = text.replace(f"@{name}@", value)
    return text


def content(tool: Tool, url: str, root: "Path | None" = None, start: str = "") -> str:
    """The file that leads `tool` to the server at `url`, for a command in the tree `root` or, without one, for an image build."""
    if tool is NPM:
        return _NPMRC.format(npm=nexusclient.repository(url, "npm"))
    if tool is MAVEN:
        return _SETTINGS.format(maven_central=escape(nexusclient.repository(url, "maven-central")))
    if tool is GRADLE:
        return gradle_init(url, lead=True, keep=f"{INSIDE}/{GRADLE.file}" if root else "")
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
        self._led_once = False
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
            self._asked[tool] = nexusclient.no_answer(self.url, network or "") or self._refusal(tool, network)
        return self._asked[tool]

    def _refusal(self, tool: Tool, network: "str | None") -> str:
        for name in tool.repositories:
            verdict = nexusclient.check(self.url, name, _asked(network))
            if verdict.serves is nexusclient.Serves.NO_ANSWER:
                nexusclient.gave_no_answer(self.url, network or "", verdict.said)
            if verdict.serves is not nexusclient.Serves.YES:
                return verdict.said
        return ""

    def _past(self, tool: Tool, why: str) -> None:
        nexusclient.went_past(f"{self._where}: {self.url} gives no {tool.name} package ({why}), so {tool.name} loads from the internet")

    def _led(self, tools: Sequence[Tool], network: "str | None", why_not: "Callable[[Tool], str]",
             root: "Path | None", start: str = "") -> "dict[Tool, Path]":
        """The file of each tool that is led to the server; the reason, said, for each other one."""
        led: "dict[Tool, Path]" = {}
        self.url = self.url or (nexusclient.address() if tools else "")
        for tool in tools if self.url else ():
            try:
                if self.url.startswith("http:"):
                    raise _Not(f"{tool.name} needs HTTPS")
                if why := why_not(tool):
                    raise _Not(why)
                text = content(tool, self.url, root, start)
                if why := self._serves(tool, network):
                    raise _Not(why)
                led[tool] = self._put(tool, text)
            except _Not as reason:
                self._past(tool, str(reason))
        self.used = tuple(led)
        return led

    def for_line(self, argv: Sequence[str], start: str, network: "str | None", own: Mapping[str, str]) -> Handed:
        """What the line `argv` gets, which starts in the directory `start` below the product root. `own` are the variables the command
        sets itself: its own registry wins, and nothing is asked or said, as with a PIP_INDEX_URL."""
        self.used = ()
        line, words, mine = list(argv), names_in(argv), {name.lower() for name in own}
        first = posixpath.basename(line[0])
        settled = {NPM: mine & {"npm_config_registry", "npm_config_globalconfig"}, NUGET: mine & {"restoreconfigfile"},
                   MAVEN: first in MAVEN.words and "-o" in words}
        named = [] if line[1:] and set(line[1:]) <= _LOADS_NOTHING else in_line(line)
        if network == "none" or "--offline" in words:
            return self._offline(line) if first in GRADLE.words and GRADLE in named else Handed((), line)

        def why_not(tool: Tool) -> str:
            if words & _TALKS.get(tool, frozenset()):
                return "the line talks to the registry itself"
            if tool is NPM:
                return _npm_own(self._root, line, own)
            if tool is MAVEN:
                return ("the command sets MAVEN_ARGS itself" if "maven_args" in mine and first not in MAVEN.words else
                        _maven_own(self._root, line, own))
            if tool is GRADLE and first not in GRADLE.words:
                return "Gradle can only be told when the line starts with it"
            if tool is NUGET and {"nuget", "source"} <= words:
                return "the line changes NuGet's sources itself"
            return ""

        led = self._led([tool for tool in named if not settled.get(tool)], network, why_not, self._root, start)
        if not led:
            return Handed((), line)
        self._led_once = True
        options = self._mount()
        if NPM in led:
            options += ["-e", f"npm_config_globalconfig={INSIDE}/{NPM.file}"]
        if NUGET in led:
            options += ["-e", f"RestoreConfigFile={INSIDE}/{NUGET.file}"]
        if GRADLE in led:
            line[1:1] = ["--init-script", f"{INSIDE}/{GRADLE.file}"]
        if MAVEN in led and first in MAVEN.words:
            line[1:1] = ["-s", f"{INSIDE}/{MAVEN.file}"]
        elif MAVEN in led:
            options += ["-e", f"MAVEN_ARGS=-s {INSIDE}/{MAVEN.file}"]  # read since Maven 3.9
        return Handed(tuple(options), line)

    def _mount(self) -> list[str]:
        assert self._directory is not None
        return ["-v", f"{hostpath.translate(self._directory)}:{INSIDE}:ro"]

    def _offline(self, line: list[str]) -> Handed:
        """A Gradle line that loads nothing: the server is not asked, and Gradle is told where the packages in its cache may be from.
        The script the filling command left in Gradle's directory says the same; it is not there when only the cache was kept."""
        url = nexusclient.address()
        if not url.startswith("https:"):
            return Handed((), line)
        self._put(GRADLE, gradle_init(url, lead=False))
        return Handed(tuple(self._mount()), [line[0], "--init-script", f"{INSIDE}/{GRADLE.file}", *line[1:]])

    def left_behind(self) -> str:
        """The refusal when a file git holds, or a lock file of npm it would take, has the server's address and the last commit does not,
        or "". Nobody outside of this network could use the file. Compared with the commit, so a second run says it again."""
        if not self._led_once:
            return ""
        grep, address = ("grep", "-l", "-z", "-I", "-F"), self.url.partition("://")[2] + "/repository/"
        now = [gitops.git(self._root, *grep, "-e", address),
               gitops.git(self._root, *grep, "--untracked", "-e", address, "--", *_NPM_LOCKS)]
        if any(one.rc not in (0, 1) for one in now):
            log.warn(f"{self._where}: git does not say which files hold the address of the package server, so nothing checks that")
            return ""
        new = {name for one in now for name in one.out.split("\0") if name}
        if new and gitops.git(self._root, "rev-parse", "-q", "--verify", "HEAD").ok:
            new -= {name.removeprefix("HEAD:") for name in gitops.git(self._root, *grep, "-e", address, "HEAD").out.split("\0")}
        return (f"{self._where}: the address of the package server stands in {', '.join(sorted(new))} and not in the last commit, and nobody "
                f"outside of this network can use that. Take the change back and run the command with `{nexusclient.VARIABLE}=` in front of "
                f"it, or commit it") if new else ""

    def blamed(self, code: int) -> str:
        """What to say behind a red run whose packages came from the server."""
        return (f"{self._where}: red (rc {code}) with the {', '.join(tool.name for tool in self.used)} packages of {self.url}. If a package "
                f"did not load above, `{nexusclient.VARIABLE}=` in front of the command loads from the internet")

    def for_build(self, dockerfiles: Mapping[str, str], network: "str | None") -> dict[str, list[str]]:
        """docker's `--secret` values for each image: the files its Dockerfile mounts and the server can serve. A build reads the address
        nowhere else, so it is in no argument, layer or history entry."""
        wanted = {name: in_dockerfile(text) for name, text in dockerfiles.items()}
        led = self._led([tool for tool in TOOLS if any(tool in some for some in wanted.values())], network, lambda tool: "", None)
        if self.url.startswith("https:") and GRADLE not in led and any(GRADLE in some for some in wanted.values()):
            # without `lead`: an earlier layer may hold packages of the server
            led[GRADLE] = self._put(GRADLE, gradle_init(self.url, lead=False))
        return {name: [f"id={secret_id(tool)},src={led[tool]}" for tool in some if tool in led] for name, some in wanted.items()}


@contextmanager
def of(where: str, root: Path) -> Iterator[Server]:
    """The package server for one command, its generated files taken away at the end."""
    server = Server(where, root)
    try:
        yield server
    finally:
        server.remove()
