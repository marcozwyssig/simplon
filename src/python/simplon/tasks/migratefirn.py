"""`support manifest migrate` for a product whose manifest is a firn model (si#1422): its words, changed in the model's own
files, and the names of the catalogue's commands that moved with it.

PROVED BEFORE ANYTHING IS WRITTEN, by two starts of firn:

1. The model as it is gives a manifest, with the metamodel and the template of the last release that had the old words
   (`modelwords.kernel_before`: with today's and the old names, where the model is in the new words already).
2. That manifest goes through the pass a hand-written YAML goes through (`migratewords.swap`).
3. The rewritten model gives a manifest, with the metamodel and the template of this kernel.
4. The two say the same, in the same order. If they do not, nothing is written, and the first difference is named.

So the text rewriting (`manifest.modelwords.swap`) need not be trusted, and no line of the model has to be read to know
that it still says the same.

WHAT IT DOES NOT CHANGE IT NAMES: `leftovers` lists the places in the product's own firn files and Python that say a word
which is gone or, worse, means the other thing now. They are guesses by name, and a person decides.
"""
from __future__ import annotations

import io
import itertools
import json
import os
import re
import tokenize
from collections.abc import Iterator, Mapping
from itertools import zip_longest
from pathlib import Path

import yaml

from simplon.adapters import modelstart
from simplon.kernel import log
from simplon.manifest import context, modelfiles, modelwords, treeform, yamlkeys, yamlwords
from simplon.tasks import migratewords

#: Directories that hold no source of the product: what is built, fetched, or a tool's own.
_NOT_SOURCE = {"build", "dist", "node_modules", "target", "out"}

_GONE = "|".join([*modelwords.CLASSES, "CommandDecl"])
#: `Task` and `Command` of `simplon.pipeline` are there before and after, over other instances, so a selector that names
#: one answers and is wrong. In a template both are words of its text too, so there they count where a type stands.
_IN_FIRN = re.compile(rf"\b(?:{_GONE})\b|\bsimplon\.pipeline\.(?:Task|Command)\b|"
                      r"(?:\btypeOf\s+|\bextends[\s:]+|\brange\s*=\s*|`)(?:Task|Command)\b")
_IN_PYTHON = re.compile(rf"\bsimplon\.model\.(?:task|command)\b|\bsimplon\.model import .*\b(?:task|command)\b|\b(?:{_GONE})\b")
#: The catalogue's commands that moved: by coordinate, by the name in its model, and by the module of its class.
_MOVED = re.compile(rf"\b(?:{'|'.join([*yamlwords.COORDINATES, *modelwords.NAMES])})\b")
#: Python that reads a key which changed its meaning, in a file that reads a manifest. It gets no error from it: `tasks` and
#: `commands` are both there, and each is the other list now.
_KEY_IN_PYTHON = re.compile(r"""\[\s*["'](?:tasks|commands|task)["']\s*\]|\.(?:get|pop|setdefault)\(\s*["'](?:tasks|commands|task)["']"""
                            r"""|["'](?:tasks|commands|task)["']\s+(?:not\s+)?in\b""")
#: Or one that says the manifest's own file name.
_READS_YAML = re.compile(r"\bmanifest_data\b|\bsafe_load\b|\byaml\.(?:full_|unsafe_)?load\b")
#: Another manifest than the one migrated, by its text: one with `{{...}}` in it, for new products, does not parse.
_A_MANIFEST = re.compile(r"^product:", re.MULTILINE)
_SAYS_ITS_WORDS = re.compile(rf"^{yamlwords.KEY}:", re.MULTILINE)
KEYS_NOW = (f"In these files `{yamlwords.BODIES}` and `{yamlwords.MEMBERS}` are keys of a manifest: at the top level the bodies are now "
            f"under `{yamlwords.BODIES}`, what a group holds is under `{yamlwords.MEMBERS}`, and a task names its body with "
            f"`{yamlwords.RUNS}`. Where they are read, the old key gives "
            "nothing or the other list, without an error")


def _sources(root: Path) -> Iterator[Path]:
    for folder, inner, names in os.walk(root):
        inner[:] = sorted(name for name in inner if name not in _NOT_SOURCE and not name.startswith("."))
        yield from (path for name in sorted(names) if (path := Path(folder) / name).is_file())   # a link may lead nowhere


