# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""WordArt text that fills its box, as Office draws a text path with ``fitshape``.

The text is stretched to the box whatever its font size. Along the arches, the circle and
the button the letters stand on the curve (:mod:`wordart_arcs`), inset so that they stay in
the box. Every other preset bends the text between a top and a bottom edge. The presets have
their DrawingML names; the default edges are those of the Office shape types 136 to 175.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QFont, QFontMetricsF, QPainterPath, QPolygonF, QTransform

from atboffice.modules.common.wordart_arcs import (
    ARC_OUTLINE_PX,
    DEFAULT_ARC_ADJ,
    follow_path_curves,
    follow_path_text,
)
from atboffice.utils.font_registry import document_font_families

#: Pixel size the flat text is outlined at before it is fitted.
_OUTLINE_PX = 200
#: Ascent and descent of East Asian text in em, as in SimSun and MS Mincho. Fonts standing in
#: for them have taller lines, which would flatten the characters.
_EAST_ASIAN_LINE = (0.86, 0.14)
#: Most of the box the letters on a curve may take up at each side.
_MAX_INSET = 0.3
#: Longest piece of an outline that is bent as a straight line, as a part of the box.
_STEP = 0.02

#: Maps a point of the flat text, both coordinates 0..1, into the box, also 0..1.
Warp = Callable[[float, float], tuple[float, float]]
#: Height of an edge at 0..1 along the box, for the adjustment ``a``.
Edge = Callable[[float, float], float]


def _arc(u: float) -> float:
    """Half an ellipse: 0 at both ends, 1 in the middle."""
    return math.sqrt(max(0.0, 1.0 - (2.0 * u - 1.0) ** 2))


def _sag(u: float) -> float:
    """A parabola: 0 at both ends, 1 in the middle."""
    return 4.0 * u * (1.0 - u)


def _peak(u: float) -> float:
    """A gable: 0 at both ends, 1 in the middle."""
    return 1.0 - abs(2.0 * u - 1.0)


def _plateau(u: float) -> float:
    return min(1.0, 3.0 * min(u, 1.0 - u))


def _wave(turns: float) -> tuple[Edge, Edge]:
    """``turns`` waves; negative ones start downwards."""

    def swing(u: float, a: float) -> float:
        return a * math.copysign(1.0, turns) * math.sin(2.0 * math.pi * abs(turns) * u)

    return (lambda u, a: a - swing(u, a), lambda u, a: 1.0 - a - swing(u, a))


def _cubic(p0: float, p1: float, p2: float, p3: float) -> Edge:
    """A Bezier curve with its control points at a third and two thirds of the width.

    Its heights are parts of the adjustment.
    """

    def height(u: float, a: float) -> float:
        v = 1.0 - u
        a = min(a, _MAX_CURVE)
        return a * (v**3 * p0 + 3.0 * v * v * u * p1 + 3.0 * v * u * u * p2 + u**3 * p3)

    return height


def _flat_top(_u: float, _a: float) -> float:
    return 0.0


def _flat_bottom(_u: float, _a: float) -> float:
    return 1.0


_WAVE1, _WAVE2, _WAVE3, _WAVE4 = _wave(1), _wave(-1), _wave(2), _wave(-2)
_SLANT_UP: tuple[Edge, Edge] = (lambda u, a: a * (1.0 - u), lambda u, a: 1.0 - a * u)
_SLANT_DOWN: tuple[Edge, Edge] = (lambda u, a: a * u, lambda u, a: 1.0 - a * (1.0 - u))

#: The largest adjustment of the "Curve" presets.
_MAX_CURVE = 0.56338
_CURVE_DOWN_TOP = _cubic(0.0, 0.75, 1.25, 1.0)
_CURVE_SAG = _cubic(-0.375, 0.125, 0.125, -0.375)

