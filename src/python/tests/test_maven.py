"""si#329: publishing a jar, the third publish coordinate beside `release:nuget` and `release:conan`.

WHY IT IS A COORDINATE AT ALL. The kernel BUILDS four languages (`tasks/profiles.py`: cpp, java, dotnet,
python) and, before this, published two. It has pinned a Gradle image since si#316 and could not hand the
result to anybody. GitHub Packages serves this kind - `release:conan`'s own comment lists Maven and Gradle
among them, which is also why conan took the other shape: for Conan there was no registry to publish TO.

WHY IT READS BACK. `release:image` asks the registry
whether the tag arrived, because "a push nobody verifies is the same defect as a report nobody reads". This
takes the stronger shape, and the verification distinguishes THREE outcomes rather than two - present,
absent, and could-not-ask - for the reason si#327 paid for three days earlier.

AAA; the name states the behaviour under test.
"""
import http.client
import http.server
import threading
import time

import pytest

from simplon.manifest import context
from simplon.manifest import results
from simplon.manifest.context import ProductContext
from simplon.tasks import maven

from conftest import lifecycle_name


# --- the pure layer ------------------------------------------------------------------------------------


def test_repository_url_is_built_from_the_declared_registry():
    # arrange / act / assert: one scheme, added here, so a manifest never carries one
    assert maven.repository_url("maven.pkg.github.com/marcozwyssig/firn") == \
        "https://maven.pkg.github.com/marcozwyssig/firn"


def test_repository_url_tolerates_a_trailing_slash():
    # arrange / act / assert: a doubled slash in a URL is a 404 that reads like a missing package
    assert maven.repository_url("maven.pkg.github.com/marcozwyssig/firn/") == \
        "https://maven.pkg.github.com/marcozwyssig/firn"


def test_pom_url_turns_the_group_into_path_segments():
    # arrange: Maven's layout is the group with every dot a directory
    # act
    url = maven.pom_url("maven.pkg.github.com/marcozwyssig/firn", "info.zwyssig.firn", "core", "0.2.0")

    # assert
    assert url == ("https://maven.pkg.github.com/marcozwyssig/firn/"
                   "info/zwyssig/firn/core/0.2.0/core-0.2.0.pom")


# --- the container line --------------------------------------------------------------------------------


def _pack_line(monkeypatch) -> list[str]:
    """The line the real `pack` hands to `stream` - since si#670 assembled by `nuget.docker_argv`, so these
    tests read the wiring rather than a copy of it."""
    seen: list = []
    monkeypatch.setattr(maven, "stream", lambda argv, cwd=None: (seen.append(list(argv)), 0)[1])
    maven.pack("firn")
    return seen[0]


def test_the_pack_neither_asks_for_a_token_nor_hands_the_container_one(_publishable, monkeypatch):
    """si#1309 (Marco, 2026-12-22): the container runs the product's Gradle build, so every plugin and dependency
    there could read the token, which may write in a release job. One the host holds stays on the host."""
    # arrange
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_on_the_host")
    monkeypatch.setattr(maven.githubpackages, "token", lambda: pytest.fail("the pack asked for the token"))

    # act
    argv = _pack_line(monkeypatch)

    # assert: `-e NAME` without a value would hand the host's over too, so the whole environment is pinned
    assert "--env-file" not in argv
    assert [argv[at + 1] for at, part in enumerate(argv) if part in ("-e", "--env")] == [
        f"GRADLE_USER_HOME={maven.WORKDIR}/{maven.GRADLE_HOME}"]
    assert not any("GITHUB_TOKEN" in part or "ghp_on_the_host" in part for part in argv)


def test_docker_argv_points_gradle_at_a_home_inside_the_mounted_tree(_publishable, monkeypatch):
    # arrange: si#325, measured by a consumer and paid for once already. The JVM reads `user.home` from
    # the passwd entry and IGNORES `$HOME`, so setting HOME does NOT move a gradle run - for root it is a
    # no-op. `GRADLE_USER_HOME` is therefore the only thing that works, not merely the tidier option.

    # act
    joined = " ".join(_pack_line(monkeypatch))

    # assert
    assert f"GRADLE_USER_HOME={maven.WORKDIR}/{maven.GRADLE_HOME}" in joined
    assert f":{maven.WORKDIR} " in joined


# --- the read-back, with three outcomes ----------------------------------------------------------------


def test_verify_reports_every_module_it_found(monkeypatch):
    # arrange: both POMs answer 200
    monkeypatch.setattr(maven, "_get", lambda url, token: maven.askagain.Answer(200))

    # act
    state, missing = maven.verify("maven.pkg.github.com/o/r", "g.h", ["core", "model"], "1.0", "t")

    # assert
    assert (state, missing) == (maven.PRESENT, [])


def test_verify_names_the_modules_that_are_not_there(monkeypatch):
    # arrange: one 200, one 404
    monkeypatch.setattr(maven, "_get", lambda url, token: maven.askagain.Answer(404 if "model" in url else 200))

    # act
    state, missing = maven.verify("maven.pkg.github.com/o/r", "g.h", ["core", "model"], "1.0", "t")

    # assert: the NAME, not a count - a reader has to know which one to look for
    assert state == maven.ABSENT
    assert missing == ["model"]


def test_verify_says_it_could_not_ask_rather_than_reporting_absence(monkeypatch):
    # arrange: the registry answered 401 - which is not "the jar is missing", it is "we were not allowed
    # to look". si#327's lesson: an outcome that cannot tell "nothing to do" from "failed" is a bug, and
    # here the third value is what keeps a scope problem from being reported as a failed publish.
    monkeypatch.setattr(maven, "_get", lambda url, token: maven.askagain.Answer(401))

    # act
    state, missing = maven.verify("maven.pkg.github.com/o/r", "g.h", ["core"], "1.0", "t")

    # assert
    assert state == maven.UNKNOWN
    assert missing == []


def test_the_three_verification_states_are_distinct():
    # arrange / act / assert
    assert len({maven.PRESENT, maven.ABSENT, maven.UNKNOWN}) == 3


# --- the refusals a product hits first ------------------------------------------------------------------


def test_a_registry_that_is_not_githubs_is_refused_by_name():
    # arrange: `registry:` is a MANIFEST KEY, and this module mints a GitHub token. A product writing
    # `registry: maven.example.com/team` would have that token posted to a third party.
    # act / assert
    with pytest.raises(ValueError) as caught:
        maven.repository_url("maven.example.com/team", checked=True)
    assert "maven.example.com" in str(caught.value)


def test_a_registry_carrying_a_scheme_is_refused_rather_than_silently_doubled():
    # arrange / act / assert: `https://https://...` is a URL error reported as a missing package
    with pytest.raises(ValueError):
        maven.repository_url("https://maven.pkg.github.com/o/r", checked=True)


# --- si#330: the coordinate answers the snapshot question itself ----------------------------------------
# The original ticket asks for this explicitly - "whether a publish hangs off a tag is a question this
# coordinate should answer EXPLICITLY rather than leave to each manifest". A snapshot republishes under one
# coordinate, which is right while a shape is moving and wrong the moment something builds against it. Both
# consumers that wanted this feature had the question open, so there was no product decision to inherit.


def test_a_snapshot_version_is_recognised_by_mavens_own_rule():
    # arrange / act / assert: Maven's rule is the literal suffix, and it is case-SENSITIVE - `-Snapshot`
    # is an ordinary release version to every tool in that ecosystem, which is a trap worth pinning
    assert maven.is_snapshot("0.1.0-SNAPSHOT") is True
    assert maven.is_snapshot("0.1.0") is False
    assert maven.is_snapshot("0.1.0-Snapshot") is False
    assert maven.is_snapshot("0.1.0-SNAPSHOT-1") is False


# --- si#337: the gradle task is the coordinate's, and `task:` is withdrawn ---------------------------------


def test_a_declared_task_is_refused_rather_than_ignored():
    # arrange: si#334's case - a task that never reaches the registry. Ignoring the key would run the
    # root `publish` instead of what the product named, a different publication with no word said.
    for declared in ["publishToMavenLocal", ":core:publish", ""]:
        # act
        with pytest.raises(ValueError) as caught:
            maven.refuse_withdrawn({"task": declared}, "firn")

        # assert: it names the key, the ticket, and the route that replaces it
        said = str(caught.value)
        assert "`task:` was withdrawn" in said and "si#337" in said
        assert "toolchain:run" in said
        # ... and the task the pack really runs (si#1269), not the one it ran before
        assert "`gradle simplonStage`" in said


def test_an_entry_without_the_withdrawn_key_passes():
    # arrange / act / assert
    maven.refuse_withdrawn({"registry": "maven.pkg.github.com/o/r", "group": "g"}, "firn")




def test_pack_refuses_a_declared_task_before_docker_is_touched(monkeypatch, tmp_path):
    # arrange: a complete entry that still carries the 0.24.0 key, read the way `pack` reads it. The
    # refusal has to come before a container could start - a helper nobody calls refuses nothing.
    path = tmp_path / "firn.yaml"
    path.write_text("words: 2\nartifacts:\n  firn:\n    kind: maven\n    registry: maven.pkg.github.com/o/r\n"
                    "    image: gradle:9.7.1-jdk21\n    group: g.h\n    modules: [core]\n    tag: '1.0'\n"
                    "    task: publishToMavenLocal\n", encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("firn", tmp_path, path))

    def no_docker():
        raise AssertionError("docker was reached before the withdrawn key was refused")
    monkeypatch.setattr(maven.docker, "ensure_docker", no_docker)

    # act / assert: 0.25.0's sentence, not the schema's generic "not a key" - the reader asks first
    with pytest.raises(ValueError, match="`task:` was withdrawn"):
        maven.pack("firn")


