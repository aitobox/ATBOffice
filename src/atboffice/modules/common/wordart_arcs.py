# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text that follows an arc: the DrawingML "Follow Path" warps and their guides.

``textArchUp``, ``textArchDown``, ``textCircle`` and ``textButton`` take one guide,
``adj``: the angle, in 60000ths of a degree clockwise from three o'clock, at which the
text starts on the ellipse inscribed in the text box. The arc ends at the mirror image of
that point, across the vertical axis for the arches and the button and across the
horizontal axis for the circle. The text keeps its own size and is only made smaller when
the arc is too short for it.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QFont, QFontMetricsF, QPainterPath, QTransform

_UNITS_PER_DEGREE = 60000.0
_FULL_TURN = 360 * 60000
# Glyphs are outlined at this pixel size and scaled, so sizes need not be whole pixels.
ARC_OUTLINE_PX = 100

DEFAULT_ARC_ADJ: dict[str, float] = {
    "textArchUp": 10800000.0,
    "textArchDown": 0.0,
    "textCircle": 10819354.0,
    "textButton": 10800000.0,
}


def arc_angles(warp: str, adj: float | None = None) -> tuple[float, float]:
    """Start angle and sweep of a follow-path warp, in degrees (positive is clockwise)."""
    if adj is None or not math.isfinite(adj):
        adj = DEFAULT_ARC_ADJ[warp]
    angle = max(0.0, min(_FULL_TURN - 1.0, adj)) / _UNITS_PER_DEGREE
    if warp == "textArchDown":
        start = (180.0 - angle) % 360.0
        return start, -(((start - angle) % 360.0) or 360.0)
    if warp == "textCircle":
        return angle, (2.0 * (180.0 - angle)) % 360.0 or 360.0
    return angle, ((180.0 - 2.0 * angle) % 360.0) or 360.0


def follow_path_curves(
    warp: str, rect: QRectF, adj: float | None = None
) -> list[list[tuple[float, float]]]:
    """The baselines of a follow-path warp: one curve, or a button's top, middle and bottom."""

    def arc(start: float, sweep: float) -> list[tuple[float, float]]:
        steps = max(16, int(abs(sweep)))
        angles = (math.radians(start + sweep * i / steps) for i in range(steps + 1))
        centre = rect.center()
        rx, ry = rect.width() / 2.0, rect.height() / 2.0
        return [(centre.x() + rx * math.cos(a), centre.y() + ry * math.sin(a)) for a in angles]

    start, sweep = arc_angles(warp, adj)
    curves = [arc(start, sweep)]
    if warp == "textButton":
        middle = rect.center().y()
        curves.append([(rect.left(), middle), (rect.right(), middle)])
        curves.append(arc(-start, -sweep))
    return curves


def _lines_per_curve(lines: Sequence[str], curves: int) -> list[str]:
    """Share ``lines`` out over ``curves`` baselines, in order; a baseline holds one line."""
    if curves <= 1:
        return [" ".join(lines)]
    return [*lines[: curves - 1], " ".join(lines[curves - 1 :])]


def follow_path_text(
    lines: Sequence[str],
    font: QFont,
    font_size: float,
    warp: str,
    rect: QRectF,
    guides: Mapping[str, float] | None = None,
    align: str = "l",
) -> QPainterPath:
    """Glyph outlines of ``lines`` standing on the baselines of a follow-path warp."""
    result = QPainterPath()
    lines = [line.strip() for line in lines if line.strip()]
    if not lines or rect.width() <= 0 or rect.height() <= 0 or font_size <= 0:
        return result
    guides = guides or {}
    curves = follow_path_curves(warp, rect, guides.get("adj", guides.get("adj1")))

    outline_font = QFont(font)
    outline_font.setPixelSize(ARC_OUTLINE_PX)
    outline_font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    metrics = QFontMetricsF(outline_font)

    for line, points in zip(_lines_per_curve(lines, len(curves)), curves):
        result.addPath(_line_on_curve(line, points, outline_font, metrics, font_size, align))
    return result


def _curve_length(points: Sequence[tuple[float, float]]) -> float:
    return sum(math.dist(p, q) for p, q in zip(points, points[1:]))


