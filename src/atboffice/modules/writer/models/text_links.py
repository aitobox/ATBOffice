# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text boxes linked so that text runs on from one into the next (#897).

The first box of a chain holds the whole story; the others hold none and carry the
chain's id and their place in it, as ``wps:txbx/@id`` and ``wps:linkedTxbx`` do.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from atboffice.modules.writer.models.document import Document, Paragraph, all_paragraphs
from atboffice.modules.writer.models.drawing import LinkedTextBoxChain, ShapeItem

MAX_CHAIN_ID = 65535  # wps:txbx/@id is an unsigned short


def _shapes(items: Any) -> Iterator[ShapeItem]:
    for item in items:
        if isinstance(item, ShapeItem):
            yield item
            yield from _shapes(child.item for child in item.children)


def linked_boxes(doc: Document) -> dict[str, list[ShapeItem]]:
    """The boxes of every chain in order, by chain id."""
    chains: dict[str, list[ShapeItem]] = {}
    for para in all_paragraphs(doc, all_stories=True):
        for shape in _shapes(para.runs):
            if shape.chain is not None and shape.chain.chain_id:
                chains.setdefault(shape.chain.chain_id, []).append(shape)
    for boxes in chains.values():
        boxes.sort(key=lambda b: b.chain.seq if b.chain else 0)
    return chains


def chain_of(doc: Document, item: Any) -> list[ShapeItem]:
    """The boxes ``item`` is linked with, itself included; empty when it is not linked."""
    chain = getattr(item, "chain", None)
    return linked_boxes(doc).get(chain.chain_id, []) if chain is not None else []


def story_owner(doc: Document, item: Any) -> Any:
    """The box that holds the text shown in ``item``: the first one of its chain."""
    boxes = chain_of(doc, item)
    return boxes[0] if boxes and boxes[0].story is not None else item


def saved_links(doc: Document) -> dict[int, tuple[str, int] | None]:
    """``id(box) -> (chain id, place)`` as a file should state it.

    After a box was deleted the others close up. Boxes whose first box is gone get None:
    a link to a box that is not there makes no sense to a reader.
    """
    out: dict[int, tuple[str, int] | None] = {}
    for chain_id, boxes in linked_boxes(doc).items():
        whole = boxes[0].chain is not None and boxes[0].chain.seq == 0
        for place, box in enumerate(boxes):
            out[id(box)] = (chain_id, place) if whole else None
    return out


def new_chain_id(doc: Document) -> str:
    used = {int(key) for key in linked_boxes(doc) if key.isdigit()}
    return str(next(n for n in range(1, MAX_CHAIN_ID + 1) if n not in used))


def renumber(boxes: list[ShapeItem], chain_id: str) -> None:
    """Make ``boxes`` one chain; a single box is not linked to anything."""
    for place, box in enumerate(boxes):
        box.chain = LinkedTextBoxChain(chain_id, place) if len(boxes) > 1 else None


def is_empty(item: ShapeItem) -> bool:
    """True when the box holds no text and no table or object."""
    from atboffice.modules.writer.models.document import plen

    blocks = item.story.blocks if item.story is not None else []
    return all(isinstance(b, Paragraph) and plen(b) == 0 for b in blocks)