def test_verify_refuses_to_report_on_nothing(monkeypatch):
    # arrange: si#341's measurement - a registry that holds nothing, and no modules to ask about. The loop
    # would find nothing to disagree with and say PRESENT: a read-back that checked nothing, reported green.
    monkeypatch.setattr(maven, "_get", lambda url, token: maven.askagain.Answer(404))

    # act / assert: the function that makes the claim refuses, rather than relying on `_modules` upstream
    with pytest.raises(ValueError, match="checked nothing"):
        maven.verify("maven.pkg.github.com/o/r", "g.h", [], "1.0", "t")


def test_held_refuses_to_compare_nothing_rather_than_calling_it_all_there():
    # act / assert
    with pytest.raises(ValueError, match="handed no file to compare"):
        maven.held("maven.pkg.github.com/o/r", [], "t")


# --- si#412: the pack container is named, labelled, and removed on interrupt -------------------------

@pytest.fixture
def _publishable(monkeypatch, tmp_path):
    """A complete jar entry and every outside call `pack` and `push` make, answered - so only the line is left."""
    path = tmp_path / "firn.yaml"
    path.write_text("words: 2\nartifacts:\n  firn:\n    kind: maven\n    registry: maven.pkg.github.com/o/r\n"
                    "    image: gradle:9.7.1-jdk21\n    group: g.h\n    modules: [core]\n    tag: '1.0'\n    path: build/maven\n"
                    "  firn-check: { kind: test-result, path: build/firn-check.json }\n",
                    encoding="utf-8")
    monkeypatch.setattr(context, "_current", ProductContext("firn", tmp_path, path))
    monkeypatch.setattr(maven.docker, "ensure_docker", lambda: None)
    monkeypatch.setattr(maven.docker, "ownership_fault", lambda tops, root: "")
    monkeypatch.setattr(maven.githubpackages, "token", lambda: "t")
    monkeypatch.setattr(maven, "held", lambda registry, sent, token: maven.Held(list(sent), [], [], ""))
    monkeypatch.setattr(maven, "verify", lambda *a: (maven.PRESENT, []))

    def _stream(argv, cwd=None):  # the layout a real `gradle publish` leaves
        _stage(tmp_path / "build" / "maven")
        return 0
    monkeypatch.setattr(maven, "stream", _stream)


def test_the_pack_names_and_labels_its_container(_publishable, monkeypatch):
    # arrange
    seen: list = []
    monkeypatch.setattr(maven, "stream", lambda argv, cwd=None: (seen.append(list(argv)), 0)[1])

    # act
    maven.pack("firn")

    # assert
    lifecycle_name(seen[0], "firn")


def test_an_interrupted_pack_removes_the_container_it_named(_publishable, monkeypatch, removals):
    # arrange
    seen: list = []

    def _stream(argv, cwd=None):
        seen.append(list(argv))
        raise KeyboardInterrupt
    monkeypatch.setattr(maven, "stream", _stream)

    # act
    with pytest.raises(KeyboardInterrupt):
        maven.pack("firn")

    # assert
    assert removals == [lifecycle_name(seen[0], "firn")]


# --- si#344 C.3: pack stages, push uploads what was staged -----------------------------------------------

def _stage(staging, group="g.h", module="core", version="1.0"):
    """The layout `gradle publish` writes into a file repository: artefacts and checksums per version,
    maven-metadata.xml per module."""
    import hashlib
    base = staging.joinpath(*group.split("."), module)
    (base / version).mkdir(parents=True, exist_ok=True)
    for suffix in (".jar", ".pom", ".module"):
        (base / version / f"{module}-{version}{suffix}").write_text("x", encoding="utf-8")
    for suffix in (".jar.sha1", ".pom.sha1"):
        (base / version / f"{module}-{version}{suffix}").write_text(hashlib.sha1(b"x").hexdigest(), encoding="utf-8")
    (base / "maven-metadata.xml").write_text("<metadata/>", encoding="utf-8")
    (base / "maven-metadata.xml.sha1").write_text("x", encoding="utf-8")


def _as_tested(tmp_path, body, version="1.0"):
    """`body()` inside an evidence guard whose record ran `core` at `version` as staged now, the way
    `results.guarded` hands a release body what a green `test:maven` record named."""
    here = tmp_path / "build" / "maven" / "g" / "h" / "core" / version
    token = results._tested.set((results.Subject("firn-check", f"g.h:core:{version}",
                                                 maven.staged_id(here, "core", version)),))
    try:
        return body()
    finally:
        results._tested.reset(token)


def test_pack_argv_runs_the_aggregate_with_the_kernels_init_script():
    # act
    argv = maven.pack_argv("1.4.0")

    # assert: the aggregate, not the bare publish task, which selects in the root build only (si#1269)
    assert argv == ["gradle", "simplonStage", "-Pversion=1.4.0",
                    "--init-script", "/work/build/gradle-home/simplon-staging.gradle", "--no-daemon"]


def test_the_init_script_adds_the_staging_repository_to_every_publishing_project():
    # act
    text = maven.init_script_text("/work/build/maven")

    # assert
    assert 'name = "simplonStaging"' in text
    assert 'url = uri("/work/build/maven")' in text
    assert 'plugins.withId("maven-publish")' in text


def test_the_init_script_registers_the_aggregate_in_every_build_and_reaches_the_included_ones():
    """si#1269: the aggregate is what reaches an included build; `test_maven_pack_e2e` runs it in Gradle."""
    # act
    text = maven.init_script_text("/work/build/maven")

    # assert
    assert 'gradle.rootProject { root ->' in text
    assert 'root.tasks.register("simplonStage")' in text
    assert 'it.name == "publishAllPublicationsToSimplonStagingRepository"' in text
    assert 'root.gradle.includedBuilds.collect {' in text
    assert 'it.task(":simplonStage")' in text


def test_the_bodies_put_a_version_directorys_metadata_last_and_never_the_modules_own(tmp_path):
    # arrange: `_stage` writes the module's own maven-metadata.xml beside the version directory
    _stage(tmp_path)
    here = tmp_path / "g" / "h" / "core" / "1.0"
    (here / "maven-metadata.xml").write_text("<metadata/>", encoding="utf-8")
    (here / "notes.txt").write_text("sorts after the metadata by name", encoding="utf-8")

    # act
    sent = [relative for relative, _ in maven.bodies("g/h/core/1.0", maven.read_set(here))]

    # assert
    assert sent[-5:] == [f"g/h/core/1.0/maven-metadata.xml{suffix}"
                         for suffix in ("", ".md5", ".sha1", ".sha256", ".sha512")]
    assert sent.index("g/h/core/1.0/core-1.0.pom") < sent.index("g/h/core/1.0/maven-metadata.xml")
    # si#1239: the module's own metadata beside the version directories is no tested byte and is not uploaded
    assert all(relative.startswith("g/h/core/1.0/") for relative in sent)


def test_unstaged_names_a_module_the_pack_did_not_stage(tmp_path):
    # arrange
    _stage(tmp_path, module="core")

    # act
    missing = maven.unstaged(tmp_path, "g.h", ["core", "api"], "1.0")

    # assert
    assert missing == ["api"]


class _Recorder(http.server.BaseHTTPRequestHandler):
    puts: list = []
    status = 201
    #: How many PUTs from now on get no answer (the connection is closed), and whether such a PUT is stored first.
    silent = 0
    stores_silent = False
    #: What a garbled answer looks like to a client: a status line that is none (`http.client.BadStatusLine`).
    garbled = False
    stored: dict = {}
    #: How many PUTs from now on are stored and answered with a header that never ends.
    trickles = 0
    #: How a GET's answer trickles: "head", "body" or not at all; with "body" the length it names, if any.
    get_trickles = ""
    names = ""

    def do_PUT(self):  # noqa: N802 - the stdlib's spelling
        me = type(self)
        data = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        me.puts.append((self.path, self.headers.get("Authorization")))
        if me.trickles:
            me.trickles -= 1
            me.stored[self.path] = data
            self.close_connection = True
            began = time.monotonic()
            try:
                self.wfile.write(b"HTTP/1.1 201 Created\r\nX-More: ")
                while time.monotonic() - began < 30:
                    self.wfile.write(b" ")
                    time.sleep(0.05)
            except OSError:
                pass
            return
        if me.silent:
            me.silent -= 1
            if me.stores_silent:
                me.stored.setdefault(self.path, data)
            if me.garbled:
                self.wfile.write(b"nonsense\r\n\r\n")
            self.close_connection = True
            return
        if me.status == 201:
            me.stored[self.path] = data
        self.send_response(me.status)
        self.end_headers()

    def do_GET(self):  # noqa: N802 - the stdlib's spelling
        there = type(self).stored.get(self.path)
        if type(self).get_trickles:
            self.close_connection = True
            began = time.monotonic()
            try:
                self.wfile.write(b"HTTP/1.1 200 OK\r\n" + (b"X-More: " if type(self).get_trickles == "head" else (f"Content-Length: {type(self).names}\r\n\r\n" if type(self).names else "\r\n").encode()))
                while time.monotonic() - began < 30:
                    self.wfile.write(b" ")
                    time.sleep(0.05)
            except OSError:
                pass
            return
        self.send_response(404 if there is None else 200)
        if type(self).names:
            self.send_header("Content-Length", type(self).names)
        self.end_headers()
        self.wfile.write(there or b"")

    def log_message(self, *args):
        pass


