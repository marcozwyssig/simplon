"""si#344 C.2: a command binds its task's ports with `produces:` and `consumes:`; the loader holds every
binding to the task's ports, to the artifacts and to the plans (spec C.5 rules 1-5 and 7).

Decided 2026-10-14 (si#344): `with: { name: X }` alone, on the parameter a port binds, is read as that
port's binding; rule 1 is one producer per artifact PER PLAN.

AAA; the name states the behaviour under test.
"""
import pytest

from simplon.manifest import catalogue
from simplon.manifest import load as manifest_mod

ARTIFACTS = """\
artifacts:
  kernel: { kind: image, registry: ghcr.io/o, repository: k, dockerfile: Dockerfile, context: . }
  local: { kind: image, dockerfile: Dockerfile, context: . }
  docs: { kind: directory, registry: ghcr.io/o, repository: d, media_type: text/html, path: build/site }
"""

#: ARTIFACTS plus the test result a release must consume about `kernel` (rule 6, si#344 C.3).
CHECKED = ARTIFACTS + "  checked: { kind: test-result, path: build/test/kernel.json }\n"


def _load(commands: str, *, tasks: str = "", artifacts: str = ARTIFACTS) -> manifest_mod.Manifest:
    text = f"product: demo\nwords: 2\n{tasks}ci:\n{commands}{artifacts}"
    return manifest_mod.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")


def _refusal(commands: str, *, tasks: str = "", artifacts: str = ARTIFACTS) -> str:
    with pytest.raises(ValueError) as caught:
        _load(commands, tasks=tasks, artifacts=artifacts)
    return str(caught.value)


def test_produces_binds_the_output_port_and_hands_the_name_to_its_parameter():
    # act
    spec = _load("  build:\n    tasks:\n"
                 '      image: { command: "build:image", produces: { image: kernel } }\n').spec_for("build", "image")

    # assert: the body still receives `name`, which is how an artifact reaches it (spec C.1)
    assert spec.produces == {"image": ("kernel",)}
    assert spec.consumes == {}
    assert spec.with_ == {"name": "kernel"}
    assert spec.command == "build:image"
    assert [p.name for p in spec.ports] == ["file", "image", "archive"]


def test_consumes_binds_the_input_port():
    # act: rule 6 wants a test result about what a release publishes, so one test writes it
    m = _load("  build:\n    tasks:\n"
              '      image: { command: "build:image", produces: { image: kernel } }\n'
              "  test:\n    tasks:\n"
              '      image: { command: "test:image", level: system, consumes: { image: kernel }, produces: { test-result: checked } }\n'
              "  release:\n    tasks:\n"
              '      image: { command: "release:image", consumes: { image: kernel, evidence: [checked] } }\n',
              artifacts=CHECKED)

    # assert
    assert m.spec_for("release", "image").consumes == {"image": ("kernel",), "evidence": ("checked",)}
    assert m.spec_for("release", "image").with_ == {"name": "kernel"}


def test_with_name_alone_is_read_as_the_binding():
    # act: the form simplon and firn write today (decided 2026-10-14)
    spec = _load("  build:\n    tasks:\n"
                 '      image: { command: "build:image", with: { name: kernel, platform: linux/amd64 } }\n'
                 ).spec_for("build", "image")

    # assert
    assert spec.produces == {"image": ("kernel",)}
    assert spec.with_ == {"name": "kernel", "platform": "linux/amd64"}


def test_with_name_that_is_not_a_string_is_left_as_it_was():
    # act: `name: 25` was never a binding the loader could read; the run-time reader rules on it as before
    spec = _load("  build:\n    tasks:\n"
                 '      image: { command: "build:image", with: { name: 25 } }\n', artifacts="").spec_for("build", "image")

    # assert
    assert spec.produces == {}
    assert spec.with_ == {"name": 25}


def test_a_task_without_ports_binds_nothing_and_says_which_ports_it_has():
    # act
    message = _refusal("  build:\n    tasks:\n"
                       '      wheel: { command: "build:nuget-config", produces: { nuget: kernel } }\n')

    # assert: rule 4, and the direction is part of the port's name
    assert message == ("task 'build wheel' binds `produces: nuget`, and command 'build:nuget-config' has no "
                       "output port 'nuget' - its output ports: none")


