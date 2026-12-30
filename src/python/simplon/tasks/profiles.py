"""The ready-made toolchain configurations (si#95): DATA, scaffolded once, then inert.

WHY THE KERNEL MAY CARRY LANGUAGE KNOWLEDGE HERE, having refused it for modules. The design says the
kernel learns no CMake, no MSBuild and no pip, because four language modules would be four surfaces that
age. This file does not break that rule, it stays on the other side of it: a profile is a TABLE of argv
and paths - no behaviour, nothing to call, nothing that decides anything at run time.

And it is not read at run time either, which is the property that makes it safe. `support:toolchain`
writes the profile INTO the product's own manifest, and from that moment the product owns what it runs:
the expanded form sits in its file, reviewable, editable, pinned. A profile resolved on every build would
mean a kernel bump could silently change how a product compiles - the same class of defect as an
unpinned image, one level up - and that is exactly what the scaffold step buys away. The table below can
therefore evolve freely: it moves nobody's build, and a wrong entry is fixed by editing a manifest
rather than by waiting for a kernel release.

The commands are the spec's convention (`compile`, `unit`, `analyse`), documented rather than enforced,
and the image is a TEMPLATE the product's own parameters fill in - so compiler and version are manifest
data, and swapping 19 for 20 is a one-line diff.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from simplon.kernel import log
from simplon.manifest import yamlwords
from simplon.model import layouttemplate


@dataclass(frozen=True)
class Profile:
    """One language's ready-made configuration: the image template, and the command bodies for it.

    A command body is exactly what a `toolchain:run` command's `with:` block takes minus the image -
    a non-empty `argv` and the `workdir` it runs in - so the scaffolder writes it out verbatim.

    `placements` SAYS WHERE A COMMAND GOES WHEN IT IS NOT A BUILD STEP (si#371). Every command of the
    first four languages is written under `ci: build:`, and that stays the default. firn's `validate` is a
    verdict, not a product, so it belongs under `test:`, and its `gen` under `build:` - and both are
    called `model`, which a table keyed by command name alone cannot say. A placement is
    `(phase, command name)`; a command it does not name is `("build", <its key>)`, exactly as before.
    """

    image: str
    commands: dict[str, dict[str, object]]
    placements: dict[str, tuple[str, str]] = field(default_factory=dict)

    def placement(self, key: str) -> tuple[str, str]:
        """The `(phase, command name)` the scaffolder writes command `key` at."""
        return self.placements.get(key, ("build", key))


#: THE OPENAPI EXPORT, as a program rather than a tool, because for a Python web framework there is no
#: tool (si#240). Named here rather than inlined in the table below so it can be read: a five-line
#: program is still data - it decides nothing, it has no branch on the product - but a five-line
#: program folded into an `argv` list is unreadable in the manifest the scaffolder writes it into.
#:
#: `hasattr(target, "openapi")` AND NOT `callable(target)`, which is the first thing this was written as
#: and which this repository's recurring defect explains: a FastAPI app IS callable - it is the ASGI
#: entry point - so `callable` means "a factory" here and "an app" to the framework, and the first
#: draft called the app with no arguments. Measured on 2026-09-14 in `python:3.12`:
#: `TypeError: FastAPI.__call__() missing 3 required positional arguments: 'scope', 'receive', 'send'`.
#: Asking for the method the next line actually calls excludes the ambiguous value at the seam.
#:
#: WHAT IT DOES WHEN IT IS POINTED AT THE WRONG THING, measured the same day, because a generator that
#: writes a half-built contract is worse than one that writes none. A missing attribute
#: (`AttributeError: module 'app.main' has no attribute 'make_app'`), a missing module
#: (`ModuleNotFoundError`) and an object that is not an app at all each exit 1 **and leave the output
#: file untouched** - the write is the last statement, so a failed export cannot hand the staleness
#: gate a file to compare.
#: RAW, and it has to be: the last line ends the document with a newline, and in an ordinary
#: triple-quoted string that `\\n` would be consumed HERE - the program would reach the
#: interpreter carrying a real line break inside a quoted string and die of a syntax error
#: before it imported anything. Seen on 2026-09-14, in the first run of the test below.
EXPORT_OPENAPI = r"""import importlib, json, pathlib, sys
module, _, attribute = sys.argv[1].partition(":")
target = getattr(importlib.import_module(module), attribute)
app = target if hasattr(target, "openapi") else target()
pathlib.Path(sys.argv[2]).write_text(json.dumps(app.openapi(), indent=2) + "\n")
"""

#: Where a command names the product's orchestrator block; `profile` puts the folder in.
ORCHESTRATOR = "{orchestrator}"

#: The kernel's starting points, one per language. Data, not behaviour: nothing here runs, and after
#: `support:toolchain` has written a copy into a product's manifest, nothing here reaches that product
#: again either.
PROFILES: dict[str, Profile] = {
    "cpp": Profile(
        image="silkeh/clang:{version}",
        commands={
            # gRPC AND PROTOBUF (si#238), and it is the one command here that names its OWN image.
            # That is not a special case in the scaffolder - `{"image": prof.image, **body}` has always
            # let a body override the profile's - it is simply the first command that needs to, because
            # a language SDK image carries neither `protoc` nor its plugin.
            #
            # ONE IMAGE SERVES ALL FOUR LANGUAGES, measured rather than assumed: on 2026-09-13
            # `namely/protoc-all` generated real stubs for all four from one `.proto` - `greeter_pb2.py`
            # + `greeter_pb2_grpc.py`, `GreeterOuterClass.java` + `GreeterGrpc.java`, `greeter.pb.h/.cc`
            # + `greeter.grpc.pb.h/.cc`, `Greeter.cs` + `GreeterGrpc.cs`. Four profiles name the same
            # image with a different `-l`, which is what "an integration into all four technologies"
            # means when the table is per language.
            #
            # `workdir: /defs` because that is where this image reads definitions from, and
            # `toolchain:run` mounts the product tree at whatever `workdir` says.
            #
            # OUT TO `build/`, NOT INTO THE TREE (si#238's second decision). Generated code is not
            # source: nothing in the tree can go stale, no diff ever shows generated lines, and
            # `depends_on` can plan generation before the build.
            "proto": {
                "image": "namely/protoc-all:1.51_2",
                "workdir": "/defs",
                "argv": ["-d", "proto", "-l", "cpp", "-o", "build/proto/cpp"],
            },
            # THE BUILD TYPE IS SAID HERE AND NOWHERE ELSE (si#132). With a single-config generator an
            # EMPTY `CMAKE_BUILD_TYPE` means no optimisation and no `-g` at all, so the binary si#102
            # compiled and ran carried no debug symbols; nothing set it, and the generated
            # `CMakeLists.txt` deliberately does not either, because a committed
            # `set(CMAKE_BUILD_TYPE ...)` would decide it for every consumer of that tree forever. A
            # build type belongs to the RUN, and this table IS the run: `support:toolchain` scaffolds
            # it into the product's own manifest, where it is a line a reviewer reads and a one-word
            # diff to change. That is why si#132 needed no new manifest key.
            #
            # RelWithDebInfo rather than Debug or Release, and the choice silently decides what a stack
            # trace from a CI failure looks like: `Debug` gives symbols and no optimisation, `Release`
            # gives optimisation and nothing to read a trace with. A CI build is the one run whose
            # artefact ships AND whose failure has to be explicable, and only the third is both.
            #
            # A CALLER STILL OVERRIDES IT, measured on 2026-09-09 rather than assumed: si#105 gave
            # `toolchain:run` a variadic tail, and `cmake ... -DCMAKE_BUILD_TYPE=RelWithDebInfo
            # -DCMAKE_BUILD_TYPE=Debug` leaves `CMAKE_BUILD_TYPE:STRING=Debug` in the cache. So
            # `build configure -DCMAKE_BUILD_TYPE=Debug` is the debuggable build, and the pin is the
            # default rather than a decree.
            #
            # `compile` below needs no `--config` and the two therefore cannot disagree: this image
            # produces Unix Makefiles, where the type is fixed at configure time. Ninja Multi-Config
            # and the Visual Studio generators IGNORE `CMAKE_BUILD_TYPE` and take `--config` on the
            # BUILD step instead - the kernel ships neither, and a flag silently ignored is exactly the
            # shape that produces a green run with the wrong artefact, so it is named here.
            "configure": {"workdir": "/src",
                          "argv": ["cmake", "-S", ".", "-B", "build",
                                   "-DCMAKE_BUILD_TYPE=RelWithDebInfo"]},
            "compile": {"workdir": "/src", "argv": ["cmake", "--build", "build", "-j"]},
            # ctest EXITS 8, not 1, on a failed test - measured again on 2026-09-09: three cases, one
            # broken, `67% tests passed, 1 tests failed out of 3`, rc 8. It reports its own error class
            # in the exit code and the kernel passes the number through untouched, so anything that
            # compares a toolchain command's rc to `1` rather than to `0` reads this run as a pass.
            "unit": {"workdir": "/src", "argv": ["ctest", "--test-dir", "build", "--output-on-failure",
                                                "--output-junit", "ctest.xml"]},
            # THE DRIVER, NOT THE CHECKER, and both of the extra words are measured rather than taste
            # (si#111). `clang-tidy` takes its sources as POSITIONAL arguments, so `clang-tidy -p build`
            # named none and refused every run it was ever given - `no input files specified`, rc 1, in
            # both directions, because a caller appending one file would still analyse one file.
            # `run-clang-tidy` ships in the same image, reads the compile database `configure` already
            # wrote, and analyses everything the project really compiles: 3 files out of 3, rc 0.
            #
            # `-quiet` drops the several-hundred-line dump of every enabled check that the driver prints
            # ahead of the run, and keeps the findings.
            #
            # `-warnings-as-errors=*` is what makes the command a CHECK. Measured on a deliberate null
            # dereference: the driver PRINTS `clang-analyzer-core.NullDereference` and still exits 0,
            # because clang-tidy reports findings as warnings - so without this flag `analyse` is green
            # on every tree, and a gate naming it is green forever. With it, the same tree is rc 1 and a
            # clean one is still rc 0. It is the C++ spelling of what `dotnet format
            # --verify-no-changes` (rc 2) and `mypy .` (rc 1) do by themselves.
            "analyse": {"workdir": "/src",
                        "argv": ["run-clang-tidy", "-p", "build", "-quiet",
                                 "-warnings-as-errors=*"]},
        },
    ),
    "java": Profile(
        # THE GRADLE VERSION IS PINNED TOO, not only the JDK. `gradle:jdk25` is a FLOATING tag: it names
        # the JDK and takes whatever Gradle Docker Hub last pushed behind it, so the day that moves,
        # every product on this profile changes build tool without a line changing here - and every
        # measurement in this file re-dates itself in silence. `compile`'s `assemble testClasses` below
        # is exactly such a measurement; it was read off 9.7.1's command list on 2026-09-10.
        #
        # `docker.pinned_image()` does not catch this - it refuses `:latest` and an empty tag, and
        # `gradle:jdk25` is neither. The tag is held by a test instead
        # (`test_the_java_image_pins_the_gradle_version_and_not_only_the_jdk`).
        image="gradle:9.7.1-jdk{version}",
        commands={
            # gRPC AND PROTOBUF (si#238), and it is the one command here that names its OWN image.
            # That is not a special case in the scaffolder - `{"image": prof.image, **body}` has always
            # let a body override the profile's - it is simply the first command that needs to, because
            # a language SDK image carries neither `protoc` nor its plugin.
            #
            # ONE IMAGE SERVES ALL FOUR LANGUAGES, measured rather than assumed: on 2026-09-13
            # `namely/protoc-all` generated real stubs for all four from one `.proto` - `greeter_pb2.py`
            # + `greeter_pb2_grpc.py`, `GreeterOuterClass.java` + `GreeterGrpc.java`, `greeter.pb.h/.cc`
            # + `greeter.grpc.pb.h/.cc`, `Greeter.cs` + `GreeterGrpc.cs`. Four profiles name the same
            # image with a different `-l`, which is what "an integration into all four technologies"
            # means when the table is per language.
            #
            # `workdir: /defs` because that is where this image reads definitions from, and
            # `toolchain:run` mounts the product tree at whatever `workdir` says.
            #
            # OUT TO `build/`, NOT INTO THE TREE (si#238's second decision). Generated code is not
            # source: nothing in the tree can go stale, no diff ever shows generated lines, and
            # `depends_on` can plan generation before the build.
            "proto": {
                "image": "namely/protoc-all:1.51_2",
                "workdir": "/defs",
                "argv": ["-d", "proto", "-l", "java", "-o", "build/proto/java"],
            },
            # TWO TASKS, AND THE SECOND ONE IS THE MEASUREMENT (si#122). `compile` used to be
            # `gradle build`, which depends on `check` and therefore RUNS THE TESTS - so a broken
            # assertion made the COMPILE red, and si#106's gate shape (`command: "build unit"` with
            # `preamble: "build compile"`) then reported `setup-failed` for a product fault. That is
            # precisely the distinction the preamble exists to draw. Measured in `gradle:jdk25`
            # (Gradle 9.7.1) on 2026-09-10, one class and two JUnit 5 cases, `mul` returning `a + b`:
            # `gradle build` -> `CalculatorTest > multiplies() FAILED`, BUILD FAILED, rc 1.
            #
            # THE TICKET'S OWN TWO CANDIDATES ARE BOTH WRONG, and for a half it did not look for.
            # `gradle assemble` over a tree whose TEST SOURCE does not compile:
            # `compileJava classes jar assemble`, BUILD SUCCESSFUL, rc 0 - it never runs
            # `compileTestJava`, so a test that does not compile is green in the compile and red in the
            # unit gate, the same wrong verdict pointing the other way. `gradle build -x test` produces
            # the IDENTICAL task list plus an empty `:check`, because `-x` drops the excluded task's
            # exclusive dependencies too and `compileTestJava` is one of them.
            #
            # `assemble testClasses` is the pair that means what the two commands are called, measured
            # both ways on the same trees: rc 1 with `error: incompatible types: String cannot be
            # converted to int` on the broken test source, and rc 0 on the tree whose assertion is
            # broken - where `gradle test` is then rc 1 with `There were failing tests`.
            "compile": {"workdir": "/work",
                        "argv": ["gradle", "assemble", "testClasses",
                                 "--no-daemon", "--console=plain"]},
            "unit": {"workdir": "/work", "argv": ["gradle", "test", "--no-daemon", "--console=plain"]},
            # AND NO `analyse`, WHICH IS A DECISION RATHER THAN AN OMISSION (si#122). The other three
            # languages have one; java's slot stays empty because the kernel has nothing true to put in
            # it, and a missing command with a reason beats a command that cannot fail.
            #
            # Tested rather than repeated from the ticket, in the same image, over a file carrying a raw
            # type, an unused import, a dead store and a guaranteed NullPointerException.
            # `gradle check --dry-run` on a stock `java` plugin lists
            # `compileJava classes compileTestJava testClasses test check` - `check` IS `unit` under
            # another name. And `gradle check -x test` over those four defects runs `> Task :check`
            # ALONE, no javac at all, BUILD SUCCESSFUL, rc 0. That is si#111's clang-tidy finding in its
            # purest form: a command that cannot go red, and a gate naming it green forever.
            #
            # The one thing in the image that does go red is `javac -Xlint:all -Werror` (rc 1, 1 error,
            # 4 warnings) - unusable here, because it went red only for a file NAMED on the command
            # line, and the kernel knows neither the product's source layout nor its test classpath,
            # which are the two things Gradle exists to know. It also said nothing about the certain
            # NPE. SpotBugs, PMD, Checkstyle and ErrorProne are all plugins the product's own
            # `build.gradle` applies, so a product that wants one adds a `build analyse` command of its
            # own - which is a manifest line, exactly like everything else the scaffolder writes.
            # THE API CONTRACT AS A GENERATED FILE (si#240), and the Java half is a PLUGIN'S task rather
            # than a program, because for Spring there is a tool and the community uses it. The product
            # applies `org.springdoc.openapi-gradle-plugin` and says in its own `openApi { }` block where
            # the document lands; the kernel's line is the invocation and nothing else.
            #
            # WHAT IT COSTS, AND IT IS NOT THE SAME COST AS PYTHON'S. Measured on 2026-09-14 in
            # `gradle:jdk21` against a Spring Boot 3.3.4 tree: the plugin STARTS THE APPLICATION
            # (`Tomcat started on port 8080`), reads `/v3/api-docs`, stops it again
            # (`> Task :forkedSpringBootStop`), BUILD SUCCESSFUL in 30s, and writes a 624-byte
            # `api/rest/openapi.json`. So no `network: none` here and no pretending otherwise: this
            # export runs the product, the Python one does not.
            #
            # AND IT GOES RED WHEN THE PLUGIN IS ABSENT, which is the property that makes the line worth
            # writing at all - the slot above stays empty precisely because `gradle check -x test` runs
            # nothing and reports success. Measured on the same day against a tree carrying only the
            # `java` plugin: `Task 'generateOpenApiDocs' not found in root project 'demo'.`, BUILD
            # FAILED, rc 1. A missing prerequisite names itself; it does not pass.
            #
            # ONE MEASURED SURPRISE FOR WHOEVER COMMITS THE RESULT: the document carries
            # `"servers": [{"url": "http://localhost:8080"}]`, because that is where it was read from.
            # That is the export method showing through into the artefact, and a product that diffs the
            # contract in CI will see it. The plugin's own configuration is where it is dealt with.
            "spec": {"workdir": "/work",
                     "argv": ["gradle", "generateOpenApiDocs", "--no-daemon", "--console=plain"]},
        },
    ),
    "dotnet": Profile(
        image="mcr.microsoft.com/dotnet/sdk:{version}",
        commands={
            # gRPC AND PROTOBUF (si#238), and it is the one command here that names its OWN image.
            # That is not a special case in the scaffolder - `{"image": prof.image, **body}` has always
            # let a body override the profile's - it is simply the first command that needs to, because
            # a language SDK image carries neither `protoc` nor its plugin.
            #
            # ONE IMAGE SERVES ALL FOUR LANGUAGES, measured rather than assumed: on 2026-09-13
            # `namely/protoc-all` generated real stubs for all four from one `.proto` - `greeter_pb2.py`
            # + `greeter_pb2_grpc.py`, `GreeterOuterClass.java` + `GreeterGrpc.java`, `greeter.pb.h/.cc`
            # + `greeter.grpc.pb.h/.cc`, `Greeter.cs` + `GreeterGrpc.cs`. Four profiles name the same
            # image with a different `-l`, which is what "an integration into all four technologies"
            # means when the table is per language.
            #
            # `workdir: /defs` because that is where this image reads definitions from, and
            # `toolchain:run` mounts the product tree at whatever `workdir` says.
            #
            # OUT TO `build/`, NOT INTO THE TREE (si#238's second decision). Generated code is not
            # source: nothing in the tree can go stale, no diff ever shows generated lines, and
            # `depends_on` can plan generation before the build.
            "proto": {
                "image": "namely/protoc-all:1.51_2",
                "workdir": "/defs",
                "argv": ["-d", "proto", "-l", "csharp", "-o", "build/proto/csharp"],
            },
            "compile": {"workdir": "/src", "argv": ["dotnet", "build"]},
            "unit": {"workdir": "/src", "argv": ["dotnet", "test", "--logger", "trx"]},
            # `dotnet format --verify-no-changes` EXITS 2, not 1, on a formatting fault - measured
            # again on 2026-09-09: two stray spaces, `error WHITESPACE: Fix whitespace formatting`,
            # rc 2. Same rule as ctest's 8 above: compare to 0, never to 1.
            "analyse": {"workdir": "/src", "argv": ["dotnet", "format", "--verify-no-changes"]},
        },
    ),
    "python": Profile(
        image="python:{version}",
        # THE IMAGE STAYS, AND A COMMAND INSTALLS THE TOOLS (si#121). `python:3.12` carries neither
        # pytest nor mypy, so both commands used to exit 127 - `exec: "pytest": executable file not
        # found in $PATH` - before the product was looked at at all.
        #
        # WHY NOT A FATTER IMAGE, which is the obvious repair and the one that looks free. There is no
        # official python image carrying the two, so it means pinning a third party's supply chain into
        # the kernel's own table for two wheels pip installs in six seconds - and it would STILL be
        # wrong, because no prebuilt image can carry the PRODUCT's dependencies. mypy over a tree whose
        # imports are not installed reports missing stubs rather than type errors, which is precisely
        # why `typecheck.py` runs the kernel's own mypy in the host venv instead of in a container. An
        # image answer fixes the 127 and leaves `analyse` saying nothing true. A product-BUILT image
        # fails for a different reason: the profile's whole promise is a starting point that runs before
        # the product has built anything.
        #
        # WHY NOT A `caches:` VOLUME, which is the one candidate that fits the existing mechanism and is
        # already measured dead in this repository. `case-java.md`: a named docker volume is created
        # ROOT-owned, `--user <uid>:<gid>` cannot write into it, and gradle died unpacking a shared
        # object with no mention of permissions anywhere. `toolchain:run` runs EVERY container as the
        # caller, so no `caches:` entry in any profile could ever be written into. [si#865: true of the
        # `volume:` form only. The `dir:` form is a host directory made as the caller and is writable;
        # whether this profile should move its tools there is not decided here.]
        #
        # SO THE TOOLS GO INTO THE BIND MOUNT, the one directory in the container the caller provably
        # owns, through a `deps` command of its own - the two-command shape si#121 named, with the
        # volume replaced by the mount. `unit` and `analyse` then reach the tools with `python -m`,
        # which needs no PATH: a `--user` install puts its scripts somewhere pip itself warns is not on
        # one.
        #
        # AND `python -m` IS NOT ONLY THE PATH DODGE, which is the measurement that settles the choice.
        # `python -m` prepends the CWD to `sys.path`; a console script does not. On the same tree, with
        # the user base's `bin` put on PATH so the console script is reachable, `pytest -q` is
        # `ModuleNotFoundError: No module named 'pydemo'` and rc 2 where `python -m pytest -q` is
        # `2 passed` and rc 0 - because the product is a source tree that was never installed, which is
        # what a product tree in a container IS. (rc 2, not 1: collection error. Same rule as ctest's 8
        # and `dotnet format`'s 2 above - compare to 0, never to 1.)
        #
        # DRIVEN ON 2026-09-10 AS A NON-ROOT CALLER (`--user 1000:1000` over a tree owned by 1000),
        # because running it as root would have hidden every permission question in it:
        #
        #   deps     6.0s cold, 0.9s warm, user base left owned by 1000:1000, no root-owned droppings
        #   unit     `2 passed` rc 0; `1 failed, 1 passed` rc 1 with the assertion broken
        #   analyse  `Success: no issues found in 3 source files` rc 0; rc 1 with
        #            `Incompatible return value type (got "int", expected "str")  [return-value]`
        #
        # Three further measurements, so the next reader does not re-derive them:
        #
        #   * `unit` and `analyse` need NO NETWORK once `deps` has run - both green under
        #     `--network none`. `deps` needs one, and being a separate command is how the other two
        #     avoid paying for it on every run.
        #   * THE LEADING DOT IN THE USER BASE IS LOAD-BEARING. mypy reports `3 source files` and pytest
        #     collects 2 over a tree whose user base holds thousands of `.py`, because both skip
        #     dot-directories by default. Named without it, every run would analyse site-packages.
        #   * `--no-cache-dir` buys a CLEAN TRANSCRIPT, not behaviour: without it the same run answers
        #     `WARNING: The directory '/.cache/pip' ... is not writable by the current user. The cache
        #     has been disabled.` - a `--user`-mapped container has no writable HOME either way.
        #
        # WHAT IT COSTS THE TREE, measured rather than waved at: the user base is 80 MB, and it lands
        # beside `.mypy_cache` and `.pytest_cache`, which a containerised run would have produced
        # anyway. `simplon init` scaffolds no `.gitignore` at all, so there is no kernel-owned file to
        # add them to and this is the product's line to write - named here so it is a known cost rather
        # than a surprise in somebody's first commit.
        #
        # THE PINS ARE THE POINT OF `deps`, for `docker.pinned_image`'s own reason one level in: a build
        # whose output depends on when it ran is not a build, and unpinned the first install on a fresh
        # tree takes whatever was newest that day. What the pins do NOT buy was measured too - an
        # unpinned WARM install is offline as well, because pip short-circuits on "already satisfied"
        # without querying the index.
        #
        # `analyse` EXCLUDES THE ORCHESTRATOR, and that is the one thing the docker runs above could not
        # have found - it took driving a real `simplon init` product. `mypy .` over a scaffolded pydemo
        # is rc 1 with FIVE errors and every one of them in the kernel's own scaffold:
        # `<block>/.../cli.py: Cannot find implementation or library stub for
        # module named "simplon"` (and `typer`, and `simplon.manifest.environments`). Not one was about the
        # product. The orchestrator is HOST-venv Python by construction - its `requirements.txt`
        # installs the kernel into `.venv`, and `test:typecheck-python` is the command that checks it,
        # in the environment where its imports exist. A container that has neither can only produce
        # import-not-found noise about it, so the two commands' jobs are disjoint and the flag is what
        # says so. Measured with it: `Success: no issues found in 3 source files`, rc 0; with a
        # deliberate type error in the product's own package, rc 1 and one error naming that file.
        #
        # The folder is the product's, filled in by `profile` from what its launcher names (si#1366). A product
        # that states its roots in a `mypy.ini` the way the kernel does for itself, or moves the block later,
        # edits the scaffolded line - which is what scaffolding is for.
        #
        # AND THE PRODUCT'S OWN DEPENDENCIES NEED NO MANIFEST EDIT. `toolchain:run`'s variadic `extra`
        # appends, so `build deps -r requirements.txt` installs them beside the two tools; measured, and
        # `python -c "import yaml, pytest, mypy"` then answers in the same container. Pinning it into
        # the manifest instead is a one-line diff the product owns, which is what the scaffold is for -
        # and it is deliberately not the default, because a starting point that dies on a file a fresh
        # product does not have is si#105's defect wearing a new hat.
        #
        # AND `unit` AND `analyse` NAME THEIR NETWORK: NONE (si#202). si#121 had already measured that
        # both are green under `--network none` and treated it as a nice-to-have; si#197 measured what
        # the default costs and it is not one. An acceptance container started with no `network:` did not
        # fail to reach its target - the service name resolved through the HOST's upstream resolver to
        # 185.199.109.153 (GitHub Pages), which answered 404, so the scenario reported a defect in a
        # product it had never touched. A 404 made it a false red; a 200 would have made it a false
        # green. A container that is not supposed to reach anything and is not TOLD so is one DNS answer
        # away from ruling on something else.
        #
        # `deps` keeps the default, because it is the one command that has to reach the index - which is
        # exactly why si#121 made it a command of its own. And a level that has to reach a DEPLOYED
        # product names the network that product is on; the kernel cannot know it, so the profile pins
        # only where it has measured, which is here.
        commands={
            # gRPC AND PROTOBUF (si#238), and it is the one command here that names its OWN image.
            # That is not a special case in the scaffolder - `{"image": prof.image, **body}` has always
            # let a body override the profile's - it is simply the first command that needs to, because
            # a language SDK image carries neither `protoc` nor its plugin.
            #
            # ONE IMAGE SERVES ALL FOUR LANGUAGES, measured rather than assumed: on 2026-09-13
            # `namely/protoc-all` generated real stubs for all four from one `.proto` - `greeter_pb2.py`
            # + `greeter_pb2_grpc.py`, `GreeterOuterClass.java` + `GreeterGrpc.java`, `greeter.pb.h/.cc`
            # + `greeter.grpc.pb.h/.cc`, `Greeter.cs` + `GreeterGrpc.cs`. Four profiles name the same
            # image with a different `-l`, which is what "an integration into all four technologies"
            # means when the table is per language.
            #
            # `workdir: /defs` because that is where this image reads definitions from, and
            # `toolchain:run` mounts the product tree at whatever `workdir` says.
            #
            # OUT TO `build/`, NOT INTO THE TREE (si#238's second decision). Generated code is not
            # source: nothing in the tree can go stale, no diff ever shows generated lines, and
            # `depends_on` can plan generation before the build.
            "proto": {
                "image": "namely/protoc-all:1.51_2",
                "workdir": "/defs",
                "argv": ["-d", "proto", "-l", "python", "-o", "build/proto/python"],
            },
            "deps": {"workdir": "/src",
                     "env": {"PYTHONUSERBASE": "/src/.simplon-toolchain"},
                     "argv": ["python", "-m", "pip", "install", "--user", "--no-cache-dir",
                              "--disable-pip-version-check", "--no-warn-script-location",
                              "pytest==9.1.1", "mypy==2.3.1"]},
            "unit": {"workdir": "/src", "network": "none",
                     "env": {"PYTHONUSERBASE": "/src/.simplon-toolchain"},
                     "argv": ["python", "-m", "pytest", "-q", "--junit-xml=build/python/unit.xml"]},
            "analyse": {"workdir": "/src", "network": "none",
                        "env": {"PYTHONUSERBASE": "/src/.simplon-toolchain"},
                        "argv": ["python", "-m", "mypy",
                                 "--exclude", f"^{ORCHESTRATOR}/", "."]},
            # THE API CONTRACT AS A GENERATED FILE (si#240). Two positional arguments and both are the
            # product's: the app, spelled the way uvicorn spells it (`MODULE:ATTRIBUTE`, and the product
            # already types that string to run its own server), and where the contract is committed.
            # Everything before them is fixed. That is the profile's whole contract - a starting point
            # the scaffolder writes into the manifest, where a one-word diff changes either.
            #
            # `network: none` LIKE `unit` AND `analyse`, and unlike the Java entry, because this export
            # never starts a server: it calls `app.openapi()` on an app object in memory. Measured on
            # 2026-09-14 - the whole export ran under `--network none` and wrote a 3.1.0 document - and
            # the difference is worth knowing before comparing the two languages' costs.
            #
            # BOTH FORMS WORK, measured the same day: a factory (`app.main:create_app`, which is what
            # biz-cockpit writes by hand today) and a module-level app object (`app.main:app`) each
            # produced the identical 656-byte document. See `EXPORT_OPENAPI` for why the predicate that
            # tells them apart is not `callable`.
            "spec": {"workdir": "/src", "network": "none",
                     "env": {"PYTHONUSERBASE": "/src/.simplon-toolchain"},
                     "argv": ["python", "-c", EXPORT_OPENAPI,
                              "app.main:create_app", "api/rest/openapi.json"]},
        },
    ),
    # si#371. Not a language: a model checker and generator, which simplon and every product run over their
    # own model. Measured against the published image on 2026-10-11: its ENTRYPOINT is `/firn` and its
    # WORKDIR `/workspace`, so `argv` is firn's own subcommand and the tree is mounted where firn looks.
    # firn reads `firn.toml` from the directory it starts in, so a product whose firn project is not at its
    # root adds `cwd:` to both commands. (firn v0.2.0 also has `--project` and `-cp`, measured 2026-10-24;
    # `cwd:` stays the kernel's way because it needs no firn option.) Neither needs a network: the
    # model, the templates and the metamodels firn ships are all on the mount or in the image. The image
    # runs as uid 65532, and `toolchain:run` runs it as the caller instead, which is what firn's docs/07
    # recommends for anything that writes - `gen` writes, and the files belong to whoever ran it.
    # Exit codes pass through unchanged: 0 clean, 1 model wrong, 2 usage, 3 no project, 70 internal.
    # firn v0.2.0 renamed `check` to `validate` as a hard cut (firn#964, si#410): `check` answers rc 2,
    # "Unmatched argument". The key followed (Marco's decision): the placement names the scaffolded
    # command `test model`, so the key reaches no manifest - measured, the scaffold is byte-identical.
    #
    # si#568: the kernel's own firn commands, no longer `toolchain:run` lines. This scaffold wrote those, which is
    # why cleon-firn had five of them (measured 2026-11-04). The commands run firn the same way - pinned image,
    # mounted at /workspace, as the caller - and pass firn's rc through, named. A product scaffolded before
    # keeps its lines (the scaffold never overwrites) and gains `test model-format`.
    "firn": Profile(
        image="ghcr.io/marcozwyssig/firn:v{version}",
        commands={
            "validate": {yamlwords.RUNS: "test:model", "network": "none"},
            "gen": {yamlwords.RUNS: "build:model", "network": "none"},
            "format": {yamlwords.RUNS: "test:model-format", "network": "none"},
            # si#1242: the committed tree against its model; `gen` regenerates, so it cannot say the commit drifted.
            "verify": {yamlwords.RUNS: "test:model-verify", "network": "none"},
            # si#522: the manifest's own model checked against the M2 the kernel ships. A catalogue command of
            # its own, so its body names the command and carries no argv: the command stages firn's project.
            "manifest-model": {yamlwords.RUNS: "test:manifest-model"},
            # si#1061: the catalogue no longer places it. `image: None`: the command takes none, it reads the pins above.
            "editor": {yamlwords.RUNS: "support:firn-editor", "image": None},
        },
        placements={"validate": ("test", "model"), "gen": ("build", "model"),
                    "format": ("test", "model-format"), "verify": ("test", "model-verify"),
                    "manifest-model": ("test", "manifest-model"), "editor": ("support.firn", "editor")},
    ),
    # si#568: a firn project with Java functions builds its own firn (firn docs/05 section 6) in
    # `firn-builder`, which firn publishes beside `firn` under the same tag - FROM v0.5.0 ON: measured
    # 2026-11-04, `firn-builder:v0.2.0` is "not found" and v0.5.0 is there (`BUILDER_SINCE` below). Its own profile rather than a
    # commented block in `firn`, because a rerun cannot see a comment and would append it again. A product
    # whose firn project is not at its root adds `cwd:` to each, as for `firn`.
    "firn-binary": Profile(
        image="ghcr.io/marcozwyssig/firn-builder:v{version}",
        commands={
            "model-binary": {yamlwords.RUNS: "build:model-binary"},
            "gen-binary": {yamlwords.RUNS: "build:model", "network": "none", "binary": "build/firn/firn"},
            "validate-binary": {yamlwords.RUNS: "test:model", "network": "none", "binary": "build/firn/firn"},
            "verify-binary": {yamlwords.RUNS: "test:model-verify", "network": "none", "binary": "build/firn/firn"},
            # si#930: the editor's product binary, over every project with Java functions (firn v0.21.0 on).
            "editor-binary": {yamlwords.RUNS: "build:editor-binary"},
        },
        placements={"model-binary": ("build", "model-binary"), "gen-binary": ("build", "model-gen-binary"),
                    "validate-binary": ("test", "model-binary"),
                    "verify-binary": ("test", "model-verify-binary"), "editor-binary": ("build", "editor")},
    ),
}


def profile(language: str, *, orchestrator: str = layouttemplate.PLACES["orchestrator"], **params: str) -> Profile:
    """The profile for a language, with its image resolved from the caller's parameters and `orchestrator`, the
    product's orchestrator block, written where a command names it (as a regular expression, si#1366).

    An unknown language is refused by NAME and told what exists, because the answer a reader needs there
    is which names exist and how they are spelled - not that the lookup failed.

    `cpp`'s `compiler` parameter is accepted and unused in this first cut: the image reference decides
    the compiler, so `compiler: gcc` would select a different profile entry rather than a different
    format field. That is a table entry when a product asks for it, not a knob to grow now.
    """
    if language not in PROFILES:
        log.die(
            f"no toolchain profile for '{language}' - the kernel carries: {', '.join(sorted(PROFILES))}"
        )
        raise SystemExit(1)
    prof = PROFILES[language]
    if language == "firn-binary" and _below(params.get("version", ""), BUILDER_SINCE):
        log.die(f"firn publishes no firn-builder image before v{'.'.join(map(str, BUILDER_SINCE))} "
                f"(asked for v{params.get('version')}); name that release or a later one")
        raise SystemExit(1)
    commands: dict[str, dict[str, object]] = {}
    for name, body in prof.commands.items():
        argv = body.get("argv")
        commands[name] = {**body, "argv": [str(word).replace(ORCHESTRATOR, re.escape(orchestrator)) for word in argv]
                          } if isinstance(argv, list) else body
    return Profile(image=prof.image.format(**params), commands=commands,
                   placements=prof.placements)


#: The first firn release that publishes `firn-builder` (measured 2026-11-04 against ghcr.io: v0.2.0 is not
#: found, v0.5.0 is). Whether v0.3.0 or v0.4.0 has one was not measured, so the floor is the one that is.
BUILDER_SINCE = (0, 5, 0)


def _below(version: str, floor: tuple[int, ...]) -> bool:
    """True iff `version` reads as numbers and is below `floor`; a version that does not read as numbers
    is not refused here - the registry is the judge of a tag this cannot parse."""
    try:
        given = tuple(int(part) for part in version.removeprefix("v").split("."))
    except ValueError:
        return False
    return given < floor


# --- the toolchains a product uses (si#525) ---------------------------------------------------------

#: The toolchains that are host tools rather than images (Marco, 2026-10-23: "claude or gh is simply a
#: toolchain that is supported, just like firn"). A table of their own beside `PROFILES`, because a
#: `Profile` is an image and its commands, and these bring neither: each brings a step in `support
#: install` instead.
HOST_TOOLCHAINS: dict[str, str] = {
    "brew": "Homebrew",
    "claude": "Claude Code: the plugin set and CLAUDE.md",
    "gh": "the GitHub CLI",
    "node": "Node.js, at the version the manifest declares",
    "uv": "uv, the Python package and project manager",
}

#: The top-level manifest key `support toolchain <name>` writes into, and every reader of "is this
#: toolchain on" asks.
TOOLCHAINS_KEY = "toolchains"


def known_toolchains() -> tuple[str, ...]:
    """Every name `toolchains:` may carry, sorted."""
    return tuple(sorted({*PROFILES, *HOST_TOOLCHAINS}))


def declared_toolchains(data: Mapping[str, object], source: str = "manifest") -> tuple[str, ...]:
    """The toolchains the manifest names, in its order; `()` when it names none.

    An unknown name is REFUSED, not read as absent: a misspelt `Claude` would otherwise turn Claude support
    off without a word, which is this project's recurring defect at one more seam. Nothing is stripped or
    case-folded for the same reason - a value edited before use is one the manifest no longer describes.
    """
    raw = data.get(TOOLCHAINS_KEY)
    if raw is None:
        return ()
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f"{source}: '{TOOLCHAINS_KEY}' must be a list of toolchain names, got {raw!r}")
    known = known_toolchains()
    seen: list[str] = []
    for entry in raw:
        if not isinstance(entry, str) or entry not in known:
            raise ValueError(f"{source}: '{TOOLCHAINS_KEY}': {entry!r} is not a toolchain the kernel "
                             f"supports - it supports: {', '.join(known)}")
        if entry in seen:
            raise ValueError(f"{source}: '{TOOLCHAINS_KEY}' names '{entry}' twice")
        seen.append(entry)
    return tuple(seen)
