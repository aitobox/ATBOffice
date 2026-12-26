# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paragraph tab stops (``a:tabLst``) as Qt lays them out.

DrawingML measures a tab stop from the edge of the text box; Qt measures it from where
the paragraph's first line starts. A decimal stop with no decimal point in its text ends
the text at the stop in PowerPoint, while Qt's delimiter tab would start it there.
"""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtGui import QTextBlock, QTextCursor, QTextDocument, QTextLine, QTextOption

from atboffice.modules.presentation.models.text import TabStop

DECIMAL_POINT = "."
_LINE_BREAKS = "\u2028\n"

_QT_TYPES = {
    "l": QTextOption.TabType.LeftTab,
    "ctr": QTextOption.TabType.CenterTab,
    "r": QTextOption.TabType.RightTab,
    "dec": QTextOption.TabType.DelimiterTab,
}


def qt_tab_positions(
    stops: Iterable[TabStop], mar_l: float, indent: float, *, bullet_prefix: bool = False
) -> list[QTextOption.Tab]:
    """Tab positions for a paragraph whose first line starts at ``mar_l + indent``.

    ``bullet_prefix`` says the text starts with its bullet and a tab, which leads to the
    left margin whatever stops lie before it.
    """
    origin = mar_l + indent
    tabs: list[QTextOption.Tab] = []
    if bullet_prefix:
        lead = mar_l - origin
        tabs.append(QTextOption.Tab(lead if lead > 0 else mar_l, _QT_TYPES["l"]))
    first = max(origin, mar_l) if bullet_prefix else origin
    for stop in sorted(stops, key=lambda s: s.pos_pt):
        if stop.pos_pt > first:
            tabs.append(QTextOption.Tab(stop.pos_pt - origin, _QT_TYPES[stop.algn], DECIMAL_POINT))
    return tabs


def settle_decimal_tabs(doc: QTextDocument) -> None:
    """End the text at a decimal stop where it has no decimal point, as PowerPoint does."""
    block = doc.begin()
    while block.isValid():
        if any(t.type == _QT_TYPES["dec"] for t in block.blockFormat().tabPositions()):
            _settle_block(doc, block)
        block = block.next()


def _settle_block(doc: QTextDocument, block: QTextBlock) -> None:
    text = block.text()
    for index, char in enumerate(text):
        if char != "\t":
            continue
        doc.size()  # Lays the document out; an earlier stop may just have changed.
        line = block.layout().lineForTextPosition(index)
        if not line.isValid():
            continue
        fmt = block.blockFormat()
        tabs = fmt.tabPositions()
        reached = line_cursor_x(line, index) - line.x()
        hit = next((i for i, tab in enumerate(tabs) if tab.position > reached), None)
        if hit is None or tabs[hit].type != _QT_TYPES["dec"]:
            continue
        end = index + 1
        while end < len(text) and text[end] not in "\t" + _LINE_BREAKS:
            end += 1
        if DECIMAL_POINT not in text[index + 1 : end]:
            tabs[hit] = QTextOption.Tab(tabs[hit].position, _QT_TYPES["r"])
            fmt.setTabPositions(tabs)
            cursor = QTextCursor(block)
            cursor.joinPreviousEditBlock()  # part of filling the document, not an edit
            cursor.setBlockFormat(fmt)
            cursor.endEditBlock()


def line_cursor_x(line: QTextLine, index: int) -> float:
    """The x of the cursor before character ``index`` of the block, on ``line``."""
    x = line.cursorToX(index)
    return float(x[0] if isinstance(x, tuple) else x)


__all__ = ["DECIMAL_POINT", "line_cursor_x", "qt_tab_positions", "settle_decimal_tabs"]
