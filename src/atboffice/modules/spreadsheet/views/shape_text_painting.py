# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Drawing shape text whose runs differ in font, size or colour (#878), hold equations, or
have an underline or letters set closer together or further apart."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any
from unicodedata import bidirectional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QTextCharFormat,
    QTextLayout,
    QTextLine,
    QTextOption,
)

from atboffice.drawing.text_underline import paint_underline


def run_font(run: dict[str, Any], dpi: float) -> QFont:
    """The font of a run, sized in 96-dpi sheet pixels like the rest of a shape's text."""
    font = QFont(run["family"])
    font.setPointSizeF(max(1.0, float(run["size"])) * 96.0 / float(dpi or 96))
    font.setBold(bool(run["bold"]))
    font.setItalic(bool(run["italic"]))
    if run.get("spacing"):
        # Qt takes pixels here, whatever the screen's DPI: sheet pixels are 96 to the inch.
        spacing = float(run["spacing"]) * 96.0 / 72.0
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return font


def _layout(line: dict[str, Any], default: QFont, width: float | None, dpi: float) -> QTextLayout:
    """``line`` broken into rows of ``width`` (one row when None)."""
    runs = line["runs"]
    # Within a paragraph only the line separator breaks a line here.
    text = "".join(r["text"] for r in runs).replace("\n", "\u2028")
    layout = QTextLayout(text, run_font(runs[0], dpi) if runs else default)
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


@lru_cache(maxsize=64)
def _equation(xml: str, size: float) -> Any:
    """The equation of a run laid out in 96-dpi pixels for a font of ``size`` points."""
    from atboffice.modules.writer.layout.math_layout import layout_math_item
    from atboffice.modules.writer.models.omml import parse_omml

    item = parse_omml(xml)
    # The layout is in the unit of its font size: points become pixels here.
    item.font_size = size * 96.0 / 72.0
    layout_math_item(item)
    return item


@dataclass
class _Row:
    """One row of a line with equations: its pieces are (run, text or equation, width)."""

    align: str
    pieces: list[tuple[dict[str, Any], Any, float]] = field(default_factory=list)
    width: float = 0.0
    ascent: float = 0.0
    descent: float = 0.0

    def add(self, run: dict[str, Any], what: Any, width: float, up: float, down: float) -> None:
        self.pieces.append((run, what, width))
        self.width += width
        self.ascent = max(self.ascent, up)
        self.descent = max(self.descent, down)


def _has_equation(line: dict[str, Any]) -> bool:
    return any(run.get("math") for run in line["runs"])


def _equation_rows(line: dict[str, Any], width: float | None, dpi: float) -> list[_Row]:
    """The rows of a line with equations. An ``m:oMathPara`` has a row of its own, placed
    by its ``m:jc``; other equations stand among the words, as in Office."""
    rows = [_Row(line["align"])]
    for run in line["runs"]:
        if run.get("math"):
            item = _equation(run["math"], float(run["size"]))
            if item.display:
                rows.append(_Row(item.jc if item.jc in ("left", "right") else "center"))
            elif width is not None and rows[-1].pieces and rows[-1].width + item.width > width:
                rows.append(_Row(line["align"]))
            rows[-1].add(run, item, item.width, item.ascent, item.descent)
            if item.display:
                rows.append(_Row(line["align"]))
            continue
        metrics = QFontMetricsF(run_font(run, dpi))
        for word in re.findall(r"\s*\S+|\s+$", run["text"]):
            taken = metrics.horizontalAdvance(word)
            if width is not None and rows[-1].pieces and rows[-1].width + taken > width:
                rows.append(_Row(line["align"]))
                word = word.lstrip()
                taken = metrics.horizontalAdvance(word)
            rows[-1].add(run, word, taken, metrics.ascent(), metrics.descent())
    return [row for row in rows if row.pieces]


def _paint_equation_row(painter: QPainter, row: _Row, x: float, y: float, dpi: float) -> None:
    from atboffice.modules.writer.layout.math_layout import paint_math

    baseline = y + row.ascent
    for run, what, width in row.pieces:
        color = QColor(run["color"])
        if isinstance(what, str):
            painter.setFont(run_font(run, dpi))
            painter.setPen(color)
            painter.drawText(QPointF(x, baseline), what)
            if run.get("underline"):
                spaces = 0 if run["underline"] != "words" else len(what) - len(what.lstrip())
                skip = painter.fontMetrics().horizontalAdvance(what[:spaces])
                _underline(painter, run, x + skip, x + width, baseline, dpi)
        else:
            scale = 72.0 / float(dpi or 96)
            paint_math(painter, what, x, baseline, font_dpi_scale=scale, color=color)
        x += width


