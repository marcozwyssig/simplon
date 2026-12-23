"""The five-phases chapter, and the generated coordinates page beside it, held against the catalogue (si#35, si#562).

THE LISTS ARE GENERATED (si#562). Until then phases.md printed a count per namespace and the coordinates behind
it, a second source for what `catalogue.yaml` states, and most of this file existed to compare the two. firn
now writes them to coordinates.md from the model the catalogue itself is generated from. What is left to hold:

  * the GENERATED page against the LOADED catalogue: the template decides what a phase, a shelf and a family
    is, the loader decides it too (`treeform`), and one page is where the two could part;
  * phases.md against itself: a section for every namespace, pointing at its list, and no copy coming back;
  * the opening table and the DIAGRAM, which stay hand-written: a page that draws an empty rib as filled is
    worse than no page.

THE DESCRIPTIONS ARE GONE, AND THAT IS THE FIX (si#46). The sections used to carry a sentence beside each
coordinate, an unchecked paraphrase of the catalogue's `help:`, and several had drifted before anybody compared
them. The sentences live in the generated command reference and nowhere else.

RED WHEN THERE IS NOTHING. None of the helpers below returns an empty result for a missing page, heading or
table: each raises.

AAA throughout.
"""
import re

import pytest

from simplon.manifest import catalogue as catalogue_mod
from simplon.manifest import treeform

import sitepages
from conftest import ROOT

#: The chapter under test.
CHAPTER = sitepages.chapter("phases.md")

#: The page firn generates the namespaces, their kinds, counts and coordinates onto (si#562).
COORDINATES = sitepages.chapter("coordinates.md")

#: The chapter list this half of the site renders, and the place the new chapter has to appear in.
INDEX = sitepages.index("with-what")

#: The five phases of the delivery loop, spelled out rather than derived from the catalogue: a test that
#: read the set out of the same file it then asserts the set of would hold nothing. `support` is
#: deliberately absent - it is the group that supports the five, not a sixth of them (si#34).
PHASES = ("build", "test", "release", "deploy", "monitor")

#: The kind wording the generated table uses, per namespace. The page has to say which of the three a
#: namespace is, because the three behave differently, and the wording is checked rather than trusted.
AGNOSTIC_PHASE = "phase, agnostic"
ENV_FIRST_PHASE = "phase, env-first"
NOT_A_PHASE = "not a phase"
FAMILY = "family"
#: si#1194: a namespace bound to a nested group (`treeform.NAMESPACE_SHELVES`), placed there and nowhere else.
SHELF = "shelf in `support`"

#: What the diagram writes on a phase the catalogue carries nothing for.
EMPTY_MARKER = "no catalogue task yet"

#: What it writes on a phase that takes an environment before the verb.
ENV_FIRST_MARKER = "env-first"


# --- what the catalogue actually says ------------------------------------------------------------------


def _visible_groups(cat) -> dict[str, dict]:
    """The catalogue's groups as the page and the command line know them: `ci` and `cd` are transparent
    (si#344), so this is the tree with them folded away - `build` ... `monitor` and `support`, each
    carrying the `env_first:` its area hands it."""
    return treeform.elide_transparent(cat.groups)[0]


def _catalogue_coordinates() -> dict[str, set[str]]:
    """Every catalogue coordinate, grouped by namespace - plus an EMPTY entry for a declared group that
    has no coordinate at all.

    The empty entries are the whole point of the ticket: `deploy` and `monitor` are groups the platform
    declares and offers nothing for, and a mapping built only from the tasks would not have a key for
    them, so the page could omit them and stay green.
    """
    cat = catalogue_mod.load()
    by_namespace: dict[str, set[str]] = {group: set() for group in _visible_groups(cat)}
    for coordinate in cat.tasks:
        by_namespace.setdefault(coordinate.split(":", 1)[0], set()).add(coordinate)
    return by_namespace


def _expected_kind(namespace: str) -> str:
    """The wording the generated table must carry for one namespace, derived from the catalogue."""
    cat = catalogue_mod.load()
    if namespace in treeform.namespace_shelves(cat.groups):
        return SHELF
    if namespace not in _visible_groups(cat):
        return FAMILY
    if namespace not in PHASES:
        return NOT_A_PHASE
    return ENV_FIRST_PHASE if _visible_groups(cat)[namespace].get("env_first") else AGNOSTIC_PHASE


# --- reading the page back -----------------------------------------------------------------------------