def test_a_port_name_the_task_does_not_have_is_refused_with_the_ones_it_has():
    # act
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: { img: kernel } }\n')

    # assert
    assert message == ("task 'build image' binds `produces: img`, and command 'build:image' has no output "
                       "port 'img' - its output ports: archive, image")


def test_a_binding_that_is_not_a_mapping_is_refused():
    # act
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: [kernel] }\n')

    # assert
    assert message.startswith("task 'build image' declares `produces:` as list, not a mapping. "
                              "`produces:` binds a port to an artifact")


@pytest.mark.parametrize("value", ["''", "7", "{ a: b }"])
def test_a_binding_to_something_that_is_not_an_artifact_name_is_refused(value):
    # act
    message = _refusal("  build:\n    tasks:\n"
                       f'      image: {{ command: "build:image", produces: {{ image: {value} }} }}\n')

    # assert
    assert "task 'build image' binds port 'image' to" in message
    assert "names an artifact" in message


def test_a_list_on_a_port_that_hands_one_name_to_its_parameter_is_refused():
    # act
    message = _refusal("  release:\n    tasks:\n"
                       '      image: { command: "release:image", consumes: { image: [kernel, local] } }\n')

    # assert
    assert message == ("task 'release image' binds port 'image' to a list, and that port hands ONE "
                       "artifact's name to `name` - bind one artifact")


def test_a_binding_beside_with_on_the_parameter_it_binds_is_refused():
    # act: rule 7, the one expression rule here - both say the same fact
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: { image: kernel }, with: { name: kernel } }\n')

    # assert
    assert message == ("task 'build image' binds a port and also pins name with `with:`. The binding "
                       "hands the artifact's name to that parameter - drop it from `with:`")


PRODUCT_TASK = """\
commands:
  pack:
    impl: "orchestrator.cli:pack"
    help: "Pack the site."
    input:
      site: { accepts: site }
    output:
      bundle: { accepts: directory, param: name }
"""


def test_a_product_task_declares_ports_and_its_command_binds_them():
    # act
    spec = _load("  build:\n    tasks:\n"
                 '      site: { command: "build:site", produces: { site: web } }\n'
                 "      pack: { command: pack, consumes: { site: web }, produces: { bundle: docs } }\n",
                 tasks=PRODUCT_TASK,
                 artifacts=ARTIFACTS + "  web: { kind: site, path: build/site }\n").spec_for("build", "pack")

    # assert: the port with `param:` hands the name over; the one without is checked only
    assert [(p.name, p.direction, p.accepts, p.param) for p in spec.ports] == [
        ("site", "input", "site", ""), ("bundle", "output", "directory", "name")]
    assert spec.consumes == {"site": ("web",)}
    assert spec.produces == {"bundle": ("docs",)}
    assert spec.with_ == {"name": "docs"}


@pytest.mark.parametrize("ports,fragment", [
    ("    output: [bundle]\n", "declares `output:` as list, not a mapping of port name to port"),
    ("    output:\n      bundle: directory\n", "port 'bundle' is not a mapping: it takes `accepts:`"),
    ("    output:\n      bundle: { accepts: directory, kind: x }\n", "port 'bundle' declares unknown key `kind:`"),
    ("    output:\n      bundle: { param: name }\n", "port 'bundle' declares no `accepts:`"),
    ("    output:\n      bundle: { accepts: directory, param: 3 }\n", "`param:` is the name of a body parameter"),
    ("    input:\n      bundle: { accepts: site }\n    output:\n      bundle: { accepts: directory }\n",
     "declares port 'bundle' as an input and an output"),
])
def test_a_port_declaration_the_loader_cannot_read_is_refused(ports, fragment):
    # arrange
    tasks = ('commands:\n  pack:\n    impl: "orchestrator.cli:pack"\n    help: "Pack."\n' + ports)

    # act
    message = _refusal("  build:\n    tasks:\n      pack: { command: pack }\n", tasks=tasks)

    # assert
    assert message.startswith("command 'pack' ")
    assert fragment in message


