# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The marks of footnotes and endnotes: how they are written, and which text starts with one.

A mark stands at the reference in the text and again before the text of the note
(``w:footnoteRef``, ``w:endnoteRef``). The second one is not in the note's paragraphs: it is
``Story.number_mark``, and the layout shows it as it shows the number of a list (#1089).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.models.document import Document, NoteRefItem, Paragraph, Table
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

#: ``w:numFmt`` when neither the section nor the settings have one (OOXML 17.11.17).
DEFAULT_FORMATS = {"fn": "decimal", "en": "lowerRoman"}
_SECTION_TAGS = {"fn": "footnotePr", "en": "endnotePr"}


@dataclass
class NoteMarks:
    """The note marks of one document, as of its last layout."""

    formats: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_FORMATS))
    # Formats of the references in sections with a w:numFmt of their own, by (kind, id)
    by_ref: dict[tuple[str, str], str] = field(default_factory=dict)
    # The mark shown before the text of a note, by the id of the note's first paragraph
    in_notes: dict[int, NoteRefItem] = field(default_factory=dict)

    def signature(self) -> tuple[Any, ...]:
        """Equal for marks that look the same, so that laid-out paragraphs can be kept."""
        shown = ((pid, ref.kind, ref.note_id) for pid, ref in self.in_notes.items())
        return (
            tuple(sorted(self.formats.items())),
            tuple(sorted(self.by_ref.items())),
            tuple(sorted(shown)),
        )

    def text(self, kind: str, number: Any) -> str:
        """``number`` of a note, or its id, as its mark shows it."""
        from atboffice.modules.writer.layout.pagination import format_number

        try:
            value = int(number)
        except (TypeError, ValueError):
            return str(number)
        fmt = self.by_ref.get((kind, str(number))) or self.formats[kind]
        return format_number(value, fmt) if value > 0 else str(number)


_PLAIN = NoteMarks()


def note_num_fmt(element: Any) -> str | None:
    """``w:numFmt`` inside a ``w:footnotePr`` or ``w:endnotePr``."""
    for child in element:
        if isinstance(child.tag, str) and child.tag.rsplit("}", 1)[-1] == "numFmt":
            for key, value in child.attrib.items():
                if key.rsplit("}", 1)[-1] == "val":
                    return str(value) or None
    return None


def _section_formats(sect: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for kind, tag in _SECTION_TAGS.items():
        xml = (getattr(sect, "kept_xml", None) or {}).get(tag)
        if not xml:
            continue
        try:
            fmt = note_num_fmt(ET.fromstring(xml))
        except ET.ParseError:
            logger.warning("Ignoring a malformed w:%s", tag, exc_info=True)
            continue
        if fmt:
            out[kind] = fmt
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
    custom: set[tuple[str, str]] = set()
    sects = [doc.sect, *(p.sect for p in doc.main.paras or [] if p.sect is not None)]
    formats = {id(sect): _section_formats(sect) for sect in sects}
    if any(formats.values()) or any(story.number_mark is None for _k, _n, story in stories):
        for ref, sect in _references(doc):
            key = (ref.kind, str(ref.note_id))
            if ref.custom_mark:
                custom.add(key)
            fmt = formats[id(sect)].get(ref.kind)
            if fmt:
                marks.by_ref[key] = fmt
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


def note_marks(doc: Document) -> NoteMarks:
    """The marks of ``doc`` as of its last layout."""
    marks: NoteMarks | None = getattr(doc, "_note_marks", None)
    return marks if marks is not None else refresh_note_marks(doc)


__all__ = ["DEFAULT_FORMATS", "NoteMarks", "note_marks", "note_num_fmt", "refresh_note_marks"]