def _python(text: str) -> tuple[str, str]:
    """A Python file, line for line, without its comments and docstrings, and without any string beside: a class is said
    in the code, a key and a coordinate in a string of it. The text itself, twice, where it does not parse."""
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError):
        return text, text
    lines = text.split("\n")      # not `splitlines`, which ends a line at a form feed too
    starts = [0, *itertools.accumulate(len(line) + 1 for line in lines)]
    strings, prose, line_begins = [], [], True
    for token in tokens:
        place = (starts[token.start[0] - 1] + token.start[1], starts[token.end[0] - 1] + token.end[1]) \
            if token.start[0] <= len(lines) else (len(text), len(text))
        if token.type == tokenize.COMMENT or (token.type == tokenize.STRING and line_begins):
            prose.append(place)
        elif token.type == tokenize.STRING:
            strings.append(place)
        if token.type not in (tokenize.COMMENT, tokenize.NL):
            line_begins = token.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)

    def without(places: list[tuple[int, int]]) -> str:
        out, at = [], 0
        for start, end in sorted(places):
            out += [text[at:start], "\n" * text.count("\n", start, end)]
            at = end
        return "".join([*out, text[at:]])
    return without(prose), without(prose + strings)


def _shown(path: str, text: str, *wanted: tuple[re.Pattern[str], str]) -> list[str]:
    """The line for a file whose `text`, read as each pattern's own form of it, says one of the words."""
    lines = text.split("\n")
    numbers = sorted({number for pattern, form in wanted for number, line in enumerate(form.split("\n")) if pattern.search(line)})
    places = [(number + 1, lines[number].strip()) for number in numbers]
    return [f"{path}: {len(places)} line(s), the first is {places[0][0]}: {places[0][1]}"] if places else []