def _line_on_curve(
    line: str,
    points: Sequence[tuple[float, float]],
    outline_font: QFont,
    metrics: QFontMetricsF,
    font_size: float,
    align: str,
) -> QPainterPath:
    """``line`` standing on ``points``, made smaller when they are too short for it."""
    result = QPainterPath()
    if not line:
        return result
    lengths = [0.0]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        lengths.append(lengths[-1] + math.hypot(x1 - x0, y1 - y0))
    total = lengths[-1]
    natural = metrics.horizontalAdvance(line)
    if total <= 0.0 or natural <= 0.0:
        return result
    scale = min(font_size / ARC_OUTLINE_PX, total / natural)
    slack = total - natural * scale
    offset = {"ctr": slack / 2.0, "r": slack}.get(align, 0.0)

    for index, char in enumerate(line):
        if not char.strip():
            continue
        # Advances are taken from the whole line, so kerning is kept.
        left = metrics.horizontalAdvance(line[:index])
        width = metrics.horizontalAdvance(line[: index + 1]) - left
        along = offset + (left + width / 2.0) * scale
        seg = min(max(bisect_right(lengths, along) - 1, 0), len(points) - 2)
        (x0, y0), (x1, y1) = points[seg], points[seg + 1]
        part = (along - lengths[seg]) / ((lengths[seg + 1] - lengths[seg]) or 1.0)
        glyph = QPainterPath()
        glyph.addText(QPointF(-width / 2.0, 0.0), outline_font, char)
        place = QTransform()
        place.translate(x0 + part * (x1 - x0), y0 + part * (y1 - y0))
        place.rotate(math.degrees(math.atan2(y1 - y0, x1 - x0)))
        place.scale(scale, scale)
        result.addPath(place.map(glyph))
    return result


def follow_path_lines(
    lines: Sequence[str],
    font: QFont,
    font_size: float | None,
    warp: str,
    rect: QRectF,
    guides: Mapping[str, float] | None = None,
    align: str = "l",
) -> list[QPainterPath]:
    """The outlines of each line of a DrawingML text body on a follow-path warp.

    The first line of an arch stands on the ellipse of ``rect`` and the others below it, on
    ellipses round the same centre: outside a text that runs along the bottom, inside one that
    runs over the top. A circle and a button hold their lines as :func:`follow_path_text` says.
    With ``font_size`` None the text is as large as its longest line allows (``fromWordArt``).
    """
    lines = [line.strip() for line in lines if line.strip()]
    if not lines or rect.width() <= 0 or rect.height() <= 0:
        return []
    guides = guides or {}
    adj = guides.get("adj", guides.get("adj1"))
    outline_font = QFont(font)
    outline_font.setPixelSize(ARC_OUTLINE_PX)
    outline_font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    metrics = QFontMetricsF(outline_font)
    line_height = metrics.lineSpacing() / ARC_OUTLINE_PX
    arch = warp in ("textArchUp", "textArchDown")
    if not arch:
        lines = _lines_per_curve(lines, len(follow_path_curves(warp, rect, adj)))
    outwards = 1.0 if warp == "textArchDown" else -1.0
    # Lines stacked inside an arch must leave some of its ellipse to stand on.
    deepest = min(rect.width(), rect.height()) * 0.45

    def curves_at(size: float) -> list[list[tuple[float, float]]]:
        if not arch:
            return follow_path_curves(warp, rect, adj)
        curves = []
        for index in range(len(lines)):
            grow = max(-deepest, outwards * index * line_height * size)
            box = rect.adjusted(-grow, -grow, grow, grow)
            curves.append(follow_path_curves(warp, box, adj)[0])
        return curves

    if font_size is None:
        naturals = [metrics.horizontalAdvance(line) / ARC_OUTLINE_PX for line in lines]

        def fits(size: float) -> bool:
            return all(n * size <= _curve_length(c) for n, c in zip(naturals, curves_at(size)))

        # Short text must not grow past the middle of the shape either.
        inside = len(lines) - 1 if arch and outwards < 0 else 1
        low, high = 0.0, deepest / (line_height * max(1, inside))
        for _ in range(24):
            size = (low + high) / 2.0
            low, high = (size, high) if fits(size) else (low, size)
        font_size = low
    if font_size <= 0:
        return []
    return [
        _line_on_curve(line, points, outline_font, metrics, font_size, align)
        for line, points in zip(lines, curves_at(font_size))
        if line
    ]


__all__ = [
    "ARC_OUTLINE_PX",
    "DEFAULT_ARC_ADJ",
    "arc_angles",
    "follow_path_curves",
    "follow_path_lines",
    "follow_path_text",
]
