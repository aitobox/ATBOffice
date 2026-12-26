# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Raise the rows of a loaded table to the height of their text, as PowerPoint does on open.

A row's ``h`` is a minimum. The text is wrapped to the width of its cell with the fonts it is
drawn with here, which may not be those the file was made with. So a row remembers the height
it was stored with, and :func:`stored_row_height` gives that one back for saving while nobody
has changed the row.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF
from PySide6.QtGui import QFont, QGuiApplication, QTextCharFormat, QTextLayout, QTextOption

from atboffice.modules.presentation.io.pptx_table_styles import DEFAULT_CELL_MARGINS
from atboffice.modules.presentation.models.text import Paragraph, TextBody
from atboffice.utils.font_registry import slide_font_families

_LINE_HEIGHT = 1.2
_DEFAULT_SIZE = 18.0
# Text is laid out this much larger, so that hinting and whole pixels do not matter.
_ZOOM = 10.0
# No letter is wider than this, in em; shorter text needs no layout to be known to fit.
_WIDEST_LETTER = 1.3
_TOLERANCE = 0.005


def _line_count(para: Paragraph, size: float, width: float) -> int:
    """The lines ``para`` takes in ``width`` points."""
    text = para.plain_text.replace("\n", "\u2028")
    breaks = text.count("\u2028")
    longest = max((len(part) for part in text.split("\u2028")), default=0)
    spaced = any(run.spc for run in para.runs)
    if QGuiApplication.instance() is None or (
        not spaced and longest * size * _WIDEST_LETTER <= width
    ):
        return breaks + 1  # there are no fonts to measure with, or there is no need to

    formats: list[QTextLayout.FormatRange] = []
    start = 0
    base = QFont()
    for run in para.runs:
        font = QFont()
        font.setFamilies(slide_font_families(run.font or "Arial"))
        font.setPixelSize(max(1, round((run.size or size) * _ZOOM)))
        font.setBold(run.bold)
        font.setItalic(run.italic)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        if run.spc:
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, run.spc * _ZOOM)
        piece = QTextLayout.FormatRange()
        piece.start, piece.length = start, len(run.text)
        piece.format = QTextCharFormat()
        piece.format.setFont(font)
        formats.append(piece)
        if not start:
            base = font
        start += len(run.text)
    layout = QTextLayout(text, base)
    layout.setFormats(formats)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    count = 0
    layout.beginLayout()
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(max(1.0, width) * _ZOOM)
        line.setPosition(QPointF(0.0, 0.0))
        count += 1
    layout.endLayout()
    return max(1, count)


def _line_height(para: Paragraph, size: float) -> float:
    spacing = para.props.get("lnSpc") or {}
    if spacing.get("pts") is not None:
        return float(spacing["pts"])
    return size * _LINE_HEIGHT * float(spacing.get("pct") or 100.0) / 100.0


def _text_height(
    body: TextBody, width: float | None, styles: tuple[dict[int, dict[str, Any]], ...]
) -> float:
    total = 0.0
    for para in body.paragraphs or []:
        style = next((s[para.level] for s in styles if s.get(para.level)), {})
        sizes = [float(r.size) for r in para.runs if r.size and r.text.strip()]
        size = max(sizes) if sizes else 0.0
        size = size or float(para.end_props.get("sz") or style.get("sz", _DEFAULT_SIZE))
        lines = 1
        if width is not None and body.wrap and not body.vert:
            indent = para.props.get("marL")
            taken = float(indent) if isinstance(indent, (int, float)) else 0.0
            lines = _line_count(para, size, max(1.0, width - max(0.0, taken)))
        total += lines * _line_height(para, size)
        gaps = (para.props.get(name) for name in ("spcBef", "spcAft"))
        total += sum(float(gap["pts"]) for gap in gaps if gap and gap.get("pts") is not None)
    return total


def grow_rows_to_fit_text(
    rows: list[dict[str, Any]],
    default_style: dict[int, dict[str, Any]],
    other_style: dict[int, dict[str, Any]],
    cols: list[float] | None = None,
    table_width: float = 0.0,
) -> None:
    """Raise each row to the height its text needs in columns ``cols``, drawn ``table_width`` wide.

    An empty cell still holds one line of its end-of-paragraph font size. Without ``cols``
    lines are not wrapped. A cell merged over several rows does not raise any of them.
    """
    total = sum(cols or [])
    stretch = table_width / total if table_width > 0.0 and total > 0.0 else 1.0
    for row in rows:
        needed = 0.0
        for at, cell in enumerate(row.get("cells", [])):
            if cell.get("hm") or cell.get("vm") or int(cell.get("rs") or 1) > 1:
                continue
            body = cell.get("tx")
            if not isinstance(body, TextBody):
                continue
            left, top, right, bottom = cell.get("mar") or DEFAULT_CELL_MARGINS
            held = (cols or [])[at : at + max(1, int(cell.get("gs") or 1))]
            width = sum(held) * stretch - left - right if held else None
            text = _text_height(body, width, (other_style, default_style))
            needed = max(needed, text + top + bottom)
        stored = float(row.get("h", 0.0))
        if needed > stored + 0.01:
            row["h"] = round(needed, 2)
            row["read_h"] = [stored, row["h"]]


def stored_row_height(row: dict[str, Any]) -> float:
    """The height to save ``row`` with: the loaded one, unless it was changed since."""
    height = float(row.get("h", 30.0))
    stored, grown = row.get("read_h") or (height, height)
    return float(stored) if abs(height - grown) < _TOLERANCE else height


def grow_frame_to_fit_rows(tbl: dict[str, Any], height: float) -> float:
    """The height of the table's frame: ``height``, or that of its rows if they were raised.

    The frame is what is selected, dragged and clicked, so it must hold every row.
    """
    rows = tbl.get("rows") or []
    total = round(sum(float(row.get("h", 30.0)) for row in rows), 2)
    if total <= height + 0.01 or not any("read_h" in row for row in rows):
        return height
    tbl["read_h"] = [height, total]
    return total


def stored_frame_height(tbl: dict[str, Any], height: float) -> float:
    """The height to save a table's frame with: the loaded one, unless it was changed since."""
    stored, grown = tbl.get("read_h") or (height, height)
    return float(stored) if abs(height - grown) < _TOLERANCE else height


__all__ = ["grow_frame_to_fit_rows", "grow_rows_to_fit_text"]
__all__ += ["stored_frame_height", "stored_row_height"]
