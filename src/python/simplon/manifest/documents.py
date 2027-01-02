"""The `documents:` section (si#1499): which AsciiDoc documents a product has, and what each becomes.

    documents:
      source: src/adoc                         # the default
      files:
        arc42/arc42.adoc:                      # html and pdf
        guide/de/guide.adoc: {formats: [pdf]}

`build:documents` renders them and `test:asciidoc` checks them. What docToolchain needs beside that is the kernel's
(`tasks.docs`); a PDF theme is the document's own, in its header.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

SECTION = "documents"
#: The key that named docToolchain's version until si#1499.
RETIRED = "doctoolchain_version"
FORMATS = ("html", "pdf")
#: Where the directory template has the AsciiDoc documents.
DEFAULT_SOURCE = "src/adoc"


@dataclass(frozen=True)
class Document:
    """One entry of `files:`: the file, below `source`, and its formats."""
    file: str
    formats: tuple[str, ...]


@dataclass(frozen=True)
class Documents:
    source: str
    files: tuple[Document, ...]

    def paths(self) -> list[str]:
        """Each file, relative to the product root."""
        return [(PurePosixPath(self.source) / each.file).as_posix() for each in self.files]


def _inside(value: object, where: str) -> str:
    if not isinstance(value, str) or not value or PurePosixPath(value).is_absolute() or ".." in PurePosixPath(value).parts:
        raise ValueError(f"{where}: {value!r} is no path below the product root")
    return PurePosixPath(value).as_posix()


def check_retired(data: Mapping[str, object]) -> None:
    """Refuse the key the section replaced, with the way out."""
    if RETIRED in data:
        raise ValueError(f"`{RETIRED}:` is gone (si#1499): simplon names the version of docToolchain, one for every product. "
                         f"Delete the line, and name the documents in `{SECTION}: files:`")


def declared(data: Mapping[str, object]) -> Documents | None:
    """The section, or None where the product has none."""
    check_retired(data)
    if SECTION not in data:
        return None
    section = data[SECTION]
    if not isinstance(section, Mapping) or not isinstance(section.get("files"), Mapping) or not section["files"]:
        raise ValueError(f"`{SECTION}:` names no document: give `files:`, a mapping of each file to its formats, such as "
                         f"`files: {{arc42/arc42.adoc: {{formats: [html, pdf]}}}}`")
    if unknown := sorted(str(key) for key in section if key not in ("source", "files")):
        raise ValueError(f"`{SECTION}:` has no key {', '.join(unknown)}: it takes `source:` and `files:`")
    files = []
    for name, body in section["files"].items():
        where = f"`{SECTION}: files: {name}:`"
        body = {} if body is None else body
        if not isinstance(body, Mapping) or set(body) - {"formats"}:
            raise ValueError(f"{where} takes `formats:` and nothing else, and this is {body!r}")
        formats = body.get("formats", list(FORMATS))
        formats = [formats] if isinstance(formats, str) else formats
        if not isinstance(formats, (list, tuple)) or not formats or any(each not in FORMATS for each in formats):
            raise ValueError(f"{where}: `formats:` is {formats!r}, and docToolchain writes {' and '.join(FORMATS)} here")
        files.append(Document(_inside(name, where), tuple(each for each in FORMATS if each in formats)))
    return Documents(_inside(section.get("source", DEFAULT_SOURCE), f"`{SECTION}: source:`"), tuple(files))
