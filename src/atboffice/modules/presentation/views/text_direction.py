# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Right-to-left paragraphs (``a:pPr rtl="1"``) as Qt lays them out (#1078).

A right-to-left paragraph starts at the right: its margin, indent, bullet and tab stops count
from there. Its alignment is still the side of the box the file names. Qt turns the alignment
over for such a paragraph unless told not to, keeps its margins on their sides, and takes a
tab stop for the text before it to be one for the text after it.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextBlockFormat, QTextOption

_MIRRORED = {
    QTextOption.TabType.LeftTab: QTextOption.TabType.RightTab,
    QTextOption.TabType.RightTab: QTextOption.TabType.LeftTab,
}


def is_right_to_left(fmt: QTextBlockFormat) -> bool:
    """True when the paragraph itself runs right to left, whatever its letters do."""
    return bool(fmt.layoutDirection() == Qt.LayoutDirection.RightToLeft)


def start_margin(fmt: QTextBlockFormat) -> float:
    """The margin at the side the paragraph starts."""
    return float(fmt.rightMargin() if is_right_to_left(fmt) else fmt.leftMargin())


def set_start_margin(fmt: QTextBlockFormat, margin: float, right_to_left: bool) -> None:
    """Set the margin at the side a paragraph of that direction starts."""
    if right_to_left:
        fmt.setRightMargin(margin)
    else:
        fmt.setLeftMargin(margin)


def fix_alignment(fmt: QTextBlockFormat) -> None:
    """Keep the alignment of a right-to-left paragraph on the side it names."""
    if is_right_to_left(fmt):
        fmt.setAlignment(fmt.alignment() | Qt.AlignmentFlag.AlignAbsolute)


def apply_direction(fmt: QTextBlockFormat, right_to_left: bool | None) -> None:
    """Turn over a finished left-to-right format for a right-to-left paragraph."""
    if not right_to_left:
        return
    margin = fmt.leftMargin()
    fmt.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    fmt.setLeftMargin(0.0)
    fmt.setRightMargin(margin)
    fix_alignment(fmt)
    tabs = fmt.tabPositions()
    for tab in tabs:
        tab.type = _MIRRORED.get(tab.type, tab.type)
    if tabs:
        fmt.setTabPositions(tabs)


__all__ = ["apply_direction", "fix_alignment", "is_right_to_left"]
__all__ += ["set_start_margin", "start_margin"]
