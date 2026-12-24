# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text boxes linked so that text runs on from one into the next (#897).

The first box of a chain holds the whole story; the others hold none and carry the
chain's id and their place in it, as ``wps:txbx/@id`` and ``wps:linkedTxbx`` do.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from atboffice.modules.writer.models.document import Document, Paragraph, Story, Table
from atboffice.modules.writer.models.drawing import LinkedTextBoxChain, ShapeItem, TextBoxItem

MAX_CHAIN_ID = 65535  # wps:txbx/@id is an unsigned short


def _shapes(items: Any) -> Iterator[Any]:
    for item in items:
        if isinstance(item, TextBoxItem):
            yield item
        elif isinstance(item, ShapeItem):
            yield item
            yield from _shapes(child.item for child in item.children)


def _paragraphs(blocks: Any) -> Iterator[Paragraph]:
    for block in blocks:
        if isinstance(block, Paragraph):
            yield block
        elif isinstance(block, Table):
            for row in block.rows:
                for cell in row.cells:
                    yield from _paragraphs(cell.blocks)


def linked_boxes(doc: Document) -> list[list[Any]]:
    """The boxes of every chain, in order. The first one holds the text of them all."""
    return _chains([*doc.main.blocks, *(b for story in doc.hf.values() for b in story.blocks)])


def _chains(blocks: list[Any]) -> list[list[Any]]:
    """Chains among the text boxes of ``blocks``.

    Files may use one id for several chains, and a box that has text of its own is never
    the continuation of another, whatever its number says. So a chain is a first box and
    the empty ones numbered after it, each going to the first chain that lacks its number.
    """
    heads: dict[str, list[list[Any]]] = {}
    followers: list[Any] = []
    for para in _paragraphs(blocks):
        for box in _shapes(para.runs):
            if box.chain is None or not box.chain.chain_id:
                continue
            if box.chain.seq == 0:
                heads.setdefault(box.chain.chain_id, []).append([box])
            elif is_empty(box):
                followers.append(box)
    for box in followers:
        for chain in heads.get(box.chain.chain_id, ()):
            if all(other.chain.seq != box.chain.seq for other in chain):
                chain.append(box)
                break
    chains = [chain for found in heads.values() for chain in found]
    for chain in chains:
        chain.sort(key=lambda box: box.chain.seq)
    return chains


def chain_of(doc: Document, item: Any) -> list[Any]:
    """The boxes ``item`` is linked with, itself included; empty when it is not linked."""
    if getattr(item, "chain", None) is None:
        return []
    return next((c for c in linked_boxes(doc) if any(box is item for box in c)), [])


def story_owner(doc: Document, item: Any) -> Any:
    """The box that holds the text shown in ``item``: the first one of its chain."""
    boxes = chain_of(doc, item)
    return boxes[0] if boxes and boxes[0].story is not None else item


def saved_links(doc: Document) -> dict[int, tuple[str, int]]:
    """``id(box) -> (chain id, place)`` as a file should state it.

    After a box was deleted the others close up. A box that belongs to no chain is left
    out: a link to a box that is not there makes no sense to a reader.
    """
    return {
        id(box): (chain[0].chain.chain_id, place)
        for chain in linked_boxes(doc)
        for place, box in enumerate(chain)
    }


def new_chain_id(doc: Document) -> str:
    used = {
        int(box.chain.chain_id)
        for story in (doc.main, *doc.hf.values())
        for para in _paragraphs(story.blocks)
        for box in _shapes(para.runs)
        if box.chain is not None and box.chain.chain_id.isdigit()
    }
    return str(next(n for n in range(1, MAX_CHAIN_ID + 1) if n not in used))


def separate(box: Any) -> None:
    """Make ``box`` a text box of its own, empty when it only showed another's text."""
    box.chain = None
    if box.story is None:
        box.story = Story(kind="textbox", blocks=[Paragraph()])
        box._story_edited = True  # the file has no text for it


def relink_copies(doc: Document, blocks: list[Any]) -> None:
    """Links of copied ``blocks``: whole chains link among themselves, other boxes do not."""
    chains = [chain for chain in _chains(blocks) if len(chain) > 1]
    kept = {id(box) for chain in chains for box in chain}
    for para in _paragraphs(blocks):
        for box in _shapes(para.runs):
            if box.chain is not None and id(box) not in kept:
                separate(box)
    first = int(new_chain_id(doc))
    for n, chain in enumerate(chains):
        renumber(chain, str(first + n))


def hand_over_text(doc: Document, gone: list[Any]) -> None:
    """Before the boxes ``gone`` are deleted, give their text to the next linked box."""
    lost = {id(item) for item in gone}
    for chain in linked_boxes(doc):
        rest = [box for box in chain if id(box) not in lost]
        if not rest or len(rest) == len(chain):
            continue
        if rest[0] is not chain[0]:
            rest[0].story = chain[0].story
            rest[0]._story_edited = True  # the file has its text in the deleted box
        renumber(rest, chain[0].chain.chain_id)


def renumber(boxes: list[Any], chain_id: str) -> None:
    """Make ``boxes`` one chain; a single box is not linked to anything."""
    for place, box in enumerate(boxes):
        box.chain = LinkedTextBoxChain(chain_id, place) if len(boxes) > 1 else None


def is_empty(item: Any) -> bool:
    """True when the box holds no text and no table or object."""
    from atboffice.modules.writer.models.document import plen

    blocks = item.story.blocks if item.story is not None else []
    return all(isinstance(b, Paragraph) and plen(b) == 0 for b in blocks)
