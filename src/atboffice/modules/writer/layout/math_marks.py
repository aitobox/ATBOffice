# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Marks above and below a formula, limits and equation arrays (#1019).

``m:acc``, ``m:bar``, ``m:groupChr``, ``m:limLow``, ``m:limUpp`` and ``m:eqArr``. Braces,
bars and arrows are drawn as paths, so they span what they group in any font.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainterPath, QPen

from atboffice.modules.writer.layout.math_layout import (
    MathLayoutBox,
    RenderPath,
    RenderText,
    layout_sequence,
)
from atboffice.modules.writer.layout.portions import compute_font_metrics, measure_text_width
from atboffice.modules.writer.models.omml import (
    MathAccent,
    MathBar,
    MathEqArray,
    MathGroupChar,
    MathLimitLower,
    MathLimitUpper,
    MathNode,
    MathRun,
)

_GAP_EM = 0.08  # between the formula and a mark or limit
_LINE_EM = 0.06  # stroke width
_ROW_GAP_EM = 0.25  # between the rows of an equation array


def _brace(p: QPainterPath, w: float, h: float) -> None:
    """A brace whose ends touch the bottom and whose point touches the top."""
    mid, r = w / 2.0, min(w / 4.0, h)
    y = h / 2.0
    p.moveTo(0.0, h)
    p.quadTo(0.0, y, r, y)
    p.lineTo(mid - r, y)
    p.quadTo(mid, y, mid, 0.0)
    p.quadTo(mid, y, mid + r, y)
    p.lineTo(w - r, y)
    p.quadTo(w, y, w, h)


def _paren(p: QPainterPath, w: float, h: float) -> None:
    p.moveTo(0.0, h)
    p.quadTo(w / 2.0, -h, w, h)


def _bracket(p: QPainterPath, w: float, h: float) -> None:
    p.moveTo(0.0, h)
    p.lineTo(0.0, 0.0)
    p.lineTo(w, 0.0)
    p.lineTo(w, h)


def _line(p: QPainterPath, w: float, h: float) -> None:
    p.moveTo(0.0, h / 2.0)
    p.lineTo(w, h / 2.0)


def _double_line(p: QPainterPath, w: float, h: float) -> None:
    for y in (h * 0.2, h * 0.8):
        p.moveTo(0.0, y)
        p.lineTo(w, y)


def _right_arrow(p: QPainterPath, w: float, h: float) -> None:
    _line(p, w, h)
    p.moveTo(w - h / 2.0, 0.0)
    p.lineTo(w, h / 2.0)
    p.lineTo(w - h / 2.0, h)


def _left_arrow(p: QPainterPath, w: float, h: float) -> None:
    _line(p, w, h)
    p.moveTo(h / 2.0, 0.0)
    p.lineTo(0.0, h / 2.0)
    p.lineTo(h / 2.0, h)


def _both_arrows(p: QPainterPath, w: float, h: float) -> None:
    _left_arrow(p, w, h)
    p.moveTo(w - h / 2.0, 0.0)
    p.lineTo(w, h / 2.0)
    p.lineTo(w - h / 2.0, h)


def _hat(p: QPainterPath, w: float, h: float) -> None:
    p.moveTo(0.0, h)
    p.lineTo(w / 2.0, 0.0)
    p.lineTo(w, h)


def _check(p: QPainterPath, w: float, h: float) -> None:
    p.moveTo(0.0, 0.0)
    p.lineTo(w / 2.0, h)
    p.lineTo(w, 0.0)


def _tilde(p: QPainterPath, w: float, h: float) -> None:
    p.moveTo(0.0, h)
    p.cubicTo(w * 0.3, -h, w * 0.7, h * 2.0, w, 0.0)


def _breve(p: QPainterPath, w: float, h: float) -> None:
    p.moveTo(0.0, 0.0)
    p.quadTo(w / 2.0, h * 2.0, w, 0.0)


def _acute(p: QPainterPath, w: float, h: float) -> None:
    p.moveTo(w * 0.25, h)
    p.lineTo(w * 0.75, 0.0)


def _grave(p: QPainterPath, w: float, h: float) -> None:
    p.moveTo(w * 0.25, 0.0)
    p.lineTo(w * 0.75, h)


def _ring(p: QPainterPath, w: float, h: float) -> None:
    p.addEllipse((w - h) / 2.0, 0.0, h, h)


