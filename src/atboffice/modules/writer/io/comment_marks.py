# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Comment, move, bookmark and permission marks between blocks, rows or cells (#893, #958).

WordprocessingML allows ``w:commentRangeStart``, ``w:bookmarkStart`` and their ends as a
child of the body, a table, a row, a cell or a content control, not only inside a paragraph. The
model keeps every mark among the runs of a paragraph, where shading, navigation and
"delete comment" look for it. So the reader moves such a mark into the paragraph next to
it and notes how many elements it has to climb to get back out; the writer undoes that.

The note is one signed number, ``lift``. ``2`` in the last paragraph of a cell means
"after the cell": out of the paragraph, then out of the cell. ``-2`` in its first
paragraph means "before the cell". ``0`` is a mark that belongs inside the paragraph.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from atboffice.vfs import etree as ET

#: Carries the lift between the package XML and the model. It is never saved.
LIFT = "atb-lift"

_MARKS = (
    "commentRangeStart",
    "commentRangeEnd",
    "moveFromRangeStart",
    "moveFromRangeEnd",
    "moveToRangeStart",
    "moveToRangeEnd",
    "bookmarkStart",
    "bookmarkEnd",
    "permStart",
    "permEnd",
)
# Elements the model keeps, so leaving one of them is a step up.
_STEPS = frozenset({"tbl", "tr", "tc", "sdt"})
# Elements whose content the reader takes as if they were not there.
_FLAT = frozenset({"sdtContent", "customXml", "ins", "del", "smartTag", "moveTo", "moveFrom"})


def _local(el: Any) -> str:
    return ET.QName(el.tag).localname if isinstance(el.tag, str) else ""


def _marks(root: Any) -> list[Any]:
    return list(root.iter(*(f"{{*}}{name}" for name in _MARKS)))


def _in_paragraph(mark: Any) -> bool:
    """True for inline content. That takes in text boxes, whose XML is kept as it was read."""
    return any(_local(up) == "p" for up in mark.iterancestors())


def _edge_paragraph(el: Any, last: bool) -> tuple[Any, int] | None:
    """The first or last paragraph of a block, row or cell, and the steps out of ``el``."""
    name = _local(el)
    if name == "p":
        return el, 1
    if name not in _STEPS and name not in _FLAT:
        return None
    for child in el.iterchildren(reversed=last):
        found = _edge_paragraph(child, last)
        if found is not None:
            return found[0], found[1] + (name in _STEPS)
    return None


def _neighbour(mark: Any, before: bool) -> tuple[Any, int] | None:
    for sibling in mark.itersiblings(preceding=before):
        found = _edge_paragraph(sibling, last=before)
        if found is not None:
            return found
    return None


def _groups(marks: list[Any]) -> Iterator[list[Any]]:
    """Marks that directly follow each other, in document order."""
    group: list[Any] = []
    for mark in marks:
        if group and mark.getprevious() is not group[-1]:
            yield group
            group = []
        group.append(mark)
    if group:
        yield group


def tuck_comment_marks(root: Any) -> None:
    """Move the marks between blocks, rows and cells of a story part into paragraphs."""
    outside = [mark for mark in _marks(root) if not _in_paragraph(mark)]
    # Neighbours are looked up first: moving a mark must not change what is next to another.
    moves: list[tuple[list[Any], tuple[Any, int], bool]] = []
    for group in _groups(outside):
        # Ends close what precedes them and starts open what follows. Splitting the group at
        # its first start keeps the order of the marks.
        cut = next((i for i, m in enumerate(group) if _local(m).endswith("Start")), len(group))
        previous, following = _neighbour(group[0], True), _neighbour(group[-1], False)
        for part, after in ((group[:cut], True), (group[cut:], False)):
            target = previous if after else following
            if target is None:
                target, after = (following, False) if after else (previous, True)
            if part and target is not None:
                moves.append((part, target, after))

    heads: dict[Any, int] = {}
    for part, (paragraph, steps), after in moves:
        for mark in part:
            mark.tail = None
            mark.set(LIFT, str(steps if after else -steps))
            if after:
                paragraph.append(mark)
                continue
            if paragraph not in heads:
                has_props = len(paragraph) > 0 and _local(paragraph[0]) == "pPr"
                heads[paragraph] = int(has_props)
            paragraph.insert(heads[paragraph], mark)
            heads[paragraph] += 1


def lift_comment_marks(story: Any) -> None:
    """Put the tucked marks below ``story`` (a body, header or note) back outside.

    An edit may have moved the paragraph to a place with fewer levels; the mark then stops
    directly below the story.
    """
    placed: set[Any] = set()
    for mark in _marks(story):
        lift = int(mark.attrib.pop(LIFT, 0))
        if not lift:
            continue
        anchor = next((up for up in mark.iterancestors() if _local(up) == "p"), None)
        if anchor is None:
            continue
        for _ in range(abs(lift) - 1):
            up = anchor.getparent()
            while _local(up) in _FLAT:
                up = up.getparent()
            if up is story:
                break
            anchor = up
        if lift < 0:
            anchor.addprevious(mark)
        else:
            following = anchor.getnext()
            while following is not None and following in placed:
                anchor, following = following, following.getnext()
            anchor.addnext(mark)
            placed.add(mark)