BUILD = '  build:\n    tasks:\n      image: { command: "build:image", produces: { image: local } }\n'


def test_an_artifact_no_entry_declares_is_refused():
    # act: rule 3 cannot hold a kind it does not know
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: { image: ghost } }\n')

    # assert
    assert message == ("task 'build image' binds 'ghost' to port 'image', and `artifacts:` declares no "
                       "'ghost' - declare it there with its `kind:`")


def test_an_artifact_of_a_kind_the_port_does_not_accept_is_refused():
    # act: rule 3, kind conformance through `refines`
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: { image: docs } }\n')

    # assert
    assert message == ("task 'build image' binds 'docs', a `directory`, to port 'image', which accepts "
                       "`image` and the kinds that refine it")


def test_a_port_that_accepts_the_root_kind_takes_every_kind():
    # act: `toolchain:run`'s ports accept `artifact`, which every kind refines
    m = _load(BUILD + '      tool: { command: "toolchain:run", consumes: { source: [local, docs] } }\n')

    # assert
    assert m.spec_for("build", "tool").consumes == {"source": ("local", "docs")}


def test_a_product_port_accepting_a_kind_the_catalogue_lacks_is_refused():
    # arrange
    tasks = 'commands:\n  pack:\n    impl: "orchestrator.cli:pack"\n    help: "Pack."\n' \
            "    output:\n      bundle: { accepts: tarball }\n"

    # act
    message = _refusal("  build:\n    tasks:\n      pack: { command: pack }\n", tasks=tasks)

    # assert
    assert message.startswith("task 'build pack': port 'bundle' of command 'pack' accepts 'tarball', which is "
                              "no kind the catalogue declares - it declares: artifact")


def test_a_consumer_with_no_producer_and_no_registry_is_refused():
    # act: rule 2
    message = _refusal("  release:\n    tasks:\n"
                       '      image: { command: "release:image", consumes: { image: local } }\n')

    # assert
    assert message == ("task 'release image' consumes 'local', and no task produces it - produce it "
                       "with a task, or give it a `registry:` it is fetched from")


def test_a_consumer_of_an_artifact_with_a_registry_needs_no_producer():
    # act: rule 2's exception, an external input (si#343)
    m = _load("  test:\n    tasks:\n"
              '      image: { command: "test:image", level: system, consumes: { image: kernel }, produces: { test-result: checked } }\n'
              "  release:\n    tasks:\n"
              '      image: { command: "release:image", consumes: { image: kernel, evidence: [checked] } }\n',
              artifacts=CHECKED)

    # assert
    assert m.spec_for("release", "image").consumes == {"image": ("kernel",), "evidence": ("checked",)}


def test_several_producers_of_one_artifact_load_when_no_plan_holds_two():
    # act: firn's three `build:image` for one image (decided 2026-10-14)
    m = _load("  build:\n    tasks:\n"
              '      image: { command: "build:image", with: { name: kernel, platform: linux/amd64 } }\n'
              '      image-all: { command: "build:image", with: { name: kernel } }\n')

    # assert
    assert m.spec_for("build", "image-all").produces == {"image": ("kernel",)}


def test_a_plan_holding_two_producers_of_one_artifact_is_refused():
    # act: rule 1, per plan
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: { image: kernel } }\n'
                       '      image-all: { command: "build:image", produces: { image: kernel } }\n'
                       '      all: { depends_on: [image, image-all], help: "Everything." }\n')

    # assert
    assert message == ("aggregate 'build all' plans two producers of 'kernel': 'image' and 'image-all' - one "
                       "plan builds an artifact once, so plan one of them")


def test_a_plan_that_consumes_before_it_produces_is_refused():
    # act: rule 5 - the run order is `depends_on`, and this one contradicts the data
    message = _refusal("  build:\n    tasks:\n"
                       '      make: { command: "build:image", produces: { image: local } }\n'
                       "  release:\n    tasks:\n"
                       '      ship: { command: "release:image", consumes: { image: local } }\n'
                       '      all: { depends_on: [ship, make], help: "Release." }\n')

    # assert
    assert message == ("aggregate 'release all' plans 'ship' before 'make', and 'ship' consumes 'local', which "
                       "'make' produces - list 'make' first in `depends_on`")


