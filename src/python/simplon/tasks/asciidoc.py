"""`test:asciidoc` - every AsciiDoc document converts without a message, and each message is named (si#1440).

Asciidoctor converts a broken document all the same: it drops the cell, prints a line and ends 0. So the kernel asks it
for its messages, through a script of its own in the image `build:documents` renders in (si#1499), and gives the verdict itself. The script
converts each document whole, because what is wrong with a link or a diagram is only found then. The container has no
network, sees the product read-only and writes in its own /tmp, which ends with it.

WHICH FILES ARE DOCUMENTS. `documents` names them, files or patterns below the product root; without it the manifest's
`documents: files:` are it, and without that section every `.adoc` file. A file that another one of
them includes whole is a part of that one and is not judged a second time by itself, where its links and headings would be
wrong for a reason that is none. A file of which another one takes only a piece (`tag=`, `lines=`), or which it shows in a
listing or a cell that is not of the style `a`, was not read whole there, so it is judged by itself. One that cannot stand alone is then left out of `documents`;
the run says so. A pattern without a file is red, so a renamed directory is not a green run.

A LINK IS DEAD when neither Asciidoctor nor the converted document has its id: Asciidoctor learns an anchor in a cell, a list
item or a title only while it converts, which may be after the link. It names no line for a dead link ("possible invalid
reference: x", at level INFO, so the CLI hides it). The script notes which block was being converted, and the line is the
one from that block on that holds the link.

NOTHING OF A DOCUMENT IS QUOTED BUT NAMES. A document may hold a text that has no place in a public log. Asciidoctor's own
messages name a file, an id, an attribute or a style; the few that go on with a line of the document are cut before it. A
diagram program quotes the source it refuses, so of a diagram that does not render only the place is said, and which
program is missing if that is why; `test:plantuml` says more. Anything else the container prints is not shown.

WHAT THIS CANNOT FIND: stray `|` that fill whole rows (a valid table with other cells), an `image::` of a file that is not
there, a link into another document, an attribute nobody defined, an include of a URL (it becomes a link), an `ifdef` that never closes, and whatever
stands in a branch an `ifdef` switches off: it is checked for the `attributes` given and no other. Measured on Asciidoctor
2.0.23, the one docToolchain 3.5.0 brings.
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import typer

from simplon.adapters import docker, pins
from simplon.kernel import log
from simplon.manifest import context, outputs
from simplon.manifest import documents as section
from simplon.tasks import toolchain

COORDINATE = "test:asciidoc"
IMAGE = pins.image("documents")
#: Seconds the container may run when the command names no `timeout`; the pull of a missing image counts.
TIMEOUT = 300
#: From which severity a message is red, lowest first.
LEVELS = ("info", "warning", "error")
#: What a document whose name matches is looked for by, when the command names none.
DOCUMENTS = ("**/*.adoc",)
_WORKDIR = "/workspace"
#: The longest message printed. An id has no bound of its own.
_LONGEST = 200

#: Reads `{root, documents, diagrams}` from its argument and prints one JSON object on what was its stdout. Everything any
#: tool prints goes to stderr.
SCRIPT = r"""
require 'json'
require 'logger'
require 'set'
require 'tmpdir'
require 'cgi'
REPORT = $stdout.dup
$stdout.reopen($stderr)
def report(value)
  REPORT.puts(JSON.generate(value))
  REPORT.flush
  exit!(0)
end
begin
  require 'asciidoctor'
rescue LoadError
  report('fault' => 'the image holds no Asciidoctor for Ruby (`require "asciidoctor"` fails)')
end
ASKED = JSON.parse(File.read(ARGV[0], encoding: 'UTF-8'))
ROOT = ASKED['root']
renders = false
if ASKED['diagrams']
  begin
    require 'asciidoctor-diagram'
    renders = true
  rescue LoadError
    renders = false
  end
end

