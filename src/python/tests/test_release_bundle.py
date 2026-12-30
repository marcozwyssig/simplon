"""si#344 C.3: a release is one aggregate that names one `kind: release` bundle (spec C.4, C.5 rule 8).

AAA; the name states the behaviour under test.
"""
from pathlib import Path

from simplon.model.work import CiRunner, ReleaseTask
import pytest

from simplon.manifest import catalogue, load as manifest, runners
from simplon.tasks import releasepipeline

import ownmanifest

ROOT = Path(__file__).resolve().parents[3]

HEAD = """
product: demo
words: 2
artifacts:
  app: { kind: image, registry: ghcr.io/o, repository: app, dockerfile: Dockerfile, context: . }
  app-checked: { kind: test-result, path: build/test/app.json }
  app-notes: { kind: release-notes, path: build/release/notes.md }
  app-tag: { kind: tag }
  app-release: { kind: release }
ci:
  build:
    tasks:
      image: { command: "build:image", produces: { image: app } }
  test:
    tasks:
      image: { command: "test:image", level: system, consumes: { image: app }, produces: { test-result: app-checked } }
  release:
    tasks:
      check: { command: "release:check" }
      notes: { command: "release:notes", produces: { release-notes: app-notes } }
      publish:  { command: "release:image", consumes: { image: app, evidence: [app-checked] } }
      tag:   { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }
"""
# The publish leaf is `publish`: `depends_on` names a leaf by a bare name that one group owns (#519), and
# `image` is also `build image` and `test image` here, while `support git push` owns `push`.


def _all(deps, extra, stop="stop_on_failure: true, ", check=True):
    # si#862: every release aggregate starts with the dispatch-release check (si#487), so `check` leads the plan
    # unless a test is about that rule.
    deps = f"check, {deps}" if check else deps
    return HEAD + f"      all: {{ depends_on: [{deps}], help: 'h', {stop}{extra} }}\n"


def _load(text):
    return manifest.load(text, catalogue=catalogue.load(), manifest_path="demo.yaml")


def test_a_release_aggregate_names_its_bundle():
    # arrange
    text = _all("notes, publish, tag", "produces: { release: app-release }")

    # act
    loaded = _load(text)

    # assert
    spec = loaded.spec_for("release", "all")
    assert isinstance(spec, ReleaseTask) and spec.release == "app-release"   # si#400 4d


def test_an_aggregate_outside_ci_release_naming_an_output_is_refused():
    # arrange
    stray = ("      all: { depends_on: [publish], help: 'h', stop_on_failure: true,"
             " produces: { release: app-release } }\n")
    text = HEAD.replace("  test:\n    tasks:\n", "  test:\n    tasks:\n" + stray)

    # act / assert
    with pytest.raises(ValueError, match="only an aggregate under `ci: release:` does"):
        _load(text)


def test_a_release_aggregate_naming_two_outputs_is_refused():
    # arrange
    text = _all("notes, publish, tag", "produces: { release: app-release, tag: app-tag }")

    # act / assert
    with pytest.raises(ValueError, match="a release aggregate names exactly one output"):
        _load(text)


def test_a_bundle_that_is_not_a_release_is_refused():
    # arrange
    text = _all("notes, publish, tag", "produces: { release: app-tag }")

    # act / assert
    with pytest.raises(ValueError, match="the bundle is a `kind: release`"):
        _load(text)


def test_a_tag_planned_before_a_publish_is_refused():
    # arrange
    text = _all("notes, tag, publish", "produces: { release: app-release }")

    # act / assert
    with pytest.raises(ValueError, match="plans 'tag' before 'publish'"):
        _load(text)


def test_an_aggregate_consuming_is_still_refused():
    # arrange
    text = _all("notes, publish, tag", "consumes: { image: app }")

    # act / assert
    with pytest.raises(ValueError, match="an aggregate runs no command"):
        _load(text)


def test_the_kernels_own_release_aggregate_loads():
    # act
    loaded = _load(ownmanifest.TEXT)

    # assert
    spec = loaded.spec_for("release", "all")
    assert isinstance(spec, ReleaseTask) and spec.release == "kernel-release"   # si#400 4d
    assert loaded.plan_for("all", group="release")[-1] == "tag"


def test_an_aggregate_output_written_as_a_bare_string_is_refused():
    # arrange
    text = _all("notes, publish, tag", "produces: app-release")

    # act / assert
    with pytest.raises(ValueError, match="an aggregate's one output is written"):
        _load(text)