#: Preset -> (default adjustment, top edge, bottom edge).
_EDGES: dict[str, tuple[float, Edge, Edge]] = {
    "textStop": (
        0.222,
        lambda u, a: a * (1.0 - _plateau(u)),
        lambda u, a: 1.0 - a * (1.0 - _plateau(u)),
    ),
    "textTriangle": (0.5, lambda u, a: a * (1.0 - _peak(u)), _flat_bottom),
    "textTriangleInverted": (0.5, _flat_top, lambda u, a: a + (1.0 - a) * _peak(u)),
    "textChevron": (0.25, lambda u, a: a * (1.0 - _peak(u)), lambda u, a: 1.0 - a * _peak(u)),
    "textChevronInverted": (
        0.75,
        lambda u, a: (1.0 - a) * _peak(u),
        lambda u, a: a + (1.0 - a) * _peak(u),
    ),
    "textWave1": (0.13, *_WAVE1),
    "textWave2": (0.13, *_WAVE2),
    "textDoubleWave1": (0.065, *_WAVE3),
    "textWave4": (0.065, *_WAVE4),
    "textInflate": (
        0.136,
        lambda u, a: a * (1.0 - _arc(u)),
        lambda u, a: 1.0 - a * (1.0 - _arc(u)),
    ),
    # Curves with their control points at a third and two thirds of the width (#1367).
    "textDeflate": (0.1875, lambda u, a: a * _sag(u), lambda u, a: 1.0 - a * _sag(u)),
    "textInflateBottom": (0.681, _flat_top, lambda u, a: a + (1.0 - a) * _arc(u)),
    "textDeflateBottom": (0.516, _flat_top, lambda u, a: 1.0 - (1.0 - a) * _arc(u)),
    "textInflateTop": (0.319, lambda u, a: a * (1.0 - _arc(u)), _flat_bottom),
    "textDeflateTop": (0.484, lambda u, a: a * _arc(u), _flat_bottom),
    "textFadeRight": (0.333, lambda u, a: a * u, lambda u, a: 1.0 - a * u),
    "textFadeLeft": (0.333, lambda u, a: a * (1.0 - u), lambda u, a: 1.0 - a * (1.0 - u)),
    "textSlantUp": (0.556, *_SLANT_UP),
    "textSlantDown": (0.444, *_SLANT_DOWN),
    # The curves of the preset, checked against PowerPoint's picture of one (#1141).
    "textCurveUp": (
        0.45977,
        lambda u, a: _CURVE_DOWN_TOP(1.0 - u, a),
        lambda u, a: 1.0 + _CURVE_SAG(u, a),
    ),
    "textCurveDown": (0.45977, _CURVE_DOWN_TOP, lambda u, a: 1.0 + _CURVE_SAG(u, a)),
    # The closest edges there are to the stepped ones of Office.
    "textCascadeUp": (0.444, *_SLANT_UP),
    "textCascadeDown": (0.444, *_SLANT_DOWN),
    "textCanUp": (
        0.857,
        lambda u, a: (1.0 - a) * (1.0 - _arc(u)),
        lambda u, a: 1.0 - (1.0 - a) * _arc(u),
    ),
    "textCanDown": (0.143, lambda u, a: a * _arc(u), lambda u, a: 1.0 - a * (1.0 - _arc(u))),
}
#: Presets that make the lines of the text narrower towards the top or the bottom.
_FADES = {"textFadeUp": 0.333, "textFadeDown": 0.333}


def _bow(end: float, middle: float) -> Callable[[float], float]:
    """A quadratic curve from ``end`` through ``middle`` back to ``end``."""
    return lambda u: end + (middle - end) * 4.0 * u * (1.0 - u)


def _bands(preset: str, adj: float | None) -> list[Warp]:
    """The bends of a preset that gives each line of the text edges of its own, else []."""
    given = adj if adj is not None and math.isfinite(adj) else None
    if preset == "textDeflateInflate":
        a = max(0.05, min(0.95, 0.35 if given is None else given))
        curves = [(_bow(0.45, a - 0.05), _bow(0.55, a + 0.05))]
    elif preset == "textDeflateInflateDeflate":
        a = max(0.03, min(0.47, 0.25 if given is None else given))
        curves = [
            (_bow(0.30, a - 0.03), _bow(0.36, a + 0.03)),
            (_bow(0.63, 0.97 - a), _bow(0.70, 1.03 - a)),
        ]
    else:
        return []
    tops: list[Callable[[float], float]] = [lambda _u: 0.0, *(below for _above, below in curves)]
    bottoms: list[Callable[[float], float]] = [*(above for above, _below in curves), lambda _u: 1.0]

    def between(top: Callable[[float], float], bottom: Callable[[float], float]) -> Warp:
        return lambda u, v: (u, top(u) + v * (bottom(u) - top(u)))

    return [between(top, bottom) for top, bottom in zip(tops, bottoms)]


