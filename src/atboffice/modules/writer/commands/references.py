# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.reference.*``: TOC levels, going to notes and tables of figures (#896)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Literal

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands._common import (
    TextRange,
    doc_range,
    fresh,
    paragraph_at,
    paragraphs_in,
    quire,
    resolve_range,
    story_blocks_of,
)
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.layout.figures import (
    build_figures,
    figures_fields,
    figures_instruction,
    rebuild_figures,
)
from atboffice.modules.writer.layout.toc import get_paragraph_heading_level
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    NoteRefItem,
    Paragraph,
    ilen,
    info,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.styles import ensure_builtin_style

NoteKind = Literal["footnote", "endnote"]
Leader = Literal["none", "dot", "hyphen", "underscore"]

_HEADING = re.compile(r"(?i)heading\s*[1-9]$")
_BODY_LEVEL = 9  # w:outlineLvl of body text


def _invalid(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail or None)


# -- Add Text --------------------------------------------------------------------------


@dataclass
class TocLevelParams:
    """Show paragraphs in the table of contents at ``level`` 1..9; 0 leaves them out.

    A level gives the paragraph that heading style, as Word's Add Text does.
    """

    level: int
    range: TextRange | None = None


def _set_level(doc: Document, p: Paragraph, level: int) -> bool:
    before = (p.p_pr.style, p.p_pr.outline_level)
    if level:
        p.p_pr.style = ensure_builtin_style(doc, f"Heading{level}")
        p.p_pr.outline_level = None
    else:
        style = doc.styles.get(p.p_pr.style or "Normal")
        if _HEADING.match(style.name if style is not None else p.p_pr.style or ""):
            p.p_pr.style = "Normal"
        p.p_pr.outline_level = None
        if get_paragraph_heading_level(doc, p) is not None:
            p.p_pr.outline_level = _BODY_LEVEL  # the level comes from the style, e.g. Title
    return (p.p_pr.style, p.p_pr.outline_level) != before


def set_toc_level(session: DocumentSession, params: TocLevelParams) -> dict[str, Any]:
    q = quire(session)
    if not 0 <= params.level <= 9:
        raise _invalid("level must be 1..9, or 0 for none")
    start, end = resolve_range(q, params.range)

    def mutate() -> bool:
        paras = paragraphs_in(q.document, start, end)
        return any([_set_level(q.document, p, params.level) for p in paras])

    q.edit(mutate, "添加文字")
    return {"range": doc_range(q.document, start, end), "level": params.level}


# -- footnotes and endnotes ------------------------------------------------------------


@dataclass
class NextNoteParams:
    """Move the caret to the ``next`` or ``previous`` reference mark in the body text."""

    kind: NoteKind = "footnote"
    direction: Literal["next", "previous"] = "next"


def _references(doc: Document, kind: str) -> Iterator[tuple[Paragraph, int, NoteRefItem]]:
    """``(paragraph, offset, mark)`` of the note references, in reading order."""
    wanted = "en" if kind == "endnote" else "fn"
    for p in doc.main.paras:
        offset = 0
        for item in p.runs:
            if isinstance(item, NoteRefItem) and item.kind == wanted:
                yield p, offset, item
            offset += ilen(item)


def _note_at_caret(q: QuireSession) -> tuple[str, str] | None:
    """``(kind, note id)`` when the caret is in the text of a note."""
    story = (info(q.document, q.pos.para_id) or {}).get("story")
    for kind, notes in (("footnote", q.document.fn), ("endnote", q.document.en)):
        for note_id, note in notes.items():
            if note is story:
                return kind, str(note_id)
    return None


def _place(q: QuireSession, kind: str) -> tuple[int, int]:
    """Where the caret is among the references: in a note, at the note's own mark."""
    inside = _note_at_caret(q)
    if inside is not None:
        for p, offset, item in _references(q.document, inside[0]):
            if str(item.note_id) == inside[1]:
                return p._o, offset
    found = info(q.document, q.pos.para_id)
    if found and found.get("story") is q.document.main:
        return found["p"]._o, q.pos.offset
    return -1, 0