def test_a_bundle_the_artifacts_section_does_not_declare_is_refused():
    # arrange
    text = _all("notes, publish, tag", "produces: { release: nowhere }")

    # act / assert
    with pytest.raises(ValueError, match="declare it with `kind: release`"):
        _load(text)


def test_a_release_aggregate_that_does_not_stop_on_failure_is_refused():
    # arrange: without the flag a failed publish does not stop the plan, and the tag after it is still cut
    text = _all("notes, publish, tag", "produces: { release: app-release }", stop="")

    # act / assert
    with pytest.raises(ValueError, match="names a release and leaves `stop_on_failure` false - without it a "
                                         "failed publish leaf does not stop the plan"):
        _load(text)


def test_the_kernels_own_release_aggregate_stops_on_failure():
    # act
    loaded = _load(ownmanifest.TEXT)

    # assert
    assert loaded.spec_for("release", "all").stop_on_failure is True


# --- the refusal fragments the manifest page quotes are a second source (final review of si#344 C.3) ---

PAGE = ROOT / "src" / "site" / "content" / "how" / "manifest.md"
PORTS = ROOT / "src" / "python" / "simplon" / "manifest" / "ports.py"
MANIFEST_PY = ROOT / "src" / "python" / "simplon" / "manifest" / "load.py"
TREEFORM = ROOT / "src" / "python" / "simplon" / "manifest" / "treeform.py"


def _raised_in(*functions):
    """Each `raise ValueError(f"...")` in the named `(source, function)` pairs, its f-string pieces joined and
    every substitution kept as `{}` - adjacent f-strings are one JoinedStr once parsed, as the census reads
    them. Rule 8 sits in two: its shape half moved to `manifest._command` with si#400 4d."""
    import ast
    texts = []
    for source, function in functions:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        body = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == function)
        texts += _raises(body)
    return texts


def _piece(part):
    """A piece of a message as a reader sees it: `{}` for what only a run knows, a key of `yamlwords` as it is written."""
    import ast

    from simplon.manifest import yamlwords
    if isinstance(part, ast.Constant):
        return part.value
    value = part.value
    return getattr(yamlwords, value.attr) if isinstance(value, ast.Attribute) and ast.unparse(value.value) == "yamlwords" else "{}"


def _raises(body):
    import ast
    texts = []
    for node in ast.walk(body):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
            arg = node.exc.args[0]
            parts = arg.values if isinstance(arg, ast.JoinedStr) else [arg]
            texts.append("".join(_piece(p) for p in parts))
    return texts


def _quoted_under(rule):
    """The `"... <fragment> ..."` quotes in the page's `**Rule <n>.**` bullet, whitespace folded."""
    import re
    text = PAGE.read_text(encoding="utf-8")
    bullet = re.search(rf"^- \*\*Rule {rule}\.\*\*(.*?)(?=^- |^\n)", text, re.S | re.M).group(1)
    return [" ".join(q.split()) for q in re.findall(r'"\.\.\. (.+?)(?: \.\.\.)?"', bullet, re.S)]


@pytest.mark.parametrize("rule, functions", [
    (6, ((PORTS, "_check_release"),)),
    (8, ((PORTS, "_check_bundles"), (PORTS, "_check_plan_order"), (MANIFEST_PY, "_task"),
         (TREEFORM, "_refuse_a_folded_release"))),
], ids=["6", "8"])
def test_every_refusal_the_manifest_page_quotes_is_the_real_message(rule, functions):
    # arrange
    quoted = _quoted_under(rule)
    raised = _raised_in(*functions)

    # act
    unmatched = [q for q in quoted if not any(q in r for r in raised)]

    # assert
    assert quoted, f"the page quotes no refusal under rule {rule} - the extraction no longer finds them"
    assert unmatched == []


# --- si#486: `github-release` refines `release` ----------------------------------------------------------
# Decided by Marco on 2026-10-17: a GitHub Release IS a release bundle. These pin what that touches.

GH = HEAD.replace("  app-release: { kind: release }\n",
                  "  app-release: { kind: release }\n  app-gh: { kind: github-release }\n") + \
    "      gh-publish: { command: \"release:github-publish\", produces: { github-release: app-gh } }\n"