@pytest.fixture
def _registry(monkeypatch):
    """A local HTTP server standing in for the registry; `repository_url` is pointed at it."""
    _Recorder.puts, _Recorder.status, _Recorder.stored = [], 201, {}
    _Recorder.silent, _Recorder.stores_silent, _Recorder.garbled, _Recorder.trickles = 0, False, False, 0
    _Recorder.get_trickles, _Recorder.names = "", ""
    monkeypatch.setattr(maven, "PAUSES", (0.0, 0.0, 0.0))
    server = http.server.HTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(maven, "repository_url",
                        lambda registry, checked=False: f"http://127.0.0.1:{server.server_port}/o/r")
    yield _Recorder
    server.shutdown()


def test_upload_puts_every_body_at_its_relative_path_with_the_token(tmp_path, _registry):
    # arrange
    bodies = [("g/h/core/1.0/core-1.0.jar", b"jar"), ("g/h/core/1.0/core-1.0.jar.sha1", b"abc")]

    # act
    status, refused = maven.upload("maven.pkg.github.com/o/r", bodies, "t")

    # assert
    assert (status, refused) == (0, "")
    assert [p for p, _ in _registry.puts] == ["/o/r/g/h/core/1.0/core-1.0.jar", "/o/r/g/h/core/1.0/core-1.0.jar.sha1"]
    assert {auth for _, auth in _registry.puts} == {"Bearer t"}


def test_an_answer_that_trickles_ends_within_the_files_limit_and_what_is_there_is_done(_registry, monkeypatch, capsys):
    """si#1446: every wait is short, so only a limit for the whole meets it."""
    # arrange
    monkeypatch.setattr(maven, "TIMEOUT", 1.0)
    _registry.trickles = 1
    done: list = []

    # act: in a thread, because without the limit it never ends
    working = threading.Thread(target=lambda: done.append(maven.upload("maven.pkg.github.com/o/r", [("g/h/core/1.0/core-1.0.jar", b"jar")], "t")),
                               daemon=True)
    working.start()
    working.join(10)

    # assert: read back and found, so not sent again
    assert done == [(0, "")] and len(_registry.puts) == 1
    assert "no answer to the upload of g/h/core/1.0/core-1.0.jar" in capsys.readouterr().out


@pytest.mark.parametrize("trickles, names", [("head", ""), ("body", ""), ("body", "1000")])
def test_a_reading_that_trickles_ends_as_a_whole_and_is_no_answer(_registry, monkeypatch, trickles, names):
    """Every wait is short, so only a limit for the whole meets it; without a named length the end of the connection
    looks like the end of the file, and half a file is never what the registry holds."""
    # arrange
    monkeypatch.setattr(maven.limits, "SLOWEST_UPLOAD", 1000)
    monkeypatch.setattr(maven, "READ_START", 0.5)
    monkeypatch.setattr(maven, "UNNAMED", 1000)
    _registry.get_trickles, _registry.names = trickles, names
    got: list = []

    # act: in a thread, because without the limit it lasts as long as the server likes
    working = threading.Thread(target=lambda: got.append(maven._get(f"{maven.repository_url('maven.pkg.github.com/o/r')}/x", "t")), daemon=True)
    working.start()
    working.join(8)

    # assert
    assert [(each.status, each.body, each.stands) for each in got] == [(0, b"", False)] and "not finished within" in got[0].said


@pytest.mark.parametrize("names, size", [("3", 3), ("", maven.UNNAMED)])
def test_a_reading_gets_the_time_of_the_size_the_registry_names(_registry, monkeypatch, names, size):
    # arrange: a big file on a slow line arrives long after the time for the answer's first line
    monkeypatch.setattr(maven, "READ_START", 0.5)
    given: list = []
    known = maven.wholelimit.End.allow
    monkeypatch.setattr(maven.wholelimit.End, "allow", lambda self, seconds: (given.append(seconds), known(self, seconds))[1])
    _registry.stored["/o/r/x"] = b"jar"
    _registry.names = names

    # act
    got = maven._get(f"{maven.repository_url('maven.pkg.github.com/o/r')}/x", "t")

    # assert: without a name it is the time of a big file
    assert got.body == b"jar" and given == [maven.limits.upload(size, 0.5)] and maven.limits.upload(maven.UNNAMED) > 3600


def test_upload_stops_at_the_first_refused_file_and_names_it(tmp_path, _registry):
    # arrange
    bodies = [("g/h/core/1.0/core-1.0.jar", b"jar"), ("g/h/core/1.0/core-1.0.pom", b"pom")]
    _registry.status = 403

    # act
    status, refused = maven.upload("maven.pkg.github.com/o/r", bodies, "t")

    # assert
    assert status == 403
    assert refused == "g/h/core/1.0/core-1.0.jar"
    assert len(_registry.puts) == 1


@pytest.mark.parametrize("garbled", [False, True])
def test_a_put_without_an_answer_is_sent_again_and_said(_registry, capsys, garbled):
    # arrange (si#1355): the registry stored nothing, so the read-back says 404
    bodies = [("g/h/core/1.0/core-1.0.jar", b"jar"), ("g/h/core/1.0/core-1.0.pom", b"pom")]
    _registry.silent, _registry.garbled = 2, garbled

    # act
    answer = maven.upload("maven.pkg.github.com/o/r", bodies, "t")

    # assert
    assert answer == (0, "")
    assert [p.rsplit("/", 1)[1] for p, _ in _registry.puts] == ["core-1.0.jar"] * 3 + ["core-1.0.pom"]
    said = capsys.readouterr()
    assert (said.out + said.err).count("no answer to the upload of g/h/core/1.0/core-1.0.jar") == 2


def test_a_put_without_an_answer_that_was_stored_is_not_sent_again(_registry):
    # arrange (si#1355)
    _registry.silent, _registry.stores_silent = 1, True

    # act
    answer = maven.upload("maven.pkg.github.com/o/r", [("g/h/core/1.0/core-1.0.jar", b"jar")], "t")

    # assert
    assert answer == (0, "")
    assert len(_registry.puts) == 1


def test_a_put_without_an_answer_stops_at_other_bytes(_registry):
    # arrange (si#1355): somebody else's file is there when it is read back
    _registry.silent = 1
    _registry.stored["/o/r/g/h/core/1.0/core-1.0.jar"] = b"other"

    # act
    status, refused = maven.upload("maven.pkg.github.com/o/r", [("g/h/core/1.0/core-1.0.jar", b"jar")], "t")

    # assert
    assert status == maven.OTHER_BYTES and refused == "g/h/core/1.0/core-1.0.jar"
    assert len(_registry.puts) == 1


def test_the_registrys_own_metadata_is_sent_again_and_never_compared(_registry):
    # arrange (si#1355): GitHub writes `maven-metadata.xml` itself, so other bytes there are no second origin (si#436)
    _registry.silent = 1
    _registry.stored["/o/r/g/h/core/1.0/maven-metadata.xml"] = b"the registry's"

    # act
    answer = maven.upload("maven.pkg.github.com/o/r", [("g/h/core/1.0/maven-metadata.xml", b"ours")], "t")

    # assert
    assert answer == (0, "")
    assert len(_registry.puts) == 2


def test_a_registry_that_never_answers_ends_after_the_last_attempt(_registry):
    # arrange (si#1355)
    _registry.silent = 99
    bodies = [("g/h/core/1.0/core-1.0.jar", b"jar"), ("g/h/core/1.0/core-1.0.pom", b"pom")]

    # act
    status, refused = maven.upload("maven.pkg.github.com/o/r", bodies, "t")

    # assert
    assert status == maven.NO_ANSWER and refused == "g/h/core/1.0/core-1.0.jar"
    assert len(_registry.puts) == 1 + len(maven.PAUSES)


@pytest.mark.parametrize("status, says, never", [
    (maven.NO_ANSWER, "no answer", ("refused", "HTTP", "scope")),
    (maven.OTHER_BYTES, "other bytes", ("HTTP", "scope")),
    (403, "HTTP 403", ("no answer",)),
])
def test_the_push_says_which_way_the_upload_ended(_publishable, monkeypatch, tmp_path, capsys, status, says, never):
    # arrange (si#1355): firn's release read "HTTP 1" and a hint about token scopes for a lost connection
    _stage(tmp_path / "build" / "maven")
    monkeypatch.setattr(maven, "upload", lambda *a, **k: (status, "g/h/core/1.0/core-1.0.jar"))
    monkeypatch.setattr(maven, "verify", lambda *a: pytest.fail("read back after a failed upload"))

    # act
    rc = _as_tested(tmp_path, lambda: maven.push("firn"))

    # assert
    said = "".join(capsys.readouterr())
    error = said[said.index("ERR"):]
    assert rc == 1
    assert says in error and "g/h/core/1.0/core-1.0.jar" in error
    assert not [word for word in never if word in error], error


def test_a_push_with_nothing_staged_for_its_version_names_the_pack_command(_publishable, monkeypatch):
    # act / assert
    with pytest.raises(ValueError, match="nothing staged for 1.0 under build/maven: run `build:maven-pack` first"):
        maven.push("firn")