def test_an_aggregate_that_consumes_is_refused_not_crashed():
    # act: an aggregate runs no command, so it has no port to bind (final review, si#344 C.2)
    message = _refusal(BUILD + '      all: { help: "h", depends_on: [image], consumes: { image: local } }\n')

    # assert
    assert message == ("task 'build all' declares `consumes:`, and an aggregate runs no command, so it has no "
                       "port to bind - bind the port on the task that runs the command")


def test_an_aggregate_outside_ci_release_that_produces_is_refused_by_rule_8():
    # act: since si#344 C.3 an aggregate may name its one output, but only under `ci: release:`
    message = _refusal(BUILD + '      all: { help: "h", depends_on: [image], produces: { release: local } }\n')

    # assert
    assert message == ("aggregate 'build all' names an output, and only an aggregate under `ci: release:` does - "
                       "its one output is the release bundle")


def test_a_params_entry_on_a_bound_parameter_names_the_binding_not_with():
    # act: the person wrote `produces:`, not `with:` (final review, si#344 C.2)
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: { image: kernel },'
                       ' params: { name: { help: "x" } } }\n')

    # assert
    assert message == ("task 'build image' binds port 'image', which hands the artifact's name to `name`, "
                       "and also declares `params:` for name. A bound parameter is off the command line, so "
                       "its presentation renders nowhere - drop the `params:` entry")


#: A product task whose two ports hand their artifact's name to ONE parameter (si#420 item 1).
SHARED_PARAM_TASK = """\
commands:
  pack:
    impl: "orchestrator.cli:pack"
    help: "Pack the site."
    input:
      site: { accepts: directory, param: name }
    output:
      bundle: { accepts: directory, param: name }
"""


def test_two_ports_bound_to_different_artifacts_through_one_param_are_refused():
    # act: the body would receive one name, and the other binding would be dropped without a word
    message = _refusal("  build:\n    tasks:\n"
                       '      site: { command: "build:image", produces: { image: local } }\n'
                       "      pack: { command: pack, consumes: { site: docs }, produces: { bundle: web } }\n",
                       tasks=SHARED_PARAM_TASK,
                       artifacts=ARTIFACTS + "  web: { kind: directory, path: build/web }\n")

    # assert
    assert message == ("task 'build pack' binds port 'site' to 'docs' and port 'bundle' to 'web', and both "
                       "hand their artifact's name to `name` - the body receives one name, so the other "
                       "binding would be lost; bind them to one artifact, or give the command's ports their own "
                       "`param:`")


def test_two_ports_bound_to_one_artifact_through_one_param_load():
    # act: one name reaches the body, and it is the name of both bindings
    spec = _load("  build:\n    tasks:\n"
                 "      pack: { command: pack, consumes: { site: docs }, produces: { bundle: docs } }\n",
                 tasks=SHARED_PARAM_TASK).spec_for("build", "pack")

    # assert
    assert spec.with_ == {"name": "docs"}


def test_with_name_read_as_the_binding_is_stripped_like_produces():
    # act: si#420 item 2 - `produces: { image: " kernel " }` reads `kernel`, so this spelling has to as well
    spec = _load("  build:\n    tasks:\n"
                 '      image: { command: "build:image", with: { name: " kernel " } }\n').spec_for("build", "image")

    # assert
    assert spec.produces == {"image": ("kernel",)}
    assert spec.with_ == {"name": "kernel"}

#: A producer and a consumer of `local` for the fan tests below (si#419): `make` builds the image and the
#: test reads it, so running the two at once tests whatever image was there before.
FAN = ("  build:\n    tasks:\n"
       '      make: { command: "build:image", produces: { image: local } }\n'
       '      other: { command: "build:image", produces: { image: kernel } }\n'
       "  test:\n    tasks:\n"
       '      check: { command: "test:image", level: system, consumes: { image: local }, produces: { test-result: checked } }\n')