def next_note(session: DocumentSession, params: NextNoteParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    marks = list(_references(doc, params.kind))
    here = _place(q, params.kind)
    if params.direction == "next":
        found = next((m for m in marks if (m[0]._o, m[1]) > here), None)
    else:
        found = next((m for m in reversed(marks) if (m[0]._o, m[1]) < here), None)
    if found is None:
        return {"found": False, "notes": len(marks)}
    p, offset, item = found
    q.set_selection(DocPos(p.id, offset))
    return {
        "found": True,
        "notes": len(marks),
        "note_id": str(item.note_id),
        "range": doc_range(doc, DocPos(p.id, offset)),
    }


@dataclass
class ShowNotesParams:
    """Go from the body to the text of the nearest note, or from a note back to its mark."""

    kind: NoteKind = "footnote"


def show_notes(session: DocumentSession, params: ShowNotesParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    inside = _note_at_caret(q)
    if inside is not None:
        for p, offset, item in _references(doc, inside[0]):
            if str(item.note_id) == inside[1]:
                q.set_selection(DocPos(p.id, offset))
                return {"found": True, "in_note": False, "note_id": inside[1]}
    notes = doc.en if params.kind == "endnote" else doc.fn
    marks = [m for m in _references(doc, params.kind) if str(m[2].note_id) in notes]
    if not marks:
        return {"found": False}
    here = _place(q, params.kind)
    _p, _offset, mark = next((m for m in marks if (m[0]._o, m[1]) >= here), marks[-1])
    note_id = str(mark.note_id)
    first = next((b for b in notes[note_id].blocks if isinstance(b, Paragraph)), None)
    if first is None:
        return {"found": False}
    q.set_selection(DocPos(first.id, 0))
    return {"found": True, "in_note": True, "note_id": note_id}


# -- tables of figures -----------------------------------------------------------------


@dataclass
class FiguresTableParams:
    """Insert a table of the captions with ``label``, such as "Figure" or "Table".

    It goes after the paragraph ``range`` starts in. ``include_label`` keeps the label
    and number of each caption; without ``right_align`` a space stands before the page.
    """

    label: str = "Figure"
    include_label: bool = True
    show_pages: bool = True
    right_align: bool = True
    leader: Leader = "dot"
    hyperlinks: bool = True
    range: TextRange | None = None


def _empty_text() -> str:
    return safe_tr("未找到图形项目表。")


def _laid_out(q: QuireSession) -> Any:
    """The pagination of the document as it is now, in the middle of an edit."""
    reindex(q.document)
    if q.view_host is not None:
        q.view_host.refresh_layout()
    else:
        q.layout.invalidate()
    return q.layout.pagination


def _update_all(q: QuireSession) -> int:
    doc = q.document
    pages = _laid_out(q)
    tables = figures_fields(doc)
    for blocks, first, begin in tables:
        rebuild_figures(doc, blocks, first, begin, pages, _empty_text())
    reindex(doc)
    return len(tables)


def insert_figures(session: DocumentSession, params: FiguresTableParams) -> dict[str, Any]:
    q = quire(session)
    label = params.label.strip()
    if not label or '"' in label or "\\" in label:
        raise _invalid("label must be a caption label such as Figure", label=params.label)
    start, _end = resolve_range(q, params.range)
    doc = q.document
    if (info(doc, start.para_id) or {}).get("story") is not doc.main:
        raise _invalid("a table of figures goes into the body text")
    instr = figures_instruction(
        label,
        include_label=params.include_label,
        show_pages=params.show_pages,
        right_align=params.right_align,
        hyperlinks=params.hyperlinks,
    )

    def mutate() -> int:
        para = paragraph_at(doc, start)
        blocks = story_blocks_of(doc, para)
        begin = FieldBeginItem(field_type="TOC", instr=f" {instr} ")
        new = build_figures(doc, begin, None, _empty_text(), params.leader)
        at = next(i for i, b in enumerate(blocks) if b is para) + 1
        blocks[at:at] = new
        entries = sum(1 for p in new for r in p.runs if getattr(r, "field_type", "") == "PAGEREF")
        # The table moves later captions to other pages, so number after it is in place.
        _update_all(q)
        first = next(p for p in blocks[at:] if any(r is begin for r in p.runs))
        q.set_selection(DocPos(first.id, 0))
        return entries if params.show_pages else len(new)

    entries = q.edit(mutate, "插入表目录")
    return {"label": label, "entries": entries, "code": instr}


@dataclass
class UpdateFiguresParams:
    """No parameters."""


def update_figures(session: DocumentSession, params: UpdateFiguresParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    if not figures_fields(doc):
        raise _invalid("the document has no table of figures")

    def mutate() -> int:
        caret = q.pos
        count = _update_all(q)
        if not info(doc, caret.para_id):  # the caret was in an entry that was replaced
            _blocks, first, _begin = figures_fields(doc)[0]
            q.set_selection(DocPos(first.id, 0))
        return count

    return {"tables": q.edit(mutate, "更新表格")}


def commands() -> list[CommandSpec]:
    rows: tuple[tuple[str, str, Any, type, str, bool], ...] = (
        (
            "set_toc_level",
            "添加文字",
            set_toc_level,
            TocLevelParams,
            "Show paragraphs in the table of contents at a level, or leave them out.",
            True,
        ),
        (
            "next_note",
            "下一条脚注",
            next_note,
            NextNoteParams,
            "Move the caret to the next or previous footnote or endnote mark.",
            False,
        ),
        (
            "show_notes",
            "显示备注",
            show_notes,
            ShowNotesParams,
            "Move the caret between a note's mark and its text.",
            False,
        ),
        (
            "insert_table_of_figures",
            "插入表目录",
            insert_figures,
            FiguresTableParams,
            "Insert a table that lists the captions with one label.",
            True,
        ),
        (
            "update_tables_of_figures",
            "更新表格",
            update_figures,
            UpdateFiguresParams,
            "Collect the captions and page numbers of every table of figures again.",
            True,
        ),
    )
    return [
        CommandSpec(
            name=f"quire.reference.{name}",
            label=label,
            run=run,
            params_model=model,
            kind=WRITER,
            summary=summary,
            **({"scope": "blocks"} if edits else {"read_only": True}),
        )
        for name, label, run, model, summary, edits in rows
    ]