class Messages < Logger
  attr_reader :found
  attr_accessor :block
  def initialize
    super(nil)
    self.level = DEBUG
    @found = []
  end
  def add(severity, message = nil, progname = nil)
    message = block_given? ? yield : progname if message.nil?
    at = message.is_a?(Hash) ? message[:source_location] : nil
    text = message.is_a?(Hash) ? message[:text] : message
    entry = { 'severity' => severity || UNKNOWN, 'text' => text.to_s }
    if at
      entry.update('file' => (at.file || at.path).to_s, 'line' => at.lineno)
    elsif (held = self.class.place(@block))
      entry.update('file' => (held.file || held.path).to_s, 'line' => held.lineno, 'near' => true)
    end
    @found << entry
    true
  end
  def self.place(node)
    while node
      at = node.respond_to?(:source_location) ? node.source_location : nil
      return at if at
      node = node.respond_to?(:parent) && !node.parent.equal?(node) ? node.parent : nil
    end
  end
end

module Placed
  def sub_macros(text)
    logger, before = Asciidoctor::LoggerManager.logger, nil
    before, logger.block = logger.block, self
    super
  ensure
    logger.block = before
  end
end
[Asciidoctor::AbstractNode, Asciidoctor::AbstractBlock, Asciidoctor::Block, Asciidoctor::Section, Asciidoctor::ListItem,
 Asciidoctor::Table::Cell].each { |type| type.prepend(Placed) if type.include?(Asciidoctor::Substitutors) && type.instance_method(:sub_macros).owner != Placed }

# Which included file was read as AsciiDoc and whole. A line stays one String object from the include to the block it ends
# up in, so a file every line of which stands in a verbatim block was only shown.
Taken = Struct.new(:file, :piece, :lines)
TAKEN = []
READ = Set.new.compare_by_identity
SHOWN = Set.new.compare_by_identity
module Included
  def push_include(data, file = nil, path = nil, lineno = 1, attributes = {})
    if file
      whole = File.expand_path(file.to_s)
      unless whole.start_with?(ROOT + '/')
        logger.error(message_with_context("include leads out of the product root: #{whole}", source_location: cursor_at_prev_line))
      end
      before = @lines
    end
    super
  ensure
    if file
      piece = %w(tag tags lines).any? { |name| attributes.key?(name) }
      TAKEN << Taken.new(whole, piece, @lines.equal?(before) ? [] : @lines.dup)
    end
  end
  def process_line(line)
    READ << line
    super
  end
end
Asciidoctor::PreprocessorReader.prepend(Included)
module Indented
  def adjust_indentation!(lines, *rest)
    SHOWN.merge(lines)
    super
  end
end
Asciidoctor::Parser.singleton_class.prepend(Indented)

NO_CONTENT = /\A\s*\z|\A\\?(?:include|ifdef|ifndef|ifeval|endif)::|\A:leveloffset:|\A\/\/(?!\/)/     # a table drops its comments
def only_shown(document)
  texts = []
  document.find_by(traverse_documents: true) { |block| %i(listing literal pass stem verse).include?(block.context) }.each do |block|
    SHOWN.merge(block.lines)
    texts << block.source if block.document.nested?       # a cell's text is joined and cut anew
  end
  # a cell of any style but `a` reads what stands in it as text, or as one paragraph
  document.find_by(traverse_documents: true) { |block| block.context == :table_cell && block.style != :asciidoc }.each do |cell|
    texts << cell.lines.join("\n")
  end
  TAKEN.select do |taken|
    lines = taken.lines.select { |line| READ.include?(line) && line !~ NO_CONTENT }
    next false if lines.empty?
    lines.all? { |line| SHOWN.include?(line) } || texts.any? do |text|
      there = text.lines.map(&:strip).to_set
      lines.all? { |line| there.include?(line.strip) }
    end
  end
end