def leftovers(root: Path, manifest: str = "") -> tuple[list[str], list[str], list[str]]:
    """What below `root`, outside the delivery model, has to be looked at by hand: the files that say a name which
    changed, the Python that reads a key which did (`KEYS_NOW`), and the manifests beside `manifest`, the path below `root`
    of the one that was migrated, which do not say their words. One line for each file, with how many of its lines
    and the first of them: one for each place would be more than anybody reads."""
    names: list[str] = []
    keys: list[str] = []
    others: list[str] = []
    own = re.compile(rf"(?<![\w-]){re.escape(Path(manifest).name)}\b") if manifest else None
    for path in _sources(root):
        shown = path.relative_to(root).as_posix()
        if re.search(r"\.ya?ml\b", path.name) and shown != manifest:
            text = path.read_text(encoding="utf-8", errors="replace")
            if _A_MANIFEST.search(text) and not _SAYS_ITS_WORDS.search(text):
                others.append(shown)
            continue
        if path.suffix not in (".firn", ".firnt", ".py") or shown.startswith(f"{modelfiles.PROJECT_DIR}/"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".py":
            spoken, code = _python(text)
            names += _shown(shown, text, (_IN_PYTHON, code), (_MOVED, spoken))
            if _READS_YAML.search(code) or (own and own.search(spoken)):
                keys += _shown(shown, text, (_KEY_IN_PYTHON, spoken))
        elif "simplon" in text:
            code = modelwords.code(text) if path.suffix == ".firn" else re.sub(r"(?m)^[ \t]*//.*", "", text)
            names += _shown(shown, text, (_IN_FIRN, code), (_MOVED, code))
    return names, keys, others


def say_leftovers(root: Path, manifest: str = "") -> None:
    names, keys, others = leftovers(root, manifest)
    for place in others:
        log.warn(f"look at by hand, another manifest that does not say its words (`{yamlwords.KEY}:`): {place}. "
                 f"`{treeform.MIGRATE_COMMAND} {place}` migrates it if it parses; in a template for one, change it by hand")
    for place in names:
        log.warn(f"look at by hand, it says words that si#1422 changed: {place}")
    for place in keys:
        log.warn(f"look at by hand, it reads the keys `{yamlwords.OLD_BODIES}` or `{yamlwords.BODIES}` of a manifest: {place}")
    if keys:
        log.warn(KEYS_NOW)


def _said(manifest: str) -> list[str]:
    """What a manifest says, one line for each value, with the order and the type of everything in it. Not its text: a
    later template may write the same with another comment or break."""
    data = yaml.load(manifest, Loader=yamlkeys.UniqueKeyLoader)
    return json.dumps(data, indent=1, default=str, ensure_ascii=False).splitlines()


def _first_difference(want: list[str], got: list[str]) -> str:
    old, new = next((pair for pair in zip_longest(want, got, fillvalue="(its end)") if pair[0] != pair[1]))
    return f"it says `{new.strip()}` where it has to say `{old.strip()}`"


def _written(root: Path, changed: Mapping[str, bytes], before: Mapping[str, bytes]) -> str:
    """Write the changed files, all or none: "" or the reason. Half a model in each words is one no metamodel reads."""
    done: list[str] = []
    try:
        for path, content in changed.items():
            done.append(path)
            (root / path).write_bytes(content)
    except OSError as failed:
        for path in done:
            try:
                (root / path).write_bytes(before[path])
            except OSError:
                if (root / path).read_bytes() != before[path]:
                    return f"cannot write: {failed}, and {path} could not be put back: take it from git"
        return f"cannot write: {failed}, and every file is as it was"
    return ""


def migrate(root: Path) -> int:
    """Rewrite the delivery model below `root`. rc 0 when it is rewritten and when there was nothing to rewrite, each
    with its own sentence; rc 1, with nothing written, when the proof could not be made."""
    where = f"{modelfiles.PROJECT_DIR}/"
    try:
        model = modelfiles.model_files(root)
        new = {path: modelwords.swap(content.decode("utf-8")).encode("utf-8") for path, content in model.items()}
    except (OSError, UnicodeDecodeError) as unreadable:
        log.error(f"{where}: not migrated, nothing written - cannot read it: {unreadable}")
        return 1
    changed = {path: content for path, content in new.items() if content != model[path]}
    if not changed:
        log.ok(f"{where}: the model is already in the current words (si#1422) - nothing to migrate")
        return 0
    name = "this product"   # nothing here has read what it is called, and in a container the directory is `/src`
    try:
        try:
            before = modelstart.rendered(name, root, modelwords.kernel_before(model), model)
        except modelstart.ModelWrong as wrong:
            log.error(f"{where}: not migrated, nothing written - as it stands it gives no manifest in the words of "
                      f"simplon {modelwords.OLD_RELEASE} or of this one, so there is nothing to compare with. Take back what was "
                      f"changed by hand, or move to that release first where the product comes from an older one, and run "
                      f"again. {str(wrong).removeprefix('simplon: ')}")
            return 1
        after = modelstart.rendered(name, root, modelfiles.kernel_files(), new)
        want = migratewords.swap(before).text
    except modelstart.ModelWrong as wrong:
        log.error(f"{where}: not migrated, nothing written - firn refuses the rewritten model. "
                  f"{str(wrong).removeprefix('simplon: ')}")
        return 1
    except (context.ManifestUnreadable, RuntimeError) as unproved:
        log.error(f"{where}: not migrated, nothing written - firn did not run, and it has to prove the rewriting: "
                  f"{str(unproved).removeprefix('simplon: ')}\nStart docker and run the same command again. In the kernel's container it "
                  f"also needs these flags of `docker run`: {treeform.DOCKER_IN_REACH}")
        return 1
    except migratewords.Unjudged as reason:
        log.error(f"{where}: not migrated, nothing written - {reason}")
        return 1
    if _said(want) != _said(after):
        log.error(f"{where}: not migrated, nothing written - the rewritten model gives another manifest: "
                  f"{_first_difference(_said(want), _said(after))}")
        return 1
    for path, content in changed.items():
        pairs = zip(model[path].decode("utf-8").split("\n"), content.decode("utf-8").split("\n"))
        log.info(f"{path}: the words on {sum(old != now for old, now in pairs)} line(s)")
    for place in treeform.misplaced(yaml.load(after, Loader=yamlkeys.UniqueKeyLoader)):
        log.warn(place)
    say_leftovers(root)
    if failed := _written(root, changed, model):
        log.error(f"{where}: not migrated - {failed}")
        return 1
    log.ok(f"{where}: migrated to the words of si#1422 ({len(changed)} file(s)), and the model gives the same manifest")
    return 0