def test_the_push_uploads_and_then_reads_back(_publishable, monkeypatch, tmp_path):
    # arrange
    _stage(tmp_path / "build" / "maven")
    calls: list = []
    monkeypatch.setattr(maven, "upload", lambda *a, **k: calls.append("upload") or (0, ""))
    monkeypatch.setattr(maven, "verify", lambda *a: calls.append("verify") or (maven.PRESENT, []))

    # act
    rc = _as_tested(tmp_path, lambda: maven.push("firn"))

    # assert
    assert rc == 0
    assert calls == ["upload", "verify"]


def test_a_release_version_already_published_is_refused_before_anything_is_uploaded(_publishable, monkeypatch,
                                                                                   tmp_path):
    # arrange
    _stage(tmp_path / "build" / "maven")
    monkeypatch.setattr(maven, "held", lambda *a: maven.Held([], [], ["core-1.0.jar: other bytes"], ""))
    monkeypatch.setattr(maven, "upload", lambda *a, **k: pytest.fail("uploaded although refused"))

    # act
    rc = _as_tested(tmp_path, lambda: maven.push("firn"))

    # assert
    assert rc == 1


def test_a_staging_path_outside_the_output_root_is_refused_before_anything_is_deleted(_publishable, tmp_path):
    # arrange
    path = tmp_path / "firn.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("path: build/maven", "path: ."), encoding="utf-8")
    (tmp_path / "keep.txt").write_text("x", encoding="utf-8")

    # act / assert
    with pytest.raises(ValueError, match="is not inside the output root"):
        maven.pack("firn")
    assert (tmp_path / "keep.txt").exists()


def test_a_pack_that_exits_0_and_staged_nothing_is_a_failed_step(_publishable, monkeypatch, capsys):
    # arrange: gradle answers 0 and writes nothing
    monkeypatch.setattr(maven, "stream", lambda argv: 0)

    # act
    rc = maven.pack("firn")

    # assert
    assert rc == 1
    assert "staged nothing for core" in capsys.readouterr().err


# --- si#1216: the version is the release tag's, mapped the way the vsix maps it ----------------------------

def _gradle_obeying_the_version(seen: list, tmp_path):
    """A stand-in for `gradle publish` that stages under the `-Pversion=` it is handed, as a real build does."""
    def _stream(argv, cwd=None):
        seen.append(list(argv))
        version = next(part.split("=", 1)[1] for part in argv if part.startswith("-Pversion="))
        _stage(tmp_path / "build" / "maven", version=version)
        return 0
    return _stream


def test_a_release_tag_packs_its_version_without_the_v(_publishable, monkeypatch, tmp_path):
    # arrange: a release passes `--tag v1.2.3`; Maven's version is 1.2.3, the way `vsix.version_for` reads it
    seen: list = []
    monkeypatch.setattr(maven, "stream", _gradle_obeying_the_version(seen, tmp_path))

    # act
    rc = maven.pack("firn", tag="v1.2.3")

    # assert: the line gradle ran and the directory `staged()` read agree on one version
    assert rc == 0
    assert "-Pversion=1.2.3" in seen[0]
    assert (tmp_path / "build" / "maven" / "g" / "h" / "core" / "1.2.3" / "core-1.2.3.pom").is_file()


def test_a_release_tag_reaches_the_push_as_the_same_version(_publishable, monkeypatch, tmp_path):
    # arrange: the pack staged 1.2.3; the push is handed the same `--tag v1.2.3`
    _stage(tmp_path / "build" / "maven", version="1.2.3")
    versions: list = []
    monkeypatch.setattr(maven, "held", lambda registry, sent, token: versions.append(
        {relative.split("/")[-2] for relative, _ in sent}) or maven.Held(list(sent), [], [], ""))
    monkeypatch.setattr(maven, "upload", lambda registry, bodies, token:
                        versions.append({relative.split("/")[-2] for relative, _ in bodies}) or (0, ""))
    monkeypatch.setattr(maven, "verify", lambda *a: versions.append(a[3]) or (maven.PRESENT, []))

    # act
    rc = _as_tested(tmp_path, lambda: maven.push("firn", tag="v1.2.3"), version="1.2.3")

    # assert: the probe, the files uploaded and the read-back all speak of 1.2.3
    assert rc == 0
    assert versions == [{"1.2.3"}, {"1.2.3"}, "1.2.3"]


@pytest.mark.parametrize("tag", ["sha-abc", "1.2.3", "v1.2", "v1.2.3-rc1"])
@pytest.mark.parametrize("task", [maven.pack, maven.push])
def test_a_tag_that_is_no_release_is_refused_naming_the_form(_publishable, monkeypatch, task, tag):
    # arrange: a published Maven version cannot be taken back, so a near miss is refused, never mapped
    monkeypatch.setattr(maven, "stream", lambda *a, **k: pytest.fail("gradle ran on a refused tag"))
    monkeypatch.setattr(maven, "upload", lambda *a, **k: pytest.fail("uploaded on a refused tag"))

    # act / assert
    with pytest.raises(ValueError, match=rf"'{tag}' is no release tag vX\.Y\.Z"):
        task("firn", tag=tag)


def test_a_constant_tag_on_the_entry_stays_verbatim(_publishable, monkeypatch, tmp_path):
    # arrange: a `tag:` the manifest declares is the product's own constant, not a release tag; even one the
    # `--tag` rule would refuse stays as written
    path = tmp_path / "firn.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("tag: '1.0'", "tag: 1.0-SNAPSHOT"), encoding="utf-8")
    seen: list = []
    monkeypatch.setattr(maven, "stream", _gradle_obeying_the_version(seen, tmp_path))

    # act
    rc = maven.pack("firn")

    # assert
    assert rc == 0
    assert "-Pversion=1.0-SNAPSHOT" in seen[0]


# --- si#1239: test:maven, the result release:maven holds its upload against ---------------------------------

import hashlib  # noqa: E402
import json  # noqa: E402
import zipfile  # noqa: E402

_POM = ('<?xml version="1.0"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0">\n'
        '  <groupId>{group}</groupId>\n  <artifactId>{artifact}</artifactId>\n  <version>{version}</version>\n'
        '  <packaging>{packaging}</packaging>\n{dependencies}</project>\n')


def _real(staging, group="g.h", module="core", version="1.0", entries=("g/h/Core.class",), pom_module=None,
          pom_version=None, jar=True, packaging="jar", depends_on=()):
    """What `gradle publish` stages for one module or marker: a real zip as the jar, a POM naming its coordinate."""
    here = staging.joinpath(*group.split("."), module, version)
    here.mkdir(parents=True, exist_ok=True)
    if jar:
        with zipfile.ZipFile(here / f"{module}-{version}.jar", "w") as archive:
            for entry in entries:
                archive.writestr(entry, "x")
    dependencies = "".join(f"  <dependencies><dependency><groupId>{g}</groupId><artifactId>{a}</artifactId>"
                           f"<version>{v}</version></dependency></dependencies>\n" for g, a, v in depends_on)
    (here / f"{module}-{version}.pom").write_text(_POM.format(
        group=group, artifact=pom_module or module, version=pom_version or version, packaging=packaging,
        dependencies=dependencies), encoding="utf-8")
    return here


def _record(tmp_path):
    return json.loads((tmp_path / "build" / "firn-check.json").read_text(encoding="utf-8"))


def _with_plugins(tmp_path, *plugins):
    path = tmp_path / "firn.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "    modules: [core]\n", f"    modules: [core]\n    gradle_plugins: [{', '.join(plugins)}]\n"), encoding="utf-8")


def test_a_staged_module_with_its_jar_and_pom_is_green_and_named_with_both_digests(_publishable, tmp_path):
    # arrange
    here = _real(tmp_path / "build" / "maven")

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 0
    record = _record(tmp_path)
    assert record["verdict"] == 0
    assert [(run["reference"], run["verdict"]) for run in record["runs"]] == [("g.h:core:1.0", 0)]
    jar, pom = (here / "core-1.0.jar").read_bytes(), (here / "core-1.0.pom").read_bytes()
    assert record["runs"][0]["id"] == f"core-1.0.jar:{maven._sha256_of(jar)},core-1.0.pom:{maven._sha256_of(pom)}"


@pytest.mark.parametrize("breakage, said", [
    (lambda here: (here / "core-1.0.jar").unlink(), "core-1.0.jar is missing"),
    (lambda here: (here / "core-1.0.pom").unlink(), "core-1.0.pom is missing"),
    (lambda here: (here / "core-1.0-sources.jar").write_bytes((here / "core-1.0.jar").read_bytes()),
     "core-1.0-sources.jar is staged, and `sources` is a forbidden classifier"),
    (lambda here: (here / "core-1.0-javadoc.jar").write_bytes((here / "core-1.0.jar").read_bytes()),
     "`javadoc` is a forbidden classifier"),
    (lambda here: (here / "core-1.0.jar").write_text("not a zip", encoding="utf-8"), "is not a readable jar"),
    (lambda here: (here / "core-1.0.pom").write_text(
        (here / "core-1.0.pom").read_text(encoding="utf-8").replace("<artifactId>core<", "<artifactId>other<"),
        encoding="utf-8"), "names artifactId 'other', not 'core'"),
    (lambda here: (here / "core-1.0.pom").write_text(
        (here / "core-1.0.pom").read_text(encoding="utf-8").replace("<version>1.0<", "<version>2.0<"),
        encoding="utf-8"), "names version '2.0', not '1.0'"),
    (lambda here: (here / "core-1.0.pom").write_text("<project", encoding="utf-8"), "is not readable XML"),
])
def test_a_module_not_fit_to_upload_is_red_and_says_why(_publishable, tmp_path, capsys, breakage, said):
    # arrange
    breakage(_real(tmp_path / "build" / "maven"))

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 1
    assert _record(tmp_path)["verdict"] == 1
    assert said in _record(tmp_path)["runs"][0]["problem"]
    assert said in capsys.readouterr().err