def _text() -> str:
    """The chapter, refusing to be empty. A page that is gone raises on read; a page that is blank would
    otherwise let every parser below return nothing and every comparison hold vacuously."""
    body = CHAPTER.read_text(encoding="utf-8")
    if not body.strip():
        raise ValueError(f"{CHAPTER} is empty")
    return body


#: A table row whose first cell is a single backticked token: `| `build` | phase, agnostic | 1 |`.
_ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|(.*)\|\s*$")

def _table(heading: str, header: str) -> dict[str, list[str]]:
    """One table on the page, as `first cell -> the remaining cells`.

    Located by its HEADING and its header row rather than by "the n-th table on the page", so a table
    added above it does not silently become the thing under test. A table that is not there raises: an
    empty mapping would make every comparison over it hold vacuously.
    """
    lines = _text().split("\n")
    start = lines.index(heading)
    rows: dict[str, list[str]] = {}
    seen_header = False
    for line in lines[start:]:
        if line.startswith(header):
            seen_header = True
            continue
        if not seen_header:
            continue
        if not line.startswith("|"):
            if rows:
                break
            continue
        match = _ROW.match(line)
        if not match:
            continue
        rows[match.group(1)] = [cell.strip().strip("*") for cell in match.group(2).split("|")]
    if not rows:
        raise ValueError(f"{CHAPTER}: no table '{header}...' under '{heading}'")
    return rows


def _groups_table() -> dict[str, list[str]]:
    """The opening table: group -> [what it means, takes an environment]."""
    return _table("## The five, and the one beside them", "| group |")


def _section(namespace: str) -> list[str]:
    """The lines of one `### `<namespace>`` section, up to the next heading of any level."""
    lines = _text().split("\n")
    start = lines.index(f"### `{namespace}`")
    out: list[str] = []
    for line in lines[start + 1:]:
        if line.startswith("#"):
            break
        out.append(line)
    return out


#: A table row of the generated page: `| [`build`](#build) | phase, agnostic | 20 |`.
_NAMESPACE = re.compile(r"^\| \[`([^`]+)`\]\(#([^)]+)\) \| (.+) \| (\d+) \|$")

#: One coordinate there, with the words of the command where the catalogue places it.
_COORDINATE = re.compile(r"^- `([^`]+)`(?:, placed as `([^`]+)`)?$")


def _generated() -> tuple[dict[str, tuple[str, int]], dict[str, dict[str, str | None]]]:
    """The generated page as `namespace -> (kind, count)` and `namespace -> {coordinate: placed words or None}`."""
    kinds: dict[str, tuple[str, int]] = {}
    listed: dict[str, dict[str, str | None]] = {}
    here = ""
    for line in COORDINATES.read_text(encoding="utf-8").splitlines():
        if row := _NAMESPACE.match(line):
            assert row[1] == row[2] and row[1] not in kinds, line
            kinds[row[1]] = (row[3], int(row[4]))
        elif line.startswith("## "):
            here = line[3:].strip("`")
            listed[here] = {}
        elif line.startswith("- "):
            item = _COORDINATE.match(line)
            assert item and item[1] not in listed[here], line
            listed[here][item[1]] = item[2]
    if not kinds or not listed:
        raise ValueError(f"{COORDINATES}: no table or no section")
    return kinds, listed


def _placed_words(cat) -> dict[str, str]:
    """coordinate -> the words it is typed by, for every command the catalogue places."""
    found: dict[str, str] = {}

    def walk(node: dict, words: tuple[str, ...]) -> None:
        for name, spec in (node.get("commands") or {}).items():
            found[spec["task"]] = " ".join((*words, name))
        for name, child in (node.get("groups") or {}).items():
            walk(child, (*words, name))

    for name, node in _visible_groups(cat).items():
        walk(node, (name,))
    return found


def _diagram() -> str:
    """The mermaid block, refusing to be absent or blank."""
    match = re.search(r"^```mermaid\n(.*?)^```$", _text(), re.S | re.M)
    if match is None or not match.group(1).strip():
        raise ValueError(f"{CHAPTER}: no mermaid block")
    return match.group(1)


#: A mermaid node declaration: `deploy["deploy<br/>env-first"]`.
_NODE = re.compile(r'^\s*(\w+)\[\"(.*?)\"\]', re.M)

#: A labelled mermaid edge: `build -- "artefacts" --> test`.
_EDGE = re.compile(r'^\s*(\w+) -- "([^"]+)" --> (\w+)\s*$', re.M)


