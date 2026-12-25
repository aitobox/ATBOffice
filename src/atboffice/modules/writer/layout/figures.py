# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tables of figures: a ``TOC \\c "label"`` field listing the captions of one label (#896)."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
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
    ilen,
    plain_text,
)
from atboffice.modules.writer.models.field import FieldInstruction, parse_field_instruction
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.models.styles import ensure_builtin_style

if TYPE_CHECKING:
    from atboffice.modules.writer.layout.pagination import PaginationResult

logger = logging.getLogger(__name__)

STYLE = "TableofFigures"
#: Fields that show one paragraph for each entry.
TABLE_FIELDS = frozenset({"TOC", "INDEX", "BIBLIOGRAPHY"})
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
    if any(r.r_pr.del_rev is not None for r in p.runs):  # what Track Changes deleted
        shown = [r for r in p.runs if r.r_pr.del_rev is None]
        p = Paragraph(runs=shown, p_pr=p.p_pr)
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


def fields_where(
    doc: Document, wanted: Callable[[FieldBeginItem], bool]
) -> list[tuple[list[Any], Paragraph, FieldBeginItem]]:
    """``(block list, first paragraph, begin mark)`` of the ``wanted`` fields of the body."""
    return [
        (blocks, block, item)
        for blocks in _block_lists(doc.main.blocks)
        for block in blocks
        if isinstance(block, Paragraph)
        for item in block.runs
        if isinstance(item, FieldBeginItem) and wanted(item)
    ]


def figures_fields(doc: Document) -> list[tuple[list[Any], Paragraph, FieldBeginItem]]:
    """``(block list, first paragraph, begin mark)`` of every table of figures."""
    return fields_where(doc, is_figures_field)


def after_table(blocks: list[Any], para: Paragraph) -> int:
    """Index in ``blocks`` right after ``para``, or after the table (a field) it is in."""
    at = next(i for i, b in enumerate(blocks) if b is para)
    for start, block in enumerate(blocks[: at + 1]):
        for item in block.runs if isinstance(block, Paragraph) else ():
            if isinstance(item, FieldBeginItem) and item.field_type in TABLE_FIELDS:
                at = max(at, field_end(blocks, start, item)[0])  # no change if it ended before
    return at + 1


def figures_entries(doc: Document) -> set[int]:
    """Ids of the paragraphs that are entries of a table of figures."""
    out: set[int] = set()
    for blocks, first, begin in figures_fields(doc):
        at = next(i for i, b in enumerate(blocks) if b is first)
        last, _end = field_end(blocks, at, begin)
        out |= {b.id for b in blocks[at : last + 1]}
    return out


def _props(block: Any) -> Any:
    return block.p_pr if isinstance(block, Paragraph) else block.tbl_pr


def _carry_over(old: list[Any], kept: list[Any], new: list[Paragraph]) -> None:
    """Move to ``new`` what the ``old`` entries held besides their text.

    That is where content controls around the table start and end, and marks that pair
    with marks elsewhere. ``kept`` are the runs that stay anyway.
    """
    inner = {control["key"]: control for b in old[1:] for control in _props(b).sdts}
    ends = [key for b in old for key in _props(b).sdte]
    new[0].p_pr.sdts = list(_props(old[0]).sdts)
    new[-1].p_pr.sdte = [key for key in ends if key not in inner]
    new[-1].p_pr.sdts += [control for key, control in inner.items() if key not in ends]
    stay = {id(item) for item in kept}
    marks = [
        item
        for b in old
        if isinstance(b, Paragraph)
        for item in b.runs
        if item.t in ("cs", "ce", "cr", "mr", "perm", "bs", "be") and id(item) not in stay
    ]
    new[-1].runs += marks


def rebuild_figures(
    doc: Document, begin: FieldBeginItem, pages: PaginationResult | None, empty_text: str
) -> None:
    """Collect the entries of one table again; what is around the field stays."""
    found = next(((bs, p) for bs, p, item in figures_fields(doc) if item is begin), None)
    if found is None:
        return
    blocks, first = found
    leader = next((stop.leader for stop in first.p_pr.tabs if stop.align == "right"), "dot")
    replace_entries(blocks, first, begin, build_figures(doc, begin, pages, empty_text, leader))


def replace_entries(
    blocks: list[Any], first: Paragraph, begin: FieldBeginItem, new: list[Paragraph]
) -> None:
    """Put ``new``, which holds the field again, where the field ``begin`` starts is now."""
    at = next(i for i, b in enumerate(blocks) if b is first)
    last, end = field_end(blocks, at, begin)
    # Word puts an index in columns between two section breaks: one in the paragraph the
    # field starts in, which ends the text before it, and one in the last entry (#986).
    breaks = [b.sect for b in blocks[at:last] if isinstance(b, Paragraph) and b.sect is not None]
    opening = getattr(first, "sect", None) if last > at else None
    if opening is not None:
        breaks = breaks[1:]
    if len(breaks) > 1:
        logger.warning("%d section breaks between entries were joined", len(breaks) - 1)
    head = first.runs[: next(i for i, it in enumerate(first.runs) if it is begin)]
    before, tail = [], []
    if end is not None:
        closing = blocks[last].runs
        cut = next(i for i, it in enumerate(closing) if it is end)
        before, tail = closing[:cut], closing[cut + 1 :]
    if last > at and end is not None and all(ilen(it) == 0 for it in before):
        # Word closes the field in the paragraph after the entries: that one is not an entry.
        new[-1].runs.pop()
        _carry_over(blocks[at:last], head, new)
        new[-1].sect = breaks[-1] if breaks else None
        blocks[at:last] = new
    else:
        _carry_over(blocks[at : last + 1], [*head, *tail], new)
        new[-1].runs += tail
        new[-1].sect = getattr(blocks[last], "sect", None)
        if new[-1].sect is None and breaks:
            new[-1].sect = breaks[-1]
        blocks[at : last + 1] = new
    if opening is not None:
        marks = [*head, *new[0].runs[:2]]  # the field and its separator
        del new[0].runs[:2]
        start = Paragraph(p_pr=first.p_pr, r_pr=first.r_pr, runs=marks, sect=opening)
        blocks.insert(at, start)
        start.p_pr.sdts, new[0].p_pr.sdts = new[0].p_pr.sdts, []
    else:
        new[0].runs[0:0] = head