def test_a_github_release_produced_by_a_leaf_is_in_the_model_export():
    # arrange: `app-gh` is produced by a leaf and named by no aggregate
    import yaml
    from simplon.manifest import manifestmodel

    # act
    text = manifestmodel.export(_load(GH), yaml.safe_load(GH), "demo", manifestmodel.KERNEL_SECTIONS)

    # assert: the skip at manifestmodel's `release` refinement must not drop an artifact no aggregate composes
    assert '"app-gh"' in text, "a release-refining artifact no aggregate names vanished from the model"


def test_an_aggregate_may_name_a_github_release_as_its_bundle():
    # act
    loaded = _load(GH + "      all: { depends_on: [check, notes, publish, tag], help: 'h', stop_on_failure: true, "
                        "produces: { release: app-gh } }\n")

    # assert
    spec = loaded.spec_for("release", "all")
    assert isinstance(spec, ReleaseTask) and spec.release == "app-gh"


BOTH = GH + ("      all: { depends_on: [check, notes, publish, tag, gh-publish], help: 'h', stop_on_failure: true, "
             "produces: { release: app-gh } }\n")


def test_an_aggregate_whose_bundle_its_publish_leaf_produces_is_refused():
    # si#489, decided by Marco on 2026-10-17: the aggregate MAKES its bundle, so no member produces it. It
    # used to load, and the model export then referenced a bundle it had composed elsewhere (si#486's xfail).
    with pytest.raises(ValueError, match=r"aggregate 'release all' names 'app-gh' as its bundle, and its "
                                         r"member 'gh-publish' produces 'app-gh'"):
        _load(BOTH)


# --- si#489: with a draft release, the PUBLISHED release is the public statement ---------------------------

def _gh_all(deps: str) -> str:
    return GH + (f"      all: {{ depends_on: [check, {deps}], help: 'h', stop_on_failure: true, "
                 f"produces: {{ release: app-release }} }}\n")


def test_with_a_github_publish_the_tag_may_precede_the_image():
    # decision A of si#463: the tag is pushed after the checks and BEFORE push-image
    loaded = _load(_gh_all("notes, tag, publish, gh-publish"))
    assert loaded.plan_for("all", group="release")[-1] == "gh-publish"


def test_a_publish_member_after_the_github_publish_is_refused():
    with pytest.raises(ValueError, match=r"plans 'publish' after 'gh-publish' - with a draft "
                                         r"release the published release is the public statement"):
        _load(_gh_all("notes, tag, gh-publish, publish"))


def test_a_tag_after_the_github_publish_is_refused():
    with pytest.raises(ValueError, match=r"plans 'tag' after 'gh-publish' - "
                                         r"`release:github-publish` refuses a tag origin does not carry"):
        _load(_gh_all("notes, publish, gh-publish, tag"))


def test_without_a_github_publish_the_tag_still_follows_every_publish():
    with pytest.raises(ValueError, match="a tag cut before the push it announces"):
        _load(_all("notes, tag, publish", "produces: { release: app-release }"))


# --- si#487: a dispatch release starts with `release:check` ----------------------------------------------
# Since si#862 the rule holds every release aggregate: each derives release.yml by itself, so no workflow has to
# name it first.


def _dispatched(deps):
    return _all(deps, "produces: { release: app-release }", check=False)


def test_a_release_aggregate_that_does_not_start_with_the_check_is_refused():
    # arrange
    text = _dispatched("notes, publish, tag")

    # act / assert
    with pytest.raises(ValueError) as refused:
        _load(text)
    message = str(refused.value)
    assert "release:check" in message and "first" in message
    assert "the release aggregate 'release all'" in message
    assert 'check: { command: "release:check" }' in message


def test_the_check_second_is_refused_too():
    with pytest.raises(ValueError, match="starts its plan with 'notes'"):
        _load(_dispatched("notes, check, publish, tag"))


def test_the_check_first_is_accepted():
    loaded = _load(_dispatched("check, notes, publish, tag"))

    assert loaded.plan_for("all", group="release")[0] == "check"


def test_a_release_aggregate_no_workflow_names_is_held_to_the_check_too():
    """si#862: the rule used to bind only the aggregate a `workflows: <key>: release:` named; that key is retired,
    and a ReleaseTask derives release.yml with no entry at all."""
    with pytest.raises(ValueError, match="a dispatch release is checked before anything is cut"):
        _load(_dispatched("notes, publish, tag"))