# `name` is an anchor on `<a>` alone: the head's `<meta name="description">` is none
IDS = /<(?:[A-Za-z][^<>]*?\s(?:xml:)?id|a\s(?:[^<>]*?\s)?name)="([^"]*)"/
DEAD = 'possible invalid reference: '
given = ASKED['attributes'].to_h { |each| each.partition('=').values_at(0, 2) }
Dir.mktmpdir do |base|
  documents = ASKED['documents'].each_with_index.map do |name, number|
    messages = Asciidoctor::LoggerManager.logger = Messages.new
    [TAKEN, READ, SHOWN].each(&:clear)
    stopped, shown = nil, []
    begin
      # as deep as the document is, so that a `../images` of its own stays in here too
      out = File.join(base, number.to_s, File.dirname(name))
      FileUtils.mkdir_p(out)
      attributes = given.merge('imagesoutdir' => out, 'diagram-cachedir' => File.join(base, number.to_s, '.cache'))
      document = Asciidoctor.load_file(File.join(ROOT, name), safe: :unsafe, sourcemap: true, standalone: true, attributes: attributes)
      shown = only_shown(document)
      # some anchors are found only while converting, after the link was looked at
      ids = document.convert.to_s.gsub(/<!--.*?-->/m, '').scan(IDS).to_set { |found| CGI.unescapeHTML(found[0]) }
      messages.found.reject! { |each| each['text'].start_with?(DEAD) && ids.include?(each['text'].delete_prefix(DEAD)) }
    rescue StandardError, NotImplementedError, SystemStackError => e
      stopped = e.class.name
    end
    FileUtils.rm_rf(File.join(base, number.to_s))
    whole = TAKEN.reject { |taken| taken.piece || shown.any? { |each| each.equal?(taken) } }
    { 'document' => name, 'messages' => messages.found, 'includes' => TAKEN.map(&:file).uniq, 'whole' => whole.map(&:file).uniq,
      'stopped' => stopped }
  end
  report('version' => Asciidoctor::VERSION, 'renders' => renders, 'documents' => documents)
end
"""

#: Ruby's `Logger` severities.
_DEBUG, _INFO, _WARN, _ERROR = 0, 1, 2, 3
_SEVERITY = {"info": _INFO, "warning": _WARN, "error": _ERROR}
_DEAD_LINK = "possible invalid reference: "
_DIAGRAM = "Failed to generate image: "
_NO_PROGRAM = "Could not find the "
_READ_ONLY = "Read-only file system"
#: Where a message of Asciidoctor's goes on with a line of the document.
_QUOTES = re.compile(r"^(malformed preprocessor directive - [\w ]+|detected unterminated preprocessor conditional directive"
                     r"|found deprecated footnoteref macro|unresolved passthrough detected|expected substitution value for"
                     r" custom inline macro to be of type Inline):.*", re.S)
#: The attributes of an include that was dropped.
_DROPPED = re.compile(r"^((?:optional )?include dropped .*?include::[^\[]*)\[.*", re.S)
_CONDITION = re.compile(r"(?:ifdef|ifndef|ifeval|endif)::")
_UNKNOWN_STYLE = "unknown style for "
#: An include its author marked as one that may be missing (`opts=optional`).
_OPTIONAL = "optional include dropped"


@dataclass(frozen=True)
class Message:
    """One message of Asciidoctor's. `line` is 0 where it names none."""
    file: str
    line: int
    severity: int
    text: str

    def __str__(self) -> str:
        word = {_INFO: "info", _WARN: "warning"}.get(self.severity, "error")
        return f"{self.file}{f':{self.line}' if self.line else ''}: {word}: {self.text}"