@pytest.mark.parametrize("entry", ["Core.java", "g/h/Core.java"])
def test_a_java_source_in_a_jar_is_red_at_any_depth(_publishable, tmp_path, entry):
    # arrange
    _real(tmp_path / "build" / "maven", entries=("g/h/Core.class", entry))

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 1
    assert f"core-1.0.jar holds 1 forbidden entry ({entry})" in _record(tmp_path)["runs"][0]["problem"]


def test_nothing_staged_at_the_version_is_red(_publishable, tmp_path):
    # arrange: staged at another version than the entry's
    _real(tmp_path / "build" / "maven", version="0.9")

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 1
    assert "nothing is staged for it" in _record(tmp_path)["runs"][0]["problem"]


def test_an_empty_forbid_list_forbids_nothing_and_an_absent_one_the_defaults(_publishable, tmp_path):
    # arrange
    here = _real(tmp_path / "build" / "maven", entries=("Core.java",))
    (here / "core-1.0-sources.jar").write_bytes((here / "core-1.0.jar").read_bytes())

    # act
    allowed = maven.check("firn", results="firn-check", forbid_classifiers=[], forbid_entries=[])
    defaulted = maven.check("firn", results="firn-check")

    # assert
    assert (allowed, defaulted) == (0, 1)


def test_a_release_tag_checks_the_version_the_pack_staged(_publishable, tmp_path):
    # arrange
    _real(tmp_path / "build" / "maven", version="1.2.3")

    # act
    rc = maven.check("firn", tag="v1.2.3", results="firn-check")

    # assert
    assert rc == 0
    assert _record(tmp_path)["runs"][0]["reference"] == "g.h:core:1.2.3"


def test_no_module_is_red_never_green(_publishable, tmp_path, monkeypatch):
    # arrange: `_modules` refuses an empty declaration today; the verdict must not lean on that
    monkeypatch.setattr(maven, "_modules", lambda spec, name: [])

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 1
    assert (_record(tmp_path)["verdict"], _record(tmp_path)["runs"]) == (1, [])


def test_a_refused_setup_leaves_no_record_from_an_earlier_run(_publishable, tmp_path):
    # arrange
    _real(tmp_path / "build" / "maven")
    assert maven.check("firn", results="firn-check") == 0

    # act / assert
    with pytest.raises(ValueError, match="is no release tag"):
        maven.check("firn", tag="1.0", results="firn-check")
    assert not (tmp_path / "build" / "firn-check.json").exists()


@pytest.mark.parametrize("name, pattern, matched", [
    ("Core.java", "**/*.java", True), ("a/b/Core.java", "**/*.java", True), ("Core.javax", "**/*.java", False),
    ("a/Core.java", "*.java", False), ("Core.java", "*.java", True), ("META-INF/", "**/*.java", False),
])
def test_glob_matches_reads_double_star_as_any_number_of_directories(name, pattern, matched):
    # act / assert
    assert maven.glob_matches(name, pattern) is matched


# --- si#1239: release:maven publishes only what test:maven ran ---------------------------------------------

def test_a_green_check_lets_the_push_upload_exactly_what_it_ran(_publishable, tmp_path, monkeypatch):
    # arrange: the real record, read by the real guard
    _real(tmp_path / "build" / "maven")
    assert maven.check("firn", results="firn-check") == 0
    uploaded: list = []
    monkeypatch.setattr(maven, "upload", lambda registry, bodies, token: uploaded.extend(bodies) or (0, ""))

    # act
    rc = results.guarded(("firn-check",), lambda: maven.push("firn"))

    # assert: the set as read, each followed by the four checksums derived from it
    assert rc == 0
    names = [relative.rsplit("/", 1)[1] for relative, _ in uploaded]
    assert names == [f"{base}{suffix}" for base in ("core-1.0.jar", "core-1.0.pom")
                     for suffix in ("", ".md5", ".sha1", ".sha256", ".sha512")]


def test_a_jar_restaged_after_the_test_is_refused_before_the_token_is_asked(_publishable, tmp_path, monkeypatch,
                                                                           capsys):
    # arrange
    here = _real(tmp_path / "build" / "maven")
    assert maven.check("firn", results="firn-check") == 0
    _real(tmp_path / "build" / "maven", entries=("g/h/Core.class", "g/h/Other.class"))
    monkeypatch.setattr(maven.githubpackages, "token", lambda: pytest.fail("asked for the token"))
    monkeypatch.setattr(maven, "upload", lambda *a, **k: pytest.fail("uploaded a jar the test did not run"))

    # act
    rc = results.guarded(("firn-check",), lambda: maven.push("firn"))

    # assert
    assert rc == 1
    assert "g.h:core:1.0 changed after it was tested" in capsys.readouterr().err
    assert here.is_dir()


def test_a_push_bound_to_no_evidence_is_refused(_publishable, tmp_path, monkeypatch, capsys):
    # arrange
    _real(tmp_path / "build" / "maven")
    monkeypatch.setattr(maven, "upload", lambda *a, **k: pytest.fail("uploaded untested"))

    # act
    rc = maven.push("firn")

    # assert
    assert rc == 1
    assert "no evidence bound" in capsys.readouterr().err


def test_a_dry_run_asks_the_registry_and_uploads_nothing(_publishable, tmp_path, monkeypatch, capsys):
    # arrange
    _real(tmp_path / "build" / "maven")
    asked: list = []
    monkeypatch.setattr(maven, "held", lambda registry, sent, token: asked.append(len(sent))
                        or maven.Held(list(sent), [], [], ""))
    monkeypatch.setattr(maven, "upload", lambda *a, **k: pytest.fail("a dry run uploaded"))
    monkeypatch.setattr(maven, "verify", lambda *a: pytest.fail("a dry run read back"))

    # act
    rc = _as_tested(tmp_path, lambda: maven.push("firn", dry_run=True))

    # assert
    assert rc == 0
    assert asked == [10]
    out = capsys.readouterr().out
    assert "does not prove it may write there" in out
    assert "dry run: would upload 10 file(s)" in out and "g/h/core/1.0/core-1.0.jar.sha1" in out


def test_a_dry_run_refuses_what_a_real_run_refuses(_publishable, tmp_path, monkeypatch):
    # arrange: the version is taken, and the evidence is stale
    _real(tmp_path / "build" / "maven")
    monkeypatch.setattr(maven, "held", lambda *a: maven.Held([], [], ["core-1.0.jar: other bytes"], ""))

    # act / assert
    assert _as_tested(tmp_path, lambda: maven.push("firn", dry_run=True)) == 1
    assert maven.push("firn", dry_run=True) == 1


# --- si#1239 (Marco, option B'): a Gradle plugin's marker, a POM with no jar ---------------------------------

_PLUGIN = "info.zwyssig.firn.gradle"


def _plugin_staged(tmp_path, **marker_kwargs):
    staging = tmp_path / "build" / "maven"
    _real(staging)
    group, artifact = maven.marker(_PLUGIN)
    kwargs = {"jar": False, "packaging": "pom", "depends_on": (("g.h", "core", "1.0"),)} | marker_kwargs
    return _real(staging, group=group, module=artifact, **kwargs)


def test_a_plugin_marker_is_a_pom_with_no_jar_depending_on_a_staged_module(_publishable, tmp_path):
    # arrange
    _with_plugins(tmp_path, _PLUGIN)
    here = _plugin_staged(tmp_path)

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 0
    runs = _record(tmp_path)["runs"]
    assert [run["reference"] for run in runs] == ["g.h:core:1.0", f"{_PLUGIN}:{_PLUGIN}.gradle.plugin:1.0"]
    pom = f"{_PLUGIN}.gradle.plugin-1.0.pom"
    assert runs[1]["id"] == f"{pom}:{maven._sha256_of((here / pom).read_bytes())}"


@pytest.mark.parametrize("kwargs, said", [
    ({"jar": True}, "a plugin marker is a POM with no jar"),
    ({"depends_on": ()}, "depends on no module this entry stages with a jar"),
    ({"depends_on": (("g.h", "other", "1.0"),)}, "depends on no module this entry stages with a jar"),
    ({"depends_on": (("g.h", "core", "0.9"),)}, "depends on no module this entry stages with a jar"),
    ({"pom_module": "wrong"}, "names artifactId 'wrong'"),
])
def test_a_plugin_marker_not_fit_to_upload_is_red(_publishable, tmp_path, kwargs, said):
    # arrange
    _with_plugins(tmp_path, _PLUGIN)
    _plugin_staged(tmp_path, **kwargs)

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 1
    assert said in _record(tmp_path)["runs"][1]["problem"]


