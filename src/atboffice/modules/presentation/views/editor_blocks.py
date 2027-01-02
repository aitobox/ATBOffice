# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paragraphs of the in-place editor, laid out like the text on the slide (#1369).

On the slide a bullet or number is part of its line, with a tab after it. In the editor it is
painted beside the text, so the text starts where that tab would end, and the place of the
bullet is a property of the paragraph. Lines have the height they have on the slide: 1.2 times
the size of the text, whatever the font asks for.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from typing import Any

from PySide6.QtGui import (
    QTextBlock,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)

from atboffice.modules.presentation.views.tab_stops import line_cursor_x, qt_tab_positions
from atboffice.modules.presentation.views.text_direction import start_margin

#: Where the bullet starts, counted from the margin of the text (``a:pPr indent``).
PROP_BULLET_INDENT = QTextFormat.Property.UserProperty + 53

#: Tells the size of a character format on the slide, in points.
SizeOf = Callable[[QTextCharFormat], float]

#: The paragraph's own ``a:pPr`` values as JSON, which the editor keeps beside the text.
PROP_PARA_EXTRA = QTextFormat.Property.UserProperty + 14

_FIXED = QTextBlockFormat.LineHeightTypes.FixedHeight.value


def set_bullet_indent(fmt: QTextBlockFormat, indent: float) -> None:
    """Let the bullet start ``indent`` from the margin, and the text at the margin."""
    fmt.setProperty(PROP_BULLET_INDENT, float(indent))
    fmt.setTextIndent(0.0)


def bullet_start(fmt: QTextBlockFormat) -> float:
    """How far from the side the paragraph starts its bullet stands."""
    indent = fmt.property(PROP_BULLET_INDENT) if fmt.hasProperty(PROP_BULLET_INDENT) else 0.0
    return max(0.0, start_margin(fmt) + float(indent or 0.0))


def _text_start(doc: QTextDocument, block: QTextBlock, prefix: str) -> float:
    """Where the tab after ``prefix`` ends on the slide, from the side of the paragraph."""
    fmt = block.blockFormat()
    margin = start_margin(fmt)
    indent = bullet_start(fmt) - margin
    probe = QTextDocument()
    probe.setDocumentMargin(0.0)
    probe.setDefaultTextOption(doc.defaultTextOption())
    probe_fmt = QTextBlockFormat()
    probe_fmt.setLeftMargin(margin)
    probe_fmt.setTextIndent(indent)
    probe_fmt.setTabPositions(qt_tab_positions((), margin, indent, bullet_prefix=True))
    cursor = QTextCursor(probe)
    cursor.setBlockFormat(probe_fmt)
    cursor.insertText(f"{prefix}\t.", _first_format(block))
    probe.size()  # lays it out
    return line_cursor_x(probe.firstBlock().layout().lineAt(0), len(prefix) + 1)


def clear_wide_bullets(doc: QTextDocument, prefixes: list[str]) -> None:
    """Move the first line of a paragraph past a bullet or number that fills its room."""
    block = doc.begin()
    for prefix in prefixes:
        if not block.isValid():
            return
        if prefix:
            fmt = block.blockFormat()
            past = _text_start(doc, block, prefix) - start_margin(fmt)
            if past > 0.5:
                fmt.setTextIndent(past)
                QTextCursor(block).setBlockFormat(fmt)
        block = block.next()


def _first_format(block: QTextBlock) -> QTextCharFormat:
    it = block.begin()
    return block.charFormat() if it.atEnd() else it.fragment().charFormat()


def _line_height(block: QTextBlock, reduction: float, size_of: SizeOf) -> float:
    """The height a line of ``block`` has on the slide."""
    spacing: Any = None
    extra = block.blockFormat().property(PROP_PARA_EXTRA)
    if isinstance(extra, str) and extra:
        try:
            spacing = json.loads(extra).get("lnSpc")
        except (ValueError, AttributeError):
            spacing = None  # not ours; the text is laid out with the usual spacing
    spacing = spacing if isinstance(spacing, dict) else {}
    first = size_of(_first_format(block))
    if spacing.get("pct") is None and spacing.get("pts") is not None:
        return -1.0  # the same for every size of the text
    share = float(spacing["pct"]) / 100.0 if spacing.get("pct") is not None else 1.0
    if block.layout().lineCount() == 1:  # as ``fit_single_line_heights`` does on the slide
        it = block.begin()
        while not it.atEnd():
            fmt = it.fragment().charFormat()
            if fmt.verticalAlignment() == QTextCharFormat.VerticalAlignment.AlignNormal:
                first = max(first, size_of(fmt))
            it += 1
    return max(4.0, first * max(0.3, share * 1.2 * (1.0 - reduction)))


def fit_line_heights(doc: QTextDocument, reduction: float, size_of: SizeOf) -> None:
    """Give each paragraph the line height of its text, as part of the edit that changed it.

    ``size_of`` tells the size of a character format on the slide, in points. Exact spacing
    (``spcPts``) stays.
    """
    doc.size()  # lays the document out, so that its lines can be counted
    wrong = []
    block = doc.begin()
    while block.isValid():
        height = _line_height(block, reduction, size_of)
        fmt = block.blockFormat()
        off = abs(fmt.lineHeight() - height) > 0.01 or fmt.lineHeightType() != _FIXED
        if height > 0.0 and math.isfinite(height) and off:
            wrong.append((block.blockNumber(), height))
        block = block.next()
    if not wrong:
        return
    cursor = QTextCursor(doc)
    cursor.joinPreviousEditBlock()
    for number, height in wrong:
        fmt = QTextBlockFormat()
        fmt.setLineHeight(height, _FIXED)
        QTextCursor(doc.findBlockByNumber(number)).mergeBlockFormat(fmt)
    cursor.endEditBlock()


__all__ = ["PROP_BULLET_INDENT", "PROP_PARA_EXTRA", "bullet_start", "clear_wide_bullets"]
__all__ += ["fit_line_heights", "set_bullet_indent"]