def natural_width(lines: list[dict[str, Any]], default: QFont, dpi: float) -> float:
    """Width of the widest line when nothing wraps."""
    widths = [0.0]
    for line in lines:
        if _has_equation(line):
            widths += [row.width for row in _equation_rows(line, None, dpi)]
            continue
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


def _underline(
    painter: QPainter, run: dict[str, Any], x1: float, x2: float, baseline: float, dpi: float
) -> None:
    color = QColor(run.get("underline_color") or run["color"])
    metrics = QFontMetricsF(run_font(run, dpi), painter.device())
    em = max(1.0, float(run["size"])) * 96.0 / 72.0
    paint_underline(painter, run["underline"], x1, x2, baseline, em, metrics, color)


def _stretches(
    row: QTextLine, lo: int, hi: int, *, mixed: bool, gap: float
) -> list[tuple[float, float]]:
    """Where the characters ``lo`` to ``hi`` of ``row`` are, from left to right.

    They are in one piece, unless right-to-left letters are ``mixed`` in: then the glyphs
    tell, which stand up to ``gap`` pixels apart.
    """
    if not mixed:
        x1, x2 = sorted((row.cursorToX(lo)[0], row.cursorToX(hi)[0]))
        return [(x1, x2)]
    glyphs: list[tuple[float, float]] = []
    for run in row.glyphRuns(lo, hi - lo):
        advances = run.rawFont().advancesForGlyphIndexes(run.glyphIndexes())
        for at, advance in zip(run.positions(), advances, strict=True):
            glyphs.append((at.x(), at.x() + advance.x()))
    out: list[tuple[float, float]] = []
    for x1, x2 in sorted(glyphs):
        if out and x1 <= out[-1][1] + gap:
            out[-1] = (out[-1][0], max(out[-1][1], x2))
        else:
            out.append((x1, x2))
    return out


def _paint_underlines(
    painter: QPainter, line: dict[str, Any], row: QTextLine, origin: QPointF, last: bool, dpi: float
) -> None:
    """Draw the underlines of the runs in ``row``, the ``last`` one of ``line`` or not."""
    mixed = any(bidirectional(ch) in ("R", "AL") for run in line["runs"] for ch in run["text"])
    start = 0
    for run in line["runs"]:
        begin = start
        start += len(run["text"].encode("utf-16-le")) // 2
        if not run.get("underline"):
            continue
        gap = 1.0 + max(0.0, float(run.get("spacing") or 0.0)) * 96.0 / 72.0
        spans = [(begin, start)]
        if run["underline"] == "words":
            text = run["text"]
            spans = [
                tuple(begin + len(text[:at].encode("utf-16-le")) // 2 for at in m.span())
                for m in re.finditer(r"\S+", text)
            ]
        for lo, hi in spans:
            lo, hi = max(lo, row.textStart()), min(hi, row.textStart() + row.textLength())
            if hi <= lo:
                continue
            baseline = origin.y() + row.y() + row.ascent()
            for x1, x2 in _stretches(row, lo, hi, mixed=mixed, gap=gap):
                if not last:  # the space a row was broken at hangs over its end
                    x2 = min(x2, row.naturalTextWidth())
                _underline(painter, run, origin.x() + x1, origin.x() + x2, baseline, dpi)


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
    width = rect.width() if wrap else None
    layouts = [
        _equation_rows(line, width, dpi)
        if _has_equation(line)
        else _layout(line, default, width, dpi)
        for line in lines
    ]
    height = 0.0
    for layout in layouts:
        if isinstance(layout, list):
            height += sum(row.ascent + row.descent for row in layout)
        else:
            height += sum(layout.lineAt(i).height() for i in range(layout.lineCount()))
    y = rect.top()
    if flags & int(Qt.AlignmentFlag.AlignVCenter):
        y += (rect.height() - height) / 2.0
    elif flags & int(Qt.AlignmentFlag.AlignBottom):
        y += rect.height() - height
    for line, layout in zip(lines, layouts, strict=True):
        if isinstance(layout, list):
            for words in layout:
                spare = rect.width() - words.width
                shift = {"center": spare / 2.0, "right": spare}.get(words.align, 0.0)
                _paint_equation_row(painter, words, rect.left() + max(0.0, shift), y, dpi)
                y += words.ascent + words.descent
            continue
        for i in range(layout.lineCount()):
            row = layout.lineAt(i)
            spare = rect.width() - row.naturalTextWidth()
            shift = {"center": spare / 2.0, "right": spare}.get(line["align"], 0.0)
            origin = QPointF(rect.left() + shift, y)
            _paint_underlines(painter, line, row, origin, i == layout.lineCount() - 1, dpi)
            _paint_styled_runs(painter, line, layout, row, origin)
            row.draw(painter, origin)
        if layout.lineCount():
            last = layout.lineAt(layout.lineCount() - 1)
            y += last.y() + last.height()