def test_a_fan_that_runs_a_consumer_beside_its_producer_is_refused():
    # act: listed in the right order, and `parallel:` starts both at once all the same
    message = _refusal(FAN + '      both: { depends_on: [make, check], parallel: true, help: "Both." }\n',
                       artifacts=CHECKED)

    # assert
    assert message == ("aggregate 'test both' runs 'check' beside 'make' under the `parallel: true` of 'test both', "
                       "and 'check' consumes 'local', which 'make' produces - a fan starts its branches at once, "
                       "so 'check' may run before 'local' is written; plan 'make' ahead of the fan, or drop "
                       "`parallel:`")


def test_a_fan_branch_that_lists_the_producer_still_races_it_when_another_branch_runs_it():
    # act: `right` lists `make` before `check`, but `make` is planned once, in `left`'s branch - measured
    # on the runner (si#419): `make` and `check` start at the same instant
    message = _refusal(FAN
                       + '      left: { depends_on: [make, other], help: "Left." }\n'
                       + '      right: { depends_on: [make, check], help: "Right." }\n'
                       + '      both: { depends_on: [left, right], parallel: true, help: "Both." }\n',
                       artifacts=CHECKED)

    # assert
    assert message.startswith("aggregate 'test both' runs 'check' beside 'make' under the `parallel: true` "
                              "of 'test both'")


def test_a_fan_names_the_innermost_parallel_aggregate_that_races():
    # act: the race is inside `inner`; `outer` fans `inner` beside `other`
    message = _refusal(FAN
                       + '      inner: { depends_on: [make, check], parallel: true, help: "Inner." }\n'
                       + '      outer: { depends_on: [inner, other], parallel: true, help: "Outer." }\n',
                       artifacts=CHECKED)

    # assert
    assert "under the `parallel: true` of 'test inner'" in message


def test_a_fan_after_its_producer_loads():
    # act: `make` runs first, then `check` beside `other` - nothing in the fan reads what the fan writes
    m = _load(FAN
              + '      fan: { depends_on: [check, other], parallel: true, help: "Fan." }\n'
              + '      all: { depends_on: [make, fan], help: "All." }\n',
              artifacts=CHECKED)
    # assert
    assert m.plan_for("all") == ("make", "check", "other")


#: si#1016: `archive:` beside an image, which `build:image` and `release:image` refuse at run time when the image
#: declares no `platforms:` - a single-platform build makes no index to archive.
ARCHIVE = ARTIFACTS + "  local-oci: { kind: directory, path: build/oci }\n"


def test_an_archive_beside_an_image_without_platforms_is_refused_at_load():
    # act: biz-cockpit's `backend` declares no `platforms:`, and the promotion refusal's way out binds an archive
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: { image: local, archive: local-oci } }\n',
                       artifacts=ARCHIVE)

    # assert
    assert message == ("task 'build image' binds 'local-oci' to port 'archive', and its image 'local' declares "
                       "no `platforms:` - a single-platform build makes no index to archive, so `build:image` "
                       "refuses it at run time. Declare the platforms it is built for on `artifacts.local` "
                       "(`platforms: [linux/amd64]`), or drop the `archive:` binding")


def test_an_archive_read_beside_an_image_without_platforms_is_refused_at_load():
    # act: the push reads the archive another build wrote; `release:image` refuses it at run time the same way
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: { image: local } }\n'
                       '      oci: { command: "build:image", produces: { image: kernel, archive: local-oci } }\n'
                       "  release:\n    tasks:\n"
                       '      image: { command: "release:image", consumes: { image: local, archive: local-oci } }\n',
                       artifacts=ARCHIVE.replace("  kernel: { kind: image,",
                                                 "  kernel: { kind: image, platforms: [linux/amd64],", 1))

    # assert
    assert message.startswith("task 'release image' binds 'local-oci' to port 'archive', and its image 'local' "
                              "declares no `platforms:`")
    assert "so `release:image` refuses it at run time" in message


def test_an_archive_beside_an_image_with_platforms_loads():
    # act
    m = _load("  build:\n    tasks:\n"
              '      image: { command: "build:image", produces: { image: local, archive: local-oci } }\n',
              artifacts=ARCHIVE.replace("  local: { kind: image,", "  local: { kind: image, platforms: [linux/amd64],", 1))

    # assert
    assert m.spec_for("build", "image").produces == {"image": ("local",), "archive": ("local-oci",)}