_Draw = Callable[[QPainterPath, float, float], None]

# Marks that stretch over the whole formula. A mark listed as opening downward (above the
# formula) is turned over for its counterpart below.
_WIDE: dict[str, tuple[_Draw, float]] = {  # drawing, height in ems
    "⏞": (_brace, 0.3),
    "⏜": (_paren, 0.2),
    "⎴": (_bracket, 0.18),
    "¯": (_line, 0.1),
    "‾": (_line, 0.1),
    "\u0305": (_line, 0.1),
    "\u0332": (_line, 0.1),
    "\u033f": (_double_line, 0.2),
    "→": (_right_arrow, 0.25),
    "←": (_left_arrow, 0.25),
    "↔": (_both_arrows, 0.25),
    "\u20d7": (_right_arrow, 0.25),
    "\u20d6": (_left_arrow, 0.25),
    "\u20e1": (_both_arrows, 0.25),
}
_TURNED = {"⏟": "⏞", "⏝": "⏜", "⎵": "⎴"}

# Accents over one letter keep their size: drawing, width and height in ems.
_NARROW: dict[str, tuple[_Draw, float, float]] = {
    "\u0302": (_hat, 0.4, 0.14),
    "^": (_hat, 0.4, 0.14),
    "\u030c": (_check, 0.4, 0.14),
    "\u0303": (_tilde, 0.45, 0.1),
    "~": (_tilde, 0.45, 0.1),
    "\u0306": (_breve, 0.4, 0.12),
    "\u0304": (_line, 0.4, 0.1),
    "\u0301": (_acute, 0.28, 0.14),
    "\u0300": (_grave, 0.28, 0.14),
    "\u030a": (_ring, 0.25, 0.16),
}
# Accents a file gives as a character of its own rather than a combining one (#1228).
_COMBINING = {
    "\u00b4": "\u0301",
    "\u02ca": "\u0301",
    "`": "\u0300",
    "\u02cb": "\u0300",
    "\u02da": "\u030a",
    "\u02d9": "\u0307",
    "\u00a8": "\u0308",
    "\u02c6": "\u0302",
    "\u02c7": "\u030c",
    "\u02d8": "\u0306",
    "\u02dc": "\u0303",
}
_DOTS = {"\u0307": 1, "\u0308": 2, "\u20db": 3}


def _path_box(path: QPainterPath, w: float, h: float, font_sz: float) -> MathLayoutBox:
    pen = QPen(QColor(0, 0, 0), max(0.6, font_sz * _LINE_EM))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    box = MathLayoutBox(width=w, height=h, ascent=h, baseline=h)
    box.render_ops.append(RenderPath(path=path, pen=pen))
    return box


def _text_box(text: str, font_sz: float, font_fam: str) -> MathLayoutBox:
    """A mark without a drawing of its own, as a character of the font."""
    ascent, descent = compute_font_metrics(font_sz, font_fam)
    box = MathLayoutBox(
        width=measure_text_width(text, font_sz, font_fam),
        height=ascent + descent,
        ascent=ascent,
        descent=descent,
        baseline=ascent,
    )
    box.render_ops.append(
        RenderText(x=0.0, y=ascent, text=text, font_size=font_sz, font_family=font_fam)
    )
    return box


def _mark(ch: str, width: float, font_sz: float, font_fam: str) -> MathLayoutBox:
    """The mark ``ch`` for a formula ``width`` points wide."""
    ch = _COMBINING.get(ch, ch)
    wide = _WIDE.get(_TURNED.get(ch, ch))
    path = QPainterPath()
    if wide is not None:
        draw, em = wide
        w, h = max(width, font_sz * 0.4), font_sz * em
        draw(path, w, h)
        if ch in _TURNED:
            flipped = QPainterPath(path)
            for i in range(path.elementCount()):
                e = path.elementAt(i)
                flipped.setElementPositionAt(i, e.x, h - e.y)
            path = flipped
        return _path_box(path, w, h, font_sz)
    if ch in _NARROW:
        draw, w_em, h_em = _NARROW[ch]
        w, h = font_sz * w_em, font_sz * h_em
        draw(path, w, h)
        return _path_box(path, w, h, font_sz)
    if ch in _DOTS:
        # A dot is a short line with round ends.
        step = font_sz * 0.2
        for i in range(_DOTS[ch]):
            path.moveTo(i * step, 0.0)
            path.lineTo(i * step + 0.01, 0.0)
        box = _path_box(path, step * (_DOTS[ch] - 1), font_sz * 0.12, font_sz)
        box.render_ops[0].pen.setWidthF(font_sz * 0.12)
        return box
    return _text_box(ch, font_sz, font_fam)