# --- the chapter exists, and is placed -----------------------------------------------------------------


def test_the_chapter_is_not_empty():
    """The one that has to fail first. Every comparison below reads this file, so a deleted or blanked
    page must be a red suite rather than a page of vacuous truths."""
    # act
    body = _text()

    # assert: a real chapter, not a stub - the sections the rest of this file parses are all here
    assert body.startswith("---\ntitle: \"The five phases\"\n")
    assert len(body.splitlines()) > 100


def test_the_chapter_comes_before_every_chapter_that_assumes_the_phases():
    """Acceptance 1: in the menu ahead of the chapters that presuppose the phases. Hextra orders by
    `weight:`, so the check is over the front matter of the whole directory rather than over one file.

    WHAT si#170 RETIRED HERE, said rather than deleted. The list used to include `manifest` and `tasks`.
    Both are in `how/` now, which the site offers BEFORE `with-what/`, so this chapter no longer comes
    ahead of them and the acceptance is smaller than it was. Keeping the comparison would have been
    worse than shrinking it: `weight:` is per-section, phases is 1 in its own section and manifest is 3
    in another, so the assertion would have gone on passing while comparing two numbers that mean
    nothing to each other. The section order itself is held in test_site_links.py, which is where the
    decision lives now."""
    # arrange
    weights = {}
    for page in sorted(CHAPTER.parent.glob("*.md")):
        if page.name == "_index.md" or page in sitepages.generated_pages():
            continue
        match = re.search(r"^weight: (\d+)$", page.read_text(encoding="utf-8"), re.M)
        assert match, f"{page} declares no weight"
        weights[page.stem] = int(match.group(1))

    # assert: every chapter in this section that leans on the phases renders after this one
    assert weights["phases"] < weights["test-levels"]
    assert weights["phases"] < weights["environments"]
    assert weights["phases"] < weights["rules"]

    # assert: and the weights are still distinct, so the order is stated rather than left to a tie-break
    assert len(set(weights.values())) == len(weights)


def test_the_chapter_is_listed_on_the_section_index():
    """A page Hugo renders and nothing links to is a page nobody reads."""
    # act
    index = INDEX.read_text(encoding="utf-8")

    # assert
    assert 'card link="phases/"' in index


def test_the_opening_table_quotes_the_catalogues_own_wording():
    """The chapter opens by saying what each group MEANS, and every word of it is already in
    `catalogue.yaml` as the `help:` a product inherits. Two sources for one string is a thing that
    drifts, so the page is compared with the file rather than proofread against it."""
    # arrange
    cat = catalogue_mod.load()

    # act
    printed = _groups_table()

    # assert: the six groups, each carrying the catalogue's own sentence
    assert set(printed) == set(_visible_groups(cat))
    for name, node in _visible_groups(cat).items():
        assert printed[name][0] == node["help"], f"'{name}' is described as {printed[name][0]!r}"

    # assert: and the environment column is the `env_first:` flag, not a remembered one
    for name, node in _visible_groups(cat).items():
        assert printed[name][-1] == ("yes" if node.get("env_first") else "no"), name


# --- the generated page, against the loaded catalogue ----------------------------------------------------


def test_the_generated_page_is_the_loaded_catalogue():
    """si#562: every namespace with its kind and count, a declared group without a task included, and every
    coordinate under its own namespace with the words the catalogue places it by."""
    # arrange
    cat = catalogue_mod.load()
    expected = _catalogue_coordinates()
    placed = _placed_words(cat)

    # act
    kinds, listed = _generated()

    # assert
    assert kinds == {name: (_expected_kind(name), len(tasks)) for name, tasks in expected.items()}
    assert listed == {name: {task: placed.get(task) for task in tasks} for name, tasks in expected.items()}
    assert f"\nTasks in the catalogue: {len(cat.tasks)}.\n" in COORDINATES.read_text(encoding="utf-8")

    # assert: and it ruled on every kind there is, on placed and on offered tasks, and on an empty group
    assert {kind for kind, _ in kinds.values()} == {AGNOSTIC_PHASE, ENV_FIRST_PHASE, NOT_A_PHASE, SHELF, FAMILY}
    assert 0 < len(placed) < len(cat.tasks) and 0 in {count for _, count in kinds.values()}


# --- the chapter points there and copies nothing ---------------------------------------------------------


