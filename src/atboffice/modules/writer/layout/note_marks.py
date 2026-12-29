# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The marks of footnotes and endnotes: how they are written, and which text starts with one.

A mark stands at the reference in the text and again before the text of the note
(``w:footnoteRef``, ``w:endnoteRef``). The second one is not in the note's paragraphs: it is
``Story.number_mark``, and the layout shows it as it shows the number of a list (#1089).

The number of a note is its place among the notes of its kind, not its ``w:id``, which only
ties the reference to the note (#1198).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.models.document import Document, NoteRefItem, Paragraph, Table
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

#: ``w:numFmt`` when neither the section nor the settings have one (OOXML 17.11.17).
DEFAULT_FORMATS = {"fn": "decimal", "en": "lowerRoman"}
_SECTION_TAGS = {"fn": "footnotePr", "en": "endnotePr"}
#: ``w:numRestart`` (OOXML 17.11.19). Endnotes do not restart on each page.
_RESTARTS = {"fn": ("continuous", "eachSect", "eachPage"), "en": ("continuous", "eachSect")}


@dataclass
class NoteMarks:
    """The note marks of one document, as of its last layout."""

    formats: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_FORMATS))
    # Formats of the references in sections with a w:numFmt of their own, by (kind, id)
    by_ref: dict[tuple[str, str], str] = field(default_factory=dict)
    # The number of each note the document counts, by (kind, id)
    numbers: dict[tuple[str, str], int] = field(default_factory=dict)
    # Whether some number depends on the page its reference is on
    by_page: bool = False
    # The mark shown before the text of a note, by the id of the note's first paragraph
    in_notes: dict[int, NoteRefItem] = field(default_factory=dict)

    def signature(self) -> tuple[Any, ...]:
        """Equal for marks that look the same, so that laid-out paragraphs can be kept."""
        shown = ((pid, ref.kind, ref.note_id) for pid, ref in self.in_notes.items())
        return (
            tuple(sorted(self.formats.items())),
            tuple(sorted(self.by_ref.items())),
            tuple(sorted(self.numbers.items())),
            tuple(sorted(shown)),
        )

    def text(self, kind: str, number: Any) -> str:
        """The mark of the note with the id ``number``, or of that number if none has the id."""
        from atboffice.modules.writer.layout.pagination import format_number

        value = self.numbers.get((kind, str(number)))
        if value is None:
            try:
                value = int(number)
            except (TypeError, ValueError):
                return str(number)
        fmt = self.by_ref.get((kind, str(number))) or self.formats[kind]
        return format_number(value, fmt) if value > 0 else str(number)


_PLAIN = NoteMarks()


def _child_val(element: Any, name: str) -> str | None:
    """``w:val`` of the child ``name`` of ``element``."""
    for child in element:
        if isinstance(child.tag, str) and child.tag.rsplit("}", 1)[-1] == name:
            for key, value in child.attrib.items():
                if key.rsplit("}", 1)[-1] == "val":
                    return str(value) or None
    return None


def note_num_fmt(element: Any) -> str | None:
    """``w:numFmt`` inside a ``w:footnotePr`` or ``w:endnotePr``."""
    return _child_val(element, "numFmt")


def note_counting(element: Any) -> dict[str, Any]:
    """``w:numStart`` and ``w:numRestart`` inside a ``w:footnotePr`` or ``w:endnotePr``."""
    out: dict[str, Any] = {}
    start = _child_val(element, "numStart")
    if start is not None:
        try:
            out["start"] = int(start)
        except ValueError:
            logger.warning("Ignoring a malformed w:numStart: %r", start)
    restart = _child_val(element, "numRestart")
    if restart is not None:
        out["restart"] = restart
    return out


def _section_props(sect: Any) -> dict[str, dict[str, Any]]:
    """What a section says itself about its notes: ``fmt``, ``start`` and ``restart``."""
    out: dict[str, dict[str, Any]] = {}
    for kind, tag in _SECTION_TAGS.items():
        xml = (getattr(sect, "kept_xml", None) or {}).get(tag)
        if not xml:
            continue
        try:
            element = ET.fromstring(xml)
        except ET.ParseError:
            logger.warning("Ignoring a malformed w:%s", tag, exc_info=True)
            continue
        props = note_counting(element)
        fmt = note_num_fmt(element)
        if fmt:
            props["fmt"] = fmt
        out[kind] = props
    return out


