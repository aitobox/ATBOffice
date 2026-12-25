# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.reference.*``: marking index entries, inserting and updating the index (#986)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import ERROR_INVALID_PARAMS, CommandError, CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands._common import (
    TextRange,
    doc_range,
    fresh,
    paragraph_at,
    quire,
    resolve_range,
    run_props_at,
    story_blocks_of,
)
from atboffice.modules.writer.commands.insert import _tracked, insert_items_at
from atboffice.modules.writer.commands.references import _laid_out
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.layout.figures import TABLE_FIELDS, after_table
from atboffice.modules.writer.layout.index import (
    build_index,
    can_build,
    entry_code,
    escaped,
    index_fields,
    index_instruction,
    rebuild_index,
)
from atboffice.modules.writer.layout.toc import field_end
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    FieldEndItem,
    Paragraph,
    info,
    ptext,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos


def _invalid(message: str, **detail: Any) -> CommandError:
    return CommandError(ERROR_INVALID_PARAMS, message, detail=detail or None)


def _need_body(doc: Document, pos: DocPos) -> None:
    if (info(doc, pos.para_id) or {}).get("story") is not doc.main:
        raise _invalid(safe_tr("索引项和索引只能插入到文档正文中"))


# -- Mark Entry --------------------------------------------------------------------------


@dataclass
class MarkEntryParams:
    """Mark ``text`` for the index, behind the range.

    ``subentry`` puts it one level lower. ``see`` names another entry instead of a page.
    ``mark_all`` marks the first place in every paragraph where ``text`` stands.
    """

    text: str
    subentry: str = ""
    see: str = ""
    bold: bool = False
    italic: bool = False
    mark_all: bool = False
    range: TextRange | None = None


def _generated(doc: Document) -> set[int]:
    """Ids of the paragraphs a table of contents, index or bibliography made."""
    out: set[int] = set()
    blocks = doc.main.blocks
    for at, block in enumerate(blocks):
        for item in block.runs if isinstance(block, Paragraph) else ():
            if isinstance(item, FieldBeginItem) and item.field_type in TABLE_FIELDS:
                last, _end = field_end(blocks, at, item)
                out |= {b.id for b in blocks[at : last + 1]}
    return out


def _first_word(text: str, wanted: str) -> int:
    """Where ``wanted`` ends in ``text`` as a word of its own, or -1."""
    found = re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", text)
    if found is None and re.search(r"[^\x00-\u2e7f]", wanted):  # no spaces between words
        found = re.search(re.escape(wanted), text)
    return found.end() if found else -1


def mark_entry(session: DocumentSession, params: MarkEntryParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    text = " ".join(params.text.split())
    if not text:
        raise _invalid(safe_tr("请输入索引项"))
    _start, end = resolve_range(q, params.range)
    _need_body(doc, end)
    name = escaped(text)
    if params.subentry.strip():
        name += ":" + escaped(" ".join(params.subentry.split()))
    code = entry_code(name, see=params.see.strip(), bold=params.bold, italic=params.italic)
    places = [end]
    if params.mark_all:
        skip = _generated(doc)
        found = [
            (p, _first_word(ptext(p), params.text.strip()))
            for p in doc.main.paras
            if p.id not in skip
        ]
        places = [DocPos(p.id, at) for p, at in found if at >= 0]
        if not places:
            raise _invalid(safe_tr("文档中没有找到“{0}”", params.text.strip()))

    def mutate() -> None:
        for place in places:
            r_pr = _tracked(doc, run_props_at(paragraph_at(doc, place), place.offset))
            field = [
                FieldBeginItem(field_type="XE", instr=f" {code} ", r_pr=r_pr),
                FieldEndItem(r_pr=r_pr),
            ]
            insert_items_at(doc, place, field)
        reindex(doc)

    q.edit(mutate, "标记索引项")
    return {"code": code, "marked": len(places), "range": doc_range(doc, places[0])}


# -- the index ---------------------------------------------------------------------------


@dataclass
class InsertIndexParams:
    """Insert the index after the paragraph the range starts in.

    ``right_align`` puts the page numbers at the right margin behind dots.
    """

    right_align: bool = False
    range: TextRange | None = None


def _empty_text() -> str:
    return safe_tr("未找到索引项。")


def _update_all(q: QuireSession) -> tuple[int, int]:
    """Build every index again; ``(built, left as they are)``."""
    doc = q.document
    built = left = 0
    pages = _laid_out(q)
    for _blocks, _first, begin in index_fields(doc):
        if can_build(begin):
            rebuild_index(doc, begin, pages, _empty_text())
            built += 1
        else:
            left += 1
    reindex(doc)
    return built, left


def insert_index(session: DocumentSession, params: InsertIndexParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    start, _end = resolve_range(q, params.range)
    _need_body(doc, start)
    code = index_instruction(right_align=params.right_align)

    def mutate() -> int:
        para = paragraph_at(doc, start)
        blocks = story_blocks_of(doc, para)
        begin = FieldBeginItem(field_type="INDEX", instr=f" {code} ")
        at = after_table(blocks, para)
        blocks[at:at] = build_index(doc, begin, None, _empty_text())
        _update_all(q)
        first = next(p for bs, p, item in index_fields(doc) if item is begin)
        last, _item = field_end(blocks, blocks.index(first), begin)
        q.set_selection(DocPos(first.id, 0))
        return last - blocks.index(first) + 1

    return {"code": code, "entries": q.edit(mutate, "插入索引")}


@dataclass
class UpdateIndexParams:
    """No parameters."""


def update_index(session: DocumentSession, params: UpdateIndexParams) -> dict[str, Any]:
    q = quire(session)
    doc = fresh(q.document)
    fields = index_fields(doc)
    if not fields:
        raise _invalid(safe_tr("文档中没有索引"))
    if not any(can_build(begin) for _blocks, _first, begin in fields):
        raise _invalid(safe_tr("此索引使用了 Quire 不支持的选项，未作更改"))

    def mutate() -> tuple[int, int]:
        caret = q.pos
        counts = _update_all(q)
        if not info(doc, caret.para_id):  # the caret was in an entry that was replaced
            q.set_selection(DocPos(index_fields(doc)[0][1].id, 0))
        return counts

    built, left = q.edit(mutate, "更新索引")
    return {"updated": built, "skipped": left}


def commands() -> list[CommandSpec]:
    rows: tuple[tuple[str, str, Any, type, str], ...] = (
        (
            "mark_index_entry",
            "标记索引项",
            mark_entry,
            MarkEntryParams,
            "Mark text for the index, here or everywhere it stands.",
        ),
        (
            "insert_index",
            "插入索引",
            insert_index,
            InsertIndexParams,
            "Insert an index of the marked entries with their page numbers.",
        ),
        (
            "update_index",
            "更新索引",
            update_index,
            UpdateIndexParams,
            "Collect the marked entries and their page numbers again.",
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
            scope="blocks",
        )
        for name, label, run, model, summary in rows
    ]