def chosen(root: Path, documents: Sequence[str]) -> tuple[list[str], list[str]]:
    """The files `documents` name below `root`, sorted, and the entries that name none. A pattern does not enter a hidden
    directory or the output root; a ValueError names an entry that leads out of the root."""
    skipped = outputs.root()
    found: set[str] = set()
    empty: list[str] = []
    for each in documents:
        parts = Path(each).parts
        if not parts or Path(each).is_absolute() or ".." in parts:
            raise ValueError(f"`{each}` is no path or pattern below the product root")
        pattern = any(mark in each for mark in "*?[")
        files = [path for path in (root.glob(each) if pattern else [root / each])
                 if path.is_file() and path.resolve().is_relative_to(root.resolve())
                 and not (pattern and (path.is_relative_to(skipped)
                                       or any(part.startswith(".") for part in path.relative_to(root).parts)))]
        if not files:
            empty.append(each)
        found.update(path.relative_to(root).as_posix() for path in files)
    return sorted(found), empty


def entries(includes: dict[str, set[str]]) -> list[str]:
    """The documents that no other one includes. Of documents that only include each other the first is one, so that
    none is left out unsaid."""
    inside = {part for document, parts in includes.items() for part in parts if part != document}
    kept = [document for document in includes if document not in inside]
    covered: set[str] = set()

    def cover(document: str) -> None:
        if document not in covered:
            covered.add(document)
            for part in includes.get(document, ()):
                cover(part)

    for document in kept:
        cover(document)
    for document in includes:
        if document not in covered:
            kept.append(document)
            cover(document)
    return sorted(kept)


def _below(file: str, document: str) -> str:
    """`file`, as the container names it, relative to the product root."""
    if not file or file == "<stdin>":
        return document
    if file.startswith(f"{_WORKDIR}/"):
        return file.removeprefix(f"{_WORKDIR}/")
    return file if file.startswith("/") else (Path(document).parent / file).as_posix()


def _links(path: Path, target: str) -> tuple[list[str], list[int]]:
    """The lines of `path`, and the numbers of those that link to `target`."""
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").rstrip().split("\n")
    except OSError:
        return [], []
    link = re.compile(rf"(<<#?|xref:#?|#){re.escape(target)}(?![\w-])")
    return lines, [number for number, line in enumerate(lines, 1) if link.search(line)]


def _place_of_link(root: Path, file: str, start: int, target: str, parts: Sequence[str], nth: int) -> tuple[str, int]:
    """File and line of the `nth` link to `target` in the block at `file`:`start`; the block's own where none is found.

    A block of one line that ends an included file stands, to Asciidoctor, at the line of the include. So there the
    link is looked for in the last line of the `parts`. One before an `endif` stands at the line of that."""
    lines, linked = _links(root / file, target)
    if 0 < start <= len(lines) and lines[start - 1].startswith("include::"):
        ends = [(part, len(there)) for part in parts for there, held in [_links(root / part, target)]
                if held and held[-1] == len(there)]
        return ends[min(nth, len(ends) - 1)] if ends else (file, start)
    while 1 < start <= len(lines) and _CONDITION.match(lines[start - 1]):
        start -= 1
    linked = [number for number in linked if number >= start]
    return file, linked[min(nth, len(linked) - 1)] if linked else start


def read_messages(found: list[dict], document: str, root: Path,
                  parts: Sequence[str] = ()) -> tuple[list[Message], list[Message]]:
    """What Asciidoctor said of `document` and the `parts` it includes from INFO on, and the blocks whose style it does
    not know."""
    dead: Counter[tuple[str, int, str]] = Counter()
    said: list[Message] = []
    unknown: list[Message] = []
    for each in found:
        severity, text = int(each["severity"]), str(each["text"]).strip()
        file, line = _below(str(each.get("file", "")), document), int(each.get("line") or 0)
        if severity <= _DEBUG:
            if text.startswith(_UNKNOWN_STYLE):
                unknown.append(Message(file, line, severity, text))
            continue
        if text.startswith(_DEAD_LINK):
            target = text.removeprefix(_DEAD_LINK)
            dead[block := (file, line, target)] += 1
            file, line = _place_of_link(root, file, line, target, parts, dead[block] - 1)
            text = f"nothing here has the id a link names: {target}"
        elif text.startswith(_DIAGRAM):
            why = text.removeprefix(_DIAGRAM)
            text = ("the diagram is not rendered: " + why.split(";")[0].splitlines()[0] if why.startswith(_NO_PROGRAM)
                    else "the diagram is written into the product or beside the output, by its target, and this run writes nothing there"
                    if why.startswith(_READ_ONLY) else "the diagram does not render")
        text = _DROPPED.sub(r"\1[]", _QUOTES.sub(r"\1", text))
        text = (text.splitlines() or [""])[0].replace(f"{_WORKDIR}/", "")
        message = Message(file, line, severity, text if len(text) <= _LONGEST else text[:_LONGEST] + "...")
        if message not in said:
            said.append(message)
    return said, unknown