def _stack(base: MathLayoutBox, other: MathLayoutBox, gap: float, *, above: bool) -> MathLayoutBox:
    """``other`` centred above or below ``base``, on the baseline of ``base``."""
    width = max(base.width, other.width)
    extra = other.height + gap
    ascent = base.ascent + (extra if above else 0.0)
    descent = base.descent + (0.0 if above else extra)
    res = MathLayoutBox(
        width=width,
        height=ascent + descent,
        ascent=ascent,
        descent=descent,
        baseline=ascent,
    )
    base.offset((width - base.width) / 2.0, ascent - base.baseline)
    other.offset((width - other.width) / 2.0, 0.0 if above else ascent + base.descent + gap)
    for part in (base, other):
        res.render_ops.extend(part.render_ops)
        res.children.append(part)
    return res


def _split_at_mark(nodes: list[MathNode]) -> tuple[list[MathNode], list[MathNode], bool]:
    """A row of an equation array before and after its first ``&``, without the marks."""
    left: list[MathNode] = []
    right: list[MathNode] = []
    found = False
    for node in nodes:
        if not isinstance(node, MathRun) or "&" not in node.text:
            (right if found else left).append(node)
            continue
        if found:
            right.append(replace(node, text=node.text.replace("&", "")))
            continue
        before, _amp, after = node.text.partition("&")
        found = True
        if before:
            left.append(replace(node, text=before))
        if after:
            right.append(replace(node, text=after.replace("&", "")))
    return left, right, found


def _layout_eq_array(node: MathEqArray, font_sz: float, font_fam: str) -> MathLayoutBox:
    """Rows under each other, lined up at their ``&`` marks, or centred without any."""
    rows: list[tuple[MathLayoutBox, float]] = []  # box, distance of its mark from the left
    aligned = False
    for item in node.items:
        left, right, found = _split_at_mark(item)
        aligned = aligned or found
        box = layout_sequence(left + right, font_sz, font_fam)
        rows.append((box, layout_sequence(left, font_sz, font_fam).width if left else 0.0))
    if not rows:
        return MathLayoutBox()
    gap = font_sz * _ROW_GAP_EM
    anchor = max(mark for _box, mark in rows)
    if aligned:
        width = max(anchor - mark + box.width for box, mark in rows)
    else:
        width = max(box.width for box, _mark in rows)
    height = sum(box.height for box, _mark in rows) + gap * (len(rows) - 1)
    baseline = height / 2.0 + font_sz * 0.25  # the middle stands on the math axis
    res = MathLayoutBox(
        width=width, height=height, ascent=baseline, descent=height - baseline, baseline=baseline
    )
    y = 0.0
    for box, mark in rows:
        box.offset(anchor - mark if aligned else (width - box.width) / 2.0, y)
        res.render_ops.extend(box.render_ops)
        res.children.append(box)
        y += box.height + gap
    return res


def layout_marked(node: MathNode, font_sz: float, font_fam: str) -> MathLayoutBox | None:
    """Lay out a node of this module; None for any other node."""
    if isinstance(node, MathEqArray):
        return _layout_eq_array(node, font_sz, font_fam)
    if not isinstance(node, (MathAccent, MathBar, MathGroupChar, MathLimitLower, MathLimitUpper)):
        return None
    base = layout_sequence(node.base, font_sz, font_fam)
    gap = font_sz * _GAP_EM
    if isinstance(node, (MathLimitLower, MathLimitUpper)):
        lim = layout_sequence(node.lim, max(6.0, font_sz * 0.7), font_fam)
        return _stack(base, lim, gap, above=isinstance(node, MathLimitUpper))
    if isinstance(node, MathAccent):
        return _stack(base, _mark(node.chr, base.width, font_sz, font_fam), gap, above=True)
    ch = "\u0305" if isinstance(node, MathBar) else node.chr
    return _stack(base, _mark(ch, base.width, font_sz, font_fam), gap, above=node.pos == "top")