#: Presets with a band of its own for each line of the text.
BAND_PRESETS: frozenset[str] = frozenset({"textDeflateInflate", "textDeflateInflateDeflate"})

#: Presets that stretch the text over the whole box; the others put it along a curve.
BOX_PRESETS: frozenset[str] = frozenset({*_EDGES, *_FADES, "textPlain"}) | BAND_PRESETS

#: Every preset there is a geometry for, in a box or along a curve.
WARPED_PRESETS: frozenset[str] = BOX_PRESETS | frozenset(DEFAULT_ARC_ADJ)
# Their DrawingML guide does not measure what the adjustment does here.
_OWN_GUIDES = frozenset(
    {"textSlantDown", "textCurveUp", "textCurveDown", "textCascadeUp", "textCascadeDown"}
)


def box_adjustment(preset: str, guides: Mapping[str, float] | None) -> float | None:
    """The first DrawingML guide of a box preset as a part of the box; None for its default."""
    value = (guides or {}).get("adj", (guides or {}).get("adj1"))
    if value is None or preset in _OWN_GUIDES:
        return None
    return float(value) / 100000.0


def _warp(preset: str, adj: float | None) -> Warp | None:
    """The bend of ``preset``; None for one that only fills the box."""

    def amount(default: float) -> float:
        given = adj is not None and math.isfinite(adj) and 0.0 <= adj <= 1.0
        return adj if given and adj is not None else default

    if preset in _FADES:
        a = min(0.49, amount(_FADES[preset]))

        def fade(u: float, v: float) -> tuple[float, float]:
            inset = a * (1.0 - v if preset == "textFadeUp" else v)
            return inset + u * (1.0 - 2.0 * inset), v

        return fade
    if preset == "textPlain":
        # The guide is where the middle of the text would be if one end of each edge stayed.
        a = max(0.3, min(0.7, amount(0.5)))
        if abs(a - 0.5) < 1e-6:
            return None
        width, lean = 1.0 - abs(2.0 * a - 1.0), 2.0 * a - 1.0

        def slant(u: float, v: float) -> tuple[float, float]:
            # Above 0.5 the text leans like a backslash, below it like a slash (#1283).
            return (lean * v if lean > 0.0 else -lean * (1.0 - v)) + u * width, v

        return slant
    if preset not in _EDGES:
        return None
    default, top, bottom = _EDGES[preset]
    a = amount(default)

    def bend(u: float, v: float) -> tuple[float, float]:
        upper, lower = top(u, a), bottom(u, a)
        return u, upper + v * (lower - upper)

    return bend


def _is_east_asian(text: str) -> bool:
    return any(
        "\u2e80" <= c <= "\u9fff" or "\uac00" <= c <= "\ud7ff" or c >= "\uf900" for c in text
    )


def textpath_font(family: str, *, bold: bool = False, italic: bool = False) -> QFont:
    """The font of a text path: that of ``family`` or the closest there is to it."""
    # The ExtB fonts hold the rare characters of their namesake, which draws all others.
    plain = re.sub(r"-ExtB$", "", family or "Times New Roman", flags=re.I)
    is_black = plain.casefold() == "arial black"
    families = document_font_families("Arial" if is_black else plain)
    font = QFont()
    font.setFamilies([family, *(f for f in families if f != family)] if family else families)
    font.setBold(bold or is_black)
    font.setItalic(italic)
    font.setPixelSize(_OUTLINE_PX)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def _flat_text(
    lines: Sequence[str], font: QFont, *, trim: bool, align: str | None = None, widest: float = 0.0
) -> QPainterPath:
    """The outlines of ``lines`` in a box from 0 to 1.

    Each is as wide as the box; with an ``align`` only one of the ``widest`` width is, and
    the shorter ones keep their proportions and stand at that side.
    """
    result = QPainterPath()
    metrics = QFontMetricsF(font)
    count = len(lines)
    for index, line in enumerate(lines):
        path = QPainterPath()
        path.addText(QPointF(0.0, 0.0), font, line)
        ink = path.boundingRect()
        if trim:
            frame = ink
        else:
            ascent, descent = metrics.ascent(), metrics.descent()
            frame = QRectF(0.0, -ascent, metrics.horizontalAdvance(line), ascent + descent)
            if _is_east_asian(line):
                ascent, descent = (part * _OUTLINE_PX for part in _EAST_ASIAN_LINE)
                # The em box of SimSun; another face's letters can reach below it (macOS),
                # and they must stay inside the shape all the same.
                top, bottom = min(-ascent, ink.top()), max(descent, ink.bottom())
                frame = QRectF(0.0, top, frame.width(), bottom - top)
        if ink.isEmpty() or frame.width() <= 0.0 or frame.height() <= 0.0:
            continue
        place = QTransform()
        place.translate(0.0, index / count)
        full = max(widest, frame.width()) if align else frame.width()
        spare = 1.0 - frame.width() / full
        place.translate({"ctr": spare / 2.0, "r": spare}.get(align or "", 0.0), 0.0)
        place.scale(1.0 / full, 1.0 / (frame.height() * count))
        place.translate(-frame.left(), -frame.top())
        result.addPath(place.map(path))
    return result


