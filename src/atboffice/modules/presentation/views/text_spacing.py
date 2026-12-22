# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Character spacing (``a:rPr spc``) and distributed paragraphs (``algn="dist"``)."""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import (
    QFont,
    QTextBlock,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)

PROP_TEXT_SPC = QTextFormat.Property.UserProperty + 60
PROP_PARA_DIST = QTextFormat.Property.UserProperty + 61

# Room left on a distributed line, so rounding never pushes its last character down.
_DIST_SLACK = 0.5


def apply_letter_spacing(char_fmt: QTextCharFormat, spc: float | None, scale: float = 1.0) -> None:
    """Space a run's characters by ``spc`` points, remembering the value for saving."""
    if spc is None:
        return
    char_fmt.setProperty(PROP_TEXT_SPC, float(spc))
    if spc:
        char_fmt.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
        char_fmt.setFontLetterSpacing(float(spc) * scale)


def letter_spacing_from_format(cf: QTextCharFormat) -> float | None:
    """The run spacing stored by :func:`apply_letter_spacing`, or None."""
    return float(cf.property(PROP_TEXT_SPC)) if cf.hasProperty(PROP_TEXT_SPC) else None


def mark_distributed(block_fmt: QTextBlockFormat, algn: Any) -> None:
    """Note on a block that its paragraph is distributed (Qt has no such alignment)."""
    block_fmt.setProperty(PROP_PARA_DIST, algn == "dist")


def is_distributed(block_fmt: QTextBlockFormat) -> bool:
    return bool(block_fmt.property(PROP_PARA_DIST))


def _spread(block: QTextBlock, start: int, end: int, extra: float) -> None:
    """Add ``extra`` after each character of ``block`` in ``[start, end)``."""
    pieces: list[tuple[int, int, float]] = []
    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        lo = max(start, frag.position() - block.position())
        hi = min(end, frag.position() - block.position() + frag.length())
        if lo < hi:
            pieces.append((lo, hi, frag.charFormat().fontLetterSpacing()))
        it += 1
    for lo, hi, own in pieces:
        fmt = QTextCharFormat()
        fmt.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
        fmt.setFontLetterSpacing(own + extra)
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + lo)
        cursor.setPosition(block.position() + hi, QTextCursor.MoveMode.KeepAnchor)
        cursor.mergeCharFormat(fmt)


def distribute_lines(doc: QTextDocument) -> None:
    """Stretch every line of the distributed paragraphs across the full text width.

    PowerPoint spreads the characters themselves, on the last line too, and puts the
    first and last one on the edges of the text box.
    """
    doc.size()  # lay the document out so its lines exist
    todo: list[tuple[int, int, int, float]] = []
    block = doc.begin()
    while block.isValid():
        if is_distributed(block.blockFormat()):
            layout = block.layout()
            text = block.text()
            for i in range(layout.lineCount()):
                line = layout.lineAt(i)
                start = line.textStart()
                shown = text[start : start + line.textLength()].rstrip()
                gaps = len(shown) - 1
                room = line.width() - line.naturalTextWidth() - _DIST_SLACK
                if gaps < 1 or room <= 0.0 or "\t" in shown:
                    continue
                todo.append((block.blockNumber(), start, start + gaps, room / gaps))
        block = block.next()
    for number, start, end, extra in todo:
        _spread(doc.findBlockByNumber(number), start, end, extra)