@pytest.mark.parametrize("namespace", sorted(_catalogue_coordinates()))
def test_each_namespace_has_a_section_that_points_at_its_list_and_repeats_none_of_it(namespace):
    """si#562, and si#46 with it: a list or a table of coordinates in a section is the copy coming back, with
    or without a description beside it."""
    # act
    section = _section(namespace)

    # assert
    assert f"Its tasks: [`{namespace}`](../coordinates/#{namespace})." in section
    copied = [line for line in section if re.match(r"^(\||[-*]) ?`[a-z]+:[a-z0-9-]+`", line)]
    assert copied == [], f"'{namespace}' lists coordinates again; they are generated onto {COORDINATES.name}"


def test_the_chapter_prints_no_count_of_the_catalogue():
    """si#562: the table, the sentence under it and the count per section are what drifted."""
    body = _text()

    assert "In the catalogue today" not in body and "| namespace |" not in body
    assert not re.search(r"\bcoordinates: [a-z-]+ carrying a placement", body)


def test_the_page_sends_the_reader_to_the_one_place_the_sentences_live():
    """Dropping the descriptions is only honest if the page says where they went: the generated command
    reference, looked for in the part that introduces the sections and not anywhere on the page."""
    # arrange
    body = _text()
    start = body.index("## What the catalogue offers today")
    intro = body[start:body.index("### `", start)]

    # act / assert
    assert "../commands/" in intro and "help:" in intro
    assert "../coordinates/" in intro


# --- the empty rib --------------------------------------------------------------------------------


def test_the_empty_phases_are_shown_as_empty():
    """Acceptance 4. A phase that carries nothing has to SAY so, rather than leaving the reader to infer
    it from a section with no list in it.

    This read `{"deploy", "monitor"}` with a comment calling itself the reminder if the catalogue ever
    filled one. si#235 filled `deploy`, the reminder fired, and the set moved with the page - the diagram
    node, the section and the rib chapter all in one commit."""
    # arrange
    expected = _catalogue_coordinates()
    empty = {name for name in PHASES if not expected[name]}

    # assert: still the reminder, now for the one that is left
    assert empty == {"monitor"}

    # assert: and the chapter says so
    assert "`monitor` has **no catalogue tasks**" in _text()


def test_every_empty_rib_is_an_env_first_phase():
    """The surviving half of the ticket's point, and the equality it replaces is worth recording.

    This assertion used to read `empty == env_first` - the two phases with no reusable task were exactly
    the two about the shared environment - and its own docstring said it was "stated where it can stop
    being true". si#235 is when it did: `deploy` grew `deploy:up` and `deploy:down`, so the two sets are
    no longer equal and THE EQUALITY IS WITHDRAWN rather than repaired.

    What is left is the implication that was carrying the argument: an empty rib is always an env-first
    one. Reuse is worth most where the environment is shared, so a phase about the product's own material
    never sits empty - only a phase about the environment can. That is still falsifiable: fill `monitor`
    and it stays green, empty `build` and it goes red.

    What si#235 filled is the VERSION half - which version is going out, and does it exist. What it did
    not fill is the provider half, which is why si#5 is still named on the page below."""
    # arrange
    cat = catalogue_mod.load()
    expected = _catalogue_coordinates()

    # act
    empty = {name for name in PHASES if not expected[name]}
    env_first = {name for name in PHASES if _visible_groups(cat)[name].get("env_first")}

    # assert
    assert empty, "no rib is empty at all - the claim below has nothing left to describe"
    assert empty <= env_first

    # assert: and the page names the open question rather than leaving the gap unexplained
    body = _text()
    assert "https://github.com/marcozwyssig/simplon/issues/5" in body


# --- the diagram -----------------------------------------------------------------------------------


def test_the_diagram_draws_the_six_groups_and_nothing_else():
    """The picture is over the platform's groups, so a seventh box - or a missing one - is a picture of
    a different model."""
    # arrange
    expected = set(_visible_groups(catalogue_mod.load()))

    # act
    nodes = dict(_NODE.findall(_diagram()))

    # assert
    assert set(nodes) == expected


def test_the_diagram_shows_what_each_phase_hands_the_next():
    """What the ticket asked the picture for: not five boxes in a row, but the five handovers - and a
    closed loop, because monitoring that reaches nobody is a fifth phase joined to no first."""
    # act
    edges = _EDGE.findall(_diagram())

    # assert: the loop, in order, each arrow carrying what flows along it
    assert edges == [
        ("build", "artefacts", "test"),
        ("test", "a verdict", "release"),
        ("release", "a published version", "deploy"),
        ("deploy", "a running instance", "monitor"),
        ("monitor", "what it observed", "build"),
    ]


