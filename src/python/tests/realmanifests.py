"""The eight frozen manifests (fixtures/manifests), as their products hand them to the migration.

The hand edits, and each is the product's, not the kernel's. The fixture files stay frozen (README: "Do not
refresh these files"); each edit is made in memory, the way the product makes it.

- cleon's `updatesite` is published by cleon's own code (`orchestrator.cli:publish_updatesite`), so no
  catalogue coordinate says which kind it is, and the migration refuses it by name (si#344 B2, decision 5).
  cleon writes `kind: directory` itself.
- cleon builds its site as `support site`, with `docs:site`. That is `build:site` since si#1422 and may stand under `ci:
  build:` alone, so cleon moves the command; `site_back` folds it back, and the rest is still held to the golden.
- firn's `build toolchain` collides with `support toolchain`, which the kernel places since si#550:
  `deploy devcontainer` names it by bare name, and the load refuses the ambiguity. firn renames its
  command (firn#1126); `toolchain-image` stands in for whatever name firn picks, and `RENAMED` lets a
  test hold the rest of firn's surface to its golden.
- simplon and firn place `support:ci-*` coordinates, which si#1194 moved to `runner:*` with no alias, and a
  `runner:` task may only stand under `support runner`. Each product's own edit moves the command there with the
  new coordinate; a test folds the shelf back with `shelve_back` and the classes with `moved_impl`, so the rest
  of the CLI surface is still held to the golden.
- agile-cockpit writes `submodules: {}` under `support git`, which refines a command the kernel no longer places
  (si#1387), so the load refuses it by name and the product deletes the line. The other frozen goldens hold the
  command the kernel placed for them; `without_submodules` takes it out of a golden whose product places none.
"""
from pathlib import Path

import yaml

from simplon.manifest import catalogue, load, testlevels, yamlwords
from simplon.model import work
from simplon.tasks import migratelevels

#: What si#1194 moved, old -> new, for rewriting the frozen fixtures below. The kernel carried the same table for its
#: refusal until si#1220; the fixtures stay frozen on the old names, so the edit that moves them lives here.
MOVED = {
    "support:ci-privileges": "runner:privileges",
    "support:ci-disk-hygiene": "runner:disk-hygiene",
    "support:ci-arm64": "runner:arm64",
    "support:ci-disk-preflight": "runner:disk-preflight",
    "support:ci-disk-cleanup": "runner:disk-cleanup",
    "support:ci-docker-preflight": "runner:docker-preflight",
}

FIXTURES = Path(__file__).parent / "fixtures" / "manifests"

#: product -> [(the anchor, what the product's own edit makes of it), ...]
HAND_EDITS = {
    "agile-cockpit": [("          submodules: {}\n", "")],
    "cleon": [("  updatesite:\n", "  updatesite:\n    kind: directory\n"),
              ('    commands:\n      site: { task: "docs:site" }\n  release:\n', "  release:\n"),
              ('    commands:\n      site: { task: "docs:site" }\n  deploy:\n', "  deploy:\n"),
              ("                      stop_on_failure: true }\n",
               '                      stop_on_failure: true }\n      site: { task: "docs:site" }\n')],
    "firn": [('      toolchain:\n        task: "build:image"\n',
              '      toolchain-image:\n        task: "build:image"\n'),
             ("depends_on: [preflight, toolchain, extension, devcontainer-only]",
              "depends_on: [preflight, toolchain-image, extension, devcontainer-only]"),
             ('      ci-arm64: { task: "support:ci-arm64" }\n', ""),
             ("  support:\n    commands:\n",
              '  support:\n    groups:\n      runner:\n        commands:\n          arm64: { task: "runner:arm64" }\n'
              "    commands:\n")],
    # the frozen simplon predates `support:ci-docker-preflight`, so five of the six are there
    "simplon": [*[(f'      ci-{new.split(":")[1]}: {{ task: "{old}" }}\n', "") for old, new in MOVED.items()
                  if old != "support:ci-docker-preflight"],
                ("  support:\n    commands:\n",
                 "  support:\n    groups:\n      runner:\n        commands:\n"
                 + "".join(f'          {new.split(":")[1]}: {{ task: "{new}" }}\n' for old, new in MOVED.items()
                           if old != "support:ci-docker-preflight")
                 + "    commands:\n")],
}

#: si#1194: where the products' own edit puts the moved commands, and the name the frozen golden holds them under.
SHELF = "support.runner"


def shelve_back(surface: dict, golden: dict) -> None:
    """Fold `support runner <x>` back to the golden's `support ci-<x>`, at the golden's position, in place: the
    move is the products' own edit (`HAND_EDITS`), and the rest of the surface is still held to the golden. The
    in-job commands the kernel places in every product (si#1437) are left out where the golden's product had none."""
    names = surface["groups"].pop(SHELF, [])
    specs = surface["commands"].pop(SHELF, {})
    for name in names:
        old = f"ci-{name}"
        if name in ("disk-preflight", "disk-cleanup", "docker-probe") and old not in golden["groups"]["support"]:
            continue
        members = surface["groups"]["support"]
        members.insert(golden["groups"]["support"].index(old), old)
        surface["commands"]["support"][old] = specs[name]
    surface["commands"]["support"] = dict(sorted(surface["commands"]["support"].items()))


