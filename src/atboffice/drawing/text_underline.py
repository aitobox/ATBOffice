# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The underlines of DrawingML text (``a:rPr/@u``), for Lectern and Ledger.

Qt draws a plain underline only; heavy, double, compound, dashed and wavy ones are
painted here, just below the baseline.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen

# Each pattern: the bands top to bottom as (relative width, drawn?) and the whole
# group's width in multiples of the font's plain underline width.
STROKES: dict[str, tuple[tuple[tuple[float, bool], ...], float]] = {
    "heavy": (((1.0, True),), 2.0),
    "dbl": (((1.0, True), (1.0, False), (1.0, True)), 3.0),
    "thickThin": (((2.0, True), (1.0, False), (1.0, True)), 3.0),
    "thinThick": (((1.0, True), (1.0, False), (2.0, True)), 3.0),
    "tri": (((1.0, True), (1.0, False), (2.0, True), (1.0, False), (1.0, True)), 4.0),
}
_SINGLE = (((1.0, True),), 1.0)

#: Width of a plain underline in ems, from Excel 2010's double and heavy ones (#1288).
_WEIGHT = 0.05

# Dashes and gaps in multiples of the plain underline width, heavy or not. The long dash is
# measured on Excel 2010's picture of ``dashLongHeavy`` (#1288).
_DASHES: dict[str, tuple[float, ...]] = {
    "dotted": (2.0, 2.0),
    "dash": (5.0, 3.0),
    "dashLong": (9.5, 5.5),
    "dotDash": (5.0, 2.5, 2.0, 2.5),
    "dotDotDash": (5.0, 2.5, 2.0, 2.5, 2.0, 2.5),
}


def paint_underline_bands(
    painter: QPainter,
    kind: str,
    x1: float,
    x2: float,
    top: float,
    base_w: float,
    color: QColor,
    dashes: tuple[float, ...] = (),
) -> None:
    """The straight strokes of ``kind`` (a key of ``STROKES``, else one plain line).

    They hang from ``top``; a plain underline is ``base_w`` wide.
    """
    bands, group = STROKES.get(kind, _SINGLE)
    unit = base_w * group / sum(w for w, _ in bands)
    y = top
    for rel_w, drawn in bands:
        w = unit * rel_w
        if drawn:
            pen = QPen(color, w)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            if dashes:
                pen.setDashPattern([d * base_w / w for d in dashes])
            painter.setPen(pen)
            painter.drawLine(QPointF(x1, y + w / 2.0), QPointF(x2, y + w / 2.0))
        y += w


def paint_underline(
    painter: QPainter,
    style: str,
    x1: float,
    x2: float,
    baseline: float,
    em: float,
    fm: QFontMetricsF,
    color: QColor,
) -> None:
    """The underline ``style`` (``ST_TextUnderlineType``) below text from ``x1`` to ``x2``.

    ``em`` is the size of the font of ``fm``. Whatever its weight, the line is centred on
    the place the font has for one, as in Excel 2010 (#1288). ``words`` is a plain line:
    leaving out the spaces is up to the caller.
    """
    if not style or style == "none" or x2 <= x1:
        return
    base_w = max(1.0, _WEIGHT * em)
    middle = baseline + fm.underlinePos()
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if style.startswith("wavy"):
        _paint_waves(painter, style, x1, x2, baseline, middle, base_w, color)
    else:
        # "dottedHeavy", "dashHeavy", "dashLongHeavy", "dotDashHeavy"...
        dashes = _DASHES.get(style.removesuffix("Heavy"), ())
        kind = "heavy" if style.endswith("Heavy") else style
        group = STROKES.get(kind, _SINGLE)[1] * base_w
        top = max(baseline + 1.0, middle - group / 2.0)
        paint_underline_bands(painter, kind, x1, x2, top, base_w, color, dashes)
    painter.restore()


def _paint_waves(
    painter: QPainter,
    style: str,
    x1: float,
    x2: float,
    baseline: float,
    middle: float,
    base_w: float,
    color: QColor,
) -> None:
    width = base_w * (2.0 if style == "wavyHeavy" else 1.0)
    height, half = 1.5 * base_w, 3.0 * base_w
    first = max(baseline + (height + width) / 2.0, middle)
    rows = [first, first + half] if style == "wavyDbl" else [first]
    # The last wave ends with the text.
    painter.setClipRect(
        QRectF(x1, baseline, x2 - x1, rows[-1] + height + width - baseline),
        Qt.ClipOperation.IntersectClip,
    )
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(color, width, c=Qt.PenCapStyle.FlatCap, j=Qt.PenJoinStyle.RoundJoin))
    for y in rows:
        path = QPainterPath(QPointF(x1, y))
        for i in range(math.ceil((x2 - x1) / half)):
            x, bend = x1 + i * half, height * (-1.0 if i % 2 == 0 else 1.0)
            path.quadTo(QPointF(x + half / 2.0, y + bend), QPointF(x + half, y))
        painter.drawPath(path)
