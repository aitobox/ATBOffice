# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.text_box.*``: let text run on from one text box into another (#897).

Boxes are named by number, as in :mod:`atboffice.modules.writer.commands.objects`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atboffice.control.commands import CommandSpec
from atboffice.control.session import DocumentSession
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.commands._common import fresh, quire
from atboffice.modules.writer.commands.object_format import _written_from_model
from atboffice.modules.writer.commands.objects import _invalid, _pick
from atboffice.modules.writer.commands.session import WRITER, QuireSession
from atboffice.modules.writer.models.document import Document, Paragraph, Story
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.text_links import (
    chain_of,
    is_empty,
    new_chain_id,
    renumber,
)


@dataclass
class LinkTextBoxesParams:
    """Let the text that does not fit in box ``source`` go on in the empty box ``target``."""

    source: int
    target: int


@dataclass
class UnlinkTextBoxParams:
    """Break the link after box ``object``: its text no longer goes on in the next one."""

    object: int


def _text_box(q: QuireSession, index: int) -> tuple[Paragraph, ShapeItem]:
    ((para, item),) = _pick(fresh(q.document), [index])
    if not isinstance(item, ShapeItem) or item.children or (not item.story and not item.chain):
        raise _invalid(safe_tr("请选择两个文本框"), object=index)
    return para, item


def _story_of(doc: Document, para: Paragraph) -> Any:
    return (doc._idx.get(para.id) or {}).get("story")


def link_text_boxes(session: DocumentSession, params: LinkTextBoxesParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    if params.source == params.target:
        raise _invalid(safe_tr("请选择两个文本框"))
    from_para, source = _text_box(q, params.source)
    to_para, target = _text_box(q, params.target)
    if _story_of(doc, from_para) is not _story_of(doc, to_para):
        raise _invalid(safe_tr("两个文本框必须位于文档的同一部分"))
    before = chain_of(doc, source) or [source]
    if before[-1] is not source:
        raise _invalid(safe_tr("此文本框已链接到另一个文本框，请先断开链接"))
    if len(chain_of(doc, target)) > 1:
        raise _invalid(safe_tr("目标文本框已在其他链接中"))
    if not is_empty(target):
        raise _invalid(safe_tr("目标文本框必须为空"))

    def mutate() -> None:
        boxes = [*before, target]
        renumber(boxes, before[0].chain.chain_id if before[0].chain else new_chain_id(doc))
        target.story = None
        for box in boxes:
            _written_from_model(box)

    q.edit(mutate, "创建链接")
    return {"boxes": len(before) + 1}


def unlink_text_box(session: DocumentSession, params: UnlinkTextBoxParams) -> dict[str, Any]:
    q = quire(session)
    doc = q.document
    _para, item = _text_box(q, params.object)
    boxes = chain_of(doc, item)
    cut = next((i for i, box in enumerate(boxes) if box is item), len(boxes)) + 1
    if cut >= len(boxes):
        raise _invalid(safe_tr("此文本框没有链接到下一个文本框"), object=params.object)

    def mutate() -> None:
        kept, rest = boxes[:cut], boxes[cut:]
        new_id = new_chain_id(doc)
        renumber(kept, kept[0].chain.chain_id if kept[0].chain else new_id)
        renumber(rest, new_id)
        rest[0].story = Story(kind="textbox", blocks=[Paragraph()])
        rest[0]._story_edited = True  # type: ignore[attr-defined]  # the file has none yet

    q.edit(mutate, "断开链接")
    return {"kept": cut, "separated": len(boxes) - cut}


def commands() -> list[CommandSpec]:
    return [
        CommandSpec(
            name="quire.text_box.link",
            label="创建链接",
            run=link_text_boxes,
            params_model=LinkTextBoxesParams,
            kind=WRITER,
            summary="Link two text boxes so that text overflows from the first into the second.",
            scope="blocks",
        ),
        CommandSpec(
            name="quire.text_box.unlink",
            label="断开链接",
            run=unlink_text_box,
            params_model=UnlinkTextBoxParams,
            kind=WRITER,
            summary="Stop text from overflowing from a text box into the next one.",
            scope="blocks",
        ),
    ]