#: si#1094: an image with two platforms, and the archive its build of both writes.
TWO_PLATFORMS = ARCHIVE.replace("  local: { kind: image,", "  local: { kind: image, platforms: [linux/amd64, linux/arm64],", 1)


def test_an_archive_on_a_build_pinned_to_one_platform_is_refused_at_load():
    # act: firn's `build builder` pins `platform: linux/amd64`, and handoff.plan's way out named it as the build
    # to bind the archive on (si#1094) - the body logs that it writes none and exits 0
    message = _refusal("  build:\n    tasks:\n"
                       '      image: { command: "build:image", produces: { image: local, archive: local-oci },'
                       " with: { platform: linux/amd64 } }\n",
                       artifacts=TWO_PLATFORMS)

    # assert: the whole text, pinned against the real message
    assert message == ("task 'build image' binds 'local-oci' to port 'archive', and its `with:` pins `platform: "
                       "linux/amd64` - a build of one platform writes no archive (it says so and exits 0), so the "
                       "push that reads 'local-oci' would find nothing. Bind the archive on a task that builds "
                       "every platform 'local' declares, and narrow ci.yml's build with `ci: { params: { platform: "
                       "linux/amd64 } }` instead of `with:`")


def test_an_archive_on_a_build_narrowed_only_in_ci_loads():
    # act: simplon's own shape - ci.yml narrows the build, the release builds every platform and writes the archive
    m = _load("  build:\n    tasks:\n"
              '      image: { command: "build:image", produces: { image: local, archive: local-oci },'
              " ci: { params: { platform: linux/amd64 } } }\n",
              artifacts=TWO_PLATFORMS)

    # assert
    assert m.spec_for("build", "image").produces == {"image": ("local",), "archive": ("local-oci",)}


def test_a_test_of_an_image_consumes_the_directory_it_mounts():
    # act: firn's `test builder` mounts what `build builder-product` writes (si#1094)
    m = _load("  build:\n    tasks:\n"
              '      image: { command: "build:image", produces: { image: local } }\n'
              '      product: { command: "toolchain:run", produces: { out: local-oci }, with: { image: "x", argv: [true] } }\n'
              "  test:\n    tasks:\n"
              '      image: { command: "test:image", level: system, consumes: { image: local, source: local-oci },'
              ' with: { mount: "build/oci:/product" } }\n',
              artifacts=ARCHIVE)

    # assert: an edge, and no parameter - `mount:` still says where it goes
    spec = m.spec_for("test", "image")
    assert spec.consumes == {"image": ("local",), "source": ("local-oci",)}
    assert spec.with_ == {"name": "local", "mount": "build/oci:/product"}


def test_an_archive_on_a_build_pinned_to_the_one_platform_the_image_declares_loads():
    # act: the pin narrows nothing - the build covers every declared platform and writes the archive (si#1094)
    m = _load("  build:\n    tasks:\n"
              '      image: { command: "build:image", produces: { image: local, archive: local-oci },'
              " with: { platform: linux/amd64 } }\n",
              artifacts=ARCHIVE.replace("  local: { kind: image,", "  local: { kind: image, platforms: [linux/amd64],", 1))

    # assert
    assert m.spec_for("build", "image").produces == {"image": ("local",), "archive": ("local-oci",)}


@pytest.mark.parametrize("declared", ["[linux/amd64, linux/amd64]", "[' linux/amd64']"],
                         ids=["listed-twice", "padded"])
def test_an_archive_on_a_build_pinned_to_the_one_platform_spelt_loosely_loads(declared):
    # act: the image model strips and dedupes `platforms:`, so either is the one platform it builds (si#1094)
    m = _load("  build:\n    tasks:\n"
              '      image: { command: "build:image", produces: { image: local, archive: local-oci },'
              " with: { platform: linux/amd64 } }\n",
              artifacts=ARCHIVE.replace("  local: { kind: image,", f"  local: {{ kind: image, platforms: {declared},", 1))

    # assert
    assert m.spec_for("build", "image").produces == {"image": ("local",), "archive": ("local-oci",)}


_PAGE = "releases: { page: CHANGELOG.md, from: 0.1.0, complete_from: 0.1.0 }\n"