def test_the_diagram_marks_as_empty_exactly_the_phases_the_catalogue_carries_nothing_for():
    """The strongest of the four acceptances, applied to the drawing: a marker on the wrong box is the
    lie the ticket exists to prevent, and the drawing is the place a reader believes fastest."""
    # arrange
    expected = _catalogue_coordinates()

    # act
    nodes = dict(_NODE.findall(_diagram()))

    # assert
    marked = {name for name, label in nodes.items() if EMPTY_MARKER in label}
    assert marked == {name for name in PHASES if not expected[name]}

    # assert: and no filled rib is drawn as empty either
    for name, label in nodes.items():
        assert (EMPTY_MARKER in label) == (name in expected and not expected[name]), name


def test_the_diagram_marks_the_env_first_phases():
    """`deploy` and `monitor` take the environment before the verb, and the picture says which two."""
    # arrange
    cat = catalogue_mod.load()

    # act
    nodes = dict(_NODE.findall(_diagram()))

    # assert
    marked = {name for name, label in nodes.items() if ENV_FIRST_MARKER in label}
    assert marked == {name for name, node in _visible_groups(cat).items() if node.get("env_first")}


def test_the_diagram_puts_support_beside_the_loop_and_not_in_it():
    """The owner's decision, drawn. `support` is the group that supports the five, so it is outside the
    subgraph and on none of the handovers - nothing is passed ALONG it."""
    # act
    diagram = _diagram()
    inside = diagram[diagram.index("subgraph"):diagram.index("\n  end")]

    # assert: the five are in the loop, support is not
    for phase in PHASES:
        assert f'{phase}["' in inside
    assert 'support["' not in inside

    # assert: and it carries none of the five handovers
    assert not [edge for edge in _EDGE.findall(diagram) if "support" in (edge[0], edge[2])]


# --- the namespace kind in the model (si#561) ----------------------------------------------------------

#: The catalogue's command tree, which si#561 made the source of `groups:`.
GROUPS_MODEL = ROOT / "src" / "firn" / "model" / "simplon" / "catalogue" / "groups.firn"
_GROUP_HEADER = re.compile(r"^\s*(?:group )?([a-z][a-z0-9-]*) typeOf simplon\.pipeline\.CatalogueGroup \{\s*$")


def _groups_marked_phase() -> tuple[set[str], set[str]]:
    """Every CatalogueGroup groups.firn declares, and those whose OWN block says `phase = true`.

    A brace counter rather than a firn query, because firn needs docker and this is a fact about one file's
    text. A nested block's `phase` belongs to the innermost group open around it, which is what the stack is.
    """
    declared: set[str] = set()
    phases: set[str] = set()
    stack: list[tuple[str | None, int]] = []
    depth = 0
    for line in GROUPS_MODEL.read_text(encoding="utf-8").splitlines():
        code = line.split("//", 1)[0]
        header = _GROUP_HEADER.match(code)
        if header:
            declared.add(header.group(1))
        if code.strip() == "phase = true":
            open_groups = [name for name, at in stack if name is not None and at == depth]
            if not open_groups:
                raise ValueError(f"`phase = true` outside a group in {GROUPS_MODEL}: {line!r}")
            phases.add(open_groups[-1])
        for _ in range(code.count("{")):
            depth += 1
            stack.append((header.group(1) if header else None, depth))
            header = None
        for _ in range(code.count("}")):
            stack.pop()
            depth -= 1
    if not declared:
        raise ValueError(f"{GROUPS_MODEL} declares no CatalogueGroup")
    return declared, phases


def test_the_model_marks_exactly_the_five_phases_and_the_catalogue_declares_each():
    """si#561 widened the generated catalogue to `groups:` so the namespace kind is in the model, and the
    phase/not-a-phase half of it is the one thing `groups:` does not write: `phase` has no YAML key. The
    generated coordinates page reads it (si#562); this holds it to the PHASES this file spells out, and each to
    a group the loaded catalogue really has."""
    # act
    declared, phases = _groups_marked_phase()

    # assert
    assert phases == set(PHASES)
    assert phases <= set(_visible_groups(catalogue_mod.load()))
    assert "support" in declared and "support" not in phases
