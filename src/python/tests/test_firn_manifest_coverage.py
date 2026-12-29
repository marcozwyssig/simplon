"""si#346 / spec D.1: `simplon.manifest` models exactly the top-level sections the kernel reads, and since
si#1021 every key a kernel reader reads below them.

Both directions at the top. A kernel reader with no property here, and a property here with no reader, are each
red, because a typed list is wrong on the first day nobody checks it, and this one is checked against the census's
derived population, not against a list.

One direction below it (si#1021). `nestedreads.nested_reads()` follows the manifest down from the census's seams
and from each command, and every path it finds must reach a property of the M2: a key a reader reads with no
property is red. The other direction is not held: a property no kernel reader reads (an environment's `next`, the
order the bridge exports) is structure the model states, and the walk is a lower bound.
"""
import re
from pathlib import Path

from simplon.manifest import manifestmodel
from simplon.model.task import mangle
from test_refusal_census import sections_read
import nestedreads

M2 = Path(__file__).resolve().parents[2] / "firn" / "model" / "simplon" / "manifest" / "manifest.firn"

#: Paths the kernel reads only to REFUSE, by a reader that returns what it found rather than refusing itself, so
#: the census's "a check returns no value" does not mark it. Each is a retired form; modelling it would claim a
#: key no loadable manifest carries. `test_every_key_read_only_to_refuse_is_still_read` keeps the list exact.
READ_TO_REFUSE = {
    ("tasks", "*", "group"): "si#344's flat form: `treeform.old_form_tasks` finds a task carrying `group:` so the "
                             "loader can refuse it",
    ("<command>", "ci", "gate", "env"): "si#861's gate literals, retired by si#1018: `load._ci_gate` refuses them "
                                        "naming `ci: env:`, beside `gate:`",
    ("website", "after"): "si#862's `after:`, retired by si#916 (F10): `site.pages` refuses it naming the `published` "
                          "artefact the docs job waits for instead",
    ("workflows", "*", "handwritten"): "si#864 folded `handwritten:` into `exception:`: `workflowgen._workflow` "
                                       "refuses the retired word by name",
    ("<command>", "ci", "publish"): "si#994's publish.yml, retired by si#1180: `load._ci_skip` refuses it naming "
                                    "release.yml and the nightly",
}


def _structure() -> set[str]:
    """`key` and `data` are the resource's own bookkeeping. The rest is what stands beside the groups UNDER an
    area - `cd: environments:`, `cd: default:`, `ci: prepare:` - which the Product models as its own properties
    and the kernel reads at no top-level key: derived from the nested walk, not typed (si#1021: `prepare` was
    hand-excluded here and nothing said why)."""
    return {"key", "data"} | {read.path[1] for read in nestedreads.nested_reads()
                              if read.path[0] in nestedreads.AREAS and len(read.path) > 1 and not read.check}


def _product_properties() -> set[str]:
    text = M2.read_text(encoding="utf-8")
    block = re.search(r"^Product typeOf .*?^\}", text, re.MULTILINE | re.DOTALL)
    assert block, "manifest.firn declares no Product class"
    return {nestedreads.KEYS.get((nestedreads.PRODUCT, name), name)
            for name in re.findall(r"^\s+property (\w+) typeOf", block.group(0), re.MULTILINE)} - _structure()


def test_the_manifest_package_models_exactly_what_the_kernel_reads():
    # arrange
    read = {mangle(section) for section in sections_read()}

    # act
    modelled = _product_properties()

    # assert
    assert read - modelled == set(), f"read by the kernel, not modelled: {sorted(read - modelled)}"
    assert modelled - read == set(), f"modelled, read by nothing: {sorted(modelled - read)}"


def test_the_bridges_typed_section_list_is_the_census_and_the_model():
    # arrange: KERNEL_SECTIONS is typed (src/firn/ is no part of the simplon package), so it is the third
    # copy, and it is held by both of the other two - the census that derives the set, and the Product it
    # models
    typed = manifestmodel.KERNEL_SECTIONS

    # act / assert
    assert list(typed) == sorted(sections_read())
    assert {mangle(section) for section in typed} == _product_properties()


def test_every_key_a_kernel_reader_reads_has_a_property():
    # arrange: what a reader reads to use; a check reads to refuse, and a path from `*` at the top is a scan of
    # every section for what only an area carries (`treeform._area_key_at`), no key of any
    reads = [read for read in nestedreads.nested_reads()
             if not read.check and read.path[0] != nestedreads.ANY and read.path not in READ_TO_REFUSE]

    # act
    missing = sorted({f"{why}, read by {read.module}.{read.function}:{read.line}"
                      for read in reads if (why := nestedreads.unmodelled(read.path))})

    # assert
    assert missing == [], "read by the kernel, modelled nowhere:\n" + "\n".join(missing)


def test_the_walk_finds_the_reads_it_was_built_for():
    # arrange: one read per seam and per way a path travels - a command's `ci:` through the spec's attribute and a
    # local, a helper that returns a dict literal (`matrix_section`), an iteration, `context.section`, a hand-off,
    # and a value the loader keeps as written in a field (`Environment.servers`) for a reader above it (si#881)
    found = {read.path for read in nestedreads.nested_reads()}

    # act / assert: a walk that went blind would make the coverage above hold over nothing
    assert {("<command>", "ci", "gate", "paths"), ("<command>", "ci", "runner", "kind"),
            ("cd", "environments", "*", "backend"), ("website", "pages"), ("runner", "python"),
            ("<command>", "with"), ("cd", "environments", "*", "servers", "*", "argv"),
            ("cd", "environments", "*", "servers", "*", "venv", "requirements")} <= found


def test_a_nested_key_with_no_property_is_red():
    # arrange: the real model, and the same model with `website: pages:` taken out
    model = dict(nestedreads.model_classes())
    base, props = model["simplon.manifest.Website"]
    without = {**model, "simplon.manifest.Website": (base, {k: v for k, v in props.items() if k != "pages"})}

    # act / assert
    assert nestedreads.unmodelled(("website", "pages"), model) is None
    assert "no property `pages`" in nestedreads.unmodelled(("website", "pages"), without)
    assert "no property `nonexistent`" in nestedreads.unmodelled(("<command>", "ci", "nonexistent"), model)


def test_every_key_read_only_to_refuse_is_still_read():
    # arrange
    found = {read.path for read in nestedreads.nested_reads()}

    # act / assert: an entry nothing reads any more is a stale exemption
    assert set(READ_TO_REFUSE) <= found