def test_a_nested_aggregate_whose_first_leaf_is_the_check_is_accepted():
    # arrange: the gate is an aggregate of its own, and the check is its first leaf
    text = _dispatched("gate, publish, tag").replace(
        "      all:", "      gate: { depends_on: [check, notes], help: 'g' }\n      all:", 1)

    # act / assert
    _load(text)


# si#862: a release aggregate's `ci:` holds the machine, emulation and time limit of the release job.

def _release_ci(written):
    return _load(_all("notes, publish, tag", f"produces: {{ release: app-release }}, ci: {written}"))


def test_a_release_aggregate_reads_emulates_timeout_and_runner():
    ci = _release_ci("{ emulates: [linux/arm64], timeout_minutes: 90, runner: github-ubuntu }"
                     ).spec_for("release", "all").ci
    assert (ci.emulates, ci.timeout_minutes) == (("linux/arm64",), 90)
    assert ci.runner == CiRunner(kind="github-ubuntu", labels=runners.TABLE["github-ubuntu"].labels)


def test_a_release_aggregate_runner_names_kind_and_labels():
    ci = _release_ci("{ runner: { kind: self-hosted-container, labels: ghr-8 } }").spec_for("release", "all").ci
    assert ci.runner == CiRunner(kind="self-hosted-container", labels=("ghr-8",))
    runner, labels = releasepipeline.runner_of(ci)
    assert (runner, labels) == (runners.TABLE["self-hosted-container"], ("ghr-8",))


def test_a_release_aggregate_without_ci_holds_nothing():
    ci = _load(_all("notes, publish, tag", "produces: { release: app-release }")).spec_for("release", "all").ci
    assert (ci.emulates, ci.timeout_minutes, ci.runner) == ((), None, None)
    assert releasepipeline.runner_of(ci) is None


@pytest.mark.parametrize("written", ['{ skip: "x" }', "{ gate: { label: x } }", "{}", "nope", "{ cadence: nightly }"])
def test_a_release_aggregate_ci_names_the_three_keys_it_holds(written):
    with pytest.raises(ValueError, match="release aggregate 'release all'.*`emulates:`, `timeout_minutes:` "
                                         "and `runner:`"):
        _release_ci(written)


@pytest.mark.parametrize("written, message", [
    ("{ emulates: nope }", "`ci: emulates: \"nope\"`"),
    ("{ timeout_minutes: 0 }", "`ci: timeout_minutes: 0`.*positive whole number"),
    ("{ runner: nope }", "'nope' is not a runner kind"),
])
def test_a_bad_release_ci_value_gets_the_existing_readers_message(written, message):
    with pytest.raises(ValueError, match=message):
        _release_ci(written)


# --- si#1181: a release cannot be folded into the tag's own command word (si#1126) -------------------------
# A leaf that plans runs its own command LAST, and only a task without `command:` names the release bundle. Both are
# refused at load with the two-word form as the way out, where the fold used to load and fail at run time (the tag
# after `release:github-publish`) or lose release.yml (the port refusal, or no ReleaseTask at all).

def _fold(deps: str, extra: str = "", head: str = GH) -> str:
    return head + (f"      fold: {{ command: \"release:tag\", consumes: {{ release-notes: app-notes }}, depends_on: [{deps}], "
                   f"passes: [tag], stop_on_failure: true, help: 'h'{extra} }}\n")


def test_a_leaf_that_plans_naming_the_release_bundle_is_refused_with_the_two_word_form():
    # act / assert: the port refusal ("task 'release:tag' has no output port 'release'") named no way out
    with pytest.raises(ValueError) as refused:
        _load(_fold("check, notes, publish", ", produces: { release: app-release }"))
    message = str(refused.value)
    assert "task 'release fold' runs command 'release:tag' and plans `depends_on:`" in message
    assert "only a task without `command:` names the release bundle" in message
    assert "list it in `depends_on:`" in message


def test_a_leaf_that_plans_its_tag_after_a_github_publish_is_refused():
    # act / assert: the leaf's own task runs after everything it plans, so after the publish, every time
    with pytest.raises(ValueError) as refused:
        _load(_fold("check, notes, publish, gh-publish"))
    message = str(refused.value)
    assert ("task 'release fold' plans 'fold' after 'gh-publish' - `release:github-publish` refuses a tag origin "
            "does not carry") in message
    assert "a leaf that plans runs its own command last" in message