def test_a_marker_never_excuses_a_modules_missing_jar(_publishable, tmp_path):
    # arrange: the marker is fine, the module it depends on lost its jar
    _with_plugins(tmp_path, _PLUGIN)
    _plugin_staged(tmp_path)
    (tmp_path / "build" / "maven" / "g" / "h" / "core" / "1.0" / "core-1.0.jar").unlink()

    # act
    rc = maven.check("firn", results="firn-check")

    # assert: the module is red, and the marker depends on no module staged WITH a jar
    assert rc == 1
    runs = _record(tmp_path)["runs"]
    assert "core-1.0.jar is missing" in runs[0]["problem"]
    assert runs[1]["verdict"] == 1


def test_a_missing_marker_is_red(_publishable, tmp_path):
    # arrange
    _with_plugins(tmp_path, _PLUGIN)
    _real(tmp_path / "build" / "maven")

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 1
    assert "nothing is staged for it" in _record(tmp_path)["runs"][1]["problem"]


def test_the_push_uploads_the_marker_and_asks_the_registry_for_it(_publishable, tmp_path, monkeypatch):
    # arrange
    _with_plugins(tmp_path, _PLUGIN)
    _plugin_staged(tmp_path)
    assert maven.check("firn", results="firn-check") == 0
    seen: dict = {}
    monkeypatch.setattr(maven, "held", lambda registry, sent, token: seen.setdefault(
        "asked", [relative for relative, _ in sent]) and maven.Held(list(sent), [], [], ""))
    monkeypatch.setattr(maven, "upload", lambda registry, bodies, token:
                        seen.setdefault("files", [relative for relative, _ in bodies]) and (0, ""))
    monkeypatch.setattr(maven, "verify", lambda *a: seen.setdefault("read", a[5]) and (maven.PRESENT, []))

    # act
    rc = results.guarded(("firn-check",), lambda: maven.push("firn"))

    # assert
    assert rc == 0
    assert seen["read"] == (_PLUGIN,)
    path = f"info/zwyssig/firn/gradle/{_PLUGIN}.gradle.plugin/1.0/{_PLUGIN}.gradle.plugin-1.0.pom"
    assert path in seen["files"]
    assert seen["asked"] == seen["files"]


def test_a_jar_staged_beside_a_marker_after_the_test_is_refused(_publishable, tmp_path, monkeypatch, capsys):
    # arrange
    _with_plugins(tmp_path, _PLUGIN)
    here = _plugin_staged(tmp_path)
    assert maven.check("firn", results="firn-check") == 0
    (here / f"{_PLUGIN}.gradle.plugin-1.0.jar").write_bytes(b"late")
    monkeypatch.setattr(maven, "upload", lambda *a, **k: pytest.fail("uploaded an untested jar"))

    # act
    rc = results.guarded(("firn-check",), lambda: maven.push("firn"))

    # assert
    assert rc == 1
    assert f"{_PLUGIN}:{_PLUGIN}.gradle.plugin:1.0 changed after it was tested" in capsys.readouterr().err


def test_verify_and_staged_reach_the_marker_under_its_own_group(tmp_path, monkeypatch):
    # arrange
    asked: list = []
    monkeypatch.setattr(maven, "_get", lambda url, token: maven.askagain.Answer(asked.append(url) or 404))

    # act
    state, missing = maven.verify("maven.pkg.github.com/o/r", "g.h", ["core"], "1.0", "t", markers=("a.b",))
    unstaged = maven.unstaged(tmp_path, "g.h", ["core"], "1.0", markers=("a.b",))

    # assert
    assert asked[1] == "https://maven.pkg.github.com/o/r/a/b/a.b.gradle.plugin/1.0/a.b.gradle.plugin-1.0.pom"
    assert (state, missing) == (maven.ABSENT, ["core", "a.b:a.b.gradle.plugin"])
    assert unstaged == ["core", "a.b:a.b.gradle.plugin"]


def test_a_module_missing_its_jar_has_no_id_so_no_comparison_reads_it_as_tested(_publishable, tmp_path, capsys):
    # arrange: a POM alone, and evidence that names the module with what is there now
    here = _real(tmp_path / "build" / "maven", jar=False)

    # act
    maven.check("firn", results="firn-check")
    rc = _as_tested(tmp_path, lambda: maven.push("firn"))

    # assert
    assert _record(tmp_path)["runs"][0]["id"] == ""
    assert maven.staged_id(here, "core", "1.0") == ""
    assert rc == 1
    assert "g.h:core:1.0: its id cannot be read" in capsys.readouterr().err


def test_a_jar_swapped_after_the_evidence_check_is_never_what_is_uploaded(_publishable, tmp_path, monkeypatch,
                                                                         _registry):
    # arrange: the comparison passes on the tested jar; then the jar is re-staged before the upload
    here = _real(tmp_path / "build" / "maven")
    tested = (here / "core-1.0.jar").read_bytes()
    assert maven.check("firn", results="firn-check") == 0
    compared = maven.results_mod.refused_untested

    def _then_swap(*a, **k):
        verdict = compared(*a, **k)
        (here / "core-1.0.jar").write_bytes(b"swapped after the comparison")
        return verdict
    monkeypatch.setattr(maven.results_mod, "refused_untested", _then_swap)
    bodies: dict = {}
    real_put = maven._put
    monkeypatch.setattr(maven, "_put", lambda url, data, token: bodies.setdefault(url.split("/o/r/")[1], data)
                        and real_put(url, data, token))

    # act
    rc = results.guarded(("firn-check",), lambda: maven.push("firn"))

    # assert: the bytes sent are the bytes compared, read once, never the file on disk afterwards
    assert rc == 0
    assert bodies["g/h/core/1.0/core-1.0.jar"] == tested
    assert bodies["g/h/core/1.0/core-1.0.jar.sha256"] == hashlib.sha256(tested).hexdigest().encode()


# --- si#1239 review: a scalar forbid list, a partial publish, an unreadable file, the plugin list, the counts -----

@pytest.mark.parametrize("key, value", [("forbid_classifiers", "tests"), ("forbid_entries", "**/*.java"),
                                        ("forbid_classifiers", [""]), ("forbid_entries", [1])])
def test_a_forbid_list_that_is_no_list_of_strings_is_refused_not_split_into_characters(_publishable, tmp_path,
                                                                                       key, value):
    # arrange: `with:` hands the body what the manifest wrote; a list parameter's type is not checked on the way
    _real(tmp_path / "build" / "maven")

    # act / assert
    with pytest.raises(ValueError, match=rf"`{key}` is a list of non-empty strings"):
        maven.check("firn", results="firn-check", **{key: value})
    assert not (tmp_path / "build" / "firn-check.json").exists()


@pytest.mark.parametrize("unreadable", ["core-1.0.jar", "core-1.0.pom"])
def test_an_unreadable_jar_or_pom_is_red_with_a_reason_not_a_crash(_publishable, tmp_path, monkeypatch, unreadable):
    # arrange: as non-root a mode-000 file cannot be opened; root reads it, so the read is made to fail the same way
    here = _real(tmp_path / "build" / "maven")
    target = here / unreadable
    real_read = maven.Path.read_bytes

    def _read_bytes(self):
        if self == target:
            raise PermissionError(13, "Permission denied", str(self))
        return real_read(self)
    monkeypatch.setattr(maven.Path, "read_bytes", _read_bytes)
    monkeypatch.setattr(maven.zipfile, "ZipFile", _refusing(maven.zipfile.ZipFile, target))
    monkeypatch.setattr(maven.ElementTree, "parse", _refusing(maven.ElementTree.parse, target))

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 1
    run = _record(tmp_path)["runs"][0]
    assert run["id"] == ""
    assert "Permission denied" in run["problem"]


def _refusing(real, target):
    def _call(path, *a, **k):
        if maven.Path(path) == target:
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *a, **k)
    return _call


def test_an_empty_plugin_id_is_refused_when_the_manifest_is_read(_publishable, tmp_path):
    # arrange: the schema's `texts` shape refuses it, so every maven task says so before anything runs
    path = tmp_path / "firn.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "    modules: [core]\n", "    modules: [core]\n    gradle_plugins: ['']\n"), encoding="utf-8")

    # act / assert
    with pytest.raises(ValueError, match="'gradle_plugins' must be a list of non-empty strings"):
        maven.check("firn", results="firn-check")


def test_the_push_counts_the_plugin_markers_it_uploaded(_publishable, tmp_path, monkeypatch, capsys):
    # arrange
    _with_plugins(tmp_path, _PLUGIN)
    _plugin_staged(tmp_path)
    assert maven.check("firn", results="firn-check") == 0
    monkeypatch.setattr(maven, "upload", lambda *a, **k: (0, ""))

    # act
    rc = results.guarded(("firn-check",), lambda: maven.push("firn"))

    # assert
    assert rc == 0
    assert "uploaded 15 file(s) and read back 1 module(s) and 1 plugin marker(s) at 1.0" in capsys.readouterr().out


# --- si#1239, Marco: "check the whole file set" -------------------------------------------------------------

def _sums(here, name):
    import hashlib
    data = (here / name).read_bytes()
    (here / f"{name}.sha1").write_text(hashlib.sha1(data).hexdigest(), encoding="utf-8")
    (here / f"{name}.md5").write_text(hashlib.md5(data).hexdigest(), encoding="utf-8")


def _whole(tmp_path):
    """One module as Gradle stages it: jar, POM, `.module`, each with its checksums."""
    here = _real(tmp_path / "build" / "maven")
    (here / "core-1.0.module").write_text('{"formatVersion": "1.1"}', encoding="utf-8")
    for name in ("core-1.0.jar", "core-1.0.pom", "core-1.0.module"):
        _sums(here, name)
    return here