def check(ctx: typer.Context, documents: list[str] | None = None, level: str = LEVELS[0],
          diagrams: bool = True, attributes: list[str] | None = None, timeout: int = TIMEOUT) -> int:
    """Convert every document and name each message of Asciidoctor's.

    0 only when there is a document and no message reaches `level`. No document, an entry of `documents` that names no
    file, a container that did not start or did not report and one past its `timeout` are each red, and say which it is."""
    where = ctx.command_path or COORDINATE
    if timeout <= 0:
        log.error(f"{where}: `timeout: {timeout}` is no limit, and a run without one has no verdict; give `timeout:` "
                  f"in seconds, greater than 0, or leave it out for {TIMEOUT}")
        return 1
    if level not in LEVELS:
        log.error(f"{where}: `level: {level}` is none of {', '.join(LEVELS)}: the severity from which a message is red")
        return 1
    root = context.current().root
    for key, value, form in (("documents", documents, '["docs/**/*.adoc"]'),
                             ("attributes", attributes, '["draft", "partsdir=../parts"]')):
        if value is not None and not (isinstance(value, (list, tuple)) and all(isinstance(each, str) for each in value)):
            log.error(f"{where}: `{key}:` is a list of texts, such as `{key}: {form}`, and this is {value!r}")
            return 1
    try:
        named = section.declared(context.current().manifest_data())
    except ValueError as refused:
        log.error(f"{where}: {refused}")
        return 1
    asked = list(documents or (named.paths() if named else DOCUMENTS))
    try:
        files, empty = chosen(root, asked)
    except ValueError as refused:
        log.error(f"{where}: `documents:`: {refused}")
        return 1
    if empty:
        log.error(f"{where}: no document found for {', '.join(empty)} below {root}, so nothing was checked there. Hidden "
                  "directories and the output directory are not looked into")
        return 1
    settings = list(attributes or [])
    if unnamed := [each for each in settings if not each.partition("=")[0].strip("!@ ")]:
        log.error(f"{where}: `attributes: {unnamed}` names no attribute: give `<name>`, `<name>=<value>` or `<name>!`, as "
                  "Asciidoctor's `-a` takes them")
        return 1
    if fault := docker.ownership_fault([outputs.root()], root):
        log.error(fault)
        return 1
    outputs.root().mkdir(parents=True, exist_ok=True)
    # A file, because the names of many documents do not fit on a command line. Its name is random and not the pid's: two
    # runs on one tree, each in a container of its own, can have the same pid.
    handle, name = tempfile.mkstemp(prefix="asciidoc-", suffix=".json", dir=outputs.root())
    asked_for = Path(name)
    try:
        with open(handle, "w", encoding="utf-8") as listed:
            json.dump({"root": _WORKDIR, "documents": files, "diagrams": diagrams, "attributes": settings}, listed)
        got = toolchain.invocation(
            where, image=IMAGE, workdir=_WORKDIR, caches=None, network="none", cwd=None, extra=[], env=None,
            launcher_env=False, entrypoint="asciidoctor-ruby", readonly=True,
            argv=["-e", SCRIPT, outputs.in_container(_WORKDIR, asked_for.name)])
        if got is None:
            return 1
        result = docker.run_container(*got, capture=True, timeout=timeout, shown=lambda _: "")
    finally:
        asked_for.unlink(missing_ok=True)
    if result.timed_out:
        log.error(f"{where}: Asciidoctor did not finish within {timeout} s and was stopped; the run has no verdict. "
                  "Find what hangs, or raise `timeout:`")
        return 1
    try:
        report = json.loads(result.out)
    except ValueError:
        report = None
    if result.rc != 0 or not isinstance(report, dict):
        if docker.image_not_loaded(result):
            print(result.err.strip(), file=sys.stderr)          # docker's words: no document was read
            log.error(f"{where}: the image {IMAGE} is not on this machine and could not be fetched, so nothing was checked; "
                      "docker says above why. Check the network")
        elif result.rc == 125:
            print(result.err.strip(), file=sys.stderr)
            log.error(f"{where}: docker did not start the container, and says above why; nothing was checked")
        elif result.rc in (126, 127):
            print(result.err.strip(), file=sys.stderr)          # docker's words: no document was read
            log.error(f"{where}: the container did not start Ruby (rc {result.rc}), so nothing was checked")
        else:
            log.error(f"{where}: the container ended with rc {result.rc} and without a report, so there is no verdict. "
                      "What it printed may quote a document and is not shown")
        return 1
    if "fault" in report:
        log.error(f"{where}: {report['fault']}")
        return 1
    return verdict(where, report, root, level, diagrams)