@pytest.mark.parametrize("path", ["CHANGELOG.md", "./CHANGELOG.md", "docs/../CHANGELOG.md"])
def test_release_notes_written_to_the_releases_page_are_refused_at_load(path):
    """si#1137: `release:notes` overwrites its artifact's file, so producing into the page would replace the
    hand-written notes with what is written from them."""
    # act
    said = _refusal("  release:\n    tasks:\n"
                    '      notes: { command: "release:notes", produces: { release-notes: notes } }\n',
                    artifacts=f"{_PAGE}artifacts:\n  notes: {{ kind: release-notes, path: '{path}' }}\n")

    # assert
    assert said.startswith(f"task 'release notes' writes the release notes to 'notes', whose `path: {path}` "
                           f"is the page `releases: page:` names")


def test_a_notes_artifact_at_the_page_that_release_notes_does_not_produce_loads():
    """Only what `release:notes` writes is held: an artifact nobody writes, or a file of another kind, at the
    page's path harms nothing."""
    # act: raises if refused
    _load("  release:\n    tasks:\n"
          '      notes: { command: "release:notes", produces: { release-notes: own } }\n',
          artifacts=f"{_PAGE}artifacts:\n  own: {{ kind: release-notes, path: build/release/notes.md }}\n"
                    "  unwritten: { kind: release-notes, path: CHANGELOG.md }\n"
                    "  page-copy: { kind: file, path: CHANGELOG.md }\n")


PAGE = ARTIFACTS + "  cli: { kind: file, path: src/site/content/cli.md }\n  nowhere: { kind: file }\n"


@pytest.mark.parametrize("task", ["build:cli-reference", "build:acceptance-page"])
def test_a_page_artifact_hands_its_path_to_output(task):
    # act
    spec = _load("  build:\n    tasks:\n"
                 f'      page: {{ command: "{task}", produces: {{ page: cli }}, with: {{ title: T }} }}\n'
                 '      site: { command: "build:site", consumes: { pages: [cli] } }\n', artifacts=PAGE)

    # assert: the PATH, not the artifact's name
    assert spec.spec_for("build", "page").with_ == {"title": "T", "output": "src/site/content/cli.md"}
    assert spec.spec_for("build", "page").produces == {"page": ("cli",)}
    assert spec.spec_for("build", "site").consumes == {"pages": ("cli",)}


@pytest.mark.parametrize("task", ["build:cli-reference", "build:acceptance-page"])
def test_a_pinned_output_stays_a_path_and_binds_nothing(task):
    # act: how every product writes it today
    spec = _load("  build:\n    tasks:\n"
                 f'      page: {{ command: "{task}", with: {{ output: src/site/content/cli.md }} }}\n'
                 ).spec_for("build", "page")

    # assert
    assert spec.with_ == {"output": "src/site/content/cli.md"}
    assert spec.produces == {}


def test_a_page_pinned_and_bound_is_refused():
    # act
    said = _refusal("  build:\n    tasks:\n"
                    '      page: { command: "build:cli-reference", produces: { page: cli }, with: { output: a.md } }\n',
                    artifacts=PAGE)

    # assert
    assert "drop `output` from `with:`, or the binding" in said


def test_a_page_artifact_without_a_path_is_refused():
    # act
    said = _refusal("  build:\n    tasks:\n"
                    '      page: { command: "build:cli-reference", produces: { page: nowhere } }\n', artifacts=PAGE)

    # assert
    assert "names no `path:`" in said


def test_a_page_artifact_that_is_not_declared_is_refused():
    # act
    said = _refusal("  build:\n    tasks:\n"
                    '      page: { command: "build:cli-reference", produces: { page: absent } }\n', artifacts=PAGE)

    # assert
    assert "declares no 'absent'" in said


def test_a_site_planned_before_its_page_is_refused():
    # act
    said = _refusal("  build:\n    tasks:\n"
                    '      page: { command: "build:cli-reference", produces: { page: cli } }\n'
                    '      site: { command: "build:site", consumes: { pages: [cli] } }\n'
                    "      docs: { depends_on: [site, page], help: h }\n", artifacts=PAGE)

    # assert
    assert "first in `depends_on`" in said