def site_back(surface: dict) -> None:
    """Put cleon's `build site` back under `support`, in place: the move is cleon's own edit (`HAND_EDITS`, si#1422)."""
    surface["groups"]["build"].remove("site")
    surface["groups"]["support"].append("site")
    surface["commands"]["support"]["site"] = surface["commands"]["build"].pop("site")


def without_submodules(golden: dict, surface: dict) -> None:
    """Take `support git submodules` out of the golden, in place (si#1387); a product that names the task itself has it
    behind the kernel's commands instead of among them."""
    golden["groups"]["support.git"].remove("submodules")
    if "submodules" in surface["groups"]["support.git"]:
        golden["groups"]["support.git"].append("submodules")
    else:
        del golden["commands"]["support.git"]["submodules"]


def moved_impl(impl: str) -> str:
    """The class a frozen golden names for `impl`: the old coordinate's, where si#1194 or si#1422 moved the coordinate."""
    back: dict[str, str] = {}
    for old, new in (MOVED | yamlwords.COORDINATES).items():
        back.setdefault(work.class_ref(new), work.class_ref(old))   # `test:unit` went into it too, and no golden has one
    return back.get(impl, impl)


#: product -> {(group, the command's name in the fixture): its name after the product's own edit}
RENAMED = {"firn": {("build", "toolchain"): "toolchain-image"}}


def text(product: str) -> str:
    """The fixture's text, with the product's own hand edits applied when it has any."""
    raw = (FIXTURES / f"{product}.yaml").read_text(encoding="utf-8")
    for anchor, edited in HAND_EDITS.get(product, []):
        assert raw.count(anchor) == 1, f"{product}: the hand edit's anchor {anchor!r} is not there exactly once"
        raw = raw.replace(anchor, edited)
    return raw

#: The products whose migrated fixture the release rule refuses (si#344 C.3): each releases an image no test
#: writes a result about. Measured over the eight on 2026-10-14; the live manifests agree (si#344 C.3 plan).
RELEASE_RULE_BILL = frozenset({"agile-cockpit", "firn", "simplon"})

#: product -> (the release command that publishes the image, the image). What the bill's products would have
#: to say to pass rule 6; the fixtures are pre-A form and frozen, so the answer is made in memory, on the
#: MIGRATED text (si#344 C.3). Only simplon's live manifest answers the rule today.
RELEASE_RULE_ANSWERS = {
    "agile-cockpit": ("image", "app"),
    "firn": ("push-image", "firn"),
    "simplon": ("image", "kernel"),
}

#: The one command (under `ci: test:`) and the one artifact `answer_release_rule` adds. firn already has six
#: `test:image` commands on its image, none writing a result; one more is the smallest edit that is truthful,
#: since binding all six would make each of them write a result it does not today.
ADDED_TEST_COMMAND = "release-evidence"


def answer_release_rule(product: str, migrated: str) -> str:
    """The migrated manifest with rule 6 answered: one `test:image` command consuming the released image and
    producing a `test-result` with a `path:`, bound as `evidence` on the release command. A product that releases
    nothing untested keeps its text up to the levels."""
    if product not in RELEASE_RULE_ANSWERS:
        return say_levels(migrated)
    leaf, image = RELEASE_RULE_ANSWERS[product]
    data = yaml.safe_load(migrated)
    result = f"{image}-checked"
    commands = data["ci"]["test"].setdefault("tasks", {})
    assert ADDED_TEST_COMMAND not in commands and result not in data["artifacts"]
    commands[ADDED_TEST_COMMAND] = {"command": "test:image", "consumes": {"image": image},
                                    "produces": {"test-result": result}}
    data["artifacts"][result] = {"kind": "test-result", "path": f"build/test/{result}.json"}
    data["ci"]["release"]["tasks"][leaf]["consumes"]["evidence"] = [result]
    return say_levels(yaml.safe_dump(data, sort_keys=False))


def say_levels(migrated: str) -> str:
    """The migrated manifest with the level and the type of each test that names none (si#450). They are the product's to
    say, and which ones they are matters to no test over the frozen manifests."""
    try:
        load.load(migrated, catalogue=catalogue.load())
    except testlevels.Untold as untold:
        data = yaml.safe_load(migrated)
        bodies = {(kind, name): body for kind, name, body in migratelevels._entries(data)}
        for place in untold.places:
            bodies[place.list, place.name].update({"level": "system", "type": "functional"})
        return yaml.safe_dump(data, sort_keys=False)
    return migrated