def _flat_block(lines: Sequence[str], font: QFont, align: str) -> QPainterPath:
    """The outlines of ``lines`` in a box from 0 to 1 that their letters fill together.

    The lines keep their distance and their proportions, and stand at the side ``align``.
    """
    metrics = QFontMetricsF(font)
    outlines = []
    for index, line in enumerate(lines):
        path = QPainterPath()
        path.addText(QPointF(0.0, index * metrics.lineSpacing()), font, line)
        if not path.isEmpty():
            outlines.append((path, path.boundingRect()))
    result = QPainterPath()
    if not outlines:
        return result
    widest = max(ink.width() for _path, ink in outlines)
    top = min(ink.top() for _path, ink in outlines)
    height = max(ink.bottom() for _path, ink in outlines) - top
    if widest <= 0.0 or height <= 0.0:
        return result
    part = {"ctr": 0.5, "r": 1.0}.get(align, 0.0)
    for path, ink in outlines:
        place = QTransform.fromScale(1.0 / widest, 1.0 / height)
        place.translate((widest - ink.width()) * part - ink.left(), -top)
        result.addPath(place.map(path))
    return result


def _bent(path: QPainterPath, warp: Warp) -> QPainterPath:
    """``path``, in a box from 0 to 1, with every outline bent by ``warp``."""
    result = QPainterPath()
    # Curves are flattened to a scale, so flatten them at a large one.
    zoom = 1000.0
    for polygon in path.toSubpathPolygons(QTransform.fromScale(zoom, zoom)):
        points = [(p.x() / zoom, p.y() / zoom) for p in polygon.toList()]
        out: list[QPointF] = []
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            steps = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / _STEP))
            for i in range(steps):
                t = i / steps
                out.append(QPointF(*warp(x0 + t * (x1 - x0), y0 + t * (y1 - y0))))
        if out:
            result.addPolygon(QPolygonF(out))
            result.closeSubpath()
    return result