def test_an_aggregate_without_a_bundle_planning_its_tag_after_a_github_publish_is_refused():
    # arrange: no `produces:`, so no ReleaseTask - the order fails at run time all the same
    text = GH + "      chain: { depends_on: [check, notes, publish, gh-publish, tag], passes: [tag], help: 'h' }\n"

    # act / assert
    with pytest.raises(ValueError, match=r"aggregate 'release chain' plans 'tag' after 'gh-publish' - "
                                         r"`release:github-publish` refuses a tag origin does not carry"):
        _load(text)


def test_a_leaf_that_plans_its_tag_without_a_github_publish_still_loads():
    # act
    loaded = _load(_fold("check, notes, publish"))

    # assert
    assert loaded.plan_for("fold", group="release")[-1] == "fold"


# --- si#1182: `build:image-file` handed the tag reads the PUBLISHED image, so it follows `release:image` -------

FILE = (HEAD.replace("  app-release: { kind: release }\n",
                     "  app-release: { kind: release }\n  app-bin: { kind: file, path: build/app, platform: linux/amd64 }\n")
        .replace("      image: { command: \"build:image\", produces: { image: app } }\n",
                 "      image: { command: \"build:image\", produces: { image: app } }\n"
                 "      bin: { command: \"build:image-file\", consumes: { image: app }, produces: { file: app-bin }, "
                 "with: { inside: /app__PIN__ } }\n"))


def _file_load(deps: str, pin: str = "", extra: str = "produces: { release: app-release }"):
    return _load(FILE.replace("__PIN__", pin) + f"      all: {{ depends_on: [check, {deps}], help: 'h', "
                                                  f"stop_on_failure: true, {extra} }}\n")


def test_an_image_file_handed_the_tag_before_the_push_of_its_image_is_refused():
    # act / assert
    with pytest.raises(ValueError) as refused:
        _file_load("notes, bin, publish, tag")
    message = str(refused.value)
    assert "aggregate 'release all' plans 'bin' before 'publish'" in message
    assert "reads only the image published under it" in message
    assert "List 'bin' after 'publish' in `depends_on`" in message and "`source: local`" in message


def test_an_image_file_after_the_push_of_its_image_loads():
    loaded = _file_load("notes, publish, bin, tag")

    plan = loaded.plan_for("all", group="release")
    assert plan.index("publish") < plan.index("bin")


@pytest.mark.parametrize("pin", [", source: local", ", tag: v1.0.0"], ids=["source-local", "tag-pinned"])
def test_an_image_file_that_does_not_read_the_handed_tag_from_the_registry_loads_before_the_push(pin):
    # `source: local` reads this checkout's build; a pinned tag is not the release's, and may be published already
    _file_load("notes, bin, publish, tag", pin=pin)


def test_an_aggregate_passing_the_tag_is_held_to_the_order_too():
    # arrange: no bundle, so no ReleaseTask - `passes: [tag]` hands the tag all the same
    text = FILE.replace("__PIN__", "") + "      chain: { depends_on: [bin, publish], passes: [tag], help: 'h' }\n"

    # act / assert
    with pytest.raises(ValueError, match="aggregate 'release chain' plans 'bin' before 'publish'"):
        _load(text)


def test_an_aggregate_that_hands_no_tag_may_copy_from_the_build_before_the_push():
    # arrange: without the tag `build:image-file` reads this checkout's build, which is there
    text = FILE.replace("__PIN__", "") + "      chain: { depends_on: [bin, publish], help: 'h' }\n"

    # act / assert
    _load(text)


def test_the_fold_refusal_the_task_page_quotes_is_the_real_message():
    # arrange: the page quotes the refusal of cleon-firn's fold, `release tag`
    text = HEAD.replace(
        '      tag:   { command: "release:tag", consumes: { release-notes: app-notes }, produces: { tag: app-tag } }\n',
        '      tag: { command: "release:tag", consumes: { release-notes: app-notes }, depends_on: [check, notes, publish], '
        "passes: [tag], stop_on_failure: true, produces: { release: app-release } }\n")
    page = ROOT / "src" / "site" / "content" / "how" / "task-and-command.md"

    # act
    with pytest.raises(ValueError) as refused:
        _load(text)

    # assert
    said = " ".join(str(refused.value).split())
    assert said.startswith("task 'release tag' runs command 'release:tag'")
    assert said in " ".join(page.read_text(encoding="utf-8").replace("> ", "").split())