def verdict(where: str, report: dict, root: Path, level: str, diagrams: bool) -> int:
    """Print what the `report` holds and rule on it."""
    by_name = {each["document"]: each for each in report["documents"]}
    kept = entries({name: {_below(file, name) for file in each["whole"]} & by_name.keys()
                    for name, each in by_name.items()})
    takers = {_below(file, name): name for name, each in by_name.items() for file in each["includes"]}
    red = passed = 0
    unknown: list[Message] = []
    seen: set[Message] = set()
    alone: dict[str, str] = {}
    for name in kept:
        each = by_name[name]
        said, styles = read_messages(each["messages"], name, root, [_below(file, name) for file in each["includes"]])
        unknown += styles
        if each["stopped"]:
            said.append(Message(name, 0, _ERROR, f"Asciidoctor stopped with {each['stopped']} and converted nothing"))
        for message in said:
            if message in seen:                     # a part of two documents
                continue
            seen.add(message)
            print(message, file=sys.stderr)
            if message.severity >= _SEVERITY[level] and not message.text.startswith(_OPTIONAL):
                red += 1
                if name in takers:
                    alone[name] = takers[name]
            else:
                passed += 1
    for name, taker in alone.items():
        print(f"{where}: {taker} takes only a piece of {name} or shows it as text, so {name} was checked as a document of "
              "its own. If it is none, name the documents in `documents:` and leave it out", file=sys.stderr)
    unknown = list(dict.fromkeys(unknown))
    for message in unknown:
        print(f"{message.file}:{message.line}: {message.text}, so it is shown as text", file=sys.stderr)
    parts = len(by_name) - len(kept)
    what = f"{len(kept)} document(s)" + (f" and {parts} file(s) they include" if parts else "")
    if unknown and diagrams and not report["renders"]:
        log.error(f"{where}: the image holds no asciidoctor-diagram, so whether the {len(unknown)} block(s) named above are "
                  "diagrams that render cannot be told")
        return 1
    if red:
        log.error(f"{where}: {red} message(s) from {level} on in {what}; each is named above")
        return 1
    print(f"{where}: {what} converted" + (f"; {passed} message(s) above are not red here" if passed else "")
          + ("" if diagrams else "; diagrams were not rendered"))
    return 0