def _jar(path, *entries):
    with zipfile.ZipFile(path, "w") as archive:
        for entry in entries:
            archive.writestr(entry, "x")


def test_the_reviews_measurement_a_sources_jar_and_module_staged_after_a_green_test_upload_nothing(
        _publishable, tmp_path, monkeypatch, _registry, capsys):
    # arrange: green over jar and POM; then a sources jar holding a .java and a .module appear beside them.
    # Measured on 447eb582: both were uploaded and the push returned 0.
    here = _real(tmp_path / "build" / "maven")
    assert maven.check("firn", results="firn-check") == 0
    _jar(here / "core-1.0-sources.jar", "g/h/Core.java")
    (here / "core-1.0.module").write_text("{}", encoding="utf-8")

    # act
    rc = results.guarded(("firn-check",), lambda: maven.push("firn"))

    # assert
    assert rc == 1
    assert _registry.puts == []
    assert "g.h:core:1.0 changed after it was tested" in capsys.readouterr().err


def test_the_record_covers_every_file_of_the_set_and_leaves_the_checksums_out(_publishable, tmp_path):
    # arrange
    here = _whole(tmp_path)

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 0
    named = [part.split(":", 1)[0] for part in _record(tmp_path)["runs"][0]["id"].split(",")]
    assert named == ["core-1.0.jar", "core-1.0.module", "core-1.0.pom"]
    assert maven.staged_id(here, "core", "1.0") == _record(tmp_path)["runs"][0]["id"]


@pytest.mark.parametrize("restage", [
    lambda here: _jar(here / "core-1.0-sources.jar", "Core.java"),
    lambda here: (here / "core-1.0.module").write_text('{"changed": true}', encoding="utf-8"),
    lambda here: (here / "core-1.0.module").unlink(),
    lambda here: (here / "notes.txt").write_text("added", encoding="utf-8"),
], ids=["sources-jar-added", "module-changed", "module-removed", "other-file-added"])
def test_a_file_added_changed_or_removed_after_the_test_is_refused_before_the_token(_publishable, tmp_path,
                                                                                     monkeypatch, capsys, restage):
    # arrange
    here = _whole(tmp_path)
    assert maven.check("firn", results="firn-check") == 0
    restage(here)
    monkeypatch.setattr(maven.githubpackages, "token", lambda: pytest.fail("asked for the token"))
    monkeypatch.setattr(maven, "upload", lambda *a, **k: pytest.fail("uploaded a set the test did not run"))

    # act
    rc = results.guarded(("firn-check",), lambda: maven.push("firn"))

    # assert
    assert rc == 1
    assert "g.h:core:1.0 changed after it was tested" in capsys.readouterr().err


def test_the_push_uploads_the_set_with_checksums_it_derives_and_no_staged_checksum(_publishable, tmp_path,
                                                                                   monkeypatch):
    # arrange: staged checksums that hold
    here = _whole(tmp_path)
    assert maven.check("firn", results="firn-check") == 0
    sent: list = []
    monkeypatch.setattr(maven, "upload", lambda registry, bodies, token: sent.extend(bodies) or (0, ""))

    # act
    rc = results.guarded(("firn-check",), lambda: maven.push("firn"))

    # assert: every file of the set, each with four checksums computed from the bytes sent beside it
    assert rc == 0
    by_name = {relative.rsplit("/", 1)[1]: data for relative, data in sent}
    assert set(by_name) == {f"{base}{suffix}" for base in ("core-1.0.jar", "core-1.0.module", "core-1.0.pom")
                            for suffix in ("", ".md5", ".sha1", ".sha256", ".sha512")}
    for base in ("core-1.0.jar", "core-1.0.module", "core-1.0.pom"):
        for algorithm in ("md5", "sha1", "sha256", "sha512"):
            assert by_name[f"{base}.{algorithm}"] == hashlib.new(algorithm, by_name[base]).hexdigest().encode()
    assert by_name["core-1.0.jar"] == (here / "core-1.0.jar").read_bytes()


@pytest.mark.parametrize("breakage, said", [
    (lambda here: (here / "core-1.0.jar.sha1").write_text("0" * 40, encoding="utf-8"),
     "core-1.0.jar.sha1 does not name the sha1 of core-1.0.jar"),
    # the security review's case: the right digest first, anything after it
    (lambda here: (here / "core-1.0.jar.sha1").write_text(
        hashlib.sha1((here / "core-1.0.jar").read_bytes()).hexdigest() + "\n<script>untested</script>\n",
        encoding="utf-8"), "core-1.0.jar.sha1 does not name the sha1 of core-1.0.jar"),
    (lambda here: (here / "gone.jar.sha1").write_text("0" * 40, encoding="utf-8"),
     "gone.jar.sha1 is the checksum of gone.jar, which is not staged"),
], ids=["wrong-digest", "digest-and-trailing-bytes", "orphan"])
def test_a_staged_checksum_that_does_not_hold_is_red_and_no_staged_checksum_byte_is_uploaded(
        _publishable, tmp_path, monkeypatch, breakage, said):
    # arrange
    here = _whole(tmp_path)
    breakage(here)
    sent: list = []
    monkeypatch.setattr(maven, "upload", lambda registry, bodies, token: sent.extend(bodies) or (0, ""))

    # act: the test diagnoses the staging; a push past it (evidence forced) still sends only derived checksums
    red = maven.check("firn", results="firn-check")
    _as_tested(tmp_path, lambda: maven.push("firn"))

    # assert
    assert red == 1
    assert said in _record(tmp_path)["runs"][0]["problem"]
    by_name = {relative.rsplit("/", 1)[1]: data for relative, data in sent}
    assert "gone.jar.sha1" not in by_name
    assert by_name["core-1.0.jar.sha1"] == hashlib.sha1((here / "core-1.0.jar").read_bytes()).hexdigest().encode()


def test_an_unreadable_file_of_the_set_is_red_with_its_reason(_publishable, tmp_path, monkeypatch):
    # arrange
    here = _whole(tmp_path)
    target = here / "core-1.0.module"
    real_read = maven.Path.read_bytes

    def _read_bytes(self):
        if self == target:
            raise PermissionError(13, "Permission denied", str(self))
        return real_read(self)
    monkeypatch.setattr(maven.Path, "read_bytes", _read_bytes)

    # act
    rc = maven.check("firn", results="firn-check")

    # assert
    assert rc == 1
    run = _record(tmp_path)["runs"][0]
    assert run["id"] == ""
    assert "core-1.0.module cannot be read: [Errno 13] Permission denied" in run["problem"]


# --- si#1239, last round: snapshots, a file that vanishes ---------------------------------------------------

@pytest.mark.parametrize("task", ["check", "push"])
def test_a_snapshot_version_is_refused_by_name_not_reported_as_a_missing_jar(_publishable, tmp_path, task):
    # arrange: Gradle stages a snapshot under timestamped names (core-1.0-20261218.213359-1.jar, measured by the
    # re-review), so `<module>-<version>.jar` is never there; Marco: refuse, place release:maven for a tag
    path = tmp_path / "firn.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("tag: '1.0'", "tag: 1.0-SNAPSHOT"), encoding="utf-8")
    _real(tmp_path / "build" / "maven", version="1.0-SNAPSHOT")
    body = (lambda: maven.check("firn", results="firn-check")) if task == "check" else (lambda: maven.push("firn"))

    # act / assert
    with pytest.raises(ValueError, match=r"1\.0-SNAPSHOT is a snapshot, and test:maven and release:maven publish "
                                         r"no snapshot"):
        body()


def test_a_file_that_vanishes_before_it_is_read_is_red_not_a_crash(_publishable, tmp_path, monkeypatch, capsys):
    # arrange: listed, then gone when read
    here = _whole(tmp_path)
    target = here / "core-1.0.module"
    real_read = maven.Path.read_bytes

    def _read_bytes(self):
        if self == target:
            raise FileNotFoundError(2, "No such file or directory", str(self))
        return real_read(self)
    monkeypatch.setattr(maven.Path, "read_bytes", _read_bytes)

    # act
    red = maven.check("firn", results="firn-check")
    pushed = _as_tested(tmp_path, lambda: maven.push("firn"))

    # assert
    assert (red, pushed) == (1, 1)
    assert "core-1.0.module cannot be read: [Errno 2]" in _record(tmp_path)["runs"][0]["problem"]
    assert "g.h:core:1.0: its id cannot be read" in capsys.readouterr().err


def test_a_version_directory_that_vanishes_while_it_is_listed_is_red_not_a_crash(tmp_path, monkeypatch):
    # arrange
    here = tmp_path / "gone"
    here.mkdir()
    monkeypatch.setattr(maven.Path, "iterdir", lambda self: (_ for _ in ()).throw(
        FileNotFoundError(2, "No such file or directory", str(self))))

    # act
    found = maven.read_set(here)

    # assert
    assert found.unreadable and maven.id_of(found, "core", "1.0") == ""