def _along_arc(
    lines: Sequence[str], font: QFont, preset: str, rect: QRectF, guides: Mapping[str, float]
) -> QPainterPath:
    """Letters on the curve of ``preset``, as large as the curve is long.

    Letters outside the curve need room for themselves within ``rect``, and the smaller
    curve this leaves makes them smaller in turn.
    """
    text = " ".join(lines)
    natural = QFontMetricsF(font).horizontalAdvance(text)
    outline = QPainterPath()
    outline.addText(QPointF(0.0, 0.0), font, text)
    ink = outline.boundingRect()
    if natural <= 0.0 or ink.isEmpty():
        return QPainterPath()
    # What reaches out of the curve, in em: below the letters on the lower arch, else above.
    reach = (ink.bottom() if preset == "textArchDown" else -ink.top()) / _OUTLINE_PX
    reach = max(0.0, reach)
    limit = _MAX_INSET * min(rect.width(), rect.height())
    tallest = limit / max(0.05, -ink.top() / _OUTLINE_PX)

    def curve_box(size: float) -> QRectF:
        inset = min(limit, reach * size)
        return rect.adjusted(inset, inset, -inset, -inset)

    def curve_length(size: float) -> float:
        curve = follow_path_curves(preset, curve_box(size), guides.get("adj"))[0]
        return sum(math.dist(p, q) for p, q in zip(curve, curve[1:]))

    low, high = 0.0, tallest
    for _ in range(24):
        size = (low + high) / 2.0
        if natural * size / _OUTLINE_PX <= curve_length(size):
            low = size
        else:
            high = size
    # Letters that are as large as the box allows are spread out to the ends of the curve.
    left = curve_length(low) - natural * low / _OUTLINE_PX
    spread = QFont(font)
    if low > 0.0 and left > 0.0:
        spread.setLetterSpacing(
            QFont.SpacingType.AbsoluteSpacing, left / low * ARC_OUTLINE_PX / len(text)
        )
    path = follow_path_text(lines, spread, low, preset, curve_box(low), guides, "ctr")
    # The corners of slanted letters at the ends may still reach out a little.
    centre, reached = rect.center(), path.boundingRect()
    across = max(centre.x() - reached.left(), reached.right() - centre.x(), rect.width() / 2.0)
    down = max(centre.y() - reached.top(), reached.bottom() - centre.y(), rect.height() / 2.0)
    shrink = min(rect.width() / 2.0 / across, rect.height() / 2.0 / down)
    place = QTransform.fromTranslate(centre.x(), centre.y())
    place.scale(shrink, shrink)
    place.translate(-centre.x(), -centre.y())
    return place.map(path)


def fitted_text_path(
    text: str,
    font: QFont,
    rect: QRectF,
    preset: str = "textPlain",
    *,
    adj: float | None = None,
    trim: bool = False,
    align: str | None = None,
    block: bool = False,
    spaces: int = 0,
) -> QPainterPath:
    """The letters of ``text`` filling ``rect`` in the shape of ``preset``.

    ``font`` comes from :func:`textpath_font`. ``adj`` is the first adjustment of the preset:
    its DrawingML angle for a curve, else a part of the box from 0 to 1. ``trim`` leaves out
    the space the font keeps around its letters. ``align`` ("l", "ctr", "r") keeps lines
    shorter than the widest one in proportion, as DrawingML does. With ``block`` all lines
    fill the box together and keep the space between them, as in Word (#1247); without it
    each fills its part of the box. ``spaces`` is how many a single line has after its letters
    that take up room too.
    """
    lines = [line for line in re.split(r"\r\n|[\r\n]", text) if line.strip()]
    if not lines or rect.width() <= 0 or rect.height() <= 0:
        return QPainterPath()
    if preset in DEFAULT_ARC_ADJ:
        return _along_arc(lines, font, preset, rect, {} if adj is None else {"adj": adj})
    widest = 0.0
    if align:
        for line in lines:
            ink = QPainterPath()
            ink.addText(QPointF(0.0, 0.0), font, line)
            advance = QFontMetricsF(font).horizontalAdvance(line)
            widest = max(widest, ink.boundingRect().width() if trim else advance)
    bands = _bands(preset, adj)
    if bands:
        path = QPainterPath()
        # A band holds one line; the last one takes all that are left.
        for index, band in enumerate(bands):
            held = lines[index:] if index == len(bands) - 1 else lines[index : index + 1]
            if held:
                flat = _flat_text(held, font, trim=trim, align=align, widest=widest)
                path.addPath(_bent(flat, band))
    else:
        if block:
            path = _flat_block(lines, font, align or "l")
        else:
            path = _flat_text(lines, font, trim=trim, align=align, widest=widest)
            if spaces and len(lines) == 1 and not path.isEmpty():
                room = QFontMetricsF(font).horizontalAdvance(" " * spaces)
                letters = QPainterPath()
                letters.addText(QPointF(0.0, 0.0), font, lines[0])
                width = letters.boundingRect().width()
                path = QTransform.fromScale(width / (width + room), 1.0).map(path)
        warp = _warp(preset, adj)
        if warp is not None:
            path = _bent(path, warp)
    place = QTransform()
    place.translate(rect.left(), rect.top())
    place.scale(rect.width(), rect.height())
    return place.map(path)


__all__ = [
    "BAND_PRESETS",
    "BOX_PRESETS",
    "WARPED_PRESETS",
    "box_adjustment",
    "fitted_text_path",
    "textpath_font",
]