def _first_paragraph(blocks: list[Any]) -> Paragraph | None:
    for block in blocks:
        if isinstance(block, Paragraph):
            return block
        if isinstance(block, Table):
            for row in block.rows:
                for cell in row.cells:
                    found = _first_paragraph(cell.blocks)
                    if found is not None:
                        return found
    return None


def _references(doc: Document) -> Iterator[tuple[NoteRefItem, Any]]:
    """Each note reference of the body, with the properties of its section."""
    waiting: list[NoteRefItem] = []
    for p in doc.main.paras or []:
        waiting.extend(r for r in p.runs if isinstance(r, NoteRefItem))
        if p.sect is not None:
            yield from ((ref, p.sect) for ref in waiting)
            waiting = []
    yield from ((ref, doc.sect) for ref in waiting)


def _collect(doc: Document) -> NoteMarks:
    marks = NoteMarks()
    marks.formats.update(doc.keep.get("note_formats") or {})
    stories = [
        (kind, str(nid), story)
        for kind, notes in (("fn", doc.fn), ("en", doc.en))
        for nid, story in notes.items()
    ]
    known = {(kind, nid) for kind, nid, _story in stories}
    counting = doc.keep.get("note_counting") or {}
    pages: dict[str, int] = getattr(doc, "_note_pages", None) or {}
    sects = [doc.sect, *(p.sect for p in doc.main.paras or [] if p.sect is not None)]
    props = {id(sect): _section_props(sect) for sect in sects}
    custom: set[tuple[str, str]] = set()
    last: dict[str, int] = {}
    groups: dict[str, Any] = {}  # the section or page the last note of each kind was on
    for ref, sect in _references(doc):
        kind = ref.kind
        key = (kind, str(ref.note_id))
        own = props[id(sect)].get(kind) or {}
        if own.get("fmt"):
            marks.by_ref[key] = own["fmt"]
        if ref.custom_mark:  # Word does not count a note with a mark of its own
            custom.add(key)
            continue
        if key not in known or key in marks.numbers:
            continue
        rules = {"start": 1, "restart": "continuous", **(counting.get(kind) or {}), **own}
        restart = rules["restart"] if rules["restart"] in _RESTARTS[kind] else "continuous"
        group: Any = groups.get(kind)
        if restart == "eachSect":
            group = ("section", id(sect))
        elif restart == "eachPage":
            marks.by_page = True
            # A note that is new since the last layout is taken to be on the page of the last
            page = pages.get(key[1])
            if page is not None or not (isinstance(group, tuple) and group[0] == "page"):
                group = ("page", page or 0)
        if kind not in last or (restart != "continuous" and group != groups.get(kind)):
            last[kind] = int(rules["start"]) - 1
        groups[kind] = group
        last[kind] += 1
        marks.numbers[key] = last[kind]
    for kind, nid, story in stories:
        r_pr = story.number_mark
        if r_pr is None and (kind, nid) not in custom:  # a note made here, as it is saved
            r_pr = RunProperties(vert="superscript")
        if not isinstance(r_pr, RunProperties):
            continue
        first = _first_paragraph(story.blocks)
        if first is not None:
            marks.in_notes[first.id] = NoteRefItem(kind=kind, note_id=nid, r_pr=r_pr)
    return marks


def refresh_note_marks(doc: Document) -> NoteMarks:
    """Read the marks of ``doc`` again, before it is laid out."""
    marks = _collect(doc) if doc.fn or doc.en else _PLAIN
    doc._note_marks = marks  # type: ignore[attr-defined]
    return marks


def renumber_by_page(doc: Document, pages: Iterable[Any]) -> bool:
    """Count the footnotes again by the ``pages`` they were laid out on (#1198).

    Returns whether a number changed, so that ``doc`` has to be laid out again.
    """
    before = note_marks(doc)
    if not before.by_page:
        return False
    placed: dict[str, int] = {}
    for index, page in enumerate(pages):
        for nid in page.footnote_area.note_ids if page.footnote_area is not None else ():
            placed.setdefault(nid, index)
    doc._note_pages = placed  # type: ignore[attr-defined]
    return refresh_note_marks(doc).numbers != before.numbers


def note_marks(doc: Document) -> NoteMarks:
    """The marks of ``doc`` as of its last layout."""
    marks: NoteMarks | None = getattr(doc, "_note_marks", None)
    return marks if marks is not None else refresh_note_marks(doc)


__all__ = [
    "DEFAULT_FORMATS",
    "NoteMarks",
    "note_counting",
    "note_marks",
    "note_num_fmt",
    "refresh_note_marks",
    "renumber_by_page",
]
