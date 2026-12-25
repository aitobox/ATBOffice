# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A copied piece of a Quire document: paragraphs, tables and pictures (#573).

Copy and cut take a *fragment* of the selection: deep copies of the blocks it
covers, with the first and last paragraph trimmed to the selection. Pasting it back
keeps pictures, tables and paragraph formatting, which plain text and HTML cannot
carry exactly. The same fragment also gives the plain-text and HTML clipboard
flavours other applications read.
"""

from __future__ import annotations

import copy
import logging
from typing import Any

from atboffice.modules.writer.models.asian_layout import flat_runs
from atboffice.modules.writer.models.document import (
    Paragraph,
    Table,
    _collect_drawing_stories,
    _next_nid,
    info,
    paras_between,
    plen,
    ptext,
    reindex,
    split_at,
    walk,
)

logger = logging.getLogger(__name__)

OBJECT_CHAR = "￼"  # the character drawings and fields occupy in ``ptext``


def _trim(p: Paragraph, start: int, end: int | None) -> Paragraph:
    """A copy of ``p`` holding only characters [start, end)."""
    from atboffice.modules.writer.models.editing import delete_range_in_paragraph

    out = copy.deepcopy(p)
    total = plen(out)
    if end is not None and end < total:
        delete_range_in_paragraph(out, end, total)
    if start > 0:
        delete_range_in_paragraph(out, 0, start)
    return out


def picture_data(doc: Any, item: Any) -> tuple[bytes, str] | None:
    """Encoded bytes and extension of a picture, from the model or the source package."""
    raw = getattr(item, "raw_data", None)
    part = str(getattr(item, "image_part", "") or "")
    ext = part.rsplit(".", 1)[-1].lower() if "." in part else "png"
    if isinstance(raw, dict) and isinstance(raw.get("bytes"), (bytes, bytearray)):
        return bytes(raw["bytes"]), str(raw.get("ext") or ext)
    if not part:
        return None
    pkg = getattr(doc, "_source_pkg", None) or getattr(doc, "keep", {}).get("source_pkg")
    if pkg is None:
        return None
    for name in (part, part.lstrip("/"), f"word/{part.lstrip('/')}"):
        try:
            if pkg.has_part(name):
                return bytes(pkg.read_part(name)), ext
        except Exception:
            logger.warning("Cannot read picture part %s for the clipboard", name, exc_info=True)
    return None


def _drawings(blocks: list[Any]) -> list[Any]:
    """Every picture or shape in ``blocks``, table cells included."""
    found: list[Any] = []

    class _Holder:
        def __init__(self, items: list[Any]) -> None:
            self.blocks = items

    def visit(block: Any, *_args: Any) -> None:
        if isinstance(block, Paragraph):
            found.extend(r for r in block.runs if hasattr(r, "float_pr"))

    walk(_Holder(blocks), visit)
    return found


def _paragraphs(blocks: list[Any]) -> list[Paragraph]:
    """Every paragraph in ``blocks``, table cells included."""
    found: list[Paragraph] = []

    class _Holder:
        def __init__(self, items: list[Any]) -> None:
            self.blocks = items

    def visit(block: Any, *_args: Any) -> None:
        if isinstance(block, Paragraph):
            found.append(block)

    walk(_Holder(blocks), visit)
    return found


def renumber(blocks: list[Any]) -> None:
    """Give every paragraph and table in ``blocks`` (and their drawings) a new id."""

    class _Holder:
        def __init__(self, items: list[Any]) -> None:
            self.blocks = items

    def visit(block: Any, *_args: Any) -> None:
        if isinstance(block, (Paragraph, Table)):
            block.id = _next_nid()

    walk(_Holder(blocks), visit)
    stories: list[tuple[Any, Any]] = []
    _collect_drawing_stories(blocks, stories)
    for _owner, story in stories:
        walk(story, visit)
    for item in _drawings(blocks):
        item.id = 0


def extract_fragment(doc: Any, start: Any, end: Any) -> list[Any]:
    """Deep copies of the blocks between DocPos ``start`` and ``end`` (in order).

    Within one container (the body, a cell, a text box) the tables between the two
    paragraphs come along whole. A selection across containers keeps its paragraphs.
    Pictures carry their bytes, so the fragment can be pasted into another document.
    """
    ia, ib = info(doc, start.para_id), info(doc, end.para_id)
    if ia is None or ib is None:
        return []
    p_a, p_b = ia["p"], ib["p"]
    if p_a is p_b:
        blocks: list[Any] = [_trim(p_a, start.offset, end.offset)]
    else:
        cont = ia["cont"]
        same = cont is ib["cont"]
        items = getattr(cont, "blocks", None) if same else None
        if isinstance(items, list) and p_a in items and p_b in items:
            i_a = next(i for i, b in enumerate(items) if b is p_a)
            i_b = next(i for i, b in enumerate(items) if b is p_b)
            middle = [copy.deepcopy(b) for b in items[i_a + 1 : i_b]]
        else:
            middle = [copy.deepcopy(p) for p in paras_between(doc, p_a, p_b)[1:-1]]
        blocks = [_trim(p_a, start.offset, None), *middle, _trim(p_b, 0, end.offset)]
    for block in blocks:
        if isinstance(block, Paragraph):
            block.sect = None  # a section break is not part of the copied text
    for para in _paragraphs(blocks):  # nor is the right to edit it in a protected document
        para.runs = [item for item in para.runs if item.t != "perm"]
    for item in _drawings(blocks):
        if getattr(item, "image_part", None):
            found = picture_data(doc, item)
            if found is not None:
                if not isinstance(item.raw_data, dict):
                    item.raw_data = {}
                item.raw_data.setdefault("bytes", found[0])
                item.raw_data.setdefault("ext", found[1])
    renumber(blocks)
    return blocks


def _paragraph_text(p: Paragraph) -> str:
    return ptext(Paragraph(runs=flat_runs(p.runs))).replace(OBJECT_CHAR, "")


def fragment_text(blocks: list[Any]) -> str:
    """Plain text of a fragment: no object placeholders; table cells tab separated."""
    lines: list[str] = []
    for block in blocks:
        if isinstance(block, Paragraph):
            lines.append(_paragraph_text(block))
        elif isinstance(block, Table):
            for row in block.rows:
                cells = []
                for cell in row.cells:
                    cell_paras = [b for b in cell.blocks if isinstance(b, Paragraph)]
                    cells.append(" ".join(_paragraph_text(p) for p in cell_paras))
                lines.append("\t".join(cells))
    return "\n".join(lines)


def adopt_pictures(blocks: list[Any], unique_part: Any) -> None:
    """Make pasted pictures new pictures of the target document.

    Their stored XML refers to relationships of the document they came from, so it
    is dropped; the picture keeps its bytes, size, crop and position and gets a media
    part name from ``unique_part(name, ext)``.
    """
    for item in _drawings(blocks):
        raw = getattr(item, "raw_data", None)
        if not getattr(item, "image_part", None) or not isinstance(raw, dict):
            continue
        if not isinstance(raw.get("bytes"), (bytes, bytearray)):
            continue
        ext = str(raw.get("ext") or "png")
        item.image_part = unique_part(getattr(item, "name", "") or "picture", ext)
        item.raw_xml = None


def insert_fragment(doc: Any, para: Paragraph, offset: int, blocks: list[Any]) -> tuple[int, int]:
    """Insert ``blocks`` at ``offset`` of ``para``; returns the caret (para id, offset) after.

    As in Word, the first pasted paragraph joins the text before the caret and brings
    its paragraph formatting (its paragraph mark was copied); the last one joins the
    text after the caret, which keeps the formatting of the paragraph it was in.
    """
    blocks = copy.deepcopy(blocks)
    renumber(blocks)
    if not blocks:
        return para.id, offset
    if len(blocks) == 1 and isinstance(blocks[0], Paragraph):
        at = split_at(para, offset)
        para.runs[at:at] = blocks[0].runs
        reindex(doc)
        return para.id, offset + plen(blocks[0])

    inf = info(doc, para)
    cont = inf["cont"] if inf is not None else None
    items = getattr(cont, "blocks", None)
    if not isinstance(items, list):
        items = cont if isinstance(cont, list) else None
    if items is None:
        raise ValueError("The caret paragraph is not in a block container")

    first, last = blocks[0], blocks[-1]
    middle = blocks[1:-1]
    at = split_at(para, offset)
    tail_runs = para.runs[at:]
    para.runs = para.runs[:at]
    dest_p_pr, dest_r_pr = para.p_pr, para.r_pr

    if isinstance(first, Paragraph):
        para.runs.extend(first.runs)
        para.p_pr = first.p_pr
        para.r_pr = first.r_pr
    else:
        middle.insert(0, first)
    if isinstance(last, Paragraph):
        tail = last
        caret_offset = plen(last)
    else:
        middle.append(last)
        tail = Paragraph()
        caret_offset = 0
    tail.runs = tail.runs + tail_runs
    tail.p_pr, tail.r_pr = dest_p_pr, dest_r_pr
    tail.sect, para.sect = para.sect, None
    index = next(i for i, b in enumerate(items) if b is para)
    items[index + 1 : index + 1] = [*middle, tail]
    reindex(doc)
    return tail.id, caret_offset
