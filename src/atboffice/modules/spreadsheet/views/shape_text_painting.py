# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Drawing shape text whose runs differ in font, size or colour (#878)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QTextCharFormat,
    QTextLayout,
    QTextLine,
    QTextOption,
)


def run_font(run: dict[str, Any], dpi: float) -> QFont:
    """The font of a run, sized in 96-dpi sheet pixels like the rest of a shape's text."""
    font = QFont(run["family"])
    font.setPointSizeF(max(1.0, float(run["size"])) * 96.0 / float(dpi or 96))
    font.setBold(bool(run["bold"]))
    font.setItalic(bool(run["italic"]))
    return font


def _layout(line: dict[str, Any], default: QFont, width: float | None, dpi: float) -> QTextLayout:
    """``line`` broken into rows of ``width`` (one row when None)."""
    runs = line["runs"]
    layout = QTextLayout(
        "".join(r["text"] for r in runs), run_font(runs[0], dpi) if runs else default
    )
    option = QTextOption()
    option.setWrapMode(
        QTextOption.WrapMode.NoWrap
        if width is None
        else QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere
    )
    layout.setTextOption(option)
    ranges = []
    start = 0
    for run in runs:
        span = QTextLayout.FormatRange()
        span.start = start
        # Qt counts UTF-16 units; a character past the BMP takes two.
        span.length = len(run["text"].encode("utf-16-le")) // 2
        fmt = QTextCharFormat()
        fmt.setFont(run_font(run, dpi))
        # Letters with WordArt styling are painted as outlines instead (_paint_styled_runs).
        fmt.setForeground(QColor(0, 0, 0, 0) if run.get("effects") else QColor(run["color"]))
        span.format = fmt
        ranges.append(span)
        start += span.length
    layout.setFormats(ranges)
    layout.beginLayout()
    y = 0.0
    while (row := layout.createLine()).isValid():
        row.setLineWidth(1e6 if width is None else width)
        row.setPosition(QPointF(0.0, y))
        y += row.height()
    layout.endLayout()
    return layout


def natural_width(lines: list[dict[str, Any]], default: QFont, dpi: float) -> float:
    """Width of the widest line when nothing wraps."""
    widths = [0.0]
    for line in lines:
        layout = _layout(line, default, None, dpi)
        widths += [layout.lineAt(i).naturalTextWidth() for i in range(layout.lineCount())]
    return max(widths)


def _paint_styled_runs(
    painter: QPainter, line: dict[str, Any], layout: QTextLayout, row: QTextLine, origin: QPointF
) -> None:
    """Draw the runs of ``row`` that have WordArt styling."""
    from atboffice.drawing.text_painter import paint_text_path

    start = 0
    for run in line["runs"]:
        end = start + len(run["text"].encode("utf-16-le")) // 2
        first = max(start, row.textStart())
        count = min(end, row.textStart() + row.textLength()) - first
        start = end
        if not run.get("effects") or count <= 0:
            continue
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        for glyphs in layout.glyphRuns(first, count):
            face = glyphs.rawFont()
            for index, at in zip(glyphs.glyphIndexes(), glyphs.positions(), strict=True):
                path.addPath(face.pathForGlyph(index).translated(origin + at))
        baseline = origin.y() + row.y() + row.ascent()
        paint_text_path(painter, path, run["effects"], run["color"], baseline)


def paint_text_lines(
    painter: QPainter,
    lines: list[dict[str, Any]],
    rect: QRectF,
    default: QFont,
    *,
    flags: int,
    dpi: float,
) -> None:
    """Draw ``lines`` in ``rect``: vertical alignment and wrapping from ``flags``."""
    wrap = bool(flags & int(Qt.TextFlag.TextWordWrap))
    layouts = [_layout(line, default, rect.width() if wrap else None, dpi) for line in lines]
    height = sum(layout.lineAt(i).height() for layout in layouts for i in range(layout.lineCount()))
    y = rect.top()
    if flags & int(Qt.AlignmentFlag.AlignVCenter):
        y += (rect.height() - height) / 2.0
    elif flags & int(Qt.AlignmentFlag.AlignBottom):
        y += rect.height() - height
    for line, layout in zip(lines, layouts, strict=True):
        for i in range(layout.lineCount()):
            row = layout.lineAt(i)
            spare = rect.width() - row.naturalTextWidth()
            shift = {"center": spare / 2.0, "right": spare}.get(line["align"], 0.0)
            _paint_styled_runs(painter, line, layout, row, QPointF(rect.left() + shift, y))
            row.draw(painter, QPointF(rect.left() + shift, y))
        if layout.lineCount():
            last = layout.lineAt(layout.lineCount() - 1)
            y += last.y() + last.height()
