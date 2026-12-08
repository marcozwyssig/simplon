"""A refused acceptance step becomes a bug ticket on the product's tracker (si#206).

WHY THE KERNEL HAS THIS AT ALL. si#205 gave a person a way to say no, one keypress, and put the no in a
run transcript that `steplog` overwrites on the next run of anything in the same tree. That is a verdict
with a lifetime of one command. What the customer's no has to become is an artefact somebody else can
find next week: the step they refused, their reason in their words, the product version it was refused
against, and the scenario it belongs to. A ticket is what this family of repositories already uses for
that, so this opens one.

MANUAL MODE ONLY, and it is a decision rather than a first slice. The obvious next move is to have the
automatic gate do the same on a red pytest-bdd run, and it is declined: one broken build becomes forty
tickets and a flaky scenario becomes a new ticket every night, which is how a tracker stops being read.
Nothing here is reachable from `test suite`; `tasks.walk` is the only caller, and it calls this after a
PERSON has said no.

THE KERNEL DOES NOT KNOW WHICH TRACKER A PRODUCT USES, and the narrow version of that is what is built.
`gh` is reached for in three other places here (`tasks.asset`, `tasks.gitops`, `githubpackages`), so
GitHub is the plausible default rather than the only answer, and `KINDS` below is the seam: one entry, a
`kind:` the manifest names, and a second tracker is a second function in that mapping and no change at
any call site. What is ALREADY general is the half that would otherwise leak product knowledge into the
kernel - the destination, the labels and the wording all arrive through the manifest's `tracker:`
section, the way `releases:` and `claude:` arrive.

WHERE THE LINE BETWEEN THE PRODUCT'S WORDING AND THE KERNEL'S EVIDENCE IS DRAWN, because it is not
obvious and it is not "all of it is the product's". The TITLE is entirely the product's, a format string
over the fields in `TITLE_FIELDS`, and there is no kernel fallback for it: a kernel-invented title is the
kernel wording a bug, which is what this ticket forbids. The PREAMBLE is the product's too, free prose
prepended to the body. The EVIDENCE BLOCK is the kernel's and is not configurable, because si#206's
second requirement is a rule about what a ticket must carry - "a ticket reading 'acceptance test failed'
is worse than none, because it looks like the work was done" - and a rule a product can word away is not
one.

THE IDENTITY, AND WHY THE LOOKUP HAS TWO LEVELS. One ticket per scenario per version, not per run, so the
identity is sha256 over exactly (product, version, address) and it is written into the body as
`marker_line`. `open_ticket` searches the tracker for that digest before creating anything.

THE SEARCH ALONE IS NOT THE WHOLE LOOKUP, and the reason is a number rather than a worry. GitHub's issue
search is an INDEX and not a read of the table, so it is not read-your-writes. Measured on 2026-09-12
against this repository: an issue created at t=0 was invisible to `gh issue list --search "<digest>
in:body" --state all` for the first four one-second polls and appeared at 5.97 s. One sample, a small
repository, and short - but not zero, and nothing bounds it upward. So `tasks.walk` keeps what was opened
in the walk state and consults that first, which is immediately consistent and costs no request; this
module's search is the level that survives a `clean`, a second checkout or a colleague's machine, where
the index has long since caught up. Neither level alone is right: the state is local and exact, the
search is global and late.

AND THE SEARCH RESULT IS VERIFIED HERE rather than trusted. GitHub's issue search tokenises, so a query
for one digest can return neighbours; `_matching` keeps only an issue whose body really contains the
marker line. A fuzzy match accepted as "already open" would be worse than a duplicate - it would file a
refusal against somebody else's bug and report success.

NOTHING IN HERE RAISES AT THE CALLER. Every failure - `gh` missing, a token without scope, a host that is
down, an answer that is not JSON, a title the product mis-spelled - comes back as a `Ticket` carrying a
`problem` and no url. That is si#206's third requirement and it is a shape rather than a promise: the
walk state is written BEFORE this module is reached (`tasks.walk.walk`), so a refusal is already durable
when the network is tried, and a run that could not open a ticket says so and can open it on the next
sitting. The opposite arrangement - a raise out of here - would end the walk after the answers were given
and before the record was written.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from simplon.manifest import context
from simplon.kernel import log, run

#: The manifest section this module reads. A product that declares none opens no tickets, and a walk with
#: a refusal in it says so by name rather than passing over it in silence - `declared` is only ever called
#: when there is something to file, so the sentence lands where it is useful.
SECTION = "tracker"

#: The one tracker this kernel implements, and the value `kind:` takes when a product leaves it out.
KIND_GITHUB = "github"

#: How long one `gh` call may take before it is a tracker that is down.
#:
#: A NUMBER RATHER THAN `None`, and it is this module's promise rather than tidiness. Everything here is
#: reached AFTER a person has answered a walk, and the whole shape is that a tracker which cannot be
#: reached costs a ticket and never an answer - but a `gh` blocked on a stalled connection is not
#: refused, it is a walk that never returns, and the record is written after this. 60 s is far above the
#: measured cost of both calls on this box (well under 2 s each, five driven walks on 2026-09-12) and far
#: below a person's patience.
TIMEOUT = 60.0

#: The line the identity travels in, and the line the lookup verifies. Visible prose rather than an HTML
#: comment, because a person reading the ticket is the other consumer of it: they should be able to see
#: why a second walk did not open a second ticket.
MARKER = "simplon-walk-id:"

#: What a product's `title:` may name. Declared rather than derived off `Refusal`'s fields, so that adding
#: a field to the evidence does not silently widen a product's template surface - and so a mis-spelling is
#: answered with the list of what exists.
TITLE_FIELDS = ("product", "version", "revision", "address", "feature", "scenario", "step",
                "step_number", "step_total")

#: What is said when the one tool this backend needs is not there. It no longer names the container
#: route, and the removal is the point: si#206 measured on 2026-09-12 that the kernel's own image
#: (si#200/si#201) carried `docker` but not `gh`, so a walk driven through that route asked its
#: questions, recorded its refusals and could file none of them - and this sentence carried that fact
#: because nothing else did. si#225 put `gh` in the image and `GH_TOKEN` across the launcher's boundary,
#: so the sentence would now be false on the very route it was written for, and a message that explains
#: a cause which no longer exists sends its reader to look in the wrong place. What is left is the case
#: that remains true anywhere: the tool is not here, the refusal is not lost, and the identity it keeps
#: is what lets a later sitting file it without asking anybody a second time.
_NO_GH = ("`gh` is not on this host's PATH, so no ticket could be opened. The refusal is in the record "
          "and keeps the identity it would be filed under, so a later sitting on a host that has `gh` "
          "files it without asking anybody again")

#: The byte the identity's three parts are joined by. NUL cannot occur in a product name, a
#: `git describe` output or a Gherkin address, so `wid` + `get` and `widget` + `` cannot produce one
#: digest. Concatenating with nothing would have been one character shorter and would make two different
#: walks share a ticket.
_JOIN = chr(0)


# --- the product's declaration --------------------------------------------------------------------------


@dataclass(frozen=True)
class Destination:
    """Where a ticket goes and how the product words it. Every field comes out of the manifest."""

    kind: str
    #: `owner/name`, or "" to let `gh` resolve the repository from the checkout's own remote. Left
    #: optional because that is what `gh` does everywhere else here, and a product whose tracker is its
    #: own repository should not have to say its name twice.
    repo: str
    labels: tuple[str, ...]
    title: str
    preamble: str


def declared() -> Destination | None:
    """The `tracker:` section, or None with the reason already said.

    None and a `log.error` rather than a raise, the shape `tasks.releasenotes.declared` uses and for the
    same reason twice over: the caller is a walk that has just collected a person's answers, so a
    traceback out of a manifest typo would throw away the sitting, and si#206 requires that a tracker
    problem never costs a refusal.
    """
    ctx = context.current()
    try:
        document = ctx.manifest_data()
    except RuntimeError as exc:
        # `manifest_data()` raises this for a manifest it cannot read or parse. Inside the try for the
        # reason the whole module is written around: this is reached after a person has answered a walk,
        # and a YAML typo answered with a traceback would take the record down with it.
        log.error(f"{exc} - so no ticket could be opened for the refusals this walk recorded")
        return None
    return _destination(document)


def _destination(document: Mapping[str, object]) -> Destination | None:
    """`declared`'s reading of the fetched document: the `tracker:` section, or None with the reason already
    said. Handed the DOCUMENT, so the refusal census walks it (si#928)."""
    where = context.current().manifest_path.name
    section, blame, _ = context.section(document, SECTION)
    if blame or not section:
        log.error(
            f"{where} has no `{SECTION}:` section, so a refused step cannot become a ticket - the "
            f"refusals are in the walk's record and nothing was filed. The section needs a `title:` (the "
            f"product's own wording for the bug) and takes `kind:` (default {KIND_GITHUB}), `repo:` "
            f"(default: the checkout's own remote), `labels:` and `preamble:`")
        return None

    kind = str(section.get("kind", "") or KIND_GITHUB).strip()
    if kind not in KINDS:
        log.error(f"{where}'s `{SECTION}: kind:` is '{kind}', which this simplon cannot reach. It "
                  f"implements: {', '.join(sorted(KINDS))}")
        return None

    title = str(section.get("title", "") or "").strip()
    if not title:
        log.error(
            f"{where}'s `{SECTION}:` section declares no `title:`, and the kernel will not word a "
            f"product's bug for it. It is a format string over "
            f"{', '.join('{' + name + '}' for name in TITLE_FIELDS)}")
        return None

    raw_labels = section.get("labels") or ()
    labels = tuple(str(label).strip() for label in raw_labels if str(label).strip()) \
        if isinstance(raw_labels, (list, tuple)) else ()
    return Destination(kind=kind, repo=str(section.get("repo", "") or "").strip(), labels=labels,
                       title=title, preamble=str(section.get("preamble", "") or "").strip())


# --- what is being filed ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Refusal:
    """One refused step, with everything a ticket has to carry, already resolved.

    A VALUE AND NOT A VIEW ONTO THE WALK, deliberately: this module reads no state file and no feature
    file, so the evidence that reaches a tracker is exactly what `tasks.walk` decided to send and can be
    seen in one place. It is also what lets the whole of this module be driven without a walk.
    """

    address: str
    feature: str
    scenario: str
    step: str
    step_number: int
    step_total: int
    #: What the person said, in their words. "" when they were asked and gave none - which the body says
    #: in those words rather than leaving a blank line that reads as "no comment was possible".
    said: str
    at: str
    by: str
    product: str
    version: str
    revision: str
    source: str
    selection: str

    @property
    def fields(self) -> dict[str, object]:
        """What a product's `title:` may interpolate. `TITLE_FIELDS` is the list, this is the values."""
        return {name: getattr(self, name) for name in TITLE_FIELDS}


@dataclass(frozen=True)
class Ticket:
    """What came of one refusal. `url` empty and `problem` set means no ticket, and the run says so."""

    address: str
    identity: str
    url: str = ""
    #: True when the ticket was already there - the idempotence property, visible in the record rather
    #: than merely true.
    existed: bool = False
    problem: str = ""


def identity(product: str, version: str, address: str) -> str:
    """The digest that makes a second ticket for one scenario at one version impossible.

    THE THREE PARTS ARE THE WHOLE RULE. `product` because a state file and a tracker can be shared;
    `version` because si#206 says one ticket per scenario per VERSION, so a refusal that survives a
    release is a new ticket and not a comment on an old one; `address` because that is the scenario, in
    allure-pytest-bdd's own spelling (si#204), so the ticket joins the machine's results on the same key
    the human verdict does.

    PER SCENARIO AND NOT PER STEP, which the walk's own shape already guarantees rather than this
    enforcing it: `stop_on_failure` on the scenario node means a scenario stops at its first refusal, so
    there is at most one refused step in it. Keying on the step as well would therefore change nothing
    today and would open a second ticket the day that flag moved.
    """
    payload = _JOIN.join((product, version, address)).encode()
    return hashlib.sha256(payload).hexdigest()


def marker_line(ident: str) -> str:
    """The line the identity is written into the ticket body as, and the line a lookup verifies."""
    return f"{MARKER} {ident}"


def title_for(destination: Destination, refusal: Refusal) -> str:
    """The product's `title:` with this refusal filled in.

    A `KeyError` naming the fields that exist when the template names one that does not. It is caught in
    `open_ticket` and turned into a `problem`, so a manifest typo costs a ticket and never a walk - but it
    raises HERE rather than returning a half-rendered string, because a title reading `{sceanrio}` is the
    kind of artefact that looks like the work was done.
    """
    try:
        return destination.title.format(**refusal.fields)
    except KeyError as exc:
        raise KeyError(f"the `{SECTION}: title:` names {exc}, which is not a field of a refused step. "
                       f"It may name: {', '.join(TITLE_FIELDS)}") from exc
    except Exception as exc:      # noqa: BLE001 - see below; the caller turns this into a `problem`
        # EVERY OTHER WAY A FORMAT STRING CAN BLOW UP, and the list is why it is caught by base class
        # rather than enumerated. `str.format` is a small language and a product's `title:` is an
        # untrusted program in it: review measured `{0}` -> IndexError, `{product.attr}` ->
        # AttributeError, `{product[bad]}` -> TypeError, `{` -> ValueError, and `{scenario:>{wide}}` ->
        # ValueError, all from the same one-line call and none of them a missing FIELD. Naming five
        # classes here would be a list to keep correct against a language nobody here owns, and the sixth
        # would escape into a walk that has already collected a person's answers.
        raise ValueError(f"the `{SECTION}: title:` is not a format string this can fill in "
                         f"({type(exc).__name__}: {exc}). It may name: "
                         f"{', '.join(TITLE_FIELDS)}") from exc


def body_for(destination: Destination, refusal: Refusal, ident: str) -> str:
    """The ticket's body: the product's preamble, then the kernel's evidence, then the identity.

    THE ORDER IS FOR THE READER RATHER THAN FOR THE PARSER. What a person opening this ticket needs
    first is the product's own sentence about what such a ticket means; what they need next is which
    scenario, which step and what was said; the marker is last because nothing but a lookup reads it.
    """
    lines: list[str] = []
    if destination.preamble:
        lines += [destination.preamble, ""]
    lines += [
        f"**{refusal.scenario}** was refused while a person walked "
        f"{refusal.product}'s acceptance scenarios.",
        "",
        f"- scenario: `{refusal.address}`",
        f"- feature: {refusal.feature}",
        f"- refused at step {refusal.step_number} of {refusal.step_total}: `{refusal.step}`",
        f"- product version: `{refusal.version or '(none could be derived)'}`"
        + (f" at revision `{refusal.revision}`" if refusal.revision else ""),
        f"- scenarios read from: `{refusal.source}`, selection: {refusal.selection}",
        f"- refused on {refusal.at} by {refusal.by} (claimed, not verified)",
        "",
        "What they said:",
        "",
    ]
    lines += ([f"> {line}" for line in refusal.said.splitlines()] if refusal.said
              else ["> no reason was given - the step was refused and the question was left unanswered"])
    lines += [
        "",
        "This ticket was opened by `simplon test walk`. Its identity is the product, the version and the "
        "scenario address, so walking the same scenario again at the same version finds this ticket "
        "instead of opening another.",
        "",
        marker_line(ident),
    ]
    return "\n".join(lines)


# --- reaching the tracker ---------------------------------------------------------------------------------


#: The words `gh` uses when it has NO credential at all, as opposed to a wrong one. MEASURED on
#: 2026-09-12 inside the kernel's own image (si#225): `gh issue list --repo ... --search ...` exits 4 and
#: says, on two lines,
#:
#:     To get started with GitHub CLI, please run:  gh auth login
#:     Alternatively, populate the GH_TOKEN environment variable with a GitHub API authentication token.
#:
#: A WRONG token says `HTTP 401: Bad credentials ... Try authenticating with: gh auth login` instead, so
#: matching on `gh auth login` would catch both and the two cases want different advice. This phrase
#: appears only when there is nothing to authenticate with.
_NO_CREDENTIAL = "To get started with GitHub CLI"

#: What is added to that complaint on the container route, and ONLY there. `gh` already names GH_TOKEN
#: itself, so nothing here repeats it; what `gh` cannot know is where it is running, and its first
#: suggestion is the one piece of advice that cannot work here. si#225 measured the shape: the launcher
#: mounts `~/.gitconfig` and nothing else of a home directory - deliberately, because forwarding a whole
#: home is how a credential reaches a place nobody looked - so a developer who ran `gh auth login` on the
#: host has a token in `~/.config/gh/hosts.yml` that does not cross, and running it again inside a
#: container that is discarded at the end of the command would not help either.
_INSIDE_HINT = (" - and `gh auth login` cannot help here: this is the container route, and the host's own "
                "gh login stays on the host. GH_TOKEN is what crosses, so export it before the run")


def _inside_the_container() -> bool:
    """Whether this kernel is the one `simplon.sh` started in its own image.

    `DELIVERY_ROUTE=inside` is the value a user never types - the launcher sets it on the way in, and
    si#201 documents it as exactly that. Reading it here is reading the launcher's own statement about
    which route this is, rather than guessing from /proc or from a missing HOME.
    """
    return os.environ.get("DELIVERY_ROUTE") == "inside"


def _said(result: run.Result) -> str:
    """What `gh` complained about, on ONE line.

    FOUND BY DRIVING A WRONG TOKEN: `gh` answers `HTTP 401: Bad credentials (...)\nTry authenticating
    with: gh auth login`, and that newline goes straight into the record, where the walk's header is a
    label column - the second line hangs outside it and reads as a line of the transcript rather than as
    part of the reason. A problem is one sentence wherever it is printed, so it is folded here rather
    than at each of the three places that print it.

    THE ONE THING ADDED TO WHAT GH SAID (si#225) is where it is saying it. Everything else here forwards
    the tool's own words, because a wrapper that rewrites them is a second source for a string.
    """
    said = " ".join((result.err or result.out).split()) or f"gh exited {result.rc}"
    return said + _INSIDE_HINT if _NO_CREDENTIAL in said and _inside_the_container() else said


def _where(destination: Destination) -> list[str]:
    """`--repo owner/name`, or nothing at all so `gh` reads the checkout's own remote."""
    return ["--repo", destination.repo] if destination.repo else []


def _declares(body: str, ident: str) -> bool:
    """Whether this issue body's own marker is `ident` - its LAST non-blank line, not a substring of it.

    A SUBSTRING SEARCH WAS WRONG AND REVIEW FOUND IT. `body_for` embeds `refusal.said` - a person's free
    text - and appends the marker last, so a refusal whose words happen to contain the line
    `simplon-walk-id: <some other digest>` (pasted, quoted, or typed on purpose) made
    `marker_line(other) in body` true for a scenario this ticket is not about. The next walk of THAT
    scenario would have found this ticket "already open" and filed nothing: the fuzzy match this function
    exists to prevent, entering through the free-text field instead of through GitHub's tokeniser. The
    marker's position is a property of `body_for`, so checking the position costs nothing and closes it.
    """
    lines = [line for line in body.splitlines() if line.strip()]
    return bool(lines) and lines[-1].strip() == marker_line(ident)


def _matching(listing: str, ident: str) -> str:
    """The url of the issue in `listing` whose body really carries this identity, or "".

    The exact match is made HERE and not left to the query. GitHub's issue search tokenises a body, so a
    query for one digest can answer with a neighbour, and an issue accepted on the strength of the search
    alone would file a customer's refusal against somebody else's bug and report success.
    """
    for issue in json.loads(listing) or []:
        if _declares(str(issue.get("body", "")), ident):
            return str(issue.get("url", ""))
    return ""


def _gh(argv: list[str], *, input_text: str | None = None) -> tuple[run.Result | None, str]:
    """Run one `gh` call. `(result, "")` when it exited, `(None, problem)` when it could not be run.

    ONE PLACE, because "nothing in here raises at the caller" is a promise about the process and not only
    about the exit code. A `gh` that hangs on a stalled connection never returns at all, and a `gh` the
    PATH lost between `shutil.which` and here raises `FileNotFoundError` - neither is an rc, and both
    would reach a walk whose answers are on disk and whose record has not been written. Since si#653 both
    come back from `run` as values, so this only reads them.
    """
    result = run.run(argv, timeout=TIMEOUT, input_text=input_text, terminal=False)
    if result.timed_out:
        return None, (f"the tracker did not answer within {TIMEOUT:.0f}s, so this refusal was not filed "
                      f"and the walk went on rather than waiting on it")
    if result.not_started:
        return None, f"`gh` could not be run ({result.not_started})"
    return result, ""


def _github_find(destination: Destination, ident: str) -> tuple[str, str]:
    """(url, problem) for an existing ticket carrying `ident`. Both empty means "none, and that is fine".

    `--state all`, because a refusal that was filed and CLOSED must not be filed again: the second ticket
    would arrive with no memory of why the first was closed, which is the duplicate this exists to
    prevent wearing a different hat.
    """
    found, problem = _gh(["gh", "issue", "list", *_where(destination), "--state", "all", "--search",
                          f"{ident} in:body", "--limit", "50", "--json", "number,url,body"])
    if found is None:
        return "", f"the tracker could not be searched for an existing ticket ({problem})"
    if not found.ok:
        return "", f"the tracker could not be searched for an existing ticket ({_said(found)})"
    try:
        return _matching(found.out, ident), ""
    except (ValueError, AttributeError, TypeError) as exc:
        # All three, because `gh` answering with something other than a list of objects arrives as a
        # different exception depending on WHAT it answered with: not JSON at all is a ValueError, a list
        # of strings an AttributeError, and a bare number a TypeError out of the `for`. One sentence
        # covers all three, and none of them may reach a walk.
        return "", f"the tracker's answer could not be read as a list of issues ({exc})"


def _github_create(destination: Destination, title: str, body: str) -> tuple[str, str]:
    """(url, problem) for a newly opened ticket.

    `--body-file -` rather than `--body`: a body carrying a person's own words, a data table and a
    docstring has no business on an argv, where the length limit is the host's and the quoting is the
    shell's.
    """
    labels = [flag for label in destination.labels for flag in ("--label", label)]
    made, problem = _gh(["gh", "issue", "create", *_where(destination), "--title", title,
                         "--body-file", "-", *labels], input_text=body)
    if made is None:
        return "", f"the ticket could not be created ({problem})"
    if not made.ok:
        return "", f"the ticket could not be created ({_said(made)})"
    url = made.out.strip().splitlines()[-1].strip() if made.out.strip() else ""
    # A SUCCESS WITH NO URL IS NOT A SUCCESS, and without this it was the one hole in "either a url or a
    # sentence": the ticket would carry neither, the record would print `NO TICKET: ` with nothing after
    # the colon, and the walk state would record no ticket for a ticket that may well exist.
    return (url, "") if url else ("", "the tracker reported success and printed no ticket url, so this "
                                  "refusal may or may not have been filed - look before walking again")


def open_ticket(destination: Destination, refusal: Refusal) -> Ticket:
    """Find or open the one ticket for this refusal, and never raise.

    LOOK UP, THEN CREATE, AND A FAILED LOOKUP IS NOT AN EMPTY ONE. A search that errored returns here
    without creating anything: treating "I could not ask" as "there is none" is precisely how a broken
    token opens a duplicate on every run, which is the failure mode si#206's idempotence requirement is
    about. The cost is that a tracker which is down files nothing; that is the right side to fail on,
    because the refusal itself is already in the walk state before this is reached.
    """
    ident = identity(refusal.product, refusal.version, refusal.address)
    if shutil.which("gh") is None:
        return Ticket(refusal.address, ident, problem=_NO_GH)
    try:
        title = title_for(destination, refusal)
    except (KeyError, ValueError) as exc:
        return Ticket(refusal.address, ident, problem=str(exc.args[0]))

    find, create = KINDS[destination.kind]
    url, problem = find(destination, ident)
    if problem:
        return Ticket(refusal.address, ident, problem=problem)
    if url:
        return Ticket(refusal.address, ident, url=url, existed=True)

    url, problem = create(destination, title, body_for(destination, refusal, ident))
    return Ticket(refusal.address, ident, url=url, problem=problem)


#: kind -> the pair of functions that reach it: (find an issue carrying this identity, open one).
#:
#: THE SEAM, and it is a real dispatch rather than a comment saying so. Review caught the first version
#: overclaiming: it was a tuple of one string, `open_ticket` called `_github_find` and `_github_create`
#: by name, and the comment said "a second tracker is an entry here; nothing above it changes" - which
#: was false, because adding one would also have meant editing `open_ticket`. A dict of one costs four
#: lines and makes the sentence true. It stays a dict of ONE deliberately: si#206 says to build the
#: narrow version with the seam named where the general one is more than the ticket can carry, and a
#: plugin protocol for a population of one is the abstraction this repository removes.
#:
#: Below the two functions and below `open_ticket`, because it names them; `declared()` reads only its
#: keys and runs long after import.
KINDS: dict[str, tuple[Callable[[Destination, str], tuple[str, str]],
                       Callable[[Destination, str, str], tuple[str, str]]]] = {
    KIND_GITHUB: (_github_find, _github_create),
}