# --- si#1284: a release that failed after its upload is re-run ----------------------------------------------
#
# THE REGISTRY BELOW IS A STAND-IN, and what it does is of two kinds.
# MEASURED against GitHub's own, GET only, on a public package (2026-12-22): 401 for a bad or absent token, 404 for
# a file or package that is not there, `.md5`/`.sha1`/`.sha256` served as bare hex, and every other file as a 302 to
# a signed URL on ANOTHER host that needs no token.
# ASSUMED, because measuring it needs an upload: a PUT of a file that is already there is a 409 and changes nothing,
# and a file is readable as soon as its PUT was answered. NOT MEASURED EITHER: what GitHub answers a valid token that
# has no access to a private package (404 would look like "not there"; a wrong token is a 401).

_HELD, _VERIFY = maven.held, maven.verify


class _Packages(http.server.BaseHTTPRequestHandler):
    files: dict = {}
    puts: list = []
    storage_auth: list = []
    storage = ""
    refuse_put_after: "int | None" = None
    get_status: dict = {}

    def _answer(self, status, body=b"", **headers):
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - the stdlib's spelling
        kind = type(self)
        name = self.path.removeprefix("/o/r/")
        if self.headers.get("Authorization") != "Bearer t":
            return self._answer(401)
        for suffix, status in kind.get_status.items():
            if name.endswith(suffix):
                return self.close_connection if status == 599 else self._answer(status)
        if name not in kind.files:
            return self._answer(404)
        if name.endswith((".md5", ".sha1", ".sha256")):
            return self._answer(200, kind.files[name])
        return self._answer(302, Location=f"{kind.storage}/{name}")

    def do_PUT(self):  # noqa: N802
        kind = type(self)
        name = self.path.removeprefix("/o/r/")
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        kind.puts.append(name)
        if self.headers.get("Authorization") != "Bearer t":
            return self._answer(401)
        if name in kind.files:
            return self._answer(409)
        if kind.refuse_put_after is not None and len(kind.puts) > kind.refuse_put_after:
            return self._answer(500)
        kind.files[name] = body
        return self._answer(201)

    def log_message(self, *args):
        pass


class _Storage(_Packages):
    def do_GET(self):  # noqa: N802
        _Packages.storage_auth.append(self.headers.get("Authorization"))
        return self._answer(200, _Packages.files[self.path.removeprefix("/")])


@pytest.fixture
def _packages(_publishable, tmp_path, monkeypatch):
    """`core` staged and green, and `held`, `upload` and `verify` for real against the stand-in registry."""
    _real(tmp_path / "build" / "maven")
    assert maven.check("firn", results="firn-check") == 0
    _Packages.files, _Packages.puts, _Packages.storage_auth = {}, [], []
    _Packages.refuse_put_after, _Packages.get_status = None, {}
    servers = [http.server.HTTPServer(("127.0.0.1", 0), kind) for kind in (_Packages, _Storage)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    _Packages.storage = f"http://localhost:{servers[1].server_port}"
    monkeypatch.setattr(maven, "repository_url",
                        lambda registry, checked=False: f"http://127.0.0.1:{servers[0].server_port}/o/r")
    monkeypatch.setattr(maven, "held", _HELD)
    monkeypatch.setattr(maven, "verify", _VERIFY)
    yield _Packages
    for server in servers:
        server.shutdown()
        server.server_close()


def _release(**kwargs):
    return results.guarded(("firn-check",), lambda: maven.push("firn", **kwargs))


def test_a_rerun_over_the_same_bytes_uploads_nothing_and_is_green(_packages, capsys):
    # arrange
    assert _release() == 0
    assert len(_packages.puts) == 10
    _packages.puts.clear()

    # act
    rc = _release()

    # assert
    assert rc == 0
    assert _packages.puts == []
    assert "all 10 file(s) with the tested bytes: nothing to upload" in capsys.readouterr().out


def test_a_rerun_after_a_partial_upload_sends_only_the_missing_files(_packages, capsys):
    # arrange: the registry took three files and failed on the fourth
    _packages.refuse_put_after = 3
    assert _release() == 1
    there = set(_packages.files)
    assert len(there) == 3
    _packages.puts.clear()
    _packages.refuse_put_after = None

    # act
    rc = _release()

    # assert
    assert rc == 0
    assert len(_packages.puts) == 7 and not set(_packages.puts) & there
    assert "3 already there with the tested bytes" in capsys.readouterr().out


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("name", ["core-1.0.jar", "core-1.0.pom.sha1"])
def test_one_file_with_other_bytes_refuses_the_release_before_any_upload(_packages, capsys, name, dry_run):
    # arrange: that file alone is there, so every other one would have been uploaded
    _packages.files[f"g/h/core/1.0/{name}"] = b"other"

    # act
    rc = _release(dry_run=dry_run)

    # assert: named, with both digests
    assert rc == 1
    assert _packages.puts == []
    said = capsys.readouterr().err
    assert f"g/h/core/1.0/{name}: the registry holds {maven._sha256_of(b'other')} (5 bytes), tested was sha256:" in said


def test_the_token_stays_with_the_registry_and_never_reaches_the_storage_host(_packages):
    # arrange
    assert _release() == 0

    # act: the comparison and the read-back both follow the redirect
    _release()

    # assert
    assert _packages.storage_auth and set(_packages.storage_auth) == {None}


@pytest.mark.parametrize("status", [401, 403])
def test_a_registry_that_will_not_be_read_is_red_in_a_rehearsal_and_a_warning_in_a_real_run(_packages, capsys, status):
    # arrange
    _packages.get_status = {"": status}

    # act
    rehearsed = _release(dry_run=True)
    rehearsal_said = capsys.readouterr().err
    real = _release()
    said = capsys.readouterr()

    # assert: si#330's rule stands for the real run: a token that may not read is no version that is taken
    assert (rehearsed, real) == (1, 0)
    assert f"core-1.0.jar (HTTP {status})" in rehearsal_said and "cannot tell what the release would meet" in rehearsal_said
    assert len(_packages.puts) == 10
    assert "Proceeding" in said.out + said.err


@pytest.mark.parametrize("unanswered", [
    {".pom": 503},      # the jar answered 404, and the POM there may be a foreign one
    {".pom": 401},      # a token that read one file may read, so this is no token that may not
    {"": 503},          # the very first question
    {".jar": 599},      # no answer at all (the stand-in closes the connection)
])
def test_an_upload_never_starts_beside_a_file_the_registry_did_not_answer_for(_packages, capsys, unanswered):
    # arrange: a foreign POM is there, so an upload would leave a version of two origins
    _packages.files["g/h/core/1.0/core-1.0.pom"] = b"foreign"
    _packages.get_status = unanswered

    # act
    rc = _release()

    # assert
    assert rc == 1
    assert _packages.puts == []
    assert "Nothing was uploaded; run it again" in capsys.readouterr().err


def test_a_rehearsal_that_met_only_404_does_not_say_the_token_read_anything(_packages, capsys):
    # act: GitHub may answer 404 to a token that has no access, which nobody has measured
    rc = _release(dry_run=True)

    # assert
    assert rc == 0
    said = capsys.readouterr().out
    assert "The registry answered 404 for every file" in said and "The token read" not in said
    assert "does not prove it may write there" in said


def test_a_different_file_sends_the_reader_to_the_answer_before_the_next_version(_packages, capsys):
    # arrange: a 200 that is no jar - an empty body, as a proxy or a login page would be some other body
    _packages.files["g/h/core/1.0/core-1.0.jar"] = b""

    # act
    rc = _release()

    # assert: the size shows it, and the re-run comes before the new version
    assert rc == 1
    said = capsys.readouterr().err
    assert "(0 bytes)" in said
    assert said.index("run it again") < said.index("cut a new version")


def test_a_comparison_cut_short_over_files_already_there_uploads_nothing(_packages, capsys):
    # arrange: the jar is there, and the registry stops answering at the POM
    assert _release() == 0
    _packages.puts.clear()
    _packages.get_status = {".pom": 503}

    # act
    rc = _release()

    # assert
    assert rc == 1
    assert _packages.puts == []
    assert "core-1.0.pom (HTTP 503 in 4 attempts over" in capsys.readouterr().err


def test_a_rehearsal_over_a_partial_upload_lists_only_what_is_missing(_packages, capsys):
    # arrange
    _packages.refuse_put_after = 3
    assert _release() == 1
    _packages.puts.clear()
    capsys.readouterr()

    # act
    rc = _release(dry_run=True)

    # assert
    assert rc == 0
    assert _packages.puts == []
    said = capsys.readouterr().out
    assert "would upload 7 file(s)" in said and "3 already there" in said
    assert "The token read 3 file(s) back" in said
    assert "core-1.0.jar.sha256" in said and "core-1.0.jar.sha1\n" not in said


def test_the_metadata_the_registry_rewrites_is_not_compared(monkeypatch):
    # arrange: a version directory's own metadata, which the registry holds in its own words
    monkeypatch.setattr(maven, "_get", lambda url, token: maven.askagain.Answer(200, b"x"))
    metadata = ("g/h/core/1.0/maven-metadata.xml", b"staged")

    # act
    done = _HELD("maven.pkg.github.com/o/r", [("g/h/core/1.0/core-1.0.jar", b"x"), metadata], "t")

    # assert
    assert done == maven.Held([], ["g/h/core/1.0/core-1.0.jar"], [], "")


def test_an_answer_cut_short_is_no_answer(_registry):
    # arrange: the headers arrived and half of the body
    _registry.stored["/o/r/x"], _registry.names = b"half", "8"

    # act / assert
    assert maven._get(f"{maven.repository_url('maven.pkg.github.com/o/r')}/x", "t") == maven.askagain.Answer(0)
