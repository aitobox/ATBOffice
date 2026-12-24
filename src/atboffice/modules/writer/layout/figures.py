# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tables of figures: a ``TOC \\c "label"`` field listing the captions of one label (#896)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from atboffice.modules.writer.layout.toc import (
    TOCEntry,
    entry_paragraph,
    field_end,
    printable_width,
)
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    Table,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.field import FieldInstruction, parse_field_instruction
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.models.styles import ensure_builtin_style

if TYPE_CHECKING:
    from atboffice.modules.writer.layout.pagination import PaginationResult

STYLE = "TableofFigures"
#: Caption labels Word offers in every document.
DEFAULT_LABELS = ("Figure", "Table", "Equation")


def seq_name(label: str) -> str:
    """The ``SEQ`` identifier of a caption label; Word joins its words with underscores."""
    return re.sub(r"\s+", "_", label.strip())


def figures_instruction(
    label: str,
    *,
    include_label: bool = True,
    show_pages: bool = True,
    right_align: bool = True,
    hyperlinks: bool = True,
) -> str:
    """The field code of a table of figures, with Word's switches."""
    parts = ["TOC"]
    if not show_pages:
        parts.append("\\n")
    elif not right_align:
        parts.append('\\p " "')
    if hyperlinks:
        parts.append("\\h")
    parts.append("\\z")
    parts.append(f'\\{"c" if include_label else "a"} "{seq_name(label)}"')
    return " ".join(parts)


def _label_of(f: FieldInstruction) -> tuple[str, bool] | None:
    """``(SEQ identifier, whether entries keep label and number)`` of a TOC field."""
    for switch, include in ((r"\c", True), (r"\a", False)):
        name = f.sw.get(switch)
        if isinstance(name, str) and name:
            return name, include
    return None


def is_figures_field(item: Any) -> bool:
    """True for the begin mark of a table of figures (a TOC field of captions)."""
    if not isinstance(item, FieldBeginItem) or item.field_type != "TOC":
        return False
    return _label_of(parse_field_instruction(item.instr)) is not None


def _seq_fields(p: Paragraph) -> Iterator[tuple[str, int]]:
    """``(identifier, run index of the field's end)`` of the SEQ fields in ``p``."""
    for i, item in enumerate(p.runs):
        if not isinstance(item, FieldBeginItem):
            continue
        f = parse_field_instruction(item.instr)
        if f.type == "SEQ" and f.args:
            end = next((k for k in range(i, len(p.runs)) if p.runs[k].t == "fe"), len(p.runs) - 1)
            yield f.args[0], end


def _typed_caption(p: Paragraph) -> re.Match[str] | None:
    """A Caption paragraph whose number is plain text, as Quire wrote it before #896."""
    if (p.p_pr.style or "").lower() != "caption" or any(_seq_fields(p)):
        return None
    return re.match(r"\s*(.+?)\s*\d+", plain_text(p))


def caption_labels(doc: Document) -> list[str]:
    """Caption labels used in the document, in the order they first appear."""
    found: dict[str, None] = {}
    for p in doc.main.paras:
        for name, _end in _seq_fields(p):
            found.setdefault(name.replace("_", " "), None)
        typed = _typed_caption(p)
        if typed is not None:
            found.setdefault(typed.group(1), None)
    return list(found)


def _caption_text(p: Paragraph, name: str, include_label: bool) -> str | None:
    """The entry for ``p``, or None when it is no caption with label ``name``."""
    wanted = name.lower()
    for seq, end in _seq_fields(p):
        if seq.lower() == wanted:
            if include_label:
                return plain_text(p).strip()
            rest = "".join(getattr(r, "text", "") for r in p.runs[end + 1 :])
            return re.sub(r"^[\s:：.\-—、]+", "", rest).strip()
    typed = _typed_caption(p)
    if typed is None or seq_name(typed.group(1)).lower() != wanted:
        return None
    text = plain_text(p)
    return (
        text.strip()
        if include_label
        else re.sub(r"^[\s:：.\-—、]+", "", text[typed.end() :]).strip()
    )


def _entries(doc: Document, f: FieldInstruction, pages: PaginationResult | None) -> list[TOCEntry]:
    label = _label_of(f)
    assert label is not None  # callers pass a table of figures
    out = []
    for p in doc.main.paras:
        if any(r.t == "fb" and getattr(r, "field_type", "") == "TOC" for r in p.runs):
            continue
        text = _caption_text(p, *label)
        if not text:
            continue
        on = pages.find_para_pages(p.id) if pages is not None else []
        number = pages.pages[on[0]].page_number if pages is not None and on else 1
        out.append(TOCEntry(paragraph=p, level=1, text=text, page_number=number))
    return out


def build_figures(
    doc: Document,
    begin: FieldBeginItem,
    pages: PaginationResult | None,
    empty_text: str,
    leader: str = "dot",
) -> list[Paragraph]:
    """The paragraphs of a table of figures, with the field around their text."""
    f = parse_field_instruction(begin.instr)
    style = ensure_builtin_style(doc, STYLE)
    width = printable_width(doc)
    out = [
        entry_paragraph(doc, entry, style, f, width, leader) for entry in _entries(doc, f, pages)
    ]
    if not out:
        out = [Paragraph(runs=[TextItem(empty_text, RunProperties(b=True))])]
        out[0].p_pr.style = style
    out[0].runs[0:0] = [begin, FieldSeparateItem()]
    out[-1].runs.append(FieldEndItem())
    return out


def _block_lists(blocks: list[Any]) -> Iterator[list[Any]]:
    yield blocks
    for block in blocks:
        if isinstance(block, Table):
            for row in block.rows:
                for cell in row.cells:
                    yield from _block_lists(cell.blocks)


def figures_fields(doc: Document) -> list[tuple[list[Any], Paragraph, FieldBeginItem]]:
    """``(block list, first paragraph, begin mark)`` of every table of figures."""
    found = []
    for blocks in _block_lists(doc.main.blocks):
        for block in blocks:
            if isinstance(block, Paragraph):
                begin = next((it for it in block.runs if is_figures_field(it)), None)
                if isinstance(begin, FieldBeginItem):
                    found.append((blocks, block, begin))
    return found


def rebuild_figures(
    doc: Document,
    blocks: list[Any],
    first: Paragraph,
    begin: FieldBeginItem,
    pages: PaginationResult | None,
    empty_text: str,
) -> None:
    """Collect the entries of one table again; text around the field stays."""
    at = next(i for i, b in enumerate(blocks) if b is first)
    last, end = field_end(blocks, at, begin)
    leader = next((stop.leader for stop in first.p_pr.tabs if stop.align == "right"), "dot")
    new = build_figures(doc, begin, pages, empty_text, leader)

    head = first.runs[: next(i for i, it in enumerate(first.runs) if it is begin)]
    tail: list[Any] = []
    if end is not None:
        closing = blocks[last].runs
        tail = closing[next(i for i, it in enumerate(closing) if it is end) + 1 :]
    if last > at and end is not None and blocks[last].runs[0] is end:
        # Word closes the field in the paragraph after the entries: that one is not an entry.
        new[-1].runs.pop()
        blocks[at:last] = new
    else:
        new[-1].runs += tail
        new[-1].sect = blocks[last].sect
        new[-1].p_pr.sdte = blocks[last].p_pr.sdte
        blocks[at : last + 1] = new
    new[0].runs[0:0] = head
    new[0].p_pr.sdts = first.p_pr.sdts  # a content control around the table stays
